# M5 signed-bms 两例的 Booth 零填充值桥修复

根因见 `docs/M5-rootcause.md` §3（`git show guangchenli/m5-rootcause:docs/M5-rootcause.md`）：
`signed-bms_signed_multipliers_16bit-BP-AR-BL:po16` 与 `:po31` 的 L3 失败都落在
`proof-source/End2End.lean:46:94`，即 signed 操作数无符号值桥
[`audit_signed_operand_bridge`](../cpp/src/emit_math.cpp#L2339) 生成的 **`uData_eq`**。
两份 `search/frontier/summary.json` 都是 `radix4, swap_operands=true`，故 `uData_eq`
处理数据操作数 `R.a`。

## 根因

数据桥右端是 `wordOf i AffinityEngine.FreshWord.w1`。`w1` 按
[`model_row_width`](../cpp/src/emit_math.cpp#L98)（`radix4`：`width + 2`）构造为
`[2,4,…,32,0,0]`，共 **18** 项；而左端 `AEAudit.u i R.a` 只展开 **16** 位。两个补位
是 Booth 行宽的常量 `0`（AIG 字面量 0）：

- `simp only [… Aig.denote_zero …]` 把补位 `F.denote i 0` 化成 `false`，`FreeCutTruth.bitN`
  再展开成 `if false = true then 1 else 0`；
- 但该 `simp only` 没有能消去常值 `if` 的引理，条件表达式原样留存；
- 随后的 `ring_nf` 把这个布尔条件当作代数原子，得到
  `(if false = true then 1 else 0) * (2^16 + 2^17) = (if false = true then 1 else 0) * 196608`，
  等式两侧仅差这一项，`unsolved goals`。

`196608 = 2^16 + 2^17` 恰为两个补零位的权重和，与所选 PO 无关，故两例同因。

## 修法

在 signed 操作数无符号值桥的归一化步骤（同一个 `simp only`）中补入
`Bool.false_eq_true` 与 `if_false`，把常值 `if false = true then 1 else 0` 直接化为
`0`，从而**保留补位、消去常值条件表达式**。改动仅一行：

```diff
--- a/cpp/src/emit_math.cpp
+++ b/cpp/src/emit_math.cpp
@@ -2353,7 +2353,7 @@ namespace {
          "  simp only [List.foldl, List.foldl_append, List.foldl_cons, List.foldl_nil,\n"
          "    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.map_some, Option.getD_some,\n"
          "    AEAudit.bitValue, AffinityEngine.FreeCutTruth.bitN, " + fw + ".wordOf,\n"
-         "    " + wordlist + ", Aig.denote_zero, Aig.denote_one]\n";
+         "    " + wordlist + ", Aig.denote_zero, Aig.denote_one, Bool.false_eq_true, if_false]\n";
```

`wordlist` 分别取 `wRec`（长度 = recoder 宽度，无补位）与 `w1`（长度 = `W`，含补位）。
对 `uRec_eq`（无补位）两引理无副作用，目标是逐位相等的既有 `ring_nf` 仍闭合；对
`uData_eq` 则先消去补位的常值 `if`。`rw [pi …]` 与 `ring_nf` 保持不变。

## 两例修前/修后对照

修前 po16 为本次实跑（`/tmp/po16.log`）；po31 修前先以
`git stash` 还原生成器、重建 `affinity-run`，再实跑（`/tmp/po31pre.log`，同因），
故下表两例修前均为真实产物。修后为本次实跑。

| 用例 | 修前 `l2`/`l3` | 修前 L3 首错 | 修前外层秒 | 修后 `l2`/`l3` | 修后端到端秒 | `independently_audited` |
|---|---|---|---|---|---|---|
| `…-BP-AR-BL:po16` | `ok` / `!!fail` | `End2End.lean:46:94`，多 `(if false = true then 1 else 0) * 196608` | 45.0 | `ok` / `ok` | 45.7 | **true** |
| `…-BP-AR-BL:po31` | `ok` / `!!fail` | 同上（`46:94`，同一 `* 196608`） | 280.3 | `ok` / `ok` | 367.3 | **true** |

两例修后 `lean-audit/index.json` 的 `blocked` 为空、`independently_audited=true`
（`proof_artifact End2End` 由 `failed` 转为 `pass`）。

对 po31 另作了生成器级对照（从修后产物删除新增两引理，等价还原修前生成器输出并
单独跑 Lean）：还原版在 `46:94` 报同一 `* 196608` 的 `unsolved goals`（rc=1），
补回两引理后 rc=0。

## 回归 / ctest（单核 `--jobs 1 --cpus 1`、`LEAN_NUM_THREADS=1`、`-j1`）

- `ctest -j1`：**10/10 通过**（含 `golden_search`）。
- `python3 tests/regression.py --fast --layers l2,l3 --backend cpp --jobs 1 --cpus 1`：
  **25/25 `l2=ok`**（`l3` 全 `ok`/跳过），**0 failure，无 `[regressions]`、无
  `[unexpected-closure]`、无 `[missing-evidence]`**。其中受本改动影响的 signed 代表
  （`m4-signed-mac-2x2-c2:po4`、`signed-genmul_4x4_signed:po4`）均 `l3=ok`。
- 目标例 `--full --layers l2,l3`：两例均 `l2=ok l3=ok`。

## 约束遵守

- 未改 `tests/baseline.json`、`schemas/`、`tests/schema/validator.py`、
  `search/lean_build_graph.py`、catalog、harness 或 `search/*.py`；只改
  `cpp/src/emit_math.cpp`（+1/-1）。
- 临时探针（`/tmp/probe*`）与还原构建均在工作树外/已还原，最终 `build/cpp/affinity-run`
  与验证所用二进制逐字节一致。

## 并发争用

本机同时段有其它 worker 争用 CPU，墙钟可能被拉长；两例修后总秒数（45.7 / 367.3）仍
小于冻结基线的记录（`tests/baseline.json` po16 242.8s、po31 376.1s），结论不受影响。
