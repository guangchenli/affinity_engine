# AffinityEngine M5 候选独立复审

**退回（NOT SIGNABLE）**。2026-12-22 复审开始时工作树 HEAD 与本地 main 均为 `a459e464e7aeda82f7f8ad311c9578b2bec0890f`。以下结论针对未打补丁的候选。依据为 [M5 计划 G2/G3](M5-plan.md)、原审计报告 §9（本地 `guangchenli/m5-audit` 的 `a88d399:docs/M5-audit-report.md`）、修复线 A/B/C 状态与 [候选锁](M5-fix-lock/candidate-lock.json)。复审期间 main 前移到 `b0e2585`，与本候选的差异只有新增原审计报告。工作树 HEAD 保持不变。

| 验收项 | HEAD 实测 | 结论 |
|---|---|---|
| B3 来源与命题 | 公私同名且两个判定均为 ok 时错签。类型检查和公理采集可落在不同声明。恒零电路获签乘法证明 | 阻断 |
| 锁与证据 | 锁仍指向 95630f2，7 个产物有 5 个不同，主套件少记 22 个用例 | 退回 |
| Clang 与 G3 | 指定配置构建成功，CTest 8/8，随机 20 万轮无报错，定向重放触发 3 处 UBSan | 退回 |
| bridge | 可运行，88 项比对一致，编译到 WeightedChain。首个 FreshRow 编译失败后脚本仍报成功 | 部分通过 |
| 命名链接与 E 负例 | 两种头序和链接顺序通过。增强 literal 翻转后同一证据被拒 | 通过 |

## 1. 方法与证据位置

先读 `schemas/axiom-policy.json`、`audit/src/audit.cpp`、`search/lean_build_graph.py`，再按契约自建用例。所有进程限在同一个逻辑核 0，`AFFINITY_ENGINE_CPUS=1`、`LEAN_NUM_THREADS=1`，支持预算参数的驱动使用 `--jobs 1 --cpus 1`，CMake 和 CTest 使用 `-j1`。GCC 15.2、Clang 21.1.8、Lean 4.31.0，复用工作树已有 foundation 和同版本 PacSat。

本机证据根 `P=/var/tmp/m5reaudit.6P3RDR`。其中 `run.sh`、`clang.sh`、`times` 记录命令和退出码，`matrix.py`、`extra.py`、`filter` 为独立构造，`cases/`、`extra/` 中各例保留输入、命令、标准输出、编译日志和索引。临时文件不属于仓库。单独重建的 Release 审计器与跑矩阵的工作树二进制 SHA-256 相同。所有 42 例都同时核对进程退出码、stdout 与 `out/index.json`。下文“签发”表示退出 0 且两处 `independently_audited=true`，“拒绝”表示退出 1 且两处为 false。

## 2. 独立审计器

使用原版 `audit/statement-schema.json`，两个一位无符号 PI，结果宽 2，位号与 PO 均为 0。简化支持模块把 `denote` 定义成两个输入的 AND，把 `total` 定义成同一乘积的自然数值。正例用仓库的 `simple-1x1.aig`。实际调用如下，`D` 指独立用例目录。

```bash
build/audit/ae-audit --manifest "$D/manifest.json" --raw "$D/raw.aig" \
  --spec "$D/spec.json" --policy schemas/axiom-policy.json \
  --schema audit/statement-schema.json --out "$D/out" \
  --lean /usr/bin/lean --jobs 1 --cpus 1
```

### 2.1 决定性反例

1. **同名同判定错签**（`both`、`both_hand`）。在 Child 中用 `private theorem Foo : 2 + 2 = 4 := by native_decide` 并由公有定理 `viaChild` 引用。在入口模块再定义同名公有 Foo，用 `(fun (_ _ : 2+2=4) => plain i) Foo viaChild` 使入口同时依赖二者。真实日志含 `Foo._native.native_decide.ax_1_1` 和 `_private.Child.0.Foo._native.native_decide.ax_1_1`，两项均为 ok。把公有证明改成手写真桩及引用它的父证明，结果相同。两例 C++ 都签发，Python 对同一源码均退出 2，报 `ambiguous`。原因在 `audit.cpp:396–403` 按 verdict 放入 set，两个 ok 合并为一个。Python 第 266–272 行按匹配声明数判断。仓库原回归只测了 ok 与 fail 并存。
2. **类型检查与依赖采集分离**（`nested_false`）。`audit.cpp:692–701` 在命名空间中相对引用入口，随后在外部按字面 Name 采集。保持同一支持模块，把入口改为下列两条声明，第二条的等式取自正常入口。Lean 对第二条的 `#print axioms` 为 `[unapproved]`，审计日志却为 `AE_AXIOM_END 0`、`AE_AUDIT_TYPE "(Nat -> Bool) -> True"`，索引无违规并签发。移除同名声明只留 True 时类型检查失败。直接让真实入口使用 unapproved 时按策略拒绝。此例用真实 Lean，未过滤日志。

```lean
theorem AffinityEngine.WeightedChain.retained (_ : Nat → Bool) : True := trivial
axiom unapproved : False
theorem AffinityEngine.AuditReconstruction.AffinityEngine.WeightedChain.retained
    (i : Nat → Bool) :
    (AffinityEngine.RawTerminal.source.outputs[0]?).map
      (AffinityEngine.RawTerminal.source.denote i) =
    some (decide (AffinityEngine.WeightedTraceGeneric.total
      AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier
      / 2^0 % 2 = 1)) := False.elim unapproved
```

3. **换电路仍签发**（`zero`）。对正例只换 raw 为有效的双输入恒零 AIGER，字节为 `aig 2 2 0 1 0\n0\n`，同步更新 manifest 的两个 raw 摘要。源码、规格与定理保持原样。输入 11 时请求的乘积低位为 1，电路输出为 0，审计仍签发。第 602–603 行只对 raw 算摘要，第 683–696 行的等式引用生成方提供的 source、F、frontier、total。可信位号和匹配摘要无法证明这些定义对应原始电路。需从可信请求独立构造电路语义及规格，并在 Lean 中证明对应关系。
4. **重复源根**（`dup`）。两个根各有一份 WeightedChain，首份正常，后份使用额外公理。C++ 签发且 `proof_artifacts` 含两个同名键，常用 JSON 读取器只保留后一份的哈希。Python 报 `AmbiguousModule`，退出 1、未产生签发索引。见 `audit.cpp:216–233,792–793`。
5. **策略未完全冻结**。分别单改 `reject_all_other=false`、`policy_version=2`、向 forbidden 附加实际依赖的 `propext`，基础证明均获签。仅重新排版也获签。第 462–488 行未校验前两字段，对 forbidden 仅查是否包含 sorryAx。前两例说明替换未拒，不能由此推断任意公理都可通过。Python 的显式策略路径按字节比较。

### 2.2 正反对照

| 独立输入 | 观测 |
|---|---|
| 普通证明、真公有及真私有 native_decide、私有 Foo 加无关 Other.Foo | 均签发 |
| `propext'`、`«propext✝»`、含空格名称、`ax_1_1_extra`、sorry | 均拒绝，保留实际名字 |
| 无父、父是公理、父未用桩、裸 False、非 decide 的布尔等式、`decide False = true` 与真实父 | 均拒绝，最后一项为 `fail:proposition-false` |
| Other.Foo 真桩与 Foo 无父桩、公私同名一真一假、两者均无父 | 均拒绝，首例未借用后缀，公私冲突报 ambiguous |
| 仅手写真桩 `decide (2+2=4) = true` 并由真实父引用 | C++ 和 Python 均签发，符合 [M4 记录的残余信任](M4-audit-native-decide-policy.md)，无法据此证明来源一定是展开器 |
| 分别过滤真实 Lean 的来源行、结束计数、依赖记录，保持 Lean 退出码 | 均拒绝，分别为 missing、无哨兵、计数不符。这三项是通道故障注入 |
| 分别改批准开关、关闭来源、放宽正则、扩充 core、清空 forbidden | 均在编译前拒绝 |
| 分别改 manifest 位号、输出序、操作数宽度 | 均拒绝，能检出与 spec 的显式失配 |

基础例的阶段清单 4 个文件逐项比对长度与 SHA-256 均正确。另用 `tests.schema.validator.validate_audit_index` 检查签发索引，遇到额外顶层字段 `native_provenance`、`statement_binding` 即失败。模块状态 `compiled`、非空 `blocked={"reasons":[]}`、缺 `audit` 产物与定理类型也不符合现有 F2 读取约定。未改冻结 schema。

## 3. 锁定、哈希与日志

`docs/M5-fix-lock/candidate-lock.json` 与 `tests/frozen_inputs.json` 均指向 `95630f2936b95ffda2d2cd3e139675d0c3fc0f11`。另跑 `python3 scripts/freeze_inputs.py --check --out "$P/frozen.json"`，F2 27/27，339 例 catalog、contract-v1、策略、Lean 构建图和 validator 摘要均匹配，冻结文件仅 branch 与 source_sha 不同。

全新 GCC Release 默认开关构建，另按 `build_affine.sh` 的参数将顶层程序输出到临时目录。CTest 8/8。下表为重建值，7 个原有产物均与工作树已有 build 逐字节相同。

| 产物 | HEAD SHA-256 | 锁 |
|---|---|---|
| `build/cpp/libaffinity_engine.a` | `0bd28c7a6b65632858f7243a618f0db81355dcdc9cd3031444e3adc0ccf1baa7` | 不同，旧值 `a066bd2ba074…` |
| `build/cpp/ae-emit` | `7792ac3a75ab753d7dd59b07b9a380283e4b45cdc250045e272b2083b343b9ee` | 不同，旧值 `da903b3c6924…` |
| `build/cpp/ae-carry` | `5203983a0f8cde785c95af99a7474b4a04190396d7cc459ed0729ae2425c30f5` | 不同，旧值 `3d1b91feecc4…` |
| `build/cpp/affinity-extract` | `cf8f0047784bf78bf670422cfe6a22fce483fbbbb522562847562097793f0d81` | 相同 |
| `build/cpp/affinity-engine-consumer` | `f58804346fe5d92dc2717f5dc248fb4aebe56ceecd96ccf72ba33359e6cf20ac` | 不同，旧值 `2363a48561aa…` |
| `build/audit/ae-audit` | `e500c5537cac6a94f7646f0083d818fcdd4614ec10a86f485b7e73a83bce0bbd` | 不同，旧值 `45d46dfa3f55…` |
| `affine-extract` | `51c3d12441c9bef2ec9430490efd0d82f3720d0d2f098490f0b4e84d5b925077` | 相同 |
| `build/cpp/ae-run` | `2908b540dea5495f84dfbb3724c01d794d6bd3b01522181740940557098f2632` | 未列 |

**两个安装包均有实质差异。** 对比 `/tmp/opencode/m5fixlock/pkgs/` 的原件，原包哈希与锁一致。按锁中安装和打包方法重建后，SDK 为 `08a72789685d16e9df2795b53edbf44f5b65f4205d94f51c46ca7a8d826dfa75`，audit 为 `c5dcce8f692a3174bdb140e263c190410e9d689361219f07c0423e576416609d`。tar 元数据会变，另逐成员核对，SDK 内库、audit 内 ae-audit 分别变化。本次 audit 还多出指向本机同版本缓存的 `toolchain/.lake` 符号链接，属本地安装环境差异。

| 套件 | 锁及成功日志 | HEAD 实际发现 | 差额 |
|---|---:|---:|---:|
| 主套件 | 586，跳过 42 | 608 | +22 |
| schema F2 | 160，跳过 2 | 180 | +20 |
| differential | 17 | 17，本次实跑全过 | 0 |

用 `unittest.TestLoader().discover` 展平 ID 与历史日志逐条比对。主套件新增审计器 12、P4d 驱动 8、G3 共存 2，schema 包含前两组。发现数不代表通过数。归档 19 项均找到相同字节的原件，18 项来自原 logs 目录，交叉报告来自 `p4-xreplay/cross-replay-report.json`。F2 首跑有 1 项失败，补缓存后的重跑通过。bridge run 2 项、naming 1 项、word 7 个方法均有成功摘要，E 负例见旧主套件第 302 行。旧交叉报告的 word 仍为 `ported=false`，HEAD 已有相应实现。本次未重跑整个主套件、schema F2、word、naming 或 16 种组合，旧日志不能签收新 SHA。

## 4. Clang、LibFuzzer 与链接

按 [P6 配置](M5-P6-audit-ready/reproduce.sh) 分两个新目录，Debug、`clang++`、`--gcc-install-dir=/usr/lib/gcc/x86_64-linux-gnu/15`、`AFFINITY_ENGINE_SANITIZE=ON`、`AFFINITY_ENGINE_BUILD_AUDIT=OFF`。第一组开 tests/tools，第二组关闭 tests/tools 并开 `AFFINITY_ENGINE_BUILD_FUZZ`。均构建成功，旧 narrowing 已消失。用 `ASAN_OPTIONS=detect_leaks=1:abort_on_error=1` 和 `UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1` 跑 CTest 8/8。另检查默认开启的独立审计目标，HEAD 的 `clang++ --gcc-install-dir=/usr/lib/gcc/x86_64-linux-gnu/15 -std=c++20 -fsyntax-only audit/src/audit.cpp` 退出 1，`support.hpp:19` 递归 Jv 的 pair 类型未完整。不能将上述关掉 audit 的成功外推到默认全构建。

将四个仓库种子复制到临时目录，分别运行 `fuzz_{aiger,dimacs,lrat,json}`，参数 `-seed=45946 -runs=50000 -max_len=4096`，四项均退出 0，日志无 ASan/UBSan 报告。另用同一批二进制按文件重放 8 组整数边界值，每组 4 种格式，**32 次中 3 次被 UBSan 中止**。每项均退出 77，完整栈见 `$P/range/*.log`。

| 目标 | 输入边界 | 首个诊断 |
|---|---|---|
| AIGER | 零门，M 与输入数同为最大有符号 64 位整数 | `cpp/src/aig.cpp:65:26`，循环初值 n+1 溢出 |
| DIMACS | 单变量子句 literal 为最小有符号 64 位整数 | `cpp/src/emit.cpp:342:54`，labs 无法表示绝对值 |
| LRAT | 单变量基准上候选子句含同一最小整数 | `cpp/src/emit.cpp:293:45`，units_conflict 取负溢出 |

**链接通过。** 从新安装 SDK 用 find_package 构建 `tests/g3_coexist`，两种头序都调用了两库，再在临时目录对调两个静态库的链接顺序并重建。两次均为 `coexistence failures: order-a=0 order-b=0`。核对全局 Engine、search、read_file 的返回值以及 SDK 预取消行为。归档 `nm -C -g --defined-only` 检查未见项目裸全局符号、main 或 aiglean 残留。安装的 ae-audit 经 `nm -C` 检查，affinity_engine 命中 0。显式启用 `AE_G3_COEXIST=1`，连同 `tests.test_e_negative_augmented_literal` 和 `tests.schema.test_cpp_audit` 共 19 项通过。

## 5. bridge 与增强 literal

复用已完成的 Python bridge 参考，不重复长搜索。先确认 `status.json`、endpoint 索引和 Lean 索引对应线 C 记录。Lean 索引 SHA-256 为 `ee6fb14ed70208efdc02b07c84846b51a427c8943a3f3e9582d894588a5f59f8`，核对原始 AIG 和规范 spec 摘要、118 个源码哈希及 117 个 olean 哈希，全部吻合。Python 入口 `AffinityEngine.Bit0.End2End.mult` 审计为真。

```bash
C=bridge-radix8-area-high-b63
REF=/tmp/opencode/m5fixlock/bridge-run
mkdir -p "$P/replay/$C"
ln -s "$REF" "$P/replay/$C/reference"
AE_EMIT="$P/build/cpp/ae-emit" python3 scripts/m5_p4_cross_replay.py \
  --case "$C" --out "$P/replay"
```

另设 `AE_BRIDGE_RUN="$REF"` 实跑 `tests.schema.test_cpp_emit.GuardBridgeAuditTest`，2/2 通过。在空 C++ 输出目录重跑交叉脚本，退出 0，`cpp_first_divergence=null`，脚本选出的 88 项归一化后一致。另遍历 C++ 两个 Bit0 目录，134 份 Lean 源码中 115 份有同路径参考，归一化后均相同，19 份无同路径参考。参考中的 Bit0/End2End.lean 未由该脚本生成。

**成功标志覆盖不到行模块。** 报告列出 122 个已编译模块，其中有 GuardBridge、WeightedChain，但比对的 88 项中有 12 项不在已编译清单，即 FreshRow0–10 和 InputSpec。用原命令重跑 FreshRow0，退出 1，Lean 在 `cpp-source/Bit0` 找不到 `FreshWord.olean`，实际写在 `cpp-source/rows/Bit0`。脚本第 318–322 行编译失败只中断循环，第 409–410 行仅凭 WeightedChain 在列表中设 `cpp_chain_audited=true`。这不足以证明整树编译或 C++ 入口的独立公理审计。

**E 负例通过。** 仓库回归构造增强信号，检查编号超出原始前缀，但未调用筛选函数。另以同一小图生成前缀 AIG、增强 AIG 及 `after=[[0,10,2]]`，实跑 `fit_sparse_carry_ranked.py --first 1 --last 1`，选中 `terms=[(10,1)]`，变量 5 大于原图上界 4。只把第二个门从 (8,6) 改成 (8,7)，其余门逐项相同。CaDiCaL 从 20（UNSAT）变为 10（SAT）。原 LRAT 共 10 行，`screen_rup.check` 对原 CNF 返回 True，对翻转 CNF 返回 False。对同一对 CNF 另跑 `ae-emit screen`，候选和补丁副本均先退出 0 再退出 1。见 `$P/e.log`、`$P/e-cpp.log`。

## 6. 随附修复与复测

[独立补丁 M5-reaudit-fixes.patch](M5-reaudit-fixes.patch) 针对本次可局部修复的问题，产品文件未在当前工作树改写。已在候选根目录运行 `git apply --check docs/M5-reaudit-fixes.patch`。验证使用临时源码副本。补丁将策略按仓库原始字节的 SHA-256 固定，与 Python 显式覆盖的严格程度一致，纯排版变化也会被拒绝。更换正式策略时需同步更新固定摘要。

| 变更 | 补丁副本实测 |
|---|---|
| 以完整名取得来源，另查私有同名。根作用域检查定理，拒绝重复模块和替换策略 | 42 例同输入重跑，原 15 项签发降为 6 项。两项同判定碰撞、两个命名空间遮蔽例、重复根和 4 项策略替换由签发改为拒绝，正常例仍通过 |
| 完整定义 Jv 后再定义构造函数。约束 AIGER 字段和 literal 范围，拒绝不可取负的值 | Clang Debug 同开 audit、tests、tools、sanitizer、fuzz 构建成功。非 fuzz CTest 8/8，32 个定向输入均退出 0，无 sanitizer 诊断。四目标再次各跑 5 万轮均退出 0 |
| 增补审计器、AIGER、DIMACS 和 LRAT 回归 | 新增 5 个 Python 方法在候选上全部暴露问题。补丁后 `test_cpp_audit` 与 `ScreenDifferentialTest` 共 25/25，含原有对照。AIGER 边界纳入 golden_aiger |
| 行模块按源根编译，所有 Bit0 对象集中输出，编译错误立即返回失败 | 修改后的脚本配合 HEAD Release ae-emit，重新生成并编译 134 个模块，88 个比对项全部在编译清单内，0 分歧。脚本仍可读参考 olean，另单独编译 3 个支持模块，从 LEAN_PATH 排除参考 olean 后成功导入 Bit0.WeightedChain 和 Bit0.InputSpec，检查 retained 通过 |

补丁 SHA-256 为 `3086529f3939c541b5888324407a3956cc175e10e1cd3145548f07c1a1abb536`。在另一份干净候选源码上执行 `git apply --whitespace=error` 后，8 个变更文件与验证副本逐字节相同。关键日志、矩阵输入和索引已收集至本机 `/var/tmp/m5reaudit.6P3RDR/M5-reaudit-evidence.tar.gz`，SHA-256 为 `b52ff8ab37eb8046dffb2a3416909aa7ea6911862ed83d343687712ffd59bb14`。压缩包不含大型构建目录或参考运行本体。

**补丁不构成签收。** 恒零电路用例在补丁后仍然获签，说明 P5 的电路语义绑定尚未完成。F2 索引兼容性、最终候选锁与完整集成证据也未闭合。应先修复可信命题重建，加入换电路负例，完成索引契约核对，再以最终候选重跑门控并生成锁。对本次指定的 `a459e46` 明确退回。
