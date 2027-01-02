# `ct_vmac`：`vec` 槽矩阵运算单元

> 状态：已冻结 ｜ 架构文档：[CT 微架构 §1.1、§3](../../arch/ct-uarch.md)

## 1. 功能概述

![ct_vmac 框图](fig/ct_vmac/ct-vmac-block.png)

读图提示：乘数在 E1 级读入并按 `conf` 排列，累加器在 E3 级读入，先清零或移位，再取负。整数和浮点共用乘法阵列，之后分成两条求和通路，分别在 E5 和 E6 级写回，同一拍都要写时送出 E5 级的写入。浮点通路先把乘积和累加器一起按最大指数对齐，再求和。

`ct_vmac` 执行 `vec` 槽的全部指令：整数和 `bf16` 的矩阵乘、卷积、逐元素乘及其累加，累加器的加、减、取负、清零，以及 `vmov.d`。运算的形状、位宽和符号由 `r` 寄存器中的 32 位控制字 `conf` 在运行时给出。

每拍可以接受一条指令，任何模式都不停顿。整数结果经本模块内部的旁路，提前一拍交给后面的整数累加。

**不负责**：`mv` 槽的 `vmov`，由 `ct_rf_vec` 完成。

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
| `t2_i` | 入 | `ct_t2_t` | — | — | D 级送给 tier2 单元的槽内容，本模块只用 `vec` 槽 |
| `op_i` | 入 | `ct_vop_t` | — | — | 向量操作数，本模块只用 `vca`、`vcb`、`vcq`、`ac1` 和 `ac2` |
| `conf_i` | 入 | `32b` | — | — | `vec` 槽的 `conf`，E1 级的值 |
| `cr_i` | 入 | `ct_cr_t` | — | — | 控制寄存器的当前值，本模块只用 `fp_mask` |
| `vwr_o` | 出 | `ct_vwr_t` | 寄存器的组合 | `0` | 对累加器的写回，E5 或 E6 级 |
| `flag_o` | 出 | `ct_t2flag_t` | 组合输出 | `0` | 浮点标志的置位，E7 级 |

<!-- /gen -->

## 3. 环境假设

`pipe_i` 和 D 级控制字遵守[流水线约定 §8](pipeline.md#8-单元测试的环境假设)。

- **`VMAC_ENV_OFF`**：`TIER2` 为 0 时，`t2_i.vec_v` 恒为 0。
- **`VMAC_ENV_HIGH`**：左操作数是 `x` 时 `op_i.vca` 的高 512 位，以及累加器是 `bm` 时 `op_i.ac1`、`op_i.ac2` 的高 512 位，可以是任何值，停顿期间不变。在 core 中这些位由 `ct_rf_vec` 补 0。

## 4. 行为

### 4.1 识别的指令

- **`VMAC_DECODE`**：`t2_i.vec_v` 为 1 时，按[指令集手册 §7.2.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/06_matrix_and_accum_isa.md#722-槽内逐-bit-二进制编码26-bit-vec-槽)、[指令集手册 §7.3.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/06_matrix_and_accum_isa.md#731-槽内逐-bit-二进制编码)和[指令集手册 §6.1.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/05_vector_and_permute_isa.md#611-槽内逐-bit-二进制编码)识别 `t2_i.vec`。
- **`VMAC_OFF`**：`TIER2` 为 0 时，全部输出恒为 0。

指令分成三类，以下分别称为**整数指令**、**浮点指令**和**搬运指令**：

| 类别 | 指令 | 目的 |
|---|---|---|
| 整数 | `vmul`、`vnegmul`、`vmac`、`vmsc`、`vnegmac`、`vnegmsc`、`vaddmac`、`vaddmsc`、`vsubmac`、`vsubmsc`、`vadd`、`vsub`、`vnegadd`、`vnegsub`、`vneg` | `cm` |
| 浮点 | `vmul.f`、`vnegmul.f`、`vmac.f`、`vmsc.f`、`vaddmac.f`、`vaddmsc.f`、`vadd.f`、`vsub.f`、`vnegadd.f`、`vnegsub.f`、`vneg.f` | `bm` |
| 搬运 | `vclr`（`cm`）、`vmov.d` | `cm` |
| 搬运 | `vclr`（`bm`） | `bm` |

### 4.2 操作数

- **`VMAC_SRC`**：乘法的左操作数是 `op_i.vca`，右操作数是 `op_i.vcb`，稀疏形式的掩码是 `op_i.vcq`，控制字是 `conf_i`，都取 E1 级的值。左操作数是 `x` 时只用 `op_i.vca` 的低 512 位。
- **`VMAC_ACC`**：第一累加器 `acc1` 是 `op_i.ac1`，第二累加器 `acc2` 是 `op_i.ac2`，取 E3 级的值，旁路时除外。`vmov.d` 的源是 `op_i.ac1`。累加器是 `bm` 时只用低 512 位。
- **`VMAC_BYP`**：第 t 拍 E5 级的包 P 写 `cm`，E3 级的包 C 有整数指令，并且 C 的 `acc1` 或 `acc2` 与 P 的目的是同一个 `cm` 时，C 的这个累加器用 P 正在写入的值代替 `op_i` 的值。P 可以是整数指令、`vclr` 或 `vmov.d`。浮点指令和 `vmov.d` 的源不接受旁路。

判断旁路时不看 `step`，也不看 P 的写入是否被寄存器堆丢弃。

### 4.3 整数运算

- **`VMAC_INT`**：乘积 P 按 `conf` 的 `amode`、`bmode`、`variant` 由[指令集手册 §7.1.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/06_matrix_and_accum_isa.md#712-硬件矩阵卷积逐元素稀疏模式-amode-bmode-variant-对照总表)和[指令集手册 §7.2.3](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/06_matrix_and_accum_isa.md#723-矩阵乘与乘累加助记符编码位与数学公式总表)确定，两个操作数的符号由 `sgn_x`、`sgn_y` 决定，复数模式的逐项取负由 `sub_mask` 决定。累加器的处理和取负按[指令集手册 §7.2.3](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/06_matrix_and_accum_isa.md#723-矩阵乘与乘累加助记符编码位与数学公式总表)：`zero_acc` 先于 `shift16`，`shift16` 先于取负，指令中的取负位与 `conf` 的 `sub0`、`sub1`、`sub2` 分别异或。结果对通道宽度取模，通道宽度由 `amode` 决定。没有乘积的指令按[指令集手册 §7.3.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/06_matrix_and_accum_isa.md#732-纯累加器指令变体表)，忽略 `bmode`、`variant`、`sub0`、`sgn_x`、`sgn_y` 和 `sub_mask`。
- **`VMAC_MOVE`**：`vclr` 的结果为 0，`vmov.d` 的结果等于源。

### 4.4 浮点运算

- **`VMAC_FLOAT`**：每个 `fp32` 通道的结果按[指令集手册 §7.2.3](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/06_matrix_and_accum_isa.md#723-矩阵乘与乘累加助记符编码位与数学公式总表)的“浮点归约的步骤”得到。参与归约的是这个通道的全部乘积项，以及按 `zero_acc`、`shift16` 和取负处理之后的 `acc1`、`acc2`。没有乘积的指令忽略 `amode`、`bmode`、`variant` 和 `sub0`。
- **`VMAC_FP_FLAG`**：E7 级的包有浮点指令时，`flag_o.fp` 是各通道标志按位或之后，与这一拍的 `cr_i.fp_mask` 按位与的结果，否则为 0。`vclr` 不置标志。`flag_o` 的其余字段恒为 0。

### 4.5 写回

- **`VMAC_WR`**：E5 级的包写 `cm` 时，`vwr_o` 写全部 1024 位，`stg` 为 5；E6 级的包写 `bm` 时，`vwr_o` 写 512 位，`stg` 为 6，`data` 的高 512 位为 0。`byp` 为 0。没有这样的包时 `we` 为 0。
- **`VMAC_YOUNG`**：同一拍 E5 级的包写 `cm`，E6 级的包写 `bm` 时，只送出 E5 级的写入，E6 级的写入丢弃。丢弃写入不影响标志。

写使能和标志不受 `step` 控制，由寄存器堆和 `ct_csr` 只在推进拍写入。

## 5. 复位与异常

- **`VMAC_RST`**：复位拍的下一拍，各级都是空包，`vwr_o.we` 和 `flag_o` 为 0。

## 6. 时序

| 类别 | 读乘数和 `conf` | 读累加器 | 写回 | 置标志 | 对同一累加器连续累加的最小间隔 |
|---|---|---|---|---|---:|
| 写 `cm` 的指令 | E1 | E3 | E5 | — | 2 个包 |
| 写 `bm` 的指令 | E1 | E3 | E6 | E7，`vclr` 不置标志 | 4 个包 |

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `flag_o` 的 `fp` | `cr_i` |

<!-- /gen -->

## 7. 未定义行为

- 有乘积的指令使用的 (`amode`, `bmode`, `variant`) 不是手册列出的 26 种之一，或者与指令的形式不符时，这条指令的结果数据未定义。如果它是浮点指令，它在 E7 级时的 `flag_o.fp` 也未定义。相符是指：整数指令用 `amode` 0 或 1 的模式，浮点指令用 `amode` 2 的模式；稀疏模式用右操作数为 `qx` 的形式，左操作数的 `x`、`y` 与模式表一致；其他模式用两个 `x` 的形式。
- 没有乘积的整数指令使用的 `amode` 为 2 或 3 时，结果数据未定义。
- `conf` 的第 14、15 位和第 24 到 31 位不影响任何输出。
- `vwr_o.we` 为 0 时，`vwr_o` 的其余字段未定义。`TIER2` 为 0 时除外。
- 违反 §3 的任何一条环境假设时，从下一拍起到下一个复位拍为止，全部输出和状态未定义。
- 上电之后，到第一个复位拍为止，全部输出和状态未定义。

结果数据未定义时，写使能和目的编号仍然有定义，后面的指令不受影响，除非它们读取这个结果。

## 8. 验证对应表

[流水线约定](pipeline.md#10-验证对应表)中适用于本模块的规则也在本模块上检查。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `VMAC_ENV_OFF` | 激励约束 | `TIER2` 为 0 时其他输入取随机值 |
| `VMAC_ENV_HIGH` | 激励约束 | 这些位取随机值 |
| `VMAC_DECODE` | 参考模型 | 有乘积的每个助记符的稠密、窄稀疏、宽稀疏形式；没有乘积的每个助记符；目的、源的最小和最大编号。没有合法模式与形式相符的编码，只比较写使能、写回级和目的 |
| `VMAC_OFF` | 断言 | 每一拍 |
| `VMAC_SRC` | 参考模型 | 左操作数为 `x` 和为 `y`；稠密形式时 `vcq` 取随机值 |
| `VMAC_ACC` | 参考模型 | 累加器在 E1、E2 级时的值与 E3 级不同；`bm` 的高半和低半 |
| `VMAC_BYP` | 参考模型 | 每种 P 与整数 C 相隔 2 个包；只有 `acc1`、只有 `acc2`、两者都命中；C 为浮点指令或 `vmov.d` 时不旁路；目的编号不同时不旁路；停顿期间 |
| `VMAC_INT` | 参考模型 | 23 种整数模式与四种符号组合；操作数全部取最大值、最小值；`zero_acc`、`shift16`、三个取负位与指令取负位的全部组合；稀疏掩码每组选中 0 到 4 个的每种位置；`sub_mask` 低 8 位的每一位；结果回绕 |
| `VMAC_MOVE` | 参考模型 | 目的和源的每个编号 |
| `VMAC_FLOAT` | 参考模型 | 3 种浮点模式；手册“浮点归约的例子”中的每一条；次正规数；NaN 的符号和尾数；正负无穷相加；无穷乘零；完全抵消；舍入进位；上溢和下溢边界；指数相差 0、23、24、25 和很大 |
| `VMAC_FP_FLAG` | 参考模型 | 每一位标志单独置位；`fp_mask` 在 E6 与 E7 之间改变；写入被丢弃的指令 |
| `VMAC_WR` | 参考模型 | 连续的整数、连续的浮点指令；停顿多拍 |
| `VMAC_YOUNG` | 参考模型 | 浮点指令之后相隔 1 个包的整数指令 |
| `VMAC_RST` | 参考模型 | 各级都有指令时复位 |

## 9. 示例

三条 `vmac` 累加到 `cm0`，相隔 2 个包，没有停顿。A、B、C 的乘积在每个通道都是 1、2、3，`cm0` 原来是 10。

| 拍 | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|---|---|
| A 所在的级 | E1 | E2 | E3 | E4 | E5 | E6 | E7 | E8 | E9 |
| B 所在的级 | — | — | E1 | E2 | E3 | E4 | E5 | E6 | E7 |
| C 所在的级 | — | — | — | — | E1 | E2 | E3 | E4 | E5 |
| `vwr_o` 的每个通道 | — | — | — | — | 11 | — | 13 | — | 16 |

第 4 拍 B 读累加器，寄存器堆中还是 10，旁路给出 A 正在写入的 11。如果 B 与 A 相隔 1 个包，B 在第 3 拍读累加器，得到 10。
