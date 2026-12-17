# M3 最终结果

M3 的目标是在 AffinityEngine 的 SAT 搜索 + Lean 独立审计证明框架上，交付三块新能力，
并用回归/差分基建把它们钉死：

1. **signed 乘法器**（补码操作数）的简单与 Booth 证书；
2. **常数场景 B**：把若干输入位当作已知（`--assume`），以 cofactor + 一次 transfer
   查询得到条件定理；
3. **多输出 / 整字聚合**：`--module-prefix` 命名隔离、多位输出与整字/MAC/累加字定理；
4. **回归 / 差分校验**：三线语料接入 catalog、闭合率分类基线、故障注入。

执行方式：三条并行 worktree 线（A/B/C）+ 一条校验线（D），另用 codex/gpt-6.3-astra
对 signed 高位未闭合做只读根因分析，并据其结论新开修复线 E。

全部工作在本仓库 `main` 上，未推送前均在各线 worktree 本地提交。

---

## 1. 各线交付

### 线 A — signed（`m3-signed`）

- A-PR1 signed simple 参考构造、adapter、CLI 守卫、`row_layout`；
- A-PR2 signed simple 的 Lean 证书；
- A-PR3 signed Booth2/4/8 证书；
- A-PR4 mixed-signed 与 swap 端到端覆盖。
- 关键决策（A-1）：数据字零扩展、Booth recoder 符号扩展、修正行；Booth recoder 无需修正行。
- signed MAC 与 signed×fixed/sparse 主动拒绝（留阶段 4）。

提交：`073fb16` A-PR1、(C-PR1 cherry-pick `847b99d`)、`6b9ad95` A-PR2、`f0be31a` A-PR3、`3695500` A-PR4。

### 线 B — 常数场景 B（`m3-assumed`）

- B-PR1 cofactor 前端、假设规格、`--assume` CLI；
- B-PR2 一次 transfer 查询与条件定理 `multAssuming`；
- B-PR3 原始乘积 RHS、resume 守卫与 assumed 语料。
- 关键决策（B-1）：保留原始前缀的 cofactor 图 + 一次 `good ∧ (origPO ⊕ cofPO)` transfer；
  条件只在 transfer 边界处理；RHS 读作原始 `A(i) × B(i)`（productBridge）。

提交：`d0a26bd` B-PR1、`5c5aa0c` B-PR2、`5ac7a28` B-PR3。

### 线 C — 多输出 / 整字（`m3-word`）

- C-PR1 `--module-prefix` 命名隔离（含 guard-bridge 前缀 shadowing 与 unbraced template 修复）；
- C-PR2 `WordSpec`（双射/缺位/重名守卫）+ `run_word` + word 语料；
- C-PR3 整字聚合 `WordAggregation.lean`（`outputWord`、位→Nat 拼接引理）
  + `emit_word_aggregate`：`AffinityEngine.Word.End2End.word` / `wordMac`，回绕语义 `result i % 2^W`；
- C-PR4 映射守卫（错误映射阻断，含正对照）+ `run_word --report` 成本报告。

提交：`97de8af` C-PR1、`147406e` C-PR1 fix、`321f722` C-PR2、`91bad75` C-PR3、`b3ca9bc` C-PR4。
整字定理独立审计通过（公理仅 `propext / Classical.choice / Quot.sound`，无 sorry）。

### codex — signed 高位未闭合根因分析（`m3-signed-analysis`，只读）

现象：RevSCA/bms signed 乘法器**高位**输出默认预算下未闭合，报
`no_exact_carry_in_terminal_window`。codex 定位出完整因果链：

```
signed radix4 Booth 建模
  → 高位引入 signed 修正行（booth_splice.py:80-86，对应 -s_data·2^nb·A_u）
  → 修正信号无法映射回原始 AIG，保留在 augmented.aig（literal > 原始图范围）
  → 进位目标用 augmented 图计算，但精确进位拟合只用 original 图的门
  → cut 19..31 的进位目标超出原始门的整数仿射表达能力
  → 最高精确进位停在 cut 18（PO31 需 cut≥19，31-18=13 不满足窗口 <13）
  → no_exact_carry_in_terminal_window
```

关键证据：GF(2) 模 2 不可表示性检验（4096 组输入上原始门的仿射空间无法表示高位进位
目标的奇偶性，属**结构性不可表示**而非算法没找到）；加入修正行增强信号后必要条件全部满足。
修复方向（P0）：让精确进位拟合器使用 augmented frontier 信号。报告：
`docs/M3-signed-highbit-analysis-codex.md`。

### 线 E — signed 高位进位修复（`m3-signed-carry`）

- P0 主修复（`3a1c6ff`）：`fit_sparse_carry_ranked.py` 新增白名单 `frontier_augmented`
  （只取低于 cut 列、超出原始图范围的增强信号，不放整个增强图），渐进式 fallback
  （原始门 local LP → 前一列 → 邻近 6 列 → OMP/MILP），`AUGMENTED_COST=8` 优先原始门；
- P0 配套（`2fbfde1`）：`certify_sparse_carry` 范围检查允许增强进位项；逐项核对
  `prepare_lean`/`emit_edge_*`/`emit_terminal_bound` 的 Lean 回放兼容（都取自 augmented 图）；
- P1（`a25f9c1`）：Booth-stride 进位延续排序启发（仅排序、不删候选、不硬编码偶数 cut）。

### 线 D — 集成校验与回归/差分基建（`m3-regression`）

- Task 1 集成校验：合并后所有 opt-in 重型套件全绿
  （signed 24s / conditional e2e 1m43s / bridge-naming 10m11s / word-e2e 5 例 13m24s）；
- Task 2 回归 catalog：`regression.py` 新增 `word`/`assumed`/`bridge` 分派（`search` 语义不变），
  catalog 追加 12 word、4 assumed、1 bridge、signed 覆盖；
- Task 3 差分/故障注入：`tests/test_differential_faults.py`（篡改证书 result-bit → 审计拒绝、
  源码位翻转 → `--resume-lean` 拒绝，均带干净-通过正对照）；
- Task 4 基线报告：每例记录 `closure`（closed/terminal/budget/search）+ 预算元数据，
  产出 `tests/baseline_summary.json` 与 `docs/M3-D-baseline-report.md`。

---

## 2. 合并

三线提交后按 C → A → B 顺序合并进 `main`，解决 5 处共享文件冲突（均保留三线语义）：

- `emit_guard_bridge.py`：选 C 的 `PFX`（避免与 shift 变量 `P` 冲突）；
- `emit_math_join.py` / `emit_booth_math.py` / `prepare_lean.py`：选 A 新增的 signed 函数与分支；
- `run_with_lean.py`：合并 import；`reject_unsupported_signed` 保留 A 的新版（支持 signed Booth）
  并叠加 B 的 `--assume × signed` 互斥守卫。

合并后：`build_foundation.sh` 通过，**177 单元测试全绿**。

---

## 3. 验证证据

- **构建**：`bash scripts/build_foundation.sh` 通过（含 `WordAggregation`，公理仅三项）。
- **单元**：合并后 177 tests → D 收尾后 **181 tests OK (skipped=6)**。
- **opt-in 重型**：signed / conditional-e2e / bridge-naming / word-e2e 5 例全部 OK。
- **signed 高位修复**：
  - **16×16 `signed-bms_signed_multipliers_16bit-BP-AR-BL` PO31**：外部筛查逐边
    18→20→…→28 接受，终态 cut28 闭合；端到端 `independently_audited: true`，
    206 个 Lean artifact 全 pass、0 blocked，顶层定理 `AffinityEngine.End2End.mult` 审计通过；
  - **32×32 `…-32bit-BP-AR-BL` PO63**（最高位）：进位推进到 cut 60，端到端 Lean 审计通过，
    单核 `--cpus 1` 约 28 分钟；
  - **RevSCA 16-bit po31 基线**：修复后由 `terminal`（818s 未闭合）更新为
    **`closed`**（search 222s + Lean 151s）。
  - 负例/正对照：错误网表拒收、采样精确但错误的增强候选被认证拒绝、翻转增强项符号后拒绝
    （相邻 cut 仍正常）。
- **回归基线**（`tests/baseline_summary.json`）：46 例，闭合并分发 **closed 41 /
  terminal 2 / budget 2 / search 1**。

---

## 4. 提交历史（main）

```
c0cb320  M3 D: RevSCA 16bit po31 closes under the E signed-carry fix (catalog/baseline -> closed)
da549db  M3 D: task 4 — baseline closure classification, budget metadata and summary report
ca32756  M3 D: task 3 — differential fault injection (certificate tamper, source bit flip)
2e38498  M3 D: task 2 — regression catalog/runners for signed, assumed, word and bridge corpora
9affd63  M3 D: task 1 — integration verification of merged A/B/C opt-in heavy suites
a25f9c1  M3 E: prefer the Booth-stride carry continuation in retry scheduling
2fbfde1  M3 E: allow augmented carry terms in certify_sparse_carry range check
3a1c6ff  M3 E: fit exact carries over whitelisted augmented frontier signals
c2180b8  docs: codex signed high-bit carry analysis + line E handover
0b03b90  docs: M3 line D handover
c7d4827  Merge branch 'guangchenli/m3-assumed'
191ee9f  Merge branch 'guangchenli/m3-signed'
b85d9ce  Merge branch 'guangchenli/m3-word'
fcf1f2f  docs: M3 plan and handovers, algorithm overview update, foundation build order fix
```

线 A/B/C 的内部提交见各自 handover。

---

## 5. 遗留与后续

- **阶段 4 集成闸门**：signed × 常数 × MAC 组合回归（含 signed MAC 交叉项
  `2^(na+nb)·s_a·s_b`、整字 MAC）、**F2 schema 冻结**、C++ 移植契约。
- **signed 高位覆盖面**：PO31/PO63 已闭合；如需覆盖全部输出位（PO30、PO32、PO62 等）与另一张
  `SP-AR-BL` 网表，可补测；高位进位发现仍以逐列搜索为主，规模越大耗时越长（可考虑更宽的
  终态 fallback 或 signed 高位 repair/peel 重构，即 codex 的 P2/P3）。
- **RevSCA 32-bit** 高位默认预算行为待观察。
- 回归 catalog 的 word 用例在 180s fast 预算下不可靠，已置于 full 级。
