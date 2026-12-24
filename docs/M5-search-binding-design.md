# M5 设计决策：C++ 搜索的请求、前沿与闭合回执绑定

**决定让搜索从调用方的原始 AIG 和规格起步。** 每次调用在独占的新工作区生成前沿和候选，搜索内核只接收本次会话构造的只读对象。文件是这些对象的导出。外部预制包只能显式请求重生比对，通过后使用本次重生的对象。跨进程生成证明另走已提交证据的验证与重放入口，不能把旧状态导入新搜索。

这是针对 `dcfb572`（产品代码同 `4cee309`，含 D13）的**设计决定，尚未实现**。下文接口、版本、文件和测试均为拟议变更。这里的“签发”指返回 `SearchResult.closed=true`、对外报告 screened 或发布可作相同解释的搜索清单。仅表示指定请求通过搜索筛查。只有库外审计器能签发 `independently_audited=true`，其语义所有权沿用 [M5 审计绑定决定](M5-design-binding.md)。

| 决策 | 选定方案 | 签发前必须成立 |
| --- | --- | --- |
| 1. 来源 | 默认从原件生成，关闭裸目录消费入口 | 每个实际使用的对象都能追溯到本次请求快照。外部声明不能直接产生已筛状态 |
| 2. 身份与分派 | 一次解析为单比特、整字或条件请求，分别构造目标 | 端口、结果位、算术与请求种类唯一。父请求要求的子目标一项不少 |
| 3. 重建 | 外部前沿和初始候选按固定生成配置重生再比对。已提交证据按依赖重放 | 从规格行到实际列、从候选到已筛状态的每次转换有可复核依据 |
| 4. 闭合 | 只有从零状态可达的精确进位可以进入终端 | 回执能按同一状态键回溯，实际查询比较原始 PO 和本次前沿推导的结果位 |
| 5. 发布 | 运行内按内容寻址，依赖记录先写，清单最后原子提交 | 消费的字节、清单所列字节和已验证对象一致，模式、预算和运行归属一致 |
| 6. 验收 | 冻结反例和正对照，同时检查所有成功路径的共同条件 | 正例真实到达对应分支，反例在预期层失败，错误、取消和超时不能留下本次成功 |

## 为什么 D13 还不够

[第五轮 G1](M5-cpp-search-audit5-report.md) 的 `samecount` 给出了决定性反例。四个 PI、恒零输出、2×2 无符号乘法的 bit 3，在 A=B=3 时应为 1。把 `after` 末项 `[2,16,1]` 改成 `[1,16,1]`，四项都在图内和窗口内，项数、规格、raw 摘要均不变，权重和上限却从 9 降到 7。重新跑 `ae-discover`、用四轮恢复仍能闭合。此时 RUP 可以正确地证明新查询不可满足。给改过的表再算一次文件摘要，也只会记录这张错误的表。

| 所审版本与复现 | 已有修复及其边界 | 应消除的入口 |
| --- | --- | --- |
| [首轮](M5-cpp-search-audit-report.md) `4f06491` A、H5 | [D9](M5-d9-fix-report.md) 修复 width 往返和压缩步真值检查，[D10](M5-d10-fix-report.md) 接入自动前端与恢复 | 自产区间也曾被读成精确值。候选、已筛状态要用不同类型 |
| [第二轮](M5-cpp-search-audit2-report.md) `d9ab7fd` N1 | [D11](M5-d11-fix-report.md) 拒绝已有特定结果文件，校验部分合并索引 | 同一 raw 的 1×3 真桥能接到 2×2。恢复不能从目录发现状态 |
| [第三轮](M5-cpp-search-audit3-report.md) `a91e370` R1、R3、R9 | [D12](M5-d12-fix-report.md) 增加公共入口比对、范围检查和空库覆盖 | 新目录也会混用规格，检查后复制及不同解码器仍可改变实际输入 |
| [第四轮](M5-cpp-search-audit4-report.md) `f48af94` F1–F3、F9 | [D13](M5-d13-fix-report.md) 拒绝公共单比特入口的 word/picks，补 PO、候选和恢复库处理 | CLI 另选端口，原地清理会删掉尚未读取的 repairs |
| [第五轮](M5-cpp-search-audit5-report.md) `4cee309` G1–G3、G8 | 原 F1–F9 最小例通过，仍有换表、改列、伪 legacy、短数组崩溃与输入损失 | 去掉从摘要选择执行目标、从外部文件直接构造工作对象和原地更新三种权限 |

## 1. 可信边界与唯一入口

**选定方案。** 信任调用方明确指定的 raw、规格和运行策略所表达的意图，仍严格验证其格式与范围。信任受控安装中的生成算法、数值与图运算、筛查器、no-cert 模式的 SAT 裁决，以及运行期间受隔离的进程和私有目录。外部路径、文件名、包内哈希、状态字样、已存在的工作区和历史成功一律没有授权能力。包不能指定可执行程序、检查器、配置、预算或工作根。算法正确性须另以第 4、6 节检查。

| 调用 | 允许的数据流 | 失败与兼容边界 |
| --- | --- | --- |
| `Engine::search`、`prove_unaudited`、`ae-carry` | `Request + RunConfig → generate_frontier → discover → screen → commit`。CLI 显式传 RAW 和独立的 `--input-spec` | 取消 `inputs.empty() ? workspace : inputs` 及隐式目录探测。缺原件、裸 `--frontier/--roster`、旧 `inputs` 均给迁移错误 |
| `ae-frontier`、`ae-discover` | 同一库流水线停在前沿或发现阶段。前者也可用一组完整的显式宽度、位和 PO 参数构造 v1 请求，与规格文件二选一，不能从 splice 补规格 | 输出为独立检查点，不得报 screened。后者也必须拿到可信 raw 和规格，不能只传 RAW 和前沿目录 |
| 显式 `compare_prepared` / `--compare-prepared` | 对指定阶段的完整检查点执行第 3 节。discover 可比前沿，carry 可比前沿和初始 roster。成功后从本次对象继续 | 不支持旧包自动降级、只换一个文件、只给摘要或比对失败后静默继续。旧 `--splice/--repairs/--recover` 不再是生产输入 |
| `emit_proof`、`ae-emit prepare-lean`、显式重试 | 可信原始请求和上次成功返回的搜索引用，按第 5 节验证已提交证据，在新输出根生成 | 不接受仅有目录的成功声明。失败只影响新阶段，不能改写原搜索。未完成搜索重启时从原件再生成 |
| 固定上游实验、Python 交叉重放 | 保留独立的测试适配器，以可信测试向量固定某步输入，允许人工稀疏 roster，单独记录检查点结果 | 不安装测试入口，不发生产搜索引用。交叉生成的证明仍须由库外按原始请求独立审计 |

库内设 `BoundRequest`、`GeneratedFrontier`、`CandidateSet`、`ScreenedState`、`VerifiedSearch`，构造器仅向相应生成器或验证器开放。每次调用持有自己的会话，构造下游对象时核对会话、请求和直接父对象。内核不接收任意路径或可替换的 JSON。大对象允许流式读取私有快照，读到的内容必须与生成时保存的摘要一致。回调、重试、早期成功和辅助 CLI 没有第二条提交路径。

**威胁模型裁决。** 拒绝把混用或损坏输入整体划出范围。仅对自产包负责能省掉导入和重放开销，但保留裸目录入口会让 SDK 成功、独立 CLI 回执、no-cert 统计和恢复都依赖调用者正确配包。支持的每个入口均须安全拒绝不完整、语义不符、超限或无法重放的数据，包括同步改写清单的情形。若混入的字节与重生结果完全等同，无法凭内容区分其历史来源，也无需作此推断。搜索只使用自己生成的副本。允许显式拒绝整个不支持的格式，无需为任意旧文件恢复原意。调用方选错可信原件、安装或进程被控制、私有内存被改写、资源耗尽下保证完成、证明任意搜索策略都能找到解，均超出本决定的保证。代价是旧脚本迁移、额外 I/O 和部分合法历史包只能重新生成。

## 2. 从原件一次构造请求并分派

**请求身份。** 一次读取原始字节 B，解析为图 G。按 [InputSpec](../schemas/input-spec.schema.json)、[WordSpec](../search/word_spec.py)、[AssumedSpec](../search/assumed_spec.py) 的完整形状互斥解析，拒绝重复键、未知字段、错型、显式 null、混合或残缺变体。令 J 为 UTF-8、对象键排序、紧凑分隔、数组保序、整数精确十进制、无尾换行的规范 JSON，H 为完整小写十六进制 SHA-256。可信规格正文须与规范字节一致。文件适配器可按明确格式剥去单个行终止 LF，向审计器提供无 LF 的同一规范快照。文件原字节摘要另计，raw 永不重编码。

```text
raw_sha256 = H(B)
S          = J(完整规范请求规格)
request_id = H(J(["ae.search.request", 1, kind, raw_sha256, H(S)]))
kind       ∈ {"bit", "word", "assumed"}
```

单比特 H(S) 即 `spec_sha256`，整字为 `word_sha256`，条件为 `assumption_sha256`。后两者不借用 base 的摘要。模型策略、种子、预算、算法和生产者版本、证书模式另记为执行配置。它们影响见证选择，不改变请求。每次运行另分配唯一 `run_id`。同一请求重跑其身份相同，两个运行不能交换状态。

**向文件投影。** 单比特上下文独占 `(raw_sha256, spec_sha256, spec_version=1, k, o, orig)`。summary 必须带完整现代身份、内嵌 spec、位号、端口与实际原输出，`input-spec.json` 必须在场且正文相同。roster、边和终端回执及相应索引从上下文写身份三元组。表示原图的 `original_sha256`、`input_sha256`、终端 `source` 均须等于该子请求的 raw_sha256。其他重复值逐项核对。无法携带身份的表和叶（如 weighted-frontiers）由第 5 节的依赖记录绑定。读者先重算上下文，再核全部投影，执行参数不从投影取值。

**可独立重算的向量。** 取 [1×1 夹具](../tests/fixtures/m5i/irr-simple-1x1-b0/input-spec.json) 与 [原图](../examples/unsigned_irregular_shape/simple-1x1.aig)，对下行内容本身取 H，期望 `152573cf8bdda49b11a277895aaac86816a800cb23bf174308abdf488480d071`。

```json
["ae.search.request",1,"bit","e80d6420bea09e36b01cce640c605156a732af5eb63eccc97993669a0f77d06b","df8a684cc36699dce3353334ac058eead436c5b813c833fc13989e1ee07bebc3"]
```

**入口分派先于查包、创建输出或派发任务。** 公共 API、CLI、混合驱动、no-cert、resume 和 emit 共用此规则。首个绑定版本只向生产搜索开放无条件单比特。未实现对应分派时一律 `Stage::Request`，即使另有可闭合的 base 包。后续按下表逐类开放，不能只去掉 D13 的拒绝。

| 种类 | 从可信输入推导 | 成功的必要条件 |
| --- | --- | --- |
| 单比特 | `W=result_width, k=result_bit, o=output_index, orig=G.outputs[o], w=k+1`。结果是按各自 signed 标志解释操作数后 `(A*B+C) mod 2^W` 的第 k 位，缺 C 加零 | `0≤k<W, 0≤o<O`。固定、重排、复用的 PI 按位表解释。整个调用只使用此 k、o、orig 和窗口 w，允许 o≠k |
| 整字 | WordSpec v1 的 base 位号和端口为规范占位 0。按 result_bit 严格递增的非空 `po_map` 调 `per_bit(k)`，生成各自含 o、k 的单比特请求。父清单逐项绑定 `(k,o,child_request_id,child_stage_digest)` | 位和 PO 各自唯一且在界内，结果与映射一一对应，所有请求位均 screened，统一模型和 swap。覆盖 0..W−1 才可称 full，partial 仅 `conjunction`。允许 PO 重排。缺位、跳过、失败或单个 base 成功均不能替代父结论 |
| 条件单比特 | 从原始 G、base 与非空 picks 得到物理 PI 赋值，按操作数名、位、值规范排序。拒绝重复位置、非 PI、冲突赋值。重建保持原门前缀的 cofactor 及按 picks 固定的规格，重算 raw 和 cofactor 摘要，与 AssumedSpec 中的声明全等后计算父身份 | 子搜索绑定 cofactor 图和规格。父级另按 PI 顺序重建 good、两端 PO 和 `good ∧ (origPO ⊕ cofPO)`，验证 transfer 及 good 下算术替换。只有子筛查时保留 `conditional_frontend_only`，父级不闭合。内部 SAT 分裂不提供此 transfer |

禁止条件整字、`--fixed` 与 `--assume` 组合、跨模型聚合。单比特 v3 的 `mult/mac` 不能签发 `multAssuming/macAssuming`、`word/wordMac` 或部分合取。即使逐位审计全通过，也须另有对应的总命题审计。搜索按可安全表示和配置的资源限额处理宽度，不能把审计 v3 的 1..128 位限制误用于所有搜索，例如 W=129、k=128 不能截断。超过审计能力时显式报告不支持该证明接口。

**统一解码。** 只接受二进制组合 AIGER，核对头、零扩展属性、M=I+A、完整输出表、差分解码与拓扑。规格版本 1、mod、正宽度、位数、布尔 signed、常量 0/1 和 PI 范围在生成前验证。JSON 与 CLI 先限制字节、深度、数字位数、数组尺寸，再按类型精确解析。整数经 GMP 或等价的有界精确转换，先检查数学范围及最终存储类型再转换，禁止通过浮点、`get_si` 截断或默认值修正。先核二元组、三元组长度再索引。维度乘积、列累加、移位、重数展开、解压大小和门追加均有溢出与配额检查。

区分 PI 序号、PO 序号、结果位、列、节点、AIG literal、仿射键及 DIMACS 变量。图上 literal 必须适合 Lit 且 `0≤l<2*(I+A+1)`，A 取所属图的门数。常量 0、1 和反相合法。仿射行只在常量键允许 −1，其余按该行格式检查正偶 literal、键类型及图界。不能把 −1 转成无符号数。所有入口，包括不调求解器的分支，先解析并校验最终配置。SDK 的 conflicts=0 表示无限额，CLI 的 0 按环境解析，无覆盖时为 0。有效值须在 0..INT_MAX，拒绝负数、溢出、尾随垃圾和非有限时间。

## 3. 生成与消费分离

**选定方案。** 将重生再比对（regenerate-and-compare）放在标准检查点的导入边界。正常路径从快照生成一次，边生成边检验下述不变量，保留实际选择和可重放的见证。跨信任边界分两种情形。声称“这是标准生成器的前沿或候选”必须重生比对。声称“这是上次成功搜索所用的证据”必须有上次的可信引用并逐步重放。后者只需要验证那条推导，无需重新发现同一组启发式选择。

### 3.1 前沿必须绑定到算术

设 F 是增强图，`val_F(l,i)` 是赋值 i 下带极性的信号值，`m=2^(k+1)`。前沿签发给发现阶段前须建立

```text
T(i) = Σ[(c,l,n) in after] n * 2^c * val_F(l,i)
对每个 i，T(i) mod m = (A(i) * B(i) + C(i)) mod m
```

右边取自请求。此处不要求原 PO 正确，错误电路也应能生成正确的参考前沿并在终端失败。建立等式的依据是下列可重放的构造及其受信算术实现。

1. 从 G、规格和本次模型策略生成特征、方向、行几何、参考位和符号修正，包含 swap、signed cross、math sign、常量行。对每个采用的 splice/repair 从实际门和参考位重新构造等价查询，核验覆盖的槽位及分组根。原图选 wire/XOR，参考门不能冒充物理候选。未验证的别名不得替换参考值。保存成功分组的图、根、CNF、裁决及证书模式所需的叶。不能信任外部 `exact_RUP` 字符串。
2. 从 raw、repair 图、自动恢复库依次构造 peel 规则表，记录分段长度和位置编号。对恢复规则先检查键、边界叶和实际锥，再用局部真值表核对。重建初始 token 多重集，逐步验证 source_rule、方向、列、可消费重数和 `Σconsumed = sum + 2*Σcarry_terms`，仅在窗口顶允许丢进位，丢弃前仍验关系。任何一步失败均拒绝。
3. 压缩后加入有符号或无符号 C 得到文件中的 `before`，再做补边、常量折叠和 NAF 归一化得到 `after`。核对模签名及**实际生成的两张完整表**，要求 width=w、每行恰三项、`0≤c<w`、正重数、literal 属于 F。模签名只能检查这一步，不能让同时被改的 before/after 自证来源。保留合法反相、新门、顺序和重数。
4. 重建堆、ripple、参考位和异或根，F 保持 PI 数及全部 raw 门前缀，输出依次为 `orig, reference, orig XOR reference`。核对整图、`row-aliases.json`、`arithmetic-rows.json`、`compressors.json`、规格副本、summary 和所有库。进位和 emit 只共用按 [AFFINE_BANKS](../search/run_raw_frontier.py) 排列的 `affine.jsonl`、`affine-four.jsonl` 两份聚合库，每份先 raw 后增强。禁止 glob 再并入 repair、recover 或 aug 组件。规则号必须连同表摘要使用。

这里仍信任参考行构造正确实现规格。现有 [make_frontier](../cpp/src/frontier.cpp) 的 900 次模拟适合作诊断，无法证明全称等式。独立 640 次检查未执行就不能在新记录中报告已执行。小图用独立枚举检查上式，大图以变换重放为搜索依据，交付仍要求审计端固定语义下的证明。复跑同一个错误生成器无法排除共同实现错误。

### 3.2 候选只允许提出假设

从上述 F 与实际 `after` 产生样本、池、拟合任务、精确及区间候选。每项带来源任务、实际参数和样本摘要。按 [P2.1](M5-plan.md) 从快照重建样本并用整数复算。[make_points](../search/carry_sampling.py) 在 `2+2*n≥dim` 时整批随机，训练与验证分开。局部 LP 的两批随机向量后只追加一次特殊向量。结构零复算严格前缀界，样本 exact 要求零误差，bracket 要求独立训练和压力集均零误差，入表下界为拟合 offset 减一，恰好减一次。恢复的 relax 另由已记录的 exact 和被移除的单位项推导。不得从标志直接取得放宽资格。

候选 cut 为 1..k，k=0 允许空表。terms 每项恰为合法信号和精确整数系数，拒绝重复键覆盖，按规范顺序形成状态。exact 生成宽 0，interval 生成宽 1，`bracket_only` 必须与类别一致。已筛状态强制有显式 width∈{0,1}，不能调用带缺省值的候选解码器。候选中的额外 width、冲突标志、错误状态、漏任务及伪造的样本统计均拒绝。候选即使通过全部样本也没有可达资格。

### 3.3 比较协议和成本

| 边界 | 必做的验证 | 通过后可用什么 |
| --- | --- | --- |
| 同次调用 | 只读类型、同一会话和父摘要，执行 3.1、3.2 和第 4 节，落盘后按生成时的预期回读 | 本次生成对象，禁止从导出目录重选输入 |
| 外部标准检查点 | 仅支持同版、同构建与相同有效生成参数。按第 5 节检查包内闭包，仅把清单当作待核对数据，不需要旧 SearchRef。独立从 B、S 和调用方配置重新跑自动前端，含分组筛查和恢复。若声称含候选，再从**新前沿**完整重跑 discovery，包括重试和 gap | 全等时使用新对象。旧 run_id 只记比对来源，不转移。不能从外来 splice 起步，也不能只在传入的 after 上重跑发现 |
| 跨进程 emit | 先验可信引用、完整快照及证书模式。按已绑定的模型与见证重新构造参考行、重放分组、压缩和归一化，对照前沿。逐项复算候选样本和恢复转换，重放所有被用来登记可达性的边、桥及终端叶 | 新构造的 `VerifiedSearch`，只能用于该请求的生成。无需重新求 LP/MILP 的最优解或重跑搜索调度。不能声称重新发现了同一 roster |
| 无可信引用的历史结果 | 禁止直接恢复和发证明。可用原件重新跑搜索。测试工具可对指定见证做逐步重放 | 旧成功、已筛列表、求解器日志和索引均不生效 |

**逐项的含义。** 同一清单内先按原文件长度和 H 严格核对，改一个空格也使旧引用失效。独立生成之间比较的是版本固定的内容。raw、规范规格、规范 AIG 编码按字节比。JSON 按完整有类型的树比，JSONL 逐行比，忽略对象键顺序和排版，保留数组、规则行、任务顺序、数值类型、重数、空集与缺席之别。核对整个角色集合，含空恢复库、候选 `status_by_job`、每条 exact/interval 的 cut、offset、terms、方法、来源及资格。不能只比条数、集合或截取 `plan_sig`。每包独立验证含 run_id 的依赖图，跨运行按角色和序号对应父子关系，不直接比较运行号、对象 ID 和清单摘要。耗时、日志与机器路径单列为诊断，不参与跨运行比较，不得供算法读取。查询图、节点清单、根和 CNF 逐项重建，LRAT 可有不同证明，均须对各自重建的 CNF 真正重放。

未知版本、未知执行字段、额外/遗漏记录或任何差异拒绝本次导入，报告首个不同的阶段、角色、记录位置和预期/实际值或摘要。合法重生也可能因 SAT 超时、浮点并列或数值库版本而不同。此时报告不能复现，不能据此判电路错误。跨后端差分比较可验证关系、目标和闭合结果，不能把同构建导入的全等条件扩展到 Python。例如 [第五轮差分](M5-cpp-search-audit5-report.md) 的 `mac-u-2x3-c4` 两个区间表达式 `1−v92` 和 `1−v130` 均通过枚举。

**可行性与取舍。**

- [ae_frontier.cpp](../cpp/tools/ae_frontier.cpp) 已串起 `booth_candidates_results`、`booth_splice`、`row_pairs`、`recover_compressors`、`run_peel`、`make_frontier` 和仿射提取。[candidates.cpp](../cpp/src/candidates.cpp) 已有 `run_carry_discovery`、`fit_sparse_carry_ranked`、`find_bracket`。可把 CLI 编排下移，改为从同一上下文取图和参数。现有函数仍会读目录、创建链接、分批覆写 roster，须先分离计算与导出。重放端需要补全分组证据、候选任务记录和独立的变换检查器。
- [cpp/CMakeLists.txt](../cpp/CMakeLists.txt) 已编入前沿、仿射、候选和 SHA-256，链接 GMP、Eigen、LAPACKE/OpenBLAS、HiGHS。固定构建、数值库、线程、随机引擎、种子、容差、迭代/节点上限、SAT 冲突上限和稳定排序。当前 [run_solver](../cpp/src/search_edges.cpp) 仍用外部 CaDiCaL、bash 和 zstd，已有 C++ RUP 检查。过渡期使用受控工具，P5 独立交付须接进程内 CaDiCaL 和 libzstd，验证中断与压缩失败处理。无需把 Python、Lean 或审计包链接进搜索。
- [ae-audit](../audit/src/audit.cpp) 的 `check_raw_semantics` 以穷举或 miter 核原 PO 对规格，v3 核交付命题。两者都不推导搜索选用的前沿或 roster。沿用其请求编码约定和反例，维持实现与安装独立。直接把整图等价求解设为常规搜索前置条件会重复目标求解，且无法解释错误回执归属。
- [Python 前沿](../search/run_raw_frontier.py)、[压缩重放](../search/peel_miter.py)、[发现](../search/run_carry_discovery.py)、[路由](../search/receipt_route.py) 可作差分参照。Python 发现也读给定前沿并继承摘要，使用墙钟限额。[冻结 reader](../tests/schema/validator.py) 可核结构、行几何、映射与局部根，不能证明 after 来源或候选正确。均不作生产授权。
- 设前沿、拟合、筛查各耗时 F、C、E，读取和哈希 B 字节需 O(B)。逐字段检查便宜，但无法区分 `samecount`。首次自动搜索约 F+C+E 加检查与 I/O。对已有包严格比对仍需 F+C，若上下游各跑一次，总计约 2(F+C)+E。故推荐一次调用串联，拆分 CLI 主要用于检查点。跨进程重放需要读盘、确定性构造、样本复算和证明检查，省去再次拟合与发现，不能承诺固定加速比。[P3 单核 Python 记录](M5-P3-radix4-area-high-budget.md) 中前沿约 2 秒，候选触及 800 秒保护，不能外推为 C++ 耗时。验收以同机单核、相同预算分别测量生成、比对和重放耗时，记录峰值 RSS、磁盘、SAT 次数及首个分歧。按批释放数值矩阵、流式比较大对象，不同时保留两套拟合工作区。

## 4. 只有可重放的路径能闭合

**选定方案。** 在同一请求、运行、前沿和有序规则表下，状态键为 `(cut,width,offset,terms)`。令 q 为低于 cut 的列权重和除以 2^cut 向下取整，L 为 offset 加 terms 的值。已筛状态断言 `L ≤ q ≤ L+width`。唯一公认起点是 `(0,0,0,())`。下列检查同时用于首次、早期、恢复终端和重开验证。

1. **边。** 只从已筛源 a 出发，要求 `a<b≤k`。令 `D=2^(b−a)`，U 为第 a 至 b−1 列相对 a 的加权和，`T=L_a+U−D*L_b`。分别验证 `0≤T` 和 `T<(width_b+1)*D−width_a`，两侧全过才能登记 b。因为 `q_b=floor((q_a+U)/D)`，代入源区间上下界即得目标区间。规则编号、阈值、正缩放、系数与残差用精确整数重放，组拟合失败可退回一般重写，不能略过未消项。
2. **细化。** endpoint/guard 逐支检查前驱约束、蕴含、修正与覆盖，局部成立的等式不得无条件使用。内部 cofactor split 验证切点节点号、zero、one、cover 三根和三个子结果。扩表或更新索引时写新版本，已提交的各代只读。状态仅由通过验证的边或桥加入，`verified_up_to_screen_only` 是导出视图。禁止 `seed_maps`、refine 或 merge 仅凭磁盘列表恢复可达性。
3. **终端。** 只取宽 0 且 `0≤k−cut<13` 的状态，按 cut 降序稳定取至多三个。对 cut=a，从本次 after 重算 `L_a + Σ[c≥a] n*val_F(l)*2^(c−a)` 在 `k−a+1` 位窗口的打包过程，核对常量、terms、pack_trace、word 和最高位 expected。必须有 `orig=G.outputs[o]`，实际根为 `orig XOR expected`。由精确进位及第 3 节同余可知 expected 正是规格第 k 位。原始 PO 必须从 G 读，不能改读 F 的第 o 个输出。
4. **查询叶。** 从所验算式重建查询图、前缀、自由 cut、活节点、根和 DIMACS。literal l 对应变量 `(l>>1)+1`，奇数取负，首子句固定变量 1 为假，末子句断言根。逐子句比对。纯算术界直接复验。其余在证书模式须对实际 CNF 回放文本 LRAT 的 RUP 子集直至空子句，核对编号、删除、提示和解压完整性。no-cert 仅接受本次求解器的 UNSAT。以阶段 `cert_mode=none` 和无证书筛查状态记录，导出 F2 终端叶用 `unchecked`。现有 `run_solver` 在 no-cert 下也返回 `rup_checked`，须拆分内部裁决，不能以该字符串判断证书模式。SAT 只否决当前抽象或触发细化，无结论、超时或检查失败不能作成功叶。
5. **回溯。** 取首个真正通过的终端，按 [P4.8](M5-plan.md) 对同目标直接边取首次成功，再按 tail 索引顺序应用补边和 endpoint 覆盖。逐步核对被选父回执及其叶，cut 严格下降直至零。索引、回执、实际执行与回溯链必须一致。断链、环、重名或错代均禁止签发。搜索与 emit 共用该逻辑，修改 [C++ read_route](../cpp/src/emit.cpp) 对直接边后写覆盖的行为。证书路径另用冻结 `receipt_route.py` 交叉回溯。

**保持搜索顺序。** 绑定改动不能用哈希或目录枚举顺序重排搜索。[carry_edges.py](../search/carry_edges.py) 的目标按 `(cut,width,offset,terms)` 排，前驱按 `(无group, b−a+3*width_a, width_a, −a, terms_a)` 稳定排，同键继承插入序，取前 jobs，先试首项，失败才试余项，按优先级提交。按 [run_search.py](../search/run_search.py) 首遍延迟末边，早期 terminal 成功仍生成 tail 索引，局部超时或未闭合再解禁末边、细化并从近九列至多两个精确前驱以 beam 24 补边。默认四轮恢复，仅新增窗口内精确键时重试。第五轮指出的调度缺项、G4 漏解和 G5 排序回归须另验，来源绑定本身不能补齐这些分支。

## 5. 按运行发布，按依赖验证

**签发凭据。** 采用调用方持有的内容摘要，不引入发行私钥。生成进程通过本次 API 返回值或受控子进程成功输出交给调用方 `SearchRef = (request_id, run_id, stage_digest, evidence_dir)`。目录只是定位信息，预期摘要与运行号保存在包外可信记录。本版不做数字签名。SHA-256 绑定字节，只有来自受信调用的预期摘要才能标识上次交付。若跨组织传递且没有可信记录，不能凭包内自报摘要恢复。需要离线来源认证时另行设计受信公钥、签名和撤销协议，签名也不能取代语义重放。

| 层 | 写入和验证规则 |
| --- | --- |
| 对象 | `blob_id=H(实际文件字节)`，运行内按摘要索引不可变内容。每项记录唯一相对路径、角色、长度、blob_id。F2 固定路径写出相同字节，必须回读核对。相同字节可以共享内容，不能互换角色 |
| `dependencies.json` | 记录版本、运行、请求、配置摘要和按拓扑排列的对象。按下式计算对象 ID。规格和 raw 是根，前沿依赖图、行和规则，候选依赖前沿，恢复代依赖上一代及触发回执，边依赖源状态、目标提案、规则和两侧叶，终端依赖精确状态及查询叶，索引最后引用这些回执。查询由源状态与目标提案产生，不反向引用裁决 |
| `stage-manifest.json` | 绑定阶段、版本、run_id、请求种类及身份、完整规格引用、实际参数与预算、生产者/构建、证书模式、结论、选中路由、依赖记录及全部 payload 的相对路径、长度和 H。对 `frontier`、`discovery`、`search`、`proof` 分别规定必需角色。空集显式表示，不能省掉必需文件。清单不含自身，`stage_digest=H(实际规范清单字节)` |
| `run-manifest.json` | 只引用本次各已提交阶段的清单摘要及明确的外部父 SearchRef，逐阶段验请求、模式和依赖。重试证明记新的 run_id 和原搜索引用，不能将当前工作区碰巧存在的 search 拼入。审计清单由库外独立产生，单独核验 |

```text
object_id = H(J(["ae.search.object", 1, run_id, request_id, config_id,
                 role, ordinal, [[relpath, length, blob_id], ...], [parent_id, ...]]))
```

同一角色按实际产生次序从 0 编号，文件按路径排序，父节点按角色契约和引用顺序排列。一个对象可对应多份文件。例如边的两个界引用各自的查询叶，互换两叶即使文件集合不变也必须失败。

每个检查点自包含。frontier 包含请求快照和第 3.1 节全部对象，discovery 再含任务与 roster，search 再含各代扩表、索引、回执和叶。proof 引用已验 search 摘要并自带全部源码和外部数据。用 `config_id=H(J(有效配置))` 固定已解析参数，时长以整数时间单位编码。实际选出的模型、swap 和行选择记录在前沿对象中，所有依赖它的对象继承该选择。清单与依赖记录只允许规定的字段和类型，文件表按相对路径排序。跨运行比较时以独立配置重建，不让外部清单扩大执行预算。

**发布事务。**

1. 解析所有输入及输出位置，拒绝输入与输出同源、祖先/后代重叠、目录穿越、绝对成员路径、重名、软硬链接别名和特殊文件。按目录句柄限制解析，读取一次形成私有只读快照，后续不再打开外部路径。`candidate-input` 使用对象引用或普通快照，取消绝对符号链接。恢复扩表、分组、叶、历史索引和解压临时文件全部在本次工作区。
2. 新运行原子独占创建目录，已有 `--out` 直接拒绝，不清空、不覆盖、不自动 reopen。仅同一会话可在自己的根下继续建阶段。按最终位置规划相对引用，临时树放同一文件系统。Lean 的 `include_str` 及 build-manifest 必须指向最终文件，不能嵌入临时路径。生成时登记预期文件和摘要，写完后核对实际集合、每个文件及依赖。禁止通过事后扫描目录为任意现存文件补签。先写数据和依赖，最后写清单，检查写入、关闭和同步结果，再以禁止覆盖的原子改名提交阶段，按需同步父目录。失败只清理自有临时树，旧结果保持原字节。
3. `steady_clock` 绝对截止时间覆盖快照、生成、比对、所有查询与重试、重放、写盘和提交前检查。`prove_unaudited` 共用一次预算。局部限额与剩余取小，冲突上限独立，保留亚秒精度。最后一次写入及校验后、提交点前再检查取消与时间，不得从成功分支提前返回。以最终原子发布为提交点，已开始的系统调用无法保证硬实时返回。只有提交确认成功才交付引用，异常或发布结果不确定时不得认领新成功。
4. 正常耗尽策略可提交 `unclosed` 诊断，不能 emit。请求非法、包不符、工具失败、超时、取消分别返回结构化错误，含阶段、原因码、对象路径，不得折成普通未闭合。CLI 按阶段报告状态，carry 仅 screened 退出 0，未闭合保留退出 2，输入/工具错误、超时和取消另给明确原因。旧输出或 stdout 单独出现均不计本次成功。

**消费事务。** 从可信原件新算 request_id，按 SearchRef 打开快照。校验清单摘要、版本、阶段、运行、完整身份、配置和证书模式，再按角色检查目录与清单双向全等、长度及全部摘要。独立推导每个角色应有的父关系，重算 ID，拒绝悬空、循环、错代、缺叶、重用别的根和未声明输入。不能只遍历清单自报的 files。按第 3、4 节从快照重放，核对 F2 所有重复身份及路由后才交给 emitter。emit 对照实际搜索模式和本次配置，`none`、未闭合、部分提交或伪造的 `rup_checked` 均拒绝。解压及生成不能修改证据。已提交搜索保留给新进程重试。`prove_unaudited` 在搜索提交时即向宿主交付 SearchRef，后续生成失败也要在错误结果中带回该引用。若进程崩溃且调用方未保存引用，则重新搜索。

**下游能兜住什么。** 在 [审计绑定](M5-design-binding.md) 的前提下，调用方将同一可信 raw 和规范规格独立交给 v3 审计器，实际入口必须证明该 `AEAudit.Claim R`，并通过独立原图检查、类型与公理检查。错误单比特结论不能仅靠自洽回执获签。若外层把包内规格同时当成可信请求，可能审计了另一个真命题。即使请求正确，真实命题也不能证明搜索记录的历史归属。no-cert、提前返回的 API 结果、资源消耗、旧文件损失、条件和整字总命题均不受此单比特关卡保护。五轮未观察到错误 Lean 定理获签，三个 Lean 正例也不能替搜索签收。

## 6. 冻结语料与验收矩阵

以 `dcfb572` 中五份报告的复现脚本和 `tests/fixtures/m5i/` 为来源，以下为首版语料的固定用例与判据。实施第一步将构造脚本、原始请求、配置、逐项变异、预期失败阶段及正对照按 ID 固化到独立测试目录并锁摘要，禁止依赖历史 `/tmp`。只冻结必要的上游向量和判据，实际证据每次从新目录生成。后续反例追加版本，保留旧 ID 与基准。**本轮只定设计，尚未生成或执行这套新语料。**

每个适用例同时走公共 SDK 与薄 CLI，覆盖首次、恢复、no-cert、LRAT 与新进程 emit。分三层注入。旧命令验证入口已关闭，合法新检查点做单文件破坏，再同步重算所有包内摘要和依赖制造自洽伪包。最后一种应能到达重生比对层。重放器测试另由测试夹具提供重算后的预期摘要，确保不会因外层拒绝而跳过内层验证。任何拒绝均核对具体原因、无本次成功提交、旧输入与他人结果逐字节未变。崩溃、无关参数错误、超时或零发现不算通过。

| 组与来源 | 必过正对照 | 变异与预期裁决 |
| --- | --- | --- |
| 自产正确性，首轮 A | 同一四 PI 恒零 raw，1×3 bit 3 闭合，2×2 bit 3 正常生成后未闭合 | 2×2 的 cut 2 宽 1 不能进终端。固定 A 表只试 1、0，均为反例。已筛状态丢 width 或断链在重放时拒绝 |
| A 身份，F3、G3 | 1×1 的规范原件、完整身份与第 2 节向量 | `omit/nov/v64/wrongorig/gap/legacy`，删或置空 spec_sha256、spec_version，版本 `2^64+1`，删规格副本、矛盾内嵌规格或改 orig。逐个独立变异，身份层拒绝，无 legacy 回退 |
| B 跨包，R1、F1/F3、G1 | `ok13/ok22` 分别闭合和未闭合，one6 配自己的前沿通过 | `cross/swapout/one0↔one6` 在请求或父依赖检查拒绝。`mixed/mixed1/samecount/rebind` 即使重新发现并重算清单仍因前沿重建不符拒绝，零轮、四轮均测 |
| C 结构与数值，M3、N5/N8、R3、F5、G1/G3 | 常量、反相、F 内新增 literal、合法负系数、仿射常量键 −1 | 列、literal、cut、width、k、o 加 `2^32`，重数 `2^64+1`、项键 `2^64+2`、负列、图外值、短行、错型、重复键、截断 delta。解码时拒绝，不窄化、不越界、不发求解任务 |
| D 跨运行，N1、R9、F9、G8 | 同请求两个新根，order 产生两条恢复规则，missing 的新库为空。只读重开原搜索可再生成 | `same2/same3`、旧 endpoint/tail/index、旧库、相同请求不同运行、复用输出自己的 splice/repairs/recover、链接、同根争用。拒绝旧状态或重叠路径，争用时仅一方可写，不能删除输入 |
| E 规则和候选，H5、G8 | reassoc、order 真值表通过，合法非紧凑 JSON 在独立结构比对时等价，原件字节不动 | 伪造 sum/carry（含 drop_carry）、`widebank` 的 −1 加 `2^32`、调换规则行、改 alias、terms、offset、宽度、cut、插入合法但非自产候选。分别命中类型、重生或变换重放层。仅重新排版也不能沿用旧摘要 |
| F 目标，F2/F3、G2 | two 的输出为 AND、0。PO0→bit0 通过，PO1→bit0 得反例。后续整字正例含 PO 重排及 partial | `changedpo` 改摘要 1→0 在两个入口均拒绝。`wordout` 交换映射绝不能用 base 通过。未开放时拒请求，开放后逐位失败。另测少位、重复、异模型和 partial 冒充 full |
| 条件，P4.8 | 开放后复跑 `m4-signed-assumed-2x2-c2`，独立检查子请求及 transfer | 篡改 picks、good 链、cofactor 或用内部 split 冒充 transfer，拒绝父闭合。仅 cofactor 的 no-cert 只报前端状态 |
| 样本与差分，M1、N4、N10 | 255/256 PI 各 512 点全随机。pair 选 XOR，missing 无物理候选。四个 M5I 夹具分别枚举 4、64、64、512 组输入 | 训练冒充验证、只改压力结果、重复减一、合成参考自选均不得通过。前三个正例为 1×1、signed MAC、fixed，`mac-u-2x3-c4` 的 PO0 对 bit 5 有 257/512 组不符，必须未闭合 |
| 查询和证明 | 四种精确/区间边，纯算术、F0 六个 guard 查询、分裂三叶，k=63 时 cut 51 可用、50 不可、62 窗口为 2 | T 取 −1、0、上界减一、上界，分别拒、过、过、拒。翻转有效增强 literal、只改根/CNF/节点、调包 LRAT、删除后引用、漏 cover、未证 guard、假 no-cert 升级。重放或 emit 必拒 |
| 清单与故障，F6/F7、G6/G7 | 冲突预算环境 123、显式 17 及 SDK 0 分别生效。1.8 秒容纳 1.2 秒查询。证明中断后原搜索可读 | 缺文件或额外文件、改依赖并自算摘要、验证后换源、磁盘满、最后写回延迟、取消、争用，检查快照一致或拒绝。剩 5 秒时 600 秒保护不得重置截止，超界预算在固定记录路径也拒绝 |
| 顺序与完整性，H1、N2/N3、R2/R8、F4/F8、G4/G5 | 固定稀疏表 1×14 第一轮走 0→4→14，1×15 放宽后闭合。`pred13/order5` 单作业零轮分别先选 −2、−1，`tie` 保序 | 反转模拟完成序仍选相同前驱。保留 7! 已通过排列，另按 G4 用 `D=v8−v16` 验 `[17D,D]` 仍可选第二条，`chain8` 与 `detour` 检查两步解和整数残差。漏解、调度缺项单列，不用拒绝外部表掩盖回归 |

**收敛标准。** 语料全过是必要条件。另检查生产调用图中每条成功路径都经过唯一签发函数，所有证据读取点只接受本次对象或已验证快照。对每个角色自动做删除、替换、跨请求换父、改内容并重写摘要，加入小图穷举、AIGER/JSON/CNF/LRAT 模糊测试及 ASan/UBSan。新发现只要能突破上述边界仍阻断。非默认 `probe_terminal_split.py` 单列，不能用它替代默认调度验收。冻结用例不免除 G3 独立审计。

## 实施范围与迁移顺序

| 受影响文件 | 必须完成的改动 |
| --- | --- |
| [types.hpp](../cpp/include/affinity_engine/types.hpp)、[engine.hpp](../cpp/include/affinity_engine/engine.hpp)、[engine.cpp](../cpp/src/engine.cpp)、[detail/run.hpp](../cpp/include/affinity_engine/detail/run.hpp) | 加统一分派、SearchRef、明确结果和配置。撤掉先取 `base_input_spec`、再 `check_request_inputs`、最后 `copy_tree` 的授权路径。实际传递 model、jobs、证书模式、预算与取消 |
| [spec.cpp](../cpp/src/spec.cpp)、[json.cpp](../cpp/src/json.cpp)、[aig.cpp](../cpp/src/aig.cpp)、拟新增 `cpp/src/search_binding.cpp` 及内部头 | 严格快照解析、身份算法、类型与资源限界、对象归属及重放。所有旧路径共用一套边界转换 |
| [ae_frontier.cpp](../cpp/tools/ae_frontier.cpp)、[ae_discover.cpp](../cpp/tools/ae_discover.cpp)、[ae_carry.cpp](../cpp/tools/ae_carry.cpp)、[frontier.cpp](../cpp/src/frontier.cpp)、[affine.cpp](../cpp/src/affine.cpp)、[candidates.cpp](../cpp/src/candidates.cpp) | 抽取完整自动生成编排，记录行、规则、样本、拟合及恢复依据。关闭裸文件注入、目录清理和链接导入 |
| [run.cpp](../cpp/src/run.cpp)、[search.cpp](../cpp/src/search.cpp)、[search_edges.cpp](../cpp/src/search_edges.cpp)、[search_groups.cpp](../cpp/src/search_groups.cpp)、[search_refine.cpp](../cpp/src/search_refine.cpp)、[search_recovery.cpp](../cpp/src/search_recovery.cpp) | 移除 `identity_of(summary)` 和从磁盘导入未验证状态的路径。实现可达性、统一调度、精确重放、模式与截止时间检查 |
| [workspace.hpp](../cpp/include/affinity_engine/detail/workspace.hpp)、[workspace.cpp](../cpp/src/workspace.cpp)、[io.cpp](../cpp/src/io.cpp)、[sha256.cpp](../cpp/src/sha256.cpp) | 升级 StageWriter、verify_stage、publish_run_manifest。由预期对象验证实际集合，增量摘要、无覆盖提交与只读重开，取消先删再替换 |
| [ae_emit.cpp](../cpp/tools/ae_emit.cpp)、[emit.cpp](../cpp/src/emit.cpp)、[emit_math.cpp](../cpp/src/emit_math.cpp)、[emit_word.cpp](../cpp/src/emit_word.cpp)、[run_word.cpp](../cpp/src/run_word.cpp)、[ae_run.cpp](../cpp/tools/ae_run.cpp) | 以 VerifiedSearch 驱动路由和生成。去掉从 summary 恢复规格及原地解压。SDK 的 `generate_proof_source` 目前只到 `WeightedChain.retained`，接入完整 v3 End2End。混合 word 驱动逐位迁移，单列条件和聚合审计 |
| [顶层 CMake](../CMakeLists.txt)、[cpp/CMakeLists.txt](../cpp/CMakeLists.txt)、[version.hpp](../cpp/include/affinity_engine/version.hpp)、[宿主示例](../cpp/examples/engine_consumer.cpp)、[P5 迁移说明](M5-P5-migration-recovery.md)、[运行依赖](M5-P5-runtime-dependencies.md) | 同步 SDK 版本、依赖导出、示例、工具参数和重开协议。安装消费者重新编译 |
| [C++ 测试](../cpp/tests/)、[公共接口测试](../tests/schema/test_cpp_engine_p5.py)、[run 测试](../tests/schema/test_cpp_run.py)、[run_cpp.py](../scripts/run_cpp.py)、[链差分](../scripts/m5_i_chain_diff.py)、[候选差分](../scripts/m5_g_candidate_diff.py)、[交叉回放](../scripts/m5_p4_cross_replay.py)、[安装测试](../scripts/m5_i_clean_env.sh) | 固化矩阵，分开固定输入和真实自动入口。脚本不再用同一 out 兼作输入，可信规格单独传给审计器。新测试放在冻结集合以外 |

**版本与兼容边界。** 拟将 SDK 0.1.0 升至 0.2.0，显式声明此次源码与 ABI 变化，同步调整 CMake 的 SameMajorVersion 兼容策略。保留三项公共操作名。移除 `RunConfig.inputs` 和覆盖式 `recover`，改用显式比对选项与 SearchRef。搜索结果返回请求种类、结论、模式和引用，emit 用引用替换裸证据路径。旧参数不能被静默忽略。旧版脚本只保留在隔离的基线环境。

- 新增 `search_binding_version=1` 和 `dependencies_version=1`，SDK 的 stage/run 清单从无显式版本升级为 `manifest_version=2`。未知、缺失或混合版本拒绝。生产者版本不能代替格式版本。旧证据不能靠补字段、重算包内摘要或复制到新目录升级。重新生成，旧只读 reader 仍可做历史对照。
- 保留 [F2 冻结](M4-F2-freeze.md) 的 27 项、16 类 payload、InputSpec v1、WordSpec v1 及现有 AssumedSpec 规范字节。附加绑定全在独立清单与依赖记录，不向冻结 payload 添加字段。仅兼容读取工具识别 `legacy_unsigned_summary` 和 `legacy_receipt_without_identity`，两者都不能授权新搜索。保留 `schemas/`、`tests/schema/validator.py`、`search/lean_build_graph.py`、Python 参考实现、原 golden、catalog 和 M4 两份基线不变。
- 审计端 [statement-schema.json](../audit/statement-schema.json) 与单比特 `proof_interface_version=3`、公理策略、审计索引和库外阶段清单维持原契约。搜索清单升级不修改 Lean 请求名或扩大审计范围。条件和整字总命题另议版本。

**迁移顺序与交付门**

1. 锁定上表语料、原失败和正对照。先接共同请求解析、能力分派、精确解码及新工作区，关闭无可信规格的旧成功入口。重生或重放未接通的入口显式拒绝。
2. 把前沿、发现编排迁入库，用单次自动生成打通单比特。先跑 1×1、恒零 A、two，再跑 signed MAC、fixed、四模型及 swap。并行度固定为一。固定记录与自动生成分别出报告。
3. 接入可达状态、恢复代、查询叶、终端和唯一提交点，补齐预算、前驱、默认末边与 tail 调度。完成同版检查点重生比对、可信引用重开与 emit，逐项撤掉旧路径。验证证明失败后新进程可重试。
4. 在逐位和 transfer 条件分别齐全后开放 word、assumed。按 [P4.8](M5-plan.md) 对 `irr-simple-1x1-b0`、`bridge-radix8-area-high-b63`、`m4-signed-assumed-2x2-c2`、`word-u-2x2-c3-order` 跑四种搜索/生成组合共 16 次。测试适配器不能给 Python 旧包签发生产引用。缺总命题验证时标未完成。
5. 按 [M5 计划 §4、§8](M5-plan.md) 复跑 G0、G2、G3，F2 27/27 和 `AE_F2_REPLAY=1`、安装隔离、故障矩阵及三例真实 Lean 审计，重新锁定最终实现与安装包并独立复审。开发期沿用跳过 P0 全量归档和 G1 双后端全量重测的决定，不改 `radix4-area-high:po0` 的 fail。单核，构建和 CTest 用 `-j1`，支持的驱动用 `--jobs 1 --cpus 1`，数值库和 Lean 单线程，不改 CPU 亲和性。
