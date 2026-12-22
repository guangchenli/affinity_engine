# M5 修复线 B：构建与 cross-replay 状态

本文件记录对 M5 审计报告（`docs/M5-audit-report.md` §5、§6、§9.5、§9.6）中「修复线 B
（构建与 cross-replay）」三项要求的修复、复现与验证证据。产品代码改动最小化：仅一处
`static_cast` 补齐（`cpp/src/emit_math.cpp`）、一处 cross-replay harness 路径修正
（`scripts/m5_p4_cross_replay.py`）以及新增 G3 命名/链接共存回归（`tests/g3_coexist/`
+ `tests/test_g3_coexist.py`）。

- **候选**：分支 `guangchenli/m5-fix-build`，基线 HEAD `95630f2`。
- **环境**：单核（`nproc=1`）；所有命令 `--jobs 1 --cpus 1`，`AFFINITY_ENGINE_CPUS=1`，
  未使用 `taskset`。Clang 21.1.8，GCC 15.2.0，Lean `v4.31.0`。
- **Lean 缓存**：同版本 PacSat 缓存缺失于本工作树，按 G0 允许复用同版本、同 HEAD 的
  缓存 `PAC_SAT_LEAN_DIR=/home/phil/development/affinity_engine/toolchain`
  （`lean-toolchain=v4.31.0`，HEAD=`95630f2`）。在本工作树内重新构建了 foundation
  （`bash scripts/build_foundation.sh` → 22 模块 exit 0；`--check` exit 0）。
- **日志目录**：`/tmp/opencode/`（本文件引用的文件名均置于该目录）。

---

## 1. 结论

三项要求全部完成：Clang ASan/UBSan + LibFuzzer 构建在 HEAD 上从**失败**变为**通过**
（含 G3 fuzz 目标重跑 0 崩溃）；bridge cross-replay 从**崩溃**变为**全树 byte-identical
并独立审计通过**；G3 命名/链接共存测试已纳入仓库并通过。

---

## 2. §9.6 —— `emit_math.cpp` narrowing（Clang 构建）

### 2.1 修复

P4c 新增的 `cpp/src/emit_math.cpp` 重新引入了 P6 曾在 `cpp/src/search_edges.cpp:180`
用 `static_cast<aig::Lit>` 修掉的 `emit::Lit`(`long long`) → `aig::Lit`(`unsigned`)
narrowing。按同一修法补齐 3 处（`:217` 一处、`:2078` 两处）：

```diff
-        write_file(f / "graph.hex", hexstr(b.encode({root})));
+        write_file(f / "graph.hex", hexstr(b.encode({static_cast<aig::Lit>(root)})));
...
-        for (long i = 0; i < W; ++i) z.push_back({x[i], x2[i]});
+        for (long i = 0; i < W; ++i)
+            z.push_back({static_cast<aig::Lit>(x[i]), static_cast<aig::Lit>(x2[i])});
```

`static_cast` 只改变隐式转换的写法：`root`/`x[i]`/`x2[i]` 均为 AIG 文字字面量
（远小于 `2^31`），数值与生成字节完全不变（由 §4.3 的 byte-diff 与 ctest 佐证）。

### 2.2 前后证据（Clang 语法检查，同一编译器配置）

修复前（HEAD 版本）：

```bash
$ git show HEAD:cpp/src/emit_math.cpp > /tmp/opencode/emit_math_HEAD.cpp
$ clang++ -std=c++20 --gcc-install-dir=/usr/lib/gcc/x86_64-linux-gnu/15 \
      -I cpp/include -fsyntax-only /tmp/opencode/emit_math_HEAD.cpp
emit_math_HEAD.cpp:217:54: error: non-constant-expression cannot be narrowed from type 'Lit' (aka 'long long') to 'value_type' (aka 'unsigned int') ...
emit_math_HEAD.cpp:2078:51: error: ... 'value_type' (aka 'long long') to 'unsigned int' ...
emit_math_HEAD.cpp:2078:57: error: ... 'value_type' (aka 'long long') to 'unsigned int' ...
3 errors generated.        # exit=1
```

修复后（工作树）：`clang++ ... -fsyntax-only cpp/src/emit_math.cpp` → **exit=0**，无输出。
（`cpp/src/*.cpp` 全量 `-fsyntax-only` 亦全部 exit=0。）

与审计 §6 记载的「`asan-build` exit 2、`fuzz-build` exit 2、4 个 fuzz 目标 exit 127」
完全吻合（均因库编译失败）。

### 2.3 `build-asan`（Clang ASan/UBSan，同 P6 `reproduce.sh` 配置）

```bash
GCC_DIR=/usr/lib/gcc/x86_64-linux-gnu/15
cmake -S . -B build-asan -DCMAKE_BUILD_TYPE=Debug \
      -DCMAKE_CXX_COMPILER=clang++ -DCMAKE_C_COMPILER=clang \
      -DCMAKE_CXX_FLAGS="--gcc-install-dir=$GCC_DIR" -DAFFINITY_ENGINE_SANITIZE=ON \
      -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON \
      -DAFFINITY_ENGINE_BUILD_AUDIT=OFF
cmake --build build-asan -j1
( cd build-asan && ASAN_OPTIONS=detect_leaks=1:abort_on_error=1 \
      UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1 ctest --output-on-failure )
```

| 步骤 | 修复前（HEAD，审计 §6） | 修复后（本工作树） |
| --- | --- | --- |
| configure | — | exit 0（`/tmp/opencode/m5fixbuild-asan-config.log`） |
| build | **exit 2**（3 处 narrowing） | **exit 0**，27.7 s（`/tmp/opencode/m5fixbuild-asan-build.log`） |
| ctest | 未达 | **8/8 passed**，0 failed（ASan/UBSan 开启） |

### 2.4 `build-fuzz`（Clang LibFuzzer）与 G3 fuzz 目标重跑

```bash
cmake -S . -B build-fuzz -DCMAKE_BUILD_TYPE=Debug \
      -DCMAKE_CXX_COMPILER=clang++ -DCMAKE_C_COMPILER=clang \
      -DCMAKE_CXX_FLAGS="--gcc-install-dir=$GCC_DIR" -DAFFINITY_ENGINE_SANITIZE=ON \
      -DAFFINITY_ENGINE_BUILD_FUZZ=ON -DAFFINITY_ENGINE_BUILD_TESTS=OFF \
      -DAFFINITY_ENGINE_BUILD_TOOLS=OFF -DAFFINITY_ENGINE_BUILD_AUDIT=OFF
cmake --build build-fuzz -j1
for t in fuzz_aiger fuzz_json fuzz_dimacs fuzz_lrat; do
    "./build-fuzz/cpp/fuzz/$t" "cpp/fuzz/corpus/${t#fuzz_}" -runs=50000 -max_len=4096
done
```

| 步骤 | 修复前（HEAD，审计 §6） | 修复后（本工作树） |
| --- | --- | --- |
| fuzz-build | **exit 2**（同一库编译失败） | **exit 0**，19.2 s；生成 4 个二进制（`/tmp/opencode/m5fixbuild-fuzz-build.log`） |
| fuzz_aiger | exit 127（二进制未生成） | **Done 50000 runs in 1 s**，exit 0（`/tmp/opencode/m5fixbuild-fuzz_aiger.log`） |
| fuzz_json | exit 127 | **Done 50000 runs in 10 s**，exit 0（`/tmp/opencode/m5fixbuild-fuzz_json.log`） |
| fuzz_dimacs | exit 127 | **Done 50000 runs in 0 s**，exit 0（`/tmp/opencode/m5fixbuild-fuzz_dimacs.log`） |
| fuzz_lrat | exit 127 | **Done 50000 runs in 1 s**，exit 0（`/tmp/opencode/m5fixbuild-fuzz_lrat.log`） |

四个目标均无崩溃/ASan/UBSan 报错（exit 0）。重跑后 libFuzzer 写入 `cpp/fuzz/corpus/`
的临时种子已清除（`git clean`）；仅 4 个已跟踪种子保留。

---

## 3. §9.5 —— bridge cross-replay 路径缺陷

### 3.1 修复

审计 §5 指出 `scripts/m5_p4_cross_replay.py:180` 对带 `--module-prefix`（如 `Bit0`）
的例读错 `arithmetic-rows.json` 路径：实际在 `proof-source/Bit0/arithmetic-rows.json`
（即 `base = proof-source/<prefix>`）。同时在验证过程中发现同一行组件的**第二个**
前缀缺陷：`emit_row_aliases`（同 Python 参考实现）会自行套用模块前缀，脚本却把
**已加前缀**的 `rows/Bit0` 传给它，导致双重 `Bit0/Bit0`；而 `emit_booth_math` /
`emit_math_join` 写入的是已加前缀目录（与 `prepare_lean.py:142/158/161` 一致）。
两处一并修正：

```diff
+    # ``emit_row_aliases`` (like the Python reference) applies the module prefix
+    # itself, so it takes the unprefixed rows root; ``emit_booth_math`` and
+    # ``emit_math_join`` write into the already-prefixed directory.
+    rows_root = out / 'rows'
     rows_ref = reference / 'rows' / Path(*pdirs) if pdirs else reference / 'rows'
     rows_out = out / 'rows' / Path(*pdirs) if pdirs else out / 'rows'
-    rows_manifest = reference / 'arithmetic-rows.json'
+    rows_manifest = base / 'arithmetic-rows.json'
...
-    subprocess.run([str(ae), 'row-aliases', ..., str(rows_out), cad,
+    subprocess.run([str(ae), 'row-aliases', ..., str(rows_root), cad,
```

`rows_root` 对无前缀例等于 `rows_out`，故非前缀例行为不变（§3.3 三例回归通过）。

### 3.2 前后证据（真实 bridge 例，`bridge-radix8-area-high-b63`）

参考流水线（Python `run_with_lean.py`，`--module-prefix Bit0`）完整跑通，
`lean-audit/index.json` → `independently_audited=true`，
`audit_theorem=AffinityEngine.Bit0.End2End.mult`，`axiom_violations=[]`。
随后对同一参考树分别用 HEAD 脚本与修复脚本驱动 `cpp_generate`：

修复前（HEAD 脚本）：

```
subprocess.CalledProcessError: Command '[... 'row-aliases',
  '.../reference/proof-source/arithmetic-rows.json', ...]' returned non-zero exit status 2.
```

即读错路径（缺 `Bit0/`）→ `ae-emit row-aliases` exit 2 → **cross-replay 崩溃**
（与审计 §5 逐字一致）。证据：`/tmp/opencode/bridge-before.out`。

修复后（工作树脚本）：

```json
{
  "case": "bridge-radix8-area-high-b63",
  "cpp_first_divergence": null,
  "cpp_chain_matches_reference": true,
  "mismatch_count": 0,
  "cpp_module_count": 88,
  "cpp_chain_audited": true
}
```

即：C++ 生成整树与参考 **byte-identical**（88 模块 0 分歧），且生成子链在 Lean
内核独立编译到 `WeightedChain`（`cpp_chain_audited=true`）。证据：
`/tmp/opencode/bridge-after.out`。

### 3.3 非前缀例回归（`--case` 全跑）

`python3 scripts/m5_p4_cross_replay.py --case irr-simple-1x1-b0 --case
fixed-simple-4x3-a0-b5 --case m4-signed-assumed-2x2-c2 --out ...` → 三例均
`python_audited=true`、`cpp_chain_matches_reference=true`、`cpp_chain_audited=true`
（`/tmp/opencode/m5fixbuild-xreplay.log`）。同法对带 `--module-prefix Bit0` 的
`fixed-simple-4x3-a0-b5` 变体验证前缀推送路径：修复前崩溃、修复后
`mismatch_count=0` 且 21 模块编译到 `WeightedChain`（`/tmp/opencode/before.out`、
`/tmp/opencode/after.out`）。

---

## 4. §9.5/§9.7 —— G3 命名与链接共存测试（纳入仓库）

审计 §6 已代建该测试（`/tmp/opencode/m5audit/coexist/`、`install.log`）；此前仓库仅有
`nm` 扫描、无链接层测试。现将审计实现纳入仓库：

- `tests/g3_coexist/`：第二静态库 `libother.a`（在**全局作用域**定义同名
  `Engine`/`search`/`read_file`）+ 同一消费者两编译单元
  （`consumer_a.cpp`=`other.hpp`→`engine.hpp`；`consumer_b.cpp`=反序）+ 共享检查体；
  `find_package(AffinityEngine)` 从**安装后的 SDK** 构建，链接
  `AffinityEngine::affinity_engine` 与 `other` 并调用两库。
- `tests/test_g3_coexist.py`：opt-in（`AE_G3_COEXIST=1`），安装 SDK（`--component sdk`）
  → `find_package` 构建 → 运行并断言 `coexistence failures: order-a=0 order-b=0`；
  另断言 `<build>/audit/ae-audit` 不链接任何 `affinity_engine` 符号（审计 §2/§6）。

运行：

```bash
$ AE_G3_COEXIST=1 AFFINITY_ENGINE_CPUS=1 python3 -m unittest tests.test_g3_coexist -v
test_audit_driver_links_no_engine_symbols ... ok
test_two_libraries_coexist_in_both_include_orders ... ok
Ran 2 tests ... OK

$ python3 -m unittest tests.test_g3_coexist -v      # 默认套件
Ran 2 tests ... OK (skipped=2)
```

两库各自语义保持：全局 `Engine::tag()=7`、`search(41)=42`、`read_file="other"`；
`affinity_engine::Engine` 预取消 search 返回 `Stage::Cancelled` 且无 run 目录——两种
头文件包含顺序均 0 失败。

---

## 5. 回归（G0 构建/测试，未改动的路径）

- GCC Release 构建：configure exit 0；`cmake --build build -j1` **exit 0**（62.8 s）；
  `(cd build && ctest --output-on-failure)` → **8/8 passed, 0 failed**。
- Clang ASan/UBSan：**8/8 passed**（§2.3）。
- `tests.schema.test_cpp_emit`（覆盖 `emit_math` 生成端）：**25 OK / 2 skipped**（884.9 s）。
- 新增 `tests/test_g3_coexist` 默认 **skipped=2**（不影响既有计数）。

---

*证据目录：`/tmp/opencode/`（`m5fixbuild-asan-config.log`、`m5fixbuild-asan-build.log`、
`m5fixbuild-fuzz-config.log`、`m5fixbuild-fuzz-build.log`、`m5fixbuild-{fuzz_aiger,fuzz_json,
fuzz_dimacs,fuzz_lrat}.log`、`m5fixbuild-gcc-build.log`、`m5fixbuild-xreplay.log`、
`m5fixbuild-xreplay/`、`emit_math_HEAD.cpp`、`before.out`、`after.out`、`bridge-before.out`、
`bridge-after.out`、`m5fixbuild-bridge-ref/`、`m5fixbuild-prefix-ref/`）。产品行为仅由上述
两处最小改动改变，其余为新增测试。*
