# M5 修复线 D2 状态 —— 审计器语义绑定的可靠性 + AIG 解析边界

- **工作树/分支**：`/home/phil/orca/workspaces/affinity_engine/m5-fix-d2`，分支 `guangchenli/m5-fix-d2`，基 `07078f7`。
- **依据**：`docs/M5-fix-d-status.md`（修复线 D 的实现）、`audit/src/audit.cpp` 的 `parse_raw_aig`/`RawAigEval`/`check_raw_semantics`，以及本轮独立复审对新 HEAD 的两条发现：
  1. **阻断**：D 的「从可信 raw AIG 独立重建语义」在输入数 >12 时退化为**抽样**，13 输入电路仅在 `A=B=1` 一个赋值上与 spec 不符仍被签发 `independently_audited=true`（12 输入会枚举 → 拒绝）。
  2. **UBSan**：`ae-audit` 自身 AIG 解析/求值对合法 65 输入电路触发 `mask >> 64` 移位越界；对畸形 AIG 头触发 `n + a` 有符号加法溢出。
- **修复范围**：`audit/src/audit.cpp`、`tests/schema/test_cpp_audit.py`（cpp/bridge 属修复线 E，未动）。
- **CPU 预算**：全程单核（`-j1`、`--jobs 1 --cpus 1`；`AFFINITY_ENGINE_CPUS` 未设；未用 `taskset`；本机 1 个逻辑核）。
- **版本**：GCC 15.2.0、Clang 21.1.8、Lean 4.31.0、CaDiCaL 2.1.3。

---

## 1. 可靠性修复：语义绑定不再建立在抽样上

**根因**：旧 `check_raw_semantics` 对 `inputs ≤ 12` 全枚举，对更大电路取「全 0/全 1 + 256 个 SplitMix64 探针」的**证伪抽样**。抽样不是证明：13 输入电路只要把所有操作数低位设为 1、其余位清零的赋值落在样本外，就会漏判。

**修复**：`check_raw_semantics`（`audit/src/audit.cpp`）改为只用**完备方法**：

1. **小电路全枚举**：当 `inputs ≤ 20`、操作数位宽 ≤ 64 且 `2^inputs · (gates+1) ≤ 2^28` 时，枚举**每个**物理输入赋值，用 `operand_rep`（128 位补码算术，与 `search/input_spec.py` 对齐）复算 `(A*B (+C)) mod 2^result_width` 的第 `result_bit` 位并与 raw 输出逐点比较。13 输入反例在此被穷举命中。
2. **大电路等价性证明（CaDiCaL）**：否则把 raw 输出位与 spec 算术位构造 **miter**——`XOR(raw_output[output_index], (A*B (+C)) >> result_bit & 1)`——用 `AigBuilder`（结构化哈希 AIG 构造器）把 spec 的 `(A*B+C)` 位逐位搭成 AIG（操作数按 signedness 扩展/截断到 `result_width` 位补码表示，普通数组乘法 + 全加器），经 Tseitin 编码成 DIMACS，交给 CaDiCaL 判定：
   - `diff == 0`：结构相同 → 等价，签发。
   - `diff == 1`：恒反 → 拒绝。
   - CaDiCaL **UNSAT**（rc 20）→ 等价，签发；**SAT**（rc 10）→ 找到反例，拒绝。
   - **超时 / UNKNOWN / 求解器缺失 / AIG 不可解析** → **拒绝**（`cannot independently decide …; refusing`）。
3. 大电路支持操作数位宽至 128（旧实现硬性拒绝 >64）；`output_index`/PI 越界仍然独立校验并拒绝。
4. 求解器位置：`AE_CADICAL` / `CADICAL` 环境变量，否则 PATH 上的 `cadical`（与 `scripts/run_cpp.py` 声明的第三方程序一致）。中间产物写入 `<out>/raw-semantics-miter.cnf` 与 `<out>/raw-semantics-sat.log` 供复核。

**为什么这是完备而非抽样的**：全枚举覆盖整个输入空间；miter 的 UNSAT 是 `∀ 输入. raw_output = spec_bit` 的机器可检查证明。两者任一无法完成时一律拒绝，绝不以随机样本代替证明。

---

## 2. UBSan 修复：AIG 解析/求值的编号与位宽边界

- `parse_raw_aig`（`audit/src/audit.cpp`）：
  - 先对 `n,o,a` 做 `0 ≤ · ≤ 2^30` 界定，**之后**才计算 `n + a`，消除畸形头（如 `n=a=2^63-1`）的**有符号加法溢出**。
  - 输出字面量改用 `std::stoull` 与 64 位比较；delta 解码改用 64 位累加并在 `shift ≥ 64` 时判 `oversized AIGER delta`；容忍行尾 `\r`。
- 旧的 `assign_from_mask` 抽样（及其 `mask >> (k-1)` 在 65 输入时 `k-1=64` 的**移位越界**）已整体删除；>64 输入电路改走不依赖位掩码的 miter 路径，或在不满足完备条件时拒绝。

---

## 3. 前后证据（单核）

构建（审计器独立、全量与基一致）：

```bash
cmake -S audit -B audit/build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_AUDIT_INSTALL=OFF && cmake --build audit/build -j1
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_TESTS=ON \
  -DAFFINITY_ENGINE_BUILD_TOOLS=ON -DAFFINITY_ENGINE_BUILD_AUDIT=ON \
  -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root && cmake --build build -j1
```

### 3.1 可靠性反例（13 输入，仅在 `A=B=1` 与 spec 不符）

反例电路：`A,B` 各 6 位，电路 = `(A*B) 的第 11 位`，但在 `A==1 ∧ B==1` 时置 1（该处 `A*B=1` 第 11 位应为 0）。spec `result_width=12, result_bit=11`。

| 二进制 | 命令 | 修复前 | 修复后 |
|---|---|---|---|
| 基线 Release（HEAD `07078f7`） | `ae-audit … --raw wrong13.aig …` | **错签** `rc=0`, `independently_audited=true`, `blocked.reasons=[]` | — |
| 修复后 Release | 同上 | — | **拒绝** `rc=1`, `audited=false`, 理由含 `raw AIG output[0] (1) disagrees with the specification result_bit 11 (0) on an exhaustively enumerated input assignment` |

抽样痕迹（Python 复算旧探针集）：旧 258 个探针命中数 **0**；新全枚举在 8192 个赋值中命中该分歧。正是旧抽样漏判的直接证据。

### 3.2 UBSan（基线 `audit.cpp` 行号）

用同一编译器构 UBSan 版：

```bash
g++ -std=c++20 -O1 -g -fsanitize=undefined,address -fno-sanitize-recover=all \
  -I audit/src audit/src/audit.cpp audit/src/support.cpp -o ae-audit-ubsan
```

| 输入 | 修复前（基线 UBSan） | 修复后（UBSan） |
|---|---|---|
| 合法 65 输入 AIG（PI0&PI1） | `audit/src/audit.cpp:787:55: runtime error: shift exponent 64 is too large for 64-bit type 'long long unsigned int'` | 无报告；`rc=0`（miter 证明等价，签发） |
| 畸形头 `aig 9999999999 9223372036854775807 0 1 9223372036854775807` | `audit/src/audit.cpp:586:53: runtime error: signed integer overflow: 9223372036854775807 + 9223372036854775807 cannot be represented in type 'long long int'` | 无报告；`rc=1`，理由 `cannot evaluate the trusted raw AIG: the raw AIG is not an ordinary combinational binary AIGER` |
| 64 输入匹配电路 / 截断 delta / 超长 delta / 巨量输出数 / 零输入 | （基线 65 输入即崩） | 匹配签发或拒绝，均无 UBSan 报告 |

### 3.3 真实电路相容性（避免误拒真例）

用与基线相同的 toy 命题外壳，指向真实 `examples/fixed_bits` 的 raw+spec：

| 例 | 输入数 | 路径 | 结果 |
|---|---|---|---|
| `and-8x8-multi-ab-8x8` | 12 | 全枚举 | 签发（等价） |
| `and-8x8-mac-multi-c8`（含 c） | 21 | CaDiCaL miter | 签发（UNSAT） |
| `and-16x16-multi-ab-16x16` | 28 | CaDiCaL miter（~30 s） | 签发（UNSAT） |
| `and-32x32-multi-ab-32x32` | 60 | CaDiCaL miter（120 s 上限） | **保守拒绝**：`cannot independently decide … CaDiCaL 'cadical' returned -1; refusing` |

32×32 miter 规模 `p cnf 18286 53591`；该单位乘法器等价性超过时间预算，故按「无法可靠判定者必须拒绝」拒绝，而非抽样放行。

---

## 4. 回归（`tests/schema/test_cpp_audit.py`，新增 4 方法）

| 方法 | 断言 |
|---|---|
| `test_rejects_13_input_mismatch_only_at_a_equals_b_equals_one` | 13 输入、仅在 `A=B=1` 不符 → 拒绝，理由含 `raw AIG output`（基线会错签） |
| `test_rejects_wide_input_mismatch_without_overflow` | 65 输入、输出恒 0 而 spec 为 `PI0&PI1` → 拒绝（走 miter，不溢出） |
| `test_accepts_wide_input_matching_circuit` | 65 输入真 `PI0&PI1`，CaDiCaL 证明等价 → 签发（缺 cadical 时跳过） |
| `test_rejects_malformed_header_without_signed_overflow` | `n+a` 溢出的畸形头 → 拒绝且不溢出 |

（另附 `build_mult_bit_aig` / `wrong_13_input_aig` / `mult_6x6_spec` / `bit_theorem` / `sources_with_total` / `UNIT_SPEC_65` 辅助。）

---

## 5. 命令与结果（单核）

| 项 | 命令 | 结果 |
|---|---|---|
| 审计器回归 | `python3 -m unittest tests.schema.test_cpp_audit -v` | **29 OK**（24.7 s） |
| schema 套件 | `python3 -m unittest discover -s tests/schema` | **195 OK / 43 skipped**（57.7 s） |
| CTest | `(cd build && ctest --output-on-failure)` | **10/10** |
| Clang 语法 | `clang++ --gcc-install-dir=/usr/lib/gcc/x86_64-linux-gnu/15 -std=c++20 -I audit/src -fsyntax-only audit/src/audit.cpp` | rc=0 |
| 审计器独立性 | `nm -C build/audit/ae-audit \| grep -c affinity_engine` | **0** |
| UBSan 边界 | 见 §3.2 | 无报告 |

---

## 6. 变更文件与残余边界

- `audit/src/audit.cpp`：删除抽样，加全枚举 + CaDiCaL miter 两条完备路径与拒绝兜底；`parse_raw_aig` 溢出/越界加固；`run_lean`→`run_command`（同时服务 Lean 与 CaDiCaL）；新增 `AigBuilder`/`operand_word`/`build_result_bit`/`miter_dimacs` 等。
- `tests/schema/test_cpp_audit.py`：新增 4 个回归与相关辅助，13 输入 / >64 输入 / 畸形头全覆盖。

**残余边界（诚实记录）**：
1. 大电路不再抽样，但**CaDiCaL 等价性有时间预算**（默认 120 s/电路）。超过预算的真实大电路（如 32×32 位 63）会被**保守拒绝**——这是有意的可靠性取舍：宁可拒绝也不抽样放行。可提高 `kMiterSeconds` 或改用「生成器证据结构化绑定」根治（后续工作）。
2. `ae-audit` 现在对大电路依赖外部 `cadical` 程序（与 `scripts/run_cpp.py` 声明的第三方求解器一致）；缺失时大电路拒绝，小电路仍可独立判定。
3. 全枚举上限为 `inputs ≤ 20` 且 `2^inputs·(gates+1) ≤ 2^28`；超出即转 miter。
