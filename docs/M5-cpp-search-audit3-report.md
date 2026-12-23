# M5 C++ 搜索链第三轮独立审计

**退回。** 原 same2、same3 已拒绝复用，但全新工作区的公共 Engine 仍可将 1×3 的成功挂在错误的 2×2 请求下，见 R1。D11 确实恢复了两条停滞后的闭合路线和原图 XOR 配对。组消元、进位侧数值解码与恢复期超时仍有可复现问题，默认末边与 tail 调度也未补齐。三例 Lean 独立审计均通过。

2026-12-23，所审 HEAD 与本地 main 同为 `a91e370f256a4b47059313a13613297be8f4e62f`，含 D11 `25a03f8`。工作分支 `guangchenli/m5-cpp-search-audit3`，开始时工作树干净。行号指所审版本。C、T、P 分别表示 `cpp/src/`、`cpp/tools/`、`search/`。对照 [首轮](M5-cpp-search-audit-report.md)、[第二轮](M5-cpp-search-audit2-report.md)（`d9ab7fd`）及 [D9](M5-d9-fix-report.md)、[D10](M5-d10-fix-report.md)、[D11](M5-d11-fix-report.md) 报告。只提交本文。

单核 Release 配置、构建均退出 0，CTest 10/10，F2 27/27。系统 nproc=1，Cpus_allowed_list=2，全程未改亲和性。临时目录 `/tmp/m5a3.gKZhSx`。指定冻结文件相对 `4f06491` 无差异。

## 本轮新发现

### R1 · 阻断 · 公共搜索可把另一规格的成功记到当前请求

`check` 只用同一份四输入恒零 AIG、两份由 ae-frontier 生成的 InputSpec、各自重新 ae-discover 的完整候选表和三个新建工作区。没有编辑记录，没有继承旧索引。位号均为 3。1×3 的最大积是 7，2×2 则在 A=B=3 时得到 9，最高位必须为 1。

| Engine::search 调用 | 请求规格 | 预制输入 | 返回与提交的 spec SHA 前缀 | terminal 的 spec SHA 前缀 | closed |
|---|---|---|---|---|---|
| ok13 | 1×3 | 1×3 | f739e153 | f739e153 | true |
| ok22 | 2×2 | 2×2 | d4ae469e | d4ae469e | false |
| cross | 2×2 | 1×3 | d4ae469e | f739e153 | **true** |

cross 的搜索回执为 rup_checked，`search/stage-manifest.json` 与其中的 frontier、edges、terminal 规格相互矛盾。用同一请求调 `emit_proof` 被明确拒绝，原因是规格不同。本例证明搜索误闭合，未产生错误 Lean 定理。

**根因**。C/engine.cpp:84–102 计算请求身份，104–137 独立复制预制输入，147–150 直接用请求身份提交结果。C/run.cpp:34–39,70–101 从摘要取身份，101–123 只要求门前缀一致及 PO 在范围内，146–151 只核对 roster.input_sha256 与 raw。D11 的 625–629 用前沿身份校验恢复索引，没有请求规格可供比对，首次终端成功还会在 589–592 直接返回。C/engine.cpp:182–194 到 emit 才核对请求。此问题跨越旧入口与 D11 的校验边界，不能归因于已修复的目录复用。

**独立 CLI 对照**。bound 的 one0、one6 只有输出不同，分别为常零和 A∧B。使用 one6 的 raw 与发现表、one0 的前沿，ae-carry 仍返回 0，回执 source=e80d6420、raw_sha256=0518c304。P/check_terminal.py:19–21 在同样输入断言失败。此例 one6 本身正确，暴露的是回执身份矛盾。另用 fault 在恢复期换入真实异规格索引，tail 与 endpoint 两次均触发 stale evidence，证实 D11 的局部检查生效。

**建议**。搜索开始前将请求规范化后与前沿 input-spec、summary、候选表的身份交叉核对，同时校验实际 raw 摘要和位选择。提交前核对 manifest 与搜索回执。保留新目录、跨规格、同门不同 PO 三类回归。

### R2 · 高 · 新消元可循环，加入一条真规则反而丢失精确解

首轮附录 C 原样重跑，单规则 v8−v18 时 Python 返回原行、零步、required={4,8}，上轮 C++ 也保留残差，本轮变成 fit 3 0。再用 check 在原图尾部追加同一个 (4,2) AND，使 v8、v16、v18、v20 等值。传实际图给 Rewriter 做局部校验。只用 v8−v20、v16−v20 时两端均有 +1、−1 精确解。再加 v16−v18 后 Python 仍是同一解，C++ 返回空。

C/search.cpp:480–529 每步选最高节点，按新项数和引入节点号选规则。消 16 时优先引入 18，消 18 时唯一选择又引回 16。没有去重、锁定主元或尝试下一规则，直到超过 20000 步放弃。487–489 的单调性注释已与实现相反。C/search_groups.cpp:288–289 丢掉组，C/search_edges.cpp:283–305 退回一般重写。P/carry_edges.py:239–294 先解全局 L1，再尝试最小残差。影响组搜索完整性及耗时，未据此推断错误筛过。应保留可复核的残差回退，并让精确求解能离开循环。

### R3 · 高 · carry 读取前沿仍会把大整数当作另一列或端口

bound 对正确 1×1 bit 0 前沿做三份独立临时副本，各仅将 summary.output_index、summary.product_bit 或 weighted-frontiers.after[0][0] 增加 2^32。三次 ae-carry 均退出 0，仍为 PO 0、窗口宽度 1。第三份原本的 (0,1,1) 常数应已移到窗口外，Python 用同一表和边索引返回反例、退出 2。正常原件返回 0。另改 roster.width=4294967297、项字面量=2^64+2 均返回 3，说明修复限于部分解码器。

C/run.cpp:120–123 和 C/search.cpp:855–861 仍直接 get_si 再转 int，绕过 C/search.cpp:22–34 的检查。C/search.cpp:831–837 读规则也沿用 get_si。应在每个输入边界检查目标类型、图范围和规格一致性。本例使用异常前沿，未发现正常生成器写出这些数值。

### R4 · 中 · 恢复期已收到超时仍能继续，末轮可丢标记

check 的 early、late 使用 A 的 rel 表，max-window 1。初始终端落盘后，第一次轮询即到期则无恢复边，第二次到期仍筛了一条边，到第三次才返回 timeout。更小的退出反例 lost2、lost3 只保留 rounds 的 exact 14=+v34，初始 interval 为空，恢复 1 轮、细化 0 次。从扩表出现 relaxed_from_exact 起计数，remaining_seconds 从第 2 次起恒为 0 时返回 deadline during recovery，从第 3 次起恒为 0 时却返回 **timed_out=0、unclosed**。后者确有三次回调，且写出了 screened 的 0→14 单位区间。

C/run.cpp:245–247 处理两种停止码，296 在真正发边前只认 1。晚到的 2 因而被消耗，682–690 在状态已变时略过下一轮询，749–767 无新增精确键且已到末轮，直接退出。C/engine.cpp:139–148 用该标记决定丢弃还是提交。应统一所有轮询点的返回处理，补齐末次工作后检查。原 deep 中取消和超时仍通过。

### R5 · 中 · 两个 CLI 的冲突预算不一致

bound 用 next 的透明 record 记录真实 CaDiCaL 参数。环境 AFFINITY_ENGINE_CONFLICTS=123 且 --conflicts 0 时，前端 splice、repairs 正确带 -c 123，显式 17 优先。环境 abc 时前端退出 3。相同环境 123 下，ae-carry 的两次 terminal 查询均无 -c，Python check_terminal 两次都有 -c 123。两端都因 A 的反例退出 2。另外 ae-frontier 接受 --conflicts -1，未设环境时实际无 -c 并返回 0。两端均拒绝 1junk，ae-carry 也拒绝 −1 和 2147483648。ae-frontier 的 --seconds 4294967297 仍能通过解析，未测实际等待时长。

T/ae_frontier.cpp:106–107,121–133 与 C/frontier.cpp:39–54 把负值送入环境回退，秒数直接转 int。T/ae_carry.cpp:85–86,110–112,129、C/run.cpp:113–118,348,482、C/search_edges.cpp:115–123 在传入值及配置同为零时不解析环境。对照 P/solver_budget.py:12–35、P/carry_edges.py:331–347。建议统一 CLI 对负数与零的处理，保持公共库的显式预算语义。

### R6 · 中 · 公共 Engine 忽略 recovery_rounds

check 给同一份 h4 原始稀疏表和前沿设置零轮。CLI 返回 2，公共 Engine 的 budget.recovery_rounds=0 却返回 closed=true，engine0/search 中出现 recovery-1-terminal 和 try0-4-14。此例乘积位确实正确，问题是违背调用者的工作量限制。cpp/include/affinity_engine/types.hpp:72–82 声明预算，C/engine.cpp:128–137 未传轮数，cpp/include/affinity_engine/detail/run.hpp:40–48 默认仍为 4。应补接配置并加入公共 API 的 0、1、默认轮数对照。

### R7 · 低 · 输入标记为假仍触发放宽

bound 将 D2 的 rel 记录改为 relaxed_from_exact=false，双方均开启放宽、窗口 1、只比较首遍。Python 的 attempts 为空，C++ 实际尝试 cut2-0-via0-0。C/run.cpp:175–180 检查非 null，P/carry_edges.py:543–555 使用真值。常规生成器写正字面量，未观察到默认输出触发。建议校验标记类型和合法字面量。

### R8 · 低 · 同 cut 的终端选择顺序确实不同

tie 用 1×1 的 bit 1，唯一门 6=x∧¬x，输出 0。cut 1 两个 exact 分别为空项和 +v6。两端边均按该顺序通过，Python 终端选空项，C++ 却选 +v6，均成功。C/run.cpp:135–142,186–197,369–374 由字符串键 map 重排，C/search.cpp:816–818 仅按 cut 非稳定排序并限三项。P/carry_edges.py:544–547、P/check_terminal.py:23–26 保留并列插入序。证明了路径差异，未证明重复执行时随机变化。建议维护独立插入序，再稳定排序。

### R9 · 低 · 前沿目录复用后遗留恢复库

bound 先用 order 写 reporder，再用 missing 写同一目录，两次均返回 0。第二次摘要 peel_recovered_identities=0，affine-recover.jsonl 仍为上次的两行，与原 order 文件逐字节相同。T/ae_frontier.cpp:296–309,337–348 仅在有恢复时写该文件，未清除旧产物。C/search.cpp:840–852 的普通搜索只加载 affine 和 affine-four，未观测到该旧文件改变搜索结论。建议要求新前沿目录或按次发布完整文件集。

另保留上轮指出的 CLI 副作用。C/run.cpp:599–600,681,739 将 recovery-roster.json 写在输入表旁。A 多次使用同一个 r，独立输出目录共用这一份扩表，重跑时会覆盖。公共 Engine 先复制输入，作用域不同。

## 第二轮 N1–N11 逐项复核

下面分开判断最小复现与覆盖范围。附录沿用第二轮的脚本名。所有“闭合”均指搜索筛查，Lean 审计单列。

| 项 | 本次独立观测与裁决 | 所审实现 |
|---|---|---|
| N1 | **复用拒绝通过，公共入口见 R1**。extra 先以 1×3 两次生成真桥，均返回 0。换 2×2 后 same3 带 refine、same2 不带，均报 refusing to reuse，返回 3。旧终端仍分别是 3、2，旧索引规格仍为 f739e153，不能把它们算作第二次结果。clean + seed3 与 clean3 + 发现原表带 refine 均返回 2。恒零 A 用发现原表、实际 Python 上游记录与 Python 全流程均拒绝，cut 2 保持 width 1，终端只试 1、0，各两条反例。 | C/run.cpp:68–108,144–151,623–629。检查四个结果文件，允许已有输入文件夹。 |
| N2 | **通过**。deep 正确目录拟合 cut 3 得 offset 1，两类错误均 0，传文件仍报双重路径。h4 的 1×14 初始 Python terminal 2，第一轮偶数列 2 至 12 拟合后闭合。C++ base、plus 均 0，base 有 recovery-1-terminal，read_route 均为 0→4→14，桥 try0-4-14。 | C/run.cpp:690–746，C/candidates.cpp:1023–1036。异常现在写 stderr，仍会当空记录继续。 |
| N3 | **原例通过**。rounds 的 1×15，Python 初始失败，第一轮放松成功。C++ relax-base、relax-plus、nodupe 均 0。普通区间与 relaxed_from_exact=34 共存，base 从 0 直接到 14，普通 14→15 边失败，try0-14-15 桥成功，首轮重试通过。 | C/run.cpp:54–64,154–180,256–258,665–687。先整记录去重，再按 Carry 键收集资格。 |
| N4 | **通过**。pair 选 xor 2 6，根 21，A ⊕ (A ∧ ¬B) = A ∧ B。missing 缺 1、找到 0。强制 signed MAC radix8 缺 8、找到 6 且 6 项通过，含 xor 4 14。三份摘要与五份前沿均一致。 | C/frontier.cpp:1171–1201,1226–1303。扩图做模拟，查表和枚举均限原图。 |
| N5 | **通过**。auto 无 splice 的 PO 1、1000000000 均报越界，退出 3，无 auto 输出目录。带 splice 的非法 PO 也退出 3。 | T/ae_frontier.cpp:213–225,232–235，C/frontier.cpp:1705–1706。 |
| N6 | **原例通过，轮询仍有遗漏**。deep 在初始 terminal/result.json 与 recovery-roster.json 同时存在时触发，分别得到 cancelled=1、timed_out=1，另一位均 0，detail 指明 recovery。 | C/run.cpp:633–656,682–691,741–763。另见 R4。 |
| N7 | **部分通过**。rare 首组 SAT，refused 为 [[0,0]]，第二组 exact_RUP，repairs 的 bad 同为 [[0,0]]。next 无环境覆盖时零预算三次调用均无 -c。轮数 −1、1junk 在参数解析报错，返回 2、无目录。其他预算分支见 R5。 | C/frontier.cpp:39–78,1294–1302,1753–1832,1872–1877，T/ae_carry.cpp:56–68,110–114。 |
| N8 | **原例通过，读取路径未全覆盖**。大 cut 4294967297 与带 splice 的大 PO 4294967296 均返回 3，前者未生成 edges/index.json。 | C/search.cpp:22–34,54–78，T/ae_frontier.cpp:168–190。另见 R3。 |
| N9 | **双规则原例通过，消元有回归**。deep 两步、required 为空，Python 系数 +1、−1。首轮 C 的 H1 第三例现为 fit 3 0，见 R2。 | C/search.cpp:453–529，C/search_groups.cpp:288–315。 |
| N10 | **通过**。reassoc 恢复一条，source_rule=4。order 恢复两条，列 2、3 分别为 9、8。两例 affine-recover.jsonl 逐行解析内容和顺序一致，文本有空格差异。deep 另核 fixed 三条与 reassoc 一条均一致。 | C/frontier.cpp:991–1021,1046–1116，T/ae_frontier.cpp:271–309。 |
| N11 | **物理符号通过，诊断仍缺**。swap 两端均 radix4、交换、math_sign_rows=[0,1]、signs=[215,0]。C++ 固定写 reference_simulation=640，未执行该独立模拟或构建 top-mismatch.cnf、combined.aig。之后另有 900 次重建模拟。 | C/frontier.cpp:523–527,1860–1896,1922–1924,2006–2039，P/booth_splice.py:257–289。 |

## 完整性矩阵

沿用第二轮的 16 个环节。动态证据限定在附录输入与本机单作业配置，其他判断来自源码。P 指 Python 默认搜索路径，独立工具和可选实验另列。

| 环节 | Python 依据 | C++ 实现与本轮裁决 |
|---|---|---|
| 入口 | P/run_search.py:87–147 | T/ae_frontier.cpp:196–264 支持 raw 自动入口。scripts/run_cpp.py:82–122 使用固定记录，C/engine.cpp:104–137 仍需预制前沿及候选。公共入口的身份和配置见 R1、R6。 |
| 行几何、交换、signed 修正、cross | P/partial_product_model.py:8–107，P/booth_splice.py:41–99 | C/frontier.cpp:267–464,498–588。B2 的 560 组几何及 token 一致，覆盖交换、signed 组合及扩展结果宽度。 |
| 原始特征和模型 | P/booth_candidates.py:109–164,202–264 | C/frontier.cpp:1405–1696。两批 384，支持 triple、select、幅值、两种符号与反相、twos、cross、支持集与锥破平、按覆盖率选型。11 例 candidates/results.json 一致。可选逐特征 SAT 不属于默认门槛。 |
| 分组、选行 | P/booth_splice.py:138–165,202–307 | C/frontier.cpp:1698–1931。初排按组长降序再按键，SAT 按模型剔除，剩余项和分裂子组入队尾，默认 64 组。胜出方向按位数，数学符号的 exact 用于破平，保留所选各组日志。rare、swap 通过。N11 诊断仍缺。 |
| row_pairs | P/row_pairs.py:38–77,109–120 | C/frontier.cpp:1160–1340。两批 640，跳过已命名及超界槽，原图查表取前三，按 max、sum 取 XOR，再逐行筛查。N4、N7 的选择及 SAT 拒绝一致。实验 xor3、xor_and 默认关闭。 |
| 剥离与自动恢复 | P/column_peel.py:10–62,83–127，P/recover_compressors.py:48–120 | C/frontier.cpp:734–980,985–1130，T/ae_frontier.cpp:271–309。simple 弱剥离、无外部库时按首次发现列枚举二、三元组，256 位签名、至多六叶、方向与真值检查后重剥。H5、N10 通过，见复用目录限制。 |
| 归一化、增强图 | P/sign_tail.py:29–91，P/run_raw_frontier.py:60–128 | C/frontier.cpp:589–657,1935–2077。补边、常数、NAF、signed C、模签名与重建具备。B2 共 780 组归一化通过。900 次模拟的发生器与 Python 不同。 |
| 候选 | P/fit_sparse_carry_ranked.py:51–276，P/find_bracket.py:22–82，P/run_carry_discovery.py:49–165 | C/candidates.cpp:497–1019,1023–1285,1303–1561。prefix-bound、常量、alias、局部 LP、OMP、整数拟合及回填、mid/grid、adaptive/gap 存在。B1、D2、E、F 覆盖上述样例。迭代和节点预算与 Python 时间上限不同，未穷尽长空档。 |
| 边、分组、停滞 | P/carry_edges.py:128–320,385–486 | C/search.cpp:289–569，C/search_groups.cpp:65–130,221–315，C/search_edges.cpp:164–260,271–383。上下界、beam、组拟合与余因子存在。C、E 的无结论求解器未误接纳。R2 说明组拟合仍会漏解。 |
| 延迟末边、早期终端、第二遍 | P/run_search.py:145–191 | **默认调度缺失**。C/run.cpp:239–252,523–559 首遍做所有 cut，显式排除又持续到后续各轮。fullmac2 的 Python 从 cut 3、offset 3 提前通过，C++ 做到 cut 4、offset 3。A 的 Python 有 edges-final。 |
| endpoint 和 tail | P/run_search.py:22–62,186–194，P/carry_refine.py:191–253 | C/run.cpp:334–354,531–577，C/search_refine.cpp:433–559。有 guard、递归和桥汇总。F0 六次查询一致。初始 refine 需开关，默认次数 5、beam 16，Python 主驱动次数 2、细化 beam 28。**缺 final_edges 在九列内选至多两个精确前驱的补边**。 |
| 四轮、extend、merge | P/carry_recovery.py:12–36,70–110 | C/run.cpp:185–244,596–664，C/search_recovery.cpp:31–91。CLI 默认四轮，已尝试对去重，按累计次数命名，桥写回。强制停滞时默认与显式四轮一致。 |
| refine、传播、relax | P/carry_recovery.py:90–118 | C/run.cpp:646–688，C/search_recovery.cpp:112–155。优先短链、首次成功停、新状态传播、最大锥单位项放松均有。N3 的重复区间可放宽。 |
| probe、bracket、screen、bridge、onward | P/carry_recovery.py:119–145 | C/run.cpp:690–747，C/search_recovery.cpp:94–110。先偶后奇、每批至多六列、pool 380、训练和压力均零错误、offset 减一。h4 实际跑通。未逐轮保存 bracket 诊断文件，拟合异常处理见 N2。 |
| 终端与历史 | P/check_terminal.py:19–96，P/carry_recovery.py:145–151 | C/search.cpp:807–827，C/run.cpp:356–520,579–615,749–763。窗口 13、至多三个精确候选，新增键触发重试，保留旧终端。首遍从 map 取状态，同 cut 仅按 cut 做 std::sort，未保证 Python 稳定插入序。身份和期限见 R1、R4。 |
| 独立终端分裂 | P/probe_terminal_split.py:24–69,157–229 | **未移植，非默认**。模块名检索与 P/run_search.py:152–210、P/carry_recovery.py:145–151 调用链核对一致。C/search_edges.cpp:164–260 是边分裂，未提供独立加载终端 miter、按锥节省选 cut、拆 masked/active 并回放的路径。此项单独不阻断。 |

## 差分、稳定性及 Lean 最低验收

B1 固定前端记录，对同表单独跑 Python 边与终端，四例五份前沿文件全部逐字节一致。穷举两端 exact 和 interval 的实际进位约束，违例均为零。下表“边”计成功边数，终端为 cut，列出的负例三次均得到反例。

| 例 | 穷举输入 | 边 | 同表终端 | 本次 C++ 生成脚本及独立审计 |
|---|---:|---:|---|---|
| irr-simple-1x1-b0 | 4 | 0 | 0 | 通过，AffinityEngine.End2End.mult，10 项 |
| signed-mac-2x2-c2 | 64 | 6 | 4 | 通过，AffinityEngine.End2End.mac，34 项 |
| fixed-simple-4x3-a0-b5 | 64 | 7 | 5 | 通过，AffinityEngine.End2End.mult，31 项 |
| mac-u-2x3-c4 | 512 | 7 | 5、4、3 均失败 | 负例，PO0 与 bit 5 在 257 组不等，首个输入字为 5 |

unsigned MAC 的 cut 3 区间两端分别用 1−v92、1−v130，均满足约束。signed MAC 的脚本差分仅列 End2End.lean。本次 B3 在本工作树编译 foundation，再用 scripts/run_cpp.py 与 ae-audit 检查三例。三次退出 0，audit/index.json 均为 independently_audited=true、axiom_violations=[]、blocked 为空，proof_artifacts 所有项含 audit 均 pass 且返回 0。表中项数含 audit。达到约定的最低要求，仅覆盖三份固定记录。

front.py、more.py 另走无 splice 自动入口，11 例双方命令全部为 0。逐例解析比较 candidates/results.json、splice/summary.json、repairs/summary.json，逐字节比较 weighted-frontiers.json、row-aliases.json、augmented.aig、compressors.json、input-spec.json，均一致。pair 的四份文件重跑稳定，order、rare、missing 另各比六份文件相同。D2 的 signed MAC 重跑、A 的普通及空格路径核对无差异。这些对照只支持本机重复性。

强制停滞的 rounds 使用 /bin/false、128 样本、每次细化上限 1。轮数 0、1、2、3、4、默认均退出 2。endpoint 累计 0、2、3、4、5、5 次。目标 cut 14 的所有边尝试按发生顺序，四轮与默认均从 13、12、11、13、10、12、9、11、8、10、7、9 出发，前四档依次取前 1、6、8、10 项。D11 可生成新 bracket，单按 cut 统计会混入不同目标状态。

## 命令与结果

从所审版本仓库根执行。以下命令块按顺序复跑。为避免抄写漂移，按代码块提取前两轮的命令与探针，新增探针全文附后。临时文件均在新 D 下，构建使用本机既有数值库和 Lean 依赖。没有设置亲和性。直接调用支持两项参数的工具均用 --jobs 1 --cpus 1，ae-discover、ae-carry 仅支持 --jobs，集成脚本按其实现固定单作业、ae-audit 两项均 1。Python 旧探针保留对双 worker 分支的单 worker 替换。省略只读源码翻页、日志筛选、等待和排版命令。

| 调用或提取块 | 本次结果 |
|---|---|
| git、nproc、grep、rg、环境、cmake、ctest、freeze | HEAD、基线和单核结果见开头。模块名检索无匹配。GCC 15.2，配置、构建、CTest、freeze 均 0。仅在构建依赖缺失的本地忽略目录链接主工作树的 Lean build。 |
| b1、b2 | A 前沿及发现成功，独立 Python terminal 与完整 Python 各 2。C++ 输出 unclosed，verify 用干净目录另加 --refine 返回 2，终端与 A 相同。 |
| b3 | 默认 chain diff 0。追加 unsigned MAC 的 run_cpp 2、外层 1。diff.py 0，结果见差分表。 |
| b6、b7 | 块末均 0。空 beam 通过。H1 两个精确例倍数 1、2，第三例回归见 R2。H2 无结论。H3 合并顺序 2、0、3，保留桥 a，探列 7、9、11、13、15、4，放松 offset −1。5120 点 cmp 通过。 |
| b8 | 假规则和非法 PO 各 3。假规则后的原脚本读取未生成文件失败，extra 直接核验 Python 同样拒绝。model、rank、两项非法发现预算各 2。A 空格目录 2，错误 SHA 为 3、2、3。 |
| b9、b10 | 均 0。双方 try0-2-3 通过，guard 为 14、15。候选差分 PASS，三个链接均可读。A 重跑、窗口 0、1 均 unclosed。 |
| b11、b12、b13 | 块末均 0。分裂根 zero、one、cover 为 0、1、0，emit 2。36 列同 cut 的 mid 先于 grid，超大系数及宽度报错。signed MAC 当前采样 1024 点 offset 3，临时旧采样 1038 点 offset 1。no-cert 通过，常量及 alias 各一次。真实记录 A 拒绝，并列细化两端均过。 |
| b4、b5 | 几何、归一化及 token 通过。foundation 构建与 --check 通过，三次 run_cpp 通过。 |
| a1 内 extra、front.py、next | 复用与自动 PO 见 N1、N5。clean 无成功路径，旧脚本无条件调 read_route 触发 StopIteration。w0 无边、w1 恢复发边、wall 首遍发边，均 2。带空格 solver/checker/out 的正例 0。大系数、宽度、bracket-nodes 各 1、2、1。自动前沿、预算与复跑见上。next 内审计索引读取早于 B3，最终由 verify 独立核对。 |
| a1 内 deep、rounds、finaltests | 探针编译执行成功。N2、N3、N6、N9、N10 及停滞结果见上。fullmac2 退出 0，非法 PO、cut 各 3，故对 big/edges/index.json 的 grep 无文件。A 空格目录 cmp 0。 |
| check、bound | 两个脚本均正常结束。check 的发现、编译、探针及 Python 对照 0，cli0 为 2，结果见 R1、R2、R4、R6。bound 的正常前沿均 0，负数、环境、超界、错配、旧库见 R1、R3、R5、R7、R9。pyraw 断言退出 1，flagcpp 终端 2，flagpy 边命令 0。 |
| verify、tie、fault | 均 0。verify 内 pycol、clean3 各 2，其余断言及比较通过。tie 双方均 0，见 R8。fault 仅在临时副本模拟恢复开始后索引错配与拟合输入不可读，前两次均捕获 spec_sha256 错配，第三次 stderr 明示失败，API 仍返回 unclosed。 |

以下按旧附录执行多组负例，保留失败后续查验。退出码以表内子命令及产物为准。b4、b7 和 deep 均链接同一 sysroot 的静态 liblapacke.a。此处将准备、调用及日志保存合并展示。

```bash
git status -sb
git rev-parse HEAD main
git log -5 --oneline
git diff --exit-code 4f06491 -- schemas tests/schema/validator.py search/lean_build_graph.py
nproc
grep Cpus_allowed_list /proc/self/status
rg -n 'probe_terminal_split' search/*.py scripts/*.py cpp
export D=$(mktemp -d /tmp/m5a3.XXXXXX)
python3 - <<'PY'
import os,re,pathlib
D=pathlib.Path(os.environ['D'])
for k,p in [('','b'),('2','a')]:
 for i,b in enumerate(re.findall(r'^```bash\n(.*?)^```$',open(f'docs/M5-cpp-search-audit{k}-report.md').read(),re.S|re.M)):
  (D/f'{p}{i}').write_text(b)
PY
sed "/export D=/c export D=$D" "$D/b0" | sed '/git status/,$d' > "$D/env"
echo 'unset AFFINITY_ENGINE_CONFLICTS; ulimit -c 0' >> "$D/env"
source "$D/env"
if ! test -e toolchain/.lake/build; then ln -s "$PAC_SAT_LEAN_DIR/.lake/build" toolchain/.lake/build; fi
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j1 >"$D/build.log" 2>&1
ctest --test-dir build -j1 --output-on-failure | tee "$D/ctest.log"
python3 scripts/freeze_inputs.py --check --out "$D/frozen.json" >"$D/freeze.log" 2>&1
for i in 1 2 3 6 7 8 9 10 11 12 13 4 5; do
 sed -e 's/^set -eu$/set -u/' -e '/^set -e$/d' -e 's/for x in (\x27rordering\x27,\x27pordering\x27,\x27rwrap\x27,\x27rwrapw\x27)/for x in (\x27rordering\x27,\x27pordering\x27)/' -e 's@-llapacke@"$L/liblapacke.a"@g' "$D/b$i" >"$D/t$i"
 bash -x "$D/t$i" >"$D/l$i" 2>&1; echo $i=$?
 if [ "$i" = 4 ]; then bash -x "$D/a1" >"$D/la1" 2>&1; echo probes=$?; fi
done
```

### 公共入口、消元与截止时间

```bash
cat > "$D/check.cpp" <<'END_A3'
#include "affinity_engine/engine.hpp"
#include "affinity_engine/detail/run.hpp"
#include "affinity_engine/detail/io.hpp"
#include <iostream>
using namespace affinity_engine;
using namespace affinity_engine::detail;
using namespace affinity_engine::detail::search;
int main(int argc,char**argv){
 namespace fs=std::filesystem;
 fs::path d=argv[1], a=d/"case/a.aig";
 for(std::string label:{"ok13","cross","ok22","engine0"}){
  RunConfig c; c.workspace=d/label;c.solver_path="/usr/bin/cadical";
  c.inputs=d/(label=="ok22"?"in22":label=="engine0"?"in14":"in13");
  if(label=="engine0") c.budget.recovery_rounds=0;
  Request r{label=="engine0"?d/"wide/a.aig":a,read_file((label=="cross"?d/"in22":c.inputs)/"frontier/input-spec.json")};
  Engine e; auto z=e.search(r,c); std::cout<<label<<" ";
  if(auto err=std::get_if<Error>(&z)){std::cout<<err->reason<<" "<<err->diagnostic<<"\n";continue;}
  auto s=std::get<SearchResult>(z); std::cout<<s.spec_sha256<<" closed="<<s.closed<<"\n";
  if(label=="cross"){
   auto p=e.emit_proof(r,s.evidence_dir,c);
   if(auto err=std::get_if<Error>(&p))std::cout<<err->reason<<"\n";
  }
 }
 std::vector<Pair> g{{4,2},{6,2},{11,9},{13,4},{4,2},{4,2},{4,2}};
 auto gs=carry_groups(3,g,{1,0,0,{{8,-1}}},{2,0,0,{{14,-1}}});
 std::vector<Rule> rules{{{{8,1},{20,-1}},{2,4}},{{{16,1},{20,-1}},{2,4}}};
 for(int i=0;i<2;i++){
  auto x=recover_group_expression(3,g,{{2,-1},{6,-1},{8,-2},{14,2},{16,1}},gs.at(0),Rewriter(rules,3,&g));
  std::cout<<rules.size()<<" rules fit="<<bool(x);
  if(x)for(auto [j,v]:x->steps)std::cout<<" "<<j<<":"<<v;
  std::cout<<"\n"; rules.push_back({{{16,1},{18,-1}},{2,4}});
 }
 for(int i:{0,1}){
  run::CarrySearchInputs in; in.raw_aig=a;in.frontier=d/"case/f";in.roster=d/"case/rel";
  in.out=d/(i?"late":"early");in.solver_path="/usr/bin/cadical";in.max_window=1;
  int count=0;run::RunControl ctl;
  ctl.remaining_seconds=[&]{return fs::exists(in.out/"terminal/result.json") && ++count>=1+i ? 0.:100.;};
  auto z=run::run_carry_search(in,ctl);
  std::cout<<"polls="<<count<<" timeout="<<z.timed_out<<" edge="<<fs::exists(in.out/"edges/extend-0-cut2-0-via0-0")<<"\n";
 }
 for(int i:{2,3}){
  run::CarrySearchInputs in; in.raw_aig=d/"relax/a.aig";in.frontier=d/"relax/frontier";
  in.out=d/("lost"+std::to_string(i));in.roster=in.out/"roster";
  in.solver_path="/usr/bin/cadical";in.refine_attempts=0;in.recovery_rounds=1;
  auto r=parse_json(read_file(d/"relax/candidates/candidate-roster.json"));
  write_file(in.roster,Json::object({{"input_sha256",r.at("input_sha256")},
    {"exact",Json::array({r.at("exact").as_array()[0]})},{"interval",Json::array({})}}).canonical_dump());
  int count=0;run::RunControl ctl;
  auto p=in.out/"recovery-roster.json";
  ctl.remaining_seconds=[&]{return fs::exists(p)&&read_file(p).find("relaxed_from_exact")!=std::string::npos && ++count>=i ? 0.:100.;};
  auto z=run::run_carry_search(in,ctl);
  std::cout<<"relaxed polls="<<count<<" timeout="<<z.timed_out<<" "<<z.detail<<"\n";
 }
}
END_A3
cat > "$D/check" <<'END_A3'
set -e
mkdir "$D"/in{13,22,14}
cp -r "$D/case/f13" "$D/in13/frontier"
cp -r "$D/case/f" "$D/in22/frontier"
for i in 13 22; do
 "$B/ae-discover" "$D/case/a.aig" "$D/in$i/frontier" --out "$D/in$i/candidates" --jobs 1
done
cp -r "$D/wide/frontier" "$D/in14/"
mkdir "$D/in14/candidates"
cp "$D/wide/candidates/candidate-roster.json" "$D/in14/candidates/"
"$B/ae-carry" "$D/wide/a.aig" --frontier "$D/in14/frontier" --roster "$D/in14/candidates/candidate-roster.json" --solver /usr/bin/cadical --jobs 1 --out "$D/cli0" --recovery-rounds 0 || echo cli0=$?
L=$M5_NUMERIC_SYSROOT/usr/lib/x86_64-linux-gnu
c++ -std=c++20 -Icpp/include "$D/check.cpp" build/cpp/libaffinity_engine.a -lgmpxx -lgmp -L"$L" -Wl,-rpath,"$L" -lhighs "$L/liblapacke.a" -lopenblas -o "$D/check-bin"
"$D/check-bin" "$D"
PYTHONPATH=search python3 - <<'PY'
from carry_edges import *
g=[(4,2),(6,2),(11,9),(13,4),(4,2),(4,2),(4,2)]
G=next(carry_groups(3,g,Carry(1,0,0,((8,-1),)),Carry(2,0,0,((14,-1),))))
for n in (2,3):
 r=[dict(row=[(l,1),(h,-1)],leaves=[2,4]) for l,h in [(8,20),(16,20),(16,18)][:n]]
 print(n,recover_group_expression(3,g,{2:-1,6:-1,8:-2,14:2,16:1},G,Rewriter(r)))
PY
END_A3
bash -x "$D/check" >"$D/check.log" 2>&1
```

### 预算、数值、标记和前沿复用

```bash
cat > "$D/bound" <<'END_A3'
cd "$D/case"
front_probe(){
 local name=$1;shift
 "$B/ae-frontier" ../pair/a --input-spec ../pair/s --model simple --jobs 1 --cpus 1 --solver "$PWD/record" --out "$name" "$@" >"$name.log"; echo "$name=$?"
}
front_probe negcap --conflicts -1
front_probe badcap --conflicts 1junk
front_probe seconds --seconds 4294967297
AFFINITY_ENGINE_CONFLICTS=123 front_probe env123 --conflicts 0
AFFINITY_ENGINE_CONFLICTS=123 front_probe explicit --conflicts 17
AFFINITY_ENGINE_CONFLICTS=abc front_probe badenv --conflicts 0
AFFINITY_ENGINE_CONFLICTS=123 "$B/ae-frontier" b.aig --a-width 2 --b-width 2 --product-bit 1 --solver "$PWD/record" --conflicts 0 --jobs 1 --cpus 1 --out envsplice --model simple >envsplice.log; echo splice=$?
carry_probe(){
 local name=$1;shift
 "$B/ae-carry" a.aig --frontier f --roster r/candidate-roster.json --out "$name" --jobs 1 --solver "$PWD/record" --recovery-rounds 0 "$@"; echo "$name=$?"
}
for cap in -1 1junk 2147483648; do carry_probe cap$cap --conflicts "$cap"; done
AFFINITY_ENGINE_CONFLICTS=123 carry_probe envcarry --conflicts 0
AFFINITY_ENGINE_CONFLICTS=123 python3 "$S/check_terminal.py" a.aig f pe/index.json --out envpy --solver "$PWD/record" --checker "$S/screen_rup.py" --conflicts 0; echo envpy=$?
cat "$D/args"
PYTHONPATH="$S" python3 - <<'PY'
from aigio import Builder
from pathlib import Path
import json
b=Builder(2);b.land(2,4)
for i in (0,6): Path(f'one{i}').write_bytes(b.encode([i]))
for k,v in [('width',2**32+1),('terms',[[2**64+2,1]])]:
 r=json.load(open('r/candidate-roster.json'));r['exact'][0][k]=v
 json.dump(r,open(k,'w'))
PY
for k in width terms; do
 "$B/ae-carry" a.aig --frontier f --roster "$k" --out "bad$k" --jobs 1 --solver /usr/bin/cadical; echo "$k=$?"
done
for i in 0 6; do
 "$B/ae-frontier" one$i --a-width 1 --b-width 1 --product-bit 0 --splice splice --out "onef$i" --jobs 1 --cpus 1 >one$i.log; echo front$i=$?
done
"$B/ae-discover" one6 onef6 --out oner --jobs 1; echo discover=$?
python3 - <<'PY'
import json,shutil
for mode in ['output_index','product_bit','column']:
 shutil.copytree('onef6',mode)
 file=mode+('/weighted-frontiers.json' if mode=='column' else '/summary.json')
 j=json.load(open(file))
 if mode=='column':j['after'][0][0]+=2**32
 else:j[mode]+=2**32
 json.dump(j,open(file,'w'))
PY
for f in onef6 onef0 output_index product_bit column;do
 "$B/ae-carry" one6 --frontier "$f" --roster oner/candidate-roster.json --out "z$f" --solver /usr/bin/cadical --jobs 1
 echo "$f=$?";grep -E 'source|raw_sha256|output_index|window_width|closed_by' "z$f/terminal/result.json"
done
python3 "$S/check_terminal.py" one6 onef0 zonef0/edges/index.json --out pyraw --solver /usr/bin/cadical --checker "$S/screen_rup.py";echo pyraw=$?
python3 - <<'PY'
import json
r=json.load(open('rel'));r['interval'][0]['relaxed_from_exact']=False
json.dump(r,open('flagfalse','w'))
PY
"$B/ae-carry" a.aig --frontier f --roster flagfalse --out falsecpp --jobs 1 --solver /usr/bin/cadical --max-window 1 --allow-relaxed-window --recovery-rounds 0;echo flagcpp=$?
python3 "$S/carry_edges.py" a.aig f flagfalse --out falsepy --jobs 1 --solver /usr/bin/cadical --max-window 1 --allow-relaxed-window;echo flagpy=$?
for i in order rare missing; do
 "$B/ae-frontier" "../$i/a" --input-spec "../$i/s" --model simple --solver /usr/bin/cadical --jobs 1 --cpus 1 --out "rep$i" >"rep$i.log";echo "$i=$?"
 for file in candidates/results.json splice/summary.json repairs/summary.json compressors.json weighted-frontiers.json augmented.aig;do cmp "../$i/cpp/$file" "rep$i/$file" || echo diff;done
done
"$B/ae-frontier" ../missing/a --input-spec ../missing/s --model simple --solver /usr/bin/cadical --jobs 1 --cpus 1 --out reporder >reused.log;echo reused=$?
grep peel_recovered reporder/summary.json;wc -l reporder/affine-recover.jsonl
cmp ../order/cpp/affine-recover.jsonl reporder/affine-recover.jsonl;echo stale=$?
END_A3
bash -x "$D/bound" >"$D/bound.log" 2>&1
```

### 审计索引及对照断言

```bash
cat > "$D/verify" <<'END_A3'
set -e
python3 - <<'PY'
import os,json
from pathlib import Path
d=Path(os.environ['D'])
load=lambda p:json.loads(p.read_text())
for name in ['irr-simple-1x1-b0','signed-mac-2x2-c2','fixed-simple-4x3-a0-b5']:
 s=load(d/name/'audit/index.json')
 print(name,s['independently_audited'],s['audit_theorem'],s['axiom_violations'],len(s['proof_artifacts']))
 assert s['independently_audited'] and not s['axiom_violations'] and not s['blocked']
 assert all(r['status']=='pass' and r['returncode']==0 for r in s['proof_artifacts'].values())
for name in ('reassoc','order'):
 a,b=([json.loads(v) for v in (d/name/z/'affine-recover.jsonl').read_text().splitlines()] for z in ('py','cpp'))
 assert a==b
 print(name,len(a),[x['source_rule'] for x in load(d/name/'cpp/compressors.json')['steps']])
for name in ('ok13','ok22','cross','engine0'):
 p=d/name/'search'
 print(name,*(load(p/f)['spec_sha256'][:8] for f in ('stage-manifest.json','frontier/summary.json','edges/index.json','terminal/result.json')),load(p/'terminal/result.json')['closed_by_external_screen'])
for name in ('base','relax-base','engine0/search'):
 p=d/name
 print(name,[x.name for x in (p/'terminal-attempts').iterdir()],[(x['path'],x['status']) for x in load(p/'endpoint/index.json')['attempts']])
for name in ('falsecpp/edges','falsepy','w0/edges','w1/edges','wall/edges'):
 print(name,[r['path'] for r in load(d/'case'/name/'index.json')['attempts']])
for f in ['auto1','auto1000000000','w-1','w1junk']:assert not (d/'case'/f).exists()
for tag in ('py','cpp'):
 for name in ('pair','radix8'):
  j=load(d/name/tag/'repairs/summary.json')
  print(tag,name,[i['choice'] for i in j['candidates'] if i.get('choice',[''])[0]=='xor'])
 print(tag,'swap',load(d/'swap'/tag/'splice/summary.json')['signs'])
PY
cd "$D/case"
python3 "$S/check_terminal.py" one6 column zcolumn/edges/index.json --out pycol --solver /usr/bin/cadical --checker "$S/screen_rup.py" || echo pycol=$?
grep -E 'status|closed_by' pycol/result.json
"$B/ae-carry" a.aig --frontier f --roster r/candidate-roster.json --out clean3 --solver /usr/bin/cadical --refine --jobs 1 || echo clean3=$?
cmp clean3/terminal/result.json c/terminal/result.json
END_A3
bash -x "$D/verify" >"$D/verify.log" 2>&1
```

### 并列顺序与恢复异常

```bash
cat > "$D/tie" <<'END_A3'
set -e
cd "$D/case"
printf 'aig 3 2 0 1 1\n0\n\x03\x01' > tie.aig
"$B/ae-frontier" tie.aig --a-width 1 --b-width 1 --product-bit 1 --splice splice --out tief --jobs 1 --cpus 1 >tief.log
python3 - <<'PY'
import json,hashlib
json.dump(dict(input_sha256=hashlib.sha256(open('tie.aig','rb').read()).hexdigest(),
 exact=[dict(cut=1,offset=0,terms=t) for t in [[],[[6,1]]]],interval=[]),open('tier','w'))
PY
"$B/ae-carry" tie.aig --frontier tief --roster tier --out tiec --jobs 1 --solver /usr/bin/cadical
python3 "$S/carry_edges.py" tie.aig tief tier --out tiepe --jobs 1 --solver /usr/bin/cadical --extra-affine tief/affine-four.jsonl
python3 "$S/check_terminal.py" tie.aig tief tiepe/index.json --out tiept --solver /usr/bin/cadical --checker "$S/screen_rup.py"
python3 - <<'PY'
import json
for f,t in [('tiec/edges','tiec/terminal'),('tiepe','tiept')]:
 j=json.load(open(f+'/index.json'))
 print(f,[(x['path'],x['status']) for x in j['attempts']],[x['terms'] for x in j['verified_up_to_screen_only'] if x['cut']==1],json.load(open(t+'/result.json'))['attempts'][0]['candidate'])
PY
END_A3
bash -x "$D/tie" >"$D/tie.log" 2>&1
cat > "$D/fault" <<'END_A3'
set -e
cat > "$D/io.cpp" <<'CPP'
#include "affinity_engine/detail/run.hpp"
#include "affinity_engine/detail/io.hpp"
#include <iostream>
using namespace affinity_engine::detail;
int main(int argc,char**argv){
 namespace fs=std::filesystem;
 fs::path d=argv[1];
 for(std::string id:{"tail","endpoint","fit"}){
  auto w=d/("io-"+id);
  run::CarrySearchInputs in;
  in.out=w;in.raw_aig=d/"case/a.aig";in.frontier=w/"f";in.roster=w/"roster";
  in.solver_path="/usr/bin/cadical";in.recovery_rounds=1;in.refine_attempts=0;
  fs::create_directories(w);
  fs::copy(d/"case/f",in.frontier,fs::copy_options::recursive);
  fs::copy_file(d/"case/r/candidate-roster.json",in.roster);
  run::RunControl ctl;bool done=false;
  ctl.cancelled=[&]{
   if(!done&&fs::exists(w/"recovery-roster.json")&&fs::exists(w/"terminal/result.json")){
    done=true;
    if(id=="fit")fs::rename(in.frontier/"weighted-frontiers.json",w/"parked");
    else write_file(w/id/"index.json",read_file(d/"case/same3/endpoint/index.json"));
   }
   return false;
  };
  try{auto r=run::run_carry_search(in,ctl);std::cout<<id<<" "<<done<<" "<<r.detail<<"\n";}
  catch(std::exception&e){std::cout<<id<<" "<<done<<" "<<e.what()<<"\n";}
 }
}
CPP
L=$M5_NUMERIC_SYSROOT/usr/lib/x86_64-linux-gnu
c++ -std=c++20 -Icpp/include "$D/io.cpp" build/cpp/libaffinity_engine.a -lgmpxx -lgmp -L"$L" -Wl,-rpath,"$L" -lhighs "$L/liblapacke.a" -lopenblas -o "$D/io-bin"
"$D/io-bin" "$D"
END_A3
bash -x "$D/fault" >"$D/fault.log" 2>&1
```

## 总结

**退回。** 优先修复 R1，把请求、前沿、候选和最终回执绑定在同一次搜索中。随后以 H1 单规则、三规则、超界前沿和 lost3 锁定 R2–R4，补齐预算、顺序和默认末边调度。复验时应同时检查实际调用路径、证据内容和终端结论。N11 的独立模拟应如实记录，非默认终端分裂可单独跟踪。

附录六个 Bash 块已用 bash -n 检查，新增六个内嵌文件及引用的旧探针与实跑内容逐字节相同。交付前复跑以下命令，CTest 仍为 10/10，冻结基线与工作树无差异，暂存区仅有本报告且空白检查通过。

```bash
ctest --test-dir build -j1 --output-on-failure
git diff --exit-code HEAD -- schemas tests/schema/validator.py search/lean_build_graph.py
git add -- docs/M5-cpp-search-audit3-report.md
git diff --cached --check
git diff --cached --name-only
```
