# M5 word-fix：cpp `run_word` 路径 24 例 l2/l3 失败修复

**结论**　本树 Release、单核、默认预算下，word 簇 24 例（12 `word-u-*` + 12 `word-s-*`）
在 cpp 后端全部 `l2=ok l3=ok`。修复分两类，均只动 `cpp/`（`emit_math.cpp`、`emit_word.cpp`、
`emit.hpp`）：

1. **逐位入口 proof emit 缺口**（6 例，两类触发条件）：`emit_math.cpp` 生成的
   `Bit0/End2End.lean` 有两处无条件战术，对固定符号位 / 无符号加数生成非法证明。
2. **聚合重绑失败**（18 例）：`emit_word.cpp` 的 `bind_imported_sources` 在临时目录只重生成
   `FreshWord`/`FreshRow*`/`InputSpec`，未重生成 `FreshAlias*` 就调用 `combine_row_modules`；
   补上 alias 生成后，还要让重生成的 `FreshRows` 引用**受审模块目录**的 `include_str` 证据，
   并核对证据内容；另外 `generate_request_spec` 生成的 `ReqInputSpec` 必须 import 合并后的
   `FreshRows`（重组图里不存在单独的 `FreshRow{j}` olean）。

修复前 24/24 `l2=!!fail l3=!!fail`；修复后 24/24 `l2=ok l3=ok`；`--fast --layers l2,l3`
cpp 25/25 无 `[regressions]`；`ctest -j1` 10/10。改动仅限 word/emit 证明生成路径，未改搜索
语义、冻结基线、schemas、catalog 或 harness。

## 1. 环境与复现

```bash
export AFFINITY_ENGINE_CPUS=1 LEAN_NUM_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain
export LEAN=$(command -v lean) CADICAL=/usr/bin/cadical AE_CPP_RUNNER=$PWD/build/cpp/affinity-run
cp -n /home/phil/development/affinity_engine/lean-foundation/*.olean lean-foundation/
export LEAN_PATH=$PWD/lean-foundation:$PAC_SAT_LEAN_DIR/.lake/build/lib/lean
for pkg in "$PAC_SAT_LEAN_DIR"/.lake/packages/*/.lake/build/lib/lean; do export LEAN_PATH=$LEAN_PATH:$pkg; done
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j1
python3 tests/regression.py --full --layers l2,l3 --backend cpp --jobs 1 --cpus 1 --case <id> --keep \
  --work-root /tmp/ae-word-fix
```

基线 `31e18ca`（`m5-span-fix` merge）。Lean 4.31.0，CaDiCaL 2.1.3，单核（`--jobs 1 --cpus 1`）。
24 例全部在 CPU 0 串行运行；本机未见其它回归争用本次结论（fast 25/25 干净通过）。

复现命令与工件在 `/tmp/ae-word24/ae-regression-cpp-full-ookg3nct`、`/tmp/ae-fast/`、
`/tmp/ae-t*`（探针目录，未入 Git）。

## 2. 根因与修法

### 2.1 逐位入口：固定符号位误用 PI 引理（2 例）

**触发** `word-s-fixed-2x3-{full,partial}`。`base.a` 为 `signed true`，但最高位是
`const 0`（`word-s-fixed-2x3`）。`audit_signed_operand_bridge` 的 `vRec_eq` 只看
`op.signed_`，就把 `pu_literal(width-1)`（此处为常量 `0`）代入 `FreshWord.pi`：

```
End2End.lean:43:59: error: Tactic `decide` proved that the proposition  0 ≠ 0  is false
End2End.lean:45:16: error: Tactic `rfl` failed ...
```

`FreshWord.pi` 要求偶数、非零且在输入范围内；常量符号位不满足，随后 `cases i 0` 又分解一个
不存在的 PI。

**修法**（`emit_math.cpp` `audit_signed_operand_bridge`，同模板一并修 `audit_signed_c_bridge`
的 `cOp_c`）按最高位 `BitSource::Kind` 分支：PI 走原 `pi`+`cases`；常量改用
`Aig.denote_zero`/`denote_one` 化简：

```lean
simp [Aig.denote_zero, Aig.denote_one, AffinityEngine.FreshBoothBase.bi,
  AffinityEngine.FreeCutTruth.bitN]
```

连续（全 PI）操作数的输出与旧代码逐字节相同，故 common signed 路径（含 signed-bms）不受影响。

### 2.2 逐位入口：无符号加数多写有符号校正战术（4 例）

**触发** `word-s-{2x3-c2,fixed-c5}-{full,partial}`。C 为无符号（`word-s-2x3-c2` 的 C 宽 2，
`word-s-fixed-c5` 的 C 宽 5）。`audit_signed_c_bridge` 生成 `addendS_eq` 时，无论 C 是否有符号
都追加处理有符号校正项 `-2^n·bi` 的尾部：

```
End2End.lean:87:2: error: No goals to be solved
```

无符号 C 的 `addendS` 在 `unfold addendS cLinear` + `rw [wpSound]` + 由 `valTotal` 的
`show … = wh` 重写后，目标 `addendS i = wh` 已由自反性关闭，尾部 `simp only …; norm_num; ring`
再无目标。

**修法**（`emit_math.cpp` `audit_signed_c_bridge`）仅在 `op.signed_` 时生成该尾部；
无符号 C 到 `show` 重写为止。

### 2.3 聚合重绑：缺 `FreshAlias*`、`include_str` 证据根、`ReqInputSpec` import（18 例）

**触发** 12 `word-u-*` + 6 `word-s-{2x2,2x2-c2,2x3}-{full,partial}`。逐位全部 `audited` 后，
聚合异常：

```
ae-run: cannot combine incomplete FreshAlias/FreshRow modules
```

`emit_word.cpp` 的 `bind_imported_sources` 用保存的 `search/frontier/augmented.aig` 和
`proof-source/BitN/arithmetic-rows.json` 在临时目录重生成 spec 相关模块，但只调
`emit_booth_math` + `emit_math_join`，**漏调 `emit_row_aliases`**，随后 `combine_row_modules`
要求 `FreshAlias{j}`/`FreshRow{j}` 同时存在，第一项即 `ENOENT`。

仅补生成还有第二道阻塞：`emit_row_aliases` 会把**证据目录绝对路径**写进
`FreshAlias`/`FreshRows` 的 `include_str`（`graph.hex`/`mismatch.cnf`/`proof.lrat`/`nodes`）。
临时目录与原审计目录不同，`FreshRows` 文本摘要对不上（13 位 signed result_bit≥2 位受影响）。

**修法**

- `emit_row_aliases` 新增可选参数 `reference_base`（`emit.hpp`）：证据文件仍写到 `out`，
  但生成 Lean 中的 `include_str` 引用 `reference_base`；当 `reference_base` 非空时，逐文件
  核对刚生成的证据与所引用的受审证据逐字节相同（这四类文件不在审计索引的 source hash 覆盖内）。
- `bind_imported_sources`：用 `find_source(prefix+".FreshRows", roots)` 解析**受审模块根**
  （经 manifest roots，不用固定 `proof-source/rows` 路径），取其父目录为 `reference_base`；
  先调 `emit_row_aliases(ir, ar, tmp, …, reference_base)` 再 `combine_row_modules`。这样
  `FreshWord`、`FreshRows`、`InputSpec` 三模块摘要均与受审源逐字节一致，重编译检查保留。
- `generate_request_spec`：`emit_math_join` 生成的 `ReqInputSpec` 原本 import 单个
  `FreshRow{j}`，但重组图只含合并后的 `FreshRows`（`Bit0.FreshRow0.olean` 不存在 →
  `object file … does not exist`）。将 `import <ref>.FreshRow*` 归并为
  `import <ref>.FreshRows`，与逐位 `InputSpec` 的合并 import 一致。

`emit_row_aliases` 在 `prepare_lean`/`ae_emit` 的调用保持 7 参默认（`reference_base` 为空，
行为不变），故非 word 路径不受影响。

## 3. 24 例修前/修后对照

修前（本树复现，`--full --layers l2,l3 --backend cpp --jobs 1 --cpus 1`）全部
`l2=!!fail l3=!!fail`，首个阻塞点：

| 家族 | 例数 | 首错 |
|---|---:|---|
| `word-u-{2x3,2x2-c3,2x2-c4,2x2-c5}-{full,order,partial}` | 12 | 聚合 `cannot combine incomplete FreshAlias/FreshRow modules` |
| `word-s-{2x2,2x2-c2,2x3}-{full,partial}` | 6 | 同上 |
| `word-s-{2x3-c2,fixed-c5}-{full,partial}` | 4 | `Bit0/End2End.lean:87:2: No goals to be solved` |
| `word-s-fixed-2x3-{full,partial}` | 2 | `Bit0/End2End.lean:43 Tactic decide … 0 ≠ 0`，`:45 rfl failed` |

代表复现墙钟：`word-u-2x3-order` 98.2s（pre-deps 91.5s）、`word-s-fixed-2x3-partial` 15.5s、
`word-s-2x3-c2-partial` 15.6s、`word-s-fixed-c5-full` 16.3s。

修后（同参数，一次 24 例批量，`/tmp/ae-word24/…`）：

| 用例 | l2 | l3 | 秒 |
|---|---|---|---|
| word-s-2x2-c2-full | ok | ok | 158.3 |
| word-s-2x2-c2-partial | ok | ok | 126.1 |
| word-s-2x2-full | ok | ok | 123.3 |
| word-s-2x2-partial | ok | ok | 91.3 |
| word-s-2x3-c2-full | ok | ok | 201.1 |
| word-s-2x3-c2-partial | ok | ok | 160.1 |
| word-s-2x3-full | ok | ok | 156.0 |
| word-s-2x3-partial | ok | ok | 123.7 |
| word-s-fixed-2x3-full | ok | ok | 152.8 |
| word-s-fixed-2x3-partial | ok | ok | 121.2 |
| word-s-fixed-c5-full | ok | ok | 244.0 |
| word-s-fixed-c5-partial | ok | ok | 201.3 |
| word-u-2x2-c3-full | ok | ok | 152.4 |
| word-u-2x2-c3-order | ok | ok | 151.6 |
| word-u-2x2-c3-partial | ok | ok | 118.3 |
| word-u-2x2-c4-full | ok | ok | 153.0 |
| word-u-2x2-c4-order | ok | ok | 151.1 |
| word-u-2x2-c4-partial | ok | ok | 119.1 |
| word-u-2x2-c5-full | ok | ok | 185.4 |
| word-u-2x2-c5-order | ok | ok | 185.0 |
| word-u-2x2-c5-partial | ok | ok | 151.6 |
| word-u-2x3-full | ok | ok | 145.6 |
| word-u-2x3-order | ok | ok | 146.4 |
| word-u-2x3-partial | ok | ok | 115.8 |

`[summary] 24 passing-expected case(s) ok, 0 failure(s)`，与 catalog `expected=pass` 一致
（12 `word-u-*` 亦在 `tests/baseline.json` 记为 `l2=pass l3=pass`；12 `word-s-*` 不在冻结基线）。

## 4. 回归与 ctest

### 4.1 `--fast --layers l2,l3` cpp

```
[suite] fast  [expected] pass  [layers] l2,l3  [backend] cpp  [jobs] 1  [cpus] 1  [cases] 25
... 25 行全部 pass（l2=ok；opt-in l3 例 l3=ok）
[summary] 25 passing-expected case(s) ok, 0 failure(s)
```

无 `[regressions]`。代表性子集覆盖 mac/radix 已修例：`mac-u-2x3-c4:po0`、`mac-u-4x4-c8:po8`、
`mac-u-8x8-c16:po16`、`radix4-area-low:po0`、`m4-signed-mac-2x2-c2:po4`、
`signed-genmul_4x4_signed:po4`、`acc-next-u-4x4-a8:po0`、`fixed-*`、`assumed-*`、`irr-*` 均
`l2=ok`（opt-in 者 `l3=ok`）。工件 `/tmp/ae-fast/ae-regression-cpp-fast-6773a7f2`。

### 4.2 `ctest -j1`

```
100% tests passed, 0 tests failed out of 10
```

### 4.3 l1 python 单元测试（非本任务验收项）

`python3 -m unittest discover -s tests -p 'test_*.py'`：本树 637 例中 5 例失败
（`test_conditional_end_to_end`×2、`test_differential_faults`×2、`test_word_naming`×1）。
将改动 `git stash` 后在同一树重跑，**同一 5 例、同一错误**亦失败，故为 HEAD 既有失败，
非本次引入；这三个测试文件仅走 Python `search/prepare_lean*.py` / `run_with_lean.py`，与本次
只改的 `cpp/` 无关。`tests/` 中仅 `regression.py` 使用 C++ runner。

## 5. 未解决项（超出本任务 24 例范围）

- **signed-bms / m4-signed-mac radix4 的 l3 入口缺口**：根因第 3 节所述
  `audit_signed_operand_bridge` 的 `uData_eq` 在 `ring_nf` 后残留
  `(if false = true then 1 else 0) * 196608`（Booth 补零位的常值 if）。本任务 24 例不含
  `signed-bms_signed_multipliers_16bit-*`、`m4-signed-mac-2x2-c2-radix4:po4`；本次未改该
  定理的归一化步骤，二者 l2=ok/l3=fail 的既有状态不变。修法方向（在无符号值桥归一化中消去
  常值 if、保留补位）已在根因文档记录，留作后续。
- 本次改动不涉及 `search/`、冻结基线、schemas、validator、catalog、harness 或回归驱动；
  临时探针目录（`/tmp/ae-t*`、`/tmp/ae-repro`、`/tmp/ae-s`）未入 Git。

## 6. 改动清单

| 文件 | 改动 |
|---|---|
| `cpp/include/affinity_engine/detail/emit.hpp` | `emit_row_aliases` 增可选 `reference_base` 参数与说明 |
| `cpp/src/emit_math.cpp` | `emit_row_aliases` 证据引用根 + 证据内容核对；`audit_signed_operand_bridge`/`audit_signed_c_bridge` 固定符号位分支；`addendS_eq` 尾部按 signed C 门控 |
| `cpp/src/emit_word.cpp` | `bind_imported_sources` 补 alias 生成与受审根引用；`generate_request_spec` 归并 `FreshRows` import |
