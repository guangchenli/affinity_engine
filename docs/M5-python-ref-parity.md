# M5 python 参考实现 v3 对齐（fast 回归修复）

**对象**：`search/` python 参考生成器；HEAD base `c991d7b`。
**目标门**：`python3 tests/regression.py --fast --layers l2,l3 --backend python --jobs 1 --cpus 1` 全过，且与冻结 baseline（`tests/baseline.json`）一致（无 `[regressions]`）。
**口径**：只改 python 参考实现（`search/`）。冻结基线 `schemas/`、`tests/schema/validator.py`、`search/lean_build_graph.py`、`tests/baseline.json`、`tests/regression.py`、`tests/regression_cases.json` 未动；`cpp/` 未动（并行线 W1）。全部真实 PacSat/AEAudit 支撑，无玩具替代。

## 0. 结果

诊断命令（默认 180s、单核串行、短 `/tmp` 根，与门一致）：

```
[suite] fast [layers] l2,l3 [backend] python [jobs] 1 [solver-seconds] 8 [cases] 25
... 25 例全部 l2=ok，其中 15 个 l3=true 例全部 l3=ok
[summary] 25 passing-expected case(s) ok, 0 failure(s)   # 无 [regressions]，退出码 0
```

| 用例 | 原状态 | 修后 | 整例墙钟 |
|---|---|---|---|
| `mac-u-2x3-c4:po0` | l3 `End2End failed`（类型不匹配） | l2/l3 ok | 29.8s |
| `mac-u-4x4-c8:po8` | l3 `End2End failed` | l2/l3 ok | 51.5s |
| `acc-next-u-4x4-a8:po0` | l3 `End2End failed` | l2/l3 ok | 27.8s |
| `signed-genmul_4x4_signed:po4` | l3 `End2End failed`（空 C 桥） | l2/l3 ok | 42.2s |
| `assumed-simple-4x3-a0` | l3 `End2EndAssuming failed`（未迁 v3） | l2/l3 ok | 41.7s |
| `assumed-simple-4x3-a0-b0` | l3 `End2EndAssuming failed` | l2/l3 ok | 37.7s |
| `assumed-simple-4x3-b0` | l3 `End2EndAssuming failed` | l2/l3 ok | 41.5s |
| `mac-u-8x8-c16:po16` | l2/l3 180s 超时 | l2/l3 ok | 136.5s |
| `simple-area-p8:po0` | l2/l3 180s 超时 | l2/l3 ok | 103.3s |
| 其余 16 例 | 原通过 | 仍通过 | ≤91.8s |

（墙钟为 `--keep` 复跑取值；同机浮动数秒。）

## 1. mac 无符号 C 操作数类型不匹配

**现象**：`proof-source/End2End.lean` 出现 `AEAudit.u i R.c`，而 `R.c : Option AEAudit.Operand`，`AEAudit.u` 期望 `Operand` → Lean “Application type mismatch”。影响 `mac-u-2x3-c4:po0`、`mac-u-4x4-c8:po8`、`signed-genmul_4x4_signed:po4`、`acc-next-u-4x4-a8:po0`。

**根因**：`search/prepare_lean.py::_audit_entry_unsigned` 用 `_audit_operand_bridge(nc,'c',...)` 直接把 C 当作 `R.c` 投影，得到 `AEAudit.u i R.c`。但 v3 语义里 `R.c` 是 `Option Operand`，加数求值走 `AEAudit.addendValue`（`Semantics.lean:77`，`some x => v i x` / `none => 0`）。C++ 参考 `cpp/src/emit_math.cpp::audit_end2end_unsigned:2280–2294` 从不投影 `R.c`：它把 C 物化为独立的 `cOp : AEAudit.Operand`（signed 路径同样如此），再用 `show AEAudit.addendValue i R.c = AEAudit.v i cOp` 桥接。python 侧漏了这一 unwrap，`_audit_operand_bridge` 也只会拼 `R.{field}`。

**修法**（`search/prepare_lean.py`）：
- `_audit_operand_bridge` 现按 `field ∈ {a,b,c}` 走 `R.{field}`，否则按给定操作数表达式（如 `cOp`）出命题。
- 无符号入口在有 C 时先 `abbrev cOp : AEAudit.Operand := { signed := false, width := nc, bits := [...] }`，`uC_eq/vC_eq` 针对 `cOp` 而非 `R.c` 证明。
- `resultRes` 的 unfold 补上 `InputSpec.product/InputSpec.addend`，再 `rw [show AEAudit.addendValue i R.c = AEAudit.v i cOp by unfold AEAudit.addendValue; simp only [R, req]]` 后接 `vC_eq`（对齐 C++ 语义）；无 C 分支保留 `simp [..., AEAudit.addendValue, Int.add_zero]` 化简掉 `addendValue i none`。

四个 mac 类 `End2End.lean` 现编译并通过 `ae-audit`，入口 `theorem mac : AEAudit.Claim R` 内核类型精确。

## 2. 有符号空 C 的 `addendValue none` 未化简

**现象**：`signed-genmul_4x4_signed:po4`（signed mult、无 C）`End2End.log` 报 `resultRes` 处 unsolved：
`(specA*specB + addendValue i none)%2^W = (specA*specB + specC i)%2^W`，`specC i` 未落到 0。

**根因**：`_audit_end2end_signed` 在无 C 时只 `simp only [R, req]`，未把 `AEAudit.addendValue i none` 与 `InputSpec.specC i`（`InputSpec.lean:82` `specC := 0`）化简到零。C++ `emit_math.cpp:2300` 对无 C 显式带 `AEAduit.addendValue`，python signed 分支缺此。

**修法**：无 C 时 `simp only` 追加 `, AEAudit.addendValue, AffinityEngine.InputSpec.specC, Int.add_zero`，与无符号路径对称。

## 3. 条件入口未迁 v3

**现象**：三个 `assumed-*` 例 `End2EndAssuming failed`（`Lean did not complete the conditional audit`；`external_terminal=conditional_transfer_unproved`）。

**根因**：D6 §3.4 / D8 B 记录，条件顶层仍是 v2 形状：`cofactorEnd` 从 `End2End.mult i` 拿到 `AEAudit.po R i = some (bit ...)`，但随即按旧命题 `cofactor.denote ... = decide (InputSpec.product i / 2^bit % 2 = 1)` 去 `rw [show cofactor.outputs[o]? = some ...]`，模式匹配不到 `AEAudit.po`（`End2EndAssuming.log` “Did not find an occurrence of the pattern `cofactor.outputs[0]?`”）。`prepare_lean.py` 已发 v3 无条件入口，但 `emit_cofactor_transfer.py` 的 `emit_top`/`_legacy_unsigned_top` 未跟进。

**修法**（`search/emit_cofactor_transfer.py::_unsigned_v3_top`，替换旧无符号条件顶层）：
- 在条件模块内从**原始** raw + base spec 重新物化 `abbrev originalR : AEAudit.Request`（`graph := source`，操作数按原始 `BitSource` 位表），即交付的是原始请求上的条件命题（设计 §184）。
- `cofactorEnd`：取 v3  cofactor 入口 `End2End.mult/mac i : AEAudit.Claim _`，`unfold AEAudit.po`、`rw [End2End.graphEq]` 把请求图接到 cofactor，`change …map…= _` 后用 `native_decide` 定位 PO literal 与 resultBit（`R.resultBit = {bit}`），得到 `cofactor.denote i cof_po = AEAudit.bit (AEAudit.result End2End.R i) {bit}`。
- `originalResultRes`：用复用自 `prepare_lean` 的 `_audit_operand_bridge` 把原始 A/B(/C) 的 `AEAudit.u/v` 桥到规范词，得 `AEAudit.result originalR i = original{Result,Product} i % 2^W`。
- `resultBridge`：`AEAudit.result End2End.R i = AEAudit.result originalR i`（经 `End2End.resultRes` + 逐操作数 `good` 下的 `_word_bridge`）。
- 顶层 `multAssuming/macAssuming (i) (h: good i = true) : AEAudit.po originalR i = some (AEAudit.bit (AEAudit.result originalR i) originalR.resultBit)`：`unfold po → native_decide 定 PO → cofactorTransfer → prefixDenote → cofactorEnd → resultBridge`。命题左右都用审计端 `AEAudit.po/result/bit`，不再是 `InputSpec.product` 旧形状。
- `prepare_lean_assumed.py` 的条件 manifest 补 `proof_interface_version=3`，与无条件 manifest 对齐（cofactor transfer 仍由 `transfer_check` 真实 LRAT 支撑，`emit_transfer` 不变）。

`assumed-simple-8x8-a0`（full 层）与三个 fast 条件例同走此路径；fast 层三例现 l2/l3 全 `ok`。signed 条件顶层（`_signed_top`）本次不改（fast 无 signed 条件例，属设计边界另线）。

## 4. 两个 l2 超时：根因与修法

**先排除“预算不足之外还有算法停滞”**：保留工件与 `--timeout 300` 复跑显示两例都在 180s 外正常闭合（`mac-u-8x8-c16:po16` 234.7s、修 v3 后 `simple-area-p8:po0` ~190s），`external_terminal=screened`、`lean_end_to_end=audited`。搜索阶段只占少数秒：

- `simple-area-p8:po0`：search 合计 ~5s（candidates 2.4 + edges 1.6 + …），墙钟其余几乎全在 Lean。
- `mac-u-8x8-c16:po16`：search 合计 ~49s，其余同样在 Lean。

故超时是**证书 Lean 阶段的墙钟成本**，不是 SAT/`solver_seconds` 不足，也不是搜索算法回归。进一步定位到两处 python 侧可消除的常数开销（非改冻结 timeout、非改搜索判定）：

### 4a. `v` 桥里 `simp only [R, req]` 触发 whnf 爆炸（正确性+速度）

修 v3 后 `simple-area-p8:po0` 的 `End2End.log` 报 `simp failed ... (deterministic) timeout at whnf, max heartbeats 200000`。根因：`_audit_operand_bridge` 的 `vlemma` 用 `simp only [R, req]` 化简 `AEAudit.v i R.a`（含 `if R.a.signed = true`），`simp` 为对 `u i R.a`（32 宽请求常量）求 whnf 而展开巨型 foldl，heartbeat 爆炸（宽度 32 才触发，故小例不复现）。
修法：改为 `have hsg : {op}.signed = false := by native_decide; rw [hsg]; simp only [Bool.false_eq_true, if_false, Int.sub_zero]`——先把 `if` 条件钉成 `false=true` 再定点化简，绝不 whnf `u`。隔离 `lean` 验证该写法对 32 宽请求即时通过。这也顺带修了 4a 类证明的稳定性。

### 4b. 逐模块 Lean 冷启动（每例 60~100 个模块 × 重复加载同一依赖）

`lean_build_graph.py` 每个模块独立起 `lean` 进程、独立把 `olean+roots+lean-path` 全部重导。`simple-area-p8:po0` 有 101 个模块（32 `FreshAlias` + 32 `FreshRow` + 数十 `Run_/CheckedBound_/CheckedEdge_`），`mac-u-8x8-c16:po16` 有 87 个——单核下每模块约 1–3s 的固定开销累计即超时主因。

修法（`search/prepare_lean.py`，纯生成端聚合，不改任何定理/证明/LRAT）：
- `_combine_row_modules`：把 `FreshAlias0..n`/`FreshRow0..n` 的命名空间体按序拼成单一 `rows/…/FreshRows.lean`（去重 imports），`InputSpec` 只 `import FreshRows`。
- `_combine_edge_modules`：把 `Run_*/CheckedBound_*/CheckedEdge_*` 边证书拼成单一 `CheckedEdges.lean`，改写 `WeightedChain` 等下游导入。
- 两类聚合**保留原始逐模块 `.lean` 文件**（命名隔离/发射回放测试仍可见），仅让被审计的导入图走聚合模块，定理声明、证明与公理集逐字不变（拼接后 `#print axioms` 与拆分一致）。

效果（同命令、180s 门）：`simple-area-p8:po0` 187.8s → **103.3s**；`mac-u-8x8-c16:po16` 208.2s → **136.5s**，两例进入 180s 门内 l2/l3 全 `ok`。

### 4c. 诊断：不是子步骤缺 deadline 也非 solver 预算

`carry_edges.py` 在 `conflicts>0` 时用 `max(seconds, CONFLICT_HANG_SECONDS)`，fast 的 `solver_seconds=8` 在冲突上限模式下非主控墙钟；两例搜索远未到该墙。`run_with_lean.py::command` 无 timeout，外层 harness 先杀进程——这解释了为何 `--layers l2,l3` 下 l2 也报 `timeout`（certified 单进程在 Lean 阶段被杀，`l2_outcome` 优先读 `result['timeout']`，`tests/regression.py:852–857`），并非 no-cert 搜索真跑满 180s。故本次不改冻结 timeout，而从生成端消除 Lean 墙钟，即已满足目标门。

## 5. 验证

- 单例（full 预算，`--keep`）：`mac-u-2x3-c4:po0`、`signed-genmul_4x4_signed:po4`、三个 `assumed-*`、两个超时例，均 l2/l3 `ok`。
- 定向批（fast，`--timeout 300`）：mac 四类 + 条件三例 + 两个超时例，全 ok。
- 完整目标门（fast，默认 180s，短 `/tmp` 根，`--jobs 1 --cpus 1`）：**25/25 ok，0 failures，无 `[regressions]`，退出码 0**。
- l1 回归命名兼容：`tests.test_word_naming.{test_prefixed_names_are_isolated,test_empty_prefix_reproduces_the_legacy_names}`、`test_word_bridge_naming` 通过（聚合保留原始逐模块文件）。
- 冻结面 diff 为空：`git diff --exit-code -- schemas tests/schema/validator.py search/lean_build_graph.py cpp tests/baseline.json tests/baseline_summary.json tests/regression.py tests/regression_cases.json` 无输出。

## 6. 改动清单

| 文件 | 改动 |
|---|---|
| `search/prepare_lean.py` | `_audit_operand_bridge` 支持独立操作数表达式 + `v` 桥改 `native_decide+定点化简`；无符号入口 C 走 `cOp`+`addendValue` 桥；有符号入口无 C 化简 `addendValue/specC`；新增 `_combine_row_modules`/`_combine_edge_modules` 聚合，`main` 调用 |
| `search/emit_cofactor_transfer.py` | 新增 `_unsigned_v3_top`（原始请求上的 v3 条件顶层：`originalR`/`cofactorEnd`/`originalResultRes`/`resultBridge`/`mult|macAssuming`），`emit_top` 无符号分支改走它；导入 `prepare_lean` 的桥工具 |
| `search/prepare_lean_assumed.py` | 条件 manifest 补 `proof_interface_version=3` |
