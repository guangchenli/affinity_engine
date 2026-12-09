# AffinityEngine 非 Lean 审计部分静态库化与 C++ 移植评估

## 1. 结论

**整体移植难度：高，约 8.5/10，但技术路线清晰、风险可控。**

最终交付目标定义为：

- 交付一个 `libaffinity_engine.a` 和对应的公共头文件。
- 项目自身除 Lean 审计外的全部运行时代码都进入静态库，包括 AIG 处理、搜索、数值拟合、SAT/LRAT/RUP、证明源码生成、receipt 路径恢复和 build manifest 生成。
- Lean 基础证明库仍是 Lean 源码或 `.olean` 依赖，不翻译成 C++。**不在 `.a` 中嵌入 `.lean`、`.olean` 或 Lean 工具链**；静态库只包含 C++ 版证明源码生成器，生成的 `.lean` 文件和证明 artifact 是运行时写入 workspace 的输出。
- 实际 Lean 编译、独立 import 和公理审计由库外的审计器执行，不属于静态库。静态库在生成完整、可审计的 proof bundle 后结束，不能把未审计结果标记为 `audited`。
- 命令行程序和样例选择器只能作为链接该库的薄客户端，不再承载算法或证明语义。
- 目标平台仍是项目当前支持的 Linux x86-64，验收目标是功能与证明语义等价，不要求中间产物逐字节一致。

建议先把“一个 `.a`”定义为：**归档项目自身的全部非审计对象代码，第三方库由最终应用通过 CMake/pkg-config 显式链接**。这不等于无需任何第三方依赖的完全自包含归档。CaDiCaL、HiGHS、GMP、zstd 等仍使用成熟实现，不自行重写求解器。

在此前提下，粗略估算如下：

| 目标 | 难度 | 工作量估算 |
| --- | --- | --- |
| 单一 `.a` 包含项目全部非审计代码，第三方依赖显式链接 | 高 | 熟悉项目的高级 C++ 开发者约 **8–12 人月** |
| 同上，但开发者需要重新理解算法和证明体系 | 很高 | **12–18 人月** |
| 只交付 `.a` 和头文件，且所有第三方依赖也合并为完全自包含归档 | 极高 | 需另行评估，不建议作为第一期目标 |
| 只移植核心搜索，保留 Python Lean 生成器 | 中高 | **3–5 人月**，仅作为中间里程碑，不是最终形态 |
| 静态库只支持 `--no-cert`，不要 LRAT/Lean 源码生成 | 中等偏高 | **4–6 人月** |
| 要求样本、候选、AIG 门号、证书和运行时间都与 Python 一致 | 极高 | 不建议作为验收目标 |

相较普通 C++ 命令行移植，静态 SDK 增加了公共 API/ABI、可重入与多实例、库内取消、第三方依赖传递、进程内求解器集成和干净环境链接验收等工作。至少应将 **30%–40%** 的工作量留给差分测试、端到端 Lean 审计、静态库消费者测试和性能修正。只跑通几个现有样例不能算完整移植。

## 2. 当前项目的实际规模

按当前运行时代码统计，不计 Lean 基础库源码、工具链和库外审计驱动：

- 约有 **5.4k 行非测试 Python**。
- 其中证明生成、RUP、恢复和 Lean 构建编排相关代码约 **2.47k 行**。
- 现有 C++ 只有约 **360 行**，主要是局部压缩器识别器：
  - `cpp/affine.cpp`
  - `search/affine_extract.cpp`
  - 两个头文件和简单文件读取。
- 通用 AIG Builder、CNF 生成、进位搜索、候选拟合、恢复流程和证明生成器仍然都在 Python 中。

因此，现有 C++ 是可复用组件，但不能认为 C++ 版已经完成了一部分主体框架。例如 `cpp/include/aiglean/aig.hpp` 中声明的一些通用接口目前没有完整实现。

代码量本身不算大，真正的问题是项目同时属于：

> 电路搜索引擎 + 数值优化程序 + 证明编译器 + Linux 作业调度器。

## 3. 模块复杂度分级

| 模块 | 难度 | 主要原因 |
| --- | --- | --- |
| AIGER I/O、Builder、部分积模型、模归一化 | 低至中 | 算法明确，主要是整数、排序和文件格式兼容 |
| Booth 候选、别名分组、frontier 重建 | 中 | 位并行模拟、SAT 调用、结构哈希和顺序依赖 |
| 数值候选拟合 | 高 | NumPy/SciPy、最小二乘、LP/MILP、稀疏矩阵和浮点容差 |
| `carry_edges.py`、`carry_refine.py`、`carry_recovery.py` | 高 | 动态稀疏状态、beam search、递归细化、并发 SAT 和多轮恢复 |
| RUP/LRAT 和证明 artifact | 中至高 | 实现规模不大，但证书边界和异常语义必须精确 |
| `emit_*.py` 与 `prepare_lean.py` | 很高 | 属于专用证明编译器，多个生成分支都必须通过 Lean 审计 |
| 顶层进程、并发、超时和恢复编排 | 高 | POSIX 进程语义、资源限制、嵌套并发和状态提交 |

## 4. 主要难点

### 4.1 NumPy/SciPy 数值搜索

涉及：

- 最小二乘、矩阵乘法、稳定排序、OMP 候选筛选；
- `scipy.optimize.linprog`；
- `scipy.optimize.milp`，底层使用 HiGHS；
- 稀疏矩阵、容差、时间限制和浮点结果有理化。

典型位置：

- `search/fit_sparse_carry_ranked.py:87-150`
- `search/find_bracket.py:39-79`
- `search/carry_edges.py:238-293`

C++ 版建议使用：

- **HiGHS C++ API**：替代 LP/MILP；
- **Eigen + BLAS/LAPACK**：替代矩阵和最小二乘；
- 自写薄层替代 NumPy 的位展开和矩阵操作。

即使都使用 HiGHS，版本、容差、浮点求和顺序和并列排序仍可能改变候选。数学正确性通常仍由后续证书保证，但会导致：

- 搜索路径不同；
- SAT 查询和 LRAT 大小不同；
- 相同时间预算下，有些例子可能原本能闭合、移植后却不能。

这是性能回归中最难预先承诺的部分。

### 4.2 任意精度整数和位并行模拟

项目同时用 Python 大整数表示：

- 数学系数、偏移、位权和 Lean 字面量；
- 数百至 65536 个样本打包后的位签名；
- 输入 support mask。

现有 GMP/`mpz_class` 可以复用到数学系数，但热路径中的位签名应使用专门的 `vector<uint64_t>` 动态位集，而不是所有地方都使用 GMP。

还需要处理 Python 与 C++ 的语义差异：

- Python `//` 向下取整，C++ `/` 向零截断；
- 负数取模规则不同；
- `1 << width` 在 Python 中无界，在 C++ 中可能溢出；
- 有符号溢出在 C++ 中是未定义行为。

这类错误不一定立即崩溃，可能表现为“偶尔搜索不到证明”，排查成本较高。

### 4.3 进位搜索与恢复状态机

最复杂的模块包括：

- `carry_edges.py`：仿射重写、beam search、LP、SAT 抽象、余因子分解；
- `carry_refine.py`：guard cube 学习、单位传播、递归 endpoint 证明；
- `carry_recovery.py`：多轮补搜、状态合并与终端重试。

Python 中方便使用的以下机制都需要显式重写：

- `Counter/defaultdict` 稀疏系数图；
- frozen dataclass 和嵌套 tuple 的排序、哈希；
- `@cache` 递归缓存；
- `heapq.nsmallest` 的稳定选择；
- 集合与字典的遍历顺序。

改变排序和遍历顺序可能改变 AIG 门编号、CNF 子句顺序和搜索预算内的闭合率。移植验收应允许不同的有效搜索路径，但必须验证最终证据语义不变。

### 4.4 Lean 生成器是专用证明编译器

`emit_*.py` 并不是简单拼接几个字符串。尤其：

- `emit_edge_bound.py` 有 arithmetic-only、有限真值表、packed word、一般比较器、guard 等多个证明分支；
- `prepare_lean.py` 从 receipts 反向恢复路径并组装完整证明；
- `emit_booth_math.py`、`emit_math_join.py` 负责 Booth 算术和最终乘法规格；
- `emit_screened_lrat.py` 将图、CNF、根节点和 LRAT 绑定到 Lean 检查器。

主要风险是：

- JSON receipt 没有正式、带版本的 schema；
- 一些生成逻辑依赖精确文本替换；
- 模块名、绝对路径和收据顺序会进入生成结果；
- 单元测试无法证明生成的 Lean 正确，必须实际编译并独立审计。

因此这部分应按“证明编译器迁移”估算，而不是按文本模板翻译估算。

### 4.5 子进程和并发语义

目前依赖：

- CaDiCaL 返回码 10/20；
- `bash`、`ulimit`、`SIGXFSZ`；
- LRAT 达到文件限额后自动以 512 MiB 重试；
- zstd 压缩和解压；
- 多层线程池和嵌套 SAT 并发；
- Lean DAG 并行构建、超时、内存限制；
- `--resume-lean`、原子状态更新和部分证书清理。

C++ 标准库没有完整 subprocess API。静态库内不应再通过 `sys.executable` 调用内部脚本，也不应依赖当前工作目录定位组件。Lean DAG 构建和独立审计属于库外范围；其余阶段应变成直接的 C++ 组件调用。

对于 CaDiCaL，最终形态应优先评估进程内 C++ API、终止回调和证书输出接口，并用库内配置实现超时与取消。如果继续 `fork/exec` 外部 `cadical`，则该可执行文件仍是额外运行时依赖，不能声称全部非审计功能都由 `.a` 提供。zstd 同样应优先改为链接 `libzstd`，而不是调用命令行工具。若第一期暂时保留 helper process，必须将其明确列为过渡方案和分发限制。

## 5. 测试基础与验收缺口

本次评估实际运行了现有单元测试：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=search \
  python3 -m unittest discover -s search/tests -v
```

结果为 **20 个测试全部通过**。这些测试主要覆盖纯算术、部分积、少量 RUP、solver mock 和恢复逻辑。

完整移植还需要补充：

1. Python/C++ 的 AIGER、DIMACS、RUP、frontier 和 receipt 差分测试。
2. 各 Lean 生成分支的 golden 测试和实际 Lean 编译矩阵。
3. radix8/radix4/simple、操作数交换、符号表示、endpoint/cofactor 等端到端组合。
4. 超时、信号、磁盘限额、截断证书、陈旧 artifact 等故障注入。
5. 相同时间预算下的搜索闭合率和性能回归。
6. 最终定理类型、源 AIG 哈希和允许公理集合的显式检查，避免“较易证明但规格变弱”的生成结果通过审计。

`VALIDATION.json` 记录的是一个 product bit 63 的历史验证快照，包含 131 个生成模块和 39 个证书根，**不是完整的自动化验收矩阵**。`examples/unsigned_mult_partial_out` 中的 39 个 AIG、135 个保留输出可以整理成回归语料，但不能假设当前所有输出都会在固定预算内闭合，应先记录 Python 基线结果和结果分类。

## 6. 推荐移植路线

**全局时机（2026-12 确认）**：完整移植排在 Python 侧目标 feature（统一规格层、unsigned MAC、常数位、signed、整字聚合）落地并冻结 schema 之后。这些 feature 恰好集中改动输入规格、采样、`emit_booth_math`、`emit_math_join`、最终定理和 receipt/schema；先移植会把即将废弃的 unsigned 双输入假设固化进公共 API，造成双实现返工，并把数值搜索闭合率差异与算术规格错误叠加。

**第一阶段（冻结行为契约）提前并行启动**：版本化 receipt/spec schema、golden cases、最终定理类型与公理白名单检查、Python 基线闭合率记录，从规格层（M0）开始即可准备，与 feature 开发互不冲突，且对 feature 开发本身有益。第二至第四阶段仍按下列顺序，作为功能稳定后的正式移植内部阶段。

### 第一阶段：冻结行为契约

- 保留 Python 版本作为 oracle。
- 明确 JSON/receipt schema。
- 固定 AIG、CNF、RUP、仿射重写和模块命名的 golden cases。
- 对最终定理类型、源 AIG 哈希和公理白名单做显式检查。

### 第二阶段：先移植核心搜索，暂留 Python 证明生成器

建立 C++ 公共库：

- AIGER + Builder；
- GMP 整数/有理数；
- 动态位集；
- JSON、SHA-256；
- 进程、超时和文件管理；
- HiGHS/Eigen 数值层。

继续利用现有 JSON/JSONL 和 CLI 边界，让 C++ 搜索结果可以直接交给当前 Python `prepare_lean.py`。这样可以较早得到真实 Lean 审计反馈，并保留一个可用的混合架构中间版本。

### 第三阶段：逐个移植证明生成器

建议顺序：

1. RUP/LRAT artifact；
2. frontier、terminal；
3. direct edge；
4. guard/endpoint；
5. Booth 和 math join；
6. proof bundle manifest、恢复与静态库顶层入口。

每移植一个分支就执行 Lean 编译和独立公理审计，不要等全部完成后统一排错。

### 第四阶段：形成独立静态库

最后统一公共 API、状态提交、恢复、并发预算和依赖打包，并移除 Python 运行时依赖。Lean 审计器作为独立消费者读取静态库生成的 proof bundle。验收应追求：

> 对同一输入，静态库生成有效且可由外部 Lean 审计器独立检查的等价证明。

而不是追求所有中间文件逐字节一致。

## 7. 静态库交付架构

### 7.1 库与 Lean 审计器的边界

建议将现有顶层流程拆成两个明确阶段：

```text
输入 AIG + 证明配置
        │
        ▼
libaffinity_engine.a（仅 C++ 代码）
  搜索 → 外部证据 → C++ Lean 源码生成器
        │
        ▼
UnauditedProof / ProofBundle（workspace 中的运行时输出）
  生成的 .lean + .lrat + receipts + build manifest
        │
        ▼
库外 Lean 审计器
  编译 → 独立 import → 定理类型与公理审计 → audited 状态
```

静态库可以提供三个层级的操作：

- `search`：执行搜索并生成外部证据；
- `emit_proof`：从本次搜索结果生成 Lean 源码和 proof bundle；
- `prove_unaudited`：组合上述两步，明确返回“尚未经 Lean 审计”的结果。

库内不应提供名为 `audit` 或默认宣称端到端证明完成的接口。最终 `lean_end_to_end=audited` 只能由库外审计器在独立审计成功后写入。

### 7.2 公共头文件与 ABI

建议公共 API 只暴露少量值类型、opaque session/engine 和回调：

- 输入 AIG、操作数宽度、输出端口、product bit、模型和证书模式；
- SAT/搜索预算、并发数、workspace 和恢复策略；
- 进度、日志和取消回调；
- 搜索结果、proof bundle 位置、内容哈希及结构化错误。

公共 C++ 类使用 pImpl，隐藏 GMP、HiGHS、Eigen、CaDiCaL 等第三方类型。库内可以使用 C++20，但不应让内部数据结构和第三方头文件泄漏到公共头文件。

还需要明确：

- 支持的编译器、libstdc++ ABI、异常和 RTTI 策略；
- 若可能被链接进共享库，静态库使用 `-fPIC`；
- 第一版避免依赖 LTO 和跨编译器不稳定的 ABI；
- 如果要求跨编译器或被非 C++ 语言调用，再增加 opaque handle 的 C ABI，而不是直接暴露 C++ 标准库类型。

### 7.3 库内组件与第三方依赖

内部可拆为多个私有组件，最终归档为一个静态库：

- AIG、Builder、DIMACS 和动态位集；
- Booth/frontier 与仿射运算；
- HiGHS/Eigen 数值候选层；
- carry edge/refine/recovery/terminal；
- CaDiCaL 适配器与 RUP/LRAT；
- receipt store 和 proof bundle；
- Lean 源码生成器；
- 任务调度、取消、日志和事务化输出。

建议的交付布局为：

```text
include/affinity_engine/
  engine.hpp
  types.hpp
  version.hpp
lib/
  libaffinity_engine.a
  cmake/AffinityEngine/
    AffinityEngineConfig.cmake
    AffinityEngineTargets.cmake
    AffinityEngineConfigVersion.cmake
```

`.a` 本身不会记录完整的传递链接依赖，因此必须同时提供 CMake package 或 pkg-config 元数据。公共头文件不暴露第三方类型，并不意味着最终链接时可以省略这些库。

当前 `prepare_lean.py:87-91` 还会复制两个固定 Lean 模板：`search/BoothMathSign.lean` 和 `search/PartialProductModels.lean`。这只是现有证明生成流程的资源组织方式，不意味着应把 Lean 源码嵌入静态库。推荐将它们归入 Lean foundation/audit support 包，由 Lean 侧统一提供和预编译；C++ 生成器只生成相应 import 和依赖声明。这样 `.a` 不含任何 Lean 源码，也不需要额外的模板资源文件。过渡期也可以把模板作为显式外部资源分发，但不建议以字符串形式藏入 `.a`。

因此，分发物应明确分为两组：

- **C++ 证明生成包**：`.a`、公共头文件和链接依赖描述，不含 Lean 源码。
- **Lean 支撑与审计包**：Lean 工具链、foundation、上述固定支撑模块及独立审计器；它读取 C++ 库运行时生成的 proof bundle。

如果最终坚持“只有一个归档，消费者不再链接任何第三方库”，则需要合并所有静态依赖及其传递依赖，并额外处理许可证、符号冲突、重复全局状态、线程库和编译器运行库。这应是单独的发行工程，不建议与首期算法移植捆绑。

### 7.4 静态库特有的运行时要求

当前脚本式行为需要改为显式库契约：

- 不调用 `exit`，不依赖 `assert` 做输入验证；
- 不通过 `chdir`、全局环境变量或当前目录传递配置；
- `no_cert`、solver 路径和预算都进入显式配置，不再依赖 `AFFINITY_ENGINE_NO_CERT` 等隐式全局状态；
- 多实例可同时运行，实例内共享状态必须受控，不能依赖进程级可变全局变量；
- 内部线程池需要考虑宿主应用已有线程，避免多层并发造成过度订阅；
- 超时和取消需要贯穿数值求解、SAT、artifact 写入和证明生成；
- 大型 LRAT 不应全部保存在内存，proof bundle 应采用显式 workspace 和流式写入；
- 输出必须事务化，失败或取消不能留下被误认为成功的 proof bundle。

### 7.5 静态库新增验收项目

除原 Python/C++ 差分和 Lean 审计外，还应增加：

1. 在干净目录中，只使用安装后的头文件、`.a` 和 CMake 元数据编译一个最小消费者。
2. 检查最终链接命令，确认所有第三方依赖都被显式声明，且不存在 Python 或内部脚本运行时依赖。
3. 验证同进程多实例、多线程宿主、取消、超时、异常和重复调用。
4. 验证静态库生成的 proof bundle 能被未链接该库的独立 Lean 审计器接受。
5. 对证书模式和无证书模式分别做端到端回归。
6. 使用 ASan/UBSan 和 LibFuzzer 覆盖 AIGER、DIMACS、JSON、LRAT 等不受信任输入边界。
7. 检查安装后的公共头文件不会引用仓库私有路径或第三方私有实现头。

## 8. 最终判断

**`.a` + 公共头文件是合理的最终目标，但应把它当作 SDK 重构，而不只是语言翻译。**

- 最推荐的第一期交付是：一个包含项目全部非审计代码的 `libaffinity_engine.a`、稳定的公共头文件、CMake 依赖描述，以及独立的 Lean 审计器。
- “所有项目代码进入一个 `.a`”与“完全不依赖第三方库”是两个不同目标，应分开管理。
- 静态库内应优先进程内集成 CaDiCaL、HiGHS 和 zstd；继续依赖外部 helper executable 会增加分发和取消语义成本。
- 如果目标是**嵌入其他 C++ 程序、去除 Python 部署依赖或建立长期稳定的证明生成 SDK**，这项改造有明确价值。
- 如果主要目标是**提升运行速度**，建议先 profiling。当前大量时间本来就在 CaDiCaL、HiGHS、BLAS、GMP 等原生代码中，单纯改写成 C++ 不太可能自动带来数量级加速。
- 最大的技术风险仍是**数值候选搜索的闭合率回归**和**证明生成器分支覆盖不足**；最大的新增工程风险是**公共 ABI、依赖闭包和库内运行时语义**。
- 排期（2026-12 确认）：先在 Python 上完成目标算术 feature 与整字聚合并冻结 schema，再启动完整移植；契约、golden 与基线准备从 M0 起提前并行。
