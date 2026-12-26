# `ct_alu`：标量运算单元

> 状态：已冻结 ｜ 架构文档：[CT 微架构 §1.1、§2.1](../../arch/ct-uarch.md)

## 1. 功能概述

![ct_alu 框图](fig/ct_alu/ct-alu-block.png)

读图提示：E1 级完成除乘法以外的全部运算；乘法多用一级，在 E2 给出结果。

`ct_alu` 执行 `alu` 槽的标量运算：加减、逻辑、比较、移位、乘法、除法步进、条件选择、单操作数运算和 `movx`。操作数由 `ct_rf_scalar` 在 E1 级给出，结果送回寄存器堆的写口。写控制寄存器和 `lc` 的 `movx` 也从同一个写口送出，由 `ct_csr` 和 `ct_ctrl` 各自取用。

**不负责**：同在 `alu` 槽编码的其他指令。锁指令由 `ct_lockq` 执行，转移、`done` 和 `event` 由 `ct_ctrl` 执行。`jnzd` 的减 1 由本模块完成，是否转移由 `ct_ctrl` 判断。

## 2. 接口

### 2.1 类型

<!-- gen:types -->

**`ct_pipe_t`** — 流水线推进信号，由 `ct_ctrl` 广播

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `step` | `[5]` | 后端在本拍结束时推进一级 |
| `iss` | `[4]` | D 级的包在本拍发射。为 1 时 `step` 也为 1 |
| `seq` | `[3:0]` | D 级的包如果发射，它的发射序号的低 4 位 |

**`ct_rc_e`** — 标量寄存器的类别

| 名称 | 值 | 说明 |
| --- | --- | --- |
| `CT_RC_R` | `0` | `r0` 到 `r31` |
| `CT_RC_P` | `1` | `p0` 到 `p7` |
| `CT_RC_M` | `2` | `m0` 到 `m7` |
| `CT_RC_DN` | `3` | `dn0` 到 `dn7` |
| `CT_RC_DJ` | `4` | `dj0` 到 `dj7` |
| `CT_RC_DC` | `5` | `dc0` 到 `dc7` |
| `CT_RC_S` | `6` | `s0` 到 `s3` |
| `CT_RC_SPC` | `7` | 专用寄存器，编号 0、2、4、6、8、10、12 依次为 `ls`、`dp`、`lr`、`CORE_ID`、`le`、`lc`、`sp` |
| `CT_RC_CR` | `8` | 控制寄存器，编号同指令集手册 §2.5.1 |
| `CT_RC_SR` | `9` | 状态寄存器，编号同指令集手册 §2.5.1 |

**`ct_sreg_t`** — 一个标量寄存器的编号

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `cls`（`ct_rc_e`） | `[8:5]` | 类别 |
| `idx` | `[4:0]` | 类别内的编号 |

**`ct_swr_t`** — 对标量寄存器的一次写

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `we` | `[45]` | 写有效 |
| `dst`（`ct_sreg_t`） | `[44:36]` | 目的寄存器，随 `we` 有效 |
| `data` | `[35:4]` | 写入的值，窄寄存器取低位，随 `we` 有效 |
| `stg` | `[3:0]` | 生产者所在的级，1 到 11，随 `we` 有效 |

**`ct_alu_op_e`** — `alu` 槽的标量运算

| 名称 | 值 | 说明 |
| --- | --- | --- |
| `CT_ALU_NOP` | `0` | 没有运算 |
| `CT_ALU_ADD` | `1` | `add` |
| `CT_ALU_SUB` | `2` | `sub` |
| `CT_ALU_ADC` | `3` | `adc` |
| `CT_ALU_SBC` | `4` | `sbc` |
| `CT_ALU_AND` | `5` | `and` |
| `CT_ALU_OR` | `6` | `or` |
| `CT_ALU_XOR` | `7` | `xor` |
| `CT_ALU_EQ` | `8` | `eq` |
| `CT_ALU_NE` | `9` | `ne` |
| `CT_ALU_GE` | `10` | `ge` |
| `CT_ALU_LT` | `11` | `lt` |
| `CT_ALU_GEU` | `12` | `geu` |
| `CT_ALU_LTU` | `13` | `ltu` |
| `CT_ALU_LSHL` | `14` | `lshl` |
| `CT_ALU_ASHL` | `15` | `ashl` |
| `CT_ALU_MUL` | `16` | `mul`，在 E2 写回 |
| `CT_ALU_CLB` | `17` | `clb` |
| `CT_ALU_CLZ` | `18` | `clz` |
| `CT_ALU_EXTS8` | `19` | `extend.s8` |
| `CT_ALU_EXTS16` | `20` | `extend.s16` |
| `CT_ALU_EXTU8` | `21` | `extend.u8` |
| `CT_ALU_EXTU16` | `22` | `extend.u16` |
| `CT_ALU_EQZ` | `23` | `eqz` |
| `CT_ALU_NEZ` | `24` | `nez` |
| `CT_ALU_ABS` | `25` | `abs` |
| `CT_ALU_DIVS` | `26` | `divs` |
| `CT_ALU_SELEQZ` | `27` | `sel.eqz` |
| `CT_ALU_SELNEZ` | `28` | `sel.nez` |
| `CT_ALU_JNZD` | `29` | `jnzd` 的减 1 和进位 |
| `CT_ALU_MOVI` | `30` | `movx` 立即数 |
| `CT_ALU_MOVA` | `31` | `movx` 到控制寄存器，结果为第一个源 |

**`ct_alu_ctl_t`** — `ct_alu` 的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `op`（`ct_alu_op_e`） | `[25:21]` | 运算 |
| `dst`（`ct_sreg_t`） | `[20:12]` | 目的寄存器 |
| `use_imm` | `[11]` | 第二个操作数取立即数 |
| `imm` | `[10:0]`（有符号） | 立即数 |

**`ct_bitu_t`** — 对一位状态寄存器的更新

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `we` | `[1]` | 更新有效 |
| `val` | `[0]` | 新值，随 `we` 有效 |

<!-- /gen -->

### 2.2 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `pipe_i` | 入 | `ct_pipe_t` | — | — | 流水线推进信号 |
| `ctl_i` | 入 | `ct_alu_ctl_t` | — | — | D 级的控制字 |
| `a_i` | 入 | `32b` | — | — | 第一个源操作数，E1 级的值 |
| `b_i` | 入 | `32b` | — | — | 第二个源操作数，E1 级的值 |
| `r27_i` | 入 | `32b` | — | — | E1 级的 `r27` |
| `r31_i` | 入 | `32b` | — | — | E1 级的 `r31` |
| `carry_i` | 入 | `1b` | — | — | `srCarry` 的当前值 |
| `wr_o` | 出 | `ct_swr_t` | 组合输出 | `0` | E1 级的结果 |
| `wr31_o` | 出 | `ct_swr_t` | 组合输出 | `0` | `divs` 对 `r31` 的写 |
| `mul_o` | 出 | `ct_swr_t` | 寄存器的组合 | `0` | E2 级的乘法结果 |
| `carry_o` | 出 | `ct_bitu_t` | 组合输出 | `0` | 对 `srCarry` 的更新 |

<!-- /gen -->

## 3. 环境假设

`pipe_i` 和 D 级控制字遵守[流水线约定 §8](pipeline.md#8-单元测试的环境假设)。 `a_i`、`b_i`、`r27_i`、`r31_i` 是 E1 级的包的操作数，`carry_i` 是 `srCarry` 的当前值。

## 4. 行为

### 4.1 运算

记 `a` = `a_i`，`b` = `use_imm` 为 1 时取符号扩展到 32 位的 `imm`，否则取 `b_i`。

- **`ALU_RESULT`**：E1 级的包的 `op` 不是 `CT_ALU_NOP`、`CT_ALU_MUL` 时，`wr_o.we` 为 1，`wr_o.dst` 为控制字中的 `dst`，`wr_o.stg` 为 1，`wr_o.data` 按下表得到。

| `op` | 结果 |
|---|---|
| `ADD`、`SUB`、`ADC`、`SBC`、`AND`、`OR`、`XOR` | [指令集手册 §4.1.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/310c841/03_scalar_and_control_isa.md#412-助记符变体op30-编码与标志位影响表) 中对应的式子 |
| `EQ`、`NE`、`GE`、`LT`、`GEU`、`LTU` | [指令集手册 §4.1.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/310c841/03_scalar_and_control_isa.md#412-助记符变体op30-编码与标志位影响表) 中对应的式子，结果为 0 或 1 |
| `LSHL`、`ASHL` | [指令集手册 §4.1.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/310c841/03_scalar_and_control_isa.md#412-助记符变体op30-编码与标志位影响表) 中的双向移位 |
| `CLB`、`CLZ`、`EXT` 类、`EQZ`、`NEZ`、`ABS`、`SELEQZ`、`SELNEZ` | [指令集手册 §4.2.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/310c841/03_scalar_and_control_isa.md#422-编码变体与确定性伪代码) 中对应的行为 |
| `DIVS` | [指令集手册 §4.2.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/310c841/03_scalar_and_control_isa.md#422-编码变体与确定性伪代码) 的除法步进得到的部分余数。手册中的 `s0`、`s1`、`r31` 依次为 `a`、`b`、`r31_i` |
| `JNZD` | `a` − 1 |
| `MOVI` | `b` |
| `MOVA` | `a` |

- **`ALU_DIVS`**：`op` 为 `CT_ALU_DIVS` 时，`wr31_o` 同时写 `r31`，值是除法步进得到的新 `r31`，`stg` 为 1。其他运算 `wr31_o.we` 为 0。
- **`ALU_DIVS31`**：`divs` 的目的是 `r31` 时，`wr_o` 和 `wr31_o` 的数据都等于新余数与新 `r31` 的按位或。手册不保证这种用法的结果，这里采用手册记录的实测值。
- **`ALU_MUL`**：`op` 为 `CT_ALU_MUL` 的包在 E2 级时，`mul_o.we` 为 1，`stg` 为 2，数据是两个 32 位有符号数乘积的低 32 位，操作数取自它在 E1 级时。其他拍 `mul_o.we` 为 0。
- **`ALU_CARRY`**：E1 级的运算为 `ADD`、`SUB`、`ADC`、`SBC`、`ABS`、`JNZD` 时，`carry_o.we` 为 1，`carry_o.val` 按[指令集手册 §4.1.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/310c841/03_scalar_and_control_isa.md#412-助记符变体op30-编码与标志位影响表)、[指令集手册 §4.2.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/310c841/03_scalar_and_control_isa.md#422-编码变体与确定性伪代码)和[指令集手册 §4.4.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/310c841/03_scalar_and_control_isa.md#442-分支与返回指令全表及-5-拍延迟槽语义)。其他运算 `carry_o.we` 为 0。
- **`ALU_IDLE`**：E1 级是空包或 `op` 为 `CT_ALU_NOP` 时，`wr_o.we`、`wr31_o.we`、`carry_o.we` 都为 0。

写使能不受 `step` 控制：停顿期间它们一直为 1，由接收方按 `PIPE_WB` 只在推进拍写入。

## 5. 复位与异常

- **`ALU_RST`**：复位拍的下一拍，全部输出的写使能为 0。

运算没有异常。溢出、除数为 0 时照常按公式得到结果。

## 6. 时序

| 路径 | 拍数 |
|---|---|
| E1 操作数到 `wr_o`、`wr31_o`、`carry_o` | 组合 |
| E1 操作数到 `mul_o` | 1 个推进拍 |

- **`ALU_COMB`**：允许的组合路径只有下表列出的。`mul_o` 和全部写使能只由寄存器的值得到。

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `wr_o`、`wr31_o` 的 `data` | `a_i`、`b_i`、`r27_i`、`r31_i`、`carry_i` |
| `carry_o` 的 `val` | `a_i`、`b_i`、`r27_i`、`r31_i`、`carry_i` |

<!-- /gen -->

## 7. 未定义行为

- 违反 §3 的任何一条环境假设时，从下一拍起到下一个复位拍为止，全部输出和状态未定义。
- 上电之后，到第一个复位拍为止，全部输出和状态未定义。

## 8. 验证对应表

[流水线约定](pipeline.md#10-验证对应表)中适用于本模块的规则也在本模块上检查。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `ALU_RESULT` | 参考模型 | 每种运算：操作数为 0、1、−1、最大正数、最小负数和随机数的组合；移位量为 0、±1、±31、±32、±33；立即数的两端；`dst` 为 `r`、`lc`、`cr` |
| `ALU_DIVS` | 参考模型 | 连续 32 步得到完整的商和余数；除数为 0、1、最大值；部分余数左移时丢掉最高位 |
| `ALU_DIVS31` | 参考模型 | 够减、不够减各一次 |
| `ALU_MUL` | 参考模型 | 正负号的四种组合；连续两条 `mul`；`mul` 在 E1、E2 级时停顿 |
| `ALU_CARRY` | 参考模型 | 每种更新 `srCarry` 的运算，进位为 0 和 1；`adc`、`sbc` 连续两步 |
| `ALU_IDLE` | 断言 | 空包；只有其他单元使用 `alu` 槽的包 |
| `ALU_RST` | 参考模型 | `mul` 在 E1、E2 级时复位 |
| `ALU_COMB` | 综合检查 | 静态时序分析中只有列出的组合路径 |
