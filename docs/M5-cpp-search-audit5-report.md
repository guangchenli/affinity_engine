# M5 C++ 搜索链第五轮独立审计

**退回。** 第四轮指定的 F1–F9 最小复现均已达到各自的预期，但公共 Engine 仍能在只换一份加权表后提交错误闭合，独立 ae-carry 仍能在 PO 1 的规格下筛查 PO 0。另有原地重跑删除输入、前驱排序回归、一步精确解漏选和预算问题。以下的闭合均指外部搜索筛查。未观察到错误 Lean 定理通过审计。

2026-12-24。被审 main 和工作分支 guangchenli/m5-cpp-search-audit5 的起点均为 `4cee30932115bffaed611902949f3e4bb6219a1c`，含 D13 `c16fe9b`。起始工作树干净。用新目录 `/tmp/m5audit5.75q7V9` 从报告脚本和仓库夹具重建输入、重新编译探针，不复用上轮运行结果。单核 Release 构建成功，CTest 10/10，冻结检查 27/27，公共接口 Python 测试 7/7。仅新增本文。

依据为 [M5 计划](M5-plan.md) 第 88、98、108–125 行，[第四轮](M5-cpp-search-audit4-report.md)（f48af94）和 [D13](M5-d13-fix-report.md)。同时复查[第一轮](M5-cpp-search-audit-report.md)、[第二轮](M5-cpp-search-audit2-report.md)、[第三轮](M5-cpp-search-audit3-report.md)与 [D9](M5-d9-fix-report.md)、[D10](M5-d10-fix-report.md)、[D11](M5-d11-fix-report.md)、[D12](M5-d12-fix-report.md)。下文 C、T、H、P 分别缩写 cpp/src/、cpp/tools/、cpp/include/affinity_engine/、search/。行号均指被审 HEAD。完整命令在文末，脚本名对应相应复现。

## F1–F9 逐项复核

公共探针输出 Error.stage 或 SearchResult.closed，并单独核对 search 目录。探针进程本身正常退出不能代替接口判定。

| 项 | 实测及结论 | 关键位置 |
|---|---|---|
| F1 通过 | bound 用 one6 原图、oner 发现表。onef6 返回 0，source 和 raw_sha256 同为 e80d6420，PO 0、orig 6、窗口 1。仅换 onef0 退出 3，different AIG，未发边或终端。公共 otherraw 同样拒绝。 | C/run.cpp:101–117 |
| F2 通过 | two 的两个输出是 A∧B、0。Python 严格加载并验证全映射 PO1→bit0、PO0→bit1，word 摘要 6174bf91。api 用未改的 po0 包，wordout 得 Stage::Request，无提交。单比特 Engine 也显式拒绝 picks。独立整字驱动不在这一结论内。 | C/engine.cpp:19–35,222–249 |
| F3 公共原例通过 | wrongpo 拒绝，correctpo 用 PO1 得反例、closed=0。changedpo 仅改顶层 1→0，因 output index 拒绝。gap 在 1×3 上置空摘要哈希并移除 input-spec，请求 2×2，swapout 用 1×3 前沿与 2×2 候选请求 1×3。两者均先因 roster 规格不同拒绝。三个 Error 均为 Stage::Search，无提交。见 G1–G3。 | C/engine.cpp:57–154,251–260 |
| F4 原排列通过 | gauss 在七个插入位置均 fit=1、scale=1、required 空，只有直接规则 +1。perm 独立逐项重放 5040/5040，漏解 0，误解 0。修正旧探针把“直接规则最后”本身计错的条件，另查实际规则编号、步数及因子。阈值和残差见 G4。 | C/search.cpp:491–670，cpp/tests/search_golden.cpp:416–454 |
| F5 原例通过 | other 将 onef6 的 after[0][1] 从 1 改成 4294967297，退出 3，未写索引或终端。另测 −1 和图外的 100，公共入口分别报类型范围、图范围错误。列号和行结构见 G1、G3。 | C/search.cpp:959–974，C/run.cpp:118–127 |
| F6 原例通过 | api 真实求解器前等 0.3 秒，总额 0.1 秒，po0 四轮和 po1 零轮分别约 0.307、0.305 秒返回 Stage::Timeout。slow 只推迟 1×14 恢复终端 1.2 秒，总额 1 秒，实际一次终端调用，约 1.354 秒返回 Stage::Timeout。三者均无提交。另见 G6。 | C/run.cpp:544–562,666–673,835–868，C/engine.cpp:292–301 |
| F7 两个求解路径通过 | 环境为 4294967297、4294967296 且显式 0，或显式 2147483648、4294967296、4294967297，自动前端和 carry 都退出 3。record 未记录溢出查询。环境 123 配 0 得 -c 123，显式 17 优先。环境 −1、abc 均 3，显式 −1、1junk 和越界秒数均 2。另见 G7。 | T/ae_carry.cpp:71–82,124–142，T/ae_frontier.cpp:106–111,141，C/search.cpp:62–83 |
| F8 原例通过 | pred13 两个 cut 12 都为 +v27，−2、−1 两区间都通过。C++ 零轮、四轮和 Python 均先选 −2，cut 13 精确边通过，终端成功。pred 小例也都先选 −2。不同 terms 见 G5。 | C/run.cpp:162–174,199–204,314–346 |
| F9 标准库通过 | order 上次的两行库作为 repeat/affine-recover.jsonl 原地使用，返回 0，仍为两行，与原库及原 compressors 各自 cmp 相同。独立 separate 也使用和发布两行，恢复数及应用数均为 2。换用 one6 和外部 splice 后，旧三个子摘要消失。另见 G8。 | T/ae_frontier.cpp:240–249,299–304,317–324,364–377 |

## 新发现

### G1 · 阻断 · 公共 Engine 提交了和请求算术不符的成功

用 check 的原图 A，四个 PI、无门、唯一输出恒为 0，考察 bit 3。正常 in13 的 1×3 乘积最大为 7，closed=1。正常 in22 的 2×2 乘积最大为 9，closed=0。令四个 PI 都为 1，后者应得 bit 3 = 1。cross 直接交叉请求会被拒绝。以下先用真实 CaDiCaL、零轮、新工作区，再重跑默认四轮。

* bind5 的 mixed 将 in22 的 weighted-frontiers.json 换为 in13 对应文件，其他规格内容不变。Engine 为 d4ae469e 提交 closed=1，终端用 cut 1、窗口 3，word 为 [12,14,0]，expected=orig=0、rup_checked。in22 摘要的 reference_output_literal 仍为 32，total_after 仍为 4，实际表只有 3 项。新表 [0,10,1]、[1,12,1]、[2,14,1] 在增强图内全部合法，总和上限却只有 7。
* confirm 的 mixed1 直接 cp 原文件，不经 JSON 重写。samecount 则只把原 2×2 表中 after 最后一项 [2,16,1] 的列号改为 1，仍有四项，总和上限降到 7。diff -qr 均只报 weighted-frontiers.json 不同，两次都 closed=1。rebind 对这两份前沿分别重新运行 ae-discover，再用四轮 Engine。提交内的 candidate-input/frontier.json 与本次前沿逐字节一致，仍均在 cut 3 闭合，manifest 和终端同为 d4ae469e。C/candidates.cpp:1308–1322 核对 raw 和宽度后沿用摘要身份，重做候选也不能修复此错误。
* negcol 使用原本会失败的 po1。把 after 的两项 [0,1,1]、[0,7,1] 的列号改成 −1，信号和系数均不动。两项都被窗口过滤，7bc879dd 的 PO1 从 expected=6、有反例变成 expected=0、rup_checked、closed=1。A=B=1 即反例。

C/engine.cpp:57–154 核对身份元数据，270–304 复制材料并提交。C/run.cpp:112–127 只核图前缀和字面量，C/search.cpp:959–974 不核列的语义范围，C/search.cpp:164–173、C/run.cpp:479–482 直接按列过滤。C/frontier.cpp:1989–2017,2033–2050 在生产时模拟并记录了参考输出，消费时并未把 after 的算术绑定到该参考或请求。RUP 可正确证明被换掉的比较式。这些反例需要混用或异常输入，未发现正常自动建包自行产生该错误。

应在可信生成环节把图、规格和前沿内容一起绑定，在实际搜索副本上校验，校验每列范围和宽度，并用重建或可重放的变换核实 after 与请求参考值一致。仅增加总项数检查不足。

### G2 · 阻断 · 独立 CLI 仍用 PO 0 的成功给 PO 1 出回执

bind5 对同一 two 和同一份 PO1 候选执行 ae-carry。po1 返回 2，(output_index,orig,expected)=(1,0,6)。换成 F3 原来的 changed，只改顶层 output_index，退出 0，三元组变为 (0,6,6)，状态 rup_checked，身份仍是 PO1 的 7bc879dd。A=B=1 时 PO1 与 bit 0 不同。

T/ae_carry.cpp:142–164 直接进共享驱动。C/run.cpp:34–39,101–117,141–145,180–185 只核图身份、索引范围和候选的 input_sha256，533–535,563–589 组合实际 PO 和摘要身份。C/engine.cpp:125–135 的核对仅覆盖公共 API。应由两个入口共用同一份解析结果，核嵌入规格、实际位号、输出字面量和候选规格后再选择 PO。

### G3 · 高 · 不完整身份和非法记录仍可提交或使进程退出

* bind5 的 omit、nov 分别只删 po0 摘要 spec_sha256、spec_version。v64 只将版本 1 改为 18446744073709551617。P/input_spec.py:760–798 的 identity_matches 对三者均为 False。公共 Engine 三次均 closed=1，终端分别缺哈希、缺版本、携带超大版本，manifest 仍记请求身份。wrongorig 只将摘要 original_output_literal 从 6 改为 0 也通过，终端 orig=6。以上四例的位值仍正确。
* legacy 组合 in13 的摘要和权表与 in22 的其余材料，删掉摘要 spec、spec_sha256、spec_version 和 input-spec.json。尽管 input_widths 是 [1,3]，公共 2×2 请求仍 closed=1，终端无规格身份。Python 对无现代字段的记录也允许 legacy 回退。兼容回退不能独立保证算术正确。
* shortrow 仅改 po0 的 after 为 [[]]。Release ae-carry 退出 139，没有正常返回输入错误。C/search.cpp:966–972 按位置取三项前未核数组长度。

C/engine.cpp:74–91,104–124 区分显式 null 和缺键，且对版本先 get_si() 再比较。C/run.cpp:34–39 照抄原字段。应按原精度比较，要求现代身份完整，缺失的旧规格需有独立重建依据。三元组先核结构再取值。

### G4 · 高 · 备选只试第一条成比例的规则，仍漏一步解和两步解

沿用第四轮 gauss 的真门图，令 T=−v2−v6−v8+2v14，D=v8−v16，初始 T−D。v8 和 v16 都是同一 AND。span5 将规则设为 kD，leaves=[2,4]，传入真图并在探针另算整数和，逐个检查 span 和 recover_group_expression。

* k 为 1、−1、2、15、16 时，单规则可行，scale 为绝对值。17、−17、31 单独不可行，符合上限。**[17D,D]、[−17D,D]、[31D,D] 仍全部无解**，反序全部一步、scale=1。Python 对 [17D,D] 也返回 None。一步解存在可直接代回验证。
* 保留 gauss 前六条，把直接规则改为 v8−v28、v28−v16，v28 另接相同 AND。两条放末尾时 fit=0，放开头则两步精确。Python 在这两种排列也分别失败、成功。
* confirm 的 chain8 穷举上述两步版 8! 种顺序，两版均 30240 次成功，10080 次漏解，恰为两条桥接规则之一在末位。成功项均为 scale 1、两步、整数重放残差为 0。再把 v8−v18 拆成 v8−v30、v30−v18，v30 仍为同一个 AND，使原有绕行更长。detour 中 Python 两种顺序都选经 v28 的两步解，C++ 仍只在两条桥接规则排头时成功。这个差分只用绝对值不超过 2 的系数。
* 残差沿用 perm 的 T−D−v18+v20 和单条 D。C++ 保留初始行、scale=1、零步，Python 用 +D 只剩 −v18+v20。两者均可检查，C++ 可能扩大后续 SAT 依赖。

**回归归因。** 只把 search.cpp 换回 f48af94 链接同一探针，原 7! 成功 4320、漏解 720，D13 补齐全部。span5 的倍数用例和 chain8 的漏解集合两版相同。本轮未见备选分支新引入漏解或返回误解，证明的是仍有未解决的顺序依赖，不能推及任意规则库。

C/search.cpp:520–549 丢弃相关向量，559–588 的 match_single 遇到第一条成比例规则就返回，即使其分母仍超限。593–631,659–670 只再 finalize 一次。原基可行时仍优先用原解，原基不可表达时仍可保留原行。C/search_groups.cpp:288–315、C/search_edges.cpp:281–310 显示漏解影响组拟合，另有一般重写回退。未证明这些规则由默认提取器产生或整条搜索必败。应遍历到可重放且分母合格的匹配，再对小规模相关规则尝试有界组合。

### G5 · 高 · D13 新增的 offset 优先级可以使零轮漏闭合

order5 复用 pred13 的 AIG、规格和 cut 13 空项精确目标。26=x∧¬x 恒为 0，27 恒为 1。A 固定 1，B 高位 1，低 12 位任意，bit 13 必为 0。仅把 cut 12 两个区间改为如下记录。

| offset、terms | 进位区间 | 加第 12 列的 1 | 能否直接推到 cut 13 精确 0 |
|---|---|---|---|
| −2，[[27,2]] | [0,1] | [1,2] | 上界不通过 |
| −1，[[26,1]] | [−1,0] | [0,1] | 通过 |

实际 cut 12 进位恒 0，两个合法区间都 screened。单作业 Python 选 −1，cut 13 和终端成功。C++ 选 −2，零轮退出 2，最高精确 cut 0 已在窗口外，四轮时 extend-3 才用 −1 补回。只换回 f48af94 的 run.cpp 后，同一 CLI、同一表选 −1，零轮闭合，确认是 D13 回归。

P/carry_edges.py:541–542 排**目标**才先看 offset。559–561 排**前驱**以 terms 结尾，同 terms 才继承 latest 插入序。C/run.cpp:314–346 使用 state_order 和 stable_sort 正确，但把 offset 插到 terms 之前，随后按 jobs 截断。应照前驱键排序，保留完全同键时的插入序，同时回归 pred13 与 order5。

### G6 · 中 · 成功提交前仍可丢失截止时间，正的剩余秒数还会向下取整

* late5 用链接器包装本库 write_file，仅在写 terminal/result.json 前延迟 300 ms，随后调用原函数。真实求解器、wall_seconds=0.1、零轮。po0 约 0.305 秒后 **closed=1 且有 stage-manifest**，po1 约 0.304 秒后 Stage::Timeout、无提交。此处模拟的是慢文件系统，查询本身按时完成。
* budget5 对 po0 只让求解器前等 1.2 秒，默认每查询配置不变。总额 1.8 秒时约 1.002 秒便提交 closed=0，回执 timeout。总额 2.8 秒时约 1.207 秒成功。相同查询在前一预算内也有完成余量。

C/run.cpp:550–559 把剩余秒数截成 int 再至少取 1。C/search_edges.cpp:58–69,115–129 按整数秒杀掉超时子进程。最后一次轮询在序列化之前，C/run.cpp:590–599,666–673,835–839 成功时直接返回，852–868 的末轮询只覆盖未闭合。C/engine.cpp:290–301 不再复查。应传递单调绝对截止时间，在最后写入后和提交前检查取消与时限。边和细化的 C/run.cpp:366–369,397–417 仍按单次配置派发，不能把终端的修补外推为全阶段硬限时。

### G7 · 中 · 预算检查仍取决于调用入口

budget5 用原 po0 和记录 argv 后转交真实求解器的脚本。公共 Engine 对 0 不传 -c，2147483647 正常透传。4294967297 也透传，求解器日志限额却是 2147483647。18446744073709551615 完全没有 -c。四次均 closed=1。pub5 的固定 splice 加固定 repairs 路径对两个越界显式值均返回 0，该路径没有求解调用，影响限于参数校验一致性。

H/types.hpp:72–82 使用 uint64_t，C/engine.cpp:283–284 直接转有符号 long long，C/run.cpp:131–136 和 C/search_edges.cpp:115–123 未经过范围检查。T/ae_frontier.cpp:106–111,135–142 仅做解析和负值检查，C/frontier.cpp:1192,1742 在需要筛查时才调用 resolve_conflicts。应在入口、窄化之前校验上限，保持公共 API 的 0 表示无限额，CLI 的 0 继续按环境处理。

### G8 · 高 · 显式复用子目录时会先删输入，外部规则也会被改写

pub5 全程只用 order 的一次性副本。先向新目录传 order/cpp 的 splice/summary.json 和 repairs/summary.json，成功。再用 reuse 副本自己的这两份文件作输入并指定 --out reuse，退出 3，cannot read input file: reuse/repairs/summary.json。三个子目录中的结果文件均已消失。只换回 f48af94 的 ae_frontier.cpp 后，同样方式复用成功，应用两次。T/ae_frontier.cpp:213–217 先读 splice，240–249 递归清理三个子目录，251、271–273、300–302 才读规格、repairs 和恢复库。即使本次失败也已损失上次输入。应先解析所有输入并识别路径重叠，以新目录完成生成后再发布，避免在失败时改动上次结果。

另测标准两行库的非紧凑 JSON。pretty 原地重跑后内容等价但字节变化。widebank 将首条首个键 −1 加 2^32 得 4294967295，返回 0，重写出的库和压缩步骤均与未改的标准库字节相同。T/ae_frontier.cpp:153–174 对键先 get_si 再转 int，对 leaves 转 Lit，374–377 重新序列化，C/io.cpp:17–23 以 trunc 打开。标准原例保留了两行，但任意输入的原始字节没有保留保证。应拒绝越界键，原地同源库避免覆盖。只证实解码和发布差异，未推出错误恒等式通过局部真值检查。

## 更新的完整性矩阵

按单作业与 Python 默认流程比较。D9 的区间语义、D10 的恢复主循环和 D11–D12 的前端与证据修补都保留了可工作的路径。D13 的改动集中在边界校验、消元、顺序和发布，未补齐默认调度。

| 环节 | Python 参照 | C++ 和本轮证据 |
|---|---|---|
| 1 原图入口、规格、准备 | P/run_search.py:87–144，P/input_spec.py:760–798 | T/ae_frontier.cpp:208–238 支持自动起步。scripts/run_cpp.py:82–122 用固定记录。C/engine.cpp:222–260 仍需预制包，只接受单比特。G1–G3。 |
| 2 行几何、交换、符号、交叉项 | P/partial_product_model.py:8–107，P/booth_splice.py:41–99 | C/frontier.cpp:251–450,482–574。b4 的四模型、signed、swap、扩展位宽共 560 组几何和 token 通过。 |
| 3 特征、覆盖率和选模 | P/booth_candidates.py:109–164,202–264 | C/frontier.cpp:1390–1681。两批 384，含 triple、select、反相、twos、cross、支持和锥。front 与 next 的 11 对前端见下表。 |
| 4 分组、剔错、拆分、行选择 | P/booth_splice.py:138–165,202–307 | C/frontier.cpp:1683–1917。按长度和键分组，能删错再试、选方向与符号。rare、swap 对齐。独立模拟仍缺。 |
| 5 row_pairs | P/row_pairs.py:38–77,109–120 | C/frontier.cpp:1145–1326。扩图两批 640，原图 XOR 配对再筛。pair 找到 1，missing 找到 0，强制 radix8 缺 8、找到并通过 6。 |
| 6 规则、剥离、弱剥离恢复 | P/column_peel.py:10–62,83–127，P/recover_compressors.py:48–120 | C/frontier.cpp:648–941,965–1116，T/ae_frontier.cpp:290–325。假规则拒绝。reassoc、order 自动恢复 1、2 条。C/search.cpp:944–957 普通边仍按 affine、affine-four 顺序读。发布见 G8。 |
| 7 归一化和增强图 | P/sign_tail.py:29–91，P/run_raw_frontier.py:60–128 | C/frontier.cpp:575–646,1920–2055。常数、补边、NAF、有符号加数、重建模拟具备，780 组归一化通过。消费端仍有 G1。 |
| 8 候选与填空 | P/fit_sparse_carry_ranked.py:51–276，P/find_bracket.py:22–82，P/run_carry_discovery.py:49–165 | C/candidates.cpp:498–1019,1023–1285,1303–1561。prefix、常量、alias、局部 LP、OMP、整数回填、mid/grid、adaptive/gap 具备。b10 差分 PASS。迭代和节点预算不同于墙钟预算，部分区间表示不同。 |
| 9 边、组、停滞分裂 | P/carry_edges.py:128–320,385–486,541–584 | C/search_edges.cpp:164–383，C/search_groups.cpp:65–130,221–315，C/run.cpp:288–391。上下界、beam、组拟合、余因子具备。A 的 cut 2 保持宽 1。消元和前驱优先级见 G4、G5。 |
| 10 延迟末边、早期终端、第二遍 | P/run_search.py:145–185 | **默认缺失**。C/run.cpp:298–301,602–608,659–676 一开始就搜全部 cut。手工 exclude 延续到 extend，没有 300 秒早期终端和失败后解除延迟的第二遍。 |
| 11 endpoint 及末端补边 | P/run_search.py:22–62,186–194，P/carry_refine.py:191–253 | C/search_refine.cpp:433–559，C/run.cpp:397–417,610–657。递归、guard、桥具备。首次 refine 要显式开。H/detail/run.hpp:32–48 配 5 次、beam 16，Python 主流程 2 次、细化 beam 28。**缺从最近九列至多两个精确前驱用 beam 24 补边**，tail 只汇总。 |
| 12 四轮、extend、合并 | P/carry_recovery.py:12–36,70–110 | C/run.cpp:256–292,676–745，C/search_recovery.cpp:31–91。历史去重、桥写回。强制停滞时 0/1/2/3/4/默认轮分别有 0/2/3/4/5/5 次 endpoint 尝试。 |
| 13 传播、细化、放宽 | P/carry_recovery.py:90–118 | C/run.cpp:730–768，C/search_recovery.cpp:112–155。恢复时短链优先、成功即停、按锥放宽单位项。1×15 普通和放宽区间并存，try0-14-15 成功。 |
| 14 探列、bracket、再筛和再扩展 | P/carry_recovery.py:119–145 | C/run.cpp:770–827，C/search_recovery.cpp:94–110。按相对距离先偶后奇，至多六列，pool 380、双零误差、offset 减一。1×14 实走 0→4→14。无逐轮 bracket 文件，拟合读错只记 stderr。 |
| 15 终端及历史 | P/check_terminal.py:19–96，P/carry_recovery.py:145–151 | C/search.cpp:908–932，C/run.cpp:440–600,689–717,829–849。只选宽 0、距离小于 13、最多三项，同 cut 稳定。恢复窗口有新键才重试。tie 两端均选空项。时限见 G6。 |
| 16 独立终端分裂 | P/probe_terminal_split.py:24–69,157–229 | **非默认，未移植**。检索调用并复查 P/run_search.py:152–210、P/carry_recovery.py:145–151 均无此调用。C/search_edges.cpp:164–260 的边分裂没有对已存终端 miter 选 cut、分 masked/active 和回放的流程。此缺项不单独阻断。 |

**调度的实测影响。** fullmac2 的 Python 默认步骤包含 terminal-early，从 cut 3、offset 3 已成功，C++ 同例先到 cut 4、offset 3。A 的 Python 走了 edges-final、endpoint、tail 和恢复，两端终端都在 cut 1、0 遇到反例。早期成功时 Python 可以省掉末边，早期失败时还有近九列补搜机会。这里证实顺序与机会有差异，没有用这两例推断正例必然丢失。

**N11，低严重度诊断缺项。** P/booth_splice.py:279–289 在 splice 阶段单独模拟 640 次，写 combined.aig 和 top-mismatch.cnf。C/frontier.cpp:1907 固定记 640，1991–2025 对重建结果另做 900 次模拟。两次检查的对象、阶段和采样不同。swap 的两个摘要都记 640，只有 Python 有这两份产物。应记录实际执行的检查，独立列出重建次数。

## 差分与 Lean 最低验收

b3 从固定记录重建前沿，比较 weighted-frontiers、row-aliases、augmented.aig、compressors、input-spec 五份文件，四例各自逐字节相同。用 Python 和 C++ 各自的候选表穷举所有输入，exact 与 interval 约束违例都为 0。前三例候选表一致，unsigned MAC 的 cut 3 两个区间分别用 1−v92 与 1−v130。再给 Python 相同的 C++ 表跑边和终端，得到下表结果。另一次全自动前端对照的 11 组 candidates/results、splice/summary、repairs/summary 解析后相同，五份前沿也各自字节一致。

| 夹具 | 输入数 | 两端通过边数 | 同表终端 cut | 本轮独立 Lean 审计 |
|---|---:|---:|---|---|
| irr-simple-1x1-b0 | 4 | 0 | 0 | AffinityEngine.End2End.mult，10/10 |
| signed-mac-2x2-c2 | 64 | 6 | 4 | AffinityEngine.End2End.mac，34/34 |
| fixed-simple-4x3-a0-b5 | 64 | 7 | 5 | AffinityEngine.End2End.mult，31/31 |
| mac-u-2x3-c4 | 512 | 7 | 5、4、3 均反例 | 负例，257 组输出不等，首个输入字 5，未送审 |

b5 构建并检查 foundation，三个 scripts/run_cpp.py 从固定记录重新运行 C++ 搜索和证明生成，ae-audit 单作业编译、独立导入。三次均退出 0，c3 核对每份 audit/index.json 的 independently_audited=true、blocked=false、axiom_violations=[]，每项 pass 且 returncode=0。signed MAC 的 End2End.lean 与 Python 只有两处 F 写成 AffinityEngine.FreshWord.F 的文本差异。**三例满足 Lean 最低要求**。没有将这三个结论外推到异常包、整字或所有恢复路线。

## 命令及结果

在仓库根目录同一 Bash 会话顺序执行。下列块包含测试命令、探针和旧脚本的提取方法，旧报告中的 Bash 块按 0 起编号，b/a/c/d 分别对应第一至第四轮。环境取自 b0，明确设置 AFFINITY_ENGINE_CPUS=1、CMAKE_BUILD_PARALLEL_LEVEL=1、LEAN_NUM_THREADS=1、OMP/OPENBLAS/MKL_NUM_THREADS=1。支持相应选项的入口传 --jobs 1、--cpus 1，集成脚本沿用内置单作业参数。开始和收尾的允许列表均为 2，nproc 为 1，未改亲和性。所有替换、负例及目录复用均在新建临时目录内。表中退出码区分脚本末尾、被测程序和接口返回。省略只读翻页和轮询。

| 命令组 | 结果 |
|---|---|
| git、rg、构建、CTest、freeze、unit | 版本一致，冻结 diff 空。rg 未发现独立 split 被调用。配置、构建、测试、freeze、unit 均 0。编译有 T/ae_frontier.cpp:286 忽略 apply_repairs 返回值的警告。 |
| b1、b2 | 各 2，A 两端均有反例，全流程未闭合。 |
| b3、b4 | 各 0。chain 0，追加 unsigned MAC 的 run_cpp 为 2，外层为 1，diff.py 为 0。几何、token、归一化通过。 |
| b6、b7 | 各 0。空 beam 通过，无结论未误收，H1 的 scale 1/2 和 required={4,8} 残差复现。合并顺序 2、0、3，保留桥，采样对照通过。 |
| b8、b9 | 各 0。假规则、非法 PO 各 3，旧脚本再读未生成的文件报错。非法 model/rank 各 2，错误原图身份被拒。两端 try0-2-3 的 6 个查询通过，guard 14/15。 |
| b10–b13 | 均 0。候选差分 PASS，signed MAC 重跑两次 roster、edges、tail、terminal 各自 cmp 相同。36 列 mid 在 grid 前，超大系数和宽度报错。采样为 1024 点 offset 3，旧顺序临时对照为 1038 点 offset 1。no-cert 通过，真实上游 A 未闭合。 |
| a1 | 末尾 0。extra 的 same2/same3 成功后拒绝重用，clean 返回 2，旧脚本读空路线报 StopIteration。front/next 11 对通过。deep/rounds 的 1×14、1×15 首轮可闭合，强制停滞六次均 2。finaltests 的 fullmac2 为 0，超大 PO、cut 各 3。 |
| c1、c2、c4 | 均 0。check 的 early/late 各轮询 1/2 次，lost2/lost3 各 2/3 次均 timeout。零轮 1×14 未闭合，1/4 轮成功。bound 中 onef0 被拒，旧 Python 命令因没有该边索引返回 1，不用它判定错配。tie 两端一致，fault 注入异规格 tail/endpoint 均报 stale evidence，移走拟合输入报错后未闭合。 |
| gauss、api、other、supp、pred13、perm、finalchecks、slow | 结果见 F1–F9。初跑 supp 在 swapout 已拒绝后，新增的断言漏导入 pathlib，脚本 1，尚无 separate，cmp 2。补导入后从断言继续跑完，separate 两份 cmp 均 0。附录合入修正，另在新临时副本重跑修正后的完整 supp，退出 0，两份 cmp 都通过。其他脚本均 0。 |
| span5、order5、bind5、pub5、budget5、late5 | 均运行到末尾，脚本 0。子命令含预期失败及 G1–G8 的非预期行为，包括 shortrow 的 139。 |
| b5、c3、confirm、rebind | 均 0。三例独立审计通过，恢复库顺序 [4] 和 [9,8]。旧版本对照只替换指定翻译单元，其余都链接本次库。diff -qr 的两次 1 表示各只有一份文件不同，重新发现后两次 cmp 均 0。signed MAC 的 Lean 文本 diff 为 1。 |

### 1. 环境、构建与脚本提取

```bash
git status -sb
git rev-parse HEAD main
git log -3 --oneline
git diff --exit-code 4f06491 -- schemas tests/schema/validator.py search/lean_build_graph.py
git diff f48af94 HEAD --stat
rg -n 'probe_terminal_split' search/*.py scripts/*.py cpp || true
nproc
grep Cpus_allowed_list /proc/self/status
export D=$(mktemp -d /tmp/m5audit5.XXXXXX)
export CTEST_PARALLEL_LEVEL=1
python3 - <<'PY'
import os,re,pathlib
D=pathlib.Path(os.environ['D'])
for k,p in [('','b'),('2','a'),('3','c'),('4','d')]:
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
```

### 2. F1–F9 与旧例

```bash
sed -n '/^cat >"\$D\/replay"/,/^END_A4$/p' "$D/d0" | bash
for i in 1 2 3; do bash "$D/d$i"; done
sed -i 's@std::cout<<err->reason@std::cout<<to_string(err->stage)<<" "<<err->reason@g' "$D/api.cpp"
sed -i '/^ls slowrecover/,$d' "$D/slow"
sed -i '/^for f in \[.frontier/,/^PY$/c\import pathlib\nassert not pathlib.Path("swapout/search").exists()\nPY' "$D/supp"
sed -i 's/||p.back()==6//;s/if(p.back()!=6)bad++;/bad++;/;s/ok++;/if(z->steps.size()!=1||p.at(z->steps.front().first)!=6||z->steps.front().second!=1)bad++;ok++;/' "$D/perm"
sed -i '/^cmp repeat\/compressors/i cmp "$bank" ../order/cpp/affine-recover.jsonl;echo bank=$?' "$D/other"
sed -i "s/'zonef0','zonef6','zlit'/'zonef6'/" "$D/finalchecks"
sed '/^bash -x .*b5/,$d' "$D/replay" >"$D/pre"
sed -n '/^bash -x .*b5/,$p' "$D/replay" >"$D/lean"
bash "$D/pre"
bash "$D/compile" gauss && "$D/gauss-bin"
PYTHONPATH=search python3 "$D/gauss.py"
for f in api other supp pred13 perm finalchecks slow; do
 bash -x "$D/$f" >"$D/$f.log" 2>&1; echo "$f=$?"
done
cmp "$D"/{order/cpp,case/separate}/affine-recover.jsonl; echo separate=$?
for i in wordout gap changedpo swapout slowok slowbad slowrecover; do
 test ! -e "$D/$i/search" || echo "unexpected commit $i"
done
```

### 3. 规则与前驱

```bash
cat >"$D/span5" <<'END_A5'
set -e
sed '/ for(int i=0;i<=6;i++)/,$d' "$D/gauss.cpp" >"$D/span5.cpp"
cat >>"$D/span5.cpp" <<'CPP'
 Row T{{2,-1},{6,-1},{8,-1},{14,2}};
 auto mult=[](int k){return Rule{{{8,k},{16,-k}},{2,4}};};
 auto check=[&](std::vector<Rule> v){
  Rewriter rw(v,3,&g);
  auto z=rw.span(3,g,init,T);
  auto fit=recover_group_expression(3,g,init,G,rw);
  std::cout<<" fit="<<bool(fit)<<" span="<<bool(z);
  if(z){
   Row w=init;
   for(auto& [l,c]:w)c*=z->scale;
   for(auto [j,m]:z->steps)for(auto [l,c]:v.at(j).row)w[l]+=m*c;
   for(auto [l,c]:T)w[l]-=z->scale*c;
   for(auto [l,c]:w)if(c!=0)throw 1;
   if(z->rewritten!=T||z->scale<1||z->scale>16)throw 2;
   std::cout<<" scale="<<z->scale<<" steps="<<z->steps.size();
  }
  std::cout<<"\n"; return bool(z);
 };
 for(int k:{1,-1,2,15,16,17,-17,31}){
  std::cout<<k;check({mult(k)});
  std::cout<<k<<",1";check({mult(k),direct});
  std::cout<<"1,"<<k;check({direct,mult(k)});
 }
 Rule a{{{8,1},{28,-1}},{2,4}}, b{{{28,1},{16,-1}},{2,4}};
 g.push_back({4,2});
 std::cout<<"chain-last";r.push_back(a);r.push_back(b);check(r);
 std::rotate(r.begin(),r.end()-2,r.end());std::cout<<"chain-first";check(r);
}
CPP
bash "$D/compile" span5
"$D/span5-bin"
sed '/^for i in range/,$d' "$D/gauss.py" >"$D/span5.py"
cat >>"$D/span5.py" <<'PY'
g.append((4,2))
chain=[[(8,1),(28,-1)],[(28,1),(16,-1)]]
direct=[(8,1),(16,-1)]
for rows in [r+chain,chain+r,[[(8,17),(16,-17)],direct]]:
 print(recover_group_expression(3,g,{2:-1,6:-1,8:-2,14:2,16:1},G,Rewriter([dict(row=v,leaves=[2,4]) for v in rows])))
PY
PYTHONPATH=search python3 "$D/span5.py"
END_A5
cat >"$D/order5" <<'END_A5'
set -e
sed -e 's/p13c/q13c/g;s/p13p/q13p/g;s/p13t/q13t/g;s/p13f/q13f/g;s/r13/q13r/g' \
 -e 's/terms=\[\[27,1\]\]/terms=[[27,2]] if k==-2 else [[26,1]]/' "$D/pred"13 >"$D/terms"
bash -x "$D/terms"
cd "$D/case"
for i in 0 4; do grep -E 'path|status' q13c$i/edges/index.json; done
END_A5
```

### 4. 身份、列和发布

```bash
cat >"$D/bind5" <<'END_A5'
set -e
cd "$D"
PYTHONPATH="$S" python3 - <<'PY'
from pathlib import Path as P
import json,shutil
from input_spec import InputSpec,identity_matches
def clone(tag,src='po0'):
 shutil.copytree(src,tag)
 return P(tag)/'frontier'
for name in ['in13','in22','po0','po1']:
 f=P(name)/'frontier'
 print(name,(f/'weighted-frontiers.json').read_text(),(f/'summary.json').read_text())
for tag in ['omit','v64','nov','wrongorig','mixed','legacy','negcol','noliteral','offgraph','shortrow']:
 f=clone(tag,'in22' if tag in ('mixed','legacy') else 'po1' if tag=='negcol' else 'po0')
 p=f/'summary.json'; j=json.loads(p.read_text()); spec=InputSpec.from_obj(j['spec'])
 if tag=='omit':del j['spec_sha256']
 if tag=='v64':j['spec_version']+=2**64
 if tag=='nov':del j['spec_version']
 if tag=='wrongorig':j['original_output_literal']=0
 if tag in ('mixed','legacy'):
  for file in ['weighted-frontiers.json']:
   shutil.copyfile(P('in13/frontier')/file,f/file)
  if tag=='legacy':
   j=json.load(open('in13/frontier/summary.json'))
   for key in ['spec','spec_sha256','spec_version']:j.pop(key)
   (f/'input-spec.json').unlink()
 if tag in ('negcol','noliteral','offgraph','shortrow'):
  z=f/'weighted-frontiers.json';w=json.loads(z.read_text())
  if tag=='negcol':
   for a in w['after']:a[0]=-1
  if tag=='shortrow':w['after']=[[]]
  if tag in ('noliteral','offgraph'):w['after'][0][1]=-1 if tag=='noliteral' else 100
  z.write_text(json.dumps(w))
 p.write_text(json.dumps(j))
 print(tag,'py_identity',identity_matches(j,j['raw_sha256'],spec))
PY
for i in omit v64 nov wrongorig noliteral offgraph; do ./api-bin . "$i" "res$i" 0 two po0/frontier/input-spec.json; done
for i in mixed legacy; do ./api-bin . "$i" "res$i" 0 case/a.aig in22/frontier/input-spec.json; done
./api-bin . negcol resnegcol 0 two po1/frontier/input-spec.json
for i in po1 changed shortrow; do
 "$B/ae-carry" two --frontier "$i/frontier" --roster "$i/candidates/candidate-roster.json" --solver /usr/bin/cadical --jobs 1 --out "cli$i" --recovery-rounds 0 && echo "$i=0" || echo "$i=$?"
done
python3 - <<'PY'
from pathlib import Path
import json
for p in [*Path('.').glob('res*/search/terminal/result.json'),*Path('.').glob('cli*/terminal/result.json')]:
 j=json.loads(p.read_text())
 print(p,j.get('spec_version'),str(j.get('spec_sha256'))[:8],[(a['output_index'],a['orig'],a['expected'],a['status']) for a in j['attempts']])
PY
END_A5
cat >"$D/pub5" <<'END_A5'
cd "$D"
front5(){
 "$B/ae-frontier" order/a --input-spec order/s --model simple --solver /usr/bin/cadical --jobs 1 --cpus 1 --out "$1" "${@:2}" >"$1.log"; echo "$1=$?"
}
cp -r order/cpp reuse
front5 standalone --splice order/cpp/splice/summary.json --repairs order/cpp/repairs/summary.json
front5 reuse --splice reuse/splice/summary.json --repairs reuse/repairs/summary.json
ls reuse/{candidates/results,splice/summary,repairs/summary}.json
cp -r order/cpp widebank
cp -r order/cpp pretty
python3 - <<'PY'
import json,pathlib
for k in ['widebank','pretty']:
 p=pathlib.Path(k)/'affine-recover.jsonl'
 rows=list(map(json.loads,p.read_text().splitlines()))
 if k=='widebank':
  print(rows);rows[0]['row'][0][0]+=2**32
 p.write_text(''.join(json.dumps(j)+'\n' for j in rows))
 (p.parent/'before').write_bytes(p.read_bytes())
PY
for i in widebank pretty; do
 front5 "$i" --recover "$i/affine-recover.jsonl"
 cmp "$i/before" "$i/affine-recover.jsonl"; echo before=$?
 cmp "order/cpp/affine-recover.jsonl" "$i/affine-recover.jsonl";echo canonical=$?
 cmp order/cpp/compressors.json "$i/compressors.json";echo trace=$?
done
for v in 4294967296 4294967297; do
 front5 "high$v" --conflicts "$v"
 front5 "fixed$v" --conflicts "$v" --splice order/cpp/splice/summary.json --repairs order/cpp/repairs/summary.json
 "$B/ae-carry" two --frontier po0/frontier --roster po0/candidates/candidate-roster.json --jobs 1 --solver /usr/bin/cadical --out "highc$v" --conflicts "$v";echo carry=$?
done
END_A5
```

### 5. 预算与回执

```bash
cat >"$D/budget5" <<'END_A5'
set -e
sed '/^ if(argc>7)/c\ c.solver_path=d/"record5";c.budget.conflicts=std::stoull(argv[7]); if(argc>8)c.budget.wall_seconds=std::stod(argv[8]);' "$D/api.cpp" >"$D/budget5.cpp"
bash "$D/compile" budget5
cd "$D"
cat >record5 <<'SH'
#!/bin/sh
echo "$@" >> "$D/args5"
sleep "${PAUSE5:-0}"
exec /usr/bin/cadical "$@"
SH
chmod +x record5
for v in 0 2147483647 4294967297 18446744073709551615; do
 ./budget5-bin . po0 "cap$v" 0 two po0/frontier/input-spec.json "$v"
done
for seconds in 1.8 2.8; do
 PAUSE5=1.2 ./budget5-bin . po0 "wall$seconds" 0 two po0/frontier/input-spec.json 5000000 "$seconds"
 grep -E 'closed_by|status' "wall$seconds/search/terminal/result.json"
done
cat args5
END_A5
cat >"$D/late5" <<'END_A5'
set -e
sym=$(nm build/cpp/libaffinity_engine.a | awk '/ T .*detail10write_file/{print $3}')
cat >"$D/late5.cpp" <<'CPP'
#include <filesystem>
#include <thread>
#include <iostream>
using Path=std::filesystem::path;
extern "C" void realwrite(const Path&,const std::string&) asm("__real_" SYM);
extern "C" void testwrite(const Path&,const std::string&) asm("__wrap_" SYM);
extern "C" void testwrite(const Path& p,const std::string& s){
 if(p.filename()=="result.json" && p.parent_path().filename()=="terminal"){
  std::cout<<"slow terminal write\n";
  std::this_thread::sleep_for(std::chrono::milliseconds(300));
 }
 realwrite(p,s);
}
CPP
sed 's@c.solver_path=d/"delay";@@' "$D/api.cpp" >>"$D/late5.cpp"
bash "$D/compile" late5 "-DSYM=\"$sym\"" "-Wl,--wrap=$sym"
cd "$D"
for i in 0 1; do
 ./late5-bin . po$i "ioend$i" 0 two po$i/frontier/input-spec.json slow
 if test -f "ioend$i/search/stage-manifest.json";then echo committed;else echo discarded;fi
done
END_A5
```

### 6. 执行扩展探针、Lean 和历史对照

```bash
for f in span5 order5 bind5 pub5 budget5 late5; do
 bash -x "$D/$f" >"$D/$f.log" 2>&1; echo "$f=$?"
done
python3 -m unittest tests.schema.test_cpp_engine_p5 >"$D/unit.log" 2>&1; echo unit=$?
bash "$D/lean"
diff -u "$D"/chain/signed-mac-2x2-c2/{pyproof,cpp/proof}/End2End.lean || test "$?" = 1
cat >"$D/confirm" <<'END_A5'
set -e
git show f48af94:cpp/src/search.cpp >"$D/oldsearch.cpp"
git show f48af94:cpp/src/run.cpp >"$D/oldrun.cpp"
git show f48af94:cpp/tools/ae_frontier.cpp >"$D/oldfront.cpp"
cp cpp/tools/ae_carry.cpp "$D/oldcarry.cpp"
bash "$D/compile" oldcarry "$D/oldrun.cpp"
bash "$D/compile" oldfront
sed -e 's/r.push_back(direct);/g.push_back({4,2});r.push_back({{{8,1},{28,-1}},{2,4}});r.push_back({{{28,1},{16,-1}},{2,4}});/' \
 -e 's/4,5,6};/4,5,6,7};/' -e 's/miss++;bad++;/miss++;if(p.back()<6)bad++;/' \
 -e '/if(z->steps.size()/c\  if(z->steps.size()!=2||p.back()>=6)bad++;ok++;' "$D/perm.cpp" >"$D/chain8.cpp"
for f in perm chain8 span5; do
 bash "$D/compile" "$f" "$D/oldsearch.cpp"
 "$D/$f-bin"
 bash "$D/compile" "$f"
 "$D/$f-bin"
done
sed '/^for rows in/,$d' "$D/span5.py" >"$D/detour.py"
cat >> "$D/detour.py" <<'PY'
g.append((4,2))
r[:1]=[[(8,1),(30,-1)],[(30,1),(18,-1)]]
for rows in [r+chain,chain+r]:
 print(recover_group_expression(3,g,{2:-1,6:-1,8:-2,14:2,16:1},G,Rewriter([dict(row=v,leaves=[2,4]) for v in rows])))
PY
sed '/^ Rule a/i\ r.front()={{{8,1},{30,-1}},{2,4}};r.insert(r.begin()+1,Rule{{{30,1},{18,-1}},{2,4}});g.push_back({4,2});' "$D/span5.cpp" >"$D/detour.cpp"
bash "$D/compile" detour
"$D/detour-bin"|tail -2
PYTHONPATH=search python3 "$D/detour.py"
cd "$D"
cp -r order/cpp oldreuse
./oldfront-bin order/a --input-spec order/s --model simple --solver /usr/bin/cadical --jobs 1 --cpus 1 --out oldreuse --splice oldreuse/splice/summary.json --repairs oldreuse/repairs/summary.json >oldreuse.log
./oldcarry-bin case/p13.aig --frontier case/q13f --roster case/q13r --jobs 1 --out oldterms --solver /usr/bin/cadical --recovery-rounds 0
for i in mixed1 samecount; do
 cp -r in22 "$i"
 p="$i/frontier/weighted-frontiers.json"
 if test "$i" = mixed1; then cp in13/frontier/weighted-frontiers.json "$p"; else
 python3 -c 'import json,sys;p=sys.argv[1];j=json.load(open(p));j["after"][-1][0]=1;json.dump(j,open(p,"w"))' "$p"
 fi
 diff -qr in22 "$i" || test "$?" = 1
 ./api-bin . "$i" "out$i" 0 case/a.aig in22/frontier/input-spec.json
 grep -E 'expected|orig|status|closed_by' "out$i/search/terminal/result.json"
done
for i in changedpo wordout gap swapout slowok slowbad slowrecover; do test ! -e "$i/search"; done
for i in zonef0 zlit; do test ! -f "case/$i/terminal/result.json" && test ! -e "case/$i/edges/index.json"; done
END_A5
bash -x "$D/confirm" >"$D/confirm.log" 2>&1
cat >"$D/rebind" <<'END_A5'
set -e
cd "$D"
for i in mixed1 samecount; do
 mkdir "new$i"
 cp -r "$i/frontier" "new$i/"
 "$B/ae-discover" case/a.aig "new$i/frontier" --out "new$i/candidates" --jobs 1
 ./api-bin . "new$i" "default$i" 4 case/a.aig in22/frontier/input-spec.json
 cmp "default$i/search/candidates/candidate-input/frontier.json" "default$i/search/frontier/weighted-frontiers.json"
done
grep -h 'setting conflict' cap*/search/terminal/candidate-0/solver.log
python3 - <<'PY'
import json
from pathlib import Path
for path in ['defaultmixed1','defaultsamecount','resv64','resomit','resnov','resmixed','reslegacy','resnegcol']:
 root=Path(path)/'search'
 m=json.loads((root/'stage-manifest.json').read_text())
 t=json.loads((root/'terminal/result.json').read_text())
 print(path,m['spec_sha256'][:8],m['spec_version'],t.get('spec_version'),t['closed_by_external_screen'],[(a['candidate']['cut'],a['expected'],a['orig']) for a in t['attempts']])
PY
END_A5
bash -x "$D/rebind" >"$D/rebind.log" 2>&1
cat "$D"/{api,other,supp,pred13,perm,slow,span5,order5,bind5,pub5,budget5,late5,unit,verify,confirm,rebind}.log
```

## 签核结论与交付

**退回。** 优先修复 G1、G2，确保请求、执行的算术、实际端口和提交身份一致。同步保护复用目录中的输入，按 Python 前驱键排序，补齐规则备选、截止时间和数值校验。默认调度还需补上延迟末边、早期终端、第二遍和近九列补边。独立终端分裂和 N11 单列跟踪。本轮是指定样例和扩展探针的独立审计，未执行全量 M5 发布矩阵。

复现到此结束。附录七个 Bash 块均通过 bash -n，八份内嵌脚本核对通过。交付前重跑 CTest 10/10，冻结路径无差异，暂存区仅本文，空白检查通过。以下为交付命令。

```bash
ctest --test-dir build -j1 --output-on-failure
git diff --exit-code 4f06491 -- schemas tests/schema/validator.py search/lean_build_graph.py
env -u OMP_NUM_THREADS nproc
grep Cpus_allowed_list /proc/self/status
git add -- docs/M5-cpp-search-audit5-report.md
git diff --cached --check
git diff --cached --name-only
git commit -m "M5 CPP search audit 5: document false closures and D13 regressions"
git status -sb
```
