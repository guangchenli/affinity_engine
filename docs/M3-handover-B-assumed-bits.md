# M3 线 B Handover：常数位场景 B（条件定理）

> 你是线 B 的实现 agent，负责"常数输入位场景 B"：某些操作数 PI 在原始 AIG 中**仍然自由**，
> 只是外部环境假设它们固定，目标是证明 **`good(i) → C(i) = bit_k(A(i)×B(i))`** 的条件定理，
> 并完成 LRAT + 独立 Lean 审计。本文件自包含，读完即可开工。
> 上游总计划：`docs/M3-plan.md`（第 5 节）。本线单线串行 **B1 → B2 → B3**，**不拆子 agent**
> （transfer 边界必须单人负责，防 guard 透传）。

## 0. 你的角色与启动条件

- **启动条件**：**线 A 的 A1（both-signed simple 全证书）审计稳定（F1）之后**。原因：避免
  条件 transfer 与 signed 顶行同时修改证明边界。在此之前你可以做代码阅读与接口确认，
  但不要合入生产改动。
- **你独占的文件（全部新建）**：`search/cofactor.py`、`search/assumed_spec.py`、
  `search/transfer_check.py`、`search/emit_cofactor_transfer.py`、
  `search/prepare_lean_assumed.py`；以及 `run_with_lean.py` 的 `--assume` 分支。
- **不要碰**：
  - `prepare_lean.py` **内部**（你通过独立包装器 `prepare_lean_assumed.py` 调用它，
    降低与线 A/C 的冲突）；
  - `carry_*`/`sign_tail`/`certify_sparse_carry`/`check_terminal`/`receipt_route`（M3 不变量）；
  - `input_spec.py`（接口已冻结，你的外部假设放独立包装对象，不进 `InputSpec`）；
  - `tests/regression.py`/`baseline.json`（归线 D，改动需求提交给 D）；
  - signed 相关文件（线 A 独占）。
- **绝不做**：把 guard 层层透传到 row alias/carry edge/terminal；把条件当无条件出证；
  signed×assume 组合（留阶段 4，主动拒绝）。

## 1. 必读文档

- `docs/M3-plan.md`（总计划，重点第 5、8、9、11 节）
- `docs/new_feature_constant_input_bits.md`（**场景 A 与场景 B 的语义区分**，必读）
- `docs/M2-plan.md`、`docs/M2-progress.md`（场景 A 的实现与边界，`apply_fixed_bits`/keep 布局）
- `docs/algorithm-overview.md`（证明链，尤其前缀等价、Tseitin/LRAT 绑定）
- `docs/M3-handover-A-signed.md`（了解 F1 启动条件的来源）
- 代码：`search/aigio.py`（`Builder`/`encode_live`）、`search/booth_splice.py`
  （`Builder` 装原图前缀的模式）、`search/carry_edges.py`（`run_solver`）、
  `search/certify_sparse_carry.py`（`dimacs`）、`search/emit_terminal_bound.py`
  （`prefixDenote + pairSound` 模式）、`lean-foundation/OriginalAIG.lean`、
  `lean-foundation/PairCheck.lean`、`lean-foundation/TseitinLast.lean`、
  `search/input_spec.py`（`_fixed_picks`、strict loader、重复键/未知字段拒绝）

## 2. 范围

**做**：对仍自由但外部假设固定的 PI，构造 cofactor 图并复用场景 A 的无条件证明，最后用
一次 transfer 把结论搬回原图，得到 `good(i) →` 条件定理；`good` 为全部外部固定假设的合取。

**不做**：
- signed×assume、signed MAC、fixed×Booth/fixed×MAC 证书（越界组合留阶段 4）；
- 把缺失 PO 解释为常量 0；
- latch/trace/时序、guard 透传、共享前沿多终端；
- 改动 `InputSpec` 的 canonical 序列化（假设规格独立，不 bump `SPEC_VERSION`）。

## 3. 关键语义（先想清楚再动手）

| | 场景 A（M2 已做，你复用） | 场景 B（你的任务） |
| --- | --- | --- |
| PI 在网表中 | 已是常量（tie-off 生效） | **仍自由**，仅外部假设固定 |
| 定理形式 | 无条件 | **`good →` 条件** |
| SAT 是否加假设 | 不加 | **只在 transfer 边界加一次** |

**误把场景 B 当场景 A（不加假设就证）= 把条件成立误当无条件成立，是正确性事故。**
若假设矛盾（`good` 恒假）会产生 vacuous proof，所以矛盾假设必须**解析期拒绝**。

## 4. 设计决策 B-1（定死）：保留原始前缀的 cofactor 图 + 蕴含根 transfer

需求文档两条路（新增 transfer 证明层 / 构造保留原始前缀的组合图）中**选后者**：条件性被
压缩进**一个** SAT 查询和**一个** Lean 模块，完全复用 `prefixCheck`/`pairSound`/LRAT。

1. **cofactor 图构造（`search/cofactor.py`）**：`Builder(n)` 装入**原始门前缀**
  （`b.gates=G[:]`、`b.canon` 同 `booth_splice.run` 的模式），把被假设 PI 的 **fanin 使用**
  替换为 0/1 后**追加**重建锥（Builder 结构化简自动生效），PO 指向新 literal。
  PI 数量与编号不变（keep 布局，悬挂 PI 保留）。
  于是 `prefixCheck original cofactor = true` **天然成立**，cofactor 图上的场景 A 搜索产生的
  `augmented.aig` 继续保留 cofactor 前缀 → 前缀链 `original → cofactor → augmented` 全部可用
  `prefixDenote` 传递。
2. **cofactor 上搜索**：`cofactor_spec = apply_fixed_bits(request, picks)`（M2 现成，keep 布局），
  对 `cofactor.aig` 跑**现有完整场景 A 管线**（无条件 SAT/CNF/LRAT）。所有采样器自动满足
  固定位（M2 不变量）；B 类原始采样器看到悬挂 PI 自由（M2 裁决 1）。
3. **一次 transfer 查询（`search/transfer_check.py`）**：在 cofactor 的 augmented 图上构造
  `root = good ∧ (origPO ⊕ cofPO)`，其中 `good = ∧_picks (i lit = value)` 的 AIG 合取 cube，
  `origPO` 是原始 PO literal（前缀保留，故在 cofactor 图中有效）。用
  `certify_sparse_carry.dimacs` + `carry_edges.run_solver` 得 UNSAT + LRAT。
  **该查询的语义恰为 `good → origPO = cofPO`，无需 guard 透传。**
4. **Lean transfer（`search/emit_cofactor_transfer.py`）**：镜像 `emit_terminal_bound.py` 的
  `prefixDenote + pairSound` 模式，由 root 不可满足推出
  `good i → source.denote i origPO = F.denote i cofPO`。预计**不需要新 foundation 文件**
  （`PairCheck`/`TseitinLast` 已覆盖蕴含根形状；若 good cube 绑定检查不够，再加最小加法引理）。
5. **条件顶层（`search/prepare_lean_assumed.py`，独立包装器）**：先对 cofactor evidence 调
  `prepare_lean.py` 得无条件 `End2End.mult`（cofactor 图），再 emit transfer 并组合顶层：

  ```lean
  theorem multAssuming (i : Nat → Bool) (h : good i = true) :
    (source.outputs[order]?).map (source.denote i) =
      some (decide (resultBit i = 1)) := ...
  ```

  组合链：`prefixDenote original→cofactor`（h 下 transfer）+ cofactor `End2End`。
  定理名明确带假设（`multAssuming`/`macAssuming`），audit-theorem 相应改名。

## 5. 假设规格与身份（不动冻结的 InputSpec）

- `search/assumed_spec.py`：`AssumedSpec {base: InputSpec, picks: [(op,bit,val)],
  raw_sha256, cofactor_sha256}`；canonical JSON + `assumption_sha256`；strict loader 复用
  `input_spec._duplicate_key_hook`/`_reject_unknown` 模式；**矛盾/重复 picks 解析期拒绝**
  （复用 `_fixed_picks`）；假设位必须属于某操作数（拒绝无关 PI 假设，避免语义含糊）。
- CLI：`run_with_lean.py --assume OP:BIT=VAL`（可重复）。与 `--fixed` 可共存但**同位冲突拒绝**；
  `--assume` 与 `--input-spec` 组合以 spec 为权威、assume 叠加。
  编排：`out/cofactor/{cofactor.aig, assumption.json}` → 对 cofactor 跑 `run_search`（fixed spec）
  → `transfer_check` → `prepare_lean_assumed`。
- 身份：外层 status/manifest 携带**原始** `raw_sha256` + `assumption_sha256` + cofactor 运行的
  完整 identity 三元组；resume 对 `--assume` 不一致、cofactor 哈希不一致、嵌套 identity 不一致
  一律拒绝（先于 rebuild 目录创建）。cofactor 内层 resume 直接复用 M2 机制。
- **vacuous 防护**：矛盾 picks 解析期杀死；`good` 恒假不可能出现（不同 PI 的合取永可满足）；
  transfer 查询 SAT（原始图在 good 下不等价 cofactor）→ 拒绝出证。

## 6. 全局不变量（必须遵守）

1. **legacy 逐字不变**：连续 unsigned 与场景 A 的行为、产物、Lean 文本保持；
   `tests/test_partial_products.py` 与现有回归绿色。
2. **条件只在 transfer 边界处理一次**：不给 row alias/carry edge/endpoint/terminal 分别加 guard。
3. **identity 贯穿**：cofactor receipt、外层 status/manifest 全部携带 identity + 双哈希。
4. **采样不构成证明**：条件定理由 SAT/LRAT + 独立 Lean 审计闭合；`--no-cert` 仅求解器采信。
5. **缺位 PO 不当 0**；**signed×assume 主动拒绝**（留阶段 4）。

## 7. 任务拆解（按 PR）

### B-PR1：cofactor 前端 + 假设规格 + CLI（搜索级）

- 实现 `cofactor.py`、`assumed_spec.py`、`run_with_lean --assume` 编排。
- 测试：`tests/test_cofactor.py`——小宽度全 $2^n$ 赋值下 `cofactor(i) = raw(i[picks])`；
  `prefixCheck original cofactor = true` 断言；悬挂 PI 自由；矛盾/非法 picks 解析期拒绝
  （扩展 `test_constant_cli.py` 模式）。
- 交付：cofactor 上场景 A 搜索闭合（no-cert 与 certified 均可；certified 依赖 M2 simple 边界，
  Booth cofactor 证书同受 M2 边界限制，先 simple）。

### B-PR2：transfer 证书 + 条件顶层

- 实现 `transfer_check.py`、`emit_cofactor_transfer.py`、`prepare_lean_assumed.py`、
  `lean_build_graph` 的 audit-theorem 接线。
- 测试：`tests/test_conditional_end_to_end.py`——`good` 下等式 audited；定理名 `multAssuming`；
  manifest 双哈希。
- 交付：≥1 个 `multAssuming` 样例 LRAT + 独立 Lean 审计。

### B-PR3：负例/守卫/语料

- 错误假设值（transfer SAT → 拒绝，正对照可证）；无假设反例（原始图在 good 外存在反例，
  证明条件性不可去除）；resume 混用拒绝；signed×assume 主动拒绝。
- 语料：`examples/assumed_bits/` + `scripts/make_assumed_examples.py`；catalog 接入（提交给 D）。

## 8. 接口冻结点（开工前先与协调者确认）

- **F0**：`--assume` 旗标与 `AssumedSpec` canonical JSON 形状；`good` cube 的 AIG 编码；
  cofactor 输出目录与 identity/双哈希字段。
- **F1**：线 A 的 A1 审计稳定，你正式启动合入。
- cofactor 复用场景 A 的 `apply_fixed_bits`/keep 布局已冻结，不要改其语义。

## 9. 测试映射汇总

| 需求 | 测试 |
| --- | --- |
| cofactor 语义 | `tests/test_cofactor.py`：全赋值等价 + 前缀保留 + 悬挂 PI 自由 |
| 条件定理端到端 | `tests/test_conditional_end_to_end.py`：`good` 下等式 audited、`multAssuming`、双哈希 |
| 无假设反例 | 原始图在 good 外存在反例（SAT 见证），证明条件性必要 |
| 错误假设 | 假设值取反 → transfer SAT → 拒绝出证（正对照） |
| 矛盾/vacuous | 重复冲突 picks、非法位/值、未知条件字段解析期拒绝 |
| resume | 同 raw 不同 `--assume` 拒绝；cofactor identity 篡改拒绝；不创建 rebuild 目录 |
| 采样器 | cofactor 上全部 A 类采样器满足固定位（M2 测试覆盖 + 一条 cofactor 冒烟） |
| 与 signed 边界 | signed×assume 组合主动拒绝（留阶段 4） |

**线 B 验收闸门**：条件定理样例独立审计；无假设反例存在；错误/矛盾假设不可证；前缀链
Lean 核对；resume 拒绝混用；unsigned/场景 A 回归不变。

## 10. 风险与注意

1. **transfer soundness（最高）**：前缀错位或 vacuous 会把条件证据误当无条件。控制：矛盾
   picks 解析期拒绝；前缀保留构造使 `prefixCheck` 可 `native_decide`；transfer SAT 即拒绝；
   无假设反例测试证明条件性必要。
2. **guard 透传**：绝不把假设带进 alias/edge/terminal，否则漏传一层就破坏无条件性。
3. **M2 证书边界**：`prepare_lean.py:48-51` 只允许 simple 无加数固定布局；Booth cofactor
   证书留阶段 4，本线先 simple。
4. **resume/identity 混用**：原始 raw、assumption、cofactor 三层哈希都要核对，拒绝先于
   rebuild 目录创建。
5. **启动纪律**：F1 之前不合入生产改动，避免与 signed 顶行同时改证明边界。

## 11. 工作方式

- 在独立 worktree（建议 `m3-assumed`，分支 `m3/assumed-bits`）工作；foundation/toolchain 按
  `scripts/orca_create_worktree.sh` 的 hook 配置。
- 每个 PR 保持 legacy unsigned 与场景 A 回归绿色；输出目录用独立 `/tmp` 前缀；
  `--cpus`/`AFFINITY_ENGINE_CPUS` 控制预算。
- PR 顺序：B-PR1 → B-PR2 → B-PR3，F1 后启动；错误假设/矛盾假设/无假设反例（含正对照）
  是最终 soundness 门禁。
- 完成后向协调者提交：各 PR 链接、条件定理审计证据、负例/守卫矩阵、assumed 语料清单、
  遗留风险。
