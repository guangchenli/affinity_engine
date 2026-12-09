# Signed Multiplier 支持评估

## 结论

当前 AffinityEngine **不能算作支持 signed multiplier**。现有规格、参考部分积、Python 自检和最终 Lean 定理都采用 unsigned 操作数语义。代码中出现的 “signed” 主要指 Booth 负 digit、负仿射系数或补码行的内部编码，并不表示两个输入按二进制补码解释。

如果目标是达到当前 unsigned 能力的同等水平，即支持 simple/Booth4/Booth8、任意位宽、操作数交换、裁剪输出、逐位证明及 Lean 审计，评估为 **中高难度，4/5**。不需要推翻 AIG、SAT/LRAT、局部压缩器、进位搜索和终端证明架构，主要工作集中在操作数语义、参考模型、算术拼接和最终规格。

以下工作量以熟悉 Python、Lean 和当前证明架构的开发者为前提，不包含困难真实网表上的搜索调参时间。

| 目标 | 难度 | 粗略工作量 |
| --- | ---: | ---: |
| both-signed、simple、有限位宽、仅 `--no-cert` 的垂直切片 | 2.5–3/5 | 2–4 人日 |
| 上述切片增加完整 LRAT 和 Lean 审计 | 3/5 | 再增加 3–5 人日 |
| 对齐当前全部 unsigned 能力，包括三种模型和 mixed-signed | 4/5 | 总计约 10–20 人日 |

这些是静态代码评估和工程估计，不是实测工期。

## 当前事实

### 输入规格只有 unsigned 乘法

正式入口只接收两个操作数宽度、输出端口、乘积位和部分积模型，没有 signedness 参数：

- `../search/run_with_lean.py:53-69`
- `../search/run_with_lean.py:94-102`

样例入口会直接拒绝 `signed_a` 或 `signed_b` 为真的用例：

- `../run_example.py:63-73`

最终规格明确是 unsigned `A×B`，每次验证一个保留输出对应的乘积位：

- `../README.md:58-65`
- `algorithm-overview.md:7-18`

### 三种参考模型都建立在零扩展之上

当前模型为 `simple`、`radix4` 和 `radix8`，模型几何定义见：

- `../search/partial_product_model.py:3-13`

普通 AND 模型直接生成所有 `a_j ∧ b_k`：

- `../search/booth_candidates.py:52-56`
- `../search/booth_splice.py:16-18`

Booth recoder 的高位扩展补零，而不是复制符号位：

- `../search/booth_candidates.py:31-37`

数据操作数同样零扩展：

- `../search/booth_splice.py:13-21`

因此现有参考模型不能原样表达 signed recoder 或 signed multiplicand 的高位符号扩展。

### Booth 负行不等于 signed 操作数

参考行已经能表达负 Booth digit，其算术形式为：

\[
u+\sigma-2^L\sigma
\]

相关实现和证明见：

- `../search/booth_splice.py:23-34`
- `../lean-foundation/FreshBoothBase.lean:41-56`
- `../search/BoothMathSign.lean:7-23`

这些设施对 signed 支持很有价值，但当前 Booth 代数最终仍把 digit 列还原成 unsigned `word`：

- `../lean-foundation/BoothArithmetic.lean:8-17`
- `../lean-foundation/BoothArithmetic.lean:54-61`
- `../search/PartialProductModels.lean:50-92`

其中每个输入位都乘非负权重 `2^j`，MSB 没有负权重。

### 底层模算术基本可复用

加权前沿使用非负 token，而仿射系数可以是 `Int`：

- `../lean-foundation/WeightedTraceGeneric.lean:8-15`
- `../lean-foundation/LinearTrace.lean:5-25`

Python 已支持反相 literal 的常数补偿、负系数和模归一化：

- `../search/sign_tail.py:43-91`

因此没有必要为了 signed multiplier 把整套 `total : Nat` 改成 `Int`。保留非负 token，在模 `2^(k+1)` 下连接 signed 数学规格，是改动较小的路线。

## 主要阻塞点

| 层 | 当前位置 | signed 改造要求 |
| --- | --- | --- |
| 正式规格 | `../search/run_with_lean.py` | 增加并持久化 `signed_a/signed_b`，在 resume 时核对 |
| 参考部分积 | `../search/booth_candidates.py`、`../search/booth_splice.py` | 支持符号扩展、signed simple/Baugh-Wooley 和 signed Booth 顶行 |
| Python 自检 | `../search/booth_splice.py:163-167`、`../search/run_raw_frontier.py:117-123`、`../search/peel_miter.py:83-87` | 将 unsigned `a*b` 改成统一的 signed 操作数解释 |
| Booth 算术拼接 | `../search/emit_math_join.py:68-113` | 从 `Nat` 乘积扩展到 signed 乘积及修正项 |
| 输入字语义 | `../search/emit_booth_math.py:81-110` | 增加补码输入值、符号位和符号扩展定理 |
| 最终定理 | `../search/prepare_lean.py:97-119` | 使用明确的 `Int`/`BitVec` 规格或非负模剩余取位 |
| 回归语料 | `../examples/`、`../search/tests/` | 增加 signed、mixed-signed、极值和裁剪输出测试 |

直接把 signed AIG 传给当前入口，不一定在前沿阶段立即失败。找不到物理别名时，框架可以保留合成的虚拟参考位，见 `algorithm-overview.md:91-103`。更可能的表现是模型覆盖下降、虚拟项增多、进位搜索变难，最后无法闭合；即使某些低位碰巧闭合，也只是证明了 unsigned 规格，不是 signed 支持。

## 可复用的 PacSat 数学资产

随附 PacSat 已有：

- 二进制补码列表值 `bitsValS`：`../toolchain/PacSat/Spec.lean:170-193`
- signed specification polynomial：`../toolchain/PacSat/Spec.lean:195-198`
- `is_multiplier_signed`：`../toolchain/PacSat/Spec.lean:268-295`
- `BitVec.toInt` 桥接：`../toolchain/PacSat/Spec.lean:381-451`

但这些定理属于 PacSat 自己的证书流程，不是当前搜索引擎的即插即用后端。PacSat 的 `layoutOk` 要求等宽操作数、完整输出和显式输入布局：

- `../toolchain/PacSat/Aig.lean:228-243`

这与当前矩形位宽、单输出和裁剪输出流程不匹配。适合复用的是数学定义和桥接定理，而不是直接调用 `is_multiplier_signed` 完成端到端证明。

## 推荐实现路径

### 阶段 A：both-signed simple 闭环

1. 增加 `--signed-a/--signed-b`，并写入 frontier、status、build manifest 和 resume 一致性检查。
2. 集中定义 Python 操作数解释，避免各文件复制不同版本：

   \[
   S_w(x)=x-2^w x_{w-1}.
   \]

3. 先实现 signed simple/Baugh-Wooley 参考前沿，正确处理两个 MSB 的负权部分积和常数补偿。
4. 保持加权前沿、局部压缩、进位和终端证明接口不变。
5. Lean 算术侧增加 signed product，但最终位规格优先采用非负模剩余或 `BitVec`，避免直接对负 `Int` 使用含义容易混淆的截断除法。

both-signed 在完整乘积模数下可使用恒等式：

\[
A_sB_s\equiv A_uB_u-s_a2^{n_a}B_u-s_b2^{n_b}A_u
\pmod {2^{n_a+n_b}}.
\]

它可以复用现有 unsigned 乘积展开，再补两个符号修正项；但参考电路同样必须包含相应修正，不能只修改最终定理。

### 阶段 B：扩展到 signed Booth4/Booth8

需要同步修改：

- recoder 越界位按操作数 signedness 选择 0 或 MSB；
- data operand 的行宽符号扩展；
- 采样 digit、参考信号和模型排名；
- Lean 中的 `aInput`、`ySpec` 和逐行证明；
- `row_count()` 的顶行数量；
- 末端 overlap/padding 定理，不能再默认无符号高位补零后的 overlap 为零。

### 阶段 C：mixed-signed 和完整回归

signedness 必须跟随逻辑操作数，而不是跟随 Booth recoder/data 的物理角色。开启 `--swap-operands` 后尤其要检查这一点。

## 测试要求

至少增加：

- 1～5 位宽穷举，覆盖 unsigned/signed 的四种组合；
- 每个模型、每个乘积位和两种 operand swap；
- `0`、`1`、`-1`、最小负数、最大正数、最小负数自乘；
- 1×1 signed、恰好被 Booth stride 整除的位宽和顶行边界；
- signed simple、radix4、radix8 的裁剪高位 AIG；
- certificate 与 `--no-cert` 两条路径；
- signedness 的 resume 一致性检查；
- 现有 unsigned 回归保持原结果。

模型测试必须独立于搜索成功来验证参考算术，避免“搜索没闭合”掩盖模型错误。

## 风险排序

1. **搜索收敛**：signed 顶行匹配不上会增加虚拟项、SAT 查询规模和进位搜索难度。
2. **符号扩展与顶行 padding**：这些边界容易出现“采样正确但通用定理错误”。
3. **负整数的除法和取模语义**：最终规格必须使用明确的位定义。
4. **receipt 混用**：signedness 必须进入规格哈希和 resume 核对，不能把 unsigned 旧收据用于 signed 定理。
5. **误复用 PacSat 布局**：其 signed 定理的规格和当前裁剪 AIG 流程不同。

## 最终判断

底层设计对 signed 并不敌对，仿射系数、Booth 负行、模归一化、进位和终端证明大多可以复用，因此不是架构重写。但 unsigned 假设贯穿参考模型、多个独立模拟检查、Booth 代数拼接和最终定理，且目前没有 signed 回归语料。最稳妥的路线是：**先 signed simple 闭环，再扩展 signed Booth，保持模前沿和下游证明架构不变。**

全局排期（2026-12 确认）：signed 排在 unsigned MAC（M1）和常数位场景 A 之后启动，让输入层、第三加数和结果规格先稳定，避免 signed 顶行、C 列项和常量 guard 同时调试。内部顺序不变：both-signed simple → signed Booth4/8 → mixed-signed。多输出/整字聚合线可与 signed 线并行（改动面不重叠：参考模型/Booth 算术 vs output mapping/聚合）。signed MAC 与 signed×常数组合在各自稳定后的集成闸门联调。signedness 与固定位、C 一起进入 M0 统一规格哈希和 resume 核对，不能把 unsigned 旧收据用于 signed 定理。
