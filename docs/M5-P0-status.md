# M5 P0 状态：冻结输入与可复现实验

本文件记录 [M5 计划](M5-plan.md) **P0（冻结输入和可复现实验）** 的交付与证据。工作树
`guangchenli/m5-p0`，基线为 M4 签收提交 `b82cef4`（含两笔 catalog 对账
`6ee699e`、`4529a95`）。按计划第 8 节维护者决定：**本期不做 339×2 全量重跑、不执行
原始重跑归档**，只实现 P0 的「修改部分」——协议与环境清单、27 条对账表、可按后端和层
分开的运行器、缺证据即失败的严格汇总。

## 0. 交付物

| 交付 | 位置 |
| --- | --- |
| 运行器：可选后端、磁盘工作根、逐例归档清理、严格汇总、bridge 分层 | `tests/regression.py` |
| 对账表（机器可读，30 条 = 27 报告漂移 + 3 条附加模型钉定） | `tests/catalog_reconciliation.json`（生成：`scripts/build_reconciliation.py`） |
| 27 项 F2 哈希复算 + 16 类契约 + catalog/AIG/spec/CSV/工具链/运行器记录 | `tests/frozen_inputs.json`（生成：`scripts/freeze_inputs.py`） |
| 本状态说明 | `docs/M5-P0-status.md` |

## 1. 假设与不确定处（先记录再继续）

1. **「27 条对账表」的口径。** 计划标题写 27，但 §3 P0.2 列出的实际改动是：12 条
   `word-u-*` 钉 `model=simple`，17 条 fail→pass（`radix8_mux-area-high:po0` + 16 条
   signed），1 条 `radix4-area-high:po0` pass→fail。**有效 catalog 改动共 30 条**。本表
   全部记录 30 条；其中「27」= 9 条 W17 触发的 `word-u` + 17 条 fail→pass + 1 条
   radix4，另 3 条 `word-u-2x3-*` 为同一提交内的附加模型钉定（计划 §3 明确「实际提交还将
   `word-u-2x3-{full,order,partial}` 一并钉为 simple」）。见
   `tests/catalog_reconciliation.json:note`。
2. **C++ 后端接口。** P0 只冻结协议钩子；`cpp/` 驱动属 P1。`--backend cpp` 在
   `AE_CPP_RUNNER`（默认 `cpp/build/affinity-run`）缺失时明确报错，把参考脚本名作为
   第一个参数传给驱动，与 Python 后端共用参数文法。**此接口为假设，待 P1 首个消费者
   通过后冻结。**
3. **磁盘工作根。** `search/run_with_lean.py:350` 与 `search/run_word.py:136` 强制输出树
   位于 `/tmp`（保留不改）。因此工作根必须是 `/tmp` 下的路径，harness 校验
   `resolve().is_relative_to('/tmp')`，从而允许运维在 `/tmp` 下挂磁盘点（如
   `/tmp/ae-work`）并让 harness 显式选用；harness 记录实际挂载与文件系统类型，tmpfs
   时打印告警。本机 `/tmp` 为 16 GB tmpfs、无可用磁盘挂载点，故自校准使用默认 `/tmp`
   并记录该限制。
4. **Lean 审计层。** 本机未构建 `lean-foundation` 与 `toolchain`（`pacsat_built=false`），
   故 l3（真 Lean 审计）未实跑；bridge 的「编译/导入/审计」阶段只在 l3 且 Lean 就绪时
   执行。l2（no-cert）已实跑自校准。

## 2. Task 1：运行器（`tests/regression.py`）

- **可选后端 `--backend {python,cpp}`（默认 python）。** 所有 `run_*_case` 经
  `runner_cmd(backend, script, args)` 构造命令；结果与 baseline 文档、summary 均记录
  `backend`。`cpp` 在启动时校验驱动存在。
- **磁盘工作根 `--work-root`（默认 `$AE_WORK_ROOT` 或 `/tmp`）。** 去掉硬编码
  `dir='/tmp'`；校验工作根位于 `/tmp` 下，保留两个 runner 的路径检查；按
  `backend`/`layer`/`case` 分层建目录。`filesystem_info()` 解析 `/proc/mounts`
  报告挂载点与 fs 类型（tmpfs 告警）。
- **逐例归档清理 `--archive-root`。** 每例跑完把整棵输出树与 run log 复制到
  `archive_root/<layer>/<id>/`，逐文件重算 SHA-256 校验，写
  `archive-manifest.json`，**通过后才删除** tmpfs 临时树。
- **严格汇总 `--strict`。** `case_evidence()` 计算每例必需证据（search/assumed/bridge
  的 `status.json`、word 的 `word-report.json`，l3 另需 `independently_audited` 的
  audit index）；期望 pass 但证据缺失即计为失败并打印 `[missing-evidence]`，写入
  baseline/summary 的 `missing_evidence` 与逐例 `evidence_missing`。
- **自校准（原 Python 路径）。** 用默认 python 后端实跑：

  ```bash
  python3 tests/regression.py --fast --layers l2 \
    --case irr-simple-1x1-b0 --case irr-and-16x16-b0 \
    --case mac-u-2x3-c4:po0 --case fixed-simple-4x3-a0-b5 \
    --jobs 1 --cpus 1 --archive-root "$ARCH" \
    --baseline-out /tmp/cal.json --update-baseline --strict
  # => 4 passing-expected case(s) ok, 0 failure(s)
  ```

  归档、严格汇总（`missing_evidence={}`）、`backend/work_root/runner_versions`
  回读均正常。`--denominator` 仍导出 339；`--summary` 不变。

## 3. Task 2：拆分 `run_bridge_case`

原实现忽略 `certified`，只做搜索 + `prepare_lean.py` 后**按命名**检查，从不真正
编译/导入/审计。现拆为三阶段：`tests/regression.py`

- `bridge_search()` —— 阶段 1：`run_search.py --external-only` 关闭 guard/edge 路线，
  记录 `external_terminal`。
- `bridge_prefix_check()` —— 阶段 2：`prepare_lean.py --module-prefix Bit0`，检查
  `GuardBridge_*/Select_*/Bound_*/CheckedEdge_*` 存在、无模板泄漏 token
  （`BRIDGE_LEAKS`）且含 `AffinityEngine.Bit0.`。（L2 命名证据）
- `bridge_lean_audit()` —— 阶段 3：读前缀后的 `build-manifest.json`，用
  `lean_build_graph.py`（`entry/roots/audit_theorem`，`--lean-path` 由
  `_lean_paths()` 从打包工具链导出）**编译、导入并独立审计**，要求
  `independently_audited=true`。**仅在 certified（l3）时执行。**

`l2` 通过 = 搜索闭合且命名合规；`l3` 通过 = 三阶段全过。`proof_outcome`/
`failure_info`/`case_evidence` 已按 bridge 的 `{screened,named,audited}` 分层报告
（`emit`/`lean` 阶段）。结果 dict 增 `bridge` 字段。

> **未实跑**：`bridge-radix8-area-high-b63` 的搜索在单核约需 20+ 分钟（
> `tests/test_word_bridge_naming.py` 亦用 1800 s 超时），本机自校准未跑完；l3 审计
> 另需未构建的 Lean foundation。函数级路径已用合成输入验证（缺 manifest →
> `audited=False`；`named=False` → `emit` 阶段；`audited=False` → `lean` 阶段）。

## 4. Task 3：对账表（30 条；「27」条目见 §1.1）

来源提交：`6ee699e`（12 条 model 钉定）、`4529a95`（17 条 fail→pass + 1 条 pass→fail）。
逐例旧值/新值如下，原因与证据统一见图后说明。机器可读：
`tests/catalog_reconciliation.json`。

| 用例 ID | 组 | 字段 | 旧值 | 新值 |
| --- | --- | --- | --- | --- |
| `word-u-2x2-c3-full` | word_u_model_pin | `model` | `auto` | `simple` |
| `word-u-2x2-c3-order` | word_u_model_pin | `model` | `auto` | `simple` |
| `word-u-2x2-c3-partial` | word_u_model_pin | `model` | `auto` | `simple` |
| `word-u-2x2-c4-full` | word_u_model_pin | `model` | `auto` | `simple` |
| `word-u-2x2-c4-order` | word_u_model_pin | `model` | `auto` | `simple` |
| `word-u-2x2-c4-partial` | word_u_model_pin | `model` | `auto` | `simple` |
| `word-u-2x2-c5-full` | word_u_model_pin | `model` | `auto` | `simple` |
| `word-u-2x2-c5-order` | word_u_model_pin | `model` | `auto` | `simple` |
| `word-u-2x2-c5-partial` | word_u_model_pin | `model` | `auto` | `simple` |
| `word-u-2x3-full` | word_u_model_pin | `model` | `auto` | `simple` |
| `word-u-2x3-order` | word_u_model_pin | `model` | `auto` | `simple` |
| `word-u-2x3-partial` | word_u_model_pin | `model` | `auto` | `simple` |
| `radix8_mux-area-high:po0` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_16bit-BP-AR-BL:po30` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_16bit-BP-CT-BK:po16` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_16bit-BP-CT-BK:po30` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_16bit-BP-CT-BK:po31` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_16bit-SP-AR-BL:po16` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_16bit-SP-AR-BL:po30` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_16bit-SP-AR-BL:po31` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_16bit-SP-WT-CL:po16` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_16bit-SP-WT-CL:po30` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_16bit-SP-WT-CL:po31` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_32bit-BP-AR-BL:po32` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_32bit-BP-AR-BL:po62` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_32bit-BP-AR-BL:po63` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-bms_signed_multipliers_32bit-SP-AR-BL:po32` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-genmul_4x4_signed:po5` | fail_to_pass | `expected` | `fail` | `pass` |
| `signed-genmul_4x4_signed:po6` | fail_to_pass | `expected` | `fail` | `pass` |
| `radix4-area-high:po0` | pass_to_fail | `expected` | `pass` | `fail` |

**原因与证据**

- **word_u_model_pin（12）**：W17 统一模型约束；整字聚合拒绝跨 model 聚合，故把每个
  `word-u` 钉到单一 model（`auto`→`simple`）。仅改配置，期望值仍 pass。证据：提交
  `6ee699e`；M5 计划 §3 P0.2。
- **fail_to_pass（17）**：M4 算术/布局修复后闭合率提升，维护者 G6/G8 重跑闭合，故把
  期望从 fail 提到 pass（仍待冻结协议下复测）。其中 16 条 signed BP/SP、genmul 记为
  「signed 精确 terminal 进位搜索现闭合这些高位」；`radix8_mux-area-high:po0` 记为
  「旧 exclusions 的 mux 说明不得过滤实际清单」。证据：提交 `4529a95`；M5 计划 §1
  （G6/G8 重跑）与 §3 P0.2。
- **pass_to_fail（1）**：`radix4-area-high:po0` full 级在冻结 1200 s 内不再闭合，期望
  降为 fail 并留 TODO。证据：提交 `4529a95`；M5 计划 §8（2026-12-21 维护者决定，
  `radix4-area-high:po0` 维持已登记 fail，P3 仍可分析，不阻塞）。

可复算：

```bash
python3 scripts/build_reconciliation.py   # 默认 base=09d917d head=4529a95
```

## 5. Task 4：哈希与运行器版本（`tests/frozen_inputs.json`）

复算脚本 `scripts/freeze_inputs.py`（`--check` 作为门禁）：

- **27 项 F2 哈希**：`f2_summary = {count:27, matching:27, mismatched:[]}`，全部与
  `docs/M4-F2-freeze.md` §2 一致。
- **16 类契约文件**（`contract.file_types`）：每类含 schema、`producer`、`consumer`、
  身份字段、语义检查与**正/反例映射**（`examples.positive`/`examples.negative`，指向
  F2 绑定测试与 `tests/differential/test_contract_faults.py`）。
- **catalog / 基线**：`tests/regression_cases.json` =
  `e56e0946048757a919466f512ed84583397c921907122eff5b72808629c4580e`（与 M5 计划 §1
  的启动核对值一致）；`baseline.json`/`baseline_summary.json` 哈希亦记录。
- **CSV / AIG / spec**：3 个 `outputs.csv`、339 例引用的 119 个 AIG、53 个 spec 的
  SHA-256 全量记录。
- **工具链与运行器**：`python 3.14.4`、`lean 4.31.0 (commit 68218e8)`、
  `cadical 2.1.3`、`foundation_built=false`、`pacsat_built=false`；13 个运行器脚本
  的 SHA-256（含 `run_with_lean.py`、`run_word.py`、`run_search.py`、
  `prepare_lean*.py`、`lean_build_graph.py`、`validator.py`、`tests/regression.py`、
  `scripts/freeze_inputs.py`）。

```bash
python3 scripts/freeze_inputs.py --check   # F2 27/27 -> exit 0
```

## 6. 复现命令

```bash
# 对接账表（机器可读）
python3 scripts/build_reconciliation.py
# 复算哈希与运行器版本（F2 门禁）
python3 scripts/freeze_inputs.py --check
# 严格、按后端/层的运行器自校准（l2 no-cert，Python 参考路径）
python3 tests/regression.py --fast --layers l2 --expected pass \
  --jobs 1 --cpus 1 --archive-root "$ARCH" --baseline-out "$RUN/result.json" \
  --update-baseline --strict
```

## 7. 未跑项与限制（不阻塞，按维护者决定）

- 339×2 全量重跑、原始重跑归档：按 §8 决定跳过。
- l3 真 Lean 审计（含 bridge 的编译/导入/审计）：需先
  `bash scripts/build_foundation.sh` 并 `(cd toolchain && lake build)`。
- `bridge-radix8-area-high-b63` 单例长跑自校准：单核 20+ 分钟，未跑完。
- 磁盘工作根：本机无 `/tmp` 下磁盘挂载点，实跑用默认 `/tmp`（tmpfs）；机制与校验已实现。
