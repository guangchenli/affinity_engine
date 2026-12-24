# M5 line D16 — 桶 2 A7-4/A7-5 修复报告

基线为 `c28e25f`（包含审计对象 `c720121`、D15 和第七轮三处小补丁）。
本线只修 `docs/M5-cpp-search-audit7-report.md` §6 的 **A7-4/A7-5**，不做桶 1。
`schemas/`、`tests/schema/validator.py`、`search/lean_build_graph.py` 和冻结清单均未修改。

全程使用 `AFFINITY_ENGINE_CPUS=1`、构建/CTest `-j1`；工具使用 `--jobs 1 --cpus 1`，
并设置 `OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1`。未改亲和性。
受控 helper 工作期间父进程只轮询等待，不并行搜索或提交。

## 1. A7-4 · 默认项目内 RUP 回放的全局硬截止

### 落点

- `cpp/src/search_edges.cpp:34-104,233-247`
  - LRAT 改为分块读取，每块前后检查 `RunControl`。
  - 默认项目内 RUP 在控制源有效时由受控 helper 子进程执行；helper 覆盖 **LRAT 读取、
    CNF/LRAT 解析和完整 RUP 回放**。父进程以约 1 ms 粒度 poll cancel/绝对截止，停止时
    `SIGKILL` 并 reap；无控制源的 CLI 仍走原同步路径。
  - 保留原两参数 `emit::screen_rup_check` 调用，未绕过审计的链接包装点。父进程只接受
    正常返回且 post-poll 仍成功的结果；迟到成功被丢弃，proof 删除和 screened 标记仍由
    父路径控制。取消/截止分别通过 `stop_code=1/2` 向上传播。
- `cpp/src/emit.cpp:289-430`、`cpp/include/affinity_engine/detail/emit.hpp`
  - 增加调用局部 `RupControlScope`；CNF 行/字面量、LRAT 行/token、删除、逐 hint 和
    RUP 单元传播循环周期检查控制源，停止时抛出内部 `RupCheckStopped`。
  - 无 scope 的 `ae-emit`/fuzz 调用语义不变。
- `cpp/src/run.cpp:31-52`、`cpp/include/affinity_engine/detail/run.hpp`
  - 共享 `wait_controlled_child`：统一 wait/poll/kill/reap 和 stop code。

### 原探针前后对照

使用未改变的 `rupwall.cpp`：真实 `screen_rup_check` 前睡 0.8 秒，合法 `po0`，默认空
checker，Engine wall 0.2 秒、recovery 0。

```bash
D=/tmp/opencode/m5audit7 M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root \
  bash /tmp/opencode/m5audit6.xpwL80/compile rupwall \
  -Wl,--wrap=_ZN15affinity_engine6detail4emit16screen_rup_checkERKNSt10filesystem7__cxx114pathESt17basic_string_viewIcSt11char_traitsIcEE
/tmp/opencode/m5audit7/rupwall-bin OUT
```

| 版本 | 实测 | 提交 |
|---|---|---|
| 修复前 | **0.809490 s**，`stage=timeout deadline during early terminal` | 无 `stage-manifest.json` |
| 修复后最终复跑 | **0.201299 s**，同一 Timeout 原因 | 无 `stage-manifest.json` |

正对照 A6-6 的默认项目内 RUP 正常成功路径也实际通过：17 秒 solver 后
`17.0088 s closed=1`，terminal 为 `rup_checked`，并正常提交。

## 2. A7-5 · recovery bracket/HiGHS 的全局硬截止

### 落点

- `cpp/include/affinity_engine/detail/candidates.hpp`、`cpp/src/run.cpp:983-1006`
  - `BracketConfig` 持有同步调用期间有效的非 owning `RunControl*`；`find_bracket`
    额外返回 `stop_code`。recovery 在处理 records、写 roster、run_edges 或 terminal 前
    先传播停止，部分拟合不会被采纳。
- `cpp/src/candidates.cpp:1161-1471`
  - 数据生成、逐 cut、OMP 轮、矩阵装配、每次求解前后、训练/验证误差和 stress 行生成
    均周期 poll；停止立即返回并丢弃部分 records。
- `cpp/src/candidates.cpp:196-407`
  - 带控制源的 recovery HiGHS 求解由受控 helper 子进程执行，父进程沿用共享
    wait/poll/kill/reap 硬边界。因此即使包装器在真实 `Highs_run` 前阻塞，也能按全局 wall
    中止；未使用会引入时钟依赖的 HiGHS `time_limit`。
  - 子进程通过匿名 `tmpfile` 返回定长状态头和 double 解向量；父进程检查短读写、长度和
    EOF，并在接受解向量前后 poll。迟到解不会进入 fit。
  - candidate discovery 的 null control 路径仍直接调用原 HiGHS 实现，固定 seed、节点和
    迭代预算不变，freeze/golden 结果不变。

### 原探针前后对照与正对照

使用未改变的 `bracketwall.cpp`：真实 `Highs_run` 前睡 0.8 秒，自产合法 1×14
`wide/many` 停滞路径，Engine recovery 4、wall 0.2 秒、solver `/bin/false`。

```bash
D=/tmp/opencode/m5audit7 M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root \
  bash /tmp/opencode/m5audit6.xpwL80/compile bracketwall -Wl,--wrap=Highs_run
/tmp/opencode/m5audit7/bracketwall-bin OUT
```

| 版本 | 实测 | 提交 |
|---|---|---|
| 修复前 | **0.860786 s**，`stage=timeout deadline during recovery` | 无 `stage-manifest.json` |
| 修复后最终复跑 | **0.201506 s**，同一 Timeout 原因；日志确有 `slow Highs_run` | 无 `stage-manifest.json` |

正对照使用同一输入和公共 Engine、wall 5 秒：`0.12 s` 正常返回 `closed=false` 并提交
unclosed stage；`recovery-roster.json` 含 bracket 结果，证明正常 HiGHS 解向量确实经 helper
返回并被拟合消费，而不是只会强制超时。

## 3. 回归门命令与结果

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root
cmake --build build -j1
ctest --test-dir build -j1 --output-on-failure
python3 -m unittest tests.schema.test_cpp_engine_p5
python3 -m unittest \
  tests.schema.test_cpp_search_golden tests.schema.test_cpp_frontier_golden \
  tests.schema.test_cpp_candidates_golden tests.schema.test_cpp_emit \
  tests.schema.test_python_cpp_diff
python3 scripts/freeze_inputs.py --check --out /tmp/opencode/m5d16-final-public.QiBUex/freeze
python3 scripts/m5_i_chain_diff.py --out /tmp/opencode/m5d16-final-public.QiBUex/chain
```

| 门 | 结果 |
|---|---|
| Release 单核构建 | rc 0；仅既存 `ae_frontier.cpp` nodiscard 警告 |
| CTest | **10/10** |
| `test_cpp_engine_p5` | **7/7 OK** |
| search/frontier/candidates/emit/diff | **23 tests OK**，9 个既存 skip |
| freeze `--check --out` | **F2 27/27**，清单无差异 |
| `git diff --check` | rc 0 |
| 冻结文件差异 | `schemas/`、validator、Lean build graph 均无差异 |

定向 A7 探针沿用 `/tmp` 中的审计源码，没有增加 CTest 数量；其编译、运行和 JSON/文件系统
断言均已实际执行。

## 4. 既有桶 2 回归

以下均用当前静态库重编译相关探针或使用当前 `build/cpp` 工具，单核顺序执行。

| 项 | 命令/探针与结果 |
|---|---|
| A7-1 | `jobs-bin … failpreferred`：Engine jobs=2 实际有四条 edge attempts，包含 `via12-0` 和次选 `via12-1`，最终 closed=1 |
| A7-2 | `ae-carry wide/many` 省略 refine 参数：仅 `try0-4-14`、`try1-3-14` 两项；内部 beam 28 未改 |
| A7-3 | 当前树 `screen_rup.py` 前睡 31 秒：**32.02 s，terminal screened**；600 秒 conflicts 模式语义保持 |
| A6-4 | `edgewall-bin`：**0.200817 s**，`deadline during edge search`，无提交 |
| A6-6 | `unlimitwall-bin`：nullopt **17.0088 s closed=1**；同 solver + wall **0.200919 s Timeout**，后者无提交 |
| A6-1/A6-2 | `tailcase2/tailfail0`：正常 unclosed、无崩溃； screened tail 为 `cut1-via0-0`、`cut2-via1-0`，新 cut 1 是 cut 2 前驱 |
| A6-3 | `earlyslow`：总 **3.01 s**，主 terminal screened，early 独立预算保持 |
| A6-5 | `fraction-bin`：**1.00289 s closed=0**，early/main 各 0.5 秒，正常 unclosed 提交 |
| A6-7 | refine 2/beam 28、N3 nodupe、tie 顺序保持；A7-5 原探针实际验证 recovery abort 优先、无提交 |
| #1 A | 恒零 2×2 仍 rc 2 unclosed；cut 1、0 均为 `counterexample_to_local_abstraction`，未误接纳 |
| H1–H5 | CTest 10/10、公共 23 tests OK；未改相关接受逻辑 |
| N2 | base `0→4→14`，plus `0→2→14`，均 `rup_checked` |
| N3 | base/plus/nodupe 均 `0→14→15`，均 `rup_checked` |
| R2/F4 | `perm6` **5040/0/0**；`span5`、`detour` 原行保留、代回和 direct 配对的断言全过 |
| G4 | `chain8clean`：**40320 成功、0 漏解、0 错误**；`retained=1 steps=0` |
| G5 | `pred13` 0/4 轮前驱均 **−2**；`order5` 均 **−1**；tie 为 `[]`、`[[6,1]]` 且选择空项 |
| G6 | 1.2 秒 solver + wall 0.5：**0.500443 s** deadline；PO0/PO1 慢写：**0.305927/0.307442 s** deadline，均无提交 |
| G7 | SDK 0/INT_MAX closed=1，4294967297/UINT64_MAX 请求错误；frontier/carry 的显式与环境越界均 rc 3，环境 123 + 显式 0 成功 |

## 5. 链差分与真实 Lean/AEAudit

最终 `m5_i_chain_diff.py` 三例 frontier/roster 全一致；U 和 fixed 的 proof 全一致。
signed-MAC 仍只有 D15 已记录的 `End2End.lean` 中 `F` /
`AffinityEngine.FreshWord.F` 限定写法文本差异，不是 D16 新增差异。

真实 PacSat/AEAudit：

```bash
export PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain
bash scripts/build_foundation.sh
bash scripts/build_foundation.sh --check
# 每例传入 lean-foundation、PacSat 及 toolchain/.lake/packages 的 --lean-path：
python3 scripts/run_cpp.py RAW --records "tests/fixtures/m5i/$case" \
  --out "/tmp/opencode/m5d16-final-lean.tAZ1rI/$case" \
  --solver /usr/bin/cadical --seconds 16 --conflicts 5000000 "${paths[@]}"
```

三例均 rc 0：

| case | `independently_audited` | `axiom_violations` | audit theorem |
|---|---|---|---|
| `irr-simple-1x1-b0` | true | `[]` | `AffinityEngine.End2End.mult` |
| `signed-mac-2x2-c2` | true | `[]` | `AffinityEngine.End2End.mac` |
| `fixed-simple-4x3-a0-b5` | true | `[]` | `AffinityEngine.End2End.mult` |

## 6. 诚实说明与未完成项

- A7-4/A7-5 产品修复和指定回归均已完成；桶 1 按要求未处理。
- A7-3 首次复跑时，旧审计包装器硬编码了已删除的 `m5-search-audit7-kimi` 工作树，
  因而 `rup_rejected`；没有把它记为通过。换成仅修改该绝对路径、仍睡 31 秒的当前树包装器后，
  最终结果为上述 **32.02 s screened**。
- 受控 helper 与项目现有外部 solver/checker 一样依赖 POSIX `fork/waitpid`。本线验证范围是
  任务指定的单核同步 Engine 路径；未声称支持多线程宿主中 fork 后继续运行复杂 C++ 的通用场景。
- signed-MAC 的上述既存 proof 文本差异保留并明确披露；独立 Lean/AEAudit 三例均实际通过。
