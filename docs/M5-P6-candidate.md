# M5 P6 候选发布与复审准备

本文件是 [M5 计划](M5-plan.md) **P6（候选发布与复审）** 的签收材料，分支
`guangchenli/m5-p6`。按计划 §8 维护者决定（2026-12-21）：**开发阶段跳过 G1 的
339×2 后端全量重测量**；G0 构建测试、G2 证明/契约、G3 候选自检照常执行。**最终
对抗式审计由独立审计者执行，不在本文件范围**，故此处不给出 SIGNABLE 结论。

CPU 约束：本 worktree 固定单核（`cpu.max=1`），全程 `--jobs 1 --cpus 1`，
`AFFINITY_ENGINE_CPUS` 未设或 =1，未 `taskset`。

供独立审计者使用的完整包在 **[`docs/M5-P6-audit-ready/`](M5-P6-audit-ready/)**：
`candidate-lock.json`（哈希锁定）、`results.json`（逐条命令/退出码）、
`rejection-matrix.md`（B1/B2/B3/算术 命令+证据）、`diff-disposal.md`（差异处置）、
`resource-report.md`（资源报告）、`unclosed.md`（未闭合例与预算）、`reproduce.sh`
（复现脚本）。

## 1. 候选锁定

| 项 | 值 |
| --- | --- |
| 分支 | `guangchenli/m5-p6` |
| 基线 commit | `39ba356e965922ee274a31634dfdd309afd6a123`（`39ba356`，Merge `guangchenli/m5-p5`） |
| 工作树 | 干净（仅 `.lake/` 符号链接，已排除；`build*/` 已忽略） |
| catalog SHA-256 | `e56e0946048757a919466f512ed84583397c921907122eff5b72808629c4580e`（与 M5 计划 §1 启动核对值一致） |
| F2 | 27/27 一致（`python3 scripts/freeze_inputs.py --check` → exit 0） |

构建产物 SHA-256（完整表见 `candidate-lock.json`）：

```
7840e745cfed9edc063874f29e123490ca3797ff7c338d317a0d2b9898af4b53  build/cpp/libaffinity_engine.a
4d72092aea93ddffdd947e32944127b3118c7a3d450cb1b916ffffa4f26ba683  build/cpp/ae-emit
3d1b91feecc4eb75c8d1ad1b1488f56c6ffd7e51809c5a7ca01e295ceb287aa5  build/cpp/ae-carry
45d46dfa3f558c9cccf7ea631fa3591b2110c4e589c6e8e46bc4c93253ca4221  build/audit/ae-audit
2363a48561aa065fff3430f353f2bed03bfb5f7b97953f532e80c483683441cc  build/cpp/affinity-engine-consumer
```

两个安装包（`--component sdk` / `--component audit`，tar.gz）：

```
b855eb9de7efa914fe858ad35bf289d856179a852a32ccec2d7f9d7eacce42db  sdk.tar.gz
0cec1e1f368ca7e01fec2245c1005281c18be44d00bf4f016fb78b8f95b02574  audit.tar.gz
```

工具链/运行器（对齐 `tests/frozen_inputs.json`，该文件已按候选刷新 `source_sha`
与 `foundation_built/pacsat_built=true`）：Python 3.14.4、Lean 4.31.0
（`68218e8`）、CaDiCaL 2.1.3、g++ 15.2.0、CMake 4.2.3、Clang 21.1.8（仅自检构建）。

## 2. G0 构建与测试（逐条命令/退出码）

| # | 命令 | 退出码 | 结果 |
| --- | --- | --- | --- |
| 1 | `(cd toolchain && lake build)` | 0 | Build completed (1561 jobs)；复用同版本 PacSat |
| 2 | `bash scripts/build_affine.sh` | 0 | `affine-extract` |
| 3 | `bash scripts/build_foundation.sh` | 0 | 22 个 foundation olean（23 s） |
| 4 | `bash scripts/build_foundation.sh --check` | 0 | foundation ready |
| 5 | `python3 -m unittest discover -s tests -v` | 0 | **575 OK，跳过 42**（M4 参照 547/40，见差异处置） |
| 6 | `python3 -m unittest discover -s tests/differential -v` | 0 | **17 OK** |
| 7 | `AE_F2_REPLAY=1 python3 -m unittest discover -s tests/schema -v` | 0 | **150 OK，跳过 2** |
| 8 | CMake 构建（Release，tests/tools/audit ON）+ `cmake --build build -j1` | 0 | 库/工具/audit/测试 |
| 9 | `(cd build && ctest --output-on-failure)` | 0 | **8/8**（golden×5、`workspace_p5_1`、`engine_contract_p5`、`g3_consumer`） |
| 10 | 安装消费者（`--component sdk`+`audit`；`find_package` 消费者） | 0 | 构建/链接/运行；`ldd` 无动态 `affinity_engine` |

**命名与链接**：`nm -C -g --defined-only libaffinity_engine.a` 项目符号全部带
`affinity_engine` 根命名空间，非该命名空间全局 T/D/B 符号 **0**，无 `main`，无
`aiglean::`。`nm -C ae-audit | grep -c affinity_engine` = **0**（审计端独立）。

跳过原因（主套件）：全部为显式 `AE_*` 开关的 opt-in 认证测试（`AE_WORD_E2E`×7、
`AE_SIGNED_ASSUME`×5、`AE_WORD_FIX_E2E`×3、`AE_M4_W17_E2E`×3、`AE_M4_W10_E2E`×3、
`AE_SIGNED_MAC_AUDIT`×2、`AE_M4_W6_DAG`×2、`AE_M4_W14_E2E`×2、`AE_M4_W12_E2E`×2、
`AE_M4_ROW_AUDIT`×2、`AE_M4_AST_AUDIT`×2、`AE_F2_REPLAY`×2、`AE_BRIDGE_RUN`×2、
`AE_M4_W9_RADIX8`×1、`AE_M4_W5_TERMINAL`×1、`AE_M4_CERT`×1、`AE_BRIDGE_NAMING`×1）。
无「零发现」、无删除覆盖、无新增无说明跳过。上述开关中，除
`AE_BRIDGE_NAMING`/`AE_BRIDGE_RUN`（单核预算，见 `unclosed.md`）外均在本轮分批启用并通过。

## 3. G2 证明与契约

* **F2 27/27**：`scripts/freeze_inputs.py --check` exit 0；16 类契约由
  `tests/schema/validator.py` 逐类校验（schema 套件，含正/反例映射）。
* **B1/B2/B3 必拒矩阵**：`docs/M5-P6-audit-ready/rejection-matrix.md` 逐项给出
  mutation → 期望判定 → 命令/证据。汇总：聚焦模块
  `tests.test_m4_w14_b3b1 test_m4_w16_fixes test_m4_w17_fixes test_m4_w19_fixes
  tests.schema.test_f2_bindings tests.schema.test_artifacts` = **170 OK（跳过 8）**；
  认证 B1 E2E：`AE_M4_W14_E2E`（2/2）、`AE_M4_W17_E2E`（3/3，含换电路拒绝与
  `AE_AGGREGATE_NAMESPACE_SHADOW`）；场景 B/W19：`AE_SIGNED_ASSUME`+`AE_SIGNED_MAC_AUDIT`
  = **39 OK**。
* **P4.8 交叉重放**（`scripts/m5_p4_cross_replay.py`）：`irr-simple-1x1-b0`、
  `fixed-simple-4x3-a0-b5` 两例 `cpp_first_divergence=null`、
  `cpp_chain_matches_reference=true`、`cpp_chain_audited=true`；bridge/4.5/4.6 分支
  按 `docs/M5-P4b-status.md` 记录为 deferred。
* **算术与证据**：`AE_M4_W5_TERMINAL/AE_M4_W6_DAG/AE_M4_W9_RADIX8` = **10 OK**；
  `AE_M4_CERT` = 2 OK；`AE_M4_AST_AUDIT/ROW_AUDIT/W10_E2E/W12_E2E/WORD_FIX_E2E`
  = **40 OK**。

## 4. G3 候选自检

* **干净消费者故障矩阵**（`cpp/tests/g3_consumer_test.cpp`，CTest `g3_consumer`）：
  并发会话（4 线程恰一胜、败者不删胜者文件）、同进程重复调用（摘要稳定）、取消
  （`Stage::Cancelled`、无 run 目录）、截断（恢复拒绝、复原后通过）；配合 P5.1
  `workspace_p5_1`（独占、恢复、磁盘满、陈旧 index、原子替换、run manifest）与
  `engine_contract_p5`。
* **限时 + 重复（公共 API）**：`tests.schema.test_cpp_engine_p5` = 3/3，含
  `--wall-seconds 0` → `Stage::Timeout` 且**无 `search/stage-manifest.json`**
  成功标记；第二次非恢复 `search` 被拒且不破坏已提交阶段。
* **ASan/UBSan**（Clang 21 + libstdc++ 15）：8/8 CTest 通过，**0** 条 sanitizer 报告。
* **LibFuzzer**：`fuzz_aiger`/`fuzz_json`/`fuzz_dimacs`/`fuzz_lrat` 各 50 000 次运行，
  **0 崩溃 / 0 sanitizer 报告**。所有异常均被解析器按预期拒绝。

## 5. 差异处置、资源与未闭合

* 差异处置：`docs/M5-P6-audit-ready/diff-disposal.md`。要点：测试数 547→575、
  F2 回放 122→150 均为追加；新增 2 个跳过来自 P4/P5 opt-in 认证测试；唯一的测试行为
  修正是 `test_mac_words_narrow_equal_wide_c` 显式 `--model simple`（与冻结 catalog
  一致，W17 统一模型约束），修复后单跑通过。库行为无变化（`search_edges.cpp`
  仅值保持的显式转换）。
* 资源报告：`docs/M5-P6-audit-ready/resource-report.md`（逐套件墙钟、fuzzer 峰值
  RSS、磁盘）。
* 未闭合例与预算：`docs/M5-P6-audit-ready/unclosed.md`。

## 6. 明确标注：G1 已跳过

**G1（冻结与双表，339×2 后端全量）按维护者决定 §8 跳过**，本文件不产出 full-L2
搜索表与 L3 审计表。`radix4-area-high:po0` 维持已登记 `fail`（不阻塞）。不以此
文件替代独立全量重测量或独立对抗式审计。

## 7. 复现

```bash
bash docs/M5-P6-audit-ready/reproduce.sh
```

逐条命令、退出码与日志文件见 `docs/M5-P6-audit-ready/results.json`。
