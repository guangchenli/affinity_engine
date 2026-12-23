# M5 设计决策：可信请求与交付 Lean 定理的语义绑定

**决定采用审计端独占的 Lean 命题接口。** 对每个可信请求 `R`，先在没有证明包的环境中生成唯一的闭合目标 `AEAudit.Claim R`。交付的 `End2End.mult` 或 `End2End.mac` 本身必须证明这个目标。审计器在同一份受控环境里核对声明的来源、精确命题、证明和公理闭包。生成端可以选择证明方法、提供见证数据，不能选择这些数据的解释。

这是针对 `d1c70af`（含 D5、R5）的**设计决定，尚未实现**。下文的 `AEAudit.*`、接口版本 3 和新增文件都是拟议接口。适用范围为库外 `ae-audit` 对原始组合 AIG 和规范 `InputSpec` 的无条件单结果位审计。签发仅覆盖指定 PO 与指定结果位的关系。

| 决策 | 选定方案 | 签发前必须成立 |
| --- | --- | --- |
| 1. 重建 | 从两份可信字节独立生成 Lean 请求值 | 同一版本、同一输入得到同一目标，manifest 只能与其核对 |
| 2. 所有权 | 审计包提供固定语义，封闭模块名和声明名，锁定内容 | 目标的全部定义可追溯到可信安装或本次可信请求 |
| 3. 等价 | 入口精确引用上述目标，Lean 内核验证交付证明 | 检查类型、证明和公理时取到同一条真实入口声明 |
| 4. 对象 | 只读输入快照，每次空目录重编完整依赖图 | 每个导入有唯一且可核验的来源，入口源码在场 |
| 5. 索引 | 原样遵守冻结 F2，在允许的位置记录额外证据 | 冻结 reader 联验通过，另外复核实际源码、对象和请求归属 |

## 为什么 D5 还不够

[初审 §4](M5-audit-report.md) 发现了假 native 桩和位号错配，[第一次复审 §2](M5-reaudit-report.md) 证明了相对名称解析与公理采集可以指向不同声明。第二次复审 §1.1–1.3（`fb87717:docs/M5-reaudit2-report.md`）同时给出了 13 PI 单错、正确电路配恒零语义、真实入口被 `retained` 替代三个反例。第四次复审 §1、§3（`2e88dd0:docs/M5-reaudit4q-report.md`）又验证了两侧一致的非零错误、真实包换绑、旧对象遮蔽和 F2 拒读。后两份报告从对应 Git 提交读取，本分支未收录。

[D5 §1–3、§5](M5-D5-status.md) 已加入 `AigBindCheck`、独立对象目录和 F2 输出调整。[R5 §2–3](M5-R5-status.md) 记录了回归和重锁范围。这些结果要保留，但 `aigEq terminal.source aeSource = true` 的意义取决于实际解析到的 `Aig`、`aigEq`、`denote`。当前 `compile_graph` 的前缀检查放过根模块，还不能限制其他文件向保留命名空间写声明。入口的右边仍引用生成的 `InputSpec.*`。即使独立穷举或 miter 确认了请求为真，也无法从中推出交付声明使用了这些语义。把同名遮蔽逐个加入黑名单不能补上这条推理。

## 1. 从可信请求唯一重建命题

**选定方案。** 审计器独立读取调用方提供的 `--raw` 与 `--spec`，一次快照，同时用于解析、摘要和 Lean 数据生成。信任边界包含审计端解析器、数据到 Lean 常量的编码、固定语义和钉版工具链。禁止链接生成库、执行生成器或从包内 `original-source.hex`、frontier summary、内嵌 spec 反推请求。

1. 沿用并严格执行 [AIGER 解析约束](../audit/src/audit.cpp)。只接受二进制组合 `aig M I 0 O A`，扩展属性只能为零。先限界再计算，要求 `M = I + A`、恰有 O 个合法输出和 A 对可完整解码、只引用先前节点的扇入。符号和注释不改变图，原始摘要覆盖全部字节。构造 `PacSat.Aig` 的 `ninputs/ands/outputs` 字面量，保持门序、极性和 PO 顺序，`aBits/bBits` 为空。禁止解析失败退回默认图。
2. 按 [InputSpec v1](../schemas/input-spec.schema.json) 拒绝重复键、未知字段、错型、非规范字节和显式 null。要求紧凑排序 JSON、`spec_version=1`、`semantics="mod"`。沿用审计端操作数宽度和结果宽度各为 1..128 的边界。每个操作数恰有 width 个低位在前的 bit，`signed` 必须是布尔值。PI 索引在 `[0,I)`，常量严格取整数 0 或 1。C 缺席表示加零。允许固定、重排和复用 PI，按位表读取。要求 `0 ≤ k = result_bit < W = result_width`、`0 ≤ o = output_index < O`，两者独立。
3. 由这两份数据产生只含数据的请求常量 `R`。固定模块为 `AEAudit.Request`，常量全名为 `AEAudit.Request.r_<rawSHA256>_<specSHA256>`，使用两个完整小写摘要。正文为图和规范规格的构造器值，审计端逐字段回读比对。摘要用于身份和防止旧源码静默换绑，实际计算使用正文。固定语义、数据编码和命名规则一起按版本锁定。先生成请求并冻结目标表达式，再接触包内 Lean 模块。

**语义定义。** 以下为数学记法。令 `i : Nat → Bool`，`b(false)=0`、`b(true)=1`。[PacSat.Aig.denote](../toolchain/PacSat/Aig.lean) 在 PI 上以正偶数字面量读取 i。规格的常量位直接取值，不能读取 `i 0` 或 `i 1`。

```text
bitValue(pi(p),i)    = b(i(2*(p+1)))
bitValue(const(t),i) = t
u(X,i)     = Σ[j=0..width(X)-1] 2^j * bitValue(X.bits[j],i)
v(X,i)     = u(X,i) - (if X.signed then 2^width(X) * bitValue(X.bits.last,i) else 0)
v(缺席C,i) = 0
result(R,i) = toNat ((v(A,i) * v(B,i) + v(C,i)) mod 2^W)
bit(x,k)    = decide ((x / 2^k) % 2 = 1)
po(R,i)     = (R.graph.outputs[o]?).map (PacSat.Aig.denote R.graph i)
Claim R     = ∀ i : Nat → Bool, po(R,i) = some (bit(result(R,i), k))
```

乘加在 `Int` 上执行，对正模数取非负余数后才转 `Nat`。A、B、C 分别按规格中的 signed 解释符号位。C 存在性决定 mult/mac。生成端的 swap、radix 和行分解都不能改写目标。保留 Option，越界不会以默认 false 通过。由此规范仅依赖实际 PI，未用输入也受全称量化。

**生成接口与边界。** `build-manifest.json` 继续使用 F2 字段。强制 `source_sha256 = raw_sha256 = SHA256(raw)`、`spec_sha256 = SHA256(canonical spec)`，核对版本、`input_widths=[wa,wb]`、有且仅有 C 时的 `c_width`、`product_bit=k`、`output_index=o` 和所有重复身份字段。若内嵌 spec 则规范化后全等。生成状态只能是 `sources_generated_not_audited`。单入口只准 `audit_theorem`，拒绝 `aggregate_theorem`（包括 null）、条件请求字段、旧身份缺省或冲突。前缀由可信调用参数指定，默认空，按段限制为安全标识符并避开保留名。逐位聚合时强制 `Bit{k}`，普通独立运行的前缀仅作模块隔离。前缀不参与算术。

保留 `check_raw_semantics` 作为独立的必要交叉检查。现有小规模路径在宽度、20 PI 和工作量限制内穷举，其他情况检查等价 miter。结构同一或 UNSAT 才通过 miter，SAT、未知、超时、工具异常均不签发。全程无抽样。通过这一关仍必须有第 3 节的 Lean 证明。

**验收**

- 正例用 `irr-simple-1x1-b0`，目标在 `i 2=true, i 4=false` 时右边为 `some false`，两者都为真时为 `some true`。改变 `i 0`、搜索模型、工作目录或证据顺序，目标表达式不变。另测固定 PI、C-only signed、负积、模截断及 `o ≠ k`。例如 `-1 × 1 + 0` 在 W=5 时结果为 31。
- 反例覆盖缺失或字符串宽度、布尔版本、`c:null`、越界 PI/PO、错误常量位、宽度和摘要冲突、截断 delta 及溢出头。12/13/20/21/65 PI 正常样本通过独立检查，单点错全部拒绝，特别是 6×7 低位仅掩码 65 失败的 13 PI 例。强制求解器返回未知时拒签。

## 2. 支撑定义全部由审计端解释

**选定方案。** 采用封闭命名空间加内容哈希。证明包只交付证明源码、辅助引理和有限的见证数据。审计包不从生成包复制或挑选任何语义实现。即使逐字节相同的第二份模块也拒绝，避免出现两个所有者。

| 所有者 | 内容和边界 |
| --- | --- |
| 可信安装 | Lean 及其依赖、PacSat（含 `Aig`、`Aig.denote`、`aigEq`）、foundation（含 `Original.prefixCheck`、`WeightedTraceGeneric.total`）、固定算术支撑、`AEAudit` 的解释器、`Claim`、组合引理、检查程序 |
| 审计器按请求创建 | `AEAudit.Request` 提供 R 和唯一 raw source。规格求值、乘加、取位、PO 访问全部调用固定实现。此模块不能导入证明包或任何见证 |
| 审计器按证据创建 | `AEAudit.Witness` 将经过结构检查的扩展图和 token 表物化为 `F`、`frontier`。它们是待证明的中间数据，不能进入 R 或 Claim |
| 证明包 | 只在分配给模块的 `AffinityEngine.[P.]Proof.*` 下放置辅助数据、局部计算和证明，在 `AffinityEngine.[P.]End2End` 下交付唯一入口。辅助定义只受其证明支持，不对外定义请求语义 |

**F 和 frontier 的边界。** 原始请求并不唯一决定压缩、行布局或增强图。生成端提交 `augmented.aig` 和 [weighted-frontiers.json](../schemas/weighted-frontiers.schema.json) 等纯数据。审计端核对输入数和 raw 门前缀，校验窗口宽度 `k+1`、列范围、literal 在 **F** 中有效、正重数及展开资源上限。按 `after` 原顺序与重数展开 `(column,literal)`，不去重。允许合法新增门，禁止将增强图用作原始 PO。相同 R 可有不同见证，只有第 3 节的证明能将其结果用于入口。生成端不得再用 `opaque F`、`def frontier`、`abbrev source` 或包内 `product/result/resultNat` 为审计目标提供含义。模型所需的中间算式迁入证明私有空间。

**实施规则**

- 发布时生成随审计包安装的可信清单，覆盖工具链版本、模块名、来源路径、源码和对象 SHA-256、依赖、声明归属、检查程序、statement schema 与冻结策略。清单摘要钉在受信发行物中。启动时按只读快照复核，不能从包内同时取清单和期望摘要。请求和见证模块按本次实际生成字节另记摘要。生产版拒绝自选 `ToyAig`、自定义语义模板及未钉版路径。测试也用真实 PacSat。
- 模块名和 Lean 声明名分两次检查。按 Lean Name 分段比较，保护根本身及其子树，包含 `Init`、`Lean`、`Std`、`PacSat`、`AEAudit`、全部固定模块及其实际声明空间。保留历史 `AffinityEngine.[P.]RawTerminal`、`FreshRawInput`、`InputSpec` 等语义空间，禁止包内补写。模块名 `WeightedTraceGeneric` 与声明名 `AffinityEngine.WeightedTraceGeneric.total` 分别保护。保留检查模块和索引键 `audit`。
- 用受控 Lean 前端在执行前只接受列明的导入、数据、定理及证明语法，再对每个模块实际新增的声明及其所属模块做白名单检查，覆盖私有名还原、别名、自动生成辅助声明和 native 桩。拒绝跨域写入、同名、嵌套仿冒、伪造私有前缀和歧义。编译器辅助声明必须能回溯到允许的父声明。包内不能新增影响解析或执行的 notation、宏、实例、全局属性、初始化器、插件、任意元命令或替代求值实现。拒绝未知扩展。仅靠文件名过滤、源码正则、调整搜索顺序或 `_root_` 限定均不足以落实所有权。

**生成端必须改。** 移除 `--support-dir` 向 rows 复制固定 Lean 文件的行为。将 `BoothMathSign`、`PartialProductModels`、`SignedArithmetic` 随审计包安装。叶证明、terminal、weighted chain 和算术 join 统一导入可信模块，使用受控的绝对常量名。生成端不需要运行 Lean 或读取可信对象。

**验收**

- 正例让 simple 和 radix 两条合法证明使用同一请求，允许 F 不同，目标相同。含超出 raw 范围但属于 F 的合法 literal 可用。删去安装端固定支撑后即使包内有副本也失败。
- 反例分别在根模块 `PacSat.lean`、`PacSat/Aig.lean`、`Lean.lean`、`WeightedTraceGeneric.lean` 和无关文件中尝试提供保留声明。逐个覆盖 `aigEq`、`denote`、`source`、`total`、`F`、`frontier` 和规格函数，含同字节副本、私有或嵌套同名和别名。即使 raw 正确、摘要全部同步、伪定义从未被入口使用也必须在所有权检查处拒绝。替换 schema、支撑源码或仅替换可信对象同样拒绝。

## 3. 交付定理直接证明重建命题

**选定方案。** 入口采用唯一的显式命题常量。可信检查器在加载证明前用固定常量的内核 Name 构造目标表达式 `E = app (const AEAudit.Claim) (const R)`。生成端在类型中使用完整的请求常量名，不能通过一个跨请求同名的默认别名寻找“当前请求”。以下为无 C、空前缀的接口示意，`R` 和 `w` 在交付文件中分别替换为第 1 节的请求常量和本次见证常量的全限定名。

```lean
import AEAudit.Request
import AEAudit.Witness
import AEAudit.Finish
import Proof.Chain
import Proof.Arithmetic

namespace AffinityEngine.End2End
theorem mult : _root_.AEAudit.Claim R :=
  _root_.AEAudit.finish R w
    _root_.AffinityEngine.Proof.Chain.retained
    _root_.AffinityEngine.Proof.Arithmetic.normalized
end AffinityEngine.End2End
```

**生成端如何复用现有链。** 审计包提供已证明的通用组合引理 `finish`。设 `w` 是本次见证，`T(i) = AffinityEngine.WeightedTraceGeneric.total w.F i w.frontier`、`m = 2^(k+1)`。现有 emitter 必须将三个接口改为指向同一 R 和 w 的证明项。

| 证明 | 必须建立的事实 |
| --- | --- |
| `extendsRaw` | `AffinityEngine.Original.prefixCheck R.graph w.F = true`，从 raw 到增强图的相关 literal 用已证明的前缀引理搬运 |
| `retained` | `∀ i, po(R,i) = some (bit(T(i),k))`，左边取原始请求 |
| `normalized` | `∀ i, T(i) % m = result(R,i) % m`，右边取规范规格 |

`finish` 由 `x % m = y % m` 推出 `bit(x,k) = bit(y,k)`，对 `some` 取同余再与 retained 传递，即得 `Claim R`。只需低 `k+1` 位同余，不能要求压缩前沿等于完整的有符号整数。现有 `InputSpec.normalized` 只到模型算式，因此必须补上模型算式到 `result(R,i)` 的逐输入证明，覆盖 PI 布局、固定值、swap、符号扩展和模运算。可复用 signed 的 `resultNat_spec`，仍须把其中的操作数逐个接到 R。`extendsRaw` 用于证明链内部搬运，`finish` 只消费后两项证明。

**签发算法**

1. 从可信前缀 P 和 C 的存在性确定模块 `[P.]End2End` 和唯一全名 `AffinityEngine.[P.]End2End.mult` 或 `.mac`。要求 manifest 的路径、模块、字段与其全等。从最终受控环境按精确 Name 取一次声明，要求为本次入口模块亲自定义、有证明值的公开 `thmInfo`。拒绝仅从依赖导入、别名、同后缀、私有碰撞、公理或额外宇宙参数。
2. 去掉无语义的表达式元数据后，要求声明类型的 Lean `Expr` 与 E 逐节点相同，包括常量身份和层级。不可另加参数、前提、类型类或未解变量。然后由可信检查器直接构造 `checked : E := <该声明的常量>` 交内核检查，禁止略过证明检查。比较的是已绑定到固定定义和本次请求值的完整表达式。无需在包内环境重新解析一段带点记法、实例搜索的目标文本。
3. 交付者若有等价表述，必须在证明内部显式重写到 E，允许 `rfl` 能解决的定义等价。旧类型即使碰巧在这次请求上为真也不能直接签发。独立证明一个真命题、比较打印类型或提供 `P包 ↔ Claim R` 都不足以保证左右两侧逐输入对应。尤其两个真命题总能互推。这里直接统一了最终声明的语义，无需相信包内的等价判定器。
4. 对同一入口常量执行 `Lean.collectAxioms`，含类型、证明及其传递依赖。检查器的 `checked` 只能直接引用它，不能借其他证明完成目标。实际类型、声明所属模块、公理身份、来源与结束计数均由可信检查程序在同一环境输出。拒绝记录缺失、重复、歧义或计数不符。按[冻结策略](../schemas/axiom-policy.json)核对精确全名，只允许三项 core 和逐项通过的 native 桩。核对真实非公理父声明、父证明引用、闭合 `decide … = true` 形状及受信求值重算，拒绝 `sorryAx`、仿冒、公私同名双 ok 和策略字节替换。禁止把包的 `#print` 或编译日志当作裁决通道。保留[既有 native 求值信任边界](M4-audit-native-decide-policy.md)，来源判定不证明桩的历史生成过程。
5. 删除独立 `AigBindCheck` 作为授权依据的路径。入口本身已指定 raw，任何实际用到的搬运证明都在其公理闭包内。保留 D5 的子链诊断，按上表的固定语义单列检查，只有通过其类型与公理检查才标 pass。它无权替代入口。允许直接证明 E 的包不携带加权见证或子链，记录 absent。携带的模块和数据仍统一执行所有权、结构和编译检查。入口依赖的任何错误都不能靠诊断状态豁免。

**验收**

- 正例在真实 `irr-simple-1x1-b0`、`fixed-simple-4x3-a0-b5`、`signed-mac-2x2-c2` 上核对入口名、声明所属模块、E 和公理闭包。前缀实例必须保留完整模块名。对同一 AND 另给一个直接证明 E 的小包，子链 absent 也能通过。
- 反例在正确 AND 请求上令包内两侧同时为零，或同时只看 `i 2`，即使放在合法辅助空间、独立 raw 检查通过，也不能凭该自洽等式获签。只改 RHS、偷换 PO、弱化为 `True`、增加 `False →` 前提都拒绝。将 AND 真包的请求换成 `PI0 × 常数1` 和直通 PI0 电路，同步所有 manifest 摘要而保留交付源码，旧 R 不存在，必须拒绝。
- 让 retained 全通过，仅将真实入口证明换成 `False.elim Unapproved`，类型不变，要求拒签并报告该公理。再测入口改为 retained、依赖文件预定义正确全名、嵌套同名隐藏真实入口、公私 native 双 ok、缺来源或结束记录。均不得获签。仅修改加权见证使原 normalized 不成立时，复用原链必须失败。

## 4. 只从本次源码建立对象闭包

**选定方案。** 采用相互隔离的只读输入、可信安装和每次新建的私有构建目录。沿用 D5 将生成根排除出 `LEAN_PATH` 的原则，取消对固定输出目录清空成功的假设。每次审计分配新的运行标识，不复用生成对象、检查源码、日志或已签发索引。

1. **冻结输入。** 调用方提供允许的证明包根。manifest 的 roots 和 entry 必须解析到包内普通目录和文件，拒绝越界、链接、路径别名及重名。生成端将入口树与 rows 分成两个互不嵌套的源根，移除当前 `[odir, odir/rows]` 双重扫描。由唯一相对路径推导模块名，拒绝重复根、嵌套根、同名源码及含点文件名造成的二义性。entry 必须精确指向对应的 `.lean`，要求实际文件、模块名、声明归属三者一致。
2. **绑定读到的字节。** 对源码和全部外部数据建立只读快照，记录路径、长度、SHA-256。生成端将 `include_str` 依赖的 hex、nodes、CNF、LRAT 等放在包内固定相对路径，并列入清单。禁止动态读文件、指向原搜索工作区的绝对引用和未声明输入。只从快照编译，复核使用的字节。源根中夹带 `.olean`、其伴随对象、动态库或插件直接拒绝。旧输出、用户缓存和原环境路径不可见。
3. **解析依赖。** 使用钉版 Lean 的模块头解析器建立实际导入 DAG，含隐式导入，替代逐行匹配 `import `。每个导入只对应可信清单、本次审计器生成的模块或一份本次生成源码。缺失、重复、循环或未批准的导入即失败。所有交付模块都检查，不能把额外声明藏在未用根里。
4. **隔离编译。** 确认构建目录为空且不与任何输入重叠。重设环境和工作目录，以参数数组调用钉版工具。导入仅可见只读可信工具链与支撑、本次审计模块和本次已成功构建的依赖。禁用任意 `--lean-path`、包提供的 Lean 程序、用户缓存、当前目录回退和生成源根。每模块在隔离进程写私有临时输出，不能修改其他对象、可信报告或索引。仅在成功、归属检查及哈希校验后发布为只读依赖。记录模块名、源码哈希、直接 imports 及对象哈希、工具链身份、实际退出码、日志和本次对象哈希。导入前核对解析路径和哈希。失败阻断下游，不接受残留对象。只有锁定的固定工具链和支撑可以复用。
5. **独立裁决。** 可信检查器从已封存的声明重建环境，在可信基础上按依赖顺序重放生成声明的类型和证明。只接收受限的内核声明数据，不加载包的环境扩展、初始化代码或自带 native 实现。native 重算由钉版工具链从检查过的定义执行。无法安全重放、隔离或复核时拒签。该步防止把“产生了 olean”误当成“声明已被可信内核验过”。

**生成接口与代价。** resume 可复用经重验的原始证据，必须重建证明阶段和审计阶段。源包交付清单列出全部模块、数据和相对引用，不交付对象。审计开销增加，尤其是 bridge 的大依赖图。验收需记录单核耗时和峰值资源，超时不能降级为抽查。

**验收**

- 正例对同一只读包连续审计两次，断言运行目录不同、每个生成模块都重新编译，目标和源码摘要相同。事先在旧输出及环境缓存放置同名对象，不应有一次导入来自这些路径。无需假设两次编译的对象字节必然不同。
- 反例复跑 `stale_olean` 和 `entry_olean_only`。首根旧良性 Dep 对象配次根含未批准公理的 Dep 源码，先因夹带对象拒绝，移除对象仍因真实依赖拒绝。删除入口或任一依赖源码，只在旧输出留对象也拒绝。另测重复根、快照外 `include_str`、对象被替换、编译失败后残留文件、同一输出路径下失败重试。均不得返回先前的成功结果。

## 5. 严格对齐冻结 F2 索引

**选定方案。** 保留 [audit-index.schema.json](../schemas/audit-index.schema.json) 和 [validate_audit_index](../tests/schema/validator.py) 原样。生产审计器在发布前独立执行同等约束及下述额外检查。CI 用原版 Python reader 做独立联验，生产安装无需 Python。升级的是审计端 statement schema 和证明接口版本，F2 无版本变更。

| 位置 | 写入及验收规则 |
| --- | --- |
| 顶层 | 仅写 `entry`、`proof_artifacts`、`blocked`、`independently_audited`、`audit_theorem`、`audit_theorem_type`、`verified_axioms`、`axiom_violations`、`axiom_policy`。拒绝重复 JSON 键 |
| `entry` 与定理 | entry 是相对 roots 推导的模块名，如 `Bit3.End2End`。定理是 manifest 唯一指定的完整 Name。类型来自同一声明，非空，拒绝缺失、占位值和重复类型记录。类型文本仅供展示 |
| `proof_artifacts[模块名]` | 每个源码模块一个键，状态只用 `pass` 或 `failed`。记录本模块的真实源码哈希、退出码、日志及对象哈希。未运行的模块列入 blocked，不伪造 pass |
| `proof_artifacts.audit` | 保留键，状态表示完整裁决。记录可信检查程序的源码哈希。在其内部放 `statement_binding` 和 `subchain`。前者至少记录接口版本、两份请求摘要、k、o、R 全名、目标表达式摘要、可信清单摘要和依赖记录摘要。后者独立记录名称、状态及诊断 |
| `axiom_policy` | 使用批准文件的实际 SHA-256，精确投影 `policy_version`、`core_axioms`、`native_decide_approved`、`native_decide_axiom_pattern`、`native_decide_provenance_required`、`forbidden_axioms`、`reject_all_other`，保持类型与值。内嵌 `native_provenance` 的键集合恰等于 verified 中匹配冻结正则的完整名称，逐项为 `ok`，空集写 `{}` |
| 成功条件 | `blocked = {}`，入口和 audit 都 pass，`verified_axioms` 为规范、无重名的实际闭包列表，`axiom_violations = []`。第 1–4 节及本节检查全部通过才能写 true |

**需要修正的 D5 细节。** [audit.cpp 的索引写入](../audit/src/audit.cpp) 给入口调用 `emit_artifact` 时使用了 `read_text(check)`，其中 check 指向 `AuditCheck.lean`。其他生成模块也被统一写为 pass。实现必须从逐模块编译记录取入口及依赖的实际结果，审计程序另记在 audit。不能从入口或 audit 的某一个返回码推断其他模块通过。冻结 reader 对非空类型做检查，但不会重读入口源码，也不会验证嵌套绑定的真实性。

**发布与失败。** 用独立的 `stage-manifest.json` 绑定本次运行、原始请求、证明清单、版本、证书模式、源码、见证、对象、依赖记录、可信检查程序、日志和索引的相对路径、长度与哈希。先写并复核依赖记录和索引，最后原子发布阶段清单，避免索引与清单互相哈希。消费者只接受本次可信审计进程成功提交的结果，核对请求、入口及清单全部文件。外来清单或旧索引即使哈希自洽也须重新审计。

- 成功才允许退出 0、stdout 和本次 index 同为 true。可归属的审计拒绝退出 1，两处均 false，audit 为 failed 并给出非空阻断原因。入口编译成功但违反公理策略时，入口仍可为 pass。
- 参数、解析、身份无法归属或发布故障退出 2，不发布成功索引或成功清单。不得沿用旧 stdout、索引或日志。调用方须同时检查退出码、对应本次运行的已提交索引和绑定记录。

**生成端与验收。** 生成端只能发布未审计的 manifest 和证据。外层驱动不得把子链、旧 Python 索引、筛选通过或编译成功直接升级为 M5 audited。对真实 unsigned、signed MAC 和带前缀的每份签发结果，CI 从可信输入及实际原件执行以下联验，`status` 存在时一并传入。

```python
spec = validate_input_spec(spec_obj)
validate_build_manifest(manifest, spec=spec, raw_sha256=sha256(raw).hexdigest(), status=status)
validate_audit_index(index, manifest=manifest)
```

- **冻结 reader 应拒绝** 将三个扩展字段提到顶层、错误 entry 或定理名、冲突定理字段、状态 compiled、`blocked={"reasons":[]}` 配 true、缺 audit、空类型、策略替换、native 来源缺项/多项/失败。
- **额外检查层应拒绝** 将入口哈希替换为检查器哈希、其他模块误记 pass、绑定到另一请求的 R、伪造非空类型、篡改对象或依赖记录、仅替换索引后复用旧清单。断言入口哈希等于真实 `End2End.lean` 快照哈希，audit 哈希等于可信检查程序哈希。不能把这组断言归功于冻结 reader。

## 实施范围与迁移顺序

| 受影响文件 | 必须完成的改动 |
| --- | --- |
| [audit/statement-schema.json](../audit/statement-schema.json)、[audit/src/audit.cpp](../audit/src/audit.cpp)、[support.cpp](../audit/src/support.cpp) | 固定 v3 接口、严格解析与常量编码、可信清单、隔离构建及裁决、真实逐模块记录、发布前检查。去掉由外部 schema 字符串拼接目标及 manifest 回退 |
| 拟新增 `audit/lean/AEAudit/{Semantics,Finish,Check}.lean`、[audit/CMakeLists.txt](../audit/CMakeLists.txt)、[顶层 CMakeLists.txt](../CMakeLists.txt)、[build_foundation.sh](../scripts/build_foundation.sh) | 实现规范求值与组合引理、受控前端和内核重放。安装固定依赖并生成可信清单。复用 [PacSat](../toolchain/PacSat/Aig.lean)、[OriginalAIG](../lean-foundation/OriginalAIG.lean) 和 [WeightedTraceGeneric](../lean-foundation/WeightedTraceGeneric.lean)。禁止安装包依赖可变的本机缓存链接 |
| [cpp/src/emit.cpp](../cpp/src/emit.cpp)、[emit_math.cpp](../cpp/src/emit_math.cpp)、[detail/emit.hpp](../cpp/include/affinity_engine/detail/emit.hpp)、[ae_emit.cpp](../cpp/tools/ae_emit.cpp) | 先改模块表、证据相对路径和导入，再改叶、terminal、frontier、retained、normalized 及入口。交付 R 的显式引用、见证数据和证明。停止复制固定支撑，分离源根 |
| [cpp/src/run.cpp](../cpp/src/run.cpp)、[engine.cpp](../cpp/src/engine.cpp)、[workspace.cpp](../cpp/src/workspace.cpp) | SDK 的 `generate_proof_source` 当前以 `WeightedChain.retained` 为终点。要交付可签发包必须接入完整 End2End 生成路径和新清单。仅有子链的产物保持未审计 |
| [run_word.cpp](../cpp/src/run_word.cpp)、[emit_word.cpp](../cpp/src/emit_word.cpp)、[ae_run.cpp](../cpp/tools/ae_run.cpp)、[detail/run.hpp](../cpp/include/affinity_engine/detail/run.hpp)、[run_cpp.py](../scripts/run_cpp.py) | 逐位驱动传原始请求、可信前缀和本次工作区，接入库外审计器，检查提交结果。适配已有混合驱动对 `lean_build_graph.py` 和旧命题的依赖，禁止旧路径兜底 |
| [test_cpp_audit.py](../tests/schema/test_cpp_audit.py)、[test_cpp_emit.py](../tests/schema/test_cpp_emit.py)、[test_cpp_run.py](../tests/schema/test_cpp_run.py)、[test_cpp_engine_p5.py](../tests/schema/test_cpp_engine_p5.py)、[POC](../scripts/m5_fix_audit_poc.py)、[交叉重放](../scripts/m5_p4_cross_replay.py)、[干净安装测试](../scripts/m5_i_clean_env.sh) | 将自带 ToyAig 正例换成真实可信支撑，补齐上列矩阵。旧源码逐字节相同比较只适用于未改接口的部分，新增真实入口、请求和证明归属联验 |

**版本与兼容边界。** 将审计包的 `statement-schema.json` 升到 `schema_version=3`，固定目标及入口命名规则。生成端在独立于 F2 的证明阶段清单中声明 `proof_interface_version=3`，审计端要求版本匹配，不能由该值选择加载哪个检查器。旧版证明源码须重新生成。保留冻结的 `schemas/`、`tests/schema/validator.py`、`search/lean_build_graph.py` 和 Python 参考生成器作为基线。旧包能被旧 reader 读取不代表通过新绑定。

条件入口须另从原始 raw、base 和 picks 构造带前提的命题并验证 cofactor transfer。整字须从原始 word spec 重建 PO 映射、逐位双射与 full/partial 结论。两者在完成各自可信目标前不得通过本单比特接口签发，也不能用若干单比特成功代替总命题。

**交付门。** 先以真实 AND 最小包验证五项正反例，再接入固定输入、signed MAC、宽图、前缀和 bridge。要求失败命中预期检查层，不能用无关编译失败冒充反例通过。复跑 F2 27/27、`AE_F2_REPLAY=1`、真实安装隔离、受影响门及完整集成门，按 [M5 G2/G3](M5-plan.md) 对最终实现和安装包重新锁定并独立复审。R5 的旧记录不覆盖上述变更。当前工作树所有后续验证限单核，驱动使用 `--jobs 1 --cpus 1`，构建和 CTest 用 `-j1`，`AFFINITY_ENGINE_CPUS` 未设或为 1，不改 CPU 亲和性。
