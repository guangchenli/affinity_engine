# M5 修复线 D 状态 —— 审计器语义（可信 raw AIG + 可信 spec 独立重建）+ 可信命题绑定

- **工作树/分支**：`/home/phil/orca/workspaces/affinity_engine/m5-fix-d`，分支 `guangchenli/m5-fix-d`，基 `22c51e2`（复审报告与补丁落地的 merge）。
- **依据**：`docs/M5-reaudit-report.md` §2、§6、`docs/M5-reaudit-fixes.patch`、`audit/src/audit.cpp`、`audit/statement-schema.json`、`search/lean_build_graph.py`。
- **修复范围**：只处理补丁中 `audit/src/audit.cpp`、`audit/src/support.hpp`、`tests/schema/test_cpp_audit.py` 三个文件（cpp/bridge 属修复线 E，未动），并补上补丁未解决的**关键阻断**：`ae-audit` 必须从**可信 raw AIG + 可信 spec** 独立重建预期语义。
- **CPU 预算**：全程单核（`--jobs 1 --cpus 1`；`AFFINITY_ENGINE_CPUS` 未设；未用 `taskset`；CMake/CTest 用 `-j1`；本机仅 1 个逻辑核）。

---

## 1. 补丁应用（逐项核对）

```bash
git apply --check --include=audit/src/audit.cpp --include=audit/src/support.hpp \
  --include=tests/schema/test_cpp_audit.py docs/M5-reaudit-fixes.patch   # CHECK OK
git apply        --include=audit/src/audit.cpp --include=audit/src/support.hpp \
  --include=tests/schema/test_cpp_audit.py docs/M5-reaudit-fixes.patch
```

补丁 SHA-256 `3086529f3939c541b5888324407a3956cc175e10e1cd3145548f07c1a1abb536`。
`git diff` 逐项核对（hunk → 作用）：

| hunk | 内容 | 结论 |
|---|---|---|
| `audit.cpp` `-<set>` / `collect_modules base(root)` | 去掉未用 `<set>`；模块根改为字面 root | 已落 |
| `compile_graph` 重名检测 | 同模块名在多个根出现即 `ambiguous generated module` 并清空 sources | 已落（覆盖重复源根） |
| `native_provenance_verdict` 改精确匹配 | 只认**完整声明名**的来源，另有 `_private…` 同名折叠即 `ambiguous`（**同名同判定碰撞**即使两个判定都是 ok 也拒绝） | 已落 |
| `main` 固定策略整文件 SHA | 与冻结 `schemas/axiom-policy.json` 摘要 `95444df3…` 一致，改默认字段/排版即拒 | 已落 |
| `main` 入口 `_root_.<theorem>` | 去掉 `namespace AffinityEngine.AuditReconstruction`，入口与 `collectAxioms` 落在**同一根声明**（复核 `nested_false`） | 已落 |
| `support.hpp` `Jv(); inline Jv::Jv()=default;` | 先声明后补定义，Clang 下递归 `Jv` 对象存储完整 | 已落（`clang++ -fsyntax-only` rc=0） |
| `test_cpp_audit.py` 新增 4 方法 | `same_verdict_collision` / `shadowed_entry_theorem` / `duplicate_entry_module` / `policy_with_changed_default` | 已落 |

策略文件当前 SHA-256 实测 `95444df3994a3da4969a6e60f07e3902057f3d8fa77182cb672ab0776044dc81`，与补丁内固定值一致。

---

## 2. 关键阻断修复：从可信 raw AIG + 可信 spec 独立重建语义（补丁未解决）

**根因**（复审报告 §2.1 第 3 项）：命题仍然**只引用生成方**提供的 `source`/`F`/`frontier`/`total`（`audit.cpp` 原 `682–696` 行）。可信位号/输出序与摘要匹配无法证明这些定义对应**原始电路**。只把 `--raw` 换成恒零 AIG 并同步生成器可改的 manifest 摘要，旧乘法证明照样签发。

**修复**（`audit/src/audit.cpp`，新增 `parse_raw_aig` / `RawAigEval` / `SpecOperand` / `operand_rep` / `check_raw_semantics`）：`ae-audit` 现在**自己解析可信 raw AIGER 字节**（不链接 `libaffinity_engine`），按**可信 spec** 的操作数位映射到 PI、按操作数宽度与 signedness 求 `(A*B (+C)) mod 2^result_width` 的 `result_bit`，并与 spec 选定的 `output_index` 输出位逐探针比较：

- 小电路（`inputs ≤ 12`）**枚举全部**输入；大电路取全 0、全 1 及 256 个确定性 SplitMix64 探针（可复现）。
- 任一探针 raw 输出位 ≠ spec 期望位 → 拒绝（`the trusted raw AIG output[...] (...) disagrees with the specification result_bit ...`）。
- 同时独立校验：`result_width∈1..128`、`result_bit<result_width`、`output_index < raw 输出数`、spec 引用 PI 不越界。
- 该总控与 Lean 类型检查**正交**：即使 Lean 命题型检通过、公理干净，只要 raw AIG 语义不实现 spec 即拒绝，因此**不再仅引用**生成方的 `source/F/frontier/total`。

签名运算与 `search/input_spec.py` 的 `operand_value`/`result_value` 对齐（补码按 128 位算术取模）。

**与真实链路的相容性核对**（避免误拒真例）：

```bash
# 独立镜像（Python 复算 spec 语义），对真实 AIG 逐探针比对
#   examples/fixed_bits/and-4x3-a0fixed.aig    + spec-a0fixed.json      -> 0 不一致
#   examples/fixed_bits/and-8x8-multi-ab-8x8.aig + spec-multi-ab-8x8.json -> 0
#   examples/fixed_bits/and-16x16-radix8-a0-16x16.aig + spec-...          -> 0
#   examples/signed_mac/signed-mac-2x2-c2.aig  + spec-signed-mac-2x2-c2.json -> 0
#   /tmp/opencode/m5fixlock/bridge-run/proof-source/Bit0/original-source.hex
#       (bridge-radix8-area-high-b63 的 raw，32×32，result_bit=63) -> 0
```

（signed 例子使用 `search/input_spec.py` 的符号语义复算，全部一致；确认修复不会误拒既有 signed/bridge 案例。）

---

## 3. 回归（`tests/schema/test_cpp_audit.py`，新增 5 方法）

| 方法 | 断言 |
|---|---|
| `test_accepts_raw_matching_spec` | 真 AND 电路符合 1×1 规格 → 正对照签发，`blocked.reasons==[]` |
| `test_rejects_swapped_zero_raw_circuit` | **换电路负例**：raw 换恒零 AIG（`aig 2 2 0 1 0\n0\n`）、源码/规格/定理不变、同步 manifest 摘要 → 拒绝，理由含 `raw AIG output` |
| `test_rejects_semantically_different_raw_circuit` | raw 换 OR 电路 → 拒绝（摘要无法绑定语义） |
| `test_accepts_signed_raw_matching_spec` | 真 2×2 补码乘法（真值表构造 AIG）符合 signed 规格（bit 3）→ 签发 |
| `test_rejects_unsigned_circuit_for_signed_spec` | 同形状 unsigned 电路对 signed 规格 → 拒绝 |

补丁新增的 4 方法（`same_verdict_collision`、`shadowed_entry_theorem`、`duplicate_entry_module`、`policy_with_changed_default`）全部通过。

---

## 4. 命令与前后证据（单核）

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_AUDIT=ON
cmake --build build -j1               # 全量构建成功，含 ae-audit
```

| 项 | 命令 | 修复前（HEAD `22c51e2` 的 audit.cpp） | 修复后 |
|---|---|---|---|
| 换电路负例 | `python3 -m unittest tests.schema.test_cpp_audit.AuditTest.test_rejects_swapped_zero_raw_circuit` | **错签**：`rc=0`、`independently_audited=True`、`blocked.reasons=[]` | **拒绝**：`rc=1`、`audited=False`、理由含 `raw AIG output` |
| 同名同判定碰撞 | `…test_rejects_same_verdict_collision` | **错签** `audited=True` | 拒绝 |
| `nested_false`/入口遮蔽 | `…test_rejects_shadowed_entry_theorem` | **错签** `audited=True` | 拒绝（`type-check`） |
| 重复源根 | `…test_rejects_duplicate_entry_module` | **错签** `audited=True` | 拒绝（`ambiguous generated module`） |
| 策略默认被改 | `…test_rejects_policy_with_changed_default` | **错签** `audited=True` | 拒绝（`policy` 摘要不符） |

修复前二进制（HEAD 版 `audit.cpp` + HEAD 版 `support.hpp`，同一编译器）：
`/tmp/opencode/m5fixd/ae-audit-before`（`g++ -std=c++20 -O2 -I src audit-before.cpp src/support.cpp`）。

套件与集成（修复后）：

| 项 | 命令 | 结果 |
|---|---|---|
| 审计器回归 | `python3 -m unittest tests.schema.test_cpp_audit -v` | **25 OK**（21.3 s） |
| schema 套件 | `python3 -m unittest discover -s tests/schema` | **181 OK / 39 skipped**（59.3 s） |
| CTest | `(cd build && ctest --output-on-failure)` | **8/8** |
| Clang 语法 | `clang++ --gcc-install-dir=/usr/lib/gcc/x86_64-linux-gnu/15 -std=c++20 -I audit/src -fsyntax-only audit/src/audit.cpp` | rc=0 |
| 审计器独立性 | `nm -C build/audit/ae-audit \| grep -c affinity_engine` | **0** |

版本：GCC 15.2.0、Clang、Lean 4.31.0（`/usr/bin/lean`）。

---

## 5. 变更文件与残余边界

- `audit/src/audit.cpp`：应用补丁（精确来源判定、重名模块、策略整文件摘要、根限定入口）+ 新增 raw-AIG/spec 独立语义重建与拒绝；新增总控 `check_raw_semantics` 在 Lean 型检之后并入 `blocked`（因此身份健全的 bundle 仍会跑型检并给出具体 `type-check` 理由）。
- `audit/src/support.hpp`：`Jv` 构造声明先于定义（Clang 友好）。
- `tests/schema/test_cpp_audit.py`：新增 5 方法，覆盖换电路反例、正对照、signed 语义与摘要不可绑定语义。

**残余边界（不计入本次签收）**：
1. 大电路采用 **256 个确定性探针**（加全 0/全 1）的**证伪**检查而非全枚举；对报告中的恒零换电路立即命中。真正意义上的“全输入 Lean 对应关系证明”（即对 `total F i frontier / 2^bit % 2` 与 raw AIG 语义的∀-等价）仍属后续工作，本次以“可信 raw + 可信 spec 独立复算 + spec 驱动的位/序命题 + 型检 + 公理审计”作为信任锚。
2. 候选锁定、P4.8 交叉重放、Clang narrowing 的其余条目、G0/G3 门控与最终候选锁不在本修复线 D 范围内（cpp/bridge 文件由修复线 E 负责）。
</content>
