# M4 / F2 契约冻结记录

**状态：待修订（RETURNED FOR REVISION）——本冻结已作废。** 独立审计（codex/gpt-6.3-astra，[docs/M4-audit-codex.md](M4-audit-codex.md)）发现 `tests/schema/validator.py` 未落实身份/版本/定理绑定：`spec_version=999`、`spec_sha256=0…`、改定理名/位映射等变异均被接受，F2 不能作为 M5 行为契约交接。修复后须重跑冻结验收。

本记录落实 [M4 计划第 8 节](M4-plan.md) 的 F2 契约（拟作为 C++ 移植（阶段 5）的行为契约起点）。

## 1. 冻结范围与代码 SHA

| 项 | 值 |
| --- | --- |
| 冻结代码 SHA | `7857071eccfd8783cd438cfe0fb946d4d9f55e27`（M4 集成后 main；含 A P1–A4、B P4/P5、D P6/P7/D2/D3） |
| 契约索引 | `schemas/contract-v1.json`（`contract_version = 1`） |
| 集成门禁 | `bash scripts/build_foundation.sh` OK；`python3 -m unittest discover -s tests` → **297 OK (skipped=22)** |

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
| `row-aliases.schema.json` | `be6b97d09970f86cd3f409b59b8dd530b936a0a46819b932675f1a80c31e3eec` |
| `carry-index.schema.json` | `97e3de5c079241d7a8babb2c04bfb2cc09304512529237eca7eea3ad43528759` |
| `candidate-roster.schema.json` | `752613b7a35bc065a6d49c13d2ac552e568b68559982c1ffd29a05203640df1a` |
| `edge-receipt.schema.json` | `87dbbe6b22ad7789d13bea58037f1f14cc1d8ff360e120e1b2bbc4d8f9d9b899` |
| `terminal-receipt.schema.json` | `8dd82fc82b80a9a55bd9c5df3f4a23619cd41c42ffc52034a411c703de4369ab` |
| `transfer-receipt.schema.json` | `fc542f8bb43ccb51c02ce22639a550dcab9a198bacad81ed17284f03f3b0c2b9` |
| `build-manifest.schema.json` | `9191ab3f54b432273916c096bbf73a375381f42a751677b3c0886569ab174430` |
| `audit-index.schema.json` | `3f1505a9a0f1f5b89f46ae4d612b5498e8d9d109fc4934fd6fb6659d0c10d7d3` |
| `word-report.schema.json` | `ba47f76393c34557bcaef9b66272bdd6f04e149c2d81ce8ec15f3f411b9799d6` |
| `word-aggregate-manifest.schema.json` | `58848cab6d731cf231aa074984c83a87b6271f1a606974f3b641473cd4b7cc93` |
| `status.schema.json` | `0c6ef38d8ff1b002444f0f92041ba6d08d0ef01ffb4bff00d902a86981431f4f` |

语义 validator 与 golden fixture：

| 文件 | sha256 |
| --- | --- |
| `tests/schema/validator.py` | `245ce35671ba6d41e679e5f3a2a551e52ea8d06fe4da0a806d6c928dcc002b56` |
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

- **schema + 语义套件**：`tests/schema/` → 45 OK（含 `test_contract`、`test_artifacts`、`test_aiger_cnf`、`test_affine_rewrite`、`test_rup_lrat`、`test_python_cpp_diff`）；`tests/differential/test_contract_faults.py` → 17 OK。
- **干净目录重放**：`AE_F2_REPLAY=1` 的 producer→validator→Lean audit 重放 6/6 OK，**含一条 signed-MAC 证书**（空前缀，`End2End.mac`）。
- **结构+语义**：M4 新产物经 schema + validator 全绿——`examples/signed_mac/spec-*.json`、`examples/word/word-s-*.spec.json`（signedness 与 full/partial 都在）、以及各 receipt 变体（direct/guard/terminal split、transfer、word aggregate）。
- **变异失败正对照**：每类关键字段至少一个篡改被拒（`tests/differential` 与 `tests/test_differential_faults.py`）。
- **未知版本拒绝**，历史无版本格式按 legacy profile 接收。
- **证书有效性独立于 schema**：schema 合法 ≠ 证书有效；`independently_audited` 仍只由库外独立 Lean 审计器写入。

## 6. 冻结后的变更策略

- 冻结后新增/修改 schema 必须走**新契约版本**（`contract_version` 递增或新文件名 + 显式 reader），不得就地改旧 schema 或回填旧 payload。
- 逻辑规格（`InputSpec` 字段/canonical/哈希）与 `WordSpec`/`AssumedSpec` 版本及 hash 输入保持不变。
- C++ 移植（阶段 5）以本冻结包为行为契约：同一输入须生成**有效且可被库外 Lean 独立审计的等价证明**；不要求中间产物逐字节一致。
