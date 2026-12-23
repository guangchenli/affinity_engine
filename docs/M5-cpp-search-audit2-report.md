# M5 C++ 搜索链第二轮独立审计

**退回。** 本轮检查的是搜索的完整性与正确性。上一轮的恒零反例在干净工作目录中已正确拒绝，复用输出目录后却可因旧桥误报 screened（N1）。恢复阶段的 bracket 调用仍然读不到前沿，原始图的 XOR 修复也被合成的参考门遮蔽。前者影响停滞后的默认恢复，后者影响无记录的自动前沿。

审计时间为 2026-12-23。工作树分支 `guangchenli/m5-cpp-search-audit2`，初始 HEAD 和本地 main 均为 `d9ab7fd4acff1d8a261443c926496db2620192a7`，含 D9 `6c52fac`、D10 `d4a0aeb`。对照 `docs/M5-cpp-search-audit-report.md` 的 `4f06491` 及 `docs/M5-d9-fix-report.md`、`docs/M5-d10-fix-report.md`。行号均指所审 HEAD。源码路径用 C 表示 `cpp/src/`、T 表示 `cpp/tools/`、P 表示 `search/`。复现实验编号 B1、B2、B3、B4、C、D、D2、E、F、F0、G 沿用上一轮附录。仅提交本文。依赖、测试及临时探针见附录。

## 本轮发现

### N1 · 阻断 · 旧 endpoint 能使 A 错误闭合

附录 `extra` 用 **同一份恒零 raw** 先按 1×3、再按 2×2 的 bit 3 搜索。两种规格都有 4 个 PI，raw SHA 相同，spec SHA 前缀分别为 `f739e153`、`d4ae469e`。第一种乘积最大是 7，第二种可达 9。所有桥都由真实 CaDiCaL 和 RUP 筛查生成，未手改历史。复现在独立 CLI 复用输出目录的场景，未推断 Engine 的新建 stage 也会继承旧目录。

1. **same3**。先用 1×3 前沿、cut 2 空项区间和 cut 3 精确零，指定 `--refine --exclude-cut 3` 生成 screened 桥。再在同一 out 上用 A 的 2×2 前沿和 **ae-discover 原表**，只加 `--refine`。新表无可细化对，旧索引留存。结果从全新目录的两次反例变成 cut 3 精确零、`rup_checked`、退出 0。即使 read_route 也能串起形状相同的 0→1→2→3，桥却证明了另一规格。
2. **same2**。先让 1×3 的区间 1→精确 2 生成旧桥。换 2×2 和 seed3 表，第二次 **不传 refine**。这里 cut 3 零是故意提供的待筛错误假设。全新目录 clean 返回 2。复用时首轮从 0 试 3 失败，终端得到反例，随后 `extend-2-cut3-1-via2-0` 从旧精确零出发通过，恢复终端返回 0。read_route 报 `missing checked path to carry state (1, 1, 0, ())`。这一路直接经过 D10 新循环。

C/run.cpp:71–72,99–115 允许已有目录。C/search_refine.cpp:435–445,479–485,531–553 只检查本次输入，旧历史未绑定，且无尝试时不刷新索引。C/run.cpp:508–530,554–559 直接追加 endpoint 目标。C/search_recovery.cpp:52–67 不核对 endpoint 身份与来源，C/run.cpp:189–205,596–619,698–709 再导入状态并直接把合并列表送终端。329–348 的可达性检查没有覆盖这些入口。对照 P/run_search.py:85–88 的新目录要求、P/carry_edges.py:529–535 的延续身份检查。建议把本轮证据与输入文件分开，拒绝未明确恢复的已有搜索子目录。合并时核对 raw、spec、当前已筛来源和回执所属运行。终端统一检查来源。两次测试只证明搜索误报。

### N2 · 高 · 恢复期 bracket 总是读错路径，正例漏闭合

C/run.cpp:646–666 将 cut 先标为 probed，再传 `in.frontier / "weighted-frontiers.json"`。C/candidates.cpp:1023–1036,344–345 需要目录并再次拼接文件名。异常被 catch 后丢弃。对照正常发现传目录的 C/candidates.cpp:1394–1401。deep 直接调用同一 C++ 库，A、cut 3、pool 380 传目录得到 offset 1、训练和压力各 0 错。传驱动实参得到 `cannot read input file: …/f/weighted-frontiers.json/weighted-frontiers.json`。A 的 Python recovery-roster 多出 cut 3、offset 0 的区间，C++ 没有。二者最后同为 unclosed，单看结论会漏检。

**改变结论的对照**。h4.py 用 15 PI、无门、输出 0 的合法 1×14 最高位，给双方相同的稀疏表，仅有 cut 14 精确零。该位必为 0。首边跨度 14 超过普通窗口，起点也不在终端窗口。Python 原版 recover 第一轮在 2、4、6、8、10、12 获得区间，`try0-4-14` 成功，终端 cut 14 通过。C++ 默认四轮上限，base 无边、退出 2。仅将 Python 已扩充的候选表交给相同 C++ 驱动，plus 恢复首轮得同一座桥，终端退出 0，read_route 回溯 0→4→14。这里隔离的是给定候选表后的搜索，常规 discovery 可能自行找到更多精确点。应改传目录、显式报告拟合异常，并区分失败和无解。

### N3 · 高 · 去重丢失放宽资格

C/run.cpp:54–62,622–642 只用 cut、offset、terms 比较，忽略了 C/run.cpp:148–153,229–231 用来决定 16 列窗口的 `relaxed_from_exact`。P/carry_recovery.py:112–118 比较整条记录，P/carry_edges.py:541–555 在去重状态之外收集放宽资格。

rounds 的 1×15、bit 15，唯一门 34 为 x∧¬x。表中 exact 14 为 +v34、exact 15 为 0，另有普通 interval-mid 14、offset 0、空项。Python 放松后追加同值带标记的区间，直接跨到 14，桥到 15，首轮闭合。C++ relax-base 没有边，退出 2。**仅删掉那条普通区间**，C++ nodupe 反而能补出放宽区间，`extend-0-cut14-1-via0-0` 成功，`try0-14-15` 后闭合。传 Python 扩表亦闭合。N2 使其他后备路线也不可用，此对照独立定位到第一轮 relax。建议同状态合并资格。

### N4 · 高 · row_pairs 的 XOR 分支不可达

P/row_pairs.py:38–46,60–77 在扩图上算签名，仅把原图的常量、PI、门列入可选表。C/frontier.cpp:1113–1131,1166–1212 用 make_rows 后的门数同时限定查表和枚举。任一 reference 自身及其反相已在表中，必进 wire 分支。即便算出 XOR 对也不会用。C/frontier.cpp:1216–1231 确实运行求解器，但若比较的是同一字面量，根恒为 0。该问题还改变 named 和弱剥离门槛（526–539,901,933–935）。

| front.py 用例 | Python | C++ |
|---|---|---|
| missing，1×1，无 AND，强制 simple | missing 1，found 0 | found 1，exact_RUP 1，拿合成参考自证 |
| pair，1×1，原图只有 `6 = A ∧ ¬B` | 识别 `A ⊕ 6 = A ∧ B`，choice 为 xor 2 6，根 21 | candidate_count 同为 1，选 wire 8，group 为 [0,0,8,8]，根 0。原图最大正字面量只有 6 |
| signed MAC 强制 radix8 | 8 个缺槽找到 6 个，包括 xor 4 14 | 找到 8 个，前三个为 wire 319、325、328 |

后两例的 weighted-frontiers、row-aliases、augmented.aig 和 compressors 均有差异。pair 的 before 从字面量 13 变为 8。不同实现的等价表示不直接构成算术假证。建议保留扩图用于模拟和 miter，限制候选只取原图。

### N5 · 高 · 自动入口先取输出再检查边界

T/ae_frontier.cpp:190–207 在检查 PO 数前已调用 booth_splice。C/frontier.cpp:1806 直接索引 `outputs[s.output_index]`。extra 在 A 中去掉 splice，改用 solver 自动发现。index 1 虽最终退出 3，却已在 splice/summary.json 写出越界读取的 original_output=32507（本次观测值不保证稳定）。index 1000000000 在本机 Release 退出 **139**。这解释了为何只复跑 D 的带 splice 路径无法覆盖。应在自动发现之前检查实际 PO 数。

### N6 · 中 · 取消和超时在恢复期被当成普通未闭合

C/run.cpp:217–220 返回 1 或 2，但 611,618,638,690,694 仅 break，599–603,712 读取的 abort_code 没有被赋值。269 也只处理取消。deep 在 A 的首个 terminal/result.json 出现后分别触发 cancelled 和 remaining_seconds=0，均得到 `cancelled=0 timed_out=0 unclosed`。C/engine.cpp:60–71,137–150 依赖这两个标记决定丢弃或提交。建议统一传播轮次返回码，并在细化、拟合前后轮询。

### N7 · 中 · Booth 筛选的失败分支与预算不等价

- more.py 的 rare 在 1×15 上用极少数输入才不相等的候选 `a0 ∧ (b0 ∧ ¬(b1 ∧ … ∧ b14))`，另有真候选 a0∧b1。双方签名发现一致。Python 在组 1 SAT 后记录 refused [[0,0]]，组 2 验过真项。C++ 二分后在组 3 才验过真项，只落盘成功组。row_pairs 再筛都得到 SAT，C++ 的 bad 仍为空。P/booth_splice.py:138–165,225–255 对 SAT 剔除坏项，子组追加队尾。C/frontier.cpp:1695–1735,1776–1788,1248–1254 不提取坏项且每次重新排序。默认 64 组有预算耗尽时漏选的风险，本例实际消耗多一组，未观察错误接纳。
- next 中透明记录 argv 再 exec 真实求解器。无环境覆盖时 `--conflicts 0` 仍给 splice 和 repairs 传 `-c 5000000`。C/frontier.cpp:1140–1145,1225,1675–1680,1708 和 C/search_edges.cpp:111–123 将零回退到固定默认。P/solver_budget.py:12–35 零回退环境或时间。另见 T/ae_carry.cpp:77 的 stoi，extra 中轮数 −1 静默跳过，1junk 按 1 执行，均退出 2 并生成结果。P/run_search.py:76,83–84 拒绝非法值。

### N8 · 中 · 大整数仍可在发现以外被改值

finaltests 把 A 的 roster 中唯一 exact.cut 改为 4294967297、清空 interval、关闭恢复。C++ 实际筛过 cut 1，终端因 A 退出 2。另传 4294967296 给带 splice 的 output-index，退出 0，summary 为 PO 0。见 C/search.cpp:22–23,43–45 与 T/ae_frontier.cpp:94–98,156–166。建议在转为目标类型之前统一做范围检查。

### N9 · 中 · group 消元仍可错过精确表示

deep 沿用上一轮 C 的重复门与初始行，规则改为 `v8−v18` 和 `v16−v18`。Python 取系数 +1、−1，得到 T，required 为空。C++ 0 步，required 4、8。C/search.cpp:472–503 要求不能引入更高节点，所以两条都被跳过，剩余量直接留在 SAT。P/carry_edges.py:261–279 先求全局 L1，失败再最小化残差。是可消项的遗漏，未观察不合法重放。

### N10 · 中 · 自动恢复的规则顺序和落盘

reassoc 确实触发弱剥离。两端均恢复一条，消耗 10、12 得 19、24，source_rule=4，真值表验证通过。Python 保存 affine-recover.jsonl，C++ 未保存该组规则。C++ 的 affine.jsonl 已合入增强图规则，不能直接当作原始 peel bank。order 故意让列 3 在列 2 之前被发现，两个半加器均恢复，按列 2、3 观察 source_rule，Python 为 9、8，C++ 为 8、9。P/recover_compressors.py:48–60,93–120 按首次插入遍历，C/frontier.cpp:952–963,989–990 用有序 map。T/ae_frontier.cpp:245–275,290–314 对照 P/run_raw_frontier.py:199–215。此处影响按编号交叉回放和证据自包含，两个实例的加权前沿一致。建议输出实际 peel 规则库及分段边界。

### N11 · 低 · splice 摘要与实际检查有出入

swap 使用仓库 radix4-4x3-swapped、bit 5。两端都选 radix4、交换、math_sign_rows=[0,1]。Python signs=[215,0]，C++ 为 [399,0]。C/frontier.cpp:1795–1796 未采用 accepted 的物理符号，实际构造前沿在 476–479 使用物理符号，五个前沿文件仍相同。另在 1822 固定写 reference_simulation=640，未执行 P/booth_splice.py:257–289 的独立模拟和诊断建图。后续 900 次重构模拟实际存在，不能据摘要算成两次独立验证。

## 上一轮逐项裁决

| 项 | 本轮结果与复跑证据 | 源码依据 |
|---|---|---|
| A | **原例通过**。上一轮 §1 的恒零 2×2，输入 3、3 时第 3 位应为 1。前沿和发现均成功。cut 2 保留 width 1。C++、Python 终端都退出 2，closed=false，依次对 cut 1、0 返回两条 `counterexample_to_local_abstraction`。E 的 emit 退出 2。G 换真实上游记录，五个文件、候选和终端对照通过。signed MAC 末边 `cut4-5-via3-0` 从 cut 3、width 0、offset 3 出发，6 条全过。终端 cut 4、offset **3** 与本次 Python 同表结果一致。未复现 D9/D10 所写的 offset 1。F 中可用旧采样得到这个偏移。 | C/search.cpp:43–86,789–800，C/run.cpp:127–145,238–258,329–360 |
| H1 | **原三例通过，算法部分等价**。C 的单规则依次得到 +1 步、scale 2 且 +1 步、空步且 required={4,8}。前两次均到达 T。双规则反例见 N9。 | C/search.cpp:442–550，C/search_groups.cpp:290–315，P/carry_edges.py:239–294 |
| H2 | **通过**。C/E 的 /bin/false 未闭合且未抛异常。cut 6 下 zero、one、cover 的根分别为 0、1、0，两支无结论。现传入节点号 3，扇入按值复制。 | C/search_edges.cpp:164–190,211–221 |
| H3 | **通过**。C 的两端状态顺序 2、0、3，保留桥 a，未收入失败记录。探列 7、9、11、13、15、4，放松去掉 14，offset 为 −1。合并已接入驱动。 | C/search_recovery.cpp:31–91,94–155，C/run.cpp:596–695 |
| H4 | **未通过**。四轮循环存在，初段调度见矩阵，恢复期反例见 N1–N3。 | P/run_search.py:145–210，P/carry_recovery.py:70–151，C/run.cpp:496–713 |
| H5 | **通过**。D 的假规则 2 在列 1 被真值表拒绝，退出 3。原附录接下来读不到未生成的 compressors.json，另以原四个字面量直接重跑 Python 校验，同样拒绝。 | C/frontier.cpp:687–757,869–880，P/peel_miter.py:23–30 |
| M1 | **通过**。B1/F 的 signed MAC cut 4 恢复为 94 列，1024 样本，`3−v126−v128−v216`。临时 Python 旧采样对照仍为 24 列 local-lp、1038 样本，`1+v144−v146+v232`。局部样本由两批各 512 随机点及一次特殊向量组成。 | C/candidates.cpp:552–568，C/search.cpp:704 起，P/fit_sparse_carry_ranked.py:51–60 |
| M2 | **原例通过，自动入口有缺口**。D 带 splice 的非法 PO 退出 3，B4 的 beam 0 退出 0 且 screened。 | T/ae_frontier.cpp:190–207，C/search.cpp:279–286 |
| M3 | **原例通过，限发现入口**。E 的 2^64+1 系数报 integer out of range，未产生伪 prefix-bound。2^32+1 宽度被拒。不能外推到所有接口，carry 另读 cut、width、列号、literal 时仍有 get_si 后窄化，长整型列和也无溢出检查。 | C/candidates.cpp:328–355,1065–1078,1308–1316，C/search.cpp:22–23,45–66,837–843 |
| M4 | **通过**。D 的 wrong 摘要普通路径 C++ 退出 3，Python 2。只证明 roster 与 raw 的绑定。 | C/run.cpp:117–125,497 |
| M5 | **首轮通过，默认整次命令仍会放宽**。D2 的 max-window 1 无开关，Python 独立边筛查 0 次，C++ 多一条 `extend-0-cut2-0-via0-0`。恢复期主动允许放宽符合 Python recover 的调用约定，不能据首轮断言整个命令都遵守窄窗口。 | C/run.cpp:148–153,229–231,498,611，P/carry_edges.py:543–561，P/carry_recovery.py:83–88 |
| M6 | **通过**。G 一次尝试双方都先用空项源，桥 2→3 成功。重复父边按首个成功记录入表。 | C/search_refine.cpp:460–466,513–535，P/carry_refine.py:227,243–244 |
| M7 | **原路径处理已修**。A 的空格目录仍退出 2，原因是实反例。D 的 1×1 第二次运行沿用坏 SHA，求解前已被拒，另测正确表，求解器、检查器、输出目录同时含空格，退出 0。 | C/search_edges.cpp:29–54,111–157 |
| M8 | **原例通过**。D 负预算和 abc 均退出 2，有参数名。HiGHS 整数范围已检查，仍未检查每个选项设置的返回值。 | T/ae_discover.cpp:21–30,59–79，C/candidates.cpp:188–212 |
| M9 | **通过**。D2 相对路径的三个链接在两端全部可读。 | C/candidates.cpp:1324–1337 |
| L1 | **通过**。F 的常量及 alias 各一次，adaptive-0 成功。gap 的已知 alias 判断方向已修，静态确认。 | C/candidates.cpp:1443–1450,1497–1502,1542–1549 |
| L2 | **原例通过**。E 的 36 列两端 35 个 exact，18、24、26、28 等同 cut 均 mid 在 grid 之前。signed MAC 末边编号恢复为 5。后续 terminal 同 cut 仅比较 cut，未保证与 Python 插入序相同。 | C/candidates.cpp:1344–1354，C/run.cpp:127–145,164–170，C/search.cpp:798–800 |
| L3 | **通过**。F0 的两端 try0-2-3 均 screened，guard 14、15，六个查询通过。去除 C++ 多出的 original_sha256 后对应 JSON 相同。F 追加 no-cert 后无 *.lrat.zst。 | C/run.cpp:317–326，C/search_refine.cpp:453–458 |
| L4 | **通过**。D 的 model bad、rank bad 均退出 2。 | T/ae_frontier.cpp:110–117 |
| L5 | **恢复采样通过**。C 的 carry 序列均为 0000010001010010，跨字长 5120 点 cmp 一致。前沿独立 900 次模拟仍用另一发生器。 | C/search_groups.cpp:141–170，P/carry_samples.py:7–14，C/frontier.cpp:1906–1928 |

## 完整性矩阵

范围以默认 Python 搜索链为准。命令行前沿工具、固定记录的集成脚本、公共 Engine 分列。动态差分只证明所列输入，静态核对不等于所有分支已跑到。

| 环节 | Python 参考 | C++ 对应与本轮判断 |
|---|---|---|
| 入口 | P/run_search.py:114–147 | T/ae_frontier.cpp:180–235 支持无 splice 的 raw 自动入口。scripts/run_cpp.py:82–121 仍传固定记录。C/engine.cpp:104–137 要求已准备的 frontier 和 candidates。不能用后两者验收自动发现。 |
| 行几何、交换、signed 修正和 cross | P/partial_product_model.py:8–107，P/booth_splice.py:41–99 | C/frontier.cpp:215–416,450–540。B2 560 组行和 token、合计 780 组归一化通过。 |
| 原始特征和模型选择 | P/booth_candidates.py:109–164,202–264 | C/frontier.cpp:1329–1619。两批 384，triple、select、unsigned_mag、两种 sign、magnitude、两种 inverted、twos、cross，正反极性、前六命中、锥和 support 破平。按覆盖率取首个最大值，simple 仅直接方向。front、more 共 11 例 candidates/results.json 解析相等。可选逐特征 sat-budget 不在默认路径。 |
| 分组、选行 | P/booth_splice.py:202–257,279–307 | C/frontier.cpp:1622–1831。按方向、行、符号分组，先看位命中数，平分时看 math 是否有 exact。四个自动样例摘要一致。SAT、队列、预算与诊断见 N7、N11。 |
| row_pairs | P/row_pairs.py:38–77,109–120 | C/frontier.cpp:1080–1274。两批 640，按 slot 跳过已有 exact 和超界项，前 3 个同签名候选，按 max、sum 选 XOR 的代码存在。重筛实际执行，配对范围错误令 XOR 不可达，见 N4。实验 xor3、xor_and 关闭。 |
| 剥离与自动恢复 | P/column_peel.py:10–62,83–127，P/recover_compressors.py:37–120 | C/frontier.cpp:611–908,933–1072，T/ae_frontier.cpp:258–276。simple 且无外部 recover，应用数低于 max(1,slots/4) 时按列枚举二、三元组，种子 4913、256 位签名、至多六叶、方向检查、穷举后重剥。fixed 独立 helper 三条逐条相等，自动路径未触发。reassoc 自动触发一条，order 两条，见 N10。 |
| 归一化、增强图 | P/sign_tail.py:29–91，P/run_raw_frontier.py:60–128 | C/frontier.cpp:543–610,1835–1965。补边、NAF、独立模签名、加数和重建模拟在位。L5 的前沿采样差异仍在。 |
| 候选 | P/fit_sparse_carry_ranked.py:51–276，P/find_bracket.py:22–82，P/run_carry_discovery.py:49–165 | C/candidates.cpp:497–1019,1023–1285,1303–1561。结构零、constant、alias、局部 LP、OMP、整数拟合及回填、mid/grid、adaptive/gap 均有。C++ 使用迭代和节点预算，Python 有时间上限。实测 B1、D2、E、F，未穷尽长空档或救援池。 |
| 边、分组与停滞 | P/carry_edges.py:128–320,385–486 | C/search.cpp:279–550，C/search_groups.cpp:65–130,221–315，C/search_edges.cpp:164–260,271–383。有 beam、组拟合、上下界及余因子，H1–H2、N9 说明差异。 |
| 延迟末边、早期终端、第二遍 | P/run_search.py:145–191 | **缺失自动调度**。C/run.cpp:212–225,496–532 首遍所有 cut，exclude 对每轮均有效。signed MAC 完整 Python 运行 terminal-early 从 cut 3 闭合，未跑 edges-final。C++ 直接做到 cut 4。同表单独边检查则双方都到 4。 |
| endpoint 和 tail | P/run_search.py:22–62,186–194，P/carry_refine.py:191–253 | C/run.cpp:307–327,504–550，C/search_refine.cpp:433–559。有 guard、递归、直接余项和桥汇总。初始 refine 需开关，恢复按次数触发。默认 C++ 次数 5、beam 16，Python 主驱动 2、细化脚本 beam 28。**没有** final_edges 近九列、至多两条精确前驱的补边。 |
| 四轮、extend、merge | P/carry_recovery.py:12–36,70–110 | C/run.cpp:178–217,569–619，C/search_recovery.cpp:31–91。真接入，保存已尝试对，延续目录按累计次数编号。rounds 的四轮和默认控制一致。已有目录及中断见 N1、N6。 |
| refine、传播、relax | P/carry_recovery.py:90–118 | C/run.cpp:307–326,610–644。extend、首次成功即停、偏好短链、新状态后再延伸都有。plus 和 nodupe 证明桥、写回及终端重试有效。放松去重见 N3。 |
| probe、bracket、screen、bridge、onward | P/carry_recovery.py:119–145 | C/search_recovery.cpp:94–155，C/run.cpp:646–696。先偶后奇、每批至多 6 列，pool 380，零训练和压力错误且 offset 减 1 的代码存在。N2 导致正常文件布局下无新 bracket，后续三步仅能重用已有表。没有 Python 的逐轮 bracket 文件和最高列日志。 |
| 终端与历史 | P/check_terminal.py:19–96，P/carry_recovery.py:145–151 | C/search.cpp:789–809，C/run.cpp:354–493,575–588,698–712。窗口 13，至多三个精确状态，重试按新增窗口内精确键触发。plus 的旧结果已保存到 terminal-attempts/recovery-1-terminal。N1 表明恢复终端可绕开来源检查。 |
| 独立终端分裂 | P/probe_terminal_split.py:24–69,157–229 | **未移植，非默认**。在 search、scripts 的 Python 源中检索模块名无调用，核对 P/run_search.py:152–210 与 P/carry_recovery.py:147–151 仅重跑普通 terminal。损失的是用户另行加载已保存 miter，按锥节省选择 raw cut、拆 masked/active 并生成回放的能力。H2 的边分裂不能替代它。此项不单独阻断默认路径。 |

### 预算、稳定性和证据

- rounds 以 1×14、区间 1 至 13、exact 14、每次调用最多一次细化、128 点和 /bin/false 强制停滞。轮数 0、1、2、3、4、默认下，从哪些 cut 尝试 14 依次是 13，13 至 10，13 至 9，13 至 8，13 至 7，13 至 7（均降序）。endpoint 累计次数分别为 0、2、3、4、5、5。首轮含 bracket 后的额外 bridge。全部退出 2，未把无结论记成成功。这里测的是调度次数。
- B1 的四例按相同 roster 复跑 Python carry_edges、check_terminal。按 1×1、fixed、signed MAC、unsigned MAC 排列，分别穷举 4、64、64、512 组，双方全部 exact 和 interval 的实际 carry 约束违例为零。通过边数 0、7、6、7，终端依次为 0、5、4 闭合及 5、4、3 全失败。unsigned MAC 的原始 PO 0 与指定位 5 在 257/512 个输入不符，首个字为 5。其区间 cut 3 的 1−v92 与 1−v130 是替代表达式。以上四例固定记录的五份前沿文件均逐字节相同。
- 另跑无记录自动入口与完整 run_raw_frontier。四例独立选择的模型依次为 radix8、simple、simple、simple。每例 candidates、splice、repairs 三份 JSON 解析相等，五份前沿逐字节相同。五份指 weighted-frontiers.json、row-aliases.json、augmented.aig、compressors.json、input-spec.json。四例覆盖不了 N4。pair 重跑四份 JSON 逐字节稳定。signed MAC 连跑三次候选、边、tail、terminal 稳定。A 重跑及空格目录 terminal 逐字节相同。稳定只说明本机重复性。
- 另有输出位置副作用。C/run.cpp:572–573,637,688 在输入 roster 旁写 recovery-roster.json。A 中 `--out c` 实际同时写 `r/recovery-roster.json`。共享输入目录下不同运行会共用该文件，独立 CLI 需要对输入目录有写权限。建议改写到本次输出内。

## Lean 最低验收与结论

B3 用本次构建的工具，通过 scripts/run_cpp.py 生成 Lean 并由 ae-audit 编译、独立审计。读取三份 audit/index.json，均为 independently_audited=true、axiom_violations=[]。

| 例 | 退出码 | audit_theorem |
|---|---:|---|
| irr-simple-1x1-b0 | 0 | AffinityEngine.End2End.mult |
| signed-mac-2x2-c2 | 0 | AffinityEngine.End2End.mac |
| fixed-simple-4x3-a0-b5 | 0 | AffinityEngine.End2End.mult |

B1 中 signed MAC 对照源码差异限于 End2End.lean，不影响以上验收。三例使用固定前端记录，未据此推断所有恢复路线均可生成证明，也未扩展 Lean 细节审查。

**C++ 搜索链退回。** 先消除跨运行误闭合并给 same2、same3 增加必须拒绝的回归。再以 1×14、1×15 和 pair 检查补搜、放宽及修复，补齐延迟末边与 tail 调度，修复自动入口的边界与运行控制。10/10 CTest 和三例 Lean 通过不能覆盖这些分支。

## 命令、结果与可执行复现

从仓库根按顺序执行。实际 D 为 `/tmp/m5a2.xyJL36`，复跑要用新目录。以下逐项列出构建、检验、探针和对照命令。长命令用可执行提取器直接引用同一 HEAD 中上一轮附录，新增探针全文内嵌。省去只读翻页、重复查看日志、等待和文档编辑命令。没有设置亲和性，系统 nproc 为 1，Cpus_allowed_list 为 2。支持两项参数的直接调用均给 jobs 1、cpus 1，ae-carry、ae-discover 只有 jobs，集成脚本按仓库实现单作业并向 ae-audit 传两项。细化与停滞探针把 Python 内部双 worker 分支串行化。

### 环境和上一轮原例

```bash
git status -sb
git rev-parse HEAD main
git log -4 --oneline
git diff --stat 4f06491 -- cpp
git diff --exit-code 4f06491 -- schemas tests/schema/validator.py search/lean_build_graph.py
nproc
grep Cpus_allowed /proc/self/status
rg -n 'probe_terminal_split' search/*.py scripts/*.py
export D=$(mktemp -d /tmp/m5a2.XXXXXX)
python3 - <<'PY'
import os,re,pathlib
D=pathlib.Path(os.environ['D'])
for i,b in enumerate(re.findall(r'```bash\n(.*?)```',open('docs/M5-cpp-search-audit-report.md').read(),re.S)):
 (D/f'b{i}').write_text(b)
PY
sed "/export D=/c export D=$D" "$D/b0" | sed '/git status/,$d' > "$D/env"
source "$D/env"
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j1
ctest --test-dir build -j1 --output-on-failure
ulimit -c 0
for i in 1 2 3 6 7 8 9 10 11 12 13 4 5; do
 sed -e 's/^set -eu$/set -u/' -e '/^set -e$/d' -e 's/for x in (\x27rordering\x27,\x27pordering\x27,\x27rwrap\x27,\x27rwrapw\x27)/for x in (\x27rordering\x27,\x27pordering\x27)/' "$D/b$i" >"$D/t$i"
 echo start $i
 bash -x "$D/t$i" >"$D/l$i" 2>&1; echo $i=$?
done
```

初始工作树干净，两个提交号相同，冻结基线 diff 退出 0。cpp 范围 14 个文件变动。模块名检索无匹配。环境沿用上一轮首块的 AFFINITY_ENGINE_CPUS、CMAKE_BUILD_PARALLEL_LEVEL、LEAN_NUM_THREADS、OPENBLAS_NUM_THREADS、OMP_NUM_THREADS、MKL_NUM_THREADS 全为 1，M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root，PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain。GCC 15.2.0，配置、构建、CTest 均 0，10/10 通过。

交付前再次执行 `ctest --test-dir build -j1 --output-on-failure`，10/10。额外执行 `python3 scripts/freeze_inputs.py --check`，F2 为 27/27。该脚本会写默认清单。核对 `git diff -- tests/frozen_inputs.json` 只含本次刷新产生的分支、提交和两个构建标志后，用 `git restore --worktree -- tests/frozen_inputs.json` 恢复。复跑请直接用 `python3 scripts/freeze_inputs.py --check --out "$D/frozen.json"`，实测仍为 27/27。清单及指定冻结基线的工作树 diff 为空。另以 `bash -n` 检查两段附录和上一轮 14 个块，用 Python 核对 9 个内嵌文件与实跑版本逐字节一致，并检查 A、H1–H5、M1–M9、L1–L5 各行齐全，均通过。

提取共 14 块，b0 提供环境，b1 至 b13 保留原调用。为继续查看预期失败后的命令，移除 errexit，并让 E 汇总跳过可能未生成的超界表。各块状态是末条命令的值，负例以单项结果为准。

| 块 | 内容 | 结果 |
|---|---|---|
| 1、2 | §1 最小 A、完整 Python | 2、2。详见 A 和 N2。 |
| 3 | B1，m5_i_chain_diff 加第四例、diff.py | 默认 0，第四例因 unsigned MAC 未闭合，run_cpp 2，外层 1。diff.py 0。 |
| 6、7 | B4、C | 均 0。beam、拟合、分裂、合并、采样见逐项表。 |
| 8 | D | 块末 0。假规则 3，后续读缺失产物失败。PO 3，模式和排名各 2，A 空格路径 2，预算各 2，坏 SHA 为 3、2、3，未生成坏 SHA 的求解日志。 |
| 9、10 | F0、D2 | 均 0。m5_g_candidate_diff 为 PASS。A 重跑、窗口 0、窗口 1 的 carry 都是 2。 |
| 11、12、13 | E、F、G | 块末均 0。emit 2，ordering 0，wrap 1，wrapw 2。F 的两种拟合、no-cert、常量表均 0。G 原记录 A 为 2，并列细化两端成功。 |
| 4、5 | B2、B3 | 均 0。几何、NAF、token 通过，foundation 构建和 --check 通过，三个独立审计均 0。 |

### 新增探针

以下 Bash 块继续使用同一个 D，在临时目录创建探针。每个脚本都从仓库根启动，负例不启用 errexit。运行次序与结果如下。

| 调用 | 结果 |
|---|---|
| extra | H5 Python 直接拒绝，M3 两次 1、2，超大 bracket-nodes 1。w0、w1、w-1、w1junk、wall 均为 unclosed 2。w0 无边，wall 首轮筛过，w1 恢复筛过。合法 1×1 同时使用含空格 solver、checker、输出路径，退出 0，日志 VERIFIED RUP UNSAT。两次生成旧桥均 0，复用两次均误报 0，clean 2。read_route 对 same3 成功、same2 缺路径、clean 无成功项。自动 PO 两次为 3、139。 |
| front.py、more.py | 9+2 例的 Python run_raw_frontier 与 ae-frontier 均退出 0，字段结果见 N4、N7、N10、N11 及矩阵。 |
| next | 读取三份审计索引均通过，预算记录两次退出 0，pair 重跑四项 cmp 均 0。 |
| deep、h4.py | 首次编译用 -llapacke，缺 libtmglib.so.3，链接退出 1。按 build/cpp/CMakeFiles/ae-carry.dir/link.txt 改用同 sysroot 的静态 liblapacke.a 后编译和探针 0。前沿路径、取消、超时、双规则、两组 bank 结果见 N2、N6、N9、N10。1×14 初始 Python terminal 2，恢复 0，C++ base 2、plus 0。 |
| rounds | 1×15 初始 Python terminal 2，恢复 0，C++ base 2、plus 0、nodupe 0。六次强制停滞均 2。 |
| finaltests | 首次 --input-spec 用相对路径 tests/fixtures/m5i/signed-mac-2x2-c2/input-spec.json，输出 fullmac，子进程 cwd 为 search，找不到文件，驱动和随后的汇总各 1。改用绝对路径和 fullmac2 后两者 0。后半的大 PO 为 0，大 cut 为 2，空格目录 cmp 为 0。下列合并为一次可复跑命令。 |

```bash
cat >"$D/extra" <<'END_AUDIT'
ulimit -c 0
export PYTHONPATH=$S
cd "$D/case"
function carry_case() {
 "$B/ae-carry" a.aig --solver /usr/bin/cadical --jobs 1 "$@"; echo rc=$?
}
python3 - <<'PY'
import json
from pathlib import Path
from aigio import read
from peel_miter import verify_step
n,g,_=read(Path('b.aig'))
try:verify_step(g,n,dict(consumed=[10,12],sum=21,carry=14,column=1),json.load(open('extra')))
except AssertionError:print('H5 rejected')
r=json.load(open('r/candidate-roster.json'))
for k in [2,3]:
 r['interval']=[dict(cut=k-1,terms=[],offset=0,bracket_only=True)]
 r['exact']=[dict(cut=k,terms=[],offset=0)]
 json.dump({i:r[i] for i in ['exact','interval','input_sha256']},open('seed'+str(k),'w'))
PY
for i in wrap wrapw; do "$B/ae-discover" a.aig "$i" --out "rr$i" --jobs 1; echo rc=$?; done
"$B/ae-discover" a.aig f --out large --bracket-nodes 4294967297 --jobs 1; echo rc=$?
for count in 0 1 -1 1junk; do
 carry_case --frontier f --roster rel --out w$count --max-window 1 --recovery-rounds "$count"
 grep '"path"' w$count/edges/index.json
done
carry_case --frontier f --roster rel --out wall --max-window 1 --allow-relaxed-window --recovery-rounds 0
ln -s /usr/bin/cadical 'my solver'
ln -s "$S/screen_rup.py" 'my checker'
"$B/ae-carry" "$A" --frontier fi --roster "$D/chain/irr-simple-1x1-b0/cpp/candidates/candidate-roster.json" --out 'space ok' --solver "$PWD/my solver" --checker "$PWD/my checker" --jobs 1; echo rc=$?
"$B/ae-frontier" a.aig --a-width 1 --b-width 3 --product-bit 3 --splice splice --out f13 --jobs 1 --cpus 1 >f13.log
for k in 2 3; do
 carry_case --frontier f13 --roster seed$k --out same$k --refine --exclude-cut $k --refine-samples 128
 cat same$k/endpoint/index.json
done
carry_case --frontier f --roster r/candidate-roster.json --out same3 --refine
carry_case --frontier f --roster seed3 --out same2
carry_case --frontier f --roster seed3 --out clean
for x in same3 same2 clean; do
 grep -E 'cut|status|closed' "$x/terminal/result.json"
 python3 -c "from receipt_route import *; print(read_route(Path('$x'))[1])"
done
for index in 1 1000000000; do
 "$B/ae-frontier" a.aig --a-width 2 --b-width 2 --product-bit 3 --output-index "$index" --solver /usr/bin/cadical --out auto$index --jobs 1 --cpus 1; echo rc=$?
done
END_AUDIT
cat >"$D/front.py" <<'END_AUDIT'
from pathlib import Path as P
import json,os,subprocess as sp
from aigio import Builder,read
from input_spec import legacy_unsigned,load_input_spec
from recover_compressors import recover
D=P(os.environ['D']); B=P(os.environ['B'])
load=lambda p:json.loads(p.read_text())
def test(name,raw,spec,model='auto'):
 root=D/name; root.mkdir()
 if isinstance(raw,bytes):
  (root/'a').write_bytes(raw);raw=root/'a'
 if not isinstance(spec,P):
  (root/'s').write_text(spec.canonical_json());spec=root/'s'
 py=root/'py';cpp=root/'cpp'
 for out,cmd in [(py,['python3','search/run_raw_frontier.py',raw,'--affine-extractor',B/'affinity-extract']),
                 (cpp,[B/'ae-frontier',raw,'--jobs','1','--cpus','1'])]:
  with (root/(out.name+'.log')).open('w') as f:
   z=sp.run(cmd+['--input-spec',spec,'--out',out,'--model',model,'--solver','/usr/bin/cadical','--conflicts','5000000'],stdout=f,stderr=sp.STDOUT)
   print(name,out.name,z.returncode,end=' ')
 print()
 for path in ['candidates/results.json','splice/summary.json','repairs/summary.json']:
  if not all((w/path).exists() for w in (py,cpp)):continue
  a,b=[load(w/path) for w in (py,cpp)]
  print(path,[k for k in sorted(set(a)|set(b)) if a.get(k)!=b.get(k)],a.get('model',''),a.get('counts',''),b.get('counts',''))
 print('files differ',[f for f in ['weighted-frontiers.json','row-aliases.json','augmented.aig','compressors.json','input-spec.json'] if not all((w/f).exists() for w in [py,cpp]) or (py/f).read_bytes()!=(cpp/f).read_bytes()])
 n,g,o=read(raw)
 print('recover',len(recover(load_input_spec(spec),n,g)),[load(w/'summary.json').get('peel_recovered_identities') for w in [py,cpp] if (w/'summary.json').exists()])
for f in sorted(P('tests/fixtures/m5i').iterdir()):
 test('auto-'+f.name,P(load(f/'records.json')['raw']),f/'input-spec.json')
test('swap',P('examples/unsigned_irregular_shape/radix4-4x3-swapped.aig'),legacy_unsigned(4,3,5,0))
test('missing',Builder(2).encode([0]),legacy_unsigned(1,1,0,0),'simple')
b=Builder(2);b.land(2,5)
test('pair',b.encode([0]),legacy_unsigned(1,1,0,0),'simple')
b=Builder(4);x=b.land(2,8);y=b.land(4,6);s=b.lxor(x,y)
co=b.land(b.land(2,4),b.land(6,8))
test('reassoc',b.encode([s,co]),legacy_unsigned(2,2,1,0),'simple')
test('radix8',P('examples/signed_mac/signed-mac-2x2-c2.aig'),P('tests/fixtures/m5i/signed-mac-2x2-c2/input-spec.json'),'radix8')
END_AUDIT
cat >"$D/more.py" <<'END_AUDIT'
import os
exec(open(os.environ['D']+'/front.py').read().split('for f in sorted')[0])
b=Builder(7)
def ha(a,c,r,t):
 x=b.land(a,r);y=b.land(c,t)
 return [b.lxor(x,y),b.land(b.land(a,c),b.land(r,t))]
o=ha(2,4,14,12)+ha(4,6,10,8)
test('order',b.encode(o),legacy_unsigned(3,4,3,0),'simple')
b=Builder(16);q=1
for k in range(2,16):q=b.land(q,2*k+2)
x=b.land(2,b.land(4,q^1));y=b.land(2,6)
test('rare',b.encode([x,y]),legacy_unsigned(1,15,1,0),'simple')
END_AUDIT
cat >"$D/next" <<'END_AUDIT'
export PYTHONPATH=$S
python3 -u "$D/more.py"
python3 - <<'PY'
from pathlib import Path
import json,os
d=Path(os.environ['D'])
for p in sorted(d.glob('*/audit/index.json')):
 z=json.loads(p.read_text());print(p.parent.parent.name,z['independently_audited'],z['audit_theorem'],z['axiom_violations'])
PY
cd "$D/case"
cat >record <<'SH'
#!/bin/sh
echo "$@" >>"$D/args"
exec /usr/bin/cadical "$@"
SH
chmod +x record
"$B/ae-frontier" ../pair/a --input-spec ../pair/s --solver "$PWD/record" --conflicts 0 --jobs 1 --cpus 1 --out flags --model simple >flags.log; echo rc=$?
"$B/ae-frontier" b.aig --a-width 2 --b-width 2 --product-bit 1 --solver "$PWD/record" --conflicts 0 --jobs 1 --cpus 1 --out flags2 --model simple >flags2.log; echo rc=$?
cat "$D/args"
"$B/ae-frontier" ../pair/a --input-spec ../pair/s --solver /usr/bin/cadical --jobs 1 --cpus 1 --out twice --model simple >twice.log
for f in 'candidates/results.json' 'splice/summary.json' 'repairs/summary.json' 'weighted-frontiers.json';do cmp "../pair/cpp/$f" "twice/$f"; echo "$f=$?";done
END_AUDIT
cat >"$D/deep.cpp" <<'END_AUDIT'
#include "affinity_engine/detail/run.hpp"
#include "affinity_engine/detail/candidates.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/frontier.hpp"
#include <iostream>
using namespace affinity_engine::detail;
using namespace affinity_engine::detail::search;
int main(int argc,char**argv){
 namespace fs=std::filesystem;
 fs::path d=argv[1],a=d/"case/a.aig",f=d/"case/f";
 candidates::BracketConfig cfg;cfg.cuts={3};cfg.pool=380;
 for(auto p:{f,f/"weighted-frontiers.json"})try{
  auto r=candidates::find_bracket(a,f/"augmented.aig",p,cfg);
  auto &fit=r.at(0).fit.value();
  std::cout<<p<<" "<<fit.offset<<" "<<fit.training_bad<<" "<<fit.stress_bad<<"\n";
 }catch(std::exception&e){std::cout<<e.what()<<"\n";}
 std::vector<Pair> g{{4,2},{6,2},{11,9},{13,4},{4,2},{4,2}};
 auto groups=carry_groups(3,g,{1,0,0,{{8,-1}}},{2,0,0,{{14,-1}}});
 Rewriter rw({Rule{{{8,1},{18,-1}},{2,4}},Rule{{{16,1},{18,-1}},{2,4}}});
 auto rec=recover_group_expression(3,g,{{2,-1},{6,-1},{8,-2},{14,2},{16,1}},groups.at(0),rw);
 std::cout<<"steps "<<rec->steps.size()<<" req";for(auto n:rec->required)std::cout<<" "<<n;std::cout<<"\n";
 for(int i=0;i<2;i++){
  run::CarrySearchInputs in;in.raw_aig=a;in.frontier=f;in.roster=d/"case/r/candidate-roster.json";
  in.out=d/(i?"timeout":"cancel");in.solver_path="/usr/bin/cadical";
  run::RunControl ctl;auto stop=[&]{return fs::exists(in.roster.parent_path()/"recovery-roster.json")&&fs::exists(in.out/"terminal/result.json");};
  if(i)ctl.remaining_seconds=[&]{return stop()?0.:100.;};else ctl.cancelled=stop;
  auto result=run::run_carry_search(in,ctl);
  std::cout<<"stop "<<stop()<<" cancelled "<<result.cancelled<<" timeout "<<result.timed_out<<" "<<result.detail<<"\n";
 }
 for(int i=2;i+1<argc;i+=2){
  auto raw=aig::Aig::parse(read_file(argv[i]));
  auto s=spec::load_input_spec(read_file(argv[i+1]));
  auto r=frontier::recover_compressors(s,raw.input_count,raw.ands,6);
  std::cout<<argv[i]<<" "<<r.size()<<"\n";write_file(d/("bank"+std::to_string(i)),frontier::affine_jsonl(r));
 }
}
END_AUDIT
cat >"$D/h4.py" <<'END_AUDIT'
import os,sys,subprocess as sp,json,hashlib,shutil,types
from pathlib import Path as P
from aigio import Builder
from carry_recovery import recover
from run_search import final_edges
from receipt_route import read_route
D=P(os.environ['D']);S=P(os.environ['S']);B=P(os.environ['B'])
out=D/'wide'; out.mkdir();raw=out/'a.aig';f=out/'frontier';cand=out/'candidates'
sol=P('/usr/bin/cadical');check=S/'screen_rup.py'
raw.write_bytes(Builder(15).encode([0]))
sp.run([B/'ae-frontier',raw,'--splice',D/'case/splice','--a-width','1','--b-width','14','--product-bit','14','--jobs','1','--cpus','1','--out',f],stdout=sp.DEVNULL,check=True)
c=cand/'candidate-input';c.mkdir(parents=True)
for src,dst in [(raw,'original.aig'),(f/'augmented.aig','reference-augmented.aig'),(f/'weighted-frontiers.json','frontier.json')]:
 (c/dst).symlink_to(src)
r=cand/'candidate-roster.json'
r.write_text(json.dumps(dict(input_sha256=hashlib.sha256(raw.read_bytes()).hexdigest(),exact=[dict(cut=14,terms=[],offset=0)],interval=[])))
e=out/'edges';t=out/'tail';p=out/'endpoint'
def run(label,name,*args,**kw):
 cmd=[sys.executable,S/name,*map(str,args)]
 if name=='carry_refine.py':cmd=[sys.executable,'-c','import carry_refine as a, concurrent.futures as f; a.ThreadPoolExecutor=lambda **k:f.ThreadPoolExecutor(max_workers=1);a.main()',*cmd[2:]]
 print(label,' '.join(map(str,cmd)))
 return sp.run(cmd,check=name!='check_terminal.py').returncode==0
def terminal(label):
 return run(label,'check_terminal.py',raw,f,t/'index.json','--out',out/label,'--solver',sol,'--checker',check)
run('initial','carry_edges.py',raw,f,r,'--out',e,'--jobs',1,'--solver',sol,'--extra-affine',f/'affine-four.jsonl')
final_edges(raw,f,r,e/'index.json',t,[],sol,check,16,24)
print('before',terminal('initial-term'))
recover(types.SimpleNamespace(seconds=16,conflicts=5000000,product_bit=14,jobs=1,refine_attempts=2,recovery_rounds=4),out,raw,f,cand,e,t,p,sol,check,run,terminal)
for label,roster in [('base',r),('plus',cand/'recovery-roster.json')]:
 folder=D/label; folder.mkdir();rr=folder/'roster';shutil.copyfile(roster,rr)
 z=sp.run([B/'ae-carry',raw,'--frontier',f,'--roster',rr,'--out',folder,'--solver',sol,'--jobs','1','--refine-attempts','2'])
 print(label,z.returncode,'edges',[(i['path'],i['status'])for i in json.load(open(folder/'edges/index.json'))['attempts']])
 if not z.returncode:print(read_route(folder)[1])
END_AUDIT
cat >"$D/deep" <<'END_AUDIT'
export PYTHONPATH=$S
L=$M5_NUMERIC_SYSROOT/usr/lib/x86_64-linux-gnu
c++ -std=c++20 -Icpp/include "$D/deep.cpp" build/cpp/libaffinity_engine.a -lgmpxx -lgmp -L"$L" -Wl,-rpath,"$L" -lhighs "$L/liblapacke.a" -lopenblas -o "$D/deep-probe" || exit 1
"$D/deep-probe" "$D" examples/fixed_bits/and-4x3-a0fixed.aig tests/fixtures/m5i/fixed-simple-4x3-a0-b5/input-spec.json "$D/reassoc/a" "$D/reassoc/s"
python3 - <<'PY'
from carry_edges import *
from pathlib import Path
from input_spec import load_input_spec
from recover_compressors import recover
from aigio import read
import json,os
g=[(4,2),(6,2),(11,9),(13,4),(4,2),(4,2)]
G=next(carry_groups(3,g,Carry(1,0,0,((8,-1),)),Carry(2,0,0,((14,-1),))))
print(recover_group_expression(3,g,{2:-1,6:-1,8:-2,14:2,16:1},G,Rewriter([dict(row=[(l,1),(18,-1)],leaves=[2,4]) for l in [8,16]])))
d=Path(os.environ['D'])
for i,p,s in [(2,Path('examples/fixed_bits/and-4x3-a0fixed.aig'),Path('tests/fixtures/m5i/fixed-simple-4x3-a0-b5/input-spec.json')),(4,d/'reassoc/a',d/'reassoc/s')]:
 n,g,_=read(p);r=recover(load_input_spec(s),n,g)
 print(i,json.loads(json.dumps(r))==[json.loads(x) for x in (d/f'bank{i}').read_text().splitlines()])
PY
python3 -u "$D/h4.py"
END_AUDIT
cat >"$D/rounds" <<'END_AUDIT'
export PYTHONPATH=$S
sed -e "s@D/'wide'@D/'relax'@;s/Builder(15).encode(\[0\])/bytes(b'aig 17 16 0 1 1\\\\n0\\\\n\\\\x1f\\\\x01')/;s/'14'/'15'/g;s/product_bit=14/product_bit=15/;s/dict(cut=14,terms=\[\],offset=0)\],interval=\[\]/dict(cut=14,terms=[[34,1]],offset=0),dict(cut=15,terms=[],offset=0)],interval=[dict(cut=14,terms=[],offset=0,bracket_only=True,source='interval-mid')]/;s/D\/label/D\/('relax-'+label)/" $D/h4.py >$D/relax.py
python3 -u $D/relax.py
cd "$D"
python3 - <<'PY'
import json
r=json.load(open('relax/candidates/candidate-roster.json'));r['interval']=[];json.dump(r,open('relax/no-dupe','w'))
r=json.load(open('wide/candidates/candidate-roster.json'));r['interval']=[dict(cut=i,terms=[],offset=0,bracket_only=True) for i in range(1,14)]
json.dump(r,open('wide/many','w'))
PY
"$B/ae-carry" relax/a.aig --frontier relax/frontier --roster relax/no-dupe --out nodupe --jobs 1 --solver /usr/bin/cadical --refine-attempts 2;echo rc=$?
for rounds in 0 1 2 3 4 default;do
 opts=(); if test "$rounds" != default;then opts=(--recovery-rounds "$rounds");fi
 "$B/ae-carry" wide/a.aig --frontier wide/frontier --roster wide/many --out "round$rounds" --jobs 1 --solver /bin/false --refine-attempts 1 --refine-samples 128 "${opts[@]}"; echo rc=$?
done
python3 - <<'PY'
from pathlib import Path
import json
for p in sorted(Path('.').glob('round*')):
 if not p.is_dir():continue
 a=lambda t:json.load(open(p/t/'index.json'))['attempts'] if (p/t/'index.json').exists() else []
 print(p,[x['base']['cut'] for x in a('edges') if x['target']['cut']==14],[x['path'] for x in a('endpoint')])
PY
END_AUDIT
cat >"$D/finaltests" <<'END_AUDIT'
python3 search/run_search.py examples/signed_mac/signed-mac-2x2-c2.aig --input-spec "$PWD"/tests/fixtures/m5i/signed-mac-2x2-c2/input-spec.json --jobs 1 --solver /usr/bin/cadical --affine-extractor "$B/affinity-extract" --external-only --out "$D/fullmac2" >"$D/fullmac2.log" 2>&1; echo rc=$?
python3 - <<'PY'
from pathlib import Path
import os,json
d=Path(os.environ['D'])
for p in ['fullmac2','full','case/c','case/same2','case/same3','plus','nodupe']:
 s=d/p
 j=lambda f:json.loads((s/f).read_text())
 if (s/'status.json').exists():print(p,list(j('status.json')['steps']))
 print(p,[(x['candidate']['cut'],x['candidate']['offset'],x['status']) for x in j('terminal/result.json')['attempts']],len(j('tail/index.json')['refinements_and_tail_edges']))
 if (s/'endpoint/index.json').exists():print(j('endpoint/index.json')['spec_sha256'][:8],j('edges/index.json')['spec_sha256'][:8])
PY
cd "$D/case"
"$B/ae-frontier" a.aig --a-width 2 --b-width 2 --product-bit 3 --output-index 4294967296 --splice splice --out hugepo --jobs 1 --cpus 1 >hugepo.log; echo rc=$?
grep -m1 output_index hugepo.log
python3 - <<'PY'
import json
r=json.load(open('r/candidate-roster.json'))
r['interval']=[];r['exact'][0]['cut']=4294967297
json.dump(r,open('bigcut','w'))
PY
"$B/ae-carry" a.aig --frontier f --roster bigcut --out big --solver /usr/bin/cadical --jobs 1 --recovery-rounds 0;echo rc=$?
grep -E 'cut|status' big/edges/index.json
cmp c/terminal/result.json 'a b/terminal/result.json';echo cmp=$?
END_AUDIT
export A=$PWD/examples/unsigned_irregular_shape/simple-1x1.aig
bash -x "$D/extra" >"$D/extra.log" 2>&1
PYTHONPATH=search python3 -u "$D/front.py" >"$D/front.log" 2>&1
bash -x "$D/next" >"$D/next.log" 2>&1
bash -x "$D/deep" >"$D/deep2.log" 2>&1
bash -x "$D/rounds" >"$D/rounds.log" 2>&1
bash -x "$D/finaltests" >"$D/ft.log" 2>&1
```
