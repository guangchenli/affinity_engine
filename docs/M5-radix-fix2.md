# M5 cpp 后端 radix 类剩余问题（§3.1 / §3.3）修复

在 `guangchenli/m5-span-fix`（`Rewriter::span` 补全）之后，`docs/M5-radix-rc.md`
列出的另两条线与一批 radix 用例的**稳定性**仍未闭合。本提交修这两条线：

1. **§3.1 候选发现保底**：cpp 局部 MILP（HiGHS）在墙钟预算下会丢掉**终位候选**
   `cut == product_bit == width-1`，落回 ~300s 的 early/final terminal → 超时。
   修法：对终位候选加一发**节点受限、无墙钟**的保底重试，使候选表与机器无关。
2. **§3.3 endpoint refinement 去冗**：`Refiner::bridge` / `carry_refine` 在
   下/上两支与递归 correction 中重复推导同一 `Rewriter::limit` 约简。
   修法：在 `run_endpoint_refinement` 内缓存该**纯函数**约简，证书逐字节不变。

另发现并修一个**候选去冗**问题（同属「保底/稳定」）：`find_bracket` 产出的
**bracket-only 区间候选**若与已证精确候选同列，会触发一条硬 pinned 边并吃满预算
（`radix4-area_speed-high:po0` 的 `interval-mid` cut 33）。修法：精确候选已证后跳过
同列的冗余区间目标。

目标：**7 个 radix 例稳定 `l2=ok`**，不破坏 mac，fast 25/25，ctest 10/10。

## 单核与争用

全部 `--jobs 1 --cpus 1`、`AFFINITY_ENGINE_CPUS=1`、`LEAN_NUM_THREADS=1`。
本机另一条 codex（word / signed）回归在跑，且 (§3.1) 一度在 CPU0 上用忙循环制造
单核争用（`taskset -c 0`，`load≈1–3`）。判定不受影响；墙钟被拉长，结论标注。

---

## 1. §3.1 候选发现：终位候选保底

### 1.1 根因（`cpp/src/candidates.cpp`）

`run_carry_discovery` 的 exact/adaptive 拟合把 MILP 预算交给
`SolveOutcome solve_highs_direct`：它**强制 `presolve=off`**（源码注释：
presolve 会把退化等式/MIP 系统送进 HiGHS 的 HFactor 断言，如 `radix4-area-low`、
`USP_DT_BK`），并以 `req.time_limit = config.seconds`（exact 7s / adaptive 18s /
gap 60s）作**墙钟**预算。Python 参考 `search/fit_sparse_carry_ranked.py` 走 SciPy
`linprog/milp`（presolve 默认开、`time_limit`）。在 `radix8_mux-area-high:po1`
（`width=30`、`product_bit=29`）上，**终位** `cut29=width-1` 在墙钟内解不出，
于是该例没有 `cut==product_bit` 的廉价终位边，只能靠每次 ~300s 的
early/final terminal → 撞穿 1200s（`docs/M5-radix-rc.md` §2.1/§3.1）。

### 1.2 presolve 差异对拍（`radix8_mux-area-high:po1`，只跑 `cut29`）

frontier 逐字节一致；单 `cut` 拟合 `pool=760`、`omp-steps=27`、`max-l1=20`、
`max-coeff=3`、`mip_max_nodes=8000`：

| presolve | 墙钟 | 结果 | 用时 |
|---|---|---|---|
| off | 18s（=参考 `--retry-seconds`）| **无解**（status 1）| 18.3s |
| off | 7s（=参考 `--exact-seconds`）| **无解** | 7.4s |
| **on** | 18s | **offset 2、10 项、errors 0** | 16.0s |
| on | 7s | 有 incumbent（offset 2、14 项）| 7.2s |
| off | **无墙钟** | offset 2、10 项、errors 0 | 22.1s |
| on | 无墙钟 | offset 2、10 项、errors 0 | 24.5s |

即：**presolve 决定「参考墙钟内能否拿到终位候选」**（这正是 rc §3.1 的机制）。
关 presolve 是为了避开断言，因此**不**全局打开 presolve（会破坏其它用例），
改为对**终位候选**做节点受限、**无墙钟**的保底重试：无墙钟时 off/on 同解
（~22s），结果与机器负载无关。

### 1.3 修法

`run_carry_discovery`（`cpp/src/candidates.cpp`）在 exact/adaptive/gap 之后追加：
若 `width-1`（`= product_bit`）不在 `exact`（或仅以 `alias` 存在），
跑一发 `only={width-1}`、`pool=760`、`omp-steps=27`、`max-l1=20`、`max-coeff=3`、
`exact_nodes=retry_nodes(8000)`、**`seconds=0`（无墙钟）** 的拟合，命中则并入
`exact`，`status_by_job["terminal"]=0`。谓词只在缺失时触发，其余用例零开销。

### 1.4 验证

- 空闲机器：`radix8_mux-area-high:po1` 的 adaptive 本已解出 `cut29`
  （`candidates=265.8`，终位保底不触发），端到端 581.4s `l2=ok`。
- **CPU0 单核争用**下重跑 `ae-discover`（candidates=545.5s）：adaptive **丢掉**
  `cut29`，`terminal` 保底任务触发并恢复 `cut29`（offset 2、10 项）；随后
  `ae-carry`（323.5s）从 `cut29` 直接闭；`candidates+carry ≈ 869s < 1200` →
  `l2=ok`。**修前**同条件无 `cut29` → ~300s×2 terminal → >1200 超时。

---

## 2. 冗余区间候选去冗（`radix4-area_speed-high:po0` 稳定性）

### 2.1 根因

该例 `l2` 在某次运行（同 roster 内容、同 spans）会**超时 1200.1s**，卡在
`edges/cut33-10-via25-1/lower`（`solver_no_verdict`，pinned 查询 + cofactors 合计
>10 分钟）。对照同一 frontier/roster 的 `span-fix` 运行（carry=102.5s），
唯一差别是 `find_bracket`（`interval-seconds=6` 墙钟 MIP）在该次多产出一个
**bracket-only 区间候选** `cut33`（exact 也在表内）。`build_candidates` 按
`Carry.key()` 去重但 exact/interval 的 offset/terms 不同，故 cut33 有两条目标，
排序里 exact(width0) 先于 interval(width1)：exact33 先筛过，
**随后的 interval33 边**是一条硬 pinned 查询，吃满预算且无结论。

### 2.2 修法

`run_edges`（`cpp/src/run.cpp`）：当某个 `width>0` 的候选目标其同列
`cut` 已有**已证精确**（`width==0`）状态时，**跳过**该区间目标。守卫仅在精确
已进 `latest` 时触发；若精确始终筛不出，区间仍可选。精确状态在同列既是已证又
作为前驱**支配**区间，故该跳过不损失能力，却消除了这条硬边。

### 2.3 验证

用**出现 interval33 的那份 roster** 原样回放 `ae-carry`：

| | carry |
|---|---|
| 修前 | **被 1200s 截断**（stall 在 `cut33-10-via25-1/lower`）|
| 修后 | **99.9s**（只筛 `cut33-9-via25-0`（exact）与 `cut53-11-via49-0`（区间），跳过 `cut33-10-*`）|

受控回放（同 roster）：修前 >455s 未闭；修后 **96.4s** 闭
（`terminal/candidate` `closed_by_external_screen=true`）。

---

## 3. §3.3 endpoint refinement 去冗

### 3.1 根因与实测

`radix8_mux-area-high:po0`（`width=64`）的链在 `edges` 推到精确 32、
区间 `{44,50,51,52,54}`；终位 63 无法由直边接到，落到 endpoint refinement
（`Refiner::bridge` / `carry_refine`）。带 `AE_REFINE_DEBUG` 的计时拆解（本次实测）：

- `try0-44-56`/`try1-51-56`/`try2-50-56` 在 `coarse-lower` 以
  `counterexample_to_local_abstraction` 快速失败（SAT 0.03–0.1s）；
- `try3-51-63` 闭（`stop_after_success`）。其本体：
  - `coarse-lower`/`coarse-upper`（R=delta(51,63)）：1.3 / 1.2s；
  - `implies_guard`（一条）：8.4s；另有若干 ~0.4s；
  - **`lower/upper-endpoint/*/remainder/inner/coarse`**（R=delta(32,44)、
    111→94 项、15373 变量 / 24176 子句、两条守卫 UNSAT）：**108.9s + 102.4s**。

即 **carry≈354s 中 ~211s 是 correction 递归叶层对 `delta(32,44)` 的两条守卫
UNSAT**（下/上各一条）。每条都把 guard-cube 的整锥并进 miter，比该边的
**无条件**下界（边 `cut44-13-via32-0` 的 253KB CNF）更大更硬。此二查询
Python 参考同样存在（rc §3.3 记载其 `recovery-1-bridge` 亦 >14min 未闭），
属**共同难点**，不是 cpp 独有冗。

cpp 侧可去的是 endpoint 内的**重复推导**：`range` 的 coarse 界与 `equality` 的
重派生会对**同一 `(row, threshold, side, P)`** 反复调 `Rewriter::limit`
（beam 28 / depth 40 / actions 72 的 GMP 束搜），每次 1.1–2.3s。

### 3.2 修法

`run_endpoint_refinement` 建一个 `RefinerCache`，同一调用的各 `Refiner` 共享；
`Refiner::shrink` 以 `(row, threshold, lower, P)` 串为键缓存结果（`Row`+trace
纯函数，`folder` 无关）。证书（`initial/reduced/rewrite/comparison/assumption`）
逐字节不变。

### 3.3 验证（受控回放，同一 `screened`/roster，`attempts=4`）

| | shrink 调用 | shrink 总秒 |
|---|---:|---:|
| 修前 | 17（>0.5s 者）| 21.1 |
| 修后 | 11 | 14.6 |

其余（两条 ~100s 守卫叶查询）不变。全例 `radix8_mux-area-high:po0` 端到端
carry 由 `span-fix` 记录的 393.7s 降到本次 **354.0s**（争用不同，仅作量级参考）。

> 结论如实记录：§3.3 的「去冗」收益有限（~6.5s/闭桥 + ~10% carry），
> **主导的 ~211s 是守卫叶 SAT 的固有难度，与 Python 共享**；除非复用边已证的
> 无条件界（会改动 Lean 证书的假设字段，风险大），否则无法安全消除。

---

## 4. 目标例端到端（cpp，单核，含争用）

`--full --layers l2,l3`（`cert_mode=none`，`l3` 跳过）。7 个 radix 全部
`screened`/`l2=ok`：

| 用例 | frontier | candidates | carry | 端到端 | 结果 |
|---|---:|---:|---:|---:|---|
| `radix4-area_speed-high:po0` | 0.9 | 741.5 | **99.9** | 842.4 | `l2=ok` |
| `radix4-speed-high:po0` | 0.9 | 559.3 | 49.8 | 610.1 | `l2=ok` |
| `radix4_mux-speed-high:po0` | 0.8 | 614.1 | 27.2 | 642.1 | `l2=ok` |
| `radix8-speed-high:po0` | 1.6 | 468.3 | 24.4 | 494.3 | `l2=ok` |
| `radix8_mux-area-high:po0` | 2.0 | 538.8 | 354.0 | 894.8 | `l2=ok` |
| `radix8_mux-area-high:po1` | 1.0 | 265.8 | 314.6 | 581.4 | `l2=ok` |
| `radix8_mux-area_speed-high:po0` | 1.8 | 566.9 | 52.8 | 621.5 | `l2=ok` |

**争用下重跑**（CPU0 忙循环 + 单核争用）：

- `radix4-area_speed-high:po0`：全例 **842.4s `l2=ok`**；受控 roster 回放 carry
  **96.4s**（修前 >455s stall）。
- `radix8_mux-area-high:po1`：`ae-discover`（candidates=545.5s，`terminal` 保底补
  `cut29`）+ `ae-carry`（323.5s）→ **≈869s `l2=ok`**（修前 >1200s 超时）。

## 5. mac 回归

`--full --layers l2`（cpp）**3/3 `l2=ok`、无 `[regressions]`**：

| 用例 | candidates | carry | 端到端 |
|---|---:|---:|---:|
| `mac_unsigned_16x16_UB2_c42_HC:po31` | 575.9 | 12.0 | 588.4 |
| `mac_unsigned_16x16_UB2_c42_HC:po32` | 213.1 | 11.8 | 225.4 |
| `mac_unsigned_32x32_UB2_DT_RP:po32` | 189.4 | 29.9 | 220.7 |

## 6. 回归 / ctest / 判定一致

- `python3 tests/regression.py --fast --layers l2,l3 --backend cpp --jobs 1 --cpus 1`：
  **25/25 `l2=ok`（`l3` 亦 ok/跳过）、0 failure、无 `[regressions]`**（含
  `radix4-area-low:po0`、`mac_unsigned_16x16_USP_DT_BK:po31`——presolve 仍为 off）。
- `ctest --test-dir build -j1`：**10/10**（含 `golden_search`）。
- 改后与 Python 参考在受影响例上**判定一致**：`radix8_mux-area-high:po1`
  （`cut29`/screened）、`radix4-area_speed-high:po0`（screened）、
  `radix8_mux-area-high:po0`（screened）；mac 三例 screened。

## 7. 改动文件

```
cpp/src/candidates.cpp                          +40   (§3.1 终位候选保底重试)
cpp/src/run.cpp                                 +17   (冗余区间候选跳过)
cpp/src/search_refine.cpp                       +34/-5(§3.3 shrink 结果缓存)
cpp/include/affinity_engine/detail/search.hpp   +15   (RefinerCache 声明/构造参数)
```

未改 `tests/baseline.json`、`schemas/`、`tests/schema/validator.py`、
`search/lean_build_graph.py`、catalog、harness 或 `search/*.py`。临时探针
（presolve 环境开关、`AE_REFINE_DEBUG` 计时、`only29`/`ep` 探针）已撤回。

## 8. 未解决项

- §3.3 主导的 ~211s 守卫叶 SAT（`delta(32,44)` 下/上两条）与 Python 共享，
  未安全消除；去冗仅收回重复推导的 ~6.5s/闭桥。
- 候选发现的墙钟**非确定性**仍在（exact/adaptive/gap 用 `time_limit`）；
  本次只对**终位** `width-1` 做了无墙钟保底。中段 cut 的表达式/候选仍可能
  随负载漂移（rc §3.1）；但 7 例在含争用重跑下均 `l2=ok`。
- `presolve=off` 的断言成因未进一步定位；本批选择不改该设置，仅以节点受限的
  终位重试绕开其墙钟依赖。
