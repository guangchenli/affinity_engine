你是线 E 执行者：signed 乘法器高位精确进位修复（按 codex 分析实施）。你独占 worktree，**不 push、不改 main**，所有重型命令用 `taskset -c 5` 限核（最多 1 个 CPU core）。

## 背景
M3 线 A 已支持 signed simple/Booth 的 Lean 证书，但 signed 乘法器**高位输出**（如 RevSCA/bms 16-bit `signed-bms_signed_multipliers_16bit-BP-AR-BL.aig` 的 PO30/PO31）默认预算下未闭合，报 `no_exact_carry_in_terminal_window`。

codex/gpt-6.3-astra 已完成根因分析并实验验证修复方向。**先完整阅读** `docs/M3-signed-highbit-analysis-codex.md`（根因、证据、修复方向与优先级）。

## 根因（一句话）
signed Booth 高位修正行（`search/booth_splice.py:80-86`）的修正信号只存在于 augmented 图，进位目标用 augmented 图计算，而精确进位拟合器只用 original 图的门 → cut 19..31 的进位目标超出原始门仿射表达能力（GF(2) 模 2 已证不可表示）→ 最高精确进位停在 cut 18 → 超出 `MAX_TERMINAL_WIDTH=13` 终端窗口。

## 任务（按 codex P0 实施，逐个提交）
1. **P0 主修复：扩展精确进位拟合器的候选范围到 augmented frontier 信号**。
   - 位置：`search/fit_sparse_carry_ranked.py:42-81`（local LP）、`:137-151`（OMP/MILP）。
   - 采用**渐进式 fallback**：保留现有原始门 local LP → 失败时追加 `after` 中 cut 前一列（必要时邻近几列）的增强图变量 → 仍失败才 OMP/MILP。对新变量用适当代价，**优先保留原始门方案**。
   - **用实际 frontier 中的增强变量做白名单**，不要把整个 augmented 图（4228 门）全放进候选池；避免引入缺乏证明价值的后续内部节点。
   - 参考 codex 的实验副本 `/tmp/m3rank.ouGd/fit.py`（已验证：最高精确 cut 从 18 推进到 28，PO31 外部 RUP 通过），但要写成**干净的、默认保留 legacy 行为**的实现，不是照搬实验脚本。
2. **P0 配套：增强图进位信号的 Lean 回放兼容性**。
   - 检查 `search/prepare_lean.py`、`emit_edge_bound.py`、`emit_edge_composition.py`、`emit_terminal_bound.py`、`certify_sparse_carry.py:91` 的原始 literal 范围断言，确认新增 carry terms 能绑定到**已审计的 augmented graph**，端到端组合无额外原始门编号假设。
   - `carry_edges.py:517-518` 已读增强图并校验其含原始图前缀，可复用该绑定。
3. **验收（必须含 Lean 独立审计，不能只外部 RUP）**：
   - 目标例：16-bit BP-AR-BL 的 **PO31**（结构性未闭合）与 **PO30**（注意区分：PO30 可能仅终态 SAT 困难，见报告）。signed-a/signed-b，product-bit 对应位，model radix4/simple。
   - 闭合 + `lean_build_graph` 独立审计通过（公理白名单无 sorryAx）。
   - **legacy unsigned 回归不破坏**：`python3 -m unittest discover -s tests` 全绿（设好下面的环境变量）；现有 signed 例（`test_signed_products`、`genmul_4x4`）不回归。
   - 负例/正对照：确保扩展候选不会让错误进位被误证（错误网表/错误位仍应拒绝）。
4. **可选 P1**（若 P0 已绿且时间允许）：Booth stride 跨两列精确进位启发式（`run_carry_discovery.py:49-54,84-147`，作排序启发、不硬编码偶数 cut）；进 expensive MILP 前的模 2 可表示性快速预检（只能用于排除不可能候选空间，不替代 SAT/Lean）。

## 环境（务必用对，否则 Lean 测试 returncode 127）
```
export PYTHONPATH=search:.
export PAC_SAT_LEAN_DIR=$PWD/toolchain     # 含 .lake/build/lib/lean
export LEAN=/usr/bin/lean                  # 绝对路径
# cadical 在 PATH
```
先 `bash scripts/build_foundation.sh` 确认构建通过。worktree 若缺 `.lake/build`，从主仓库 `/home/phil/development/affinity_engine/toolchain/.lake/build` 链接（gitignored）。

## 现场（可复用，不必从零重跑）
- `/tmp/d-revsca31/search/`（PO31 未闭合现场）、`/tmp/d-revsca16/`（PO16 闭合对照）、`/tmp/d-genmul/`。
- codex 实验：`/tmp/m3rank.ouGd/`（fit.py、check.py、test.py、w14/ 等）。

## 交付与边界
- 每个任务一个本地 commit，信息带 `M3 E:` 前缀。
- 全程 `taskset -c 5`；重搜索/审计分批，避免内存/超时。
- 遇到「扩展候选后 Lean 回放失败」等问题，贴出 Lean 报错关键行并定位是绑定/编号假设还是定理组合，不要为通过而削弱证明。
- 完成后汇报：P0 改动点、PO30/PO31 闭合 + Lean 审计证据、legacy/现有 signed 回归结果、负例情况、是否做了 P1。
