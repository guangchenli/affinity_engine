# M5 修复线 D4 状态 —— AIGER 结构严格性 + 身份/规格字段严格性

- **工作树/分支**：`/home/phil/orca/workspaces/affinity_engine/m5-fix-d4`，分支 `guangchenli/m5-fix-d4`，基 `07bf87c`（`guangchenli/m5-relock3` 的 merge，含 D2 抽样/UBSan 与 D3 定理归属/部分规格校验）。
- **依据**：`docs/M5-reaudit3-report.md`（本工作树不存在；对应独立复审证据根为 `/var/tmp/ae3.cbXsT7F6`，尤其 `boundary.log`、`finalcheck.log`、`double.log`、`stale.log`、`boundary.py`/`finalcheck.py`）、`docs/M5-D3-status.md`、`docs/M5-D2-status.md`、`audit/src/audit.cpp`、`audit/statement-schema.json`、`schemas/axiom-policy.json`、`tests/schema/validator.py`。
- **修复范围**：`audit/src/audit.cpp`、`tests/schema/test_cpp_audit.py`、`scripts/m5_fix_audit_poc.py`（cpp/bridge 其余文件属修复线 E，未动）。
- **CPU 预算**：全程单核（`--jobs 1 --cpus 1`；`AFFINITY_ENGINE_CPUS` 未设（`<unset>`）；未用 `taskset`；CMake/CTest 用 `-j1`；本机仅 1 个逻辑核 `nproc=1`）。
- **版本**：GCC 15.2.0、Lean 4.31.0、CaDiCaL 2.1.3。

---

## 1. 残留 1：三种畸形 AIGER 仍被签发（阻断）

**根因**（复审证据 `boundary.log` 三项 `audited=True`）：`parse_raw_aig` 对结构非法的 AIGER 未拒绝：

1. **`garbage`** = `aig 3 2 0 1 1 bad\n6\n\x02\x02`：头行第五字段之后的非数字尾 token（`bad`）被 `while (header >> extra)` 静默忽略（提取失败即退出循环，从不检查流是否到达 EOF）。
2. **`negative`** = `... \n-18446744073709551610\n ...`：输出字面量用 `std::stoull` 解析，带负号的拼写被折回合法字面量 `6`。
3. **`highdelta`** = `aig 3 2 0 1 1\n6\n\x82` + `\x80`×8 + `\x02\x02`：门 delta 用 64 位累加，`2<<63` 的溢出位被丢弃，把一个实际 65 位宽的 delta 截断回合法值 `2`，于是 `bad first/second fanin` 检查也通过。

**修复**（`audit/src/audit.cpp` 的 `parse_raw_aig`）：

- **头字段/一致性**：头行必须恰好给出 `aig M I L O A`；其后的可选属性字段仅允许为整数 `0`；任何非零属性或非数字尾 token（`if (!header.eof())`）即拒绝。同时把 `M` 也纳入 `[0, 2^30]` 范围检查（`M = I + L + A`，组合不一致即拒绝），并在计算 `n + a` 之前先做范围界定，消除有符号加法溢出。
- **输出字面量**：改用新的 `parse_decimal_u64`（只接受 ASCII 数字，拒绝符号/空白/非数字，且检测溢出），并要求 `0 ≤ literal ≤ 2*M+1`；负号拼写因此被拒。
- **门拓扑与顺序/门数**：每个门 `i`（`I+1..M`）的 delta 在 **128 位**精度下解码并做范围检查——`d0 ∈ [1,2i]`、`d1 ∈ [0,lhs]`，因此 `lhs=2*i-d0`、`rhs=lhs-d1` 必为严格更早的合法字面量（无自引用/前向引用，按序），且循环恰为声明的 `a` 个门（由 `M==n+a` 保证）；超大 delta 无法再截断回合法值。

**前后证据（同一 toy 包，仅替换 raw 字节并同步 manifest 摘要；前＝HEAD 二进制 `cf85eaf2…`，后＝修复二进制 `f13a5710…`）**：

| 畸形输入 | 修复前 | 修复后 |
|---|---|---|
| `aig 3 2 0 1 1 bad\n6\n\x02\x02`（头尾 token） | **rc=0 `audited=true`** | rc=1；`cannot evaluate the trusted raw AIG: the raw AIG header has an unexpected trailing token` |
| `…\n-18446744073709551610\n…`（负输出字面量） | **rc=0 `audited=true`** | rc=1；`…: malformed output literal` |
| `…\n6\n\x82`+`\x80`×8+`\x02\x02`（超大 delta） | **rc=0 `audited=true`** | rc=1；`…: bad first fanin` |

（复现脚本 `/tmp/opencode/d4-quick.py`，前值 `/tmp/opencode/d4-before.txt`，后值 `/tmp/opencode/d4-after.txt`。）

---

## 2. 残留 2：身份/规格字段不严格（阻断）

**根因**（复审证据 `boundary.log` / `finalcheck.log` 多项 `audited=True`，且 F2 校验器同时报错）：

- manifest 侧：缺失**身份字段** `spec_version`/`raw_sha256`/`source_sha256`、**类型错**的 `c_width`（字符串）、`input_widths` 的**非整数元素**、`aggregate_theorem` 的 **null/错误定理名**（与 `audit_theorem` 冲突的定理字段）、**嵌入 `spec`** 与请求 spec 冲突，以及 `audit_theorem` 与 `entry` 模块命名空间不一致——均能通过。
- spec 侧：显式 `result_width: null` 配 `base`（AssumedSpec）折返默认值、primary-input bit 携带多余 `value`、整份 JSON 非规范（缩进/键序）——均能通过。

**修复**（`audit/src/audit.cpp` 新增 `strict_spec_request` + main 内的严格请求校验）：

- **可信请求（manifest）**：必需字段 `source_sha256`/`entry`/`audit_theorem`/`raw_sha256`/`spec_sha256`/`status` 与身份三元 `raw_sha256`/`spec_sha256`/`spec_version` 缺一即拒；`source_sha256`/`raw_sha256`/`spec_sha256`/`assumption_sha256`/`cofactor_sha256` 必须是 64 位小写十六进制；`product_bit`/`output_index`/`c_width`/`root_lrat_wrappers` 必须为整数，`transfer_root` 为整数或 null；`roots` 必须为非空字符串数组；`input_widths` 每个元素必须为正整数；`aggregate_theorem` 出现（含 null）即冲突定理字段拒绝；嵌入 `spec` 必须与请求 spec 逐字节规范一致。
- **审计定理归属**：`audit_theorem` 的命名空间必须等于 `AffinityEngine.<entry 模块路径>`，且可信 schema 的 `entry_namespace` 必须与之一致（消除 manifest.audit_theorem 与 entry/schema 不一致）。
- **可信规格（spec）**：顶层成员集合恰为 `{spec_version, semantics, result_width, result_bit, output_index, a, b, c}`（拒绝 `base` 等未知成员），每个成员**显式 null 即拒**；操作数成员集合恰为 `{width, signed, bits}`；每个 bit 成员集合恰为 `{kind, index}`（pi）或 `{kind, value}`（const），未知 kind/多余成员即拒；此外新增 **canonical JSON** 校验——用 `canonical_json`（复刻 Python `json.dumps(sort_keys=True, separators=(',',':'))`）重现规范字节，要求 `spec` 文件本身即规范字节，且 `manifest.spec_sha256` 记录规范字节的摘要；非规范（缩进/键序）文档即拒。

**前后证据（同一 toy 包，仅单点变异；前＝HEAD 二进制，后＝修复后）**：

| 变异 | 修复前 | 修复后 |
|---|---|---|
| 合法基线 | rc=0 `audited=true` | rc=0 `audited=true`（正对照） |
| 缺 `spec_version` | **rc=0 `audited=true`** | rc=1；`the manifest does not declare an integer spec_version` |
| 缺 `raw_sha256` | **rc=0 `audited=true`** | rc=1；`… does not declare a string raw_sha256` |
| 缺 `source_sha256` | **rc=0 `audited=true`** | rc=1；`… does not declare a string source_sha256` |
| `c_width="bad"` | **rc=0 `audited=true`** | rc=1；`the manifest c_width is not an integer` |
| `input_widths=[1,1,false]` | **rc=0 `audited=true`** | rc=1；`the manifest input_widths elements are not positive integers` |
| `aggregate_theorem='AffinityEngine.End2End.other'` | **rc=0 `audited=true`** | rc=1；`the manifest carries a conflicting aggregate_theorem theorem field` |
| `aggregate_theorem=null` | **rc=0 `audited=true`** | rc=1；同上 |
| manifest 嵌入 `spec` 与请求不一致 | **rc=0 `audited=true`** | rc=1；`the manifest embedded specification disagrees with the requested specification` |
| spec `result_width=null` + `base` | **rc=0 `audited=true`** | rc=1；`… unexpected member "base"` / `… member "result_width" is null` |
| spec pi bit 多一个 `value` | **rc=0 `audited=true`** | rc=1；`operand "a" primary-input bit has an unexpected member "value"` |
| spec 非规范（`indent=2`） | **rc=0 `audited=true`** | rc=1；`… not in its canonical InputSpec form` + `manifest spec_sha256 does not record the canonical specification bytes` |

（以上全部 15 例在修复前均为 rc=0 `audited=true`、修复后均为 rc=1 `audited=false`；见 `/tmp/opencode/d4-before.txt` 与 `/tmp/opencode/d4-after.txt`。）

**真实包不误拒**：对 D3 已签的真实生成包（`/tmp/opencode/m5_i_clean/proof`，manifest=`AffinityEngine.End2End.mult`、原始 canonical spec）用修复二进制运行（`--lean /bin/false` 仅用于跳过 Lean 阶段），`index.json` 的 `blocked` 原因中**不含**任何 `canonical`/`manifest`/`entry` 严格性理由（只有占位 Lean 的 `module … failed to compile`），即法定身份与规格全部通过；其 spec 文件字节与其 `spec_sha256`/规范序列化一致。

---

## 3. 回归（`tests/schema/test_cpp_audit.py`，新增 15 方法）

`build_bundle` 现在以 `json.dumps(spec_obj, sort_keys=True, separators=(',', ':'))` 写 spec（与生产方 canonical InputSpec 一致），`scripts/m5_fix_audit_poc.py` 同步。

| 方法 | 断言 |
|---|---|
| `test_rejects_aiger_header_with_trailing_token` | 头行尾 `bad` → 拒绝（`raw AIG`） |
| `test_rejects_negative_output_literal` | `-…610` 负输出字面量 → 拒绝 |
| `test_rejects_oversized_gate_delta` | 超大 delta → 拒绝（不再截断放行） |
| `test_rejects_missing_manifest_spec_version` | 缺 `spec_version` → 拒绝 |
| `test_rejects_missing_manifest_raw_sha256` | 缺 `raw_sha256` → 拒绝 |
| `test_rejects_missing_manifest_source_sha256` | 缺 `source_sha256` → 拒绝 |
| `test_rejects_noninteger_manifest_c_width` | `c_width="bad"` → 拒绝 |
| `test_rejects_noninteger_manifest_input_widths` | `input_widths=[1,1,false]` → 拒绝 |
| `test_rejects_conflicting_aggregate_theorem` | `aggregate_theorem` 冲突 → 拒绝 |
| `test_rejects_null_aggregate_theorem` | `aggregate_theorem=null` → 拒绝 |
| `test_rejects_embedded_spec_disagreement` | manifest 嵌入 spec 冲突 → 拒绝 |
| `test_rejects_spec_with_assumed_base_and_null_width` | `result_width=null`+`base` → 拒绝 |
| `test_rejects_primary_input_bit_with_extra_member` | pi bit 多余 `value` → 拒绝 |
| `test_rejects_noncanonical_specification` | 非规范 spec 字节 → 拒绝 |

既有 D/D2/D3 回归（换电路、13 输入穷举、65 输入 CaDiCaL miter、signed、UBSan 边界、公理来源/策略、重名模块、入口归属、缺失 `result_width`/`semantics`/`spec_version`、`c:null`、冲突身份字段等）全部保留并通过。

---

## 4. 命令与结果（单核）

构建：

```bash
cmake -S audit -B audit/build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_AUDIT_INSTALL=OFF && cmake --build audit/build -j1
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_TESTS=ON \
  -DAFFINITY_ENGINE_BUILD_TOOLS=ON -DAFFINITY_ENGINE_BUILD_AUDIT=ON \
  -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root && cmake --build build -j1
```

| 项 | 命令 | 结果 |
|---|---|---|
| 审计器回归 | `AE_AUDIT=$PWD/build/audit/ae-audit python3 -m unittest tests.schema.test_cpp_audit -v` | **51 OK**（47.3 s） |
| schema 套件 | `AE_AUDIT=$PWD/build/audit/ae-audit python3 -m unittest discover -s tests/schema` | **203 OK / 15 skipped**（83.5 s） |
| 主套件 | `PYTHONPATH=search PAC_SAT_LEAN_DIR=… AE_AUDIT=$PWD/build/audit/ae-audit python3 -m unittest discover -s tests` | **627 OK / 62 skipped**（215.6 s） |
| 差分 | `python3 -m unittest discover -s tests/differential` | **17 OK**（0.6 s） |
| CTest | `ctest --test-dir build -j1 --output-on-failure` | **10/10** |
| Auditor POC | `python3 scripts/m5_fix_audit_poc.py` | **ALL PASS**（8/8） |
| 审计器独立性 | `nm -C build/audit/ae-audit \| grep -c affinity_engine` | **0** |

畸变前后对照脚本：`python3 /tmp/opencode/d4-quick.py`（`AE_BIN` 指向前/后二进制）。

---

## 5. 变更文件与残余边界

- `audit/src/audit.cpp`：`parse_raw_aig` 严格头/输出/delta 校验（`parse_decimal_u64`、128 位 delta、`header.eof()`、`M` 范围）；新增 `canonical_json`/`canonical_string`（复刻 Python 规范 JSON）；新增 `strict_spec_request` 与 main 内的严格 manifest/身份/嵌入 spec/命名空间校验；防御式读取缺字段（拒绝而非异常）。
- `tests/schema/test_cpp_audit.py`：canonical spec 写入 + 15 个 AIGER/身份/规格严格性回归。
- `scripts/m5_fix_audit_poc.py`：spec 改为 canonical 写入。

**残余边界（诚实记录）**：
1. `parse_raw_aig` 仍**忽略门之后的可选 AIGER 符号表**（`examples/` 真实文件多数带 `i0 …`/`o0 …` ASCII 符号行）。电路的输出/门/拓扑已严格校验；符号表既非电路结构也不影响语义，未纳入本次拒绝面。
2. spec 的 canonical 校验复刻 Python `ensure_ascii` 对非 ASCII 码位的 `\uXXXX` 转义；当前 InputSpec 字段仅为 ASCII，若未来引入非 ASCII 名称需复核转义等价。
3. 关于 `InputSpec.<fn>` 与可信 spec 算术的 ∀-等价仍属 D 线残余（见 D3 §5），不在本线范围；候选锁定、P4.8 交叉重放、G0/G3 门控与最终候选锁亦不在本线范围（cpp/bridge 其余文件由修复线 E 负责）。
</content>
