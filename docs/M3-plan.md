# M3 实施计划：并行 fan-out（signed / 常数场景 B / 多输出聚合 / 回归基建）

本文是路线图[阶段 3](new_feature_roadmap.md)的落地计划，由 kimi-k3.1-pro 与 qwen4-max
两份独立方案经代码复核后综合定稿。主体技术路线采用 qwen4-max 基于当前 checkout
（M2 完成后，`655a8da`）的代码核查结果，kimi 方案提供总览与分工框架；分歧与裁决见第 12 节。
前置里程碑 M0 统一规格层、M1 unsigned MAC 单 bit 完整证书、M2 常数位场景 A 均已完成。
**本计划只做规划，不修改生产代码。**

- 全局排期与约束：[new_feature_roadmap.md](new_feature_roadmap.md)
- 各线需求：[signed](new_feature_signed_multiplier.md)、[常数位场景 B](new_feature_constant_input_bits.md)、[多输出/整字](new_feature_multiply_add.md)、[累加](new_feature_accumulation.md)
- 证明链与格式参照：[algorithm-overview.md](algorithm-overview.md)、[M1-progress.md](M1-progress.md)、[M2-plan.md](M2-plan.md)、[M2-progress.md](M2-progress.md)

## 1. 范围与代码基线

**做**：四条并行线——A signed 乘法器、B 常数位场景 B（条件定理）、C 多输出/整字聚合、
D 回归与差分基建。每线独立 worktree，只改本线模块。

**不做（留阶段 4 或暂缓）**：signed×常数×MAC 交叉组合联调、signed MAC、整字 MAC/累加字
跨线联调、共享前沿多终端优化（仅实测瓶颈后）、原生时序/latch/trace、guard 层层透传、
fixed×Booth/fixed×MAC 证书（M2 遗留边界，见下）。

**代码事实（计划前提，已逐条核对）**：

1. **signed 数据语义已在规格层**：`input_spec.py` 的 `Operand.signed`、`signed_value`、
   `operand_value`/`result_bit_value`、`sample_batch` 已按补码解释，`signed` 已进入
   `obj()`/`spec_sha256()`。**采样与独立仿真的 signed 语义不需新写**，缺的是参考算术、
   Lean 字/乘积与 CLI。无需 bump `SPEC_VERSION`。
2. **参考构造与 Lean 全是 unsigned**：`booth_candidates.control_pins` 越界补 0；
   `booth_splice.make_rows` 数据字零扩展；`emit_booth_math.aInput` 越界 `false`；
   `emit_math_join.product` 为 Nat 乘积；`prepare_lean` End2End 用 Nat 除法取位。
3. **soundness 缺口**：signed 规格经 `--input-spec` 目前可流入 unsigned 参考构造，要到
   `run_raw_frontier.make_frontier` 的独立仿真（signed 感知）才被拦下，报错在搜索中段而非
   解析期。**线 A 第一个 PR 先补解析期显式守卫**（支持落地前主动拒绝，同 M2 对场景 B）。
4. **signed 语料已导入**：`examples/signed_multipliers/`（RevSCA 网表 + `signed-genmul_4x4`，
   `build_signed_examples.py` 已做补码仿真验证）；`tests/regression.py` 已解析
   `signed_a/signed_b` 列但 `run_case` 未转发；catalog 中该语料 `expected: fail`；
   `run_example.py` 显式拒绝 signed 用例。
5. **M2 证书边界**：`prepare_lean.py:48-51` 对非连续/固定布局只在 `simple` 且无加数时放行，
   其余仅 `--no-cert`。**signed Booth 证书与 cofactor 证书都会踩到这条边界**，fixed×Booth/
   fixed×MAC 证书归阶段 4 清偿（见第 10 节）。
6. **单输出结构**：`check_terminal.py`、`receipt_route.read_route`、`prepare_lean` 一次只处理
   一个 `(output_index,result_bit)`；生成的 Lean 模块名固定（`FreshRawInput`/`FreshWord`/
   `FreshRow{j}`/`InputSpec`/`WeightedChain`/`End2End`），多次运行产物无法共存于同一 Lean
   root——线 C 的命名隔离是硬前提。
7. **行移位假设贯穿 8 处**：`STRIDE[model]*j` 出现在 `booth_splice.reference`、
   `run_raw_frontier.make_frontier`、`peel_miter`、`row_pairs`、`column_peel`、
   `emit_frontier_bound`、`emit_math_join`(×2)、`booth_candidates`(coverage)。signed 修正行
   （shift=na 或 nb）打破统一公式，必须集中到一个几何 helper（`row_layout`）。
8. **顶层定理名**：当前为 `AffinityEngine.End2End.mult`（无加数）/`.mac`（有加数，
   `prepare_lean.py:138`）。signed 复用同名、由 spec 哈希区分；多 PO 用命名前缀隔离；
   聚合字定理另起 `Word` 命名空间。
9. **可复用设施**：`carry_refine` 单 guard 模式、`emit_guard_bridge.py`/`IntervalBridge.lean`
   （仅进位端点）、`OriginalAIG.prefixCheck/prefixDenote`、`PairCheck.pairSound`、`TseitinLast`
   是线 B transfer 的积木。**不得把 guard 透传到 row alias/carry edge/terminal。**
10. **确定性预算**：M1 已固定 LP 迭代上限、OMP 救援触发、`--conflicts` 默认 5000000、
    `--cpus` 钉进程树。线 D 基线必须携带这些预算元数据。

## 2. 全局约束与不变量

1. **`InputSpec` 接口冻结**：只做加法（新 adapter/helper），不改既有字段语义与 canonical
   序列化；signed 已在序列化中，线 A 不 bump 版本；线 B 的外部假设放独立包装对象，不进
   `InputSpec`。共享模块改动经协调者 review。
2. **legacy 逐字不变**：连续 unsigned 规格的 canonical JSON、哈希、搜索产物与 Lean 文本
   逐字节一致；`tests/test_partial_products.py` 与现有回归保持绿色。新旗标默认值复现旧输出
   （如 `--module-prefix` 默认空串）。
3. **无条件核心不动**：压缩器、`sign_tail`、`certify_sparse_carry.dimacs`、carry
   edge/refine/recovery、`check_terminal`、LRAT/Tseitin 检查器不改语义。线 B 的条件性只在
   cofactor transfer 边界处理一次。
4. **采样不构成证明**：所有新语义由 SAT/LRAT + 独立 Lean 审计闭合；`--no-cert` 仅求解器采信。
5. **范围纪律**：不做 latch/trace、固定 N 展开、reset/enable/valid、表达式 IR；交叉组合
   留阶段 4；共享前沿多终端只作线 C 实测后的可选优化。
6. **缺位 PO 不当 0**（线 C）；**矛盾假设解析期拒绝**（线 B，防 vacuous）；**signedness
   跟随逻辑操作数而非 Booth 物理角色**（线 A，swap 下尤其）。
7. **identity 贯穿**：新产物（cofactor receipt、word/per-bit manifest）携带
   `raw_sha256 + spec_sha256 + spec_version`；线 B 额外携带 assumption 哈希与 cofactor 图哈希；
   resume 对不一致在创建 rebuild 目录之前拒绝。

## 3. 总览：四线与并行 agent

| 线 | 内容 | 内部顺序 | 启动条件 | 并行 agent |
| --- | --- | --- | --- | --- |
| A | signed：both-signed simple 全证书 → signed Booth2/4/8 → mixed + swap | 严格串行 A1→A2→A3 | M2 完成 ✅，立即 | A-agent（可拆参考/Lean 两棒） |
| B | 场景 B：cofactor 前端 + 一次条件 transfer，`good(i) →` | 单线 B1→B2→B3 | **A1 审计稳定（F1）** | B-agent（不拆，边界单人负责） |
| C | 多输出/整字：逐 PO 独立证明 + 命名隔离 + 可独立审计聚合字定理 | C-PR1 前缀 → C1 → C3 → C4 | M1 完成 ✅，立即 | C-agent（可拆 wrapper/聚合两棒） |
| D | 回归语料、差分/golden、故障注入、基线闭合率 | 持续 | 立即 | D-agent（可拆语料/差分两棒） |

**跨线硬依赖只有一条：B 等 A1**（避免条件 transfer 与 signed 顶行同时改证明边界）。
A 与 C 改动面不重叠的前提是 **C 的 `--module-prefix` 机械改名 PR 先于 A 的 emitter 改动合入**。

## 4. 线 A：signed（严格串行 A1 → A2 → A3）

### 4.1 数学路线（决策 A-1，先定死）

记 $S_w(x)=x-2^w x_{w-1}$。核心恒等式（模 $2^{n_a+n_b}$）：

$$
A_sB_s\equiv A_uB_u-s_a2^{n_a}B_u-s_b2^{n_b}A_u .
$$

**决策 A-1：数据字保持零扩展，recoder 控制位符号扩展，符号修正用"修正行"。**

- **simple**：保留全部 unsigned AND 行（现有证书逐字复用），追加至多两个**修正行**：
  recoder signed 一行（shift=na，幅值字 $B_u$，sign $s_a$），data signed 一行（shift=nb，
  幅值字 $A_u$，sign $s_b$）。修正行位 $k$ 为 $(\sigma\land m_k)\oplus\sigma=\sigma\land\neg m_k$，
  行值 $u+\sigma-2^W\sigma=-\sigma M$，正是现有 `bit_inverted_control` 的代数，无需新行语义。
- **Booth（radix2/4/8）**：recoder 越界控制位取 MSB 后 $\sum_j digit_j 2^{stride\cdot j}=S_a$
  **精确成立**（$word$ 与 $overlap$ 在符号扩展下代入即得，$stride\cdot k\ge n_a$ 由现有
  `row_count` 保证）。**Booth 的 recoder 不需要修正行**，只要符号扩展控制位 + 新 `decodeS`
  定理；data signed 仍追加一个修正行（shift=nb，幅值字为 recoder 的 $n_a$ 位零扩展字）。
- **最终位规格**：一律用**非负模剩余**取位：`resultNat := Int.toNat (productS % 2^W)`，
  经 `Int.emod` 的 omega 桥接，避免对负 `Int` 用截断除法。`productS : Int`，`product : Nat`
  （unsigned）保留。
- **signed MAC 警示（留阶段 4）**：$result\_width> n_a+n_b$ 时交叉项 $2^{n_a+n_b}s_as_b$
  **不再消失**，必须显式处理。线 A 不实现 signed MAC，CLI 对 `signed && c_width` 主动拒绝。
- **定理命名**：顶层仍 `End2End.mult`/`mac`，signedness 由 spec 哈希区分，manifest 记完整 spec。

### 4.2 A1：both-signed simple 全证书

- **规格/CLI（加法）**：`input_spec.py` 增 `signed_mult(...)`/`mac_signed(...)` adapter 与
  `lean_signed_operand_word`（连续快路径保留 `inputNat`，常量/稀疏走 `wordOf`）；
  `operand_value`/`sample_batch` 不改。`run_with_lean.py` 增 `--signed-a/--signed-b`，
  **解析期守卫**：A1 前拒绝一切 signed，A1 后拒绝 `signed && c_width` 与 `signed && 非 simple`
  （A2 前）；resume 显式核对 signedness。`run_example.py` 删除 signed 拒绝、转发旗标、
  `CORPORA` 补 `signed_multipliers`。`tests/regression.py::run_case` 转发 signed（归 D 落地）。
- **几何**：`partial_product_model.py` 新增 `row_layout(model,spec,swap)`（unsigned 返回
  `[stride*j]` 逐字一致，signed 追加修正行 shift），作为行移位的**唯一权威**，替换第 1 节
  事实 7 的 8 处调用点。
- **参考构造**：`booth_candidates.mkref`/`booth_splice.make_rows` simple 分支按 `row_layout`
  生成修正行位 $\sigma\land\neg m_k$；`signatures` 复用 `bit_inverted_control` family；
  `run` 独立自检改用 `result_bit_value(spec,assignment)`；`digits`/`bits` 对负 int 的补码位
  提取写单测锁定。
- **Lean**：新增 `search/SignedArithmetic.lean`（`wordS`/`wordS_eq`、修正行引理
  `codeNeg`/`muxNeg`/`pickWordNeg`、`bitOfModuloInt`）；`emit_booth_math.emit_row` 修正行走
  `pickWordNeg` 分支；`emit_math_join` 增 `productS`，`arith` 目标改 `eval grouped = productS`，
  `spliceMod/normalized` RHS 改 `productS % M`；`prepare_lean` signed 时 `resultNat` 用
  `Int.toNat (productS % 2^W)`；`emit_frontier_bound` start tokens 按 `row_layout`。
- **A1 验收**：4×3 both-signed simple 全位穷举（模型级，独立于搜索）；≥1 个 signed simple
  样例 LRAT + 独立 Lean 审计；极值（0/1/−1/minneg/maxpos/minneg²）；1×1 signed；错误
  signedness 出反例（正对照）；legacy 逐字节不变；signed resume 拒绝混用。

### 4.3 A2：signed Booth2/4/8

- `booth_candidates.control_pins`：越界 pin 按 signedness 取 0 或 MSB；`digits`/采样同步。
- `booth_splice.make_rows`：数据字零扩展不改，data-signed 修正行按 A1 机制追加。
- `emit_booth_math`：`aInput` signed recoder 越界返回 MSB denote；`xSpec` 目标改 `wordS`；
  `padded` 的 `overlap n = 0` 改 `overlap n = s_a`（radix2/4/8 分别处理）。
- `lean-foundation/BoothArithmetic.lean`/`search/PartialProductModels.lean`（加法）：每 stride
  新增 `decodeS`/`productColumnsS`（假设符号扩展与 $stride\cdot k\ge n_a$）。unsigned 定理不动。
- `prepare_lean`：解除 `signed && Booth` 守卫；`signed && c` 仍拒绝；**M2 的 fixed×Booth
  边界不在本线解除**（留阶段 4）。
- **A2 验收**：每模型×swap×math-sign 1–5 位穷举；≥1 个 signed Booth 样例审计；顶行/符号
  扩展边界（stride 整除、1×1、recoder MSB）；真实 RevSCA signed 网表代表位 screened + 抽样
  审计；搜索收敛单独记录（"代码支持"与"预算内闭合"分开）。

### 4.4 A3：mixed-signed + swap + 完整回归

- signedness 跟随逻辑操作数（`operand_roles`），重点验证 swap 下修正行角色互换（幅值字取
  **逻辑**另一操作数）。
- auto 排名在 signed 网表上的 simple/radix 覆盖率对比，必要时修正 `cov_target` 对 signed
  高位的语义。
- signed 语料期望 `fail → pass` 按位逐个翻转（D 的 catalog 承载，A 提供闭合证据）；
  `build_signed_examples.py` 扩展 mixed 组合与小网表。
- **A3 验收（线 A 完成闸门）**：四种 signedness×模型×每位×swap 穷举；极值；证书/no-cert
  双路径；resume 一致性；≥2 个真实 signed 网表位审计；signed MAC/signed×fixed 守卫生效；
  unsigned 回归原结果。

### 4.5 线 A 测试映射

新增 `tests/test_signed_products.py`（镜像 `test_partial_products.py` 模式：`MODELS × swap ×
math_sign × (signed_a,signed_b)`，期望值用 `result_bit_value`）、`tests/test_signed_negative.py`
（泛化 `test_mac_negative.py` helper：错误 signedness 声明 → 反例/未闭合，正对照可证）；
扩展 `tests/test_partial_products.py`（`row_layout` unsigned 与旧 `STRIDE*j` 逐字一致）、
`tests/test_spec_identity.py`（signedness 改 → 哈希不同 + resume 拒绝）。关键单测：负 int
位提取、修正行几何、stride 整除/顶行边界、Lean 文本（`productS`/`wordS`/`Int.toNat` 出现且
unsigned 文本不变）、守卫（signed MAC/signed×fixed/A1 前 Booth 解析期拒绝）。

## 5. 线 B：常数场景 B（cofactor 前端 + 一次条件 transfer）

目标：$good(i)\rightarrow C(i)=bit_k(A(i)\times B(i))$，$good$ 为全部外部固定假设的合取，
PI 在原始图中**仍自由**。启动条件：**A1 审计稳定（F1）**。

### 5.1 决策 B-1：保留原始前缀的 cofactor 图 + 蕴含根 transfer

需求文档两条路（新增 transfer 证明层 / 构造保留原始前缀的组合图）中**选后者**：条件性被
压缩进**一个** SAT 查询和**一个** Lean 模块，完全复用 `prefixCheck`/`pairSound`/LRAT。

1. **cofactor 图构造**（`search/cofactor.py` 新）：`Builder` 装入**原始门前缀**，把被假设
   PI 的 fanin 使用替换为 0/1 后**追加**重建锥，PO 指向新 literal；PI 数量编号不变（keep，
   悬挂 PI 保留）。于是 `prefixCheck original cofactor = true` **天然成立**，前缀链
   `original → cofactor → augmented` 全部可用 `prefixDenote` 传递。
2. **cofactor 上搜索**：`cofactor_spec = apply_fixed_bits(request,picks)`（M2 现成），跑现有
   完整场景 A 管线（无条件 SAT/CNF/LRAT）。
3. **一次 transfer 查询**（`search/transfer_check.py` 新）：构造
   `root = good ∧ (origPO ⊕ cofPO)`，`good` 为假设 cube 的 AIG 合取；`dimacs` + `run_solver`
   得 UNSAT + LRAT，语义恰为 `good → origPO = cofPO`，**无需 guard 透传**。
4. **Lean transfer**（`search/emit_cofactor_transfer.py` 新，镜像 `emit_terminal_bound` 的
   `prefixDenote + pairSound` 模式）：由 root 不可满足推出 `good i →` 两图 PO 相等。预计
   **不需新 foundation 文件**（`PairCheck`/`TseitinLast` 已覆盖蕴含根形状）。
5. **条件顶层**（`search/prepare_lean_assumed.py` 新包装器，**不改 `prepare_lean.py` 内部**，
   降低与线 A 冲突）：先对 cofactor evidence 调 `prepare_lean` 得无条件 `End2End.mult`
   （cofactor 图），再 emit transfer 并组合成 `multAssuming`/`macAssuming`（名字明确带假设，
   audit-theorem 相应改名）。

### 5.2 假设规格与身份（不动冻结的 InputSpec）

- `search/assumed_spec.py` 新：`AssumedSpec{base,picks,raw_sha256,cofactor_sha256}` + canonical
  JSON + `assumption_sha256`；strict loader 复用 `input_spec` 的重复键/未知字段拒绝；
  **矛盾/重复 picks 解析期拒绝**；假设位必须属于某操作数。
- CLI：`run_with_lean.py --assume OP:BIT=VAL`（可重复），与 `--fixed` 同位冲突拒绝；
  编排 `out/cofactor/` → 对 cofactor 跑 `run_search` → `transfer_check` →
  `prepare_lean_assumed`。
- 身份：外层携带原始 `raw_sha256` + `assumption_sha256` + cofactor 完整 identity；resume 对
  `--assume`/cofactor 哈希/嵌套 identity 不一致一律拒绝（先于 rebuild 目录）。
- **vacuous 防护**：矛盾 picks 解析期杀死；transfer SAT（原始图在 good 下不等价 cofactor）
  → 拒绝出证。

### 5.3 任务与验收

- **B1**：cofactor 前端 + 假设规格 + CLI（搜索级）；roundtrip 穷举、矛盾拒绝；cofactor 上
  场景 A 搜索闭合（证书受 M2 simple 边界限制，先 simple）。
- **B2**：transfer 证书 + 条件顶层；≥1 个 `multAssuming` 样例 LRAT + 独立 Lean 审计。
- **B3**：负例/守卫/语料（错误假设、无假设反例、resume 混用）+ `examples/assumed_bits/`。
- **测试**：新增 `tests/test_cofactor.py`（全赋值 cofactor 语义 + 前缀断言 + 悬挂 PI 自由）、
  `tests/test_conditional_end_to_end.py`（good 下等式 audited、定理名、双哈希、无假设反例、
  错误假设拒绝）；signed×assume 组合主动拒绝（留阶段 4）。
- **线 B 验收闸门**：条件定理样例独立审计；无假设反例存在；错误/矛盾假设不可证；前缀链
  Lean 核对；resume 拒绝混用；unsigned/场景 A 回归不变。

## 6. 线 C：多输出/整字聚合

启动条件：M1 完成 ✅。先正确性后优化；共享前沿多终端（额外 4–9 人日）**不在默认范围**。

### 6.1 C-PR1：`--module-prefix` 命名隔离（**全仓最先合入的 M3 PR**）

现状模块名固定（第 1 节事实 6）。方案：**加法旗标 `--module-prefix`**（默认 `''`，legacy
逐字节不变），贯穿 `prepare_lean.py`（文件名、子 emitter 参数、manifest
`audit_theorem`/`roots`）、`emit_booth_math.py`/`emit_math_join.py`/`emit_frontier_bound.py`/
`emit_terminal_bound.py`/`emit_weighted_chain.py`/`emit_direct_chain.py`/`emit_row_aliases.py`/
`emit_guard_*.py`（模块名/namespace/import）；`lean_build_graph.py --audit` 核对前缀全名。
**该 PR 是纯机械改名，必须先于线 A 的 emitter 改动合入**（F0 冻结旗标语义，线 A rebase）。

### 6.2 C1：word 规格 + 逐 PO 包装器

- `search/word_spec.py` 新：`WordSpec{base 模板, po_map:[{output_index,result_bit}] 有序}`。
  **先冻结完整有序 PO 映射**：full-word 声明要求 `po_map` 是 `0..result_width−1` 的双射
  （缺位/重名/乱序拒绝）；partial map 只出**逐位合取**定理，不声明整字等式。每 entry 派生
  单 bit `InputSpec`，per-bit identity 各自完整。
- `search/run_word.py` 新：逐 `(output_index,result_bit)` 子进程调 `run_with_lean.py`
  （独立 `/tmp` 目录、`--module-prefix Bit{k}`），收集 status/审计；输出**逐位成本报告**
  （搜索/Lean 秒数、模型、闭合状态），供优化闸门与线 D 基线。

### 6.3 C2：聚合字定理（可独立审计）

- `lean-foundation/WordAggregation.lean` 新：`outputWord := Σ_k bitN(denote i poLits[k])·2^k`；
  全位等式 → Nat 等式（归纳 + omega）；partial 只给合取；RHS 为 `result i % 2^W`。
- `search/emit_word_aggregate.py` 新：import 各 `Bit{k}.End2End`，生成
  `AffinityEngine.Word.End2End.word`（无 C）/`wordMac`（有 C）；聚合 manifest 校验所有位共享
  同一 `raw_sha256` 与 operand 规格（仅 result_bit/output_index 不同）。
- **聚合定理本身必须独立审计**（编译 + 公理白名单），不是把多份单 bit 证明放同一目录。
  累加字 `next_acc = A*B + acc_current` 由同一机制交付（注释明确一步组合关系）。

### 6.4 C3：守卫与负例 + 成本闸门

- 缺位 PO 不当 0：partial 只覆盖列出的位，full-word 校验拒绝缺位；重名/乱序拒绝；
  错误映射 → 该位反例 → 聚合不可证（正对照）；`C=0` 走 `mult` 聚合。
- **成本实测与优化闸门**：`run_word --report` 实测逐位重复搜索成本，仅当成为瓶颈才投入
  共享前沿多终端（改 `check_terminal`/`receipt_route`/emitter 为多实例）。
- **测试**：新增 `tests/test_word_spec.py`（双射/缺位/重名/乱序/partial 合取）、
  `tests/test_word_naming.py`（两位产物同 root 编译；空前缀逐字节 legacy）、
  `tests/test_word_end_to_end.py`（unsigned 全位聚合 audited；acc-next 字定理；MAC 字含最高
  进位位）；语料 `examples/word/`。
- **线 C 验收闸门**：≥1 个 unsigned 整字与 ≥1 个 MAC/acc 整字定理独立审计；缺位/重名/
  乱序守卫全绿；legacy 单 bit 逐字节不变；成本报告产出。

## 7. 线 D：回归与差分基建（持续）

- **D1 harness 与 catalog**（`tests/regression.py` 归 D 独占）：`run_case` 转发
  `--signed-a/b`、`--assume`、word 条目；闭合率分类补 `terminal_reason`；baseline 携带预算
  元数据（conflicts/solver-seconds/cpus/suite）；catalog 分区追加式合并，期望翻转附闭合证据，
  `baseline.json` 只在协调者处更新。
- **D2 差分与 golden**（阶段 5 契约前置）：`tests/differential/`（仿射提取器/AIGER
  roundtrip/CNF-LRAT golden）；`tests/schema/` + `schemas/`（版本化 JSON schema：InputSpec、
  frontier summary、status、terminal receipt、build manifest、identity），对全部语料产物做
  schema 检查——**阶段 4 schema 冻结的草案从这里长出**；语义差异清单（`//` 取整、负数取模、
  `1<<width`、有符号溢出 UB）写成差分用例。
- **D3 故障注入**：`tests/fault_injection.py`（泛化 `test_mac_negative.py` helper）：规格
  变异、产物篡改（identity/spec 哈希/LRAT 比特/rule bank 顺序）、网表变异、resume 混用矩阵
  （同 raw × {unsigned,signed,fixed,assumed,MAC} 两两拒绝），全部带正对照。
- **D4 基线报告**：`tests/baseline_report.py` 固定预算下按语料/tier 输出闭合率分类
  （pass/fail/timeout/reason），作阶段 4 闸门输入与阶段 5 Python oracle。
- **线 D 验收**：harness 支持三线新 entry；golden/schema 差分绿；故障注入矩阵（含正对照）
  绿；基线报告被协调者签收。

## 8. 并行 agent 分工与冲突面

### 8.1 分工（文件所有权 + 交付物）

| agent | 独占/主责文件 | 交付物 |
| --- | --- | --- |
| **A-agent** | `partial_product_model.py`、`booth_candidates.py`、`booth_splice.py`、`run_raw_frontier.py`、`column_peel.py`、`row_pairs.py`、`peel_miter.py`、`SignedArithmetic.lean`(新)、`BoothArithmetic.lean`/`PartialProductModels.lean`(加法)、emitter 算术内容、`input_spec.py` signed adapter(加法，协调者 review) | A1–A3 全证书 + 穷举矩阵 + signed 语料期望翻转证据 |
| **B-agent** | `cofactor.py`、`assumed_spec.py`、`transfer_check.py`、`emit_cofactor_transfer.py`、`prepare_lean_assumed.py`(均新)、`run_with_lean.py --assume` 分支 | 条件定理 audited 样例 + 负例/守卫 + assumed 语料 |
| **C-agent** | `word_spec.py`、`run_word.py`、`emit_word_aggregate.py`、`WordAggregation.lean`(均新)、emitter `--module-prefix` 机械改名、word 语料脚本 | 整字/MAC 字定理 audited + 命名隔离 + 成本报告 |
| **D-agent** | `tests/regression.py`、`regression_cases.json` 机制、`baseline.json`、`tests/differential/`、`tests/schema/`、`tests/fault_injection.py`、`baseline_report.py` | harness/schema/golden/故障矩阵/基线报告 |
| **协调者** | `input_spec.py` 冻结仲裁、F0/F1/F2 冻结点、合并顺序、baseline 签收、阶段 4 闸门 | 冻结记录 + 集成 PR |

可选子拆分（线内交接，不增共享面）：A 拆参考 agent / Lean emitter agent（交接契约 =
`row-aliases.json` 行格式 + `row_layout` 签名，F0 冻结）；C 拆 wrapper / 聚合 Lean agent
（C-PR1 合入后并行）；D 拆语料 / 差分故障 agent。**B 不拆**（transfer 边界单人负责，
防 guard 透传）。

### 8.2 冲突矩阵

| 文件 | A | B | C | D | 串行规则 |
| --- | --- | --- | --- | --- | --- |
| `input_spec.py` | 加法 | 无 | 无 | 无 | 冻结接口，协调者 review |
| `partial_product_model.py` | 独占 | 无 | 无 | 无 | — |
| `booth_*/run_raw_frontier/column_peel/row_pairs/peel_miter` | 独占 | 消费(cofactor spec) | 无 | 无 | — |
| `carry_*/sign_tail/certify_*/check_terminal/receipt_route` | 无 | 无 | 无(C5 才碰) | 无 | **M3 不变量** |
| emitter（含 `prepare_lean`） | 算术内容 | 无(新包装器) | 前缀改名 | 无 | **C-PR1 先合入，A rebase**；B 用独立包装器避开 |
| `run_with_lean.py` | `--signed-a/b` | `--assume` | 无 | 无 | A 先 B 后，旗标不相交 |
| `run_example.py` | signed 转发 | 无 | word 列表(可选) | 无 | 小改，协调者合并 |
| `tests/regression.py`/`baseline.json` | 需求方 | 需求方 | 需求方 | **独占** | 三线改动经 D 落地 |
| `regression_cases.json` | 追加 | 追加 | 追加 | 机制 | 追加式合并，期望翻转附证据 |
| `lean-foundation/*`(既有) | 加法 | 无/最小加法 | 无 | 无 | 只加不改 |

## 9. 冻结点与合并顺序

**冻结点**：

- **F0（kickoff）**：`InputSpec` 加法白名单（signed adapter、`lean_signed_operand_word`）；
  `--module-prefix` 语义（默认空 = 逐字节 legacy）；`row_layout(model,spec,swap)` 签名与
  `row-aliases.json` 行格式（修正行 shift/sign/bits 编码）；`--assume` 与 `AssumedSpec`
  canonical 形状；catalog 分区所有权与 baseline 纪律。
- **F1（A1 审计稳定）**：signed simple 证书形状（`productS`/`wordS`/修正行引理名）冻结，
  **B 启动**；A2 只加法定理。
- **F2（阶段 4 前）**：receipt/spec schema 版本化定稿（D2 草案 → 协调者冻结），作 C++
  移植行为契约。

**PR 拆分**：

- 线 A：A-PR1 守卫 + adapter + CLI + `row_layout` + signed simple 参考（搜索级）→
  A-PR2 signed simple Lean 证书 → A-PR3 signed Booth → A-PR4 mixed/swap/回归/文档。
- 线 B：B-PR1 cofactor + 假设规格 + CLI（搜索级）→ B-PR2 transfer + 条件顶层 →
  B-PR3 负例/守卫/语料。
- 线 C：C-PR1 `--module-prefix` 机械改名（**最先合入**）→ C-PR2 word 规格 + 包装器 →
  C-PR3 聚合 + 审计 → C-PR4 守卫/负例/成本报告。
- 线 D：D-PR1 harness 扩展 → D-PR2 schema/golden → D-PR3 故障矩阵 → D-PR4 基线报告。

**全局合并顺序**：

```
C-PR1 → D-PR1 → A-PR1 → A-PR2(F1) → {A-PR3 ∥ B-PR1→B-PR2→B-PR3}
      → C-PR2 → C-PR3 → C-PR4 → A-PR4 → D-PR2/3/4(持续) → 阶段 4 集成 PR
```

每个 PR 保持 legacy unsigned 回归绿色；错误规格/错误假设/错误映射负例（含正对照）是最终
soundness 门禁；`--no-cert` 与 certified 期望分开记录。

## 10. 阶段 4 集成闸门的前置

**前置（各线完成闸门全绿）**：

1. 线 A：A3 闸门——mixed/swap 全矩阵、≥2 真实网表位 audited、signed MAC/signed×fixed 守卫。
2. 线 B：条件定理 audited、无假设反例、错误/矛盾假设拒绝、resume 混用拒绝。
3. 线 C：unsigned 整字 + MAC/acc 整字 audited、缺位/重名/乱序守卫、成本报告。
4. 线 D：故障注入矩阵 + schema 草案 + 固定预算基线报告签收。
5. **M2 遗留边界清偿计划**：fixed×Booth/fixed×MAC 证书（`prepare_lean.py:48-51` 守卫）
   在阶段 4 解除或明确推迟（signed×fixed 组合依赖它）。

**阶段 4 内容**：signed×常数×MAC 组合回归（符号位固定 0/1、常量 acc 位、signed 回绕、
错误映射反例、极值）；**signed MAC 必须显式处理交叉项 $2^{n_a+n_b}s_as_b$**；signed MAC、
整字 MAC/累加字定理（线 C 聚合 × 线 A signed）；合并各线；F2 schema 冻结；D4 基线。

## 11. 风险排序与控制

1. **signed 搜索收敛**（最高）：顶行/修正行匹配不上 → 虚拟项增多、进位搜索变难。控制：
   模型级穷举独立于搜索验收；RevSCA 先 no-cert 筛再 l3；闭合率单独记录；沿用 M1 杠杆。
2. **符号扩展/顶行 padding 的"采样对但定理错"**：1–5 位全矩阵穷举 + 极值 + stride 整除
   边界；`padded` 改 `overlap n = s_a` 后必须 l3 审计；`decodeS` 假设显式进定理陈述。
3. **负 Int 除法/取模语义**：最终位一律非负模剩余，omega 桥接；差分清单锁定。
4. **A×C emitter 冲突**：F0 冻结 `--module-prefix`，C-PR1 机械 PR 先合入，A 只改算术内容；
   合并顺序强制。
5. **B transfer soundness**（vacuous/前缀错位）：矛盾 picks 解析期拒绝；前缀保留使
   `prefixCheck` 可 `native_decide`；transfer SAT 即拒绝；无假设反例证明条件性必要；
   B 单 agent 负责边界。
6. **C 聚合缺位/重名/乱序**：WordSpec 双射校验先行；partial 只出合取；聚合定理独立审计。
7. **resume/identity 混用跨线扩散**：新产物全部携带 identity（B 双哈希）；D3 resume 混用
   矩阵扩展到五类规格两两组合。
8. **基线抖动/机器超订**：确定性冲突上限 + `--cpus` 配额 + baseline 预算元数据；
   并行 worktree 的 CPU 分配由协调者排班。
9. **范围蔓延**：第 2 节不变量 + C5 实测闸门 + 各线守卫主动拒绝越界组合。

## 12. 两方案分歧与裁决

1. **signed 数学路线**。kimi 初稿笼统提 Baugh-Wooley + 符号扩展；qwen 提出决策 A-1
   （数据字零扩展 + recoder 符号扩展 + 修正行），并证明 **Booth recoder 无需修正行**
   （$\sum digit_j 2^{stride j}=S_a$ 精确成立），simple/Booth 只需 data 侧修正行。
   **裁决：采 qwen（A-1）**，复用现有 unsigned 证书与 `bit_inverted_control` 代数，
   避免新行语义，修正行数量最少。
2. **顶层定理命名**。kimi 初稿误用 `exact`/`nextState` 并提议 signed 改名；qwen 用代码
   实际的 `mult`/`mac`。**裁决：以 `prepare_lean.py:138` 为准，单 bit 沿用 `mult`/`mac`，
   signed 不改名（spec 哈希区分）；多 PO 用 `--module-prefix` 隔离；聚合用
   `AffinityEngine.Word.End2End.word`/`wordMac`。** 同时把 `algorithm-overview.md` 的定理名
   统一为 `mult`/`mac`（已修正此前误写）。
3. **场景 B transfer 路径**。kimi 未选定；qwen 选"保留原始前缀的 cofactor 图"（B-1），
   使 `prefixCheck` 天然成立、复用现有 LRAT/`pairSound` 设施，条件性压缩到一个 SAT 查询和
   一个 Lean 模块。**裁决：采 qwen（B-1）**，`prepare_lean_assumed.py` 作独立包装器，
   不改 `prepare_lean.py` 内部以降低与线 A 冲突。
4. **C 命名隔离与合并顺序**。kimi 提命名空间隔离；qwen 具体化为 `--module-prefix` 机械
   改名并**作为全仓最先合入的 M3 PR**。**裁决：采 qwen**，这是 A×C 改动面不重叠的前提。
5. **M2 遗留 fixed×Booth/fixed×MAC 边界**。kimi 未提；qwen 明确该边界会影响 signed Booth
   与 cofactor 证书，归阶段 4 清偿。**裁决：采 qwen**，M3 各线只在 `simple` 无加数边界内
   出证书，越界组合留阶段 4。
6. **回归 harness 所有权**。kimi 提 catalog 追加；qwen 明确 `tests/regression.py` 与
   `baseline.json` 归 D 独占、三线需求经 D 落地。**裁决：采 qwen**，catalog 追加式合并、
   期望翻转附闭合证据、baseline 只在协调者处更新。
7. **signed MAC**。两案一致留阶段 4；qwen 补充交叉项 $2^{n_a+n_b}s_as_b$ 在更宽结果下
   不消失，需显式处理并加 CLI 守卫。**裁决：采 qwen 的守卫与警示**。

## 13. 验收汇总（进阶段 4 的门票）

| 线 | 完成闸门 |
| --- | --- |
| A | 四种 signedness × 模型 × swap 穷举；≥2 真实 signed 网表位 LRAT+独立审计；极值/边界/双路径/resume；signed MAC 与 signed×fixed 主动拒绝；unsigned 原结果 |
| B | `multAssuming` 样例独立审计；无假设反例；错误/矛盾假设不可证；前缀链 Lean 核对；resume 拒绝混用 |
| C | unsigned 整字 + MAC/acc 整字定理独立审计；缺位/重名/乱序守卫；命名隔离编译；legacy 逐字节不变；成本报告 |
| D | 三线 entry 全接入；golden/schema 差分绿；故障注入矩阵（含正对照）绿；固定预算基线报告签收 |

阶段 4 闸门内容见第 10 节；阶段 5（C++ 移植）以 F2 冻结 schema + D4 基线为契约起点。
