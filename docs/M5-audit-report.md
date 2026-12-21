# AffinityEngine M5 独立对抗式审计报告（G3 最终全范围）

- **审计者**：独立对抗式审计（未参与实现），单核环境（`nproc=1`，`--jobs 1 --cpus 1`，`AFFINITY_ENGINE_CPUS=1`，未 `taskset`）。
- **候选**：本工作树 HEAD `95630f2936b95ffda2d2cd3e139675d0c3fc0f11`（`95630f2`，合并后的 main，含 P4c+P6）。
- **依据**：`docs/M5-plan.md` G0/G2/G3；`docs/M5-P6-candidate.md` 与 `docs/M5-P6-audit-ready/`；历史反例 `docs/M4-audit-codex.md`、`docs/M4-reaudit*.md`。
- **方法**：自建候选（复用同版本 PacSat 缓存），复跑 G0/G2 全部门控与历史反例，另设计新变异直接攻击 M5 新交付物（C++ `ae-emit` 生成器、库外 `ae-audit` 审计器、命名/链接共存）。所有命令与证据见下文及 `/tmp/opencode/m5audit/`。
- **结论**：**退回（REJECT / NOT SIGNABLE）**。存在已复现的 B3 错签（阻断）与候选锁定不覆盖 HEAD、G3 Clang 构建失败等重大问题。详见 §8。

**范围覆盖**：B1（聚合归属：换电路+同步标签、重复源根、陈旧 olean、命名空间遮蔽、重复位、跨模型）；B2（场景 B/W19：signedness 翻转、legacy 冒充、picks/good 链篡改、cofactor 替换、冲突定理字段、`"c":null`、resume 类型严格）；B3（公理：sorryAx、仿冒名、私有/公有碰撞、缺失来源、策略替换、dagger）；算术与证据（W5 末进位、W6 共享 DAG、W9 radix8 compact、边界的上下界、LRAT 筛选）。历史反例经 §3 门控批处理与主套件复跑（Python 路径全 green）；新变异直接攻击 M5 新交付物（§4–§6）。

---

## 1. 候选身份与锁定核对

| 项 | 候选 HEAD 实测 | P6 锁定值 | 判定 |
| --- | --- | --- | --- |
| commit | `95630f2`（含 P4c `emit_math.cpp` 2403 行新增） | `candidate-lock.json` base `39ba356`+P6 delta | **锁定不覆盖 HEAD** |
| catalog SHA-256 | `e56e0946…c4580e` | 同 | 一致 |
| F2 | `freeze_inputs.py --check` → 27/27，exit 0 | 27/27 | 一致 |
| `libaffinity_engine.a` | `a066bd2ba074bd38…f244c61c` | `7840e745cfed9edc…98af4b53` | **不一致** |
| `ae-emit` | `da903b3c69246634…eff1ad62` | `4d72092aea93ddff…f26ba683` | **不一致** |
| `ae-carry` / `ae-audit` / consumer / `affine-extract` | 与锁定一致 | 同 | 一致 |
| `tests/frozen_inputs.json` `source_sha` | 提交内仍为 `39ba356`（`--check` 会改写为 `95630f2`，审计后已还原） | `39ba356` | **陈旧** |
| 主套件计数 | 585 OK / 42 skipped | 575 OK / 42 skipped | **不对应 HEAD** |

命令：`sha256sum build/cpp/libaffinity_engine.a build/cpp/ae-emit …`；`python3 scripts/freeze_inputs.py --check`。

**判定**：P6 签收材料（`candidate-lock.json`、`frozen_inputs.json`、产物哈希、测试计数）描述的是 `39ba356`+P6，而非含 P4c 的合并候选 `95630f2`。P4c 向静态库加入了 `emit_math.cpp`，使库与 `ae-emit` 的哈希必然改变；没有任何针对 HEAD 的更新锁定。这违反 P6「锁定候选 SHA 和安装包哈希」，属**伪造归属/锁定失配**层面的重大问题（签收证据与所述候选不是同一对象）。

## 2. G0 构建与测试（复跑）

| 步骤 | 命令 | 实测 |
| --- | --- | --- |
| PacSat | `(cd toolchain && lake build)` | 缓存回放 1561 jobs，exit 0（复用同版本构建，G0 允许） |
| affine | `bash scripts/build_affine.sh` | exit 0 |
| foundation | `bash scripts/build_foundation.sh` / `--check` | 22 模块，exit 0 |
| 主套件 | `python3 -m unittest discover -s tests -v` | **585 OK / 42 skipped**（616.8 s）；P4c 新增 8 个 Lean 测试全部 ok |
| 差分 | `python3 -m unittest discover -s tests/differential -v` | 17 OK |
| F2 回放 | `AE_F2_REPLAY=1 python3 -m unittest discover -s tests/schema -v` | **160 OK / 2 skipped**（355.5 s） |
| CTest | `(cd build && ctest --output-on-failure)` | 8/8 |
| 命名 | `nm -C -g --defined-only libaffinity_engine.a` | 非 `affinity_engine` 的强 T/D/B 符号 **0**；仅 GMPXX 弱模板实例（`__gmp_expr…`，按归属为第三方头文件模板）；`aiglean::`/`main` **0**；`nm -C ae-audit \| grep -c affinity_engine` = **0** |

跳过项均为显式 `AE_*` opt-in 认证开关（与 P6 一致）。**G0 必测门控中 `AE_BRIDGE_NAMING`、`AE_BRIDGE_RUN` 与单次完整 `AE_WORD_E2E` 由候选方未运行**（`results.json.not_run`）；本审计代为补跑，见 §6。

## 3. G2 历史反例复跑（Python 审计路径 + C++ 生成器）

全部绿色，历史反例在 **Python `lean_build_graph.py` 审计路径**上确已闭合：

| 批次 | 命令（开关） | 实测 |
| --- | --- | --- |
| 聚焦 B1/B2/B3 | `tests.test_m4_w14_b3b1 test_m4_w16_fixes test_m4_w17_fixes test_m4_w19_fixes tests.schema.test_f2_bindings tests.schema.test_artifacts` | 170 OK / 8 skip |
| B1 重复源根 E2E | `AE_M4_W14_E2E=1 …ShadowingRootE2ETest` | 2 OK |
| B1 换电路/命名空间遮蔽 E2E | `AE_M4_W17_E2E=1 …AggregateShadowingE2ETest` | 3 OK（换电路拒绝、smuggled shadow 拒绝、真 word audited） |
| 固定 MAC 证书 | `AE_M4_CERT=1 …test_fixed_mac_certificate` | 2 OK |
| 算术 W5/W6/W9 | `AE_M4_W5_TERMINAL=1 AE_M4_W6_DAG=1 AE_M4_W9_RADIX8=1 …` | 10 OK |
| 场景 B/W19 | `AE_SIGNED_MAC_AUDIT=1 AE_SIGNED_ASSUME=1 …test_signed_mac test_conditional_end_to_end` | 39 OK |
| AST/row/W10/W12/word-identity | `AE_M4_AST_AUDIT=1 AE_M4_ROW_AUDIT=1 AE_M4_W10_E2E=1 AE_M4_W12_E2E=1 AE_WORD_FIX_E2E=1 …` | 40 OK |
| word mac-narrow（修复后） | `AE_WORD_E2E=1 …test_mac_words_narrow_equal_wide_c` | 1 OK |
| 公共 API 限时/重复 | `AE_WORD_E2E=1 tests.schema.test_cpp_engine_p5` | 3 OK |

`test_mac_words_narrow_equal_wide_c` 的「显式 `--model simple`」修正与冻结 catalog 一致（catalog 将 `word-u-2x2-c{3,4,5}` 钉为 `simple`，SHA 已核对），非弱化；跨模型拒绝仍由 `emit_word_aggregate.py:846` 强制（§6 新反例验证）。

## 4. 新对抗变异 —— 库外审计器 `ae-audit`（M5 新交付物）

`ae-audit`（`audit/src/audit.cpp`）是 audit 安装包内**唯一**的库外独立审计器（`audit.tar.gz` 不含 Python 驱动），P5 声称「只有它能签发 `independently_audited=true`」。对其直接构造 toy bundle 攻击（`/tmp/opencode/m5audit/b3_ae_audit_poc.py`）：

| 变异 | 期望 | 实测 | 判定 |
| --- | --- | --- | --- |
| 真 toy 定理（正对照） | audited | `independently_audited=true`，axioms=[] | OK |
| **手写 `axiom Evil._native.native_decide.ax_1_1 : False`，`retained := False.elim …`** | **拒绝** | **`independently_audited=true`，verified_axioms=[Evil._native.native_decide.ax_1_1]，violations=[]** | **错签（阻断）** |
| 手写 `…ax_1_1_extra : False`（不合冻结正则） | 拒绝 | `independently_audited=true` | **错签（同源）** |
| `axiom «propext✝» : False` | 拒绝 | 拒绝（violations=[propext✝]） | OK |
| `retained := by sorry` | 拒绝 | 拒绝（sorryAx） | OK |
| **spec `result_bit=5`，manifest `product_bit=0`**（spec 仅被哈希、未参与命题重建） | 拒绝 | **`independently_audited=true`，blocked=[]** | **错签（重大）** |

命令：`python3 /tmp/opencode/m5audit/b3_ae_audit_poc.py`；spec 失配探针见 `b3-spec-mismatch.log`。

**根因**（`audit/src/audit.cpp`）：
- `allowed_axiom`（L249–262）仅按**名字子串**放行 native 桩：`name.find("._native.native_decide.")!=npos && name.find(".ax_")!=npos`，**完全不执行**冻结策略 `schemas/axiom-policy.json` 明令的 `native_decide_provenance_required=true` 环境来源 introspection（策略原文：「A matching name alone is no longer sufficient」）。这正是 M4 W7/W10/W12 已闭合的反例（手写 `…ax_1_1 : False`）在**新 C++ 审计器上重新成立**，且子串匹配比冻结正则 `native_decide_axiom_pattern` 更宽。
- 命题重建（L351–355）的 `product_bit`/`output_index` 取自**生成器可控的 manifest**，spec 仅被重哈希（L322–333），其 `result_bit` 等语义从未与命题交叉核对；亦无逐文件源码哈希绑定。故「从可信原始 AIG+规格重建命题」只部分实现。

**公平性说明**：生产混合链路（`run_with_lean.py`→`lean_build_graph.py`）的 Python 审计路径已硬化，§3 全部历史反例 green；**同一攻击在 Python 审计器上被拒**（主套件实测 ok：`test_m4_w10_bindings.NativeProvenanceAuditTest.test_handwritten_ax_stub_without_parent_is_rejected`、`test_m4_w12_fixes.NativeProvenanceExactTest.test_counterexample_A_fabricated_decide_false_is_rejected`、`test_m4_w14_b3b1.NativeCollisionAuditTest.test_private_public_collision_is_rejected`）。本错签**专属于 M5 新交付的 C++ 库外审计器**。冻结正则 `native_decide_axiom_pattern` 对 `…ax_1_1` 匹配、对 `…ax_1_1_extra` 不匹配（已实测），而 `ae-audit` 子串检查两者皆放行——既跳过来源 introspection，又比冻结正则更宽。P5-status §3.3 曾以「follow-up, not a claim」记录名字模式限制，但 P6 签收材料将 G2/G3 呈现为通过、且 `unclosed.md` **未列入**此缺口；而该审计器是 audit 包内唯一审计器，直接违反冻结公理策略与 G2 B3「来源逐项为 ok／拒绝缺失来源」。据此判为**阻断**。

## 5. 新对抗变异 —— C++ 生成器 / 算术 / B1

**P4.8 cross-replay（`scripts/m5_p4_cross_replay.py`，HEAD 版）**：

| 例 | python_audited | cpp_chain_matches_reference | cpp_chain_audited |
| --- | --- | --- | --- |
| `irr-simple-1x1-b0` | true（End2End.mult） | true（`cpp_first_divergence=null`） | true |
| `fixed-simple-4x3-a0-b5` | true（End2End.mult） | true | true |
| `m4-signed-assumed-2x2-c2` | true（macAssuming） | true（含 CofactorTransfer/End2EndAssuming） | true |
| `bridge-radix8-area-high-b63` | true（搜索+审计完成） | **cross-replay 脚本崩溃** | — |

**bridge cross-replay  harness 缺陷（HEAD 新引入）**：P4c 给 cross-replay 增加了 4.5 rows 块，其中 `rows_manifest = reference / 'arithmetic-rows.json'`（`m5_p4_cross_replay.py:180`）。但对带 `--module-prefix Bit0` 的 bridge 例，该文件实际在 `proof-source/Bit0/arithmetic-rows.json`，脚本读错路径 → `ae-emit row-aliases` 报「cannot read input file」exit 2 → 整个 cross-replay exit 1。用**正确路径**手工调用 `ae-emit row-aliases …/Bit0/arithmetic-rows.json …` 则 rc=0（C++ 生成器本身正确）。即：**交付的 P4.8 cross-replay 门在 HEAD 上对 bridge 不可复现**（P4c 声称 bridge 通过是在未加 rows 块的旧脚本下）。这使 G2「P4.8 16 次交叉验证」对 bridge 不成立。

**新变异（`/tmp/opencode/m5audit/new_mutations.py` + 手工探针，全部通过）**：

| 检查 | 结果 |
| --- | --- |
| A1 fixed-4x3 `prepare-lean` **双向**整树 byte-diff（含多余/缺失模块） | PASS：missing=[] extra=[] mismatched=[]（无夹带额外模块） |
| A2 C++ 整树空目录独立编译 | PASS |
| A3 收紧严格上界至假命题（`<2`→`<0`，eval≥0） | PASS：rc=1，内核报「high reduced < 0 is false」+sorryAx（结论改变被拒） |
| A4 retained 结果位除数翻倍（32→64） | PASS：rc=1（结论改变被拒） |
| B mac-u-2x3-c4:po0 simple/radix4/radix8 整树 diff | PASS：13/13/10 模块 byte-identical（验证 P4c「8 树」声明子集） |
| C bridge `prepare-lean --module-prefix Bit0` 整树 diff | PASS：**148 模块 byte-identical**（C++ bridge 生成本身正确，仅 cross-replay harness 路径错） |

即 C++ 生成器移植在已测分支上保真，算术结论改变变异被内核拒绝；问题集中在 §4 的库外审计器与 §5 的 cross-replay harness。

## 6. G3 宿主 / 命名链接 / bridge 门控

**命名与链接共存（计划 G3 要求，仓库未实现，本审计代建）**：构建第二个静态库 `libother.a`，在全局作用域定义同名 `Engine`/`search`/`read_file`；同一消费者以**两种头文件包含顺序**（`other.hpp`→`engine.hpp` 与反序）编译，链接 `AffinityEngine::affinity_engine` + `libother.a` 并调用两库。实测：**order-a=0 / order-b=0 失败**，两库各自语义保持（全局 `Engine::tag()=7`、`search(41)=42`、`read_file="other"`；`affinity_engine::Engine` 预取消 search 返回 `Stage::Cancelled` 且无 run 目录）。消费者经 `find_package(AffinityEngine)` 从**安装后的 SDK** 构建（`cmake --install … --component sdk/audit`），即安装消费者测试。`nm -C inst/audit/bin/ae-audit | grep -c affinity_engine` = **0**（审计端独立）。命令/源码：`/tmp/opencode/m5audit/coexist/`、`install.log`。

**bridge 门控 / 跨模型（补跑）**：
- `AE_BRIDGE_RUN`（`GuardBridgeAuditTest`，用 cross-replay bridge 完整 run）：**2 OK**（guard 模块 byte-identical、bridge 对参考树编译通过）。
- `AE_BRIDGE_NAMING`：**OK**（598.6 s，bridge 搜索闭合 + 前缀检查通过）。注：首次补跑曾 FAILED，复现定位为 `/tmp` 16 GB tmpfs **磁盘配额耗尽**（`OSError: Errno 122 Disk quota exceeded`，环境因素，非产品缺陷）；清理空间后重跑通过。候选方因单核预算跳过此门，本审计代为闭合。
- **B1 跨模型 whole-word 拒绝（新反例）**：`run_word.py word-u-2x2-c3-full --model auto --aggregate` → bit0=radix8、其余=simple，逐位均 audited，但 `aggregate.status=emit_failed`（W17 统一模型约束正确拒绝）。证实 rejection-matrix 的 `g2_word_c3.log` 行。

**ASan/UBSan + LibFuzzer（G3，补跑）——HEAD 上 Clang 构建失败**：按 P6 `reproduce.sh` 的 Clang 21 + `--gcc-install-dir` 配置：
- `asan-build` **exit 2**：`cpp/src/emit_math.cpp:217`（`b.encode({root})`，`emit::Lit=long long`→`aig::Lit=unsigned`）与 `:2078`（`z.push_back({x[i],x2[i]})`）共 3 处 `-Wc++11-narrowing` 错误。
- `fuzz-build` **exit 2**（同一库编译失败）；4 个 fuzz 目标 exit 127（二进制未生成）。

即 **P4c 新增的 `emit_math.cpp` 重新引入了 P6 曾在 `search_edges.cpp` 用 `static_cast` 修掉的同类 narrowing**，GCC Release 接受而声明的 sanitizer/fuzz 编译器 Clang 拒绝。故 P6 声称的「ASan/UBSan 8/8、LibFuzzer 0 崩溃」在 HEAD **不可复现**（构建即失败）。这是候选锁定不覆盖 HEAD 的直接后果：G3 门从未在合并候选上重跑。

## 7. 其它观察

- **证据日志缺失**：`results.json`/`rejection-matrix.md` 引用约 20 个日志（`g0_main.log`、`g2_w17_e2e.log`、`g2_word_c3.log` 等），但 `docs/M5-P6-audit-ready/` 仅 7 个文件，无任何日志原件；本环境亦无 `/tmp/opencode/m5p6-reproduce`。声称的计数/耗时无法对原件核验（本审计以自建复跑为准）。
- **E 负例缺失**：M5 目标 2 / P2 交付要求「增强 literal 负例（翻转影响结果的 literal，保留原证据，重认证拒绝）」；`docs/M5-P2-status.md` §5.5/§6 明确「not added」，且未列入 P6 `unclosed.md`。
- **G3 命名链接共存测试未实现**：计划要求「第二个静态库 + 双头序 + 链接调用两库」；仓库仅有 nm 检查，无该测试（本审计代建，见 §6）。
- **P4.8 16 次交叉验证不完整**：`word-u-2x2-c3-order` 因 4.6 `emit_word_aggregate`/4.7 `run_word` 未移植而 deferred；四个命名例仅 3 例可跑。
- `ae-audit` 在 Clang/libstdc++15 下不编译（P6 已记录，仅影响可选 sanitizer 构建）。

## 8. 问题清单与判定

| # | 级别 | 问题 | 证据 |
| --- | --- | --- | --- |
| 1 | **阻断** | `ae-audit` 对手写 native 桩公理证明 False 签发 `independently_audited=true`（B3 错签，违反冻结策略） | §4 fake_stub/loose_stub |
| 2 | **重大** | `ae-audit` 对 spec/manifest 结果位失配签发 audited（命题未绑定可信 spec 语义） | §4 spec-mismatch |
| 3 | **重大** | 候选锁定/冻结记录/产物哈希/测试计数不覆盖 HEAD（P4c 已改库） | §1 |
| 4 | 重大 | G0 必测门候选方未跑（必测跳过即未通过）；本审计补跑 `AE_BRIDGE_RUN` 2 OK、`AE_BRIDGE_NAMING` OK（首次失败系 tmpfs 配额，环境因素）；完整 `AE_WORD_E2E` 单次调用候选与本审计均未跑完 | `results.json.not_run`；§6 |
| 5 | **重大** | G2 P4.8 16 次交叉验证不完整：word 例 deferred；bridge 例在 HEAD 交付脚本下崩溃（`arithmetic-rows.json` 路径未含前缀）；E 负例缺失 | §5、§7 |
| 6 | **重大** | **G3 ASan/UBSan + LibFuzzer 在 HEAD 构建失败**：P4c `emit_math.cpp:217/2078` narrowing 被 Clang 拒绝；P6 的 8/8 与 0 崩溃声称不可复现 | §6 asan-build/fuzz-build exit 2 |
| 7 | 一般 | 签收证据日志未归档；G3 共存测试缺实现（本审计代建并通过） | §7、§6 |

**判定：退回（NOT SIGNABLE）。** 依据审计授权「任何错签、弱化命题、伪造归属、未解决的阻断/重大问题即退回」：问题 1 为已复现错签（阻断），问题 2、3、5、6 为未解决重大问题（其中 6 使 G3 门在 HEAD 不可复现），问题 4 为必测门未由候选闭合。即便仅问题 1 一项已足以退回。

## 9. 修复要求（须补回归）

1. **`ae-audit` 公理来源**：实现与 `lean_build_graph.py` 等价的 `native_decide` 来源 introspection（结构化 `Lean.collectAxioms`/结束计数、精确名字双射、父声明真实且使用桩、closed decide-eq-true 形状、私有/公有碰撞判歧义），并强制冻结正则与 `native_decide_provenance_required`；补回归：手写 `…ax_1_1 : False`、`…ax_1_1_extra`、dagger、私有/公有碰撞、缺失来源、策略替换均拒绝（对齐 `test_m4_w10/w12/w14/w16/w17`）。
2. **`ae-audit` 命题绑定**：从可信 spec 解析 `result_bit`/`output_index`/宽度并与 manifest/命题交叉核对；绑定逐文件源码哈希；补 spec/manifest 位失配拒绝回归。
3. **候选锁定**：对 HEAD 重新生成 `candidate-lock.json`/`frozen_inputs.json`/产物与安装包哈希/测试计数，归档全部证据日志。
4. **门控闭合**：运行并归档 `AE_BRIDGE_NAMING`、`AE_BRIDGE_RUN`、完整 `AE_WORD_E2E`；补 P4.8 word 例与 E 负例（或经维护者显式裁决降级并记录）。
5. **G3 共存测试**：实现第二静态库 + 双头序 + 链接调用两库的回归（本审计代建已通过，应纳入仓库）。
6. **Clang 构建**：对 `emit_math.cpp:217/2078` 的 `long long`→`unsigned` narrowing 补 `static_cast`（同 P6 对 `search_edges.cpp` 的修法），使声明的 Clang ASan/UBSan + LibFuzzer 构建在 HEAD 通过，并重跑 G3。
7. 修复后重跑受影响门槛与完整集成门，最终 SHA 须获明确 SIGNABLE。

---
*证据目录：`/tmp/opencode/m5audit/`（g0-main.log、g2-*.log、b3-poc.log、b3-spec-mismatch.log、xreplay/、newmut/、inst/、asan-*.log、fuzz-*.log）。产品代码未被修改；`tests/frozen_inputs.json` 因 `--check` 副作用被改写后已 `git checkout` 还原。*

## 附录 A　B3 决定性反例的最小复现（自包含）

toy bundle 与 `tests/schema/test_cpp_audit.py` 同构（Lean core，无需 PacSat）。`FreshRawInput.F=0/frontier=0`、`WeightedTraceGeneric.total=1`、`RawTerminal.source.outputs=[0]/denote=true`；正对照 `retained` 以 `rfl` 证明重建命题。攻击版仅改 `WeightedChain.lean`：

```lean
import FreshRawInput
import WeightedTraceGeneric
import RawTerminal
axiom Evil._native.native_decide.ax_1_1 : False          -- 手写公理（无来源）
namespace AffinityEngine.WeightedChain
theorem retained (i : Nat → Bool) :
    (AffinityEngine.RawTerminal.source.outputs[0]?).map
      (AffinityEngine.RawTerminal.source.denote i) =
    some (decide (AffinityEngine.WeightedTraceGeneric.total
      AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier / 2^0 % 2 = 1)) := by
  exact False.elim Evil._native.native_decide.ax_1_1      -- 从 False 推出任意命题
#print axioms retained
end AffinityEngine.WeightedChain
```

manifest 绑定 `raw_sha256`/`spec_sha256`（toy 字节）、`product_bit=0`、`output_index=0`、`entry=…/WeightedChain.lean`、`roots=[…]`；schema 用 `audit/statement-schema.json`。运行：

```bash
build/audit/ae-audit --manifest build-manifest.json --raw raw.aig --spec spec.json \
  --policy schemas/axiom-policy.json --schema audit/statement-schema.json \
  --out audit-out --lean /usr/bin/lean --jobs 1 --cpus 1
```

实测 `audit-out/index.json`：`independently_audited=true`、`verified_axioms=["Evil._native.native_decide.ax_1_1"]`、`axiom_violations=[]`、`blocked.reasons=[]`，进程 exit 0。把公理名换成 `…ax_1_1_extra`（不合冻结正则）同样 `true`。对照：`sorry` 版与 `«propext✝»` 版均被拒（exit 1）。完整脚本 `/tmp/opencode/m5audit/b3_ae_audit_poc.py`。

spec 失配探针：同一正对照 bundle，`spec.json` 用真实 `examples/fixed_bits/spec-a0fixed.json`（`result_bit=5`）并重算 `spec_sha256`，manifest `product_bit=0`；`ae-audit` 仍 `independently_audited=true`（spec 语义未参与命题重建）。