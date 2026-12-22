# M5 修复线 A 状态 — 库外审计器 `ae-audit`（B3 错签 + 命题绑定）

- **工作树/分支**：本工作树 `guangchenli/m5-fix-audit`，基 `95630f2`（`docs/M5-audit-report.md` 所述候选 HEAD）。
- **修复范围**：`docs/M5-audit-report.md` §4（库外审计器 `ae-audit`）、§9.1、§9.2 的第 1、2 项与附录 A。即**只**处理「唯一库外审计器」的公理来源错签（阻断）与命题未绑定可信 spec（重大）；候选锁定、P4.8 cross-replay、Clang narrowing、G0/G3 门控等其余条目不在本修复线内。
- **CPU 预算**：单核全程（`--jobs 1 --cpus 1`，`AFFINITY_ENGINE_CPUS=1`，未 `taskset`）。
- **变更**：`audit/src/audit.cpp`、`tests/schema/test_cpp_audit.py`（新增回归）。

---

## 1. 修复内容

### 1.1 公理来源 introspection（§9.1，阻断）

原 `allowed_axiom`（旧 `audit.cpp:249–262`）**只按名字子串**放行 native 桩
（`find("._native.native_decide.")` ∧ `find(".ax_")`），完全不执行冻结策略
`native_decide_provenance_required=true` 所要求的来源校验，且比冻结正则
`native_decide_axiom_pattern` 更宽。修复后 `ae-audit`：

1. **内嵌与 `search/lean_build_graph.py` 等价的 Lean 环境自省程序**
   （`kNativeProvenanceProgram`）：`aeScanNativeProvenance`（每候选桩一行
   `NATIVE_PROVENANCE <完整名字> <判定>`）、`aeEmitAxiomIdentities`
   （`Lean.collectAxioms` 的无损结构化通道 `AE_AXIOM {json}` + 完整性哨兵
   `AE_AXIOM_END <count>`）、`aeEmitAuditType`。信任判定**只**使用结构化通道，
   不再反向解析人类可读的 `#print axioms` 文本。
2. **逐个候选桩校验来源**（与 Python 相同）：必须有真实的**非公理**父声明、
   其证明值**确实使用**该桩、桩具 `decide _ = true` 形状、并由可信求值器
   `Lean.Meta.nativeEqTrue` **独立复算为 `true`**。
3. **私有/公有碰撞判歧义**：判定以**完整**声明名反向为 `_private.<module>.<idx>.`
   折叠；查询名同时命中一个真实公有与一个真实私有桩时返回 `ambiguous` 并拒绝
   （`parse_native_provenance` / `private_suffix` / `native_provenance_verdict`，
   与 `lean_build_graph.py` 逐行对齐，含重复完整名的冲突判定）。
4. **强制冻结策略**：`native_decide_axiom_pattern`（冻结正则）与
   `native_decide_provenance_required=true`、`core_axioms`、`forbidden_axioms`
   在 `enforce_frozen_policy` 中与 `schemas/axiom-policy.json` 逐字段核对；任何
   替换/放宽（改宽正则、关掉 provenance、扩充 core）一律拒绝。

拒绝：手写 `…ax_1_1 : False`（无来源）、`…ax_1_1_extra`（不合冻结正则）、
`«propext✝»`（dagger，不剥离后缀）、私有/公有碰撞、缺失来源、策略替换。
接受：真 `by native_decide`（公有与私有）。

### 1.2 命题绑定（§9.2）

原命题重建（旧 `audit.cpp:351–355`）的 `product_bit`/`output_index` 取自
**生成器可控的 manifest**，spec 仅被重哈希。修复后：

1. 从**可信 spec**（InputSpec，或 AssumedSpec 的 `base`）解析
   `result_bit`/`output_index`（`extract_spec_binding`），并用 **spec 的位/序**
   重建命题（不再用 manifest）。
2. 与 manifest 交叉核对：`product_bit`↔`result_bit`、`output_index`↔
   `output_index`、operand `a/b` 宽度↔`input_widths`（缺失即拒绝），
   `c_width` 一致时核对。任一失配即拒绝。
3. **逐文件源码哈希绑定**：`compile_graph` 记录每个被独立编译的生成源码的
   sha256，写入审计 `index.json` 的 `proof_artifacts` 与 `stage-manifest.json`
   的 `files`（`AuditCheck.lean`、`lean-audit.log` 及全部生成模块）。

---

## 2. 附录 A 自包含 toy bundle 最小复现

复现脚本（自包含，Lean core，无需 PacSat）：仓库内 `scripts/m5_fix_audit_poc.py`
（`docs/M5-audit-report.md` 附录 A 同构；正对照 `retained` 以 `rfl` 证明重建命题，
攻击版把定理改为 `exact False.elim <手写桩>`）。

```bash
# 先构建库外审计器
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_AUDIT=ON && cmake --build build -j1
# 基线（未修复）审计器：用 git HEAD 版 audit.cpp 单独编译为 ae-audit-before
git show HEAD:audit/src/audit.cpp > /tmp/m5fix-audit-before.cpp
g++ -std=c++20 -O2 -I audit/src /tmp/m5fix-audit-before.cpp audit/src/support.cpp \
    -o /tmp/ae-audit-before
AE_AUDIT=/tmp/ae-audit-before python3 scripts/m5_fix_audit_poc.py   # 基线 -> 4 项错签
# 修复后审计器
python3 scripts/m5_fix_audit_poc.py                                  # 全部 PASS
```

**修复前（错签，复现报告 §4）**：`fake ax_1_1`、`loose ax_1_1_extra`、公有手写桩、
`spec result_bit=5 / manifest product_bit=0` 均 `independently_audited=true`（exit 0）。

```
[FAIL] fake stub ax_1_1: rc=0 audited=True ... verified_axioms=["Evil._native.native_decide.ax_1_1"]
[FAIL] loose stub ax_1_1_extra: rc=0 audited=True ... verified_axioms=["Evil._native.native_decide.ax_1_1_extra"]
[FAIL] public hand-written stub: rc=0 audited=True ... verified_axioms=["Foo._native.native_decide.ax_1_1"]
[FAIL] spec/manifest bit mismatch: rc=0 audited=True ... blocked=[]
SOME FAILED
```

**修复后**：正对照与真 native_decide `audited=true`；全部攻击 `rc=1 audited=false`。

```
[PASS] positive: rc=0 audited=True ...
[PASS] genuine native_decide: rc=0 audited=True ...
[PASS] fake stub ax_1_1: rc=1 audited=False ... "has no verified origin (fail:parent-Evil-missing)"
[PASS] loose stub ax_1_1_extra: rc=1 audited=False ... ["Evil._native.native_decide.ax_1_1_extra"]
[PASS] dagger propext: rc=1 audited=False ... ["propext✝"]
[PASS] public hand-written stub: rc=1 audited=False ... "has no verified origin (fail:parent-Foo-missing)"
[PASS] sorry: rc=1 audited=False ... ["sorryAx"]
[PASS] spec/manifest bit mismatch: rc=1 audited=False ... "specification result_bit 5 disagrees with the manifest product_bit 0"
ALL PASS
```

真私有/公有碰撞（`Child.lean: private theorem Foo := by native_decide`，攻击版加
`axiom Foo._native.native_decide.ax_1_1 : False`）：修复后
`native_provenance={"Foo._native.native_decide.ax_1_1":"ambiguous","_private.Child.0.Foo._native.native_decide.ax_1_1":"ok"}`，
`axiom_violations` 非空，拒绝。

---

## 3. 回归与验证（单核）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 新 C++ 审计器回归 | `python3 -m unittest tests.schema.test_cpp_audit -v` | **16 OK**（14.8 s） |
| Python 参考反例（对齐） | `AFFINITY_ENGINE_CPUS=1 python3 -m unittest tests.test_m4_w10_bindings tests.test_m4_w12_fixes tests.test_m4_w14_b3b1 tests.test_m4_w16_fixes tests.test_m4_w17_fixes` | **90 OK / 10 skipped**（181.9 s） |
| schema 套件 | `AFFINITY_ENGINE_CPUS=1 python3 -m unittest discover -s tests/schema` | **158 OK / 12 skipped**（154.7 s） |
| 主套件 | `AFFINITY_ENGINE_CPUS=1 python3 -m unittest discover -s tests` | **578 OK / 57 skipped / 1 环境失败**（731 s） |
| 构建 | `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_AUDIT=ON && cmake --build build -j1` | 成功 |
| CTest | `(cd build && ctest --output-on-failure)` | **8/8** |
| 审计器独立性 | `nm -C build/audit/ae-audit \| grep -c affinity_engine` | **0** |

**环境说明**：主套件唯一失败 `test_signed_negative.SignedResumeTest.test_resume_rejects_a_signedness_mismatch`
是**环境前置缺失**（本工作树未构建 PacSat：`run_with_lean.py` 报
`build the bundled toolchain first`），与本修复线无关（该测试不调用 `ae-audit`
或 `audit.cpp`）。P6 `reproduce.sh` 先 `(cd toolchain && lake build)` 再跑主套件；
本修复线未构建 PacSat 以省单核预算。

`tests/schema/test_cpp_audit.py` 覆盖：正对照；真 native_decide（公有/私有）；
弱化命题（spec 位真被使用）；spec/manifest 位失配；`output_index` 失配；缺
`input_widths`；spec 标识失配；sorryAx；手写 `…ax_1_1`；`…ax_1_1_extra`；
dagger；私有/公有碰撞（判 `ambiguous`）；策略替换（放宽正则/关 provenance、
扩 core）；逐文件源码哈希绑定。

---

## 4. 变更文件与边界

- `audit/src/audit.cpp`：内嵌 Lean 来源自省；结构化公理通道解析；冻结策略强制；
  spec→manifest→命题绑定；逐文件源码哈希。
- `tests/schema/test_cpp_audit.py`：上述 16 项回归（可从构建目录定位审计器二进制）。
- `scripts/m5_fix_audit_poc.py`：附录 A 最小复现（正/反例，`AE_AUDIT` 可指向基线二进制）。
- 本次证据快照：`/tmp/opencode/m5fix-audit/evidence/{audit-before.cpp,before.txt,after.txt}`。

**边界**：`native_decide` 来源判定以**完整环境名**为准（`Lean.collectAxioms`），
私有/公有同名折叠为 `ambiguous` 而拒绝（与 `lean_build_graph.py` 一致）；残余
「手写但命题真、父与形状均合法」的桩按 M4 政策信任，见
`docs/M4-audit-native-decide-policy.md`。候选锁定/P4.8 交叉验证/Clang narrowing/
其余门控不在本修复线 A 范围内。
