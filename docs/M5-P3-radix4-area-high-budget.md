# M5 · P3 — `radix4-area-high:po0` 预算归因与闭合差异

目标按 [M5 计划](M5-plan.md) §P3：在 Python 后端复现
`examples/unsigned_mult_partial_out/radix4-area-high.aig`（32×32，PO0 = 结果位 63，
`model auto`）在 **full 1200 s 外层预算**下的行为，定位最后进展与超时阶段，并用
`radix4-area-low:po0`、`radix8_mux-area-high:po0` 做单变量配对。**全程不通过加大预算消除差异。**

结论先行：**在 1200 s 外层预算下，运行在 `edges` 阶段第一遍（pass 1）超时**。原因有两个叠加项：

1. **`candidates` 阶段固定开销 343.7 s（占 28.6%）**，其中约 258 s 用于
   interval/adaptive/gap 三类候选发现的重试，这些重试**一条可用候选都没产出**。
2. **进位搜索被一条大窗口 group 边 `29 → 49`（跨度 20）卡死**：其单条 SAT 查询
   （CNF 16 429 变量 / 25 109 子句）在 5 000 000 冲突上限处仍未判决（约 600 s），
   随后落入 cofactor 分裂（两个 19 749 变量查询）直到外层 1200 s 被杀。
   这条边通往的 cut 49 还**够不到 terminal 窗口**（63−49 = 14 ≥ 13），所以即使完成
   也不能直接闭合；而真正靠近窗口的 cut 57/61 从未被尝试。

因此 `terminal-early`、`edges-final`、`endpoint`、`tail`、`terminal`、`recovery`
六个阶段**从未启动**，`status.json.steps` 里只有 `frontier` 与 `candidates` 两步。

---

## 1. 复现命令与运行环境

工作树 `guangchenli/m5-p3`，源 SHA `b82cef4`。工具：`/usr/bin/cadical`（CaDiCaL
2.1.3）、`g++ 15.2.0` 构建的 `affine-extract`、CPython 3.13、16 核 / 30 GiB。

```bash
export PYTHONPATH="$PWD/search${PYTHONPATH:+:$PYTHONPATH}"
bash scripts/build_affine.sh          # 生成 affine-extract
mkdir -p /tmp/ae-p3
timeout 1200 python3 search/run_with_lean.py \
  examples/unsigned_mult_partial_out/radix4-area-high.aig \
  --out /tmp/ae-p3/target-full \
  --a-width 32 --b-width 32 --output-index 0 --product-bit 63 \
  --model auto --jobs 4 --solver-seconds 16 --no-cert
# 退出码 124（外层 1200 s 墙钟），/usr/bin/time -v 记录在 /tmp/ae-p3/target-full.runlog
```

预算语义（对应用户要求区分的三层时限）：

| 层级 | 参数 | 本运行取值 | 代码位置 |
| --- | --- | --- | --- |
| 外层墙钟 | 回归 harness `_exec(timeout=...)` / 本例 `timeout 1200` | **1200 s** | `tests/regression.py:36-38,199-208` |
| 早期 terminal | `--early-terminal-seconds` | **300 s**（`run_with_lean` 未透传，取 `run_search.py:77` 默认） | `run_search.py:157` |
| 单查询保护 | `hang_seconds(conflicts, seconds)` | **600 s**（`conflicts=5e6>0` ⇒ `max(16, AFFINITY_ENGINE_HANG_SECONDS=600)`） | `solver_budget.py:10,32-34`；`carry_edges.py:347` |

> 关键：因为传入正冲突上限 `--conflicts 5000000`，`--solver-seconds 16` **不生效**，
> 每条查询的墙钟保护被抬到 600 s。5 000 000 冲突上限本身是冻结清单默认
> （`M4-D-baseline-report.md` §G1；`solver_budget.py`）。

---

## 2. 基线每阶段耗时表（`model auto`，full 1200 s）

`/tmp/ae-p3/target-full/search/status.json`：

| 阶段（`status.steps`） | 墙钟 s | 结果 | 证据 |
| --- | ---: | --- | --- |
| `frontier` | 2.019 | 完成；`model=radix4`（coverage 0.969） | `frontier/summary.json` |
| `candidates` | **343.707** | 完成；15 条 exact，0 条 interval | `candidates/candidate-roster.json` |
| `edges`（pass 1，`--exclude-cut 63`） | ≈ **854**（被杀） | 只证到 cut 29；卡在 `29→49` | `edges/index.json` |
| `terminal-early`（≤300 s） | 未启动 | — | `status.steps` 无键 |
| `edges-final` | 未启动 | — | — |
| `endpoint` / `tail` / `terminal` / `recovery-1..4` | 未启动 | — | — |
| **外层合计** | **1200.0** | `timeout` 退出码 124 | `.runlog` |

资源（`/usr/bin/time -v`）：峰值 RSS **440 140 KiB ≈ 430 MiB**；user 624.96 s /
sys 4.07 s；**CPU 利用率仅 52%**（大部分时间只有一条串行 SAT 查询在跑）。

### 2.1 `candidates` 阶段内部（完成时刻，`candidates/*.json` mtime）

| 任务 | 完成时刻 | 耗时 | 产物 | 是否有可用候选 |
| --- | --- | ---: | --- | --- |
| `exact-0/1/2` | 15:17:12 / 15:17:59 / 15:18:08 | 3 / 47 / 9 s | cut 1–63 扫描 | 15 条 `errors==0` 尖峰 |
| `interval-mid` | 15:19:43 | ≈150 s | cut 32–55 | **0**（fit 全 `None` 或 `stress_bad>0`） |
| `interval-grid` | 15:18:32 | ≈77 s | cut 32–54 | **0** |
| `adaptive-0..4` | 15:20:07–15:20:27 | ≈40 s | cut 56/59/62… | **0**（记录无 `errors` 键） |
| `gap-0` | 15:20:36 | 9 s | cut 11,12 | **0**（`status=2`） |
| `gap-2` | 15:22:34 | **96 s** | cut 13,14 | **0**（`status=1`） |
| `gap-4/6` | 15:22:35 / 15:22:50 | 11 / 15 s | cut 15,20,21,22 | **0** |

`run_carry_discovery.py:74` 只接纳 `errors==0` 的记录；interval 分支另要求
`training_bad==stress_bad==0`（`:78`）。上述 interval/adaptive/gap 重试
（`run_carry_discovery.py:56-164`）合计约 **258 s** 全部落空。

### 2.2 `edges` pass 1 内部（`edges/*/receipt.json`、`solver.log`）

| 目标 | 源 | 跨度 | 判定 | 单查询 |
| --- | ---: | ---: | --- | --- |
| cut 2…29（11 条） | 0/2/…/25 | ≤8 | `screened` | 全部 <1 s，11 条合计 ≈6 s |
| **cut 49** | 29 | **20**（group 边） | `solver_no_verdict` → cofactor 未决 | lower 5 000 000 冲突 @ ≈600 s；cofactor zero/one 各 19 749 变量，被杀时 ≈1.5 M 冲突 |

`edges/index.json` 最终 `verified_up_to_screen_only` 只有
`{0,2,3,4,6,7,8,9,17,18,25,29}`；`attempts` 11 条，`29→49` 因未完成而不入账。

### 2.3 未返回阶段的补记（开始时间 / cut / SAT 调用量 / 冲突数 / 峰值内存 / 终止原因）

| 未返回阶段 | 开始时刻 | 目标 cut / 源 | SAT 调用量 | 冲突数 | 峰值内存 | 终止原因 |
| --- | --- | --- | ---: | --- | --- | --- |
| `edges` pass 1 | 15:22:51 | 2…29 | 11 边 × 2＝22 | 各 <1 s，可忽略 | — | 正常完成 |
| ↑ 卡点：`cut49 via29` lower | 15:23:02 | 49 / 29 | 1 | **4 887 158**（上限 5 000 000，`solver_no_verdict`） | 整树 430 MiB | 5 M 冲突上限 |
| ↑ 卡点：`cut49` cofactor | 15:33:0x | 零/一分裂 | 2（并行） | 各 ≈1.5 M（kill 时） | — | 外层 1200 s（15:37:04）SIGTERM |
| `terminal-early` / `edges-final` / `endpoint` / `tail` / `terminal` / `recovery-1..4` | — | — | 0 | 0 | — | **从未启动** |

SAT 调用量：pass 1 共 ≈25 次 `cadical` 调用（22 条短边 + 1 条 lower + 2 条 cofactor），
在 1200 s 内被外层墙中止。峰值 RSS 440 140 KiB（整棵进程树，`/usr/bin/time -v`）。
恢复日志：无（`recovery` 未启动，`/tmp/ae-p3/target-full/search/terminal-attempts/` 不存在）。

---

## 3. 根因

**（A）候选发现开销大且大量无效。** `candidates` 固定吃掉 343.7 s。其中
interval-mid/grid、adaptive、gap 三类重试共 ≈258 s **零产出**；而真正有用的 15 条
exact 候选只用了约 60 s。gap 重试试图填补 cut 30–48 的空白（`29→49` 的唯一替代路径
`29→35→41→49`），但 `fit_sparse_carry_ranked.py` 在整个区间找不到零误差仿射行。

**（B）大跨度 group 边不可判。** 因为中段没有可用进位候选，`edges` 只能用
`carry_groups` 识别出的 group 边直接连 `29→49`。这条边的窗口宽度 21（`D=2^20`），
`local_threshold` 生成的 CNF 达 16 429 变量 / 25 109 子句，CaDiCaL 在 5 000 000
冲突上限内不能判决，`try_carry_cofactors` 的补充分裂同样在 19 749 变量规模上打满上限。
**这不是预算不足的小差异，而是单条查询规模超出 5 M 冲突上限的可判定性差异。**

**（C）pass 1 的候选顺序把预算锁在无用 cut 上。** 候选按 `(cut,width,…)` 升序处理
（`carry_edges.py:541,550`）。cut 49 排在 terminal 相关的高 cut（57/61）之前，且
`--exclude-cut` 只延后了 product_bit=63，于是 854 s 全部耗在 cut 49，terminal 窗口内的
cut 57/61 从未被尝试；`terminal-early` 的「就近 terminal 优先」优化（`run_search.py:148-165`）
根本没有机会触发。

---

## 4. 单变量配对实验

所有实验只改一项；除注明外均为 `--no-cert`、`jobs 4`、`--conflicts 5000000`。

### E-A 显式 `radix4` vs `auto`（模型选择）

```bash
python3 search/run_raw_frontier.py examples/unsigned_mult_partial_out/radix4-area-high.aig \
  --a-width 32 --b-width 32 --output-index 0 --product-bit 63 \
  --solver /usr/bin/cadical --affine-extractor ./affine-extract --model auto   --out /tmp/ae-p3/expA-auto
python3 search/run_raw_frontier.py examples/unsigned_mult_partial_out/radix4-area-high.aig \
  --a-width 32 --b-width 32 --output-index 0 --product-bit 63 \
  --solver /usr/bin/cadical --affine-extractor ./affine-extract --model radix4 --out /tmp/ae-p3/expA-radix4
```

结果：两次 `augmented.aig` **逐字节相同**；解析模型均为 `radix4`；peel（214/589）一致。
唯一差异是 `--model auto` 额外报告检测用的 `model_coverage` 四模型块。
**`auto` 与显式 `radix4` 在搜索行为上等价** —— 这一杠杆不改变差异。

### E-C 末边顺序：延后无用 cut 49（`--exclude-cut 49 63`）

```bash
cp -r /tmp/ae-p3/target-full/search /tmp/ae-p3/expC-defer49-search
AFFINITY_ENGINE_NO_CERT=1 timeout 700 python3 search/carry_edges.py \
  examples/unsigned_mult_partial_out/radix4-area-high.aig \
  /tmp/ae-p3/expC-defer49-search/frontier \
  /tmp/ae-p3/expC-defer49-search/candidates/candidate-roster.json \
  --out /tmp/ae-p3/expC-defer49-search/edges --jobs 4 --solver /usr/bin/cadical \
  --extra-affine /tmp/ae-p3/expC-defer49-search/frontier/affine-four.jsonl \
  --seconds 16 --conflicts 5000000 --exclude-cut 49 63 --extend
```

结果：跳过 49 后直接尝试 `29→57`（跨度 28）。该 lower 查询同样在 **5 000 000 冲突
@ ≈500 s** 打满上限，`solver_no_verdict`，再入 cofactor。**延后 49 无效**——
高 cut 同样只能靠大跨度 group 边到达。

### E-D 去掉候选开销后单测大跨度边（诊断）

把基线已完成的 frontier+candidates 直接喂给 `carry_edges`，`--exclude-cut 63` 从
cut 0 重跑（等价于「candidates 开销为 0」给 edges 的 1150 s）：

```bash
cp -r /tmp/ae-p3/target-full/search /tmp/ae-p3/expD-longedge-search
AFFINITY_ENGINE_NO_CERT=1 timeout 1150 python3 search/carry_edges.py \
  examples/unsigned_mult_partial_out/radix4-area-high.aig \
  /tmp/ae-p3/expD-longedge-search/frontier \
  /tmp/ae-p3/expD-longedge-search/candidates/candidate-roster.json \
  --out /tmp/ae-p3/expD-longedge-search/edges --jobs 4 --solver /usr/bin/cadical \
  --extra-affine /tmp/ae-p3/expD-longedge-search/frontier/affine-four.jsonl \
  --seconds 16 --conflicts 5000000 --exclude-cut 63 --extend
```

结果：孤立环境（无同机竞争）下 `29→49` lower 于 **≈375 s** 打满 5 M 冲突
（`receipt.json: status="solver_no_verdict"`），cofactor split 的 zero/one 两个
19 749 变量查询**各在 600 s 单查询保护墙上超时**（`cofactor_split.checks = {zero: timeout, one: timeout}`），
随后 upper 侧查询在 1150 s 外层墙被杀。1150 s 内 `edges/index.json` 始终停在 cut 29。
**即便把 `candidates` 的 343.7 s 全部让给 edges，`29→49` 仍无法在 ≈1150 s 内判决**。
⇒ 候选开销只是放大器，不是根因；根因是大跨度边的可判定性。

### E-B 早期 terminal 时间分配（`--early-terminal-seconds`）

该杠杆只在 pass 1 已证出窗口内 exact cut 时才生效（`run_search.py:154-165`）。
基线中 pass 1 从未证出 cut ≥ 51，故 `terminal-early` 从未启动，时间分配无对象。
**结论：在 `radix4-area-high:po0` 上，早期 terminal 分配不是可达的瓶颈。**

### E-E 恢复策略（`--recovery-rounds`）

`recovery` 只在 `edges-final` 与 `terminal` 都失败后才进入（`run_search.py:209-210`）。
基线从未到达，故恢复策略同样不是可达瓶颈。

### 对照 `radix4-area-low:po0`

```bash
timeout 600 python3 search/run_with_lean.py \
  examples/unsigned_mult_partial_out/radix4-area-low.aig \
  --out /tmp/ae-p3/sanity-low --a-width 32 --b-width 32 \
  --output-index 0 --product-bit 8 --model auto --jobs 4 --solver-seconds 16 --no-cert
```

`steps = {frontier 1.317, candidates 0.866, edges 1.468, terminal-early 0.064, tail 0.013}`，
总 ≈4 s，`external_terminal=screened`。同族、同位宽，仅结果位不同：
低位 8 的候选 dense、边短、terminal 直接闭合。**差异来自结果位 63 的高位几何**，不是模型或位宽。

### 对照 `radix8_mux-area-high:po0`

```bash
timeout 1200 python3 search/run_with_lean.py \
  examples/unsigned_mult_partial_out/radix8_mux-area-high.aig \
  --out /tmp/ae-p3/control-mux --a-width 32 --b-width 32 \
  --output-index 0 --product-bit 63 --model auto --jobs 4 --solver-seconds 16 --no-cert
```

解析模型为 **radix8**（coverage 0.948；见 `control-mux/search/frontier/summary.json`），
是与目标不同的模型线。观察到的 `status.steps`：

```
frontier 6.757 | candidates 334.805 | edges 11.312 | edges-final 0.316 | endpoint 0.414
| tail 0.137 | recovery-1-* ≈52 | recovery-2-* ≈47 | recovery-3-* ≈35 | recovery-4-* ≈2
```

总 ≈465 s，`external_terminal=unclosed`，`terminal_reason=no_exact_carry_in_terminal_window`
（退出码 2）。**在本次冻结预算下它同样没有闭合**：candidates 也是 ≈335 s 的大头；
`edges` 只证到 cut 17，`recovery` 反复在 cut 18–29 找 bracket 未果，terminal 窗口内
始终没有 exact cut。

第二次独立冷跑（`/tmp/ae-p3/control-mux2`，同参数）**复现同一结果**：
candidates 361.91 s、edges 10.34 s、recovery 1–4 共 ≈128 s，总 **8:24 (504 s)**，
`external_terminal=unclosed`、`terminal_reason=no_exact_carry_in_terminal_window`、退出码 2。

> ⚠️ 这与 [M5-plan](M5-plan.md) §P0.2「`radix8_mux-area-high:po0` 由 fail 转 pass」的
> 记录不符。本工作树在 `b82cef4`、冻结 full 预算、`--no-cert`、`jobs 4` 下
> **两次冷跑均为 unclosed**。该差异不影响 §3 的根因判断，反而说明
> **candidates 固定开销是高位例的共性瓶颈**；建议维护者复核 P0 该条目的达成条件
> （是否用了更大的外层预算、不同 `--jobs`/`--cpus`，或 certified `l3` 路径）。

---

## 5. 归一化对照表

| 维度 | radix4-area-high:po0 | radix4-area-low:po0 | radix8_mux-area-high:po0 |
| --- | --- | --- | --- |
| 位宽 / 结果位 | 32×32 / 63 | 32×32 / 8 | 32×32 / 63 |
| 解析模型 | radix4 | radix4 | radix8 |
| frontier s | 2.019 | 1.317 | 6.757 |
| candidates s | **343.707** | 0.866 | **334.805** |
| edges pass1 s | **≈854（杀）** | 1.468 | 11.312 |
| 后续阶段 s | 未启动 | ≈0.08 | recovery 1–4 ≈135 |
| 结果 | **外层 1200 s 超时** | ≈4 s 闭合 | ≈465 s unclosed |

共性：两个结果位 63 的例都在 `candidates` 花掉 ≈335–345 s；低位例 candidates <1 s。
差异在于结果位 63 的高位几何使 `edges`/`recovery` 无法在窗口内凑出 exact cut。

补充：同一 `radix4-area-high.aig` 的 **PO1（结果位 29）** 在 400 s 诊断墙内
（candidates 303.7 s + edges 21.1 s）已进入 `terminal-early` 但未返回，
`edges` 只证出 exact {0,2,3,4,6,7,8,17,18} 加区间 {17,25}。
说明该 AIG 的**高位输出整体偏难**且都背 ≈300 s 的 candidates 固定开销，
并非仅 bit 63 一个孤例。

---

## 6. 维护者裁决与后续（对齐 M5-plan §7 第 4 项）

按 [M5-plan](M5-plan.md) §8 已登记：开发阶段 `radix4-area-high:po0` **维持 `fail`**，
P3 只做分析、不阻塞发布。本轮证据支持该维持：

- 原 `auto/full` 配置独立冷跑 **1/1 超时**（未达 3/3 闭合门槛）。
- 不靠加大预算无法消除差异：根因是大跨度 group 边的 SAT 规模超出 5 M 冲突上限，
  且中段无可用仿射候选（候选发现本身已在大 pool/长 MILP 下失败）。
- 最小复现与剩余瓶颈见上；后续负责人建议：
  1. 为高位 `29→49` 段引入**分段/分割进位关系**（对照 `PROOF_DESIGN.md:68-75` 的
     endpoint guard 递推），或改进 `carry_refine` 的 guard 学习预算；
  2. 让候选发现对「大 pool 长 MILP 零产出」的区间**早停**，回收 ≈258 s；
  3. 让 `edges` 对**terminal 窗口内**的候选优先于窗口外候选，使 57/61 先于 49 尝试。

---

## 7. 局限与未做项

- **未重跑 17 条新增闭合 / full**：按 [M5-plan](M5-plan.md) §8 维护者决定，开发阶段
  跳过 P0 原始重跑归档与 G1 全量重测量门槛。且本轮**没有任何优化产生闭合**，
  故「优化后重跑 17 条新增闭合、受影响分组和 full」不触发；目标保持 `fail`。
  受影响分组只抽查了同族低位例（`radix4-area-low:po0`，闭合）与同 AIG 的 PO1。
- **目标冷跑 1 次**：`radix4-area-high:po0` 只做 1 次 1200 s 冷跑（1/1 超时，
  未达 3/3 闭合门槛即应维持 fail，无需为维持结论再做两次）。
- **CPU 竞争**：基线 1200 s 冷跑期间同机另有 `m5-p0` worktree 的 full 回归在跑，
  使部分单查询墙钟略偏大（峰值 CPU 52%）——只影响绝对秒数，不改变「卡在 `29→49`、
  6 个阶段未启动」的判定。E-D 为孤立环境下的对照。
- **未改动产品代码**：本轮纯诊断 + 用既有 CLI（`--model`、`--exclude-cut`、
  `--extend`）做单变量实验，未引入任何行为改动，因此无「优化后」代码需要回归。

---

## 8. 产物清单（证据路径）

```
/tmp/ae-p3/target-full/search/status.json                 # steps={frontier,candidates}
/tmp/ae-p3/target-full/search/frontier/summary.json       # model=radix4, peel 214/589
/tmp/ae-p3/target-full/search/candidates/candidate-roster.json
/tmp/ae-p3/target-full/search/candidates/{exact-*,interval-*,adaptive-*,gap-*}.json
/tmp/ae-p3/target-full/search/edges/index.json            # verified …29, attempts 11
/tmp/ae-p3/target-full/search/edges/cut49-11-via29-0/lower/{mismatch.cnf,solver.log,cofactors/}
/tmp/ae-p3/target-full.runlog                             # /usr/bin/time -v, exit 124
/tmp/ae-p3/expA-{auto,radix4}/augmented.aig               # 逐字节相同
/tmp/ae-p3/expC-defer49-search/edges/extend-11-cut57-12-via29-0/lower/solver.log
/tmp/ae-p3/expD-longedge-search/edges/extend-11-cut49-11-via29-0/lower/solver.log
```
