# M5 线 R 状态：HEAD 候选锁定与门控

对应 [独立对抗式审计报告](M5-audit-report.md) §1、§9.3、§9.4、§9.5，[复审报告](M5-reaudit-report.md) §3，做法参照
[M5-fix-lock-status.md](M5-fix-lock-status.md) 与 [docs/M5-fix-lock/](M5-fix-lock/)。

- **分支**：`guangchenli/m5-relock`（本工作树）。
- **候选 HEAD**：`95a5c0fe6aa0cf8c874361ad0c8aea9f00578054`（`95a5c0f`，Merge `guangchenli/m5-depython`；含 P0–P6 + 修复 A/B/C/D/E + 线 F/G/H/I）。
- **CPU 约束**：本工作树 `nproc=1`；所有构建/测试/运行 `--jobs 1 --cpus 1`、`cmake --build -j1`，`AFFINITY_ENGINE_CPUS=1`，未 `taskset`。
- **工具链**：Python 3.14.4、Lean 4.31.0（`68218e8`）、CaDiCaL 2.1.3、g++ 15.2.0、CMake 4.2.3、Clang 21.1.8。
- **PacSat 复用**：`toolchain/.lake` 以符号链接指向同版本已构建缓存
  `/home/phil/development/affinity_engine/toolchain/.lake`（G0 允许复用同版本 PacSat；
  本环境无网络、bundled `toolchain/.lake` 从未构建）。`.lake/` 已 `.gitignore`，不入库。
  `AFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`（HiGHS 1.12.0 / LAPACKE 3.12.1 / OpenBLAS 0.3.32，`scripts/fetch_m5_deps.sh` 钉版）。

所有命令、退出码与证据日志逐条列于下文；原件归档在 [`docs/M5-R/logs/`](M5-R/logs/)
与 [`docs/M5-R/candidate-lock.json`](M5-R/candidate-lock.json)。

## 1. §9.3　对 HEAD 重新生成候选锁定

既有 P6 锁定（`docs/M5-P6-audit-ready/candidate-lock.json`）与线 C 锁定（`docs/M5-fix-lock/candidate-lock.json`）锁定的是
`39ba356`+P6delta 与 `95630f2`，均不含线 F/G/H/I 与合并后的 `95a5c0f`。本节按 HEAD 全部重算，
新锁定见 [`docs/M5-R/candidate-lock.json`](M5-R/candidate-lock.json)。

### 1.1 构建（G0，逐条命令/退出码）

| # | 命令 | 退出码 | 证据日志 | 说明 |
| --- | --- | --- | --- | --- |
| 1 | `(cd "$PAC_SAT_LEAN_DIR" && lake build)` | 0 | `logs/g0_lake_build.log` | Build completed (1561 jobs)，复用同版本 PacSat |
| 2 | `bash scripts/build_affine.sh` | 0 | `logs/g0_build_affine.log` | 产出顶层 `affine-extract` |
| 3 | `bash scripts/build_foundation.sh` | 0 | `logs/g0_build_foundation.log` | 22 个 foundation olean |
| 4 | `bash scripts/build_foundation.sh --check` | 0 | `logs/g0_build_foundation_check.log` | foundation ready |
| 5 | `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON -DAFFINITY_ENGINE_BUILD_AUDIT=ON -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root` | 0 | `logs/g0_cmake_configure.log` | 库/工具/audit/测试/数值层 |
| 6 | `cmake --build build -j1` | 0 | `logs/g0_cmake_build.log` | 全部目标（含 `ae-frontier`/`ae-discover`/`ae-run`） |
| 7 | `(cd build && ctest --output-on-failure)` | 0 | `logs/g0_ctest.log` | **10/10**（`golden_aiger/affine/spec/diff/search/frontier`、`workspace_p5_1`、`engine_contract_p5`、`g3_consumer`、`candidates_golden`） |

### 1.2 产物 SHA-256（重建于 HEAD，实测）

```
8781ec3224787766147906ace1f249f7cb8a6b2ace052a3e0c59866662b68c4b  build/cpp/libaffinity_engine.a
a36246f5ff5b33e9cae585ba5fac16a680dbd2432aa5a5bcf1c6aa080ee52e41  build/cpp/ae-emit
5be61948e01c577adbaa75157d474d872490235384cbf7d5976c731a28cc63be  build/cpp/ae-carry
a95ed2937eefa156dbb539ec80476a1bfd2d43b62ab1ab2b75504509bd743782  build/audit/ae-audit
f4ac73d2cd2b474a2fc2e6b9ee70efc84ee23212aceffbb06c17f50cfe846eed  build/cpp/ae-frontier
1dae378824c5bb93ae63689e367106074ddd2e40bfebfc06323960af0c2d75a1  build/cpp/ae-discover
e740d20fe74641459e7f2d02b5131b05c1d42cf10f8ddca3d7f17c7e42562b8b  build/cpp/affinity-extract
a9ca4849bf5fed73479a98d09302bd8fb78384f209a425c036a88c247e80a7f1  build/cpp/affinity-engine-consumer
bf57fd5b0dccc7685802e661ab37ee3a195a9f79626e36f015a6481238b7380b  affine-extract
c1d1e4e811ebb7ee7347b1927ff3ee515c0bac3617c5197518f7efa24d7be1e5  build/cpp/ae-run
```

与线 C 锁定（`95630f2`）逐项不同：线 F/G/H/I 改动了静态库（新增 `frontier.cpp`、
`candidates.cpp`、`search_recovery.cpp`、`emit_word.cpp`、`run_word.cpp`，并把候选发现数值层
`Eigen3::Eigen`+HiGHS/LAPACKE/OpenBLAS 导出为 PUBLIC 链接项），并新增 `ae-frontier`/`ae-discover`。
证据：`logs/g0_artifacts.log`。

### 1.3 两个安装包（`--component sdk` / `--component audit`）

命令（`logs/g0_install.log`，退出码 0）：

```bash
cmake --install build --prefix $P/sdk   --component sdk
cmake --install build --prefix $P/audit --component audit
tar czf $P/sdk.tar.gz   -C $P/sdk   .
tar czf $P/audit.tar.gz -C $P/audit .
```

```
7270c57131f4bb6b08659e427459488e4f7bd59b1dc81c0f011b8e8c5a5d589c  sdk.tar.gz
d5ddff72de03278451162c52362c56ef7ce75f5aada3cea4b4c606ed7742dc57  audit.tar.gz
```

SDK（26 项）：`bin/{affinity-extract,ae-frontier,ae-discover,ae-carry,ae-emit}`、
`include/affinity_engine/*.hpp`、`lib/libaffinity_engine.a`、`lib/cmake/AffinityEngine/*`、
`share/affinity_engine/support/{BoothMathSign,PartialProductModels,SignedArithmetic}.lean`。
audit（75 项）：`bin/ae-audit`、`share/affinity_engine/audit/{statement-schema.json,axiom-policy.json,lean-foundation/,toolchain/}`。
内容清单证据 `logs/g0_sdk_contents.log`、`logs/g0_audit_contents.log`，哈希 `logs/g0_packages.log`。
（audit 包内含指向同版本本地 PacSat 缓存的 `toolchain/.lake` 符号链接与生成的
`lean-foundation/*.olean`——本机复用因子，见 §5。）

### 1.4 `frozen_inputs.json`

```bash
python3 scripts/freeze_inputs.py --check   # exit 0
```

实测 `source_sha=95a5c0fe6aa0cf8c874361ad0c8aea9f00578054`、`branch=guangchenli/m5-relock`、
`foundation_built=true`、`pacsat_built=true`、F2 **27/27**、catalog SHA-256
`e56e0946…c4580e`、339 例（脚本随 `--check` 重写 `tests/frozen_inputs.json`，改动仅
`source`/`branch` 两行）。日志 `logs/g2_freeze_f2.log`。

### 1.5 测试计数（`logs/g0_main.log` 等）

| 套件 | 命令 | 退出码 | 结果 |
| --- | --- | --- | --- |
| 主套件 | `python3 -m unittest discover -s tests -v` | 0 | **Ran 627，OK（skipped 44）**，1370.669 s |
| 差分 | `python3 -m unittest discover -s tests/differential -v` | 0 | **Ran 17，OK**，0.754 s |
| F2 回放 | `AE_F2_REPLAY=1 python3 -m unittest discover -s tests/schema -v` | 0 | **Ran 199，OK（skipped 2）**，1113.804 s |

计数说明：线 C（`95630f2`）记 586，复审（`a459e46`）记录到 608；HEAD 因线 F/G/H/I 新增
frontier/candidates/run_word/m5i/G3 等测试升至 **627**。F2 回放本次一次通过（`toolchain/.lake`
符号链接已就位，`test_genuine_certified_conditional_resume_is_audited` 不再触发单核复现问题）。

## 2. §9.4　运行并归档 G0 必测门

| 门 | 命令 | 退出码 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| `AE_BRIDGE_RUN` 搜索 | 见 §2.1 | 0 | `external_terminal=screened` / `lean_end_to_end=audited` | `logs/g0_bridge_run.log` |
| `AE_BRIDGE_RUN` | `AE_BRIDGE_RUN=$P/bridge-run python3 -m unittest tests.schema.test_cpp_emit.GuardBridgeAuditTest -v` | 0 | **2 OK**，60.808 s | `logs/g0_bridge_run_test.log` |
| `AE_BRIDGE_NAMING` | `AE_BRIDGE_NAMING=1 python3 -m unittest tests.test_word_bridge_naming -v` | 0 | **1 OK**，600.855 s | `logs/g0_bridge_naming.log` |
| 完整 `AE_WORD_E2E` | 逐方法 `AE_WORD_E2E=1 python3 -m unittest tests.test_word_end_to_end.<m> -v` | 0 | **7/7 OK** | `logs/g0_word_e2e.log` |
| 安装消费者 | `AE_G3_COEXIST=1 python3 -m unittest tests.test_g3_coexist -v` | **1** | **1/2 通过，1 失败**（见 §3） | `logs/g0_install_consumer.log` |

### 2.1 bridge 完整 run（`AE_BRIDGE_RUN` 的输入）

```bash
python3 search/run_with_lean.py examples/unsigned_mult_partial_out/radix8-area-high.aig \
  --a-width 32 --b-width 32 --product-bit 63 --output-index 0 --model auto \
  --module-prefix Bit0 --solver /usr/bin/cadical --affine-extractor $PWD/affine-extract \
  --out $P/bridge-run --jobs 1 --cpus 1
```

实测 `status.json`：`external_terminal=screened`、`lean_end_to_end=audited`、`model=radix8`；
`lean-audit/index.json`：`independently_audited=true`、`blocked={}`、`axiom_violations=[]`、
`audit_theorem=AffinityEngine.Bit0.End2End.mult`、149 个 `proof_artifacts`。endpoint 本次
1 次尝试 `try0-52-63` 即命中 `screened`（线 C 记录 6 次；线 F/G/H 的终结点细化使命中更早）。
`status.json` sha256 `1acb1950…e03c4`、`lean-audit/index.json` sha256 `0965dbb7…5a3b22`、
`search/endpoint/index.json` sha256 `e59b2952…4959b0`（`logs/g0_bridge_run_hashes.log`）。

### 2.2 完整 `AE_WORD_E2E`（单次套件超预算，故按方法逐跑）

整包 `python3 -m unittest tests.test_word_end_to_end -v` 单次调用超出单核窗口（P6 `unclosed.md`
记 >70 min）。本节按**同一套件逐测试方法**运行并全部闭合：

| 方法 | 退出码 | 墙钟 |
| --- | --- | --- |
| `test_unsigned_whole_word` | 0 | 164.459 s |
| `test_mac_words_narrow_equal_wide_c` | 0 | 687.515 s |
| `test_acc_next_whole_word` | 0 | 574.867 s |
| `test_partial_map_is_a_conjunction` | 0 | 121.675 s |
| `test_signed_whole_words_and_mac` | 0 | 1758.400 s |
| `test_signed_partial_is_a_conjunction` | 0 | 203.147 s |
| `test_wrong_result_bit_mapping_blocks_the_aggregate` | 0 | 27.075 s |

合计约 59 分钟 / 7 方法，每个方法摘要均为 `Ran 1 test … OK`（`logs/g0_word_e2e.log`）。
等价于完整 `AE_WORD_E2E` 的全部子例均通过。

## 3. 安装消费者门：失败（阻断级发现）

`AE_G3_COEXIST=1 python3 -m unittest tests.test_g3_coexist -v` → **exit 1**：

- `test_audit_driver_links_no_engine_symbols` … **ok**（`ae-audit` 不链接任何 `affinity_engine` 符号）；
- `test_two_libraries_coexist_in_both_include_orders` … **FAIL**。

失败原因（`logs/g0_install_consumer.log`）：从**安装后的 SDK** 仅以
`find_package(AffinityEngine REQUIRED)` 构建消费者时，SDK 导出的
`AffinityEngine::affinity_engine` 链接接口含 `Eigen3::Eigen`，而
`cpp/cmake/AffinityEngineConfig.cmake.in` 只 `find_dependency(Threads)`，导致 CMake 在
generate 阶段报「The link interface … contains: Eigen3::Eigen … target was not found」。

**根因（逐行）**：`cpp/CMakeLists.txt:46-47`（commit `34cf92e`，线 H「endpoint refinement and
carry-group recovery port」）把 `find_package(Eigen3 REQUIRED)` 与
`target_link_libraries(affinity_engine PUBLIC Eigen3::Eigen gmpxx gmp Threads::Threads)` 加入
公开链接接口，但未同步在 `AffinityEngineConfig.cmake.in` 补 `find_dependency(Eigen3)`。
复审（`docs/M5-reaudit-report.md` §4）在 `a459e46` 上通过，是因该 HEAD 的
`target_link_libraries` 仍为 `gmpxx gmp Threads::Threads`（`git show a459e46:cpp/CMakeLists.txt:38`），
故复审未覆盖线 H 引入的这次导出变化——这正是本线要暴露的门控缺口。

**最小复现**（`logs/g0_install_consumer_repro.log`，exit 1）：

```bash
cmake -S tests/g3_coexist -B /tmp/repro -DCMAKE_PREFIX_PATH=<installed-sdk> -DCMAKE_BUILD_TYPE=Release
# -> CMake Error at …/AffinityEngineTargets.cmake:61: link interface contains Eigen3::Eigen, target not found
```

**归属核对**：共存/链接语义本身正确——消费者侧先 `find_package(Eigen3)` 再
`find_package(AffinityEngine)`，同一项目即可配置、构建并运行到
`coexistence failures: order-a=0 order-b=0`（`logs/g0_install_consumer_workaround.log`，exit 0）。
即缺陷仅在 SDK 包配置缺少 `find_dependency(Eigen3)`（一处修复），以及数值库以绝对路径导出
（`logs/g0_artifacts.log` 显示 `libhighs.so`/`liblapacke.a`/`libopenblas.so` 绝对项，属
`docs/M5-G-status.md` 已知的 non-relocatable 约定）。

**判定**：M5 计划 §8 与审计报告 §9.4 将「安装消费者」列为必测门，**必测门失败即未通过**。
本线不给出 SIGNABLE 结论。

## 4. 证据归档

| 文件 | 内容 |
| --- | --- |
| `docs/M5-R/candidate-lock.json` | HEAD 产物/安装包哈希、frozen 对齐、测试与门控计数 |
| `docs/M5-R/logs/g0_lake_build.log` … `g0_ctest.log`、`g0_cmake_configure.log` | G0 构建/配置/CTest 原件 |
| `docs/M5-R/logs/g0_main.log`、`g0_differential.log`、`g0_schema_f2_replay.log` | 主套件/差分/F2 回放原件 |
| `docs/M5-R/logs/g0_artifacts.log`、`g0_sdk_contents.log`、`g0_audit_contents.log`、`g0_install.log`、`g0_packages.log` | 产物与安装包哈希/内容 |
| `docs/M5-R/logs/g0_bridge_run.log`、`g0_bridge_run_hashes.log`、`bridge-run-{status,endpoint-index,lean-audit-index}.json` | bridge 完整 run 与索引 |
| `docs/M5-R/logs/g0_bridge_run_test.log`、`g0_bridge_naming.log` | `AE_BRIDGE_RUN`/`AE_BRIDGE_NAMING` |
| `docs/M5-R/logs/g0_word_e2e.log` | 完整整字端到端逐方法 |
| `docs/M5-R/logs/g0_install_consumer.log`、`g0_install_consumer_repro.log`、`g0_install_consumer_workaround.log` | 安装消费者门及最小复现/归属 |
| `docs/M5-R/logs/g2_freeze_f2.log` | F2 冻结核对 |

同一批日志原件同时留在 `/tmp/opencode/m5R/logs/`（供审计逐字节核验）。

## 5. 未闭合 / 超预算与最小复现

- **安装消费者门失败（阻断）**：见 §3。最小复现 `logs/g0_install_consumer_repro.log`；
  归属证明 `logs/g0_install_consumer_workaround.log`。建议修复：在
  `cpp/cmake/AffinityEngineConfig.cmake.in` 的 `find_dependency(Threads)` 旁补
  `find_dependency(Eigen3)`（数值库绝对项属已知 non-relocatable 约定，另行记录）。
- **完整 `AE_WORD_E2E` 单次调用超单核窗口**：P6 记 >70 min；本节按方法逐跑，最慢单方法
  `test_signed_whole_words_and_mac` 1758.400 s，合计约 59 min。预算建议：整字套件 ≥ 约 59 min（单核）。
- **`ae-audit` B3 错签 / 命题绑定、Clang sanitizer/fuzz 构建失败**：属审计 §9.1、§9.2、§9.6，
  不在本线（HEAD 锁定与门控）范围。
  按复审 §4，Clang narrowing 已移出 `search_edges.cpp`；`audit/src/audit.cpp` 的 Clang 语法问题
  （`support.hpp:19` 递归 `Jv` 的 pair 类型未完整）仍存，属另线。
- **G1 全量 339×2** 按维护者决定跳过（`docs/M5-plan.md` §8），不在本线。

## 6. 结论

本线 R 在 HEAD `95a5c0f`（Merge `guangchenli/m5-depython`）上：按 HEAD 重算了候选锁定
（产物/安装包哈希、冻结输入、测试计数，§1）；运行并归档了主套件（627 OK）、差分（17 OK）、
F2 回放（199 OK）、CTest（10/10）、`AE_BRIDGE_RUN`（2 OK）、`AE_BRIDGE_NAMING`（1 OK）与完整
`AE_WORD_E2E`（逐方法 7/7 OK，§2）。**但安装消费者必测门失败**：`find_package(AffinityEngine)`
从安装后的 SDK 配置失败，因线 H 把 `Eigen3::Eigen` 加入公开链接接口而包配置缺
`find_dependency(Eigen3)`（§3，最小复现与归属见 §3）。**故本文件不给出 SIGNABLE 结论**——
最终判定由独立审计者依全范围对抗式审计作出。
