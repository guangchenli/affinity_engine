# M5 C++ 搜索链第六轮独立审计（仅桶 2）

**结论：退回。** 被审 `main` HEAD 为 `89ef1df1bc003d3855b15ebe7c701dac57a800e1`，含 D14 `cb56030`。D14 的 G4/G5/G7 和指定默认闭合点均通过，G6 的慢写与 0.5 秒终端正例也通过；但是 D14 新增的**首条成功 tail 边会在自产合法输入上因悬空引用崩溃**，早期终端独立预算没有限制实际查询，普通 edge 的全局截止时间也不是硬上限。它们全部只需桶 2 输入即可触发。

审计过程中用户追加了“对于比较小的问题，直接给出修复补丁”。因此本文同时记录 HEAD 缺陷和当前工作树中的最小修复。当前补丁修复了 tail 崩溃及动态前驱、early 控制源、SDK 小数秒、endpoint 去重、主终端并列顺序、recovery 截止优先级和 refine 默认参数；**普通 edge/refine 的全局截止贯穿及 `solver_seconds=nullopt` 仍未修复，所以补丁后的结论也仍是退回。**

2026-12-24。临时证据根目录为 `/tmp/opencode/m5audit6.xpwL80`，调试构建在 `/tmp/opencode/m5audit6-debug`。除 `cpp/src/run.cpp`、`cpp/src/engine.cpp`、`cpp/include/affinity_engine/detail/run.hpp` 中的上述小补丁和本文外，没有修改产品文件。冻结基线 `schemas/`、`tests/schema/validator.py`、`search/lean_build_graph.py` 无差异。

## 1. 范围与单核环境

只审查合法/自产输入上的算法健全性、默认调度、顺序与并列、截止时间和预算。没有构造换文件、改摘要、置空 `spec_sha256`、陈旧目录、异规格前沿、PO↔bit 错配等反例；**桶 1 性质的发现另行标注且一律不计入阻断，本文没有将其用于结论。** Lean 只检查生成脚本能否通过现有独立审计。

所有构建和运行均设置：

```bash
export AFFINITY_ENGINE_CPUS=1 CMAKE_BUILD_PARALLEL_LEVEL=1 CTEST_PARALLEL_LEVEL=1
export LEAN_NUM_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root
```

工具支持时另传 `--jobs 1 --cpus 1`；`nproc` 为 1，未更改亲和性。Release 配置使用 `-DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`。C++ 对照探针均从 `git show HEAD:...` 取被审源文件在临时目录编译，没有为对照而切换工作树。

## 2. 构建、测试与命令结果

| 命令/探针 | 结果 |
|---|---|
| `git rev-parse HEAD`；`git log --oneline -10` | HEAD 确为 `89ef1df...`，D14 为 `cb56030`；开始工作树干净 |
| `git diff --exit-code 4f06491 -- schemas tests/schema/validator.py search/lean_build_graph.py` | 0，冻结基线无差异 |
| 首次 `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release` | 配置失败：未提供数值 sysroot，缺 `M5_LAPACKE_LIBRARY`；随后显式加入 sysroot |
| `cmake ... -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root && cmake --build build -j1` | 0；完整 Release 构建成功 |
| `ctest --test-dir build -j1 --output-on-failure` | **10/10**，初次及补丁后最终复跑均通过 |
| `python3 scripts/freeze_inputs.py --check --out ...` | 0，F2 **27/27** |
| `python3 -m unittest tests.schema.test_cpp_engine_p5` | 0，**7/7 OK** |
| `python3 scripts/m5_i_chain_diff.py --out "$D/chain"` | 0；三例 frontier/roster 一致；signed-MAC 只有已知 `F` 限定写法证明文本差异 |
| `python3 scripts/m5_fix_audit_poc.py` | 1，报 `ae-audit, lean or the PacSat toolchain is not available`；不作为桶 2 失败依据，指定构建/CTest/Lean 另行实际通过 |
| `bash scripts/build_foundation.sh` 及 `--check` | 0 |
| 三个 `python3 scripts/run_cpp.py ... --jobs 1 --cpus 1`（脚本内置单作业参数及 Lean paths） | 全部 0；小补丁后又以新输出目录完整复跑，仍全部 0 |
| `cmake -S . -B /tmp/opencode/m5audit6-debug -DCMAKE_BUILD_TYPE=Debug ... && cmake --build ... --target ae-carry -j1` | 0；用于 tail 异常栈定位 |
| `git diff --check` | 0 |

临时脚本提取初期曾把第五轮的执行块误当生成块，因夹具不全而出现 `127`/缺失文件错误；这些调用没有形成任何测试证据，随后只运行下文列出的独立桶 2 探针。`pred13/order5/tie` 初次使用空 splice 目录也得到预期的输入错误，改用自动自产 front end 后取得下述有效结果。上述路径纠错不影响被审代码，也不用于规避任何失败。

## 3. D14 桶 2 落点逐项复核

### 3.1 默认调度

最终三例 `run_cpp.py` 的 C++ 证据为：

| 用例 | C++ 终端 | 已搜索边 | tail connect | 判定 |
|---|---|---|---:|---|
| `irr-simple-1x1-b0` | cut 0，`rup_checked` | 无 | 0 | 通过 |
| `signed-mac-2x2-c2` | **cut 3，offset 3**，`rup_checked` | cut 1、2、3；无 cut 4 末边 | 0 | 与 Python 提前闭合一致 |
| `fixed-simple-4x3-a0-b5` | **cut 4，offset 0**，`rup_checked` | cut 1、2、3、4；无 cut 5 末边 | 0 | 与 Python 提前闭合一致 |

`run.cpp:634-638` 首遍排除 `product_bit`，`760-797` 执行 early terminal，`799-823` 在需要时第二遍解除末边延迟并 refine，`823` 后构造 tail。固定三例证明延迟末边与早期终端生效，且没有误闭合。

第二遍、endpoint 和恢复由恒零 A、1×14、1×15 实际走到：A 有 `edges-final`、endpoint、tail 和恢复；1×14 经恢复补边 `0→4→14`；1×15 普通及放宽区间均经 `0→14→15` 闭合。近九列 tail 不再只是静态代码：自产 2×2 探针实际产生 `0→1`、`1→2` 两条 beam-24 tail 边。不过该探针同时暴露 A6-1/A6-2，故 **D14 的 tail 落点不能判通过**。

### 3.2 G4 消元与顺序

* `span5`：单条 `17D`、`−17D`、`31D` 均不可表示；`[17D,D]`、`[−17D,D]`、`[31D,D]` 全部 `fit=1 span=1 scale=1 steps=1`，反序也通过。`chain-last`、`chain-first` 都是两步 scale-1；`detour` 两种顺序也都是两步 scale-1。
* 修正旧探针中把“直接规则位于末尾”本身计错的断言后，原 7! 为 **5040 成功、0 漏解、0 残差/规则错误**。
* `chain8` 全排列为 **40320 成功、0 漏解、0 残差/步数错误**。每步均用整数代回检查，未观察到新消元引入误解。
* 位置：HEAD `cpp/src/search.cpp:564-588,592-631,641-719`。

### 3.3 G5 前驱顺序与 tie

* `pred13`：零轮和四轮均闭合，cut 13 前驱 offset **−2**；Python 同表也选 −2。
* `order5`：零轮和四轮均闭合，cut 13 前驱 offset **−1**；Python 同表也选 −1。
* 强制 early 超时以实际进入第二遍后，`tie` 的 C++ 两个 cut-1 状态按 `[]`、`[[6,1]]` 插入序排列，终端选空项；Python 同表顺序与选择一致。
* 位置：HEAD `cpp/src/run.cpp:321-355`。

### 3.4 G6 截止与慢写

* `late5` 把 terminal `result.json` 写盘延迟 300 ms，总 wall budget 100 ms；PO0、PO1 分别约 0.304、0.303 秒返回 `deadline during early terminal`，**两者均无 `stage-manifest.json`，即 `Stage::Timeout` 且不提交**。
* 1.2 秒慢求解器、SDK conflicts 0、wall 0.5 秒时约 **0.501343 秒**返回 deadline，无提交；没有旧 `max(1,int)` 超支。
* 这些指定 G6 原例通过，但早期独立预算和普通 edge 的新反例分别见 A6-3/A6-4。

### 3.5 G7 预算语义

* 公共 Engine：conflicts 0 和 2147483647 均闭合；4294967297、18446744073709551615 均返回 Request 错误。0 的调用没有 `-c`，即无限额。
* `ae-frontier` 固定 splice+repairs 路径：显式 4294967296、4294967297 均 rc 3；环境同值且显式 0 经 `ae-carry` 也均 rc 3；环境 123 配显式 0 的固定路径 rc 0；显式 2147483648 的 `ae-carry` rc 3。
* 结论：环境/显式/SDK 0 语义保持“SDK 0=无限额、CLI 0=按环境”，固定路径同样拒绝越界，无 int 回绕。

## 4. 既有桶 2 回归

| 项 | 本轮证据 |
|---|---|
| #1 A | 恒零 2×2 第 3 位仍为 `unclosed`，C++、同表 Python、Python 全流程均在 cut 1、0 得两条 `counterexample_to_local_abstraction`；cut 2/3 保持 width 1，未误收为 exact |
| H1 | 两个精确例 scale 1、2；`v8−v18` 保留原行、scale 1、零步、required={4,8} |
| H2 | `/bin/false` 无结论边返回 accepted=0；signed-MAC beam 0 仍正常闭合，无崩溃 |
| H3 | 合并状态顺序 `2,0,3`，桥 `a` 保留；Python 一致 |
| H4/H5 | 真假局部恒等式、规则重放、空 beam 和无结论路径均未被误接纳；原 golden/CTest 与扩展探针通过 |
| N2 | 1×14 `base`、`plus` 均 rc 0，实际恢复路线含 `0→4→14`；探列、bracket 和 endpoint 均执行 |
| N3 | 1×15 `base`、`plus`、`nodupe` 均 rc 0，普通/放宽单位区间可共存并经 `try0-14-15` 闭合 |
| R2/F4 | 两条/三条规则及 7! 重放通过；D14 新增的 8!、`detour` 也通过 |

## 5. 桶 2 新发现

下列行号均指**被审 HEAD `89ef1df`**。A6-1/A6-2 在同一 tail 探针中分层验证：先修崩溃后才观察到动态前驱差异，不能把修复后的正确结果倒填为 HEAD 结果。

### A6-1 · 阻断 · 首条成功 tail 边读取临时 JSON 的悬空成员并崩溃（已小修）

**最小复现。** 在临时目录用 `aigio.Builder` 自产 4-PI 2×2 AIG，自动运行 `ae-frontier` 和 `ae-discover`，随后：

```bash
ae-carry m22.aig --frontier frontier --roster candidates/candidate-roster.json \
  --solver /usr/bin/cadical --jobs 1 --out old \
  --recovery-rounds 0 --max-window 1 --exclude-cut 1 --refine-attempts 0
```

HEAD 对照二进制在第一条成功 tail 边后 rc 3，Release 为 `basic_string::_M_create` 或 `std::bad_alloc`。Debug + `gdb -batch -ex 'catch throw' -ex run -ex bt` 定位到 `run.cpp:749`，构造字符串时读到非法地址和巨大长度。修复后同一输入正常走完，不再异常；该负例最终正确保持 unclosed。

**依据。** `cpp/src/run.cpp:744-750` 对 `candidate.to_json().members()` 做范围循环；`members()` 返回临时 JSON 内部引用，临时对象没有存活到循环体。改成先保存 `const Json candidate_record = candidate.to_json()` 后，对象生命周期覆盖整个循环。

### A6-2 · 高 · tail 前驱快照丢失本轮新状态（已小修）

**最小复现。** 与 A6-1 共用输入，让 solver 仅对 `cut2-via0` 返回无结论，其他查询仍交给真实 CaDiCaL。只修生命周期的快照版先筛出 cut 1，随后只有 `(0→2, unclosed)`，verified 不含 cut 2；同一二进制源码再应用动态前驱补丁后得到：

```text
snapshot: (0→1, screened), (0→2, unclosed)
dynamic:  (0→1, screened), (1→2, screened)
dynamic verified: 0, tail/cut1-via0-0, tail/cut2-via1-0
```

这直接证明新筛出的 cut 1 在快照版中没有成为 cut 2 的候选前驱；solver 故障只用于让两条合法搜索路线产生可观察差异，不涉及输入混用或损坏。

**依据。** HEAD `cpp/src/run.cpp:680` 冻结 keys，`695-704` 只从冻结集合选前驱，`741-749` 成功状态只加入 `state_order`。Python `search/run_search.py:41-56` 每个 candidate 都从当前 `states` 选前驱并在成功后立即更新。补丁逐 candidate 遍历当前 `state_order`。

### A6-3 · 高 · early 独立预算不限制实际 solver 查询（已小修）

**最小复现。** 自产 1×1 `po0` 包，solver 包装器在每次 terminal 查询前 `sleep 2`，再 exec 真实 CaDiCaL：

```bash
ae-carry two --frontier po0/frontier --roster po0/candidates/candidate-roster.json \
  --solver earlyslow --jobs 1 --out earlybug --recovery-rounds 0 \
  --seconds 30 --early-terminal-seconds 1
```

HEAD 总耗时 **4.022858515 秒**，两个查询各完整运行约 2 秒。early 的 1 秒预算只在查询返回后被发现。小补丁后总耗时 **3.015543399 秒**，第一次查询约 1 秒被杀，第二次主终端正常 2 秒完成。

**依据。** `cpp/src/run.cpp:572-581` 收到 `ctl` 却读取外层 `control.remaining_seconds`；早期预算只安装在 `765-780` 的 `early` 中。改为读取 `ctl.remaining_seconds`，同时已有 `query_solver.hang_seconds=query_seconds` 使默认 conflicts>0 路径也受硬上限。

### A6-4 · 高 · 普通 edge/refine 不执行全局硬截止（未修，当前退回项）

**最小复现。** 自产 `order5` 的合法 frontier/roster，Engine 配置 `solver_seconds=30`、`conflicts=0`、`wall_seconds=0.2`；solver 仅对路径含 `/edges/` 的查询先睡 0.8 秒。实测：

```text
edgewall 0.807106s deadline during edge search
```

即 0.2 秒 wall 被单条边拖到约 0.8 秒才返回 Timeout。迟到结果未提交，但硬截止和资源消耗语义错误。

**依据。** `cpp/src/run.cpp:369-380` 只在 `run_edge` 前后 poll，调用仍传原始 `in.seconds`；`719-729` tail 相同；`408-431,815-821` refine 更使用 `max(60,in.seconds)`，且没有 RunControl。`cpp/src/search_edges.cpp:353-364` 和 `cpp/src/search_refine.cpp:246-257` 在各自工作单元内继续查询。修复需要把绝对截止/取消贯穿 `run_edge` 的多查询及 refine 全流程，不能只改终端的一处比较。

### A6-5 · 中 · SDK 小数 solver 秒被截成整数（已小修）

**最小复现。** 合法 `po0`，`solver_seconds=0.5`、conflicts 0，无全局 wall，solver 睡 0.8 秒。HEAD 对照约 **0.00149038 秒**即 `closed=0`，因为 0.5 被转成 0；小补丁后 early 和主终端各获得 0.5 秒，约 **1.00274 秒**后正常 `closed=0`。

**依据。** HEAD `cpp/src/engine.cpp:302` `static_cast<int>`，`cpp/include/affinity_engine/detail/run.hpp:32` 也为 int。补丁将内部 seconds 改为 double，CLI 的整数解析不变。

### A6-6 · 中 · SDK `solver_seconds=nullopt` 的“不限时”仍被替换为 16 秒（未修，当前退回项）

**最小复现。** 合法 `po0`，保持 `Budget{}` 默认 `solver_seconds=nullopt`，仅设 conflicts 0；solver 睡 17 秒再执行真实 CaDiCaL。实测约 **32.0031 秒**后 `closed=0`：early 和主终端各在 16 秒被杀。按公开契约，不限时时第一次 17 秒查询应能完成。

**依据。** `cpp/include/affinity_engine/types.hpp:72-78` 明确 nullopt 为 no per-query limit；HEAD 及当前 `cpp/src/engine.cpp:302` 仍用 `:16`。该修复需要可选时限贯穿进程超时实现，未混入小数秒小补丁。

### A6-7 · 中/低 · 默认参数、重复状态与截止优先级（均已小修）

静态对照另确认并修复：

* HEAD `detail/run.hpp:44` 默认 refine attempts 5、`run.cpp:419` 继承 edge beam 16；Python 主驱动 `search/run_search.py:75,186-189` 为 attempts 2、`search/carry_refine.py:210` 默认 beam 28。最小配置差分即默认调用无需异常输入；补丁改为 2/28。
* HEAD `run.cpp:649-669` 对多个 screened endpoint 的同一 `dst` 重复 push，重复前驱可占满 `opts[:2]`；Python `run_search.py:34-40` 按 dict key 去重。补丁增加 `endpoint_seen`。
* HEAD `run.cpp:827-831` 主终端按直接边→tail→endpoint 重排，Python 直接读取 tail 的直接边→endpoint→tail 顺序；同 cut 稳定排序和前三候选窗口可能不同。补丁直接按 tail index 构造 states。
* HEAD `run.cpp:1001-1006` recovery 在 `run_terminal_on` 已记录 abort 时仍先接受 closed；主终端和 Engine 虽有额外防线，直接 driver outcome 语义不一致。补丁先 `abort_now()` 再接受 closed。最小触发是最终 receipt 写后 RunControl 到期的 recovery 终端，与 G6 慢写同类。

这些局部项没有单独作为当前退回的必要条件；A6-4 和 A6-6 足以维持退回。

## 6. 当前小补丁

```text
cpp/include/affinity_engine/detail/run.hpp | seconds: double；refine_attempts=2
cpp/src/engine.cpp                         | 不再把小数 solver_seconds 转成 int
cpp/src/run.cpp                            | refine beam 28；early 使用 ctl；endpoint 去重；
                                           | tail 动态前驱及 JSON 生命周期；tail 顺序用于终端；
                                           | recovery 先处理 abort
```

补丁后完整 Release 单核构建及 CTest **10/10**、公共单测 **7/7**、freeze **27/27** 全部通过。`git diff --check` 为 0。tail、early、小数秒均做了 HEAD 对照/补丁后实测，不是仅凭静态推断宣称修复。

## 7. Lean 最低要求

最终补丁后重新执行三例 `scripts/run_cpp.py`，全部 rc 0：

| 用例 | `independently_audited` | `blocked` | `axiom_violations` | 审计定理/产物数 |
|---|---|---|---|---|
| U `irr-simple-1x1-b0` | true | false | `[]` | `AffinityEngine.End2End.mult`，10 |
| signed-MAC `signed-mac-2x2-c2` | true | false | `[]` | `AffinityEngine.End2End.mac`，29 |
| fixed `fixed-simple-4x3-a0-b5` | true | false | `[]` | `AffinityEngine.End2End.mult`，28 |

产物数较第五轮减少与 D14 提前闭合、少一条末边一致。未观察到错误 Lean 定理通过审计；本轮不深挖其他 Lean 语义。

## 8. 签核结论

**仅就桶 2：退回。** HEAD 至少有首条成功 tail 边崩溃（A6-1）、tail 新前驱丢失（A6-2）、early 独立预算失效（A6-3）、普通 edge 全局超时（A6-4）、小数秒截断（A6-5）和 nullopt 违约（A6-6）。用户要求的小修复已经落地并通过复测，但 A6-4 需要跨工作单元传递绝对截止，A6-6 需要真正实现可选的无每查询时限；在这两项解决前不能 SIGNABLE。

桶 1 的 provenance、混用/损坏/陈旧输入和身份绑定问题**另行标注且不计入本次阻断**；以上结论完全不依赖这些问题。
