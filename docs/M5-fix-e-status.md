# M5 修复线 E：构建 / 数值边界 / bridge 成功标志 状态

本文件记录对 `docs/M5-reaudit-report.md` 的修复线 E（构建、数值边界、bridge 报告）三项
要求的修复、复现与验证证据。依据报告 §3、§4、§5、§6 与 `docs/M5-reaudit-fixes.patch`
（SHA-256 `3086529f3939c541b5888324407a3956cc175e10e1cd3145548f07c1a1abb536`，与报告 §6
所记一致）。

- **分支/工作树**：`guangchenli/m5-fix-e`，基线 `22c51e2`。
- **提交**：`210c195`（产品改动 6 文件）。
- **环境**：单核（`nproc=1`）；所有命令 `-j1` / `--jobs 1 --cpus 1`，`AFFINITY_ENGINE_CPUS=1`，
  **未使用 `taskset`**。Clang 21.1.8、GCC 15.2.0、Lean `v4.31.0`。
- **Lean 缓存**：本工作树无同版本 PacSat 构建，复用同版本缓存
  `PAC_SAT_LEAN_DIR=/home/phil/ae-r10-toolchain`（`lean-toolchain=v4.31.0`）；并在本工作树
  重建 foundation（`bash scripts/build_foundation.sh` → 23 模块，exit 0；`*.olean` 被
  `.gitignore` 忽略）。
- **证据根**：`/tmp/opencode/m5fixe/`。

---

## 1. 结论

| 任务 | 结论 |
| --- | --- |
| 1) 按本线文件应用补丁 + 复现 3 处 UBSan | 完成：补丁前 3 处 UBSan 精确复现，补丁后 0 诊断 |
| 2) 默认开 audit 的 Clang Debug + sanitizer + fuzz 构建；CTest；32 例边界重放；4×5 万 fuzz | 完成：构建 exit 0、CTest 12/12、32 例 0 诊断、4 目标各 5 万轮 exit 0 |
| 3) bridge 成功标志 + 全模块编译清单 | 完成：编译失败非零返回；137 个生成模块全部在已编译清单内，含 FreshRow0–10 与 InputSpec |

所有进程限在同一逻辑核，`AFFINITY_ENGINE_CPUS=1`，未 `taskset`。

---

## 2. 补丁应用（本线文件）

按本线范围（audit 一文件钩子 `audit/src/support.hpp`，其余见 §5 说明）：

```bash
git apply --include=cpp/src/aig.cpp --include=cpp/src/emit.cpp \
          --include=cpp/tests/golden_diff.cpp --include=tests/schema/test_cpp_emit.py \
          --include=scripts/m5_p4_cross_replay.py docs/M5-reaudit-fixes.patch
git apply --include=audit/src/support.hpp docs/M5-reaudit-fixes.patch
```

`git apply --check` 两组均 exit 0；应用后工作树仅改动上述文件（`git status` 干净，仅 6 处
`M`）。`audit/src/audit.cpp` 与 `tests/schema/test_cpp_audit.py` 属修复线 D，未在本线应用。

---

## 3. 三处 UBSan：逐项复现与修复

为给出「补丁前」证据，从 `22c51e2` 签出一个临时 worktree `/tmp/opencode/m5fixe/pre`，以同一
Clang sanitizer 配置构建 `fuzz_aiger` / `fuzz_dimacs` / `fuzz_lrat` / `fuzz_json`
（`build-pre`），再以工作树构建的同一批二进制（`build-clang-all`）作「补丁后」对照。用同一
批文件重放（脚本 `/tmp/opencode/m5fixe/replay.py`）。

| 缺陷 | 触发输入 | 补丁前 | 补丁后 |
| --- | --- | --- | --- |
| AIGER 零门溢出 | `aig 9223372036854775807 9223372036854775807 0 0 0` | **exit 77**：`aig.cpp:65:26 signed integer overflow: 9223372036854775807 + 1` | exit 0 |
| DIMACS literal 取负 | `p cnf 1 1\n-9223372036854775808 0` | **exit 77**：`emit.cpp:342:54 negation of -9223372036854775808 cannot be represented` | exit 0 |
| LRAT 单位冲突取负 | 证明 `2 -9223372036854775808 0 1 0`（CNF `p cnf 1 1\n1 0`） | **exit 77**：`emit.cpp:293:45 negation of -9223372036854775808 cannot be represented` | exit 0 |

三处诊断与报告 §4 表逐字一致（行号、类型、数值均对齐）。

- AIGER：新守卫 `if (M < n || M >= (std::numeric_limits<Lit>::max() >> 1)) fail(...)` 在
  进入 `for (long long i = n + 1; i <= M; ++i)`（`aig.cpp:70`）前拒绝溢出头。另用报告中的
  第二个头 `aig 0 9223372036854775807 0 0 1` 复现补丁前 `aig.cpp:39:26` 的 `n + a` 溢出，
  补丁后 exit 0。
- DIMACS：`std::labs(n) > maxvar` 改为 `n < -maxvar || n > maxvar`，避免对 `LONG_MIN` 取
  绝对值。
- LRAT：在候选子句入 `db` 前拒绝 `std::numeric_limits<long>::min()`，使每个入库 literal
  都有可表示的取负，`units_conflict`（`emit.cpp:294`）不再溢出。

证据：`/tmp/opencode/m5fixe/work-pre/`、`work-post/`，以及 `replay.py` 两次输出
（补丁前 `cases=32 not_clean=3`，补丁后 `cases=32 not_clean=0`）。

---

## 4. 补丁后构建、CTest、边界重放与 fuzz

### 4.1 默认开 audit 的 Clang Debug + sanitizer + fuzz（单配置全开）

按报告 §6「Clang Debug 同开 audit、tests、tools、sanitizer、fuzz」构建：一次运行同时开启
`AFFINITY_ENGINE_BUILD_AUDIT`（默认 ON）、`TESTS`、`TOOLS`、`SANITIZE`、`FUZZ`。

```bash
cmake -S . -B /tmp/opencode/m5fixe/build-clang-all -DCMAKE_BUILD_TYPE=Debug \
      -DCMAKE_CXX_COMPILER=clang++ -DCMAKE_C_COMPILER=clang \
      -DCMAKE_CXX_FLAGS="--gcc-install-dir=/usr/lib/gcc/x86_64-linux-gnu/15" \
      -DAFFINITY_ENGINE_SANITIZE=ON -DAFFINITY_ENGINE_BUILD_TESTS=ON \
      -DAFFINITY_ENGINE_BUILD_TOOLS=ON -DAFFINITY_ENGINE_BUILD_FUZZ=ON \
      -DAFFINITY_ENGINE_BUILD_AUDIT=ON
cmake --build /tmp/opencode/m5fixe/build-clang-all -- -j1
```

- configure exit 0；build **exit 0**（含 `ae-audit`，目标 100% Built）。
- CTest（`-j1`，`ASAN_OPTIONS=detect_leaks=1:abort_on_error=1`、
  `UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1`）：**12/12 passed, 0 failed**
  （审计 §4 指出补丁前 `clang -fsyntax-only audit/src/audit.cpp` exit 1，`support.hpp:19`
  `Jv` 递归 pair 未完整；`support.hpp` 将 `Jv` 的默认构造延后到类型完整后定义，此构建得以
  通过——详见 §5 的归属说明）。
- `golden_diff`（含补丁新增的超大 AIGER 头拒绝断言）passed；`golden_aiger` passed。

### 4.2 定向整数边界重放 32 例 0 诊断

`replay.py` 以 8 组边界值（`INT64_MAX`、`INT64_MIN`、`0`、`1`、`-1`、`INT64_MAX-1`、
`INT64_MIN+1`、`UINT32_MAX`）× 4 种格式（AIGER 头、DIMACS CNF、LRAT 证明、JSON）共 **32 例**，
分别在 4 个 sanitizer fuzz 目标上单文件重放：

```
cases=32 not_clean=0        # 全部 exit 0，无 ASan/UBSan 诊断
```

（补丁前同矩阵 `not_clean=3`，即 §3 的三处。）

### 4.3 四个 fuzz 目标各 5 万轮

同批 sanitizer 二进制，种子复制到 `/tmp/opencode/m5fixe/fuzz-corpus/`（避免污染仓库种子）：

```bash
./build-clang-all/cpp/fuzz/fuzz_{aiger,json,dimacs,lrat} fuzz-corpus/<t> \
    -seed=45946 -runs=50000 -max_len=4096
```

| 目标 | 结果 |
| --- | --- |
| fuzz_aiger | Done 50000 runs，exit 0 |
| fuzz_json | Done 50000 runs，exit 0 |
| fuzz_dimacs | Done 50000 runs，exit 0 |
| fuzz_lrat | Done 50000 runs，exit 0 |

四日志无 ASan/UBSan 报错。CTest 运行期间 libFuzzer 写入仓库 `cpp/fuzz/corpus/` 的临时种子已
用 `git clean -fd cpp/fuzz/corpus` 清除，仅保留 4 个已跟踪种子。

### 4.4 本线 Python 回归

- `tests.schema.test_cpp_emit.ScreenDifferentialTest`：**5/5 OK**，含补丁新增
  `test_screen_rejects_unrepresentable_literal_negation`（`LONG_MIN` literal/候选均被拒，
  `ae-emit screen` exit 1）。

---

## 5. bridge 成功标志与全模块编译清单

`scripts/m5_p4_cross_replay.py`（本线文件）修复两点：

1. **编译按源根**：`Bit0` 行子树（`rows/`）按 `rows_root` 搜索根编译、`.olean` 集中输出到
   `md`；主链按 `out`。非行模块不再 `continue` 跳过，缺失时回退到 `out/<name>.lean`。
2. **编译失败必须返回失败**：`compile_one` 在 Lean 非零退出时 `raise RuntimeError`（原实现
   仅 `break` 循环并继续）；`main` 中 `cpp_generate` 抛异常即以非零退出终止。
3. **成功标志覆盖全树**：`cpp_chain_audited` 不再仅凭 `WeightedChain`，改为
   `bool(cpp_audit) and expected <= compiled and 'WeightedChain' in compiled`，其中 `expected`
   为本例生成的每个模块（`rows/…` 归一化）。

以已审计 bridge 参考 `/tmp/opencode/m5fixlock/bridge-run`（`lean-audit/index.json` →
`independently_audited=true`）重跑：

```bash
PAC_SAT_LEAN_DIR=/home/phil/ae-r10-toolchain AE_EMIT=.../build-clang-all/cpp/ae-emit \
AFFINITY_ENGINE_CPUS=1 python3 scripts/m5_p4_cross_replay.py \
    --case bridge-radix8-area-high-b63 --out /tmp/opencode/m5fixe/replay
```

结果（`/tmp/opencode/m5fixe/replay/cross-replay-report.json`）：

```json
{"case": "bridge-radix8-area-high-b63",
 "cpp_first_divergence": null, "cpp_chain_matches_reference": true,
 "cpp_chain_audited": true, "cpp_chain_compiled_modules": [ ... 137 项 ... ]}
```

- 生成 `.lean` = **137** 个，编译清单 = **137** 个，即全部生成模块在清单内
  （报告 §6 的「134 模块」不含 3 个支持模块 `BoothMathSign`/`PartialProductModels`/
  `SignedArithmetic`，本工作树清单计入它们，故 134+3=137）。
- `FreshRow0`–`FreshRow10` 与 `InputSpec` 均在清单内并按源根编译通过。
- 88 个比对项 0 分歧，`cpp_chain_audited=true`。

**编译失败 → 非零返回**的证据：在 foundation 未构建时首跑，`TseitinLast` 缺失导致
`RuntimeError: Lean failed for .../Run_..._lower.lean`，脚本 **exit 1**（补丁前同样场景会
`break` 后仍以 WeightedChain 置 `cpp_chain_audited=true`）。日志
`/tmp/opencode/m5fixe/xrep-bridge2.log`（失败）与 `xrep-bridge4.log`（通过）。

**回归**：`--case irr-simple-1x1-b0 --case fixed-simple-4x3-a0-b5` 两例均
`python_search_and_generation=true`、`cpp_chain_audited=true`、
`cpp_chain_matches_reference=true`、`cpp_first_divergence=null`
（`/tmp/opencode/m5fixe/replay-simple/cross-replay-report.json`）。

另以 `AE_BRIDGE_RUN` 跑 `tests.schema.test_cpp_emit.GuardBridgeAuditTest`：**2/2 OK**。

---

## 6. 归属说明：`audit/src/support.hpp`

任务指定本线仅应用 5 个文件（audit.cpp、test_cpp_audit.py 归修复线 D）。但任务 2 要求
「**默认开 audit** 的 Clang Debug 构建成功」，而补丁前 `clang -fsyntax-only audit/src/audit.cpp`
因 `support.hpp` 的 `Jv` 递归 pair 未完整而 exit 1（报告 §4）。该钩子（把 `Jv` 的默认构造化为
`inline Jv::Jv() = default;` 延后到类型完整后定义）是让默认 audit 配置在 Clang 下编译的必要
构建前置，且与 D 线将应用的 hunk 逐字节相同（合并无冲突）。因此本线一并应用并提交该钩子，否则
「默认开 audit」构建无法成立。

---

## 7. 证据索引（`/tmp/opencode/m5fixe/`）

- `replay.py`：8×4=32 例重放脚本；`work-pre/`、`work-post/`（补丁前/后输入）。
- `build-pre/`、`build-clang-all/`：Clang sanitizer 构建（补丁前临时 worktree / 工作树全开配置）。
- `xrep-bridge2.log`（编译失败 → exit 1）、`xrep-bridge3.log`/`xrep-bridge4.log`（137 模块、
  `cpp_chain_audited=true`）、`replay/cross-replay-report.json`。
- `xrep-simple.log`、`replay-simple/cross-replay-report.json`（两非前缀例回归）。
- `fuzz_{aiger,json,dimacs,lrat}.log`（4×5 万轮）。
- `h1.txt`、`h2.txt`（报告中的两个溢出 AIGER 头）。
