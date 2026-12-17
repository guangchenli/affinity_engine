你是线 D 执行者：M3 集成校验与回归/差分基建。你独占 worktree，**不 push、不改 main**，所有重型命令用 `taskset -c 3` 限核。

## 背景（已就绪）
主仓库 main（c7d4827）已合并 M3 三条线，你要校验这个集成并补齐回归基建：
- **线 A signed**：signed simple + Booth2/4/8 + mixed/swap，Lean 证书与独立审计（`search/SignedArithmetic.lean`、`lean-foundation/BoothArithmetic.lean`、`tests/test_signed_*.py`、`tests/test_partial_products.py`）。
- **线 B 场景 B**：`--assume` 已知输入位 → cofactor + 一次 transfer 查询 → 条件定理 `multAssuming`（`search/cofactor.py`、`assumed_spec.py`、`prepare_lean_assumed.py`、`emit_cofactor_transfer.py`、`transfer_check.py`、`tests/test_conditional_end_to_end.py`、`examples/assumed_bits/`）。
- **线 C 多输出/整字**：`--module-prefix` 命名隔离、`WordSpec`、`run_word.py --aggregate`、整字聚合定理 `Word.End2End.word`/`wordMac` 独立审计（`search/word_spec.py`、`run_word.py`、`emit_word_aggregate.py`、`lean-foundation/WordAggregation.lean`、`examples/word/`）。

主仓库已验证：`bash scripts/build_foundation.sh` 通过；`PYTHONPATH=search:. PAC_SAT_LEAN_DIR=$PWD/toolchain LEAN=/usr/bin/lean python3 -m unittest discover -s tests` → 177 tests OK（skipped=6）。

## 环境（务必用对，否则 Lean 测试会 returncode 127）
```
export PYTHONPATH=search:.
export PAC_SAT_LEAN_DIR=$PWD/toolchain     # 含 .lake/build/lib/lean
export LEAN=/usr/bin/lean                  # 绝对路径，不要用相对 'lean'
# caDiCaL 在 PATH（cadical）
```
单元测试入口：`python3 -m unittest discover -s tests -p 'test_*.py'`（重型 opt-in 默认 skip）。

## 任务（按序，各自提交）
1. **完整回归含 opt-in 重型**：分别设 `AE_WORD_E2E=1`（word 整字/MAC/acc-next/partial/错误映射 5 项）、`AE_BRIDGE_NAMING=1`（bridge/guard-edge 命名）跑对应测试文件；再跑 `test_signed_products.py`、`test_conditional_end_to_end.py`。确认合并后三线全部仍绿。记录每项耗时与结果。
2. **回归 catalog 接入三线语料**：把 signed（A 的 `signed-genmul_4x4`、RevSCA 16-bit 若可得）、assumed（`examples/assumed_bits/*`）、word（`examples/word/*`）、bridge（`examples/unsigned_mult_partial_out/radix8-area-high.aig`）纳入 `tests/regression_cases.json` / `tests/regression.py` / `tests/baseline.json`，按 `fast`（每次必跑）/`full`（回归级）分级。不要改动 `tests/regression.py` 的既有 legacy 条目语义，新增条目独立追加。
3. **差分 / 故障注入**：错误 result_bit 映射阻断聚合（含正对照）、错误假设被 transfer 反例拒绝、篡改证书/位翻转被审计拒绝、signed swap 正确性与 signed×fixed/signed MAC 拒绝。每条都有「正常通过」的正对照。
4. **基线报告**：`tests/baseline.json` 增加每个 catalog 例的闭合率分类（`closed`/`terminal`/`budget`/`search`）与预算元数据（conflicts、recovery-rounds、search/lean 秒数、bit、model、证书模式），并产出一份汇总（哪些例闭合、哪些预算内未闭合如 RevSCA 高位）。

## 交付与边界
- 每个任务一个本地 commit，信息带 `M3 D:` 前缀。
- 全程 `taskset -c 3`；重型 e2e 分批跑，避免内存/超时。
- 若某重型例在合并后失败，先判断是「集成回归」还是「环境/预算」，贴出 Lean 日志关键行，再决定修复或上报，不要盲目改证明代码。
- 完成后汇报：各 opt-in 套件通过情况、catalog/基线新增内容、差分/故障注入覆盖、发现的任何集成回归。
