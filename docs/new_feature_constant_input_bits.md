# 部分输入位固定为常数 0/1 的支持评估

## 结论

当前底层已经能处理 AIG literal 0/1、仿射常数项和常量参考信号，但**不能表达“某个逻辑操作数位固定为 0/1”的完整规格**。必须区分以下两种语义：

1. **常量已经在电路语义中生效**：电路经过 tie-off/cofactor，对任意剩余自由 PI 都实现固定后的乘积。目标是生成无条件定理。
2. **PI 仍是自由变量，只是外部环境假设它固定**：等式只在该假设下成立。最终定理必须保留条件。

两者难度差异很大。

| 场景 | 难度 | 粗略工作量 |
| --- | ---: | ---: |
| AIG 内部已有 literal 0/1，乘法规格不变 | 1/5 | 底层大体已有，主要缺专项回归 |
| 操作数位已 tie-off，需要固定感知的无条件乘法定理 | 3/5 | 约 4–7 人日 |
| 外部假设某些 PI 固定，需要条件端到端定理 | 4/5 | 在上一项基础上再增加约 4–8 人日 |
| 固定位与 signed/Booth/MAC 同时支持 | 4/5 | 取决于共享规格层和其他 feature 的完成程度 |

工作量按完整 LRAT 和 Lean 审计估算，不包含困难网表上的搜索调参。

## 当前已有能力

### AIG 和参考构造支持常量

`Builder` 已化简常见常量情况：

- `0 ∧ y = 0`
- `1 ∧ y = y`
- `x ∧ x = x`
- `x ∧ ¬x = 0`

见 `../search/aigio.py:9-20`。读取器也接受常量 fanin 和常量输出：

- `../search/aigio.py:54-79`

Lean 语义明确处理常量 0/1：

- `../toolchain/PacSat/Aig.lean:61-88`

C++ 仿射提取支持常量项：

- `../cpp/affine.cpp:14-22`
- `../cpp/affine.cpp:50-77`

参考前沿会省略 literal 0、保留 literal 1：

- `../search/booth_splice.py:36-47`

因此常量本身不要求重写压缩、进位或 SAT/LRAT 核心。

### 但没有通用读取后常量传播 pass

各阶段通常直接把原始 gates 装入 `Builder`，只简化新构造的门：

- `../search/run_raw_frontier.py:39-45`
- `../search/booth_splice.py:101-107`

`encode_live` 只做活门收集和重编号，不是逻辑常量传播：

- `../search/aigio.py:81-93`

所以“图中存在逻辑上恒定的门”和“操作数位已明确变成 literal 0/1”不是一回事。

## 当前主要缺口

### 操作数布局只能是连续 PI

当前入口要求：

- PI 总数严格等于 `a_width+b_width`；
- A 占前 `a_width` 个 PI；
- B 紧随其后；
- 每个操作数内部 LSB-first。

见：

- `../search/run_with_lean.py:94-102`
- `../search/run_raw_frontier.py:142-148`

参考构造直接从连续 PI 取位：

- `../search/booth_candidates.py:10`
- `../search/booth_candidates.py:52-60`
- `../search/booth_splice.py:10-21`

因此目前无法表达：

```text
A = [PI0, 0, PI2, 1]
B = [1, PI5, PI6, 0]
```

普通 binary AIGER 也没有“常量 primary input”这一输入类别；常量只有 literal 0/1。若外部模块的 tie-off 信息已经丢失，无法从 PI 编号本身恢复。

### 多套采样器都需要理解固定位

主要采样位置包括：

- 部分积发现：`../search/booth_candidates.py:28-30`
- 参考乘法交叉检查：`../search/booth_splice.py:163-167`
- 原始前沿独立检查：`../search/run_raw_frontier.py:117-123`
- 进位候选：`../search/carry_samples.py:7-17`
- 精确和区间进位拟合：`../search/fit_sparse_carry_ranked.py:16-23`、`../search/find_bracket.py:22-34`

若只修改最终规格而不同步采样，模型排名、别名覆盖率和进位拟合都会受到影响。若属于外部输入约束，SAT 正确性也不能只靠采样约束保证。

### SAT 加常量容易，证明绑定不容易

DIMACS 编码已经能表示常量：

- `../search/certify_sparse_carry.py:63-72`
- `../search/booth_candidates.py:116-123`

但当前 Lean 只接受常量、门定义和 root unit 所形成的特定 CNF 结构：

- `../lean-foundation/TseitinLast.lean:8-23`
- `../lean-foundation/Tseitin.lean:92-116`

不能只在 Python 中追加 `PI=value` unit clause，就假设 Lean 会自动得到正确的条件定理。

## 推荐规格设计

建立统一、版本化的操作数位布局，每一位可以是 PI、常量 0 或常量 1。2026-12 确认：该布局作为 M0 阻塞里程碑先行实现，signed、MAC、组合累加共用，旧 CLI 通过适配器归一化；M0 同时集中采样字构造、操作数解释和 Lean 输入字生成，作为后续各 feature 线并行的接口前提。例如：

```json
{
  "spec_version": 1,
  "a_width": 4,
  "b_width": 3,
  "signed_a": false,
  "signed_b": false,
  "fixed": [
    {"operand": "a", "bit": 0, "value": 0},
    {"operand": "b", "bit": 2, "value": 1}
  ],
  "output_index": 0,
  "product_bit": 4
}
```

长期更适合直接规范化为 `a_lits/b_lits` 或等价的位来源列表，使常数位、非连续 PI 和第三加数 C 共用一种布局。

集中提供三类公共逻辑：

1. **参考位来源**：操作数位返回 PI literal、0 或 1；
2. **采样字构造**：所有随机样本满足同一固定位规格；
3. **规范化规格哈希**：把固定位、signedness、宽度和输出映射一起纳入 `spec_sha256`。

不能通过随机采样签名猜测输入是否恒定；采样恒定不是证明。

## 场景 A：常量已在电路语义中生效

目标是证明，对所有剩余自由输入：

\[
C_{fixed}(i)=bit_k(A_{fixed}(i)\times B_{fixed}(i)).
\]

推荐步骤：

1. 参考部分积通过统一 `operand_literal` 读取固定位；
2. 所有采样和独立乘积自检使用同一固定后的字值；
3. SAT/CNF/LRAT 保持无条件；
4. Lean 的输入字和乘积 RHS 使用相同常量布局；
5. 最终 `End2End.mult`（带加数时为 `End2End.mac`）仍是无条件定理。

如果 alias 或 terminal 只有加入固定输入假设后才 UNSAT，则说明原始 AIG 并没有无条件实现固定后的函数，不能按本场景出具无条件定理。

对于简单的固定高位 0，也可以通过外围 cofactor、缩宽和 PI 重映射构造等价的窄乘法输入，但这只是特定预处理，不等同于框架支持任意固定位。

## 场景 B：PI 仅在外部假设下固定

目标应是：

\[
good(i)\rightarrow C(i)=bit_k(A(i)\times B(i)),
\]

其中 `good` 是所有固定输入约束的合取。

推荐使用 **cofactor 前端 + 一次条件 transfer**：

1. 保留 PI 数量和顺序，将固定 PI 的 fanin 使用替换为 0/1；
2. 用现有 `Builder` 化简，得到 cofactor 图；
3. 在 cofactor 图上复用场景 A 的完整无条件搜索和证明；
4. 单独证明原始图在 `good` 下与 cofactor 图等价；
5. 最终组合成带 `good` 假设的定理。

不建议让所有 row alias、carry edge、endpoint refinement 和 terminal 分别携带 guard。虽然已有单 guard 模式可借鉴，但当前接口大多是无条件的，漏传任何一层都会把条件证据误当无条件证据。

cofactor 会改变门结构，因此不能直接套用当前要求相同原始门前缀的 `prefixCheck`：

- `../lean-foundation/OriginalAIG.lean:6-13`

原始图到 cofactor 图的 transfer 需要新增证明层，或构造保留原始前缀的组合图。

## 与 signed 和输出裁剪的关系

- 无符号低位、高位或 MSB 固定可以共用同一实现。
- 固定低位 0 可以在未来优化为移位，但第一版没有必要引入该特判。
- 固定低位 1 会引入常数项，不能简单删除或缩宽。
- 无符号 MSB 固定不等于 signed 支持。
- 两个 signed 操作数的符号位都固定为 0 时，可以退化为 unsigned 数值语义。
- 任一 signed 符号位固定为 1，仍需要 signed 参考算术、符号扩展和最终 `Int`/`BitVec` 规格，见 [signed multiplier 评估](new_feature_signed_multiplier.md)。

第一版应保留原始 `a_width/b_width/product_bit` 编号，即使固定位使有效操作数变窄。过早缩宽会同时改变 Booth 几何、模窗口、PO 映射和 resume 兼容性。未保留 PO 也不能解释为常量 0。

## resume 和 manifest 风险

当前 hash 主要绑定 AIG，resume 核对宽度、模型和输出选择：

- `../search/run_with_lean.py:83-118`
- `../search/prepare_lean.py:26-40`

同一 raw AIG 配两组不同固定位时，现有元数据无法区分。新增字段至少要进入：

- `frontier/summary.json`
- `search/status.json`
- `proof-source/build-manifest.json`
- candidate roster、edge index 和 terminal receipt
- resume 参数一致性检查

否则可能把同一 AIG 的旧证明错误恢复到另一组常量约束上。

## 测试要求

至少增加：

1. Builder 对 0/1、反相边和常量输出的 roundtrip；
2. 每个模型、每种 swap/math-sign 下固定 LSB、MSB、中间位的小宽度穷举；
3. 所有随机采样器满足固定位；
4. 无约束时存在反例、约束下证明通过的条件定理测试；
5. 常量 PO=0/1 的 SAT/LRAT/Lean 端到端测试；
6. 整个操作数固定、两个操作数都固定；
7. 同一 raw AIG 使用两组固定规格时规格哈希不同且 resume 拒绝混用；
8. signed 符号位固定 0/1、混合固定位和裁剪输出；
9. 矛盾约束必须在解析阶段拒绝，避免 `good=false` 造成 vacuous proof；
10. 故意错误的固定规格不能被证成。

## 最终判断

**常量 literal 不是主要障碍，规格语义和证明边界才是。** 对已经硬连线的常量，这是中等改造；对自由 PI 的外部约束，则必须引入条件证明或 cofactor transfer。

全局排期（2026-12 确认）：统一显式位布局已定为 M0 阻塞里程碑，由本 feature 与 MAC 共同验收。两个场景拆开排期：**场景 A 先于 signed**（改动局部、无符号扩展风险，可低成本验证 M0 的位来源、全部采样器和规格哈希）；**场景 B 后移**到 signed simple 稳定之后，可与 signed Booth 扩展并行，避免条件 transfer 与 signed 顶行同时修改证明边界。
