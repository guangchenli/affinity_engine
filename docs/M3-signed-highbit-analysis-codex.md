# Signed 乘法器高位输出未闭合原因分析报告

**分析对象**：16-bit `signed-bms_signed_multipliers_16bit-BP-AR-BL.aig`，重点分析 PO31，对照 PO16。

**核心结论：已经定位到高位精确进位缺失的结构性原因，并通过小规模实验验证了修复方向。** 在 `/tmp` 中仅扩展进位拟合器的候选信号范围，保留原有 frontier、进位认证算法和终态窗口限制，成功建立了 cut 20、22、24、26、28 的精确进位，并使 **PO31 通过外部 RUP 检查**。

整个分析未修改主仓库代码。所有临时实验均在 `/tmp` 下进行，命令限定在 CPU 4。尚未执行新路径的 Lean 独立审计。

---

## 一、根因概述

本例存在一条完整的因果链。

```text
Signed radix4 Booth 建模
    ↓
高位引入额外的 signed correction row
    ↓
部分修正信号无法映射到原始 AIG，保留在 augmented.aig
    ↓
进位目标由 augmented frontier 计算
但精确进位拟合只允许使用 original AIG 的门
    ↓
cut 19..31 的目标超出了当前整数仿射表达式的表达能力
    ↓
最高精确进位停在 cut 18
    ↓
PO31 超出 13 位终态窗口
    ↓
no_exact_carry_in_terminal_window
```

各因素的重要性如下。

| 因素 | 判断 | 证据强度 |
|---|---|---|
| 精确进位拟合的信号集合受限 | **主要根因** | 模 2 不可表示性检验、修复实验 |
| Signed Booth 高位修正行 | 触发上述限制的直接结构因素 | frontier、row-aliases 和代码 |
| 高位 compressor peel 停滞 | 加剧问题 | compressor trace |
| `MAX_TERMINAL_WIDTH=13` | 最终触发失败的条件 | 终态代码及现场 |
| MILP 时间预算 | 部分重试受到影响 | 求解器状态 |
| SAT conflicts / seconds | 原始 PO31 失败阶段尚未进入终态 SAT | `attempts: []` |

因此，本例的首选修复方向是**让进位发现器能够使用经过限定的 augmented frontier 信号**。

---

## 二、现场分析

以下路径以 `/tmp/d-revsca31/search/` 为基准，除非特别说明。

### 2.1 PO16 与 PO31 的差异

两个现场实际采用的都是 `radix4` 模型。

| 指标 | PO16 | PO31 |
|---|---:|---:|
| 模型 | radix4 | radix4 |
| radix4 coverage | 98.77% | 90% |
| Compressor steps | 90 | 91 |
| 最高已筛查精确 cut | 15 | 18 |
| 目标与精确 cut 的距离 | 1 | 13 |
| 所需终态窗口宽度 | 2 | 14 |
| 终态外部检查 | 通过 | 无候选 |

数据来源为两个现场的 `frontier/summary.json`、`edges/index.json` 和 `terminal/result.json`。

PO31 的额外信息值得关注。

- `physical_slots = 128`
- `repaired_slots = 34`
- `peel_slots = 162`
- `peel_recovered_identities = 0`
- `simple` coverage 仅为 6.64%

这说明当前网表与 radix4 Booth 模型匹配程度较高。强制切换至 `simple` 暂时缺乏优势证据。

### 2.2 精确进位在候选发现阶段已经断掉

检查 `candidates/exact-1.json`、`exact-2.json`、`adaptive-*.json`、`gap-*.json` 后，得到以下结果。

| Cut | 初始发现结果 | 后续结果 |
|---|---|---|
| 15 | local-lp，2 项，零样本错误 | 精确认证通过 |
| 16 | alias，1 项 | 精确认证通过 |
| 17 | local-lp，17 项 | 精确认证通过 |
| 18 | local-lp，12 项 | 精确认证通过 |
| 19–21 | status 2 | adaptive 仍为 2 |
| 22–27 | status 2 | 更大候选池的 gap 重试为 1 |
| 28–30 | status 2 | adaptive 仍为 2 |
| 31 | status 2 | adaptive 为 1 |

这里的状态来自 SciPy MILP。

- `status=2` 表示当前约束问题不可行。
- `status=1` 表示达到求解限制，不能据此判断不可行。

所有高位初始拟合都有 `original_pool=2390`。初始 MILP 从中选取 640 或 660 个信号，adaptive 扩大到 760，gap 重试扩大到 1500。

仅从这些日志，还不能证明全部原始门都不足以表达目标，因为 MILP 使用了经过筛选的候选池。第四节给出了进一步的不可表示性检验。

### 2.3 高位区间进位实际可以建立

最终 `tail/index.json` 中存在以下已筛查状态。

| Cut | width=0 精确进位 | width=1 区间进位 |
|---|---|---|
| 15 | ✓ | |
| 16 | ✓ | ✓ |
| 17 | ✓ | ✓ |
| 18 | ✓ | ✓ |
| 22 | | ✓ |
| 24 | | ✓ |
| 25 | | ✓ |
| 29 | | ✓ |

这一现象说明，高位仍然能够拟合和认证近似进位。

但是区间进位无法直接交给当前终态检查器。`search/carry_refine.py:233–241` 的 refinement 也需要已有的 `candidates['exact']` 作为目标，无法凭空补出超出候选表达能力的精确进位。

因此，即便区间传播已经到达 cut 29，最高精确进位仍停在 cut 18。

---

## 三、代码层面的根因

### 3.1 Frontier 的进位目标如何定义

`search/fit_sparse_carry_ranked.py:94–115` 从 `weighted-frontiers.json` 的 `after` 部分读取加权信号，并使用 augmented AIG 进行仿真。

令第 \(j\) 列的信号加权和为

\[
C_j(x)=\sum_{(j,l,c)}c\,v_l(x)
\]

那么进位目标满足

\[
Q_0=0,\qquad
Q_{j+1}=\left\lfloor\frac{Q_j+C_j}{2}\right\rfloor
\]

精确进位拟合希望找到

\[
Q_k(x)=b+\sum_i a_i g_i(x)
\]

其中 \(b,a_i\) 是整数，\(g_i\) 是候选布尔信号。

只要该等式对全部输入成立，就能形成 width=0 的精确进位候选，随后还需通过独立认证。

问题出在目标信号来源与拟合信号来源不一致。

### 3.2 目标使用 augmented AIG，拟合仅使用 original AIG

`search/fit_sparse_carry_ranked.py:93–99` 同时读取原始图和增强图。

```python
n,g,outs=read(o.original)
na,ga,_=read(o.augmented)
...
u,mask,support=bits(n,ga,pts)
```

但是三个主要候选发现路径都限制在原始图。

| 路径 | 代码位置 | 候选范围 |
|---|---|---|
| Local LP | `fit_sparse_carry_ranked.py:62–64` | `range(1,n+len(g)+1)` |
| Direct alias | `fit_sparse_carry_ranked.py:137` | `range(1,n+len(g)+1)` |
| OMP / MILP | `fit_sparse_carry_ranked.py:147` 起 | `range(1,n+len(g)+1)` |

本例的图规模为：

| 图 | PI 数 | AND 门数 | 最大变量编号 |
|---|---:|---:|---:|
| original | 32 | 2372 | 2404 |
| augmented | 32 | 4228 | 4260 |

原始图最大的正极性 literal 为 4808。

而 PO31 的高位 frontier 中存在大量大于 4809 的 literal，包括 `6675`、`6681`、`6687` 等。这些信号参与进位目标计算，却无法进入原始拟合器的候选集合。

另外，`search/certify_sparse_carry.py:89–94` 也有原始门范围断言。不过当前主搜索流程使用的是 `carry_edges.py` 做进位边认证，见 `search/run_search.py:144–147`。这一点使得本例可以通过较小改动进行验证。

### 3.3 Signed Booth 修正行是具体的结构来源

关键代码位于 `search/booth_splice.py:80–86`。

```python
if data.signed:
    sigma=data.pu_literal(nb-1)
    mag=[b.land(sigma,recoder.pu_literal(k)) for k in range(na)]
    rows.append((sigma,[b.lxor(l,sigma) for l in mag]))
```

这里为 signed data operand 引入了一行额外修正项，对应

\[
-s_{\mathrm{data}}\cdot 2^{n_b}\cdot A_u
\]

本例 `frontier/splice/summary.json` 显示 `swap_operands=true`。该修正行从第 16 列开始。

`frontier/row-aliases.json` 中的第 9 行正是这条修正行，其 `sign=32`，参考位包含以下信号。

| Frontier 列 | 修正行 literal | 情况 |
|---|---:|---|
| 16 | 4863 | 增强图信号 |
| 17 | 6663 → 4869 | 已建立替代映射 |
| 18 | 6669 | 增强图信号 |
| 19 | 6675 | 增强图信号 |
| 20 | 6681 | 增强图信号 |
| 21 | 6687 | 增强图信号 |
| … | … | … |
| 30 | 6741 | 增强图信号 |
| 31 | 6747 | 增强图信号 |

对应的 `frontier/repairs/summary.json` 记录：

```text
missing   = 48
found     = 34
exact_rup = 34
```

仍有 14 个缺失位置没有得到这种修复。

`search/run_raw_frontier.py:83–93` 对于没有 physical mapping 和 repaired mapping 的位置，直接保留生成的参考行信号。

```python
dst=physical.get((j,k),repaired.get((j,k),row[k]))
```

这是有效的 frontier 构建方式，但会产生当前原始门拟合器无法直接选用的项。

### 3.4 高位 compressor peel 同时停滞

对 `frontier/compressors.json` 的 91 个步骤按列统计。

| 列 | Compressor steps |
|---|---:|
| 9–15 | 每列 8 |
| 16 | 6 |
| 17 | 1 |
| 18–31 | **0** |

`search/column_peel.py:56–79` 只将已匹配或已修复的位置纳入可用 token。缺失的位置被计入 `opaque` 并跳过。

`column_peel.py:91–111` 则需要所消费的操作数在对应列全部可用，才可以应用压缩规则。

所以高位存在两个叠加因素。

1. 部分 signed correction 信号未被匹配到原始结构。
2. 高位无法继续通过现有 compressor 规则压缩掉这些信号。

不过，后面的实验表明，无需先解决整个高位 compressor recovery 问题，也有机会完成 PO31。

---

## 四、进一步验证：是否存在原始门上的精确整数仿射解

这是本次分析最重要的诊断实验。

仅凭 MILP 失败无法区分超时、候选池不足和表达式不存在，因此我使用模 2 线性代数做了一个独立的必要条件检验。

### 4.1 检验原理

假设存在精确整数仿射表达式

\[
Q_k(x)=b+\sum_i a_i g_i(x)
\]

那么模 2 后必然满足

\[
Q_k(x)\bmod 2 =
(b\bmod 2)\oplus
\bigoplus_{i:a_i\text{ 为奇数}}g_i(x)
\]

也就是说，进位目标的奇偶性向量必须属于以下 GF(2) 线性空间：

\[
\operatorname{span}_{GF(2)}
\{1,\text{全部原始 PI},\text{全部原始 AND 门}\}
\]

这个必要条件允许：

- 全部原始门参与，不做相关性排序。
- 任意整数系数。
- 任意项数。
- 任意 L1 范数。
- 任意常数偏置。

如果在一个有限输入集合上已经无法满足该条件，那么全输入域上的整数仿射解也不可能存在。

### 4.2 实验结果

做了两组独立检验。

| 输入集合 | 原始信号 GF(2) 秩 | cut 15–18 | cut 19–31 |
|---|---:|---|---|
| 4096 组确定性随机输入 | 964 | 必要条件成立 | 全部不成立 |
| 1024 组固定结构输入 | 178 | 必要条件成立 | 全部不成立 |

第二组输入取：

\[
A\in\{0,\texttt{0x8000}\},\quad B\in[-256,255]
\]

同时检查了由 frontier 计算出的各列结果位与原始 AIG 对应 PO 在这些输入上的一致性。

临时检验脚本保留在：

- `/tmp/m3rank.ouGd/test.py`
- `/tmp/m3rank.ouGd/check.py`

这不是通过多少随机样本获得的概率性置信结论。对于**当前 frontier 和原始门整数仿射表达式这一特定假设空间**，有限输入集合上的线性不一致已经足以排除全域解。该检验由独立 Python 脚本执行，未经过 Lean 形式化。

### 4.3 哪些信号补充了缺失的表达能力

在 4096 组输入上，将实际 frontier 中的增强图信号逐步加入上述 GF(2) 基底，发现以下修正行信号依次引入新的独立维度。

| 列 | 新增独立 literal |
|---|---:|
| 19 | 6675 |
| 21 | 6687 |
| 23 | 6699 |
| 25 | 6711 |
| 27 | 6723 |
| 29 | 6735 |
| 31 | 6747 |

加入这些信号后，全部高位进位的模 2 必要条件均可满足。

这也解释了为什么 cut 18 与 cut 19 之间出现明显分界。

对于任意一列，都有

\[
Q_k\bmod2=PO_k\oplus(C_k\bmod2)
\]

当该列含有无法由原始门线性表示的修正信息时，精确进位的奇偶性也会受到影响。

### 4.4 对“算法局限还是结构性不存在”的回答

需要区分三个层次。

| 问题 | 本例结论 |
|---|---|
| 数学上的精确进位是否存在 | 存在，由列递推确定 |
| 当前 frontier 下，能否只使用原始门构造整数仿射精确进位 | **cut 19–31 不存在这种表达式** |
| 适当加入增强图信号后，能否建立精确进位并认证 | **可以，已经实验验证** |

因此，这是 signed 高位结构触发的**候选表达能力限制**。在当前原始门假设空间内存在结构性不可表示问题，但该限制可以通过改进发现算法解除。

---

## 五、修复方向的小预算验证

### 5.1 实验方法

我在 `/tmp/m3rank.ouGd/fit.py` 中创建了拟合器的临时副本，仅调整 local LP 的候选集合，允许它使用实际出现在加权 frontier 上的增强图信号。

保留不变的部分包括：

- 原始 AIG。
- PO31 已有的 radix4 frontier。
- 原有列进位目标。
- 原有 LP 系数限制。
- 原仓库 `carry_edges.py`。
- 原仓库 `check_terminal.py`。
- `MAX_TERMINAL_WIDTH=13`。
- 原有 RUP 检查器。

进一步缩小候选范围后发现，针对本例的偶数 cut，**仅补入前一列的增强图信号**，便可以得到相同的五个成功拟合结果。

### 5.2 新增精确进位候选

| Cut | LP 候选池 | 表达式项数 | 使用的关键增强 literal | 样本错误 |
|---|---:|---:|---:|---:|
| 20 | 228 | 10 | 6674 | 0 |
| 22 | 210 | 9 | 6686 | 0 |
| 24 | 158 | 8 | 6698 | 0 |
| 26 | 134 | 7 | 6710 | 0 |
| 28 | 88 | 6 | 6722 | 0 |
| 30 | 64 | 3 | 6734 | 0 |

上述 literal 采用正极性变量表示，例如 `6674` 与 frontier 的 `6675` 对应相同变量、相反极性。

以 cut 28 为例，发现的表达式是

\[
Q_{28}
=3+v_{4620}+v_{4636}-v_{4664}
-v_{4682}+v_{4704}-v_{6722}
\]

只增加一个原始图之外的变量，就能形成非常稀疏的候选。

### 5.3 使用现有进位认证器实际检查

以现场已有的 cut 18 精确进位为起点，将新候选交给原仓库 `carry_edges.py`，单任务执行，每次 SAT 查询限制为 10000 conflicts。

| 进位边 | Lower 检查 | Upper 检查 | SAT conflicts 下界 / 上界 |
|---|---|---|---:|
| 18 → 20 | RUP 通过 | RUP 通过 | 99 / 81 |
| 20 → 22 | RUP 通过 | RUP 通过 | 49 / 29 |
| 22 → 24 | RUP 通过 | RUP 通过 | 151 / 99 |
| 24 → 26 | RUP 通过 | RUP 通过 | 49 / 29 |
| 26 → 28 | RUP 通过 | RUP 通过 | 151 / 97 |
| 28 → 30 | RUP 通过 | 局部抽象存在反例 | 477 / 518 |

**成功将最高精确进位从 cut 18 推进到 cut 28。**

cut 30 的失败也说明样本零错误不能替代认证。该候选被现有认证器正确拒绝，没有被用于后续终态证明。

实验数据位于 `/tmp/m3rank.ouGd/edges/index.json` 和对应子目录。

### 5.4 PO31 终态实际通过

将新的已筛查进位集合直接交给原仓库 `check_terminal.py`，使用 20000 conflicts 的小预算。

结果为：

```json
{
  "closed_by_external_screen": true,
  "candidate": {
    "cut": 28,
    "width": 0
  },
  "window_width": 4,
  "status": "rup_checked"
}
```

以上摘取自结果与 attempt 字段。

- 实际 SAT conflicts 为 **559**。
- `proof-check.log` 输出 `VERIFIED RUP UNSAT`。
- 无需修改终态宽度。

现场路径：

- `/tmp/m3rank.ouGd/end/result.json`
- `/tmp/m3rank.ouGd/end/candidate-0/solver.log`
- `/tmp/m3rank.ouGd/end/candidate-0/proof-check.log`

最终得到的外部筛查路径为：

```text
已有精确进位 cut18
        ↓
       cut20
        ↓
       cut22
        ↓
       cut24
        ↓
       cut26
        ↓
       cut28
        ↓
 PO31（4 位终态窗口）
        ↓
 VERIFIED RUP UNSAT
```

这一结果是目前最直接的根因验证。

**验证边界**：本实验复用了原现场的已筛查前缀，并检查了新增进位边和终态。尚未从头重跑完整搜索，也没有生成并完成新路径的 Lean 独立审计，因此目前不能宣布 PO31 已完成端到端证明。

---

## 六、为什么直接放宽终态窗口不是首选

`search/check_terminal.py:10,23–31,39` 中的逻辑为：

```python
MAX_TERMINAL_WIDTH = 13

exact = [
    r for r in d['verified_up_to_screen_only']
    if r['cut'] <= k and r['width'] == 0
]

candidates = sorted(
    (r for r in exact if k-r['cut'] < MAX_TERMINAL_WIDTH),
    key=lambda r: -r['cut']
)[:3]
```

因此 PO31 从 cut 18 开始时，需要宽度为

\[
31-18+1=14
\]

我通过进程内临时调整常量为 14，测试原现场的 cut 18，未修改仓库文件。

| 项目 | 原始 cut 18 路径 | 改进后 cut 28 路径 |
|---|---:|---:|
| 终态窗口 | 14 | 4 |
| SAT conflicts 限制 | 20000 | 20000 |
| 求解结果 | UNKNOWN | UNSAT |
| 实际 conflicts | 20000 | 559 |
| RUP 检查 | 未获得证明 | 通过 |

14 位窗口实验采用无证书模式进行成本探测，该查询达到冲突上限。不能据此断言默认 500 万 conflicts 一定无法完成，但可以确认窗口扩大后的 SAT 查询明显更困难。

该实验保留于 `/tmp/m3rank.ouGd/w14/`。

另外，PO30 需要单独区分。若它具有相同的 cut 18 精确进位，则

\[
30-18=12<13
\]

可以进入现有终态窗口。PO30 仍可能因终态 SAT 困难而失败。此次未读取独立 PO30 现场，不能将其具体失败状态直接等同于 PO31。

---

## 七、修复方向与优先级

### P0：扩展精确进位拟合器的 frontier 候选范围

**优先级最高，成本低，已有成功实验。**

主要修改位置：

- `search/fit_sparse_carry_ranked.py:42–81`
- `search/fit_sparse_carry_ranked.py:137–151`

建议首先采用渐进式 fallback：

1. 保留现有原始门 local LP。
2. 当其失败时，追加 `after` 中 cut 前一列的增强图变量。
3. 必要时扩大至邻近几列。
4. 仍然失败时才进入更昂贵的 OMP / MILP。
5. 对新变量使用适当代价，优先保留原始门方案。

建议使用实际 frontier 中的增强变量作为白名单，避免直接把整个 augmented AIG 的 4228 个门全部放入池中。

尤其需要避免无约束地引入参考乘积计算中后续生成的内部节点，以免产生缺乏证明价值的候选或增加审计复杂度。

**预期收益**：当前 BP-AR-BL 现场已经实验证明，最高精确 cut 可以从 18 推进到 28，PO31 外部筛查通过。

### P0 配套：验证增强图进位信号的 Lean 回放兼容性

**成本低至中等，属于正式交付前的必要验证。**

`search/carry_edges.py:517–518` 已读取增强图，并验证它包含原始图前缀。现有终态检查器也使用增强图。

但需要进一步检查：

- `search/prepare_lean.py`
- `search/emit_edge_bound.py`
- `search/emit_edge_composition.py`
- `search/emit_terminal_bound.py`
- `search/certify_sparse_carry.py:91` 的原始 literal 范围断言

重点确认新增 carry terms 能够绑定到已经审计的 augmented graph，且端到端组合没有额外的原始门编号假设。

目前外部认证路径已经成功，Lean 兼容性仍需实测。

### P1：利用 Booth stride 优先尝试跨两列的精确进位

**成本低，收益较高。**

本例成功路径呈现明显的 radix4 两列周期。

```text
18 → 20 → 22 → 24 → 26 → 28
```

每条成功边的 SAT conflicts 都在 151 以内。

建议在 `search/run_carry_discovery.py:49–54,84–147` 的重试调度中，结合实际模型 stride，优先尝试从最后一个精确 cut 向后跨一个 Booth digit 的切点。

这种策略应作为排序启发式，保留其他切点的搜索能力，不宜硬编码偶数 cut。

### P1：增加模 2 可表示性快速诊断

**成本低，可避免大量无效 MILP 重试。**

在 expensive MILP 之前，检查：

\[
Q_k\bmod2\in\operatorname{span}_{GF(2)}(1,\text{候选信号})
\]

如果不成立，可以直接切换到增强图候选或其他 frontier 表示。

本例现有 gap 重试将 pool 提高到 1500、L1 提高到 60、求解时间提高到至少 60 秒，但仍未包含真正缺失的信号。

这种预检只能用于排除不可能的候选空间。通过预检不代表存在整数仿射解，更不能替代 SAT 和 Lean 认证。

### P2：改进 signed 高位修正行的 repair 和 compressor recovery

**成本中到高，具有更广泛的潜在收益。**

重点位置：

- `search/booth_splice.py:80–86`
- `search/row_pairs.py`
- `search/column_peel.py:54–111`
- `search/run_raw_frontier.py:197–237`
- `search/sign_tail.py:43–74`

可以探索：

- 为 signed correction row 增加专门的复合信号映射。
- 识别物理实现中合并的 Booth 符号修正和常数补偿。
- 恢复高位缺失的 compressor identities。
- 比较不同等价 sign-tail 规范化方式对精确进位可表示性的影响。

目前 `run_raw_frontier.py:227` 的弱 peel recovery 主要针对 `simple` 模型。本例 radix4 低位已经成功 peel，但高位完全停滞，全局计数难以反映这种局部退化。

建议增加逐列 peel 覆盖率和未映射修正项统计。

### P3：适度放宽终态窗口

**代码成本很低，求解及证书成本不确定。**

可以在常规路径失败后增加 14–16 位窗口的可选 fallback，并设置独立预算。

适合只有一两位距离差距的实例，但应优先尝试补充精确进位。

本例小预算实验已表明，14 位窗口消耗 20000 conflicts 仍没有结果，而 4 位窗口使用 559 conflicts 即完成。

### P4：单独提高 MILP / SAT 预算

**实现成本最低，针对本例的预期收益最低。**

`search/run_search.py:72–74` 的默认 SAT conflicts 为 500 万。

`search/carry_edges.py:331–347` 表明，正的 conflicts 参数会成为主要求解预算，seconds 更多承担超时保护作用。

对于原始 PO31：

- 增加终态 SAT conflicts 无法改变 `attempts=[]`。
- 增加 MILP 时间无法消除已经证明的原始门表达能力不足。
- 扩大 L1 或系数范围同样无法突破模 2 不可表示性。

预算应留给已经具备可表示候选、实际进入 SAT 或 MILP 求解的实例。

---

## 八、最终建议

建议 M3 线 A 的下一步按以下顺序推进。

| 顺序 | 工作 | 成本 | 验收目标 |
|---|---|---|---|
| 1 | Local LP 追加邻近 frontier 增强信号 | 低 | 重现 cut 20–28 精确链 |
| 2 | 完成该路径的 Lean 独立审计 | 低至中 | PO31 端到端通过 |
| 3 | 回归 BP/SP、16/32-bit signed 语料 | 中 | 验证通用性与性能 |
| 4 | 增加 Booth stride 调度和 GF(2) 预检 | 低至中 | 减少无效搜索 |
| 5 | 改进 signed 高位 repair / peel | 中至高 | 扩大复杂拓扑覆盖 |
| 6 | 提供更宽终态 fallback | 低，但运行成本不确定 | 覆盖剩余少量实例 |

**最终判断：当前 PO