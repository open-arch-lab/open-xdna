# `ct_vcvt`：访存附带的格式转换单元

> 状态：已冻结 ｜ 架构文档：[CT 微架构 §1.1、§3](../../arch/ct-uarch.md)

## 1. 功能概述

![ct_vcvt 框图](fig/ct_vcvt/ct-vcvt-block.png)

读图提示：上半部分是存储方向，源在 E1 级从寄存器读出，结果写回寄存器或者交给 `ct_lsu`。下半部分是加载方向，原始数据在 E7 级到达，结果写入累加器。标志旁边标的是给出它的级：`f2i` 和 `vfloor` 的结果同在 E2 级给出，其余三种标志比对应的结果早。

`ct_vcvt` 执行两个访存槽中的格式转换：

- `st` 槽：降精度、打包、浮点转换和取整。结果写入 `w`、`x`（`vsrs`、`vpack`、`vconv`、`vfloor`），或者作为存储数据交给 `ct_lsu`（`vst.srs`、`vst.pack`、`vst.conv`）。
- `lda` 槽：加载之后的升精度和浮点转换，结果写入累加器（`vlda.ups`、`vlda.conv`）。

本模块例化一个 `ct_srs`（`SRC_W` = 1024）和一个 `ct_ups`（`SRC_W` = 256）。所有运算都是全流水的，本模块不产生停顿。

**不负责**：访问数据存储，由 `ct_lsu` 负责；`mv` 槽中的转换指令（`vups`、`vsrsm`、`vconv.fp32.bf16`），由 `ct_vmv` 执行；`ldb` 槽的解包，由 `ct_dcmp` 执行。

## 2. 接口

### 2.1 参数

<!-- gen:parameters -->

| 参数 | 类型 | 默认值 | 支持的值 | 说明 |
| --- | --- | --- | --- | --- |
| `TIER2` | `int` | `1` | `0`、`1` | 1 表示实现 tier2 指令 |

<!-- /gen -->

### 2.2 类型

<!-- gen:types -->

**`ct_pipe_t`** — 流水线推进信号，由 `ct_ctrl` 广播

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `step` | `[5]` | 后端在本拍结束时推进一级 |
| `iss` | `[4]` | D 级的包在本拍发射。为 1 时 `step` 也为 1 |
| `seq` | `[3:0]` | D 级的包如果发射，它的发射序号的低 4 位 |

**`ct_vf_e`** — 向量寄存器堆的选择

| 名称 | 值 | 说明 |
| --- | --- | --- |
| `CT_VF_X` | `0` | `x0` 到 `x11`，及其 `w`、`y` 视图 |
| `CT_VF_Q` | `1` | `q0` 到 `q3` |
| `CT_VF_CM` | `2` | `cm0` 到 `cm8`，及其 `bm`、`am` 视图 |

**`ct_vsel_t`** — 向量寄存器的一段。数据总线上从最低位开始依次放被选中的切片

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `file`（`ct_vf_e`） | `[9:8]` | 寄存器堆 |
| `idx` | `[7:4]` | `x`、`q` 或 `cm` 的编号。选中 `y` 时为低半 `x` 的编号 |
| `mask` | `[3:0]` | 选中的 256 位切片。`cm` 的第 i 位对应 `[256i+255:256i]`；`x` 的第 0、1 位对应 `wl`、`wh`，第 2、3 位对应下一个 `x` 的 `wl`、`wh`；`q` 为 `0001` |

**`ct_vwr_t`** — 对向量寄存器的一次写

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `we` | `[1039]` | 写有效 |
| `byp` | `[1038]` | 结果同时送到 `mv` 槽向量旁路，随 `we` 有效 |
| `stg` | `[1037:1034]` | 生产者所在的级，随 `we` 有效 |
| `sel`（`ct_vsel_t`） | `[1033:1024]` | 目的寄存器，随 `we` 有效 |
| `data` | `[1023:0]` | 写入的值，从最低位开始依次对应选中的切片，随 `we` 有效 |

**`ct_vop_t`** — 向量寄存器堆给出的操作数

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `rs` | `[6655:5632]` | 对应 `ct_vrd_t.rs`，E1 级的值 |
| `ru` | `[5631:5376]` | 对应 `ct_vrd_t.ru`，E7 级的值（tier2） |
| `rq` | `[5375:5248]` | 对应 `ct_vrd_t.rq`，E2 级的值 |
| `mva` | `[5247:4224]` | 对应 `ct_vrd_t.mva`（tier2） |
| `mvb` | `[4223:3712]` | 对应 `ct_vrd_t.mvb`（tier2） |
| `vca` | `[3711:2688]` | 对应 `ct_vrd_t.vca`（tier2） |
| `vcb` | `[2687:2176]` | 对应 `ct_vrd_t.vcb`（tier2） |
| `vcq` | `[2175:2048]` | 对应 `ct_vrd_t.vcq`（tier2） |
| `ac1` | `[2047:1024]` | 对应 `ct_vrd_t.ac1`，E3 级的值（tier2） |
| `ac2` | `[1023:0]` | 对应 `ct_vrd_t.ac2`，E3 级的值（tier2） |

**`ct_cr_t`** — 全部控制寄存器，位置与 `CORE_CR` 相同

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `f2f_mask` | `[27:23]` | `crF2FMask` |
| `f2i_mask` | `[22:18]` | `crF2IMask` |
| `srs_sign` | `[17]` | `crSRSSign` |
| `ups_sign` | `[16]` | `crUPSSign` |
| `pack_sign` | `[15]` | `crPackSign` |
| `unpack_sign` | `[14]` | `crUnpackSign` |
| `vadd_sign` | `[13]` | `crVaddSign` |
| `scd_en` | `[12]` | `crSCDEn` |
| `mcd_en` | `[11]` | `crMCDEn` |
| `fp_mask` | `[10:6]` | `crFPMask` |
| `rnd` | `[5:2]` | `crRnd` |
| `sat` | `[1:0]` | `crSat` |

**`ct_t2_t`** — 送给 tier2 单元的槽内容

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `lda_v` | `[110]` | `lda` 槽是 tier2 指令 |
| `ldb_v` | `[109]` | `ldb` 槽是 tier2 指令 |
| `st_v` | `[108]` | `st` 槽是 tier2 指令 |
| `mv_v` | `[107]` | `mv` 槽是 tier2 指令 |
| `vec_v` | `[106]` | `vec` 槽是 tier2 指令 |
| `lda` | `[105:85]` | `lda` 槽的位，随 `lda_v` 有效 |
| `ldb` | `[84:69]` | `ldb` 槽的位，随 `ldb_v` 有效 |
| `st` | `[68:48]` | `st` 槽的位，随 `st_v` 有效 |
| `mv` | `[47:26]` | `mv` 槽的位，随 `mv_v` 有效 |
| `vec` | `[25:0]` | `vec` 槽的位，随 `vec_v` 有效 |

**`ct_t2flag_t`** — tier2 单元对粘滞状态位的置位，为 1 时把对应位置 1

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `sparse_of` | `[18]` | `srSparse_of` |
| `f2f` | `[17:13]` | `srF2FFlags` |
| `f2i` | `[12:8]` | `srF2IFlags` |
| `fp` | `[7:3]` | `srFPFlags` |
| `compr_uf` | `[2]` | `srCompr_uf` |
| `ups_of` | `[1]` | `srUPS_of` |
| `srs_of` | `[0]` | `srSRS_of` |

<!-- /gen -->

### 2.3 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `pipe_i` | 入 | `ct_pipe_t` | — | — | 流水线推进信号 |
| `t2_i` | 入 | `ct_t2_t` | — | — | D 级送给 tier2 单元的槽内容，本模块只用 `lda` 和 `st` 槽 |
| `op_i` | 入 | `ct_vop_t` | — | — | 向量操作数，本模块只用 `rs` |
| `s1_i` | 入 | `6b` | — | — | `st` 槽的移位量，E1 级的值 |
| `s7_i` | 入 | `6b` | — | — | `lda` 槽的移位量，E7 级的值 |
| `cr_i` | 入 | `ct_cr_t` | — | — | 控制寄存器的当前值 |
| `raw_a_i` | 入 | `256b` | — | — | `lda` 槽加载的原始数据，E7 级的值 |
| `cv4_o` | 出 | `256b` | 寄存器的组合 | `0` | E4 级送往 `ct_lsu` 的存储数据，随 E4 级的 `vst.pack`、`vst.conv` 有效 |
| `cv6_o` | 出 | `256b` | 寄存器的组合 | `0` | E6 级送往 `ct_lsu` 的存储数据，随 E6 级的 `vst.srs` 有效 |
| `vwr_a_o` | 出 | `ct_vwr_t` | 寄存器的组合 | `0` | `st` 槽转换结果对 `w`、`x` 的写回，E2 或 E4 级 |
| `vwr_u_o` | 出 | `ct_vwr_t` | 组合输出 | `0` | `lda` 槽转换结果对累加器的写回，E7 或 E9 级 |
| `flag_o` | 出 | `ct_t2flag_t` | 组合输出 | `0` | 粘滞标志的置位 |

<!-- /gen -->

## 3. 环境假设

`pipe_i` 和 D 级控制字遵守[流水线约定 §8](pipeline.md#8-单元测试的环境假设)。

- **`VCVT_ENV_OFF`**：`TIER2` 为 0 时，`t2_i.lda_v` 和 `t2_i.st_v` 恒为 0。
- **`VCVT_ENV_RAW`**：E7 级的包有 `vlda.ups` 或 `vlda.conv` 时，`raw_a_i` 是它加载的 32 B，地址低的字节在低位，停顿期间不变。其他情形下它可以是任何值。
- **`VCVT_ENV_RS`**：`op_i.rs` 中超出源宽度的位可以是任何值，停顿期间不变。在 core 中这些位由 `ct_rf_vec` 补 0。

## 4. 行为

### 4.1 识别的指令

- **`VCVT_DECODE`**：`t2_i.st_v` 为 1 时，按[指令集手册 §5.6.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#561-槽内逐-bit-二进制编码)和[指令集手册 §6.4.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/05_vector_and_permute_isa.md#641-槽内逐-bit-二进制编码)识别 `t2_i.st`；`t2_i.lda_v` 为 1 时，按[指令集手册 §5.6.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#561-槽内逐-bit-二进制编码)识别 `t2_i.lda`。各指令的源、控制和结果如下表，括号中是所在的级。
- **`VCVT_OFF`**：`TIER2` 为 0 时，全部输出恒为 0。

| 指令 | 源 | 使用的控制 | 置位的标志 | 结果 |
|---|---|---|---|---|
| `vsrs` | `op_i.rs`（E1） | `s1_i`、`crRnd`、`crSat`、`crSRSSign`（E1） | `srs_of`（E3） | `vwr_a_o` 写 `w` 或 `x`（E4） |
| `vst.srs` | 同上 | 同上 | `srs_of`（E3） | `cv6_o`（E6） |
| `vpack` | `op_i.rs`（E1） | `crSat`、`crPackSign`（E1） | — | `vwr_a_o` 写 `w`（E2） |
| `vst.pack` | 同上 | 同上 | — | `cv4_o`（E4） |
| `vconv.bf16.fp32` | `op_i.rs`（E1） | `crRnd`、`crF2FMask`（E1） | `f2f`（E1） | `vwr_a_o` 写 `w`（E2） |
| `vst.conv.bf16.fp32` | 同上 | 同上 | `f2f`（E1） | `cv4_o`（E4） |
| `vfloor.s32.bf16` | `op_i.rs`（E1） | `s1_i`、`crF2IMask`（E1） | `f2i`（E2） | `vwr_a_o` 写 `x`（E2） |
| `vlda.ups` | `raw_a_i`（E7） | `s7_i`、`crUPSSign`（E7），`crSat`（E8） | `ups_of`（E8） | `vwr_u_o` 写 `bm` 或 `cm`（E9） |
| `vlda.conv.fp32.bf16` | `raw_a_i`（E7） | — | — | `vwr_u_o` 写 `bm`（E7） |

控制寄存器取所写的那一级所在拍的 `cr_i`。源比 `op_i.rs` 窄时用它的低位。

### 4.2 运算

- **`VCVT_SRS`**：`vsrs` 和 `vst.srs` 的结果和越界标志按 [`ct_srs` §4.2](ct_srs.md#42-运算)。源是 `cm` 时用全部 1024 位，是 `bm` 时只用低 512 位，这时其余通道不影响越界标志。槽中 `sgn` 为 1 时目标有符号，为 0 时由 `crSRSSign` 决定。模式如下表。

| 源 | 目的 | `md` = 0 | `md` = 1 |
|---|---|---|---|
| `cm` | `w` 或存储 | `CT_SRS_32_8` | `CT_SRS_64_16` |
| `cm` | `x` | `CT_SRS_32_16` | `CT_SRS_64_32` |
| `bm` | `w` 或存储 | `CT_SRS_32_16` | `CT_SRS_64_32` |

- **`VCVT_PACK`**：`vpack` 和 `vst.pack` 把 512 位的源逐元素变成一半位宽。`sz` 为 0 时 64 个 8 位元素各变成 4 位，为 1 时 32 个 16 位元素各变成 8 位，顺序不变。`sgn` 为 1 时源和目标都有符号，为 0 时两者都由 `crPackSign` 决定，1 为有符号。`crSat` 为 0 时取低一半的位；为 1 或 3 时饱和到目标的取值范围，为 3 并且有符号时下限加 1。越界不置任何标志。
- **`VCVT_BF16`**：`vconv.bf16.fp32` 和 `vst.conv.bf16.fp32` 把 16 个 `fp32` 各舍入成 `bf16`，结果和每个通道的标志按[指令集手册 §6.4.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/05_vector_and_permute_isa.md#642-寄存器级量化与类型转换指令全表)。
- **`VCVT_FLOOR`**：`vfloor.s32.bf16` 把 16 个 `bf16` 各乘以 2^s，向下取整并饱和到 32 位有符号整数，结果和每个通道的标志按[指令集手册 §6.4.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/05_vector_and_permute_isa.md#642-寄存器级量化与类型转换指令全表)。s 是 `s1_i` 的 6 位，按二补数理解，取值 −32 到 31。
- **`VCVT_UPS`**：`vlda.ups` 的结果和越界标志按 [`ct_ups` §4](ct_ups.md#4-行为)，`sat_i` 在 `crSat` 为 1 或 3 时为 1，为 0 时为 0。槽中 `sgn` 为 1 时源有符号，为 0 时由 `crUPSSign` 决定。目的是 `cm` 时模式为 `CT_UPS_8_32`（`md` = 0）或 `CT_UPS_16_64`（`md` = 1），是 `bm` 时为 `CT_UPS_16_32` 或 `CT_UPS_32_64`。
- **`VCVT_FP32`**：`vlda.conv.fp32.bf16` 的每个 `fp32` 通道高 16 位是源的 `bf16`，低 16 位为 0。

### 4.3 输出

- **`VCVT_FLAG`**：`flag_o` 的各字段只在上表所写的级有相应指令时可以不为 0。`srs_of`、`ups_of` 是各通道越界的或。`f2f` 是各通道标志按位或之后与 `crF2FMask` 按位与，`f2i` 同样使用 `crF2IMask`；掩码取 E1 级的值。其余字段恒为 0。
- **`VCVT_WR`**：`vwr_a_o.we` 和 `vwr_u_o.we` 只在上表所写的级有相应指令时为 1，这时 `stg` 等于那一级的编号，`byp` 为 0，`sel` 是目的寄存器，`data` 中超出目的位宽的位为 0。
- **`VCVT_YOUNG`**：同一拍有两条指令要用同一个写端口时，送出级号小的一条，另一条的写入丢弃。丢弃写入不影响它的标志。
- **`VCVT_CV`**：E4 级的包有 `vst.pack` 或 `vst.conv` 时，`cv4_o` 是它的结果；E6 级的包有 `vst.srs` 时，`cv6_o` 是它的结果。

写使能和标志不受 `step` 控制，由寄存器堆和 `ct_csr` 只在推进拍写入。

## 5. 复位与异常

- **`VCVT_RST`**：复位拍的下一拍，各级都是空包，各写使能和 `flag_o` 为 0。这一拍没有存储指令，`cv4_o` 和 `cv6_o` 按 §7 未定义。

## 6. 时序

各指令从读源到写结果的级数见 §4.1 的表，与指令集手册的延迟一致。

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `vwr_u_o` 的 `data` | `raw_a_i` |
| `flag_o` 的 `f2f` | `op_i`、`cr_i` |

<!-- /gen -->

## 7. 未定义行为

- 一条指令使用的 `crSat` 为 2，或者 `vsrs`、`vst.srs`、`vconv.bf16.fp32`、`vst.conv.bf16.fp32` 使用的 `crRnd` 不是手册列出的 10 个值之一时，这条指令的结果数据和它置位的标志未定义。写使能和目的编号仍然有定义。
- E4 级没有 `vst.pack`、`vst.conv` 时 `cv4_o` 未定义，E6 级没有 `vst.srs` 时 `cv6_o` 未定义。`TIER2` 为 0 时除外。
- `we` 为 0 时，同一个写端口的其余字段未定义。`TIER2` 为 0 时除外。
- 违反 §3 的任何一条环境假设时，从下一拍起到下一个复位拍为止，全部输出和状态未定义。
- 上电之后，到第一个复位拍为止，全部输出和状态未定义。

## 8. 验证对应表

[流水线约定](pipeline.md#10-验证对应表)中适用于本模块的规则也在本模块上检查。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `VCVT_ENV_OFF` | 激励约束 | `TIER2` 为 0 时其他输入取随机值 |
| `VCVT_ENV_RAW` | 激励约束 | 没有规定的拍取随机值 |
| `VCVT_ENV_RS` | 激励约束 | 超出源宽度的位取随机值 |
| `VCVT_DECODE` | 参考模型 | 两个槽的每个助记符；目的、源的最小和最大编号；不属于本模块的槽内容取随机值 |
| `VCVT_OFF` | 断言 | 每一拍 |
| `VCVT_SRS` | 参考模型 | 表中 6 种组合；`sgn` 与 `crSRSSign` 的全部组合；源为 `bm` 时高 512 位取会越界的值；控制寄存器在 E1 之后改变 |
| `VCVT_PACK` | 参考模型 | 两种位宽；`sgn`、`crPackSign` 与 `crSat` 的全部组合；每个元素在上下限附近 |
| `VCVT_BF16` | 参考模型 | 10 种舍入方式与正负、四种余数的组合；舍入到无穷；次正规数；NaN 的尾数只在低 16 位；零；无穷 |
| `VCVT_FLOOR` | 参考模型 | s 为 −32、−1、0、1、31；越过上下限；负数的小数部分不为 0；次正规数；NaN；无穷；源为 `w` 和 `am` |
| `VCVT_UPS` | 参考模型 | 4 种模式；`sgn` 与 `crUPSSign` 的全部组合；`crSat` 在 E7 与 E8 之间改变；`s7_i` 在 E7 之后改变 |
| `VCVT_FP32` | 参考模型 | 随机位模式 |
| `VCVT_FLAG` | 参考模型 | 只有一个通道置位；掩码的每一位；没有相应指令时为 0 |
| `VCVT_WR` | 参考模型 | 每个写端口的每种级；目的为 `w` 的高半和低半 |
| `VCVT_YOUNG` | 参考模型 | `vsrs` 之后相隔 2 个包的 `vpack`；`vlda.ups` 之后相隔 2 个包的 `vlda.conv` |
| `VCVT_CV` | 参考模型 | 连续几条带转换的存储；停顿多拍 |
| `VCVT_RST` | 参考模型 | 各级都有指令时复位 |

## 9. 示例

`vst.srs.s8.s32` 与它后面的 `vpack.s8.s16` 相隔 2 个包，没有停顿。

| 拍 | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| `vst.srs` 所在的级 | E1 | E2 | E3 | E4 | E5 | E6 |
| `vpack` 所在的级 | — | — | E1 | E2 | E3 | E4 |
| 输出 | — | — | `flag_o.srs_of` | `vwr_a_o` 写 `vpack` 的结果 | — | `cv6_o` 为 `vst.srs` 的结果 |

把 `vst.srs` 换成 `vsrs` 时，两条指令在第 3 拍都要用 `vwr_a_o`，只有 `vpack` 的结果写回。编译器不会产生这种间隔。
