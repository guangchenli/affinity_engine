# M5 `Rewriter::span` 补全（radix 类 carry 超时首要机制）

根因见 `docs/M5-radix-rc.md` §3.2 与 §6.1：cpp 的 `Rewriter::span`
（`cpp/src/search.cpp`，`recovered`/carry-group 边的精确有理重写）在三角基/比例/depth-3
DFS 都失败（`expressible=false`）时，**直接回退成原样 `initial`**；python 参考在同一
输入下会走 `scipy.optimize.linprog` 的**松弛**分支（引入恒等松弛、最小化 L1 残差）找
到约简行。后果：该边从毫秒级闭合成 5M 冲突的 pinned 查询。

本修复只实现 §6.1 第 1 条：**启发式失败时不再回退 `{initial,...}`，改为一发与参考等价的
松弛 LP 精确有理重写**。§3.1（候选发现）与 §3.3（endpoint 长桥）属另两条线，未改。

## 改动（全部在 `cpp/src/search.cpp`）

1. **新增 `limit_denominator`**：CPython `Fraction(float(c)).limit_denominator(16)` 的
   精确移植（对 double 的二进制精确有理值做连分数，含最终两个收敛界的距离取舍）。参考
   在整数重放前把每个连续 LP 系数舍入到分母 ≤16 的有理数。
2. **新增 `relaxed_lp`（在 `Rewriter::span` 内）**：当三角基/比例/DFS 全部失败时，按
   参考的第二次 `linprog`（`carry_edges.py:264-275`）建 **完整规则矩阵** `A_eq`：
   变量 `[λ+ | λ- | slack+ | slack-]`，约束 `A_eq x = diff`，目标
   `1e-3·Σ|λ| + Σ(slack)`（残差主导、`λ` 作同残差最小迹的 tie-break），
   `presolve=on`（对齐 SciPy 默认）、`time_limit=15`，经 vendored HiGHS 的 C 接口求解；
   取 `λ = x+ - x-`，逐系数 `limit_denominator(16)`，再交给既有
   `finalize`（整数重放 + 局部恒等式 `recheck` + `scale ≤ 16` + 可整除校验）。
   结果仍必须通过 `finalize`，因此**重写行与原行等价、证明语义不变**。
3. **回退点替换**：`if (!expressible)` 分支先试 `relaxed_lp()`，仅当 LP 也失败
   （不可行/`scale>16`/重放失败）才保留旧的 `SpanResult{initial, 1, {}}`。启发式成功
   的快速路径与原 `nullopt`（`expressible` 但 `finalize` 失败）语义完全不变。

`scale`/`λ` 的 tie-break 从 python 的 `1e-9` 提到 `1e-3`：需要它才能让"残差相同、
`λ=0` 更优"的退化情形（如 golden `R2 v8-v18`）稳定地选 `λ=0`，与 python 的
`linprog` 结果一致（`1e-9` 低于求解器可行域容差，vendored HiGHS 会选 `λ≠0`）。

改动文件：

```
cpp/src/search.cpp   +148/-1
```

## `span` 输出对拍（同一 frontier / gates / banks / `initial` / `reduced`）

受控探针（`radix8_mux-area-high:po1` 的 `cut24→cut29` group，`initial`=66 项、
`reduced`=19 项；python 参考用同一文件）：

| 求解器 | rewritten 项数 | scale | steps | 备注 |
|---|---:|---:|---:|---|
| cpp 修前 | **66** | 1 | **0** | `!expressible` → 回退原样 `initial` |
| cpp 修后 | **27** | 1 | **45** | 松弛 LP 命中参考解 |
| python 参考 | **27** | 1 | **45** | `linprog` 松弛分支 |

修后 cpp 与 python **逐值一致**（同一 `reduced`、同一 `rewrites`）。

运行时（真实边，取自回归工件 receipts，`initial`→`reduced`/`steps` 的若干最大缩减）：

| 用例 | 最大缩减（initial→reduced, steps） |
|---|---|
| `radix4-speed-high:po0` | 223→53(197), 149→39(120), 61→19(39) |
| `radix4-area_speed-high:po0` | 176→37(161), 93→19(75), 77→19(54) |
| `radix4_mux-speed-high:po0` | 178→57(151), 69→32(35) |
| `radix8-speed-high:po0` | 195→68(175), 51→19(37), 33→11(19) |
| `radix8_mux-area-high:po0` | 88→23(74), 63→27(42), 59→29(30) |
| `radix8_mux-area-high:po1` | 63→27(43), 32→17(15), 19→4(12) |
| `radix8_mux-area_speed-high:po0` | 146→77(131), 83→28(61), 44→13(26) |

长链上的 `recovered` 边不再落到 5M 冲突的 pinned 查询。

## 目标例 carry / 端到端对照（秒，单核 `--jobs 1 --cpus 1`）

cpp `status.json` 的 `steps`；修前取自 `docs/M5-radix-rc.md` §2/§5 的保留工件（
`radix8-speed-high:po0` 修前 `carry=987.6` 且被 1200s 截断、`radix8_mux-area-high:po1`
修前 `carry≥773` 且被截断）。

| 用例 | 修前 carry | 修后 frontier | 修后 candidates | 修后 carry | 修后端到端 | 结果 |
|---|---:|---:|---:|---:|---:|---|
| `radix4-speed-high:po0` | >19min | 0.97 | 564.3 | **58.9** | 624.2 | `l2=ok` |
| `radix4_mux-speed-high:po0` | — | 0.86 | 622.3 | **31.7** | 654.9 | `l2=ok` |
| `radix4-area_speed-high:po0` | — | 0.98 | 742.0 | **102.5** | 845.5 | `l2=ok` |
| `radix8-speed-high:po0` | 987.6（截断） | 1.74 | 471.6 | **30.2** | 503.5 | `l2=ok` |
| `radix8_mux-area-high:po0` | — | 2.14 | 541.5 | **393.7**¹ | 937.4 | `l2=ok` |
| `radix8_mux-area_speed-high:po0` | — | 2.15 | 588.7 | **71.4** | 662.3 | `l2=ok` |
| `radix8_mux-area-high:po1` | ≥773（截断） | 1.07 | 266.9 | **316.8** | 584.7 | `l2=ok`² |

¹ `radix8_mux-area-high:po0` 的 `carry=393.7s` 中约 **265s** 是 **endpoint refinement**
（`try0-44-56`/`try1-51-56`/`try2-50-56` `unclosed`、`try3-51-63` `screened`），
即 §3.3 的长桥；span 修复后该桥仍存在但能闭合。其余份额为 edges 收紧 + 终端。

² `radix8_mux-area-high:po1` 的判定依赖 §3.1 候选表：机器较闲时 cpp 候选表含终位
`cut29`（与 python 一致），`candidates≈267 + carry≈317` 端到端 **584.7s `l2=ok`**；
机器有争用时 cpp 的候选 LP（`--solver-seconds` 墙钟预算）会丢掉 `cut29`
（`candidates≈406`），只能靠每次 ~300s 的 early/final terminal → **>1200s `!!timeout`**。
这是 §3.1 的墙钟非确定性，不在本次范围（见"未解决项"）。

**修后 pass1（`edges`）从 165s 量级降到 ~16s**（`radix8_mux-area-high:po1` 修后 edges 目录
17:17:51→17:18:07）；carry 的大头不再是被放大到 5M 冲突的 pinned 重写边。

## 回归 / ctest

- `ctest --test-dir build -j1`：**10/10 通过**（含 `golden_search`：`R2 v8-v18`
  仍返回原样 `initial`，与 python 参考一致——`λ=0`）。
- `python3 tests/regression.py --fast --layers l2,l3 --backend cpp --jobs 1 --cpus 1`：
  **25/25 `l2=ok`（`l3` 亦全 ok/跳过），0 failure，无 `[regressions]`**。
- mac 代表子集（`--full --layers l2`）**5/5 `l2=ok`、无 `[regressions]`**：
  `mac_unsigned_16x16_UB2_c42_HC:po31/po32`、`mac_unsigned_16x16_UB2_DT_RP:po31/po32`、
  `mac_unsigned_32x32_UB2_DT_RP:po32`（122.1 / 228.2 / 217.0 / 226.9 / 121.8 s）。
- 目标例 `--full --layers l2,l3`：低争用时 **7/7 `l2=ok`**（含 `radix8-speed-high:po0` 的
  §3.3 endpoint 桥已闭合）。
- 未改 `tests/baseline.json`、`schemas/`、`tests/schema/validator.py`、
  `search/lean_build_graph.py`、catalog、harness 或 `search/*.py`；只改 `cpp/src/search.cpp`。

## 并发争用

本机同时有另一条同任务 codex 在跑 radix/word/signed 批（`taskset -c 0`，`load ≈ 2–4`）。
判定不受影响，但墙钟被拉长：同一 `radix8_mux-area-high:po1` 在 `load≈1.5` 时
`candidates=266.9`（含 `cut29`，584.7s 通过），在 `load≈3–4` 时 `candidates=406`
（缺 `cut29`，>1200s 超时）。无争用时其余 6 例余量充足（最短 503s）。

## 未解决项

1. **§3.1 候选发现墙钟非确定性**：cpp 的 HiGHS 候选 LP 带墙钟预算
   （`--solver-seconds`），争用下会漏掉终位候选 `cut29`，使 `radix8_mux-area-high:po1`
   落到 ~300s 的 early/final terminal。这**不是** span 问题：本例修后 edges 已是 ~16s，
   剩余 ~253s 的 early-terminal 查询用的是 `cut24` **候选状态**（其 9 项 cpp 表达与
   python 的 12 项不同，§3.1），与重写无关。修该线（让 `presolve`/预算与 SciPy 等价、
   或对终位候选给足预算）不在本次范围。
2. **§3.3 endpoint 长桥**：`radix8_mux-area-high:po0` 的 `carry` 仍有约 265s 在
   `Refiner::bridge`（`try3-51-63` 闭合）；`radix8-speed-high:po0` 本轮**未触发**该桥
   （carry 仅 30.2s，无 `endpoint/`）。按任务说明如实记录，属另一条线。
3. `relaxed_lp` 的 `time_limit=15`（对齐参考）在极端大规则库上仍可能引入墙钟非确定性；
   本批所有 span 均 <1s 求解，未触及该限。回退路径保证任何失败都等价于旧行为。
