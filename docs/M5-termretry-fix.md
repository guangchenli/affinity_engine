# M5 · 终位候选保底推迟到 early-terminal 之后（保留节点与墙钟预算）

基线 `4de4381`。修复对象是 `9cc7eb9`（[M5-radix-fix2](M5-radix-fix2.md) §3.1）
引入的「终位候选保底」的副作用，见 [M5-bms32-rc](M5-bms32-rc.md)：该保底在
**候选发现（进入 carry 之前）** 无条件对 `cut == product_bit == width-1` 做一发
**无墙钟**（`cfg.seconds = 0`）、仅 8000 节点的 MILP 重试。对
`signed-bms_signed_multipliers_32bit-BP-AR-BL:po63`，cut63 的 MILP 极难，节点数
约束不住 LP 松弛的耗时，保底**无墙钟地卡 ~1331s** → 撞穿 1800s。

## 1. 修法

1. **推迟保底时机**（`cpp/src/run.cpp`）：把终位保底从候选发现
   （`run_carry_discovery`）移出，改由 **carry 搜索在 early-terminal 失败之后**
   触发。carry 首轮照常先排除 `product_bit`、尝试从已有最高状态做 early-terminal
   闭合（与 Python 参考一致）；**仅当 early-terminal 没有闭合**、且终位还没有
   已筛过的精确状态、且 roster 里也没有 *已验证* 的终位精确记录时，才做一发终位
   保底重试，随后由「去延迟终位」的第二遍 `run_edges` 把它筛成状态。
2. **保底加墙钟**（`cpp/src/candidates.cpp` / `candidates.hpp`）：新增
   `recover_terminal_candidate`，同一 `only={product_bit}`、`pool=760`、
   `omp-steps=27`、`max-l1=20`、`max-coeff=3`、`exact_nodes=8000`，但把
   `cfg.seconds` 从 **0** 改为**墙钟预算**——即**同时保留节点预算与墙钟预算**。
   超时则像 Python 一样结束、回退到已有最高状态。
3. **保留 radix 补救能力**：`radix8_mux-area-high:po1` 这类「确实需要终位候选才闭」
   的例，会在其 early-terminal 失败后触发保底、补出 `cut29` 并成功闭合。

证明/搜索语义之外逻辑未改；改动仅限 `cpp/`。

### 1.1 触发判据（"何时触发"）

`!final_verified() && !roster_has_terminal_exact()`，其中：

- `final_verified()`：carry 的状态表里是否已有 `width==0 && cut==product_bit` 的
  **已筛**状态（`cpp/src/run.cpp` 既有谓词）。为真则无需保底。
- `roster_has_terminal_exact()`：roster 的 `exact` 里是否存在 `cut==product_bit`
  且 `evidence != "alias"` 的记录。`alias`（未验证）视为缺席——与候选发现里
  `unverified` 的判定一致。

而且该分支只有在 **early-terminal 未闭合**时才会被执行到：early-terminal 一旦
闭合并 `outcome.closed=true` 即在上方 `return`，永远先于保底。

### 1.2 墙钟预算取值

`tc.seconds = min(terminal_retry_seconds, control.remaining_seconds())`，其中
`terminal_retry_seconds` 默认 **60s**（`CarrySearchInputs`）。节点预算沿用
adaptive 重试的 `retry_nodes = 8000`。

- 60s 取自 `run_carry_discovery` 的 gap 作业口径（`max(--retry-seconds, 60)`），
  且明显大于 `radix8_mux-area-high:po1` 终位 `cut29` 关 presolve 的求解耗时
  （M5-radix-fix2 §1.2 实测无墙钟 ~22.1s），给争用留余量。
- 若 `terminal_retry_seconds <= 0` 则退回「仅节点预算」（`seconds=0`）。
- 与全局 deadline 取小：保底不会越过运行总预算。

## 2. 复现（`signed-bms_signed_multipliers_32bit-BP-AR-BL:po63`）

`--full --layers l2,l3 --backend cpp --jobs 1 --cpus 1 --timeout 1800`，单核
（`AFFINITY_ENGINE_CPUS=1`、`LEAN_NUM_THREADS=1`、`OMP/OpenBLAS/MKL=1`）。
实测机器近空闲（16 核，load ≈ 0.9–1.4）。

| 阶段 | 修前（M5-bms32-rc） | 修后（本次） |
|---|---:|---:|
| frontier | 58.416 | 54.747 |
| candidates（含终位保底） | 1738.797（中断，其中保底 ≈1331.3） | **402.521**（无终位作业） |
| carry | 未进入 | **35.384** |
| harness 端到端 | **1800.1，timeout** | **492.7，l2=ok** |

- 修后 `status_by_job` **没有** `terminal` 项（保底已移出候选发现）。
- 修后 roster 的 `exact` 最高为 **cut62**（无 cut63）；`terminal/result.json`
  为 `closed_by_external_screen=true`、候选 **cut60** 闭合——即走了与 Python 相同的
  廉价路径：第二遍/终位检查从 `cut60` 提前闭合，终位保底**未触发**。
- 端到端 492.7s（≤1000s 口径内），比 1800s 截断点少约 1300s。

## 3. 保底能力保留（`radix8_mux-area-high:po1`）

### 3.1 空闲整跑

`--full --layers l2,l3`：**582.9s `l2=ok`**。空闲下 adaptive 本已解出 `cut29`
（roster `exact` 含 29），由候选发现直接给出，保底不触发（与 M5-radix-fix2 §1.4
一致）。

### 3.2 受控回放（强制保底触发）

为验证「early-terminal 失败后才保底」这条新路径，取上面成功运行的 frontier，
把 roster 的 `exact` **删掉 `cut29`**，原样跑 `ae-carry`
（`--early-terminal-seconds 20` 以缩短 early 试探）：

```
ae-carry examples/unsigned_mult_partial_out/radix8_mux-area-high.aig \
  --frontier <frontier> --roster <roster-without-cut29> --out <fresh> \
  --solver /usr/bin/cadical --checker "" --seconds 16 --conflicts 5000000 \
  --jobs 1 --refine-attempts 2 --pred-candidates 3 --probe-conflicts 50000 \
  --recovery-rounds 4 --early-terminal-seconds 20 --no-cert
```

结果：**59.2s `screened`**。carry 结束后的 roster `exact` 重新出现
`cut29`（`recover_terminal_candidate` 命中并回写），`terminal/result.json`
候选 `cut29`、`width 0`、`rup_checked`。即：early-terminal 先失败 → 保底补
`cut29` → 第二遍筛出 → 闭合。补救能力保留。

## 4. 回归

### 4.1 7 个 radix（`--full --layers l2,l3`，单核）

| 用例 | 端到端 | 结果 |
|---|---:|---|
| `radix4-area_speed-high:po0` | 832.8 | `l2=ok` |
| `radix4-speed-high:po0` | 609.0 | `l2=ok` |
| `radix4_mux-speed-high:po0` | 651.8 | `l2=ok` |
| `radix8-speed-high:po0` | 498.2 | `l2=ok` |
| `radix8_mux-area-high:po0` | 908.3 | `l2=ok` |
| `radix8_mux-area-high:po1` | 582.9 | `l2=ok` |
| `radix8_mux-area_speed-high:po0` | 631.4 | `l2=ok` |

7/7 `l2=ok`。

### 4.2 mac 代表（`--full --layers l2,l3`，单核）

| 用例 | 端到端 | 结果 |
|---|---:|---|
| `mac_unsigned_16x16_UB2_c42_HC:po31` | 219.2 | `l2=ok` |
| `mac_unsigned_16x16_UB2_c42_HC:po32` | 225.1 | `l2=ok` |
| `mac_unsigned_32x32_UB2_DT_RP:po32` | 208.6 | `l2=ok` |

3/3 `l2=ok`。

### 4.3 fast 与 ctest

- `python3 tests/regression.py --fast --layers l2,l3 --backend cpp --jobs 1 --cpus 1`：
  **25/25 `l2=ok`（`l3` 亦 ok/跳过）、0 failure、无 `[regressions]`**
  （含 `radix4-area-low:po0`、`mac_unsigned_16x16_USP_DT_BK:po31`——发现端
  presolve 仍为 off）。
- `ctest --test-dir build -j1`：**10/10**（含 `golden_search`、`candidates_golden`）。

## 5. 改动文件

```
cpp/src/candidates.cpp                          -49/+13 (§3.1 保底移出候选发现 +
                                                        新增 recover_terminal_candidate)
cpp/include/affinity_engine/detail/candidates.hpp +27   (TerminalRetryConfig /
                                                        recover_terminal_candidate)
cpp/src/run.cpp                                  +58/-1 (推迟保底 + roster 回写)
cpp/include/affinity_engine/detail/run.hpp       +9    (terminal_retry_seconds)
```

未改 `tests/baseline.json`、`schemas/`、`tests/schema/validator.py`、
`search/lean_build_graph.py`、catalog、harness 或 `search/*.py`。无临时探针。

## 6. 不算（如实记录）

- **保底的墙钟非确定性仍在**：与 M5-radix-fix2 同样的取舍——候选发现的
  exact/adaptive/gap 仍以 `time_limit` 限时；本批只保证**终位**重试同时有节点与
  墙钟预算，不再无界。若终位保底在墙钟内解不出（如 po63 的 cut63），则像 Python
  一样回退到已有最高状态（可能更慢或走 recovery 轮次），但**不再挂死**。
- **po63 走的是廉价路径**：early-terminal 从 `cut60` 提前闭合，终位保底未触发；
  本次实测端到端 492.7s。这依赖已有状态足够闭合（与 Python 一致），不是新保守
  走法。
