# M5 carry 边前驱选择/预算修复

`mac-arithmicon` 类用例（`mac_unsigned_16x16_UB2_c42_HC:po31/po32`）在 cpp 单核
（`--jobs 1 --cpus 1`）下 `l2` 超过 1200 秒墙钟超时。根因见
`docs/M5-c42hc-perf.md`：局部 LP 因 HiGHS presolve 差异让 cpp 候选表多出 cut 27，
前驱排序优先选中跨度 7 的 `20 -> 27`（group-backed、非相邻），该边的下界 + 两个余因子
各自吃满 5M 冲突 / 600 秒保护；而相邻的精确前驱 `26 -> 27` 毫秒级闭合。

本修复把前驱**候选数**、**尝试顺序**和**预算**三者解耦，让 `jobs` 只表示并行度，
单核也按“相邻精确前驱优先 + 失败回退”串行尝试多个前驱，并用“小预算筛查 + 完整预算重试”
的分级预算避免一条宽边吃满预算拖死后续候选。

## 改动（全部在 `cpp/`）

1. **候选数解耦 `jobs`** — `CarrySearchInputs` 新增 `pred_candidates`（默认 3）。
   原先 `run.cpp` 用 `max(in.jobs,1)` 同时截断并发度和前驱候选数；现改为
   `max(in.pred_candidates,1)`，`jobs` 不再限制单核下尝试的前驱个数。
2. **相邻精确前驱优先 + 多候串行 + 失败回退** — `run.cpp` 的前驱排序键在 Python
   原键（`has_group`、`diff+width*3`、`width`、`-cut`、`terms`）之前插入一条：
   优先 `state.width == 0 && target.cut - state.cut == 1`（相邻精确前驱）。其余保持
   原 carry-group 排序，因此相邻候选失败后仍会回退到历史（group-backed）前驱。
   随后按优先级串行尝试前 `pred_candidates` 个候选，成功即停、失败继续。
3. **分级预算** — 每个目标先用 `probe_conflicts`（默认 50000）对全部候选各做一次
   小预算筛查，若全部未闭合再用完整 `conflicts`（默认 5000000）对候选重试。这样
   一条困难宽边的小预算筛查只有秒级，后续便宜候选先有机会闭合。
4. **提前终端单查询预算对齐参考** — `run.cpp` 的提前终端（`run_terminal_on`）此前把
   `query_solver.hang_seconds` 覆盖成 `query_seconds`（= `--solver-seconds` = 16），使
   早期终端每个候选被硬性限制在 16 秒墙钟；Python 参考在正冲突预算下用
   `max(seconds, 600)` 软保护、由 300 秒的阶段预算通过 `RunControl` 约束。改为保留软
   保护（`std::max(hang_seconds, query_seconds)`），把预算约束继续交给 `control`
   轮询，从而与参考一致。

新增 CLI 选项（`ae-carry`）：`--pred-candidates N`、`--probe-conflicts N`，并经
`affinity_run.cpp` 的 `run_search.py` 适配转发；默认值保证经
`run_with_lean.py -> run_search.py -> ae-carry` 的既有回归路径自动生效，未改动
`tests/regression.py`、`search/*.py` 或任何冻结基线。

改动文件：

```
cpp/include/affinity_engine/detail/run.hpp     +11
cpp/src/run.cpp                                +47/-17
cpp/tools/ae_carry.cpp                         +8
cpp/tools/affinity_run.cpp                     +3/-1
```

## 分级预算档位

| 档位 | 值 | 说明 |
|---|---|---|
| 小预算筛查 `probe_conflicts` | `50000`（5 万） | 每个候选先跑一次，便宜地证伪困难宽边 |
| 完整预算 `conflicts` | `5000000`（5M） | 默认回归预算；筛查全部失败后重试 |

`probe_conflicts >= conflicts` 时关闭分级（只跑完整预算一档），保持原语义。此处
`--solver-seconds=16` 只作软预算，`run_solver` 在正冲突预算下仍用 `max(16, 600)` 保护。

## carry 阶段耗时对照（秒）

单核 `--jobs 1 --cpus 1`；cpp `search/status.json` 的 `steps`。修前取自
`docs/M5-c42hc-perf.md`（单核回放）与主树（`--jobs 4 --cpus 4`）保留工件。

| 用例 | 修前 carry | 修后 carry | 修前总（阶段和） | 修后总（端到端） | 结果 |
|---|---:|---:|---:|---:|---|
| `mac_unsigned_16x16_UB2_c42_HC:po31` | 1808.4 | **20.8** | 2020.8 → `!!timeout` | **238.3** | `l2=ok` |
| `mac_unsigned_16x16_UB2_c42_HC:po32` | 1686.5 | **20.6** | 1900.0 → `!!timeout` | **233.4** | `l2=ok` |
| `mac_unsigned_32x32_UB2_DT_RP:po32` | 1251.3¹ | **59.4** | ~1425¹ | **258.4** | `l2=ok` |
| `mac_unsigned_64x64_USP_c42_RP:po128` | 1418.3¹ | **755.5** | ~2105¹ | 1564.8² | `l2=ok`（需放宽 timeout） |

¹ 主树保留工件为 `--jobs 4 --cpus 4`；单核会更大。po128 修后（`--timeout 3000`）：`frontier
25.8 + candidates 783.4 + carry 755.5`，`external_terminal=screened`（终端由 cut 127 闭合）。
² 默认 `--timeout 1200` 下 po128 报 `!!timeout`：candidates 783s（占预算 65%）加 carry
756s 使其在 1200s 附近被截断；延长墙钟后同一搜索正常 `l2=ok`。

修后 po31/po32 的端到端 `225s` 量级预测被证实（238.3 / 233.4），其中 candidates 约
212–217s、carry 约 20.8s，前驱链为相邻闭合 `0→1→…→26→27→30`。

修前 po31/po32/dt 的候选-发现阶段反而更快或不慢（cpp 少了一个 gap 作业），瓶颈完全在
`carry`；修复把 carry 降到 20–60 秒。

## 受影响用例结果

- `l2=ok`：`mac_unsigned_16x16_UB2_c42_HC:po31`、`...:po32`、`mac_unsigned_32x32_UB2_DT_RP:po32`
  （三者 `l3=False`，故 `--layers l2,l3` 只跑 l2）。
- `mac_unsigned_64x64_USP_c42_RP:po128`：**搜索能闭合**（`external_terminal=screened`、终端
  由 cut 127 闭合，`--timeout 3000` 下 1564.8s `l2=ok`），但默认 `--timeout 1200` 下单核被
  截断（candidates 783s + carry 756s）。carry 已从 1418s 降到 756s（省下 4 条 `source=state4`
  的困难边，见下）。

### po128 的剩余瓶颈（不在本修复范围）

`po128` 单核 `candidates` 阶段本身约 783s（64x64 的候选发现，单核；与 `jobs=4` 的 674s
相当），已占 1200s 预算的 65%。carry 中还残留**一条** `source=state4` 的边
（`cut5-4-via4-0`，约 447s，争用时）。用临时探针定位：该边 `carry_groups` 只返回 1 个组、
`recover_group_expression` 里 `sampled`（0.04s）、SVD（0.04s）、整数重放都很快，耗时全在
`rewriter.span(n, gates, initial, reduced)` —— `Rewriter::span` 用精确有理数(`mpq_class`)为
全部 affine 规则建三角基，**与冲突预算无关**，分级预算无法规避。修复已把 `state4` 作为前驱
的使用从 5 处（cut 5/8/12/20/36）压到 1 处（仅相邻的 cut5），使 carry 减半。剩余两项
（候选发现、`Rewriter::span` 热点）都在 `run.cpp` 前驱选择/预算之外，属于候选发现阶段与
`search.cpp` 重写器本身；无争用时这两项都会下降。

## 回归 / ctest

- `ctest --test-dir build -j1`：**10/10 通过**。
- `python3 tests/regression.py --fast --layers l2,l3 --backend cpp --jobs 1 --cpus 1`：
  **25/25 `l2=ok`、`l3=ok`，0 failure，无 `[regressions]`**。
- 上述 4 例 `--full --layers l2,l3`：3 例 `l2=ok`、1 例（po128）`!!timeout`（见上）。
- 结果一致性：受影响用例的 `l2/l3` 判定与冻结基线口径一致（`fast` 子集无新增
  `[regressions]`）；本修复未改 `tests/baseline.json`、`schemas/`、`search/*.py`、
  `lean_build_graph.py`、catalog 或 harness。

## 并发争用

本机同时在跑一条主树 `--full --layers l2,l3 --jobs 4 --cpus 4` 的完整回归（load average
约 6–7），期间所有单核测量都受争用。争用对**搜索判定**无影响，但会拉长墙钟：例如 po128 的
`source=state4` 边在无争用时（主树工件）约 220s，争用时约 430s。po31/po32/dt 修后仍有
>5 倍余量，判定不受影响；po128 的 candidates(783) + carry(756) 在争用下超时，无争用时
两项都会下降（主树工件显示 `source=state4` 边约 220s vs 争用 447s），预计可进入预算。若
需定论，应在主树回归结束后对 po128 复测一次。

## 复现

```bash
export AFFINITY_ENGINE_CPUS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 LEAN_NUM_THREADS=1
export AE_CPP_RUNNER="$PWD/build/cpp/affinity-run" CADICAL=/usr/bin/cadical
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j1

# 超时（修前）
python3 tests/regression.py --full --layers l2,l3 --backend cpp --jobs 1 --cpus 1 \
  --case mac_unsigned_16x16_UB2_c42_HC:po31 --case mac_unsigned_16x16_UB2_c42_HC:po32 --keep

# 修复后：3 例 l2=ok；po128 可加 --timeout 3000 观察其闭合
python3 tests/regression.py --full --layers l2,l3 --backend cpp --jobs 1 --cpus 1 \
  --case mac_unsigned_16x16_UB2_c42_HC:po31 --case mac_unsigned_16x16_UB2_c42_HC:po32 \
  --case mac_unsigned_32x32_UB2_DT_RP:po32 --case mac_unsigned_64x64_USP_c42_RP:po128 --keep
```
</content>
</invoke>
