# AffinityEngine M5 计划｜C++ 静态库与独立 Lean 验收

**完成条件**　Linux x86-64 上的宿主程序只链接安装包及声明的第三方依赖，即可从 AIG 和规格完成搜索、恢复和证明生成。独立于该库的 Lean 审计器能从原始请求确认同一命题，并在冻结预算下逐例核对 Python 与 C++ 的结果。混合实现只作为中期交付。

## 1. 起点与目标

依据 [M4 最终结果](M4-final-result.md) §6–7、[F2 冻结记录](M4-F2-freeze.md)、[路线图](new_feature_roadmap.md) §5 和 [移植评估](new_feature_cpp_port.md)。M4 经 10 轮审计，qwen4-max 在 `5fd84e8` 判定 SIGNABLE，`09d917d` 记录签收。规划工作树位于该提交。本地 main 又有 `6ee699e`、`4529a95`，仅改 `tests/regression_cases.json`。M5 以这两笔对账都在场的版本为输入，启动时核对 catalog SHA-256 为 `e56e0946048757a919466f512ed84583397c921907122eff5b72808629c4580e`。

| 证据 | 可据此确定的事实 |
| --- | --- |
| `tests/baseline.json`、`tests/baseline_summary.json` | 前者含 46 例和 `__unit__`。后者已签收，分母 339，64 条记录中 49 条当轮实测、15 条历史，35 条 audited，另有 20 条 L3 标记例未入表。原 `blocked=0` 只覆盖实际运行范围。 |
| 维护者提供的 G6/G8 全量重跑 | 304 条预期通过且通过，27 处差异均已归因于 catalog 漂移。按分母推算另 8 条符合失败预期。原始逐例重跑数据未随两笔提交入库，P0 须归档或复测。 |
| `4529a95` 展开的 full 清单 | 339 个唯一 ID，预期 pass 330、fail 9。按入口分为普通搜索 309、条件 5、整字 24、bridge 1，合计 68 个 L3 标记。330 是对账后的目标值，尚需同协议实测。 |

本期有三个目标。

1. 交付 `libaffinity_engine.a`、公共头文件、薄 CLI、安装与链接元数据，以及单独分发的 Lean 支撑与审计包。Python 保留为参考实现和差分工具。证明生成端完全脱离 Python。
2. 保住 M4 算术、搜索闭合和证明归属。覆盖 unsigned、signed/mixed、MAC、fixed/sparse、场景 B、整字和 partial，保留 W1–W19 的拒绝行为。把复审反例变成双实现必跑测试，补齐增强 literal 负例和旧 L3 证据。
3. 解决 `radix4-area-high:po0` 的预算归因，争取在原 full 1200 秒内稳定闭合。保住新增的 17 条闭合和统一模型的 word 回放。分别报告搜索、证明生成与 Lean 耗时。

## 2. 非目标

- 不增加条件整字、`--fixed` 与 `--assume` 组合、跨 model/swap 聚合、时序证明或新算术模型。拒绝必须覆盖 no-cert 和 resume，不得静默改写请求。
- 不重写 Lean foundation、SAT/数值求解器，不扩大公理信任范围。不要求候选、门号、证明文本或耗时逐字节相同。规格规范字节、身份和定理语义必须一致。
- O1 共享前沿多终端、O2 削减 `native_decide` 和跨运行复用 olean 另立项目。首版暂不做全依赖合并归档、跨平台 ABI 或 C 接口。

## 3. 编号里程碑与交付物

### P0　冻结输入和可复现实验

1. 按 F2 §2 自动复算 27 项哈希，保存 `schemas/contract-v1.json` 的 16 类文件、生产者、消费者和正反例映射。固定 Python 代码 SHA、catalog、CSV、AIG、spec、工具链与运行器版本。保留 M4 两份基线原件。
2. 对账表逐 ID 记录旧值、新值、原因及证据。9 条 `word-u-2x2-c{3,4,5}-{full,order,partial}` 触发 W17 统一模型约束，实际提交还将 `word-u-2x3-{full,order,partial}` 一并钉为 simple，共 12 条改配置。另有 `radix8_mux-area-high:po0` 和 16 条 signed BP/SP、genmul 由 fail 转 pass，包括 `signed-genmul_4x4_signed:po5`、`:po6`。最后 1 条 radix4 超时由 pass 转 fail。旧 exclusions 的 mux 说明不得过滤实际清单。
3. 以 `tests/regression.py` 为基础增加可选后端、磁盘工作根、逐例归档清理和严格汇总。先用原 Python 路径交叉校准。将 `run_bridge_case` 的搜索、前缀检查和真正 Lean 审计拆开。现有函数忽略 certified 开关，只执行搜索和 `prepare_lean.py` 后检查命名。补独立 no-cert 调用和带 `Bit0` 前缀的编译、导入、审计。

**交付**　只读基线包、协议与环境清单、27 条对账表、按后端和层分开的运行器、缺证据即失败的汇总测试。P0 退出要求分母、哈希和逐例预算可重建，双表结果无漏项。长跑可与 P1 并行，先锁协议再采数。

### P1　建立 C++ 公共库与规格边界

- 从 `cpp/affine.cpp`、`cpp/file_io.cpp`、`cpp/include/aiglean/` 和 `search/affine_extract.cpp` 抽出库接口。对照 `search/aigio.py` 实现 AIGER、Builder、DIMACS、动态位集，接入 GMP、Eigen、JSON、SHA-256、显式工作目录、限时与取消。
- 对照 `input_spec.py`、`word_spec.py`、`assumed_spec.py` 实现严格解析、规范序列化、哈希和身份比较。仅接受 F2 列出的两种 legacy 形状。测试负数整除/取模、超 64 位移位、精确整数、布尔冒充整数、未知版本、部分身份和 `"c": null`。
- 先做进程内 CaDiCaL 证书输出与终止、HiGHS 中断、libzstd 流式写入的小样，提前确定可用版本和取消延迟。

**交付**　可安装的库骨架、依赖锁定表、真实调用 C++ 的 golden 差分程序。跑通 `tests/schema/golden/`、`test_aiger_cnf.py`、`test_python_cpp_diff.py` 对应向量及随机小位宽全输入对照，所有强制相等项一致。

#### P1.1　Python 依赖与 C++ 库选型

`search/` 的第三方 Python 导入集中在 NumPy 和 SciPy。下表按实际调用拆分，另列标准库和外部程序。表中为建议的首版实现，P1 通过小样后锁定版本。路径未注明目录时均相对 `search/`。

| Python 依赖与调用点 | 首选 C++ 实现 | 移植与验收要点 |
| --- | --- | --- |
| NumPy `packbits/unpackbits`、`frombuffer`，见 `carry_samples.py`、`carry_refine.py`、`find_bracket.py`、`fit_sparse_carry_ranked.py` | C++20 `std::vector<uint64_t>`、`std::span` 和位操作 | 保持 little bit order，清零尾部填充。固定样本对照 1、7、8、63、64、65 位及大批次的签名、取反和进位。 |
| NumPy 数组、矩阵乘法、`norm`、`argsort(kind='stable')`、`rint`，见 `fit_sparse_carry_ranked.py`、`find_bracket.py` | Eigen 3 稠密矩阵与数组、`std::stable_sort`、显式半偶舍入 | 固定行列方向、中心化顺序、零范数下限与并列次序。测试正负半整数、重复列、常数列及整数累加溢出。 |
| NumPy `linalg.lstsq(..., rcond=None)`，见 `carry_edges.py`、`fit_sparse_carry_ranked.py` | LAPACKE 调用 LAPACK `DGELSD`，首选 OpenBLAS 提供 BLAS/LAPACK，Eigen 管理矩阵 | 对齐参考环境的秩阈值，使用工作副本。用满秩、秩亏、近相关和欠定矩阵比较秩、残差和舍入后系数。候选必须通过全样本整数复算。 |
| SciPy `sparse.coo_matrix/csc_matrix/eye/hstack`，见 `carry_edges.py`、`find_bracket.py`、`fit_sparse_carry_ranked.py` | Eigen `SparseMatrix<double, ColMajor>` 与 triplet，转 HiGHS 列压缩输入 | 合并重复坐标，检查空列、列偏移、索引宽度、正负列拼接和松弛单位阵。逐项比较矩阵、目标及上下界。 |
| SciPy `optimize.linprog`，见 `carry_edges.py`、`fit_sparse_carry_ranked.py` | HiGHS C++ API 的连续 LP | 保留精确模型与松弛回退。对照 edge 的 15 秒限时、松弛可行性容差 `1e-9` 和局部拟合的 Dantzig 配置，区分无解、限时和数值错误。 |
| SciPy `optimize.milp/Bounds/LinearConstraint`，见 `find_bracket.py`、`fit_sparse_carry_ranked.py` | 同一 HiGHS 适配层的 MIP 模型 | 逐调用点复制变量整数性、系数界、种子、时限、gap 与节点限制，包括 `node_limit=1` 分支。限时有候选时复算约束，无候选时禁止读解。 |
| Python 大整数、`fractions.Fraction`、`math.lcm`，见 `carry_edges.py`、`partial_product_model.py`、`emit_*.py` | GMP / GMPXX 的 `mpz_class`、`mpq_class` | 封装向下整除、取模及 `limit_denominator(16)` 的最近有理数选择。保留公分母大于 16 时拒绝、整除检查和仿射重放。 |
| `json`、`hashlib.sha256`，见 `input_spec.py`、`word_spec.py`、`assumed_spec.py`、`prepare_lean.py` | RapidJSON SAX 保留数字原文，超范围整数转 GMP。SHA-256 用 OpenSSL libcrypto 的 EVP 接口 | 单独实现规范写出，按 Python 的键序、紧凑分隔符和转义规则逐字节比较。分别验证原始文件与规范规格哈希，禁止大整数经 double 中转。 |
| `random.Random.getrandbits`、`heapq`、`Counter`、`functools.cache`，见 `carry_sampling.py`、`recover_compressors.py`、`carry_edges.py` | C++20 `<random>`、有显式次序的容器和会话级缓存 | 差分时回放相同样本向量。独立搜索记录随机引擎和种子，同一 seed 不保证两种语言产生相同序列。禁止依赖哈希表遍历顺序。 |
| `concurrent.futures`、`subprocess`、`resource`、`signal`、`tempfile`、`pathlib`，见 `run_search.py`、`run_carry_discovery.py`、`certify_sparse_carry.py` | C++20 有界线程池、`std::jthread`、`stop_token`、`steady_clock`、`filesystem` 与 POSIX 文件接口 | 内部脚本转直接函数调用。会话传递截止时间、取消与文件配额，测试并发、异常、原子提交及残留清理。禁止修改宿主进程资源上限。 |
| `argparse`、`dataclasses`、`re`、字符串模板，见 `run_with_lean.py`、`run_word.py`、`module_prefix.py`、`emit_*.py` | 薄 CLI 用 CLI11，库内用值类型、`std::optional`、显式名称校验及流式文本生成 | CLI11 仅链接客户端。用参数拒绝矩阵、命名与前缀测试、真实 Lean 编译验证输出。 |

#### P1.2　外部工具、测试依赖与分发边界

| 当前依赖 | M5 归属与验证 |
| --- | --- |
| CaDiCaL 命令行、`bash` / `ulimit`、`screen_rup.py` | 进程内链接 CaDiCaL，项目自有 C++ RUP 检查器独立复核。以 README 记录的 CaDiCaL 提交为起点，优先验证文本 LRAT、冲突上限、中断、证书限额和 512 MiB 重试。接口缺口须在 P1 解决或明确列为发布阻断项。 |
| `zstd` 命令行，见 `carry_edges.py`、`emit_screened_lrat.py` | 链接 libzstd，流式读写 `proof.lrat.zst`。双向交叉解压后比对原始 LRAT 并重放，覆盖截断、超限和磁盘满。 |
| `affine-extract`、Python AIG/CNF 和证明脚本 | 复用项目现有 C++ 仿射代码，将 AIG、CNF、规则重放和 emitter 编入项目库。比较规则编号、逻辑关系和证据可重放性。 |
| `tests/schema/validator.py` 使用的 `jsonschema`、`referencing`，以及 `unittest`、语料生成工具 ABC | 保留为 Python 参考验证和开发工具。C++ 读入时自行强制 F2 类型和跨文件约束，CI 另用冻结的 Draft 2020-12 validator 独立验收。生成端无需安装这些工具。 |
| `lean_build_graph.py`、Lean/Lake、PacSat、foundation | 归库外独立审计包。P1 固定审计输入输出，是否保留 Python 驱动按 §7 第 2 项决定。 |

**P1 退出检查**　提交依赖清单，逐项记录版本或提交、许可证、来源、构建选项、线程设置、链接方式及传递依赖。Eigen、RapidJSON 和 CLI11 作为编译期依赖，CLI11 限薄客户端。CMake 导出目标传递 GMPXX/GMP、LAPACKE、LAPACK/BLAS、HiGHS、CaDiCaL、libzstd、OpenSSL Crypto 和线程依赖。验证 LAPACKE 与 BLAS 的整数 ABI 一致，避免重复链接不同 BLAS 实现。在无 Python 的干净目录完成最小消费者链接与数值、求解、压缩小样。P2 用同一批冻结输入复测搜索闭合率，P4 再验真实证明。

#### P1.3　C++ 命名空间与符号隔离

- **公共 API**　统一使用项目专属根命名空间 `affinity_engine`。消费者通过 `#include <affinity_engine/engine.hpp>` 使用 `affinity_engine::Engine`、`affinity_engine::search`、`affinity_engine::emit_proof` 和 `affinity_engine::prove_unaudited`。公共头文件不得向全局作用域引入类型、函数、命名空间别名或 `using namespace`。必要的项目宏统一使用 `AFFINITY_ENGINE_` 前缀。
- **内部实现**　跨编译单元的私有实现放在 `affinity_engine::detail` 下，按模块细分。仅本文件使用的辅助函数和变量放在 `.cpp` 匿名命名空间。内部头文件不随 SDK 安装。`detail` 仅区分接口层级，内部符号仍须带项目根命名空间。
- **现有代码迁移**　将 `cpp/include/aiglean/`、`cpp/affine.cpp` 和 `cpp/file_io.cpp` 中的 `aiglean::` 实现迁入 `affinity_engine::detail::aig` 和 `affinity_engine::detail::affine`，同步更新 `search/affine_extract.cpp` 调用点。CLI 的 `main` 单独构建，静态库不包含入口函数。保留 Lean 的 `AffinityEngine` 命名与 F2 定理标识。
- **构建与依赖**　安装包导出 `AffinityEngine::affinity_engine` CMake 目标。项目命名空间无法隔离第三方库自身的符号，第三方依赖通过声明的链接目标传递，避免在归档内重复打包同一依赖。

#### P1.4　先固定调用语义，再并行实现

P1 交付一份可编译的公共头文件和一个只依赖该头文件的调用样例。下表是接口草案，命名在首个消费者通过后冻结。首版采用 C++20，可用 `std::variant<T, Error>` 实现 `Result<T>`。错误携带阶段、原因、相关文件和诊断信息，调用方无需匹配日志文本。

| 操作 | 输入与返回值 | 调用约束 |
| --- | --- | --- |
| `search` | Engine、原始请求、运行配置 → `SearchResult` | 请求区分单 bit、条件和整字。配置包含模型、证书模式、预算、工作区和取消令牌。区分已筛选、未闭合、超时、取消和工具错误。 |
| `emit_proof` | Engine、原始请求、已提交的证据目录、运行配置 → `UnauditedProof` | 支持在新进程中读取已完成的搜索。重算身份并核对所需证据，拒绝 no-cert、缺文件、部分提交和请求不符。允许纯算术步骤无需 LRAT。 |
| `prove_unaudited` | Engine、原始请求、运行配置 → `UnauditedProof` | 复用以上两步和同一截止时间。返回入口模块、manifest 路径和内容摘要。生成失败须保留已提交的搜索证据供重试。 |

同一 Engine 的独立调用共享只读配置，求解器、可变缓存和临时文件按运行隔离。每次调用结束前回收工作线程和回调，禁止在持有内部锁时调用宿主代码。用同进程两次并发请求验收，其中一例取消，另一例应独立完成。再顺序切换 no-cert 与证书模式，验证模式和缓存不串用。

### P2　移植搜索并打通混合证明链

1. 按 `partial_product_model.py`、`booth_candidates.py`、`booth_splice.py`、`row_pairs.py`、`column_peel.py`、`recover_compressors.py`、`run_raw_frontier.py` 移植行几何、别名、压缩器、仿射规则和加权前沿。核对 simple/radix2/4/8、swap、C 符号、交叉项和常量行。
2. 按 `run_carry_discovery.py`、`fit_sparse_carry_ranked.py`、`find_bracket.py` 移植采样、排序、拟合与 LP/MILP。记录种子、容差、并列顺序和实际选择。拟合候选须过 SAT，证书路径须再过 RUP。
3. 按 `run_search.py`、`carry_edges.py`、`carry_refine.py`、`carry_recovery.py`、`check_terminal.py` 实现延迟末边、早期 terminal、guard/endpoint、分裂与恢复。同步移植 `cofactor.py`、`transfer_check.py`，输出 F2 receipts 和可供 `receipt_route.py` 回溯的索引。

**交付**　C++ 搜索 → Python `prepare_lean.py` / `prepare_lean_assumed.py` → 独立 Lean 的混合版本。先跑 fast 和各分支代表例，再交全量 L2 差分及首批真实证书。新增 E 负例，在 `frontier_augmented` 选出的有效信号上翻转一个影响结果的 literal，保留原证据，确认重认证拒绝，未改样本通过。

#### P2.1　建立可单独回放的搜索检查点

按下表顺序推进。先在固定上游输入上比较当前步骤，定位首次分歧，再让两端各自搜索。诊断数据存入独立实验目录，避免改变 F2 payload。

| 检查点 | 移植时必须保留的性质 | 回放样例与判定 |
| --- | --- | --- |
| AIG → CNF | 区分 AIG literal、节点号、DIMACS 有符号 literal、PO 序号和结果位。按 `aigio.py` 检查变长差分、拓扑顺序和编号溢出。增强图保持原 PI 数和完整原门前缀。 | 按 `certify_sparse_carry.dimacs`，literal `l` 对应变量 `(l >> 1) + 1`，奇数取负，首子句固定变量 1 为假，末子句断言根。固定图逐子句比较，覆盖常量根、反相边、截断输入和自由 cut。 |
| 前沿 → 仿射规则 | 按 `run_raw_frontier.AFFINE_BANKS` 先读 `affine.jsonl` 再读 `affine-four.jsonl`。搜索与 emitter 共用按位置编号的只读规则表。 | 复用 `tests/test_rule_banks.py`，目录中额外放置已合并的 aug/repair 文件，规则数与编号应保持不变。改动已引用规则后重放应失败。 |
| 样本 → 候选 | `carry_sampling.make_points` 在 `2 + 2*n >= dim` 时整批随机采样。精确候选要求样本误差为零，区间候选同时要求训练与压力测试零误差，并按 `run_carry_discovery.py` 将拟合 offset 减一。 | 对照 `tests/test_carry_sampling.py`，64×64 MAC 有 256 个 PI，514 个边界向量无法装入 512 样本。回放两组独立样本，检查训练与验证分离。加入恰好相等的 255 PI 边界。 |
| 候选 → 进位边 | 对照 `carry_edges.run_edge` 分别验证下界和严格上界。每次仿射重写均用整数重放。局部 SAT 反例只能否决当前抽象或触发细化。 | 小位宽枚举 exact→exact、exact→interval、interval→exact、interval→interval 四种组合。两侧均成立后才能登记可达状态。 |
| 进位 → terminal | 按 `check_terminal.py` 仅选 `width=0` 且 `0 ≤ k-cut < 13` 的状态，按 cut 降序最多试 3 个。恢复阶段出现新的窗口内精确状态才重试 terminal。 | 对结果位 63，cut 51 可用、50 越界，cut 62 应生成两位窗口。覆盖只有区间到达输出、无可用精确进位及恢复后闭合，复用 `tests/test_terminal_split.py`。 |

**进位边的判定公式**　沿用 [搜索证明设计](../search/PROOF_DESIGN.md) 的记号。状态表示 `q ∈ [L, L + width]`，width 为 0 或 1。源与目标列为 a、b，要求 b > a。令 `D = 2^(b-a)`，W 为从 a 到 b−1 列相对 a 的加权和，`T = L_a + W − D·L_b`。直接边要证明

```text
0 ≤ T < (width_b + 1)·D − width_a
```

上下界分别测试 −1、0、上界减一、上界四个取值。区间到精确状态若需要 endpoint 细化，按 `carry_refine.py` 单独证明 guard 蕴含关系及前驱约束。保留阈值、缩放、规则编号和证据引用，禁止把仅在 guard 下成立的等式当作无条件重写。

#### P2.2　将算法参数与运行资源分开记录

- `carry_edges.py` 对排序后的前驱取 `[:jobs]`，先尝试第一项，失败才启动余项。迁移初期显式记录有效 jobs、前驱上限和候选顺序。即使任务乱序完成，也按既定优先级提交结果。固定相同候选和模拟求解器答复，反转完成顺序后检查选中的前驱与回溯链。
- 用单调时钟计算本次调用的绝对截止时间。阶段、单查询、重试均取自身限额与剩余时间的较小值，冲突上限独立生效。早期 terminal 局部超时允许按 `run_search.py` 继续末边搜索，全局超时或用户取消则停止派发。用可控时钟测试外层剩 5 秒、查询保护 600 秒的场景，重试不得重置总预算。
- 64×64 用例先记录各阶段常驻内存和同时存活的矩阵尺寸。按批展开位签名，直接构造稀疏列，限制并发求解实例，避免每个任务复制整张 AIG。构造矩阵前检查维度乘积和字节数是否溢出。分阶段释放训练矩阵和求解工作区，比较优化前后的峰值与候选结果。

### P3　专项处理预算与闭合差异

目标文件为 `examples/unsigned_mult_partial_out/radix4-area-high.aig`，32×32，PO 0 对应结果位 63，模型 auto。先在 Python 复现，再在 P2 后端做配对实验。

- 从 `status.json.steps`、frontier summary、candidate roster、edges/tail、terminal-attempts 和恢复日志定位最后进展。为尚未返回的阶段补开始时间、cut、SAT 调用量、冲突数、峰值内存和终止原因，区分外层 1200 秒、早期 terminal 300 秒与单查询保护时限。
- 以 `radix4-area-low:po0`、`radix8_mux-area-high:po0` 作对照。每次只改变一项，依次测试显式 radix4、早期 terminal 时间分配、末边顺序或恢复策略。放宽预算仅作诊断。优化后重跑 17 条新增闭合、受影响分组和 full。单列 `simple-area-p8:po0` 的 fast 180 秒与 full 差异。

**交付**　每阶段耗时表、复现命令、根因与优化前后证据。原 auto/full 配置独立冷跑 3/3 闭合才建议另提 catalog 转 pass，并补一次证书审计。否则保持 fail，交付最小复现、剩余瓶颈和后续负责人，由维护者裁决是否阻塞发布。不得以扩大预算消除差异。

### P4　逐分支移植证明生成器

每行先读冻结 Python 证据，再读 C++ 新证据。每完成一行就从空目录编译、独立导入、检查目标类型与公理，并做一项会改变结论的变异。

| 顺序 | 参考实现与交付 | 最小验收 |
| --- | --- | --- |
| 4.1 | `screen_rup.py`、`emit_screened_lrat.py` | 图、CNF、根和 LRAT 绑定，截断、错根、错 hints 均拒绝 |
| 4.2 | `emit_frontier_bound.py`、`emit_weighted_chain.py`、`emit_terminal_bound.py` | 覆盖 split、重复 literal、稀疏缺行和最高进位 |
| 4.3 | `emit_edge_bound.py`、`emit_pack_replay.py`、`emit_direct_chain.py` | 算术、真值表、packed、比较器、共享 DAG 路径均有可编译样本 |
| 4.4 | `emit_guard_bridge.py`、`emit_guard_selectors.py`、`emit_edge_composition.py` | `bridge-radix8-area-high-b63` 前缀和真实定理均通过 |
| 4.5 | `emit_row_aliases.py`、`emit_booth_math.py`、`emit_math_join.py` | `mult`、`mac` 覆盖 signed swap、C-only signed、宽结果与模截断 |
| 4.6 | `emit_cofactor_transfer.py`、`prepare_lean_assumed.py`、`emit_word_aggregate.py` | `multAssuming` / `macAssuming` 约束原始输入，full 为 `word` / `wordMac`，partial 只允许 `conjunction` |
| 4.7 | `receipt_route.py`、`prepare_lean.py`、`run_with_lean.py`、`run_word.py` | manifest、前缀、fresh/resume 和崩溃恢复，拒绝断链、错位与旧产物 |

**交付**　C++ 独立生成的未审计证明包、分支覆盖表、正反例审计索引。C++ 生成逐位及聚合源码，库外审计器按原始请求重建并检查全部依赖，再审计聚合。保留根限定引用、命名空间防护、源 AIG 等价与逐位双射。

#### P4.8　证据重放和生成顺序

1. **确定本次使用的证明路径。** 对照 `receipt_route.read_route`，从首个通过的 terminal 候选以 `(cut, width, offset, terms)` 为键反向寻找前驱。直接边保留首次成功记录，随后按索引顺序应用 tail 和 endpoint 的覆盖。每步 cut 严格下降，直到 `(0, 0, 0, ())`。覆盖重复目标、同 cut 不同系数、断链和环。回放前重新核对证书模式，`nocert.py` 路径也可能留下 `rup_checked` 字样。
2. **绑定每个证明叶。** 对照 `screen_rup.py` 流式处理文本 LRAT 的正提示 RUP 子集，维护有效子句和删除记录，检查新增编号、提示引用和空子句。按 `emit_screened_lrat.py` 同时绑定原图前缀、查询图、节点清单、根、CNF 与实际 LRAT。分裂证明须核对 zero、one、cover 三个子证明及各自根。复用 `tests/schema/test_rup_lrat.py`，追加删除后引用、对调叶文件、缺 cover 的拒绝测试。
3. **分离两类条件。** 搜索内部的 cofactor split 用于局部查询。场景 B 按 `transfer_check.build_query` 单独构造 `good ∧ (origPO ⊕ cofPO)`，由原始 picks 重建 good 链并证明该根不可满足。no-cert 只完成 cofactor 筛选时保留 `conditional_frontend_only`，不得推导原始条件命题已成立。
4. **先构建模块依赖图，再写 Lean。** 由同一份模块表产生文件路径、import、namespace、定理名与 manifest。沿用 `module_prefix.py` 的前缀规则，`Bit{k}` 中 k 取结果位，基础模块不加前缀。生成前拒绝重名、缺依赖和环。现有 `emit_screened_lrat.leaf_name` 从 `/tmp` 相对路径派生名称，混合阶段保持兼容。独立生成端按证据目录相对路径稳定命名并检测清洗后的重名。测试 `a-b` 和 `a_b`、fresh/resume、不同工作根及重排 PO。
5. **交叉重放定位分歧。** 选取 `irr-simple-1x1-b0`、`bridge-radix8-area-high-b63`、`m4-signed-assumed-2x2-c2`、`word-u-2x2-c3-order`，运行 Python/C++ 搜索与 Python/C++ 生成的四种组合，共 16 次端到端验证。每组固定原始请求、独立工作目录和同一审计器。整字以逐位证据交接，Python 聚合前先审计逐位结果，C++ 可一次生成全套源码，库外依次审计各位与聚合。只在某个生产者上失败时检查 receipt，固定证据仍随生成器变化时检查 emitter。保存首个分歧及最小复现。

### P5　交付 SDK 和库外审计包

- 公共接口为 `search`、`emit_proof`、`prove_unaudited`。用不透明会话、值类型和回调隐藏第三方实现。显式传入预算、并发、工作区、恢复和证书模式。禁止进程级退出、切换目录或依赖可变全局配置。临时输出校验后原子提交，取消和异常不产生成功标记。
- 按 P1.3 安装 `libaffinity_engine.a`、`include/affinity_engine/` 和 CMake 目标 `AffinityEngine::affinity_engine`，启用 `-fPIC`。薄 CLI 只适配参数。生成端无需 Python、Lean、外置求解器或内部 helper。Lean 工具链、foundation、固定支撑模块及独立审计驱动单独安装。
- 库外从可信原始 AIG 和规格构造预期命题，用 Lean 类型检查实际定理能否证明该命题。审计器独立重建、导入并验证公理，只有它能签发 `independently_audited=true`，外层据此报告 `lean_end_to_end=audited`。

**交付**　两个安装包、最小消费者、运行时依赖清单、迁移与恢复说明。干净环境移走源码树，验证生成端无 Python 仍能运行，未链接生成库的审计端可验收其输出。

#### P5.1　工作区提交与恢复

每次运行独占新目录，搜索、证明、审计分开提交。先确定最终路径，再在同一文件系统内写临时文件并原子替换。所有依赖写完并复核后，最后发布阶段清单。清单独立于 F2，记录原始请求身份、证书模式、生产者版本、各文件相对路径、长度和 SHA-256。恢复时按清单重读并比对文件，仍需独立复核证据和命题。生成的 Lean `include_str` 和 manifest 路径必须指向最终文件。需要换根时从已校验证据重新生成，避免搬移后引用旧目录。

| 故障注入时点 | 再次打开工作区的预期结果 |
| --- | --- |
| 写 LRAT 或压缩途中磁盘满 | 部分文件不能成为有效叶，保留失败阶段和原因，清理本次临时文件 |
| 搜索完成后、证明生成中途取消 | 搜索证据仍可重用，在新生成目录重试。篡改任一已引用输入或证据后必须拒绝 |
| 旧目录有成功 index，本次 Lean 构建失败 | 只承认本次构建成功且与当前请求和入口定理绑定的新 index，旧结果不能使本次通过 |
| 两个调用争用相同输出目录 | 仅一方取得写入权，另一方返回明确错误，任何一方都不能清理对方文件 |

P5 交付故障注入测试和恢复说明。G3 在安装后的消费者中重放，检查取消后无遗留任务、文件句柄或错误成功标记。

### P6　候选发布与复审

锁定候选 SHA 和安装包哈希，执行下述全部门槛。**交付**　逐例双表、差异处置清单、资源报告、独立审计原文、复现脚本和签收记录。签收材料明确列出未闭合例及其预算。

## 4. 验收协议与发布门槛

### G0　构建和测试

在干净工作树按顺序执行。已有同版本 PacSat 构建时可复用，foundation 重新构建。

```bash
(cd toolchain && lake build)
bash scripts/build_affine.sh
bash scripts/build_foundation.sh
bash scripts/build_foundation.sh --check
export PYTHONPATH="$PWD/search${PYTHONPATH:+:$PYTHONPATH}"
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s tests/differential -v
AE_F2_REPLAY=1 python3 -m unittest discover -s tests/schema -v
```

M4 参照为 547 OK、跳过 40，差分 17、F2 回放套件 122。核对测试 ID 和跳过原因，禁止零发现、删除覆盖或新增无说明跳过。F2 六项须实际运行，其中四项 no-cert、两项 Lean。另按测试文件分批启用 `AE_M4_CERT`、`AE_SIGNED_MAC_AUDIT`、`AE_SIGNED_ASSUME`、`AE_WORD_E2E`、`AE_BRIDGE_NAMING` 和 W 系列认证开关，必测项跳过即未通过。C++ 构建、CTest、安装消费者与差分全部通过。

### G1　冻结与双表

用 `python3 tests/regression.py --full --denominator "$RUN/denominator.json"` 导出清单，另从 `all_cases()` 补齐模型、宽度、位映射、signedness、假设和特殊参数。每个后端、层、用例、重复次序使用独立目录。以下为现有 Python 单例命令，先创建磁盘目录 `$RUN`，P0 接入新工作根后再批跑。

```bash
python3 tests/regression.py --full --expected all --layers l2 \
  --case radix4-area-high:po0 --jobs 1 --cpus 1 --conflicts 5000000 \
  --solver-seconds 16 --timeout 1200 --update-baseline --fresh-baseline \
  --baseline-out "$RUN/result.json"
```

- **预算**　以 [M4 D 报告](M4-D-baseline-report.md) 为缺省。fast、full、hard 的 solver 秒数/外层秒数分别为 8/180、16/1200、16/1800。jobs=1、cpus=1、恢复 4 轮，重证书按冻结清单用 4 核，Lean 每模块默认 225 秒，bridge 搜索参数 60 秒。按 `solver_budget.py` 正冲突上限每查询 5,000,000，默认挂起保护至少 600 秒。若重跑使用 300–1200 秒分档，逐例保留原值。无法回读的参数标 requested，缺失原协议时另建同机双跑基线。两端固定相同 CPU 集、线程数、工具版本及预算。
- **搜索表**　full 339/339 逐例独立跑 L2 no-cert，包含预期 fail。条件例只记录 cofactor 筛选，word 要求所有请求位 complete。fast 29 和 hard 5 单列，不重复计入分母。保留 330 条预期正例逐 ID 闭合目标。任何丢失均阻断，先核对 Python 复现与预算。新增闭合单列验证，不抵扣丢失。三个 `mac-neg-wrong-*` 必须因预期原因拒绝或检出反例，超时和工具故障不能算负例通过。
- **审计表**　独立启动 L3，覆盖 68 个标记 ID，再以 `--l3-all --case signed-bms_signed_multipliers_32bit-BP-AR-BL:po63` 补 E 高位，共 69 个唯一 ID。逐例核对原 35 个 audited、15 条历史和 20 个缺项的交集。目标 69/69 实审通过，word 同时检查各位和聚合，bridge 必须有新审计 index。禁止从一次 `--layers l2,l3` 混跑推算两表。工具缺失、降级、未运行、失败和超时均不得计为 audited。
- **证据**　保存实际命令、SHA、预算来源、退出码、阶段耗时、峰值 RSS、磁盘峰值、模型/swap、receipt 和审计索引哈希，逐例填 `search_outcome`、`proof_outcome`、`failure_stage`、`failure_reason`。合并时拒绝重复、缺失和跨版本记录。公布分组闭合率、配对差异和耗时中位数/P95。基线变更单独评审，禁止原地覆盖 M4。

### G2　证明与契约

P2.1 的检查点、P2.2 的调度与限时测试、P4.8 的 16 次交叉验证均须通过。交叉验证单列报告，不增加 G1 的 ID 分母。

F2 27/27 一致，16 类结构和跨文件语义均通过 `tests/schema/validator.py`。新增约束在独立检查层实现。契约变化走显式新版本和 reader。按 [历次复审](M4-reaudit-codex.md)、[第八轮](M4-reaudit8-codex.md)、[第九轮](M4-reaudit9-kimi.md)、[第十轮](M4-reaudit10-qwen.md) 建立以下必拒矩阵。

| 边界 | 必测变异和正对照 |
| --- | --- |
| B1 聚合归属 | 换电路并同步改标签、重复源根、陈旧 olean、命名空间遮蔽、重复位、混合模型。对照合法重排和 partial。 |
| B2、场景 B、W19 | 翻转 signedness、legacy 冒充 signed、篡改 picks/good 链、替换 cofactor 文件、冲突定理字段。实际读取原文件重算身份，unsigned manifest 与 status 联验。 |
| B3 公理 | 按 `search/lean_build_graph.py` 的结构化 `Lean.collectAxioms` 和结束计数核对真实名称。只允许 `propext`、`Classical.choice`、`Quot.sound` 与策略批准且来源逐项为 ok 的 native 桩。拒绝 `sorryAx`、仿冒名称、私有名碰撞、缺失来源和策略替换。 |
| 算术与证据 | 复跑 `tests/test_m4_w5_terminal.py`、`test_m4_w6_dag.py`、`test_m4_w9_radix8_compact.py`。按 [W5/W6 记录](M4-W5-foundation.md) 验证 `fixed_unsigned(2,3,['a:1=0'])` 五位和整字审计，保护已修复的最高进位。 |

### G3　宿主与独立对抗式审计

**命名与链接共存测试**　构建第二个静态库，在全局作用域定义同名的 `Engine`、`search` 和 `read_file`，再由同一消费者以两种头文件包含顺序编译，链接并调用两库，断言各自返回预期结果。用 `nm -C -g --defined-only libaffinity_engine.a` 核对项目自定义的外部符号归属，发现裸全局函数、变量、`main` 或残留 `aiglean::` 定义即失败。标准库模板实例和编译器生成符号按实际归属分类。

干净消费者覆盖并发会话、同进程重复调用、取消、限时、磁盘满、截断及恢复。ASan/UBSan 和针对 AIGER、DIMACS、JSON、LRAT 的 LibFuzzer 测试无未解决异常。至少一次由未参与实现者在隔离环境对最终 SHA 做全范围对抗式审计，复跑历史反例并设计新变异，逐项给出命令和证据。任何错签、弱化命题、伪造归属或未解决的阻断/重大问题均退回。修复补回归，重跑受影响门槛和完整集成门，最终 SHA 须获明确 **SIGNABLE**。

## 5. 风险与缓解

| 风险 | 执行动作 |
| --- | --- |
| 数值漂移和预算噪声 | 固定 BLAS/HiGHS 线程与配置。异常例交替顺序配对冷跑三次，全部留档，禁止选最快值。分开报告生成与 Lean 时间。 |
| 64×64 约需 29 GB | `irr-and-64x64-b127`、`mac_unsigned_64x64_USP_c42_RP:po128` 等独占运行。在有系统余量的机器上用 `systemd-run --user --scope -p MemoryMax=32G` 包住整棵进程树，先校验有效上限。容量不足换机，采集 `memory.peak` 和 `memory.events`，OOM 单列重跑。 |
| 16 GB tmpfs | harness 硬编码 `dir='/tmp'`，`run_with_lean.py` 和 `run_word.py` 还会检查解析后的路径位于 `/tmp`。P0 优先在 `/tmp` 下使用磁盘挂载点并让 harness 显式选用，保留路径检查。仅改 TMPDIR 或用指向外部的符号链接均不够。工具链及缓存放磁盘，逐例检查空间和 inode，归档校验后释放临时树。 |
| 审计不稳定 | 预检 PacSat、22 个 foundation 模块、Lean 版本、磁盘和限时。隔离源码根、olean 与日志。环境中断保留现场后同 SHA 重试，审计服务不可用时换独立审计者。结论冲突以可复现反例裁决，待定期间禁止签收。 |

## 6. 依赖、排序与工作量

| 阶段 | 依赖与并行窗口 | 熟悉项目的人月 |
| --- | --- | --- |
| P0 | 先锁协议，长跑与 P1 并行 | 0.5–1 |
| P1 | 规格冻结后启动，先验证进程内依赖 | 1–1.5 |
| P2 | 依赖 P1，先前沿再候选和恢复 | 2–3 |
| P3 | P0 后做 Python 分析，P2 后配对，可与 P4 并行 | 0.5–1 |
| P4 | P2 首批稳定 receipt 后按 4.1–4.7 推进，4.8 贯穿各分支 | 2.5–3.5 |
| P5 | P1 起做消费者，P4 后封包 | 1–1.25 |
| P6 | P0–P5 证据齐全后签收 | 0.5–0.75 |

合计 **8–12 人月**，含分散在各阶段的 30%–40% 差分、审计、消费者和性能工作。重新熟悉证明体系按 12–18 人月。建议搜索、证明、验证与发行三线推进，独立审计另排。仅 full L2 双后端按每例 1200 秒估算，串行上限约 226 小时，另排 L3、补测和审计机器时间。

## 7. 需要维护者决策

1. **P0 前确定基线权威版本。** 建议纳入 `4529a95`，归档原始重跑数据。缺失部分采用新协议同机补跑，单独标明来源。
2. **P1 前确定发行边界。** 建议 Linux x86-64、C++20、指定编译器与 libstdc++ ABI、显式链接第三方依赖。确认库外审计包能否继续使用 Python 驱动。若部署全链禁用 Python，需另估审计驱动替换与等价复审。
3. **P2 前确定验收资源。** 指定可承载 29 GB 峰值的机器、磁盘配额、并发窗口及证据保留期。确认 69 条 L3 的预算清单，长例加时须在两端测量前冻结并单列。
4. **P3 结束时裁决 radix4。** 建议原预算稳定闭合作为改回 pass 的条件。若两端都超时且无新回归，可保留已登记的 fail 和跟踪任务。若要求本期必须闭合，则单列优化工期，保持原预算不变。
5. **P6 前指定独立签收人。** 建议覆盖证明归属、公理与资源协议三个方面，预设备选审计者。不得用轮次数、模型多数票或环境豁免替代最终证据。

## 8. 维护者决定（已记录）

- **(2026-12-21) 开发阶段跳过全量重跑。** 不执行 P0 的原始重跑归档与 G1 的 339×2 后端全量重测量门槛，直接实现各「修改部分」（P1–P5 的库与移植改动）。G0 构建测试、G2 证明/契约、G3 独立对抗式审计仍保留。`radix4-area-high:po0` 维持已登记的 `fail`（P3 仍可分析，但不阻塞）。
- **(2026-12-21) 多线开发。** 使用子 worktree + opencode（模型 `arcas-da/deepseek-v4.1-flash`）并行推进首个里程碑波次。
