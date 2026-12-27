# M5 P1 C++ 驱动 `affinity-run` 报告

## 1. 交付与驱动映射

新增 `cpp/tools/affinity_run.cpp`，CMake target 为 `affinity-run`（本工作树产物
`build/cpp/affinity-run`）。驱动以参考脚本名为 `argv[1]`，其余参数沿用 Python 文法：

| 参考入口 | C++ 分派 | 主要产物 |
| --- | --- | --- |
| `run_search.py` | `ae-frontier` → `ae-discover` → `ae-carry` | `frontier/`、`candidates/candidate-roster.json`、`edges/`、`tail/`、`terminal/`、`status.json` |
| `prepare_lean.py` | `ae-emit prepare-lean` | `proof-source/`、带前缀的 `build-manifest.json` |
| `lean_build_graph.py` | interface-v3 `ae-audit`；从 manifest/hex 恢复 raw 与规范 InputSpec | `lean-audit/index.json` |
| `run_with_lean.py` | `ae-run with-lean`，搜索通过 `--native-runner` 回到上述纯 C++ 链 | `status.json`、`proof-source/`、`lean-audit/` |
| `run_word.py` | `ae-run word`，支持 `--aggregate` | `word-report.json`、逐位证据、`aggregate-logs/index.json` |

`ae-run` 新增 `--native-runner`，普通及逐位搜索不再调用 Python `run_search.py`。条件
`--assume` 在 `affinity_run.cpp` 中实现：cofactor 构造、原生 C++ 搜索、
`good ∧ (origPO ⊕ cofPO)` transfer 查询、LRAT receipt 及 `End2EndAssuming` 发射。普通 v3
审计仍由独立 `ae-audit` 完成。

## 2. 同步完成的端到端修复

- **数值层**：HiGHS presolve 在 radix4/USP 等退化等式系统上触发 `HFactor::zeroCol`
  断言，现统一关闭。为 exact/interval/adaptive/gap 拟合补回与参考一致的
  7/6/18/60 秒 `time_limit`，避免已取得精确 incumbent 后仍长期证优；这是大 corpus
  从 >500 秒回到 fast 预算内的关键。
- **v3 emitter**：修复 signed 无 C 时 `addendValue none`/`specC` 的桥接、unsigned 操作数
  裸 `simp` 导致的 heartbeat 超时，以及条件/整字聚合仍按旧式 `End2End` 命题重写的问题。
  条件和聚合现在使用 `graphEq`、`resultRes`、`AEAudit.testBit_of_mod_eq`。
- **条件入口**：补齐 unsigned 空前提 `multAssuming` 和 signed `macAssuming`；修正 good
  literal 取反及旧模板 `3-1=3` 的错误（Python 参考侧属并行 W2，未修改）。
- **整字聚合**：合并并编译各位的 `AEAudit.Request`，避免同名模块在 `LEAN_PATH` 中互相
  遮蔽；`word-report.json` 补齐 raw/word 哈希、result_width、budget、summary、逐位状态与
  返回码，aggregate 仅在构建返回码为 0 且 index 独立通过时记为 audited。
- 修复 `search::pretty_json` 对已有十进制 real literal 的序列化，保证 harness 可读取
  `status.json`。

## 3. 验证结果

### 3.1 构建与公共回归

- `cmake --build build -j1`：通过。
- `ctest --test-dir build -j1 --output-on-failure`：**10/10**。
- `python3 -m unittest tests.schema.test_cpp_engine_p5
  tests.schema.test_cpp_search_golden tests.schema.test_cpp_frontier_golden
  tests.schema.test_cpp_candidates_golden tests.schema.test_cpp_emit
  tests.schema.test_python_cpp_diff`：**41 tests OK，3 个既存 skip**。
- `git diff --exit-code -- schemas tests/schema/validator.py search/lean_build_graph.py`：0；
  未修改任何 `search/*.py`、冻结 schema 或 baseline。
- 独立 `lean_build_graph.py` 适配器 smoke：`independently_audited=true`。
- `m4-signed-assumed-2x2-c2`：l2/l3 均通过，56.0 秒（`macAssuming`）。
- `word-u-2x2-c3-partial`：l2/l3 均通过，320.6 秒；4 位逐位 audited，
  `AffinityEngine.Word.End2End.conjunction` 聚合 audited。

### 3.2 fast l2

命令：

```bash
AFFINITY_ENGINE_CPUS=1 AE_CPP_RUNNER=$(pwd)/build/cpp/affinity-run \
  python3 tests/regression.py --fast --layers l2 --backend cpp --jobs 1 --cpus 1
```

结果：**25/25 通过，0 failure**，与冻结 baseline 的 l2 期望一致。两个原关注例的
no-cert 实测：`mac-u-8x8-c16:po16` 约 72–105 秒，`simple-area-p8:po0` 约 6–11 秒。

### 3.3 fast l2,l3（要求命令）

```bash
AE_CPP_RUNNER=$(pwd)/build/cpp/affinity-run \
  python3 tests/regression.py --fast --layers l2,l3 --backend cpp --jobs 1 --cpus 1
```

结果：**23/25 通过，2 个 certified 总时长超时**。harness 对 l3 标记例只执行一次
certified 流程，因此表中 `l2=timeout` 表示该次搜索+审计总流程超时，不是另跑 no-cert
失败。

| 用例 | l2 | l3 | 秒 | 与冻结 baseline |
| --- | --- | --- | ---: | --- |
| acc-next-u-4x4-a8:po0 | pass | pass | 54.3 | 一致 |
| assumed-simple-4x3-a0 | pass | pass | 57.0 | 一致 |
| assumed-simple-4x3-a0-b0 | pass | pass | 56.2 | 一致 |
| assumed-simple-4x3-b0 | pass | pass | 56.6 | 一致 |
| fixed-const-a-4x3-b5 | pass | pass | 75.9 | 一致 |
| fixed-constpo-zero-4x3-b0 | pass | pass | 54.0 | 一致 |
| fixed-simple-4x3-a0-b5 | pass | pass | 85.7 | 一致 |
| irr-and-16x16-b0 | pass | – | 0.4 | 一致 |
| irr-and-16x16-b31 | pass | – | 128.1 | 一致 |
| irr-and-16x16-b8 | pass | – | 12.4 | 一致 |
| irr-radix4-4x3-swapped-b0 | pass | pass | 48.0 | 一致 |
| irr-radix4-4x3-swapped-b6 | pass | – | 3.4 | 一致 |
| irr-simple-1x1-b0 | pass | pass | 45.0 | 一致 |
| irr-simple-2x63-b0 | pass | – | 0.1 | 一致 |
| irr-simple-2x63-b64 | pass | – | 1.6 | 一致 |
| m4-signed-mac-2x2-c2:po4 | pass | pass | 92.9 | 一致 |
| mac-u-2x3-c4:po0 | pass | pass | 41.9 | 一致 |
| mac-u-2x3-c4:po5 | pass | – | 5.6 | 一致 |
| mac-u-4x4-c8:po8 | pass | pass | 117.1 | 一致 |
| **mac-u-8x8-c16:po16** | **timeout** | **timeout** | 180.1 | **certified 预算不符** |
| mac_unsigned_16x16_USP_DT_BK:po31 | pass | – | 104.5 | 一致 |
| radix4-area-low:po0 | pass | – | 29.7 | 一致 |
| signed-genmul_4x4_signed:po4 | pass | pass | 179.2 | 一致 |
| simple-area-p27:po0 | pass | – | 139.7 | 一致 |
| **simple-area-p8:po0** | **timeout** | **timeout** | 180.1 | **certified 预算不符** |

## 4. 两个关注例：是否仍超时、根因与修法

### `mac-u-8x8-c16:po16`

- **no-cert l2 不再超时**，在 180 秒内稳定闭合；慢阶段曾是候选发现（C++ 初版 146 秒），
  加上拟合限时和 presolve 修复后降至约 46–76 秒。
- **certified 仍超过 180 秒**。放宽到 500 秒后为 **385.0 秒且独立审计通过**。其中搜索约
  75.8 秒，独立 `ae-audit` 约 309 秒；86 个 compile 阶段跨度约 158 秒，
  `DeclScan.olean` 单项约 92.8 秒。瓶颈已转独立 Lean 公理扫描/编译，不是 SAT 搜索。
- 修法：当前协议下单例墙钟建议 **≥400 秒**。算法侧后续应减少 `DeclScan` 全声明编译成本或
  引入跨运行可信 olean 缓存（M5 O1，明确不属于本线）；不能通过放宽 `native_decide`
  信任边界来缩短。

### `simple-area-p8:po0`

- **no-cert l2 不再超时**，约 6–11 秒闭合。
- **certified 仍超过 180 秒**。修复 unsigned 操作数裸 `simp` 后，500 秒预算内为
  **279.7 秒且独立审计通过**；约 100 个模块需编译。冻结 baseline 的该例 l3 已需 244.8
  秒，本身也大于 fast 的 180 秒墙钟，因此这是既有预算口径差异，而非 C++ 搜索回退。
- 修法：当前协议下单例墙钟建议 **≥300 秒**；长期同上是审计编译/公理扫描优化。

## 5. 未覆盖与明确边界

- full 的 `bridge-radix8-area-high-b63` 未在本线跑完（参考记录单核 20+ 分钟）；其三个
  驱动入口均已接通，`lean_build_graph.py` 适配器另以普通 v3 manifest 实测通过。
- 条件证明的 certified 审计仍使用冻结的独立 Python `lean_build_graph.py`（v3 `ae-audit`
  不接受带 `assumption_sha256`/`transfer_root` 的条件 manifest）；cofactor、transfer、
  emitter 均为 C++。普通 `lean_build_graph.py` 映射严格走 v3 `ae-audit`。
- 条件顶层目前覆盖 catalog 所需形状：unsigned 空前缀 `A*B` 与 signed/MAC；unsigned
  prefixed/C-only 形状会明确拒绝，不会误签。
- 本线只改 `cpp/`；没有改冻结基线、`schemas/`、`tests/schema/validator.py`、
  `search/lean_build_graph.py` 或任何 `search/*.py`。
