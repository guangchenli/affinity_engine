# M4 最终结果

> ✅ **状态：已独立复审签收（SIGNED OFF）。**
> 经历了 7 轮独立对抗式审计（codex/gpt-6.3-astra × 5、kimi-k3.1-pro × 2；见 `docs/M4-audit-codex.md`、`M4-reaudit-codex.md`、`M4-reaudit3-codex.md`、`M4-reaudit4-codex.md`、`M4-reaudit5-codex.md`、`M4-reaudit6-kimi.md`、`M4-reaudit7-kimi.md`）。前几轮发现的 Blocker（B1 聚合身份归属、B2 signedness 守卫、B3 公理来源、M1–M6 等）经 W1–W16 逐条闭合。
> **最终结论**：kimi 于 `80ad4da` 判 **SIGNABLE**（本次复审范围全部 Fixed、无新阻塞/回归）。集成门禁 **490 tests OK (skipped=37)**，`git diff --check 8cd6a8f..HEAD` CLEAN，F2 冻结 27/27 哈希一致。F2 冻结与 P9 基线随之生效。

M4 的目标是在 AffinityEngine 的 SAT 搜索 + Lean 独立审计框架上，落实 [路线图阶段 4](new_feature_roadmap.md)（[计划](M4-plan.md)）：

1. **signed MAC**（signed 乘数 + 加数）参考构造与 Lean 证书；
2. **signed×assume×MAC** 条件组合（场景 B），RHS 为**原始** `S_a*S_b+S_c`；
3. **signed/fixed 整字**（`word`/`wordMac`/partial `conjunction`）；
4. **解除 M2 的 fixed/sparse×Booth/MAC 证书边界**；
5. **F2 契约**从实际产物补建并冻结；
6. 固定预算 **Python 基线**（搜索表 + 审计表）。

执行方式：协调者 + 三条实现线（A 算术/布局、B 条件/聚合、D 契约/回归）在独立 worktree 并行；A 与 B 的共享算术/emitter 前置经 codex/gpt-6-astra 只读复核后由 A 补齐。全部工作在 main 上，未推送前均在各线 worktree 本地提交。

---

## 1. 各线交付

### 线 A — signed 算术与布局（`m4-arithmetic`）

- **P1**（`eed9afb`）signed MAC 参考构造：行类型 `row_kinds`、正交叉行 `q = a.MSB∧b.MSB`（`shift=na+nb,width=1`）、signed C 权重 `S_c`、所有 reference/frontier 消费点、模型穷举。
- **P2**（`34f5a0e`）signed MAC Lean 证书：完整语义桥、交叉项/C 证明、顶层 `mac`、多模型审计。
- **P3**（`39bdff3`/`269dfc9`）解除 M2 的 fixed/sparse×Booth/MAC 证书边界 + 负例对照（缺交叉项 / 缺 signed-C 负权）。
- **A2 共享前置**（`df83853`/`4b0697e`/`52abad3`/`68a8bc0`）：`wordS_extend`/`word_extend`（`BoothArithmetic`）、`signedMulExpand`/`signedMacExpand`/`crossTermModZero`/`dropCross`（`SignedArithmetic`）、生成的 `FreshWord.wordS_aInput`/`word_aInput` + `recoderLits` 总是-emit、规范桥 `resultNat_spec`（宽 exact / 窄 mod）、fixed-sign cross row 的 `r{j}` 修复。
- **A3**（`bcfc795`）signed swap 搜索携带交换后的 signedness/cross（`booth_candidates.py`）；常量 C 符号在 `cLinear` 归一。
- **A4**（`6a1f487`）`_result_nat_spec` 的 `FreshRow` 引用改为带 `--module-prefix`（修 signed 整字回归）。

### 线 B — 条件与整字组合（`m4-compose`）

- **P5**（`21946ca`/`df15910`）signed simple 与 fixed/sparse 整字 `word`/`wordMac`（外延 `aInput` 相等 + `read_getD_congr`）。
- **P4**（`06154aa`）条件组合：`_word_bridge` 逐 `BitSource` 对齐、`multAssuming`/`macAssuming`、非空前缀修复。
- **P4 signed**（`9b18bb3`）`_signed_top` 借 `resultNat_spec` 把 cofactor 的 `specA/B/C` 逐位搬到**原始** `S_a*S_b+S_c`。
- **收尾**（`9213686`/`bd14b05`）常量 C 符号 `_addend_wordof` + signed swap/C-sign 条件审计。

### 线 D — 契约 / 回归 / 基线（`m4-contract`）

- **P6**（`c2693d2`）F2 schemas + 语义 validator + contract golden。
- **P7**（`6671a87`）必要组合三层矩阵、差分/故障注入（`tests/differential/`）。
- **D2**（`4985651`/`19bb144`/`c1a1342`）G6 集成回归、F2 覆盖 M4 新产物、G8/P9 候选基线（分母 331）。
- **D3**（`dd8b9d5`/`7987fa5`）翻转 signed/fixed 整字用例为 pass、逐例审计证据、P9 定稿（分母 339，blocked 0）。

### codex / gpt-6-astra — 只读复核

复核 A2 前置的正确形式（`wordS_extend`、`signed*Expand`、`crossTermModZero`/`dropCross`、外延 reader 等式、`resultNat_spec` 及省-cross 的模桥），给出可编译陈述。审查记录随 A2 落地。

---

## 2. 合并

各线提交后按顺序合并进 main：A(P1–P3) → A2 → B(P4/P5) → A3 → B signed 条件 → A4 → D(P6/P7) → D2 → D3。共享面冲突有限（`run_with_lean.py::run_assumed` 的守卫解除由 B 在协调者标注行内完成；`emit_math_join.py` 的 `resultNat_spec`/交叉行由 A 独占）。

合并后：`bash scripts/build_foundation.sh` 通过，**297 单元测试 OK (skipped=22)**。

---

## 3. 验证证据（按闸门 G0–G8）

- **G0 事实/兼容快照**：`docs/M4-P0-baseline.md`；统一 signedness 判定（含 C-only signed）。
- **G1 参考数学**：`tests/test_signed_mac.py` 小位宽**全输入穷举**对照 `InputSpec.result_value`；`minneg*minneg`、C-only signed、交叉项高位反例。
- **G2 signed MAC 证书**：simple/radix2/4/8、mixed/swap、signed C、宽结果，LRAT + 独立 Lean 审计。
- **G3 M2 清偿**：fixed/sparse×各模型×MAC 代表例审计；keep/compact、符号常量、C 固定位。
- **G4 条件组合**：signed `multAssuming`/`macAssuming` 引用原始 A/B/C；符号位 assume 0/1；C 普通位与符号位 assume；mixed swap（`swap_operands=True`）；无 good 有反例且 good 可满足；错误假设非一律失败；prefix/resume 拒绝。**条件 resume 现复用 fresh 路径的完整身份校验**（`search/run_with_lean.py` 对保存的 cofactor 搜索状态重算并比对 `sha256/raw_sha256/spec_sha256`；清零任一即 rc=2，回归见 `tests/schema/test_f2_bindings.py::ConditionalResumeIdentityTest`）。`AE_SIGNED_ASSUME=1` 下 `tests.test_conditional_end_to_end` 全绿。
- **G5 整字/acc**：signed/fixed word 与 wordMac、全 W 位含最高进位、partial 仅 `conjunction`、错误映射拒绝。`AE_WORD_E2E=1` → 7 tests OK；**6 例 signed/fixed full word + 6 例 partial 全部 `independently_audited`（`word`×3 / `wordMac`×3 / `conjunction`×6）**，均有留存 `word-report.json`（每位的 search/lean 秒见 [D 报告 G5 表](M4-D-baseline-report.md)）；blocked 0。（此前本文件与 D 报告曾写作"6 full + 1 representative partial"，与冻结 summary 的 12/12 不一致，此处按实际证据统一。）`acc-next-u-4x4-a8` 为**单 bit** `End2End.mac`，非整字 `wordMac`。
- **G6 集成回归**：旧 unsigned l1/l2 不变（唯 `simple-area-p8:po0` 为 fast 180s 预算 wart，full 预算下 audited，非回归）；M3 E 高位 **16-bit PO31 / 32-bit PO63 均 audited**；legacy unsigned Lean 文本 13/13 文件字节一致。
- **G7 F2**：见 [F2 冻结记录](M4-F2-freeze.md)；schema+语义套件、`AE_F2_REPLAY` 干净重放 **6/6 测试通过**（其中 **4 项为 no-cert producer→validator 校验**，仅后 2 项 `test_certified_lean_audit_replay` / `test_certified_signed_mac_replay` 是 Lean 证书重放，**不是 6 份 Lean 证书**）、未知版本拒绝。
- **G8 基线**：`tests/baseline_summary.json`（candidate）—— 分母 **339**，`counts closed=59 / terminal=2 / budget=2 / search=1`，`proof_outcome audited=35`，**blocked 0**；搜索表（no-cert）与审计表分开，预算/环境回读齐全。**边界**：`blocked=0` 仅覆盖实际运行的 49 条记录，20 条 l3 标记用例本轮未运行、15 条为冻结历史记录（无独立维度）；分母 339≠已验证，见 D 报告的对账小节。

**端到端独立审计要点**（顶层定理、无 `sorryAx`、公理为 `propext/Classical.choice/Quot.sound` + **显式批准**的 `native_decide` 信任边界，见 [M4-audit-native-decide-policy.md](M4-audit-native-decide-policy.md)；审计器现解析 `#print axioms` 的实际公理集并强制 `schemas/axiom-policy.json`，非白名单公理判失败）：

| 能力 | 代表例 | 顶层定理 |
| --- | --- | --- |
| signed MAC 单 bit | `m4-signed-mac-{2x2,3x2,radix4,fixed}` | `AffinityEngine.End2End.mac` |
| signed×assume×MAC | `scenario-b-signed-mac` | `AffinityEngine.End2EndAssuming.macAssuming` |
| signed 整字 | `word-s-{2x2,2x3}[-c2]` | `Word.End2End.word` / `wordMac` |
| signed fixed 整字 | `word-s-fixed-{2x3,c5}` | `Word.End2End.word` / `wordMac` |
| partial | `word-s-*-partial` | `Word.End2End.conjunction` |
| E 高位 | 16-bit PO31 / 32-bit PO63 | `AffinityEngine.End2End.mult` |

---

## 4. F2 冻结

见 [docs/M4-F2-freeze.md](M4-F2-freeze.md)：原冻结代码 SHA `7857071`，`schemas/contract-v1.json` + 16 个 `*.schema.json` + validator + golden 的哈希清单，兼容策略与每类 receipt 的 producer/consumer，G7 验证证据与冻结后变更策略。**说明**：原 F2 冻结经独立审计退回后由 W3 修订（本文件哈希已在 freeze 记录中更新），修订落实身份/版本/定理/映射/跨文件绑定与公理白名单（B3）；待重跑冻结验收并重审计后签收。

---

## 5. 提交历史（main，自计划提交起）

```
7857071 Merge guangchenli/m4-contract (M4 D3: signed/fixed whole-word green, P9 candidate)
7987fa5 M4 D3: signed/fixed whole-word certificates green; blocked cleared to 0
eacfffa docs: record native_decide reduction / module-olean reuse as future optimization O2
2dcd60a Merge branch 'main' into guangchenli/m4-contract
dd8b9d5 M4 D3: flip signed/fixed whole-word cases to pass after the A4 prefix fix
32e287e docs: record whole-word shared-frontier multi-terminal proof as future optimization O1
6a1f487 M4 A4: resultNat_spec uses the module prefix for FreshRow (fix signed whole-word regression)
c1a1342 M4 D2: G8 — candidate baseline summary and M4-D baseline report
19bb144 M4 D2: G7 — F2 contract covers the M4 signed-MAC and signed-word specs
4985651 M4 D2: G5/G6 harness — signed-MAC corpus, M4 catalog cases, runner fixes
bd14b05 M4 B: P4 signed conditional finishing — constant C sign + signed swap audits
bcfc795 M4 A3: signed swap search carries exchanged signedness/cross; fold constant C sign in cLinear normal form
9b18bb3 M4 B: P4 signed x assume x MAC conditional transport (original S_a*S_b+S_c)
9213686 M4 B: conditional negatives + corpus coverage notes (no line-A prerequisite)
68a8bc0 M4 A2: fix sparse unsigned word_aInput proof
52abad3 M4 A2: word_extend + word_aInput and resultNat_spec for unsigned recoder; gate #print
4b0697e M4 A2: emit wordS_aInput geometry lemma, resultNat_spec bridge, fix fixed-sign cross row
df83853 M4 A2: shared line-A arithmetic lemmas (wordS_extend, signed expand/mod bridges)
df15910 M4 B: P5 signed fixed/sparse whole-word aggregation (word/wordMac)
06154aa M4 B: P4 conditional composition (unsigned MAC + general operand bridge)
21946ca M4 B: P5 signed whole-word aggregation (word/wordMac)
5ab0c22 Merge branch 'guangchenli/m4-arithmetic' (line A P1-P3)
269dfc9 M4 A: P3 negative controls
39bdff3 M4 A: P3 lift fixed/sparse certificate boundary
34f5a0e M4 A: P2 signed MAC Lean certificate
6671a87 M4 D: P7 — necessary-combination regression, three-layer matrix and fault injection
eed9afb M4 A: P1 signed MAC reference construction
c2693d2 M4 D: P6 — F2 schemas, semantic validator and contract golden
6e694dc M4 P0: unify signedness detection (C-only signed) and guard signed wide results
f786547 docs: M4 plan (integration gate, proof-semantics closure and F2 contract)
```

---

## 6. 遗留、明确不做与未来优化

**明确推迟（解析期精确拒绝，非缺口）**

- 条件整字（multi-PO under `--assume`）：本期不交付，入口拒绝，不得降级为无条件聚合。
- `--fixed` + `--assume` 的原始 sparse 布局：**精确拒绝**（`search/run_with_lean.py` 在解析期、任何工具解析之前拒绝**任何** `--fixed`+`--assume` 组合，且不被 `--no-cert` 绕过；先前的 disjoint 反例 `--fixed a:0=0 --assume b:0=0 --no-cert` 已不再 reach 执行/静默跳过 transfer）。回归见 `tests/test_m4_w7_bypasses.py::ParseTimeRejectionTest`。
- signed 跨 model/swap 整字聚合：要求统一 model/swap，否则拒绝。

**已知边界（已记录，非阻塞）**

- `simple-area-p8:po0` 在 fast 180s 预算下超时、full 预算下 audited（预算 wart）。
- main 中**无**专门的 E「翻转增强 literal」负例测试（机制由 RUP 重认证 + P6 LRAT-tamper golden 覆盖）。
- ~~signed simple 整字在 `a_width > b_width` 命中 `prepare_lean.py` 中间行补行缺口（语料规避）~~ —— **已由 W2 M1 修复**：`prepare_lean.reconstruct_rows` 按真实 row ID 重建完整行列表（`tests/test_m4_w2_row_geometry.py`）。
- **unsigned sparse 整字最高进位的 `RawTerminal.closedFromCarry` 最终 `omega`**（`emit_terminal_bound.py:107`）仍不闭合（`sorryAx`）；属 foundation 线，见 [D 报告 W4 复核](M4-D-baseline-report.md)。
- full/hard-tier legacy unsigned l3 语料本轮未重跑（显式排除，历史分类保留在冻结 `tests/baseline.json`）。
- 回归 catalog 的 word 用例在 fast 180s 预算下不可靠，已置 full 级。

**未来优化（性能，非里程碑，见 [路线图](new_feature_roadmap.md)）**

- **O1**：整字共享前沿多终端证明（消除逐位 N× 重复搜索）。
- **O2**：削减证明编译的 `native_decide`（换 `decide`/`norm_num`，并缩小信任公理集）与复用内容相同的生成模块 olean——实测搜索仅 ~3s/位，Lean 侧 ~45–64s/位，O2 是当前整字/证书耗时的主因。

---

## 7. M5 入口

M5（C++ 完整移植）只能在 G0–G8 签收后启动，以 [F2 冻结包](M4-F2-freeze.md) + 固定预算 Python 基线为行为契约。移植须生成**有效且可被库外 Lean 独立审计的等价证明**，不要求中间产物逐字节一致；Python 继续作为行为 oracle，独立 Lean 审计是最终可信结论来源。

---

## 8. W13 修复线（第四次复审）

第四次独立复审（[docs/M4-reaudit4-codex.md](M4-reaudit4-codex.md)）判 M5 / 条件 resume / N2 为 Partially。W13 落实的库内修复（**B1/B3 仍归 W10/W12，未在本线收口**）：

- **M5 native 来源强制**（`tests/schema/validator.py`）：已批准策略投影纳入 `native_decide_provenance_required` 并逐字段强制；审计 index 的 `native_provenance` 必须非空、键集恰为 `verified_axioms` 中的 native 桩、判定全为 `ok`。负例见 `AuditIndexBindingTest`（3 个）。
- **条件 resume 身份**（`search/input_spec.py`）：`identity_matches` 重算嵌入 `spec` 的哈希并与记录哈希及请求规格核对；legacy 回退只在真正 legacy 形状（无嵌入 `spec` 且无身份字段）下成立。负例 + 正例见 `ResumeEmbeddedSpecIdentityTest` 与端到端 `ConditionalResumeIdentityTest`。
- **N2 空白**（`scripts/make_signed_mac_examples.py`、`examples/signed_mac/manifest.csv`）：manifest 生成改用 `\n` 行尾并重生成，`git diff --check 8cd6a8f..HEAD` 干净。
- **M6 预算标注**（`tests/regression.py`、`docs/M4-D-baseline-report.md`）：纯 `requested` 回退分支在子产物完全缺失时可达；文档不再声称冻结 summary 记录已带 `budget_source`（64 条为加标注前的历史快照）。

修复后 `python3 -m unittest discover -s tests/schema` 全绿（104 tests, 2 skipped）。
