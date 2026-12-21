# M5 · P3 — `radix4-area-high:po0` 预算归因与闭合差异

目标按 [M5 计划](M5-plan.md) §P3：在 Python 后端复现
`examples/unsigned_mult_partial_out/radix4-area-high.aig`（32×32，PO0 = 结果位 63，
`model auto`）在 **full 1200 s 外层预算**下的行为，定位最后进展与超时阶段，并用
`radix4-area-low:po0`、`radix8_mux-area-high:po0` 做单变量配对。**全程不通过加大预算消除差异。**

结论先行：

- **单核协议（`--jobs 1`，本 worktree 唯一允许的配置）下：`candidates` 阶段本身在
  800 s stage 保护处超时，`run_search` 中止（退出码 1），`edges` 及以后从未启动。**
- 根因是**候选发现既慢又非确定**：`fit_sparse_carry_ranked.py` 的 MILP 带墙钟
  `time_limit`，同一 cut 的取舍随 CPU 时序/负载变化。本例的分水岭是中间精确进位
  **cut 33**：有它，`edges` 16 s 证完 `29→33→49→57→61`，并由 cut 61 的 3 位窗口
  闭合 terminal（§4 E-D′）；没它，`edges` 只能走跨度 20 的 `29→49`，在 5 000 000
  冲突上限内不可判（CNF 16 429 变量 / 25 109 子句）。
- 单核 `--jobs 1` 能得到 cut 33，但 12 个候选子任务串行 + interval/adaptive/gap
  重试把 `candidates` 拖过 800 s；`--jobs 4`（非协议、单核过度订阅）344 s 完成
  却漏掉 cut 33。**两种配置都失败，原因不同，但都落在候选发现阶段。**

因此单核协议下 `terminal-early`、`edges-final`、`endpoint`、`tail`、`terminal`、
`recovery` **从未启动**，`status.json.steps` 只有 `frontier`。

---

## 1. 复现命令与运行环境

工作树 `guangchenli/m5-p3`，源 SHA `b82cef4`。工具：`/usr/bin/cadical`（CaDiCaL
2.1.3）、`g++ 15.2.0` 构建的 `affine-extract`、CPython 3.13。

**单核约束**：本 worktree 被 OS 固定到 **1 个 CPU core**（`nproc=1`，
`sched_getaffinity={2}`）。所有 harness / 搜索 / Lean / 构建运行**只用单核**：
`AFFINITY_ENGINE_CPUS` 不设置（继承该核 affinity），**不传 `--cpus`**
（注意 `--cpus 1` 会 `sched_setaffinity(set(range(1)))` 改钉到 core 0，属于「自行换核」，
禁用），并且**所有搜索用 `--jobs 1`**，避免在单核上做并行求解。

> 最初一轮误用 `--jobs 4`（违反上述约束），会因单核时间片把墙钟放大且改变 MILP 结果。
> **§2/§4/§5 的关键数字已用 `--jobs 1` 重测**；仅 E-C 一节仍标注为 `--jobs 4` 对照
> （其结论与时序无关）。早期 `--jobs 4` 产物保留在 `/tmp/ae-p3/target-full*` / `control-mux*`。

```bash
export PYTHONPATH="$PWD/search${PYTHONPATH:+:$PYTHONPATH}"
bash scripts/build_affine.sh          # 生成 affine-extract
mkdir -p /tmp/ae-p3
unset AFFINITY_ENGINE_CPUS
timeout 1200 python3 search/run_with_lean.py \
  examples/unsigned_mult_partial_out/radix4-area-high.aig \
  --out /tmp/ae-p3/target-j1 \
  --a-width 32 --b-width 32 --output-index 0 --product-bit 63 \
  --model auto --jobs 1 --solver-seconds 16 --no-cert
# 退出码 1：candidates 于 800 s stage 保护处 subprocess.TimeoutExpired；
# /usr/bin/time -v 记录在 /tmp/ae-p3/target-j1.runlog
```

预算语义（对应用户要求区分的三层时限）：

| 层级 | 参数 | 本运行取值 | 代码位置 |
| --- | --- | --- | --- |
| 外层墙钟 | 回归 harness `_exec(timeout=...)` / 本例 `timeout 1200` | **1200 s** | `tests/regression.py:36-38,199-208` |
| 早期 terminal | `--early-terminal-seconds` | **300 s**（`run_with_lean` 未透传，取 `run_search.py:77` 默认） | `run_search.py:157` |
| 单查询保护 | `hang_seconds(conflicts, seconds)` | **600 s**（`conflicts=5e6>0` ⇒ `max(16, AFFINITY_ENGINE_HANG_SECONDS=600)`） | `solver_budget.py:10,32-34`；`carry_edges.py:347` |

> 关键：因为传入正冲突上限 `--conflicts 5000000`，`--solver-seconds 16` **不生效**，
> 每条查询的墙钟保护被抬到 600 s。5 000 000 冲突上限本身是冻结清单默认
> （`M4-D-baseline-report.md` §G1；`solver_budget.py`）。

---

## 2. 每阶段耗时表（`model auto`，full 1200 s）

以**单核协议**（`--jobs 1`、不传 `--cpus`、`AFFINITY_ENGINE_CPUS` 未设置）为准。
单核下 `candidates` 阶段本身即触发 stage 硬超时，行为与并行时不同。

### 2.1 单核协议（primary）：`/tmp/ae-p3/target-j1`

| 阶段（`status.steps`） | 墙钟 s | 结果 | 证据 |
| --- | ---: | --- | --- |
| `frontier` | 2.020 | 完成；`model=radix4` | `frontier/summary.json` |
| **`candidates`** | **800.0（硬超时）** | `run_search.py:125` 的 `run(...,timeout=800)` 触发 `subprocess.TimeoutExpired`，**整个搜索中止** | `target-j1.runlog` |
| `edges` / `terminal-early` / `edges-final` / `endpoint` / `tail` / `terminal` / `recovery-1..4` | 未启动 | — | `status.steps` 无键 |
| **外层总计** | ≈ **802** | `run_with_lean.py` 退出码 **1**（tool error，非正常 `unclosed`） | `target-j1.runlog` |

`status.json` 停在 `steps={frontier}`、`external_terminal=not_run`；`model=radix4`、
peel 214/589。**单核下 1200 s 外层预算根本没机会被用到——800 s 的候选 stage 保护先中止了搜索。**

单核下 `--jobs 1` ⇒ `ThreadPoolExecutor(max_workers=1)`，`candidates` 的 12 个子任务
（3 exact + 2 interval + 5 adaptive + 4 gap，外加额外重试）**串行**执行，
逐任务耗时（`candidates/*.json` mtime）：

| 任务 | 完成时刻 | 耗时 | 是否有可用候选 |
| --- | --- | ---: | --- |
| `exact-0/1/2` | 16:23:37 / 16:24:24 / 16:25:30 | 10 / 47 / 66 s | 16 条（含 **cut 33**） |
| `interval-mid` | 16:28:06 | ≈156 s | **0** |
| `interval-grid` | 16:29:26 | ≈80 s | **0** |
| `adaptive-0..4` | 16:29:45–16:31:01 | ≈76 s | **0** |
| `gap-0` | 16:31:03 | 2 s | **0** |
| `gap-2` | 16:33:05 | **122 s** | **0** |
| `gap-4` | 16:35:06 | **121 s** | **0** |
| `gap-6` | 16:37:07 | ≈120 s（stage 于 16:36:47 超时，子进程稍后落盘） | **0** |

`run_carry_discovery.py:74` 只接纳 `errors==0` 的记录，interval 分支另要求
`training_bad==stress_bad==0`（`:78`）；上表 interval/adaptive/gap **全部落空**，
单核下这些零产出重试本身就把 `candidates` 推过 800 s。

### 2.2 单核未返回阶段补记（开始时间 / cut / SAT 调用量 / 冲突数 / 峰值内存 / 终止原因）

| 阶段 | 开始时刻 | cut | SAT 调用量 | 冲突数 | 峰值内存 | 终止原因 |
| --- | --- | --- | ---: | --- | --- | --- |
| `candidates` | 16:23:27 | —（仅 MILP/仿真） | **0** | 0 | — | **800 s stage 硬超时** |
| `edges` 及以后 | — | — | 0 | 0 | — | **从未启动** |

`candidates` 全程不调用 SAT（纯 MILP + 仿真）。恢复日志：无。

### 2.3 对照：`--jobs 4`（非协议，单核上过度订阅）

早期一轮用 `--jobs 4`（**违反单核约束**），`candidates` 在 344 s 内完成（4 worker
时间片交错，MILP `time_limit` 到达解与单核不同），随后 `edges` pass 1 超时：

| 阶段 | 墙钟 s | 结果 | 证据 |
| --- | ---: | --- | --- |
| `frontier` | 2.019 | 完成；`model=radix4`（coverage 0.969） | `frontier/summary.json` |
| `candidates` | 343.707 | 完成；15 条 exact，0 条 interval | `candidates/candidate-roster.json` |
| `edges`（pass 1，`--exclude-cut 63`） | ≈854（被杀） | 只证到 cut 29；卡在 `29→49` | `edges/index.json` |
| `terminal-early` 及以后 | 未启动 | — | `status.steps` 无键 |
| 外层合计 | 1200.0 | `timeout` 退出码 124 | `.runlog` |

资源：峰值 RSS 440 140 KiB；user 624.96 s / sys 4.07 s；CPU 利用率 52%。
`edges` pass 1 内部：

| 目标 | 源 | 跨度 | 判定 | 单查询 |
| --- | ---: | ---: | --- | --- |
| cut 2…29（11 条） | 0/2/…/25 | ≤8 | `screened` | 合计 ≈6 s |
| **cut 49** | 29 | **20**（group 边） | `solver_no_verdict` → cofactor 未决 | lower 5 000 000 冲突 @ ≈600 s；cofactor 各 19 749 变量，被杀时 ≈1.5 M 冲突 |

> ⚠️ **`--jobs` 会改变搜索路径**：单核 `--jobs 1` 的候选 roster 多出 exact cut 33
> （`fit_sparse_carry_ranked.py` 的 MILP 带 `time_limit`，单核与 4-worker 到达解不同），
> 证明候选集**不是**时序无关的。故 §2.1 才是协议内的可信数据，§2.3 仅作对照。

---

## 3. 根因

**真正的根因：候选发现（`candidates`）既非确定、又在单核上超时，直接决定成败。**
`fit_sparse_carry_ranked.py` 用带墙钟 `time_limit` 的 MILP 拟合每个 cut；**同一个
cut 在不同 CPU 时序/负载下会得到不同结论**。对本例，唯一的分水岭是 **cut 33**
（跨度只有 4 的中间精确进位）：

| 观测 | 有 cut 33 | 无 cut 33 |
| --- | --- | --- |
| `edges` 路径 | `29→33→49→57→61`，全部秒级 | 只能用跨度 20 的 group 边 `29→49` |
| `edges` 耗时 | **16.2 s 闭合到 cut 61** | `29→49` 打满 5 M 冲突，>1150 s 不可判 |
| terminal | cut 61 起 3 位窗口，`rup_checked` | 窗口内无 exact cut，无法启动 |

`fit_sparse_carry_ranked.py` 对 cut 33 的记录（同脚本同参数）：单核 `--jobs 1`
得 `errors=0`（入 roster）；`--jobs 4` 得 `errors=None,status=1`（撞 `time_limit`，被丢弃）。
于是两条路径都失败，但原因不同：

- **单核 `--jobs 1`（协议内）**：roster 含 cut 33（下游可秒级闭合），但 12 个候选子任务
  串行 + interval/adaptive/gap 重试使 `candidates` 超过 `run_search.py:125` 的
  `timeout=800`，触发 `subprocess.TimeoutExpired`，**整个搜索中止**（退出码 1），
  连 `edges` 都没开始。
- **`--jobs 4`（非协议）**：`candidates` 344 s 完成，但 MILP 时序不同、**漏掉 cut 33**，
  `edges` 只能走 `29→49`：窗口宽度 21（`D=2^20`），`local_threshold` 产出 16 429 变量 /
  25 109 子句的 CNF，CaDiCaL 5 000 000 冲突上限内不判决，`try_carry_cofactors` 的
  19 749 变量分裂同样打满上限。

**次级放大器**：`candidates` 中的 interval-mid/grid、adaptive、gap 重试基本零产出
（单核 ≈600 s、并行 ≈258 s），既推高耗时又无助于补出 cut 33；`edges` 又按
`(cut,width,…)` 升序处理（`carry_edges.py:541,550`），缺 33 时会把预算锁在 `29→49`，
terminal 窗口内的 57/61 从未被尝试（`run_search.py:148-165` 的就近 terminal 优化无法触发）。

---

## 4. 单变量配对实验

所有实验只改一项；除注明外均为 `--no-cert`、**`--jobs 1`**、不传 `--cpus`、
`AFFINITY_ENGINE_CPUS` 未设置、`--conflicts 5000000`。

### E-A 显式 `radix4` vs `auto`（模型选择）

```bash
python3 search/run_raw_frontier.py examples/unsigned_mult_partial_out/radix4-area-high.aig \
  --a-width 32 --b-width 32 --output-index 0 --product-bit 63 \
  --solver /usr/bin/cadical --affine-extractor ./affine-extract --model auto   --out /tmp/ae-p3/expA-auto
python3 search/run_raw_frontier.py examples/unsigned_mult_partial_out/radix4-area-high.aig \
  --a-width 32 --b-width 32 --output-index 0 --product-bit 63 \
  --solver /usr/bin/cadical --affine-extractor ./affine-extract --model radix4 --out /tmp/ae-p3/expA-radix4
```

结果：两次 `augmented.aig` **逐字节相同**；解析模型均为 `radix4`；peel（214/589）一致。
唯一差异是 `--model auto` 额外报告检测用的 `model_coverage` 四模型块。
**`auto` 与显式 `radix4` 在搜索行为上等价** —— 这一杠杆不改变差异。

### E-C 末边顺序：延后无用 cut 49（`--exclude-cut 49 63`）

> 下表实验在早期 `--jobs 4`（非协议）下测得；结论（`29→57` 同样不可判）与时序无关，
> 但绝对秒数受单核过度订阅影响。

```bash
cp -r /tmp/ae-p3/target-full/search /tmp/ae-p3/expC-defer49-search
AFFINITY_ENGINE_NO_CERT=1 timeout 700 python3 search/carry_edges.py \
  examples/unsigned_mult_partial_out/radix4-area-high.aig \
  /tmp/ae-p3/expC-defer49-search/frontier \
  /tmp/ae-p3/expC-defer49-search/candidates/candidate-roster.json \
  --out /tmp/ae-p3/expC-defer49-search/edges --jobs 4 --solver /usr/bin/cadical \
  --extra-affine /tmp/ae-p3/expC-defer49-search/frontier/affine-four.jsonl \
  --seconds 16 --conflicts 5000000 --exclude-cut 49 63 --extend
```

结果：跳过 49 后直接尝试 `29→57`（跨度 28）。该 lower 查询同样在 **5 000 000 冲突
@ ≈500 s** 打满上限，`solver_no_verdict`，再入 cofactor。**延后 49 无效**——
高 cut 同样只能靠大跨度 group 边到达。

### E-D 候选集决定成败：cut 33 的有无（决定性）

**E-D′（单核协议，primary）**：把单核 `target-j1` 的 frontier + roster 直接喂给
`carry_edges`（`--exclude-cut 63`，`--jobs 1`）：

```bash
AFFINITY_ENGINE_NO_CERT=1 timeout 1150 python3 search/carry_edges.py \
  examples/unsigned_mult_partial_out/radix4-area-high.aig \
  /tmp/ae-p3/target-j1/search/frontier \
  /tmp/ae-p3/target-j1/search/candidates/candidate-roster.json \
  --out /tmp/ae-p3/expD-j1/edges --jobs 1 --solver /usr/bin/cadical \
  --extra-affine /tmp/ae-p3/target-j1/search/frontier/affine-four.jsonl \
  --seconds 16 --conflicts 5000000 --exclude-cut 63
```

结果：**16.19 s** 内证完 `0→2→…→29→33→49→57→61`（15 条，全部 `screened`），
其中 `cut49 via33`（跨度 16）、`cut57 via49`（跨度 8）、`cut61 via57`（跨度 4）
都是小查询（`rup_checked`，live 412/90/46）。再接 terminal：

```bash
AFFINITY_ENGINE_NO_CERT=1 python3 search/check_terminal.py \
  examples/unsigned_mult_partial_out/radix4-area-high.aig \
  /tmp/ae-p3/target-j1/search/frontier /tmp/ae-p3/expD-j1/edges/index.json \
  --out /tmp/ae-p3/expD-j1/terminal --solver /usr/bin/cadical \
  --checker search/screen_rup.py --seconds 16 --conflicts 5000000
```

`result.json: closed_by_external_screen=true`，attempt
`(status=rup_checked, window_width=3, cut=61)`。
**即：只要 roster 含 cut 33，整条进位链 + terminal 都在十几秒内闭合。**

**差异点**：`fit_sparse_carry_ranked.py` 对 cut 33 的表述（同一脚本，同一参数
`--first 25 --last 43 --pool 640 --seconds 7`）：

| run | cut 33 记录 | 是否入 roster |
| --- | --- | --- |
| 单核 `--jobs 1`（`target-j1`） | `errors=0`（MILP 在 7 s 内找到零误差拟合） | **是** |
| `--jobs 4`（`target-full`） | `errors=None, status=1`（MILP 先撞到 `time_limit`） | 否 |

⇒ **候选发现带墙钟 `time_limit`，输出（cut 33 的有无）随 CPU 时序/负载而变**，
而 cut 33 的有无直接决定成败。这是本次差异的**真正根因**。

**E-D（`--jobs 4` 非协议对照）**：因 roster 缺 cut 33，`edges` 只能走跨度 20 的
`29→49` group 边——lower 在 ≈375–600 s 打满 5 M 冲突（`solver_no_verdict`），
cofactor 两查询各 19 749 变量、各在 600 s 单查询墙上超时；1150 s 内
`edges/index.json` 停在 cut 29。对照命令：

```bash
cp -r /tmp/ae-p3/target-full/search /tmp/ae-p3/expD-longedge-search
AFFINITY_ENGINE_NO_CERT=1 timeout 1150 python3 search/carry_edges.py \
  examples/unsigned_mult_partial_out/radix4-area-high.aig \
  /tmp/ae-p3/expD-longedge-search/frontier \
  /tmp/ae-p3/expD-longedge-search/candidates/candidate-roster.json \
  --out /tmp/ae-p3/expD-longedge-search/edges --jobs 4 --solver /usr/bin/cadical \
  --extra-affine /tmp/ae-p3/expD-longedge-search/frontier/affine-four.jsonl \
  --seconds 16 --conflicts 5000000 --exclude-cut 63 --extend
```

结果：孤立环境（无同机竞争）下 `29→49` lower 于 **≈375 s** 打满 5 M 冲突
（`receipt.json: status="solver_no_verdict"`），cofactor split 的 zero/one 两个
19 749 变量查询**各在 600 s 单查询保护墙上超时**（`cofactor_split.checks = {zero: timeout, one: timeout}`），
随后 upper 侧查询在 1150 s 外层墙被杀。1150 s 内 `edges/index.json` 始终停在 cut 29。
与 E-D′ 对照可见：`29→49` 之所以不可判，正是因为缺 cut 33——一旦有 33，
`33→49` 的 live 只有 412 节点、秒级闭合。**根因是候选集（cut 33），不是大跨度边本身。**

### E-B 早期 terminal 时间分配（`--early-terminal-seconds`）

该杠杆只在 pass 1 已证出窗口内 exact cut 时才生效（`run_search.py:154-165`）。
单核协议下 pass 1 从未启动；`--jobs 4` 对照中 pass 1 也从未证出 cut ≥ 51。
两种配置下 `terminal-early` 都没有可用的输入，时间分配无对象。
**结论：在 `radix4-area-high:po0` 上，早期 terminal 分配不是可达的瓶颈。**
（反例见 E-D′：一旦 roster 含 cut 33，pass 1 秒级证出 cut 61，terminal 立即有对象并闭合。）

### E-E 恢复策略（`--recovery-rounds`）

`recovery` 只在 `edges-final` 与 `terminal` 都失败后才进入（`run_search.py:209-210`）。
单核协议下从未到达；故恢复策略同样不是可达瓶颈。（`radix8_mux-area-high:po0` 单核下
`recovery` 确实启动并把 cut 从 29 推到 52，但最终仍超 1200 s。）

### 对照 `radix4-area-low:po0`（单核 `--jobs 1`）

```bash
unset AFFINITY_ENGINE_CPUS
timeout 600 python3 search/run_with_lean.py \
  examples/unsigned_mult_partial_out/radix4-area-low.aig \
  --out /tmp/ae-p3/low-j1 --a-width 32 --b-width 32 \
  --output-index 0 --product-bit 8 --model auto --jobs 1 --solver-seconds 16 --no-cert
```

`steps = {frontier 1.316, candidates 2.329, edges 1.467, terminal-early 0.064, tail 0.010}`，
总 ≈5.2 s，`external_terminal=screened`。同族、同位宽，仅结果位不同：
低位 8 的候选 dense、边短、terminal 直接闭合。**差异来自结果位 63 的高位几何**，不是模型或位宽。

### 对照 `radix8_mux-area-high:po0`

（单核协议 `--jobs 1`，`/tmp/ae-p3/mux-j1`）

```bash
unset AFFINITY_ENGINE_CPUS
timeout 1200 python3 search/run_with_lean.py \
  examples/unsigned_mult_partial_out/radix8_mux-area-high.aig \
  --out /tmp/ae-p3/mux-j1 --a-width 32 --b-width 32 \
  --output-index 0 --product-bit 63 --model auto --jobs 1 --solver-seconds 16 --no-cert
```

解析模型 **radix8**。单核 `status.steps`：`candidates 599.291`、`edges 10.784`、
`edges-final 0.214`、`endpoint 0.164`、`tail 0.056`，以及 `terminal` / `terminal-early`
与 `recovery-1/2/3`（`recovery-1-relaxed 27.8 s`、`recovery-2-propagate 10.2 s`、
`recovery-3-brackets 21.6 s` 等）。日志显示 recovery 把 certified cut 从 29 推到
48→52，并在 cut 54–62 找 bracket。**最终于外层 1200 s 被杀（退出码 124）**，
停在 recovery 的一次 `carry_refine` 查询。

（非协议 `--jobs 4` 对照：candidates 334.8 s，总 465 s，`unclosed`
`no_exact_carry_in_terminal_window`；第二次冷跑 504 s 同结论。`--jobs 4` 下 recovery
没把 cut 推过 17；`--jobs 1` 下 recovery 推进更远但更慢，最终仍超时。）

> ⚠️ 与 [M5-plan](M5-plan.md) §P0.2「`radix8_mux-area-high:po0` 由 fail 转 pass」不符：
> 本工作树冻结预算、`--no-cert` 下，`--jobs 4` 两次 unclosed、`--jobs 1` 一次
> 外层 1200 s 超时。建议维护者复核该条目的达成条件。

---

## 5. 归一化对照表（单核协议 `--jobs 1`）

| 维度 | radix4-area-high:po0 | radix4-area-low:po0 | radix8_mux-area-high:po0 |
| --- | --- | --- | --- |
| 位宽 / 结果位 | 32×32 / 63 | 32×32 / 8 | 32×32 / 63 |
| 解析模型 | radix4 | radix4 | radix8 |
| `frontier` s | 2.020 | 1.316 | 2.218 |
| `candidates` s | **800 硬超时** | 2.329 | 599.291 |
| `edges` s | 未启动 | 1.467 | 10.784 |
| 后续阶段 | 未启动 | terminal-early 0.064 / tail 0.010 | recovery 1–3，随后被杀 |
| **结果** | **退出码 1（candidates stage 超时中止）** | ≈5.2 s 闭合 | **外层 1200 s 超时（124）** |
| 非协议 `--jobs 4` | edges ≈854 s 被杀（124） | — | unclosed（465 / 504 s） |

共性：**两个结果位 63 的例都在 `candidates` 耗费数百秒**（单核 599–800+ s），低位例 <3 s。
差异在于结果位 63 依赖 cut 33 这类中间 carry 才能凑出 terminal 窗口内的 exact cut，
而候选发现是否给出它取决于带 `time_limit` 的 MILP 时序（§4 E-D）。

补充：同一 `radix4-area-high.aig` 的 **PO1（结果位 29）** 在 400 s 诊断墙内
（`--jobs 4`：candidates 303.7 s + edges 21.1 s）已进入 `terminal-early` 但未返回，
`edges` 只证出 exact {0,2,3,4,6,7,8,17,18} 加区间 {17,25}。
说明该 AIG 的**高位输出整体偏难**且都背数百秒的 candidates 固定开销，
并非仅 bit 63 一个孤例。

---

## 6. 维护者裁决与后续（对齐 M5-plan §7 第 4 项）

按 [M5-plan](M5-plan.md) §8 已登记：开发阶段 `radix4-area-high:po0` **维持 `fail`**，
P3 只做分析、不阻塞发布。本轮证据支持该维持：

- 原 `auto/full` 配置独立冷跑 **单核 1/1 中止**（`candidates` 于 800 s stage 保护处中止，
  退出码 1；未达 3/3 闭合门槛）。
- 不靠加大预算无法消除差异：单核下 `candidates` 阶段本身即超时；并行下候选发现漏掉
  cut 33，使 `edges` 退化为不可判的大跨度 group 边。两处都指向候选发现。
- **已证下游可闭合**：把单核 roster（含 cut 33）直接喂 `edges`，16 s 证完 `…→61`，
  terminal 从 cut 61 以 3 位窗口 `rup_checked` 闭合。所以缺的不是下游能力。
- 最小复现与剩余瓶颈见上；后续负责人建议：
  1. **让候选发现确定且够快**（首选方向）：给 `fit_sparse_carry_ranked.py` 的 MILP
     去掉/放大 `time_limit` 或固定随机种子与迭代步数，使 cut 33 这类中间 carry 不再
     取决于 CPU 时序；并对「大 pool 长 MILP 零产出」的 interval/gap 重试**早停**，
     把单核 `candidates` 从 >800 s 压回保护线内（外层 1200 s 不变）。
  2. 让 `edges` 对**terminal 窗口内**的候选（57/61）优先于窗口外候选，并在缺中间
     carry 时优先尝试短跨度替代路径而非单条 group 边；
  3. 为 `29→49` 这类大跨度段引入**分段/分割进位关系**（对照 `PROOF_DESIGN.md:68-75`
     的 endpoint guard 递推）作为兜底。

---

## 7. 局限与未做项

- **未重跑 17 条新增闭合 / full**：按 [M5-plan](M5-plan.md) §8 维护者决定，开发阶段
  跳过 P0 原始重跑归档与 G1 全量重测量门槛；且本轮**未改动产品代码**（无「优化后」
  版本可跑）。E-D′ 是诊断：用既有单核 roster 直接喂 `edges`+`check_terminal` 证明
  **下游可在十几秒内闭合**，但 `run_search` 的 `candidates` 阶段仍会把该 roster 拖过
  800 s。受影响分组只抽查了同族低位例（`radix4-area-low:po0`，闭合）与同 AIG 的 PO1。
- **目标单核冷跑 1 次**：`radix4-area-high:po0` 单核协议跑 1 次（1/1 在 `candidates`
  中止）。未达 3/3 闭合门槛即应维持 fail，无需为维持结论再做两次。
- **单核 vs `--jobs 4`**：本 worktree OS 固定到 1 core。早期一轮误用 `--jobs 4`
  （非协议、单核上过度订阅）作为 `edges`/`29→49` 的补充证据；已单独标注，且已用
  单核 `--jobs 1` 复测 `candidates`/区域对照。两次任务的候选 roster 不同
  （MILP `time_limit` 时序相关），佐证候选集非确定。
- **未改动产品代码**：本轮纯诊断 + 用既有 CLI（`--model`、`--exclude-cut`、
  `--extend`）做单变量实验，未引入任何行为改动，因此无「优化后」代码需要回归。

---

## 8. 产物清单（证据路径）

单核协议（primary）：

```
/tmp/ae-p3/target-j1/search/status.json            # steps={frontier}, model=radix4
/tmp/ae-p3/target-j1/search/candidates/candidate-roster.json
/tmp/ae-p3/target-j1/search/candidates/{exact-*,interval-*,adaptive-*,gap-*}.json
/tmp/ae-p3/target-j1.runlog                        # /usr/bin/time -v, traceback, exit 1
/tmp/ae-p3/low-j1/search/status.json               # screened, 5.2 s
/tmp/ae-p3/mux-j1/search/status.json               # candidates 599 s, recovery, exit 124
/tmp/ae-p3/mux-j1.runlog
/tmp/ae-p3/expD-j1/edges/index.json                # 单核，16.2 s 证到 cut 61
/tmp/ae-p3/expD-j1/edges/{cut49-12-via33-0,cut57-13-via49-0,cut61-14-via57-0}/receipt.json
/tmp/ae-p3/expD-j1/terminal/result.json            # closed_by_external_screen=true (cut 61)
```

非协议 `--jobs 4` 对照：

```
/tmp/ae-p3/target-full/search/status.json          # steps={frontier,candidates}
/tmp/ae-p3/target-full/search/edges/index.json     # verified …29, attempts 11
/tmp/ae-p3/target-full/search/edges/cut49-11-via29-0/lower/{mismatch.cnf,solver.log,cofactors/}
/tmp/ae-p3/target-full.runlog                      # /usr/bin/time -v, exit 124
/tmp/ae-p3/expA-{auto,radix4}/augmented.aig        # 逐字节相同
/tmp/ae-p3/expC-defer49-search/edges/extend-11-cut57-12-via29-0/lower/solver.log
/tmp/ae-p3/expD-longedge-search/edges/extend-11-cut49-11-via29-0/lower/solver.log
```
