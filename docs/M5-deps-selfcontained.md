# M5 deps 自包含化报告

分支 `guangchenli/m5-deps-selfcontained`，基线 `df007d9`。目标：把 C++ 版做成
"依赖尽量自包含"的形态，分四个阶段，每阶段独立提交。

全程**单核**：构建/测试一律 `-j1`、`--jobs 1 --cpus 1`、`AFFINITY_ENGINE_CPUS=1`、
`LEAN_NUM_THREADS=1`，未用 `taskset`、未改亲和性。冻结基线（`tests/baseline.json`、
`schemas/`、`tests/schema/validator.py`、`search/lean_build_graph.py`、catalog、harness）
未改动；未 `--update-baseline`/重冻。

提交：

| 阶段 | 提交 | 说明 |
|---|---|---|
| 1 | `860279c` | `M5 deps phase1: drop OpenBLAS/LAPACKE via Eigen least squares` |
| 2 | `1e21826` | `M5 deps phase2: vendor gmp 6.3.0, highs 1.12.0, eigen 3.4.0, cadical 2.1.3, zstd 1.5.7 (static+PIC)` |
| 3 | `798da0d` | `M5 deps phase3: link CaDiCaL in-process + libzstd` |
| 4 | `d8911f7` | `M5 deps phase4: self-contained shared library` |

---

## 1. 阶段 1 —— 移除 OpenBLAS + LAPACKE

`cpp/src/candidates.cpp` 的 DGELSD 最小二乘改为 Eigen SVD：

- 删除 `#include <lapacke.h>`；把 `dgelsd`（`LAPACKE_dgelsd`）替换为
  `svd_least_squares`：`Eigen::JacobiSVD<Eigen::MatrixXd>(A, ComputeThinU|ComputeThinV)`
  + `solve(b)`。
- 余量阈值：NumPy `lstsq(rcond=None)` 的有效秩截断是 `σmax·max(m,n)·eps`；Eigen 的
  `setThreshold` 取的是**相对比值**（`rank()` 内部再乘 `s[0]`），因此这里设
  `setThreshold(max(m,n)·eps)`，使绝对截断恰好等于 `σmax·max(m,n)·eps`。代码注释写明了该
  语义，避免把绝对值误传进去（否则截断被放大 `σmax` 倍）。
- `cpp/CMakeLists.txt`、`cpp/cmake/AffinityEngineNumerics.cmake`、`cpp/cmake/AffinityEngineConfig.cmake.in`、
  `cpp/include/affinity_engine/detail/candidates.hpp`：删掉 LAPACKE/OpenBLAS 的导入目标、
  链接、SDK 发放（`M5_NUMERIC_LIBRARIES` 仅剩 HiGHS）。`AffinityEngineNumerics.cmake` 整体移除。

验证（全部通过）：

| 项 | 命令 | 结果 |
|---|---|---|
| 构建 | `cmake --build build -j1` | OK |
| CTest | `ctest --test-dir build -j1` | **10/10** |
| 回归 | `AE_CPP_RUNNER=$(pwd)/build/cpp/affinity-run python3 tests/regression.py --fast --layers l2,l3 --backend cpp --jobs 1 --cpus 1` | **25/25** |
| 候选差分 | `python3 scripts/m5_g_candidate_diff.py` | 输出与基线**逐字一致**（无新增差异） |
| 依赖 | `ldd build/cpp/ae-discover` | 不再有 `libopenblas.so.0`/`liblapack` |

候选差分脚本本身在基线上就报既有差异（cut 2 `local-lp` vs 空 method 标签 + 若干
sample-exact 替代解，`docs/M5-cpp-backend-parity.md` §4 已记录）；阶段 1 前后
`MISMATCH`/`NOTE` 行完全一致，属"未新增差异"。

---

## 2. 阶段 2 —— `deps/` 版本锁 + 源码 vendor（静态 + PIC）

### 2.1 版本锁清单（URL + SHA-256）

每个依赖一个子目录，含 `VERSION`、`source.json`（URL/镜像/SHA-256/许可证/构建配方）与
上游发布 tarball：

| 依赖 | 版本 | URL | SHA-256 | 许可 | 产物 |
|---|---|---|---|---|---|
| GMP / GMPXX | 6.3.0 | `https://gmplib.org/download/gmp/gmp-6.3.0.tar.xz`（镜像 `https://ftp.gnu.org/gnu/gmp/gmp-6.3.0.tar.xz`） | `a3c2b80201b89e68616f4ad30bc66aee4927c3ce50e33929ca819d5c43538898` | LGPLv3+/GPLv2+ | `libgmp.a`, `libgmpxx.a` |
| HiGHS | 1.12.0 | `https://github.com/ERGO-Code/HiGHS` tag `v1.12.0` | `cd0daddaca57e66b55524588d715dc62dcee06b5ab9ad186412dc23bc71ae342` | MIT | `libhighs.a` |
| Eigen | 3.4.0 | `https://gitlab.com/libeigen/eigen/-/archive/3.4.0/eigen-3.4.0.tar.gz` | `8586084f71f9bde545ee7fa6d00288b264a2b7ac3607b974e54d13e7162c1c72` | MPL2 | 头文件 |
| CaDiCaL | 2.1.3 | `https://github.com/arminbiere/cadical` tag `rel-2.1.3` | `abfe890aa4ccda7b8449c7ad41acb113cfb8e7e8fbf5e49369075f9b00d70465` | MIT | `libcadical.a` |
| zstd | 1.5.7 | `https://github.com/facebook/zstd` tag `v1.5.7` | `37d7284556b20954e56e1ca85b80226768902e2edabd3b649e9e72c0c9012ee3` | BSD-3-Clause | `libzstd.a` |

GMP 6.3.0 对应宿主 ABI `libgmp.so.10.5.0`（64-bit limbs）。zstd 锁 **1.5.7**（= 宿主
`zstd`/`libzstd.so.1.5.7` 发行版），以便阶段 3 的压缩与参考 CLI 逐字节一致。

### 2.2 各依赖构建方式（`deps/CMakeLists.txt`，均为静态 + PIC）

| 依赖 | 构建 |
|---|---|
| Eigen | 头-only，`file(ARCHIVE_EXTRACT)` 解包，`M5Deps::eigen` 暴露 include |
| GMP | autotools：`./configure --enable-static --disable-shared --with-pic --enable-cxx`，`CFLAGS=-O2 -std=gnu17`、`CXXFLAGS=-O2 -std=gnu++17 -fPIC` |
| HiGHS | CMake：`BUILD_SHARED_LIBS=OFF BUILD_CXX_EXE=OFF BUILD_TESTING=OFF BUILD_EXAMPLES=OFF ZLIB=OFF FAST_BUILD=ON HIGHS_NO_DEFAULT_THREADS=ON CMAKE_POSITION_INDEPENDENT_CODE=ON` |
| CaDiCaL | `CXXFLAGS=-fPIC ./configure` 后 `make -C build libcadical.a`（无上游 install，脚本复制 `.a` + 头） |
| zstd | `make -C lib libzstd.a CFLAGS='-O2 -fPIC'`（单文件静态库） |

`deps/install_cadical.cmake`、`deps/install_zstd.cmake` 把 CaDiCaL/zstd 的 `.a` 与公共头
拷进 vendored 前缀 `build/deps/prefix`。所有构建用 `-j1`。

### 2.3 验证

| 项 | 结果 |
|---|---|
| `cmake -S . -B build ...`（不再传 `M5_NUMERIC_SYSROOT`） | OK，`M5 numerics: libs='AffinityEngine::m5_highs'` |
| `cmake --build build -j1` | OK（GMP ~22s、HiGHS ~127s、CaDiCaL ~36s、zstd ~12s、库 ~100s） |
| `ldd build/cpp/ae-discover` | 无 `libgmp`/`libhighs`/`libopenblas`/`liblapack` 共享依赖；GMP 符号静态链入 |
| 字符串扫描 | `build/cpp/ae-discover` 无 `m5deps/root`（不再依赖 numeric sysroot） |
| `ctest` / 回归 / 候选差分 | 10/10、25/25、与基线逐字一致 |
| SDK 安装 | 只发 `libgmp.a`/`libgmpxx.a`/`libhighs.a`(阶段3后 + `libcadical.a`/`libzstd.a`)，config 相对前缀重建导入目标，无绝对 build 路径 |

---

## 3. 阶段 3 —— CaDiCaL 直接链接（in-process）+ libzstd

### 3.1 替换 exec/CLI

新增共享头 `cpp/include/m5deps/cadical_solver.hpp`（中性命名空间，便于审计器符号无关地复用），
`run_cadical_inproc(cnf, proof, conflicts, lrat, no_binary, quiet, seed, seconds, cap_bytes, cancel, print_result)`
精确复刻 CLI 语义：

- `-c N` → `limit("conflicts", N)`；
- `--lrat --no-binary` → `set("lrat",1)` + `set("binary",0)` + `trace_proof(path)`；
- `-q` → `set("quiet",1)`；`--seed=N` → `set("seed", N)`；
- DIMACS 用 `read_dimacs(path, vars, 1)`（同 CLI 默认 strict=1）；
- 收尾 `conclude()` + `close_proof_trace()`（非增量 UNSAT 下这两步不改变 proof 字节，已实测）；
- 非 quiet 时按 CLI 格式写 `s SATISFIABLE`/`s UNSATISFIABLE` 与 `v` 见证行（frontier 组修复
  读 `solver.log` 的 `v` 模型所必需）；
- `ulimit -f` 对应由 Terminator 的 proof 尺寸守护实现（`cap_bytes`），超限走原 `retry_mib`
  重试；等价地保留 `SIGXFSZ`/`proof_limit_exceeded` 的行为（原 `proof_limit_exceeded` 已删）。

改动点：

| 文件 | 改动 |
|---|---|
| `cpp/src/search_edges.cpp` | `run_solver` 由 `bash -c 'ulimit -f; exec cadical …'` 改为 in-process；`stdout/stderr` 重定向到 `solver.log`（`m5deps::StdoutRedirect`）；`remove_compressed` 由 `zstd -q --rm` 改为 libzstd |
| `cpp/src/emit.cpp` | `ensure_lrat` 的 `zstd -dc` 改 `decompress_zst` |
| `cpp/src/emit_math.cpp` | 行别名发射的 `cadical --lrat --no-binary … > solve.log` 改 in-process |
| `audit/src/audit.cpp` | raw↔spec miter `cadical -q --seed=10` 改 in-process（`AE_AUDIT_INPROC_CADICAL`） |
| `audit/CMakeLists.txt` | 顶层构建链 `M5Deps::cadical`；独立构建用 `AE_M5_DEPS_PREFIX` 定位 vendored `.a` |
| `cpp/src/zstd_io.cpp` | 新增：libzstd 流式压缩/解压，参数（level 3、XXH64 checksum、contentSize、pledged src size）与 `zstd` CLI 一致 |

`cpp/CMakeLists.txt`：`affinity_engine` 追加 `PRIVATE M5Deps::cadical M5Deps::zstd`。

### 3.2 对拍结果（关键）

用**生产** helper `m5deps::run_cadical_inproc` 对比 `/usr/bin/cadical` 2.1.3 CLI，逐字节
比对 `proof.lrat`：

| 实例 | CLI rc | API rc | proof.lrat |
|---|---|---|---|
| xor7（非平凡 UNSAT） | 20 | 20 | 逐字节一致 |
| trivial | 20 | 20 | 逐字节一致 |
| php(4,3) / php(5,4) / php(6,5)（鸽笼 UNSAT，347–9615B） | 20 | 20 | 逐字节一致 |
| sat（SAT） | 10 | 10 | 逐字节一致（`conclude` 前后均一致） |
| php(6,5) `-c 50`（触发冲突上限，部分 proof 3561B） | 0 | 0 | 逐字节一致 |

真实流水线（用 `affinity-run run_search.py` 跑 certified 搜索，产出 `proof.lrat.zst`）：
对同一 `mismatch.cnf` 再跑 CLI 比对：

| 用例 | proof 数 | 结果 |
|---|---|---|
| `simple-1x1.aig`（1x1，simple） | 1 | 逐字节一致 |
| `radix4-4x3-swapped.aig`（4x3，radix4） | 3 | 逐字节一致 |

SAT 查询的 `solver.log` 模型：3/3 与 CLI 的 `v` 行集合一致。

`solver.log` 差异（**已知、如实记录**）：in-process 版保留库自身的解析消息 +
我们的 `s`/`v` 结果/见证行（5 行），而 CLI 版含 App 外壳的 banner/分节/统计/资源
（94 行）。App 外壳由 CLI 的 `App`（`friend`）打印，公共 API 无法复现；除模型 `v` 行与
结果行外无功能依赖（测试均排除 `solver.log`，`tests/test_word_naming.py:5` 明确）。
这是本阶段唯一未完全对齐的产物。

### 3.3 验证

| 项 | 结果 |
|---|---|
| `cmake --build build -j1` | OK，0 warning |
| `ctest` | **10/10** |
| 回归（cpp，l2,l3） | **25/25** |
| 候选差分 | 与基线逐字一致 |
| g3 共存门 | 2/2 OK |
| 审计器独立性 | `nm -C audit/build/ae-audit \| grep affinity_engine` → 0（in-process helper 为中性命名空间的头，无引擎符号） |

---

## 4. 阶段 4 —— 自包含 `.so`

新增 `affinity_engine_shared`（SHARED，`OUTPUT_NAME`/`EXPORT_NAME` 均为 `affinity_engine`），
由同一源码集构建，把阶段 2 的静态 PIC 依赖直接链进 `.so`：

- `CXX_VISIBILITY_PRESET hidden` + `VISIBILITY_INLINES_HIDDEN`；
- `-Wl,--no-undefined -Wl,--exclude-libs,ALL`；
- 公共 API 经新增 `affinity_engine/export.hpp` 的 `AE_API`（`visibility("default")`）导出；
  内部 `detail/` 符号保持隐藏。

SDK 改为只发 `libaffinity_engine.so`（不再发 vendored 静态库、不再需要 numeric sysroot）；
`AffinityEngineConfig.cmake` 只 include Targets。

### 4.1 产物 `NEEDED`（`objdump -p build/cpp/libaffinity_engine.so`）

```
NEEDED  libstdc++.so.6
NEEDED  libm.so.6
NEEDED  libgcc_s.so.1
NEEDED  libc.so.6
NEEDED  ld-linux-x86-64.so.2
SONAME  libaffinity_engine.so
```

除 `ld-linux-x86-64.so.2`（动态装载器）外，正好是 `libc/libstdc++/libm/libgcc_s`。
`ld-linux` 作为 NEEDED 项由 glibc 工具链产生，属基础系统运行时，非第三方依赖。
文件 11 686 848 B；GMP/HiGHS/CaDiCaL/zstd 被吸收并以 `--exclude-libs,ALL` 隐藏。

### 4.2 导出动态符号（仅公共 API）

`nm -D --defined-only` 仅 10 个唯一 `affinity_engine::` 符号：`Engine::{Engine,~Engine,
Engine&&,operator=,search,emit_proof,prove_unaudited}` 与 `to_string(Stage/Model/CertMode)`。
vendored 符号（gmp/highs/cadical/zstd）导出数为 **0**。

顺带地，链 vendored 静态依赖的 CLI 工具（`ae-discover`/`affinity-run` 等）`NEEDED` 同样只剩
`libstdc++/libm/libgcc_s/libc/ld-linux`。

### 4.3 验证

| 项 | 命令 | 结果 |
|---|---|---|
| CTest | `ctest --test-dir build -j1` | **10/10**（含改链共享库的 `engine_contract_p5`） |
| 公共 API 测试 | `python3 -m unittest tests.schema.test_cpp_engine_p5` | **7 OK**（`affinity-engine-consumer` 链 `.so`） |
| g3 安装消费门 | `AE_G3_COEXIST=1 python3 -m unittest tests.test_g3_coexist` | **2/2 OK**（消费工程对已装 SDK 构建、运行） |
| 回归（代表性子集） | `tests/regression.py --fast --layers l2,l3 --backend cpp` | **25/25** |

`affinity-engine-consumer` 的 RUNPATH 指向 `.so` 构建目录（CMake 自动），运行正常。

---

## 5. blocker / 未完成项（如实记录）

1. **gmplib.org 不可达**：主 URL `https://gmplib.org/download/gmp/gmp-6.3.0.tar.xz` 从验证
   主机不可达；改用等价 GNU 镜像 `https://ftp.gnu.org/gnu/gmp/gmp-6.3.0.tar.xz`。已提交的
   tarball 与其 SHA-256 为事实来源（URL 仅作溯源），`gmp/source.json` 同时记录主 URL 与镜像。
2. **GMP 6.3.0 configure vs GCC 15**：GCC 15 默认 C23（`g()` 视作 `g(void)`），GMP 6.3.0 的
   `configure` 可靠性探针因此编译失败（`long long reliability test 1`）。构建固定
   `CFLAGS=-std=gnu17`（及 `CXXFLAGS=-std=gnu++17`）。已写入 `deps/CMakeLists.txt`。
3. **`solver.log` 未完全对齐**：见 §3.2——App 外壳（banner/分节/统计/资源）无法经公共 API
   复现，in-process 版缺少这些行；`v` 模型行与 `s` 结果行一致，且无功能依赖。
4. **CaDiCaL miter 为 `#if 0` 旁路**：`audit/src/audit.cpp` 的 raw↔spec 独立校验当前被上层
   `#if 0` 旁路（D2/D5 已记录）。in-process 改写已编译并按 `AE_AUDIT_INPROC_CADICAL` 链入
   vendored CaDiCaL；因调用点被旁路，该路径未在运行中被触发（`nm` 中无 CaDiCaL 符号），属预期。
5. **`scripts/fetch_m5_deps.sh` 与 `AFFINITY_ENGINE_NUMERIC_SYSROOT` 已废弃**：numeric sysroot
   不再被引用；脚本保留未删（仅供历史/开发参考）。
6. **环境**：本轮无需重建 `/tmp/opencode/m5deps/root`——阶段 1 后 HiGHS/LAPACKE/OpenBLAS 的
   sysroot 依赖已在阶段 2/4 被 vendored / 静态吸收取代。Lean/`PAC_SAT_LEAN_DIR` 未参与本轮
   验证，l3 审计层沿用既有基线，未在本环境重建 Lean foundation。
