# New Feature 实施路线图

本文汇总 2026-12 三方评审（协调者 + kimi-k3.1-pro + gpt-6.2-sol 两个独立 worker）后确认的全局实施顺序与 C++ 移植路线。各 feature 的难度、工作量和技术细节见对应评估文档，本文只负责排期、依赖、并行划分和验收闸门。

- [组合乘加](new_feature_multiply_add.md)
- [Signed 乘法器](new_feature_signed_multiplier.md)
- [常数输入位](new_feature_constant_input_bits.md)
- [累加器](new_feature_accumulation.md)
- [C++ 静态库移植](new_feature_cpp_port.md)

评估文档中的代码引用以 main 分支命名为准；部分分支已将 `booth_candidates.py`、`prepare_lean.py` 等改名为 `cold_*`，结构一致。

## 已确认的约束与决定

1. **团队形态**：用户 + 多个 agent worker。并行度不受人力限制，只受**共享文件冲突面**限制。
2. **原生时序累加（多周期）当前不需要**：固定 N 展开和 latch/trace/归纳全部暂缓；组合 next-state 累加作为 MAC 用例交付。
3. **统一规格层直接做**：跳过 MAC 文档原"`c_width` 过渡方案"，避免第二次输入层迁移。
4. **常数位场景 A 先于 signed**：改动局部、无符号扩展风险，低成本验证规格层；场景 B 后移。
5. **C++ 完整移植最后**：Python 侧目标 feature 落地并冻结 schema 后启动；契约准备从 M0 提前并行。

## 全局里程碑

```text
阶段 0  M0 统一规格层（串行阻塞门）
        ├─ 并行：C++ 契约准备（schema/golden/公理白名单/基线）
阶段 1  M1 unsigned MAC 单 bit 完整证书 + acc=C 组合累加样例
阶段 2  M2 常数位场景 A（硬连线/tie-off，无条件定理）
阶段 3  并行 fan-out（每线独立 worktree）
        ├─ 线 A：signed simple → Booth2/4/8 → mixed（内部串行）
        ├─ 线 B：常数位场景 B（signed simple 稳定后启动，与 signed Booth 并行）
        ├─ 线 C：多输出/整字聚合
        └─ 线 D：回归语料 + 差分/故障注入测试基建
阶段 4  集成闸门：跨 feature 组合回归 + 合并 + schema 冻结
阶段 5  C++ 完整移植（内部四阶段，见下）
暂缓    固定 N 展开、原生时序、reset/enable/valid 协议
        整字共享前沿多终端证明与证明编译耗时优化（性能优化，见文末「未来优化」O1/O2）
```

### 阶段 0：M0 统一规格层

唯一值得多花时间的串行门。内容：

- A、B、可选 C 均为 LSB-first 显式位来源列表：`PI(index) | Const(0) | Const(1)`；每操作数独立 signedness。
- 明确 `result_width`、无溢出或模 `2^W` 回绕语义、`result_bit`、PO 到位号映射；旧 `product_bit` 只在 CLI 适配层保留。
- 证明身份 = `raw_sha256 + spec_sha256 + spec_version`，贯穿 frontier summary、status、candidate roster、edge index、terminal receipt、build manifest 和 resume 核对；逻辑规格哈希与 model/搜索预算等运行配置分开持久化。
- 旧两输入 unsigned CLI 经适配器归一化，旧行为不变。
- **把采样字构造、操作数解释、Lean 输入字生成集中到共享规格模块**——这是阶段 3 各线互不相交的前提。

明确不做：表达式 IR、guard/cofactor transfer、latch/trace、共享多终端搜索、加权前沿整体改 `Int`、C++ ABI 设计。

验收：旧 unsigned 规格保持原行为；同一 raw AIG 配不同 signedness/固定位/C/输出映射得到不同证明身份；resume 对规格不一致明确拒绝。

### 阶段 1：M1 unsigned MAC 单 bit 完整证书

约 4–8 人日（不含困难网表调参）。C 在压缩后、模归一化前加入；第一版不让 C 参与早期 compressor。所有原始 AIG 求值和独立自检加入 C，参考 Booth 行仍只由 A/B 构造。Lean 侧 `result = product + C`，最终定理改用 `InputSpec.result`。

同一里程碑交付 `acc_current=C` 的组合 next-state 样例，theorem 名称明确是一步组合关系。

验收：`C=0` 旧样例兼容；窄/等宽/宽 C；最高进位位；错误 C 或错误输出映射产生反例；至少一个小 MAC 真正通过 LRAT + 独立 Lean 审计。

**M1 闭合后才放量并行**：它验证 M0 接口正确，避免各线在错误的规格层上返工。

### 阶段 2：M2 常数位场景 A

约 4–7 人日。保留原始逻辑位宽和位号，不提前缩宽；SAT/CNF/LRAT 保持无条件。只有原始 AIG 本身实现固定后函数时才出具无条件定理。

验收：每模型/每 swap 下固定 LSB/MSB/中间位的小宽度穷举；所有采样器满足固定位；常量 PO 端到端；同图两组固定规格哈希不同且 resume 拒绝混用。

### 阶段 3：并行 fan-out

| 线 | 内容 | 内部顺序 | 启动条件 |
| --- | --- | --- | --- |
| A | signed：both-signed simple 全证书 → signed Booth4/8 顶行/符号扩展 → mixed-signed + swap | 严格串行 | M2 完成 |
| B | 常数场景 B：cofactor 前端 + 一次条件 transfer，`good(i) →` 条件定理 | 单线 | signed simple 稳定 |
| C | 多输出/整字：逐 PO 独立证明 + 命名隔离 + 可独立审计的聚合字定理 | 先正确性后优化 | M1 完成 |
| D | 回归语料扩充、Python/C++ 差分基建、故障注入、基线闭合率记录 | 持续 | M0 起 |

冲突管理：

- 每线独立 worktree/分支，只改本线模块；共享规格模块接口在 M0 冻结，改动必须经协调者。
- 线 A 与线 C 改动面不重叠（参考模型/Booth 算术 vs output mapping/receipt route/聚合）。
- 线 B 不让 row alias/carry edge/terminal 各自携带 guard；条件只在 cofactor transfer 边界处理一次。
- 线 C 缺位 PO 不能解释为 0；共享前沿多终端（额外 4–9 人日）仅在逐位重复搜索成本实测成为瓶颈后投入。
- signed MAC、signed×常数等交叉组合**不在本阶段联调**，留到集成闸门。

### 阶段 4：集成闸门

- signed×常数×MAC 必要组合回归：符号位固定 0/1、常量 acc 位、signed 回绕、错误映射反例、极值（0、1、-1、最小负数、最大正数）。
- signed MAC、整字 MAC/累加字定理。
- 合并各线，解决共享模块冲突；现有 unsigned 回归保持原结果。
- **冻结 schema**：receipt/spec 版本化定稿，作为 C++ 移植的行为契约。
- 记录 Python 基线：examples 语料在固定预算下的闭合率分类，供移植差分对比。

## 阶段 5：C++ 移植路线

前提：阶段 4 完成，Python 侧有已审计的输入到定理样例和冻结 schema。估算 8–12 人月（熟悉项目）/ 12–18 人月（需重新理解证明体系），其中 30%–40% 留给差分、审计、消费者和性能测试。

### 5.1 行为契约（已从 M0 提前并行）

- 版本化 JSON/receipt schema；golden cases 覆盖 AIG、CNF、RUP、仿射重写、模块命名。
- 最终定理类型、源 AIG 哈希、公理白名单显式检查。
- Python 基线闭合率与结果分类。

### 5.2 核心搜索移植（混合架构中间里程碑，约 3–5 人月）

C++ 公共库先建：AIGER + Builder、GMP 整数/有理数、动态位集（热路径不用 GMP）、JSON/SHA-256、进程/超时/文件管理、HiGHS/Eigen 数值层。

C++ 搜索结果经现有 JSON/JSONL 和 CLI 边界交给 Python `prepare_lean.py`，尽早获得真实 Lean 审计反馈。此阶段保留 Python 证明生成器，不是最终形态。

注意 Python/C++ 语义差异：`//` 向下取整 vs 向零截断、负数取模、`1 << width` 溢出、有符号溢出 UB。这类错误表现为"偶尔搜索不到证明"，差分测试必须覆盖。

### 5.3 证明生成器逐个移植

顺序固定，每移植一个分支立即执行 Lean 编译 + 独立公理审计，不等全部完成后统一排错：

1. RUP/LRAT artifact；
2. frontier、terminal；
3. direct edge；
4. guard/endpoint；
5. Booth 和 math join；
6. proof bundle manifest、恢复与静态库顶层入口。

`emit_*.py` 按"证明编译器迁移"估算，不按文本模板翻译估算。

### 5.4 独立静态库

- 公共 API：少量值类型 + opaque session/engine + 回调；pImpl 隐藏 GMP/HiGHS/Eigen/CaDiCaL；`-fPIC`；第一版不依赖 LTO。
- 库内三层操作：`search`、`emit_proof`、`prove_unaudited`；**库内不提供 audit 接口**，`lean_end_to_end=audited` 只能由库外独立 Lean 审计器写入。
- 进程内集成 CaDiCaL/HiGHS/zstd；不保留 helper executable 作为最终形态。
- 运行时契约：不 `exit`/`chdir`、无隐式全局配置、多实例可重入、取消贯穿数值/SAT/artifact/生成、LRAT 流式写入、输出事务化。
- 分发两组：C++ 证明生成包（`.a` + 头文件 + CMake/pkg-config 依赖描述，不含 Lean 源码）和 Lean 支撑与审计包（工具链 + foundation + 固定支撑模块 + 独立审计器）。
- 移除 Python 运行时依赖。

### 5.5 移植验收

- 同一输入生成**有效且可被库外 Lean 独立审计的等价证明**；不要求中间产物逐字节一致，不要求样本/门号/运行时间与 Python 一致。
- 相同时间预算下的闭合率回归对比 Python 基线；"代码支持 feature"与"网表在预算内闭合"分开验收。
- 干净目录最小消费者链接测试；多实例/多线程宿主/取消/超时/重复调用；证书与 `--no-cert` 双路径回归；ASan/UBSan + LibFuzzer 覆盖不受信任输入边界。

## 未来优化（性能，非里程碑）

以下优化**不在任何里程碑的必做范围**，只有在实测确认瓶颈后才立项，且不得改变现有对外语义。

### O1 整字 / 多终端的共享前沿证明

- **现状**：整字（`AffinityEngine.Word.End2End.word/wordMac/conjunction`）逐位独立运行 `run_with_lean.py`（`--module-prefix Bit{k}`），**每位对同一 AIG 重新搜索一次**；聚合层（`emit_word_aggregate.py`）已复用逐位 olean、并用外延 `aInput` 等式与 `resultNat` 顶层简化聚合证明，但**搜索层是 N× 冗余**（`run_word.py`）。
- **内容**：以最大目标位建立**一次前沿**，共享候选与已证明进位边，为每个 PO 分别生成终端证明，最后生成聚合字定理。需把当前单点 terminal / `receipt_route` / Lean emitter / 独立审计改成**多实例结构**（见 [组合乘加](new_feature_multiply_add.md) 的「共享前沿的多终端证明」）。
- **触发条件**：整字逐位重复搜索在可接受预算内被**实测**为瓶颈（线 C 的启动条件；见本文件阶段 3 的线 C 说明）。
- **估算**：额外 4–9 人日。
- **验收**：同一整字规格，共享前沿与逐位路径产出的聚合定理**语义等价**（`outputWord = (A*B+C) mod 2^W`），且逐位独立审计仍通过；缺位不得当 0，不得重名。
- **约束**：未 profile 前不得擅自引入；不改变现有逐位路径的对外语义与证据格式。

### O2 削减证明编译的 `native_decide`、复用相同模块的编译产物

- **现状**：每位证书要编译 12+ 个生成模块（`FreshWord`/`InputSpec`/`FreshRow*`/`FreshAlias*`/`WeightedChain`/`RawTerminal`/`FreshRawInput`/…），且几乎每个模块都含 `native_decide`（本地自检如 `prefixF`、唯一性、取值检查）。`native_decide` 会调 `leanc` 把判定过程**编译成本地代码**再执行，单次几十秒。实测一个 4 输入位的整字小例：**搜索仅 ~3 s/位，而 Lean 侧 ~45–64 s/位**——瓶颈全在证明编译，不在搜索、也不在输入位数。
- **内容**：
  1. 把可 kernel 化的本地自检从 `native_decide` 换成 `decide`/`norm_num`/`simp`（**同时把 `Lean.ofReduceBool`/`trustCompiler` 从信任公理集里去掉**，缩小信任基）；
  2. 对跨位/跨 case **内容相同**的生成模块（大量 `Fresh*` 与 AIG 相关模块换 `Bit{k}` 前缀后内容一致）按**内容哈希复用 olean**，避免 N 位各编译一遍；
  3. 合并/内联过细的模块，减少编译次数。
- **触发条件**：整字/证书编译耗时成为瓶颈（当前已经是主要成本）。
- **估算**：待 profile 后评估（预期收益大于 O1，因为搜索只占 ~3 s/位）。
- **验收**：证据语义不变；审计公理集**不增大**（换掉 `native_decide` 后应更小）；逐位与聚合的独立审计仍通过；编译时间可测下降。
- **约束**：缓存必须按内容哈希，且能通过现有 resume/identity 一致性检查；未验证前不得改变证据含义。

## 顶层风险与控制点

1. **resume/manifest 规格混用（正确性风险）**：M0 一次性定义证明身份并贯穿所有 artifact；"同图不同规格必须拒绝 resume"进首个验收包。
2. **整字聚合缺位/重名/乱序**：线 C 先冻结完整有序 PO 映射，聚合定理独立审计；缺位不能当 0；共享前沿只是优化。
3. **移植闭合率回归与规格错误叠加**：移植严格置后，Python oracle + 冻结 schema + 基线分类先行；数值层允许不同搜索路径，只比较最终证据语义。
4. **范围蔓延**：原生时序、固定 N、协议性质已明确暂缓；任何一线不得顺手引入 latch/trace 或 guard 层层透传。

## 首个验收包（立即立项 M0 + M1）

- 旧 unsigned 规格行为不变；
- 一个 unsigned MAC 单 bit 完整 LRAT + 独立 Lean 审计；
- 一个 `acc_current=C` 组合 next-state 样例；
- 同一 raw AIG 不同规格 resume 拒绝测试。