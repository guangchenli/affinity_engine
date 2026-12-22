# M5 修复线 D3 状态 —— 审计器定理归属 + 规格/身份严格性 + 安装 CLI 运行库路径

- **工作树/分支**：`/home/phil/orca/workspaces/affinity_engine/m5-fix-d3`，分支 `guangchenli/m5-fix-d3`，基 `906aff4`（`guangchenli/m5-fix-d2` 的 merge，D2 已修 §1.1 抽样与 §3 UBSan）。
- **依据**：`docs/M5-reaudit2-report.md`（位于 `/home/phil/orca/workspaces/affinity_engine/m5-reaudit2/docs/`）§1.2/§1.3/§5、`docs/M5-fix-d-status.md`、`docs/M5-D2-status.md`、`audit/src/audit.cpp`、`audit/statement-schema.json`。
- **修复范围**：`audit/src/audit.cpp`、`audit/statement-schema.json`、`cpp/CMakeLists.txt`、`scripts/m5_fix_audit_poc.py`、`tests/schema/test_cpp_audit.py`（cpp/bridge 其余文件属修复线 E，未动）。
- **CPU 预算**：全程单核（`--jobs 1 --cpus 1`；`AFFINITY_ENGINE_CPUS` 未设为 1；未用 `taskset`；CMake/CTest 用 `-j1`；本机仅 1 个逻辑核 `nproc=1`）。
- **版本**：GCC 15.2.0、Clang 21.1.8、Lean 4.31.0、CaDiCaL 2.1.3。

---

## 1. 归属修复：审计 manifest 声明的入口定理（阻断）

**根因**（复审 §1.3）：审计器按 `schema.theorem` 固定取名 `AffinityEngine.WeightedChain.retained`（`audit.cpp` 原 `1128–1135`、`1269–1285`），从不读 manifest 的 `audit_theorem`。真实生成包的入口是 `AffinityEngine.End2End.mult`（`search/prepare_lean.py:202`），`retained` 只到加权前沿，最终算术规格还需 `InputSpec.normalized` 等。把入口 `End2End.mult` 换成 `axiom Unapproved : False; theorem mult : False := Unapproved` 后，审计器仍对 `retained` 签发 `independently_audited=true`。

**修复**（`audit.cpp` 新增 entry/sub-chain 双命题重建）：

1. 审计目标取 **`manifest.audit_theorem`**，并要求它落在**可信 schema 的 `entry_namespace`** 内、后缀为普通定理名；否则拒绝（`the manifest audit_theorem … is not in the schema entry namespace …`）。因此“把审计指向另一条健全定理”本身即被拒绝。
2. 入口命题按可信 spec 重建为
   `(terminal.source.outputs[order]?).map (terminal.source.denote i) = some (decide (<result_module>.<fn> i / 2^bit % 2 = 1))`，
   其中 `<fn>` **由可信 spec 决定**（`product`＝无符号乘法、`result`＝无符号加数、`resultNat`＝任一操作数含 C 有符号），`result_module`（`AffinityEngine.InputSpec`）与 `terminal_module` 来自可信 schema，永不取自 manifest；对入口定理做 Lean 型检 `example … := _root_.<audit_theorem> i`。
3. 公理审计（`aeEmitAxiomIdentities`/`aeScanNativeProvenance`/`aeEmitAuditType`）全部针对**入口定理**，因此其**完整依赖闭包**（含 `retained`、`InputSpec`、`FreshRawInput` 等）都进策略。
4. 子链 `WeightedChain.retained` 只在**独立的 Lean 调用**里复算，单列为 `index.json` 的 `subchain {theorem,status,log}`；**不参与 `independently_audited`**，不得替代整包成功。

**前后证据（真实生成包 + 复审 §1.3 篡改包）**：

| 输入 | 二进制 | `independently_audited` | `audit_theorem` | 结果 |
|---|---|---|---|---|
| `/tmp/opencode/m5_i_clean/proof`（manifest=`End2End.mult`，原始 AIG/spec/摘要） | 基 HEAD（`d3-baseline/ae-audit-before` + 旧 schema） | **true** | **WeightedChain.retained**（错） | 错签 |
| 同上 | 修复后 | true | **AffinityEngine.End2End.mult**，`subchain.retained=pass` | 正确绑定入口 |
| `d3-tamper`（入口 `mult:False:=Unapproved`，其余不变） | 基 HEAD | **true** | WeightedChain.retained，`violations=[]` | 错签（复审 §1.3 复现） |
| 同上 | 修复后 | **false** | End2End.mult | **拒绝**：`the Lean type-check of the reconstructed proposition failed` |
| `chain-signed-mac-2x2-c2`（真实 signed，`End2End.mac`） | 修复后 | true | **AffinityEngine.End2End.mac**，`subchain.retained=pass` | 正确（`resultNat` 路径） |

篡改包修复后的 Lean 日志（`d3-tamper-after-out/lean-audit.log`）：

```
AuditCheck.lean:8:2: error: Function expected at
  AffinityEngine.End2End.mult
but this term has type
  False
```

真实包修复后入口的 `verified_axioms` 新增 `AffinityEngine.FreshRawInput.modulo/_native…`、`AffinityEngine.FreshWord.inputCount…`、`AffinityEngine.InputSpec.spliceMod…`、`_private.InputSpec.0.…` 等——即现在审计的是**入口定理的完整依赖**，而非 `retained`。

---

## 2. 规格/身份严格性（复审 §1.2）

**根因**：`extract_spec_binding` 只查 `result_bit/output_index/a/b`，不查 `result_width`；`spec_lookup` 把 `"c":null` 折叠为“无加数”；`semantics`/`spec_version` 完全不校验；`main` 对两个 raw 摘要只**优先取一个**，`manifest.raw_sha256` 全零与正确 `source_sha256` 冲突时不报。`check_raw_semantics` 在 `result_width` 缺失/类型错时**静默 `return`**。

**修复**（`audit.cpp`）：

- `extract_spec_binding` 对整个可信 spec 做**严格类型 + 规范校验**：`spec_version` 必须为整数且 `==1`；`semantics` 必须为字符串 `"mod"`；`result_width` 必须为整数且 `1..128`；`result_bit ∈ [0,result_width)`；`output_index ≥ 0`；`a/b` 必须存在且 `width/signed/bits` 类型一致（`bits` 长度 `== width`，每 bit `kind∈{pi,const}` 且索引/取值合法）；显式 `"c": null` 直接拒绝；缺少任一所依赖字段即拒绝，绝不再回退默认值。
- 身份字段：若 `source_sha256` 与 `raw_sha256` **都在且不相等** → `conflicting raw identity fields …`；`spec_sha256` 必须匹配；`manifest.spec_version` 必须为整数且与 spec 一致。

**前后证据**（同一 toy 包，仅做单点变异；前＝HEAD 二进制+旧 schema，后＝修复后）：

| 变异 | 修复前 | 修复后 |
|---|---|---|
| 合法基线 | rc=0 `audited=true` | rc=0 `audited=true`（正对照） |
| 缺 `result_width` | **rc=0 `audited=true`** | rc=1；`the trusted specification does not declare an integer result_width` |
| `result_width="2"` | **rc=0 `audited=true`** | rc=1；同上 |
| `semantics="other"` | **rc=0 `audited=true`** | rc=1；`… semantics is not "mod"` |
| `spec_version=true` | **rc=0 `audited=true`** | rc=1；`… does not declare an integer spec_version` |
| `"c": null` | **rc=0 `audited=true`** | rc=1；`… explicit null addend (c: null); omit the c field instead` |
| `raw_sha256=全零`（`source_sha256` 正确） | **rc=0 `audited=true`** | rc=1；`conflicting raw identity fields … disagree` |

（前值复现脚本 `/tmp/opencode/d3-before-spec.py`，后值 `/tmp/opencode/d3-after-spec.py`。）

---

## 3. 安装 CLI 运行库路径（复审 §5，部分通过→通过）

**根因**：`cpp/CMakeLists.txt:62` 把 numerics 的 rpath 写成
`INTERFACE "-Wl,-rpath,$<TARGET_FILE_DIR:AffinityEngine::m5_openblas>"`。外部消费者经 `AffinityEngineConfig.cmake` 重定义的导入目标解析到安装 SDK，故消费者正确；但 **SDK 自带的 CLI**（`ae-frontier/ae-discover/ae-carry/ae-emit/affinity-extract`）在**构建期**链接该接口，`$<TARGET_FILE_DIR:…>` 在 build 树求值成 **sysroot 绝对路径**并被烤进二进制。干净环境仅设 `CMAKE_PREFIX_PATH` 时，加载 `libhighs.so.1`/`libopenblas.so.0` 失败（`ae-discover` 退出 127）。

**修复**（`cpp/CMakeLists.txt`）：

1. 把该接口 rpath 收敛为 **install-interface only**：`"$<INSTALL_INTERFACE:-Wl,-rpath,$<TARGET_FILE_DIR:AffinityEngine::m5_openblas>>"`。SDK 自带 CLI 在 build 树不再烤入绝对路径；安装消费者仍经导出接口拿到 SDK numerics 的绝对 rpath。
2. 对 5 个 SDK CLI 设 **可重定位** `INSTALL_RPATH = "$ORIGIN/../${M5_NUMERIC_SHIP_DIR}"`（`$ORIGIN` 为安装 `bin`，`M5_NUMERIC_SHIP_DIR=lib/affinity_engine/numerics`），`INSTALL_RPATH_USE_LINK_PATH OFF`。

**前后证据（`readelf -d bin/ae-discover`，`Library runpath`）**：

| | RUNPATH |
|---|---|
| 修复前（HEAD） | `/tmp/opencode/m5deps/root/usr/lib/x86_64-linux-gnu`（固定构建路径） |
| 修复后（安装 SDK） | `$ORIGIN/../lib/affinity_engine/numerics` |

build 树 CLI 仍保留 sysroot rpath（`/tmp/opencode/m5deps/root/usr/lib/x86_64-linux-gnu:`），既有测试不受影响。干净环境复现（无 `LD_LIBRARY_PATH`）：

```bash
env -i PATH=/usr/bin:/bin HOME="$HOME" /tmp/opencode/d3-sdk/bin/ae-discover    # 打印 usage，正常装载
bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp/opencode/m5deps \
      --setenv PATH /usr/bin:/bin --setenv HOME "$HOME" \
      /tmp/opencode/d3-sdk/bin/ae-discover                                     # 隐藏构建 sysroot 后仍正常装载
# ldd(无 LD_LIBRARY_PATH)：libhighs.so.1 => /tmp/opencode/d3-sdk/bin/../lib/affinity_engine/numerics/libhighs.so.1
```

---

## 4. 回归与套件（单核）

构建：

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DAFFINITY_ENGINE_BUILD_TESTS=ON \
  -DAFFINITY_ENGINE_BUILD_TOOLS=ON -DAFFINITY_ENGINE_BUILD_AUDIT=ON \
  -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root && cmake --build build -j1
```

`tests/schema/test_cpp_audit.py` 新增 9 个方法（37 OK）：

| 方法 | 断言 |
|---|---|
| `test_rejects_audit_theorem_outside_entry_namespace` | `audit_theorem=WeightedChain.retained`（在 End2End schema 外）→ 拒绝（`entry namespace`） |
| `test_rejects_entry_theorem_with_unapproved_axiom` | 入口**类型正确**但由未批准 `Unapproved` 证明 → `axiom_violations=['Unapproved']`，`audit_theorem=End2End.mult` |
| `test_rejects_entry_theorem_with_wrong_statement` | 入口 `mult:True` → `type-check` 拒绝 |
| `test_rejects_missing_result_width` / `_nonnumeric_result_width` | 缺/`"2"` → `result_width` 拒绝 |
| `test_rejects_unknown_semantics` / `_nonnumeric_spec_version` | `semantics="other"` / `spec_version=true` → 拒绝 |
| `test_rejects_explicit_null_addend` | `"c":null` → `addend` 拒绝 |
| `test_rejects_conflicting_raw_identity_fields` | `raw_sha256=全零` 与 `source_sha256` 冲突 → `conflicting` 拒绝 |

既有 D/D2 回归（换电路、13 输入穷举、signed、UBSan 边界、公理来源/策略、重名模块等）全部保留并通过。

| 项 | 命令 | 结果 |
|---|---|---|
| 审计器回归 | `python3 -m unittest tests.schema.test_cpp_audit -v` | **37 OK**（41.6 s） |
| schema 套件 | `python3 -m unittest discover -s tests/schema` | **189 OK / 15 skipped**（76.3 s） |
| 主套件 | `PYTHONPATH=search PAC_SAT_LEAN_DIR=… python3 -m unittest discover -s tests` | **613 OK / 62 skipped**（209.6 s） |
| 差分 | `python3 -m unittest discover -s tests/differential` | **17 OK** |
| CTest | `ctest --test-dir build -j1 --output-on-failure` | **10/10** |
| 安装消费者（G3 链接共存） | `AE_G3_COEXIST=1 python3 -m unittest tests.test_g3_coexist -v` | **2 OK** |
| Auditor POC | `python3 scripts/m5_fix_audit_poc.py` | **ALL PASS**（8/8，正对照 + 7 负例） |
| 审计器独立性 | `nm -C build/audit/ae-audit \| grep -c affinity_engine` | **0** |

（主套件 `test_resume_rejects_a_signedness_mismatch` 仅在未设 `PAC_SAT_LEAN_DIR` 时因找不到已构建的工具链而报 `run_with_lean.py: error: …`，与环境相关；设该变量后通过，非本次改动引起。）

---

## 5. 变更文件与残余边界

- `audit/src/audit.cpp`：新增 entry/sub-chain 双命题重建与 `audit_theorem` 归属校验；`extract_spec_binding` 严格类型/规范校验；冲突身份字段与 `spec_version` 一致性；`subchain` 独立 Lean 调用与单列状态；schema 字段改为防御式读取（缺字段→拒绝而非异常）。
- `audit/statement-schema.json`：`schema_version:2`，改为描述**入口**（`entry_namespace/terminal_module/result_module`）与单列**子链**（`subchain_namespace/subchain_theorem`）。
- `cpp/CMakeLists.txt`：numerics rpath 收敛为 install-interface；SDK CLI 设 `$ORIGIN` 可重定位 `INSTALL_RPATH`。
- `scripts/m5_fix_audit_poc.py`：更新为入口审计模型（新 schema + `End2End.mult` + 合法 AIGER）。
- `tests/schema/test_cpp_audit.py`：迁移到入口模型并新增 9 个归属/规格回归。

**残余边界（诚实记录）**：
1. 入口命题的 `InputSpec.<fn>` 仍属**生成方定义**；审计器通过可信 spec 选定 `<fn>` 并型检入口定理、审计其完整公理闭包，但“`InputSpec.<fn>` 与可信 spec 算术的 ∀-等价”仍与 D 线残余一致，属后续工作。
2. `schemas/audit-index.schema.json` 仍 `additionalProperties:false` 且未含 `native_provenance`/`statement_binding`/`subchain`（复审 §1.3 已注明现有 reader 无法据此跨文件校验）；未改动该冻结 schema，故不在本次签收范围。
3. 候选锁定、P4.8 交叉重放、G0/G3 门控与最终候选锁不在本修复线 D3 范围内（cpp/bridge 其余文件由修复线 E 负责）。
</content>
