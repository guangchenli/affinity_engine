# M5 线 R5 状态：HEAD `67da188` 的轻量重锁定与受影响门复跑

对应 [M5 线 R4 状态](M5-R4-status.md)（HEAD `607f8a4` 的候选锁定与受影响门复跑）、
[M5 线 D5 状态](M5-D5-status.md)（可信命题↔交付定理绑定 / stale-olean 遮蔽 / 索引契约）、
参考 `docs/M5-R4/candidate-lock.json`。

- **分支**：`guangchenli/m5-relock5`（本工作树 `/home/phil/orca/workspaces/affinity_engine/m5-relock5`）。
- **候选 HEAD**：`67da188439df38a1b467e8a2eb83563a29819975`（`67da188`，Merge
  `guangchenli/m5-fix-d5`）＝ 线 R4 锁定的代码树（merge `20ba701`，即 R4 候选/锁定 HEAD `607f8a4`
  ＋ R4 锁定提交 `276dd6c`）＋ 线 D5（`341121b`）。父提交 `20ba701`（R4 merge）×
  `341121b`（D5 fix）。
- **线 D5 的改动面**：`audit/src/audit.cpp` ＋ `audit/statement-schema.json`（编译/安装输入）
  ＋ `tests/schema/test_cpp_audit.py` ＋ `scripts/m5_fix_audit_poc.py`（纯 Python，不参与编译）。
  **唯一变化的编译输入是 `audit/src/audit.cpp`**，故产物中只有 `build/audit/ae-audit` 变化；
  `audit/statement-schema.json` 位于 audit 安装组件，故两个安装包中只有 audit 包变化。其余
  9 个构建产物与 **SDK 安装树** 与 R4 逐项逐字节相同。
- **CPU 约束**：本工作树 `nproc=1`；所有构建/测试/运行 `--jobs 1 --cpus 1`、
  `cmake --build build -j1`、`ctest -j1`，`AFFINITY_ENGINE_CPUS=1`，未 `taskset`。
- **工具链**：Python 3.14.4、Lean 4.31.0（`68218e8`）、CaDiCaL 2.1.3、g++ 15.2.0、
  Clang 21.1.8、CMake 4.2.3。
- **PacSat 复用**：`PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain`；
  本工作树 `toolchain/.lake` 以符号链接指向同版本已构建缓存（G0 允许复用同版本 PacSat；
  本环境无网络；`.lake/` 已 `.gitignore`，不入库）。
  `AFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`
  （HiGHS 1.12.0 / LAPACKE 3.12.1 / OpenBLAS 0.3.32，`scripts/fetch_m5_deps.sh` 钉版）。

所有命令、退出码与证据日志逐条列于下文；原件归档在 [`docs/M5-R5/logs/`](M5-R5/logs/)
（同一批同时留在 `/tmp/opencode/m5R5/logs` 语义路径与 `/tmp/opencode/m5R5/install/`）。

## 1. 对 HEAD `67da188` 重新生成候选锁定

按 HEAD 全部重算，新锁定见 [`docs/M5-R5/candidate-lock.json`](M5-R5/candidate-lock.json)。
与线 R4 锁定（`607f8a4`）相比：`libaffinity_engine.a`、`ae-emit`、`ae-carry`、`ae-frontier`、
`ae-discover`、`affinity-extract`（`build/cpp`）、`affinity-engine-consumer`、顶层
`affine-extract`、`ae-run` **逐字节一致（同 R4）**；只有 `ae-audit` **哈希变化**，原因即
D5 重写其唯一编译输入 `audit/src/audit.cpp`（可信 raw AIG 绑定 + stale-olean 隔离 + 索引契约）。

### 1.1 构建（G0，逐条命令/退出码）

| # | 命令 | 退出码 | 证据日志 | 说明 |
| --- | --- | --- | --- | --- |
| 1 | `(cd "$PAC_SAT_LEAN_DIR" && lake build)` | 0 | `logs/g0_lake_build.log` | Build completed successfully (1561 jobs)，复用同版本 PacSat |
| 2 | `bash scripts/build_foundation.sh` | 0 | `logs/g0_build_foundation.log` | 22 个 foundation 模块 → 22 个 `lean-foundation/*.olean` |
| 3 | `bash scripts/build_foundation.sh --check` | 0 | `logs/g0_build_foundation_check.log` | foundation ready（无 stdout） |
| 4 | `bash scripts/build_affine.sh` | 0 | `logs/g0_build_affine.log` | 产出顶层 `affine-extract`（无 stdout） |
| 5 | `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON -DAFFINITY_ENGINE_BUILD_AUDIT=ON -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root` | 0 | `logs/g0_cmake_configure.log` | `M5 numerics: sysroot=… libs='AffinityEngine::m5_highs;…'` |
| 6 | `cmake --build build -j1` | 0 | `logs/g0_cmake_build.log` | 全部目标；末段 `[100%] Linking CXX executable ae-audit`（audit.cpp 重编） |
| 7 | `(cd build && ctest --output-on-failure -j1)` | 0 | `logs/g0_ctest.log` | **10/10** |

### 1.2 产物 SHA-256（重建于 HEAD，实测；`logs/g0_artifacts.log`）

```
8781ec3224787766147906ace1f249f7cb8a6b2ace052a3e0c59866662b68c4b  build/cpp/libaffinity_engine.a        同 R4
1740d96cae4f851084c7665f66f139581de8c085cbab81c02633d61d6f71e241  build/cpp/ae-emit                    同 R4
a396ebbdca70cb0863b22da15290df4a2e8dc96d7a7ec97e971da6d961a5832e  build/cpp/ae-carry                   同 R4
5074502a60f4f503ec5f7d337e5c3476fe569b0d715577e4eda2ff7a6c8cecf4  build/audit/ae-audit                 ★变化（D5）
9b594786143fe69ff348f41ad74bd3333eb726c2c5d52110930463e69a0d55b3  build/cpp/ae-frontier                 同 R4
b1f7feb848650990b29b6136de251e97a8f9e28cd1481c581fde6f27b4f66f28  build/cpp/ae-discover                 同 R4
d43085c789a3127a3dd48a317386600c64bdd41bd186bfa37611624908d9a88d  build/cpp/affinity-extract            同 R4
a9ca4849bf5fed73479a98d09302bd8fb78384f209a425c036a88c247e80a7f1  build/cpp/affinity-engine-consumer    同 R4
bf57fd5b0dccc7685802e661ab37ee3a195a9f79626e36f015a6481238b7380b  affine-extract                        同 R4
c1d1e4e811ebb7ee7347b1927ff3ee515c0bac3617c5197518f7efa24d7be1e5  build/cpp/ae-run                      同 R4
```

`ae-audit`：R4 `f13a5710a094c59bb19b244d3c3620ad09ad86d4494227e62248c43c09b5d336` →
R5 `5074502a60f4f503ec5f7d337e5c3476fe569b0d715577e4eda2ff7a6c8cecf4`。其余 9 项**同 R4**。
（`diff docs/M5-R4/logs/g0_artifacts.log docs/M5-R5/logs/g0_artifacts.log` 仅第 4 行不同。）
逐项差异见 [`candidate-lock.json`](M5-R5/candidate-lock.json) 的 `artifacts_vs_line_R4` 块。

### 1.3 两个安装包（`--component sdk` / `--component audit`）

命令（`logs/g0_install.log`，两段退出码均 0）：

```bash
cmake --install build --prefix $P/sdk   --component sdk
cmake --install build --prefix $P/audit --component audit
tar czf $P/sdk.tar.gz   -C $P/sdk   .
tar czf $P/audit.tar.gz -C $P/audit .
```

```
7a1249d829f3c7a023c4692c9068faabb9b5aeb4729f42ef689a152be2bfb919  sdk.tar.gz
4c5513e36b16df7a1ebab5b8798861eb3ba0d3e93395f736c8ad8bad0c121deb  audit.tar.gz
```

SDK 内容（31 项）与 audit 内容（75 项）清单证据 `logs/g0_sdk_contents.log`、
`logs/g0_audit_contents.log`（与 R4 的 31/75 **条目清单逐行一致**）。
安装树对比（`logs/g0_package_diff.log`，`diff -r <R4>/install/<pkg> <R5>/install/<pkg>`）：

- **SDK 树逐字节相同**（`SDK tree IDENTICAL to R4`）：SDK 只含与 R4 逐字节相同的产物（D5 不触碰 SDK），
  故 `sdk.tar.gz` 与 R4 的**内容相同**；其 SHA-256 仍为环境相关量（`tar` 记录 mtime/metadata）。
- **audit 树仅两处不同**：`bin/ae-audit`（重建）与
  `share/affinity_engine/audit/statement-schema.json`（新增顶层 `"aig_module":"PacSat"`；
  R4 `749cb3f0…1d912a6` → R5 `a3f0ab97…6ec51b18`）。

SDK 出厂数值库与钉版 sysroot 原件**逐字节一致（同 R4）**（`logs/g0_numerics_identity.log`）：

```
15fc7b6a…cb2d7  lib/affinity_engine/numerics/libhighs.so.1   == sysroot libhighs.so.1
be2e7d11…ee35e  lib/affinity_engine/numerics/libopenblas.so.0 == sysroot openblas-pthread/libopenblas.so.0
8408e512…6c551  lib/affinity_engine/numerics/liblapacke.a
```

**关于 tar.gz 哈希**：与 R4 相同，安装包 SHA-256 为环境相关量——`tar` 记录安装文件的
mtime/metadata（且 audit 包内含指向同版本本地 PacSat 缓存的 `toolchain/.lake` 符号链接与生成的
`lean-foundation/*.olean`），故跨线不同（线 R `7270c57…`、线 J `52ec5cc…`、线 R2 `f47a952…`、
线 R3 `001dd51…`/`0120218…`、线 R4 `c7db14e…`/`46fd556…`、本线 `7a1249d…`/`4c5513e…`）。
`sdk` 包的**内容**与 R4 逐字节相同（仅 tar 元数据不同）；`audit` 包因携带重建的 `ae-audit`
与变更的 `statement-schema.json` 而不同。内容清单/条目数与 R4 一致。

### 1.4 `frozen_inputs.json`

```bash
python3 scripts/freeze_inputs.py --check   # exit 0
```

实测（`logs/g2_freeze_f2.log`）：`source_sha=67da188439df38a1b467e8a2eb83563a29819975`、
`branch=guangchenli/m5-relock5`、`foundation_built=true`、`pacsat_built=true`、F2 **27/27**、
catalog SHA-256 `e56e0946048757a919466f512ed84583397c921907122eff5b72808629c4580e`、339 例。
`--check` 重写 `tests/frozen_inputs.json`，相对 R4 锁定记录（`source_sha=607f8a4…`、
`branch=guangchenli/m5-relock4`）改动仅 `source`/`branch` 两行
（`git diff --stat 276dd6c -- tests/frozen_inputs.json` 实测 `1 file changed, 2 insertions(+), 2 deletions(-)`）。

## 2. 受影响门复跑

因 D5 只改审计器、其 schema 与审计回归（外加不参与编译的 POC 脚本），受影响门为
**CTest**、**`tests/schema/test_cpp_audit`**、**`tests/schema`（F2 回放）**、**安装消费者**与
**安装 CLI 干净环境**；其余套件（主套件 / 差分 / word E2E / bridge）的非审计测试与运行器源码
与 R4 相同，按任务约定复引用 R4（R4 自身复引用 R3，见 §3）。

### 2.1 CTest 与审计器回归

| 门 | 命令 | 退出码 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| CTest | `(cd build && ctest --output-on-failure -j1)` | 0 | **10/10**，0.05 s | `logs/g0_ctest.log` |
| 审计器回归 | `AE_AUDIT=$PWD/build/audit/ae-audit python3 -m unittest tests.schema.test_cpp_audit -v` | 0 | **56 OK**，66.155 s | `logs/g0_schema_test_cpp_audit.log` |

`test_cpp_audit` 56 项全过（R4 为 51 项），其中 **D5 新增 5 个回归全部 `ok`**：
`test_rejects_consistent_zero_lie_in_source`、`test_rejects_detached_source_not_an_aig`、
`test_rejects_entry_source_deleted_with_stale_object`、`test_rejects_stale_object_shadowing_dependency`、
`test_signed_audit_index_conforms_to_frozen_contract`；D2/D3/D4 既有审计回归（AIGER 结构 3 个、
身份/规格 11 个、换电路、穷举、miter、signed、UBSan 边界、公理来源/策略、入口归属等）亦全部保留并通过。

### 2.2 `tests/schema`（F2 回放）

| 门 | 命令 | 退出码 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| schema F2 回放 | `AE_AUDIT=$PWD/build/audit/ae-audit AE_F2_REPLAY=1 python3 -m unittest discover -s tests/schema -v` | 0 | **230 OK（skipped 2）**，1066.797 s | `logs/g0_schema_f2_replay.log` |

（R3 的 F2 回放为 211 项；本线 +19 反映 `test_cpp_audit` 由 51→56 及套件差异。）该套件包含
`test_cpp_audit`（读数 56）与全部 F2 绑定/契约测试，覆盖 D5 变更的 `statement-schema.json`
消费路径与 `audit-index` 冻结契约。

### 2.3 安装消费者门

| 门 | 命令 | 退出码 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| 安装消费者（unittest） | `AE_G3_COEXIST=1 python3 -m unittest tests.test_g3_coexist -v` | 0 | **2 OK**，1.705 s | `logs/g0_install_consumer.log` |
| 安装消费者（干净环境手工） | 见下 | 0 | `coexistence failures: order-a=0 order-b=0` | `logs/g0_install_consumer_clean.log` |

`test_audit_driver_links_no_engine_symbols` … ok；`test_two_libraries_coexist_in_both_include_orders`
… ok。仅安装 SDK 的干净环境消费者（`CMAKE_PREFIX_PATH` 只放安装后的 SDK；`env -u
AFFINITY_ENGINE_NUMERIC_SYSROOT -u PYTHONPATH -u PAC_SAT_LEAN_DIR`）：

```
cmake -S tests/g3_coexist -B <b> -DCMAKE_PREFIX_PATH=<installed-sdk> -DCMAKE_BUILD_TYPE=Release  # 0
cmake --build <b> -j1                                                                            # 0
AFFINITY_ENGINE_CPUS=1 <b>/coexist                                                               # 0
# -> coexistence failures: order-a=0 order-b=0
```

`find_package(AffinityEngine REQUIRED)` 配置/构建/运行三步退出码全 0。导出接口与消费者
RUNPATH 仍可重定位（`logs/g0_numerics_export.log`）：

```
INTERFACE_LINK_LIBRARIES "Eigen3::Eigen;gmpxx;gmp;Threads::Threads;AffinityEngine::m5_highs;AffinityEngine::m5_lapacke;AffinityEngine::m5_openblas"
INTERFACE_LINK_OPTIONS "-Wl,-rpath,$<TARGET_FILE_DIR:AffinityEngine::m5_openblas>"
consumer RUNPATH: /tmp/opencode/m5R5/install/sdk/lib/affinity_engine/numerics
grep -rn '/tmp/opencode/m5deps' <sdk>/lib/cmake/AffinityEngine/  -> 无命中
```

### 2.4 安装 CLI 干净环境（`logs/g0_cli_clean_env.log`）

仅安装 SDK，`env -i PATH=/usr/bin:/bin HOME=<h> AFFINITY_ENGINE_CPUS=1`、**不设
`LD_LIBRARY_PATH`**，运行四个 SDK CLI：

| CLI | 已安装 RUNPATH | 干净环境结果 |
| --- | --- | --- |
| `ae-frontier` | `$ORIGIN/../lib/affinity_engine/numerics` | 打印 usage（缺参，exit 2），无装载错误 |
| `ae-discover` | 同上 | 打印 usage（exit 2），无装载错误 |
| `ae-carry` | 同上 | 打印 usage（exit 2），无装载错误 |
| `ae-emit` | 同上 | 打印 usage（exit 2），无装载错误 |

`ldd`（无 `LD_LIBRARY_PATH`）解析到安装目录（`ae-discover` 链接数值层）：

```
libhighs.so.1    => <sdk>/bin/../lib/affinity_engine/numerics/libhighs.so.1
libopenblas.so.0 => <sdk>/bin/../lib/affinity_engine/numerics/libopenblas.so.0
```

额外可重定位证据：把整个 SDK 复制到 `/tmp/opencode/m5R5/reloc` 后 `ae-discover` 仍正常装载
（`ldd` 解析到 `reloc/bin/../lib/...`）；再用 `bwrap --ro-bind / / --dev /dev --proc /proc
--tmpfs /tmp/opencode/m5deps` **隐藏构建 sysroot** 后四个 CLI 仍正常打印 usage（exit 2）。

审计器独立性：`nm -C build/audit/ae-audit | grep -c affinity_engine` = **0**（`logs/g0_git_delta.log`）。

## 3. 复引用 R4 的套件（同源码，未变）

D5 变更的**代码文件**仅为 `audit/src/audit.cpp`、`audit/statement-schema.json`（audit 包输入）
与两个 Python 文件；主套件 / 差分 / word E2E / bridge 的其余测试与运行器源码与 R4 逐字节相同。
R4 自身（未改这些源码）已复引用 R3 证据，故本线沿同一证据链复引用；唯一与 R4 不同且被这些套件
包含的测试文件是 `tests/schema/test_cpp_audit.py`，其子集已在本线 §2.1/§2.2 实测通过（56 OK，
并计入 F2 回放的 230 OK）。

| 套件 | 结果 | 证据（经 R4 → R3） |
| --- | --- | --- |
| 主套件 | Ran 639，OK（skipped 44） | `docs/M5-R3/logs/g0_main.log` |
| 差分 | Ran 17，OK | `docs/M5-R3/logs/g0_differential.log` |
| `AE_WORD_E2E` | 7/7 OK（逐方法） | `docs/M5-R3/logs/g0_word_e2e.log` |
| bridge | `screened`/`audited`，`independently_audited=true`，`audit_theorem=Bit0.End2End.mult`；`AE_BRIDGE_RUN` 2 OK、`AE_BRIDGE_NAMING` 1 OK | `docs/M5-R3/logs/g0_bridge_run.log` 等 |

## 4. 证据归档

| 文件 | 内容 |
| --- | --- |
| `docs/M5-R5/candidate-lock.json` | HEAD `67da188` 的产物/安装包哈希、与 R4 的逐项差异（同 R4 / 变化）、frozen 对齐、受影响门与复引用 R4/R3 的套件 |
| `docs/M5-R5/env.sh` | 本线环境（`PAC_SAT_LEAN_DIR`/`AFFINITY_ENGINE_CPUS=1`/`AFFINITY_ENGINE_NUMERIC_SYSROOT` 等） |
| `docs/M5-R5/logs/g0_lake_build.log`、`g0_build_foundation.log`、`g0_build_foundation_check.log`、`g0_build_affine.log`、`g0_cmake_configure.log`、`g0_cmake_build.log`、`g0_ctest.log` | G0 构建/配置/CTest 原件 |
| `docs/M5-R5/logs/g0_artifacts.log`、`g0_git_delta.log` | `build/cpp` 产物 + `ae-audit` 的 SHA-256；R4→HEAD 代码差异、frozen 差异、审计器独立性 |
| `docs/M5-R5/logs/g0_schema_test_cpp_audit.log` | `tests/schema/test_cpp_audit`（56 OK，含 D5 新回归） |
| `docs/M5-R5/logs/g0_schema_f2_replay.log` | `tests/schema` F2 回放（230 OK / skipped 2） |
| `docs/M5-R5/logs/g0_install.log`、`g0_sdk_contents.log`、`g0_audit_contents.log`、`g0_packages.log`、`g0_package_diff.log`、`g0_numerics_identity.log` | 安装、内容清单、安装包哈希、安装树差异、数值库逐字节一致 |
| `docs/M5-R5/logs/g0_install_consumer.log`、`g0_install_consumer_clean.log`、`g0_numerics_export.log` | 安装消费者门（unittest + 干净环境手工）+ 导出接口/消费者 RUNPATH |
| `docs/M5-R5/logs/g0_cli_clean_env.log` | 安装 CLI 干净环境（含 relocated 副本与 bwrap 隐藏 sysroot） |
| `docs/M5-R5/logs/g2_freeze_f2.log` | F2 冻结核对 |

同一批原件同时留在 `/tmp/opencode/m5R5/logs/` 语义路径，安装产物在 `/tmp/opencode/m5R5/install/`
（供审计逐字节核验）。

## 5. 结论

本线 R5 在 HEAD `67da188`（= R4 锁定代码树 `20ba701` + 线 D5 `341121b`）上做**轻量重锁**：
按 HEAD 重算候选锁定——`ae-audit` 因 D5 重写其唯一编译输入 `audit/src/audit.cpp` 而更新哈希
（实测 `5074502a…`，与 D5 自述一致），其余 9 个产物与 **SDK 安装树** 与 R4 逐项逐字节相同
（`sdk.tar.gz` 内容相同、哈希为环境相关量），audit 包因携带重建的 `ae-audit` 与新增
`aig_module` 的 `statement-schema.json` 而不同；F2 冻结 27/27、339 例。受影响门复跑全部通过：
CTest **10/10**、`tests/schema/test_cpp_audit` **56 OK**（含 D5 新增 5 个回归）、`tests/schema`
F2 回放 **230 OK（skipped 2）**、安装消费者（unittest 2 OK + 干净环境
`find_package(AffinityEngine)` 三步全 0，输出 `coexistence failures: order-a=0 order-b=0`）、
安装 CLI 干净环境（四个 CLI 无 `LD_LIBRARY_PATH` 正常装载，RUNPATH
`$ORIGIN/../lib/affinity_engine/numerics`，并在隐藏构建 sysroot 后仍通过）。主套件/差分/
word E2E/bridge 与 R4 同源码（仅审计子集变更），按约定复引用 R4→R3 证据链。
**D5 修复有效；候选锁定在 R5 HEAD 上自洽。** 最终判定仍由独立审计者依全范围对抗式审计作出。
