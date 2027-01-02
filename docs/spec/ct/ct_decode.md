# `ct_decode`：指令译码

> 状态：已冻结 ｜ 架构文档：[CT 微架构 §1.1、§3](../../arch/ct-uarch.md)

## 1. 功能概述

![ct_decode 框图](fig/ct_decode/ct-decode-block.png)

读图提示：先按模板把包拆成各个槽，`lng` 槽占用 `alu` 和 `mv` 的位置。再对每个槽分别译码，结果按“谁使用”分组。包发射时，各单元把自己的控制字和读地址锁存到 E1 级。`sys_o.err` 例外，`ct_ctrl` 在 D 级就用它决定能不能发射。

`ct_decode` 把 D 级的一个包翻译成各执行单元的控制字，以及寄存器堆的读地址。它分两步：

1. 按包长和模板位确定包里有哪些槽，取出每个槽的位段。
2. 按指令集手册的编码表识别每个槽的指令，填写控制字。

包里有任何没有实现或不存在的编码时，`sys_o.err` 为 1，`ct_ctrl` 不发射这个包并停机。

本模块是纯组合逻辑，没有状态。

**不负责**：确定包长（`ct_align`）；检查[指令集手册](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/README.md)的发射约束，违反约束的包照常译码。

## 2. 接口

### 2.1 参数

<!-- gen:parameters -->

| 参数 | 类型 | 默认值 | 支持的值 | 说明 |
| --- | --- | --- | --- | --- |
| `TIER2` | `int` | `1` | `0`、`1` | 1 表示实现 tier2 指令 |

<!-- /gen -->

### 2.2 类型

<!-- gen:types -->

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

**`ct_rd_t`** — D 级译出的标量读地址

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `a` | `[54:50]` | `alu`/`lng` 槽的第一个 `r` 源 |
| `b` | `[49:45]` | `alu` 槽的第二个 `r` 源 |
| `mv`（`ct_sreg_t`） | `[44:36]` | `mv` 槽的标量源 |
| `st`（`ct_sreg_t`） | `[35:27]` | `st` 槽的标量源 |
| `bp` | `[26:24]` | 间接转移的 `p` |
| `cm` | `[23:21]` | `mov.cph` 的 `m` |
| `sb` | `[20:16]` | 子字存储的 `r`，在 E7 读 |
| `vc` | `[15:11]` | `vec` 槽读 `conf` 的 `r`（tier2） |
| `vp` | `[10:6]` | `mv` 槽向量指令的 `r` 源，64 位时为偶数编号（tier2） |
| `s1` | `[5:4]` | `mv` 槽在 E1 读的 `s`（tier2） |
| `s1s` | `[3:2]` | `st` 槽在 E1 读的 `s`（tier2） |
| `s7` | `[1:0]` | `lda` 槽在 E7 读的 `s`（tier2） |

**`ct_agrd_t`** — 一个 AGU 的读地址，D 级译出

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `p` | `[5:3]` | 指针编号 |
| `m` | `[2:0]` | 修饰符编号，用于 `m`、`dj`、`dn`、`dc` |

**`ct_agm_e`** — 寻址模式

| 名称 | 值 | 说明 |
| --- | --- | --- |
| `CT_AG_NONE` | `0` | 不使用 |
| `CT_AG_IDX_DJ` | `1` | 地址为 `p` + `djk`，不改指针 |
| `CT_AG_IDX_IMM` | `2` | 地址为 `p` + 立即数，不改指针 |
| `CT_AG_POST_M` | `3` | 地址为 `p`，然后 `p` 加 `mk` |
| `CT_AG_POST_IMM` | `4` | 地址为 `p`，然后 `p` 加立即数 |
| `CT_AG_2D` | `5` | 地址为 `p`，然后按二维规则步进 |
| `CT_AG_3D` | `6` | 地址为 `p`，然后按三维规则步进 |
| `CT_AG_SP_OFF` | `7` | 地址为 `sp` + 立即数，不改 `sp` |
| `CT_AG_SP_INC` | `8` | `sp` 加立即数 |

**`ct_agu_ctl_t`** — AGU 的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `mode`（`ct_agm_e`） | `[29:26]` | 寻址模式 |
| `p` | `[25:23]` | 指针编号 |
| `m` | `[22:20]` | 修饰符编号 |
| `imm` | `[19:0]`（有符号） | 立即数，已经换算成字节 |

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

**`ct_mov_op_e`** — `mv`、`lng` 槽的标量搬运

| 名称 | 值 | 说明 |
| --- | --- | --- |
| `CT_MOV_NOP` | `0` | 没有运算 |
| `CT_MOV_REG` | `1` | `mov`、`mov.d1` 到 `mov.d6` |
| `CT_MOV_IMM` | `2` | `mov` 立即数、`movxm` |
| `CT_MOV_ADD` | `3` | `add.nc` |
| `CT_MOV_CNTR` | `4` | `mov` 读 `cntr`，写一对 `r` |

**`ct_mov_ctl_t`** — `ct_mov` 对 `mv`、`lng` 槽的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `op`（`ct_mov_op_e`） | `[55:53]` | 运算 |
| `dst`（`ct_sreg_t`） | `[52:44]` | 目的寄存器。读 `cntr` 时为偶数编号的 `r` |
| `src`（`ct_sreg_t`） | `[43:35]` | 源寄存器 |
| `dly` | `[34:32]` | 推迟的级数，0 到 6，只用于 `CT_MOV_REG` |
| `imm` | `[31:0]` | 立即数，已经符号扩展 |

**`ct_mova_ctl_t`** — `mova` 的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `valid` | `[20]` | 有效 |
| `dst`（`ct_sreg_t`） | `[19:11]` | 目的寄存器 |
| `imm` | `[10:0]`（有符号） | 立即数 |

**`ct_br_e`** — 控制转移

| 名称 | 值 | 说明 |
| --- | --- | --- |
| `CT_BR_NONE` | `0` | 没有转移 |
| `CT_BR_ALWAYS` | `1` | `j`、`jl`、`ret` |
| `CT_BR_Z` | `2` | `jz` |
| `CT_BR_NZ` | `3` | `jnz`、`jnzd` |

**`ct_brt_e`** — 转移目标的来源

| 名称 | 值 | 说明 |
| --- | --- | --- |
| `CT_BRT_IMM` | `0` | 立即数 |
| `CT_BRT_P` | `1` | `p` 寄存器 |
| `CT_BRT_LR` | `2` | `lr` |

**`ct_br_ctl_t`** — 控制转移的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `kind`（`ct_br_e`） | `[25:23]` | 种类 |
| `link` | `[22]` | 写 `lr` |
| `tsel`（`ct_brt_e`） | `[21:20]` | 目标的来源 |
| `target` | `[19:0]` | 立即数目标 |

**`ct_sys_ctl_t`** — 停机、事件和译码错误

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `err` | `[5]` | 包中有没有实现或不存在的编码 |
| `done` | `[4]` | `done` |
| `evt` | `[3:0]` | `event` 指令，第 i 位对应 `event #i` |

**`ct_iev_t`** — 指令类事件的分类，一个包可以同时属于几类

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `call` | `[10]` | `jl` |
| `ret` | `[9]` | `ret` |
| `vec` | `[8]` | `vec` 槽或 `mv` 槽的向量指令 |
| `load` | `[7]` | 从数据存储加载 |
| `store` | `[6]` | 向数据存储写入 |
| `sget` | `[5]` | 流读 |
| `sput` | `[4]` | 流写 |
| `cget` | `[3]` | cascade 读 |
| `cput` | `[2]` | cascade 写 |
| `acq` | `[1]` | `acq` 或 `acq.cond` |
| `rel` | `[0]` | `rel` 或 `rel.cond` |

**`ct_lk_ctl_t`** — 锁指令的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `valid` | `[9]` | 有效 |
| `rel` | `[8]` | 1 为 release，0 为 acquire |
| `cond` | `[7]` | 只在 `r26` 最低位为 1 时执行 |
| `id_reg` | `[6]` | 锁号取自寄存器 |
| `id` | `[5:0]` | 立即数锁号 |

**`ct_ss_ctl_t`** — 流读的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `valid` | `[6]` | 有效 |
| `nb` | `[5]` | 非阻塞 |
| `dst` | `[4:0]` | 目的 `r` 的编号 |

**`ct_msk_e`** — 流写的内容

| 名称 | 值 | 说明 |
| --- | --- | --- |
| `CT_MS_WORD` | `0` | `mov ms`，写一个数据字 |
| `CT_MS_PH` | `1` | `mov.ph`，写数据包头 |
| `CT_MS_CPH` | `2` | `mov.cph`，写控制包头 |

**`ct_ms_ctl_t`** — 流写的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `valid` | `[12]` | 有效 |
| `kind`（`ct_msk_e`） | `[11:10]` | 内容 |
| `nb` | `[9]` | 非阻塞 |
| `last` | `[8:7]` | TLAST 的来源：0 为 0，1 为 1，2 和 3 为 `r28` 的最低位 |
| `ptype` | `[6:4]` | 数据包头的类型 |
| `op` | `[3:2]` | 控制包头的操作 |
| `nw` | `[1:0]` | 控制包头的字数减 1 |

**`ct_tm_ctl_t`** — `lda.tm`、`st.tm` 的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `ld` | `[6]` | `lda.tm` |
| `st` | `[5]` | `st.tm` |
| `dst` | `[4:0]` | `lda.tm` 目的 `r` 的编号 |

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

**`ct_vmov_ctl_t`** — `mv` 槽 `vmov` 的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `valid` | `[22]` | 有效 |
| `byp_src` | `[21]` | 源接受 `mv` 槽向量旁路 |
| `byp_dst` | `[20]` | 结果送到 `mv` 槽向量旁路 |
| `src`（`ct_vsel_t`） | `[19:10]` | 源 |
| `dst`（`ct_vsel_t`） | `[9:0]` | 目的 |

**`ct_vrd_t`** — D 级译出的向量读地址

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `rs`（`ct_vsel_t`） | `[98:89]` | `st` 槽的向量源，在 E1 读 |
| `rs_en` | `[88]` | 在 E1 读 `rs` |
| `r4`（`ct_vsel_t`） | `[87:78]` | `vldb.4x` 的地址源，在 E1 读（tier2） |
| `r4_en` | `[77]` | 在 E1 读 `r4`（tier2） |
| `ru`（`ct_vsel_t`） | `[76:67]` | `vunpack` 的源，在 E7 读（tier2） |
| `ru_en` | `[66]` | `vunpack` 在 E7 读 `ru`（tier2） |
| `rq` | `[65:64]` | 存储 `q` 的编号，在 E2 读 |
| `mva`（`ct_vsel_t`） | `[63:54]` | `mv` 槽向量指令的第一个源，在 E1 读（tier2） |
| `mvb`（`ct_vsel_t`） | `[53:44]` | `mv` 槽向量指令的第二个源，在 E1 读（tier2） |
| `mva_byp` | `[43]` | `mva` 接受 `mv` 槽向量旁路（tier2） |
| `mvb_byp` | `[42]` | `mvb` 接受 `mv` 槽向量旁路（tier2） |
| `vca`（`ct_vsel_t`） | `[41:32]` | `vec` 槽的第一个源，在 E1 读（tier2） |
| `vcb`（`ct_vsel_t`） | `[31:22]` | `vec` 槽的第二个源，在 E1 读（tier2） |
| `vcq` | `[21:20]` | `vec` 槽的 `q` 源，在 E1 读（tier2） |
| `ac1`（`ct_vsel_t`） | `[19:10]` | `vec` 槽的第一个累加器源，在 E3 读（tier2） |
| `ac2`（`ct_vsel_t`） | `[9:0]` | `vec` 槽的第二个累加器源，在 E3 读（tier2） |

**`ct_lsop_e`** — 访存的种类

| 名称 | 值 | 说明 |
| --- | --- | --- |
| `CT_LS_NONE` | `0` | 不访存 |
| `CT_LS_W` | `1` | 32 位 |
| `CT_LS_S8` | `2` | 8 位，加载时符号扩展 |
| `CT_LS_U8` | `3` | 8 位加载，零扩展 |
| `CT_LS_S16` | `4` | 16 位，加载时符号扩展 |
| `CT_LS_U16` | `5` | 16 位加载，零扩展 |
| `CT_LS_Q` | `6` | 128 位，`q` 寄存器 |
| `CT_LS_V128` | `7` | 128 位，`w` 的低半 |
| `CT_LS_V256` | `8` | 256 位，`w` 或 `am` |
| `CT_LS_CV4` | `9` | 256 位存储，数据在 E4 由转换单元给出：`vst.pack`、`vst.conv`（tier2） |
| `CT_LS_CV6` | `10` | 256 位存储，数据在 E6 由转换单元给出：`vst.srs`（tier2） |
| `CT_LS_RAW` | `11` | 256 位加载，只送转换或解压单元，不写寄存器（tier2） |
| `CT_LS_4X` | `12` | `vldb.4x`，四路各 8 B（tier2） |

**`ct_g4_t`** — `vldb.4x` 的参数，与指令的字段相同

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `hi` | `[2]` | 1 取源的高 4 个地址，0 取低 4 个 |
| `sz` | `[1:0]` | 元素位宽：0 为 16 位，1 为 32 位，2 为 64 位 |

**`ct_ls_ctl_t`** — 一条访存通道的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `op`（`ct_lsop_e`） | `[26:23]` | 种类 |
| `st` | `[22]` | 1 为存储。`lda` 槽只有子字存储为 1，`ldb` 槽恒为 0，`st` 槽恒为 1 |
| `sdst`（`ct_sreg_t`） | `[21:13]` | 标量加载的目的寄存器 |
| `vdst`（`ct_vsel_t`） | `[12:3]` | 向量加载的目的寄存器 |
| `g4`（`ct_g4_t`） | `[2:0]` | `vldb.4x` 的参数，随 `op` 为 `CT_LS_4X` 有效（tier2） |

**`ct_scd_ctl_t`** — cascade 读的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `valid` | `[12]` | 有效 |
| `zlo` | `[11]` | `vmov.hi`：低半写 0 |
| `zhi` | `[10]` | `vmov.lo`：高半写 0 |
| `dst`（`ct_vsel_t`） | `[9:0]` | 目的寄存器。`vmov.lo`、`vmov.hi` 时选中整个 `cm` |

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

<!-- /gen -->

### 2.3 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `pkt_i` | 入 | `128b` | — | — | D 级的包，超过包长的位为 0 |
| `rd_o` | 出 | `ct_rd_t` | 组合输出 | — | 标量读地址 |
| `agrd_o` | 出 | `ct_agrd_t` × `3` | 组合输出 | — | 三个 AGU 的读地址，依次为 AGU-A、AGU-B、AGU-S |
| `agu_o` | 出 | `ct_agu_ctl_t` × `3` | 组合输出 | — | 三个 AGU 的控制字，次序同上 |
| `alu_o` | 出 | `ct_alu_ctl_t` | 组合输出 | — | `ct_alu` 的控制字 |
| `mov_o` | 出 | `ct_mov_ctl_t` | 组合输出 | — | `mv`、`lng` 槽标量搬运的控制字 |
| `mova_o` | 出 | `ct_mova_ctl_t` | 组合输出 | — | `mova` 的控制字 |
| `br_o` | 出 | `ct_br_ctl_t` | 组合输出 | — | 控制转移的控制字 |
| `sys_o` | 出 | `ct_sys_ctl_t` | 组合输出 | — | 停机、事件和译码错误 |
| `iev_o` | 出 | `ct_iev_t` | 组合输出 | — | 指令类事件 |
| `lk_o` | 出 | `ct_lk_ctl_t` | 组合输出 | — | 锁指令的控制字 |
| `ss_o` | 出 | `ct_ss_ctl_t` | 组合输出 | — | 流读的控制字 |
| `ms_o` | 出 | `ct_ms_ctl_t` | 组合输出 | — | 流写的控制字 |
| `tm_o` | 出 | `ct_tm_ctl_t` | 组合输出 | — | `lda.tm`、`st.tm` 的控制字 |
| `ls_o` | 出 | `ct_ls_ctl_t` × `3` | 组合输出 | — | 三条访存通道的控制字，依次为 lda、ldb、st |
| `scd_o` | 出 | `ct_scd_ctl_t` | 组合输出 | — | cascade 读的控制字 |
| `mcd_o` | 出 | `1b` | 组合输出 | — | cascade 写 |
| `vmov_o` | 出 | `ct_vmov_ctl_t` | 组合输出 | — | `vmov` 的控制字 |
| `vrd_o` | 出 | `ct_vrd_t` | 组合输出 | — | 向量读地址 |
| `t2_o` | 出 | `ct_t2_t` | 组合输出 | — | 送给 tier2 单元的槽内容 |

<!-- /gen -->

## 3. 环境假设

- **`DEC_ENV_LEN`**：`pkt_i` 是 `ct_align` 切出的包，超过包长的位为 0。D 级没有包时 `pkt_i` 可以是任何值，这时输出没有意义。

## 4. 行为

### 4.1 拆槽

- **`DEC_SLOT`**：包按[指令集手册 §3.3](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/02_vliw_encoding_and_pipeline.md#33-指令包模板)的 78 种模板匹配。模板中的常量位，包括填充的 0，都必须与包一致才算匹配。`lng` 槽同时占用 `alu` 和 `mv` 两个槽的位置。模板中没有的槽，按该槽的空操作处理。
- **`DEC_NO_TEMPLATE`**：没有任何模板匹配时，`sys_o.err` 为 1。

### 4.2 空闲的控制字

- **`DEC_IDLE`**：一个包没有使用某个单元时，该单元的控制字必须等于下表的空闲值。表中没有列出的字段可以是任何值。

| 控制字 | 空闲值 |
|---|---|
| `agu_o[i]` | `mode` = `CT_AG_NONE` |
| `alu_o` | `op` = `CT_ALU_NOP` |
| `mov_o` | `op` = `CT_MOV_NOP` |
| `mova_o`、`lk_o`、`ss_o`、`ms_o`、`scd_o`、`vmov_o` | `valid` = 0 |
| `br_o` | `kind` = `CT_BR_NONE`，`link` = 0 |
| `sys_o` | 全 0 |
| `iev_o` | 全 0 |
| `tm_o` | `ld` = 0，`st` = 0 |
| `ls_o[i]` | `op` = `CT_LS_NONE` |
| `mcd_o` | 0 |
| `vrd_o` | `rs_en` = 0，`r4_en` = 0，`ru_en` = 0 |
| `t2_o` | 各槽的有效位为 0 |

### 4.3 识别的指令

- **`DEC_TIER1`**：下表的指令总是实现，编码按所列章节识别。

| 槽 | 指令 | 编码 |
|---|---|---|
| `alu` | 双操作数、单操作数运算，`divs`，`sel.eqz`、`sel.nez` | [指令集手册 §4.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#41-双操作数运算)、[指令集手册 §4.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#42-单操作数运算除法步进与条件选择) |
| `alu` | 两种 `movx` | [指令集手册 §4.3.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#431-槽内逐-bit-二进制编码) |
| `alu` | 间接 `j`、`jl`，`jnzd`，`ret` | [指令集手册 §4.4.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#441-槽内逐-bit-二进制编码) |
| `alu` | `acq`、`rel` 及 `.cond` 形式 | [指令集手册 §8.1.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/07_sync_and_stream_isa.md#811-槽内逐-bit-二进制编码20-bit-alu-槽) |
| `alu` | `event`、`done` | [指令集手册 §8.4.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/07_sync_and_stream_isa.md#841-槽内逐-bit-二进制编码20-bit-alu-槽) |
| `mv` | `mov` 立即数、`mov` 寄存器、`mov.d1` 到 `mov.d6`、`add.nc`、`mov` 读 `cntr` | [指令集手册 §4.3.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#431-槽内逐-bit-二进制编码) |
| `mv` | `vmov` 的 256 位、512 位、1024 位形式 | [指令集手册 §6.1.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/05_vector_and_permute_isa.md#611-槽内逐-bit-二进制编码) |
| `lng` | `movxm`；`j`、`jl`、`jz`、`jnz` | [指令集手册 §4.3.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#431-槽内逐-bit-二进制编码)、[指令集手册 §4.4.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#441-槽内逐-bit-二进制编码) |
| `lda` | `mova` | [指令集手册 §4.3.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#431-槽内逐-bit-二进制编码) |
| `lda`、`ldb`、`st` | `padda`、`paddb`、`padds` | [指令集手册 §5.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#52-指针运算) |
| `lda` | 标量加载、子字加载、子字存储、`q` 加载、`lda.tm` | [指令集手册 §5.3.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#531-槽内逐-bit-二进制编码) |
| `st` | 标量存储、`q` 存储、`st.tm` | [指令集手册 §5.3.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#531-槽内逐-bit-二进制编码) |
| `lda` | 256 位和 128 位向量加载 | [指令集手册 §5.4.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#541-槽内逐-bit-二进制编码) |
| `ldb` | 256 位和 128 位向量加载 | [指令集手册 §5.4.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#541-槽内逐-bit-二进制编码) |
| `st` | 256 位和 128 位向量存储 | [指令集手册 §5.4.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#541-槽内逐-bit-二进制编码) |
| `lda` | `mov`、`mov.nb` 读 `SS`；`vmov`、`vmov.lo`、`vmov.hi` 读 `SCD` | [指令集手册 §8.3.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/07_sync_and_stream_isa.md#831-槽内逐-bit-二进制编码)、[指令集手册 §8.2.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/07_sync_and_stream_isa.md#821-槽内逐-bit-二进制编码) |
| `st` | `mov`、`mov.ph`、`mov.cph` 写 `MS`；`vmov` 写 `MCD` | [指令集手册 §8.3.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/07_sync_and_stream_isa.md#831-槽内逐-bit-二进制编码)、[指令集手册 §8.2.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/07_sync_and_stream_isa.md#821-槽内逐-bit-二进制编码) |
| 各槽 | 空操作 | [指令集手册 §4.5](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#45-空操作) |

- **`DEC_TIER2`**：手册定义的其他指令属于 tier2，如下表。`TIER2` 为 1 时实现；为 0 时，含有这些指令的包 `sys_o.err` 为 1。`TIER2` 为 0 时，`t2_o` 的五个有效位对任何 `pkt_i` 都为 0，包括 `sys_o.err` 为 1 的包。`mv` 槽指令的识别和操作数字段还要遵守 [`VMV_DECODE`](ct_vmv.md#41-识别的指令和操作数) 列出的各条说明。

| 槽 | 指令 | 编码 |
|---|---|---|
| `lda` | `vlda.ups`、`vlda.conv`，包括 `.2d`、`.3d` 形式 | [指令集手册 §5.6.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#561-槽内逐-bit-二进制编码) |
| `ldb` | `vldb.unpack`、`vldb.4x`、`vldb.compr`、`vldb.sparse` | [指令集手册 §5.5.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#551-槽内逐-bit-二进制编码) |
| `ldb` | `vunpack` | [指令集手册 §6.4.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/05_vector_and_permute_isa.md#641-槽内逐-bit-二进制编码) |
| `st` | `vst.srs`、`vst.pack`、`vst.conv`，包括 `.2d`、`.3d` 形式 | [指令集手册 §5.6.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#561-槽内逐-bit-二进制编码) |
| `st` | `vsrs`、`vpack`、`vconv.bf16.fp32`、`vfloor` | [指令集手册 §6.4.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/05_vector_and_permute_isa.md#641-槽内逐-bit-二进制编码) |
| `mv` | 逐元素算术、逻辑、选择和比较 | [指令集手册 §6.2.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/05_vector_and_permute_isa.md#621-槽内逐-bit-二进制编码统一-22-bit-1d-simd-模板族) |
| `mv` | `vshuffle`、`vshift`、广播、插入、提取和压入 | [指令集手册 §6.3.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/05_vector_and_permute_isa.md#631-槽内逐-bit-二进制编码) |
| `mv` | `vups`、`vsrsm`、`vconv.fp32.bf16` | [指令集手册 §6.4.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/05_vector_and_permute_isa.md#641-槽内逐-bit-二进制编码) |
| `vec` | 乘、乘累加 | [指令集手册 §7.2.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/06_matrix_and_accum_isa.md#722-槽内逐-bit-二进制编码26-bit-vec-槽) |
| `vec` | 累加器的加、减、取负、清零 | [指令集手册 §7.3.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/06_matrix_and_accum_isa.md#731-槽内逐-bit-二进制编码) |
| `vec` | `vmov.d` | [指令集手册 §6.1.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/05_vector_and_permute_isa.md#611-槽内逐-bit-二进制编码) |

- **`DEC_RESERVED`**：不属于任何指令的编码使 `sys_o.err` 为 1。各槽只有[指令集手册 §4.5](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#45-空操作)给出的常量是空操作，所以 `nop` 槽为 1 属于这种编码。`mv` 槽全为 0 是 `vadd.8 x0, x0, x0`，`vec` 槽全为 0 是一条 `vmac`，它们是 tier2 指令，不是空操作。寄存器字段取了不存在的编号（例如 `x12`、`cm9`、`cr` 编号 12）的编码，不算这条指令的编码，但可能属于另一条指令，例如 `vldb.unpack` 的目的字段为 12 到 15 时，编码属于 `paddb`。手册标为无关的位取任何值都不影响识别。
- **`DEC_ERR_ALL`**：只要一个槽有错误，整个包就算错误。

### 4.4 控制字的内容

下面各表规定没有错误的包的控制字。字段的含义见 §2.2 的类型表。表中的“—”表示这个字段可以是任何值。指令没有用到的字段也可以是任何值，例如立即数寻址时的 `m`，`sp` 相对寻址时的 `p` 和 `m`，寄存器寻址时的 `imm`，没有第二个操作数的运算的 `use_imm`。

- **`DEC_SREG`**：标量寄存器的 7 位和 6 位编码按[指令集手册 §2.2.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/01_registers_and_types.md#221-跨标量寄存器类多路复用编码表mldascl-与-mmvsclsrcdst)转换成类型 `ct_sreg_t`。`cr`、`sr` 的编号按[指令集手册 §2.5.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/01_registers_and_types.md#251-控制寄存器mcrm与状态寄存器msrm全表)。专用寄存器的编号是编码中的 4 位 `enc4`。
- **`DEC_RD`**：`rd_o` 的各个读地址按下表填写，没有列出的指令不使用。

| 字段 | 取值 |
|---|---|
| `a` | `alu` 槽运算、`movx` 到 `cr`、`jnzd` 的 `mRx0`（`movx` 到 `cr` 时为 `mRx`）；`divs` 的 `s0`；`jz`、`jnz` 的 `mRx`；寄存器锁号的 `mRx` |
| `b` | `alu` 槽运算的 `mRy`；`divs` 的 `s1`；锁指令的 `mRy` |
| `mv` | `mov`、`mov.dk` 的源；`add.nc` 的 `s0` |
| `st` | `st`、`st.tm`、`mov ms` 的源；`mov.ph`、`mov.cph` 的 `id` |
| `bp` | 间接转移和 `jnzd` 的 `mPm` |
| `cm` | `mov.cph` 的 `addr` |
| `sb` | `st.s8`、`st.s16` 的 `mRv` |
| `vc` | `vec` 槽指令的 `conf` |
| `vp` | `mv` 槽向量指令的 `r` 或 `l` 源：`sel`、`s0`、`mod`、`shift`、寄存器形式的 `idx`、`vpush.hi` 的 `s2`、`vpush.lo` 的 `s1`。源是 `l` 时，填低半所在的偶数编号 |
| `s1` | `vups`、`vsrsm` 的移位量，`vshift.align` 的 `pre` |
| `s1s` | `vsrs`、`vst.srs`、`vfloor` 的移位量 |
| `s7` | `vlda.ups` 的移位量 |

- **`DEC_AGU`**：每个访存槽的寻址字段按[指令集手册 §5.1.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#511-三套通用-agu-子字段逐-bit-编码总表)和[指令集手册 §5.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/04_memory_and_agu_isa.md#52-指针运算)译码，填写 `agu_o` 和 `agrd_o`。`imm` 是换算成字节的偏移：普通立即数是符号扩展后的字段乘以手册给出的步长；`sp` 相对寻址是手册给出的实际负偏移。三维模式的 `m` 为 0 到 3。`lda.tm`、`st.tm`、`vlda.128` 的地址就是指针，按 `CT_AG_IDX_IMM`、`imm` = 0 处理。`vldb.compr`、`vldb.sparse` 的四种操作都按 `CT_AG_POST_IMM`、`imm` = 32 处理，不需要补充时由 `ct_dcmp` 取消。`vldb.4x` 的地址取自向量寄存器，不使用 AGU。`agrd_o[i].p`、`.m` 与 `agu_o[i].p`、`.m` 相同。
- **`DEC_ALU`**：`alu_o.op` 与指令一一对应，见类型 `ct_alu_op_e`。`add` 立即数和 `movx` 立即数的 `use_imm` 为 1，`imm` 是符号扩展后的立即数。`movx` 立即数为 `CT_ALU_MOVI`，`movx` 到 `cr` 为 `CT_ALU_MOVA`。`jnzd` 为 `CT_ALU_JNZD`，目的是 `mRx`。`divs` 的目的是 `d0`，它对 `r31` 的写由 `op` 表示，不另外给出。
- **`DEC_MOV`**：`mov_o` 按下表填写，`dst` 是指令的目的寄存器。

| 指令 | `op` | `src` | `dly` | `imm` |
|---|---|---|---|---|
| `mov` 寄存器 | `CT_MOV_REG` | 源寄存器 | 0 | — |
| `mov.dk` | `CT_MOV_REG` | 源寄存器 | k | — |
| `mov` 立即数 | `CT_MOV_IMM` | — | — | 10 位立即数符号扩展 |
| `movxm` | `CT_MOV_IMM` | — | — | 32 位立即数 |
| `add.nc` | `CT_MOV_ADD` | `r` 寄存器 `s0` | — | 6 位立即数符号扩展 |
| `mov` 读 `cntr` | `CT_MOV_CNTR` | — | — | — |

- **`DEC_MOVA`**：`mova` 的 `imm` 是 11 位有符号立即数，目的按[指令集手册 §4.3.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#432-跨槽传送指令对比表)可以是 `r`、`p`、`m`、`dj`、`dn`、`dc` 和 `lc`。
- **`DEC_BR`**：`br_o` 按下表填写。

| 指令 | `kind` | `link` | `tsel` |
|---|---|---|---|
| `j` 立即数 | `CT_BR_ALWAYS` | 0 | `CT_BRT_IMM` |
| `jl` 立即数 | `CT_BR_ALWAYS` | 1 | `CT_BRT_IMM` |
| `jz` | `CT_BR_Z` | 0 | `CT_BRT_IMM` |
| `jnz` | `CT_BR_NZ` | 0 | `CT_BRT_IMM` |
| `j` 寄存器 | `CT_BR_ALWAYS` | 0 | `CT_BRT_P` |
| `jl` 寄存器 | `CT_BR_ALWAYS` | 1 | `CT_BRT_P` |
| `jnzd` | `CT_BR_NZ` | 0 | `CT_BRT_P` |
| `ret` | `CT_BR_ALWAYS` | 0 | `CT_BRT_LR` |

- **`DEC_LS`**：`ls_o` 按下表填写，`st` 位按类型 `ct_ls_ctl_t` 的说明。

| 指令 | 通道 | `op` | 目的 |
|---|---|---|---|
| `lda` 标量 | 0 | `CT_LS_W` | `sdst` |
| `lda.s8`、`.u8`、`.s16`、`.u16` | 0 | `CT_LS_S8`、`CT_LS_U8`、`CT_LS_S16`、`CT_LS_U16` | `sdst` |
| `st.s8`、`st.s16` | 0 | `CT_LS_S8`、`CT_LS_S16`，`st` = 1 | — |
| `lda` 到 `q` | 0 | `CT_LS_Q` | `vdst` |
| `vlda` 到 `w`、`am` | 0 | `CT_LS_V256` | `vdst` |
| `vlda.128` | 0 | `CT_LS_V128` | `vdst` |
| `vldb` | 1 | `CT_LS_V256` | `vdst` |
| `vldb.128` | 1 | `CT_LS_V128` | `vdst` |
| `st` 标量 | 2 | `CT_LS_W` | — |
| `st` 来自 `q` | 2 | `CT_LS_Q` | — |
| `vst` | 2 | `CT_LS_V256` | — |
| `vst.128` | 2 | `CT_LS_V128` | — |
| `vlda.ups`、`vlda.conv` | 0 | `CT_LS_RAW` | — |
| `vldb.unpack`、`vldb.compr`、`vldb.sparse` | 1 | `CT_LS_RAW` | — |
| `vldb.4x` | 1 | `CT_LS_4X` | `vdst` |
| `vst.pack`、`vst.conv` | 2 | `CT_LS_CV4` | — |
| `vst.srs` | 2 | `CT_LS_CV6` | — |

`vldb.4x` 的 `g4.hi` 和 `g4.sz` 就是指令的 `off` 和 `sz` 字段。

- **`DEC_VSEL`**：向量寄存器字段按[指令集手册 §2.3](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/01_registers_and_types.md#23-向量与掩码寄存器)、[指令集手册 §2.4](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/01_registers_and_types.md#24-累加器寄存器)和[指令集手册 §6.1.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/05_vector_and_permute_isa.md#612-op_mmvamwq256b与-op_mmvbmx512b多态寄存器子编码表)转换成类型 `ct_vsel_t`。`wl`、`wh` 分别是 `mask` 的第 0、1 位，`x` 为 `0011`，`bml`、`bmh` 为 `0011`、`1100`，`cm` 为 `1111`，`am` 是其中一位，`q` 为 `0001`。`y2` 到 `y5` 的 `mask` 为 `1111`，`idx` 是低半 `x` 的编号，即 4、6、8、10。`qxk` 由 `xk` 和 `qk` 组成。`mv` 槽中 `vups` 和 `vconv.fp32.bf16` 的 5 位 `w` 源按 `OP_mWm_1` 编码，其他指令的 5 位 `w` 字段按标准编码，包括 `vsrsm` 的目的；`vldb.sparse` 的目的按 `OP_mQXHLb` 编码。这三种编码见[指令集手册 §2.3](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/01_registers_and_types.md#23-向量与掩码寄存器)。
- **`DEC_VRD`**：`vrd_o` 按下表填写，没有列出的指令不使用。

| 字段 | 取值 |
|---|---|
| `rs`，`rs_en` 为 1 | `st` 槽的向量或累加器源：`vst`、`vst.128`、`vmov MCD`、`vst.srs`、`vst.pack`、`vst.conv`、`vsrs`、`vpack`、`vconv`、`vfloor` |
| `r4`，`r4_en` 为 1 | `vldb.4x` 的 `src` |
| `rq` | `st` 来自 `q` 的源 |
| `ru`，`ru_en` 为 1 | `vunpack` 的源 |
| `mva`、`mvb` | `mv` 槽 tier2 指令的向量源，哪个源用哪个字段见 [`VMV_DECODE`](ct_vmv.md#41-识别的指令和操作数) 的表 |
| `vca` | `vec` 槽的 `s1`、`xs1` 或 `ys1` |
| `vcb`、`vcq` | `vec` 槽的 `s2`；稀疏形式为 `qxs2` 的 `x` 部分和 `q` 部分 |
| `ac1` | `vec` 槽的 `acc1`，`vmov.d` 的源 |
| `ac2` | `vec` 槽的 `acc2` |

  `vldb.4x` 可以和读累加器的 `st` 槽指令在同一个包里，两者的源分别放在 `r4` 和 `rs`。`st` 槽的源是 `x` 或 `w` 时违反[指令集手册 §3.4.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/02_vliw_encoding_and_pipeline.md#342-发射约束结构冒险)的读口约束，两个字段仍按上表填写。
- **`DEC_VBYP`**：`mva_byp`、`mvb_byp` 在使用对应字段的指令中为 1，下面两种除外：`vups` 和 `vsrsm` 为 0；`vconv.fp32.bf16` 只在源是 `wl` 时为 1。
- **`DEC_T2`**：某个槽有 tier2 指令时，`t2_o` 中这个槽的有效位为 1，内容是槽的全部位；没有 tier2 指令时有效位为 0，包括空操作和 tier1 指令。
- **`DEC_VMOV`**：`vmov` 的 `src` 和 `dst` 都是 `x` 或 `wl` 寄存器时可以使用旁路：`byp_src` 为 1 当且仅当源的寄存器堆是 `CT_VF_X`，并且 `mask` 为 `0001` 或 `0011`；`byp_dst` 对目的按同样的条件。
- **`DEC_LOCK`**：`lk_o` 的 `id_reg` 为 1 表示锁号取自寄存器，否则 `id` 是立即数锁号。
- **`DEC_STREAM`**：`ss_o`、`ms_o` 的字段按[指令集手册 §8.3.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/07_sync_and_stream_isa.md#831-槽内逐-bit-二进制编码)和[指令集手册 §8.3.2](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/07_sync_and_stream_isa.md#832-dst20-编码与变体表)直接填写，`last` 是 `dst[1:0]`，`nb` 是 `dst[2]`。
- **`DEC_SCD`**：`vmov` 读 `SCD` 时 `dst` 是 `x` 或 `bm`，`zlo`、`zhi` 为 0；`vmov.lo`、`vmov.hi` 时 `dst` 是整个 `cm`，分别置 `zhi`、`zlo`。
- **`DEC_SYS`**：`done` 使 `sys_o.done` 为 1。`event #i` 使 `sys_o.evt` 的第 i 位为 1。
- **`DEC_IEV`**：`iev_o` 按下表填写，一个包可以同时属于几类。

| 位 | 条件 |
|---|---|
| `call`、`ret` | 有 `jl`、`ret` |
| `vec` | `vec` 槽有非空指令，或 `mv` 槽有向量指令，包括 `vmov` |
| `load` | 有从数据存储加载的指令。压缩、稀疏加载不论是否补充都算 |
| `store` | 有向数据存储写入的指令，包括子字存储，不包括 `st` 槽中写寄存器的转换指令 |
| `sget`、`sput` | 有流读、流写 |
| `cget`、`cput` | 有 cascade 读、cascade 写 |
| `acq`、`rel` | 有 `acq`、`rel`，包括 `.cond` 形式，不论条件是否成立 |

## 5. 复位与异常

没有时钟和复位。错误编码的处理见 §4.3。

## 6. 时序

全部输出是 `pkt_i` 的组合函数。

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `rd_o`、`agrd_o`、`agu_o`、`alu_o`、`mov_o`、`mova_o`、`br_o`、`sys_o`、`iev_o`、`lk_o`、`ss_o`、`ms_o`、`tm_o`、`ls_o`、`scd_o`、`mcd_o`、`vmov_o`、`vrd_o`、`t2_o` | `pkt_i` |

<!-- /gen -->

## 7. 未定义行为

`sys_o.err` 为 1 时，除 `sys_o.err` 以外的全部输出未定义，只有 `TIER2` 为 0 时 `t2_o` 的有效位仍然为 0。`ct_ctrl` 不发射这样的包，所以它们不会产生影响。

## 8. 验证对应表

参考模型由指令集手册的编码表独立生成，不参考 RTL 中的译码表。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `DEC_ENV_LEN` | 激励约束 | 每种包长 |
| `DEC_SLOT` | 参考模型 | 78 种模板各一次，除 `vec` 槽和填充的 `nop` 外，每个槽都放非空指令；每个槽在它出现的每种模板中都译对；`vec` 槽放非空指令 |
| `DEC_NO_TEMPLATE` | 参考模型 | 除 16 B 外，每种包长至少一个不匹配的包（16 B 的包总能匹配某个模板）；填充位有一位为 1 |
| `DEC_IDLE` | 参考模型 | 每个单元各有一个没有使用它的包；全部是空操作的包 |
| `DEC_TIER1` | 参考模型 | 表中每条指令；寄存器字段的最小、最大编号 |
| `DEC_TIER2` | 参考模型 | `TIER2` 为 0 和 1：每条 tier2 指令各一个包；寄存器字段的最小、最大编号；`TIER2` 为 0 时 `sys_o.err` 为 1 的包 |
| `DEC_RESERVED` | 参考模型 | 每个槽随机取编码，与编码表比对；每个槽全为 0；不存在的寄存器编号；只靠寄存器编号是否存在来区分的两条指令；符合 `vst` 的格式而 `am` 源编号不存在的编码，分别属于 `padds [sp], #imm`（例如 `st` 槽为 `0x1C9`）和不属于任何指令（例如 `0x191`） |
| `DEC_ERR_ALL` | 参考模型 | 错误分别在每个槽，其他槽合法 |
| `DEC_SREG` | 参考模型 | 7 位编码的全部 128 种取值，6 位编码的全部 64 种取值 |
| `DEC_RD` | 参考模型 | 表中每种来源 |
| `DEC_AGU` | 参考模型 | 三套寻址字段的每种模式；每种步长的最大、最小立即数；`sp` 相对寻址的两端；三个访存槽各自的 `sp` 步进 |
| `DEC_ALU` | 参考模型 | 每种运算；立即数的两端 |
| `DEC_MOV` | 参考模型 | 表中每行；`dly` 为 1 到 6；立即数的两端 |
| `DEC_MOVA` | 参考模型 | 每类目的寄存器；立即数的两端 |
| `DEC_BR` | 参考模型 | 表中每行 |
| `DEC_LS` | 参考模型 | 表中每行 |
| `DEC_VSEL` | 参考模型 | 每个寄存器名各一次 |
| `DEC_VRD` | 参考模型 | 表中每种来源，每个字段读遍可选的寄存器；`vldb.4x` 与 `st` 槽的读者同一个包，后者的源分别是累加器和 `x` |
| `DEC_VBYP` | 参考模型 | 每条 `mv` 槽 tier2 指令；`vconv.fp32.bf16` 的源为 `wl`、`wh` |
| `DEC_T2` | 参考模型 | 每个槽单独有效，五个槽同时有效；tier1 指令和空操作 |
| `DEC_VMOV` | 参考模型 | 源和目的分别为 `wl`、`wh`、`x`、`am`、`bm`、`cm`、`q` 的每种合法组合 |
| `DEC_LOCK` | 参考模型 | 立即数锁号 0、63；寄存器锁号，无关位取 0 和 1 |
| `DEC_STREAM` | 参考模型 | `dst` 的 8 种取值与三种流写的组合 |
| `DEC_SCD` | 参考模型 | 三种读形式 |
| `DEC_SYS` | 参考模型 | `done`；四种 `event` |
| `DEC_IEV` | 参考模型 | 每一位单独为 1；一个包同时属于多类 |

## 9. 示例

包 `lda r4, [p0], #4; add r1, r2, r3`，长度 6 B。

| 输出 | 值 |
|---|---|
| `agu_o[0]` | `mode` = `CT_AG_POST_IMM`，`p` = 0，`imm` = 4 |
| `ls_o[0]` | `op` = `CT_LS_W`，`st` = 0，`sdst` = {`CT_RC_R`, 4} |
| `rd_o` | `a` = 2，`b` = 3 |
| `alu_o` | `op` = `CT_ALU_ADD`，`dst` = {`CT_RC_R`, 1}，`use_imm` = 0 |
| `iev_o` | `load` = 1，其余为 0 |
| 其他控制字 | 空闲值 |
