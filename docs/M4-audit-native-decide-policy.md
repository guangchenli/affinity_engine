# M4 独立审计的 native_decide 信任边界（已批准）

**状态：已批准并落实（M4 W3，修复 codex 审计 [B3](M4-audit-codex.md)）。**

本文件明确 M4 独立审计（`search/lean_build_graph.py`）实际执行的公理白名单，以及
`native_decide` 对信任边界的扩大。白名单本身定义在可审计的
[`schemas/axiom-policy.json`](../schemas/axiom-policy.json)，审计器在每次审计时读取它；
修改信任边界必须修改该文件（可评审），因此不会因生成证明源而被隐式改变。

## 1. 审计器实际机制（修复后）

1. 编译生成的模块图（`build_plan`）。依赖 `sorryAx` / 编译错误的日志仍由 `BAD` 正则拒绝。
2. 编译并导入审计模块 `AuditGenerated.lean`：
   ```
   import <entry>
   #check <audit_theorem>
   #print axioms <audit_theorem>
   ```
3. **解析** `#print axioms` 输出里该定理**实际依赖**的（传递）公理集合，
   剥去 Lean 的环境标记（如 `✝`），逐条对照白名单：
   - 位于 `core_axioms` 或匹配 `native_decide_axiom_pattern` → 通过；
   - 命中 `forbidden_axioms`（`sorryAx`）或任何其它名字 → **该审计判失败**，
     `independently_audited` 不为 `true`；
   - 解析不到 `#print axioms` 报告 → 判失败（无法验证信任边界）。
4. 把 `audit_theorem`、`audit_theorem_type`、`verified_axioms`、`axiom_violations`
   与所应用的 `axiom_policy` 写入 `lean-audit/index.json`，供后续读者在不重跑 Lean 的
   情况下复检信任边界（`tests/schema/validator.py:validate_audit_index` 复核同一策略）。

### 1.1 反例（修复前被接受，修复后被拒绝）

```lean
axiom extraTrust : False
theorem bad : False := extraTrust
```

修复前审计器仅 `#check`/`#print axioms` + 正则，最终 index 仍写
`independently_audited: true`。修复后：

```bash
python3 search/lean_build_graph.py /tmp/<case>/Generated.lean \
  --roots /tmp/<case> --lean /usr/bin/lean \
  --oleans /tmp/<case>/oleans --logs /tmp/<case>/logs --audit bad
# 退出码 2；index: "independently_audited": false,
#        "verified_axioms": ["extraTrust"], "axiom_violations": ["extraTrust"]
```

回归测试：`tests/schema/test_f2_bindings.py:LeanAxiomPolicyTest`。

## 2. 批准的信任边界

| 类别 | 名字 | 来源 | 说明 |
| --- | --- | --- | --- |
| 核心公理（与计划 G2 一致） | `propext`、`Classical.choice`、`Quot.sound` | Lean 核心 | 计划原文只允许这三项 |
| **本次显式批准** | 匹配 `<decl>._native.native_decide.<suffix>` 的任意公理 | Lean `native_decide` 展开器 | 见下节 |

审计树/证书的实际依赖主要为框架的 `native_decide` 桩；例如 M4 的
`word-s-2x2-full` 聚合审计列出 200+ 项 `*_native.native_decide.ax_*` 依赖。因此把
`native_decide` 桩纳入白名单是**对计划 G2 信任边界的实质扩大**，此处显式记录并经本次
批准（否则 M4 的真实整字证书无法通过独立审计）。

## 3. native_decide 为何是"被信任"而非"被证明"

`native_decide` 用**编译后求值**替换内核的归约：当一个封闭的 `Bool`/`Decidable` 命题被
`native_decide` 证明时，Lean 为该求值引入一个公理（名字形如
`<decl>._native.native_decide.ax_<n>`）。该公理的正确性**不在内核中证明**，而是信任
编译的求值器（与信任编译器/工具链同级别）。因此：

- 这些公理名被审计器作为**已批准的信任**接受，而不是被验证为定理；
- 信任边界只在生成的可判定证书检查器（`CertifiedLRAT`/`screen_rup` 等）上生效，
  逻辑规格的数学等式本身仍由纯 Lean 引理（`propext`/`Classical.choice`/`Quot.sound`）
  与内核检查承担。

### 3.1 残余限制（精确说明）

白名单按**名字**判定 `native_decide` 桩。理论上，一段手工写入的
`namespace Foo._native.native_decide` + `axiom ...` 也能构造出匹配名字。缓解与替代：

- 生成器（emitter / `prepare_lean*`）从不书写 `_native.native_decide` 命名空间的
  `axiom`；`BAD` 正则同时拒绝 `sorryAx` 与编译错误；
- 审计的对象是**生成证明源的传递公理集**，而非任意第三方 Lean 文件；
- 若需要更强保证，替代方案是改为对 `#print axioms` 的桩名字再做一次与
  **Lean 版本/工具链哈希**的绑定（例如要求 `native_decide` 桩仅出现在工具链
  `PAC_SAT_LEAN_DIR` 的已编译模块命名空间下），或彻底禁用 `native_decide`、改用
  内核 `decide`（`decide` 走归约，不引入公理，但对大证书代价高）。
  当前 M4 选择显式批准名字白名单，并保留此说明。

## 4. 与冻结契约的关系

- `schemas/axiom-policy.json` 是新增的可审计文件（`policy_version = 1`）。
- `schemas/audit-index.schema.json` 新增 `audit_theorem`、`audit_theorem_type`、
  `verified_axioms`、`axiom_violations`、`axiom_policy` 字段（后者写入解析到的实际
  公理集与所用策略）。
- schema 合法 ≠ 证书有效：`independently_audited` 仍只由库外独立审计器写入，且现在
  额外要求其解析到的公理集在白名单内。


## W12 update — provenance check (fourth-audit fix)

The auditor no longer accepts a native stub by name alone. `search/lean_build_graph.py`
now (a) resolves the exact declaration identity via `privateToUserName` (the `#print axioms`
printed name), scanning only the actual axiom set of the audited theorem (fixing the
first-suffix-wins ambiguity), and (b) for each candidate `decide _ = true` stub,
**independently re-runs the trusted evaluator** (`Lean.Meta.nativeEqTrue`); a stub whose
proposition is false fails with `proposition-false`.

- Counterexample A (`axiom Foo._native.native_decide.ax_1_1 : decide False = true` plus a hand-written parent) → rejected (`proposition-false`).
- Counterexample B (`Other.Foo._native…ax_1_1` making `Foo._native…ax_1_1` pass) → rejected (`parent-Foo-missing`).
- Genuine `by native_decide` → still audited.

**Residual (unchanged trust boundary):** a hand-written stub whose axiom states a *true*
proposition can still pass — it asserts a true fact, so this is not unsound; the native
evaluator remains the trusted basis (re-checked with the same evaluator). Embedding a
fully generic re-check that avoids `native_decide` entirely is out of scope.
