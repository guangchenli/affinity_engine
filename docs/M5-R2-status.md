# M5 线 R2 状态：post-J HEAD 重锁定与安装消费者门

对应 [M5 线 R 状态](M5-R-status.md)（HEAD `95a5c0f` 的候选锁定与失败门）、
[M5 线 J 状态](M5-J-status.md)（SDK 包导出修复）、[独立对抗式审计报告](M5-audit-report.md)
§1/§9.3/§9.4/§9.5 与 [复审报告](M5-reaudit-report.md) §3。做法参照
[M5-fix-lock-status.md](M5-fix-lock-status.md) 与 [docs/M5-fix-lock/](M5-fix-lock/)。

- **分支**：`guangchenli/m5-relock2`（本工作树）。
- **候选 HEAD**：`d349184a6cb7b16d3cd58fbe8eac5e0ba4860dcc`（`d349184`，Merge
  `guangchenli/m5-fix-j`）＝ 线 R 锁定的 `95a5c0f` + 线 J 的 SDK 包导出修复
  `8b0c759d17296d0e58c8afc02579eaeaec87adc9`（`8b0c759`，仅 CMake 元数据/打包）。
- **CPU 约束**：本工作树 `nproc=1`；所有构建/测试/运行 `--jobs 1 --cpus 1`、
  `cmake --build build -j1`、`ctest -j1`，`AFFINITY_ENGINE_CPUS=1`，未 `taskset`，
  未把 `AFFINITY_ENGINE_CPUS` 设为 1 以外的值。
- **工具链**：Python 3.14.4、Lean 4.31.0（`68218e8`）、CaDiCaL 2.1.3、g++ 15.2.0、CMake 4.2.3。
- **PacSat 复用**：`PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain`；
  本工作树 `toolchain/.lake` 以符号链接指向同版本已构建缓存（G0 允许复用同版本 PacSat；
  本环境无网络，bundled `toolchain/.lake` 从未构建）。`.lake/` 已 `.gitignore`，不入库。
  `AFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`（HiGHS 1.12.0 / LAPACKE 3.12.1 /
  OpenBLAS 0.3.32，`scripts/fetch_m5_deps.sh` 钉版）。

所有命令、退出码与证据日志逐条列于下文；原件归档在 [`docs/M5-R2/logs/`](M5-R2/logs/)
（同一批同时留在 `/tmp/opencode/m5R2/logs/` 与 `/tmp/opencode/m5R2/install/`）。

## 1. §9.3　对 post-J HEAD 重新生成候选锁定

按 HEAD `d349184` 全部重算，新锁定见 [`docs/M5-R2/candidate-lock.json`](M5-R2/candidate-lock.json)。
因线 J 只改 CMake 导出/打包元数据、不改任何编译对象，**10 个 `build/cpp` 产物与线 R 锁定逐字节一致**；
变化仅在两处：SDK 安装包新增 3 个出厂数值库、安装后的 CMake 导出元数据可重定位。

### 1.1 构建（G0，逐条命令/退出码）

| # | 命令 | 退出码 | 证据日志 | 说明 |
| --- | --- | --- | --- | --- |
| 1 | `(cd "$PAC_SAT_LEAN_DIR" && lake build)` | 0 | `logs/g0_lake_build.log` | Build completed successfully (1561 jobs)，复用同版本 PacSat |
| 2 | `bash scripts/build_foundation.sh` | 0 | `logs/g0_build_foundation.log` | 编译 22 个 foundation 模块 → 22 个 `lean-foundation/*.olean` |
| 3 | `bash scripts/build_foundation.sh --check` | 0 | `logs/g0_build_foundation_check.log` | foundation ready |
| 4 | `bash scripts/build_affine.sh` | 0 | `logs/g0_build_affine.log` | 产出顶层 `affine-extract` |
| 5 | `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON -DAFFINITY_ENGINE_BUILD_AUDIT=ON -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root` | 0 | `logs/g0_cmake_configure.log` | 库/工具/audit/测试/数值层；`M5 numerics: sysroot=… libs='AffinityEngine::m5_highs;…'` |
| 6 | `cmake --build build -j1` | 0 | `logs/g0_cmake_build.log` | 全部目标（含 `ae-frontier`/`ae-discover`/`ae-run`/`ae-audit`） |
| 7 | `(cd build && ctest --output-on-failure -j1)` | 0 | `logs/g0_ctest.log` | **10/10**（`golden_aiger/affine/spec/diff/search/frontier`、`workspace_p5_1`、`engine_contract_p5`、`g3_consumer`、`candidates_golden`） |

### 1.2 产物 SHA-256（重建于 HEAD，实测；与线 R 一致）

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

与线 R 锁定 [`docs/M5-R/candidate-lock.json`](M5-R/candidate-lock.json) 的
`artifacts_sha256` **逐项相同**——线 J 未改动任何编译对象（修复是
`cpp/cmake/AffinityEngineConfig.cmake.in` / `AffinityEngineNumerics.cmake` /
`cpp/CMakeLists.txt` 的导出与安装元数据）。证据：`logs/g0_artifacts.log`。

### 1.3 两个安装包（`--component sdk` / `--component audit`）

命令（`logs/g0_install.log`，退出码 0）：

```bash
cmake --install build --prefix $P/sdk   --component sdk
cmake --install build --prefix $P/audit --component audit
tar czf $P/sdk.tar.gz   -C $P/sdk   .
tar czf $P/audit.tar.gz -C $P/audit .
```

```
f47a9523df0337407c768c0e68dc203c44d8bb199e76d5cf118e5a82f3fb1c9f  sdk.tar.gz
6151217297e1a637da73fa654b455ee522756c6093e7a5895adc3ce4cff1a009  audit.tar.gz
```

SDK 内容（31 项，含线 J 新增的数值层）：

```
bin/{affinity-extract,ae-frontier,ae-discover,ae-carry,ae-emit}
include/affinity_engine/{version,types,engine}.hpp
lib/libaffinity_engine.a
lib/affinity_engine/numerics/{libhighs.so.1, libopenblas.so.0, liblapacke.a}   # 线 J 新增
lib/cmake/AffinityEngine/{AffinityEngineConfig,AffinityEngineConfigVersion,AffinityEngineTargets,AffinityEngineTargets-release}.cmake
share/affinity_engine/support/{BoothMathSign,PartialProductModels,SignedArithmetic}.lean
```

audit（75 项）：`bin/ae-audit`、`share/affinity_engine/audit/statement-schema.json`、
`axiom-policy.json`、`lean-foundation/`、`toolchain/`。内容清单证据
`logs/g0_sdk_contents.log`（31 行）、`logs/g0_audit_contents.log`（75 行），哈希
`logs/g0_packages.log`。

出厂数值库与钉版 sysroot 原件**逐字节一致**（`logs/g0_numerics_identity.log`）：

```
15fc7b6a…cb2d7  lib/affinity_engine/numerics/libhighs.so.1   == sysroot libhighs.so.1
be2e7d11…ee35e  lib/affinity_engine/numerics/libopenblas.so.0 == sysroot openblas-pthread/libopenblas.so.0
8408e512…6c551  lib/affinity_engine/numerics/liblapacke.a
```

（audit 包内含指向同版本本地 PacSat 缓存的 `toolchain/.lake` 符号链接与生成的
`lean-foundation/*.olean`——本机复用因子；tar 会记录安装文件的 mtime/metadata，
故 tar.gz 的 SHA-256 与线 R（`7270c57…`）和线 J（`52ec5cc…`）不同，
属环境相关量，见 §1.3 元数据说明与 §2.3。）

### 1.4 `frozen_inputs.json`

```bash
python3 scripts/freeze_inputs.py --check   # exit 0
```

实测（`logs/g2_freeze_f2.log`）：`source_sha=d349184a6cb7b16d3cd58fbe8eac5e0ba4860dcc`、
`branch=guangchenli/m5-relock2`、`foundation_built=true`、`pacsat_built=true`、F2 **27/27**、
catalog SHA-256 `e56e0946048757a919466f512ed84583397c921907122eff5b72808629c4580e`、339 例。
脚本随 `--check` 重写 `tests/frozen_inputs.json`，改动仅 `source`/`branch` 两行
（`git diff` 实测 `1 file changed, 2 insertions(+), 2 deletions(-)`）。

### 1.5 测试计数

| 套件 | 命令 | 退出码 | 结果 | 用时 |
| --- | --- | --- | --- | --- |
| 主套件 | `python3 -m unittest discover -s tests -v` | 0 | **Ran 627，OK（skipped 44）** | 1272.687 s |
| 差分 | `python3 -m unittest discover -s tests/differential -v` | 0 | **Ran 17，OK** | 0.637 s |
| F2 回放 | `AE_F2_REPLAY=1 python3 -m unittest discover -s tests/schema -v` | 0 | **Ran 199，OK（skipped 2）** | 1013.171 s |

计数与线 R 一致（627 / 17 / 199）；线 J 未增删测试。证据 `logs/g0_main.log`、
`logs/g0_differential.log`、`logs/g0_schema_f2_replay.log`。

## 2. 安装消费者必测门：J 修复后**通过**

M5 计划 §8 与审计报告 §9.4 把「安装消费者」列为必测门；线 R 在 `95a5c0f` 上记为
**失败**（`docs/M5-R-status.md` §3）。本节在 `d349184` 上复跑该门，**全部通过**。

### 2.1 unittest 门

```
AE_G3_COEXIST=1 python3 -m unittest tests.test_g3_coexist -v     # exit 0, 1.695 s
test_audit_driver_links_no_engine_symbols ... ok
test_two_libraries_coexist_in_both_include_orders ... ok

----------------------------------------------------------------------
Ran 2 tests in 1.695s

OK
```

证据 `logs/g0_install_consumer.log`。（该测试自身会把 `build` 以 `--component sdk`
安装到临时前缀，再以 `find_package(AffinityEngine REQUIRED)` 构建
`tests/g3_coexist` 消费者。）

### 2.2 仅安装 SDK 的干净环境消费者（手工复现）

只在 `CMAKE_PREFIX_PATH` 放安装后的 SDK，环境清理掉
`AFFINITY_ENGINE_NUMERIC_SYSROOT`/`PYTHONPATH`/`PAC_SAT_LEAN_DIR`（`env -u …`）：

```bash
cmake -S tests/g3_coexist -B <b> -DCMAKE_PREFIX_PATH=<installed-sdk> -DCMAKE_BUILD_TYPE=Release   # exit 0
cmake --build <b> -j1                                                                            # exit 0
AFFINITY_ENGINE_CPUS=1 <b>/coexist                                                               # exit 0
# -> coexistence failures: order-a=0 order-b=0
```

`find_package(AffinityEngine REQUIRED)` 成功（线 J 补 `find_dependency(Eigen3)` 并把数值层
定义为出厂 imported targets），消费者配置/构建/运行三步退出码全 0，输出
`coexistence failures: order-a=0 order-b=0`。证据 `logs/g0_install_consumer_clean.log`。

### 2.3 可重定位性与数值层归属

安装后的 SDK 导出接口不再含绝对路径（`logs/g0_numerics_identity.log`）：

```
INTERFACE_LINK_LIBRARIES "Eigen3::Eigen;gmpxx;gmp;Threads::Threads;AffinityEngine::m5_highs;AffinityEngine::m5_lapacke;AffinityEngine::m5_openblas"
INTERFACE_LINK_OPTIONS "-Wl,-rpath,$<TARGET_FILE_DIR:AffinityEngine::m5_openblas>"
```

```
$ grep -rn '/tmp/opencode/m5deps' <sdk>/lib/cmake/AffinityEngine/   -> 无命中
$ readelf -d <consumer>/coexist | grep RUNPATH
  RUNPATH  Library runpath: [<install-prefix>/sdk/lib/affinity_engine/numerics]
```

rpath 随包位置解析（`$<TARGET_FILE_DIR:AffinityEngine::m5_openblas>` → 出厂数值层目录），
消费者无需任何数值 sysroot。线 R §3 记录的两个根因（缺 `find_dependency(Eigen3)`、
数值库绝对路径导出）在本 HEAD 上均已闭合。

## 3. 证据归档

| 文件 | 内容 |
| --- | --- |
| `docs/M5-R2/candidate-lock.json` | post-J HEAD `d349184` 的产物/安装包哈希、frozen 对齐、测试与门控计数 |
| `docs/M5-R2/env.sh` | 本线环境（`PAC_SAT_LEAN_DIR`/`AFFINITY_ENGINE_CPUS=1`/`AFFINITY_ENGINE_NUMERIC_SYSROOT` 等） |
| `docs/M5-R2/logs/g0_lake_build.log`、`g0_build_foundation.log`、`g0_build_foundation_check.log`、`g0_build_affine.log`、`g0_cmake_configure.log`、`g0_cmake_build.log`、`g0_ctest.log` | G0 构建/配置/CTest 原件 |
| `docs/M5-R2/logs/g0_main.log`、`g0_differential.log`、`g0_schema_f2_replay.log` | 主套件/差分/F2 回放原件 |
| `docs/M5-R2/logs/g0_artifacts.log` | `build/cpp` 产物 SHA-256（与线 R 一致） |
| `docs/M5-R2/logs/g0_install.log`、`g0_sdk_contents.log`、`g0_audit_contents.log`、`g0_packages.log` | 安装、内容清单与安装包哈希 |
| `docs/M5-R2/logs/g0_numerics_identity.log` | 出厂数值库逐字节一致 + 无绝对路径泄漏 + 消费者 RUNPATH |
| `docs/M5-R2/logs/g2_freeze_f2.log` | F2 冻结核对 |
| `docs/M5-R2/logs/g0_install_consumer.log`、`g0_install_consumer_clean.log` | 安装消费者门（unittest + 干净环境手工复现） |

同一批原件同时留在 `/tmp/opencode/m5R2/logs/`，安装产物在 `/tmp/opencode/m5R2/install/`
（供审计逐字节核验）。

## 4. 结论

本线 R2 在 post-J HEAD `d349184`（= 线 R 锁定的 `95a5c0f` + 线 J 的 SDK 包导出修复
`8b0c759`）上：按 HEAD 重算了候选锁定——10 个 `build/cpp` 产物哈希与线 R 锁定**逐字节一致**
（线 J 未改任何编译对象），F2 冻结 27/27、339 例，主套件 627 OK / 差分 17 OK / F2 回放
199 OK、CTest 10/10（§1），并重算两个安装包 SHA-256（SDK 新增 3 个出厂数值库，§1.3）。
**线 R 记为失败的安装消费者必测门在本 HEAD 上通过**：SDK-only 干净环境
`find_package(AffinityEngine REQUIRED)` 配置/构建/运行三步全 0，输出
`coexistence failures: order-a=0 order-b=0`，且 `AE_G3_COEXIST=1 … tests.test_g3_coexist`
Ran 2 OK（§2）。导出接口已可重定位（无绝对路径，rpath 随包位置解析）。
**线 J 修复有效、必测门不再阻断**；最终判定仍由独立审计者依全范围对抗式审计作出。
