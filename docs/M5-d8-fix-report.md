# M5 fix line D8 — 修复 D6 独立审计阻断项

**对象**：`docs/M5-d6-audit-report.md`（审计 HEAD `ee96f59`），工作树 base 已含 D6+D7。
**口径**：只做实现修复与移植补齐，不重开可信边界/语义绑定设计的争议。

单核（`--jobs 1 --cpus 1`、`-j1`、`AFFINITY_ENGINE_CPUS=1`，无 `taskset`）。真实 PacSat/AEAudit 支撑，无玩具替代。冻结基线 `schemas/`、`tests/schema/validator.py`、`search/lean_build_graph.py` 未改。

## A. 实现正确性阻断项

| 项 | 落点 | 结果 |
|---|---|---|
| **A1 §3.1 入口来源/字段** | `audit/lean/AEAudit/Check.lean` 的 `aeAuditEntry` 现断言：定义模块归属 `env.getModuleIdxFor? entry == env.getModuleIdx? entryModule`、`levelParams.isEmpty`、并按 `checked : E := entry` 交内核 `inferType`；`audit/src/audit.cpp` 调用处传入 `entry_module`，并新增按 C 有无选定 `mult`/`mac` 的后缀断言。新回归：`test_rejects_entry_defined_by_dependency_module`、`test_rejects_wrong_entry_theorem_suffix` | 通过 |
| **A2 §3.2 逐模块记录/阶段发布** | `GenSource` 增 `root/log/olean_sha256/imports`；入口 artifact 用自己的 rc/log/source/object，`audit` 记录独立（`status=audited`，含 `statement_binding`）；`statement_binding` 新增 `dependencies_sha256`；`stage-manifest.json` 记录 `root+relpath`（index.json、请求源码、证明清单、逐源码、逐对象、依赖），写后逐项复核 + 临时文件原子 rename；`cpp/src/run_word.cpp` 消费端检查 `run_command` 返回码并核对 stage-manifest/绑定/入口源码哈希 | 通过 |
| **A3 §3.3 前缀子链** | 诊断模块名按 `AffinityEngine.<P>.` 前缀化（`terminal/result/front/subchain_ns`）；子链状态先跑 `SubchainProbe.lean` 取声明存在性 + 独立公理闭包，再决定 `pass/absent/failed`；不影响入口布尔值。B（`Bit0`）子链 status 由 failed → **pass** | 通过 |
| **A4 §3.4 Python 参考回放** | 新增 `search/ae_reference_support.py`（从两份可信字节物化 `AEAudit.Request` 并编译可信支撑）；`search/run_with_lean.py` 在无条件与条件参考流程中把该目录加入 `lean_build_graph.py` 的 `LEAN_PATH`。`test_cpp_emit` 由 12 OK/7 skip → **23 OK/3 skip**（BoothMath/EdgeBound/Pipeline/PrepareLean 共 14 方法真实执行）；`test_cpp_emit.PrepareLeanAuditTest` 的 C++ 树审计补上支撑 `LEAN_PATH` | 无条件流程通过；条件流程见下 |
| **A5 §3.5 SDK 整字** | `emit_word.cpp` 改读 v3 产物 `…/lean-audit/ae-oleans/<mod>.olean` 与 `olean_sha256`；`rebuild_bit_proof` 与整字总裁决加入各 bit 的 `lean-audit/ae-support` 到 `LEAN_PATH`。逐位已接入库外 ae-audit 并真实通过（`RunWithLeanDriverTest` 的真 word 5 个单比特索引均 true） | 逐位通过；整字见下 |
| **A6 §3.6 缺失宽度** | `audit.cpp` 仅在 `raw_graph.ok && binding.ok` 时才编码请求（编码前校验完整请求）；缺 `a.width` 由 SIGSEGV(−11) → 受控退出 1。新回归：`test_rejects_missing_operand_width_without_crash` | 通过 |
| **A7 §3.7 版本/清单严格** | 外部 schema：sha256 钉版 + `schema_version==3` + `interface_version==3`；`status` 只准 `sources_generated_not_audited`；`input_widths` 恰为 `[w_a,w_b]`；`c_width` 有且仅有 C；单比特拒绝 `transfer_root/assumption_sha256/cofactor_sha256` 等条件字段。新回归：`wrong_schema_version/audited_status/extra_input_width/conditional_transfer_root` | 通过 |
| **A8 §3.8 signed 非最高位** | `emit_math.cpp::audit_end2end_signed` 与 `search/prepare_lean.py` 删去 `W≠k+1` 时的 `mod_mod_of_dvd` 重写，直接 `exact InputSpec.normalized i`。`wide`（W=6,k=4,o=0）由 `ae-audit` 退回 → **independently_audited=true** | 通过 |
| **A9 §2.3 冗余/过时** | `ae_emit.cpp` 去掉 `--support-dir` 强制（保留兼容、忽略）；`cpp/CMakeLists.txt` 不再向 SDK 安装旧 search 三源；`ae_run.cpp`/`run_word.cpp` 过时注释更新 | 通过 |

## B. 移植完整性

- **`AEAudit.Witness` 物化**：**未完成**。`cpp/src/emit.cpp` 仍生成 `opaque F`/`def frontier`/对本地 source 的 `extendsRaw`，未按设计第 62–65、101–107 行由审计端从纯数据物化 `Witness`。
- **公共 Engine**：**未完成**。`cpp/src/run.cpp::generate_proof_source` 仍停在 `WeightedChain.retained`、保持未审计；`test_cpp_engine_p5` 未改。
- **条件入口 / 整字**：条件目标与整字总命题均**未完成**，但已确保**被拒在正确检查层**：
  - 条件：参考流程现能取得可信支撑（编译推进到 `End2EndAssuming`），失败点收敛在**条件命题本身的 v3 证明**（`emit_cofactor_transfer.py::emit_top` 的 `cofactorEnd` 仍按 `cofactor.outputs[..]?` 旧形状重写，匹配不到 `AEAudit.po`），即设计 §4 的“条件入口设计边界”。
  - 整字：`emit_word.cpp` 的整字证明按旧 `WeightedChain.retained` 形状生成逐位重写，与 v3 `AEAudit.Claim` 入口不兼容，失败点收敛在**整字证明生成层**（`Word.End2End` 编译失败），即设计 §4 的“整字设计边界”。
  - 二者均**未被误判为 audited**（`aggregate_audited=false`、条件 `lean_end_to_end=failed`）。

## C. 回归门

环境：`cmake -S . -B build -DCMAKE_BUILD_TYPE=Release`、`cmake --build build -j1`、`ctest --test-dir build -j1`。

| 门 | 结果 |
|---|---|
| `cmake --build build -j1` | 通过 |
| `ctest --test-dir build -j1` | **10/10 通过** |
| `unittest test_cpp_audit test_cpp_emit test_cpp_run test_cpp_engine_p5` | **Ran 68, failures=1, skipped=4**。audit 38/38；emit 23 OK（3 skip：条件整字类的 1 + `GuardBridgeAuditTest` 2，后者需 `AE_BRIDGE_RUN`）；engine_p5 3/3；run 仅 `RunWordDriverTest` 的红（整字，见 B） |
| `scripts/m5_fix_audit_poc.py` | **ALL PASS**（6 组） |
| `scripts/freeze_inputs.py --check` | **F2 27/27** |
| `AE_F2_REPLAY=1`（§5.5） | Ran 7，**失败 1**（唯一失败为条件正例，见 B；两个无条件正例均通过） |
| `scripts/run_cpp.py` 代表例 | U/F/S/B(§Bit0)/wide(§3.8)/swap=true 六个**全部 independently_audited** |
| 审计 §3.7 定向用例 | `missing` 受控退出 1（非 −11）；`module/suffix/schema/state/width/cond` 均落到预期检查层被拒（`test_cpp_audit` 新增回归）；`policy/fail/decl/mod-X` 维持原行为 |
| SDK 整字聚合 | **未通过**（`RunWordDriverTest`，见 B 整字） |

> 运行中 `TMPDIR`（tmpfs）曾触发 `Errno 122`，为消除构件后将早前会话的 `/tmp/opencode/m5{R,R3,fixlock,fixe,ra4q,fixbuild-xreplay}` 临时目录删除后复跑，与产品红项无关。`search/run_with_lean.py`/`lean_build_graph.py` 的亲和性设置在单核下走 AttributeError 分支。

## 未完成项（诚实）

1. **§3.1 的私有名还原 / 完整声明归属**等静态差距（审计 §3.7 末段）未补齐：本次只加了模块归属、`levelParams`、C 选名与内核 `checked`。
2. **A4 条件流程**与 **A5 整字**：参考生成器与 C++ 整字生成器尚未迁到 v3 条件/整字目标，相应集成门仍红（已定位到正确检查层）。
3. **B 的 `AEAudit.Witness` 物化、公共 Engine v3 迁移**未做。
