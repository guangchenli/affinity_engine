# PowerSCA：裁剪 AIG 冷启动证明程序
本包把**证明程序**与历史证明证书分开。包括 Python 搜索与 Lean 代码生成器、可单独构建的 C++ 局部压缩器识别器、Lean 共用检查模块、依赖定义、样例，以及算法说明。历史切点、guard、LRAT、最终定理的 .olean 和逐例配置均不作为运行输入，也未随本包附带。共用 Lean 依赖带有若干旧模块名；本包带预编译依赖，但每次运行重新生成并编译本例定理。

## 依赖与运行
在 Linux x86-64 上使用 Python 3.10+、C++20 编译器、GMP C++ 开发库、zstd、CaDiCaL、Lean/Lake **4.31.0**。PacSat 源码与 mathlib 依赖锁文件在 `toolchain/`。CaDiCaL 测试版本对应提交 `14593f819cb242082b127396218bd60889409737`。Lean 的核心依赖中部分为同版本预编译的 .olean；本包不是全部依赖的纯源码发行版。

```bash
(cd toolchain && lake exe cache get && lake build)
./build_affine.sh
./prove_p63.sh examples/radix8-area_speed-high.aig
```

也可用环境变量 `LEAN`、`CADICAL` 指向可执行文件，`PAC_SAT_LEAN_DIR` 指向已有 PacSat 的 Lean 工程，`JOBS` 指定并发，`SAT_SECONDS` 指定 SAT 单次求解时限（正整数秒，默认 16）。脚本打印每次独立运行的输出目录。显式传入输出目录时，它应位于 /tmp 且尚不存在；下载包不需要放在 /tmp。完整参数见 `python3 search/run_with_lean.py --help`。

选择 `examples/unsigned_mult_partial_out` 中的例子并自动创建输出目录：

```bash
python3 run_example.py --list
python3 run_example.py radix8-area_speed-high --output-index 1 --sat-seconds 30 --jobs 4
python3 run_example.py radix8-area_speed-low --product-bit 0
```

选择脚本根据清单匹配输出端口与乘积位并核对文件哈希。可以指定 `--output-index` 或 `--product-bit`，两者都从 0 开始。省略时选 PO0。运行自己的 AIG 时，显式指定对应关系：

```bash
./prove_p63.sh your-input.aig --output-index 1 --product-bit 29
```

直接调用 `prove_p63.sh` 时沿用 PO0 对应第 63 位的默认值。SAT 时限适用于 edges、tail 和 terminal 的单次求解。endpoint 细化阶段至少使用 60 秒，frontier 和 Lean 生成阶段有各自固定的限制。整个 edges 和 endpoint 阶段各有 1800 秒总时限，因此增大单次时限不保证所有候选都能用满该时间。

## 什么才算证明通过
- `cold/status.json` 的 `external_terminal: screened` 只表示外部搜索与证书预检完成。
- 顶层 `status.json` 的 `lean_end_to_end: audited` 才表示 Lean 构建和独立导入都通过；最终定理名为 `PowerSCA.OneShotEndToEnd.exact`。可查看 `lean-audit/AuditGeneratedExact.log`。验证不信任求解器的 UNSAT 报告，使用 Lean 中经证明的检查器与 `native_decide`。
- 证明规格是 **unsigned 32×32**，一次运行验证一个保留端口对应的乘积位，支持指定第 0 至 63 位。搜索仍使用 Booth8 加权前沿，能否完成取决于具体网表和搜索预算。
- Booth8 搜索自动判断哪组操作数用于编码，并逐行选择按最高控制位或按负 digit 取反的表示。所选模型记录在 `cold/frontier/summary.json`。
- 搜索未闭合时，脚本打印原因和结果目录，并以状态码 2 退出。详细原因见 `cold/terminal/result.json`。
- 初次搜索未闭合时，程序会尝试补搜断档附近的区间进位。区间细化得到精确进位后，程序会用它继续验证后续候选，并在有新的终端进位时重试输出检查。默认最多进行 4 轮。可给 `prove_p63.sh` 加 `--recovery-rounds 0` 来跳过这一步。恢复过程的日志名以 `recovery-` 开头。
- 算法细节见 `search/PROOF_DESIGN.md`，分阶段入口见 `search/README.md`。

### 输出目录与恢复
如果一次运行已完成外部搜索，可用 `./prove_p63.sh 原始输入.aig /tmp/原输出目录 --resume-lean` 恢复。脚本从已有搜索记录读取输出索引和乘积位，并在新的子目录重新生成、构建和审计证明。顶层 `status.json` 的 `lean_audit` 指向实际审计索引。
