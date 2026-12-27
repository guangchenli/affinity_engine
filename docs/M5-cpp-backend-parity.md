# M5 C++ backend parity（fast 回归 25/25）

**目标**：让 cpp 后端的 fast 回归全过。基线 HEAD `7b4b79c` 上 cpp 后端
fast l2,l3 = 23/25；两例在冻结 180 秒/例门内超时：
`mac-u-8x8-c16:po16`、`simple-area-p8:po0`，均为 `l2=!!timeout`
（certified 单进程被外层 harness 杀掉，非 no-cert 搜索真超时）。
python 后端（W2）已 25/25。

## 0. 结果

```
AE_CPP_RUNNER=$(pwd)/build/cpp/affinity-run \
  python3 tests/regression.py --fast --layers l2,l3 --backend cpp --jobs 1 --cpus 1
[summary] 25 passing-expected case(s) ok, 0 failure(s)   # 退出码 0，无 [regressions]
```

两例原超时项的实测（冻结 180 秒门，单核）：

| 用例 | l2 | l3 | 秒 | 修前 |
| --- | --- | --- | ---: | --- |
| `mac-u-8x8-c16:po16` | ok | ok | 177.6 | 180.1 timeout |
| `simple-area-p8:po0` | ok | ok | 102.3 | 180.1 timeout |

同命令 python 后端复跑仍 **25/25、0 failure**（`mac-u-8x8-c16:po16` 110.3s、
`simple-area-p8:po0` 80.3s，未退化）。`ctest --test-dir build -j1` 10/10。
schema 差分套件（test_cpp_engine_p5 / golden / candidates / emit /
python_cpp_diff）41 tests OK（3 个既存 skip）。

## 1. 根因：Lean 模块冷启动，不是搜索

放宽墙钟（`--timeout 500`）后两例都正常闭合且独立审计通过；分阶段计时：

| 阶段 | mac-u-8x8-c16:po16 | simple-area-p8:po0 |
| --- | ---: | ---: |
| frontier / candidates / carry（搜索） | 0.32 / 39.5 / 22.6s | 0.10 / 2.9 / 8.1s |
| proof 生成（86/100 个 .lean） | ~2.7s | ~0.35s |
| ae-audit 逐模块编译（每模块一次 lean 进程） | 86 模块 / 126.8s | 100 模块 / 149.9s |
| `DeclScan.olean` 全声明扫描 | ~72.8s | ~89.8s |
| 审计收尾 | ~5.3s | ~4.7s |

搜索合计 62.5s / 11.1s，均远低于预算；瓶颈是 `ae-audit` 对 80+ 个叶子模块
逐一冷启动 Lean、重复加载同一依赖，加上 `DeclScan` 全声明编译。与 W2 在
python 端的诊断一致，修法是把同批命名空间聚合为审计导入图的共享模块。

## 2. 修法：共享聚合模块（证明体逐字不变）

`cpp/src/emit_math.cpp` 新增（`detail/emit.hpp` 导出）：

- `combine_row_modules(rowdir, input_spec, count, prefix)`：按序把
  `FreshAlias0..n`/`FreshRow0..n` 的命名空间体拼成单一
  `rows/…/FreshRows.lean`（imports 去重），`InputSpec` 改为只
  `import FreshRows`。
- `combine_edge_modules(out, datadir, prefix)`：把 `Run_*_search_edges_*`、
  `CheckedBound_*`、`CheckedEdge_*` 边证书拼成单一 `CheckedEdges.lean`，
  下游（`WeightedChain` 等）的对应 import 改写为该聚合。

设计要点（对齐 W2）：

- **原始逐模块 `.lean` 文件全部保留**（命名隔离 / emitter-replay 测试仍可见），
  聚合只改被审计导入图；定理声明、证明体与公理集逐字不变。
- `prepare_lean` 在 `emit_math_join` 后调用两类聚合；`ae-audit` 无需感知聚合
  （它按 manifest roots 收集全部 .lean 编译，聚合模块自然进图）。
- `emit_word.cpp` 的 `bind_imported_sources` 同样走 `combine_row_modules`，
  整字聚合按 `FreshRows`/`InputSpec` 绑定审计产物。
- `ae-audit`（`audit/src/audit.cpp`）补一条：只重建 **entry 的 import 闭包**。
  聚合后未被子树 import 的旧叶子源仍在 roots 下，但不该再为它们付一次 Lean
  启动；闭包裁剪不改变审计判定（entry 及其全部依赖仍逐模块编译并绑定哈希）。

另对齐 W2 §4a：`audit_end2end_unsigned` 的 `v` 桥不再 `simp only [R, req]`
展开巨型 foldl（32 宽请求会 whnf 爆炸），改为先 `native_decide` 钉住
`signed = false` 再定点化简，与 python 参考逐字一致（`test_tree_matches_reference`
现逐字节通过）。

## 3. 验证

- 目标门：`--fast --layers l2,l3 --backend cpp --jobs 1 --cpus 1` → 25/25、
  退出码 0、无 `[regressions]`。
- 两例放宽复核（`--timeout 500`）：311.2s / 276.0s（修前），现
  177.6s / 102.3s（修后，180s 门内）。
- python 后端 fast 25/25 复跑通过（未退化）。
- `ctest --test-dir build -j1`：10/10。
- schema 差分：41 tests OK（3 skip）；`m5_i_chain_diff` frontier/roster 全部
  一致，proof 文件集与 python 相同（`FreshRows.lean`/`CheckedEdges.lean` 对齐，
  `End2End.lean` 因 §4a v 桥改动与旧 C++ 逐字不同，属 python 已合并的同款修法）。
- 冻结面未动：`schemas/`、`tests/schema/validator.py`、
  `search/lean_build_graph.py`、`tests/baseline.json`、catalog、harness 均无
  改动；`search/*.py` 未改（C++ 侧为主）。

## 4. 已知边界

- `m5_g_candidate_diff` 当前在一例（cut 2）报告 C++ 与 python 选了不同的
  sample-exact 候选（`method` 标签 `local-lp` vs 空）。这是既有 W1 结论中
  记录过的并行次序差异，非本次聚合改动引入（本次改动不触碰搜索），
  且 fast 回归门内两例均已闭合。
- `DeclScan.olean` 全声明扫描仍是审计的固定大头（~73–90s）；跨运行可信
  olean 缓存属 M5 O1，明确不在本线。

## 5. 改动清单

| 文件 | 改动 |
|---|---|
| `cpp/include/affinity_engine/detail/emit.hpp` | 导出 `combine_row_modules`/`combine_edge_modules` |
| `cpp/src/emit_math.cpp` | 聚合实现；`prepare_lean` 接入；`v` 桥改 `native_decide` 定点化简（W2 §4a 对齐） |
| `cpp/src/emit_word.cpp` | 整字绑定走 `combine_row_modules`，按 `FreshRows`/`InputSpec` 绑定审计产物 |
| `audit/src/audit.cpp` | `compile_graph` 只重建 entry import 闭包 |
| `tests/schema/test_cpp_emit.py` | 差分/编译顺序对齐聚合导入图（保留逐叶子文件核对） |