# M5 C++ 搜索链第八轮独立审计（仅桶 2）

**结论：SIGNABLE（仅桶 2）。** 所审 `main` HEAD 为 `979d308d7d0478d6b2a27c3c665b46b123331f81`，含 D16 `1140b68` 和第七轮 kimi 小补丁。D16 的 A7-4/A7-5 原最小复现均按约 0.2 秒硬截止返回且无提交，HiGHS 正对照也实际返回了正确、与直接运行完全一致的拟合结果。第七轮小修、第六轮修复及指定既有桶 2 回归全部保持。单核 CTest **10/10**，三例生成脚本均 `independently_audited=true`。

本轮没有发现新的、可在合法/自产输入上复现的桶 2 缺陷，因此没有修改产品代码，也没有小修补丁。**桶 1 性质另行标注且一律不计入本次阻断；本结论完全不依赖桶 1。**

2026-12-24。证据根目录为 `/tmp/opencode/m5audit8`，自产输入和探针源沿用 `/tmp/opencode/m5audit6.xpwL80`、`/tmp/opencode/m5audit7`，但所有当前静态库探针均重新编译，未拿旧二进制充当本轮结果。冻结基线 `schemas/`、`tests/schema/validator.py`、`search/lean_build_graph.py` 未修改。

## 1. 范围与单核环境

只审计合法/自产输入上的：算法健全性；默认调度完整性（延迟末边、早期终端、第二遍、近九列 tail）；顺序与并列；截止时间与预算（进程内 RUP、recovery bracket/HiGHS、外部 solver/checker）。没有构造混用、损坏、陈旧输入或 PO↔bit/身份错配反例。solver/checker/RUP/HiGHS 包装器只增加合法工作单元的延迟，或让一条合法路线无结论，用于观察调度和时序。

所有构建和运行均设置：

```bash
export AFFINITY_ENGINE_CPUS=1 CMAKE_BUILD_PARALLEL_LEVEL=1 CTEST_PARALLEL_LEVEL=1
export LEAN_NUM_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
```

构建使用 `cmake --build build -j1`，CTest 使用 `ctest -j1`，`run_cpp.py` 内部固定 `--jobs 1 --cpus 1`；其余工具显式使用 `--jobs 1`，支持的另加 `--cpus 1`。未改亲和性。数值依赖为 `-DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`。

## 2. HEAD、构建与公共回归

| 命令 | 结果 |
|---|---|
| `git status --short --branch`; `git log --oneline -10`; `git rev-parse HEAD` | 开始工作树干净；HEAD 确为 `979d308d...`，D16 为 `1140b68`，第七轮为 `1ea6fb3` |
| `git diff --exit-code c28e25f -- schemas tests/schema/validator.py search/lean_build_graph.py` | 0，冻结基线无差异 |
| `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root` | 0 |
| `cmake --build build -j1` | 0；仅既有 `ae_frontier.cpp` nodiscard 警告 |
| `ctest --test-dir build -j1 --output-on-failure` | **10/10**，总 0.25 秒 |
| `python3 -m unittest tests.schema.test_cpp_engine_p5` | **7/7 OK** |
| `python3 -m unittest tests.schema.test_cpp_search_golden tests.schema.test_cpp_frontier_golden tests.schema.test_cpp_candidates_golden tests.schema.test_cpp_emit tests.schema.test_python_cpp_diff` | **23 tests OK，9 个既存 skip** |
| `python3 scripts/freeze_inputs.py --check --out /tmp/opencode/m5audit8/freeze` | **F2 27/27** |
| `python3 scripts/m5_i_chain_diff.py --out /tmp/opencode/m5audit8/chain-diff` | 三例 frontier/roster 一致；U/fixed proof 一致，signed-MAC 仅既有 `End2End.lean` 的 `F` 限定写法文本差异 |
| `bash scripts/build_foundation.sh`; `bash scripts/build_foundation.sh --check` | 均 0；只有既存 Lean linter/公理打印 |
| `git diff --check` | 0 |

首次 freeze 命令在证据根目录尚未创建时得到 `FileNotFoundError`；先 `mkdir -p /tmp/opencode/m5audit8` 后完整重跑得到上述 27/27。两次探针编译串联曾因临时源码路径/`unlimitwall` 缺少占位参数而提前停止，均随后用正确路径和参数独立重跑；这些 harness 调用错误没有作为产品通过或失败证据。

## 3. D16：A7-4/A7-5 逐项复核

### 3.1 A7-4 默认进程内 RUP 的硬截止

重新用当前 `build/cpp/libaffinity_engine.a` 编译未改变的 `rupwall.cpp` 和链接包装。合法 `po0`，Engine 默认空 checker、wall 0.2、recovery 0，真实 `emit::screen_rup_check` 前睡 0.8 秒：

```bash
D=/tmp/opencode/m5audit7 M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root \
  bash /tmp/opencode/m5audit6.xpwL80/compile rupwall \
  -Wl,--wrap=_ZN15affinity_engine6detail4emit16screen_rup_checkERKNSt10filesystem7__cxx114pathESt17basic_string_viewIcSt11char_traitsIcEE
/tmp/opencode/m5audit7/rupwall-bin /tmp/opencode/m5audit8/rupwall
```

结果：**0.200820 秒，`stage=timeout deadline during early terminal`**；`search/stage-manifest.json` 不存在。不是 0.8 秒，也没有迟到提交。

实现复核：`cpp/src/search_edges.cpp:34-95,233-245` 分块读 proof，并在控制源有效时用受控 helper 覆盖读取、解析和回放；`cpp/src/emit.cpp:289-430` 在 CNF/LRAT 和 RUP 循环中协作 poll；`cpp/src/run.cpp:31-52` 的父进程 wait/poll/kill/reap 保持硬边界。A6-6 的 17 秒正常 RUP 路径也成功，不是把所有 RUP 都变成超时。

### 3.2 A7-5 recovery bracket/HiGHS 硬截止及正对照

自产 1×14 `wide/many` 合法停滞路径，Engine recovery 4、wall 0.2、solver `/bin/false`，真实 `Highs_run` 前睡 0.8 秒：

```bash
D=/tmp/opencode/m5audit8 M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root \
  bash /tmp/opencode/m5audit6.xpwL80/compile bracketwall -Wl,--wrap=Highs_run
/tmp/opencode/m5audit8/bracketwall-bin /tmp/opencode/m5audit8/bracketwall 0.2
/tmp/opencode/m5audit8/bracketwall-bin /tmp/opencode/m5audit8/bracketwide 5
```

| 配置 | 实测 | 提交/结果 |
|---|---|---|
| wall 0.2，慢 `Highs_run` | 日志确有 `slow Highs_run`；**0.201612 秒，`stage=timeout deadline during recovery`** | 无 `search/stage-manifest.json` |
| wall 5，同一包装、同一输入 | **0.921520 秒，`closed=0`** | 正常提交 unclosed；recovery roster 有 14 条 bracket 区间 |

另编译不含延迟包装的直接 Engine 正对照，wall 5：**0.118544 秒，`closed=0`**。包装版与直接版的 `recovery-roster.json` 逐 JSON 值比较 **完全相等**，因此 helper 的定长状态头、double 解向量和消费路径确实正常返回并产生相同拟合结果，不是只会超时。

实现复核：`cpp/src/candidates.cpp:196-395` 隔离同步 HiGHS 并通过匿名 `tmpfile` 返回解；`:1161-1471` 在 bracket 各阶段 poll；`cpp/src/run.cpp:983-1006` 在接受 records、写 roster、搜边和终端前传播停止。

## 4. 第七轮小修与第六轮修复复核

### 4.1 A7-1/A7-2/A7-3

| 项 | 命令/复现 | 本轮结果 |
|---|---|---|
| A7-1 Engine `budget.jobs` | 当前库重编 `jobs.cpp`，`budget.jobs=2`，solver 仅令首选 `extend-2-cut13-2-via12-0` 无结论 | `closed=1`；4 条 attempts，含首选和次选 `via12-1`，与第七轮修复一致 |
| A7-2 CLI refine 默认 2 | `ae-carry wide/a.aig ... --roster wide/many --solver /bin/false --recovery-rounds 0 --refine-samples 128 --jobs 1`，省略 `--refine-attempts` | rc 2 unclosed；endpoint 仅 `try0-4-14`、`try1-3-14` 两项，无第 3–5 项 |
| A7-3 conflicts 模式 checker 600s | 合法 `po0`，真实 checker 前睡 31 秒，early 1 秒，recovery 0 | **32.03 秒，rc 0，terminal screened**；不再在 30 秒被杀 |

### 4.2 A6-4/A6-6 及其他 A6 项

当前静态库重编 `edgewall.cpp`、`wallpath.cpp`、`unlimitwall.cpp`：

```text
edgewall:       0.201338s deadline during edge search
refine-timeout: 0.201029s deadline during refinement
tailwall:       2.001630s deadline during tail search
nullopt:        17.008900s closed=1
nullopt+wall:   0.200431s deadline during early terminal
```

前三项 wall 分别 0.2/0.2/2 秒；均有真实慢工作单元覆盖，且全部无 `search/stage-manifest.json`。nullopt 17 秒查询正常闭合，wall 0.2 版本无提交。CLI 仍只接受整数秒，公共 SDK 小数/optional 语义未改。

| 项 | 本轮结果 |
|---|---|
| A6-1 tail 生命周期 | 自产 2×2 tail 探针正常走完，rc 2 为预期 unclosed，无异常 |
| A6-2 动态前驱 | tail 为 screened `0→1` (`cut1-via0-0`)、`1→2` (`cut2-via1-0`)，新 cut 1 已作为 cut 2 前驱 |
| A6-3 early 独立预算 | 每次 terminal solver 睡 2 秒、early 1 秒、主 30 秒：总 **3.01 秒，screened** |
| A6-5 小数秒 | SDK solver 0.5、conflicts 0、solver 睡 0.8：**1.00321 秒，closed=0**，early/main 各 0.5 秒 |
| A6-7 默认 refine/beam | CLI 默认 2 如上；内部 beam 28 未改，公共 golden 通过 |
| A6-7 endpoint 去重 | N3 nodupe 正常 `rup_checked`，`try0-14-15`，无重复前驱阻断 |
| A6-7 tail 顺序终端 | 强制 early 超时后，tie cut-1 顺序为 `[]`、`[[6,1]]`，终端选空项 |
| A6-7 recovery abort 优先 | A7-5 原复现实际进入 recovery 后 Timeout，无提交 |

## 5. 指定既有桶 2 回归

| 项 | 本轮证据 |
|---|---|
| #1 A 拒绝 | 恒零 2×2 rc 2 unclosed；cut 1、0 均为 `counterexample_to_local_abstraction`，`closed_by_external_screen=false` |
| H1–H5 | CTest 10/10、公共 23 项通过；空 beam、无结论路径、真假局部恒等式及规则重放未出现误接纳 |
| N2 | base/plus 均 rc 0；恢复后 screened 路线分别经 `0→4→14`、`0→2→14` |
| N3 | base/plus/nodupe 均 rc 0；均经 `0→14→15`，普通和放宽区间可共存 |
| R2/F4 | 当前库重编 `span5`、`detour`：17D、−17D、31D 单行不可表示，配 direct 后 scale 1；chain/detour 两种顺序均通过，原行保留和整数代回断言全过 |
| G4 | 当前库重编 `chain8clean`：**40320 成功、0 漏解、0 错误**；`retained=1 steps=0` |
| G5 | `pred13` 0/4 轮最终前驱均 **−2**；`order5` 均 **−1**；tie 强制第二遍后保序并选空项 |
| G6 | 1.2 秒 solver + wall 0.5：**0.501047 秒** deadline；PO0/PO1 慢写 300 ms + wall 100 ms：分别 **0.306079/0.303828 秒** deadline；三者均无提交 |
| G7 | SDK conflicts 0/INT_MAX 闭合，4294967297/UINT64_MAX 请求错误；frontier 显式或环境越界均 rc 3；carry 环境越界/显式 2147483648 均 rc 3；环境 123 + 显式 0 成功 |

默认调度也由三例完整 Lean 链实际覆盖：U 在 cut 0 早闭合；signed-MAC 在 cut 3/offset 3 闭合；fixed 在 cut 4/offset 0 闭合，均没有多搜延迟末边。A、1×14、1×15 和 2×2 tail 探针实际覆盖第二遍、refine、recovery 与近九列 tail。

## 6. 桶 2 新 bug 搜索

本轮静态审阅了 `run.cpp` 的 pass1/early/pass2/refine/tail/recovery 顺序和预算传播，`search.cpp` 消元与并列规则，`search_edges.cpp` 外部进程及默认 RUP，`candidates.cpp` bracket/HiGHS 数据传输，并与 Python 参考路径对照。重点检查了：早期独立预算与全局 wall 的 min 语义、停止后的 records/receipt 接受、动态前驱、tail 稳定顺序、jobs 饱和窄化、外部 checker 时限、fork helper 正常/停止/迟到结果及解向量 EOF/长度检查。

**未发现新的、可在合法/自产输入上确认的实现 bug。** 未把 `--exclude-cut` 的 C++ 持久排除语义误报为 Python 默认末边延迟：D14 已明确第二遍复用 `in.exclude_cuts`，Python 默认驱动只内部推迟 `product_bit`，二者不是同一开关。未把多线程宿主中 fork 的通用限制作为本轮单线程同步 Engine 阻断，D16 已明确披露该边界。

没有产品小修，故无补丁复测项。

## 7. Lean 最低要求

三例均通过完整 `scripts/run_cpp.py` 和独立 `ae-audit`，不是仅检查脚本可运行。每例传入 `lean-foundation`、PacSat `.lake/build/lib/lean` 以及全部 package 的 build lib 作为 `--lean-path`，命令形如：

```bash
python3 scripts/run_cpp.py RAW --records tests/fixtures/m5i/CASE \
  --out /tmp/opencode/m5audit8/lean-CASE --solver /usr/bin/cadical \
  --seconds 16 --conflicts 5000000 "${paths[@]}"
```

| 用例 | raw | `independently_audited` | `blocked` | `axiom_violations` | 审计定理/产物数 |
|---|---|---|---|---|---|
| U `irr-simple-1x1-b0` | `examples/unsigned_irregular_shape/simple-1x1.aig` | **true** | `{}` | `[]` | `AffinityEngine.End2End.mult`，10 |
| signed-MAC `signed-mac-2x2-c2` | `examples/signed_mac/signed-mac-2x2-c2.aig` | **true** | `{}` | `[]` | `AffinityEngine.End2End.mac`，29 |
| fixed `fixed-simple-4x3-a0-b5` | `examples/fixed_bits/and-4x3-a0fixed.aig` | **true** | `{}` | `[]` | `AffinityEngine.End2End.mult`，28 |

首次 U 调用误用了不存在的 raw 路径，第二次仅设置环境 `LEAN_PATH` 而未把路径显式交给 `ae-audit`，得到 trusted support 缺模块；改用完整 `--lean-path` 数组和全新输出目录后完整通过。这两次均为 harness 调用问题，最终有效证据是上述三个独立新目录。

## 8. 最终结论

**仅就桶 2：SIGNABLE。** A7-4/A7-5 的 D16 修复通过了原负复现和必要的正常正对照；旧桶 2 回归未发现回退，本轮没有新确认缺陷。桶 1 性质另行标注且不计入，本文没有使用任何桶 1 反例或修复来取得该结论。
