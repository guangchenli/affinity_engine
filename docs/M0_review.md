# M0 阶段评审汇总

本文件汇总对 M0（统一规格层）全部 patch 的独立评审结果。两位 worker 各自独立完成，未共享结论。

## 评审范围与方式

- **范围**：`git diff 4977a30..310c657`，即 4 个提交
  - `fc5aab8` 回归 harness + signed 语料 + 统一 build 入口
  - `1db6702` SAT 改用 CaDiCaL conflict 预算
  - `0a55ddc` 统一规格层（input_spec、身份、resume 拒绝、适配器）
  - `310c657` 采样与 Lean 输入字集中到 spec 层
- **评审者**：
  - Qwen4-Max（`arcas-da/qwen4-max`）
  - Kimi K3.1-Pro（`arcas-da/kimi-k3.1-pro`）
- **方式**：读代码 + 跑单元测试（43/43 通过）+ 真实 CaDiCaL 端到端（no-cert 与 LRAT）+ 伪造 artifact 的 resume 注入 + 新旧实现逐字节 diff + 二补码/模 `2^W` 穷举验证。
- **行号基准**：`310c657` 树。
- **setup 说明**：评审 worktree 因 Orca 默认 base 落到 `origin/main`（`8688d5a`），不含 M0 提交；两位都用 `git archive guangchenli/feature-M0` 取了正确分支树来审，结论有效。详见文末。

## 总体结论

- **Qwen4-Max**：legacy unsigned 路径**可继续**，未发现 soundness blocker；但 M0 目前还不是"可信的并行门"，M1 前需修关键项。
- **Kimi K3.1-Pro**：**暂不安全** —— 将"跨 artifact 身份未交叉校验"判为 **blocker**。
- 两者一致认为：**算术语义、哈希规范化、legacy 等价性**没有问题；分歧集中在身份链的跨 artifact 校验强度。

> 修复进展见文末「修复状态（后续更新）」一节；各问题条目的当前状态已标注在表中的「状态」列。

## 共识问题（两位都指出）

| # | 严重度 | 位置 | 问题 | 状态 |
|---|---|---|---|---|
| C1 | major / blocker | `carry_edges.py`、`carry_refine.py`、`check_terminal.py`、`prepare_lean.py` | 身份只在**生成端**写入，**消费端未逐 artifact 交叉校验**；stages 把 frontier 身份抄到输出，terminal/edges/refine 的 receipt/index 不带或未比对身份。Qwen 定为 defense-in-depth（Lean 内核兜底），Kimi 定为 blocker（可复现：同 raw 的 tail index 配另一 spec 的 frontier，仍被接受并写入前者的身份）。 | ✅ 已修 |
| C2 | minor / major | `input_spec.py:38-50,118-135,228-237` | `validate()` 有洞（对 M1/M2 程序化构造 spec 时可达）：`const(2).literal()` 返回 2（＝PI0 的 literal）、未知 `kind` 被 `obj()` 当 `pi` 序列化（**哈希碰撞**）、`pi(-1)`→literal 0 且 `pack_operand_inputs` 用 `vectors[-1]`、zero-width、负 `output_index` 均放行。 | ✅ 已修 |
| C3 | minor/major | `run_with_lean.py:96-98,122-127` | resume 兼容自相矛盾：summary 缺 `spec_sha256` 时 `.get(default)` 放行；但纯 legacy（完全无 identity）产物又被严格的 `identity_matches(status)` 拒绝；`spec_version`/`raw_sha256` 从不校验。既有"过松"也有"破坏旧 resume"。 | ✅ 已修 |
| C4 | minor | `search/certify_sparse_carry.py:117-122` | 改 `-c` 后删除了 `-t` 但**没有 subprocess 超时/600s 兜底** → 该独立路径可挂死，与提交声称的兜底矛盾。 | ✅ 已修 |
| C5 | minor | `input_spec.py:228-237` | `pack_operand_inputs` 对冲突共享 PI 静默 OR、`zip` 截断不一致的 operand tuple（现行调用者一致，故暂不可达）。 | ✅ 已修 |
| C6 | minor | `run_example.py`；`run_with_lean.py:64-65` | 示例入口**不能透传 `--conflicts`**（`--conflicts 0` 也传不下去），用户被锁死在 5M 预算。 | ✅ 已修 |
| C7 | nit/minor | `scripts/build.sh:54-74` | 单文件哨兵可把**不完整**安装报成 "up to date"；`build_toolchain()` 未使用文档里的 `PAC_SAT_LEAN_DIR` 覆盖（toolchain 目标硬编码 `toolchain/`）。 | ✅ 已修 |

## 单方发现

**Qwen4-Max 独有：**

| 严重度 | 位置 | 问题 | 状态 |
|---|---|---|---|
| major | `tests/regression.py:130-131` | `if conflicts:` 使 harness 无法表达 `--conflicts 0`，文档里的"0 = 时间"模式经 harness **不可达**。 | ✅ 已修 |
| major | `carry_edges.py:370-371` | LRAT checker 用 `timeout=max(30,seconds)` 未随 600s 兜底放大，且 `TimeoutExpired` 未捕获 → 可 crash 该阶段。 | ✅ 已修 |
| major | `carry_edges.py:322,343` vs `run_search.py:91,106,113,126` | per-query 600s 兜底与阶段级 800s/1800s 超时分层冲突，慢查询可吃掉整个阶段预算。 | ⏳ 未修（不在 M1/M2 清单，留待后续） |
| major | `tests/baseline.json` | 310c657 用 fast 运行**覆盖了 full 元数据**；full 闭合在两处改动后**未复跑未验证**。 | ⏳ 未修（用户要求本轮不重跑全量基线） |
| minor | `run_with_lean.py:97`、`carry_edges.py:509-510` | resume/`--extend` 对缺 `spec_sha256` 的旧 index 走 `.get(default)` 放行。 | ✅ 已修 |
| minor | `carry_edges.py:342-345` 等 | 负 `--conflicts` 未校验，静默退回时间模式并跳过 env 回落。 | ✅ 已修 |
| minor | `tests/baseline.json` | provenance 不一致（`last_expected:"fail"` 却含 pass 条目；p63 在 180s 超时却声称 1200s timeout）。 | ⏳ 未修（随全量基线重跑一并处理） |
| minor | baseline | fast 用例墙钟 ~2× 变慢（55.3→103.0s、43.7→90.9s、45.8→92.4s）。 | 🔎 未复现（同机受控 A/B 实测 fc5aab8→310c657 仅 ~5–11%；记录基线的 post-M0 数值本身偏大约 1.7×，见「验证情况」） |
| nit | `input_spec.py:156` | spec JSON 里 `"c": null` → `TypeError`（只处理了缺省）。 | ✅ 已修 |
| nit | `docs/new_feature_cpp_port.md:169` | "20 tests" 过期（现 43）。 | ✅ 已修（更新为 51） |
| nit | `carry_edges.py:336` | 畸形 `AFFINITY_ENGINE_CONFLICTS` → 未捕获 `ValueError`。 | ✅ 已修 |
| nit | `run_raw_frontier.py:122` | 独立自检仍直接算 `a*b`，未走 `input_spec.result_bit_value`（集中化不彻底）。 | ✅ 已修 |

**Kimi K3.1-Pro 独有：**

| 严重度 | 位置 | 问题 | 状态 |
|---|---|---|---|
| major | `run_raw_frontier.py:154-158`、`booth_splice.py:62-79`、`booth_candidates.py:185-212` | **前沿 SAT 查询仍用墙钟、未走 `-c`** → 默认 conflict 预算**并未使整轮搜索确定化**。 | ✅ 已修 |
| major | `tests/regression.py:154-162,240-250,263-290`、`regression_cases.json:133-136` | signed `expected:fail` 用例在**基础设施失败、甚至意外 `pass` 时仍退出 0** → 负例语料不 enforce。 | ✅ 已修 |
| major | `carry_edges.py:466-470`、`carry_refine.py:111,243-245` | 有证明的 edge/endpoint receipt 与 endpoint index **不带身份三元组**，同 raw 的 receipt 替换无法用规格身份发现。 | ✅ 已修 |

## 已验证清白区域（两位一致）

- **规格核心语义**：LSB 位权、二补码、模 `2^W`（含 signed×signed+C 强制回绕）—— 穷举通过；`legacy_unsigned` 取值精确。
- **哈希规范化**：v1 哈希对 dict 顺序/`PYTHONHASHSEED` 稳定，往返稳定；signedness、固定位、C、result_bit、宽度、输出映射**均影响哈希**。
- **legacy 行为**：`lp`/`operand_layout`/`parity_vector` 可证等价；`emit_math_join` 在 5 种布局（含 swap/33×33/1×1）**逐字节相同**，`emit_booth_math` 文本等价；唯一允许的变化是采样 RNG 序列。
- **身份生成（新运行）**：frontier summary、status、roster、edge/tail index、terminal receipt/result、build manifest 的 `raw/spec/version` 一致；缺陷在跨 artifact 校验而非生成。
- **solver 包装**：`run_solver` 正确组合 `-c N` 与 600s 兜底、不会 `-t` 与 `-c` 同用、LRAT 512 MiB 重试、失败清理部分证明。
- **语料/导入**：signed manifest 哈希/门数/输出映射一致；4×4 signed 穷举通过。
- **build/test 重排**：无指向被移动脚本/被删 `smoke.lean` 的破引用；43 个单测按文档命令通过。

## 建议修复顺序

**M1 之前（可信门前提）：**
1. ✅ harness `--conflicts 0` 不可达（C/`regression.py:130-131`）。
2. ✅ `certify_sparse_carry.py` 冲突模式补挂起兜底。
3. ✅ 前沿 SAT 也走 `-c`（`run_raw_frontier`/`booth_splice`/`booth_candidates`）——否则"整轮可复现"不成立。
4. ✅ resume 一致性（C3）：统一"缺 identity 旧产物"与"缺字段"的判定；校 `spec_version`/`raw_sha256`。
5. ✅ `input_spec.validate()` 收紧（C2）与 `pack_operand_inputs`（C5）。
6. ✅ 跨 artifact 身份校验（C1）：receipt/index 带身份，`prepare_lean` 比对 terminal/edge 身份。
7. ⏳ **部分完成**：负例语料 enforce（退出码）✅；重跑 full 套件 / provenance 干净的 `baseline.json` ⏳（本轮按用户要求**不重跑全量基线**）。

**M2 / signed 线之前（因为 signed 会程序化构造 spec，洞会变可达）：**
- ✅ C2（validate）、✅ C5、✅ `scripts/build.sh`（C7）。

## 修复状态（后续更新）

针对以上清单，在分支 `guangchenli/feature-M0` 的工作区已实施如下修复。**尚未提交**（工作区改动）。

### 已修复

| 关联项 | 改动文件 | 说明 |
|---|---|---|
| C1 / Kimi 三条 | `search/carry_edges.py`、`search/carry_refine.py`、`search/prepare_lean.py` | 身份三元组写入每个 per-side/folder/cofactor receipt 与 endpoint `index.json`；`prepare_lean` 新增 `require()` 逐 artifact 比对 frontier ↔ terminal/edges/tail/endpoint index 及每个 `rup_checked` receipt，不一致即报错。 |
| C2 | `search/input_spec.py` | `BitSource.__post_init__`（kind∈{pi,const}、const∈{0,1}、index≥0）；`Operand.__post_init__`（width>0、len(bits)==width）；`from_obj` 拒绝未知 `kind`；`validate()` 拒绝 `output_index<0`；`from_obj` 处理 `"c": null`。 |
| C5 | `search/input_spec.py` | `pack_operand_inputs` 拒绝 operand/value 长度不符与冲突共享 PI（不再静默 OR / `zip` 截断）。 |
| C3 | `search/input_spec.py`、`search/run_with_lean.py`、`search/carry_edges.py` | `identity_matches` 改为 legacy-aware（raw 对齐且无规格身份→接受；**部分**身份不被当作 legacy）；resume 与 post-search 均用同一判定；`--extend` 用 `spec_identity(previous)==spec_identity(frontier)`。 |
| C/`regression.py` | `tests/regression.py` | `--conflicts` 默认改为 `None`（`if conflicts is not None:`），`--conflicts 0` 可经 harness 到达。 |
| C4 | `search/certify_sparse_carry.py` | 冲突模式补 `CONFLICT_HANG_SECONDS=600` 挂起兜底并捕获 `TimeoutExpired`；负/畸形参数报错。 |
| Qwen LRAT checker | `search/carry_edges.py` | checker 超时在冲突模式放大到 `max(seconds,600)`，并捕获 `TimeoutExpired`（返回 `checker_timeout`，不再 crash 阶段）。 |
| Kimi 前沿 SAT | `search/run_search.py`、`search/run_raw_frontier.py`、`search/booth_splice.py`、`search/booth_candidates.py`、`search/row_pairs.py`、**新增** `search/solver_budget.py` | `--conflicts` 逐级透传到前沿 SAT；统一 `budget_args`/`hang_seconds`（`-c N` + 墙钟兜底）。 |
| Kimi 负例 enforce | `tests/regression.py` | `expected:fail` 用例若意外闭合成 `pass` 现在计入失败（`[unexpected-closure]`）并令退出码非零。 |
| C6 | `run_example.py` | 新增并透传 `--conflicts`；修正过期的 `--sat-seconds` 帮助文本。 |
| C7 | `scripts/build.sh`、`scripts/build_foundation.sh` | 使用 `PAC_SAT_LEAN_DIR` 覆盖；foundation 就绪检查改为遍历全部模块 olean（新增 `--check`）。 |
| Qwen nits | `search/carry_edges.py`、`search/run_raw_frontier.py`、`docs/new_feature_cpp_port.md` | 负 `--conflicts` 校验；畸形 `AFFINITY_ENGINE_CONFLICTS` 报错；自检改用 `result_bit_value`；文档 "20 tests" → "51 tests"。 |
| 新增测试 | `tests/test_input_spec.py`、`tests/test_spec_identity.py` | 覆盖 C2/C5 的校验失败路径与 C3 的 legacy/部分身份语义。 |

### 未完成

1. **重跑 full 套件并冻结 provenance 干净的 `baseline.json`**（Qwen #4、#13）。本轮用户明确要求**不重跑全量基线**，故 `tests/baseline.json` 未改动，full 闭合仍未验证。
2. **超时分层（Qwen #3）**：per-query 600s 兜底与阶段级 800s/1800s 超时的重叠未调整——该项不在原 M1/M2 清单内，留作后续设计决策。
3. **fast 用例 ~2× 变慢（Qwen #14）**：同机受控 A/B **未复现**——实测 M0 规格层增量为 ~5–11%；其"~2×"取自记录基线中被重新冻结的 fast 数值，而这些 post-M0 记录值本身比真实测量偏大 ~1.7×（属记录基线 provenance 问题，随下方第 1 项一并解决）。

### 验证情况

- 单元测试：`PYTHONPATH=search python3 -m unittest discover -s tests` → **51/51 通过**。
- 快速回归：`tests/regression.py --fast --layers l1,l2` → **11/11 通过**。
- l3 审计：`--fast --layers l3 --case irr-simple-1x1-b0 --case irr-radix4-4x3-swapped-b0` → 两例 `lean_end_to_end: audited`。
- `--conflicts 0` 经 harness 运行成功（此前被忽略）。
- 身份注入：篡改 `frontier/summary.json` 的 `spec_sha256` → `--resume-lean` 以 rc 2 拒绝；抹掉身份字段的 legacy 产物 → 接受（rc 0）。
- 端到端收据抽查：no-cert 与 l2 运行的 edge/endpoint/terminal 收据均带 `raw_sha256/spec_sha256/spec_version`。
- `scripts/build.sh foundation|toolchain` 与 `build_foundation.sh --check` 均报 up to date；`PAC_SAT_LEAN_DIR` 覆盖生效。
- 性能 A/B（**同一台机**、`--fast --layers l2`、默认预算；分别 checkout `fc5aab8` / `310c657` / 当前工作区后测量）：

  | 用例 | fc5aab8 | 310c657 | 当前(+修复) |
  |---|---|---|---|
  | irr-and-16x16-b31 | 58.8s | 64.5s | 60.2s |
  | irr-radix4-4x3-swapped-b6 | 2.1s | 2.2s | 2.2s |
  | simple-area-p27:po0 | 44.6s | 49.6s | 51.7s |

  → M0 规格层实测增量为 **~5–11%**，**非 ~2×**。记录基线中 post-M0 的数值（`irr-and-16x16-b31` 103.0s、`simple-area-p27:po0` 90.9s）比本机实测高约 1.7×，说明被重新冻结的 fast 基线数值不可复现（Qwen #13 provenance 问题）。

## 附：评审 setup 异常

两个 review worktree 建好后 `HEAD=8688d5a`，**不是** M0 tip `310c657`。原因：Orca `worktree create` 省略 `--base-branch` 时用**仓库默认 base ref**，此处解析为 `origin/main=8688d5a`；而 `--parent-worktree active` 只记录 lineage、**不改变 Git 起始引用**。M0 提交仅存在于本地分支 `guangchenli/feature-M0`，故新 checkout 不含。

正确做法：评审当前分支时显式传 `--base-branch guangchenli/feature-M0`，或先把分支推/合到默认 base，或在当前 worktree 直接 `agent launch --worktree active`。
