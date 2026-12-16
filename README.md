# AffinityEngine：裁剪 AIG 自动证明程序
本包把**证明程序**与历史证明证书分开。包括 Python 搜索与 Lean 代码生成器、可单独构建的 C++ 局部压缩器识别器、Lean 共用检查模块、依赖定义、样例，以及算法说明。历史切点、guard、LRAT、最终定理的 .olean 和逐例配置均不作为运行输入，也未随本包附带。共用 Lean 检查模块以源码形式随包提供，运行前需用 `scripts/build.sh` 一次性编译为 .olean（该产物不入库）；之后每次运行只重新生成并编译本例定理。

## 依赖与运行
在 Linux x86-64 上使用 Python 3.10+、C++20 编译器、GMP C++ 开发库、zstd、CaDiCaL、Lean/Lake **4.31.0**。PacSat 源码与 mathlib 依赖锁文件在 `toolchain/`。CaDiCaL 测试版本对应提交 `14593f819cb242082b127396218bd60889409737`。Lean 的核心依赖中部分为同版本预编译的 .olean；本包不是全部依赖的纯源码发行版。

```bash
scripts/build.sh                       # toolchain + foundation + affine extractor
python3 run_example.py radix8-area_speed-high
```

`scripts/build.sh` 是统一构建入口：默认依次构建 Lean/Lake toolchain、foundation .olean 和 `affine-extract`，也可只构建单项（`scripts/build.sh toolchain|foundation|affine`），已存在的产物默认跳过（`-f` 强制重建）。

直接入口是 `python3 search/run_with_lean.py`。它会自动识别 CaDiCaL、Lean 与 `affine-extract`（缺失时自动运行 `scripts/build_affine.sh` 构建），并从 `toolchain/` 汇出 Lean 依赖路径；也可用环境变量 `LEAN`、`CADICAL`、`PAC_SAT_LEAN_DIR` 覆盖。并发用 `--jobs`（默认 4）。SAT 预算默认用 CaDiCaL 冲突数 `--conflicts`（默认 5000000，结果可复现）；`--solver-seconds` 退化为挂起兜底（有冲突预算时下限 600s）。传 `--conflicts 0` 可回到时间预算，环境变量 `AFFINITY_ENGINE_CONFLICTS` 可作默认值。每次运行打印输出目录；`--out` 必须位于 /tmp 且尚不存在。完整参数见 `python3 search/run_with_lean.py --help`。

选择 `examples/unsigned_mult_partial_out` 中的例子并自动创建输出目录：

```bash
python3 run_example.py --list
python3 run_example.py radix8-area_speed-high --output-index 1 --sat-seconds 30 --jobs 4
python3 run_example.py radix8-area_speed-low --product-bit 0
python3 run_example.py radix4-area_speed-low
python3 run_example.py simple-area-p8
```

选择脚本根据清单匹配输出端口与乘积位并核对文件哈希。可以指定 `--output-index` 或 `--product-bit`，两者都从 0 开始。省略时选 PO0。运行自己的 AIG 时，显式指定两个连续、按 LSB 优先排列的无符号操作数宽度和输出对应关系：

```bash
python3 search/run_with_lean.py your-input.aig --out /tmp/affinity_engine-out \
    --a-width 32 --b-width 32 --output-index 1 --product-bit 29
```

例如对仓库内 `examples/unsigned_irregular_shape` 的 16×16 全输出 AIG 验证第 8 位（先使用无证书模式）：

```bash
python3 search/run_with_lean.py \
  examples/unsigned_irregular_shape/and-16x16.aig \
  --out /tmp/affinity_engine-16-p8 --a-width 16 --b-width 16 \
  --output-index 8 --product-bit 8 --model simple --no-cert
```

省略输出选择时使用 PO0，乘积位默认为 `A宽度+B宽度-1`。新搜索省略操作数宽度时为兼容旧用法沿用 32×32；其他宽度需显式传入 `--a-width` 和 `--b-width`。SAT 时限适用于 edges、tail 和 terminal 的单次求解。endpoint 细化阶段至少使用 60 秒，frontier 和 Lean 生成阶段有各自固定的限制。整个 edges 和 endpoint 阶段各有 1800 秒总时限，因此增大单次时限不保证所有候选都能用满该时间。

### 常数输入位（场景 A）

操作数某些逻辑位已在电路中 tie-off 时，用可重复的 `--fixed a:0=0`（默认 `--layout keep` 保留 PI 编号）或规范 `InputSpec` JSON（`--input-spec FILE`，用于紧凑/稀疏布局）描述规格；场景 A 对剩余自由输入产出**无条件**定理。规范哈希 `spec_sha256` 覆盖固定位，`--resume-lean` 对规格不一致拒绝恢复。

```bash
python3 search/run_with_lean.py examples/fixed_bits/and-4x3-a0fixed.aig \
    --input-spec examples/fixed_bits/spec-a0fixed.json --model simple --out /tmp/fixed-a0
```

`examples/fixed_bits/` 与 [M2 进展](docs/M2-progress.md) 说明了支持的布局、模型范围（目前固定位的完整证书仅 `simple` 模型）以及场景 B 的推迟。

证书模式若因 LRAT 达到文件大小限额而中止，会删除部分证明并自动以 512 MiB 限额重试一次。超时或其他求解失败也会清理部分证明，避免无效产物持续占用 `/tmp`。

进位搜索会从 AIG 中识别前缀进位组，并恢复组内两行加法器输入的位权。采样提供候选位权，整数仿射重写与 LRAT 证明共同验证每条边。SAT 查询只展开进位组和残余项所需的门定义，Lean 重放仿射重写、门定义和上下界证书。

### 无证书（speed-first）模式
给 `run_with_lean.py` 或 `run_example.py` 加 `--no-cert` 可让搜索优先速度：SAT 筛选不再写/检查 LRAT（求解器的 UNSAT 直接采信），并且完全跳过 Lean 源码生成与内核审计。搜索决策与证书模式一致，但**不产生任何证书**——闭合只表示「求解器说 UNSAT」，不能算证明。

```bash
python3 search/run_with_lean.py examples/unsigned_mult_partial_out/simple-area-p8.aig \
    --out /tmp/affinity_engine-p8 --product-bit 8 --no-cert
python3 run_example.py simple-area-p8 --no-cert
```

此模式不需要 Lean/Lake（可省略 `LEAN`，也不必先构建 `toolchain`）。输出目录里没有 `proof-source/`、`*.lrat`、`*.lean`；顶层 `status.json` 记为 `cert_mode: "none"`、`lean_end_to_end: "skipped_no_cert"`，仅当外部搜索闭合时返回 0。（内部把 `rup_checked`/`exact_RUP` 视为「求解器采信、未检查」。）

## 什么才算证明通过
- `search/status.json` 的 `external_terminal: screened` 只表示外部搜索与证书预检完成。
- 顶层 `status.json` 的 `lean_end_to_end: audited` 才表示 Lean 构建和独立导入都通过；最终定理名为 `AffinityEngine.End2End.mult`（带加数 `C` 时为 `AffinityEngine.End2End.mac`）。可查看 `lean-audit/AuditGenerated.log`。验证不信任求解器的 UNSAT 报告，使用 Lean 中经证明的检查器与 `native_decide`。
- `--no-cert` 模式不产生证明：搜索仅采信求解器的 UNSAT，`status.json` 的 `cert_mode` 为 `none`、`lean_end_to_end` 为 `skipped_no_cert`，不能据此认为证明通过。
- 证明规格是 **unsigned A×B**，A、B 为任意正宽度且可以不同，一次运行验证一个保留端口对应的乘积位，支持指定第 0 至 `A+B-1` 位。程序按网表信号自动选择 Booth8、Booth4 或普通 AND 部分积，也可用 `--model radix8`、`--model radix4` 或 `--model simple` 指定参考模型。能否完成取决于具体网表和搜索预算。
- Booth 搜索判断哪组操作数用于编码，并逐行选择按最高控制位或按负 digit 取反的表示。所选模型记录在 `search/frontier/summary.json`。
- 搜索未闭合时，脚本打印原因和结果目录，并以状态码 2 退出。详细原因见 `search/terminal/result.json`。
- 初次搜索未闭合时，程序会尝试补搜断档附近的区间进位。区间细化得到精确进位后，程序会用它继续验证后续候选，并在有新的终端进位时重试输出检查。默认最多进行 4 轮。可给 `run_with_lean.py` 加 `--recovery-rounds 0` 来跳过这一步。恢复过程的日志名以 `recovery-` 开头。
- 从二进制乘法入门，见 [端到端算法原理导读](docs/algorithm-overview.md)。长进位边的实现细节见 [前缀进位恢复专题](docs/carry-recovery.md)，分阶段入口见 [搜索说明](search/README.md)。

### 输出目录与恢复
如果一次运行已完成外部搜索，可用 `python3 search/run_with_lean.py 原始输入.aig --out /tmp/原输出目录 --resume-lean` 恢复。程序从已有搜索记录读取输出索引和乘积位，并在该目录下新建子目录重新生成、构建和审计证明。顶层 `status.json` 的 `lean_audit` 指向实际审计索引。

### 从完整乘法器构建普通部分积样例

`examples/unsigned_mult_partial_out` 中的 `simple-area-p8/p27/p63` 是从完整 AND 部分积乘法器截取的第 8、27、63 位。以下命令展示如何从仓库内的 33×33 全输出样例构建新的裁剪样例。输入文件的 `A+B` 个输出应按乘积位从低到高排列，生成器用抽样检查输入和输出映射，并记录原文件与裁剪文件的哈希。操作数宽度可用 `--a-width` 和 `--b-width` 指定（默认均为 32）。默认使用 ABC 的 `strash` 保留压缩树，`--flow synthesis`（`strash; balance; rewrite; refactor; balance`）做真实重写但保留部分积切点，`--flow optimized` 是历史上更激进的 flow（含 `rewrite -z`，会重结合部分积；搜索靠 `search/recover_compressors.py` 的有界压缩器恢复）。将 ABC 可执行文件的位置设在 `ABC` 环境变量中：

```bash
python3 search/build_simple_examples.py \
  examples/unsigned_irregular_shape/simple-33x33.aig \
  --abc "$ABC" --out /tmp/simple-pp-examples \
  --a-width 33 --b-width 33 --bits 8 32 65
```
