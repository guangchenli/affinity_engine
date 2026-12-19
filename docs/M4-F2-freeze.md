# M4 / F2 契约冻结记录

**状态：已冻结（经独立复审判 SIGNABLE）。** 原冻结被审计判不合格后进入修订；W3/W8/W11/W13/W15/W16 已落实身份/版本/定理/映射/跨文件绑定、公理白名单与来源校验、行几何、策略身份与严格类型，并补齐变异拒绝测试。kimi-k3.1-pro 于 `80ad4da` 判 **SIGNABLE**（见 [docs/M4-reaudit7-kimi.md](M4-reaudit7-kimi.md)），27/27 冻结哈希与实际 HEAD 一致。

本记录落实 [M4 计划第 8 节](M4-plan.md) 的 F2 契约（拟作为 C++ 移植（阶段 5）的行为契约起点）。修订前的冻结内容与审计结论见上引报告；本文件描述**修订后的实际能力**，不再承诺超出实现的能力。

## 1. 冻结范围与代码 SHA

| 项 | 值 |
| --- | --- |
| 原冻结代码 SHA | `7857071eccfd8783cd438cfe0fb946d4d9f55e27`（M4 集成后 main；含 A P1–A4、B P4/P5、D P6/P7/D2/D3） |
| 修订（W3）代码 SHA | `2885836`（`M4 W3:` 提交；关键文件哈希见下表） |
| 契约索引 | `schemas/contract-v1.json`（`contract_version = 1`，哈希未变） |
| 公理白名单 | `schemas/axiom-policy.json`（`policy_version = 1`） |
| 集成门禁 | `bash scripts/build_foundation.sh --check` OK；`python3 -m unittest discover -s tests/schema` OK；`AE_F2_REPLAY=1` 的 producer→validator→Lean 重放 OK |

> **W8 哈希刷新（修复审 M5 的冻结不一致）。** 复审指出本记录 §2 的
> `tests/schema/validator.py` sha 与 W3 及当前 HEAD 不符（记录
> `ae32912f…` vs 真实 `c5c97ca6…`）。W8 在 `validator.py` 上落实了 M5 的
> 身份完整/嵌入 spec 一致、transfer good 链重建与图根核对、row-aliases 稀疏
> 子集（同时修 R2）等修复，故 §2 中 `validator.py`、`test_f2_bindings.py`、
> `row-aliases.schema.json`、`tests/differential/test_contract_faults.py`
> 四项哈希已按实际 HEAD 重新计算（见下表）。**重冻结仍以协调者在最终 SHA 上
> 重跑验收后的哈希为基线。**

> **W11 哈希刷新（修复第三次复审 M5/M6 的冻结不一致）。** 第三次复审
> （`docs/M4-reaudit3-codex.md` §4）指出 §2 中 `schemas/axiom-policy.json`
> （记录 `ff84142d…` vs 实际 `0bbbe092…`）与 `search/lean_build_graph.py`
> （记录 `4767d244…` vs 实际 `f9199cd9…`）两项已过期（由 W7 的公理策略修订
> 引入）；W11 另外修订了 `tests/schema/validator.py`、`tests/schema/
> test_f2_bindings.py`、`tests/differential/test_contract_faults.py` 三项。
> 本表已按 W11 工作树 HEAD 重算全部 27 项哈希（见下表 §2）。
> **注意**：`schemas/axiom-policy.json` 与 `search/lean_build_graph.py` 归
> W10；若 W10 随后落地修改其中任一，须再次重算本表。重冻结仍以协调者在最终
> SHA 上重跑验收后的哈希为基线。

> **W13 哈希刷新（修复第四次复审 M5 / 条件 resume / N2）。** 第四次复审
> （`docs/M4-reaudit4-codex.md` §5、§7、§8）在 validator 与 resume 身份上给出
> 可执行反例。W13 修订了 `tests/schema/validator.py`（策略投影纳入
> `native_decide_provenance_required` 并强制，且 `native_provenance` 必须非空、
> 与审计公理集一致、判定全为 `ok`）、`tests/schema/test_f2_bindings.py`（新增
> M5 与条件 resume 负例）与 `tests/differential/test_contract_faults.py`（审计
> index 夹具补 `native_provenance`）；`search/input_spec.py` 现在重算嵌入
> `spec` 哈希并只在真正 legacy 形状下回退。上表三项哈希已按 W13 工作树 HEAD
> 重算。**注意**：`schemas/axiom-policy.json` 与 `search/lean_build_graph.py` 归
> W12；W12 落地后须再次重算本表（含这两项）。重冻结仍以协调者在最终 SHA 上
> 重跑验收后的哈希为基线。

工具链与机器：

```
python 3.14.4 · Lean 4.31.0 (commit 68218e876d2a38b1985b8590fff244a83c321783) · CaDiCaL 2.1.3
Linux x86_64 · cpu_count 16 · RAM ~30 GiB
```

## 2. schema 清单与哈希（冻结）

结构约束在各 schema；跨文件 identity、行几何、位映射、文件哈希、定理目标由语义 validator 检查（`tests/schema/validator.py`）。

| schema | sha256 |
| --- | --- |
| `contract-v1.json` | `4aa8e6b7d7e90ed77652e200adce7db706d47ab7bf0a724b1c6152bc128659ef` |
| `input-spec.schema.json` | `d9ca1ecbb7113958e7b9f0ef66a928869b49c924a96bd1ea39a8e991a6f08ac9` |
| `word-spec.schema.json` | `bc48fa9e3be066c8b24c0abd9873e26914e8b8defe62ad541b5a214ae59128c9` |
| `assumed-spec.schema.json` | `a71604c6311eb3167a618aac82fc85acd20526aaef0614d41d1970727124f180` |
| `frontier-summary.schema.json` | `34172e41f5da8dac224d6a32ef980a1a235c7172be218f84b066c81935700220` |
| `weighted-frontiers.schema.json` | `f7816e571bb0d33b90615c598b6e944e063b736cf5cde25ced8a89fa56013654` |
| `row-aliases.schema.json` | `b935f260f56b7927c41fbddbd2aa9afdf48191ee758aa7f09ea5a108e55c149a` |
| `carry-index.schema.json` | `97e3de5c079241d7a8babb2c04bfb2cc09304512529237eca7eea3ad43528759` |
| `candidate-roster.schema.json` | `752613b7a35bc065a6d49c13d2ac552e568b68559982c1ffd29a05203640df1a` |
| `edge-receipt.schema.json` | `87dbbe6b22ad7789d13bea58037f1f14cc1d8ff360e120e1b2bbc4d8f9d9b899` |
| `terminal-receipt.schema.json` | `8dd82fc82b80a9a55bd9c5df3f4a23619cd41c42ffc52034a411c703de4369ab` |
| `transfer-receipt.schema.json` | `fc542f8bb43ccb51c02ce22639a550dcab9a198bacad81ed17284f03f3b0c2b9` |
| `build-manifest.schema.json` | `9191ab3f54b432273916c096bbf73a375381f42a751677b3c0886569ab174430` |
| `audit-index.schema.json` | `8828f3f491a81fad016a6d4badbb15c6f36bf45ac2ec7c15dcd554b0f9615f97` |
| `word-report.schema.json` | `ba47f76393c34557bcaef9b66272bdd6f04e149c2d81ce8ec15f3f411b9799d6` |
| `word-aggregate-manifest.schema.json` | `58848cab6d731cf231aa074984c83a87b6271f1a606974f3b641473cd4b7cc93` |
| `status.schema.json` | `0c6ef38d8ff1b002444f0f92041ba6d08d0ef01ffb4bff00d902a86981431f4f` |
| `axiom-policy.json`（新增，非 JSON Schema） | `95444df3994a3da4969a6e60f07e3902057f3d8fa77182cb672ab0776044dc81` |

语义 validator 与 golden fixture：

| 文件 | sha256 |
| --- | --- |
| `tests/schema/validator.py` | `34a57f49021829ccac7002e21abdf04ef67f3ab9ac0e0c291fd0309961e870df` |
| `tests/schema/test_f2_bindings.py`（新增，W3 变异拒绝测试） | `c3688c974d2b9459fe86e36f951fc743412ca43c3e78a085bb4d1afb5be44a58` |
| `search/lean_build_graph.py`（修订：公理白名单） | `d539a0eb365e1678001f73d53d491edb778adf408c89b2fc2366c31c6007cbe2` |
| `tests/differential/test_contract_faults.py`（F2 变异夹具） | `5a38d33ccc4968e45a3b476405aecd0b4ace9f1326f0bb369e5deb35838154e1` |
| `tests/schema/golden/aiger_cases.json` | `dbf82e3ebb4ec946a38de6d919f9768fb175f8280cddbc39945fc9492056cdf1` |
| `tests/schema/golden/affine_linear.json` | `3997f9ec66f86464b8c4816c113db51a4848bad29370cc932831422086a810a3` |
| `tests/schema/golden/affine_rules.jsonl` | `235020b605ccf807cdba9a6bc60c5a67826b5d1b070a0613beb3a29e51d7c12c` |
| `tests/schema/golden/legacy_fixtures.json` | `190ca5d5306ba0f19ad8aa0202a908c8e5ce47af86819302a3218c8da7196437` |
| `tests/schema/golden/python_cpp_diff.json` | `c1a8373615c2f399f026e82f052a36a5d764e2ca9839043141054dea5af1b367` |

## 3. 兼容策略

以 `schemas/contract-v1.json` 为准：

- **版本分离**：`spec_version`（逻辑规格）与 schema/receipt 版本解耦。加 schema 不改旧 payload 的字段。
- **legacy profile**：`legacy_unsigned_summary`（无内嵌 `spec` 的 frontier summary，由 `run_with_lean.py:make_request` 外部补默认 `spec_version=1`）、`legacy_receipt_without_identity`（只有 `original_sha256` 的 receipt，`input_spec.identity_matches` 在原始字节一致时接受）。**不向旧 payload 回填 `schema_version`**。
- **未知契约版本拒绝**；历史无版本格式只按明确 legacy profile 接收。
- 若确需新 envelope，用新名 + 显式 reader，不隐式重解释旧文件。
- `InputSpec` 的字段、canonical 字节、哈希与 signedness 跟随逻辑语义在 M4 全程未变（P0/A/B 只做加法）。

## 4. 每种 receipt/artifact 变体的 producer / consumer

（取自 `schemas/contract-v1.json:file_types`）

| id | kind | 版本字段 | producer | 主要 consumer |
| --- | --- | --- | --- | --- |
| input-spec | spec | `spec_version=1` | `input_spec.py:InputSpec.obj` | `run_with_lean.py`, `prepare_lean.py`, `run_search.py` |
| word-spec | spec | `word_version=1` | `word_spec.py:WordSpec.obj` | `run_word.py`, `emit_word_aggregate.py` |
| assumed-spec | spec | 无版本 | `assumed_spec.py:AssumedSpec.obj` | `run_with_lean.py`, `prepare_lean_assumed.py` |
| frontier-summary | artifact | 无版本（legacy profile） | `run_raw_frontier.py` | `prepare_lean.py`, `run_with_lean.py` |
| weighted-frontiers | artifact | 无版本 | `run_raw_frontier.py` | `run_search.py`, `emit_terminal_bound.py` |
| row-aliases | artifact | 无版本 | `prepare_lean.py` | `emit_booth_math.py` |
| carry-index | artifact | 无版本（legacy） | `carry_edges.py` | `receipt_route.py`, `prepare_lean.py`, `check_terminal.py` |
| candidate-roster | artifact | 无版本 | `run_carry_discovery.py` | `carry_edges.py` |
| edge-receipt | receipt | 无版本（legacy） | `carry_edges.py` | `emit_screened_lrat.py`, `prepare_lean.py` |
| terminal-receipt | receipt | 无版本（legacy） | `check_terminal.py` | `emit_terminal_bound.py`, `receipt_route.py` |
| transfer-receipt | receipt | 无版本 | `transfer_check.py` | `prepare_lean_assumed.py`, `emit_cofactor_transfer.py` |
| build-manifest | manifest | `spec_version=1` | `prepare_lean.py:main` | `lean_build_graph.py`, `run_with_lean.py`, `emit_word_aggregate.py` |
| audit-index | manifest | 无版本 | `lean_build_graph.py:main` | `run_with_lean.py`, `run_word.py` |
| word-report | report | 无版本 | `run_word.py:main` | `tests/regression.py` |
| word-aggregate-manifest | manifest | 无版本 | `emit_word_aggregate.py:main` | `run_word.py` |
| status | report | `spec_version=1` | `run_with_lean.py:main` | `tests/regression.py`, `tests/test_differential_faults.py` |

## 5. 验证证据（G7）

- **schema + 语义套件**：`python3 -m unittest discover -s tests/schema` → **OK**（含 `test_contract`、`test_artifacts`、`test_f2_bindings`、`test_aiger_cnf`、`test_affine_rewrite`、`test_rup_lrat`、`test_python_cpp_diff`）；`tests/differential/test_contract_faults.py` → 17 OK。
- **干净目录重放**：`AE_F2_REPLAY=1` 的 schema 套件 `tests/schema/test_artifacts.py` 重放 **6/6 测试通过**。**注意**：此 6 项并非 6 份 Lean 证书——前 4 项（`test_unsigned_search_artifacts`、`test_terminal_receipt_reconstructs_root_relation`、`test_assumed_spec_and_status`、`test_word_report_and_underlying_specs`）只做 **no-cert** producer→validator 校验，只有后 2 项（`test_certified_lean_audit_replay`、`test_certified_signed_mac_replay`，含一条 signed-MAC 证书，空前缀，`End2End.mac`）执行真正的 Lean 审计重放。认证重放同样通过修订后的 `validate_status` / `validate_build_manifest` / `validate_audit_index(+axiom_policy)`。
- **结构+语义**：M4 新产物经 schema + validator 全绿——`examples/signed_mac/spec-*.json`、`examples/word/word-s-*.spec.json`（signedness 与 full/partial 都在）、各 receipt 变体（direct/guard/terminal split、transfer、word aggregate）。
- **公理白名单（B3 修订）**：`lean_build_graph.py` 解析 `#print axioms` 的**实际依赖公理集**并强制 `schemas/axiom-policy.json`；审计索引保存 `audit_theorem`/`audit_theorem_type`/`verified_axioms`/`axiom_violations`/`axiom_policy`。手写 `axiom extraTrust` 负例被拒（`independently_audited=false`）；`native_decide` 桩为显式批准的信任边界（见 [M4-audit-native-decide-policy.md](M4-audit-native-decide-policy.md)）。
- **未知版本拒绝**，历史无版本格式只按明确 legacy profile 接收。
- **证书有效性独立于 schema**：schema 合法 ≠ 证书有效；`independently_audited` 仍只由库外独立 Lean 审计器写入，且现在额外要求解析到的公理集在白名单内。

### 5.1 修订后强化的绑定（对照审计变异，均为拒绝测试）

| 审计变异 | 修订后的拒绝机制 | 测试 |
| --- | --- | --- |
| `validate_status` `spec_version=999`、缺完整身份 | 身份三元组必须完整；未知版本拒绝 | `StatusBindingTest` |
| legacy frontier `spec_version=999` | 未知版本拒绝（legacy 分支） | `FrontierLegacyBindingTest` |
| 已审计 build manifest `spec_version=99` | 未知版本拒绝 | `ManifestBindingTest` |
| build manifest `spec_sha256=0…` | 由内嵌 `spec`（或并列 `status`）重算核对 | `ManifestBindingTest` |
| 定理名改为同 namespace 的 `…wrong`，配原 index | index 记录 `audit_theorem`；与 manifest 定理名绑定 | `AuditIndexBindingTest` |
| scenario B status `assumption_sha256=0…` | 由内嵌 assumption 重算 `assumption_sha256`；cofactor 同 | `StatusBindingTest` |
| word report 用第一位覆盖第二位 | 位唯一性 + 与 WordSpec 的双射 | `WordMappingTest` |
| word aggregate manifest 改定理名 / 某位 output_index | 逐位 `output_index` 对 WordSpec；`aggregate_theorem` 对 entry 模块+claim 唯一 | `WordMappingTest` |
| transfer receipt 未绑定 good/assumption | `good_lits` 必须重建 assumption 的 picks；assumption/cofactor/raw 重算 | `TransferBindingTest` |
| assumed-spec picks 乱序 | 构造**前**检查规范序 | `AssumedSpecOrderTest` |
| `native_decide` 之外的公理（`extraTrust`） | 公理白名单 | `LeanAxiomPolicyTest` |
| build manifest 三身份字段**整体删除** | 身份三元组对 manifest **恒为必需**（不再按“出现任一字段才要求”） | `ManifestIdentityRequiredTest` |
| status 内嵌 spec 换成 unsigned、另传 signed spec | 内嵌 spec 与传入 spec 必须逐字节一致（status 与 manifest 同） | `StatusEmbeddedSpecTest`、`ManifestIdentityRequiredTest` |
| transfer 仅改 `good_chain`/`good`/`root` 为无关 literal | 由 `good_lits` 按 producer 的（反转）顺序重建整条链与 `good`，并核对图实际输出根 | `TransferGoodChainTest` |
| row-aliases 省略（稀疏）低位行 / 合法 `reference_sign` literal | 行集改为“几何内的有序无重复子集”（`complete=True` 时才要求全行）；`reference_sign`/`sign` 放宽为 literal | `RowAliasesGeometryTest` |
| audit index 替换 `axiom_policy.sha256`（64 个 0）/ 缺 `axiom_policy` 记录 | 已审计 index 记录的策略须与**已批准仓库策略** `schemas/axiom-policy.json` 逐字段及 sha256 一致 | `AuditIndexBindingTest.test_replaced_policy_sha256_is_rejected`、`…test_missing_policy_record_is_rejected`、`…test_policy_boundary_field_mismatch_is_rejected` |
| 真实简单例应为 `[0,1,2,4]` 却传空行集 / radix4 命名行 999 | 对**所有 model**校验行号在几何范围内，且“必填贡献行”（`shift ≤ result_bit`）必须存在；稀疏合法子集仅当 `complete=False` | `RowAliasesGeometryTest` |
| unsigned 独立 manifest `spec_sha256`（或 `raw_sha256`）为 64 个 0 | 完整身份三元组的哈希必须是真实非零 sha256（不能仅凭字段存在） | `ManifestBindingTest.test_standalone_zero_identity_is_rejected` |
| audit index 保留已批准 `axiom_policy.sha256` 但把 `native_decide_provenance_required` 改为 `false` | 批准策略投影包含该字段并逐字段强制一致 | `AuditIndexBindingTest.test_native_provenance_requirement_cannot_be_flipped_with_approved_hash` |
| audit index 有 native 桩但 `native_provenance` 为空 / 全为 `fail` | provenance 键必须恰为审计公理集内的 native 桩，且判定全为 `ok` | `AuditIndexBindingTest.test_empty_native_provenance_map_with_a_stub_is_rejected`、`…test_native_provenance_fail_verdict_is_rejected` |
| 条件 resume：改嵌入 `spec.b.signed` 但保留原 `spec_sha256` | `identity_matches` 重算嵌入 `spec` 哈希并与记录哈希及请求规格核对 | `ResumeEmbeddedSpecIdentityTest.test_embedded_signedness_flip_with_retained_hash_is_rejected`、`ConditionalResumeIdentityTest.test_embedded_signedness_flip_with_retained_hash_is_refused` |
| 条件 resume：删除 `spec_sha256`/`spec_version` 触发 legacy 回退 | legacy 回退仅在真正 legacy 形状（无嵌入 `spec` 且无身份字段）下成立 | `ResumeEmbeddedSpecIdentityTest.test_identity_fields_removed_with_embedded_spec_is_rejected`、`ConditionalResumeIdentityTest.test_identity_fields_removed_with_embedded_spec_is_refused` |

### 5.2 精确限制（不再过度承诺）

- **unsigned build-manifest 无内嵌 `spec`**（`prepare_lean.py` 仅 signed 内嵌）：此时 `spec_sha256` 无法仅由该 artifact 重算；修订通过并列 `status` 的交叉绑定（`validate_build_manifest(..., status=…)`）覆盖。身份三元组**恒必需**（删任一字段即拒绝），单文件尚不能重算 `spec_sha256`；替代方案是让 producer 一律内嵌 `spec`（属 emitter 变更，超出本次范围）。
- **row-aliases 行几何**：`row-aliases.json`（搜索产物）按目标位**省略**不贡献的行，`prepare_lean.py` 的 `arithmetic-rows.json`（证明产物）才补齐完整行。修订据此接受任何“几何内的有序无重复子集”，仅在调用方声明 `complete=True` 时要求完整几何；提供 `spec`+`model` 时对**所有** model（`simple`/`radix2`/`radix4`/`radix8`）用 `partial_product_model.row_geometry` 重算几何：行号须在几何范围内，且“必填贡献行”（`shift ≤ result_bit`，即 `column_peel.frontier_tokens` 为搜索产物写出的行）必须存在——空行集不再被接受。`reference_sign`/`sign` 为 AIG 控制 literal（真实值如 10/521/2），schema 已放宽为 `integer≥0`。
- **native_decide 白名单按名字**：见 [M4-audit-native-decide-policy.md](M4-audit-native-decide-policy.md) §3.1 的残余限制与替代方案。

## 6. 冻结后的变更策略

- 冻结后新增/修改 schema 必须走**新契约版本**（`contract_version` 递增或新文件名 + 显式 reader），不得就地改旧 schema 或回填旧 payload。
- **本次变更说明**：原冻结被独立审计判定不通过后即已作废（本文件头部状态），W3/W8/W11 的修订均发生在**重冻结之前**，因此就地修订允许。修订内容为：`audit-index.schema.json` 增加**可选**字段（`audit_theorem`/`audit_theorem_type`/`verified_axioms`/`axiom_violations`/`axiom_policy`），对已有合法文档向后兼容；新增的 `axiom-policy.json` 为契约相邻的可审计文件。W11 不新增 schema 字段，只在语义 validator 收紧（策略身份、行几何、独立 manifest 零哈希）；W10 对 `axiom-policy.json`/`lean_build_graph.py` 的改动亦属就地修订（库外策略文件切分按名字）。已按 W11 HEAD 重新计算本文件 §1/§2 的全部 27 项哈希，重冻结时以之为基线（见上 W11 注）。
- 逻辑规格（`InputSpec` 字段/canonical/哈希）与 `WordSpec`/`AssumedSpec` 版本及 hash 输入保持不变。
- C++ 移植（阶段 5）以本冻结包为行为契约：同一输入须生成**有效且可被库外 Lean 独立审计的等价证明**；不要求中间产物逐字节一致。
