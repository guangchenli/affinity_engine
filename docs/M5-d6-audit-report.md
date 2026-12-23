# AffinityEngine M5 D6 独立代码审计

**退回。** 审计对象为 2026-12-23 工作树与本地 main 的 `ee96f59ffd2e97f939d493c0fc61cf4248f3046e`。复核 D6 `af77d43` 的实现与 D7 `756f12c`、D7b `81eb65e` 的迁移。按 [设计决定](M5-design-binding.md) 接受审计端独占语义、封闭命名空间和精确入口的设计。只评价实现和迁移。冻结的 `schemas/`、`tests/schema/validator.py`、`search/lean_build_graph.py` 均未改动，不计入成果。

阻断项集中在入口归属、逐模块记录与发布、缺失宽度时异常退出、合法 signed 非最高位证明失败和回放回归。移植范围见 §4，命令与失败重跑见 §5。

## 1. 实测范围

Release 单核构建成功，CTest 10/10，F2 27/27。真实 1×1、固定 4×3 和 signed MAC 2×2 三个请求均经纯 C++ 驱动及独立审计器签发。下文将单例的证明结论、审计器的验收行为和产品迁移完成度分开列示。

| 代号及请求 | W / k / PO | `run_cpp.py` | 源模块数 / 公理数 | 子链 | 输入枚举 |
|---|---|---|---|---|---|
| U · `irr-simple-1x1-b0` | 2 / 0 / 0 | 0，mult | 9 / 27 | pass | 4/4 |
| F · `fixed-simple-4x3-a0-b5` | 7 / 5 / 5 | 0，mult | 30 / 100 | pass | 64/64 |
| S · `signed-mac-2x2-c2` | 5 / 4 / 0 | 0，mac | 28 / 116 | pass | 64/64 |
| B · U 加 `--module-prefix Bit0` | 2 / 0 / 0 | 0，Bit0.End2End.mult | 9 / 27 | **failed** | 4/4 |
| M · `mac-u-2x3-c4` | 6 / 5 / 0 | 2，terminal unclosed | 无 | 未到达 | 未到达 |

前四例 stdout 和索引均为 true，违规列表为空。原版 `validate_input_spec → validate_build_manifest(spec, raw_sha256) → validate_audit_index(manifest)` 全通过。独立按最深根遍历源码，拒绝重复 JSON 键，核对每个模块的文件名、源码 SHA、对象存在性、状态和返回码。四例共 76 个模块，无重复 `rows.*`，入口摘要确为自身，`audit` 摘要确为 `AEAudit/Check.lean`。此结果只覆盖成功样本，失败时的记录见下。

## 2. 独立重建与证明检查

### 2.1 请求、内核类型和所有者

从命令行 raw 与规范 spec 的原始字节分别计算 SHA-256，按顺序填入 `AEAudit.Request.r_<raw>_<spec>`。未取生成端清单中的摘要作期望值。U 与 B 共用第一组。

| 请求 | raw | spec |
|---|---|---|
| U/B | `e80d6420bea09e36b01cce640c605156a732af5eb63eccc97993669a0f77d06b` | `df8a684cc36699dce3353334ac058eead436c5b813c833fc13989e1ee07bebc3` |
| F | `1dda8b14f2dee5ce0c138c18d31c1fe349302db22cb00b324662ee6fb9937b9b` | `9063032fc8c82064658bc7e5192c62421a3e6057cac02d2bb029f55074bb3fb7` |
| S | `d47dde424fd9233da502570af4e69c47ee00e544fbf2c9e17a45b9acc061b231` | `620d91c0c048d30ecd5958f0a44091b30af593472bee75254d0e84b6571dc038` |

`audit/src/audit.cpp:1627–1631,1428–1488,1894–1907,1968–1969` 用这两串字节重建请求。另以 `search/aigio.py:54–79` 解码，逐字段比对审计器的 `ae-support/AEAudit/Request.lean`，包括 PI 数、所有有序门对、全部输出及极性、空 aBits/bBits、W/k/o 和每个操作数的符号、宽度、低位在前的位表及 C 有无。四例一致。设计第 27 行要求的逐字段回读由本次外部复核完成，产品代码生成后直接写文件。

单独启动 Lean，只导入本次对象目录、审计支撑及基础依赖。选取 `AffinityEngine.End2End.mult`、`AffinityEngine.End2End.mac` 或 `AffinityEngine.Bit0.End2End.mult`。以下为 U 的核心检查，`req` 取上表完整 Name，其余例同时替换模块与入口。四次均通过，重新收集的公理全名排序后与各自索引逐项相等。

```lean
-- 在 run_cmd do 内，env ← getEnv
let some (.thmInfo ci) := env.find? `AffinityEngine.End2End.mult | throwError "missing"
let goal := Expr.app (.const `AEAudit.Claim []) (.const req [])
unless ci.type == goal && ci.levelParams.isEmpty &&
    env.getModuleIdxFor? ci.name == env.getModuleIdx? `End2End &&
    (env.getModuleIdx? `End2End).isSome do throwError "entry"
for d in [`AEAudit.finish, `AffinityEngine.End2End.retained,
          `AffinityEngine.End2End.normalized] do
  unless ci.value.getUsedConstants.contains d do throwError "edge"
let axs ← Lean.collectAxioms ci.name
```

另用完整常量名编译 `example : AEAudit.Claim R := <entry>` 及两条独立类型标注，要求 retained 的左侧是 `AEAudit.po R i`，normalized 的右侧是 `AEAudit.result R i % 2^(k+1)`，两者用同一个 `T i = WeightedTraceGeneric.total FreshRawInput.F i FreshRawInput.frontier`。内核类型与要求的两个常量应用精确相等。生成文件中的 `abbrev R` 用在证明内部。入口直接写完整请求常量。产品自身的检查范围见 §3。

### 2.2 从 PO、位表到结果位

- **原图。** `cpp/src/emit_math.cpp:2517–2526,2259–2277,2411–2430,2655–2663` 重算请求名。生成的 `graphEq` 对五个 AIG 字段比较后由 soundness 引理得等式。以 S 为例，`proof/WeightedChain.lean:44–60` 取 PO 0 的 literal 229，通过 bitProof、terminal 和前缀搬运到 total。入口 `proof/End2End.lean:121–138` 经 graphEq、WeightedChain.retained、testBit 的除法等式连接原始 PO。没有用增强图 PO 替代原图。
- **PI 和常量。** `cpp/src/spec.cpp:109–112`、`cpp/src/emit_math.cpp:316–327,2153–2191` 与 `audit/lean/AEAudit/Semantics.lean:57–80` 一致。PI p 取 `i (2*(p+1))`，常量由 Bool 及 Aig.denote_zero/one 解释。U 读 2、4。F 的 A 为 `wordOf i [0,2,4,6]`，B 为 `inputNat i 3 3`，即 8、10、12。A 的零位不依赖 i 0。F 的 `rows/InputSpec.lean:61,80–90` 与 `End2End.lean:52–84` 先取模 128，再以 64 整除 128 得到所需同余。
- **符号。** S 的 `rows/FreshWord.lean:73,133` 与 `rows/InputSpec.lean:60–61,81–116` 给出 wRec=[2,4]、w1=[6,8]、cNat=[10,12]。各自减去 4 乘以 literal 4、8、12 的值，C 的负项在 cLinear 中。见 `End2End.lean:23–116` 逐操作数的 wordOf_wh、符号位分类和 cBridge。乘加在 Int 上完成，先取模 32 再转 Nat。例如置 2、4、6 为真且其余 PI 假，乘加值为 −1，余数 31，所取第 4 位为 1。只有无符号桥用了 `Int.natCast_emod`，S 经 resultNat_spec 和 signedModBridge，见 `cpp/src/emit_math.cpp:2295–2312,2445–2465`。D7b 提交说明把前者也写进 signed 路径，不精确。
- **组合。** `audit/lean/AEAudit/Semantics.lean:83–110` 保留 Option 并用 Nat.testBit，`Finish.lean:21–28` 只用低 k+1 位同余与 retained。独立 Python 按 PI 掩码、扇入顺序及极性求值，按补码和正模数算全部结果，再在 Lean 中逐掩码检查 result 全值、po 及 total 低位。各跑 i 0、i 1 同为 false 和同为 true 两遍，四例均返回 true。真实例的桥在上述范围通过。

### 2.3 支撑文件和声明保护

使用不存在的 `--support-dir` 成功生成 U/F/S/B，遍历整个 proof 均无三份支撑源码。S 的 `rows/FreshRow2.lean:5–6`、`rows/InputSpec.lean:7–8` 直接 import 支撑。C++ 在 `cpp/src/emit_math.cpp:2632–2642` 丢弃该参数，Python 在 `search/prepare_lean.py:406–418` 不再复制。CLI 仍硬性要求非空参数（`cpp/tools/ae_emit.cpp:356–374`）。SDK 仍按 `cpp/CMakeLists.txt:163–171` 安装旧的三份 search 源，注释所说“复制到生成物”已过时。删除复制行为这一项通过。

`audit/CMakeLists.txt:24–34` 安装 lean 目录。审计器 `audit/src/audit.cpp:80–95,1951–2007` 比较源码字节后按序重编。三份文件与 search 原件、各次 ae-support 中副本逐字节一致。下表右列为实际声明空间，审计器分别在第 104–126、396–412、2042–2072 行检查模块与声明。三项均已进入两张表。

| 模块 | SHA-256 | 声明根 |
|---|---|---|
| BoothMathSign | `29ab1dbebd35060fa37bc919c4f17a3bd125ad5a216386abbda977c7ca8d6d0b` | AffinityEngine.BoothMathSign |
| PartialProductModels | `88beabd96e7c04a610805129fb3ec7e96552cbe4481d31c7fc343a22a18a86b7` | AffinityEngine.PartialProductModels |
| SignedArithmetic | `99ae88c249c8ac6ee2cfcd5cbacc8a03a0767809ce3242be3bc28f4259d9d97b` | AffinityEngine.SignedArithmetic |

## 3. 实现发现

### 3.1 高 · 入口来源和字段约束

`audit/lean/AEAudit/Check.lean:28–45,76–100` 确实构造 `.app (.const … []) (.const … [])`，使用 `env.find?`、`ci.isTheorem` 和 `ci.type == E`，并对同一全名收集公理。这比打印类型比对严格。缺失的是设计第 111–114 行的其余验收条件。第 104–115 行已经导出模块归属，`audit/src/audit.cpp:2064–2072` 只消费保留名检查，未断言入口归属，也未要求 levelParams 为空。第 1811–1840 行只检查命名空间与普通后缀，未按 C 的有无选定 mult/mac。第 2012–2023 行没有另建 `checked : E := entry`。

定向结果见 §3.7 的 module 和 suffix，两个反例中命题及证明均不变。额外宇宙参数的普通写法被 Lean 提前拒绝。

### 3.2 高 · 逐模块记录和阶段发布

1. **记录串用。** `audit/src/audit.cpp:457–471` 已取得逐模块 rc，但 2175–2182 行对入口改用 AuditCheck 的 compiled、type_ok、rc 和日志，其他模块不写 log。2204–2207 行又把入口状态当作 audit 状态。最终布尔值实际在 2149 行另算，包含 blocked 及 violations。最小复现见下方 fail、policy。未跑的模块默认 rc=1（325–330 行），依赖失败仍置 done。设计第 148–158 行要求分开记录编译、阻断与整体裁决。
2. **清单路径无法回读。** 直接跑 U，逐条检查 `(audit_dir / file["relpath"]).is_file()`，11 项中仅 AuditCheck.lean 和 lean-audit.log 存在。其余 9 项实际位于 proof 或 proof/rows，例如 `FreshRow0.lean`。F 为 30/32 缺失，S 为 28/30，B 为 9/11。第 425–431、2251–2263 行混用多根相对路径，未标根，清单也没有 index.json、请求源码、证明清单、对象及依赖记录。第 257–263 行直接截断写入，未实现设计第 155 行的复核和原子发布。
3. **绑定不全。** 逐项重算 `proof_artifacts.audit.statement_binding`，版本、两摘要、k/o、R、source 均正确。第 2198–2215 行的 target_sha256 是 UTF-8 文本 `AEAudit.Claim <R全名>` 无换行的摘要，U/B 均为 `3843c623c12a5e2622595c890fac58cf55045776b6f764b75c310f8b97dee233`。trusted_sha256 为表内六份 `相对路径:源码摘要\n` 拼接摘要 `fe3a956acbf7acf238ccffdb8b06b34eaf84e71fe3934e0d96ac1a3e69df02d9`。值可复算，范围局限于六份源码。缺设计第 149 行的依赖记录摘要和第 148 行的逐对象摘要。以 U 的 `index.json` 搜索 olean、依赖字段即可复核。
4. **消费端未联验。** `cpp/src/run_word.cpp:389–405` 忽略 run_command 返回值，仅查 index 是否存在及其中的 true 就写 audited。`scripts/run_cpp.py:148–158` 通过 check=True 还检查进程退出码。两者均未核对阶段清单和绑定。复现时查看 U 或 with-lean 成功输出及对应清单即可，虽无指向 index 的清单项，驱动仍报通过。

### 3.3 中 · 前缀子链误报

最小复现为 B。入口在 `proof/Bit0/End2End.lean:20,74` 使用正确的 `AffinityEngine.Bit0.WeightedChain`。审计器 `audit/src/audit.cpp:1773–1805,1888–1889,1921–1933` 只给入口加前缀，SubchainCheck.lean 第 6–8 行仍引用无前缀的 RawTerminal、FreshRawInput 和 WeightedChain，实测 5 条 unknownIdentifier。第 2091–2106 行只据 Lean 返回码标记子链，未单取公理闭包，也未按声明存在性判断 absent。此诊断不参与入口布尔值，B 的主证明成立。需修正独立诊断。

### 3.4 高 · Python 参考生成迁移破坏原有回放

`search/prepare_lean.py:406–421,431–449` 已改成 v3 源码，不再复制固定支撑。设计第 182 行要求保留 Python 参考生成器作为基线。现有 `search/run_with_lean.py:231–240,512–526` 仍将这些源码交给旧构建图，未建立审计支撑与请求模块。正常机器依赖齐备时，S 的 FreshWord 报 `unknown module prefix 'SignedArithmetic'`，U/F 的 FreshRow0 报 `unknown module prefix 'PartialProductModels'`。这些是编译导入失败，尚未比较入口类型。最小复现用 §5 中的 replay，或单跑 `python3 -m unittest -v tests.schema.test_cpp_emit.PipelineAuditTest`，观察 setUpClass 的 SkipTest。

组合套件在 `test_cpp_audit` 31 个点之后出现 7 个 s。参考流程非零被转为整类跳过的 5 类是 BoothMathAuditTest、CofactorTransferAuditTest、EdgeBoundAuditTest、PipelineAuditTest、PrepareLeanAuditTest（`tests/schema/test_cpp_emit.py:302–305,424–427,624–627,761–763,868–871`）。合计 14 个方法未执行。另两个是未设 AE_BRIDGE_RUN 的 GuardBridgeAuditTest（511–512 行）。`test_cpp_run` 的 WordAggregateAuditTest 因参考整字流程失败整类跳过（`tests/schema/test_cpp_run.py:92–99`），又少执行 4 个方法。unittest 的 8 项跳过混合了整类和单方法。不能把无断言失败的 emit 子集写成全量通过。

### 3.5 高 · SDK 逐位已接入，整字聚合未适配

`cpp/tools/ae_run.cpp:116–127,202–216,240–250` 选择库外 ae-audit。单比特在 `cpp/src/run_word.cpp:352–399` 重写无尾换行的规范请求文件并传 raw、spec、策略、schema、trusted-lean 和可信前缀。word 在 437–478 行逐位复用。实测 with-lean 生成的 AuditCheck.lean 第 6 行引用 U 的真实请求。word 的进程参数包含 `build/audit/ae-audit --manifest …/Bit1/proof-source/Bit1/build-manifest.json … --jobs 1 --cpus 1 --module-prefix Bit1`。旧注释（`cpp/tools/ae_run.cpp:3–6`、`cpp/src/run_word.cpp:3–6`）对逐位路径已过时。

- 最小复现为组合套件中的 `tests.schema.test_cpp_run.RunWordDriverTest`，命令来源 `tests/schema/test_cpp_run.py:286–297`。真实 word-u-2x2-c3-order 的五个 v3 单比特索引均为 true，入口为 `AffinityEngine.Bit{k}.End2End.mac`，k=0..4 对应 PO 4、1、2、3、0。Bit0 的 `End2End.lean:53–77,104` 正确给 C 的 PI 4、5、6 及 Nat 到 Int 的乘加加括号，五份 unsigned MAC 桥均编译。五次子链诊断均有 §3.3 的前缀问题。
- 两红同源。聚合先在 `cpp/src/emit_word.cpp:490–498` 读取旧路径 `Bit0/oleans/Bit0/End2End.olean`，实际在 `Bit0/lean-audit/ae-oleans/Bit0/End2End.olean`，索引还缺 olean_sha256。驱动退出 2（测试第 305 行），未产出 aggregate/word-aggregate-manifest.json（第 315 行 FileNotFoundError）。这里没有专门的 v3 边界拒绝分支。后续重编与总裁决仍写着 Python 构建图（`cpp/src/emit_word.cpp:522–555`、`cpp/src/run_word.cpp:502–552`），本次未执行到。不能把总裁决也算作库外 v3 已迁移。

### 3.6 高 · 缺失操作数宽度时进程异常结束

最小复现为 §3.7 的 missing，取设计第 52 行的缺宽度输入，合法 raw 配去掉 a.width 的规范 JSON。实测子进程 returncode 为 −11，未产生本次 index。应按参数或规格错误受控退出。定位 `audit/src/audit.cpp:688–692,782–787,853–856,1843–1845,1904–1907,1451–1456`。operand_shape 已识别错误并登记 blocked，但生成请求的条件只看 raw_graph.ok，operand_body 仍直接读取缺失字段。应在编码前检查完整请求校验结果。当前 `tests/schema/test_cpp_audit.py:422–429` 测的是清单的 input_widths，不能覆盖此路径。

### 3.7 定向复现输入和结果

复用 `tests/schema/test_cpp_audit.py:72–104,134–181` 的合法常量正例。每行从新目录起步，只做所列改动。以下 Python 是建立可复现目录的最小公共部分，测试辅助代码不需修改。

```python
from pathlib import Path
from tests.schema import test_cpp_audit as T
import json, os
d = Path(os.environ["CASE"])
d.mkdir(parents=True)
t = T.AuditTest()
t.tmp = d
m = t.build_bundle()
entry = Path(m["entry"])
# 在此应用表中单项变动
(d / "build-manifest.json").write_text(json.dumps(m))
```

```bash
build/audit/ae-audit --manifest "$CASE/build-manifest.json" --raw "$CASE/raw.aig" \
  --spec "$CASE/spec.json" --policy schemas/axiom-policy.json --schema "$CASE/schema.json" \
  --out "$CASE/out" --lean /usr/bin/lean --trusted-lean audit/lean --lean-path "$LP" --jobs 1 --cpus 1
```

| 例 | 变动 | 退出及实测 | 对照 |
|---|---|---|---|
| missing | `s=T.spec_obj(True)`，删 `s["a"]["width"]`，写 `T.canonical(s)` 到 spec.json，以 `t.sha(d/"spec.json")` 更新 m 的 spec_sha256 | −11，无索引 | §3.6 |
| module | 将 entry 原样移到同根 Proof/Chain.lean，entry 只留 `import Proof.Chain` | **0，true**。lean-decls.log 明列 `AE_DECLS_END End2End 0`、`AE_DECL Proof.Chain AffinityEngine.End2End.mult` | §3.1，应拒 |
| suffix | 无 C，只将 theorem mult 改名为 mac，同步 m 的 audit_theorem 末段 | **0，true** | §3.1，应拒 |
| univ | 把 theorem mult 改成 `theorem mult.{u}` | 1，Lean 编译报 unused universe parameter | 拒绝正确，未走到检查器 |
| policy | 采用 `tests/schema/test_cpp_audit.py:268–281` 的未批准公理例 | 1，false，violations=[Unapproved]，但 audit=pass、rc=0、blocked={} | §3.2，整体拒绝正确，记录错误 |
| fail | 另加 root/Unused.lean，仅 `example : 0 = 1 := by rfl` | 1，false。compile-1.log 报 Unused，End2End.olean 已生成，入口却记 failed/1，指向不存在的 lean-audit.log | §3.2，错误归因 |
| schema | 仅改 schema.json 的 schema_version 为 2，保持 interface_version=3 | **0，true** | 版本未联验 |
| state | m 的 status 改为 `audited` | **0，true** | 应只允许 sources_generated_not_audited |
| width | m 的 input_widths 改为 [1,1,1] | **0，true** | 应恰为二元 |
| cond | m 新增 `transfer_root=0` | **0，true** | 单比特应拒绝条件字段 |
| decl | 新增 Marker.lean，分别声明 `theorem AffinityEngine.X.auditMarker : True := trivial`，X 依次取 §2.3 三个模块名 | 1，明确列出三条 closed-namespace violation | 声明检查通过 |
| mod-X | 逐次在 root/X/AuditMarker.lean 只写注释 | 三次均 1，分别报告保留模块 X.AuditMarker | 模块检查通过 |

**高 · 版本与清单字段未严格执行。** 对照设计第 45、182 行和 `audit/statement-schema.json:3–11`。代码只强制 m 的 proof_interface_version=3（`audit/src/audit.cpp:1897–1902`），读取外部 schema 时未查两个版本字段或文件摘要（1625、1767–1805 行）。status 只做字符串检查，transfer_root 允许整数或 null，input_widths 只取前两项，c_width 只在字段存在时才核验（1656–1666、1680–1706、1853–1862 行）。这些结果说明输入契约未实现完整。cond 仍是无条件证明，不能据此声称条件命题已获签。

不含 WeightedChain 的直接正例也会生成 SubchainCheck 并标 failed，见 state、width 的诊断。本次未改变任何请求定义来论证设计。对声明名保护的实测限于表内三组公开根。设计要求的私有名还原、辅助名溯源及完整归属检查仍有实现差距，见 `Check.lean:104–115`、`audit.cpp:118–164,189–201,2064–2072` 对打印名和后缀的处理。未把这些静态差距计作另一个实测错误。

### 3.8 高 · signed MAC 非最高位的 normalized 无法编译

S 原例恰有 W=k+1=5。新建合法请求 wide，仅把 W 设为 6，保持 k=4、o=0，原电路仍输出该位。用 §5 的变体命令从头运行。搜索闭合，`ae-audit` 返回 1，仅 End2End 编译失败。具体为 `wide/audit/compile-9.log:174` 指向 `proof/End2End.lean:141:6`。

- `cpp/src/emit_math.cpp:1171–1184` 用 target+1 生成 `InputSpec.normalized`，本例已是 `T % 32 = resultNat i % 32`。
- 同文件 2464–2479 行在 k+1≠W 时先对两端重写，目标变成 `T % 64 % 32 = resultNat i % 64 % 32`。再用原引理时匹配不到 `T % 32`，Lean 报 Did not find an occurrence of the pattern。Python 版本也有这段模板（`search/prepare_lean.py:265–277`）。这是生成端在 D6 单比特范围内的退化，阻塞签发。

## 4. 移植完整性矩阵

“阻塞”指是否单独足以退回本次 D6 实现及 D6+D7 移植。条件与整字另按设计第 184 行标明能力边界。回归门按第 186 行单列。

| 项目 | 事实与归类 | 对签发的影响 |
|---|---|---|
| 请求解释、精确 Expr、基本公理闭包、finish | 已移植。四个代表例独立验证通过 | 代表例通过 |
| 版本、输入失败处理、唯一入口与声明归属 | 部分实现，§3.1、§3.6、§3.7 有复现 | 阻塞 |
| 固定三模块移交与公开根保护 | 已移植。SDK 冗余副本和必填但未使用的参数仍在，§2.3、§3.7 | 冗余项不单独阻塞 |
| 单比特桥和前缀 | U/F/S/B 通过。非最高位 signed 桥未完成，前缀诊断错误 | §3.8 阻塞。子链错误不否定 B 的主证明 |
| AEAudit.Witness、辅助声明迁入 Proof | **实现未完成**。设计第 62–65、101–107 行要求按证据物化 F 和 frontier。实际 `cpp/src/emit.cpp:1099–1106` 仍生成 opaque F、def frontier 和对本地 source 的 extendsRaw。U 的 `proof/FreshRawInput.lean:6–18` 可读，审计器 1977–1979 行编译表无 Witness。实际有加权见证，不能按直接证明的 absent 例处理 | 阻塞加权包迁移验收 |
| 构建与逐模块证据 | 移入独占对象目录和最深根去重已做。第 127–131 行要求的分离根、只读快照、依赖记录、工具链清单与独立重放未完整实现。仍为嵌套 roots、逐行提取 import、直接编译原件和导入 olean（`cpp/src/emit_math.cpp:2682–2689`，`audit.cpp:333–365,380–395,446–465,1940–1950,2012–2023`） | §3.2 阻塞 |
| SDK with-lean / word 逐位 | 已切库外 v3，逐位真实通过。外层缺提交结果联验 | 调用路径通过，消费检查未完成 |
| 公共 Engine | **实现未完成**。设计第 178 行指定的 `generate_proof_source` 仍停在 WeightedChain.retained，保持未审计（`cpp/src/run.cpp:473–498`）。`tests/schema/test_cpp_engine_p5.py:104–111` 正在断言 WeightedChain | 阻塞完整 SDK 移植，不影响单独 ae-emit 的结论 |
| 整字聚合 | **设计边界**。独立 word 目标及证据适配未实现，不能以逐位成功替代。当前失败来自旧路径 | 不单独阻塞无条件单比特，整字不可签 |
| 条件入口 | **设计边界**。cofactor 的无条件入口已变，条件目标和 transfer 组合未迁移（`cpp/src/emit_math.cpp:1966–1985,2707–2754`，`search/prepare_lean_assumed.py:55`） | 不单独阻塞无条件单比特，条件不可签 |
| M 搜索未闭合 | **既有上游搜索限制**。`terminal/result.json` 的 closed_by_external_screen=false。与 `docs/M5-I-status.md:101–105` 记录的 recovery / LP 缺口一致，本次只证实停在 carry，未独立归因到某一拟合器 | 不阻塞 D6，无本例成功证明 |
| RunWordDriverTest 两红 | **迁移回归**。§3.5，同一聚合适配失败，非两次单比特失败 | 阻塞受影响的集成门 |
| AE_F2_REPLAY 条件正例 | 条件目标本身属设计边界。已有 Python 回放失效属迁移回归，不能用边界豁免原有测试 | 阻塞回放门，见 §5 |
| AE_F2_REPLAY 无条件正例与 emit 参考流程 | 原参考接口未保留，已有无条件流程也受影响 | 阻塞回放门 |

## 5. 命令、环境和结果

本机证据与辅助检查放在工作树外的 `P=/var/tmp/d6.Rmk8Un`，运行目录为 `D=/tmp/d6.Rmk8Un`。下列为实际验证命令，按任务归组，重复命令合并，逐次时间、展开参数和退出码见本机 `$P/commands`。临时文件不属于交付。为释放配额，已用过的 SDK 和基础缓存暂存于 `$P/installed`，部分原运行目录归档于 `$P/archive`。只读检查包括 `git status --short --branch`、`git rev-parse HEAD main`、`git log -3 --no-merges --format=%B`、`git diff --stat 08e2804 HEAD`、`git diff --exit-code -- schemas tests/schema/validator.py search/lean_build_graph.py` 和 `lean --version`。起点干净，两个 ref 同 SHA，基线无差异，Lean 4.31.0。

### 5.1 环境与主门

```bash
export P=/var/tmp/d6.Rmk8Un D=/tmp/d6.Rmk8Un
export AFFINITY_ENGINE_CPUS=1 LEAN_NUM_THREADS=1 CMAKE_BUILD_PARALLEL_LEVEL=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export AFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root
export PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain
export PYTHONUSERBASE="$P/user" TMPDIR="$D"
export LP="$PWD/lean-foundation:$PAC_SAT_LEAN_DIR/.lake/build/lib/lean"
for d in "$PAC_SAT_LEAN_DIR"/.lake/packages/*/.lake/build/lib/lean
do
  if [ -d "$d" ]; then LP="$LP:$d"; fi
done
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_NUMERIC_SYSROOT="$AFFINITY_ENGINE_NUMERIC_SYSROOT"
cmake --build build -j1
ctest --test-dir build -j1
ln -s build/cpp/affinity-extract affine-extract
ln -s "$PAC_SAT_LEAN_DIR/.lake/build" toolchain/.lake/build
bash scripts/build_foundation.sh
python3 scripts/freeze_inputs.py --check --out "$P/frozen.json"
python3 -m unittest tests.schema.test_cpp_audit tests.schema.test_cpp_emit tests.schema.test_cpp_run tests.schema.test_cpp_engine_p5
python3 scripts/m5_fix_audit_poc.py
AE_F2_REPLAY=1 python3 -m unittest -v tests.schema.test_artifacts tests.schema.test_f2_bindings.ConditionalResumeIdentityTest.test_genuine_certified_conditional_resume_is_audited
```

- 单核串行，不改 CPU 亲和性。两个临时链接用于兼容测试的固定路径，原有 .lake/packages 链接保留。PacSat 源目录用 `diff -qr --exclude='*.olean' toolchain/PacSat "$PAC_SAT_LEAN_DIR/PacSat"` 核对一致。基础模块在本树重编，安装测试另编。构建、CTest、foundation 和冻结检查均 0。因 `scripts/freeze_inputs.py:278–283` 即使 --check 也会写文件，显式重定向 --out，得到 27/27。
- `search/run_with_lean.py:305–309` 与 `search/lean_build_graph.py:517–521` 会尝试设置亲和性。工作树外的 Python usercustomize 在启动时执行 `if hasattr(os, "sched_setaffinity"): del os.sched_setaffinity`，走原脚本已支持的 AttributeError 路径。对超过 1 的并行参数（包括 `tests/schema/test_f2_bindings.py:904` 硬编码的双核参数），在子 Python 启动时将 argv 中 --jobs、--cpus 后大于 1 的整数改为 1。未改测试文件和判定。clean 脚本在 env -i 下清空环境，用外部 BASH_ENV 给该调用补回 LEAN_NUM_THREADS、OMP_NUM_THREADS、OPENBLAS_NUM_THREADS 三个 1，隔离 PATH 不变。
- 组合 unittest 退出 1，651.073 秒，Ran 50，failures=1、errors=1、skipped=8。按模块观察，audit 31 通过，emit 10 通过及 7 个 s，run 的 with-lean 两项通过、RunWordDriverTest 两红、WordAggregateAuditTest 一个 s，engine_p5 三项通过。POC 退出 0，六组 ALL PASS。POC 的 swapped raw 同时遇到旧入口编译失败和 raw 独立检查失败，不把它另计为通过 Expr 对比的证据。
- 初次选 `TMPDIR=$P`、输出也在 P 时 U/F/S/B 各退出 1，`cpp/src/emit.cpp:275,2079` 限制证据在 /tmp 下，M 退出 2。中止该目录刚启动的 unittest，切换 D 后完整重跑。U 的干净安装完成后 /tmp 用户配额不足，F/S 安装各退出 1，replay 退出 1（1 跳过、1 失败，Errno 122）。紧随的 clean-verify、Bit0 安装回放 emit/audit、variants、wide、swap、swap-verify 分别退出 1、2、2、1、2、1、1，输入或安装未写全。保留这些日志到 `$P/quota`，把已用安装包及大目录依次移出 tmpfs，所有受影响命令以新目录重跑。上述基础设施失败不记产品红项。

### 5.2 代表例和补充检查

以下函数按行展开执行。脚本自身在第 115、122、149 行传入单核参数。

```bash
audit_case() {
  python3 scripts/run_cpp.py "$1" --out "$D/$2" --records "$3" --lean-path "$LP" --support-dir "$P/nonexistent" "${@:4}"
}
U=examples/unsigned_irregular_shape/simple-1x1.aig
F=examples/fixed_bits/and-4x3-a0fixed.aig
S=examples/signed_mac/signed-mac-2x2-c2.aig
R=tests/fixtures/m5i
audit_case "$U" u "$R/irr-simple-1x1-b0"
audit_case "$F" f "$R/fixed-simple-4x3-a0-b5"
audit_case "$S" s "$R/signed-mac-2x2-c2"
audit_case "$U" b "$R/irr-simple-1x1-b0" --module-prefix Bit0
audit_case examples/mac/mac-u-2x3-c4.aig m "$R/mac-u-2x3-c4"
python3 "$P/verify.py" u f s b
python3 "$P/checks.py" missing module suffix univ policy fail schema state width cond decl mod-BoothMathSign mod-PartialProductModels mod-SignedArithmetic
python3 "$P/sdk-read.py"
python3 "$P/variants.py"
audit_case "$S" wide "$D/wide-records"
audit_case "$S" swap "$D/swap-records"
python3 "$P/verify.py" swap
```

- 前五行用例结果见 §1。外部 verify 脚本按 §2 检查并在 `LEAN_PATH="$D/$t/audit/ae-oleans:$D/$t/audit/ae-support:$LP"` 下逐次执行 `lean "$P/Verify$t.lean"`。两次 verify 均 0。checks 退出 0 表示完成 §3.7 的逐项记录，子进程结果按表。SDK 测试临时目录清理前用 `python3 "$P/observe.py"`、`python3 "$P/lastindex.py"` 和 `bash "$P/watch.sh"` 保存检查程序、输入及可取得的日志和索引。sdk-read 退出 0，五份 word 索引与清单逐项通过 F2，with-lean 单例保留请求和检查程序，索引由原测试在清理前断言。
- variants 退出 0。复现时各复制一份 `$R/signed-mac-2x2-c2` 至 `$D/{wide,swap}-records`。wide 仅设 spec.result_width=6。swap 对调 spec.a、spec.b，并设 splice.swap_operands=true。两份均用 `json.dumps(spec,sort_keys=True,separators=(',',':')).encode()` 无换行写 input-spec.json，同步 splice.json 的 spec、spec_sha256，保留 repairs。wide 退出 1，见 §3.8。swap 退出 0，`swap/proof/End2End.lean:23,32,46,55,117` 确实把 R.b 接到 wRec/specA、R.a 接到 w1/specB，再用 Int.mul_comm。28 个模块、116 项公理、全部 64 个输入和内核类型检查通过。原四例均为 swap=false。

### 5.3 安装包隔离

```bash
for c in irr-simple-1x1-b0 fixed-simple-4x3-a0-b5 signed-mac-2x2-c2
do
  BASH_ENV="$P/isolated-env.sh" bash scripts/m5_i_clean_env.sh "$D/clean-$c" "$c"
done
python3 "$P/verify.py" clean-u clean-f clean-s
```

脚本只接受三个 CASE（`scripts/m5_i_clean_env.sh:33–37,102–110,128`），不提供前缀参数。B 在 U 安装完成后从该工作目录复用其搜索证据，单独用安装的两个程序和原隔离 PATH 跑。以下两条都退出 0，类型与 U 相同，入口为 AffinityEngine.Bit0.End2End.mult，子链为 failed。

```bash
W="$D/clean-irr-simple-1x1-b0"
I="$W/inputs"
A="$W/audit"
T="$A/share/affinity_engine/audit"
iso=(env -i PATH="$W/nopy/bin" HOME="$HOME" AFFINITY_ENGINE_CPUS=1 LEAN_NUM_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1)
(
  cd "$W"
  "${iso[@]}" "$W/sdk/bin/ae-emit" prepare-lean "$I/raw.aig" "$W" "$D/clean-bit-proof" \
    --solver /usr/bin/cadical --support-dir "$P/nonexistent" --module-prefix Bit0
  "${iso[@]}" "$A/bin/ae-audit" --manifest "$D/clean-bit-proof/Bit0/build-manifest.json" \
    --raw "$I/raw.aig" --spec "$I/records/input-spec.json" --policy "$I/axiom-policy.json" \
    --schema "$I/statement-schema.json" --trusted-lean "$T/lean" --out "$D/clean-bit-out" \
    --lean /usr/bin/lean --lean-path "$W/foundation:${LP#*:}" --jobs 1 --cpus 1 --module-prefix Bit0
)
```

隔离范围是安装工具的 PATH、工作目录及输入，脚本第 62–79 行仍用外部 PacSat/Mathlib 对象。源码树没有物理搬走。顶层 `CMakeLists.txt:37–42` 递归安装目录，在本机也带入 toolchain/.lake 下的缓存链接，包括本次为测试补的 build 链接。因此实测只证明这种依赖配置下能运行，不能据此宣布独立发行包已锁定。

三个 CASE 最终均退出 0，均为 independently_audited=true、axiom_violations=[]，独立 verify 退出 0，模块数和公理数与 §1 相同。`python3 "$P/installed.py"` 退出 0，另验 B 的 F2、入口 SHA 和类型，三份安装版 ae-audit 与构建版字节相同，三组 SDK 和审计包支撑文件逐字节一致。三个 SDK 的 bin 均无 ae-run，符合 `cpp/CMakeLists.txt:97–99,136–145`，本文对 ae-run 的判断限于构建树混合驱动。此次未跑另设 AE_BRIDGE_RUN 的大例、完整 G2/G3 和发行重锁。

### 5.4 单项复验及差分

```bash
LEAN_PATH="$D/u/audit/ae-support:$LP" lean "$P/Arith.lean"
sed '135,142c\  exact AffinityEngine.InputSpec.normalized i' "$D/wide/proof/End2End.lean" >"$P/WideDiagnostic.lean"
LEAN_PATH="$D/wide/audit/ae-oleans:$D/wide/audit/ae-support:$LP" lean "$P/WideDiagnostic.lean"
python3 search/prepare_lean.py "$U" "$D/b" "$D/py-bit" --solver /usr/bin/cadical --module-prefix Bit0
LEAN_PATH="$D/b/audit/ae-oleans:$D/b/audit/ae-support:$LP" lean -R "$D/py-bit" "$D/py-bit/Bit0/End2End.lean"
```

- 算术复核 0。以 `AEAudit.Semantics` 独立证明一位 signed 常量 1 表示 −1，W=5 时 −1×1 和 0×1 加 signed C=−1 均得 31。位表 [PI1, const 1, PI0, PI1] 分别只置 i 4、i 2 时 u 为 11、6。这里验证的是解释器，未把它计成对应电路的全链签发。临时探针首次因 default 缺少 Request 类型注解退出 1，补注解后重跑。
- wide 的独立副本只替换上述证明步骤，Lean 退出 0，验证 §3.8 的定位。没有改动生成包或产品，此对照不计入候选通过数。
- **中 · Python 前缀拼接遗漏。** B 的 Python 生成退出 0，用 B 已成功编译的依赖单独检查生成入口退出 1。第 1–2 行 import 带 Bit0，第 5 行却是 `open PacSat AffinityEngine.FreshWord`，首错 unknown namespace。C++ 同行正确带 Bit0。见 `search/prepare_lean.py:33–54,59–75,99–112,215–222`，FreshRawInput、InputSpec 也有无前缀引用。首次因归档后 B 实际路径在 /var/tmp，Python 生成、Lean 各退出 1，恢复 B 的 /tmp 实体目录后才得到上述结果。

### 5.5 F2 回放结果

§5.1 中 AE_F2_REPLAY=1 的组合命令退出 1，47.021 秒，7 项中 4 过、3 失败。四个非认证检查通过。失败的两个无条件认证正例为 `tests/schema/test_artifacts.py:142–155,157–171`，均取到子进程退出 2。U 在 FreshRow0.log 第 1 行找不到 PartialProductModels，S 在 FreshWord.log 第 1 行找不到 SignedArithmetic。F2 27/27 只说明冻结摘要匹配。

条件正例在 `tests/schema/test_f2_bindings.py:902–909` 首次认证的第 906 行失败，尚未执行 resume。其 _env 默认把 LEAN 设为相对名 lean（766–768 行），首轮多个模块失败。为排除路径干扰，指定绝对路径重跑并另存同参运行的日志。

```bash
LEAN=/usr/bin/lean AE_F2_REPLAY=1 python3 -m unittest -v tests.schema.test_f2_bindings.ConditionalResumeIdentityTest.test_genuine_certified_conditional_resume_is_audited
LEAN=/usr/bin/lean python3 search/run_with_lean.py "$S" --input-spec examples/signed_mac/spec-signed-mac-2x2-c2.json --assume a:0=0 --jobs 1 --cpus 1 --out "$D/assumed"
```

两命令分别退出 1、2。此时 WeightedChain 通过，唯一直接失败模块为 FreshWord，`assumed/lean-audit/FreshWord.log:1` 明确报缺 SignedArithmetic。D7b 将此归因于旧 reader 的入口类型检查，本次未执行到那一步。原有回放回归需单独处理，和将来实现条件命题是两件事。

## 6. 结论

**退回。** 即使只取设计明确覆盖的无条件单比特，仍有三组独立阻断项。合法 signed 非最高位请求无法生成可编译的证明。审计器未执行入口归属、mult/mac 选择和部分输入约束，且对缺失宽度异常退出。编译、整体裁决和发布清单也不能可靠互证。建议以 §3.7 的原目录测试、§3.8 的 wide 及 §5 的原回放作为修复后的回归门，再核对 Witness 和 SDK 的完整移植。三个代表请求与前缀入口的真实证明通过，这一结果保留。条件和整字目标仍属另行定义的能力，M 的搜索未闭合不计入 D6 证明错误。
