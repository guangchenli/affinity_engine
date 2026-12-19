# M4 独立审计报告（codex / gpt-6.3-astra）

> 本报告由独立审计方 codex/gpt-6.3-astra 出具（review-only，未改仓库）。
> 审计 HEAD：290afd74c15e9b16d1a832e328d6acc97c363028；基线 8cd6a8f。
> 结论：**不通过**；M4 的算术基础可保留，但暂不能签收整个 patch。

原样附下（未编辑）：

---

# M4 独立审计报告

**签收结论：不通过。建议暂缓 M5 入口。**

M4 的 signed MAC 核心算术成立，共享 Lean 引理验证通过，多个真实证书也成功重放。但我发现了 **3 项 Blocker、6 项 Major、3 项 Minor、2 项 Nit**。其中两项可以让系统在请求规格与实际证明规格不一致时，仍然返回审计成功。

这直接影响 `docs/M4-final-result.md` 的 G2、G5、G7、G8 签收结论。

## 一、审计范围与实际执行

| 项目 | 结果 |
|---|---|
| 基线 | `8cd6a8f` |
| 审计 HEAD | `290afd74c15e9b16d1a832e328d6acc97c363028`，与 main 一致 |
| 提交范围 | 34 个提交，含 3 个 merge |
| Diff | 99 files，8316 insertions，390 deletions |
| Lean | 4.31.0，commit `68218e876d2a38b1985b8590fff244a83c321783` |
| Foundation | 在 `/tmp` 副本重新构建成功 |
| 针对性单元测试 | 61 项，60 通过，1 skipped |
| 独立扩展算术检查 | 21168 组配置，未发现算术差异 |
| 工作区 | 最终 `git status --porcelain` 为空 |

审阅了提交历史、三次合并差异、最终实现、测试、四份指定文档及冻结清单。

当前审计工作树缺少已编译的 PacSat 和 foundation。验证时复用了相邻工作树中源码一致的 PacSat 编译依赖，在 `/tmp` 下重新编译本次 HEAD 的 foundation、生成证明和运行检查。

**未修改仓库文件，未提交，未 push。**

---

# 二、Blocker

## B1. 聚合可以把旧 signed 证书绑定到新的 unsigned-C 规格

**影响 G5、G7。已实际复现错误签收。**

位置：

- `search/emit_word_aggregate.py:31-39`
- `search/emit_word_aggregate.py:267-293`
- `search/emit_word_aggregate.py:328-336`
- `search/run_word.py:57-69`

聚合入口核对了 status 中保存的 `raw_sha256/spec_sha256/spec_version`，但没有完成以下绑定：

- 根据 `status.spec` 重新计算哈希，并与请求规格比较。
- 核对 per-bit build manifest 的完整身份、精确定理名及对应状态。
- 核对 per-bit audit index、当前证明源码和实际导入的 olean。
- 将聚合最终 RHS 绑定到当前 WordSpec 的独立语义。

`operand_signature()` 只比较各位 status 之间的一致性。所有位同时使用相同的旧规格，仍然可以通过。

### 实际反例

使用既有、真实通过审计的 `word-s-2x2-c2-full` 逐位证书，在临时目录执行：

1. 将 WordSpec 的 `base.c.signed` 从 `true` 改为 `false`。
2. 按新 WordSpec 重新计算每一位的 `spec_sha256`，只更新临时 status 中该字段。
3. 保留原来的 `status.spec`、per-bit manifest、Lean 源码和 olean。
4. 调用当前 HEAD 的 `run_word.aggregate_word()`，重新生成、编译并审计聚合定理。

实际返回：

```json
{
  "status": "audited",
  "theorem": "AffinityEngine.Word.End2End.wordMac",
  "claim": "word",
  "returncode": 0
}
```

同时：

```json
{
  "blocked": {},
  "independently_audited": true
}
```

Lean 实际检查到的 RHS 是：

```lean
AffinityEngine.Bit0.InputSpec.resultNat i % 2 ^ 5
```

它仍然引用旧的 signed-C 实现。

两个规格确实不等价。取 A=B=0、C=`11`：

| 解释 | W=5 的结果 |
|---|---:|
| 原 signed C | 31 |
| 新 unsigned C | 3 |

此时新的聚合 manifest 声称证明 unsigned C，而导入模块证明 signed C。

**这是证书归属错误。没有发现 Lean 内核证明了错误的算术命题，但外围审计成功标记可以归属于错误规格。**

签收前必须补齐 per-bit 身份和实际导入证明之间的绑定，并加入上述反例的端到端拒绝测试。

---

## B2. `--signed-c` 可以被静默忽略，包括 `--resume-lean`

**影响 G0、G2、G4、G7。已实际复现。**

位置：

- `search/run_with_lean.py:254-268`
- `search/run_with_lean.py:283-322`
- `search/run_with_lean.py:324-331`
- `search/run_with_lean.py:436-441`

恢复路径只检查：

```python
if (a.signed_a or a.signed_b) and ...
```

遗漏了 `a.signed_c`。

另外，新运行使用 `--input-spec` 时，没有拒绝与 spec 冲突的 signedness CLI 标志。

### 复现一：恢复错误规格

先构造 unsigned 的 2×2+C2、W=5、bit4 单输出 MAC 并完成正常证书审计，再执行：

```bash
python3 search/run_with_lean.py unsigned.aig \
  --resume-lean --signed-c --c-width 2 \
  --out /tmp/<existing-run>
```

我实际得到退出码 0，重新编译并完成审计。最终 status 仍然包含：

```json
{
  "lean_end_to_end": "audited",
  "audit_theorem": "AffinityEngine.End2End.mac"
}
```

三个操作数的 `signed` 全是 `false`。

对于上一条的 A=B=0、C=`11`，unsigned 与 signed 的 bit4 分别为 0、1。

### 复现二：显式 InputSpec

```bash
python3 search/run_with_lean.py unsigned.aig \
  --input-spec unsigned.json --signed-c \
  --model simple --no-cert --out /tmp/<fresh>
```

同样成功，实际运行的是 unsigned-C 搜索。

计划 `docs/M4-plan.md:133` 明确要求显式 InputSpec 与 CLI signed 旗标冲突时拒绝。

必须统一三个操作数的请求规格解析和恢复校验，在生成 rebuild 目录前完成检查。

---

## B3. “独立审计”没有执行计划规定的公理白名单

**影响 G2–G5、G7。已实际复现。**

位置：

- `search/lean_build_graph.py:14`
- `search/lean_build_graph.py:96-110`
- `search/lean_build_graph.py:134-141`
- `tests/schema/validator.py:372-393`
- `docs/M4-plan.md:277`
- `docs/M4-final-result.md:67`

审计器的实际机制是：

1. 编译生成的模块。
2. 执行 `#check` 和 `#print axioms`。
3. 检查返回码及 `BAD` 正则。

`BAD` 检查 `sorryAx`、错误消息等，但没有解析和限制实际依赖的公理集合。

### 独立负例

在 `/tmp` 创建如下最小 Lean 模块：

```lean
axiom extraTrust : False
theorem bad : False := extraTrust
```

用仓库的原样审计器执行：

```bash
python3 search/lean_build_graph.py /tmp/<case>/TestTrust.lean \
  --roots /tmp/<case> --lean /usr/bin/lean \
  --oleans /tmp/<case>/oleans \
  --logs /tmp/<case>/logs --audit bad
```

实际输出：

```text
TestTrust pass
bad : False
'bad' depends on axioms: [extraTrust]
```

最终 index 却是：

```json
{
  "blocked": {},
  "independently_audited": true
}
```

此外，实际重放的 M4 证书确实依赖大量 `*_native.native_decide.ax_*`。例如本机留存的 `word-s-2x2-full` 聚合审计日志列出了 215 项此类依赖。

计划 G2 原文只允许：

```text
propext / Classical.choice / Quot.sound
```

最终结果将其扩充为上述三项加框架 `native_decide` stubs。这个信任边界发生了实质变化。

该审计器的问题早于 M4，但 M4 将其作为新增能力的签收依据，因此不能忽略。

**签收条件**：落实可执行的公理策略，明确并批准 `native_decide` 的信任边界，拒绝额外公理，同时保存验证过的公理清单和定理类型。

---

# 三、Major

## M1. 中间缺行导致合法 signed MAC 不能生成证书

**影响 G2、G3、G5。已实际复现。**

位置：

- `search/partial_product_model.py:42-54,83-103`
- `search/run_raw_frontier.py:74-98`
- `search/prepare_lean.py:101-105`
- `search/emit_frontier_bound.py:75-77`
- `search/emit_booth_math.py:709-711`
- `docs/M4-final-result.md:135`

`prepare_lean.py` 假定现有 rows 是完整行列表的连续前缀：

```python
for j in range(len(rows), len(references)):
    ...
```

但 signed 修正行的 shift 并不保证单调。

### 实际反例

```python
spec = mac_signed(3, 2, 2, True, True, 2, 0, signed_c=True)
```

使用 `tests.test_signed_mac._synthetic_aig(spec, 'simple', False, ...)` 生成参考电路，再运行正常证书流程。

理论几何：

| row | kind | shift |
|---:|---|---:|
| 0 | data | 0 |
| 1 | data | 1 |
| 2 | data | 2 |
| 3 | corr_recoder | 3 |
| 4 | corr_data | 2 |
| 5 | cross | 5 |

目标 bit2 时，实际 `row-aliases.json` 保存：

```text
0, 1, 2, 4
```

搜索已 `screened`，随后在 `emit_booth_math.py:709` 触发：

```text
AssertionError
```

因为 `len(rows)==4`，补行从 row4 开始，造成 row3 缺失、row4 重复。

`emit_frontier_bound.py` 同样用枚举位置解释行编号。

最终报告已承认这一问题，但把它归入非阻塞边界并用语料规避。实际影响包括单 bit signed MAC，也可能出现于 Booth 的非单调修正行几何。

必须按真实 row ID 重建完整列表，不能依赖前缀长度。

---

## M2. signed/fixed 整字的外延证明遗漏 unsigned recoder

**影响 G5。已用 `lean --stdin` 验证。**

位置：

- `search/emit_booth_math.py:334-346`
- `search/emit_word_aggregate.py:115-155`
- `search/emit_word_aggregate.py:310-320`

signed 规格并不意味着 recoder 必然 signed。A 可以 unsigned，而 B 或 C signed。

对于稀疏 unsigned recoder，实际生成：

```lean
def aInput (i : Nat → Bool) (k : Nat) : Bool :=
  F.denote i (recoderLits.getD k 0)
```

但是 `signed_aInput_eq` 在越界分支固定生成：

```lean
exact hd (nr - 1)
```

该式只适用于 sign extension。

### Lean 反例

```python
fixed_signed(2, 2, ['a:1=0'], False, True)
```

取 `recoderLits = [2,0]`，用实际 emitter 的 `signed_aInput_eq` 和 `READ_GETD_CONGR`，在两个真实已编译的 FreshWord 图环境中验证。

Lean 返回：

```text
error: Type mismatch
  hd (2 - 1)
has type
  ...getD (2 - 1) 0...
but is expected to have type
  ...getD k 0...
```

`read_getD_congr` 本身成立。错误在选择越界读取位置。

unsigned recoder 应直接对全部 k 使用 `hd k`。

---

## M3. unsigned fixed/sparse 无 C 整字引用不存在的 `cNat`

**影响 G3、G5、G6。已用 Lean 验证。**

位置：

- `search/emit_word_aggregate.py:79-94`
- `search/emit_math_join.py:526-552`

`ref_equality()` 在 sparse 分支无条件添加：

```python
f'AffinityEngine.{p}.InputSpec.cNat'
```

但是 `emit_math_join` 只有 `nc` 非零时才生成 `cNat`。

### 复现

```python
ref_equality(
    'Bit1', 'Bit0', 'product',
    fixed_unsigned(2, 3, ['a:1=0'])
)
```

在实际无 C 的 unsigned per-bit 模块上运行生成的证明，Lean 报：

```text
Unknown identifier `AffinityEngine.Bit1.InputSpec.cNat`
Unknown identifier `AffinityEngine.Bit0.InputSpec.cNat`
```

需要按 `spec.c is not None` 控制展开列表，并补 unsigned fixed 无 C 整字测试。

---

## M4. 新 AST 上限阻断了小规模必要证书

**影响 G2、G4。已实际复现两个案例。**

位置：

- `search/emit_booth_math.py:22-33,52-58`
- `search/emit_edge_bound.py:150-156`

M4 新增：

```python
AST_CHAR_CAP = 250000
```

限制展开规模本身合理，但目前没有可用的替代证明路径。

### 反例 A：radix2 宽 MAC

```python
spec = mac_signed(2, 2, 2, True, True, 4, 0, signed_c=True)
```

使用仓库 `_synthetic_aig` 生成 radix2 电路，正常运行：

```bash
python3 search/run_with_lean.py synthetic.aig \
  --input-spec spec.json --model radix2 \
  --jobs 1 --cpus 3 --out /tmp/<fresh>
```

实际失败：

```text
ValueError: Local expression at 164 exceeds the 250000-char size cap
```

### 反例 B：仓库 signed MAC，单独约束 C 符号位

```bash
python3 search/run_with_lean.py \
  examples/signed_mac/signed-mac-2x2-c2.aig \
  --a-width 2 --b-width 2 --c-width 2 \
  --signed-a --signed-b --signed-c \
  --assume c:1=1 --model simple \
  --jobs 3 --cpus 4 --out /tmp/<fresh>
```

cofactor 搜索为 `screened`，随后：

```text
ValueError: Local expression at 504 exceeds the 250000-char size cap
```

该失败发生在 cofactor 证明构造阶段，尚未进入 signed C transfer。

现有条件测试使用不同的目标位，且把 C 假设与 `a:0=0` 一同使用，因此不能覆盖此例。

这些运行没有生成错误证书，但已经说明当前支持矩阵具有未报告的实际缺口。

---

## M5. F2 冻结的语义 validator 未落实身份、版本及定理绑定

**影响 G7，阻止 F2 作为 M5 行为契约交接。**

位置：

- `schemas/status.schema.json:7-14`
- `schemas/build-manifest.schema.json:7-15`
- `schemas/frontier-summary.schema.json:7-27`
- `tests/schema/validator.py:56-64,96-108,149-190`
- `tests/schema/validator.py:319-393,396-429`
- `docs/M4-F2-freeze.md:55-62,85-95`

冻结哈希全部核对一致，但实际验证能力低于冻结文档的承诺。

我在安装有 `jsonschema` 的环境中测试了以下变异：

| 变异 | 实际结果 |
|---|---|
| `validate_status` 输入 `spec_version=999`，缺少完整身份 | 接受 |
| legacy frontier 输入 `spec_version=999` | 接受 |
| 已审计 build manifest 的 `spec_version` 改为 99 | 接受 |
| build manifest 的 `spec_sha256` 改为 64 个 0 | 接受 |
| 定理改为同 namespace 的 `End2End.wrong`，再与原 audit index 一起验证 | 接受 |
| scenario B status 的 `assumption_sha256` 改为 64 个 0 | 接受 |
| 完整 word report 中用第一位覆盖第二位 | 接受 |
| word aggregate manifest 改定理名和某位 output_index | 接受 |

最小反例：

```python
from tests.schema import validator as V

V.validate_status(dict(
    cert_mode='lrat',
    external_terminal='screened',
    lean_end_to_end='audited',
    audit_theorem='x',
    lean_audit='missing',
    spec_version=999,
    schema_version=999,
))
```

没有异常。

其他问题：

- `validate_identity()` 对缺失字段采取跳过策略。
- `validate_build_manifest()` 实际只检查 entry 路径和 namespace。
- `validate_assumed_spec()` 在构造器已经排序之后才检查排序。
- `validate_transfer_receipt()` 未完整绑定 good literals、picks 与 assumption/cofactor 身份。
- `validate_row_aliases()` 未按 spec/model 重建完整行几何。
- 缺少 `jsonschema` 时，`validate_structure()` 静默返回。

外部 `contract_version` 检查和旧 payload 不回填字段的设计是成立的。但它们不足以证明所有 artifact 的版本与身份策略成立。

**F2 应退回待修订状态。** 按冻结记录自身的变更策略，已经公开冻结的 schema 若发生不兼容修改，应明确处理版本演进。

---

## M6. 必要审计矩阵和 Python 基线不能支撑全面签收

**影响 G2、G3、G4、G6、G8。**

位置：

- `tests/test_signed_mac.py:310-341,368-415`
- `tests/test_fixed_mac_certificate.py:23-30,54-74`
- `tests/test_signed_assumed_mac.py:23-44`
- `tests/test_m4_matrix.py:138-163`
- `tests/regression.py:351-377`
- `tests/baseline_summary.json:1287-1327`
- `docs/M4-D-baseline-report.md:140-172`

### 必要证书测试存在空跑和跳过

`test_signed_mac.py` 的 opt-in 真实证书测试只有两个 simple 案例。

其静态 corpus 测试列出两个不存在的 4×4 文件，并执行：

```python
if not aig.is_file():
    continue
```

因此这个测试可以在没有检查任何一份实际 signed MAC corpus 的情况下通过。

`test_fixed_mac_certificate.py` 查找不存在的 `examples/signed_fixed/`，导致整个相关类跳过。

`test_signed_assumed_mac.py` 同样依赖缺失的 corpus，实际命令还带有 `--no-cert`。

`test_m4_matrix.py` 在 certified run 非零时调用 `skipTest()`。证明失败可能被转成 skipped。

### 基线统计复核

直接重新枚举 `tests.regression.denominator()` 并统计 summary：

| 项目 | 数量 |
|---|---:|
| catalog 分母 | 339 |
| summary 实际 case records | 64 |
| `closed` | 59 |
| `budget` | 2 |
| `terminal` | 2 |
| `search` | 1 |
| `audited` | 35 |
| `solver_only` | 10 |
| proof outcome 未知 | 15 |
| catalog 标记 l3 的案例 | 68 |
| 标记 l3 但未出现在 summary 的案例 | 20 |

35 个 `audited` 记录的计数可以复现，没有发现 `cert_mode=none` 被直接计入这 35 个案例。

不过，`blocked=0` 不足以表示 339 个案例验证完毕，也不足以表示全部必要能力已经闭合。

此外：

- 15 个记录缺少 `jobs/cpus`。
- signed word 的 summary 记录缺少报告承诺的搜索及 Lean 时间。
- `environment.source_sha` 是 `2dcd60a`，sign-off note 是 `7857071`。两者之间没有核心搜索代码变化，但来源标注不统一。
- `run_word.py:57-63` 没有向 aggregate builder 传递 `--lean-seconds`，实际使用 builder 默认 220 秒，逐位默认是 225 秒。
- `case_meta()` 部分预算来自父进程参数，不能视为全部来自实际子进程回读。
- 仓库中没有随 summary 保存完整的逐例 LRAT、审计 index、定理类型、公理清单和对应产物哈希索引。

这些缺口与计划第 10.1、10.3 节及 G8 的要求存在直接差异。

---

# 四、Minor

## m1. legacy unsigned 条件 Lean 模板发生字节变化

**影响 G0、G6 的严格字节兼容要求。**

位置：

- `search/emit_cofactor_transfer.py:441-490`
- `docs/M4-plan.md:144`

我分别调用 `8cd6a8f` 和 HEAD 的空前缀 unsigned `emit_top()`。

使用 `legacy_unsigned(4,3,5,0)` 和 `a:0=0`：

| 版本 | 文件字节数 | SHA256 前缀 |
|---|---:|---|
| M3 | 2629 | `902c01ecb401` |
| M4 | 2742 | `17c21bb62ec8` |

新增了 `originalResult`，并将 `productBridge` 改为 `resultBridge` 等。

同时，我进行了普通连续 unsigned MAC 的同路径搜索及证明重放：

| 案例 | Lean 文件 | 字节差异 |
|---|---:|---:|
| `mac-u-2x3-c4` PO0 | 13 | 0 |
| `mac-u-2x3-c4` PO5 | 29 | 0 |

因此普通 unsigned MAC 的兼容性有正面证据，但不能将其扩大到所有 legacy unsigned emitter。

---

## m2. 推迟项只有部分满足“解析期精确拒绝”

**影响最终结果第 6 节的准确性。**

位置：

- `search/run_with_lean.py:87-92,332-368`
- `search/run_word.py:103-120,159-195`
- `search/emit_word_aggregate.py:47-54,295-300`
- `docs/M4-final-result.md:125-129`

| 推迟项 | 实际行为 |
|---|---|
| 条件整字 | `run_word.py` 没有 `--assume`，argparse 拒绝，未发现静默无条件降级 |
| `--fixed` + `--assume` | certified 路径通过 contiguous 检查拒绝，`--no-cert` 可以运行 |
| 跨 model/swap signed 聚合 | 在各位运行完成后的 aggregate emitter 拒绝，未在解析期完成 |
| 缺失 model metadata | `bit_meta()` 默认为 `radix8, False, ()`，没有严格拒绝 |

实际运行：

```bash
python3 search/run_with_lean.py \
  examples/signed_mac/signed-mac-fixed-3x2-c2.aig \
  --a-width 3 --b-width 2 --c-width 2 \
  --signed-a --signed-b --signed-c \
  --fixed a:0=0 --assume b:0=0 \
  --model simple --no-cert --out /tmp/<fresh>
```

退出码 0，cofactor 搜索闭合，明确跳过 transfer。

没有发现这条路径错误声称 audited，但“入口精确拒绝”的描述需要修正或实现。

---

## m3. signed swap 的实现和证据存在覆盖差异

**影响 G2、G4 部分覆盖声明。**

位置：

- `search/booth_candidates.py:109-159,229-249`
- `search/booth_splice.py:202-221`
- `tests/test_conditional_end_to_end.py:421-436`
- `docs/M4-final-result.md:61`

确认以下代码正确：

```python
find_matches(
    swapped_points, nb, na, model,
    spec.b.signed, spec.a.signed, cross_swap
)
```

但有两点需要区分：

1. Booth 的 `signatures()` 主体没有直接使用传入的两个 signedness 参数，部分语义依靠 `sample_operands()` 已返回 signed integer 实现。`cross` 特征生成后，也没有被 `booth_splice` 的候选分组直接消费。实际交叉行仍由 `make_rows()` 正确重建。
2. 条件 swap 审计案例实际使用 `--signed-a --signed-b`，构造器也是 `signed_mult(4,1,True,True,...)`。这不能证明 mixed-signedness swap 已获得相同的独立审计覆盖。

没有发现 swap 导致的算术错误。需要补实际 mixed swap 证书，收窄目前的证据声明。

---

# 五、Nit

| 编号 | 位置 | 问题及复现 | 闸门影响 |
|---|---|---|---|
| N1 | `search/run_with_lean.py:30-49` | `reject_unsupported_signed()` 及其 docstring 仍声称拒绝 signed MAC、signed sparse 等，但函数实际始终返回 | 无直接算术影响，容易误导后续维护 |
| N2 | `docs/M4-final-result.md:82`；`search/emit_cofactor_transfer.py:314`；`examples/signed_mac/manifest.csv:1-5` | 实际为 16 个 `*.schema.json` 加 1 个 contract index；`git diff --check 8cd6a8f..HEAD` 还报告尾随空白及 CSV 行尾问题 | 无直接签收语义影响 |

---

# 六、核心数学与 Lean 证明复核

## 6.1 signed MAC 完整恒等式

**通过。**

检查位置：

- `search/SignedArithmetic.lean:70-101`
- `search/partial_product_model.py:17-54`
- `search/booth_splice.py:48-100`
- `search/input_spec.py:256-282`
- `search/emit_math_join.py:17-57,82-173,252-277,381-407`

令

\[
S_a=U_a-2^{n_a}s_a,\qquad
S_b=U_b-2^{n_b}s_b,\qquad
S_c=U_c-2^{n_c}s_c.
\]

则

\[
\begin{aligned}
S_aS_b+S_c
={}&U_aU_b
-2^{n_a}s_aU_b
-2^{n_b}s_bU_a\\
&+2^{n_a+n_b}s_as_b
+U_c-2^{n_c}s_c.
\end{aligned}
\]

代码中的交叉项为正，条件为 A/B both-signed 且 \(W>n_a+n_b\)，几何为：

```text
shift = na + nb
width = 1
sign  = 0
bit   = land(a.MSB, b.MSB)
```

Booth 主行已经包含 recoder 的 signed 语义，随后加入 data 符号修正和正交叉项。没有发现重复减去 recoder 修正的问题。

### signed C

` signed_addend_terms` 的补文字及常量偏置满足：

\[
2^{n_c}(1-s_c)+(2^W-2^{n_c})
=2^W-2^{n_c}s_c
\equiv-2^{n_c}s_c\pmod{2^W}.
\]

当 \(W\le n_c\) 时，负修正项为可消去的模数倍。

`cLinear` 对常量符号 0、1 的特殊折叠也与 `valuation` 的常量约定一致。我实际重放了带常量 C 符号 1 的 compact radix8 MAC，审计成功。

## 6.2 宽 exact 与窄 mod

**通过，未发现窄场景误称精确相等的 Lean 定理。**

`search/emit_math_join.py:137-172` 在窄场景生成：

```lean
productS i = specA i * specB i - crossTerm i
```

然后证明：

```lean
resultNat i =
  Int.toNat ((specA i * specB i + specC i) % (2:Int)^W)
```

中间使用 `crossTermModZero` 和 `dropCross`。

当 \(W\le n_r+n_d\) 时，只有模相等可以普遍成立。取 A=B=`11`、2×2 both-signed：

- 原始乘积为 1。
- 省略交叉项的行和为 −15。
- 两者模 16 相等。
- 两者在 Int 中不相等。

当前实现正确处理了这个差异。

需要注意，计划提出独立的 `rowProduct` 和规范 `productS`，实际实现保留 `productS` 表示行算术，再用 `productSpec` 及 `resultNat_spec` 桥接。这个命名差异不构成算术错误。

## 6.3 共享引理实际 Lean 验证

使用 HEAD 的 `BoothArithmetic.lean` 编译，并通过 `lean --stdin` 验证 `SignedArithmetic.lean`。

| 引理 | Lean | 实际依赖公理 |
|---|---|---|
| `wordS_extend` | PASS | propext、Classical.choice、Quot.sound |
| `word_extend` | PASS | propext、Classical.choice、Quot.sound |
| `signedMulExpand` | PASS | propext、Quot.sound |
| `signedMacExpand` | PASS | propext、Quot.sound |
| `crossTermModZero` | PASS | propext |
| `dropCross` | PASS | propext |

这些共享引理没有 `sorryAx`，也不依赖 `native_decide` stubs。

消费情况：

- `wordS_extend` 和 `word_extend` 均由相应几何引理消费。
- `signedMulExpand` 在 both-signed 证明中消费。
- `crossTermModZero/dropCross` 在窄乘积结果桥中消费。
- **`signedMacExpand` 已证明，但当前 Python emitter 未实际调用。** MAC 通过乘积展开后加 `addendS` 完成证明，逻辑仍然成立。

## 6.4 独立模型验证

除仓库已有测试外，额外运行了覆盖以下维度的模型比较：

- A/B 宽度 1..4。
- A/B/C 全部八种 signedness。
- 四种模型。
- swap 两个方向。
- C 宽度取计划规定的集合。
- W 取窄、等、宽三类。
- Booth 使用默认和全部 math-sign 行两种模式。

结果：

| 检查方式 | 配置数 | 差异 |
|---|---:|---:|
| 自由 PI ≤ 10，全输入穷举 | 13776 | 0 |
| 自由 PI > 10，固定种子采样 | 7392 | 0 |
| 合计 | 21168 | 0 |

另外，仓库 `examples/signed_mac` 四份实际 AIG 的全部输入与对应 `InputSpec` oracle 比较，均为零差异。

这些结果支持参考数学正确性。较大宽度部分是采样，没有计入独立证书审计。

---

# 七、生成几何及条件搬运

## 7.1 FreshWord 几何

位置：

- `search/emit_booth_math.py:66-198`
- `search/emit_booth_math.py:310-346,391-400`
- `search/emit_booth_math.py:703-709`
- `search/emit_math_join.py:121-131`

审查结果：

| 检查项 | 结论 |
|---|---|
| signed contiguous recoder 的 `recoderLits` | 正确生成 |
| signed sparse recoder 的 `recoderLits` | 正确生成 |
| unsigned recoder + signed data/C | 通过 `signed_spec` 生成所需列表和 `word_aInput` |
| `wordS_aInput` 的符号扩展 | 正确 |
| `word_aInput` 的零扩展 | 正确 |
| legacy contiguous 全 unsigned | 保留旧分支，不额外强制生成几何引理 |
| FreshRow 前缀 | A4 修复正确 |
| 固定符号交叉行 | 未发现符号错误 |

“总是 emit”的准确范围是需要 signed 语义桥的规格。全 unsigned 连续路径保留旧文本，符合兼容目标。

## 7.2 条件搬运

重点检查了：

- `search/emit_cofactor_transfer.py:168-249`
- `search/emit_cofactor_transfer.py:250-307`
- `search/emit_cofactor_transfer.py:309-424`
- `search/prepare_lean_assumed.py:49-100`

**正常生成路径中的 signed RHS 是原始逻辑输入。**

`origSpecA/B/C` 的 literal 列表来自：

```python
operand_roles(base, swap)
operand_literals(base.c)
```

cofactor 的固定列表单独用于证明桥接。

MSB 搬运通过 `_sign_bridge` 建立。C 同时经过 `_addend_wordof`、字桥和符号桥。常量 C sign 通过 `Aig.denote_zero/one` 化简。

`good` 用于条件 transfer 及其 operand/result bridge，没有发现它被注入无条件行证明、carry edge 或 terminal。

实际执行：

```bash
AE_SIGNED_ASSUME=1 python3 -m unittest \
  tests.test_conditional_end_to_end.ConditionalEndToEndTest.test_signed_mac_assuming_audits
```

结果为 1 test，53.841 秒，OK。

不过 `prepare_lean_assumed.py:49-69` 直接使用 AssumedSpec 提供的 raw/cofactor 哈希填写 transfer identity，自身没有完整重新验证所有输入身份；`run_with_lean.py:100-112` 的 assumed resume 路径也没有像新运行路径一样再次执行 cofactor evidence 的完整 `identity_matches`。

因此可以确认正常桥接数学正确，不能据此宣称所有身份篡改均已拒绝。

---

# 八、G2/G3/G4/G5 独立审计证据

我将证据分为三类：

- **本次新重放**：当前 HEAD 在干净临时运行目录生成并审计。
- **本机留存证据**：现有 `/tmp` 历史运行产物，重新检查 index、定理日志和身份。
- **仓库声明**：仅有测试代码、summary 或文档，缺少完整可核验的历史证书。

| 闸门 | 本次确认的证据 | 无法确认的部分 | 判定 |
|---|---|---|---|
| G2 | 新重放 radix4 both-signed MAC、simple C-only signed MAC，均 `End2End.mac` audited | radix2 实际反例失败；完整 mixed/swap、回绕审计矩阵未随仓库保存 | **未通过** |
| G3 | 新重放 compact radix8 fixed MAC，含 A 固定位和 C sign 常量 1，audited | 每模型 fixed/sparse、keep/compact、全常量证书矩阵不能由仓库完整复现 | **未通过** |
| G4 | 新重放 signed `macAssuming` 通过，桥接代码正确 | 单独 C sign 的实际案例失败；mixed swap 审计声明不充分 | **部分通过** |
| G5 | 检查到本机留存 6 full + 6 partial 的真实逐位和聚合审计 index；重新编译审计了三个聚合顶层 | 仓库未保存完整证书索引；身份替换反例及 sparse 分支失败 | **未通过** |

### G5 本机留存证据

对机器上留存的实际目录进行了只读核查。结果如下：

| 规格 | Full 已审计位 | Partial 已审计位 |
|---|---:|---:|
| 2x2 | 4 | 3 |
| 2x3 | 5 | 4 |
| 2x2-c2 | 5 | 4 |
| 2x3-c2 | 6 | 5 |
| fixed-2x3 | 5 | 4 |
| fixed-c5 | 7 | 6 |

12 份聚合 index 均为 `independently_audited=true`，`blocked={}`。逐位 raw/spec 哈希与目前仓库的对应规格一致，聚合审计日志未发现 `sorryAx`。

另外，复用真实逐位 olean，重新生成并审计了三个顶层：

```text
word-s-2x2-full           Word.End2End.word          PASS
word-s-fixed-c5-full      Word.End2End.wordMac       PASS
word-s-fixed-c5-partial   Word.End2End.conjunction   PASS
```

这些正面证据是真实存在的。它们不足以消除 B1 的身份错配，也没有覆盖 M2 的 unsigned sparse recoder。

同样，本机留存的 E 高位 PO31、PO63 index 分别包含 123、206 个 proof artifacts，均为 audited、blocked 0。未重新执行完整高位搜索及全部 Lean 编译。

### 文档内部的证据冲突

| 位置 | 问题 |
|---|---|
| `docs/M4-D-baseline-report.md:96-103` | 描述 6 full + 1 representative partial |
| `docs/M4-D-baseline-report.md:153-156` | 又声称 12 例全部独立审计 |
| `tests/baseline_summary.json:1314` | 声称 12/12 audited，无 skip |
| `docs/M4-D-baseline-report.md:148` | signed MAC 条件案例写成 `multAssuming`，实际应为 `macAssuming` |
| `docs/M4-D-baseline-report.md:150` | `acc-next-u-4x4-a8:po0` 单 bit 案例写成整字 `Word.End2End.wordMac` |
| `docs/M4-D-baseline-report.md:119` | 描述 `candidate=true`，当前 summary 已为 `false` |
| `docs/M4-F2-freeze.md:87-90` | 6/6 replay 容易被理解成六份 Lean 证书，实际测试中只有两个 certified replay 方法 |

特别是 F2 的 `tests/schema/test_artifacts.py:113-175`，前四项主要验证 no-cert producer 产物，后两项才执行 certified Lean replay。

不能将六项测试通过解释成六份独立 Lean 证书。

---

# 九、计划与实现差异清单

| 计划要求 | 实际实现 | 状态 |
|---|---|---|
| P0 统一 A/B/C signedness | `any_signed()` 正确，resume 和显式规格冲突检查遗漏 C | 有缺口 |
| P1 正交叉行及 signed C | 参考 AIG、frontier、Lean 算术一致 | 通过 |
| P2 宽 exact、窄 mod | 证明成立，`signedMacExpand` 未直接消费 | 通过，有实现差异 |
| P2 全模型必要证书 | radix2 小案例被 AST 上限阻断 | 未完成 |
| P3 完整解除固定布局边界 | 中间缺行、复杂布局覆盖不足 | 未完成 |
| P4 原始 signed RHS | 采用原始位列表及符号桥，正常路径成立 | 通过 |
| P4 原始/cofactor 身份完整验证 | 独立 wrapper 与 resume 的验证不完整 | 未完成 |
| P4 保留 unsigned 空前缀模板字节 | `End2EndAssuming` 实际变化 | 未完成 |
| P5 规范 RHS 跨模型搬运 | 当前限定统一 model/swap/math-sign，且直接比较实现定义 | 明确缩减 |
| P5 完整及 partial 判定 | `WordSpec` 检查完整性和单射，顶层命名正确 | 通过 |
| P5 聚合前身份验证 | 可替换证明身份并获得 audited | **阻塞** |
| P5 signed/fixed reader 外延等式 | unsigned sparse recoder 越界证明错误 | 未完成 |
| P6 F2 版本及语义绑定 | 哈希冻结完整，多个必要变异仍通过 | 未完成 |
| P7 必要组合无 skip | 存在 corpus 缺失、空跑、运行失败转 skip | 未完成 |
| P7 增强 literal 故障注入 | 未提供计划要求的专门负例 | 未完成 |
| P8 G2 公理白名单 | 实际审计不强制白名单 | **阻塞** |
| P9 全量 no-cert 与 l3 两表 | summary 仅有 64 条，另有历史/预算/缺失记录 | 未完成 |
| P9 预算、环境、产物索引 | 回读不完整，仓库未保留完整审计证据索引 | 未完成 |

---

# 十、最终闸门判定

| 闸门 | 独立审计结论 |
|---|---|
| G0 事实与兼容快照 | 🟡 部分通过 |
| G1 参考数学 | 🟢 核心数学通过 |
| G2 signed MAC 证书 | 🔴 未通过 |
| G3 M2 清偿 | 🔴 未通过 |
| G4 条件组合 | 🟡 数学桥接通过，必要组合及身份验证未完成 |
| G5 整字/acc | 🔴 未通过 |
| G6 集成回归 | 🟡 正面证据充分但覆盖不足 |
| G7 F2 | 🔴 未通过 |
| G8 Python 基线 | 🔴 未通过 |

## 签收前必须修复的项目

按优先顺序：

1. **修复证明身份绑定**，使 B1 的 signed-C 规格替换反例必然失败。
2. **修复 `--signed-c` 与所有 signedness 冲突检查**，覆盖 fresh、input-spec、resume 三条路径。
3. **落实实际公理审计策略**，明确 native_decide 信任边界，拒绝任意新增公理。
4. 修复中间缺行、unsigned sparse recoder、无 C sparse aggregate 三类生成错误。
5. 处理 AST 展开上限造成的必要小证书失败，并将本报告两个反例纳入回归。
6. 补齐 F2 的真实身份、版本、映射、定理和跨文件验证，重新执行冻结验收。
7. 消除必要证书测试的空跑及失败转 skip，补齐四模型、mixed swap、signed C、固定布局和回绕证明索引。
8. 重新生成可追溯的 G6/G8 证据表，区分真实审计、solver-only、历史记录、未运行和预算失败；修正文档中不一致的定理名与统计。
9. 恢复计划要求的 legacy unsigned 条件模板兼容性，或正式记录并批准这一兼容变更。

**最终意见：M4 的算术基础可以保留，现阶段不能签收整个 patch。** 当前最重要的风险是请求规格、证明产物、审计成功标记三者之间缺少完整绑定。在该问题解决前，`independently_audited=true` 和 `blocked=0` 都不足以作为 M5 启动依据。
