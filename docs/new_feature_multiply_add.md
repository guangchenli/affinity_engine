# 组合乘加（Multiply-Add）支持评估

## 结论

本文主要评估纯组合、独立加数输入的：

\[
R=A\times B+C.
\]

当前框架不支持第三操作数 C，但其**加权前沿、模归一化、进位搜索、SAT/LRAT 和终端证明都非常适合扩展**。不需要新造一套 MAC 证明框架。

以当前“一次证明一个保留输出位、生成完整 LRAT 和 Lean 审计”的能力为基准，组合无符号 MAC 评估为 **中等难度，3/5，约 4–8 人日**。若只做 `--no-cert` 原型，粗略可缩短到 1–2 人日，但不构成证明支持。

| 目标 | 难度 | 粗略工作量 |
| --- | ---: | ---: |
| 无符号组合 `A*B+C`，单输出位，无证书原型 | 2–2.5/5 | 1–2 人日 |
| 同上，完整 LRAT + Lean 端到端审计 | 3/5 | 4–8 人日 |
| 多个 PO 分别独立运行 | 2/5 | 包装层约 0.5–1 人日，搜索成本近似按位数增长 |
| 单次运行共享前沿并生成完整多输出定理 | 3–4/5 | 额外约 4–9 人日 |
| signed、常数位和 MAC 全组合 | 4/5 | 依赖共享规格层和其他 feature 范围 |

工作量不包含困难 MAC 网表上的搜索调参。

## 当前限制

### 规格只接受两个输入和一个结果位

当前入口强制：

- PI 数量等于 `na+nb`；
- 目标位小于 `na+nb`；
- 最终定理只比较一个 PO 和一个 `InputSpec.product` 位。

见：

- `../search/run_with_lean.py:57-69`
- `../search/run_with_lean.py:94-110`
- `../search/prepare_lean.py:97-119`
- `../search/emit_math_join.py:66-70`

因此真实 C 输入会直接被输入数检查拒绝，MAC 新增的最高进位位也可能被目标位范围检查拒绝。

### 当前没有现成 MAC 模块，但有可复用加法设施

已有：

- full-adder 和 ripple builder：`../search/aigio.py:28-39`
- 通用列压缩打包：`../search/certify_sparse_carry.py:8-30`
- C++ 局部压缩器识别：`../cpp/affine.cpp:93-187`
- 前缀进位组恢复：`../search/carry_edges.py:89-158`
- 全加器 Lean 语义：`../lean-foundation/FreeCutTruth.lean:63-151`

这些足以支撑 MAC 扩展，但当前没有 `A*B+C` 的输入规格、采样、算术拼接或回归测试。

## 为什么加权前沿适合直接加入 C

当前通用加权项是：

```text
Term = (column, AIG literal)
total = Σ 2^column * bit(literal)
```

见：

- `../lean-foundation/WeightedTraceGeneric.lean:8-15`
- `../lean-foundation/LinearTrace.lean:124-163`

独立无符号 C 的第 k 位可以直接作为一项加入：

```text
(column = k, literal = C[k])
```

若输入布局规定为连续的 `A | B | C`，且均为 LSB-first，则：

```text
c_lit = 2 * (na + nb + k + 1)
```

C 不需要 Booth 别名发现，也不需要新的部分积模型。后续进位状态只消费列项，不关心这些项来自乘法还是加法：

- `../search/carry_edges.py:34-70`

## 推荐最小实现路径

### 1. 规格层：直接采用统一显式位布局（2026-12 确认）

signed、常数位、MAC、组合累加已确认都会落地，因此跳过"保留 `input_widths=[na,nb]`、另加 `c_width`、内部暂留 `product_bit`"的过渡方案，直接实现 [常数输入位评估](new_feature_constant_input_bits.md) 中的统一显式位布局（M0），避免第二次输入层迁移：

- A、B、可选 C 均为 LSB-first 显式位来源列表，每项为 `PI(index)`、常量 0 或常量 1；
- 每个操作数独立记录 signedness；
- 明确 `result_width`、无溢出或模 `2^W` 回绕语义、`result_bit` 和 PO 到位号映射；旧字段名 `product_bit` 只在 CLI 适配层保留；
- 旧两输入 unsigned CLI 通过适配器归一化为连续 PI 的规范规格，保持旧行为兼容；
- 证明身份由 `raw_sha256 + spec_sha256 + spec_version` 共同决定，贯穿 frontier summary、status、candidate roster、edge index、terminal receipt、build manifest 和 resume 核对。

M0 还需把采样字构造、操作数解释和 Lean 输入字生成集中到共享规格模块，使后续 signed、常数位、多输出各线可以并行改动互不相交的模块。M0 不做表达式 IR、guard/cofactor transfer、latch/trace 或共享多终端搜索。

### 2. 在压缩后、模归一化前附加 C

当前前沿流程见 `../search/run_raw_frontier.py:61-103`。

最小、低风险的接法是：

1. 保留现有部分积压缩轨迹；
2. 在压缩完成后、模归一化前加入 C 的各位；
3. Lean 的压缩后前沿和模归一化输入同时附带同一组 C 项。

这样不需要修改 `compressors.json`，也不会触发“压缩步骤消费不存在 token”的检查。

代价是 C 不参与早期结构压缩，可能使后续前沿更大。若后续希望已有压缩器同时吸收 C，则必须同步修改：

- 实际前沿：`../search/run_raw_frontier.py:61-97`
- 压缩器候选 token：`../search/column_peel.py:31-65`

两处对可消费 token 的理解必须一致。

### 3. 扩展所有采样

当前部分积采样只生成 A/B：

- `../search/booth_candidates.py:28-30`
- `../search/booth_candidates.py:134-141`

加入真实 C PI 后，原始 AIG 求值必须附加 C 的位签名，否则可能越界或遗漏 C 对原始电路的影响。

需要同步检查：

- `../search/booth_candidates.py`
- `../search/booth_splice.py:162-178`
- `../search/run_raw_frontier.py:104-124`
- `../search/row_pairs.py:23-35`
- `../search/peel_miter.py:81-87`

参考部分积签名仍可只由 A/B 生成；SAT 别名查询会对包括 C 在内的所有自由输入全称量化。若开放 `booth_splice` 的顶层诊断求解，其期望值也必须从 `A*B` 改为 `A*B+C`。

### 4. 修改 Lean 算术拼接

当前算术链为：

```text
原始部分积 start
  → 压缩/归一化 frontier
  → grouped Booth rows
  → unsigned product mod 2^(target+1)
```

最小 MAC 改法：

1. 在 `FreshRawInput.start` 和压缩后项中同步加入 C：
   `../search/emit_frontier_bound.py:24-70`
2. 复用现有 `inputNat/pi/valTotal` 模式增加 C 的输入字定理：
   `../search/emit_booth_math.py:81-110`
3. 保留 `product=A*B`，新增 `result=product+C`：
   `../search/emit_math_join.py:66-113`
4. 将 `spliceMod` 的比较目标改为 grouped product terms 加 C terms。
5. 最终定理由 `End2End.mult` 改用 `InputSpec.result`（带加数时即 `End2End.mac`）：
   `../search/prepare_lean.py:107-115`

进位链和终端定理不需要理解 MAC：

- `../search/emit_weighted_chain.py:90-108`
- `../search/emit_terminal_bound.py:65-105`

## 结果宽度必须先定义清楚

若无符号 A、B、C 的宽度分别为 `na、nb、nc`，并且“完整结果”表示不溢出的数学整数，安全结果宽度为：

\[
W=\max(n_a+n_b,n_c)+1 \qquad (n_c>0).
\]

没有 C 时可保留原来的 `na+nb` 位行为。

如果硬件定义为 W 位回绕，则可以选择明确的 W，但最终规格必须写成模 `2^W` 的结果，不能声称完整自然数相等。

这一点尤其重要，因为当前参考构造只保留目标窗口，ripple builder 也不返回最终 carry：

- `../search/aigio.py:28-39`
- `../search/booth_splice.py:36-55`

宽度选错可能出现“证明成功，但证明的是错误规格”。

## 多输出和完整结果

AIG reader 本身能读取多个 PO，现有语料也支持乱序、缺位的 PO 映射；但一次运行只有一个终端和一条单 bit 定理：

- `../search/check_terminal.py:18-23`
- `../search/receipt_route.py:26-53`
- `../search/prepare_lean.py:97-123`

有两个实现层级：

### 每个 PO 独立运行

包装器逐个 `(output_index,result_bit)` 调用现有入口即可。优点是改动小、每位独立审计；缺点是部分积、前沿和进位搜索重复，总成本近似随 PO 数线性增长。聚合 theorem 时还要处理各次运行相同 Lean theorem 名称的问题。

### 共享前沿的多终端证明

以最大目标位建立一次前沿，共享候选和已证明进位边，对每个 PO 分别生成终端证明，最后生成聚合理定理。这需要把当前单点终端、receipt route、Lean emitter 和独立审计改成多实例结构。

裁剪结果只能声明列出的 PO 位正确，缺失位不能当成 0。若最终要声明完整 `outputWord=A*B+C`，还需要输出字到位号的映射和位向量到 Nat/Int 的拼接引理，不能只把多份单 bit 证明放在同一目录。

## signed 和常数位的耦合

- signed C 需要独立 signedness，不能默认跟随 A/B。
- signed C 可以在 W 位窗口中通过重复符号位形成扩展项，但最终规格仍需明确 `Int` 或补码 `BitVec` 语义。
- signed 完整 MAC 的结果宽度需要考虑符号扩展，不能直接套用 unsigned 宽度公式。
- C 可以是常量或包含常量位；这与 [常数输入位评估](new_feature_constant_input_bits.md) 中的显式位布局自然兼容。
- signed A/B 仍需先完成 [signed multiplier 评估](new_feature_signed_multiplier.md) 中的参考算术和 Booth 顶行改造。

PacSat 虽有 signed 定理，但其布局和证书流程不能直接满足当前矩形输入、第三加数和裁剪 PO 规格。

## 搜索与性能风险

SAT/LRAT 本身基本不需要语义修改，但搜索闭合并不能保证：

- C 增加列项和逻辑锥；
- 融合优化可能减少可匹配的 Booth 行别名；
- 最终加法器可能不再是容易识别的“两行加数+进位”形式；
- 新增最高进位位可能比原乘积最高位更难找到邻近精确切点。

普通边和终端窗口仍受现有列宽与求解预算限制。因此必须把“代码支持 MAC”和“具体优化 MAC 网表能在预算内闭合”分开验收。

## 测试要求

至少增加：

1. 小规模穷举 `2×3 + 4位C`，覆盖 simple/radix4/radix8 和 swapped；
2. C 比乘积窄、等宽、更宽；
3. 覆盖 `A*B+C` 的最高溢出位；
4. 全输出与乱序、缺位裁剪 PO；
5. `C=0` 保持旧样例兼容；
6. 错误 C 或错误输出映射必须产生反例；
7. 至少一个小 MAC 完成真正的 LRAT + Lean 独立审计；
8. signed/常数阶段加入 `0、1、-1、最小负数、最大正数、MSB 硬连线 0/1`；
9. 完整字定理需要额外验证无溢出或明确模回绕规格。

## 最终判断

组合 MAC 是当前框架最自然的算术扩展之一。主要工作在输入布局/采样、C 列项、结果宽度以及 Lean 规格拼接，不需要重写 AIG、C++ 压缩器、通用进位算法或 LRAT。

全局排期（2026-12 确认）：M0 统一规格层与本 feature 一起交付；先完成**无符号、单输出位、完整证书**的闭环（M1），并在同一里程碑以 `acc_current=C` 交付组合 next-state 累加样例；随后常数位场景 A 先于 signed（改动更局部，可低成本验证规格层）；多输出/整字聚合线在 M1 后与 signed 线并行；signed×常数×MAC 组合回归集中在集成闸门完成，不做 big-bang 联调。原生时序累加当前不需要，见 [累加器评估](new_feature_accumulation.md)。
