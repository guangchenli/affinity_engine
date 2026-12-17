# M3 线 A Handover：signed 乘法器

> 你是线 A 的实现 agent，负责把 AffinityEngine 的 unsigned 乘法证明能力扩展到
> **signed / mixed-signed**（simple → Booth2/4/8 → mixed + swap），达到与 unsigned 同等的
> 完整 LRAT + 独立 Lean 审计水平。本文件自包含，读完即可开工。
> 上游总计划：`docs/M3-plan.md`（第 4 节）。本线严格内部串行 **A1 → A2 → A3**。

## 0. 你的角色与启动条件

- **启动条件**：M0 统一规格层、M1 unsigned MAC、M2 常数场景 A 均已完成（已满足，立即开工）。
- **你独占的文件**：
  `search/partial_product_model.py`、`search/booth_candidates.py`、`search/booth_splice.py`、
  `search/run_raw_frontier.py`、`search/column_peel.py`、`search/row_pairs.py`、
  `search/peel_miter.py`、`search/SignedArithmetic.lean`（新建）、
  `lean-foundation/BoothArithmetic.lean`（只加法）、`search/PartialProductModels.lean`（只加法）、
  emitter 的算术内容、`search/input_spec.py` 的 signed adapter（只加法，需协调者 review）。
- **不要碰**：`carry_*`、`sign_tail`、`certify_sparse_carry`、`check_terminal`、`receipt_route`
  （M3 不变量）；`tests/regression.py`/`baseline.json`（归线 D，改动需求提交给 D）；
  `prepare_lean.py` 的命名/前缀逻辑（归线 C，你只按冻结约定取 signed 规格）；
  B/C 两条线的任何新文件。
- **硬前提**：线 C 的 `--module-prefix` 机械改名 PR（C-PR1）**先于你的 emitter 改动合入**，
  你先 rebase 再改 emitter 算术内容。

## 1. 必读文档

- `docs/M3-plan.md`（总计划，重点第 4、8、9、11 节）
- `docs/new_feature_signed_multiplier.md`（需求与难度评估）
- `docs/new_feature_roadmap.md`（阶段 3 约束）
- `docs/M2-plan.md`、`docs/M2-progress.md`（M2 边界与格式）
- `docs/algorithm-overview.md`（当前证明链：前沿、进位边、端点细化、终端、Lean 拼接）
- 代码：`search/input_spec.py`、`search/booth_candidates.py`、`search/booth_splice.py`、
  `search/emit_booth_math.py`、`search/emit_math_join.py`、`search/prepare_lean.py`、
  `lean-foundation/BoothArithmetic.lean`、`search/PartialProductModels.lean`、
  `search/FreshBoothBase.lean`、`search/BoothMathSign.lean`

## 2. 范围

**做**：both-signed simple 全证书 → signed Booth2/4/8 顶行/符号扩展 → mixed-signed + swap；
任意位宽、裁剪输出、逐位证明、certified 与 `--no-cert` 双路径、signedness resume 一致性。

**不做**：
- signed MAC（`signed && c_width`）——留阶段 4，你只在 CLI 加**主动拒绝**守卫；
- signed×固定位组合——留阶段 4；
- fixed×Booth/fixed×MAC 证书——M2 遗留边界（`prepare_lean.py:48-51` 只允许 simple 无加数
  固定布局），**不在本线解除**；
- latch/trace/时序、guard 透传、共享前沿多终端。

## 3. 代码现状（已逐条核对）

1. **signed 数据语义已在规格层**：`input_spec.py` 的 `Operand.signed`、`signed_value`、
   `operand_value`/`result_bit_value`、`sample_batch` 已按补码解释，`signed` 已进入
   `obj()`/`spec_sha256()`。**采样与独立仿真的 signed 语义不需新写**，缺的是参考算术、
   Lean 字/乘积与 CLI。**无需 bump `SPEC_VERSION`。**
2. **参考构造与 Lean 全是 unsigned**：`booth_candidates.control_pins`（约 37-40）越界补 0；
   `booth_splice.make_rows`（约 44）数据字零扩展；`emit_booth_math.aInput`（约 152-161）越界
   `false`；`emit_math_join.product`（约 85）为 Nat 乘积；`prepare_lean` End2End 用 Nat 除法取位。
3. **soundness 缺口**：signed 规格经 `--input-spec` 目前可流入 unsigned 参考构造，要到
   `run_raw_frontier.make_frontier` 的独立仿真（signed 感知）才被拦下。**你的第一个 PR 先补
   解析期显式守卫**（支持落地前主动拒绝，同 M2 对场景 B）。
4. **signed 语料已导入**：`examples/signed_multipliers/`（RevSCA 网表 + `signed-genmul_4x4`，
   `search/build_signed_examples.py` 已做补码仿真验证）；`tests/regression.py` 已解析
   `signed_a/signed_b` 列但 `run_case` 未转发；catalog 中该语料 `expected: fail`；
   `run_example.py` 显式拒绝 signed 用例。
5. **行移位假设贯穿 8 处**：`STRIDE[model]*j` 出现在 `booth_splice.reference`、
   `run_raw_frontier.make_frontier`、`peel_miter`、`row_pairs`、`column_peel`、
   `emit_frontier_bound`、`emit_math_join`(×2)、`booth_candidates`(coverage)。signed 修正行
   （shift=na 或 nb）打破统一公式，必须集中到 `row_layout` 一个几何 helper。
6. **顶层定理名**：`AffinityEngine.End2End.mult`（无加数）/`.mac`（有加数，
   `prepare_lean.py:138`）。signed 复用同名、由 spec 哈希区分；**不要改定理名管线**。

## 4. 设计决策 A-1（定死，不要各文件各写一套）

记 $S_w(x)=x-2^w x_{w-1}$。核心恒等式（模 $2^{n_a+n_b}$）：

$$A_sB_s\equiv A_uB_u-s_a2^{n_a}B_u-s_b2^{n_b}A_u .$$

**数据字保持零扩展，recoder 控制位符号扩展，符号修正用"修正行"。**

- **simple**：保留全部 unsigned AND 行（现有证书逐字复用），追加至多两个**修正行**：
  recoder signed 一行（shift=na，幅值字 $B_u$，sign $s_a$），data signed 一行（shift=nb，
  幅值字 $A_u$，sign $s_b$）。修正行位 $k$ 为 $(\sigma\land m_k)\oplus\sigma=\sigma\land\neg m_k$，
  行值 $u+\sigma-2^W\sigma=-\sigma M$，正是现有 `bit_inverted_control` 的代数，**无需新行语义**。
- **Booth（radix2/4/8）**：recoder 越界控制位取 MSB 后 $\sum_j digit_j 2^{stride\cdot j}=S_a$
  **精确成立**（$word$ 与 $overlap$ 在符号扩展下代入即得，$stride\cdot k\ge n_a$ 由现有
  `row_count` 保证）。**Booth 的 recoder 不需要修正行**，只要符号扩展控制位 + 新 `decodeS`
  定理；data signed 仍追加一个修正行（shift=nb，幅值字为 recoder 的 $n_a$ 位零扩展字）。
- **最终位规格**：一律用**非负模剩余**取位：`resultNat := Int.toNat (productS % 2^W)`，
  经 `Int.emod` 的 omega 桥接，避免对负 `Int` 用截断除法。`productS : Int`，`product : Nat`
  （unsigned）保留。
- **signed MAC 警示**：$result\_width>n_a+n_b$ 时交叉项 $2^{n_a+n_b}s_as_b$ **不再消失**，
  必须显式处理——这是 signed MAC 留阶段 4 的原因，你只加 CLI 守卫。

## 5. 全局不变量（必须遵守）

1. **legacy 逐字不变**：连续 unsigned 规格的 canonical JSON、哈希、搜索产物与 Lean 文本
   逐字节一致；`tests/test_partial_products.py` 与现有回归保持绿色。
2. **identity 贯穿**：signedness 已在 `spec_sha256`；新产物携带完整 identity，resume 对不一致
   在创建 rebuild 目录之前拒绝。
3. **采样不构成证明**：所有 signed 语义由 SAT/LRAT + 独立 Lean 审计闭合；`--no-cert` 仅
   求解器采信。
4. **foundation 只加不改**：既有 `lean-foundation/*` 定理不动，新定理放新文件或加法扩展。
5. **signedness 跟随逻辑操作数**而非 Booth recoder/data 物理角色（swap 下尤其）。

## 6. 任务拆解（按 PR）

### A-PR1：signed 守卫 + adapter + CLI + `row_layout` + signed simple 参考（搜索级）

- `input_spec.py`（加法）：`signed_mult(a_width,b_width,signed_a,signed_b,result_bit,output_index)`、
  `mac_signed(...)` adapter；`lean_signed_operand_word(operand)`（连续快路径保留 `inputNat`，
  常量/稀疏走 `wordOf`）。`operand_value`/`sample_batch` 不改。
- `run_with_lean.py`：新增 `--signed-a/--signed-b`；`make_request` 按 signed 选 adapter；
  **解析期守卫**（`resolve_tools` 之前）：本 PR 落地前拒绝一切 signed，落地后拒绝
  `signed && c_width` 与 `signed && 非 simple`（A2 前）；resume 显式核对 signedness。
- `run_example.py`：删除 signed 拒绝（约 83-85），从 CSV `signed_a/signed_b` 转发旗标；
  `CORPORA` 补 `signed_multipliers`。
- `partial_product_model.py`：新增 `row_layout(model,spec,swap)`（unsigned 返回 `[stride*j]`
  逐字一致，signed 追加修正行 shift），替换第 3.5 节的 8 处调用点。
- `booth_candidates.mkref`/`booth_splice.make_rows`：simple 分支按 `row_layout` 生成修正行位
  $\sigma\land\neg m_k$；`signatures` 复用 `bit_inverted_control` family；`run` 独立自检改用
  `result_bit_value(spec,assignment)`；`digits`/`bits` 对负 int 的补码位提取写单测锁定。
- 测试：`tests/test_signed_products.py`（镜像 `test_partial_products.py`：`MODELS × swap ×
  math_sign × (signed_a,signed_b)`，期望值用 `result_bit_value`，不手写公式）；
  `row_layout` unsigned 与旧 `STRIDE*j` 逐字一致断言；负 int 位提取单测；legacy 逐字节回归。

### A-PR2：signed simple Lean 证书

- 新建 `search/SignedArithmetic.lean`：`wordS`/`wordS_eq`、修正行引理 `codeNeg`/`muxNeg`/
  `pickWordNeg`（镜像 `pickWordSimple` 模式）、`bitOfModuloInt`（omega 桥）。
- `emit_booth_math.emit_row`：simple 修正行走 `pickWordNeg` 分支（`checkRowWith`/`rowSoundWith`
  复用）；`emit_words` 数据字零扩展不改。
- `emit_math_join`：`product` 保留 Nat unsigned；新增 `productS`（按 spec.signed 条件生成，
  unsigned 不生成新文本）；`r{j}` shift 读 `row_layout`；`arith` 目标改 `eval grouped = productS`；
  `spliceMod`/`normalized` RHS 改 `productS % M`。
- `prepare_lean.py`：signed 时 `resultNat := Int.toNat (productS % 2^W)`，`bitOfModulo` 换 Int 版；
  守卫按 A-PR1 阶段规则；manifest 补完整 spec。
- `emit_frontier_bound.py`：start tokens 按 `row_layout`。
- 验收：≥1 个 signed simple 样例 LRAT + 独立 Lean 审计（`lean_end_to_end=audited`）；
  极值（0/1/−1/minneg/maxpos/minneg²）；1×1 signed；错误 signedness 出反例（正对照）；
  signed resume 拒绝混用。

### A-PR3：signed Booth2/4/8

- `booth_candidates.control_pins`：越界 pin 按 signedness 取 0 或 MSB；`digits`/采样同步。
- `booth_splice.make_rows`：数据字零扩展不改，data-signed 修正行按 A1 机制追加。
- `emit_booth_math`：`aInput` signed recoder 越界返回 MSB denote（非常量/稀疏走符号扩展版）；
  `xSpec` 目标改 `wordS`；`padded` 的 `overlap n = 0` 改 `overlap n = s_a`（radix2/4/8 分别处理）。
- `lean-foundation/BoothArithmetic.lean`/`search/PartialProductModels.lean`（只加法）：每 stride
  新增 `decodeS`/`productColumnsS`（假设符号扩展与 $stride\cdot k\ge n_a$）。unsigned 定理不动。
- `prepare_lean.py`：解除 `signed && Booth` 守卫；`signed && c` 仍拒绝。
- 验收：每模型×swap×math-sign 1–5 位穷举；≥1 个 signed Booth 样例审计；顶行/符号扩展边界
  （stride 整除、1×1、recoder MSB）；真实 RevSCA signed 网表代表位 screened + 抽样审计；
  搜索收敛单独记录（"代码支持"与"预算内闭合"分开验收）。

### A-PR4：mixed-signed + swap + 完整回归

- signedness 跟随逻辑操作数（`operand_roles`），重点验证 swap 下修正行角色互换（幅值字取
  **逻辑**另一操作数）。
- auto 排名在 signed 网表上的 simple/radix 覆盖率对比，必要时修正 `cov_target` 对 signed
  高位的语义。
- signed 语料期望 `fail → pass` 按位逐个翻转（提交给线 D 的 catalog 承载，你提供闭合证据）；
  `build_signed_examples.py` 扩展 mixed 组合与小网表。
- 验收（线 A 完成闸门）：四种 signedness×模型×每位×swap 穷举；极值；证书/no-cert 双路径；
  resume 一致性；≥2 个真实 signed 网表位审计；signed MAC/signed×fixed 守卫生效；
  unsigned 回归原结果。

## 7. 接口冻结点（开工前先与协调者确认）

- **F0**：`row_layout(model,spec,swap)` 签名与 `row-aliases.json` 行格式（修正行的
  shift/sign/bits 编码）；`input_spec` 加法白名单（signed adapter、`lean_signed_operand_word`）。
  若你把 A1 拆成"参考 agent / Lean emitter agent"两棒，交接契约就是这两条。
- **F1（A1 审计稳定）**：signed simple 证书形状（`productS`/`wordS`/修正行引理名）冻结，
  此后 A2 只加法定理；线 B 在 F1 后启动。

## 8. 测试映射汇总

| 需求 | 测试 |
| --- | --- |
| 四种 signedness 穷举 | `tests/test_signed_products.py`（全矩阵，期望用 `result_bit_value`） |
| 极值 | 同上显式样本：0、1、−1、最小负数、最大正数、最小负数自乘 |
| 1×1 / stride 整除 / 顶行 | 边界子矩阵 + `control_pins` 符号扩展单测 |
| 修正行几何 | `tests/test_partial_products.py` 扩展：`row_layout` unsigned 与旧 `STRIDE*j` 逐字一致 |
| 负 int 位提取 | `digits`/`bits`/`ctrl` 对负样本与显式补码位一致 |
| 裁剪高位 | signed simple/radix4/radix8 裁剪 AIG 语料 + l2/l3 |
| 证书双路径 | catalog signed 代表位 l3 opt-in；no-cert 全矩阵 l2 |
| resume signedness | 扩展 `tests/test_spec_identity.py`：同 raw 改 signedness → 哈希不同 + 拒绝 |
| 错误 signedness 不可证 | 新增 `tests/test_signed_negative.py`（泛化 `test_mac_negative.py` helper，含正对照） |
| 守卫 | signed MAC、signed×fixed、A1 前 signed Booth 解析期拒绝 |
| Lean 文本 | `productS`/`wordS`/`Int.toNat` 出现且 unsigned 文本不变 |

## 9. 风险与注意

1. **signed 搜索收敛**（最高）：顶行/修正行匹配不上 → 虚拟项增多、进位搜索变难。模型级穷举
   独立于搜索验收；RevSCA 先 no-cert 筛再 l3；闭合率单独记录；沿用 M1 杠杆（gap 分裂、
   列局部拟合、末位延迟、OMP 救援）。
2. **符号扩展/顶行 padding 的"采样对但定理错"**：1–5 位全矩阵穷举 + 极值 + stride 整除
   边界；`padded` 改 `overlap n = s_a` 后必须 l3 审计；`decodeS` 假设显式进定理陈述。
3. **负 Int 除法/取模**：最终位一律非负模剩余，禁止对负 Int 用 Nat 式截断除法。
4. **A×C emitter 冲突**：C-PR1 先合入，你只改算术内容，rebase 后再动 emitter。
5. **不要越界**：signed MAC、signed×fixed、fixed×Booth 一律主动拒绝，不要"顺手支持"。

## 10. 工作方式

- 在独立 worktree（建议 `m3-signed`，分支 `m3/signed`）工作；`scripts/build_foundation.sh`
  与 toolchain 链接按仓库 `scripts/orca_create_worktree.sh` 的 hook 配置。
- 每个 PR 保持 legacy unsigned 回归绿色；`--cpus`/`AFFINITY_ENGINE_CPUS` 控制并行预算，
  输出目录用独立 `/tmp` 前缀。
- PR 顺序：A-PR1 → A-PR2（到 F1）→ A-PR3 → A-PR4；每个 PR 独立 review，错误 signedness
  负例（含正对照）是最终 soundness 门禁。
- 完成后向协调者提交：各 PR 链接、穷举/审计证据、signed 语料期望翻转清单、遗留风险。
