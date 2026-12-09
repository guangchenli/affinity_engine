# 从 AIG 恢复前缀进位并证明长进位边

实现提交为 `d1544ab1d06fad615d9d371c9ad7e99b364105c2`。本次改进针对裁剪后的无符号乘法器 AIG。程序从原始 AIG、所选输出端口及其乘积位规格出发，在每次运行中重新寻找进位表达式、切点和证明路径。三个原先未闭合的用例最终都通过了独立 Lean 审计。

## 1. 把跨列进位转成两个整数不等式

设 $f_j$ 是重建的加权前沿中第 $j$ 列的布尔项之和，每列的权重为 $2^j$。在第 $k$ 列之前切开，低列对高列贡献的整数进位为

$$
Q_k=\left\lfloor\frac{\sum_{j<k}2^j f_j}{2^k}\right\rfloor .
$$

搜索维护形如 $A_k\le Q_k\le A_k+w_k$ 的状态。$A_k$ 是由常数项和 AIG 字面量组成的整数仿射式。$w_k=0$ 表示精确进位，$w_k=1$ 表示宽度为一的区间。初始状态 $Q_0=0$。

对一条 $s\to d$ 的候选边，令 $D=2^{d-s}$、$V=\sum_{s\le j<d}2^{j-s}f_j$，并构造

$$
T=A_s+V-D A_d.
$$

由整数进位递推，$Q_d=\lfloor(Q_s+V)/D\rfloor$。已知源状态成立时，写 $Q_s=A_s+e_s$，其中 $0\le e_s\le w_s$。于是 $Q_d=A_d+\lfloor(T+e_s)/D\rfloor$。程序证明以下两个充分条件，把区间从 $s$ 传到 $d$。

$$
0\le T,\qquad T<(w_d+1)D-w_s.
$$

两个端点都精确时，问题就是对所有输入证明 $0\le T<D$。困难在于跨过多列时，直接把 $T$ 打包并递归展开它的逻辑锥，会把相当一部分部分积压缩网络一并带入 SAT 查询。长边即使算术关系成立，也可能耗尽求解时间或证书空间。[进位边的构造与筛选](../search/carry_edges.py)

## 2. 从前缀进位门恢复操作数和位权

对精确状态，搜索从系数为 $-1$ 的非取反内部节点中提出反相进位候选。若 $c$ 是进位位，状态中的形如 $1-\bar c$ 的项可以提示 $\bar c$ 对应的 AIG 节点。常见前缀进位组满足

$$
c_{\mathrm{out}}=G\lor(P\land c_{\mathrm{in}}),\qquad
\bar c_{\mathrm{out}}=\bar G\land\neg(P\land\neg\bar c_{\mathrm{in}}).
$$

从候选输出节点向前展开合取，并在取反边处停止，可以找到形如 $\neg(P\land\neg\bar c_{\mathrm{in}})$ 的分支。程序再展开它内部的合取。其中一个取反字面量对应上游进位，其余叶子形如 $\neg(u_i\land v_i)$，对应一位的传播信号。由德摩根律，这一位的两个加法器输入是 $\neg u_i$ 与 $\neg v_i$。当综合把合取重新结合，或者把多个进位组串接时，递归沿同一模式回溯，直至返回候选源节点并凑齐 $d-s$ 对输入。普通进位边的默认跨度为 13，识别出的单组最多检查 16 列，多组串接的边最多检查 48 列。[前缀进位组识别](../search/carry_edges.py)

此时只知道输入对，还需要恢复它们在加法器中的位序。对 4,096 个确定性样本，以 $u_i+v_i$ 为特征，对 $T+\bar c_{\mathrm{in}}-D\bar c_{\mathrm{out}}$ 做最小二乘拟合。程序把系数舍入到整数，要求每个系数恰好对应一个互异的负二进制位权，且整数表达式在全部样本上逐项一致。拟合结果给出候选表达式

$$
T_{\mathrm{grp}}
=\alpha-\sum_i 2^{k_i}(u_i+v_i)
-\bar c_{\mathrm{in}}+D\bar c_{\mathrm{out}},
\qquad
\{k_i\}=\{0,\dots,d-s-1\}.
$$

把取反输入换算为原操作数后，这就是两个加法器操作数、输入进位和减去 $D$ 倍输出进位的组合，另带一个由常数项决定的偏移。结构匹配和样本拟合只负责提出这个形状。最终证书必须覆盖原始的 $T$ 和完整输入空间。[确定性采样](../search/carry_samples.py) · [位权恢复](../search/carry_edges.py)

## 3. 通过局部恒等式获得整数重写

把每个仿射式正规化为以 AIG 节点和常数为坐标的稀疏系数向量。取反项用 $1-x$ 展开。每条已提取的局部仿射恒等式都是一个求值恒为零的向量，例如一个全加器满足 $x+y+z-s-2c=0$。用这些向量作为矩阵 $M$ 的列，先求稀疏系数 $\lambda$，使 $M\lambda=T_{\mathrm{grp}}-T$。程序用正负变量拆分实现 $\ell_1$ 目标。如果要求完全消去差值的线性规划没有返回候选，就引入正负松弛变量，以较大的代价惩罚残余项。这样，局部规则库覆盖不全时仍能保留已完成的简化。[仿射重写器](../search/carry_edges.py)

线性规划返回浮点候选。程序把系数近似到小分母有理数，取公分母 $K$，并计算整数步 $m_j=K\lambda_j$。重放只使用整数运算。如果重写结果的系数不能全部被 $K$ 整除，候选就被放弃。否则从原始式重新计算

$$
K T+\sum_j m_j R_j=K T_{\mathrm{rw}},
$$

并对每条使用的局部恒等式 $R_j$ 穷举其小切点，验证求值恒为零。Lean 再校验相同的整数轨迹，通过 $K>0$ 消去缩放，得到原式与实际送入比较器的 $T_{\mathrm{rw}}$ 等价。若 $T_{\mathrm{rw}}$ 和 $T_{\mathrm{grp}}$ 仍有差异，差异属于比较器表达式，且相应节点的门定义会进入 SAT 查询。[整数轨迹重放](../search/carry_edges.py) · [Lean 仿射上界和下界](../search/emit_edge_bound.py)

## 4. 缩小 SAT 查询并绑定回原始 AIG

上下界各自构造一个违例根。下界查询根为 $T_{\mathrm{rw}}<0$，上界查询根为 $T_{\mathrm{rw}}\ge (w_d+1)D-w_s$。常量范围已足以证明的一侧可以直接用整数界重放。其余比较由全加器打包和逐位比较实现，并和原 AIG 一起写入证明产物。[比较器和打包](../search/carry_edges.py)

对识别出进位结构的比较，遍历违例根的逻辑锥时在操作数输入和共享进位处停止，把这些节点当作自由变量。CNF 保留遍历到的门定义，同时补入仿射残余所需的完整逻辑锥。选取的每条门子句都由扩展 AIG 的电路求值满足。省去部分门定义只会扩大 SAT 的赋值集合，因此在这种抽象下得到的 UNSAT 可以证明原电路上的违例根恒为假。若抽象查询未通过筛选，则在完整逻辑锥上重试。[逻辑锥和 Tseitin 子句构造](../search/certify_sparse_carry.py) · [选择门集合后的 UNSAT 重放](../lean-foundation/TseitinLast.lean)

完整查询超时或未得到求解结论时，还可以尝试对一个共享内部进位做布尔余因子分解。令违例根为 $r$，代入该进位为 0 和 1 后得到 $r_0,r_1$。分别证明 $r_0$、$r_1$ 及 $r\land\neg(r_0\lor r_1)$ 不可满足。第三个查询把两条分支的结果绑定到原违例根。这个回退只在两个余因子的逻辑锥都比完整查询更小时尝试。[余因子构造与筛选](../search/carry_edges.py) · [Lean 分支覆盖证明](../search/emit_screened_lrat.py)

证书模式下，CaDiCaL 产生 LRAT，并经 RUP 检查。文件大小上限触发 `SIGXFSZ` 时，求解器会删除不完整的证书，并以 512 MiB 的上限重试一次。超时或无求解结论的查询不会作为已证明的边进入证据链。[求解器和证书重试](../search/carry_edges.py)

## 5. 搜索回退与端到端审计

搜索优先尝试识别出进位组的边，成功后即可从目标状态继续扩展。遇到停滞时，区间拟合把独立样本中暴露的反例加入后续 MILP 约束。若精确候选中有深层门且其系数 $c$ 为 $+1$ 或 $-1$，可移除该项，并把常数项加上 $\min(0,c)$，得到宽度为一的候选区间。对已经成立的精确表达式 $A$，这个变换给出 $A'\le A\le A'+1$。由采样得到的精确表达式仍只是候选，所以派生区间也要独立通过边证明。即使区间已到达目标列，恢复流程仍会继续筛选剩余的精确端点对，直到没有新进展或用完轮数。[宽度为一区间的搜索](../search/find_bracket.py) · [停滞后的恢复](../search/carry_recovery.py)

最终证明按以下顺序组合证据。

1. 验证扩展 AIG 保留原始图的前缀，并将证明所用的门列表、CNF 和违例根逐一对应起来。Lean 重放 LRAT，得到违例根恒为假。[LRAT 重放生成器](../search/emit_screened_lrat.py)
2. 验证仿射轨迹以及打包、比较器的语义，把违例根恒假转回 $T$ 的整数不等式。宽比较器从最高位逐步证明前缀小于和等于阈值。当最高有效数据位之前的前缀全为零时，首个数据位的引理先在抽象布尔变量上用两值穷举证明，再代入 AIG 的求值。这样可以避免 Lean 在化简首位比较时展开大逻辑锥。[比较器的 Lean 重放](../search/emit_edge_bound.py)
3. 从第 0 列的已知进位出发，按通过筛选的路径组合逐边定理。在终端窗口把已证明的精确进位与剩余列合成，并验证它和原始保留端口一致。最后将重建的加权前沿与无符号乘积相连，由独立审计检查 `PowerSCA.OneShotEndToEnd.exact`。[逐边组合](../search/emit_edge_composition.py) · [终端检查](../search/check_terminal.py) · [端到端证明生成](../search/prepare_cold_lean.py)

完整通过以顶层 `status.json` 中的 `lean_end_to_end: audited` 和审计索引中的 `independently_audited: true` 为准。终端余因子也可以通过独立探针诊断。该探针用于分析已保存的终端比较，默认端到端流程使用常规终端检查。[运行入口](../search/run_with_lean.py) · [终端分解探针](../search/probe_terminal_split.py)

## 6. 验证结果与复现

三个用例均由原始输入冷启动生成证据，无需提供切点、门 ID、仿射式或旧证明。表中的路径截取自最终被 Lean 重放的进位边。

| 用例 | 已证明的输出 | 高位进位路径 | 独立审计 |
| --- | --- | --- | --- |
| `radix4-area_speed-high` | PO0 = `product[63]` | `25→33→49→57→61→63` | 通过 |
| `radix4-speed-high` | PO0 = `product[60]` | `17→33→57→60` | 通过 |
| `radix8-speed-high` | PO0 = `product[60]` | `15→24→48→56→60` | 通过 |

以 `radix4-area_speed-high` 的 `33→49` 为例，两个方向的证书都使用缩放因子 2 和 160 条整数重写。该边最终送入 LRAT 的下界和上界查询分别保留 180 和 176 个 AND 节点。这里的节点数来自边的 `receipt.json`，只统计相应 CNF 使用的 AND 门。

`radix4-speed-high` 在修复首个有效数据位的 Lean 比较器重放后，使用同一次冷启动生成的证书完成独立审计。另外两个用例各从冷启动到审计完成了一次完整运行。17 项单元测试通过。

下面的命令从仓库根目录逐例执行，适用于 CPU 0–3 可用的 Linux 环境。每个进程树的 CPU 亲和性限制为这四个核。

```bash
set -e
for case in radix4-speed-high radix4-area_speed-high radix8-speed-high; do
  taskset -c 0-3 env OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
    python3 run_example.py "$case" --jobs 4
done

taskset -c 0-3 env PYTHONPATH=search OPENBLAS_NUM_THREADS=1 \
  OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  python3 -m unittest discover -s search/tests
```

每次执行打印自己的证明目录。顶层 `status.json` 的 `lean_audit` 字段指向审计索引。进位查询及其 `receipt.json` 位于该目录的 `cold/edges/`。
