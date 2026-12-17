# M4 P0：入口保护与基线快照

本文件是 [docs/M4-plan.md](M4-plan.md) 中 **P0（入口与快照）** 的交付物记录。P0 是
M4 其余 PR 的前置：先固定基线、登记 legacy golden 与支持矩阵，再补上「未支持组合
不得静默流入已支持路径」的入口保护。本文随 P0 代码改动一起提交。

- 规划来源：[M4-plan.md](M4-plan.md)（codex/gpt-6-astra，已合入 `f786547`）。
- 基线 SHA：本 worktree（`guangchenli/m4-integrate`）从 `f786547` 建立；该提交等价于
  M3 完成后的 `main`（M3 结果见 [M3-final-result.md](M3-final-result.md)）。

## 1. legacy golden（不得回归的行为）

M4 全程门禁：连续 unsigned 规格（`legacy_unsigned` / `mac_unsigned`）的 canonical JSON、
`spec_sha256`、搜索产物结构、以及全部 Lean 文本必须逐字节不变；空 `--module-prefix`
保持原输出。P0 不触碰这些路径，相关不变量由既有测试持续守护：

- `tests/test_signed_products.py::SignedLeanTextTest.test_unsigned_simple_text_is_unchanged`
- `tests/test_signed_products.py::SignedRowLayoutTest.test_unsigned_row_layout_is_exactly_the_legacy_stride`
- `tests/test_partial_products.py`（unsigned 模型层穷举）

## 2. 支持矩阵（M4 目标 vs P0 时现状）

| 能力 | P0 时现状 | M4 目标 / 开放顺序 |
| --- | --- | --- |
| unsigned 旧乘法/MAC | 完整，已有证书 | 全程逐字节不变 |
| signed 乘法（A/B any，`simple`/`radix2/4/8`、swap） | 完整（M3 线 A）；`result_width == a_width+b_width` | 保持 |
| signed 整字高位（PO31/PO63） | 完整（M3 线 E 修复） | 复用，不重立项 |
| 常数场景 B（`--assume`，无 signed） | 完整（M3 线 B） | 保持 |
| 多输出/整字（unsigned、MAC/acc） | 完整（M3 线 C） | 保持 |
| signed addend `C`（any C.signed） | **未支持** | P1–P3：`S_c = U_c - 2^n*c s_c` + 交叉项 |
| signed MAC（A/B signed 且有 C） | **未支持**（显式拒绝） | P2：交叉项 `2^(na+nb) s_a s_b` + 宽结果 |
| signed 宽结果（无 C，`result_width != na+nb`） | **未支持** | P1–P3 后随语义桥开放 |
| fixed/sparse × signed（Booth/MAC） | **未支持**（M2 证书边界） | P3：本期解除布局守卫 |
| signed × assume | **未支持** | P4：场景 B + 原始语义桥 |
| signed/fixed 整字相乘、MAC/acc | **未支持** | P5：`resultNat` 聚合 |
| 条件整字（conditional word） | **未支持** | 本期可推迟；须入口拒绝，不得降级为无条件聚合 |
| F2 schema（receipt/spec） | **不存在**（`schemas/` 缺失） | P6/P8：从实际产物补建并冻结 |

## 3. 本次 P0 入口保护（代码改动）

P0 的核心是修复 codex 指出的真实缺陷：**signedness 判定只看 A/B 边界旗标，`C.signed`
没有等价的 CLI 旗标，C-only signed 会静默流入 unsigned 构造**；以及 signed（无 C）在
非 `na+nb` 结果宽度下会按硬编码宽度出证。两处均在解析期拒绝。

1. `search/input_spec.py::InputSpec.any_signed()`（新增）：统一判定
   `any(op.signed for op in operands())`，显式纳入 addend `C`。
2. `search/run_with_lean.py::reject_unsupported_signed`：
   - 新增 `signed_c` 参数；`signed_c` 为真时拒绝（`a signed addend C is unsupported`）；
   - 任何 operand signed 才继续检查（`signed_a or signed_b or signed_c`）；
   - 新增 `a_width/b_width/result_width` 参数：signed（无 C）且
     `result_width != a_width + b_width` 时拒绝（signed Lean 流固定 `W = nr+nd`）；
   - 三处调用点（`--input-spec`、CLI、`--resume-lean`）传入 `signed_c` 与宽度。
3. `search/run_with_lean.py::run_assumed` 的 `--assume × signed` 守卫改用
   `request.any_signed()`，避免 `--input-spec` 下的 C-only signed 漏过。

保留不变：signed `simple` 与 signed Booth 仍放行（M3 已证书化）；unsigned C 仍放行。

新增回归：`tests/test_signed_products.py::SignedGuardTest`
（`test_c_only_signed_addend_is_rejected`、`test_c_only_signed_is_detected_by_any_signed`、
`test_signed_wide_result_without_addend_is_rejected`），含允许侧对照。

## 4. 统一能力检查计划（后续 PR）

后续各 PR 在开放对应能力时，沿用同一「解析期逐项检查、证明完成后再开放」模式：
`run_with_lean.py` 的 `reject_unsupported_signed` 逐步放宽被证成的组合（signed C、
signed MAC 宽结果、signed fixed/sparse、signed × assume），每放宽一项都必须有对应的
LRAT + 独立 Lean 审计样例，负例（错误规格不得静默闭合）保持。`--no-cert` 不绕过这些
入口检查。多输出/整字的未支持组合（如条件整字）在 `run_word.py` 层同样解析期拒绝。

## 5. 后续工作（P1+）

按 [M4-plan.md](M4-plan.md) 第 9 节：P1 signed MAC 参考构造（正交叉行 + signed C）、
P2 signed MAC Lean、P3 fixed/sparse 清偿、P4 条件组合、P5 整字组合、P6 F2 草案、
P7 回归矩阵、P8 集成与 F2 冻结、P9 Python 基线。本 P0 已完成入口保护与快照登记，
是上述 PR 的共同前置。
