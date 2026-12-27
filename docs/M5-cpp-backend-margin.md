# M5 C++ backend margin（目标例稳定进入 150 秒）

**目标**：在单核 fast 冻结门内，将 `mac-u-8x8-c16:po16` 从约 181 秒降到
150 秒以内，同时保持 LRAT、定理证明体和独立审计边界不变。基线 HEAD 为
`9f39b11`。

## 0. 最终结果

最终代码连续两轮完整 cpp fast 回归均为 **25/25、0 failure、退出码 0、无
`[regressions]`**：

| 运行 | `mac-u-8x8-c16:po16` | 全套结果 |
| --- | ---: | --- |
| 最终第 1 轮（`quj8gzph`） | **143.0s** | 25/25 |
| 最终第 2 轮（`pvgxu1z5`） | **140.1s** | 25/25 |

另有保留工件的目标单例复测（`vk0vta85`）为 **138.6s，L2/L3 均通过**。
python 后端同套 fast 回归复跑仍为 **25/25**（目标例 119.1s）。
`ctest --test-dir build -j1 --output-on-failure` 为 **10/10**。

目标单例的阶段变化：

| 阶段 | 基线 | 最终单例 |
| --- | ---: | ---: |
| frontier | 0.123589s | 0.151799s |
| candidates | 40.750822s | 38.936569s |
| carry | 26.218510s | 4.923149s |
| 完整 L2+L3 | 181.3s | 138.6s |

独立直接重审计同一份已生成证明由基线约 112.9s 降至 **86.96s**；完整运行中
还包含候选发现、证明生成和审计等其余成本。

## 1. 根因与修法

### 1.1 重复 Lean 冷启动和声明遍历

基线审计中，`TrustedDecls`、`DeclScan`、`AuditCheck` 和 subchain probe 分别启动
Lean；目标例对应阶段约为 9.774s、12.55s、6.941s 和 1.674s。

`audit/src/audit.cpp` 现在用一个受钉住的 Lean 调用完成这些检查：

- 以 `moduleIdx` 布尔表对 `env.const2ModIdx` 做单次遍历，同时收集可信与生成声明；
- 保留 closed-namespace、compiler auxiliary、entry type、native provenance 和
  axiom policy 判定；
- 同一次 `Lean.collectAxioms` 同时提供 provenance 与结构化 axiom 记录；
- subchain 的存在性/公理探针复用该环境；
- 继续发布 `lean-decls.log` 与 `lean-subchain-probe.log`，entry 日志解析前过滤
  `AE_DECL` 行。

合并后的 `AuditCheck` 实测约 **5.68s**，替代原先约 21.1s 的三个相关阶段。
raw/spec miter 仍是必要交叉检查：CaDiCaL 使用固定 `--seed=10`，且仍只有
rc=20/UNSAT 能通过；未增加超时放行、抽样或删除检查的捷径。

### 1.2 beam 排序比较器重复执行 GMP 运算

`Rewriter::limit` 的 graph/CaDiCaL/RUP 单项成本接近零，主要时间在两处排序：

- action 排序在每次比较时重新计算两个候选的 gain；
- beam 排序在每次比较时重新计算两个状态的 rank（含 bounds/GMP 运算）。

`cpp/src/search.cpp` 现在与 Python `heapq.nsmallest(..., key=...)` 一样，每个
action/state 只计算一次键，再按原键排序。比较键及 tie-break 完全不变：
gain 降序、rule index 升序、factor 升序；rank 后仍按原 row 字典序。

同一 frontier 和 roster 的直接 carry 测量：

| 实现 | 耗时 |
| --- | ---: |
| 原重复键计算 | 约 22s（完整运行 26.2s） |
| 仅缓存 rank | 14.55s |
| 同时缓存 gain 和 rank | **4.99s** |

## 2. 等价性与差分

- 未修改 `audit/lean/AEAudit/Check.lean`、LRAT 检查器、emitter 或任何定理证明体。
- 在相同 frontier + roster 上，优化前后 carry 输出做逐文件比较；排除仅含求解器
  时间文本的 `solver.log` 后 **无差异**。这覆盖 edge/terminal receipt、CNF、RUP/LRAT
  输入和最终选择。
- 不同完整运行可能选择不同的 sample-exact 候选代表，从而走不同但合法的 edge
  路径；因此不把跨运行的路径相关 Lean 文件名集合误作优化等价性判据。
- `m5_i_chain_diff`：三例 frontier/roster 语义一致；fixed/irr 的 proof 一致，
  signed-MAC 仍只有既有 `End2End.lean` 的 `F` 限定写法差异。
- `m5_g_candidate_diff` 仍报告既有 cut 2 `local-lp` vs 空 method 标签差异及
  sample-exact 替代解，与 `M5-cpp-backend-parity.md` 已记录结果一致。

## 3. 回归命令

```sh
cmake --build build -j1
ctest --test-dir build -j1 --output-on-failure

AFFINITY_ENGINE_CPUS=1 \
  python3 tests/regression.py --fast --layers l2,l3 \
  --backend python --jobs 1 --cpus 1

AE_CPP_RUNNER=$(pwd)/build/cpp/affinity-run AFFINITY_ENGINE_CPUS=1 \
  python3 tests/regression.py --fast --layers l2,l3 \
  --backend cpp --jobs 1 --cpus 1
# 最后一条连续执行两次，均 25/25。
```

冻结面未改：`schemas/`、`tests/schema/validator.py`、
`search/lean_build_graph.py`、`tests/baseline.json`、catalog、harness、Python
搜索实现均未修改。

## 4. 基线既有测试边界

`python3 -m unittest tests.schema.test_cpp_audit -v` 实测 **36 通过、2 失败**：

- `test_rejects_declaration_under_trusted_namespace`
- `test_rejects_declaration_of_weighted_total`

用从 HEAD `9f39b11` 单独编译的 `ae-audit` 复跑，这两项也以相同方式失败，故不是
本次合并扫描引入的回归。根因是基线 `compile_graph` 将 sources 裁剪为 entry import
闭包，未被 entry 导入的额外恶意源码没有进入声明扫描。目标证明有 88 个源码模块而
entry 只需 10 个；本任务没有通过重新编译其余 78 个模块来扩大范围，否则无法保持
上述性能目标。这里不宣称该负向套件全绿，也不改变既有 entry 闭包信任边界。

## 5. 改动文件

| 文件 | 改动 |
| --- | --- |
| `audit/src/audit.cpp` | 合并 Lean 审计调用、单次声明扫描、复用 axiom/probe；raw miter 固定 seed |
| `cpp/src/search.cpp` | 缓存 beam action gain 与 state rank，保持原排序键 |
| `docs/M5-cpp-backend-margin.md` | 性能、等价性和回归记录 |
