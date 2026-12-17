# M3 线 C Handover：多输出 / 整字聚合

> 你是线 C 的实现 agent，负责把 AffinityEngine 目前"一次只证明一个 PO 的一个结果位"扩展为
> **逐 PO 独立证明 + 命名隔离 + 可独立审计的聚合字定理**，交付 unsigned 整字与 MAC/acc 整字
> 的 LRAT + 独立 Lean 审计。本文件自包含，读完即可开工。
> 上游总计划：`docs/M3-plan.md`（第 6 节）。先正确性后优化。

## 0. 你的角色与启动条件

- **启动条件**：M1 unsigned MAC 单 bit 完整证书已完成（已满足，立即开工）。
- **你独占的文件（多数新建）**：`search/word_spec.py`、`search/run_word.py`、
  `search/emit_word_aggregate.py`、`lean-foundation/WordAggregation.lean`、
  各 emitter 的 `--module-prefix` 机械改名、word 语料生成脚本。
- **你的 PR 顺序**：**C-PR1（`--module-prefix` 机械改名）是全仓最先合入的 M3 PR**，
  然后 C-PR2（word 规格 + 包装器）→ C-PR3（聚合 + 审计）→ C-PR4（守卫/负例/成本报告）。
- **不要碰**：
  - emitter 的**算术内容**（归线 A；你只改模块名/namespace/import 的前缀，纯机械改名）；
  - `carry_*`/`sign_tail`/`certify_sparse_carry`/`check_terminal`/`receipt_route`
    （M3 不变量；只有 C5 共享前沿优化才允许碰，且需单独立项）；
  - `prepare_lean.py` 的**算术与 signed 逻辑**（归线 A；你只加 `--module-prefix` 与聚合接线）；
  - `tests/regression.py`/`baseline.json`（归线 D，改动需求提交给 D）；
  - B 线的 cofactor/transfer 新文件。
- **可选子拆分**：C-PR1 合入后，可拆 wrapper agent（word_spec/run_word）与聚合 Lean agent
  （WordAggregation/emit_word_aggregate）并行。

## 1. 必读文档

- `docs/M3-plan.md`（总计划，重点第 6、8、9、11 节）
- `docs/new_feature_multiply_add.md`（"多输出和完整结果"一节）
- `docs/new_feature_accumulation.md`（"多输出是实际验收中的额外工作"一节）
- `docs/new_feature_roadmap.md`（阶段 3 冲突管理、风险 2：整字聚合缺位/重名/乱序）
- `docs/M2-plan.md`、`docs/M2-progress.md`（格式与边界）
- `docs/algorithm-overview.md`（单 bit 证明链）
- 代码：`search/prepare_lean.py`（模块生成与 manifest）、`search/receipt_route.py`、
  `search/check_terminal.py`、`search/run_with_lean.py`、`search/lean_build_graph.py`、
  `run_example.py`、`tests/regression.py`

## 2. 范围

**做**：
- 逐 `(output_index,result_bit)` 独立运行现有入口，产物/审计按 PO 隔离；
- `--module-prefix` 使命名空间可隔离，多次运行产物可共存于同一 Lean root；
- 完整有序 PO 到位号映射 + 位向量到 Nat/Int 拼接 + 可独立审计的聚合字定理
  （unsigned 整字、MAC/acc 整字）；
- 缺位/重名/乱序守卫与错误映射负例；逐位成本报告。

**不做**：
- **共享前沿多终端优化**（额外 4–9 人日）——仅当逐位重复搜索成本实测成为瓶颈后单独立项
  （C5 闸门），默认不投入；
- signed MAC、signed×常数组合（留阶段 4）；
- latch/trace/时序累加；
- 把缺失 PO 解释为常量 0（**缺位只能声明列出的位**）。

## 3. 代码现状（已逐条核对）

1. **单输出结构**：`check_terminal.py`、`receipt_route.read_route`、`prepare_lean` 一次只处理
   一个 `(output_index,result_bit)`；生成的 Lean 模块名固定（`FreshRawInput`/`FreshWord`/
   `FreshRow{j}`/`InputSpec`/`WeightedChain`/`End2End`），**多次运行产物无法共存于同一
   Lean root**——命名隔离是硬前提。
2. **顶层定理名**：`AffinityEngine.End2End.mult`（无加数）/`.mac`（有加数，
   `prepare_lean.py:138`）。逐 PO 用 `--module-prefix` 隔离；聚合字定理另起
   `AffinityEngine.Word.End2End.word`/`wordMac`。
3. **AIG reader 本身能读多个 PO**，现有语料支持乱序、缺位映射；缺的是多实例终端、
   命名隔离与聚合层。
4. **M2 边界**：`prepare_lean.py:48-51` 只允许 simple 无加数固定布局；整字聚合不解除该边界。
5. **确定性预算**：M1 已固定 `--conflicts` 默认 5000000、`--cpus` 钉进程树；成本报告需
   携带这些预算元数据（供线 D 基线）。

## 4. 设计决策（定死）

### 4.1 命名隔离：`--module-prefix`（加法旗标，默认 `''`）

- 默认空串时 **legacy 输出逐字节不变**；非空时贯穿所有生成模块的文件名/namespace/import。
- 涉及：`prepare_lean.py`（文件名、子 emitter 参数、manifest `audit_theorem`/`roots`）、
  `emit_booth_math.py`（`FreshWord`/`FreshRow{j}`/`FreshAlias{j}`）、`emit_math_join.py`
  （`InputSpec` namespace）、`emit_frontier_bound.py`/`emit_terminal_bound.py`/
  `emit_weighted_chain.py`/`emit_direct_chain.py`/`emit_row_aliases.py`/`emit_guard_*.py`；
  `lean_build_graph.py --audit` 接受前缀后的定理全名。
- **该 PR 是纯机械改名（无算术改动），必须先于线 A 的 emitter 改动合入**（F0 冻结旗标
  语义，线 A rebase）。此后线 A 只改定理**内容**，你只改**名字/映射/聚合**，文件面不再重叠。

### 4.2 word 规格与 PO 映射

- `search/word_spec.py`：`WordSpec {base: InputSpec 模板（operands/result_width/semantics）,
  po_map: [{output_index, result_bit}]（有序）}`。
- **先冻结完整有序 PO 映射**：
  - full-word 声明要求 `po_map` 是 `0..result_width−1` 的**双射**（缺位/重名/乱序拒绝）；
  - partial map 合法，但只能出具**逐位合取**定理，**不得声明整字等式**；
  - 每个 entry 派生单 bit `InputSpec`（`dataclasses.replace`），共享 operands 与
    `spec_sha256` 的 operand 部分；per-bit identity 各自完整。
- 乱序 map 按 `result_bit` 排序后聚合（PO 顺序与位号解耦）；重复 `result_bit`/`output_index`
  拒绝。

### 4.3 聚合字定理（必须可独立审计）

- `lean-foundation/WordAggregation.lean`（新建，只加法）：
  `outputWord (source) (poLits) i := Σ_k bitN (denote i poLits[k])·2^k`；
  位→Nat 拼接引理（全位等式推出 Nat 等式，对 `result_width` 归纳 + omega）；partial 只给合取；
  回绕语义 RHS 为 `result i % 2^W`。
- `search/emit_word_aggregate.py`：import 各 `Bit{k}.End2End`，生成
  `AffinityEngine.Word.End2End.word`（无 C）/`wordMac`（有 C）；聚合 manifest 列出全部
  per-bit manifest 与 identity，**校验所有位共享同一 `raw_sha256` 与 operand 规格**
  （仅 result_bit/output_index 不同）。
- **聚合定理本身必须被 `lean_build_graph` 编译 + 公理白名单审计**，不是把多份单 bit 证明
  放在同一目录。
- 累加字定理：`next_acc = A*B + acc_current`（如 `acc-next-u-4x4-a8` 的 W=9 整字）由同一
  聚合机制交付，theorem 注释明确一步组合关系（M1 约定）。

## 5. 全局不变量（必须遵守）

1. **legacy 逐字不变**：单 bit 连续 unsigned 规格的 canonical JSON、哈希、产物与 Lean 文本
   逐字节一致；`--module-prefix ''` 输出与旧版逐字节一致；现有回归绿色。
2. **缺位 PO 不能解释为 0**：partial map 的聚合定理只覆盖列出的位；full-word 校验拒绝缺位。
3. **identity 贯穿**：per-bit 与聚合 manifest 携带完整 identity；resume 对不一致拒绝。
4. **采样不构成证明**：整字结论由各 bit 的 LRAT + 聚合定理的独立 Lean 审计闭合；
   `--no-cert` 仅求解器采信，不得据此声明整字证明。
5. **foundation 只加不改**：既有 `lean-foundation/*` 不动，`WordAggregation.lean` 为新增。

## 6. 任务拆解（按 PR）

### C-PR1：`--module-prefix` 机械改名（**全仓最先合入**）

- 实现第 4.1 节的全部前缀贯穿；`lean_build_graph --audit` 核对。
- 测试：`tests/test_word_naming.py`——两个 bit 产物在同一 Lean root 编译通过；
  `--module-prefix ''` 输出与旧版**逐字节一致**。

### C-PR2：`word_spec.py` + `run_word.py` + 命名隔离测试 + word 语料脚本

- `word_spec.py`：双射/缺位/重名/乱序校验，partial 合取声明，per-bit spec 派生。
- `run_word.py`：逐 `(output_index,result_bit)` 子进程调 `run_with_lean.py`（独立 `/tmp`
  输出目录、`--module-prefix Bit{k}`），收集 status/审计；失败策略可配（fail-fast/continue）；
  输出**逐位成本报告**（搜索/Lean 秒数、模型、闭合状态、预算元数据），供 C5 闸门与线 D 基线。
- 测试：`tests/test_word_spec.py`（双射/缺位/重名/乱序/partial 合取）；
  语料 `examples/word/`（`scripts/make_word_examples.py` 生成全输出/乱序/缺位网表）。

### C-PR3：`WordAggregation.lean` + `emit_word_aggregate.py` + 聚合审计接线

- 实现第 4.3 节；聚合 manifest 校验所有位共享 raw 与 operand 规格。
- 测试：`tests/test_word_end_to_end.py`——unsigned 全位聚合 audited；`acc-next` 字定理
  audited；窄/等/宽 C 的整字 `A*B+C`（含最高进位位）聚合 audited。

### C-PR4：缺位/重名/乱序守卫 + 错误映射负例 + 成本报告

- 缺位 PO 不当 0；重名/乱序拒绝；错误映射（某位声明错误 `result_bit`）→ 该位反例 →
  聚合不可证（正对照）；`C=0` 走 `mult` 聚合。
- 成本报告：`run_word --report` 输出 JSON，作为 C5 优化闸门与线 D 基线输入。

## 7. 接口冻结点（开工前先与协调者确认）

- **F0**：`--module-prefix` 旗标名与语义（默认空 = 逐字节 legacy）；`WordSpec` 的 canonical
  JSON 形状与双射校验规则；per-bit 目录/manifest 命名（`Bit{k}`）；聚合定理命名
  （`AffinityEngine.Word.End2End.word`/`wordMac`）。
- **C5 闸门**：仅当成本报告显示逐位重复搜索成为瓶颈，才与协调者决定是否投入共享前沿
  多终端（需改 `check_terminal`/`receipt_route`/emitter 为多实例，单独立项）。

## 8. 测试映射汇总

| 需求 | 测试 |
| --- | --- |
| word 规格校验 | `tests/test_word_spec.py`：双射/缺位/重名/乱序、partial 合取声明 |
| 命名隔离 | `tests/test_word_naming.py`：两个 bit 产物同 root 编译；空前缀逐字节 legacy |
| 整字端到端 | `tests/test_word_end_to_end.py`：unsigned 全位聚合 audited；acc-next 字定理 audited |
| 乱序/缺位 PO | 语料 `examples/word/` + l2/l3 |
| 错误映射 | 扩展 `test_mac_negative.py` 模式：单位错误声明 → 反例，聚合拒绝（含正对照） |
| MAC 字 | 窄/等/宽 C 的整字 `A*B+C`（含最高进位位）聚合 audited |
| 成本报告 | `run_word --report` 输出 JSON，线 D 基线消费 |

**线 C 验收闸门**：≥1 个 unsigned 整字与 ≥1 个 MAC/acc 整字定理独立审计；缺位/重名/
乱序守卫全绿；legacy 单 bit 行为逐字节不变；成本报告产出。

## 9. 风险与注意

1. **聚合缺位/重名/乱序**：先冻结完整有序映射与双射校验；partial 只出合取；聚合定理
   独立审计（不是目录拼凑）。
2. **A×C emitter 冲突**：你的 C-PR1 必须最先合入，之后只改名字/映射/聚合；不要动算术内容。
3. **命名/前缀遗漏**：任何 emitter 漏加前缀都会导致多实例模块名冲突，命名隔离测试必须
   覆盖全部生成模块。
4. **整字拼接语义**：缺位不得当 0；回绕用 `result i % 2^W`；完整字定理额外验证无溢出或
   明确模回绕规格。
5. **范围蔓延**：共享前沿多终端只在成本实测成为瓶颈后投入，默认不碰 `check_terminal`/
   `receipt_route`。

## 10. 工作方式

- 在独立 worktree（建议 `m3-word`，分支 `m3/word`）工作；foundation/toolchain 按
  `scripts/orca_create_worktree.sh` 的 hook 配置。
- 每个 PR 保持 legacy unsigned 回归绿色；输出目录用独立 `/tmp` 前缀；
  `--cpus`/`AFFINITY_ENGINE_CPUS` 控制预算。
- PR 顺序：**C-PR1（最先）→ C-PR2 → C-PR3 → C-PR4**；错误映射负例（含正对照）是最终
  soundness 门禁。
- 完成后向协调者提交：各 PR 链接、整字/MAC 字审计证据、守卫矩阵、成本报告、C5 是否触发
  的建议、遗留风险。
