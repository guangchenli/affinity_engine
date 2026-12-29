# M5 审计器 Request 递归深度修复报告

## 0. 范围与约束

只修**审计器特有**的既有缺口：C++ 审计端生成的受信模块 `AEAudit/Request`
在编译时触发 `maximum recursion depth has been reached`。冻结基线
（`tests/baseline.json`、`schemas/`、`tests/schema/validator.py`、
`search/lean_build_graph.py`、catalog、harness）与搜索/emit 逻辑均未改动；
全流程单核（`--jobs 1 --cpus 1`、构建/CTest `-j1`、`AFFINITY_ENGINE_CPUS=1`
`LEAN_NUM_THREADS=1`）。

## 1. 根因

- `audit/src/audit.cpp:1561` 的 `build_request_module` 生成
  `AEAudit/Request.lean`；其中 `aig_literal`（同文件 `1520` 起）把整个
  `PacSat.Aig` 写成扁平字面量
  `{ ninputs := …, ands := #[(a,b), (a,b), …数千个…], outputs := #[…] }`。
- Lean 的 `#[...]` 按右嵌套展开，展开/精化递归深度随字面量元素数线性增长；
  默认 `maxRecDepth`（≈1000）在千门级电路就已越界。
- 审计器虽已给 `AuditCheck`（`audit.cpp:2252`）与 `SubchainCheck`
  （`audit.cpp:2154`）设置 `set_option maxRecDepth 100000`，但 `Request`
  经 `compile_support_module`（`audit.cpp:2188-2194`）**单独编译**，
  继承不到该 option。

复现证据（`fixed-hard-32x32-a31-b63`，AIG 门数 9760，修前）：

```
…/lean-audit/support-Request.log:
  …/ae-support/AEAudit/Request.lean:5:4: error: maximum recursion depth has been reached
index.json blocked: {"reasons": ["the trusted semantics failed to compile: AEAudit/Request"]}
```

`mac_unsigned_16x16_UB2_DT_RP:po31`（门数 3287）修前同样 `l3=!!fail`，
`blocked` 原因一致。Python 参考审计不生成该模块，故基线为 l3=ok。

## 2. 采用的修法（最小版，未采用非递归编码）

在 `build_request_module` 生成的 `AEAudit/Request.lean` 顶部（导入之后、
`namespace` 之前）加入按图规模计算的 option：

```lean
import AEAudit.Semantics

set_option maxRecDepth 732768      -- = 100000 + 64*(ands+outputs+inputs)
set_option maxHeartbeats 0

namespace AEAudit.Request
…
```

实现（`audit/src/audit.cpp:1573-1579`）：

```cpp
const std::size_t atoms = g.ands.size() + g.outputs.size() +
                          static_cast<std::size_t>(g.inputs < 0 ? 0 : g.inputs);
const std::size_t rec_depth = 100000 + atoms * 64;
```

`rec_depth = 100000 + 64 * atoms`：下限 100000 覆盖小电路，斜率 64 相对
实测每元素约 6–9 的递归开销留出约 10× 余量（见下）。`maxHeartbeats 0`
为解除心跳上限，避免大字面量在精化中途被截断（门数 4.8 万时精化约 86 s，
远超默认心跳）。option 值仅作上界，实际递归深度不变，因此放大上界不会
增加实际递归或栈占用。

### 2.1 未转非递归编码（附无栈溢出证据）

实测表明加大 `maxRecDepth` 后**不出现 C 栈溢出**，故保持数据常量编码不变：

- 门数 10000（`maxRecDepth 748192`）：exit 0，约 9.7 s，峰值常驻 2.9 GB。
- 门数 48098（最大 catalog 例 `and-64x64.aig`，本修法精确值
  `100000 + 64*(48098+128+128) = 3194656`）：exit 0，约 90 s，峰值常驻
  5.8 GB，**无 `native stack overflow`/`SIGSEGV`**。

### 2.2 递归开销实测（用于定标）

对 `mac_unsigned_16x16_UB2_DT_RP:po31` 生成的真实 `Request.lean`（3287 门）
直接编译：`maxRecDepth 20000` 失败、`30000` 通过，即每元素约 6–9；斜率 64
留足余量。

## 3. 修前 / 修后 l3 对照（cpp，`--full --layers l2,l3 --jobs 1 --cpus 1`）

| case | AIG 门数 | 修前 l3 | 修后 l3 |
|---|---|---|---|
| `mac_unsigned_16x16_UB2_DT_RP:po31` | 3287 | `!!fail`（复现，Request 递归） | **ok** |
| `fixed-hard-32x32-a31-b63` | 9760 | `!!fail`（复现，Request 递归） | **ok** |
| `fixed-simple-32x32-a0-b63` | 9477 | （同因，未单跑） | **ok** |
| `fixed-hard-multi-ab-32x32-b63` | 9111 | （同因，未单跑） | **ok** |
| `fixed-opt-a0fixed-32x32-b63` | 7588 | （同因，未单跑） | **ok** |
| `fixed-opt-multi-ab-32x32-b63` | 7282 | （同因，未单跑） | **ok** |
| `m4-signed-mac-2x2-c2-radix4:po4` | 131 | `!!fail`（**非**递归，见 §5） | `!!fail`（同因） |

最大 catalog 例 `irr-and-64x64-b127`（`and-64x64.aig`，门数 48098）为
`l3=false`、`expected=fail`，审计端不生成 `Request`；其字面量以 §2.1 的
精确 `maxRecDepth` 合成复验通过（无栈溢出）。修后 `Request.lean` 数据内容
**逐字节不变**，仅新增两行 option：

```
2a3,5
> set_option maxRecDepth 108832
> set_option maxHeartbeats 0
>
```

（以 `m4-…-radix4:po4` 的修前/修后支持模块直接 diff 得到；`def r_…` 主体、
`ands`/`outputs`、操作数 `bits`、`resultWidth/resultBit/outputIndex` 全部相同。）

## 4. 回归门结果

| 门 | 命令 | 结果 |
|---|---|---|
| 代表性子集 | `python3 tests/regression.py --fast --layers l2,l3 --backend cpp --jobs 1 --cpus 1` | **25/25 ok**，无 `[regressions]`、无 `[unexpected-closure]` |
| CTest | `ctest --test-dir build -j1` | **10/10** |
| 审计 index | 修后 `mac_unsigned_16x16_UB2_DT_RP:po31` / 32x32 | `independently_audited=true`、`blocked={}`、`axiom_violations=[]`、`proof_artifacts.audit.status=pass` |
| 状态回读 | 修后案例 `status.json` | `external_terminal=screened`、`lean_end_to_end=audited` |

## 5. 诚实说明（`m4-signed-mac-2x2-c2-radix4:po4`）

该例修前/修后均为 `l3=!!fail`，但**与本次递归缺口无关**，属既有的
producer/emitter 证明缺口：

- 复现方式：`git stash` 回退本次改动、重编译 `ae-audit` 后单跑该例，失败点
  与修后**完全相同**（`proof-source/End2End.lean:46:94`，`theorem uData_eq`
  的 `unsolved goals`，`blocked: {"reasons": ["module End2End failed to compile"]}`）。
  该例的 `support-Request.log` 修前即为空，即其 `Request` 模块本就在默认
  `maxRecDepth` 下编译通过（131 门，深度未越过默认上限），从未触发本缺口。
- 未修的原因：按任务约束只动该 bug 相关代码，不改搜索/emit。该缺口位于
  `cpp/src/emit_math.cpp` 生成的 `End2End.lean` 桥接证明
  （`AEAudit.u i R.b = wordOf i w1`，残项 `(if false = true then 1 else 0)*12`），
  不属于 `AEAudit/Request` 的 elaboration/编码问题。
- 参考侧 `tests/baseline_summary.json` 记该例 `proof_outcome=audited`，因此这是
  cpp 侧的既有 parity 缺口，另行处置；本报告只如实披露，不归因于本次修复。

## 6. 改动清单

- `audit/src/audit.cpp`（唯一代码改动，14 行）：`build_request_module`
  为生成的 `AEAudit/Request.lean` 增加 `set_option maxRecDepth <scale>`
  与 `set_option maxHeartbeats 0`。
- 未改 `audit/lean/AEAudit/Semantics.lean` 及其冻结摘要（故非递归编码分支
  未启用）；未改任何冻结文件、搜索/emit 逻辑。
