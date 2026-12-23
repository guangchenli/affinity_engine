# M5 C++ 搜索链第四轮独立审计

2026-12-24，审计对象为 main 与工作分支 guangchenli/m5-cpp-search-audit4 共同起点 `f48af9472eea2e0ced412b2f64c18f90b1d18242`，含 D12 `b2b22b4`。起始工作树干净。冻结目录与文件相对 4f06491 无差异。采用单作业、单线程预算，全程未改亲和性。复现目录 /tmp/m5audit4.IUCvqY。

**退回。** 公共 Engine 已拒绝第三轮的 cross，仍能把单比特成功提交给错误整字请求，或用矛盾的前沿误闭合单比特请求。独立 ae-carry 仍接纳 one0/one6 错配。D12 消元的 5040 个规则排列中有 720 个漏掉一步精确解。下文区分搜索筛查、证据身份和 Lean 审计。单核 Release 构建成功，CTest 10/10，冻结检查 27/27。只新增本文。

对照 [第一轮](M5-cpp-search-audit-report.md)、[第二轮](M5-cpp-search-audit2-report.md)、[第三轮](M5-cpp-search-audit3-report.md)（a91e370）和 [D9](M5-d9-fix-report.md)、[D10](M5-d10-fix-report.md)、[D11](M5-d11-fix-report.md)、[D12](M5-d12-fix-report.md)。重新提取旧报告中的脚本，自造图、前沿、候选、探针和搜索输出均在本轮重新生成，固定夹具直接取自仓库。行号对应被审 HEAD，C、T、P 分别指 cpp/src/、cpp/tools/、search/。

## 第三轮最小复现逐项裁决

| 项 | 独立结果 | 依据 |
|---|---|---|
| R1 未全过 | check 的 ok13 为 f739e153、closed=1，ok22 为 d4ae469e、closed=0。cross 请求 2×2、输入 1×3，报 different specification，无 search 目录。**独立 CLI onef0 仍返回 0**，详见下文。 | C/engine.cpp:57–104,181–190，C/run.cpp:70–71,101–111,160–168 |
| R2 原例通过 | b7 的 H1 两个精确例 scale 分别为 1、2。单规则 v8−v18 保留原行 {2:−1,6:−1,8:−2,14:2,16:1}、scale=1、零步、required={4,8}，Python 相同。check 的 v8−v20、v16−v20 两规则及追加 v16−v18 后均为第 0 条 +1、第 1 条 −1。deep 的双规则也为两步、空残差。 | C/search.cpp:484–606，C/search_groups.cpp:288–315，P/carry_edges.py:239–294 |
| R3 指定三例通过 | 正常 one6 为 0，PO 0、窗口 1。仅给 summary.output_index、product_bit 或 after[0][0] 加 2^32，各返回 3，integer out of range。仅建空输出目录，均无边索引、终端或改选的 PO/窗口。Python 用正常边索引对改列返回 2，明确为 counterexample_to_local_abstraction。改 product_bit 返回 2（无窗口内精确值），改 output_index 抛 IndexError 返回 1。另测 roster.width=2^32+1、项字面量=2^64+2 均为 3。 | C/run.cpp:109,123–127，C/search.cpp:25–35,80–104,895–904 |
| R4 原例通过 | early、late 分别轮询 1、2 次即 timeout，均未发边。lost2、lost3 分别轮询 2、3 次，均 timed_out=1、deadline during recovery。deep 取消和到期分别为 (cancelled,timed_out)=(1,0)、(0,1)。 | C/run.cpp:275–278,327–332,668–678,798–805 |
| R5 常用值通过 | record 透传真实 CaDiCaL。环境 123 且 --conflicts 0 时 repairs 一次、splice 两次、carry 和 Python 终端各两次都带 -c 123。A 的两个终端程序均返回 2。前端显式 17 优先，无环境的三次前端查询均无 -c。两个 CLI 对显式 −1 和 1junk 都返回 2，前端超大秒数 4294967297 返回 2，环境 abc 时前端返回 3。 | C/search.cpp:62–77，C/frontier.cpp:1192,1742，T/ae_frontier.cpp:106–111,141，T/ae_carry.cpp:85–86,110–127 |
| R6 通过 | h4 稀疏表 CLI 零轮返回 2，公共 Engine 零轮返回 closed=0，未建 terminal-attempts。相同表显式 1、4 轮均 closed=1。 | C/engine.cpp:215–220，C/run.cpp:631–635 |
| R7 通过 | rel 改为 false，打开 allow-relaxed-window、窗口 1、仅首遍，两端 attempts 均为空。C++ 整体未闭合返回 2，Python 只跑边返回 0。 | C/run.cpp:191–212,287–289，P/carry_edges.py:541–555 |
| R8 通过 | tie 两端均按空项、+v6 通过 cut 1 两条边，均选空项，终端成功。 | C/run.cpp:144–158,223–230,404–408,600–608，C/search.cpp:845–858 |
| R9 原例通过 | order、rare、missing 均返回 0，重做的六个文件逐份 cmp 一致。用 missing 复用 reporder 后返回 0，恢复数 0，affine-recover.jsonl 从两行变空，与旧库 cmp 返回 1。 | T/ae_frontier.cpp:289–314,341–357 |

## 发现与影响

### F1 · 高 · R1 独立 CLI 仍接纳同门不同输出的前沿

复现用第三轮 bound 的 one0、one6。两图的 PI 布局和门表完全相同，唯一门为 6=A∧B，输出分别是常零和 6。raw 与发现表用 one6，前沿先用 onef6 再换 onef0，均为 bit 0，均报 screened、rup_checked。正确组 source 和 raw_sha256 同为 e80d6420，错配组 source=e80d6420、raw_sha256=0518c304。Python check_terminal.py:19–21 对错配组断言失败，退出 1。这里 one6 的结果位本身正确，问题是同一回执出现两个不同的原图身份。

T/ae_carry.cpp:128–150 直接进入驱动。C/run.cpp:34–39,70–71 从摘要复制身份字段，101–108 只比较输入数和门前缀，162–168 只比 roster 和 raw。505,519–543 用真实输出和摘要身份共同写回执。应在共享入口按原图核验摘要的 original_sha256 及 raw_sha256，并在开始筛查前拒绝矛盾。

### F2 · 阻断 · 公共 Engine 把基规格一位成功记到错误整字请求

api 的 two 只有一个门 6=A∧B，两个输出依次为 6、0。用 ae-frontier 和 ae-discover 正常生成 PO 0、bit 0 的 1×1 输入包 po0，未改文件。请求是合法的完整 WordSpec，base 正是该规格，po_map 指定 **PO 1→bit 0、PO 0→bit 1**。P/word_spec.py 的严格加载和 require_full=True 校验均通过，claim 为 word。取 A=B=1，应输出低位 1、高位 0，实际两位均相反。公共 search 仍返回 **closed=1**。wordout 的 manifest 是整字 6174bf91，终端 df8a684c 只检查 PO 0、宽 1、orig 6，即只查了映射中不存在的 PO 0→bit 0。同一请求 emit_proof 明确拒绝 different specification。未生成错误 Lean 定理。

cpp/include/affinity_engine/types.hpp:48–55 接受 WordSpec，[M5 计划](M5-plan.md) 第 88、217 行要求区分请求，整字要求各位完成。C/spec.cpp:220–228,363–393 有 per_bit 且将 base 归一化到 0、0。C/engine.cpp:19–35,43–48,181–187 只把 base 交给新绑定检查，206–234 用一次单比特搜索结果提交整字身份，266–277 到 emit 才比整字摘要。应按 po_map 为每位单独绑定、筛查和汇总，未实现该路径时在搜索前显式拒绝。此处审计的是公共 Engine，不外推到独立的 word 工具。

### F3 · 阻断 · 单比特输入包内部矛盾仍可误闭合

同一 two，改请求为 bit 0 对 PO 1（恒零，A=B=1 即错）。完整 po0 包传该请求会拒绝 different specification，one6 配 one0 前沿的公共 otherraw 也拒绝 different AIG，均无提交。正确的 po1 包实际产生反例，closed=0。以下均用全新工作区。

| 复现 | 变动 | 观测 |
|---|---|---|
| changedpo | po1 仅把 summary 顶层 output_index 从 1 改成 0，保留内嵌 spec、input-spec、所有摘要和候选 | **closed=1**，manifest、终端均为请求 7bc879dd，但实际比较 PO 0、orig 6，rup_checked |
| gap | 第三轮 cross 的 in13 副本中把 summary.spec_sha256 设 null，移除 input-spec.json，保留内嵌 1×3 spec 和候选。请求原 2×2 | **closed=1**，manifest 为 d4ae469e，终端没有 spec_sha256。A=B=3 时请求位应为 1，输出却为 0 |
| swapout | 未编辑任何文件，1×3 前沿配同图 2×2 的发现目录，请求 1×3 | closed=1，manifest、前沿、终端为 f739e153，提交进去的 roster 为 d4ae469e。这里只证明接纳混合身份，1×3 位本身正确 |

C/engine.cpp:63–103 对缺失或 null 的摘要和缺失的规格文件跳过比较，只核候选 input_sha256。未核内嵌 spec、版本、候选规格以及独立的位号和 PO。C/run.cpp:123–127,421,445–448,505 直接按摘要顶层字段执行。C/engine.cpp:230–234 提交前未核实际筛查目标。对照 P/input_spec.py:760–798 的现代身份检查及 C/run_word.cpp:206–215。建议统一解析已复制的输入包，核对规范规格、版本、实际输出字面量和窗口，区分完整现代记录和真正的 legacy，提交前验证终端与请求相符。前两例需不一致的预制输入，和 F2 的完整输入包不同。

### F4 · 高 · D12 三角消元会因规则顺序漏掉一步精确解

gauss 沿用 H1，令 T=−v2−v6−v8+2v14，初始为 T−v8+v16。前三个输入、前四个门不变，再接六个 (4,2) 门，v8、v16、v18、v20、v22、v24、v26 全是同一个 AND。传实际图给 Rewriter，所有规则 leaves=[2,4]，均为局部真恒等式。按下列顺序构造七条规则。

1. v8−v18。
2. 对 k=18、20、22、24、26，依次加入 `2v_k−v_next−v16`，其中 next 是下一项，26 后回到 18。
3. 直接规则 v8−v16。

**实测回归。** 固定前六条的相对顺序，把直接规则依次插在索引 0 至 6。Python 的 recover_group_expression 和仅换用 a91e370 版 search.cpp 链接的对照全为 scale 1、仅直接规则 +1、required 为空。HEAD 在索引 0 至 5 返回同解，索引 6 返回 fit=0。进一步对 span 穷举 7! 种顺序，4320 个成功均经探针独立整数重放到 T，**720 次漏解恰好是直接规则在末位**。这组测试没有发现错误解，证明了组拟合的漏解，未证明默认提取器一定产生这组规则，也未推断一般 beam 回退必败。

C/search.cpp:493–567 以最小非零键为主元。消去一次后该键消失，参与相减的基向量没有更小的键，有限键集上严格前进，原来的往返循环已排除。但 513–542 按输入序保留首个有理基，直接规则最后进入时被当成线性相关而丢掉。前六条的唯一系数为 1 和 (16,8,4,2,1)/31，公分母 31。569–578 因超过 16 返回空，不尝试同空间内的整数解。C/search_groups.cpp:288–289 丢弃组，C/search_edges.cpp:281–305 转一般重写。建议保留备选表示，超限时至少先查直接规则并尝试有界替代解，仍做整数重放。把换序和分母阈值加入回归。

**残差也未完全等价。** perm 在上述初始行再加 −v18+v20，规则库只留直接规则。P/carry_edges.py:265–294 用一步 +1，仅留下 −v18+v20，C/search.cpp:544–553 在遇到无主元项时退回完整原行、零步。C/search_groups.cpp:301–315 会保留更多依赖。当前回退仍可检查，不能视作最小残差求解。另注意 516 行对每次非平凡 span 都遍历全库建基，未按注释所称局限于触及目标的规则。本轮未量化大库开销。

### F5 · 高 · R3 检查列号后仍会把过大字面量当成另一信号

other 在正常 onef6 只把 weighted-frontiers.after[0][1] 从 1 改为 4294967297。ae-carry 返回 0、rup_checked，回执 normalized_terms 和 pack_trace 含 4294967297，expected 却为 6。该图没有这个字面量。C/search.cpp:895–903 只检查 long long，C/run.cpp:452–470,485–506 用 long long 存入堆，调用 cpp/include/affinity_engine/detail/aig.hpp:14,50 的 unsigned Lit 接口时缩回 1。应在读入每个字面量时验证 AIG 类型上限与增强图范围，并区分合法常数。该例是异常输入被接受，未观察到正常生成的列错位。

### F6 · 中 · 最后一次终端调用超时仍提交

api 用真实 CaDiCaL，前置 sleep 0.3，公共 wall_seconds=0.1。po0（四轮预算）耗时 0.310 秒返回 closed=1，po1（零轮）耗时 0.307 秒返回 closed=0。两者均有 stage-manifest.json，均未返回 Stage::Timeout。slow 另用 1×14、总限 1 秒，仅终端查询延迟 1.2 秒。实际只有恢复后的 cut 14 触发一次延迟，1.411 秒后仍提交 closed=1，保留 recovery-1-terminal。C/engine.cpp:126–139,220–234 依赖 outcome 的标志。C/run.cpp:442–444 只在查询前检查，516 后成功可从 624–627 或 790–793 直接返回，零轮失败也绕开 798–805。R4 对已观察到的停止码确实生效，但没有覆盖最后一个工作单元完成后的截止时间。建议在查询返回及提交前复查取消和时限，并让外部查询的等待服从剩余总预算。

### F7 · 中 · R5 环境预算经 int 回绕，显式参数范围也不同

other 复用 bound 的 record。两个 CLI 均给 --conflicts 0，环境 4294967297 时前端传 -c 4294967297，carry 两次均传 **-c 1**，求解器日志实际限额分别为 2147483647 和 1。环境 4294967296 时前端照传，carry **完全没有 -c**。环境 −1、abc 两端均拒绝，返回 3。显式 2147483648 前端传给求解器并返回 0，carry 在解析时退出 2。显式 17 覆盖环境 123。两端都拒绝秒数 4294967297，前端对 --seconds -1 返回 2，carry 的 --seconds -1 仍进入两次查询后因 A 未闭合返回 2。

T/ae_carry.cpp:27–28,56–68,85–86,126–136 虽存 long long，却用 parse_int 并将 C/search.cpp:62–77 解析的环境值转为 int。对照 T/ae_frontier.cpp:79–88,106–111,141，C/frontier.cpp:1192,1742，C/search_edges.cpp:115–123。建议按求解器支持范围统一验证两种来源，越界明确报错，禁止回绕或静默取消限额。

### F8 · 中 · R8 终端已稳定，前驱并列在单作业下仍能漏闭合

pred13 用 12 个 PI 和恒假门 26=x∧¬x，v27=1，输出 0。A 固定 1，B 的低 12 位为 PI、最高位固定 1，结果 bit 13 恒为 0。cut 12 两个区间都用 +v27，offset 依次为 −2、−1，分别覆盖 [−1,0] 和 [0,1]，实际进位恒 0。cut 13 唯一 exact 为空项、offset 0。两端均通过这两个区间。

同表、jobs 1，Python 先选 −2，列 12 的常数 1 使整个区间落在 [0,1]，13 精确边及终端通过。C++ 先选 −1，区间加一后含 2，上界失败。**零轮时 C++ 返回 2、no_exact_carry_in_terminal_window**，只剩 cut 0，距离 13 不可选。四轮时第二次选 −2 后闭合。小对照 pred 在 cut 4→5 也选了不同前驱，两条边都失败，C++ 仍可从 cut 0 闭合。

C/run.cpp:296–318 遍历按 C/search.cpp:123–124 字符串键排序的 latest，−1 排在 −2 前。比较器未比较 offset，使用非稳定 sort，随后按 jobs 截断。P/carry_edges.py:541–562 使用插入序和稳定排序。建议遍历已有 state_order 并稳定排序。此例为手工合法候选，说明有限预算下的路径差异，未观察到同机随机性。

### F9 · 中 · 显式恢复库被发布为空，原地重跑还会清空输入

other 在临时副本 repeat 中把上次 order 的两行 affine-recover.jsonl 作为 --recover，输出仍选 repeat。返回 0、peel_recovered_identities=2、peel_applications=2，compressors.json 逐字节未变，**传给命令的规则文件被清零**。supp 改用独立输出 separate，仍为两次应用、source_rule 9 和 8，输出库仍为零行。再用 one6 和外部 splice 复用 repeat，根目录切到新图，但 candidates/results.json、splice/summary.json、repairs/summary.json 与旧 order 仍逐字节相同。

T/ae_frontier.cpp:289–293 只将外部规则插入 banks，305–314 仅自动恢复填写 recovered_rules，353–357 总是写后者。231–238,261–271 仅在自动路径发布三个子目录。应发布本次实际使用的恢复库，对同路径输入避免截断，并明确清理或分代发布未生成的子目录。C/search.cpp:880–892 普通边只读 affine 和 affine-four，本例证明输入损失和证据不全，未发现空库本身引起错误闭合。

## 更新的完整性矩阵

按单作业复核。动态结果只覆盖列出的样例，静态具备某个步骤不保证所有预算下均能找到相同解。

| 环节 | Python 默认依据 | C++ 位置及判断 |
|---|---|---|
| 1 入口与身份 | P/run_search.py:87–147，P/input_spec.py:760–798 | T/ae_frontier.cpp:205–278 可从 raw 自动起步。scripts/run_cpp.py:82–122 用固定记录，C/engine.cpp:151–220 仍需预制前沿和候选，入口约束不统一。 |
| 2 行几何、交换、符号与交叉项 | P/partial_product_model.py:8–107，P/booth_splice.py:41–99 | C/frontier.cpp:251–450,482–574 具备。b4 对照 560 组几何和 token，全过，含 signed、swap、扩展宽度和四种模型。 |
| 3 特征与选模 | P/booth_candidates.py:109–164,202–264 | C/frontier.cpp:1390–1681 有两批 384、triple、select、幅值、反相、twos、cross、支持集和锥、覆盖率排序。front/next 的 11 组候选、splice、repairs JSON 解析一致，五份前沿逐字节一致。 |
| 4 分组、删错、行选择 | P/booth_splice.py:138–165,202–307 | C/frontier.cpp:1683–1917 有按组长和键排序、模型剔错、拆分重排、方向和符号破平。rare 和 swap 一致。N11 独立诊断仍缺，见下文。 |
| 5 row_pairs | P/row_pairs.py:38–77,109–120 | C/frontier.cpp:1145–1326 扩图做两批 640 模拟，原图选 XOR，逐行筛查。pair 找到一项，missing 为零，强制 radix8 缺 8、找到并通过 6。 |
| 6 剥离和自动恢复 | P/column_peel.py:10–62,83–127，P/recover_compressors.py:48–120 | C/frontier.cpp:648–941,965–1116，T/ae_frontier.cpp:280–314。有局部真值检查、弱剥离时 simple 恢复再剥。假规则拒绝。reassoc 和 order 自动恢复 1、2 条。外部库落盘另见发现。 |
| 7 归一化、增强图 | P/sign_tail.py:29–91，P/run_raw_frontier.py:60–128 | C/frontier.cpp:575–646,1920–2055 具备常量、补边、NAF、signed C、模签名、重建模拟。b4 的 780 组归一化通过。 |
| 8 候选拟合和填空 | P/fit_sparse_carry_ranked.py:51–276，P/find_bracket.py:22–82，P/run_carry_discovery.py:49–165 | C/candidates.cpp:498–1019,1023–1285,1303–1561 有 prefix、常量、alias、局部 LP、OMP、整数拟合回填、mid/grid、adaptive/gap。b10 差分通过。迭代和节点上限不同于 Python 的时间上限，unsigned MAC 的区间表示有差异。 |
| 9 边、分组、停滞 | P/carry_edges.py:128–320,385–486,541–584 | C/search.cpp:298–606，C/search_groups.cpp:65–130,221–315，C/search_edges.cpp:164–383，C/run.cpp:270–364。有上下界、beam、组拟合和余因子。空 beam 不崩，求解无结论未接纳。span 与 Python 的目标不同。 |
| 10 延迟末边、早期终端、第二遍 | P/run_search.py:145–191 | **默认缺失**。C/run.cpp:281–283,557–563,614–629 首遍遍历全部 cut，手工 exclude 也会延续到恢复期。无早期终端的独立 300 秒上限和失败后解除延迟的第二遍。 |
| 11 endpoint 和近九列 tail | P/run_search.py:22–62,186–194，P/carry_refine.py:191–253 | C/run.cpp:366–389,565–612，C/search_refine.cpp:433–559。guard、递归、桥汇总具备。首遍 refine 要显式开，默认次数 5、beam 16，Python 主驱动次数 2、细化 beam 28。**缺九列内至多两个精确前驱的补边**。 |
| 12 四轮、extend、merge | P/carry_recovery.py:12–36,70–110 | C/run.cpp:238–264,631–698，C/search_recovery.cpp:31–91。有历史去重、累计编号、桥写回。round0/1/2/3/4/default 的 endpoint 次数依次为 0/2/3/4/5/5，默认与四轮相同。 |
| 13 refine、传播、放宽 | P/carry_recovery.py:90–118 | C/run.cpp:683–723，C/search_recovery.cpp:112–155。有短链优先、首次成功停、状态传播、最大锥单位项放宽。1×15 的普通区间和放宽项可共存，try0-14-15 通过。 |
| 14 探列、bracket、筛查、桥、再扩展 | P/carry_recovery.py:119–145 | C/run.cpp:725–782，C/search_recovery.cpp:94–110。先偶后奇，至多六列，pool 380、双零错误、offset 减一。1×14 实际走 0→4→14。缺逐轮 bracket 文件，拟合异常只记 stderr。 |
| 15 终端和历史 | P/check_terminal.py:19–96，P/carry_recovery.py:145–151 | C/search.cpp:845–867，C/run.cpp:391–555,614–651,784–809。宽度 13、至多三个精确候选、稳定同 cut 顺序、新键才重试，保留 recovery-1-terminal。身份与最后一次轮询需另看。 |
| 16 独立 terminal split | P/probe_terminal_split.py:24–69,157–229 | **未移植，非默认**。检索模块名并核对 P/run_search.py:152–210、P/carry_recovery.py:145–151 无此调用。C/search_edges.cpp:164–260 的边分裂未提供从已存终端 miter 按锥节省选 cut、拆 masked/active 和回放的功能。此项不单独阻断。 |

**默认调度的实测影响。** fullmac2 的 Python 步骤包含 terminal-early，从 cut 3、offset 3 已成功。C++ 同例走到 cut 4、offset 3。A 的 Python 实际跑 edges-final、endpoint、tail 和恢复，两端终端均在 1、0 得到反例。Python 在早期失败后仍可用 final_edges 以 beam 24 尝试近九列前驱，C++ 的 tail 只合并状态和桥。前者可能省掉昂贵末边，后者少了另一条补搜机会。两例显示调度差异，未据此断言真实正例必然丢失。

**N11 仍是低严重度诊断缺口。** P/booth_splice.py:279–289 在 splice 阶段独立模拟 640 次并写 top-mismatch.cnf、combined.aig。C/frontier.cpp:1907 将 640 固定写入摘要。1991–2025 的重建阶段另做 900 次模拟，检查阶段、对象和采样不同。swap 两份摘要均为 640、signs=[215,0]，只有 Python 目录含上述两个文件。建议只报告实际执行的检查，保留签名与重建的独立统计。

## 差分、重复性与 Lean 最低验收

b3 用四例固定前端记录，同表另跑 Python carry_edges 和 check_terminal。weighted-frontiers.json、row-aliases.json、augmented.aig、compressors.json、input-spec.json 四例各五份均逐字节一致。按各自的候选表穷举输入，exact 和 interval 两端约束违例均为零。前三例 roster 对照一致，末例 cut 3 的区间表示分别用 1−v92 和 1−v130。signed MAC 另跑两次，候选、edges、tail 和 terminal 与首次 cmp 一致。A 的新目录、空格目录和重跑也一致。只验证本机单作业重复性。

| 例 | 穷举数 | 双方通过边数 | 同表终端 cut | b5 新生成 Lean 的独立审计 |
|---|---:|---:|---|---|
| irr-simple-1x1-b0 | 4 | 0 | 0 | AffinityEngine.End2End.mult，10 项通过 |
| signed-mac-2x2-c2 | 64 | 6 | 4 | AffinityEngine.End2End.mac，34 项通过 |
| fixed-simple-4x3-a0-b5 | 64 | 7 | 5 | AffinityEngine.End2End.mult，31 项通过 |
| mac-u-2x3-c4 | 512 | 7 | 5、4、3 均反例 | 负例，PO 0 与 bit 5 在 257 组不等，首个输入字 5 |

b5 先构建并检查 foundation，三次 scripts/run_cpp.py 均退出 0。每次从固定 splice/repairs 重新运行 C++ 前沿、发现、搜索、生成，再由独立 ae-audit 编译审计。verify 逐份断言 audit/index.json 的 independently_audited 为 true、blocked 为假、axiom_violations 为空、每项 status=pass 且 returncode=0。signed MAC 的 End2End.lean 与 Python 文本差异为两处 F 和 AffinityEngine.FreshWord.F 的限定写法。**三例达到最低要求**。这不覆盖任意整字输入、异常包或所有恢复路线。

## 命令、结果与可执行附录

仓库根目录下依次运行下列 Bash 块，使用新临时目录。旧命令按同一 HEAD 报告中从 0 起的 Bash 块号提取，包含完整子命令和数据生成步骤。下面列出验收命令与结果，省去只读翻页、重复查看日志、等待和编辑本文的操作。构建、旧例、Lean 和扩展探针按顺序执行。直接调用按工具支持传 --jobs 1 和 --cpus 1，集成脚本沿用单核环境及仓库内置参数。最初会话的 Cpus_allowed_list 为 2，续跑结束检查为 0–15，未设置或收窄亲和性。结束时带 OMP_NUM_THREADS=1 的 nproc 为 1，普通 shell 为 16。因此单核指构建、测试、作业和数值库的并行预算，不能据此声称进程固定在同一个物理核。临时对照代码只在 D 中编译，未切换工作树。

| 命令或脚本 | 实测结果 |
|---|---|
| git、nproc、grep、CMake、CTest、freeze | 两个版本号一致，初始分支干净，冻结差异为空。初查允许列表为 2，续跑收尾时为 0–15。配置、构建、测试和 freeze 均 0，10/10、27/27。rg 检索 probe_terminal_split 无调用命中。 |
| b1、b2 | 块末均为 2。A 的前沿和发现通过，C++ 未闭合，Python 同表和全流程均拒绝。两端 cut 2 为宽 1。 |
| b3、b4 | 块末均 0。chain 三例 0，追加 unsigned MAC 的 run_cpp 返回 2，外层脚本返回 1。diff.py 0，结果见上。b4 几何、归一化及 token 均通过。 |
| b6、b7 | 均 0。beam 0 通过。H1 见 R2，H2 的无结论求解器未被误接纳，H3 合并顺序 2、0、3，保留桥 a。探列 7、9、11、13、15、4，放松 offset −1。5120 点 cmp 一致。 |
| b8、b9 | 块末均 0。假规则和非法 PO 各 3，旧脚本再读未生成文件报 FileNotFoundError，extra 单独确认 Python 同样拒绝假规则。非法 model、rank、两项发现参数均 2，空格目录 A 为 2，错误 SHA 依次 3、2、3。F0 两端 try0-2-3 通过，六个查询通过，guard 为 14 和 15。 |
| b10、b11 | 均 0。候选差分 PASS，三条链接可读。A 重跑、窗口 0、1 均未闭合。/bin/false 分裂根 zero、one、cover 为 0、1、0，失败证据 emit 为 2。36 列同 cut 的 mid 在 grid 前，超大系数和宽度报错。 |
| b12、b13 | 均 0。采样对照为 1024 点 offset 3 与旧顺序临时副本 1038 点 offset 1。no-cert 通过，常量、alias 路径有输出。A 真实上游记录仍拒绝，并列细化均过。 |
| a1 的 extra、front.py、next | a1 块末 0。same2、same3 先 0 再拒绝复用 3，新目录 clean 2。旧脚本对失败目录读路线触发 StopIteration。大系数、宽度、bracket-nodes 依次 1、2、1。非法自动 PO 两次 3，轮数 −1、1junk 各 2。w0、w1、wall 均 2，分别不发边、恢复发边、首遍发边。带空格正例 0。自动入口 11 对均 0，pair 重跑四文件 cmp 一致。 |
| a1 的 deep、rounds、finaltests | deep 编译与执行成功，正确目录拟合 cut 3 得 offset 1、双零错误，传文件报路径错误。1×14 和 1×15 的原始稀疏表均首轮闭合，追加表和 nodupe 也通过。强制停滞六次均 2。fullmac2 为 0，超大 PO、cut 各 3，后者无索引供 grep。空格目录终端 cmp 0。 |
| c1、c2、c4 | check、bound、tie、fault 均执行到末尾，子命令见 R1–R9。fault 在临时副本恢复期换入异规格 tail 或 endpoint，均报 stale evidence。移走拟合输入后 stderr 提示读取失败，返回 unclosed（C/run.cpp:740–752）。另有旧副作用，CLI 在输入表旁写 recovery-roster.json，跨输出目录会覆盖，见 C/run.cpp:634–635,716,774。 |
| b5、c3 | 均 0。c3 只调整断言读取位置，跳过已拒绝的 cross 和零轮不再生成的历史，Python 改读正常 one6 的边索引。三份 Lean 索引均通过。reassoc、order 与 Python 逐行解析相同，source_rule 为 [4]、[9,8]。pycol 和 clean3 均 2，clean3 与原 A 终端一致。 |
| add、supp、pred13、perm、finalchecks、slow | 均 0。子探针结果见 F2–F9、R3 和 R6。api 输出的拒绝是 Error 变体，不能用探针进程返回码代替。前一版消元对照仅替换 search.cpp，其余链接对象保持 HEAD。最后的 diff 因上述 Lean 名称限定差异返回 1。 |

### 单核环境、构建与旧例

```bash
git status -sb
git rev-parse HEAD main
git log -4 --oneline
git diff --exit-code 4f06491 -- schemas tests/schema/validator.py search/lean_build_graph.py
nproc
grep Cpus_allowed_list /proc/self/status
rg -n 'probe_terminal_split' search/*.py scripts/*.py cpp || true
export D=$(mktemp -d /tmp/m5audit4.XXXXXX)
python3 - <<'PY'
import os,re,pathlib
D=pathlib.Path(os.environ['D'])
for k,p in [('','b'),('2','a'),('3','c')]:
 for i,b in enumerate(re.findall(r'^\x60{3}bash\n(.*?)^\x60{3}$',open(f'docs/M5-cpp-search-audit{k}-report.md').read(),re.S|re.M)):
  (D/f'{p}{i}').write_text(b)
PY
sed "/export D=/c export D=$D" "$D/b0" | sed '/git status/,$d' > "$D/env"
echo 'unset AFFINITY_ENGINE_CONFLICTS; ulimit -c 0' >> "$D/env"
source "$D/env"
if ! test -e toolchain/.lake/build; then ln -s "$PAC_SAT_LEAN_DIR/.lake/build" toolchain/.lake/build; fi
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j1 >"$D/build.log" 2>&1
ctest --test-dir build -j1 --output-on-failure >"$D/ctest.log" 2>&1
python3 scripts/freeze_inputs.py --check --out "$D/frozen.json" >"$D/freeze.log" 2>&1
cat >"$D/replay" <<'END_A4'
source "$D/env"
sed -n '/^for i in 1 2 3/,$p' "$D/c0" | sed 's/13 4 5;/13 4;/' > "$D/old"
bash "$D/old"
for i in 1 2 4; do bash -x "$D/c$i" >"$D/lc$i" 2>&1; echo c$i=$?; done
bash -x "$D/b5" >"$D/l5" 2>&1; echo b5=$?
sed -e "s/,'cross'//" -e "s/,'engine0\/search'//" -e 's@column zcolumn@column zonef6@' "$D/c3" >"$D/newverify"
bash -x "$D/newverify";echo verify=$?
END_A4
bash "$D/replay" >"$D/status" 2>&1
cat "$D/status" "$D/verify.log"
nproc
env -u OMP_NUM_THREADS nproc
grep Cpus_allowed_list /proc/self/status
```

### 公共请求与求解器时限

```bash
cat >"$D/compile" <<'END_A4'
L=$M5_NUMERIC_SYSROOT/usr/lib/x86_64-linux-gnu
c++ -std=c++20 -Icpp/include "$D/$1.cpp" "${@:2}" build/cpp/libaffinity_engine.a -lgmpxx -lgmp -L"$L" -Wl,-rpath,"$L" -lhighs "$L/liblapacke.a" -lopenblas -o "$D/$1-bin"
END_A4
cat >"$D/api.cpp" <<'END_A4'
#include "affinity_engine/engine.hpp"
#include "affinity_engine/detail/io.hpp"
#include <iostream>
using namespace affinity_engine;
int main(int argc,char** argv){
 std::filesystem::path d=argv[1];
 RunConfig c;c.inputs=d/argv[2];c.workspace=d/argv[3];c.solver_path="/usr/bin/cadical";
 c.budget.recovery_rounds=std::stoi(argv[4]);
 if(argc>7){ c.solver_path=d/"delay"; c.budget.wall_seconds=0.1; }
 Request r{d/argv[5],detail::read_file(d/argv[6])};
 auto t=std::chrono::steady_clock::now();
 Engine e;auto z=e.search(r,c);
 std::cout<<argv[3]<<" "<<std::chrono::duration<double>(std::chrono::steady_clock::now()-t).count()<<"s ";
 if(auto err=std::get_if<Error>(&z)){std::cout<<err->reason<<" "<<err->diagnostic<<"\n";return 0;}
 auto s=std::get<SearchResult>(z);std::cout<<s.spec_sha256.substr(0,8)<<" closed="<<s.closed<<"\n";
 if(std::string(argv[3])=="wordout"){
  auto p=e.emit_proof(r,s.evidence_dir,c);
  if(auto err=std::get_if<Error>(&p))std::cout<<err->reason<<"\n";
 }
}
END_A4
cat >"$D/api" <<'END_A4'
set -e
bash "$D/compile" api
cd "$D"
printf 'aig 3 2 0 2 1\n6\n0\n\x02\x02' > two
printf '#!/bin/sh\nsleep 0.3\nexec /usr/bin/cadical "$@"\n' >delay
chmod +x delay
for i in 0 1; do
 "$B/ae-frontier" two --a-width 1 --b-width 1 --product-bit 0 --output-index "$i" --splice case/splice --out "po$i/frontier" --jobs 1 --cpus 1 >"po$i.log"
 "$B/ae-discover" two "po$i/frontier" --out "po$i/candidates" --jobs 1
done
cp -r po1 changed
cp -r in13 missingid
python3 - <<'PY'
import json,pathlib
P=pathlib.Path
def edit(name,**args):
 p=P(name)/'frontier/summary.json';j=json.loads(p.read_text());j.update(args);p.write_text(json.dumps(j))
edit('changed',output_index=0)
edit('missingid',spec_sha256=None)
P('missingid/frontier/input-spec.json').unlink()
base=json.load(open('po0/frontier/input-spec.json'))
w=dict(word_version=1,base=base,po_map=[dict(output_index=1,result_bit=0),dict(output_index=0,result_bit=1)])
P('word').write_text(json.dumps(w,sort_keys=True,separators=(',',':')))
PY
p=po1/frontier/input-spec.json
./api-bin . po0 wrongpo 0 two "$p"
./api-bin . po1 correctpo 0 two "$p"
./api-bin . changed changedpo 0 two "$p"
./api-bin . po0 wordout 0 two word
./api-bin . missingid gap 0 case/a.aig in22/frontier/input-spec.json
./api-bin . po0 slowok 4 two po0/frontier/input-spec.json slow
./api-bin . po1 slowbad 0 two "$p" slow
for i in 1 4;do ./api-bin . in14 eng$i "$i" wide/a.aig in14/frontier/input-spec.json;done
mkdir samegate
cp -r case/onef0 samegate/frontier
cp -r case/oner samegate/candidates
./api-bin . samegate otherraw 0 case/one6 case/onef6/input-spec.json
python3 - <<'PY'
import json,pathlib
for tag in 'wrongpo correctpo changedpo wordout gap slowok slowbad eng1 eng4 otherraw'.split():
 d=pathlib.Path(tag)/'search'
 if not (d/'stage-manifest.json').exists(): print(tag,'no commit');continue
 def get(f):return json.loads((d/f).read_text())
 t=get('terminal/result.json')
 print(tag,get('stage-manifest.json')['spec_sha256'][:8],str(t.get('spec_sha256'))[:8],[(a['output_index'],a['orig'],a['window_width'],a['status']) for a in t['attempts']])
PY
END_A4
cat >"$D/slow" <<'END_A4'
set -e
PYTHONPATH=search python3 - <<'PY'
from word_spec import load_word_spec
from pathlib import Path
import os
w=load_word_spec(Path(os.environ['D'])/'word').validate(pi_count=2,require_full=True)
print(w.claim(),w.word_sha256())
PY
sed 's/wall_seconds=0.1/wall_seconds=1.0/;s@d/"delay"@d/"delay2"@' "$D/api.cpp" >"$D/api2.cpp"
bash "$D/compile" api2
cd "$D"
cat >delay2 <<'SH'
#!/bin/sh
case "$*" in */terminal/candidate-*/mismatch.cnf*) echo "$@" >> "$D/deferred"; sleep 1.2;; esac
exec /usr/bin/cadical "$@"
SH
chmod +x delay2
./api2-bin . in14 slowrecover 1 wide/a.aig in14/frontier/input-spec.json slow
cat deferred
ls slowrecover/search/terminal-attempts
grep -E 'closed_by|"cut"' slowrecover/search/terminal/result.json
END_A4
```

### 分组精确解与全排列重放

```bash
cat >"$D/gauss.cpp" <<'END_A4'
#include "affinity_engine/detail/search.hpp"
#include <iostream>
using namespace affinity_engine::detail::search;
int main(){
 std::vector<Pair> g{{4,2},{6,2},{11,9},{13,4}};
 for(int i=0;i<6;i++)g.push_back({4,2});
 auto G=carry_groups(3,g,{1,0,0,{{8,-1}}},{2,0,0,{{14,-1}}}).at(0);
 Row init{{2,-1},{6,-1},{8,-2},{14,2},{16,1}};
 std::vector<Rule> r{{{{8,1},{18,-1}},{2,4}}};
 for(int k=18;k<=26;k+=2)r.push_back({{{k,2},{k==26?18:k+2,-1},{16,-1}},{2,4}});
 Rule direct{{{8,1},{16,-1}},{2,4}};
 for(int i=0;i<=6;i++){
  auto v=r;v.insert(v.begin()+i,direct);
  auto z=recover_group_expression(3,g,init,G,Rewriter(v,3,&g));
  std::cout<<"index="<<i<<" fit="<<bool(z);
  if(z){std::cout<<" scale="<<z->scale<<" req="<<z->required.size();for(auto [j,c]:z->steps)std::cout<<" "<<j<<":"<<c;}
  std::cout<<"\n";
 }
}
END_A4
cat >"$D/gauss.py" <<'END_A4'
from carry_edges import *
g=[(4,2),(6,2),(11,9),(13,4)]+[(4,2)]*6
G=next(carry_groups(3,g,Carry(1,0,0,((8,-1),)),Carry(2,0,0,((14,-1),))))
r=[[(8,1),(18,-1)]]+[[(k,2),(18 if k==26 else k+2,-1),(16,-1)] for k in range(18,27,2)]
for i in range(7):
 rows=r[:i]+[[(8,1),(16,-1)]]+r[i:]
 print(i,recover_group_expression(3,g,{2:-1,6:-1,8:-2,14:2,16:1},G,Rewriter([dict(row=v,leaves=[2,4]) for v in rows])))
END_A4
cat >"$D/perm" <<'END_A4'
set -e
sed '/ for(int i=0;i<=6;i++)/,$d' "$D/gauss.cpp" >"$D/perm.cpp"
cat >>"$D/perm.cpp" <<'CPP'
 Row target{{2,-1},{6,-1},{8,-1},{14,2}};
 r.push_back(direct);
 std::vector<int> p{0,1,2,3,4,5,6};
 int ok=0,miss=0,bad=0;
 do{
  std::vector<Rule> v;
  for(int j:p)v.push_back(r[j]);
  Rewriter rw(v,3,&g);auto z=rw.span(3,g,init,target);
  if(!z){miss++;if(p.back()!=6)bad++;continue;}
  Row check=init;for(auto& [l,c]:check)c*=z->scale;
  for(auto [j,m]:z->steps)for(auto [l,c]:v.at(j).row)check[l]+=m*c;
  for(auto [l,c]:target)check[l]-=c*z->scale;
  for(auto [l,c]:check)if(c!=0)bad++;
  if(z->rewritten!=target||z->scale!=1||p.back()==6)bad++;
  ok++;
 }while(std::next_permutation(p.begin(),p.end()));
 std::cout<<ok<<" "<<miss<<" "<<bad<<"\n";
 init[18]=-1;init[20]=1;
 auto z=Rewriter({direct},3,&g).span(3,g,init,target);
 std::cout<<"retained="<<(z->rewritten==init)<<" steps="<<z->steps.size()<<"\n";
}
CPP
bash "$D/compile" perm
"$D/perm-bin"
PYTHONPATH=search python3 - <<'PY'
from carry_edges import Rewriter
rw=Rewriter([dict(row=[(8,1),(16,-1)],leaves=[2,4])])
print(rw.span(3,[(4,2),(6,2),(11,9),(13,4)]+[(4,2)]*6,{2:-1,6:-1,8:-2,14:2,16:1,18:-1,20:1},{2:-1,6:-1,8:-1,14:2}))
PY
END_A4
```

### 字面量、预算、发布、前驱选择和交叉对照

```bash
cat >"$D/other" <<'END_A4'
cd "$D/case"
python3 - <<'PY'
import json,shutil
shutil.copytree('onef6','lit')
p='lit/weighted-frontiers.json'
j=json.load(open(p));print(j['after']);j['after'][0][1]+=2**32
json.dump(j,open(p,'w'))
PY
"$B/ae-carry" one6 --frontier lit --roster oner/candidate-roster.json --out zlit --solver /usr/bin/cadical --jobs 1; echo lit=$?
grep -E '429496|rup_checked|closed_by' zlit/terminal/result.json
f(){ "$B/ae-frontier" ../pair/a --input-spec ../pair/s --model simple --jobs 1 --cpus 1 --solver "$PWD/record" --out "f$1" "${@:2}" >"f$1.log";echo "f$1=$?"; }
c(){ "$B/ae-carry" a.aig --frontier f --roster r/candidate-roster.json --out "c$1" --jobs 1 --solver "$PWD/record" --recovery-rounds 0 "${@:2}";echo "c$1=$?"; }
for v in 4294967297 4294967296 -1 abc;do
 AFFINITY_ENGINE_CONFLICTS=$v f "env$v" --conflicts 0
 AFFINITY_ENGINE_CONFLICTS=$v c "env$v" --conflicts 0
done
AFFINITY_ENGINE_CONFLICTS=123 c override --conflicts 17
f big --conflicts 2147483648
c big --conflicts 2147483648
c sec --seconds 4294967297
c neg --seconds -1
grep -E '[fc](env|override|big|neg)' "$D/args"
cp -r ../order/cpp repeat
bank=repeat/affine-recover.jsonl
wc -l "$bank"
"$B/ae-frontier" ../order/a --input-spec ../order/s --model simple --solver /usr/bin/cadical --jobs 1 --cpus 1 --out repeat --recover "$bank" >repeat.log;echo rerun=$?
wc -l "$bank";grep -E 'peel_recovered|peel_applications' repeat/summary.json
cmp repeat/compressors.json ../order/cpp/compressors.json;echo cmp=$?
"$B/ae-frontier" one6 --a-width 1 --b-width 1 --product-bit 0 --splice splice --out repeat --jobs 1 --cpus 1 >repeat2.log;echo fixed=$?
for f in candidates/results.json splice/summary.json repairs/summary.json; do cmp "repeat/$f" "../order/cpp/$f";echo "$f=$?";done
END_A4
cat >"$D/pred" <<'END_A4'
set -e
cd "$D/case"
printf 'aig 7 6 0 1 1\n0\n\x0b\x01' > pred.aig
"$B/ae-frontier" pred.aig --a-width 1 --b-width 5 --product-bit 5 --splice splice --out predf --jobs 1 --cpus 1 >predf.log
python3 - <<'PY'
import hashlib,json
json.dump(dict(input_sha256=hashlib.sha256(open('pred.aig','rb').read()).hexdigest(),
 exact=[dict(cut=5,offset=0,terms=[])],
 interval=[dict(cut=4,offset=k,bracket_only=True,terms=[[15,1]]) for k in (-2,-1)]),open('predr','w'))
PY
"$B/ae-carry" pred.aig --frontier predf --roster predr --out predc --jobs 1 --solver /usr/bin/cadical --recovery-rounds 0
python3 "$S/carry_edges.py" pred.aig predf predr --out predp --jobs 1 --solver /usr/bin/cadical --extra-affine predf/affine-four.jsonl
python3 - <<'PY'
import json
for k in ['predc/edges','predp']:
 print(k,[(a['base']['offset'],a['target']['offset'],a['status'])for a in json.load(open(k+'/index.json'))['attempts']])
PY
END_A4
cat >"$D/supp" <<'END_A4'
set -e
bash -x "$D/pred"
cd "$D"
mkdir swapped
cp -r in13/frontier swapped/
cp -r in22/candidates swapped/
./api-bin . swapped swapout 0 case/a.aig in13/frontier/input-spec.json
python3 - <<'PY'
import json
for f in ['frontier/summary.json','candidates/candidate-roster.json','stage-manifest.json','terminal/result.json']:
 print(f,json.load(open('swapout/search/'+f))['spec_sha256'][:8])
PY
cd case
"$B/ae-frontier" ../order/a --input-spec ../order/s --model simple --solver /usr/bin/cadical --jobs 1 --cpus 1 --out separate --recover ../order/cpp/affine-recover.jsonl >separate.log
wc -l separate/affine-recover.jsonl
grep -E 'peel_recovered|peel_applications' separate/summary.json
cmp separate/compressors.json ../order/cpp/compressors.json
END_A4
cat >"$D/pred13" <<'END_A4'
set -e
cd "$D/case"
printf 'aig 13 12 0 1 1\n0\n\x17\x01' > p13.aig
python3 - <<'PY'
import hashlib,json
c=dict(kind='const',value=1)
def op(xs):return dict(bits=xs,width=len(xs),signed=False)
s=dict(a=op([c]),b=op([dict(kind='pi',index=i) for i in range(12)]+[c]),
 output_index=0,result_bit=13,result_width=14,semantics='mod',spec_version=1)
json.dump(s,open('s13','w'))
json.dump(dict(input_sha256=hashlib.sha256(open('p13.aig','rb').read()).hexdigest(),
 exact=[dict(cut=13,offset=0,terms=[])],
 interval=[dict(cut=12,offset=k,bracket_only=True,terms=[[27,1]]) for k in (-2,-1)]),open('r13','w'))
PY
"$B/ae-frontier" p13.aig --input-spec s13 --splice splice --out p13f --jobs 1 --cpus 1 >p13f.log
for n in 0 4; do
 "$B/ae-carry" p13.aig --frontier p13f --roster r13 --out p13c$n --jobs 1 --solver /usr/bin/cadical --recovery-rounds "$n" || echo rc=$?
done
python3 "$S/carry_edges.py" p13.aig p13f r13 --out p13p --jobs 1 --solver /usr/bin/cadical --extra-affine p13f/affine-four.jsonl
python3 "$S/check_terminal.py" p13.aig p13f p13p/index.json --out p13t --solver /usr/bin/cadical --checker "$S/screen_rup.py" || echo py=$?
python3 - <<'PY'
import json
for k in ['p13c0/edges','p13c4/edges','p13p']:
 print(k,[(a['base']['offset'],a['target']['offset'],a['status'])for a in json.load(open(k+'/index.json'))['attempts']])
for k in ['p13c0/terminal','p13c4/terminal','p13t']:print(k,json.load(open(k+'/result.json'))['closed_by_external_screen'])
PY
END_A4
cat >"$D/finalchecks" <<'END_A4'
cd "$D/case"
for name in product_bit output_index;do
 python3 "$S/check_terminal.py" one6 "$name" zonef6/edges/index.json --out "py$name" --solver /usr/bin/cadical --checker "$S/screen_rup.py"
 echo "$name=$?"
done
"$B/ae-frontier" ../pair/a --input-spec ../pair/s --model simple --jobs 1 --cpus 1 --solver "$PWD/record" --out negseconds --seconds -1;echo sec=$?
for f in zcolumn zproduct_bit zoutput_index;do test ! -f "$f/edges/index.json" && test ! -f "$f/terminal/result.json" || exit 1;done
test ! -e ../cross/search && test ! -e ../engine0/search/terminal-attempts || exit 1
python3 - <<'PY'
import json,pathlib
def read(p):return json.loads(pathlib.Path(p).read_text())
for p in ['zonef0','zonef6','zlit']:
 r=read(p+'/terminal/result.json'); a=r['attempts'][0]
 print(p,r['raw_sha256'][:8],a['source'][:8],a['orig'],a['output_index'],a['window_width'],a['normalized_terms'],a['status'])
for key in ('py','cpp'):
 d=pathlib.Path('../swap')/key/'splice'
 print(key,read(d/'summary.json')['reference_simulation'],[(d/p).exists() for p in ('combined.aig','top-mismatch.cnf')])
for key in ('pycand','cpp/candidates'):
 print(key,[(i['cut'],i['terms']) for i in read('../more/mac-u-2x3-c4/'+key+'/candidate-roster.json')['interval']])
PY
END_A4
cat >"$D/add" <<'END_A4'
set -e
bash "$D/compile" gauss
"$D/gauss-bin"
PYTHONPATH=search python3 "$D/gauss.py"
git show a91e370:cpp/src/search.cpp >"$D/prev.cpp"
bash "$D/compile" gauss "$D/prev.cpp"
"$D/gauss-bin"
bash -x "$D/api" >"$D/api.log" 2>&1
bash -x "$D/other" >"$D/other.log" 2>&1
END_A4
```

### 执行新增探针

```bash
bash -x "$D/add" >"$D/add.log" 2>&1; echo add=$?
bash -x "$D/supp" >"$D/supp.log" 2>&1; echo supp=$?
bash -x "$D/pred13" >"$D/pred13.log" 2>&1; echo pred13=$?
bash -x "$D/perm" >"$D/perm.log" 2>&1; echo perm=$?
bash -x "$D/finalchecks" >"$D/finalchecks.log" 2>&1; echo finalchecks=$?
bash -x "$D/slow" >"$D/slow.log" 2>&1; echo slow=$?
cat "$D"/{add,api,other,supp,pred13,perm,finalchecks,slow}.log
grep 'setting conflict' "$D/case"/{cenv4294967297/terminal/candidate-0,fenv4294967297/repairs/row0}/solver.log
diff -u "$D/chain/signed-mac-2x2-c2/"{pyproof,cpp/proof}/End2End.lean
```

## 总结与交付检查

**退回。** 优先修复 F2、F3 的错误闭合和 F1 的回执矛盾，按请求真正绑定每个结果位，再修复 F4、F5 的组漏解和字面量解码。将终端结束后的总预算、环境大整数、同分前驱和外部库原地重跑纳入回归。默认流程还须补上延迟末边、早期终端及近九列补边。N11 需据实报告，独立 terminal split 单列跟踪。

六个 Bash 块均通过 bash -n，14 份嵌入文件与实跑内容逐字节相同，重跑 CTest 仍为 10/10，冻结基线无差异，暂存区仅本报告，空白检查通过。最后一组命令用于交付，复现实验只需运行之前的代码块。

```bash
ctest --test-dir build -j1 --output-on-failure
git diff --exit-code HEAD -- schemas tests/schema/validator.py search/lean_build_graph.py
git add -- docs/M5-cpp-search-audit4-report.md
git diff --cached --check
git diff --cached --name-only
git commit -m "M5 CPP search audit 4: document false closures and order-dependent recovery"
git status -sb
```
