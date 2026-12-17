# M4 实施计划：集成闸门、证明语义闭合与 F2 行为契约

本文落实 [路线图阶段 4/5](new_feature_roadmap.md)，承接 [M3 计划第 2/9/10/13 节](M3-plan.md)、[M3 最终结果](M3-final-result.md)及各线交接。本文只规划；此次任务只新增本文，不修改生产代码、不 commit。下文 PR、脚本、测试及 worktree 均为后续实施任务，不表示已执行。

核查基线：2026-12-17，本 worktree HEAD 与本地 `main` 均为 `8cd6a8f11af1ba1acdccc84cc45390ffe01f47c5`，核查开始时工作区干净。以这个提交的代码为事实来源；历史 handover 是任务书，不当作完成证据。此次没有重跑求解器/Lean 重型套件，历史通过记录与本次静态核查分开表述。

## 1. 目标、完成定义与范围

M4 交付可独立审计的 signed MAC、signed×fixed/assume 的必要组合、signed 整字乘法及 MAC/一步累加字定理；解除 M2 的 fixed/sparse×Booth/MAC 证书边界；保持现有 unsigned 结果和 legacy Lean 文本；补齐并冻结 F2 schema；生成可复跑、证书层次明确的 Python 基线。

完成定义是：第 11 节各项闸门均有可追溯证据，F2 契约包包含真实产物 golden、正负例及版本策略，基线覆盖集合与排除集合明确。不能以“接口支持”“采样正确”“screened”代替独立审计，也不能以“主分支已合并 M3”代替组合验收。

明确不做：C++ 实现/ABI、原生时序/latch/trace/归纳、固定 N 展开、reset/enable/valid、饱和算术、表达式 IR、guard 向 row/carry/terminal 层层透传、共享前沿多终端优化、通用搜索算法重写、扩大终端窗口的默认值。累加仅为 `next_acc = A*B + acc_current (mod 2^W)` 的一步组合关系。条件整字聚合不是本期硬交付：条件单 bit signed MAC 必做，无条件 signed/fixed 整字必做；条件多 PO 若未实现须解析期拒绝，不能把条件位证书聚成无条件字定理。

## 2. 当前代码事实与文档校正

### 2.1 已逐项核查的实现

| 模块 / 函数 | 当前事实 | M4 后果 |
| --- | --- | --- |
| `search/input_spec.py`：`InputSpec.validate/obj/canonical_json`、`operand_value/result_value/result_bit_value` | 显式 PI/Const 位来源、A/B/C 独立 signedness、模语义已具备；W 为正数即可，不限于 `na+nb`；canonical JSON 排序且紧凑 | 不改字段语义、序列化或 `SPEC_VERSION`；宽结果乘法也属于交叉项修复面 |
| 同文件 `mac_signed`、`lean_operand_word/lean_signed_operand_word` | signed MAC adapter 已存在，C 默认 unsigned，可传 `signed_c`；后一个 Lean helper 仍表示零扩展数据字，不是完整补码值 | 新增完整语义 helper，不能把现有 helper 偷换成 signed 值 |
| `run_with_lean.py`：`reject_unsupported_signed/main/run_assumed` | A/B signed 且有 C 或 sparse/fixed 时拒绝，`--no-cert` 也不绕过；assume×signed 拒绝；assume 出证另拒绝 C 及非连续 base | 至少三层能力检查需依赖证明完成后逐项开放 |
| 上述守卫及 `prepare_lean.py` 的 signed 分派 | signed 判定主要检查 A/B，没有统一纳入 C.signed；CLI 无 `--signed-c` | C-only signed 不能被默认为 unsigned 成功路径，先补显式保护，再交付支持 |
| `prepare_lean.py::main` | fixed/sparse 仅 `simple` 无 C 放行；恢复 spec 后检查 PI/PO/identity，重建所有算术行；单 bit 顶层为 `mult/mac` | 不能仅删约 48–51 行守卫；先修 emitter 的输入读取与 addend |
| `booth_candidates.py::control_pins/mkref/signatures` | 控制位按 signed MSB 扩展；特征与修正行编号仍依赖现有行形状 | 新增交叉项须同步特征/行类型，不使旧修正行被误当新行 |
| `booth_splice.py::make_rows/reference` | simple 有至多两条负修正行；Booth 有 data 负修正行，幅值仍为 unsigned recoder 字；没有正交叉项 | 目前只在产品位宽内与完整 signed 乘积模等价 |
| `partial_product_model.py::row_geometry/row_layout` | 实际权威同时包含每行 `(shift,width)`，layout 只是 shifts 投影 | 扩展几何须同步 widths，不能恢复 `STRIDE*j` 全局假设 |
| `emit_booth_math.py::emit_words/emit_row/emit_corr_row/main` | 有 `wordOf` 和非连续分支；仍有 `.bits[0].index`、PI-only 证明生成、修正行“最后一行”分派 | fixed/Const 必须逐分支审计；插新行后必须按行类型分派 |
| `emit_math_join.py::emit_signed_simple/emit_signed_booth/main` | 两个 signed 分支拒绝 C，W 写死 `nr+nd`；`productS` 是展开修正表达式；simple 的 xSpec/ySpec 仍有连续 PI 假设；unsigned C 用 `off=na+nb` | 宽结果、signed C、布局泛化、规格语义桥都是实质任务 |
| `run_raw_frontier.py::make_frontier` / `emit_frontier_bound.py::main` | 搜索 C 已取 `spec.c.pu_literal(k)`；Lean frontier C 仍按 `2*(na+nb+k+1)` 构造 | 这是 fixed MAC 出证的具体阻塞点，不是纯 CLI 限制 |
| `SignedArithmetic.lean` / `lean-foundation/BoothArithmetic.lean` / `PartialProductModels.lean` | 有 `pickWordNeg`、`signedModBridge`、`wordS/decodeS/productColumnsS` 及 radix2/4 对应定理 | 复用负行及模桥；新增完整乘积恒等式和符号扩展到逻辑字的桥 |
| `prepare_lean_assumed.py::main` / `emit_cofactor_transfer.py::_operand_bridge/emit_top` | 只传 base/cofactor A/B；生成 `multAssuming` 与 `originalProduct/productBridge`；bridge 假定 base 连续 | 条件 MAC 必须增加 C；signed 必须桥接符号位及模结果 |
| `emit_cofactor_transfer.py::emit_top` | 虽接收 prefix，正文仍硬编码 `AffinityEngine.InputSpec/FreshWord/WeightedChain/End2End` | 非空 prefix 的条件顶层存在模板缺口，应补回归，不能直接声称条件多 PO 可用 |
| `lean-foundation/PairCheck.lean` | `pairSound` 等基础设施可支持现有一次 transfer | 不扩张信任基础，不更改 LRAT/Tseitin 检查器语义 |
| `word_spec.py::WordSpec/load_word_spec` | 构造器排序，strict loader 拒绝未按 result_bit 排序；PO 索引可非递增；缺位合法但仅 conjunction | “乱序”要区分文档顺序与 PO 重排；不是所有缺位输入都解析失败 |
| `run_word.py::main/aggregate_word/bit_report`、`emit_word_aggregate.py::ref_equality/bit_theorem/main` | 逐位调用与独立聚合已实现；RHS 固定选 `product/result`，refEq 只展开 unsigned 定义 | signed 整字尚不能直接继承线 A；需 `resultNat` 与跨位语义等价证明 |
| `lean-foundation/WordAggregation.lean` | `mod_pow_eq_wordOfBits` 对任意 Nat 适用 | 传入 signed 的非负模代表即可，无需改输出字为 Int |
| `tests/regression.py` | 有 search/assumed/word/bridge 分派、signed 转发、classify/case_meta；分类仅 closed/terminal/budget/search | 补审计层次、失败阶段、CPU/环境等；保留旧分类兼容字段 |
| `tests/regression_cases.json` / `baseline_summary.json` | catalog note 仍有“signed 尚未实现”陈旧文字；summary 46 例：41 closed、2 terminal、2 budget、1 search；closed 含 cert_mode=none | 不能宣称 41 例全部独立审计，也不能当作同预算全集测量 |
| `schemas/`、`tests/schema/`、`tests/differential/` | 当前树没有这些目录；存在 `tests/test_differential_faults.py`，不是 M3 D2 全部草案/golden 交付 | F2 从实际产物补建草案，不假设草案已在 main |

### 2.2 与历史描述的差异如何处理

M3-plan 的第 1 节是 M2 checkout 快照，“参考与 Lean 全 unsigned”等描述已被 M3 实现取代；不能照抄为当前事实。第 7/13 节所列完整 D2 schema/golden 门票尚未在树中出现，M4 将其显式补齐。M3-final-result 的交付总结较接近实际，但“整字 MAC”限于现有 unsigned 聚合，不含 signed 联调。

M3 的 signed 高位只读分析保留了“尚未独立审计”的当时边界；后续 E 已实现 `frontier_augmented` 白名单、代价及 stride 排序，最终结果记录 PO31/PO63 审计。M4 复用 E 修复，不重新立项 P0，也不凭 `/tmp` 历史现场作新验收。核查 `fit_sparse_carry_ranked.py`、`certify_sparse_carry.py`、`run_carry_discovery.py` 的这条路径，新增交叉项若进入增强 frontier 仍走相同认证边界。

## 3. 全局不变量与支持矩阵

1. `InputSpec` 仅允许新增 adapter/helper；既有字段、canonical 字节、哈希、signedness 跟随逻辑操作数的语义不动。AssumedSpec/WordSpec 保持独立包装。预算/模型不进入逻辑 spec 哈希。
2. 连续 legacy unsigned CLI 的默认搜索行为与 Lean 文本逐字节保持；空 `--module-prefix` 保持原输出。新通用分支不能无条件重排旧文本或旧门构造顺序。
3. 新语义均由 SAT/LRAT 和独立 Lean 审计闭合；`--no-cert`、外部 screened、sources generated 与 audited 分层记录。未知/超时/局部抽象反例不是原电路错误的证明。
4. 不改无条件核心检查器的语义；条件只在 cofactor transfer 处出现。constant 0/1 是逻辑位来源，不缩短原操作数位宽。
5. 单 bit `AffinityEngine.End2End.mult/mac`；signed 用 spec 哈希区分，不能改名逃避接口兼容；多 PO 用 `Bit{k}` 前缀；整字 `AffinityEngine.Word.End2End.word/wordMac`，partial 仅 `conjunction`。条件沿用 `End2EndAssuming.multAssuming`，新增 `.macAssuming`。
6. 所有恢复在创建 rebuild 目录前验证 raw/spec/assumption/cofactor/word/per-bit identity；新契约版本不能使旧证据被错误认作新格式。

| 能力 | M4 必须支持 | 开放顺序 |
| --- | --- | --- |
| unsigned 旧乘法/MAC | 既有结果与文本不变 | 全程门禁 |
| signed A/B mixed/both、unsigned 或 signed C | simple/radix2/4/8、swap、W 窄/等/宽 | 参考与 Lean 闭合后 |
| fixed/sparse 场景 A | signed/unsigned、Booth、MAC、keep/compact/显式稀疏 | 布局证明完成后 |
| assume 场景 B | signed 单 bit 乘法/MAC，A/B 符号位及 C 固定位 | 场景 A + 原始语义 bridge 后 |
| 整字 | signed/mixed/fixed 乘法、MAC/acc；完整或 partial | 单 bit RHS 契约冻结后 |
| 条件整字 | 本期可推迟；明确报 unsupported | 不得自动降级为无条件聚合 |

## 4. 数学与参考构造路线

### 4.1 完整 signed 恒等式

令 `U_a/U_b/U_c` 为原始位来源的无符号字；`s_x` 为“该操作数 signed 且 MSB=1”的 0/1 值，unsigned 时恒为 0。定义：

\[
S_a=U_a-2^{n_a}s_a,\quad S_b=U_b-2^{n_b}s_b,\quad
S_c=U_c-2^{n_c}s_c.
\]

无 C 时 `S_c=0`。完整恒等式在 Int 中成立：

\[
R=S_aS_b+S_c
=U_aU_b-2^{n_a}s_aU_b-2^{n_b}s_bU_a
+2^{n_a+n_b}s_as_b+U_c-2^{n_c}s_c.
\]

结果统一为 `resultNat := Int.toNat (R % (2:Int)^W)`，W 来自 `spec.result_width`，第 k 位取 `resultNat / 2^k % 2`。不直接对负 Int 作截断取位。宽度 adapter 的默认值仍为 `max(na+nb,nc)+1`；显式 InputSpec 的模回绕宽度同样有效。

关键反例固定纳入回归：2×2 both-signed，A=B=`11`（−1），C=0，W=5。正确结果为 1；缺交叉项得到 `9−12−12=−15 ≡17 mod32`，第 4 位错误。不能只测低四位。另测 `minneg*minneg`、混合 signedness、C-only signed，避免只修 A/B both-signed。

### 4.2 交叉项进入实际参考 AIG

选定方案：沿用所有现有负修正行，新增一条**正的单 bit 交叉行**。当 A/B 都 signed 且 `W>na+nb` 时，`q = land(a.MSB,b.MSB)`，行 `(sign=0,bits=[q])`，几何 `(shift=na+nb,width=1)`。q 可能是增强门或因 fixed 折叠为 0/1；均由 AIG 求值与局部检查绑定，不从样本推定。

- simple 的已有两条负修正行与正交叉行给出完整展开式。
- Booth 控制字已按 recoder 符号扩展，主行和为 `S_recoder*U_data`；现有 data 修正是 `−2^nd*s_data*U_recoder`，所以**仍要加** `2^(nr+nd)*s_recoder*s_data`。不能误认为 Booth 自动包含交叉项。
- 当 `W<=na+nb` 不生成交叉行，保留旧窄乘积参考形状；Lean 显式证明被省项被 `2^W` 整除。不是声称不含该项的展开式在 Int 中就等于完整乘积。
- 新行附加在原行后，不改变旧行编号；新增行种类 helper（建议 `row_kinds`，加法接口），替换“data correction 是最后一行”的隐式判断。`row_geometry/row_layout` 与 `make_rows` 长度、编号一一对应。
- `mkref/signatures` 增交叉特征的 literal/签名，缺物理别名时保留虚拟项；`reference`、frontier、row alias、peel/row-pair 消费相同几何。不得为提高匹配率把未认证项删除。

### 4.3 C 的 signed 权重

C 仍在压缩后、模归一化前加入，不参与早期乘法压缩器。unsigned C 保留原位权；signed C 等于位字和减 `2^nc*s_c`。选择新增共享 helper 产生 C 的有符号线性项，搜索和 Lean start 同源；负项经现有模归一化转成非负 token 表示。Lean 的 `cLinear` 精确表示 Int `S_c`，`canonicalModuloSound` 连接到 start 的非负模表示。

如果 `nc>=k+1`，负项对目标模数消失，但符号位本身的正权位仍按普通位列保留；如果 `nc<k+1`，必须体现符号扩展。宽 C 被截到目标位时也遵循此规则。最小测试为 A/B unsigned、C signed 且 C=−1，检查高于 C 位宽的输出位。

## 5. Lean 算术与 M2 边界清偿

### 5.1 新证明链

在 `search/SignedArithmetic.lean` 加法增加（名称可在 PR1 固定）：`signedMulExpand`、`signedMacExpand`、`crossTermModZero`、逻辑位列表的 signed 字定义/值引理及符号扩展引理。`wordS/decodeS` 在 `lean-foundation/BoothArithmetic.lean`，radix2/4 在 `PartialProductModels.lean`；只在现有引理不足时追加引理，不改 unsigned 陈述。

生成器的证明顺序：

1. `FreshWord` 将 PI/Const/稀疏列表解释为原始操作数的 `U_x` 与 MSB；证明 Booth padding 后 `wordS` 等于逻辑 `S_recoder`。unsigned recoder 的 padding 后 MSB 必须证为 false。
2. `FreshRow` 继续给出负修正行 `pickWordNeg` 证明；新交叉行给出 `wh([q]) = s_a*s_b`，q 的 AND 语义由局部检查/图绑定推出，不能信任 Python 布尔结论。行别名仍走 LRAT。
3. `emit_math_join` 区分 `rowProduct`（行和）与规范 `productS := S_a*S_b`，再定义 `resultS := productS+S_c`。宽模式证明精确相等；窄模式证明相差整倍数再取模。原有 `productS` 展开式不能被直接当作新的规范语义。
4. `arith/arithC` 加 `canonicalModuloSound` 得 `start ≡ resultS (mod 2^(k+1))`；用现有 `signedModBridge`，前提 `k+1<=W` 从 spec 验证导出。
5. `normalized` 接 frontier，`WeightedChain.retained` 接原始 PO，`prepare_lean` 输出同名 `mult/mac`。另导出可供条件/聚合消费的“resultNat 等于原始规格模结果”引理，证明定义不依赖模型、swap、目标位或增强图偶然编号。

新路径的 signed 判定是 `any(op.signed for op in spec.operands())`；C-only signed 必须进入这一分支。新 helper 不改旧 unsigned 生成字符串。

### 5.2 M2 遗留的裁决：本期解除

本期解除 fixed/sparse×Booth/MAC 的证书守卫，不将它整体推迟。它是 signed×fixed 与 signed×assume MAC 的硬依赖。若某分支未闭合，保留精确能力拒绝并将 M4 标记未完成，不能宣称本期必要组合已交付。

| 文件 / 函数 | 具体改动 |
| --- | --- |
| `input_spec.py::lean_operand_word` 周边新 helper | 输出通用 PI/Const 字、有效 sign literal、C signed 线性项；保留 contiguous fast path 和现有 helper 语义 |
| `emit_booth_math.py::emit_words` | `aInput` 从显式列表取位，越界按 recoder signedness 补 MSB/0；data 仍零扩展；为 Const 首位和全常量字消除 offset 依赖 |
| `emit_booth_math.py::emit_row/emit_corr_row` | 只对真实 PI 生成 `pi` 引理，0/1 用 denote_zero/one；检查重复/取反 pin；交叉行按种类处理 |
| `emit_math_join.py::emit_signed_simple/emit_signed_booth/main` | 通用 xSpec/ySpec/cWh，稀疏 recoder padding 不能用 `stride*n=list.length` 的错误等式；改用列表长度加补位引理；C literal 从 spec 读 |
| `emit_frontier_bound.py::main` / `run_raw_frontier.py::make_frontier` | 同步 C 位来源与 signed 负权模化，literal 0/1、一列多项、宽 C 截断一致；不修改压缩器 replay 语义 |
| `prepare_lean.py::main` | 证明路径就绪后解除布局守卫；copy/import SignedArithmetic 纳入 signed C；仍检查所有身份与 row 重建 |
| `run_with_lean.py::main/reject_unsupported_signed` | 先统一能力检查再逐项开放；增加 `--signed-c`，fixed adapter 保留 signedness，resume 使用归一化 spec 比较；显式 input-spec 与 CLI signed 旗标冲突拒绝 |

每个模型必须有 fixed/sparse 的独立审计样例，不能只凭 `simple` 全绿删除通用守卫。keep/compact 的同逻辑规格用各自实际 PI 编号，不能只改元数据而不重建字。

## 6. 场景 B：signed×assume×MAC

保留一次查询 `good ∧ (origPO XOR cofPO)`、原图前缀、无条件 cofactor 核心。`PairCheck.pairSound`、`TseitinLast`、LRAT 独立回放保持原有边界。

- `emit_cofactor_transfer.py::_operand_bridge` 从连续 base 改为逐 BitSource 对齐：PI 被假设替换时从 good 导出等式；原已固定 Const 直接化简；保留 PI 从 prefixDenote/denote_input 搬运。遇到共享 PI 的矛盾 picks 在解析时拒绝。
- 对 A/B/C 同时证明无符号字和 MSB 相等，进而得到 `S_x(cofactor)=S_x(original)`，再用同余与 `Int.toNat` 得 `resultNat` 相等。RHS 必须是原始输入规格的 `S_a*S_b+S_c`，不是固定后的新名字或仅 unsigned `originalProduct`。
- `emit_top` 接收完整 base/cofactor InputSpec；无 C 输出 `multAssuming`，有 C 输出 `macAssuming`；正文所有模块引用都通过 `mp.namespace/module_name` 生成。保留原 unsigned 空前缀模板字节。
- `prepare_lean_assumed.py::main` 传完整规格，manifest 使用实际条件定理名；校验原始/条件/cofactor identities，拒绝 transfer 未过。`run_assumed` 解除 signed/C/layout 守卫须随该 PR 的审计证据落地。
- `run_assumed` 的子命令参数传递逐项核查（当前手拼参数，不天然继承所有 model/no-cert/swap 选项）；在本期所支持组合上锁定一致行为。不能让父状态标记 no-cert 而子流程仍按另一模式运行。

验收包含：符号位 assume 0/1、C 普通位及符号位 assume、mixed swap；两个不同 prefix 的条件证明在同 root 编译；无 good 时确有原图反例；错误假设不是一律应失败（它可能定义另一个合法条件性质），负例必须选 good 可满足且性质被独立反例否定的假设。

## 7. 整字 MAC 与一步累加

`WordSpec` 不新增算术语义，不改变排序/canonical。`run_word` 继续逐位独立运行，失败位禁止聚合；补齐 CLI 参数传递与 signed/fixed 规格预检。

`emit_word_aggregate.py::main/ref_equality/bit_theorem` 增 signed 路径：选择规范 `resultNat`，利用第 5 节语义桥把各模型、swap、前缀下的 RHS 搬到同一原始规格值。不能只把 `top_ref='resultNat'` 加进当前 `simp only [product,addend,inputNat]`；当前 signed 的 RHS 含各自行控制、wRec、aInput，不保证定义相等。

`WordAggregation.mod_pow_eq_wordOfBits` 接任意 Nat，复用即可：

\[
outputWord = resultNat \bmod 2^W
= \operatorname{toNat}((S_aS_b+S_c)\bmod 2^W).
\]

对完整映射仍名 `word/wordMac`；partial 只证明列出的位合取；C 是常量 0 但存在时仍按 spec.c 的存在输出 mac/wordMac，不自动改变算术类别。一步累加样例让 C 对应 acc_current 输入、PO 对应 next_acc，不添加时间量词。

聚合前核对 raw 哈希、各位 spec/版本、operand signature、manifest 定理名与状态、所有 roots/oleans；聚合之后单独编译并审计顶层公理。测试至少包含 signed full product、both-signed wide MAC、mixed+C signed、fixed C 的 acc 字、partial、非单调 PO 映射、同 root 命名隔离、错误映射及篡改 per-bit identity。

## 8. F2：从实际产物补建并冻结契约

### 8.1 草案清偿与版本策略

当前没有 D2 schema 目录。先从当前产物和 loader 提取草案及 golden，再随 M4 新功能补充，最后冻结，不能先把猜测格式冻结后让实现迁就。

保持 `InputSpec.spec_version` 和 canonical 字节不变；WordSpec/AssumedSpec 的现有版本及 hash 输入也保持。receipt/schema 版本与逻辑 spec 版本分离：建立外部契约索引 `schemas/contract-v1.json`（拟新增）明确各文件类型、schema ID、payload 版本/历史无版本形状。对 legacy unsigned 采用外部目录映射解释版本，不为了加 `schema_version` 改写旧 artifact/Lean 文本；新 envelope 若需要必须另名且有显式 reader，不隐式重解释旧文件。

### 8.2 必须冻结的文件与语义

| 契约组 | schema / golden 要求 |
| --- | --- |
| InputSpec、identity | 字段、PI/Const、signed C、result_width、canonical UTF-8、无换行哈希、拒绝重复键/未知字段的 loader 行为；raw/spec/version 与旧字段映射 |
| AssumedSpec、cofactor、transfer receipt | picks 规范序、assumption hash 的确切输入、原图/cofactor 双身份、good/root/PO 绑定；条件 claim 必须可识别 |
| WordSpec、逐位/聚合 manifest、report | strict loader 顺序与构造器排序分别定义；完整/partial、word hash、per-bit identity、prefix、roots/oleans 与聚合审计状态 |
| frontier summary / weighted-frontiers / row-aliases | 行编号/类型/shift/width、sign/bits、增强 literal 的图归属、C 及交叉项表示、spec identity |
| roster、edge/tail/endpoint index、terminal receipt | route、选中 cut/window/output、整数系数、证书引用、成功与未闭合分支；覆盖 direct/guard/terminal split 等实际变体 |
| root LRAT receipt、build manifest、status/audit index | CNF/图/proof 绑定、source/entry/audit_theorem、状态及公理白名单；schema 合法不等于证书有效 |

schema 约束结构，跨文件 identity、行几何、位映射、文件哈希、定理目标由语义 validator 检查；不能在 JSON schema 里假装能证明这些关系。严格 JSON 输入重复键应在解析层拒绝。当前 loader 的类型转换与 accepted/rejected 行为必须实测形成 golden；若需收紧兼容行为另列版本决策，不能以 schema 整理名义改变冻结 InputSpec。

golden 覆盖 AIGER roundtrip（常量/悬挂 PI/非连续）、CNF root/变量映射、RUP/LRAT 正反例、仿射系数重写、模块命名、spec/hash；另列 Python/C++ 差异：负数 `//`、非负模、宽于 64 位移、任意精度系数、溢出、JSON 整数精度。当前 `test_differential_faults.py` 扩展为真正契约测试，不能把两项篡改测试称为完整移植差分。

### 8.3 F2 通过条件

冻结记录包含代码 SHA、工具链版本、schema 清单/hash、样本清单/hash、兼容策略、每种 receipt 变体的 producer/consumer 和测试。所有已实现 feature 的正例产物通过结构与语义验证；每类关键字段至少一个变异失败正对照；从干净目录用 Python producer→validator→Lean audit 重放。unknown 版本拒绝，历史无版本格式只按明确 legacy profile 接收。

F2 在功能集成与数据验证之后、M5 启动之前签收。M3-plan 第 9 节“阶段 4 前冻结”在本期落实为“入口先固定兼容原则，出口冻结完整 schema”；理由是实际 D2 草案缺失且 M4 还增加交叉项/条件 MAC 产物。不改路线图的 M5 必须等待 F2 的依赖。

## 9. PR 粒度、依赖与 worktree 分工

下列是后续实施分工，不要求此次规划启动 agent。建议四个活跃槽：协调者 + A 算术/布局 + B 条件/聚合 + D 契约/回归；B 的条件和聚合顺序执行，避免同一 RHS 接口多人修改。

| PR | 主责 / worktree | 交付物 | 依赖与完成条件 |
| --- | --- | --- | --- |
| P0 入口与快照 | 协调者 / `m4-integrate` | 记录本基线、legacy golden、支持矩阵；补 C-only signed 和未支持宽结果/聚合的入口保护；统一能力检查计划 | 开始即可；不得误放不支持规格；旧功能不被封死 |
| P1 signed MAC 参考 | A / `m4-arithmetic` | 行类型/几何、正交叉行、signed C、所有 reference/frontier 消费点、模型穷举 | P0；仍保留 certified 守卫，低层构造与独立 Python oracle 全矩阵一致 |
| P2 signed MAC Lean | A | 完整语义桥、交叉项/C 证明、W=spec、顶层 mac、多模型审计 | P1；宽 MAC 高位 LRAT+Lean 后开放连续 signed MAC |
| P3 fixed/sparse 清偿 | A | 通用输入字、常量 pin、C frontier、Booth padding、fixed CLI/prepare 守卫解除 | P2；每模型 fixed MAC/乘法审计；不可只删守卫 |
| P4 条件组合 | B / `m4-compose` | 通用 operand bridge、signed/C 条件 RHS、macAssuming、prefix 修复、resume | P3 与语义桥接口冻结；signed×assume×MAC 审计及反例 |
| P5 整字组合 | B | resultNat 聚合、跨位 RHS 语义等价、signed/fixed acc 字、命名与负例 | P3；可先于 P4 合并，B 顺序开发；聚合本身独立审计 |
| P6 F2 草案/golden | D / `m4-contract` | schemas、语义 validator、契约 profile、golden/故障注入 | P0 后并行，消费 P1–P5 产物；本 PR 不宣告最终冻结 |
| P7 必要组合回归 | D | catalog 新分区、runner 参数/层次、正负例矩阵、E 保护回归 | P2–P5；所有必要项有正/反证据，不改变旧预期掩盖失败 |
| P8 集成与 F2 | 协调者 | 重放合并结果、冻结包、完整支持/推迟清单、M4 结果文档 | P4/P5/P6/P7；第 11 节 G0–G7 通过 |
| P9 Python 基线 | D 产出、协调者签收 | 固定预算运行、summary/report、语料分母、artifact 索引 | P8 的固定代码；G8 通过，形成 M5 oracle |

预计工作量：P0 1 人日；P1–P3 8–14 人日；P4–P5 5–9 人日；P6–P7 5–8 人日；P8–P9 2–4 人日，另预留重型审计机器时间与 20% 证明模板返工。并行依赖优先于估算，不为排期降低审计标准。

### 9.1 文件所有权与冲突处理

| 共享面 | 唯一写入主责 | 消费方与串行规则 |
| --- | --- | --- |
| `input_spec.py` 新 helper、`run_with_lean.py`、`prepare_lean.py` | A 提供补丁、协调者审阅 | P2/P3 先落，B 的 run_assumed 改动随后 rebase；不同时改 main |
| `partial_product_model.py`、`booth_*`、`run_raw_frontier`、peel/row_pairs、算术 emitter、SignedArithmetic | A | P1 冻结行类型接口；P2 冻结语义桥名称/类型；B 只消费 |
| `prepare_lean_assumed`、`emit_cofactor_transfer`、`run_word`、`emit_word_aggregate`、WordSpec | B | 条件与聚合都消费相同 spec 模结果；不各写一份数学定义 |
| `tests/regression.py`、catalog、schema/golden | D | A/B 提交独立测试文件与待追加 case 清单，由 D 合入 catalog |
| `baseline.json/summary`、冻结记录 | 协调者最终写入 | D 提交候选测量，禁止多个 worktree 并发刷新 |
| `lean-foundation/*`、构建脚本 | 对应证明作者，协调者串行审阅 | 只加法引理；禁止独立线各修改同一 foundation 定理 |

所有 worktree 从同一 main SHA 建立，各自独立 `/tmp/m4-<line>-<case>` 产物；重型任务分配不重叠 CPU，保存 `--cpus` 与 jobs。每次合并在集成树重新执行对应测试，不照收分支的旧报告。M3 已在 main，无需重新 cherry-pick M3；“合并各线”指 M4 新 PR，尤其按上述顺序处理 RHS、能力检查、manifest 共享面。

## 10. 必要测试矩阵与基线协议

### 10.1 三层测试，防止组合爆炸掩盖遗漏

**模型层穷举**：A/B 位宽 1..4，四种 signedness，四模型，swap 两值，合法 math-sign 模式；乘法各位全测。MAC 选 `nc∈{1,max(1,na+nb−1),na+nb,na+nb+1}`，C signed/unsigned；总自由 PI≤10 时全赋值，较大情况用定向极值与固定种子并明确标为采样。W 取 `max(1,na+nb−1)`、`na+nb`、`max(na+nb,nc)+1`；显式覆盖交叉项所在位及以上位。期望值只用 InputSpec 解释原赋值，不调用 make_rows 或同一参考构造。

**布局层**：A/B 的 MSB 固定 0 与 1、LSB/中间位、全常量 0/1/−1/min/max，C 普通位/符号位/全 0，keep/compact/乱序稀疏 PI；小宽度穷举。fixed=1 不能当作 PI literal；符号位固定 1 不能缩宽。场景 B 对同样位置使用 assume，在 good 内验证，good 外保留反例。

**证书层**：至少每模型各一例宽 both-signed MAC 的交叉项高位和一例 fixed/sparse MAC；signed C-only 与 mixed swap 各一例；场景 B 的 signed mult、signed MAC（含 C 假设）、非空前缀各一例；第 7 节整字各类。可复用同例覆盖多轴，但验收表逐项标注覆盖关系。全部保存 LRAT、审计索引及定理类型/axioms，不以 unit test skip 算通过。

建议新增 `test_signed_mac.py`、`test_fixed_mac_certificate.py`、`test_signed_assumed_mac.py`；扩展 `test_signed_products/constant_cli/word_end_to_end/spec_identity/differential_faults`。旧 `test_signed_negative` 的“unsupported”预期随对应能力开放改为成功或有针对性的真实反例，不一律删除负例。

### 10.2 故障注入

每项都有未变异正对照：删除/改符号交叉项；signed C 丢负项；错误 signedness；fixed/assume 0↔1；错 C PI；交换不等价 PO 映射；缺位/重复位；raw/assumption/cofactor/spec/word hash 变更；替换 per-bit manifest；LRAT 位翻转；增强 literal 归属错误；prefix 混用；resume 两两规格混用。

语义错误负例必须提供可验证原输入反例；结构/身份篡改可由 loader/audit 拒绝。局部 SAT 反例只记录局部不成立，不能误报原图不正确。无假设原图反例应验证 good=false，并另证明 good 可满足，避免空条件通过测试。

### 10.3 Python 基线的固定协议

保留 M3 summary 为历史参照，不用“41/46”宣称新全量闭合率。先用 `build_cases/expand_corpora` 枚举 examples 的 catalog 全集，登记 AIG/spec hash；未纳入语料列原因（重复、非目标格式、已明确推迟），不能静默只选 expected pass。

两张基线表：搜索表（全 catalog，no-cert）与审计表（冻结 l3 集合 + M4 必要证书集）。按语料、模型、signedness、布局、C、tier、proof 层次分别统计；分母包含预算失败，不把 skipped 混为 pass。保留原 `closure` 兼容字段，新增独立维度 `search_outcome`、`proof_outcome`、`failure_stage/reason`，区分 screened、solver-only、audited、audit_failed、unsupported、timeout/tool_error。

建议固定首版协议：`jobs=1, cpus=1, conflicts=5000000, recovery_rounds=4`，BLAS/OMP/MKL 线程=1；fast `solver_seconds=8, timeout=180`，full `16,1200`，hard `16,1800`（沿用 harness tier 默认）。l3-heavy 单独预先声明整例 3600s 与 Lean 单模块预算，不能失败后偷偷加预算合并统计。记录 timeout 的作用域、solver hang 保护、LP/OMP 配置、seed、机器/CPU/RAM/OS、Python/依赖/CaDiCaL/Lean 版本、源 SHA、命令、exit code、产物 hash、时间/内存及 audit 结果。

预算必须由实际子进程参数回读核对：word 每位与 aggregate 的 Lean 时限、assumed transfer 的 conflicts 都要记录；CLI 无法传递的项在 P7 补参数再测。M5 按相同协议比较最终语义和闭合率，不要求搜索路径、门编号、运行时间逐字一致。新旧 unsigned 结果比较须在相同机器/预算重跑，不以不同机器旧耗时作为硬阈值。

可执行入口（后续实施运行，P7 新增选项另在该 PR 文档登记）：

```bash
PYTHONPATH=search:. python3 -m unittest discover -s tests
bash scripts/build_foundation.sh
PYTHONPATH=search:. AE_WORD_E2E=1 python3 -m unittest discover -s tests -p test_word_end_to_end.py
PYTHONPATH=search:. AE_BRIDGE_NAMING=1 python3 -m unittest discover -s tests -p test_word_bridge_naming.py
PYTHONPATH=search:. python3 -m unittest discover -s tests -p test_conditional_end_to_end.py
python3 tests/regression.py --full --expected all --list
python3 tests/regression.py --full --expected all --layers l2 --jobs 1 --cpus 1 --conflicts 5000000 --keep
python3 tests/regression.py --full --expected all --layers l3 --jobs 1 --cpus 1 --conflicts 5000000 --keep
```

工具链未安装导致的 skip 必须补环境后重跑；l3 默认仅 opt-in，必要新例必须设置 l3 标记。基线写入只在协调者签收测量后加 `--update-baseline`，测量阶段不覆盖历史证据。

## 11. 验收闸门

| 闸门 | 可验证通过判据 | 证据 / 失败处理 |
| --- | --- | --- |
| G0 事实与兼容快照 | 固定基线 SHA；legacy canonical JSON/hash、固定 fixture 的搜索结构与全部 Lean 文本字节对比无差异 | 保存 golden/hash；若路径影响文本，用相同逻辑路径重放，不能删除语义行后比较 |
| G1 参考数学 | 第 10 节小宽度矩阵无差异；−1×−1 的宽结果第 na+nb 位正确；C-only signed、高位符号扩展正确 | 独立 oracle 报告；故障注入确实被捕获 |
| G2 signed MAC 证书 | simple/radix2/4/8 宽 MAC，mixed/swap、signed C 与回绕例 LRAT+独立 Lean audit；顶层声明为原 spec 模结果 | manifest/audit index/axioms/type；无 sorryAx，公理仅允许的 propext/Classical.choice/Quot.sound |
| G3 M2 清偿 | fixed/sparse×各模型×MAC 的代表例审计；keep/compact、符号常量 0/1、C 固定位通过；原守卫删除有完整覆盖 | 逐分支审计表；未通过则保持该守卫，M4 不签收 |
| G4 条件组合 | signed mult/macAssuming 引用原 A/B/C；good 可满足；无 good 有反例；prefix/resume 负例拒绝 | transfer LRAT + 条件顶层 audit；禁止 guard 透传 |
| G5 整字/acc | signed/fixed word 与 wordMac 独立 audit；全 W 位含最高进位；partial 仅 conjunction；错误映射不能出聚合证书 | 逐位+聚合证据；拒绝缺失/被替换的 per-bit identity |
| G6 集成回归 | 旧 unsigned l1/l2/l3 在相同预算保持原结果；旧 Lean 字节不变；M3 E 高位代表（16-bit PO31、32-bit PO63）及增强项负例通过 | 对照报告；PO30 单独分类，不套用 PO31 根因；预期翻转附证据 |
| G7 F2 | 第 8 节结构/语义/golden 全绿；历史 profile 可读，新未知版本拒绝；全套文件/版本/hash 冻结 | F2 索引、validator 测试、干净目录重放；缺 schema 不准交接 M5 |
| G8 基线 | 冻结语料分母全部运行或明确标注排除，预算/环境可复现，search 与 audited 分开，M4 必要证书无 skip | summary/report/artifact 索引；工具错误先修再测，不写成算法不闭合 |

“搜索困难”允许在大语料基线作为 budget/search/terminal 记录，但不能替代必要小证书集的 G2–G5。可选语料预算内未闭合不阻塞 F2；核心语义或审计缺口必须阻塞。

## 12. 风险与缓解

| 风险 | 缓解与停止条件 |
| --- | --- |
| 交叉项重复/遗漏，Booth 与 simple 路线混淆 | 固定第 4 节恒等式；宽位反例；rowProduct 与规范 productS 分离；不通过语义桥不开放 CLI |
| fixed/sparse 分支有隐蔽 offset/PI 假设 | 枚举 `.bits[0].index`、`na+nb`、`pi i`、padded 长度用途；首位常量与全常量必须审计 |
| C-only signed 被 unsigned 分派遗漏 | 统一 any-operands signed 判定，先保护后支持；测试 A/B unsigned+C=−1 |
| 负项模化与 frontier replay 不一致 | 共享 C 项构造，Lean canonicalModuloSound 重算；不把加权前沿整体改 Int |
| 新交叉增强信号使高位拟合变难 | 保留 E 的 frontier 白名单与代价；正确性/预算分开；禁止用采样准确替代认证，禁止无依据扩大窗口 |
| 聚合不同模型定义不相等 | 用原 spec 语义桥跨位运输，避免依赖偶然相同 aInput/row 名字 |
| 条件 RHS 意外仍是 cofactor 或 unsigned | 原 A/B/C signed 字桥接 + good 外反例；完整定理类型审阅 |
| schema 冻结破坏 legacy 字节 | 外部 profile 版本化；旧 payload 不加字段；结构与语义 validator 分层 |
| 共享模块冲突/预算污染 | 单文件所有权、串行 rebase、集成重放；独立 CPU 与产物目录；baseline 单写者 |
| 规格 hash 不变但算法实现更新后的旧证据混用 | spec identity 管逻辑，契约/producer SHA 管格式和实现；resume 重新检查真实证据与当前 proof builder，不凭哈希相同跳过审计 |

## 13. 交付清单与阶段 5 入口

后续实施最终交付：各 PR 代码与测试、M4 必要组合证书索引、旧 unsigned 对照、signed 高位保护回归、F2 schemas/validator/golden/冻结记录、固定预算 Python baseline 和 M4 结果文档。所有“支持/未支持/预算未闭合”分开列出，尤其条件整字若推迟须有入口拒绝与下一阶段前置说明。

M5 只能在 G0–G8 签收后开始按冻结协议移植；Python 作为行为 oracle，独立 Lean 审计继续是最终可信结论来源。此次规划的实际交付仅为 `docs/M4-plan.md`。
