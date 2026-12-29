# M5 deps 回归修复：`assumed-simple-8x8-a0` transfer 证明被截到 1 MiB

**范围**　只修本次 deps 改动（`m5-deps-selfcontained` 合并，`main 463d8fc`）**引入**的回归：
条件/assumed 用例 `assumed-simple-8x8-a0` 的 transfer 证明被截断在恰好 1 MiB，导致 `l2=!!fail l3=!!fail`（python 基线为 `ok/ok`，详见 `docs/M5-deps-attrib.md`）。

## 结论（TL;DR）

- **根因不在 proof-size 守护、不在 `cap_bytes`/`retry_mib` 传参，而在 `.zst` 写出**：
  `cpp/src/zstd_io.cpp` 的 `compress_to_zst` 外层循环 `while (remaining != 0)` 提前退出。
  用 `ZSTD_e_continue` 时，`remaining == 0` 只表示**当前那一块输入被吃掉、且没有待刷出的输出**，
  并不表示整个文件读完；`constexpr kChunk = 1u << 20` => 任何 **> 1 MiB** 的证明，第二块起被丢弃，
  且从未以 `ZSTD_e_end` finalize 帧。
- **修法（一处、最小）**：循环改为 `while (true)`，仅当帧已 finalize（`eof && remaining == 0`）时 `break`；
  `remaining` 收进循环体。不改证明语义、不改搜索。
- **对拍**：修复后 `transfer/proof.lrat` 恢复到 **1,587,170 B / 4,494 行**，与 pre-deps **逐字节相同**；
  `proof.lrat.zst` = **465,362 B**，sha256 与 pre-deps 的（外部 `zstd -q --rm` 产出）**完全一致**；
  `mismatch.cnf`、`graph.hex`、`nodes` 的 sha256 与 pre-deps 一致。
- **回归**：`assumed-simple-8x8-a0` 回到 `l2=ok l3=ok`；cpp `--fast --layers l2,l3` **25/25**、无新增 `[regressions]`；
  `ctest --test-dir build -j1` **10/10**。

## 1. 复现（单核）

```
source 环境（见文末）
python3 tests/regression.py --full --layers l2,l3 --backend cpp --jobs 1 --cpus 1 \
        --case assumed-simple-8x8-a0 --keep --work-root /tmp/ae-fix
```

修复前：`pass l2=!!fail l3=!!fail`；`transfer/proof.lrat` = **1,048,576 B**（恰 1 MiB，截在子句中途 `... 452 43`），
`transfer/proof.lrat.zst` = 313,138 B（`zstd -dc` 报 `premature end`，仅吐 917,504 B）。

## 2. 根因定位

把 `compress_to_zst` 单独摘出来跑（输入取 pre-deps 的完整 1,587,170 B 证明）：

| 环节 | 修复前 | 修复后 | 期望（pre-deps / `zstd` CLI） |
| --- | --- | --- | --- |
| `compress_to_zst` 输出 `.zst` | **313,138 B**（帧未 finalize） | 465,362 B | 465,362 B |
| `zstd -dc` 解压该 `.zst` | `premature end`，917,504 B | 1,587,170 B | 1,587,170 B |
| 进程内 `decompress_zst` 解压该 `.zst` | 1,048,576 B（恰 1 MiB） | 1,587,170 B | 1,587,170 B |

用插桩循环可直接看到提前退出（`feof=0`、文件只读了 1 MiB）：

```
src_size=1587170
iter 1: fread=1048576 feof=0 pos=0 size=0
iter 1: input.pos=1048576/1048576 output.pos=313138 remaining=0 eof=0
DONE total_in=1048576 total_out=313138 iters=1
```

即：`while (remaining != 0)` 在消费完第一块（= `kChunk` = 1 MiB）后，因 `remaining` 归零而退出；
`538,594 B` 的第二块从未读入；帧也未 `ZSTD_e_end`，故损坏。`proof.lrat` 之所以最终是 1 MiB，
是因为 `run_solver` 成功（RUP screen 在压缩前通过）后 `remove_compressed` 用它压出了损坏 `.zst`，
随后 `emit.cpp:ensure_lrat` 在审计阶段用进程内 `decompress_zst`（无帧完整性校验）把它解回 1 MiB，
送进 Lean 的 `exactCheck` 自然为假 => `CofactorTransfer` 未证 => `EndToEndAssuming` 阻断。

**为什么不是 proof-size 守护 / `cap_bytes`**：transfer 走 `run_solver(sc, transfer, …, 64, …)`（`cpp/tools/affinity_run.cpp:503`），
`run_solver` 把 `mib`（64）换算成 `cap_bytes = limit * 1MiB = 64 MiB`（`cpp/src/search_edges.cpp:211`），
等价 CLI 的 `ulimit -f limit*1024`（bash 的 `-f` 以 1024B 块计 => limit MiB）。64 MiB 远大于 1.58 MB，守护根本没触发；
`retry_mib`（512）亦无关。截断点恰为 `kChunk`（2^20），指向 zstd 分块循环而非守护。（`decompress_zst` 未改：
修复后帧完整，且已验证其能正确解压 >1MiB 的压缩帧。）

## 3. 修法（`cpp/src/zstd_io.cpp`，唯一改动）

```diff
-    std::size_t remaining = 1;
-    while (remaining != 0) {
+    // Terminate on a finalized frame (``eof`` + nothing left to flush), not on
+    // ``remaining == 0``: with ``ZSTD_e_continue`` that only means the current
+    // input chunk was consumed and must not stop the outer read loop.
+    while (true) {
         if (run::poll(control) != 0) return false;
         if (!eof && input.pos == input.size) {
             const std::size_t read = std::fread(inbuf.data(), 1, inbuf.size(), in.get());
             input = ZSTD_inBuffer{inbuf.data(), read, 0};
             if (read == 0 || std::feof(in.get())) eof = true;
         }
         ZSTD_outBuffer output{outbuf.data(), outbuf.size(), 0};
-        remaining = ZSTD_compressStream2(cctx.get(), &output, &input,
-                                         eof ? ZSTD_e_end : ZSTD_e_continue);
+        const std::size_t remaining = ZSTD_compressStream2(cctx.get(), &output, &input,
+                                                           eof ? ZSTD_e_end : ZSTD_e_continue);
         ...
         if (eof && remaining == 0) break;   // 保留：帧 finalize 后结束
     }
```

- 对**单块**（< 1 MiB）文件新旧行为**逐字节相同**（第一次就读到 EOF，`eof=1`，直接 `e_end`）。
- 对**恰好** 1 MiB 的文件，旧码可能不 finalize；新码也会补一次读到 EOF 后 `e_end`。
- 对 **> 1 MiB** 的文件，新码读完全部块后才结束，帧完整。
- 因此**不改变任何此前通过用例的输出**，只解除 >1 MiB 的截断。

## 4. 验证

### 4.1 对拍（`assumed-simple-8x8-a0`，修复后 vs pre-deps `df007d9`）

| 工件 | 修复后 | pre-deps | 一致 |
| --- | --- | --- | --- |
| `transfer/mismatch.cnf` sha256 | `3b88cf10…a0ad4e8` | `3b88cf10…a0ad4e8` | ✅ |
| `transfer/graph.hex` sha256 | `ae69bdec…f2cea53` | `ae69bdec…f2cea53` | ✅ |
| `transfer/nodes` sha256 | `eb45885d…fe90da4` | `eb45885d…fe90da4` | ✅ |
| `transfer/proof.lrat` | 1,587,170 B / 4,494 行，`70eafca0…b8a07eb` | 1,587,170 B / 4,494 行，`70eafca0…b8a07eb` | ✅ 逐字节 |
| `transfer/proof.lrat.zst` | 465,362 B，`d77c34b8…4db0a5a` | 465,362 B，`d77c34b8…4db0a5a` | ✅ 逐字节（== 外部 `zstd -q --rm`） |
| `status.json` | `external_terminal=screened`、`lean_end_to_end=audited` | 同 | ✅ |

### 4.2 回归结果

- `assumed-simple-8x8-a0`：`l2=ok l3=ok`（73.6s，单核）。
- cpp `--fast --layers l2,l3 --jobs 1 --cpus 1`：**25/25 passing-expected、0 failure、无新增 `[regressions]`**；
  覆盖 `assumed-*`（4x3 a0/b0/a0-b0）、`fixed-*`（`fixed-simple-4x3-a0-b5` 等）、`mac-*`（`mac-u-8x8-c16` 等）。
- 全量（`full`-only）代表性用例：
  - `m4-signed-assumed-2x2-c2`：`l2=ok l3=ok`。
  - `bridge-radix8-area-high-b63`：`l2=!!fail l3=!!fail` —— **既有 cpp 差距**（`docs/M5-deps-attrib.md` 表内已列：pre-deps 亦 fail），失败原因为
    `AEAudit/Request.lean:5:4: error: maximum recursion depth has been reached`（受信语义支撑模块编译，与 deps/证明无关），**非本次修复引入**。
- `ctest --test-dir build -j1`：**10/10**。

## 5. 其它可能受影响的用例

任何**证明 > 1 MiB** 的用例，其 l3（审计）阶段都会经 `compress_to_zst` -> `ensure_lrat` -> `decompress_zst`，
因此都会被同一 bug 截断；本次修复统一覆盖全部此类证明（transfer 与 search 各边/终端的证明）。

- **assumed 家族**（唯一含 transfer 证明的族）：目录中仅 `assumed-simple-4x3-a0/b0/a0-b0`、`assumed-simple-8x8-a0`、`m4-signed-assumed-2x2-c2`。
  实测前两者 transfer 证明约 3–5 KB、后者约 9 KB，均 < 1 MiB（不受影响，且单块新旧输出一致）；
  **仅 `assumed-simple-8x8-a0`（1.58 MB）超过 1 MiB**，即本 bug 的唯一 assumed 触发例。
- **search 边/终端证明**：本次代表性集合（`--fast` 与上述全量用例）内最大证明约 46 KB，未超 1 MiB；
  全量目录中更大的建模（如 16x16/32x32 类）其证明若 > 1 MiB 亦由本修复一并解除截断。

## 6. 约束遵守

- 单核：`--jobs 1 --cpus 1`、`AFFINITY_ENGINE_CPUS=1`、构建 `-j1`、`LEAN_NUM_THREADS=1`。
- 未改冻结基线（`tests/baseline.json`、`schemas/`、`tests/schema/validator.py`、`search/lean_build_graph.py`、catalog、harness）。
- 仅改 `cpp/src/zstd_io.cpp` 一处（本 bug 相关），未动其它 `cpp/` 逻辑。

## 复现环境

```
cp -n /home/phil/development/affinity_engine/lean-foundation/*.olean lean-foundation/
export PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain
export LEAN=$(command -v lean) CADICAL=/usr/bin/cadical
export LEAN_PATH="$PWD/lean-foundation:$PAC_SAT_LEAN_DIR/.lake/build/lib/lean:$(ls -d $PAC_SAT_LEAN_DIR/.lake/packages/*/.lake/build/lib/lean | paste -sd:)"
export AE_CPP_RUNNER=$PWD/build/cpp/affinity-run AFFINITY_ENGINE_CPUS=1 LEAN_NUM_THREADS=1
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j1
```
