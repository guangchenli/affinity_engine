# M5 C++ 搜索链独立审计

**退回**。审计对象为 `main` 和本工作树的初始 HEAD `4f0649198dd6196457a923acc585a21b0b912889`。2026-12-23 在本工作树从源码构建。只新增本文，不改产品代码及冻结基线。

## 签核依据

1. **阻断**。2×2 无符号乘法的第 3 位在输入 3、3 时为 1。给搜索链一个恒输出 0 的 AIG，C++ 自行发现区间，随后在终端把该区间当成精确值，错误返回 `terminal: screened`。Python 用同一候选表找到反例。此处说的是搜索返回值，未声称 Lean 接受错误定理。
2. 分组恢复会沿目标差的反方向重写，停滞后的余因子分裂会把字面量当作节点号。Python 的恢复轮次没有接入 C++ 主搜索。
3. 10/10 CTest 通过，三个正常样例通过独立 Lean 审计。前沿几何和 NAF 差分表现良好，现有 golden 没有覆盖上述错误路径。

本报告按 Python 能执行的搜索分支评价完整性。`cpp/include/affinity_engine/detail/frontier.hpp:3-10` 明确把筛过的记录当作输入，因此单列前置能力缺口。即使接受这个输入边界，以下阻断项仍成立。`docs/M5-plan.md:97-98` 也明确提及延迟末边、分裂、恢复及可回溯的索引。本文只核验代表例能否生成、编译和通过 `ae-audit`。

## 1. 阻断复现 A — 区间被当作精确进位

在仓库根目录执行。以下变量也用于附录。实际临时目录为 `/tmp/m5cpp.0LOV9t`，复跑请分配新目录。机器 `nproc` 返回 1，未设置亲和性。含作业数选项的驱动使用单作业，`ae-discover` 和 `ae-carry` 只支持 `--jobs`，`ae-audit` 使用 `--jobs 1 --cpus 1`。Python 参考中写死两个 worker 的分支在探针内串行执行。

```bash
export AFFINITY_ENGINE_CPUS=1 CMAKE_BUILD_PARALLEL_LEVEL=1 LEAN_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export M5_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root
export PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain
export D=$(mktemp -d /tmp/m5cpp.XXXXXX)
export B="$PWD/build/cpp" S="$PWD/search"
git status -sb
git rev-parse HEAD main
nproc
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j1
ctest --test-dir build -j1 -V
```

初始工作树干净，分支 `guangchenli/m5-cpp-search-audit`。配置、构建、CTest 均退出 0。GCC 15.2.0，NumPy 2.3.5、SciPy 1.16.3，Lean 4.31.0，CaDiCaL 路径 `/usr/bin/cadical`。后续 `ctest --test-dir build -j1 --output-on-failure` 再次 10/10。

```bash
mkdir "$D/case"
(
  cd "$D/case"
  printf 'aig 4 4 0 1 0\n0\n' > a.aig
  echo '{"model":"simple","group_records":[]}' > splice
  "$B/ae-frontier" a.aig --a-width 2 --b-width 2 --product-bit 3 --output-index 0 \
    --splice splice --out f --jobs 1 --cpus 1
  "$B/ae-discover" a.aig f --out r --jobs 1
  "$B/ae-carry" a.aig --frontier f --roster r/candidate-roster.json \
    --out c --solver /usr/bin/cadical --jobs 1
  python3 "$S/carry_edges.py" a.aig f r/candidate-roster.json --out pe \
    --solver /usr/bin/cadical --jobs 1 --extra-affine f/affine-four.jsonl
  python3 "$S/check_terminal.py" a.aig f pe/index.json --out pt \
    --solver /usr/bin/cadical --checker "$S/screen_rup.py"
)
```

| 阶段 | 观测 |
|---|---|
| 前沿、发现均退出 0 | 权重三元组 `(0,10,1),(1,12,1),(1,14,1),(2,16,1)`。双方 roster 解析后相等，只有 cut 1 是 exact，mid 和 grid 都提议 cut 2 的区间 `[0,1]`。 |
| 两端边筛查 | 都只证到 `(cut=2,width=1,offset=0,terms=[])`。`c/edges/index.json` 与 `c/tail/index.json` 保留宽度 1。 |
| C++ 终端退出 0 | `c/terminal/result.json` 却把同一候选写成 `width=0`，`word=[16,0]`，`root=0`，`rup_checked`，`closed_by_external_screen=true`。 |
| Python 终端退出 2 | 只尝试 exact cut 1 和 0，两次均为 `counterexample_to_local_abstraction`。 |
| 路径回溯 | `PYTHONPATH=search python3 -c 'import os,pathlib,receipt_route as r; r.read_route(pathlib.Path(os.environ["D"])/"case/c")'` 报 `missing checked path to carry state (2, 0, 0, ())`。附录 E 的 `ae-emit prepare-lean` 也退出 2，`cpp/src/emit.cpp:444-447`。 |

当四个 PI 都为 1，cut 2 以下权重为 5，真实进位为 1。再加第 2 列的 1，向第 3 列进位为 1。终端把区间下端 0 当作真实进位，构造出恒为 0 的比较。RUP 只检查了这个构造出来的查询。

**根因**。`cpp/src/search.cpp:43-56,65-73` 的 `Carry::to_json` 写 `width`，`from_record` 只读 `bracket_only`，缺省为 0。`cpp/src/run.cpp:137,189-191,288-290` 在选择前驱和终端时都用候选解码器回读已筛状态。前者同时改变 `width*3` 排序代价、group 资格和上界 `(dst.width+1)*D-src.width`（`cpp/src/search_edges.cpp:243-251`），后者绕过 `cpp/src/search.cpp:747-755` 的精确性过滤。对照 `search/carry_edges.py:428-430,535-561`、`search/check_terminal.py:20-25`。`cpp/src/engine.cpp:129-147` 和 CLI 共用此驱动。

**排除上游差异**。完整 Python 搜索执行如下，退出 2，`external_terminal=unclosed`。附录 G 用它实际生成的 splice、repairs 和 spec 重跑 C++，五份前沿文件与 Python 字节一致，候选和终端与最小复现字节一致，仍错误闭合。

```bash
python3 search/run_search.py "$D/case/a.aig" --a-width 2 --b-width 2 --product-bit 3 \
  --output-index 0 --model simple --jobs 1 --solver /usr/bin/cadical \
  --affine-extractor "$B/affinity-extract" --external-only --out "$D/full"
```

## 2. 其他正确性与完整性发现

编号后的字母指可执行附录。下文 `cpp/src`、`search` 下的同名文件按扩展名区分。严重度以影响搜索结果及可恢复性为准。

### 高

**H1 · 分组拟合的重写方向相反，缩放与残差回退缺失（C）。** `search.cpp:427-435,450-489,491-513` 令差为 `reduced-initial`，通过加规则消为零，得到的系数实际表示 `initial-reduced`。回放时又把这组系数加到 initial，结果为 `2*initial-reduced`。`recheck` 只证明这一步使用合法恒等式，无法检查是否到达所拟合的行。它可能扩大 SAT 锥，未据此推断算术假证。另有整除、只准引入较低节点、约两万步及四万残差项限制，scale 固定为 1。Python `carry_edges.py:239-294` 先最小化系数 L1，不可行再用 ±单位阵最小化残差，分母和总 scale 均限 16，最后整数重放。候选 MILP 使用另一条求解路径。

给 `n=3`，有序门 `[(4,2),(6,2),(11,9),(13,4),(4,2),(4,2)]`，源、目的分别含 `-v8,-v14`，跨度 1。这里 `vL` 指字面量 L 的布尔值。两端 `carry_groups` 都得到 `(8,14,((6,2),))`。令 `T=-v2-v6-v8+2v14`，初始行为 `T-v8+v16`。8、16、18 是重复的 AND，三个规则都是真恒等式，分别单独使用。

| 规则 | Python 恢复 | C++ 恢复 |
|---|---|---|
| `v8-v16` | 步 `(0,+1)`，得到 T，required 为空 | 步 `(0,-1)`，得到 `T-2v8+2v16`，required 为节点 4、8 |
| `2v8-2v16` | scale 2，步 `(0,+1)`，得到 T | 无结果 |
| `v8-v18` | 保留初始行，步骤为空，required 为 4、8 | 无结果 |

`search_groups.cpp:221-288,301-315` 的 4096 样本设计矩阵、Eigen Jacobi SVD、半偶取整、负二次幂权重多重集和逐样本整数复验均存在。差异已在拟合后的 span 阶段定位。失败时 `search_edges.cpp:265-278` 仍能退到一般 beam 搜索。

**H2 · 停滞分裂把字面量当作节点号（C、E）。** `search_edges.cpp:135-159,172-188,334-346` 以 `lit>>1` 选节点，随后把清掉反相位的字面量直接传给按节点编号索引的 `gate_cofactors`。Python `certify_sparse_carry.py:42-60` 先除以 2。最小输入为 2 个 PI、唯一门 `(4,2)`、空列、cut 1→2 均含 `+v6`。用 `/bin/false` 确定性地模拟 solver 无结论，不模拟成功。下界查询根为 6，节点号为 3。Python 将其分成 zero=0、one=1、cover=0，两个分支无结论，边返回未闭合。C++ 抛 `gate_cofactors: expected an internal AND gate`。若错误节点恰在锥内还可能切错位置。两端设计上均要求两支通过后再查 cover（`carry_edges.py:385-423`、`search_edges.cpp:222-233`）。修正编号时还应审查第 147 行跨 `builder.land` 持有的向量元素引用，`aig.cpp:110` 会追加元素，此为静态风险，未另行断言触发。

**H3 · 合并后状态存在，桥接回执丢失（C）。** `search_recovery.cpp:36-43,48-63,77-81` 复制 bridges 再追加，写回 joined 时只替换状态数组，原 bridges 原样写出。直接索引按 2、0 排列，tail 只有 0 且无桥，endpoint 有 screened 的 2→3 和失败的 4。Python `carry_recovery.py:12-36` 输出状态顺序 2、0、3，桥 `a` 一条。C++ 输出 0、2、3，状态 3 有 path，但 `refinements_and_tail_edges=[]`。`receipt_route.py:28-53` 依赖该数组。此缺陷属于恢复 helper，主驱动当前另行拼 tail。两端 `probe_cuts(states,28,{5})` 均给 `[7,9,11,13,15,4]`，放松 `cut=4,offset=0,terms=[[8,1],[14,-1]]` 均移除 14、offset 改为 −1、保留 8。

**H4 · 主流程缺少补搜（A、G）。** `run_search.py:22-61,75-76,145-210` 有延迟末边、早期 terminal、extend、endpoint、tail 近九列最多两条精确前驱及默认四轮恢复。`carry_recovery.py:70-151` 还会放松、探列、用 pool 380 找新 bracket、传播并按新增精确状态重试终端。`run.cpp:108-197,221-290,426-435` 只有一遍候选、可选 refine、合并和终端。`rg -n 'merge_receipts|probe_cuts|relax_exact_candidates|find_bracket\(' cpp/src` 只找到三个 helper 的定义和初次发现 mid/grid 的 bracket 调用。A 的 Python 日志实际出现 edges-final、recovery-1-brackets（cut 3，训练和压力错误均 0）、bridge、onward 及第二轮。C++ 无这些步骤。此负例展示流程差异，未把它算作恢复本应成功的正例。

**H5 · 外部恢复规则未经逐步真值表检查（D）。** `ae_frontier.cpp:107-126,198-214` 读入 `--recover`，`frontier.cpp:676-810,815-842` 仅按规则形状、可用 token 和消费数量重放。`run_raw_frontier.py:76-85` 另调 `peel_miter.py:23-30`。D 用两位乘法的第 1 列，输入 10、12 的 XOR 为 21，伪造进位 14（高位部分积）。C++ 退出 0，记录 `source_rule=2,sum=21,carry=14,drop_carry=true`，Python `verify_step` 第 29 行断言失败。取 A=B=2，两输入均 0，伪进位为 1。进位在截断处被丢掉，900 次输出模拟无法发现错误回执。此例需要额外提供错误规则，未发现默认提取器自行产生了该规则。

### 中

| 编号 | 发现、影响及最小复现 | 依据 |
|---|---|---|
| M1 | **局部 LP 的随机样本被重复边界向量挤占**。F 在工作树外用临时副本对照。Python 每种子先取 512 个随机字，再统一追加特殊向量。C++ 两次调用含特殊前缀的 `make_points`，最后再追加一份。n=6 时少 28 个随机字，前 14 行全是特殊向量，LP 只取前 `min(m,320)` 行。signed MAC cut 4 从 Python 的 94 列 MILP 变为 24 列 local-lp。只替换该处采样后 Python 复现 C++ 的 pool、方法、offset、terms。n≥255 时两个 512 批次都全随机。 | `fit_sparse_carry_ranked.py:51-60,89-102`，`candidates.cpp:521-533,585-635`，`search.cpp:667-680` |
| M2 | **两处非法参数会导致进程崩溃**。D 在只有一个 PO 的 AIG 传 `--output-index 1`，退出 139。B 的 signed MAC 传 `--beam 0`，同样 139。第一处未检查 PO 数，第二处 clear 后保留零项却读 `beam[0]`。Python 分别拒绝和在空 beam 停止。 | `ae_frontier.cpp:162-168`，`frontier.cpp:881`，`run.cpp:384`，`run_raw_frontier.py:160-163`，`ae_carry.cpp:68,107`，`search.cpp:359-364`，`carry_edges.py:214-216` |
| M3 | **外部包的整数截断**。E 直接构造 `width=3,after=[[0,2,18446744073709551617]]`。系数读为 1，C++ 为 cut 1 生成 `prefix-bound`，Python `prefix_carry_is_zero` 为 False。另用 `width=4294967297,product_bit=4294967296,after=[]`，两者一起窄化，C++ 退出 0、无任务。此为超界输入测试，常规 NAF 输出未见这种系数。 | `candidates.cpp:313-332,1274-1282,1334`，`carry_bound.py:8-21`。`get_si` 先于范围检查，列累加仍为 long long（`candidates.cpp:507-515,1035-1043`）。 |
| M4 | **普通 carry 路径不检查 roster 的 raw SHA**。D 给 1×1 正例传 `{"exact":[],"interval":[],"input_sha256":"wrong"}`，C++ 退出 0，Python 退出 2。保留了 augmented 前缀检查，refine 才另查摘要。错误包可能混用，未据此推断 Lean 验证会放行。 | `run.cpp:56-70,79-83`，`search_refine.cpp:434-440`，`carry_edges.py:513-518`，`check_terminal.py:19-23` |
| M5 | **窗口开关失效**。D2 在 A 的 roster 只留 cut 2 空项区间，标 `relaxed_from_exact=10`，`--max-window 1` 且不传 `--allow-relaxed-window`。Python 无尝试，C++ 仍放宽到 16 并筛过该边。 | `ae_carry.cpp:70,109`，`run.cpp:103-106,127-143`，`carry_edges.py:543-560` |
| M6 | **排序改变有限预算下的选择**。G 在单区间的 F0 上增加同 cut 2、offset 0、terms `[[14,1]]` 的合法区间。只给一次尝试，Python 先试空项，C++ 先试 14，两端本例都成功。C++ 未用源 terms 破同分，且按字符串键遍历。另有父边选择差异，重复成功边时 Python 优先第一条、C++ 覆写为最后一条，后者为静态观察。 | `carry_refine.py:227,243-246`，`search_refine.cpp:459-468,494-517`，`search.cpp:32-35,75-76` |
| M7 | **路径含空格时求解失败**。D 将 1×1 输出目录从 `ci` 改为 `s p`，C++ 从 0 变为 2，CaDiCaL 日志把 `p/terminal/candidate-0/mismatch.cnf` 当作 proof 路径。A 另测 `a b` 同样退出 2。建议用参数向量传递文件名。 | `search_edges.cpp:27-37,90-96,116-127`，对照 `carry_edges.py:349-355` |
| M8 | **预算输入没有可靠的失败信号**。D 传 `--lp-iterations -1 --bracket-nodes -1` 返回 0，未报告无效上限。`--exact-nodes abc` 在 try 前抛出 `invalid_argument` 并退出 134。设置 HiGHS 参数时窄化到 HighsInt 且忽略返回值，不能据 CLI 成功推断异常预算已生效。 | `ae_discover.cpp:23-39`，`candidates.cpp:188-202` |
| M9 | **恢复用输入链接失效**。A 以相对路径 `a.aig f` 调 `ae-discover`，`r/candidate-input` 三个链接全部不存在有效目标。D2 同参数给 Python，三个都可读。首次拟合直接读实参，后续重用包将失败。 | `candidates.cpp:1290-1297`，`run_carry_discovery.py:31-46` |

### 低及可复现差异

| 编号 | 现象与复现 | 依据 |
|---|---|---|
| L1 | **重试重复入表**。F 用一个 PI、门 `(3,2)` 和互补列 `[[0,2,1],[0,3,1]]`，cut 1 同时有常量与恒零门 alias。Python 输出 constant、alias，C++ 再追加同一个 constant。输入为单元探针，非 NAF 标准形。gap 分支对已知 cut 的 alias 判定方向也与参考相反，默认 gaps 已排除已知 cut，未独立触发。 | `candidates.cpp:1453-1457,1476-1478,1497-1501`，`run_carry_discovery.py:126-130,157-161` |
| L2 | **同 cut 排序非稳定**。E 的 36 列空前沿，两端均有 35 个 prefix-bound。Python 同 cut 总是 mid 在 grid 前，当前 C++ 在 18、24、26、28 反序。候选集合相同。`run.cpp:79-90,108-121,171-173` 还未像 Python 先按状态去重，因而 signed MAC 末边目录号为 6，Python 为 5。 | `candidates.cpp:1304-1310` 的 `std::sort` 只比 cut，`run_carry_discovery.py:82-83`、`carry_edges.py:541-543` |
| L3 | **refine 未继承 no-cert**。F 在 F0 命令追加 `--no-cert`，仍生成 6 个 endpoint `proof.lrat.zst`。 | `run.cpp:72-77,227-242`，`search_refine.cpp:453-457`，`search_edges.cpp:91-111`，`nocert.py:1-15` |
| L4 | **非法模式静默接受**。D 的 `--model bad` 和 `--rank bad` 都返回 0，前者以 stride 1 走 Booth，后者走 column，输出仍保留坏名字。 | `ae_frontier.cpp:85-88,164-165`，`frontier.cpp:22-25,361-369,755-766`，`run_raw_frontier.py:140`、`column_peel.py:70-74` |
| L5 | **恢复采样与 Python 不同**。C 的 `n=2`、无门、列 0 放字面量 2、4 各一次，cut 1、size 16。按点序 Python carry 为 `0000010001010010`，C++ 为 `0000010010000010`。两者同种子 901735、同 left/AND/OR 混合，发生器不同，可能影响拟合和 guard。前沿的 900 次独立模拟也使用不同发生器。 | `carry_samples.py:7-14`、`search_groups.cpp:139-175`，`run_raw_frontier.py:116-124`、`frontier.cpp:883-904` |

## 3. C++ 搜索完整性矩阵

“已移植”表示对应算法分支可调用，正确性另看发现栏。“简化”包括分支不全、策略更换和仅消费上游记录。“缺失”表示在指定 C++ 链未找到相应搜索。行号均以所审提交为准。

| Python 模块与分支 | C++ 落点 | 判定与边界 |
|---|---|---|
| `partial_product_model.py:8-107`，`booth_splice.py:41-98` | `frontier.cpp:215-411` | 已移植。simple 行数 nr、宽 nd。Booth 步长 s=1/2/3，行数 `(nr+s)//s`、宽 `nd+s`，radix8 用 ripple 合成 3×。支持交换。 |
| 同上，signed corr/cross 和 math_sign | `frontier.cpp:226-263,279-313,334-358,379-410` | 已移植。simple 有 recoder/data 两类负修正。Booth 对控制高位符号扩展，只追加 data 修正。双有符号且 **result_width** 大于两宽之和才有正 cross。math_sign 逐行 OR 负 digit 选择器，区别于控制符号。 |
| `booth_candidates.py:110-161,214-301`、`booth_splice.py:138-165,202-256` | `ae_frontier.cpp:55-62,158-166` | 缺失原始发现及分组筛选。没有从 raw 自动枚举 triple、select、unsigned_mag、sign_control/math、bit_magnitude、两种 inverted、bit_twos、cross，或按覆盖率选模型、交换和符号行。`--model auto` 读取 splice。行构造内部的 selector 并不搜索物理别名。 |
| `row_pairs.py:42-120`、`booth_splice.py:17-39` | `frontier.cpp:414-444` | 简化。消费 exact_RUP 的 wire、xor，缺少签名配对与重新筛查。可选 xor3、xor_and 是 Python 发现器的实验分支，默认关闭，Python apply 同样不接受，不能计为 C++ 独有的默认漏项。 |
| `column_peel.py:10-62,83-127` | `frontier.cpp:446-536,611-813` | 已移植。physical 优先、按引用字面量统一别名、符号尾、重数、两种 carry 数、六种 rank 和 7000 默认步数。H5 为重放缺口。 |
| `recover_compressors.py:36-120`、`run_raw_frontier.py:48-51,199-215` | `ae_frontier.cpp:189-208` | 缺失自动恢复。Python 在 simple 且应用数低于 `max(1,slots//4)` 时尝试同列二/三元组、256 位签名和最多 6 叶验证后重剥。C++ 仅可读外部 `--recover` 文件。 |
| `sign_tail.py:29-91`、`input_spec.py:263` 的 signed_addend_terms | `frontier.cpp:146-168,538-608,833-842` | 已移植。补边合并、半模取负、NAF、常数补偿、独立模签名及有符号 C。独立可选 tail_terms 接口未照搬，实用路径直接展开再归一化。 |
| `run_raw_frontier.py:60-128,170-217`、`run_search.py:125-143` | `ae_frontier.cpp:170-256`、`frontier.cpp:815-948` | 简化。重建、原图和增强图规则库、augmented AIG 均有。依赖预先生成的记录，缺逐步核验，模拟输入不同。 |
| `carry_bound.py:8-21`、`carry_sampling.py:19-31` | `candidates.cpp:327-332`、`search.cpp:652-681`、`pyrng.cpp:10-107` | 已移植。严格小于 `2^k`，GMP 权和及变宽随机字。全局采样在特殊数 ≥ dim 时全随机。输入转换见 M3，局部 LP 误用见 M1。 |
| `fit_sparse_carry_ranked.py:51-104,118-194` | `candidates.cpp:467-758` | 简化。prefix-bound、constant、正反 alias、原图 local LP、前 1/6 列增强变量补救及更大池均有。不是任意增强门都可入池。 |
| `fit_sparse_carry_ranked.py:195-276` | `candidates.cpp:253-275,760-979` | 已移植。稳定相关度排名、OMP、取整、L1 MILP、反例回填及 omp-root 分支均存在，预算变更见下。 |
| `find_bracket.py:22-81` | `candidates.cpp:989-1252,1351-1395` | 已移植发现阶段的单单位 bracket，含压力样本回填。缺恢复期调用。 |
| `run_carry_discovery.py:49-165` | `candidates.cpp:1269-1513`、`ae_discover.cpp:17-50` | 简化。分段、mid/grid、adaptive、gap 均有，串行。无 Python 关掉 retry 的同等开关，未逐任务输出相同诊断文件，见 L1、L2。 |
| `carry_edges.py:35-126,161-237,296-320`、`peel_miter.py:11-20` | `search.cpp:43-409,517-649`、`search_groups.cpp:42-132` | 已移植 linear、delta、beam、pack、threshold、局部真值表和分组遍历。C++ 可预筛规则，极性探针通过。状态解码错误见 A。 |
| `carry_edges.py:128-159,239-294,426-486` | `search_groups.cpp:221-316`、`search.cpp:427-514`、`search_edges.cpp:238-367` | 简化。最小二乘提议、整数复核、pins/required 与无 pins 回退都有，span 丢分支且符号反向，见 H1。 |
| `carry_edges.py:343-423,470-475`、`certify_sparse_carry.py:42-61` | `search_edges.cpp:82-234,334-346` | 已移植 timeout/no verdict 后的 zero、one、cover，但 H2 可中断。C++ 支持进程内 RUP。 |
| `cofactor.py:22-58`、`transfer_check.py:27-58` | `search.cpp:684-742` | 已移植 PI 赋值建图和 transfer query。此处 golden 覆盖的 PI cofactor 与 H2 内部门分裂用途不同。 |
| `carry_samples.py:7-47`、`carry_refine.py:20-202` | `search_groups.cpp:134-218`、`search_refine.cpp:65-417,553-568` | 简化。guard 池 1200、7 层、至多 12 解，粗界、相等、implies_guard、递归 correction、direct-remainder 均有。随机源不同，C++ 下粗界失败时提前返回。 |
| `carry_refine.py:204-254` | `search_refine.cpp:419-551`、`run.cpp:221-262` | 简化。函数支持 extend、stop_after_success，CLI 未编排这些恢复调用。refine 默认关闭，开启时默认 beam 16、5 次，Python 独立脚本 beam 28、主流程默认 2 次。见 M6、L3。 |
| `carry_recovery.py:12-68` | `search_recovery.cpp:31-147` | 简化。probe、relax 已移植，merge 漏桥，见 H3。 |
| `carry_recovery.py:70-151`、`run_search.py:22-61,145-210` | `run.cpp:108-290,426-435` | 缺失多轮恢复、早期终端与 tail 补边，见 H4。 |
| `carry_edges.py:513-588`、`check_terminal.py:19-96` | `ae_carry.cpp:60-122`、`run.cpp:54-218,284-435`、`search.cpp:744-765` | 简化。普通窗口 13、group 48、refinement 16、终端 13 位最多三项。在 A 中精确性过滤失效，另见 M4、M5。 |
| `probe_terminal_split.py:24-69,157-229` | `run.cpp:384-427` | 缺失独立终端探针。没有按锥节省选 raw cut 和 masked/active 两支。Python 这是独立工具，默认 `run_search.py` 也未调用，不计作默认路径的额外回归。 |


## 4. 候选目标、约束和预算核对

- **样本与结构界**。全局按种子 190917、923106 各 512 点逐列整除递推，不把整字放入 int64。`prefix_weight < 2^k` 时优先返回结构零。常量保留后还尝试 alias。alias 在原图和前缀实际用到的增强节点中按 support 位数再按字面量选，互补信号以 offset 1、系数 −1 表示。大池按正反签名合并，优先小 support/小节点。未发现按 32/64 位截断正常 PI 字的逻辑。C 的 5120 个点逐字一致。超大外部列、系数与维度的安全范围不能从这一结果推及，见 M3。
- **局部 LP**。按首个可达 PO 取 `[k,k+1]`、`[k-1,k+2]`、`[k-2,k+4]`，另含合格 PI。自由截距，正负分量各在 [0,4]，成本分别为 1（不早于 k）、4（早于 k）、8（增强）。先原图，再增补前一列及前六列。前 `min(m,320)` 个等式，半偶取整后验全部样本。和 Python 一样，局部 LP 不套用全局 MILP 的 20/3 稀疏限制。训练样本不同，见 M1。
- **OMP 和精确 MILP**。首轮按宽度的 2/5、7/10 划分并去重，池为 470/640/660。超池才跑 OMP，18 步、保留每步前 30 名，整数提议检验 L1≤20、单项绝对值≤3。MILP 把系数拆为非负整数正负部分，最小化二者总和，另设相同 L1 限额，截距绝对值≤L1 上限加样本最大 carry。先 512 个等式，最多 3 轮，每轮加至多 128 个错点，复验 1024 点。失败且原池超限时从排名小于 10 的列挑 1–128 列，另做单节点救援，要求最优且复验通过。见 `candidates.cpp:761-979`，`fit_sparse_carry_ranked.py:194-276`。
- **重试**。模型步长、顶部、孤立 bracket 提名后最多 16 个 cut，pool 760、27 步、20/3。跨度 ≥4 的空档取中间段最多 8 个 cut，pool 1500、40 步、60/4。两端均有一个实际不可达的 alias 补入条件，unverified 已包含在 known 内却又要求不在 known 内（`run_carry_discovery.py:91-112`、`candidates.cpp:1398-1422`）。处在其他优先区域的 alias 仍能重试，非 C++ 独有缺失。
- **区间**。middle 全列和隔列 grid 的池分别为 240、190。原图非恒签名去重，18 轮相关性选列。640 个训练、8192 个压力点，始于 192 个约束，最多 4 轮，各增至多 80 个错点。整数截距 [−16,24]，正负分量 [0,2]，最小化 L1 且 ≤16，约束 `q≤f≤q+1`。两端都要求训练和压力零错误，输出 offset 减 1。Python bracket 没显式传 gap，C++ 设 0。`find_bracket` 本体已移植，不能把 H4 归因为缺这个拟合器。
- **确定性**。`cpp/include/affinity_engine/detail/candidates.hpp:39-47`、`candidates.cpp:188-246,898-902,956-960,1182-1186,1444-1449,1488-1493` 使用 simplex 100000 次、exact/bracket 各 4000 节点、adaptive 8000、gap 取 retry 和 exact 的大值，救援 1 节点，求解器实际种子 0。Python discovery 默认 exact/interval/retry 为 7/6/18 秒，gap 至少 60 秒。这是有意更改的预算维度，无法保证两边在同一进度停下。静态还见 `primal_status != None` 即尝试读解，未明确要求 feasible。后续有样本复算，未复现因此产生错误候选。SAT 默认 500 万冲突仍有时间保护，`search_edges.cpp:86-121` 的外部 checker 时间保护和 Python `carry_edges.py:373-380` 也不完全相同。

## 5. 实测结果

### Golden 与四个 M5I 样例

- `tests/schema/golden/frontier.json` 有 50 个几何、3 个 addend、4 个归一化及 3 个完整管线样例，含 orient。`candidates.json` 只覆盖 9 个随机数、63 个前缀界，未调用真实 LP/MILP（`cpp/tests/candidates_golden.cpp:34-68`）。`search_edge.json` 覆盖 linear、edge、limit、终端、采样、cut leaves、implied、substitute、cubes、probe、relax 和 PI cofactor。`cpp/tests/search_golden.cpp:367-378` 没检查实际 group 拟合、stall 分裂或合并写回。CTest 通过不能排除 A、H1–H3。
- `scripts/m5_i_chain_diff.py` 默认只有表中的前三例。它用 C++ 证据生成 Python Lean 源，`plan_sig` 没比较 exact method 及全部 terms（第 121–159 行）。另以同一 C++ frontier、roster、affine-four 运行 Python 边和终端，排除候选差异。对每种输入穷举 AIG 值，按 `q = (Σ_{w<cut} c·val(l)·2^w) >> cut` 独立检验两端每条 exact 等于 q、interval 下界与 q 相差 0 或 1。
- 四例的 `weighted-frontiers.json`、`row-aliases.json`、`augmented.aig`、`compressors.json`、`input-spec.json` 共 20 份文件逐字节一致。四例各自的状态码表、exact 数及证据类型一致，全部 exact 和 interval 在穷举中零违例。下表的终端列均使用 C++ 的候选表。

| `tests/fixtures/m5i` 子目录 | 枚举数 | exact / interval 条数 | 同表边及终端结果 |
|---|---:|---:|---|
| `irr-simple-1x1-b0` | 4 | 0 / 0 | 两端无边，从 cut 0 闭合。 |
| `fixed-simple-4x3-a0-b5` | 64 | 5 / 3 | 均通过 7 条边，从 cut 5 闭合。 |
| `signed-mac-2x2-c2` | 64 | 4 / 3 | Python 6 条均过，从 cut 4 闭合。C++ 5 条过，cut 4 下界失败，退到 cut 3 闭合。 |
| `mac-u-2x3-c4` | 512 | 5 / 3 | Python 7 条过，终端试 5、4、3。C++ 6 条过，终端试 4、4、3。两端均未闭合。 |

signed MAC 的末边，Python 从 cut 3、offset 3 的 exact 出发，C++ 把 offset 0 的区间解成 exact 后选中了它。unsigned MAC 同样在 cut 4 把 offset 0 的区间当作精确前驱。两例均直接体现 A。另查 `mac-u-2x3-c4/records.json` 及 `input-spec.json` 指向 PO 0 和结果位 5，原始输出与增强图参考输出有 **257/512** 组不符，首个输入字为 5（A=1、B=1、C=0，PO 0 为 1，结果位 5 为 0）。因此本例不应期望正确闭合，不能把失败归咎于恢复预算。

| 候选差异 | Python | C++ |
|---|---|---|
| signed MAC exact cut 4 | MILP，`3−v126−v128−v216` | local-lp，`1+v144−v146+v232` |
| unsigned MAC exact cut 4 | local-lp，`1−v130+v132` | local-lp，`1−v134+v140` |
| unsigned MAC interval cut 3，两份 | 下界 `1−v92` | 下界 `1−v130` |

`scripts/m5_g_candidate_diff.py` 另跑 unsigned MAC 返回 PASS 并提示后两项。不同表达式不等于错误结果。在同一轮中运行 signed MAC 三次，roster、edges/index、tail/index、terminal/result 分别逐字节一致。A 重跑结果也一致。L2 和 M6 是跨实现并列次序差异，本机重复未观察到随机漂移。

### 自造输入与最低 Lean 验收

- B 交叉覆盖宽度 (1,1)、(1,3)、(3,2)、(4,5)、(6,1)，四种符号、两种方向、结果宽度为两宽和或再加 2，Booth 另测偶数行 math_sign。560 组逐行、逐 token map 一致，Python 对每组穷举所有输入验证加权和。叠加种子 42 的 220 个常数、互补、最高位和多重数样例，1–257 位共 780 项 NAF/signature 差分通过。
- C 的 `table_mask(2,[(5,2)],[3,4],0..7)` 按赋值顺序输出 `0000 1111 0101 1010 0011 1100 0100 1011`，与 `peel_miter.table` 相同。覆盖常量、反相 cut、反相扇入及反相输出，未发现极性错误。`search.cpp:125,132,147-165,179-183,218-224` 的常规调用最多 8 叶，未把裸 helper 视作任意大真值表接口。
- F0 以 2×2 真实最高位 `q=(a0∧b1)∧(a1∧b0)` 为输出，延迟 cut 3，强制从 cut 2 区间细化。两端 `try0-2-3` 均 screened，下端 guard 14，上端 15，6 个查询均通过。去掉 C++ 多出的 `original_sha256` 后所有对应 JSON 相等。并列预算差异见 M6。
- **Lean 最低要求通过**。三个实际搜索输出分别经 `scripts/run_cpp.py` 调用 `ae-emit prepare-lean` 与独立 `ae-audit` 编译、审计，均退出 0，`audit/index.json` 中 `independently_audited=true`。1×1 和 fixed 对应 `AffinityEngine.End2End.mult`，signed MAC 对应 `AffinityEngine.End2End.mac`。前两例的源码对照一致。signed MAC 仅 `End2End.lean` 的 `F` 限定写法不同，C++ 版本被接受。未扩展审查内核、公理或语义绑定。

## 6. 签核结论

**退回 C++ 搜索链**。优先修复状态编码往返，要求每个通过的终端能沿相同宽度的已筛状态回溯到零，并把 A 设为必须拒绝的回归。随后修复 group 的目标方向及缩放/残差路径、stall 的节点换算、桥接写回和恢复调用，再验证外部规则与边界输入。保留上述三个 Lean 正例。证据覆盖本机单核、指定 golden 和构造输入，未穷举大型电路、所有求解器停机状态或所有 OMP/救援/长空档路径。矩阵中对这些路径的判断来自源代码核对。

## 7. 复跑附录

以下为实际调用和临时探针，按依赖关系整理，省去纯日志重定向和轮询。每个 Bash 块均从仓库根目录运行，继承第 1 节环境和已生成的 `$D/case`、`$D/full`。涉及负例的块允许返回非零，需按相应发现检查输出。第 1 节创建临时目录后，余下步骤沿用同一 `$D`。未向仓库加入测试代码。

交付前从本文提取全部 14 个 Bash 块，用 `bash -n` 检查语法。在新的临时目录逐块串行复跑除 B3 外的 13 块。A 的错误闭合、负例退出码及差分结果均重现，B1 的四例明细与首次运行逐字节一致。B3 单独运行，逐例核对了审计索引。`git diff --exit-code 4f06491 -- schemas tests/schema/validator.py search/lean_build_graph.py` 退出 0。


### B1 · M5I 及同输入边筛查（第 5 节表格）

默认三例 `chain=0`。补入第四例后终端未闭合，`run_cpp.py` 返回 2，调用它的差分脚本抛出 `CalledProcessError`，故 `mac=1`。随后的 `diff.py` 读取四例已生成的前沿、候选和终端记录，另跑 Python 边筛查与终端。第四例的 `check_terminal.py` 返回 2，汇总脚本退出 0。

```bash
python3 scripts/m5_i_chain_diff.py --out "$D/chain" >$D/chain.log 2>&1; echo chain=$?
PYTHONPATH=scripts python3 - <<'PY' >$D/mac.log 2>&1
import m5_i_chain_diff as m,os,sys
m.CASES['mac-u-2x3-c4']=dict(raw='examples/mac/mac-u-2x3-c4.aig',records='tests/fixtures/m5i/mac-u-2x3-c4',model='simple')
sys.argv=['m','--case','mac-u-2x3-c4','--out',os.environ['D']+'/more']
m.main()
PY
echo mac=$?
cat >"$D/diff.py" <<'END_PROBE'
import os,json,subprocess as sp,sys
from pathlib import Path as P
from aigio import read
import m5_i_chain_diff as m
D=P(os.environ['D'])
load=lambda p:json.loads(p.read_text())
def run(*x):
 r=sp.run(list(map(str,x)),capture_output=True)
 if r.returncode:print(x[1],r.returncode,r.stderr[-360:])
 return r.returncode
for f in sorted(P('tests/fixtures/m5i').iterdir()):
 t=f.name
 raw=P(load(f/'records.json')['raw']).resolve()
 w=D/('more' if t.startswith('mac') else 'chain')/t
 if not (w/'pyf').exists():m.python_frontier(dict(raw=raw,records=f.resolve(),model='simple'),w,'/usr/bin/cadical',P('build/cpp/affinity-extract').resolve())
 c=w/'cpp'; F=c/'frontier'; R=c/'candidates/candidate-roster.json'
 print(t,'front diff',[a for a in ['weighted-frontiers.json','row-aliases.json','augmented.aig','compressors.json','input-spec.json'] if (F/a).read_bytes()!=(w/'pyf'/a).read_bytes()])
 p=load(w/'pycand/candidate-roster.json'); u=load(R)
 print('exact diff',[(a['cut'],b['cut']) for a,b in zip(p['exact'],u['exact']) if a!=b],'count',len(p['exact']),len(u['exact']),'interval same',p['interval']==u['interval'],'other',[k for k in p.keys()|u.keys() if k not in ['interval','exact'] and p.get(k)!=u.get(k)])
 print('alternates',[(a,b) for a,b in zip(p['exact'],u['exact']) if a!=b])
 n,g,o=read(F/'augmented.aig'); bit=load(F/'summary.json')['product_bit']; col=load(F/'weighted-frontiers.json')['after']
 wrong=[0,0,0,0,0]; first=None
 for x in range(1<<n):
  v=[0]+[(x>>j)&1 for j in range(n)]
  val=lambda l:v[l//2]^(l&1)
  for a,b in g:v.append(val(a)&val(b))
  if val(o[0])!=val(o[1]):
   wrong[0]+=1
   if first is None:first=x
  for j,r in enumerate([p,u]):
   for k,typ in enumerate(['exact','interval']):
    for a in r[typ]:
     cut=a['cut']; q=sum((coef*val(l))<<b for b,l,coef in col if b<cut)>>cut
     if not 0<=q-a['offset']-sum(coef*val(l) for l,coef in a['terms'])<=k:wrong[1+2*j+k]+=1
 print('vectors',1<<n,'wrong',wrong,'first',first)
 e=w/'pe'; z=w/'pt'
 run(sys.executable,'search/carry_edges.py',raw,F,R,'--out',e,'--solver','/usr/bin/cadical','--jobs',1,'--extra-affine',F/'affine-four.jsonl','--seconds',16)
 run(sys.executable,'search/check_terminal.py',raw,F,e/'index.json','--out',z,'--solver','/usr/bin/cadical','--checker',P('search/screen_rup.py').resolve(),'--seconds',16)
 for b,a in [(e,z),(c/'edges',c/'terminal')]:
  print(b.name,[(r['base']['cut'],r['base']['width'],r['base']['offset'],r['target']['cut'],r['target']['width'],r['status'])for r in load(b/'index.json')['attempts']],[(r['candidate']['cut'],r['candidate']['offset'],r['status']) for r in load(a/'result.json')['attempts']])
END_PROBE
PYTHONPATH=search:scripts python3 "$D/diff.py"
```

### B2 · 扩展几何、NAF 与直接 token 对照，均退出 0

```bash
cat >"$D/geom.py" <<'END_PROBE'
from gen_frontier_oracles import *
from input_spec import Operand
from itertools import product
from random import Random
from column_peel import frontier_tokens
from collections import Counter
D=Path(os.environ['D'])
d=json.loads(Path('tests/schema/golden/frontier.json').read_text())
d['geometry']=[];d['normalize']=[]
for (a,b),sa,sb,swap,m,wide in product([(1,1),(1,3),(3,2),(4,5),(6,1)],*[ (False,True) ]*3,('simple','radix2','radix4','radix8'),[0,2]):
 W=a+b+wide;s=InputSpec(Operand.contiguous(a,sa,0),Operand.contiguous(b,sb,a),None,W,W-1,0)
 for rows in ([()] if m=='simple' else [(),tuple(range(0,8,2))]):
  d['geometry'].append(geometry_case(m,swap,rows,s.obj()))
  h=Builder(a+b)
  t,rec,st=frontier_tokens(h,dict(group_records=[],swap_operands=swap,math_sign_rows=rows),None,s,m,W)
  d['normalize'].append(normalize_case([[k,l,v] for (k,l),v in t.items()],W))
  for p in range(1<<(a+b)):
   v=[0]+[(p>>j)&1 for j in range(a+b)]
   val=lambda l:v[l//2]^(l&1)
   for x,y in h.gates:v.append(val(x)&val(y))
   assert (sum(c*val(l)<<k for (k,l),c in t.items())-((p%(1<<a))-(sa*val(2*a)<<a))*((p>>a)-(sb*val(2*(a+b))<<b)))%(1<<W)==0
r=Random(42)
for W in [1,2,3,31,32,63,64,65,127,128,257]:
 for _ in range(20):d['normalize'].append(normalize_case([[r.randrange(W),l,r.randint(1,2**40)] for l in range(16)],W))
print(len(d['geometry']),len(d['normalize']))
(D/'geom.json').write_text(json.dumps(d))
END_PROBE
PYTHONPATH=search:cpp/tests python3 "$D/geom.py"
"$B/tests/affinity-frontier-golden" "$D/geom.json"
cat >"$D/tokens.cpp" <<'END_PROBE'
#include "affinity_engine/detail/frontier.hpp"
#include "affinity_engine/detail/io.hpp"
#include <iostream>
using namespace affinity_engine::detail;
int main(int argc,char **argv){
 auto doc=parse_json(read_file(argv[1]));
 size_t i=0;
 for(auto &v:doc.at("geometry").as_array()){
   auto spec=spec::input_spec_from_obj(v.at("spec"));
   auto splice=Json::object({{"group_records",Json::array({})},{"swap_operands",v.at("swap")},{"math_sign_rows",v.at("math_sign_rows")}});
   aig::Builder b(spec.a.width+spec.b.width);
   auto ft=frontier::frontier_tokens(b,splice,nullptr,spec,v.at("model").as_string(),spec.result_width);
   frontier::Tokens expected;
   for(auto &x:doc.at("normalize").as_array().at(i).at("before").as_array()){
     auto &a=x.as_array(); expected[{a[0].as_int().get_si(),a[1].as_int().get_si()}]=a[2].as_int().get_si();
   }
   if(ft.tokens!=expected) return 1;
   ++i;
 }
 std::cout<<i<<" token maps OK\n";
}
END_PROBE
L=$M5_NUMERIC_SYSROOT/usr/lib/x86_64-linux-gnu
c++ -std=c++20 -Icpp/include "$D/tokens.cpp" build/cpp/libaffinity_engine.a -lgmpxx -lgmp -L"$L" -Wl,-rpath,"$L" -lhighs -llapacke -lopenblas -o "$D/tokens"
"$D/tokens" "$D/geom.json"
```

### B3 · Lean 三例，foundation 两步及三次 run_cpp 均为 0

```bash
(
set -e
bash scripts/build_foundation.sh >"$D/foundation.log" 2>&1
bash scripts/build_foundation.sh --check
for t in irr-simple-1x1-b0 signed-mac-2x2-c2 fixed-simple-4x3-a0-b5; do
  f=tests/fixtures/m5i/$t
  raw=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["raw"])' $f/records.json)
  paths=(--lean-path "$PWD/lean-foundation" --lean-path "$PAC_SAT_LEAN_DIR/.lake/build/lib/lean")
  for p in "$PAC_SAT_LEAN_DIR"/.lake/packages/*/.lake/build/lib/lean; do if test -d "$p"; then paths+=(--lean-path "$p"); fi; done
  python3 scripts/run_cpp.py "$raw" --records "$f" --out "$D/$t" "${paths[@]}" >"$D/$t.log" 2>&1
  echo $t=$?
done
)
```

### B4 · 空 beam 负例，Release 退出 139（M2）

```bash
ulimit -c 0
F=$D/chain/signed-mac-2x2-c2/cpp
"$B/ae-carry" examples/signed_mac/signed-mac-2x2-c2.aig --frontier "$F/frontier" \
  --roster "$F/candidates/candidate-roster.json" --out "$D/beam" \
  --solver /usr/bin/cadical --jobs 1 --beam 0
```

### C · 分组、极性、采样、合并及 C++ 停滞分裂（H1–H3、L5）

```bash
cat >"$D/probe.cpp" <<'END_PROBE'
#include "affinity_engine/detail/search.hpp"
#include "affinity_engine/detail/io.hpp"
#include <iostream>
using namespace affinity_engine::detail;
using namespace affinity_engine::detail::search;
using namespace std;
int main(int argc,char**argv){
 filesystem::path d=argv[1];
 vector<Pair> g{{4,2},{6,2},{11,9},{13,4},{4,2},{4,2}};
 auto groups=carry_groups(3,g,{1,0,0,{{8,-1}}},{2,0,0,{{14,-1}}});
 cout<<"groups "<<groups.size()<<' '<<groups.at(0).incoming<<' '<<groups[0].outgoing<<' '<<groups[0].operands[0][0]<<' '<<groups[0].operands[0][1]<<endl;
 Row init{{2,-1},{6,-1},{8,-2},{14,2},{16,1}};
 for(int m:{1,2,3}){
  Rule r{{{8,m},{16,-m}},{2,4}}; if(m==3)r={{{8,1},{18,-1}},{2,4}};
  Rewriter rw({r});
  auto rec=recover_group_expression(3,g,init,groups.at(0),rw);
  cout<<"fit "<<m<<" "<<bool(rec);
  if(rec){
   cout<<" scale "<<rec->scale<<" steps ";
   for(auto [i,k]:rec->steps)cout<<i<<","<<k<<" ";
   for(auto [l,c]:rec->rewritten)cout<<"("<<l<<","<<c<<")";
   cout<<" req ";for(auto n:rec->required)cout<<n<<" ";
  } cout<<endl;
 }
 for(auto a:table_mask(2,{{5,2}},{3,4},{0,1,2,3,4,5,6,7})){
   for(int i=0;i<4;i++)cout<<a.test(i);cout<<" ";
 }cout<<endl;
 auto s=sampled(2,{},{{0,2,1},{0,4,1}},1,16);
 for(auto q:s.carries[1])cout<<q;cout<<endl;
 for(auto n:{31,32,33,63,64,65,254,255,256,257})for(auto x:make_points(n,512,190917))cout<<x<<"\n";
 auto states=merge_receipts(d/"e",d/"t",d/"p");
 for(auto c:states)cout<<"state "<<c.cut<<" "<<c.offset<<" "<<c.width<<"\n";
 for(auto j:probe_cuts(states,28,{5}))cout<<j<<" ";cout<<endl;
 for(auto r:relax_exact_candidates(3,g,{Carry{4,0,0,{{8,1},{14,-1}}}.to_json()},states))cout<<r.canonical_dump()<<endl;
 SolverConfig cfg; cfg.solver_path="/bin/false";cfg.no_cert=true;
 try{auto e=run_edge(2,{{4,2}},{},{1,0,0,{{6,1}}},{2,0,0,{{6,1}}},d/"stall",Rewriter({}),cfg,1,16);cout<<e.accepted<<endl;}
 catch(exception& e){cout<<e.what()<<endl;}
}
END_PROBE
cat >"$D/probe.py" <<'END_PROBE'
from carry_edges import *
from certify_sparse_carry import gate_cofactors
from carry_recovery import *
from carry_samples import sampled
from carry_sampling import make_points
from peel_miter import table
from aigio import Builder
from pathlib import Path
import json,os
D=Path(os.environ['D'])
g=[(4,2),(6,2),(11,9),(13,4),(4,2),(4,2)]
G=list(carry_groups(3,g,Carry(1,0,0,((8,-1),)),Carry(2,0,0,((14,-1),))))
print(G)
for m in (1,2,3):
 r=[(8,m),(16,-m)] if m!=3 else [(8,1),(18,-1)]
 print(recover_group_expression(3,g,{2:-1,6:-1,8:-2,14:2,16:1},G[0],Rewriter([dict(row=r,leaves=[2,4])])))
print(*[format(table(2,[(5,2)],[3,4],i),'04b')[::-1] for i in range(8)])
print(''.join(map(str,sampled(2,[],[(0,2,1),(0,4,1)],1,16)[3][1])))
(D/'points').write_text(''.join(str(x)+'\n' for n in [31,32,33,63,64,65,254,255,256,257] for x in make_points(n,512,190917)))
def state(k):return dict(cut=k,width=int(k==2),offset=0,terms=[])
def write(w):
 for path,doc in [('e',dict(verified_up_to_screen_only=[state(2),state(0)])),('t',dict(verified_up_to_screen_only=[state(0)],refinements_and_tail_edges=[])),('p',dict(attempts=[dict(src=state(2),dst=state(3),status='screened',path='a'),dict(dst=state(4),status='unclosed',path='b')]))]:
  (w/path).mkdir(parents=True,exist_ok=True); (w/path/'index.json').write_text(json.dumps(doc))
write(D);write(D/'py')
a=merge_receipts(*(D/'py'/p for p in 'etp'))
print(a,probe_cuts(a,28,{5}))
b=Builder(3);b.gates=g;(D/'g.aig').write_bytes(b.encode([14]))
print(relax_exact_candidates(D/'g.aig',[dict(cut=4,offset=0,terms=[[8,1],[14,-1]])],a))
b=Builder(2);b.land(4,2)
print(gate_cofactors(b,6,6))
END_PROBE
(
set -e
L=$M5_NUMERIC_SYSROOT/usr/lib/x86_64-linux-gnu
c++ -std=c++20 -Icpp/include "$D/probe.cpp" build/cpp/libaffinity_engine.a -lgmpxx -lgmp -L"$L" -Wl,-rpath,"$L" -lhighs -llapacke -lopenblas -o "$D/probe"
PYTHONPATH=search python3 "$D/probe.py"
"$D/probe" "$D" >"$D/res"
head -n 6 "$D/res";tail -n 6 "$D/res";sed -n '7,5126p' "$D/res"|cmp - "$D/points"
python3 - <<'PY'
import json,os,pathlib
d=pathlib.Path(os.environ['D'])
for p in (d/'t',d/'py/t'):
 a=json.loads((p/'index.json').read_text())
 print([x['cut'] for x in a['verified_up_to_screen_only']],a['refinements_and_tail_edges'])
PY
)
```

### D · 额外规则和 CLI 负例（H5、M2、M4、M7、M8、L4）

```bash
(
export PYTHONPATH=$PWD/search
B=$PWD/build/cpp
S=$PWD/search
R=$PWD/tests/fixtures/m5i/irr-simple-1x1-b0
A=$PWD/examples/unsigned_irregular_shape/simple-1x1.aig
cd "$D/case"
ulimit -c 0
python3 - <<'PY'
from aigio import Builder
b=Builder(4)
x,y,z=b.land(2,8),b.land(4,6),b.land(4,8)
s=b.lxor(x,y)
print(x,y,z,s)
open('b.aig','wb').write(b.encode([s]))
PY
echo '{"row":[[-1,1],[10,-1],[12,-1],[14,2],[20,-1]],"leaves":[2,4,6,8]}' >extra
"$B/ae-frontier" b.aig --a-width 2 --b-width 2 --product-bit 1 --splice splice --recover extra --out bf --jobs 1 --cpus 1 >b.log; echo b=$?
cat bf/compressors.json; head -n 4 bf/affine.jsonl
python3 - <<'PY'
from aigio import read
from peel_miter import verify_step
import json
from pathlib import Path
n,g,_=read(Path("b.aig"))
verify_step(g,n,json.load(open("bf/compressors.json"))["steps"][0],json.load(open("extra")))
PY
for opt in '--output-index 1' '--model bad' '--rank bad'; do
 "$B/ae-frontier" a.aig --a-width 2 --b-width 2 --product-bit 3 --splice splice $opt --out "opt${opt%% *}" --jobs 1 --cpus 1 >opt.log; echo "$opt=$?"; grep -E 'literal|output_index|model"' opt.log
done
"$B/ae-carry" a.aig --frontier f --roster r/candidate-roster.json --out 'a b' --solver /usr/bin/cadical --jobs 1; echo space=$?
"$B/ae-discover" a.aig f --jobs 1 --out neg --lp-iterations -1 --bracket-nodes -1; echo neg=$?
"$B/ae-discover" a.aig f --jobs 1 --out zzz --exact-nodes abc; echo abc=$?
"$B/ae-frontier" "$A" --splice "$R/splice.json" --out fi --jobs 1 --cpus 1 >fi.log
echo '{"exact":[],"interval":[],"input_sha256":"wrong"}' >bad
"$B/ae-carry" "$A" --frontier fi --roster bad --out ci --solver /usr/bin/cadical --jobs 1; echo sha=$?
python3 "$S/carry_edges.py" "$A" fi bad --out pei --solver /usr/bin/cadical --jobs 1; echo pysha=$?
"$B/ae-carry" "$A" --frontier fi --roster bad --out 's p' --solver /usr/bin/cadical --jobs 1; echo blank=$?
cat 's p/terminal/candidate-0/solver.log'|head -n 4
)
```

### F0 · 强制细化，作为 D2、F、G 的输入

```bash
(
set -eu
export PYTHONPATH=$PWD/search
S=$PWD/search
B=$PWD/build/cpp
mkdir "$D/ref";cd "$D/ref"
python3 - <<'PY'
from aigio import Builder
import json,hashlib
b=Builder(4);q=b.land(b.land(2,8),b.land(4,6))
raw=b.encode([q]);open('a.aig','wb').write(raw)
json.dump(dict(input_sha256=hashlib.sha256(raw).hexdigest(),interval=[dict(cut=2,terms=[],offset=0,bracket_only=True)],exact=[dict(cut=3,terms=[[q,1]],offset=0)]),open('r','w'))
PY
"$B/ae-frontier" a.aig --a-width 2 --b-width 2 --product-bit 3 --output-index 0 --splice ../case/splice --out f --jobs 1 --cpus 1 >f.log
"$B/ae-carry" a.aig --frontier f --roster r --out c --solver /usr/bin/cadical --jobs 1 --refine --exclude-cut 3 --refine-samples 128
python3 "$S/carry_edges.py" a.aig f r --out pe --solver /usr/bin/cadical --jobs 1 --extra-affine f/affine-four.jsonl --exclude-cut 3
python3 -c 'import carry_refine as a, concurrent.futures as f; a.ThreadPoolExecutor=lambda **k:f.ThreadPoolExecutor(max_workers=1);a.main()' a.aig f r pe/index.json --out p --solver /usr/bin/cadical --checker "$S/screen_rup.py" --beam 16 --samples 128 --seconds 60
python3 - <<'PY'
from pathlib import Path
import json
for p in ('c/endpoint','p'):
 for x in sorted(Path(p).rglob('*.json')):
  y=json.load(open(x));print(x,y.get('status',y.get('attempts',list(y.keys()))),y.get('guard'))
PY
)
```

### D2 · 重跑、候选差分、链接和窗口（M5、M9）

```bash
(
set -e
B=$PWD/build/cpp
S=$PWD/search
export PYTHONPATH=$S
W=$D/chain/signed-mac-2x2-c2/cpp
A=$PWD/examples/signed_mac/signed-mac-2x2-c2.aig
for i in 1 2; do
 "$B/ae-discover" "$A" "$W/frontier" --jobs 1 --out "$D/re$i"
 cmp "$W/candidates/candidate-roster.json" "$D/re$i/candidate-roster.json"
 "$B/ae-carry" "$A" --frontier "$W/frontier" --roster "$D/re$i/candidate-roster.json" --out "$D/re$i" --jobs 1 --solver /usr/bin/cadical
 for f in edges/index.json tail/index.json terminal/result.json; do cmp "$W/$f" "$D/re$i/$f"; done
done
python3 scripts/m5_g_candidate_diff.py --work "$D/g"
cd "$D/case"
python3 "$S/run_carry_discovery.py" a.aig f --jobs 1 --out rp
python3 - <<'PY'
from pathlib import Path
import json,os
j=lambda f:json.loads(Path(f).read_text())
print('auto roster',j('rp/candidate-roster.json')==j('r/candidate-roster.json'))
d=Path(os.environ['D'])/'ref'
for x in (d/'p').rglob('*.json'):
 y=d/'c/endpoint'/x.relative_to(d/'p')
 a,b=j(x),j(y);b.pop('original_sha256',None)
 if a!=b: print('ref diff',x.name,[k for k in set(a)|set(b) if a.get(k)!=b.get(k)])
for x in ['r','rp']:print(x,[p.exists() for p in Path(x,'candidate-input').iterdir()])
PY
"$B/ae-carry" a.aig --frontier f --roster r/candidate-roster.json --out c2 --solver /usr/bin/cadical --jobs 1
for p in edges/index.json tail/index.json terminal/result.json; do cmp "c/$p" "c2/$p"; done
"$B/ae-carry" a.aig --frontier f --roster r/candidate-roster.json --out c3 --solver /usr/bin/cadical --jobs 1 --max-window 0 || echo rc=$?
python3 - <<'PY'
import json
r=json.load(open('r/candidate-roster.json'))
r['interval']=[dict(cut=2,bracket_only=True,offset=0,terms=[],relaxed_from_exact=10)]
r['exact']=[]
json.dump(r,open('rel','w'))
PY
"$B/ae-carry" a.aig --frontier f --roster rel --out c4 --solver /usr/bin/cadical --jobs 1 --max-window 1
python3 "$S/carry_edges.py" a.aig f rel --out pe4 --solver /usr/bin/cadical --jobs 1 --max-window 1
grep -c 'screened' pe4/index.json || true
grep -c 'screened' c4/edges/index.json
)
```

### E · Python 停滞分裂、A 的 emit、排序和窄化（H2、M3、L2）

```bash
(
set -eu
export PYTHONPATH=$S
cd "$D/case"
python3 - <<'PY'
from pathlib import Path
import concurrent.futures as f,carry_edges as c
c.ThreadPoolExecutor=lambda **k:f.ThreadPoolExecutor(max_workers=1)
print(c.run_edge(2,[(4,2)],[],c.Carry(1,0,0,((6,1),)),c.Carry(2,0,0,((6,1),)),Path('pstall'),c.Rewriter([]),Path('/bin/false'),None,1,16))
print(c.json.load(open('pstall/lower/receipt.json'))['cofactor_split'])
PY
mkdir -p failed
cp -r f failed/frontier
cp -r c/{edges,tail,terminal} failed/
"$B/ae-emit" prepare-lean "$PWD/a.aig" "$PWD/failed" "$PWD/falseproof" --solver /usr/bin/cadical --support-dir "$S" || echo emit=$?
python3 - <<'PY'
import json
from pathlib import Path
for tag,width,cols in [('ordering',36,[]),('wrap',3,[[0,2,2**64+1]]),('wrapw',2**32+1,[])]:
 p=Path(tag);p.mkdir()
 (p/'augmented.aig').write_bytes(Path('a.aig').read_bytes())
 s=json.load(open('f/summary.json'));s['product_bit']=width-1
 (p/'summary.json').write_text(json.dumps(s))
 (p/'weighted-frontiers.json').write_text(json.dumps(dict(width=width,after=cols)))
PY
for i in ordering wrap wrapw; do
 "$B/ae-discover" a.aig "$i" --out "r$i" --jobs 1
done
python3 "$S/run_carry_discovery.py" a.aig ordering --out pordering --jobs 1
python3 - <<'PY'
import json
for x in ('rordering','pordering','rwrap','rwrapw'):
 d=json.load(open(x+'/candidate-roster.json'))
 print(x,[(t['cut'],t['source'][9:])for t in d['interval']],len(d['exact']),d['exact'][:1])
PY
)
```

### F · 仅替换临时副本局部 LP 的采样、no-cert 和常量别名（M1、L1、L3）

```bash
(
set -eu
B=$PWD/build/cpp
S=$PWD/search
export PYTHONPATH=$S
A=$PWD/examples/signed_mac/signed-mac-2x2-c2.aig
F=$D/chain/signed-mac-2x2-c2/cpp/frontier
sed 's/points.extend(rng.getrandbits(n) for _ in range(512))/points.extend(makepoints(n,512,seed))/' search/fit_sparse_carry_ranked.py >"$D/ordered.py"
for script in "$S/fit_sparse_carry_ranked.py" "$D/ordered.py"; do
 python3 "$script" "$A" "$F/augmented.aig" "$F/weighted-frontiers.json" --first 4 --last 4 --max-l1 20 --max-coeff 3 --pool 660 --seconds 7 --out "$D/$(basename "$script").json"
done
cd "$D/ref"
"$B/ae-carry" a.aig --frontier f --roster r --out nc --solver /usr/bin/cadical --jobs 1 --refine --exclude-cut 3 --refine-samples 128 --no-cert
find nc -name '*.lrat.zst'
cd "$D/case"
python3 - <<'PY'
from pathlib import Path
from aigio import Builder
from carry_bound import prefix_carry_is_zero
import hashlib,json
b=Builder(1);b.gates=[(3,2)]
raw=b.encode([4]);Path('u.aig').write_bytes(raw)
p=Path('u');p.mkdir();(p/'augmented.aig').write_bytes(raw)
(p/'summary.json').write_text(json.dumps(dict(product_bit=1,original_sha256=hashlib.sha256(raw).hexdigest(),model='simple')))
(p/'weighted-frontiers.json').write_text(json.dumps(dict(width=2,after=[[0,2,1],[0,3,1]])))
print('wrap python',prefix_carry_is_zero([(0,2,2**64+1)],1))
PY
"$B/ae-discover" u.aig u --jobs 1 --out ru
python3 "$S/run_carry_discovery.py" u.aig u --jobs 1 --out pu
for f in ru pu; do grep -E 'evidence|adaptive' "$f/candidate-roster.json"; done
)
```

### G · 用 Python 上游真实记录重跑 A，另测并列细化（M6）

```bash
(
set -eu
S=$PWD/search
B=$PWD/build/cpp
export PYTHONPATH=$S
cd "$D/case"
"$B/ae-frontier" a.aig --input-spec "$D/full/frontier/input-spec.json" --splice "$D/full/frontier/splice/summary.json" --repairs "$D/full/frontier/repairs/summary.json" --out real --jobs 1 --cpus 1 >real.log
for file in weighted-frontiers.json row-aliases.json augmented.aig compressors.json input-spec.json;do cmp "real/$file" "$D/full/frontier/$file";done
"$B/ae-discover" "$PWD/a.aig" "$PWD/real" --out rcands --jobs 1
cmp r/candidate-roster.json rcands/candidate-roster.json
"$B/ae-carry" a.aig --frontier real --roster rcands/candidate-roster.json --out actual --jobs 1 --solver /usr/bin/cadical
cmp actual/terminal/result.json c/terminal/result.json
cd "$D/ref"
python3 - <<'PY'
import json
r=json.load(open('r'));r['interval'].append(dict(cut=2,offset=0,terms=[[14,1]],bracket_only=True));json.dump(r,open('tie','w'))
PY
"$B/ae-carry" a.aig --frontier f --roster tie --out ct --solver /usr/bin/cadical --jobs 1 --refine --exclude-cut 3 --refine-samples 128 --refine-attempts 1
python3 "$S/carry_edges.py" a.aig f tie --out pet --solver /usr/bin/cadical --jobs 1 --extra-affine f/affine-four.jsonl --exclude-cut 3
python3 -c 'import carry_refine as a, concurrent.futures as f; a.ThreadPoolExecutor=lambda **k:f.ThreadPoolExecutor(max_workers=1);a.main()' a.aig f tie pet/index.json --out pyt --solver /usr/bin/cadical --checker "$S/screen_rup.py" --beam 16 --samples 128 --seconds 60 --attempts 1
cat ct/endpoint/index.json
)
```
