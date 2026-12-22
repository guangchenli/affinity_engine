# M5 线 R3 状态：HEAD `35f48b7` 重锁定与关键门复跑

对应 [M5 线 R2 状态](M5-R2-status.md)（HEAD `d349184` 的候选锁定与安装消费者门）、
[M5 线 D2 状态](M5-D2-status.md)（审计器语义绑定完备化 + AIG 解析 UBSan 边界）、
[M5 线 D3 状态](M5-D3-status.md)（审计 manifest 入口定理归属 + 规格/身份严格性 + 安装 CLI
可重定位 RUNPATH）。参考 `docs/M5-R2/candidate-lock.json`。

- **分支**：`guangchenli/m5-relock3`（本工作树 `/home/phil/orca/workspaces/affinity_engine/m5-relock3`）。
- **候选 HEAD**：`35f48b7375b147e8410312f6c738d733b451930a`（`35f48b7`，Merge
  `guangchenli/m5-fix-d3`）＝ 线 R2 锁定的 `d349184` + 线 D2（`c3a61cc`，审计
  `audit/src/audit.cpp` + `audit/statement-schema.json`）+ 线 D3（`da52e9b`，审计归属/规格严格性 +
  `cpp/CMakeLists.txt` CLI rpath）。父提交 `906aff4`（D2 merge）× `da52e9b`（D3）。
- **CPU 约束**：本工作树 `nproc=1`；所有构建/测试/运行 `--jobs 1 --cpus 1`、
  `cmake --build build -j1`、`ctest -j1`，`AFFINITY_ENGINE_CPUS=1`，未 `taskset`。
- **工具链**：Python 3.14.4、Lean 4.31.0（`68218e8`）、CaDiCaL 2.1.3、g++ 15.2.0、Clang 21.1.8、CMake 4.2.3。
- **PacSat 复用**：`PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain`；
  本工作树 `toolchain/.lake` 以符号链接指向同版本已构建缓存（G0 允许复用同版本 PacSat；
  本环境无网络）。`.lake/` 已 `.gitignore`，不入库。
  `AFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root`（HiGHS 1.12.0 / LAPACKE 3.12.1 /
  OpenBLAS 0.3.32，`scripts/fetch_m5_deps.sh` 钉版）。

所有命令、退出码与证据日志逐条列于下文；原件归档在 [`docs/M5-R3/logs/`](M5-R3/logs/)
（同一批同时留在 `/tmp/opencode/m5R3/logs/` 与 `/tmp/opencode/m5R3/install/`）。

## 1. 对 HEAD `35f48b7` 重新生成候选锁定

按 HEAD 全部重算，新锁定见 [`docs/M5-R3/candidate-lock.json`](M5-R3/candidate-lock.json)。
与线 R2 锁定（`d349184`）相比：`libaffinity_engine.a`、`affinity-engine-consumer`、
顶层 `affine-extract`、`ae-run` **逐字节一致**；`ae-audit` 与 5 个链接数值层的 SDK CLI
（`ae-emit`/`ae-carry`/`ae-frontier`/`ae-discover`/`build/cpp/affinity-extract`）**哈希变化**，
原因即 D2/D3 改动的编译输入：

- D2 重写 `audit/src/audit.cpp`（全枚举 + CaDiCaL miter 完备语义、UBSan 边界）→ `ae-audit` 变；
- D3 改 `cpp/CMakeLists.txt`（numerics rpath 收敛为 install-interface + SDK CLI
  `$ORIGIN` 可重定位 `INSTALL_RPATH`）→ 该 5 个 CLI 变，库与非 CLI 工具不变。
- D3 schema/规格校验仍属 `audit.cpp`，只影响 `ae-audit`。

### 1.1 构建（G0，逐条命令/退出码）

| # | 命令 | 退出码 | 证据日志 | 说明 |
| --- | --- | --- | --- | --- |
| 1 | `(cd "$PAC_SAT_LEAN_DIR" && lake build)` | 0 | `logs/g0_lake_build.log` | Build completed successfully (1561 jobs)，复用同版本 PacSat |
| 2 | `bash scripts/build_foundation.sh` | 0 | `logs/g0_build_foundation.log` | 22 个 foundation 模块 → 22 个 `lean-foundation/*.olean` |
| 3 | `bash scripts/build_foundation.sh --check` | 0 | `logs/g0_build_foundation_check.log` | foundation ready |
| 4 | `bash scripts/build_affine.sh` | 0 | `logs/g0_build_affine.log` | 产出顶层 `affine-extract` |
| 5 | `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON -DAFFINITY_ENGINE_BUILD_AUDIT=ON -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root` | 0 | `logs/g0_cmake_configure.log` | `M5 numerics: sysroot=… libs='AffinityEngine::m5_highs;…'` |
| 6 | `cmake --build build -j1` | 0 | `logs/g0_cmake_build.log` | 全部目标（含 `ae-frontier`/`ae-discover`/`ae-run`/`ae-audit`），1 m 22.6 s |
| 7 | `(cd build && ctest --output-on-failure -j1)` | 0 | `logs/g0_ctest.log` | **10/10** |

### 1.2 产物 SHA-256（重建于 HEAD，实测；`logs/g0_artifacts.log`）

```
8781ec3224787766147906ace1f249f7cb8a6b2ace052a3e0c59866662b68c4b  build/cpp/libaffinity_engine.a
1740d96cae4f851084c7665f66f139581de8c085cbab81c02633d61d6f71e241  build/cpp/ae-emit
a396ebbdca70cb0863b22da15290df4a2e8dc96d7a7ec97e971da6d961a5832e  build/cpp/ae-carry
4fb8aa0a13afae300cd9d247a3dfa3384da2dd47d9f65d3dc430582391e4f3c2  build/audit/ae-audit
9b594786143fe69ff348f41ad74bd3333eb726c2c5d52110930463e69a0d55b3  build/cpp/ae-frontier
b1f7feb848650990b29b6136de251e97a8f9e28cd1481c581fde6f27b4f66f28  build/cpp/ae-discover
d43085c789a3127a3dd48a317386600c64bdd41bd186bfa37611624908d9a88d  build/cpp/affinity-extract
a9ca4849bf5fed73479a98d09302bd8fb78384f209a425c036a88c247e80a7f1  build/cpp/affinity-engine-consumer
bf57fd5b0dccc7685802e661ab37ee3a195a9f79626e36f015a6481238b7380b  affine-extract
c1d1e4e811ebb7ee7347b1927ff3ee515c0bac3617c5197518f7efa24d7be1e5  build/cpp/ae-run
```

相对线 R2 锁定（`docs/M5-R2/candidate-lock.json`）的逐项差异见 §1 与
[`candidate-lock.json`](M5-R3/candidate-lock.json) 的 `artifacts_vs_line_R2` 块（4 同 / 6 变，
变更原因逐条绑定到 D2/D3 的编译输入）。

### 1.3 两个安装包（`--component sdk` / `--component audit`）

命令（`logs/g0_install.log`，退出码 0）：

```bash
cmake --install build --prefix $P/sdk   --component sdk
cmake --install build --prefix $P/audit --component audit
tar czf $P/sdk.tar.gz   -C $P/sdk   .
tar czf $P/audit.tar.gz -C $P/audit .
```

```
001dd515404af41e95e07c4313dce3e0b198951eeec375b54d8be71272c39018  sdk.tar.gz
0120218b403aee933cd1d35379a9f583ac339dec58996c748617c5d3212e60ab  audit.tar.gz
```

SDK 内容（31 项）与 audit 内容（75 项）清单证据 `logs/g0_sdk_contents.log`、
`logs/g0_audit_contents.log`；哈希 `logs/g0_packages.log`。SDK 出厂数值库与钉版 sysroot
原件**逐字节一致**（`logs/g0_numerics_identity.log`）：

```
15fc7b6a…cb2d7  lib/affinity_engine/numerics/libhighs.so.1   == sysroot libhighs.so.1
be2e7d11…ee35e  lib/affinity_engine/numerics/libopenblas.so.0 == sysroot openblas-pthread/libopenblas.so.0
8408e512…6c551  lib/affinity_engine/numerics/liblapacke.a
```

（audit 包内含指向同版本本地 PacSat 缓存的 `toolchain/.lake` 符号链接与生成的
`lean-foundation/*.olean`——本机复用因子；tar 记录安装文件的 mtime/metadata，故 tar.gz 的
SHA-256 为环境相关量，与线 R（`7270c57…`）、线 J（`52ec5cc…`）、线 R2（`f47a952…`）均不同。）

### 1.4 `frozen_inputs.json`

```bash
python3 scripts/freeze_inputs.py --check   # exit 0
```

实测（`logs/g2_freeze_f2.log`）：`source_sha=35f48b7375b147e8410312f6c738d733b451930a`、
`branch=guangchenli/m5-relock3`、`foundation_built=true`、`pacsat_built=true`、F2 **27/27**、
catalog SHA-256 `e56e0946048757a919466f512ed84583397c921907122eff5b72808629c4580e`、339 例。
脚本随 `--check` 重写 `tests/frozen_inputs.json`，改动仅 `source`/`branch` 两行
（`git diff` 实测 `1 file changed, 2 insertions(+), 2 deletions(-)`）。

### 1.5 测试计数

| 套件 | 命令 | 退出码 | 结果 | 用时 |
| --- | --- | --- | --- | --- |
| 主套件 | `python3 -m unittest discover -s tests -v` | 0 | **Ran 639，OK（skipped 44）** | 1294.831 s |
| 差分 | `python3 -m unittest discover -s tests/differential -v` | 0 | **Ran 17，OK** | 0.638 s |
| F2 回放 | `AE_F2_REPLAY=1 python3 -m unittest discover -s tests/schema -v` | 0 | **Ran 211，OK（skipped 2）** | 1035.003 s |

计数相对线 R2（627 / 17 / 199）**主套件 +12、schema +12**——即 D2/D3 在
`tests/schema/test_cpp_audit.py` 新增的回归（D2 4 个 + D3 9 个，另含辅助）；测试只增不减。
证据 `logs/g0_main.log`、`logs/g0_differential.log`、`logs/g0_schema_f2_replay.log`。

## 2. 关键门复跑（全部通过）

### 2.1 CTest 与安装消费者

| 门 | 命令 | 退出码 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| CTest | `(cd build && ctest --output-on-failure -j1)` | 0 | **10/10** | `logs/g0_ctest.log` |
| 安装消费者（unittest） | `AE_G3_COEXIST=1 python3 -m unittest tests.test_g3_coexist -v` | 0 | **2 OK**，1.707 s | `logs/g0_install_consumer.log` |
| 安装消费者（干净环境手工） | 见下 | 0 | `coexistence failures: order-a=0 order-b=0` | `logs/g0_install_consumer_clean.log` |

`test_audit_driver_links_no_engine_symbols` … ok；`test_two_libraries_coexist_in_both_include_orders` … ok。

仅安装 SDK 的干净环境消费者（`CMAKE_PREFIX_PATH` 只放安装后的 SDK；`env -u
AFFINITY_ENGINE_NUMERIC_SYSROOT -u PYTHONPATH -u PAC_SAT_LEAN_DIR`）：

```
cmake -S tests/g3_coexist -B <b> -DCMAKE_PREFIX_PATH=<installed-sdk> -DCMAKE_BUILD_TYPE=Release  # 0
cmake --build <b> -j1                                                                            # 0
AFFINITY_ENGINE_CPUS=1 <b>/coexist                                                               # 0
# -> coexistence failures: order-a=0 order-b=0
```

`find_package(AffinityEngine REQUIRED)` 配置/构建/运行三步退出码全 0。导出接口已可重定位
（`logs/g0_numerics_identity.log`）：

```
INTERFACE_LINK_LIBRARIES "Eigen3::Eigen;gmpxx;gmp;Threads::Threads;AffinityEngine::m5_highs;AffinityEngine::m5_lapacke;AffinityEngine::m5_openblas"
INTERFACE_LINK_OPTIONS "-Wl,-rpath,$<TARGET_FILE_DIR:AffinityEngine::m5_openblas>"
consumer RUNPATH: /tmp/opencode/m5R3/install/sdk/lib/affinity_engine/numerics
grep -rn '/tmp/opencode/m5deps' <sdk>/lib/cmake/AffinityEngine/  -> 无命中
```

### 2.2 bridge（naming 与 run）

先跑完整 bridge 搜索（`AE_BRIDGE_RUN` 的输入），`logs/g0_bridge_run.log`，退出码 0，898.3 s：

```bash
python3 search/run_with_lean.py examples/unsigned_mult_partial_out/radix8-area-high.aig \
  --a-width 32 --b-width 32 --product-bit 63 --output-index 0 --model auto \
  --module-prefix Bit0 --solver /usr/bin/cadical --affine-extractor $PWD/affine-extract \
  --out <P>/bridge-run --jobs 1 --cpus 1
```

实测 `status.json`：`external_terminal=screened`、`lean_end_to_end=audited`、`model=radix8`；
`lean-audit/index.json`：`independently_audited=true`、`blocked={}`、`axiom_violations=[]`、
`audit_theorem=AffinityEngine.Bit0.End2End.mult`、149 个 `proof_artifacts`；endpoint 本次
1 次尝试 `try0-52-63` 即命中 `screened`。`search/endpoint/index.json` sha256
`e59b2952…4959b0`（与线 R 一致，路径无关），`status.json`/`lean-audit/index.json` sha256 见
`logs/g0_bridge_run_hashes.log`（本次含工作树路径，故与线 R 不同）。

| 门 | 命令 | 退出码 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| `AE_BRIDGE_RUN` | `AE_BRIDGE_RUN=<P>/bridge-run python3 -m unittest tests.schema.test_cpp_emit.GuardBridgeAuditTest -v` | 0 | **2 OK**，60.177 s | `logs/g0_bridge_run_test.log` |
| `AE_BRIDGE_NAMING` | `AE_BRIDGE_NAMING=1 python3 -m unittest tests.test_word_bridge_naming -v` | 0 | **1 OK**，604.236 s | `logs/g0_bridge_naming.log` |

### 2.3 完整 `AE_WORD_E2E`

整包 `python3 -m unittest tests.test_word_end_to_end` 单次调用超出单核窗口，故按**同一套件
逐测试方法**运行（与线 R 一致），全部闭合（`logs/g0_word_e2e.log`）：

| 方法 | 退出码 | 墙钟 |
| --- | --- | --- |
| `test_unsigned_whole_word` | 0 | 164.832 s |
| `test_mac_words_narrow_equal_wide_c` | 0 | 687.348 s |
| `test_acc_next_whole_word` | 0 | 574.821 s |
| `test_partial_map_is_a_conjunction` | 0 | 121.873 s |
| `test_signed_whole_words_and_mac` | 0 | 1770.241 s |
| `test_signed_partial_is_a_conjunction` | 0 | 205.421 s |
| `test_wrong_result_bit_mapping_blocks_the_aggregate` | 0 | 27.437 s |

合计约 **59.2 分钟 / 7 方法**，每个方法摘要均为 `Ran 1 test … OK`——等价于完整
`AE_WORD_E2E` 的全部子例均通过。

## 3. 安装 CLI 干净环境（D3 后 RUNPATH 可重定位）

仅安装 SDK，`env -i PATH=/usr/bin:/bin HOME=<h> AFFINITY_ENGINE_CPUS=1`、**不设
`LD_LIBRARY_PATH`**，运行四个 SDK CLI（`logs/g0_cli_clean_env.log`）：

| CLI | 已安装 RUNPATH | 干净环境结果 |
| --- | --- | --- |
| `ae-frontier` | `$ORIGIN/../lib/affinity_engine/numerics` | 打印 usage（缺参，exit 2），无装载错误 |
| `ae-discover` | 同上 | 打印 usage（exit 2），无装载错误 |
| `ae-carry` | 同上 | 打印 usage（exit 2），无装载错误 |
| `ae-emit` | 同上 | 打印 usage（exit 2），无装载错误 |

`ldd`（无 `LD_LIBRARY_PATH`）解析到安装目录：

```
libhighs.so.1    => <sdk>/bin/../lib/affinity_engine/numerics/libhighs.so.1
libopenblas.so.0 => <sdk>/bin/../lib/affinity_engine/numerics/libopenblas.so.0
```

（对比：build 树 CLI 仍保留 sysroot rpath `/tmp/opencode/m5deps/root/usr/lib/x86_64-linux-gnu:`，
既有测试不受影响。）额外的可重定位证据：把整个 SDK 复制到 `/tmp/opencode/m5R3/reloc` 后
`ae-discover` 仍正常装载；再用 `bwrap --ro-bind / / --dev /dev --proc /proc
--tmpfs /tmp/opencode/m5deps` **隐藏构建 sysroot** 后四个 CLI 仍正常打印 usage——即 RUNPATH
随包位置解析，不依赖任何构建路径。

## 4. 证据归档

| 文件 | 内容 |
| --- | --- |
| `docs/M5-R3/candidate-lock.json` | HEAD `35f48b7` 的产物/安装包哈希、与 R2 的逐项差异、frozen 对齐、测试与门控计数 |
| `docs/M5-R3/env.sh` | 本线环境（`PAC_SAT_LEAN_DIR`/`AFFINITY_ENGINE_CPUS=1`/`AFFINITY_ENGINE_NUMERIC_SYSROOT` 等） |
| `docs/M5-R3/logs/g0_lake_build.log`、`g0_build_foundation.log`、`g0_build_foundation_check.log`、`g0_build_affine.log`、`g0_cmake_configure.log`、`g0_cmake_build.log`、`g0_ctest.log` | G0 构建/配置/CTest 原件 |
| `docs/M5-R3/logs/g0_main.log`、`g0_differential.log`、`g0_schema_f2_replay.log` | 主套件/差分/F2 回放原件 |
| `docs/M5-R3/logs/g0_artifacts.log` | `build/cpp` 产物 SHA-256 |
| `docs/M5-R3/logs/g0_install.log`、`g0_sdk_contents.log`、`g0_audit_contents.log`、`g0_packages.log` | 安装、内容清单与安装包哈希 |
| `docs/M5-R3/logs/g0_numerics_identity.log` | 出厂数值库逐字节一致 + 无绝对路径泄漏 + 导出接口 + 消费者 RUNPATH |
| `docs/M5-R3/logs/g2_freeze_f2.log` | F2 冻结核对 |
| `docs/M5-R3/logs/g0_install_consumer.log`、`g0_install_consumer_clean.log` | 安装消费者门（unittest + 干净环境手工） |
| `docs/M5-R3/logs/g0_bridge_run.log`、`g0_bridge_run_hashes.log`、`bridge-run-{status,endpoint-index,lean-audit-index}.json` | bridge 完整 run 与索引 |
| `docs/M5-R3/logs/g0_bridge_run_test.log`、`g0_bridge_naming.log` | `AE_BRIDGE_RUN`/`AE_BRIDGE_NAMING` |
| `docs/M5-R3/logs/g0_word_e2e.log` | 完整整字端到端逐方法 |
| `docs/M5-R3/logs/g0_cli_clean_env.log` | 安装 CLI 干净环境（含 relocated 副本与 bwrap 隐藏 sysroot） |

同一批原件同时留在 `/tmp/opencode/m5R3/logs/`，安装产物在 `/tmp/opencode/m5R3/install/`
（供审计逐字节核验）。

## 5. 结论

本线 R3 在 HEAD `35f48b7`（= R2 锁定的 `d349184` + 线 D2 `c3a61cc` + 线 D3 `da52e9b`）上：
按 HEAD 重算了候选锁定——`libaffinity_engine.a` 等 4 个产物与线 R2 逐字节一致，`ae-audit` 与
5 个链接数值层的 SDK CLI 因 D2/D3 的编译输入变化而更新哈希（§1）；F2 冻结 27/27、339 例，
主套件 **639 OK** / 差分 **17 OK** / F2 回放 **211 OK**、CTest **10/10**。关键门复跑全部通过：
安装消费者（unittest 2 OK + 干净环境 `find_package(AffinityEngine)` 三步全 0，输出
`coexistence failures: order-a=0 order-b=0`）、bridge run（`screened`/`audited`，
`independently_audited=true`，`audit_theorem=Bit0.End2End.mult`）+ `AE_BRIDGE_RUN`（2 OK）+
`AE_BRIDGE_NAMING`（1 OK）、完整 `AE_WORD_E2E`（7/7 OK）、安装 CLI 干净环境（四个 CLI 无
`LD_LIBRARY_PATH` 正常装载，RUNPATH `$ORIGIN/../lib/affinity_engine/numerics`，并在隐藏
构建 sysroot 后仍通过）。**D2/D3 修复有效、必测门不再阻断**；最终判定仍由独立审计者依全范围
对抗式审计作出。
