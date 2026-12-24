# M5 line D15 — 桶 2 A6-4/A6-6 修复报告

基线包含审计对象 `89ef1df`、D14 及第六轮审计的小补丁。本线只处理
`docs/M5-cpp-search-audit6-report.md` §5 的 **A6-4/A6-6**，不做桶 1，不改
provenance、身份绑定或重生比对。

全程单核：`AFFINITY_ENGINE_CPUS=1`、构建/CTest `-j1`，工具内部使用
`--jobs 1 --cpus 1`，未修改亲和性。`schemas/`、
`tests/schema/validator.py`、`search/lean_build_graph.py` 无差异。

## 1. A6-4 · edge/refine/tail 的全局硬截止

### 落点

- `cpp/include/affinity_engine/detail/run.hpp`
  - 抽出共享 `run::poll`，统一取消（1）与绝对截止（2）的语义。
  - `RunControl` 现在既在工作单元之间轮询，也在 solver/checker 进程运行期间轮询。
- `cpp/include/affinity_engine/detail/search.hpp`
  - `SolverConfig` 和 `EndpointInputs` 持有同步调用期间有效的非 owning
    `RunControl*`。
  - `EdgeOutcome`/`EndpointOutcome` 增加 `stop_code`，把全局停止与普通
    unclosed 分开。
- `cpp/src/run.cpp`
  - 同一个主控制源进入普通 edge、tail 和 refine；early terminal 则覆盖为自己的
    派生控制源，保留独立预算与父全局预算的较小值。
  - 普通 edge/tail 在停止后不再记录 attempts、接受状态或进入 terminal。
  - refine 的 `stop_code` 贯穿主路径及全部 recovery 调用点；删除
    `max(60, in.seconds)` 兜底，不再放大调用方预算。
- `cpp/src/search_edges.cpp`
  - `run_argv_with_timeout` 同时检查可选的本地每查询 deadline 和调用方的
    绝对 `RunControl`；全局 wall/cancel 不会被默认 600 秒 hang guard 放大。
  - solver、外部 checker 和 zstd 清理都接同一控制源。
  - 每条边的 lower/upper、pinned fallback、cofactor zero/one/cover 前后均轮询；
    停止后立即向上传播，迟到成功不标为 screened。
  - 无证书与 in-process RUP 的成功返回前也重新检查控制源。
- `cpp/src/search_refine.cpp`
  - work item、coarse lower/upper、sampling、guard、correction、direct remainder
    各阶段之间轮询；solver 返回后先检查截止，再允许 receipt 令 bridge 成功。
  - 全局停止由 `run_endpoint_refinement` 返回给主 driver，不再被丢弃。

这是对既有同步搜索的协作式截止：外部进程等待以约 1 ms 粒度检查并 kill/reap，
进程内计算在工作单元边界轮询；没有引入并行 worker 或新的提交路径。

## 2. A6-6 · `solver_seconds=nullopt` 真正不限每查询时间

### 落点

- `cpp/src/engine.cpp:302`：把公共 `Budget::solver_seconds` 原样赋给内部输入，
  删除 `nullopt -> 16`。
- `CarrySearchInputs`、`EndpointInputs`、`Refiner`、`run_edge`、`run_solver` 及
  最底层进程 helper 全部改用 `std::optional<double>`。
- `run_solver` 仅在 optional 有值时构造本地进程 deadline；`nullopt` 也不会暗中
  获得 600 秒 hang guard。conflict cap、取消与全局 `wall_seconds` 仍独立生效。
- terminal 的预算组合为：有每查询值则与剩余 wall 取最小值；无每查询值但有
  wall 则只使用剩余 wall；两者皆无则保持 `nullopt`。
- `ae_carry.cpp` 的整数解析、CLI 默认 16 秒及 conflicts 的 0/环境语义均未改；
  CLI 始终给内部 optional 赋一个整数秒值。

## 3. 定向回归

审计自产合法输入和临时探针位于 `/tmp/opencode/m5audit6.xpwL80`（下文 `$D`）。
探针只放在临时目录，没有改变公共测试数量。

| 探针 | 配置/断言 | 实测 |
|---|---|---|
| `edgewall`（原 A6-4 `order5`） | solver seconds 30、conflicts 0、wall 0.2；仅 `/edges/` 睡 0.8 秒 | **0.200792 s**，`deadline during edge search`，无 `stage-manifest.json` |
| `wallpath` refine（`wide/many`） | 仅 `/endpoint/` 睡 0.8 秒，wall 0.2 | **0.201338 s**，`stage=timeout` / `deadline during refinement`；日志最后一次确为 `endpoint/.../coarse-lower`，之后无查询、无提交 |
| `wallpath` tail（`tailcase2`） | 仅 `/tail/` 睡 2 秒，wall 0.5 | **0.501143 s**，`stage=timeout` / `deadline during tail search`；日志最后一次确为 `tail/cut2-via1-0/lower`，之后无查询、无提交 |
| `late5` PO0/PO1 | terminal `result.json` 慢写 300 ms，wall 100 ms | **0.304480 / 0.303300 s**，两者均 deadline，均无成功清单（`Stage::Timeout`，不提交） |
| `unlimit`（原 A6-6 `po0`） | `solver_seconds=nullopt`、conflicts 0、solver 睡 17 秒后 exec CaDiCaL | **17.007500 s**，第一次查询 `rup_checked`，`closed=1`，只走一次 early terminal |
| `nullopt + wall` | 默认 nullopt、17 秒 solver、wall 0.2 | **0.20 s**，JSON `stage=timeout`，无成功清单 |
| A6-3 early | solver 每次睡 2 秒，early 1 秒、主查询 30 秒 | **3.02 s** 并闭合：early 1 秒停止，主查询约 2 秒完成 |
| A6-5 小数秒 | solver seconds 0.5、conflicts 0、solver 睡 0.8 秒 | **1.002560 s**、`closed=0`，early 与主查询各 0.5 秒 |

主要复现命令：

```bash
D=/tmp/opencode/m5audit6.xpwL80
export D M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root AFFINITY_ENGINE_CPUS=1
bash "$D/compile" edgewall
"$D/edgewall-bin" "$D" edgeinput edgewall-d15 0 case/p13.aig case/s13
bash "$D/compile" unlimit
"$D/unlimit-bin" "$D" po0 unlimit-d15 0 two po0/frontier/input-spec.json
"$D/wallpath-bin" "$D" wide refine-d15 wide/a.aig \
  wide/frontier/input-spec.json refineslow-d15 0.2 wide/many
"$D/wallpath-bin" "$D" tailcase2 tail-d15 tailcase2/m22.aig \
  tailcase2/frontier/input-spec.json tailslow-d15 0.5
```

**关于任务文字中的 `closed=0`：** 同一审计报告给出的合法 `po0` + 真实 CaDiCaL
复现，在第一次 17 秒查询完成后会得到 `rup_checked`，因此正确结果是
**约 17 秒、`closed=1`**；旧缺陷才是两次 16 秒被杀后约 32 秒、`closed=0`。
本次保留这一真实成功语义，没有为迎合回归行中的 `closed=0` 把完成的成功查询
改成失败。

## 4. 回归门命令与结果

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root
cmake --build build -j1
ctest --test-dir build -j1 --output-on-failure
python3 -m unittest tests.schema.test_cpp_engine_p5
python3 scripts/freeze_inputs.py --check --out "$D/freeze-d15"
python3 -m unittest \
  tests.schema.test_cpp_search_golden \
  tests.schema.test_cpp_frontier_golden \
  tests.schema.test_cpp_candidates_golden \
  tests.schema.test_cpp_emit tests.schema.test_python_cpp_diff
python3 scripts/m5_i_chain_diff.py --out "$D/chain-d15"
```

| 门 | 结果 |
|---|---|
| Release 单核构建 | rc 0；只有既存 `ae_frontier.cpp` nodiscard 警告 |
| CTest | **10/10** |
| `test_cpp_engine_p5` | **7/7 OK** |
| freeze `--check --out` | **F2 27/27**，未改清单 |
| search/frontier/candidates/emit/diff | **34/34 OK**，3 个既存 skip |
| `git diff --check` | rc 0 |

### 既有桶 2 项

- **#1 A**：恒零 2×2 仍 unclosed；cut 1/0 均为
  `counterexample_to_local_abstraction`，未把 cut 2/3 的 width-1 状态误收为 exact。
- **H1/H2/H3/H4/H5、R2/F4**：上述 CTest 与 34 项公共测试通过；未改相关算法。
- **G4**：`span5` 与 `detour` 通过；8! 实测 **40320 成功、0 漏解、0 错误**，
  原行保留 `retained=1 steps=0`。
- **G5**：`pred13` 零/四轮前驱均 **−2**；`order5` 均 **−1**；强制 early 超时后的
  `tie` 仍为 `[]`、`[[6,1]]`，终端选空项。
- **G6**：慢写与 0.5 秒精确截止见上；另有 1.2 秒 solver + wall 0.5 实测
  **0.500671 s** deadline。
- **G7**：SDK conflicts 0/INT_MAX 闭合，4294967297/UINT64_MAX 请求错误；
  `ae-frontier` 固定路径显式 4294967296/4294967297、环境越界均 rc 3，环境 123 +
  显式 0 成功；`ae-carry` 环境越界与显式 2147483648 均 rc 3。
- **N2/N3**：五次运行均闭合且与审计前输出逐例一致。N2 base `0→4→14`、plus
  `0→2→14`（审计前 plus 也是此路线）；N3 base/plus/nodupe 均 `0→14→15`。
- **A6-1/A6-2**：原 tail 例和动态前驱例均正常走完、无崩溃；动态 tail 为
  `tail/cut1-via0-0`、`tail/cut2-via1-0`，新 cut 1 确实成为 cut 2 前驱。

## 5. 链差分与真实 Lean/AEAudit

`m5_i_chain_diff.py` 三例 frontier/roster 全一致；U/fixed proof 全一致。
signed-MAC 仍只有已知的 `End2End.lean` 中 `F` /
`AffinityEngine.FreshWord.F` 限定写法文本差异，与 D14/审计 #6 相同。

使用真实 PacSat/AEAudit：

```bash
export PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain
bash scripts/build_foundation.sh
bash scripts/build_foundation.sh --check
# 每个 case 传 lean-foundation、PacSat 及 toolchain/.lake/packages 的 lean paths：
python3 scripts/run_cpp.py "$raw" --records "tests/fixtures/m5i/$case" \
  --out "$D/d15-lean-$case" --solver /usr/bin/cadical \
  --seconds 16 --conflicts 5000000 "${paths[@]}"
```

三例均 rc 0，`independently_audited=true`、`axiom_violations=[]`：

| case | audit theorem |
|---|---|
| `irr-simple-1x1-b0` | `AffinityEngine.End2End.mult` |
| `signed-mac-2x2-c2` | `AffinityEngine.End2End.mac` |
| `fixed-simple-4x3-a0-b5` | `AffinityEngine.End2End.mult` |

## 6. 诚实未完成/环境说明

- `python3 scripts/m5_fix_audit_poc.py` 未启动测试，仍输出
  `ae-audit, lean or the PacSat toolchain is not available`：它的
  `lean_toolchain_paths()` 硬编码检查本工作树 `toolchain/.lake/.../PacSat.olean`，
  而本工作树 bundled toolchain 未构建。没有把它记为通过；真实外部 PacSat 的
  foundation 与三例 `run_cpp.py` 独立审计已实际执行并全部通过。
- signed-MAC 的 proof 文本差异是上述既存限定写法差异，不是 D15 新增。
- 除 A6-6 回归行 `closed=0` 与原复现的语义矛盾（§3 已列实测）外，没有遗留的
  A6-4/A6-6 产品代码项；桶 1 仍明确不在本线范围内。
