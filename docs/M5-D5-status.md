# M5 修复线 D5 状态 —— 可信命题↔交付定理绑定 + stale-olean 遮蔽 + 索引契约

- **工作树/分支**：`/home/phil/orca/workspaces/affinity_engine/m5-fix-d5`，分支 `guangchenli/m5-fix-d5`，基 `20ba701`（merge `guangchenli/m5-relock4`，其代码树＝R4 锁定的 `607f8a4`）。
- **依据**：`docs/M5-reaudit4q-report.md`（位于 `../m5-reaudit4q/docs/`，本工作树未收录）§1.1–1.5/§3、`docs/M5-reaudit2-report.md`（位于 `../m5-reaudit2/docs/`）§1.1/§1.3、`docs/M5-D2/D3/D4-status.md`、`audit/src/audit.cpp`、`audit/statement-schema.json`、`search/lean_build_graph.py`、`tests/schema/validator.py`。
- **修复范围**：`audit/src/audit.cpp`、`audit/statement-schema.json`（新增 `aig_module`）、`tests/schema/test_cpp_audit.py`、`scripts/m5_fix_audit_poc.py`（cpp/bridge 其余文件属修复线 E，未动；冻结的 `schemas/audit-index.schema.json` 未动）。
- **CPU 预算**：全程单核（`nproc=1`；构建/测试 `-j1`，驱动 `--jobs 1 --cpus 1`；`AFFINITY_ENGINE_CPUS` 未设；未用 `taskset`）。
- **版本**：GCC 15.2.0、Lean 4.31.0、CaDiCaL 2.1.3、Python 3.14.4。

---

## 1. 阻断 1：可信命题 ↔ 交付定理绑定（包内 support 定义）

**根因**（reaudit4q §1.1–1.3、reaudit2 §1.1）：审计器重建的入口命题
`(terminal.source.outputs[order]?).map (terminal.source.denote i) = some (decide (result_module.<fn> i / 2^bit % 2 = 1))`
两侧都取自**生成方定义**（`source.denote`、`InputSpec.product/result/resultNat`）。把 `source.denote := fun _ _ => false`、`product := 0`、`total := 0` 同时改成自洽的谎言，命题恒真、Lean 型检通过、`raw↔spec` 独立校验（电路与规格确实一致）也通过，于是**正确 AND 请求上的恒零/一致错误语义证明仍获签**；真实生成包换绑到另一自洽请求同样获签。

**修复**（`audit/src/audit.cpp` 新增「可信 raw AIG 绑定」）：审计器从**可信 raw 字节**独立解析出电路，并以**可信 schema 声明的 AIG 表示**（`aig_module`，默认 `PacSat`，提供 `Aig`/`aigEq`）重建一个 canonical 值 `aeSource`；随后生成一个**闭合、可机器求值的 Lean 义务**：

```lean
def aeSource : <aig_module>.Aig :=
  { ninputs := N, ands := #[(...)], outputs := #[...], aBits := #[], bBits := #[] }
example : <aig_module>.aigEq <terminal_module>.source aeSource = true := by native_decide
```

`<aig_module>.Aig.denote` 是**可信 foundation 语义**；`aigEq` 是数据等价。该义务在 `AigBindCheck.lean` 里单独 Lean 调用，失败即拒绝（理由 `the terminal source does not bind the trusted raw AIG …`）。因此：

- 交付的 `source` 必须是**从可信 raw 解析出的那一个电路**：改 `denote`/`outputs`/`ands`（或把 `source` 换成自定义结构）都会让 `aigEq`/义务不成立 → 拒绝；
- 入口命题的 RHS 算术 `InputSpec.<fn>` 由「LHS 已被钉成可信 AIG 输出」+「已独立验证 raw↔spec 一致」**共同钉死**：若 `InputSpec.<fn>` 被改成不等价的函数，命题成为**假命题**，除未批准公理外无法证明 → 拒绝（自洽的等价定义仍被接受，属正确行为）。

（该 raw-AIG 绑定之所以充分：审计器已独立证明 raw 电路实现可信 spec；LHS 被绑定为可信 AIG 后，唯一能证明入口命题的方法是让 RHS 与该可信位对每个输入一致，即算术被强制为可信算术。这与 D3/D4 自述的残余「`InputSpec.<fn>` 的 ∀-等价」方向一致，且无需另行为生成方算术造证明。）

**前后证据（同一 toy 包，仅把 `source.outputs` 改成 `#[0]`、`total`/`product` 改成自洽恒零；前＝HEAD 二进制 `ae-audit-before` + 旧 schema，后＝修复后）**：

| 输入 | 二进制 | `independently_audited` | `blocked.reasons` |
|---|---|---|---|
| 正确 AND 正对照 | HEAD | **true** | `[]` |
| 正确 AND 正对照 | 修复后 | true | `[]` |
| `source` 自洽恒零谎言 | HEAD | **true（错签）** | `[]` |
| `source` 自洽恒零谎言 | 修复后 | **false** | `the terminal source does not bind the trusted raw AIG …` |
| 脱离 AIG 的自定义 `source`（任意 `denote`） | 修复后 | **false** | 同上（`aigEq` 义务无法型检） |

**真实生成包换绑（复现 reaudit4q §1.3）**：用 `build/cpp/ae-run with-lean` 在 `examples/unsigned_irregular_shape/simple-1x1.aig` 实际生成并审计真实包（`End2End.mult`，获签）。复制 proof、清掉旧对象、把 manifest 的 raw/spec 换成另一自洽请求（raw＝`aig 1 1 0 1 0\n2\n`〔电路＝PI0〕、spec 的 B 改一位常数 1），保留全部 Lean 源码：

| | 二进制 | `independently_audited` | 说明 |
|---|---|---|---|
| 换绑包 | HEAD | **true（错签）** | 交付定理证的是 AND(PI0,PI1) |
| 换绑包 | 修复后 | **false** | `the terminal source does not bind the trusted raw AIG …` |
| 原始真实包（正对照） | 修复后 | true | `blocked.reasons=[]` |

**真实 `PacSat.Aig` 义务可直接机器求值**（`PacSat.fromFile` 的 opaque `original` 与 canonical 字面量）：

```lean
import PacSat.Aiger
example : PacSat.aigEq (PacSat.fromFile "<raw hex>" #[] #[]) 
          ({ ninputs := 2, ands := #[(4,2)], outputs := #[6], aBits := #[], bBits := #[] }) = true := by native_decide
```

---

## 2. 阻断 2：stale-olean 遮蔽

**根因**（reaudit4q §1.4–1.5、reaudit2 §1.3）：旧实现（`compile_graph`，`audit.cpp:225`）**原地**把生成模块编译到源码树下，并把**生成方 roots** 放进 `LEAN_PATH`。于是首根里的旧 `Dep.olean` 可遮蔽 `rows/Dep.lean` 中真正的未批准公理依赖；删除入口源码、仅留旧 `End2End.olean` 仍获签。

**修复**（`audit/src/audit.cpp`）：

1. 审计器把生成的全部模块编译到**自己的独占对象目录** `<out>/ae-oleans`（每次运行先 `remove_all` 清空），并按模块名建父目录。
2. **导入路径不再包含任何生成方 roots**：`LEAN_PATH = <out>/ae-oleans : <可信 foundation>`。生成方 roots 只用于「源码文件→模块名」（`-R`）与源哈希绑定，不作为对象来源。旧对象/缓存路径中的符号因此无法满足任何 import。
3. manifest 声明的**入口模块必须存在生成的源码**；缺失即拒绝（`the manifest entry module … has no generated source under the declared roots`）。
4. 新增 foundation 遮蔽防护：生成模块名不得落在 `<aig_module>.`（或 `Lean.`）之下（避免 rogue `PacSat/Aig.lean` 重定义 `Aig`/`aigEq`/`Aig.denote` 而绕过绑定）。

**前后证据（回归，`tests/schema/test_cpp_audit.py`）**：

| 用例 | HEAD | 修复后 |
|---|---|---|
| 删除 `End2End.lean`，首根仅留旧 `End2End.olean` | 旧对象可满足 import → 获签 | **拒绝**（入口源码缺失 / 编译失败） |
| 首根旧 `Dep.olean`（良性）遮蔽次根 `Dep.lean`（`axiom Unapproved`） | 入口经旧对象加载 → `axiom_violations=[]` | **拒绝**，`axiom_violations=['Unapproved'…]` |

---

## 3. 阻断 3：索引契约（冻结 F2 `validate_audit_index`）

**根因**（reaudit4q §3）：签发索引含额外**顶层**字段 `native_provenance`/`statement_binding`/`subchain`，被 `additionalProperties:false` 的冻结 `schemas/audit-index.schema.json` 拒绝；且 `blocked` 恒为非空对象、缺 `audit` artifact 与 `audit_theorem_type`、`axiom_policy` 不完整。

**修复**（`audit/src/audit.cpp` 重排 `index.json`，镜像 `search/lean_build_graph.py` 的、已被 F2 校验的形态，**不新增顶层字段**、**不改冻结 schema**）：

- `proof_artifacts` 按**模块名**键化（含入口模块=pass、`audit`=pass；`<aig_module>.` 前缀的生成模块被排除的例外见 §5）；状态只取 `pass`/`failed`。
- `native_provenance` 移入 `axiom_policy`（值域自由）；`statement_binding`/`subchain` 移入 `audit` artifact（额外成员被允许）。
- 顶层新增 `audit_theorem_type`（来自 `AE_AUDIT_TYPE` 结构化通道，已加入 `parse_audit_type`）。
- `blocked` 为空时输出 `{}`（冻结契约以「非空对象＝有阻断」判读）。
- `axiom_policy` 输出完整批准投影（`policy_version`、`core_axioms`、`native_decide_approved`、`native_decide_axiom_pattern`、`native_decide_provenance_required`、`forbidden_axioms`、`reject_all_other`、`sha256`、`native_provenance`）。

**前后证据**：

| 输入 | HEAD | 修复后 |
|---|---|---|
| toy 正对照索引 `validate_audit_index` | 拒绝（顶层额外字段） | **通过** |
| 真实包 `orig-out/index.json`（`validate_audit_index(manifest=…)`） | 拒绝（同上） | **通过**（`audit` artifact、`audit_theorem_type`、`axiom_policy.native_provenance` 齐备） |

（回归 `test_signed_audit_index_conforms_to_frozen_contract` 对签发索引直接断言 `validate_audit_index` 通过。）

---

## 4. 回归与套件（单核）

构建：

```bash
cmake -S audit -B audit/build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_AUDIT_INSTALL=OFF && cmake --build audit/build -j1
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_TESTS=ON \
  -DAFFINITY_ENGINE_BUILD_TOOLS=ON -DAFFINITY_ENGINE_BUILD_AUDIT=ON \
  -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root && cmake --build build -j1
```

| 项 | 命令 | 结果 |
|---|---|---|
| 审计器回归 | `AE_AUDIT=$PWD/audit/build/ae-audit python3 -m unittest tests.schema.test_cpp_audit` | **56 OK**（65 s） |
| schema 套件（含真实 C++ 驱动，需 built PacSat） | `AE_AUDIT=$PWD/audit/build/ae-audit python3 -m unittest discover -s tests/schema` | **208 OK / 15 skipped**（98 s） |
| schema 套件（无 PacSat） | 同上（未建 foundation） | **222 OK / 43 skipped** |
| 真实 C++ 驱动审计 | `tests.schema.test_cpp_run` | **8 OK**（638 s） |
| 主套件 | `AE_AUDIT=… PYTHONPATH=search PAC_SAT_LEAN_DIR=… python3 -m unittest discover -s tests` | **632 OK / 62 skipped**（234 s） |
| 差分 | `python3 -m unittest discover -s tests/differential` | **17 OK** |
| CTest | `ctest --test-dir build -j1` | **10/10** |
| Auditor POC | `python3 scripts/m5_fix_audit_poc.py` | **ALL PASS**（正对照 + 恒零谎言 + 脱离 AIG 源 + 删除入口源码） |
| 审计器独立性 | `nm -C build/audit/ae-audit \| grep -c affinity_engine` | **0** |

`tests/schema/test_cpp_audit.py` 新增（D5）：`test_rejects_consistent_zero_lie_in_source`、`test_rejects_detached_source_not_an_aig`、`test_rejects_entry_source_deleted_with_stale_object`、`test_rejects_stale_object_shadowing_dependency`、`test_signed_audit_index_conforms_to_frozen_contract`，并保留 D2/D3/D4 全部回归（含 13 输入穷举、65 输入 CaDiCaL miter、signed、UBSan 边界、公理来源/策略、入口归属、规格/身份严格性、畸形 AIGER）。

---

## 5. 变更文件与残余边界

- `audit/src/audit.cpp`：新增 `aeSource` 字面量构造与 `AigBindCheck.lean` 义务（`aig_literal`）；`compile_graph` 改为独占对象目录 + 导入路径排除 roots + 入口源码存在性校验 + `<aig_module>.` foundation 遮蔽防护；索引重排（键化为模块名、`audit` artifact、`audit_theorem_type`、`blocked` 空对象、`axiom_policy` 完整投影 + 内嵌 `native_provenance`、`statement_binding`/`subchain` 内嵌）；`parse_audit_type`。
- `audit/statement-schema.json`：`schema_version` 不变，新增 `aig_module`（默认 `PacSat`；toy 用 `ToyAig`）。
- `tests/schema/test_cpp_audit.py`、`scripts/m5_fix_audit_poc.py`：toy 改为自包含 `ToyAig`（`Aig`/`Aig.denote`/`aigEq`），正对照与非正对照重建，新增 D5 回归。

**残余边界（诚实记录）**：

1. **入口算术**未被单独重建为 canonical 表达式；其可信性由「raw AIG 绑定」+「独立 raw↔spec 一致性」+「入口命题必须为真」共同保证（见 §1）。等价的重定义被接受，不等价的定义使命题为假而被拒。子链的 `total`/`F`/`frontier` 仍属生成方定义，只单列为子链状态、**不参与 `independently_audited`**。
2. **foundation 遮蔽**防护只拒绝落在 `<aig_module>.`/`Lean.` 之下的生成模块；恰好名为 `<aig_module>` 的根模块被允许（自包含 toy foundation 需要）。更一般的「生成模块名与任意 foundation 模块重名」检测不在本次范围。
3. 真实端到端需要已构建的 PacSat/Lean foundation；本线在临时 `lean-foundation/*.olean`（未入库）上验证了真实包正对照、换绑拒绝与索引契约，随后已清除这些临时对象。
