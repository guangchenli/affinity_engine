# M5 C++ 搜索链第七轮独立审计（仅桶 2）

**结论：退回。** 所审 `main` HEAD 为 `c720121ea012540752e039d5857f1a5aa3d54452`，含 D15 `fad8e05` 和第六轮小补丁。D15 的 A6-4/A6-6、第六轮 A6-1/A6-2/A6-3/A6-5/A6-7 及指定既有回归均通过；三例 Lean 独立审计也全部通过。

本轮另发现五个合法/自产输入上的桶 2 问题。其中三个定位很小，已直接最小修复并复测：Engine 丢失 `budget.jobs`、CLI refine 默认次数仍为 5、默认 conflicts 模式下外部 checker 被错误限制为 30 秒。**仍有两个未修的硬截止空档：默认进程内 RUP 回放和 recovery bracket 的同步 HiGHS 拟合均不响应 wall/cancel，因此即使计入本轮小修，结论仍为退回。**

2026-12-24。证据目录为 `/tmp/opencode/m5audit7`；第六轮自产合法输入和探针源位于 `/tmp/opencode/m5audit6.xpwL80`。最终产品修改只有 `cpp/src/engine.cpp`、`cpp/src/search_edges.cpp`、`cpp/tools/ae_carry.cpp` 三处共 5 行新增/修改，以及本文。冻结基线 `schemas/`、`tests/schema/validator.py`、`search/lean_build_graph.py` 未修改。

## 1. 范围与单核环境

只审计合法/自产输入上的算法健全性、默认调度完整性、顺序与并列、截止时间与预算。没有构造换文件、改摘要、置空 `spec_sha256`、陈旧目录、异规格前沿或 PO↔bit 错配反例。**桶 1 性质一律另行标注且不计入阻断；本文结论完全不依赖桶 1。** solver/checker/Highs/RUP 包装器只给合法工作单元增加延迟或让一条合法路线无结论，用于观察时序和调度，没有修改 CNF、LRAT、frontier、roster 或输入身份。

所有构建与运行均使用：

```bash
export AFFINITY_ENGINE_CPUS=1 CMAKE_BUILD_PARALLEL_LEVEL=1 CTEST_PARALLEL_LEVEL=1
export LEAN_NUM_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
```

`run_cpp.py` 内部固定 `--jobs 1 --cpus 1`；其他支持这些参数的工具也显式传 1。未改亲和性。数值依赖使用 `-DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`。

## 2. 构建、测试与主要命令结果

| 命令/探针 | 结果 |
|---|---|
| `git rev-parse HEAD`；`git log --oneline -10` | HEAD 确为 `c720121...`，D15 为 `fad8e05`，第六轮为 `a22a5f5`；开始工作树干净 |
| `git diff --exit-code c720121 -- schemas tests/schema/validator.py search/lean_build_graph.py` | 0，冻结基线无差异 |
| `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root` | 0 |
| `cmake --build build -j1` | 初次及三处小修后均 0；仅既有 `ae_frontier.cpp` nodiscard 警告 |
| `ctest --test-dir build -j1 --output-on-failure` | 初次及最终均 **10/10** |
| `python3 -m unittest tests.schema.test_cpp_engine_p5` | 小修前后均 **7/7 OK** |
| `python3 -m unittest tests.schema.test_cpp_search_golden tests.schema.test_cpp_frontier_golden tests.schema.test_cpp_candidates_golden tests.schema.test_cpp_emit tests.schema.test_python_cpp_diff` | 小修前后均 **23 tests OK，9 个既存 skip** |
| `python3 scripts/freeze_inputs.py --check --out /tmp/opencode/m5audit7/freeze[-after]` | 两次均 **F2 27/27** |
| `bash scripts/build_foundation.sh`；`bash scripts/build_foundation.sh --check` | 0；只有既存 Lean linter/公理打印 |
| 三个 `python3 scripts/run_cpp.py RAW --records ... --solver /usr/bin/cadical --seconds 16 --conflicts 5000000 --lean-path ...` | 小修前均通过；最终小修后又以 `final-lean-*` 新目录全部复跑通过 |
| `ae-carry ... --seconds 0.5` | rc 2，CLI 仍只接受整数秒 |
| `git diff --check` | 0 |

首次把三例串在同一个 120 秒 shell 调用时，fixed 例在工具外层超时；随后用独立新目录和 300 秒上限完整重跑成功。该外层超时不是产品搜索失败，也不作为通过证据；最终三例均有各自完整 `audit/index.json`。`run_cpp.py` 没有命令行 `--jobs/--cpus` 参数，误传会被 argparse 拒绝；正确调用使用脚本内置的单核参数。

## 3. D15：A6-4/A6-6 逐项复核

### 3.1 A6-4 普通 edge、refine、tail 的全局硬截止

均用第六轮相同自产输入和最小包装器重新编译当前静态库后执行：

```bash
edgewall-bin D edgeinput OUT 0 case/p13.aig case/s13
wallpath-bin D wide OUT wide/a.aig wide/frontier/input-spec.json refineslow-d15 0.2 wide/many
wallpath-bin D tailcase2 OUT tailcase2/m22.aig tailcase2/frontier/input-spec.json tailslow-d15 2
```

| 路径 | 配置 | 本轮初次实测 | 小修后最终实测 | 提交 |
|---|---|---|---|---|
| `edgewall`（原 `order5`） | solver 30 s、conflicts 0、wall 0.2 s；仅 `/edges/` 睡 0.8 s | **0.201102 s**，`deadline during edge search` | **0.201005 s** | 无 `stage-manifest.json` |
| refine（`wide/many`） | 仅 `/endpoint/` 睡 0.8 s，wall 0.2 s | **0.201670 s**，`Stage::Timeout` / `deadline during refinement` | **0.201032 s** | 无 |
| tail（`tailcase2`） | 仅 `/tail/` 睡 2 s，wall 2 s | **2.00126 s**，`deadline during tail search` | **2.00109 s** | 无 |

tail 第一次沿用第六轮 0.5 秒 wall 时，早期终端尚未走完便在 **0.500926 s** 正确超时；将 wall 调到 2 秒后实际进入 `/tail/cut2-via1-0/lower`，证明 tail 自身也在睡眠点被硬截止，而不是仅凭静态代码判断。三条路径都无提交。

代码复核确认：`run.cpp` 将同一 `RunControl` 传入 edge/refine/tail；`search_edges.cpp` 的 solver/checker 进程等待轮询控制源；refine 已删除 `max(60,in.seconds)`，不再放大预算。D15 指定的 A6-4 原复现通过。同步 RUP/HiGHS 的其他空档另见 A7-4/A7-5，不能由上述三个外部进程正例覆盖。

### 3.2 A6-6 可选 solver 秒与全局 wall

临时 `unlimitwall.cpp` 保持公共 `Budget::solver_seconds=nullopt`，conflicts 0：

```bash
unlimitwall-bin D OUT unused
unlimitwall-bin D OUT 0.2 unused
```

| 配置 | 初次结果 | 小修后最终结果 |
|---|---|---|
| nullopt、无 wall、17 秒 solver | **17.0074 s，`closed=1`** | **17.0101 s，`closed=1`** |
| nullopt、wall 0.2 s、同一 17 秒 solver | **0.2008 s，Stage::Timeout** | **0.201003 s，Stage::Timeout** |

第一次 17 秒查询完成后终端为 `rup_checked` 且 `closed=1`，只走 early terminal；nullopt + wall 无提交。CLI `--seconds 0.5` rc 2，整数语义不变。`engine.cpp:302` 原样传递 optional，底层只在有值时创建本地每查询 deadline，符合公开契约。

## 4. 第六轮小补丁复核

| 项 | 本轮结果 |
|---|---|
| A6-1 tail 崩溃 | 原 2×2 自产 tail 例正常完成，rc 2 为预期 unclosed，无异常；产生 `0→1`、`1→2` 两条 screened tail 边 |
| A6-2 动态前驱 | solver 仅使首选路线无结论时，索引含 `0→1`，随后含 `1→2`，没有退回只用冻结的 `0→2`；新 cut 1 已成为 cut 2 前驱 |
| A6-3 early 独立预算 | `earlyslow` 每次睡 2 s，early 1 s、主 solver 30 s；总 **3.02 s**，early 1 s 停止后主终端约 2 s 闭合 |
| A6-5 小数秒 | SDK solver 0.5 s、conflicts 0、solver 睡 0.8 s；总 **1.00305 s，closed=0**，early 和主终端各 0.5 s |
| A6-7 refine 2/beam 28 | 内部默认 `run.hpp:56`、`run.cpp` refine beam 28 保持；另发现 CLI 覆盖值仍为 5，见 A7-2 并已修 |
| A6-7 endpoint 去重 | N3 `nodupe` 正常闭合；endpoint 为 `try0-14-15`，无重复前驱阻断 |
| A6-7 tail 顺序终端 | 强制 early 超时后，tie 的 cut-1 顺序仍为 `[]`、`[[6,1]]`，终端选空项 |
| A6-7 recovery abort 优先 | `run.cpp:1012-1017` 先 `abort_now()` 再接受 closed；慢写/到期复测均 Timeout 且无提交 |

## 5. 既有桶 2 回归

| 项 | 本轮证据 |
|---|---|
| #1 A | 恒零 2×2 仍 rc 2 unclosed；cut 1、0 均为 `counterexample_to_local_abstraction`，`closed_by_external_screen=false` |
| H1–H5 | golden/search/frontier/candidates/emit/diff 公共测试 23 项通过；CTest 10/10；空 beam、无结论路径及局部恒等式重放未出现误接纳 |
| N2 | base、plus 均 rc 0；base 经 `0→4→14`，plus 经 `0→2→14`，与 D15 结果一致 |
| N3 | base、plus、nodupe 均 rc 0，均经 `0→14→15`；普通和放宽区间可共存 |
| R2/F4 | `span5`、`detour` 全部原行保留/代回检查通过；17D、−17D、31D 单行不可表示，配 direct 后 scale 1；公共重放测试通过 |
| G4 | 修正后的 `chain8clean`：**40320 成功、0 漏解、0 错误**，`retained=1 steps=0`；旧 `chain8ok` 的 5040 计数来自已知“direct 位于末尾”探针断言，未当作产品错误 |
| G5 | `pred13` 零/四轮最终前驱均 **−2**；`order5` 均 **−1**；tie 保序如上 |
| G6 | 1.2 秒 solver + wall 0.5：**0.500998 s** deadline；PO0/PO1 terminal 慢写 300 ms + wall 100 ms：分别 **0.304489/0.303826 s** deadline，均无提交 |
| G7 | SDK conflicts 0/INT_MAX 闭合，4294967297/UINT64_MAX 请求错误；固定 frontier 显式或环境 4294967296/4294967297 均 rc 3；环境 123 + 显式 0 成功；carry 环境越界及显式 2147483648 均 rc 3 |

默认调度的实际证据也保持一致：三例 Lean 链中 U 在 cut 0 早闭合，signed-MAC 在 cut 3/offset 3 闭合，fixed 在 cut 4/offset 0 闭合，均没有多搜延迟末边；A、1×14、1×15 和 2×2 tail 探针实际覆盖第二遍、refine、recovery、近九列 tail。

## 6. 桶 2 新发现与小修

以下 HEAD 行号以 `c720121` 为准；小修后的新增行会顺延 1–2 行。

### A7-1 · 中 · Engine 静默忽略 `budget.jobs`（已小修）

**最小复现。** 使用自产 `order5` 包，让 solver 只对 `extend-2-cut13-2-via12-0` 返回无结论，公共 Engine 设置 `budget.jobs=2`、recovery 0。HEAD 的 edge 索引只有首选 `via12-0`，没有次选 `via12-1`；同一输入的 `ae-carry --jobs 2` 会实际尝试 `via12-1`。这直接证明 SDK 配置未生效，不需要损坏输入。该具体例随后仍可由 tail 闭合，但一般情形下首选 unclosed、次选可 screened 时会漏掉合法边。

**依据。** HEAD `cpp/src/engine.cpp:276-309` 构造 `CarrySearchInputs` 时没有传递 jobs，故一直使用 `detail/run.hpp:48` 的默认 1；`run.cpp:347-353` 只保留 `opts[:jobs]`。Python `carry_edges.py:559-567` 按调用方 jobs 保留回退前驱。

**补丁与复测。** `engine.cpp:304-305` 将公共 unsigned jobs 饱和窄化到 int 后赋给 `in.jobs`。同一 Engine 探针修复后 edge attempts 从 3 条变 4 条，新增 `extend-2-cut13-2-via12-1`，与 CLI 一致。

### A7-2 · 中/低 · CLI 默认 refine attempts 仍覆盖为 5（已小修）

**最小复现。** 合法 `wide/many`，solver `/bin/false`，recovery 0、samples 128，省略 `--refine-attempts`：

```text
HEAD: 5 ['try0-4-14','try1-3-14','try2-2-14','try3-1-14','try4-5-14']
```

这会执行第 3–5 个本不应在默认预算内执行的 work item，改变后续 tail/recovery 可用时间。

**依据。** 第六轮只把 `detail/run.hpp` 默认改为 2，但 HEAD `cpp/tools/ae_carry.cpp:34` 仍初始化为 5，并在 `:160` 无条件覆盖；Python `run_search.py:75,186-189` 默认 2。

**补丁与复测。** `ae_carry.cpp:34` 改为 2。同一命令修复后只执行 `['try0-4-14','try1-3-14']`；显式参数路径未改。

### A7-3 · 中 · 默认 conflicts 模式下外部 checker 只有 30 秒而非 600 秒（已小修）

**最小复现。** 合法 `po0`，默认 seconds 16、conflicts 5000000，外部 checker 在真实 `screen_rup.py` 前睡 31 秒；early 独立预算 1 秒以便只观察主终端：

```bash
ae-carry two --frontier po0/frontier --roster po0/candidates/candidate-roster.json \
  --solver /usr/bin/cadical --checker checkerslow31 \
  --early-terminal-seconds 1 --recovery-rounds 0 --jobs 1 --out OUT
```

HEAD 总 **31.00 s**，主 checker 在 30 秒被杀，最终 `unclosed`（rc 2）；修复后总 **32.02 s**（early 1 秒 + checker 31 秒），`terminal: screened`（rc 0）。CNF/LRAT 均由真实 CaDiCaL 正常生成，没有改证明。

**依据。** HEAD `search_edges.cpp:130-137` solver 已在 conflicts 模式使用 `hang_seconds=600`，但 `:170-177` checker 只用 `max(30,seconds)`；Python `carry_edges.py:343-347,373-380` 对 checker 同样采用 conflicts 模式的 600 秒挂起保护。

**补丁。** `search_edges.cpp:170-172`：`nconf>0` 时 checker 使用 `max(seconds,cfg.hang_seconds)`，无 conflicts 时保持 `max(30,seconds)`；nullopt 和全局 RunControl 语义不变。

### A7-4 · 高 · 默认进程内 RUP 回放仍越过全局硬截止（未修，当前阻断）

**最小复现。** 合法 `po0`，公共 Engine 保持默认空 checker（即项目内 RUP），wall 0.2 秒、recovery 0。链接包装器只在 `emit::screen_rup_check` 真正执行前睡 0.8 秒，随后调用真实检查器：

```text
0.803227s stage=timeout deadline during early terminal
```

返回比 wall 多约 0.6 秒。无 `stage-manifest.json`，所以没有迟到提交；但全局 wall 不是硬上限，cancel 也只能等整个同步回放结束。

**依据。** `cpp/src/search_edges.cpp:161-168` 只在 `read_file(proof)` / `emit::screen_rup_check` 前后 poll；`cpp/src/emit.cpp:313-384` 的完整 CNF/LRAT 读取和 RUP 回放没有控制回调。D15 的外部 solver/checker 进程轮询无法覆盖此默认路径。修复需把协作式取消/截止贯穿 RUP 回放，不是单行改动，本轮不强行小修。

### A7-5 · 高 · recovery bracket 的 HiGHS 拟合仍越过全局硬截止（未修，当前阻断）

**最小复现。** 自产 1×14 `wide/many` 合法停滞路径，公共 Engine recovery 4、wall 0.2 秒，solver `/bin/false`。链接包装器仅在真实 `Highs_run` 前睡 0.8 秒：

```text
slow Highs_run
0.859434s stage=timeout deadline during recovery
```

确实进入 recovery bracket 后才超时，总返回约 0.86 秒而非 0.2 秒；无提交。该包装只放大已有同步工作单元，未伪造拟合结果。

**依据。** `cpp/src/run.cpp:945-972` 调用前 poll 一次，随后同步执行 `candidates::find_bracket`；`cpp/src/candidates.cpp:1112-1156` 逐 cut/逐轮拟合无 RunControl，`:1207-1221` 的 HiGHS 只有迭代/节点限制，`:188-238` 的 `Highs_run` 同步等待。后续 `run.cpp:996-1003` 才再次传播停止。需要为 bracket 拟合增加可中断 deadline/cancel 传递或等效硬限制，本轮仅报告。

### 其他候选核验

静态提出的“辅助零行 + 相关规则过滤可能漏 span 解”候选已用具体三条桥和四条辅助零行实测：C++ 与 Python 都返回 `scale=1 steps=3`，**未复现，不列为缺陷**。未把仅静态、不确定的 refinement 同键集合顺序猜测列为发现。

## 7. Lean 最低要求

最终小修后重新执行三例 `scripts/run_cpp.py`，全部 rc 0：

| 用例 | `independently_audited` | `blocked` | `axiom_violations` | 审计定理/产物数 |
|---|---|---|---|---|
| U `irr-simple-1x1-b0` | true | `{}` | `[]` | `AffinityEngine.End2End.mult`，10 |
| signed-MAC `signed-mac-2x2-c2` | true | `{}` | `[]` | `AffinityEngine.End2End.mac`，29 |
| fixed `fixed-simple-4x3-a0-b5` | true | `{}` | `[]` | `AffinityEngine.End2End.mult`，28 |

本轮只确认生成脚本可编译、可独立审计，未深挖其他 Lean 语义。

## 8. 最终补丁与签核结论

```text
cpp/src/engine.cpp       | 传递并饱和窄化 Budget::jobs
cpp/src/search_edges.cpp | conflicts 模式下外部 checker 使用 hang_seconds
cpp/tools/ae_carry.cpp   | 默认 refine_attempts 5 -> 2
```

小修后单核构建、CTest **10/10**、公共单测、freeze **27/27**、D15 定向复现和三例 Lean 全部通过；三个小修均有前后对照。

**仅就桶 2：退回。** A7-4 和 A7-5 都能在完全合法、自产输入上使实际返回明显晚于调用方 wall 截止；它们不涉及任何桶 1 混用、损坏或身份问题。桶 1 性质另行标注且不计入本次阻断；即使不计桶 1，这两个硬截止空档也足以阻止 SIGNABLE。
