# M2 实施计划：常数输入位（场景 A）

本文是路线图[阶段 2](new_feature_roadmap.md)「常数位场景 A」的落地计划，由
qwen4-max 与 kimi-k3.1-pro 两份独立 file-level 方案经代码复核后综合定稿。文中给出到函数/
调用点的改动清单、接口草图、测试映射与 PR 拆分。

- 需求与语义：[new_feature_constant_input_bits.md](new_feature_constant_input_bits.md)
- 前置里程碑：M0 统一规格层、M1 unsigned MAC（见 [M1-progress.md](M1-progress.md)）

## 1. 范围与语义

**做**：unsigned `A*B` 与 unsigned `A*B+C`，保留单个结果位；A/B（及可选 C）的**任意**
逻辑位可独立为物理 PI 或常量 0/1，且该常量**已在原始 AIG 中生效**（tie-off/cofactor）。
原始 `a_width/b_width/c_width/result_width/result_bit/output_index` 全部保留（不缩宽、
不移位）。SAT/CNF/LRAT 保持无条件；最终定理仍是 `AffinityEngine.End2End.mult` /
`mac`，对全部物理 PI 无条件成立。支持 `simple`/`radix2`/`radix4`/`radix8`、
两种操作数次序（swap）与两种 Booth math-sign。

**不做（阶段 3/4）**：场景 B（PI 仍自由、仅在外部假设下固定，条件定理 `good(i) →`）；
signed×常数整合；多输出/整字聚合；时序累加；把缺失 PO 解释为常量 0。M2 只对上述
情况加**主动拒绝**守卫，不声称支持。因此需求文档测试项 4（条件定理）与本项 signed 部分
留到阶段 3；M2 实现其无条件对应物与 unsigned 部分。

**两种网表形态（需在计划中显式区分）**：

- **keep / 保号布局**：PI 编号不变，被固定的位在 AIG 中仍有一个（悬挂/未使用）PI，
  `n == a_width+b_width+c_width`。
- **compact / 紧凑布局**：被 tie-off 的 PI 已从 AIG 移除、其余 PI 重排，
  `n == 未被规格引用的自由 PI 数 == #free`。

`--fixed` 默认按 **keep** 生成；紧凑/稀疏/重排布局走 `--input-spec` JSON。

## 2. 全局约束与不变量

1. **无需 `SPEC_VERSION` 变更**：M0 的 `search/input_spec.py` 已具备 `BitSource(pi|const)`、
   `Operand`、`spec_sha256`、常量感知的 `sample_operands`/`operand_value`。M2 是管线化，
   不是新语义层；canonical 序列化与哈希语义不变。
2. **不追加任何 `PI=value` unit clause、不引入 guard**：无条件性由最终 SAT/Lean 门禁保证，
   采样从不构成证明。
3. **legacy 行为逐字不变**：连续 unsigned 规格的 canonical JSON、哈希、产物与 Lean 文本
   保持一致；现有回归与 `tests/test_partial_products.py` 字符串断言保持绿色。
4. 无论是否 `--no-cert`，spec 路由一致；`--no-cert` 仍只表示求解器采信
   （`cert_mode:"none"`、`lean_end_to_end:"skipped_no_cert"`）。
5. 压缩器/SAT/CNF/LRAT 核心算法**不需要改**；`sign_tail.normalize_weighted_frontier`、
   `certify_sparse_carry.dimacs`、`booth_candidates.cnf`、`check_terminal`、`aigio.Builder/read`
   已能处理 literal 0/1。

## 3. 数据模型与公共接口（`search/input_spec.py`）

### 3.1 新增

```python
def operand_literals(op): ...
    # -> [op.pu_literal(k) for k in range(op.width)]  （PI literal 或 0/1）

def fixed_unsigned(a_width, b_width, fixed, c_width=None,
                   result_bit=None, output_index=None, layout='keep'): ...
    # --fixed 适配器：从 Operand.contiguous 起，把 (operand,bit) 替换为 BitSource.const；
    # keep 保留原 PI 编号；compact 按 LSB-first A|B|C 重排自由位

def parse_fixed_assignment(text): ...
    # 'a:0=0' -> ('a', 0, 0)

def apply_fixed_bits(spec, assignments): ...

def load_input_spec(path, strict=True): ...
    # 规范 InputSpec.obj() JSON；strict 拒绝未知字段（good/constraints/...）

def sample_batch(spec, count, seed, pi_count): ...
    # -> (assignments, operand_values, packed_physical_pi_vectors)

def sample_assignments(...)   # 已存在
def sample_operands(...)      # 已存在

def lean_operand_word(operand): ...
    # Lean 项：Σ_k bitN(<第 k 位来源>) * 2^k

def lean_input_lits(lits): ...   # 保留 lean_input_word(offset,width) 作为连续快路径

def spec_points(spec, n, count, seed): ...
```

### 3.2 `sample_batch` 契约（关键）

由**同一份 assignment 列表**同时产出：

- `assignments`：覆盖**全部物理 PI** `0..pi_count-1`；
- `operand_values`：每个逻辑 `Operand` 经 `operand_value` 解释（含常量/ signedness）；
- `packed_physical_pi_vectors`：直接来自 assignments 的物理 PI 位向量。

原因：`pack_operand_inputs` 无法保留“**未被逻辑规格引用的物理 PI**”的取值（keep 布局的
悬挂 PI、以及只出现在 AIG 锥内但不属于任何 operand 位的 PI）。因此不能只靠它重建物理向量。

### 3.3 边界修复

`booth_splice.parity_vector`：`size = max(spec.pi_indices(), default=-1) + 1`，避免
全常量、零 PI 规格索引空列表。

### 3.4 解析期拒绝（在创建输出目录、调用求解器之前）

- operand 名非法、位越界（≥ operand width）、值非 0/1；
- `c:` 出现在无 `--c-width`/无 C 的规格；
- **重复且值不同**的 `(operand,bit)`（场景 A 无 guard，矛盾必须在此杀死，避免 `good=false`
  造成的 vacuous proof）；
- `InputSpec.validate(pi_count=n)` 失败、layout 与 `n` 不匹配；
- `--input-spec` strict 模式下的未知字段（`good`/`constraints`/外部 `fixed` 假设）、
  （尽量）重复 JSON key；
- signed 规格进入 M2 管线（`InputSpec` 本身保留 signed 支持，只在 M2 边界拒绝）。

## 4. 参考构造迁移（用 `Operand`/`InputSpec` 取代 `(na,nb,offset)`）

### 4.1 统一接口

```python
samples(spec, size, seed, pi_count)

control_pins(operand, row, stride=3)        # 越界（padding）返回 0
selectors(builder, operand, row, stride=3)
mkref(builder, spec, feature, model='radix8')

operand_layout(spec, swap_operands=False)   # -> (recoder: Operand, data: Operand)
make_rows(builder, spec, swap_operands=False, math_sign_rows=(), model='radix8')
reference(builder, spec, ...)
```

`control_pins` 返回 `operand.pu_literal(k)`（`0<=k<width`），否则 0；这一条同时覆盖 simple
行、radix2/4/8 控制位、常量、非连续 PI 与 swap。

### 4.2 逐文件

- `search/booth_candidates.py`
  - `lp`（第 12 行）在 `control_pins` 内被 `pu_literal` 取代；`control_pins`（37-40）签名由
    `(width,row,offset,stride)` 改为 `(operand,row,stride)`。
  - `selectors`（42）接 recoder `Operand`。
  - `mkref`（55-86）：
    - simple：`b.land(recoder.pu_literal(j), data.pu_literal(k))`；
    - Booth 数据字：`A=[data.bits[i].literal() if i<data.width else 0 ...]`；
    - 控制选择走 recoder。
  - `signatures`/`digits`（88+）：只依赖宽度/几何与样本元组，样本固定感知后**无需改**。
  - `main`：接受 spec（不是 `na,nb,nc`）；去掉 `assert na+nb+nc==n`（143），改
    `spec.validate(pi_count=n)` + layout 检查；第 150 行 `words` 改为物理 PI 向量
    （来自 `sample_batch`）；`results.json`（226-230）增加 `spec` + identity。
- `search/booth_splice.py`
  - `operand_layout`（12-14）由返回 `(w,w,offset,offset)` 改为 `(recoder,data)` 两个 `Operand`；
    调用点：`make_rows`、`reference`、`run`（×2）、`column_peel.run`、`emit_booth_math.main`、
    `emit_math_join.main`。
  - `make_rows`（40-63）：`x=[data.pu_literal(i) ...]`；`selectors(b,recoder,j,stride)`。
  - C 注入 `pi_literal(na+nb+k)`（204）→ `spec.c.pu_literal(k)`。
  - `samples`/`spec` 由请求构造；独立自检用 `result_bit_value(spec, assignment)` 统一。
  - `splice/summary.json`（231-238）写完整 `spec` + identity（供 `column_peel`/`row_pairs`/
    `prepare_lean` 消费）。
- `search/run_raw_frontier.py`
  - `make_frontier(...,na,nb,po,target,nc)` → `make_frontier(...,spec)`；`make_rows(b,spec,...)`。
  - C 注入（105-109）→ `spec.c.pu_literal(k)`，`if lit:` 守卫。
  - `reference_spec`（130）直接用请求 spec，不再按宽度重建；独立仿真用 `sample_batch`。
  - `main`（145-160）加载 `--input-spec`/spec，按 layout 校验 `n`，并向 `booth_candidates`/
    `booth_splice` 透传 spec。
- **易漏调用点**
  - `search/column_peel.py`：从 `S['spec']`（splice summary）重建 `InputSpec.from_obj(...)`，
    不再用 `operand_layout(*S['input_widths'],...)`（34）；fallback sign `2*(recoder+kSign+1)`
    → `recoder.pu_literal(kSign)` 或 0（64）。
  - `search/row_pairs.py`：从 `cfg['spec']` 取 spec；`make_rows(b,spec,...)`；样本流含 C；
    用 `parity_vector(spec,P,n)` 取代 `(wa,wb)` 元组（33-36）；`repairs/summary.json`（113）
    写 identity。
  - `search/peel_miter.py`：同上 spec 路由（84-87，诊断路径）；镜像固定 C 注入。
  - `search/build_simple_examples.py`：在适配边界把 legacy 宽度归一化为 spec；`check_outputs`
    接受 spec，避免遗留 tuple-only 的 `parity_vector` 调用。
  - `tests/test_partial_products.py`：更新到新接口。
- **最高风险点**：`search/prepare_lean.py` 目前按扁平宽度重建 spec、**忽略 `floor['spec']`**
  （28-44），会静默丢掉固定位。必须改为：解析 `floor['spec']`、对 raw `n` 与实际 PO 数校验、
  重算 identity、交叉核对扁平字段；把 spec 喂给 `make_rows` 与所有 emitters（109-113）；
  由 `spec.c is None` 决定 `mult` vs `mac`；把完整 `spec` 写入
  `build-manifest.json`（145-150）。

## 5. 采样器：两类，区别对待

### 5.1 A 类 算术/参考采样（正确性关键）

消费者：`booth_candidates.samples`、`booth_splice.run`、`run_raw_frontier.make_frontier`、
`row_pairs`、`peel_miter`、`build_simple_examples.check_outputs`。统一走
`sample_batch(spec,...)`，使参考签名（`signatures`）与电路仿真（`parity_vector` →
物理 PI 向量）看到**相同**的固定位取值；期望位用 `operand_value`/`result_bit_value`，
不再手写连续 `x,y,z`。模型排名与 alias 覆盖因此保持正确。

### 5.2 B 类 原始 AIG carry/terminal 采样

函数：`carry_samples.sampled`、`carry_sampling.special_vectors`/`make_points`、
`fit_sparse_carry_ranked.make_local_fit` 与顶层 `makepoints`、`find_bracket.dat`、
`probe_terminal_split.choose_cut`。

它们采样的是**物理 PI**，不是逻辑 operand 字；`n` 仍是原始 AIG 输入数。**默认不**约束物理 PI
去模仿逻辑常量（见第 11 节裁决 1）。补一条 `n != a_width+b_width+c_width` 回归，防止将来重新
引入“宽度和 == 输入数”的隐含假设。

可选（keep 布局鲁棒性，非正确性依赖）：

- `carry_sampling`：加 `free_mask`（`spec.pi_indices()` 置位），随机字 `& free_mask`（悬挂 PI
  取 0），special vector 只翻 free PI；保持“恰好 `dim` 个样本”与 train/valid 独立性
  （`tests/test_carry_sampling.py`）。
- `fit_sparse_carry_ranked.bits`：PI `support[v]` 仅对 free PI 置 `1<<v`，避免悬挂 PI 污染
  alias gate 的 syntactic support（`support[v]&~bound` 过滤）。

规格下发：`run_carry_discovery.py`（41-43）可从 `frontier/summary.json['spec']` 生成
`candidate-input/spec.json` 供 fitter 读取（legacy：缺失即视为全部 PI 自由），
`carry_recovery.py` 复用同一目录自动继承；如需预构样本，`carry_samples.sampled(...,points=None)`
接受外部 points，由 `carry_edges.recover_group_expression`（约 136）与 `carry_refine.bridge`
（约 200）传入（把 spec/points 穿进 `Refiner.__init__` 与 `run_edge`）。

## 6. CLI 与适配层

### 6.1 用户接口

```text
--fixed a:0=0 --fixed b:2=1 --fixed c:0=1      # 可重复
--input-spec /path/to/input-spec.json          # 规范 InputSpec.obj()
```

- `--fixed` 与现有宽度/C/结果/PO 旗标组合；要求显式 A/B 宽度，不静默套用 32×32；
  把指定位替换为 `BitSource.const`，其余 PI 编号不变（keep）。
- `--input-spec` 与 `--fixed` 及 legacy 布局/结果选择旗标互斥，且为**权威**；用于紧凑/稀疏/
  重排 PI 布局。

### 6.2 逐文件

- `search/run_with_lean.py`
  - 在 `resolve_tools`/任何求解器调用**之前**解析并校验 spec 参数。
  - 用统一 helper 构造 legacy/MAC/fixed spec。
  - 用 `request.validate(pi_count=n)` + `0 <= output_index < len(outputs)` 取代 `n==inputs`（131）。
  - 把选中请求 canonical 化写成运行产物 `d/input-spec.json`，并把**该文件**透传给
    `run_search.py`、`run_raw_frontier.py`、`booth_candidates.py`、`booth_splice.py`；
    各阶段不再各自重建。
- `search/run_search.py`
  - 接受 `--input-spec`，legacy 旗标作适配器；从 spec 推导 `na,nb`、C 有无、target、output order；
    向 frontier 阶段透传同一 spec；状态元数据由该对象写出。
- `run_example.py`
  - 转发 `--fixed`（读 `outputs.csv` 可选 `fixed` 列，如 `a:0=0;b:2=1`）；`--input-spec` 时
    禁止另选 PO/位，用 `spec.output_index`/`spec.result_bit` 选择并校验 CSV 行；
    `run_with_lean.py` 仍是唯一 spec 构造点；`MODELS` 或补上此前遗漏的 `radix2`。
- `tests/regression.py`：`expand_corpora`/`run_case` 支持 `input_spec`/`fixed` 条目并转发。

矛盾输入必须在搜索前、创建任何证明产物前失败。

## 7. Lean 生成（现状不支持固定位）

现状：`prepare_lean` 读扁平宽度并忽略 `floor['spec']`；`emit_math_join` 显式构造
`legacy_unsigned(...)`（30）；`lean_input_word(offset,width)` 只能表达连续 PI；
`emit_booth_math` 由 offset 生成 `w1`/`aInput`/控制证明；MAC 的 C 在多个 emitter 中被独立
重建为连续输入。

### 7.1 字构造（`search/input_spec.py` + 生成模板）

每个位保留权重 `2^k`：

- PI 位（literal `l ≥ 2`）：`bitN (i l)`；
- 常量位：直接 `bitN false`（0）/ `bitN true`（1）——**不读 `i 0`/`i 1`**（`i : Nat → Bool`
  在 0/1 未约束，误读会破坏无条件性）。

保留连续 `inputNat i off width` 快路径，legacy 输出逐字不变；新增 `lean_operand_word(operand)`/
`lean_input_lits(lits)`。可选的安全写法（qwen 的 `litVal`）：`if l=0 then false else if l=1
then true else i l`。采用直接 `bitN false/true`（更短、无陷阱）。

### 7.2 `search/prepare_lean.py`

- 解析 `floor['spec']`，对 raw `n` 与实际 PO 数校验，重算 identity，交叉核对扁平字段。
- 把 spec 传给 `make_rows` 与所有算术 emitter；在 `proof-source` 下写规范 spec 产物供子进程。
- 由 `spec.c is None` 选 `mult`/`mac`；`build-manifest.json` 写完整 `spec`。

### 7.3 `search/emit_math_join.py`

三处算术区域：

1. `product`：原始 A × 原始 B，用 `lean_operand_word`；仅 swap 时保留 `Int.mul_comm`。
2. `xSpec`（112-139）：按位生成——PI 位 `cases i lit <;> rfl`，常量位 `decide`。
3. MAC：`addend` 来自 `spec.c`；`cNat` 来自 `spec.c.bits[k].literal()`；`cWh`（92-96）
   仅对真 PI 生成 `have h{k}:=pi i ...`、常量位用化简；`cLinear`/`arithC` 其余不变。
4. swap 证明 `Int.mul_comm` 不变。

任意 recoder 来源：把当前单条动态 `cases i (2*(offset+k+1))` 换成按实际来源生成的有限逐位
cases/simp 引理；完全常量 operand **不得**生成空的 `cases`/空假名列表。

### 7.4 `search/emit_booth_math.py`

- `emit_words`：`w1` 由每个 data `BitSource.literal()` 生成，越界补 0（57）。
- `aInput`（102-103）由 recoder 来源生成，而非连续公式。
- `ySpec`（105）用固定感知的 data word；`have h{k}:=pi i l ...`（107）**只对 literal > 1
  的 PI** 生成；常量位把 `Aig.denote_zero` 与 `Aig.denote_one` 加入 simp 集（109）。
- `emit_row`（153）：用固定感知的 `control_pins`；`digitEq` 的 `pi` 引理（267-268）同规则过滤，
  并把 `Aig.denote_one` 加入 `norm_num` 集（269）。
- 把 `n == a_width+b_width+c_width` 断言改为对增强 AIG 的 raw PI 数做 spec 校验。

### 7.5 `search/emit_frontier_bound.py`

C 的 `FreshRawInput.start` token 由 `spec.c.bits[k].literal()` 生成，与搜索前沿及 `cLinear`
一致（37-38，加 `if lit:` 守卫）。

### 7.6 无需改 Lean foundation

`toolchain/PacSat/Aig.lean`、`lean-foundation/LinearTrace.lean`、`FreshBoothBase.lean`、
`BoothArithmetic.lean`、`search/PartialProductModels.lean`、`OriginalAIG.lean`、
Tseitin/LRAT/checker 对 literal 0/1 已通用。**不新增 cofactor transfer / 条件定理层。**
（检查 `PairCheck`/`ListAlias` 对常量 pin 的处理：`wire` repair 可能取 literal 0/1。）

## 8. 身份、产物与 resume

### 8.1 元数据契约

用同一 helper 附加 `spec` + `raw_sha256`/`spec_sha256`/`spec_version`（`proof_identity`）。

| 产物 | 需要 |
| --- | --- |
| `frontier/summary.json` | 已有完整 spec/identity；每次读取校验嵌套一致性 |
| `search/status.json`、顶层 `status.json` | 由 canonical 请求写出（含 `--no-cert`、resume） |
| `proof-source/build-manifest.json` | 增加完整 `spec`，保留三元组；调 Lean 前校验 |
| `frontier/candidates/results.json`、`frontier/splice/summary.json` | 增加完整 spec/identity（供参考/repair 消费） |
| `candidates/candidate-roster.json` | 增加完整 spec（另加已条件复制的三元组） |
| `edges/index.json`、`tail/index.json`、`endpoint/index.json` | 增加完整 spec，要求完整 identity |
| `terminal/result.json` 与 selected `terminal/candidate-N/receipt.json` | 增加完整 spec，校验外层与选中尝试 |
| 其它被消费的 edge/refinement/tail receipt | 三元组足够，按期望 identity 校验 |
| `repairs/summary.json` | 增加 identity |

`run_search.final_edges`：tail-edge 调用当前漏传 `identity`，需补。

在以下处补 expected-identity 检查：`run_carry_discovery.py`、`carry_edges.py`（含 `--extend`，
约 533）、`carry_refine.py`（含 `--extend` 的既有 endpoint 历史）、`check_terminal.py`、
`prepare_lean.py`（对每个被消费的 route receipt，不止 `rup_checked`）、`run_with_lean.py`
（对生成的 manifest）。

### 8.2 resume 精确行为（`run_with_lean.py`，104-118）

1. 对提供的 raw AIG 取哈希。
2. 从 `frontier/summary.json` 载入并校验 `saved['spec']`。
3. 要求嵌套与顶层 `spec_version` 与 `SPEC_VERSION` 一致。
4. 重算 `saved_spec.spec_sha256()`，要求等于 `saved['spec_sha256']`。
5. 要求全部 raw-hash 别名与完整 identity 与 raw 字节、保存 spec 一致。
6. 交叉核对扁平 `input_widths`/`c_width`/`product_bit`/`output_index` 与完整 spec。
7. 无布局参数时按保存 spec 恢复。
8. 显式给出 spec/布局时，构造请求 spec，要求 canonical 对象与 identity 完全一致，否则拒绝；
   固定/非连续 resume 请用完整 `--input-spec` 覆盖，而非逐条重复 `--fixed`。
9. 对 `search/status.json` 与 build manifest 施加同样检查。
10. 拒绝发生在创建 `lean-rebuild-*` 目录之前。

无 identity 回退**仅**适用于真正的连续 unsigned legacy 请求；缺 identity 的嵌套固定 spec、
部分 identity、或对无 identity 记录的固定/MAC 请求一律不得当 legacy 接受。无需 bump
`SPEC_VERSION`。

## 9. 测试映射（对应需求文档 10 项）

| # | 需求 | 测试文件与断言 |
| --- | --- | --- |
| 1 | Builder 常量/反相/常量 PO roundtrip | `tests/test_aigio_constants.py`：`land(0,y)`/`land(1,y)`/`land(x,x)`/`land(x,¬x)`、反相 fanin/PO、显式常量 fanin、PO `[0,1,...]`；经 `Builder.encode`/`aigio.read`/`encode_live` roundtrip 并穷举求值 |
| 2 | 每模型×swap×math-sign，固定 LSB/中/MSB，值 0/1 | 扩展 `tests/test_partial_products.py`：4×3、固定位 `{0,1,3}`、值 `{0,1}`、全 `MODELS×swap×math_sign`；compact 剩余 PI，穷举全部赋值与原结果位 |
| 3 | 所有采样器满足固定位 | `tests/test_constant_sampling.py`：`sample_batch`、`booth_candidates.samples`、splice/frontier/row-pair/peel 用同一批 assignment 且固定位恒定；对 `carry_samples.sampled`/`make_points`/`make_local_fit`/`find_bracket.dat`/`choose_cut` 在 `n≠宽度和` 下断言物理 PI 自由、逻辑常量恒定；扩展 `tests/test_carry_sampling.py` |
| 4 | 条件反例/证明 | **留阶段 3**；M2 守卫 `tests/test_constant_guards.py`：拒绝 `good`/`constraints`；对仍自由的 raw PI 当逻辑常量不产生无条件审计定理 |
| 5 | 常量 PO=0/1 SAT/LRAT/Lean | `tests/test_constant_end_to_end.py`：零 PI、输出 0 与 1 的 AIG，全 tie 的 1×1 规格、product bit 0/1；断言 LRAT 校验、manifest 外层元数据、`lean_end_to_end=="audited"`；另加 no-cert 状态测试 |
| 6 | 整个/两个操作数固定 | 扩展 `test_partial_products.py`：全 tie 4 位 operand × 自由 3 位全 8 值 × 模型/swap/math-sign；两操作数全 tie（零、全一、混合）；扩展 `test_input_spec.py` 的零 PI 赋值/packing/`parity_vector` |
| 7 | 同 AIG 两组固定规格，哈希不同 + resume 拒绝 | 扩展 `tests/test_spec_identity.py`（同 raw 改一个固定位/值 → 不同 `spec_sha256`）；新增 `tests/test_constant_resume.py`：同 spec resume 成功；不同完整 spec 经真实 `--resume-lean` 拒绝；嵌套 spec/hash/version 篡改拒绝；不创建 rebuild 目录 |
| 8 | 混合固定位 + 裁剪输出（signed 部分留阶段 3） | 扩展 `test_partial_products.py`：混合固定位 + retained PO = 原 product bit 5，断言宽度/结果编号不变；CLI 守卫拒绝 signed 固定规格 |
| 9 | 矛盾约束解析期拒绝 | 扩展 `test_input_spec.py` 或新增 `tests/test_constant_cli.py`：重复 `a:0=0`/`a:0=1`、非法位/值、重复 JSON key、未知条件字段均在求解器/产物前失败 |
| 10 | 错误固定规格不可证 | `tests/test_constant_negative.py`：raw `PO=B0`，正确 spec `A=1`、错误 spec `A=0`；正对照可证、错误声明出反例/未闭合且无审计索引；每个非平凡固定位各一个变异，避免 vacuous 负例 |

附加：generalize `tests/test_mac_negative.py` 的子进程 helper（同时读 terminal 与顶层 status）；
补 fixed-C 正例与错误 C 负例；`tests/regression.py::run_case` 与 `tests/regression_cases.json`
支持可选 `input_spec`；certified 与 no-cert 期望分开（no-cert 绝不满足 L3 要求）。

执行层：`tests/regression.py` 的 l1（unittest，`PYTHONPATH=search`）、l2（`--no-cert` screen）、
l3（Lean 审计）；新 catalog 条目 + `--update-baseline`。

## 10. 风险与边界

- **场景 B 被误当 A**：绝不加 PI-value unit clause / guard；被替换 PI 若仍在 PO 锥内，
  无条件 SAT 必须仍可满足。
- **Constant PO / 零 PI**：空候选集、常量前沿、空 Lean 假设列表、零长 PI 向量都需覆盖；
  不因“结论是常量”而绕过 LRAT/Lean。
- **整操作数固定**：Booth 控制位与数据字可能全常量（coverage 0，`auto` 可能平局取 radix8，
  几何仍正确）；不得生成任何 PI 证明或 `cases i ...`。
- **固定 MSB/LSB=1**：保留 Booth 几何与位权；不移位、不缩宽；unsigned MSB 固定 ≠ signed 支持；
  recoder MSB 固定 ⇒ 常量控制位/符号；`padded`（越界补 0）仍成立。
- **错误固定规格**：必须带正对照，避免“因管线崩溃而通过”；采样自洽不是证明。
- **resume 回退**：无 identity 的 legacy 回退不得覆盖固定/MAC 规格。
- **未使用物理 PI**：自由采样并在 Lean 中量化；`output_index` 越界必须拒绝（不得当常量 0）。
- **`--no-cert`**：走固定感知参考/搜索，但仍 `cert_mode:"none"`。
- **固定 C 一致性**：四处需同步——splice 诊断、raw frontier、`FreshRawInput.start`、
  `cLinear`/`addend`/`cWh`。
- **无提前收窄**：宽度/`result_width`/`cov_target`/模窗口/PO 映射保持原值，收窄会破坏 Booth
  几何与 resume 兼容。

## 11. PR 拆分（可独立 review）

1. **spec 解析与共享仿真原语**：`input_spec.py`（严格 loader、fixed-list 适配器、`sample_batch`、
   零 PI 修复）+ 解析/采样单测；无生产哈希/legacy 行为变化。
2. **固定位感知参考构造**：`booth_candidates.py`、`booth_splice.py`、`run_raw_frontier.py`，
   并迁移 `column_peel.py`/`row_pairs.py`/`peel_miter.py`/示例 helper；穷举矩阵与 repair 路径测试。
3. **CLI 传播与 identity/resume**：`run_with_lean.py`、`run_search.py`、`run_example.py`；
   canonical spec 贯穿 candidate/splice/frontier/status；补 roster/index/terminal/manifest 元数据与
   严格 identity 校验；fixed-spec resume 与矛盾输入测试。
4. **Lean emitters**：`prepare_lean.py`、`emit_math_join.py`、`emit_booth_math.py`、
   `emit_frontier_bound.py`；operand 化 Lean 字与 A/B/C 固定位证明；certified 固定样例、常量 PO、
   整/双固定、fixed-MAC 审计。
5. **加固与回归整合**：错误规格负例对照、no-cert 覆盖、raw 物理 PI 采样回归；
   `tests/regression.py`/catalog 支持与代表性 certified 样例；更新 `README.md`、
   `new_feature_constant_input_bits.md` 与本文档（明确场景 A 语义与推迟的场景 B/signed）。

PR2 之后，PR3（`carry_*`/`fit_*`/`find_bracket`/`run_carry_discovery`）与 PR4
（`emit_*`/`prepare_lean`）文件面不相交，可分 worktree 并行；共享 `input_spec.py` 接口在 PR1 冻结。
每个 PR 保持 legacy unsigned 测试；常量 PO 与错误规格测试是最终 soundness 门禁。

## 12. 两方案分歧与裁决

1. **carry 采样是否约束“被逻辑固定的 PI”**
   - qwen：加 `free_mask`，把 keep 布局下的悬挂 PI 掩到 0，fit 的 syntactic support 只含 free PI。
   - kimi：carry 采样器不动，物理 PI 一律自由，因为 `n` 就是剩余自由输入数。
   - **裁决**：紧凑布局下 `n==#free`，两者等价；keep 布局才出现悬挂 PI。默认保持原样（kimi）作
     正确性基线，qwen 的 mask 作为 keep 布局下的**可选**鲁棒性优化（只影响拟合排名，不影响
     SAT/Lean 门禁）。补 `n≠宽度和` 回归。
2. **是否需要 cone 检查拒绝场景 B**
   - qwen：`--fixed` keep 时若被固定 PI 仍在 PO 锥内则拒绝。
   - kimi：无条件 SAT miter 本身即唯一可靠门禁。
   - **裁决**：SAT/Lean 为最终门禁（必须）；cone 检查作为**可选早期诊断**给出更友好报错，
     不作正确性依赖。
3. **Lean 常量位写法**：qwen 用 `litVal`；kimi 直接渲染 `bitN false/true`。
   **裁决**：采 kimi（不读 `i 0/i 1`，更短且无陷阱）。
4. **CLI 旗标命名**：`--spec`（qwen）vs `--input-spec`（kimi）。
   **裁决**：用 `--input-spec`（避免与内部 spec 混淆），内层文件 `input-spec.json`。

## 13. 验收（对应路线图阶段 2）

- 每模型/每 swap 下固定 LSB/MSB/中间位的小宽度穷举通过。
- 所有采样器满足固定位；carry 采样在 `n≠宽度和` 时物理 PI 仍自由。
- 常量 PO 端到端（SAT/LRAT + 独立 Lean 审计）。
- 同图两组固定规格哈希不同，且 resume 拒绝混用。
- 故意错误的固定规格不能被证成（含正对照）。
- legacy unsigned 连续规格行为与哈希不变。
