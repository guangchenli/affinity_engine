# M4 复审报告（codex / gpt-6.3-astra）

> 独立复审（review-only）。原始审计 HEAD 290afd7；复审 HEAD 4532c2e（W1–W6 合并后）。
> 结论：**仍不通过**——B1/B2/B3 仍有可复现绕过；另有新回归 R1/R2 与 radix8 fixed 既有缺口。

原样附下（未编辑）：

---

# M4 修复后独立复审报告

**签收结论：不通过。暂缓 M5 入口、F2 重冻结及 P9 基线签收。**

W1–W6 的算术与证明生成修复取得了实质进展。原 M1–M4 的指定反例均已通过真实 Lean 审计，W6 的 Dag foundation 也通过了独立复核。

但三个原 Blocker 仍然存在可复现的绕过路径，其中 **B1、B2 仍能让错误规格获得 `audited`，B3 仍能让依赖未批准公理的 `False` 定理获得 `independently_audited=true`**。

## 一、复审范围与执行结果

| 项目 | 结果 |
|---|---|
| 原始审计 HEAD | `290afd74c15e9b16d1a832e328d6acc97c363028` |
| 当前 HEAD | `4532c2e89bbe5acc5e3addcbfaabb02f2dde0fc2` |
| 修复范围 | 14 commits，35 files，+4474 / −152 |
| Lean | 4.31.0，`68218e876d2a38b1985b8590fff244a83c321783` |
| Foundation | 在 `/tmp` 副本重新构建成功 |
| 单元测试 | 368 项，341 通过，27 skipped，0 failures |
| 测试开关 | `AE_M4_CERT=1 AE_F2_REPLAY=1` |
| 工作区 | 最终 `git status --porcelain` 为空 |

复用了相邻且源码一致的 PacSat 编译依赖。所有 Lean 调用均设有 timeout，独立证书实验另行执行，不计入上述单元测试数量。

**严格 review-only。未修改仓库文件，未提交，未 push。**

## 二、原发现逐条判定

| 编号 | 复审分类 | 结论 |
|---|---|---|
| B1 | **Partially** | 原始单字段反例被拒绝，同步修改身份元数据后仍可错误签收 |
| B2 | **Partially** | 现代收据三路径通过，legacy resume 仍可错误签收 |
| B3 | **Partially** | `extraTrust` 被拒绝，但公理解析存在实际绕过 |
| M1 | **Fixed** | simple、radix4 非单调修正行均已审计 |
| M2 | **Fixed** | unsigned sparse recoder 的 4 位整字已审计 |
| M3 | **Fixed** | 无 C sparse 的 5 位整字及聚合均已审计 |
| M4 | **Fixed** | radix2 反例 A、条件反例 B 均在合理时间内审计成功 |
| M5 | **Partially** | 多数原始变异被拒绝，仍有误接受、误拒绝及冻结哈希错误 |
| M6 | **Partially** | 测试空跑问题明显改善，G6/G8 证据仍不足 |
| m1 | **Fixed** | 原 unsigned 条件模板恢复字节一致 |
| m2 | **Not fixed** | 推迟项仍未全部实现解析期拒绝 |
| m3 | **Partially** | 本次独立补证 mixed swap 成功，仓库覆盖声明仍不准确 |
| N1 | **Not fixed** | 空操作守卫及过期说明仍存在 |
| N2 | **Not fixed** | schema 计数和原有空白问题仍存在 |

合计 **5 Fixed / 6 Partially / 3 Not fixed**。另发现新的兼容性回归及原审计未覆盖的缺口。

---

# 三、Blocker 复审

## B1 — 整字身份绑定仍可绕过

**Partially，保留 Blocker。影响 G5、G7。**

位置：

- `search/emit_word_aggregate.py:68-140`
- `search/emit_word_aggregate.py:374-402,427-445`
- `search/lean_build_graph.py:184-191`
- `search/run_word.py:53-69`

### 已修复部分

使用本次重新生成并审计通过的 `word-s-2x2-c2-full` 五份逐位证书，重复原反例，只更新 `status.spec_sha256`。

实际结果为：

```text
Bit0: status.spec disagrees with the word spec
```

聚合返回 `emit_failed`。原反例确实被阻止。

### 仍可错误签收的反例

在临时副本中执行以下操作：

1. 将请求 WordSpec 的 `base.c.signed` 改为 `false`。
2. 同步更新五份 `status.spec` 和 `status.spec_sha256`。
3. 同步更新逐位 build manifest 的 `spec` 和 `spec_sha256`。
4. 保留原有 signed-C 证明源码、olean、audit index、搜索产物。
5. 调用原样 `aggregate_word()`，重新编译和审计聚合。

实际返回：

```json
{
  "status": "audited",
  "theorem": "AffinityEngine.Word.End2End.wordMac",
  "claim": "word",
  "returncode": 0
}
```

新聚合 index 同时满足：

```json
{
  "independently_audited": true,
  "blocked": {}
}
```

两次请求的 WordSpec 哈希不同，生成的聚合 Lean 源码却**完全相同**。

| 项目 | 原 signed-C | 新 unsigned-C |
|---|---|---|
| WordSpec SHA256 前缀 | `0931ac381d53` | `0669fa14be64` |
| 聚合源码 SHA256 前缀 | `34385e1ccc22` | `34385e1ccc22` |
| 审计结果 | audited | audited |

对 A=B=0、C=`11`，我另外导入实际聚合 olean，用 Lean `#eval` 检查：

| 检查对象 | 结果 |
|---|---:|
| 新请求的 InputSpec oracle | **3** |
| 导入的 `Bit0.InputSpec.resultNat` | **31** |
| 导入的 `outputWord` | **31** |

逐位和聚合的当前 F2 validator 也接受了这组错绑产物。

### 根因

`verify_bit_evidence()` 只复核了入口源码哈希，未绑定传递依赖中的 `InputSpec.lean` 等语义定义。olean 只检查文件存在，audit index 也没有保存其内容哈希。

最终 RHS 仍直接引用旧模块的 `Bit0.InputSpec.resultNat`。

另外，`run_word.py:64-69` 判断审计成功时没有要求本次 builder 返回码为零，存在复用旧 index 的风险。

**签收要求**：必须将请求规格的独立语义与导入证明建立 Lean 层等式，并绑定实际导入的全部证明依赖。仅增加可同步修改的 JSON 哈希无法消除该反例。

---

## B2 — 正常路径已修复，legacy resume 仍可错绑

**Partially，保留 Blocker。影响 G0、G2、G7。**

位置：

- `search/run_with_lean.py:51-69,284-301,303-343,345-355`
- `search/run_with_lean.py:448-468`
- `search/input_spec.py:661-674`
- `search/prepare_lean.py:51-60,155-164`

### 正常路径复核

| 路径 | 实测结果 |
|---|---|
| fresh，`--signed-c` 缺少 C 宽度 | rc=2，拒绝 |
| fresh，合法 signed-C | 正确建立 signed-C 规格 |
| `--input-spec` unsigned-C + `--signed-c` | rc=2，拒绝 |
| 现代 unsigned 收据 + `--resume-lean --signed-c --c-width 2` | rc=2，拒绝，未创建 rebuild 目录 |

### 新发现的 legacy 绕过

用真实完成审计的 unsigned 2×2+C2、W=5、bit4 运行目录，在临时副本模拟契约允许的无内嵌 spec、无规格身份的 legacy 收据，保留原始 AIG、搜索证据及 LRAT。

执行：

```bash
python3 search/run_with_lean.py unsigned.aig \
  --resume-lean --signed-c --c-width 2 --out <legacy-run>
```

**实际 rc=0，审计成功。**

最终 status 写入 C 为 `signed: true`，但重新生成的 Lean 源码是：

```lean
abbrev addend (i : Nat → Bool) := inputNat i 4 2
abbrev result (i : Nat → Bool) := product i + addend i
```

审计定理 RHS 使用 `InputSpec.result`，实际证明 unsigned-C。

同一输入 A=B=0、C=`11`，请求结果为 31，证明规格结果为 3。

原因是 legacy 分支通过 `make_request()` 使用当前 CLI 标志构造请求，再与同一组标志比较。`prepare_lean.py` 遇到无 spec 的 summary 则固定恢复 unsigned 规格。

该反例使用模拟 legacy 格式的真实收据副本，未声称发现了一份自然留存的历史错误目录。

**签收要求**：legacy unsigned profile 必须禁止 signedness 升级，并在写入 audited status 前重新核对实际生成的证明规格。

---

## B3 — 公理白名单存在实际解析绕过

**Partially，保留 Blocker。影响所有 certified 闸门。**

位置：

- `search/lean_build_graph.py:23-25,38-61,80-95,223-250`
- `schemas/axiom-policy.json:5-9`
- `docs/M4-audit-native-decide-policy.md:49-76`

### 原负例

```lean
axiom extraTrust : False
theorem bad : False := extraTrust
```

现在正确返回 rc=2，`axiom_violations=["extraTrust"]`。

`native_decide` 的信任扩大也已在策略文件及批准文档中显式记录。

### 新负例

使用相同审计器，分别编译以下合法 Lean 声明。

```lean
axiom α : False
theorem bad : False := α
```

```lean
axiom propext' : False
theorem bad : False := propext'
```

实际结果：

| Lean 真实依赖 | index 记录 | 审计 |
|---|---|---|
| `extraTrust` | `["extraTrust"]` | 拒绝 |
| `α` | `[]` | **通过** |
| `propext'` | `["propext"]` | **通过** |
| 手写 `Foo._native.native_decide.ax_1` | 原名 | **通过** |

前两条绕过源于：

```python
NAME_TOKEN = re.compile(r'[A-Za-z0-9_.]+')
```

以及第 91 行使用 `match()`，未匹配的名字直接丢弃，部分匹配的名字被截断。

手写 native 桩的风险已在批准文档 §3.1 承认。本次确认它确实可复现。

此外，`AE_AXIOM_POLICY` 可以覆盖仓库策略。我用额外允许 `extraTrust` 的临时策略实际获得 rc=0。当前 validator 也接受被替换的 `axiom_policy.sha256`。

**签收要求**：使用 Lean 环境中的完整声明名称和实际传递公理集合进行检查，解析异常必须失败。固定批准策略身份，区分工具链生成的 native 桩与手写同名公理。

---

# 四、Major 复审

## M1–M4 — 指定反例全部闭合

以下均为本次独立运行产生的真实证书，已检查 status、manifest、入口源码哈希、审计定理及 index。

| 原发现 | 实测案例 | 结果 |
|---|---|---|
| M1 | `mac_signed(3,2,2,T,T,2,0,signed_c=True)` simple | `End2End.mac` audited |
| M1 | 4×2+C2，bit2，radix4 非单调修正行 | `End2End.mac` audited |
| M2 | `fixed_signed(2,2,['a:1=0'],False,True)` | 4/4 位及 `word` audited |
| M3 | `fixed_unsigned(2,3,['a:1=0'])` | 5/5 位及 `word` audited |
| M4 A | 2×2+C2，both signed，bit4，radix2 | `End2End.mac` audited，约 67.3s |
| M4 B | `signed-mac-2x2-c2`，仅 `c:1=1` | `macAssuming` audited，约 38.4s |

以上 index 均为 `independently_audited=true`、`blocked={}`。时间来自并行复审环境，仅用于判断可完成性。

### M1 — Fixed

`search/prepare_lean.py:23-40,119-124`、`search/emit_frontier_bound.py:75-84`。

实际记录与重建结果分别为：

- simple `[0,1,2,4]` → `[0,1,2,3,4,5]`
- radix4 `[0,1,3]` → `[0,1,2,3,4]`

真实 row ID 重建正确。

### M2 — Fixed

`search/emit_word_aggregate.py:233-259`。

unsigned sparse recoder 现在按原索引 `k` 应用外延引理。完整四位整字通过。

### M3 — Fixed

`search/emit_word_aggregate.py:166-187,430-445`、`search/emit_terminal_bound.py:102-104`、`lean-foundation/WeightedTraceGeneric.lean:135-150`。

无 C 时不再展开 `cNat`，最高位 carry 和重复常量 literal 的整字组装均已闭合。

`docs/M4-final-result.md:140` 和 `tests/test_word_aggregate_identity.py:226-234` 仍保留已经过期的失败描述，应更新。

### M4 — Fixed，W6 foundation 可信性复核通过

`lean-foundation/AffineCertificate.lean:122-145,205-276,301-346`、`search/emit_edge_bound.py:188-226`。

实际 radix2 证明进入 `dagTraceSound`，已消除原反例的指数树求值障碍。

独立执行 `#print axioms`：

| 定理 | 公理 |
|---|---|
| `dagSound` | `propext, Classical.choice, Quot.sound` |
| `dagValid` | 同上 |
| `dagTraceSound` | 同上 |
| `total_mapIdx_digit` | 同上 |

还用 Lean `by decide` 检查了有效小 DAG、前向自引用、越界 pin、错误门输入、错误根极性、越界根及错误线性关系。正例通过，负例均正确拒绝。

**未发现 W6 Dag foundation 引入新的数学信任假设。** 具体实例的原生求值仍受 B3 所述审计边界影响。

---

## M5 — F2 validator 仍不足以冻结

**Partially，保留 Major。**

### 原始变异逐项复核

| 变异 | 当前实测 |
|---|---|
| status `spec_version=999` | 拒绝 |
| legacy frontier `spec_version=999` | 拒绝 |
| build manifest `spec_version=99` | 拒绝 |
| signed manifest `spec_sha256=0…` | 拒绝 |
| unsigned manifest `spec_sha256=0…` | 单文件仍接受，传入 sibling status 后拒绝 |
| 同 namespace 错误定理名，配原 index | 拒绝 |
| scenario B `assumption_sha256=0…` | 拒绝 |
| 第一位覆盖第二位 | 拒绝 |
| aggregate 错误定理名、output_index | 提供 WordSpec 后拒绝 |
| transfer 错误 `good_lits`、更换 picks | 提供 assumption 后拒绝 |
| assumption picks 乱序 | 拒绝 |
| 缺少 jsonschema | 明确抛出 `ContractError` |

对应实现见 `tests/schema/validator.py:96-111,193-269,418-545,549-618`。

### 尚未闭合的关键问题

**1. 完整身份仍可以整体删除。**

`tests/schema/validator.py:491-504`。

从真实 signed manifest 同时删除三个身份字段，再传入正确的 spec 和 status，仍然接受。`any_identity=False` 导致没有完整身份要求。

真实 status 的内嵌 spec 被替换为 unsigned 后，若另外传入原 signed spec，validator 同样接受。

**2. Transfer 的 good chain 可以伪造。**

`tests/schema/validator.py:446-465`。

取真实经过审计的 `a:0=0`、`c:1=1` 条件收据，保留正确 picks、`good_lits`、身份和 graph，仅修改：

```json
{
  "good_chain": [[0, 0, 0]],
  "good": 0,
  "root": 0
}
```

即使同时提供原始 assumption、spec、raw hash 和 graph，验证器仍然接受。

原因是它只验证单个 AND 局部关系，未验证链是否由要求的 literals 按规定顺序构成，也未核对 graph 的实际输出根。

反方向也有误拒绝。仓库 producer 生成的三项假设 `a:0=0,b:0=1,c:1=1` 已 `rup_checked`，实际链为：

```text
[[362, 3, 360], [360, 6, 12]]
```

validator 却报告 `good cube does not reconstruct from its literals`。参见 `search/transfer_check.py:43-50`，producer 保存的是反转后的链。

**3. F2 不接受多份真实的合法行产物。**

`schemas/row-aliases.schema.json:12-13`、`tests/schema/validator.py:316-340`。

本次已经 audited 的 M1 simple、Booth 和 M4 radix2 产物，分别因真实 `reference_sign` 为 10、521、2 而被 schema 拒绝。该字段实际可以是 AIG literal。

同时，validator 强制行号连续，并在 simple 下要求完整行数，与 `search/run_raw_frontier.py:75-98` 按目标位省略行的行为冲突。

**4. 冻结哈希不一致。**

`docs/M4-F2-freeze.md:53`。

核对 27 项冻结文件，26 项一致，`tests/schema/validator.py` 不一致。

| 来源 | SHA256 |
|---|---|
| 冻结记录 | `ae32912ff30b393e19c272ece415eaf2c0ad437e3fecf6b4f2816b632dca1a85` |
| W3 `2885836` 及当前 HEAD | `c5c97ca626a423f33ab7e1cbacaaa893d968d6e87e4b351590dfe9cfaa8b77b6` |

**F2 不能重冻结。**

---

## M6 — 测试行为改善，G6/G8 仍不足以签收

**Partially，保留 Major。**

### 已修复部分

- `tests/test_signed_mac.py:368-414` 现在检查四个真实 corpus，缺失时明确 skip。
- `tests/test_fixed_mac_certificate.py:28-40,59-72` 明确给出缺失语料原因。
- `tests/test_signed_assumed_mac.py:31-54` 已明确标为 search-only。
- `tests/test_m4_matrix.py:158-164` 证明失败执行 `self.fail()`。

另外，我主动使用失败的 Lean 命令进行故障注入，实际得到 `FAILED (failures=1)`，没有转为 skipped。

### 基线独立重算

| 项目 | 数量 |
|---|---:|
| catalog 分母 | 339 |
| summary records | 64 |
| 本轮具有独立结果维度 | 49 |
| history-only | 15 |
| audited | 35 |
| solver-only | 10 |
| l3 标记 | 68 |
| l3 标记但缺少 summary | 20 |
| 既不在 summary、也非 l3 标记 | 255 |

W4 的分类和来源说明明显改善，计数可以复现。参见 `docs/M4-D-baseline-report.md:48-74`、`tests/baseline_summary.json:1372-1408`。

仍有以下问题：

1. `docs/M4-D-baseline-report.md:264` 的 32-bit PO63 复现命令缺少 `--l3-all`。实际 `--list` 显示 `l3=False, expected=fail`，按 `tests/regression.py:715-722` 不会重跑 Lean。
2. 证据表普遍给出 `cpus=2`，而 35 项 audited 的实际 metadata 为 22 项 `cpus=4`、13 项 `cpus=1`。无法按原预算直接复现。
3. `search/run_word.py:57-64` 仍未传递 aggregate 的 `--lean-seconds`，`tests/regression.py:351-377` 仍部分使用父进程参数作为预算记录。
4. `tests/test_fixed_mac_certificate.py:76-82` 和 `tests/test_signed_assumed_mac.py:44-54` 仍缺少对返回码及实际成功状态的充分断言。
5. `tests/test_m4_w6_dag.py:79-87` 的 `AggregateNthRewriteTest` 自行构造字符串再检查自身，未调用实际 emitter。这是一条新增的空转测试。真实整字重放本次已独立通过。

尚未满足 `docs/M4-plan.md:236,250-254,281-283` 规定的必要证书索引、同预算旧版对照及基线完整性要求。

本次未重跑整个 339 项 catalog，也未重跑 PO31/PO63 的完整高位证明。

---

# 五、Minor 与 Nit

| 编号 | 分类 | 文件与实测证据 |
|---|---|---|
| m1 | **Fixed** | `search/emit_cofactor_transfer.py:428-532,549-553`。对 `legacy_unsigned(4,3,5,0)` 和 `a:0=0` 使用相同参数分别调用 M3 与 HEAD emitter，输出逐字节一致。 |
| m2 | **Not fixed** | `search/run_with_lean.py:109-111`、`search/emit_word_aggregate.py:48-55,396-399`。原 `--fixed` 加 `--assume --no-cert` 命令仍 rc=0。跨 model 在聚合阶段拒绝，缺失 metadata 仍默认 radix8。 |
| m3 | **Partially** | `tests/test_conditional_end_to_end.py:141-149,421-436` 的 swap 案例仍是双方 signed。本人另生成 A-only signed、B-only signed 的 4×1 radix4 条件证书，两者均实际选择 `swap_operands=true` 并通过 `multAssuming` 审计。实现有正面证据，仓库测试仍未落实 mixed 覆盖声明。 |
| N1 | **Not fixed** | `search/run_with_lean.py:30-49`。`reject_unsupported_signed()` 的 docstring 仍描述已经开放的限制，函数仍始终返回。 |
| N2 | **Not fixed** | `docs/M4-final-result.md:86` 仍写 17 个 schema，实际是 16 个 `*.schema.json`。`git diff --check 290afd7..HEAD` 干净，但 `8cd6a8f..HEAD` 仍报告 `search/emit_cofactor_transfer.py:314` 和 CSV 第 1–5 行空白问题。 |

---

# 六、新回归与额外发现

## R1 — W5 改变 legacy unsigned Lean 字节

**New regression / Major，影响 G0、G6。**

位置为 `search/emit_terminal_bound.py:102-104`。

W5 将原始 `omega` 证明无条件替换为 `total_mapIdx_digit`。

我使用相同搜索收据、相同逻辑生成路径，分别重放 `8cd6a8f`、`290afd7` 和当前 HEAD 的 `prepare_lean.py`。

| unsigned MAC | 比较文件数 | HEAD 与 M3 差异 | HEAD 与原审计版差异 |
|---|---:|---:|---:|
| `mac-u-2x3-c4` PO0 | 13 | 1 | 1 |
| `mac-u-2x3-c4` PO5 | 29 | 1 | 1 |

两例差异都只有 **`RawTerminal.lean`**。

新证明在数学上成立，但违反了 `docs/M4-plan.md:52,275,281` 的严格字节兼容要求。W4 的旧版兼容报告不能继续代表 W6 HEAD。

## R2 — W3 新增 simple 行数检查误拒绝合法低位收据

**New regression / Major，影响 G7。**

`tests/schema/validator.py:331-340` 在提供 spec 和 model 后强制完整几何行数。

真实 M3 无 C sparse 的 Bit0 只有一条有效 frontier row，理论完整几何为两条。审计成功，但 validator 拒绝。signed 2×2+C2 的 Bit0 同样出现 1 对 5 的错误。

需要区分搜索阶段的稀疏有效行和证明阶段补齐后的完整行。

## 额外既有缺口 — radix8 fixed MAC 压缩失败

**Not fixed / Major，影响 G3。已确认在 `290afd7` 同样存在。**

复现规格：

```python
fixed_signed(
    2, 2, ['a:0=0'], True, True,
    c_width=2, signed_c=True, layout='compact'
)
```

通过 `_synthetic_aig(spec, 'radix8', False, ...)` 生成单输出最高位电路。独立穷举全部 32 组输入，与 InputSpec oracle 完全一致。

实际搜索报错：

```text
ValueError: Compressor consumes unavailable token
```

位置：

- `search/column_peel.py:54-83`
- `search/run_raw_frontier.py:87-107`

第一个 compressor step 试图在第 4 列消费 `[2,30]`，但 frontier 全局 alias 替换已把重复的 literal 2 替换为 67。两处对同一 reference literal 的解释不一致。

本次额外证书矩阵如下：

| 案例 | simple | radix2 | radix4 | radix8 |
|---|---|---|---|---|
| 2×2+C2 双 signed 宽最高位 | audited | audited | audited | audited |
| 同规格，compact 固定 `a:0=0` | audited | audited | audited | **搜索异常** |

另测 simple 的 C-only signed MAC，审计通过。

---

# 七、最终闸门判定

| 闸门 | 复审结论 | 主要原因 |
|---|---|---|
| G0 兼容快照 | **不通过** | legacy resume、RawTerminal 字节回归 |
| G1 参考数学 | 正面证据充分 | 未发现新增算术错误 |
| G2 signed MAC | **不通过** | B2、B3，指定宽 MAC 正例已闭合 |
| G3 fixed/sparse | **不通过** | radix8 fixed 压缩反例、覆盖不足 |
| G4 条件组合 | **不通过** | B3、transfer validator 缺口 |
| G5 整字 | **不通过** | B1 真实错误签收 |
| G6 集成回归 | **不通过** | 字节回归、测量版本与复现命令问题 |
| G7 F2 | **不通过** | B1/B3、validator 双向错误、冻结哈希不符 |
| G8 Python 基线 | **不通过** | 预算和证据索引尚不完整 |

## 建议的修复顺序

1. **最高优先级**：关闭 B1、B2、B3 的上述实际绕过，加入端到端负例，并要求审计成功标记与本次实际证明身份一致。
2. **第二优先级**：修复 F2 身份整体缺失、transfer chain、row geometry、policy 身份及冻结哈希。
3. **第三优先级**：修复 radix8 fixed 重复 literal 的 alias 一致性，恢复 legacy unsigned 字节兼容。
4. **最后重新测量**：在固定最终 SHA 上重建 G6/G8 证据及可复现命令，保存必要证书产物索引后重冻结。

**最终意见：W2/W5/W6 的主要算术证明成果可以保留，尤其 Dag foundation 值得保留。整个 M4 patch 当前仍不可签收。三个原 Blocker 均未彻底闭合，已有足够的独立反例阻止 M5 启动。**
