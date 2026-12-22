# M5 修复线 C 状态：HEAD 候选锁定与门控闭合

对应 [独立对抗式审计报告](M5-audit-report.md) §9.3、§9.4、§9.5（word 例与 E 负例）。

- **分支**：`guangchenli/m5-fix-lock`（本工作树）。
- **候选 HEAD**：`95630f2936b95ffda2d2cd3e139675d0c3fc0f11`（`95630f2`，Merge `guangchenli/m5-p6`，含 P4c）。
- **CPU 约束**：单核 `--jobs 1 --cpus 1`，`AFFINITY_ENGINE_CPUS` 未设或 `=1`，未 `taskset`；与本机另一并行工作树（`m5-fix-build`）共享同一个 CPU cgroup。
- **工具链**：Python 3.14.4、Lean 4.31.0（`68218e8`）、CaDiCaL 2.1.3、g++ 15.2.0、CMake 4.2.3、Clang 21.1.8。
- **PacSat 复用**：`toolchain/.lake` 以符号链接指向同版本已构建缓存
  `/home/phil/development/affinity_engine/toolchain/.lake`（G0 允许复用同版本 PacSat；
  与 P6 候选一致，`.lake/` 已 `.gitignore`，不入库）。本环境无网络、bundled `toolchain/.lake` 从未构建。

所有命令、退出码与证据日志逐条列于下文；原件归档在 [`docs/M5-fix-lock/logs/`](M5-fix-lock/logs/)
与 [`docs/M5-fix-lock/candidate-lock.json`](M5-fix-lock/candidate-lock.json)。

## 1. §9.3　对 HEAD 重新生成候选锁定

既有 P6 锁定（`docs/M5-P6-audit-ready/candidate-lock.json`）锁定的是 `39ba356`+P6delta，
不含 P4c 的合并候选 `95630f2`；P4c 向静态库加入 `cpp/src/emit_math.cpp` 并改动 `ae-emit`，
故这两个产物哈希必然变化。本节按 HEAD 全部重算，新锁定见
`docs/M5-fix-lock/candidate-lock.json`。

### 1.1 构建（G0，逐条命令/退出码）

| # | 命令 | 退出码 | 证据日志 | 说明 |
| --- | --- | --- | --- | --- |
| 1 | `(cd "$PAC_SAT_LEAN_DIR" && lake build)` | 0 | `logs/g0_lake_build.log` | Build completed (1561 jobs)，复用同版本 PacSat |
| 2 | `bash scripts/build_affine.sh` | 0 | `logs/g0_build_affine.log` | 产出顶层 `affine-extract` |
| 3 | `bash scripts/build_foundation.sh` | 0 | `logs/g0_build_foundation.log` | 22 个 foundation olean |
| 4 | `bash scripts/build_foundation.sh --check` | 0 | `logs/g0_build_foundation_check.log` | foundation ready |
| 5 | `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON -DAFFINITY_ENGINE_BUILD_AUDIT=ON && cmake --build build -j1` | 0 | `logs/g0_cmake_build.log` | 库/工具/audit/测试 |
| 6 | `(cd build && ctest --output-on-failure)` | 0 | `logs/g0_ctest.log` | **8/8** |

### 1.2 产物 SHA-256（重建于 HEAD，实测）

```
a066bd2ba074bd384a7064cbda586e491fe573691217f70766398390f244c61c  build/cpp/libaffinity_engine.a
da903b3c692466349a33ec517c9acfc8ad3779587d8da150ae9f3816eff1ad62  build/cpp/ae-emit
3d1b91feecc4eb75c8d1ad1b1488f56c6ffd7e51809c5a7ca01e295ceb287aa5  build/cpp/ae-carry
cf8f0047784bf78bf670422cfe6a22fce483fbbbb522562847562097793f0d81  build/cpp/affinity-extract
2363a48561aa065fff3430f353f2bed03bfb5f7b97953f532e80c483683441cc  build/cpp/affinity-engine-consumer
45d46dfa3f558c9cccf7ea631fa3591b2110c4e589c6e8e46bc4c93253ca4221  build/audit/ae-audit
51c3d12441c9bef2ec9430490efd0d82f3720d0d2f098490f0b4e84d5b925077  affine-extract
```

与审计 §1 的「候选 HEAD 实测」一致：`libaffinity_engine.a`、`ae-emit` 因 P4c 改变；
`ae-carry` / `ae-audit` / consumer / `affinity-extract` / 顶层 `affine-extract` 守值。

### 1.3 两个安装包（`--component sdk` / `--component audit`）

命令（`logs/g0_install.log`，退出码 0）：

```bash
cmake --install build --prefix $P/sdk   --component sdk
cmake --install build --prefix $P/audit --component audit
tar czf $P/sdk.tar.gz   -C $P/sdk   .
tar czf $P/audit.tar.gz -C $P/audit .
```

```
0387d05446ee48dafc095b2990f62b32f392280044c0055eda336cc36de5e954  sdk.tar.gz
22e7ea929b83284a5c9b5463bb01089488f0cb7210fd31acde5147e615205957  audit.tar.gz
```

内容与 P6 `sdk_contents` / `audit_contents` 一致（SDK：`lib/libaffinity_engine.a`、
`include/affinity_engine/*.hpp`、`lib/cmake/AffinityEngine/*`、`bin/affinity-extract`；
audit：`bin/ae-audit`、`share/affinity_engine/audit/{statement-schema.json,axiom-policy.json,
lean-foundation/,toolchain/}`，共 74 个条目）。`sdk.tar.gz` 由 835 KB 增至 1.14 MB，来自
`libaffinity_engine.a` 增大（P4c `emit_math.cpp`）。

### 1.4 `frozen_inputs.json`

```bash
python3 scripts/freeze_inputs.py --check   # exit 0
```

实测 `source_sha=95630f2936b95ffda2d2cd3e139675d0c3fc0f11`、`branch=guangchenli/m5-fix-lock`、
`foundation_built=true`、`pacsat_built=true`、F2 **27/27**、catalog SHA-256
`e56e0946…c4580e`（脚本已随 `--check` 重写 `tests/frozen_inputs.json`）。日志 `logs/g2_freeze_f2.log`。

### 1.5 测试计数（`logs/g0_main.log` 等）

| 套件 | 命令 | 退出码 | 结果 |
| --- | --- | --- | --- |
| 主套件 | `python3 -m unittest discover -s tests -v` | 0 | **Ran 586，OK（skipped 42）**，2458.179 s |
| 差分 | `python3 -m unittest discover -s tests/differential -v` | 0 | **Ran 17，OK**，2.528 s |
| F2 回放 | `AE_F2_REPLAY=1 python3 -m unittest discover -s tests/schema -v` | 0 | **Ran 160，OK（skipped 2）**，631.063 s |

计数说明：P6 锁定记 575，HEAD 因 P4c 新增 8 个 Lean 测试与本节新增 1 个 E 负例测试
（`tests/test_e_negative_augmented_literal.py`）升至 586。F2 回放首跑得到
`FAILED (failures=1)`，唯一失败是
`test_f2_bindings.ConditionalResumeIdentityTest.test_genuine_certified_conditional_resume_is_audited`：
该测试在 resume 阶段硬编码 `PAC_SAT_LEAN_DIR=REPO/toolchain`，而 bundled `toolchain/.lake`
未构建（本环境以外部缓存复用），`run_with_lean.py` 报「build the bundled toolchain first」。
补上 P6 式的 `toolchain/.lake` 符号链接后单跑该例 exit 0（119.235 s），全量 F2 回放重跑
`Ran 160，OK（skipped 2）`。首跑日志 `logs/g0_schema_f2_replay.log`，修复后
`logs/g0_schema_f2_replay_symlinked.log`。这是环境/复用方式问题，非产品缺陷。

## 2. §9.4　运行并归档 G0 必测门

| 门 | 命令 | 退出码 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| `AE_BRIDGE_RUN` | `AE_BRIDGE_RUN=$P/bridge-run python3 -m unittest tests.schema.test_cpp_emit.GuardBridgeAuditTest -v` | 0 | **2 OK**，47.592 s | `logs/g0_bridge_run_test.log` |
| `AE_BRIDGE_NAMING` | `AE_BRIDGE_NAMING=1 python3 -m unittest tests.test_word_bridge_naming -v` | 0 | **1 OK**，986.646 s | `logs/g0_bridge_naming.log` |
| 完整 `AE_WORD_E2E` | 逐方法 `AE_WORD_E2E=1 python3 -m unittest tests.test_word_end_to_end.<m> -v` | 0 | **7/7 OK** | `logs/g0_word_e2e.log` |

### 2.1 bridge 完整 run（`AE_BRIDGE_RUN` 的输入，同时是 P4.8 bridge 参考）

```bash
python3 search/run_with_lean.py examples/unsigned_mult_partial_out/radix8-area-high.aig \
  --a-width 32 --b-width 32 --product-bit 63 --output-index 0 --model auto \
  --module-prefix Bit0 --solver /usr/bin/cadical --affine-extractor $PWD/affine-extract \
  --out $P/bridge-run --jobs 1 --cpus 1
```

实测 `status.json`：`external_terminal=screened`、`lean_end_to_end=audited`；
`lean-audit/index.json`：`independently_audited=true`、`blocked={}`、118 个产物全 `pass`；
endpoint 共 6 次尝试，`try5-54-63` 命中 `screened`（其余 `unclosed`）。证据：
`logs/g0_bridge_run.log`；`status.json` sha256 `a4d3a16d…662e`，`lean-audit/index.json`
sha256 `ee6fb14e…f59f8`，`search/endpoint/index.json` sha256 `ef59b35c…ea2d`。

### 2.2 完整 `AE_WORD_E2E`（单次套件超预算，故按方法逐跑）

单核下整包 `python3 -m unittest tests.test_word_end_to_end -v` 会超出单核窗口
（P6 `unclosed.md` 记录 >70 min 未跑完）。本节改为**同一套件按测试方法逐个运行**并全部闭合：

| 方法 | 退出码 | 墙钟 |
| --- | --- | --- |
| `test_unsigned_whole_word` | 0 | 168.968 s |
| `test_mac_words_narrow_equal_wide_c` | 0 | 703.742 s |
| `test_acc_next_whole_word` | 0 | 648.354 s |
| `test_partial_map_is_a_conjunction` | 0 | 183.553 s |
| `test_signed_whole_words_and_mac` | 0 | 1897.646 s |
| `test_signed_partial_is_a_conjunction` | 0 | 210.481 s |
| `test_wrong_result_bit_mapping_blocks_the_aggregate` | 0 | 28.311 s |

合计约 64 分钟 / 7 方法。每个方法的单元测试摘要均为 `Ran 1 test … OK`（`logs/g0_word_e2e.log`）。
这等价于完整 `AE_WORD_E2E` 的全部子例均通过。

## 3. §9.5　P4.8 cross-replay 的 word 例

工作树 HEAD 的 `cpp/tools/ae_emit.cpp` 子命令为 `screen / leaf-name / route /
screened-lrat / weighted-chain / terminal-bound / frontier-bound / edge-composition /
edge-bound / direct-chain / guard-selectors / row-aliases / booth-math / math-join /
cofactor-transfer / cofactor-top / prepare-lean / prepare-lean-assumed / guard-bridge`：
**没有 `word-aggregate`，也没有 C++ `run_word` 驱动**（即 4.6 `emit_word_aggregate` / 4.7
`run_word` 的移植在当前 base 仍缺）。因此 `word-u-2x2-c3-order` 在 `--all` 报告中记
**deferred（`blocked_by=4.6 emit_word_aggregate / 4.7 run_word (P2 search front end)`）**，
不伪造 Python/C++ 交叉结果。Python 侧 `search/emit_word_aggregate.py`、`search/run_word.py`
存在并被整字端到端流程使用（见 §2.2），但 P4.8 要求的 C++ 一次生成全套源码无法完成。

`word-u-2x2-c3-order` 的 AIG/spec 例件齐全（`examples/word/word-u-2x2-c3-order.{aig,spec.json}`），
只是缺 C++ 生产者。其余四个命名例全部跑通（见 §4）。

## 4. 附带修复：P4.8 cross-replay harness（闭合审计 §5 bridge 崩溃）

审计 §5 复现的 bridge 崩溃根因是 `scripts/m5_p4_cross_replay.py` 的两处路径缺陷；
本节按 `prepare_lean.py` 的真实约定修正，并新增「复用已完成参考运行」入口：

1. `rows_manifest` 由 `reference/arithmetic-rows.json` 改为 `base/arithmetic-rows.json`
   （带前缀时该文件在 `proof-source/Bit0/`，见 `prepare_lean.py:103`）。
2. `ae-emit row-aliases` 的输出根改为**不带前缀**的 `out/rows`（`emit_row_aliases.py`
   自身套用前缀），而 `booth-math` / `math-join` 仍用已带前缀的 `rows/Bit0`——与
   `prepare_lean.py:142/158/161` 一致。
3. `run_reference` 在参考运行已完成（`lean-audit/index.json` 且 `proof-source/` 存在）时
   直接复用（`resolve()` 归一化符号链接路径），使 bridge 参考可复用而非再跑一次单核 55 min 级搜索。

修正后 `python3 scripts/m5_p4_cross_replay.py --all --out $P/p4-xreplay`（exit 0）：

| 例 | ported | python_audited | cpp_first_divergence | cpp_chain_matches_reference | cpp_chain_audited |
| --- | --- | --- | --- | --- | --- |
| `irr-simple-1x1-b0` | true | true | null | true | true |
| `fixed-simple-4x3-a0-b5` | true | true | null | true | true |
| `bridge-radix8-area-high-b63` | true | true | **null** | **true** | **true** |
| `m4-signed-assumed-2x2-c2` | true | true | null | true | true |
| `word-u-2x2-c3-order` | false | — | — | — | deferred（§3） |

证据：`logs/g2_cross_replay_all.log`、`logs/g2_cross_replay_report.json`。即 bridge 例在
HEAD 交付脚本下**不再崩溃**，`cpp_first_divergence=null`，与审计 §5 C 的
「C++ bridge 生成本身字节保真」一致。

## 5. §9.5　E 负例（翻转影响结果的 literal）

M5 计划 P2 交付要求：在 `frontier_augmented` 选出的有效信号上翻转一个影响结果的 literal，
保留原证据，确认重认证拒绝，未改样本通过。新增可回归测试
`tests/test_e_negative_augmented_literal.py`（默认运行，已入主套件，见 §1.5 的 586 计数）。

```bash
python3 -m unittest -v tests.test_e_negative_augmented_literal   # exit 0, Ran 1, 0.007 s
```

测试构造一个**真实的小型增强图**（一个原始前缀门 `g=a&b` 与一个追加信号门 `h=g&c`，故
`h>>1 > n_orig`，正是 `search/fit_sparse_carry_ranked.py:69` 的 `frontier_augmented` 白名单
判据），并用生产函数 `certify_sparse_carry.dimacs` 重建失配 CNF（`level=a&(b&c)` 与 `h` 函数等、
结构不同，使 `root=h XOR level` 恒假且真正依赖增强信号），再以 CaDiCaL `--lrat` 取得证据：

- **未改样本通过**：`screen_rup.check(cnf, proof)` 为真（重认证接受）；
- **翻转影响结果**：把该增强信号的定义 literal 由 `c` 改为 `c^1`，命题由 UNSAT 变 SAT
  （`cadical` 退出 10），结论改变；
- **保留原证据、重认证拒绝**：对翻转后的图重建 CNF、沿用**同一份** `proof`，
  `screen_rup.check` 为假。

`screen_rup.py` 即 `carry_edges.run_solver` 与 `check_terminal.py` 使用的正提示 RUP 重认证器，
故该测试钉住「重认证与增强图逐字绑定」这一性质。审计 §7「E 负例缺失」由此闭合。

## 6. 证据归档

| 文件 | 内容 |
| --- | --- |
| `docs/M5-fix-lock/candidate-lock.json` | HEAD 产物/安装包哈希、frozen 对齐、测试与门控计数 |
| `docs/M5-fix-lock/logs/g0_lake_build.log` … `g0_ctest.log` | G0 构建/CTest 原件 |
| `docs/M5-fix-lock/logs/g0_main.log`、`g0_differential.log` | 主套件/差分原件 |
| `docs/M5-fix-lock/logs/g0_schema_f2_replay.log`、`..._symlinked.log` | F2 回放首跑与修复后 |
| `docs/M5-fix-lock/logs/g0_bridge_run.log`、`g0_bridge_run_test.log`、`g0_bridge_naming.log` | bridge 完整 run 与三门 |
| `docs/M5-fix-lock/logs/g0_word_e2e.log` | 完整整字端到端逐方法 |
| `docs/M5-fix-lock/logs/g2_cross_replay_*.log`、`g2_cross_replay_report.json` | P4.8 交叉重放 |
| `docs/M5-fix-lock/logs/g2_freeze_f2.log` | F2 冻结核对 |

各源日志原件同时留在 `/tmp/opencode/m5fixlock/logs/`（供审计逐字节核验）。

## 7. 未闭合 / 超预算与最小复现

- **4.6 `emit_word_aggregate` / 4.7 `run_word` 的 C++ 移植仍缺**（P4.8 word 例 deferred，见 §3）。
  最小复现：`build/cpp/ae-emit word-aggregate` → `unknown subcommand`；`--all` 报告中
  `word-u-2x2-c3-order` 记 deferred。
- **完整 `AE_WORD_E2E` 单次调用超单核窗口**：P6 记 >70 min；本节按方法逐跑，最慢单方法
  `test_signed_whole_words_and_mac` 1897.646 s。预算建议：整字套件 ≥ 约 64 min（单核）。
- **`ae-audit` B3 错签 / 命题绑定、Clang sanitizer/fuzz 构建失败**：属审计 §9.1、§9.2、§9.6，
  不在本修复线 C（HEAD 锁定与门控闭合）范围，见相应修复线。
- **G1 全量 339×2** 按维护者决定跳过（`docs/M5-plan.md` §8），不在本线。

## 8. 结论

本修复线 C 在 HEAD `95630f2` 上完成：候选锁定/冻结/产物与安装包哈希/测试计数全部按 HEAD
重算并归档（§1）；G0 必测门 `AE_BRIDGE_NAMING`、`AE_BRIDGE_RUN` 与完整 `AE_WORD_E2E`
（逐方法）全部运行并归档（§2）；P4.8 交叉重放四例闭合、bridge 崩溃修复、word 例如实 deferred（§3、§4）；
E 负例实现并纳入回归（§5）。**本文件不给出 SIGNABLE 结论**——最终判定由独立审计者依
全范围对抗式审计作出。
