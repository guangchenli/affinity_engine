# AffinityEngine：39 个裁剪输出的 AIG
这是回归测试用的原始 post-ABC 裁剪网表。包含 Booth4/Booth8 的 low、middle、high 各 12 例（132 个保留输出），以及 3 个普通 AND 部分积的单位投影 `simple-area-p8/p27/p63`，共 135 个保留输出。39 个文件的 SHA-256 都与 `manifest.json` 一致。

- 根目录：39 个二进制 AIGER 网表，以及机器可读的原始 `manifest.json`。
- `outputs.csv`：每个保留输出一行，含端口索引、乘积位、AIGER literal、位宽、符号和哈希。
- `outputs/`：每个网表一份可直接阅读的输出注释。

索引规定：`PO0` 是 AIG 的第一个输出，乘积 bit 0 是最低位。**保留输出没有按乘积位重排序**。例如 `radix8-area_speed-high.aig` 的 PO0、PO1、PO2、PO3 依次对应乘积第 63、29、8、17 位。未列出的位在该 AIG 中没有对应输出端口，不是强制为 0。

这套语料包括普通和 MUX 形式的 Booth4/Booth8（`stratum` 为 `benc_radix4`/`booth_radix8` 等），以及 `stratum: simple` 的普通 AND 部分积投影。清单中的输出映射是待验证的规格，不表示某个求解器已证明该用例。Booth 网表的 ABC 流程：`strash; balance; rewrite; refactor; rewrite -z; balance`；simple 投影默认仅 `strash`。`outputs/` 下的可读注释覆盖 Booth 网表。
