# `ct_ctrl`：流水线控制

> 状态：已冻结 ｜ 架构文档：[CT 微架构 §4.1、§4.2](../../arch/ct-uarch.md)

## 1. 功能概述

![ct_ctrl 框图](fig/ct_ctrl/ct-ctrl-block.png)

读图提示：中间的推进逻辑每拍决定后端是否前进、D 级的包是否发射。左侧是转移、循环、停机三组状态，它们产生取指命令；下方是 core 复位状态机和 core 寄存器。

`ct_ctrl` 是 core 的总控，做六件事：

- 汇总停顿原因，每拍决定 `step` 和 `iss`，广播给全部单元。
- 在 E1 级决定转移，数延迟槽，命令前端转到目标。
- 保存 `ls`、`le`、`lc`，在循环末包离开 E1 时递减 `lc`。软件改写它们之后，把新的计数告诉前端；前端可能已经用过旧值时，再命令它重新取指。
- 处理 `done` 和没有实现的编码：停止发射，排空，停机。
- 控制 core 的启停和软复位。
- 实现 core 的控制、状态和调试寄存器，产生 core 事件。

**不负责**：取指和切包，由 `ct_ifetch` 负责；判断某个单元是否停顿，由各单元自己负责。

## 2. 接口

### 2.1 参数

<!-- gen:parameters -->

| 参数 | 类型 | 默认值 | 支持的值 | 说明 |
| --- | --- | --- | --- | --- |
| `CORE_RST_CYCLES` | `int` | `4` | `4` | `core_rst_n_o` 每次至少保持为 0 的拍数 |
| `START_PC` | `int` | `0` | `0` | 启动后第一个包的地址 |
| `FQ_DEPTH` | `int` | `2` | `2`、`3` | `ct_ifetch` 的取指队列的容量，单位为 16 B 块 |

<!-- /gen -->

### 2.2 类型

<!-- gen:types -->

**`ct_pipe_t`** — 流水线推进信号，由 `ct_ctrl` 广播

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `step` | `[5]` | 后端在本拍结束时推进一级 |
| `iss` | `[4]` | D 级的包在本拍发射。为 1 时 `step` 也为 1 |
| `seq` | `[3:0]` | D 级的包如果发射，它的发射序号的低 4 位 |

**`ct_dpkt_t`** — D 级的指令包

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `valid` | `[153]` | D 级有包 |
| `pc` | `[152:133]` | 包的起始字节地址，随 `valid` 有效 |
| `len` | `[132:128]` | 包长，单位字节，随 `valid` 有效 |
| `bits` | `[127:0]` | 包的内容，低位在前，超过包长的位为 0，随 `valid` 有效 |

**`ct_fcmd_t`** — 对取指的命令。`flush`、`jump` 和 `set_lc` 可以同拍为 1

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `flush` | `[77]` | 丢弃前端的全部内容，从 `pc` 重新取指 |
| `pc` | `[76:57]` | 重新取指的起点，随 `flush` 有效 |
| `jump` | `[56]` | 再交出 `slots` 个包之后转到 `target` |
| `slots` | `[55:53]` | 还没有发射的延迟槽个数，1 到 4，随 `jump` 有效 |
| `target` | `[52:33]` | 转移目标，随 `jump` 有效 |
| `set_lc` | `[32]` | 循环计数改为 `lc`。只有这一位为 1 时，已经取到的内容保留 |
| `lc` | `[31:0]` | 从本命令起前端使用的循环计数，随 `flush`、`jump` 或 `set_lc` 有效 |

**`ct_zol_t`** — 零开销循环的三个寄存器

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `ls` | `[71:52]` | 循环首包地址 |
| `le` | `[51:32]` | 循环末包地址 |
| `lc` | `[31:0]` | 剩余次数 |

**`ct_stall_t`** — 停顿原因，每位为 1 都使流水线冻结

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `mem` | `[14:11]` | 数据存储，第 0 到 3 位依次为南、西、北、本地 |
| `lock` | `[10:7]` | 等待 acquire，方向同上 |
| `ss` | `[6]` | 阻塞流读没有数据 |
| `ms` | `[5]` | 阻塞流写没有空间 |
| `scd` | `[4]` | cascade 读没有数据 |
| `mcd` | `[3]` | cascade 写没有空间 |
| `lockq` | `[2]` | 锁事务队列满 |
| `pbus` | `[1]` | 等待处理器总线 |
| `vec` | `[0]` | 压缩、稀疏加载等待数据 |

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

**`ct_sr_t`** — 全部状态寄存器，位置与 `CORE_SR` 相同

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `sparse_of` | `[22]` | `srSparse_of` |
| `f2f` | `[21:17]` | `srF2FFlags` |
| `f2i` | `[16:12]` | `srF2IFlags` |
| `fp` | `[11:7]` | `srFPFlags` |
| `compr_uf` | `[6]` | `srCompr_uf` |
| `ups_of` | `[5]` | `srUPS_of` |
| `srs_of` | `[4]` | `srSRS_of` |
| `ms0` | `[3]` | `srMS0` |
| `ss0_last` | `[2]` | `srSS0` 的第 0 位 |
| `ss0_ok` | `[1]` | `srSS0` 的第 1 位 |
| `carry` | `[0]` | `srCarry` |

**`ct_cevt_t`** — core 送给事件块的信号，都由寄存器输出

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `stall_mem` | `[21]` | 上一拍因数据存储停顿 |
| `stall_strm` | `[20]` | 上一拍因流读或流写停顿 |
| `stall_casc` | `[19]` | 上一拍因 cascade 停顿 |
| `stall_lock` | `[18]` | 上一拍因锁停顿 |
| `active` | `[17]` | core 正在运行 |
| `disabled` | `[16]` | core 没有运行 |
| `instr` | `[15:12]` | `event #0` 到 `event #3` |
| `iev`（`ct_iev_t`） | `[11:1]` | 指令类事件 |
| `pm_oor` | `[0]` | 发射的包地址超出程序存储 |

<!-- /gen -->

### 2.3 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `d_pkt_i` | 入 | `ct_dpkt_t` | — | — | D 级的包 |
| `br_i` | 入 | `ct_br_ctl_t` | — | — | D 级包的控制转移 |
| `sys_i` | 入 | `ct_sys_ctl_t` | — | — | D 级包的停机、事件和译码错误 |
| `iev_i` | 入 | `ct_iev_t` | — | — | D 级包的指令类事件 |
| `a_i` | 入 | `32b` | — | — | E1 级条件转移的源操作数 |
| `bp_i` | 入 | `20b` | — | — | E1 级间接转移的目标 |
| `lr_i` | 入 | `20b` | — | — | E1 级的 `lr` |
| `sp_i` | 入 | `20b` | — | — | `sp` 的当前值，只供配置读取 |
| `cr_i` | 入 | `ct_cr_t` | — | — | 控制寄存器的当前值，只供配置读取 |
| `sr_i` | 入 | `ct_sr_t` | — | — | 状态寄存器的当前值，只供配置读取 |
| `wr_i` | 入 | `ct_swr_t` × `3` | — | — | 对标量寄存器的写，依次来自 `ct_alu`、`mova`、`mv`/`lng` 槽。本模块只取写 `ls`、`le`、`lc` 的。`wr_i[2]` 可能来自 E2 级的 `vextract`（tier2），其余都来自 E1 级的包 |
| `stall_i` | 入 | `ct_stall_t` | — | — | 停顿原因 |
| `idle_i` | 入 | `5b` | — | — | 各单元没有未了结的对外事务，依次为 `ct_lsu`、`ct_lockq`、`ct_stream_if`、`ct_casc_if`、`ct_pbus` |
| `link_valid_i` | 入 | `1b` | — | — | `link_pc_i` 有效 |
| `link_pc_i` | 入 | `20b` | — | — | `jl` 要写入 `lr` 的地址 |
| `pipe_o` | 出 | `ct_pipe_t` | 组合输出 | `0` | 流水线推进信号 |
| `fcmd_o` | 出 | `ct_fcmd_t` | 寄存器输出 | `0` | 取指命令 |
| `zol_o` | 出 | `ct_zol_t` | 寄存器输出 | `1` | `ls`、`le`、`lc` 的当前值 |
| `lr_wr_o` | 出 | `ct_swr_t` | 组合输出 | `0` | E4 级 `jl` 对 `lr` 的写 |
| `core_rst_n_o` | 出 | `1b` | 寄存器输出 | `0` | core 各单元的复位 |
| `quiesce_o` | 出 | `1b` | 寄存器输出 | `1` | core 软复位等待期，各单元停止产生新的对外事务 |
| `long_wait_o` | 出 | `1b` | 寄存器输出 | `0` | 长等待标志 |
| `pbus_en_o` | 出 | `1b` | 寄存器输出 | `0` | `CORE_PROCESSOR_BUS.enable` |
| `cevt_o` | 出 | `ct_cevt_t` | 寄存器输出 | `0` | 送给事件块的信号 |
| `core_enable_o` | 出 | `1b` | 寄存器输出 | `0` | `CORE_CONTROL.enable` 的当前值 |
| `core_done_o` | 出 | `1b` | 寄存器输出 | `0` | core 执行 `done` 之后已经停止 |
| `core_error_halt_o` | 出 | `1b` | 寄存器输出 | `0` | core 因错误停止 |
| `core_stall_o` | 出 | `1b` | 寄存器输出 | `0` | 上一拍有停顿原因 |
| `cfg_req_i` | 入 | `1b` | — | — | 配置访问请求 |
| `cfg_we_i` | 入 | `1b` | — | — | 1 为写，0 为读 |
| `cfg_addr_i` | 入 | `20b` | — | — | tile 内字节偏移 |
| `cfg_wdata_i` | 入 | `32b` | — | — | 写数据 |
| `cfg_ack_o` | 出 | `1b` | 寄存器输出 | `0` | 配置访问完成，单拍脉冲 |
| `cfg_rdata_o` | 出 | `32b` | 寄存器输出 | `0` | 读数据，与 `cfg_ack_o` 同拍 |

<!-- /gen -->

### 2.4 寄存器

<!-- gen:registers -->

| 偏移 | 名称 | 访问 | 复位值 | 字段 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `0x31100` | `CORE_PC` | RO | `0` | `pc` `[19:0]` 最近一次发射的包的地址 | — |
| `0x31120` | `CORE_SP` | RO | `0` | `sp` `[19:0]` `sp` | — |
| `0x31130` | `CORE_LR` | RO | `0` | `lr` `[19:0]` `lr` | — |
| `0x31140` | `CORE_LS` | RO | `0` | `ls` `[19:0]` `ls` | — |
| `0x31150` | `CORE_LE` | RO | `0` | `le` `[19:0]` `le` | — |
| `0x31160` | `CORE_LC` | RO | `1` | `lc` `[31:0]` `lc` | — |
| `0x31170` | `CORE_CR` | RO | `6144` | `cr` `[27:0]` 全部控制寄存器，排列见类型 `ct_cr_t` | — |
| `0x31180` | `CORE_SR` | RO | `0` | `sr` `[22:0]` 全部状态寄存器，排列见类型 `ct_sr_t` | — |
| `0x32000` | `CORE_CONTROL` | RW | `2` | `reset` `[1]` core 软复位<br>`enable` `[0]` 允许 core 运行 | — |
| `0x32004` | `CORE_STATUS` | RO | `2` | `pbus_stall` `[21]` 等待处理器总线<br>`core_done` `[20]` 执行 `done` 之后已经停止<br>`error_halt` `[19]` 因错误停止<br>`casc_stall_mcd` `[15]` 等待 cascade 输出<br>`casc_stall_scd` `[14]` 等待 cascade 输入<br>`stream_stall_ms0` `[12]` 等待流写<br>`stream_stall_ss0` `[10]` 等待流读<br>`lock_stall` `[9:6]` 等待锁，第 6 到 9 位依次为南、西、北、本地<br>`mem_stall` `[5:2]` 等待数据存储，第 2 到 5 位依次为南、西、北、本地<br>`reset` `[1]` core 处于复位或正在进入复位<br>`enable` `[0]` core 正在运行 | — |
| `0x32038` | `CORE_PROCESSOR_BUS` | RW | `0` | `enable` `[0]` 允许 `lda.tm`、`st.tm` 访问处理器总线 | — |

<!-- /gen -->

地址范围 0x30000 到 0x32FFF，不含 0x31500 到 0x315FF。

## 3. 环境假设

- **`CTRL_ENV_FETCH`**：`d_pkt_i`、`link_valid_i` 和 `link_pc_i` 是 [`ct_ifetch`](ct_ifetch.md) 在收到 `fcmd_o` 和 `pipe_o.iss` 之后给出的值。单元测试中测试平台按 `ct_ifetch` 的规则产生它们，延迟可以任意变化。
- **`CTRL_ENV_DEC`**：`br_i`、`sys_i` 和 `iev_i` 是 [`ct_decode`](ct_decode.md) 对 `d_pkt_i.bits` 的译码结果。
- **`CTRL_ENV_OPND`**：`a_i`、`bp_i`、`lr_i` 属于 E1 级的包。`wr_i` 中对 `ls`、`le`、`lc` 的写，`stg` 为 1 时属于 E1 级的包；只有 `wr_i[2]` 的 `stg` 可以为 2，这时属于 E2 级的包。它们都遵守 [`PIPE_OPND_HOLD`](pipeline.md#3-结果什么时候可见)。`phase` 为 RESET 时没有这个要求，这些输入不起作用；调试寄存器读到的 `lr` 仍是当前的输入。
- **`CTRL_ENV_STALL`**：`stall_i` 不组合依赖本模块的输出。每个停顿原因最终都会消失，除非它等待的外部事件一直不发生。
- **`CTRL_ENV_IDLE`**：`idle_i` 的每一位遵守 [`PIPE_IDLE`](pipeline.md#6-排空) 和 [`PIPE_QUIESCE`](pipeline.md#7-复位和软复位)。
- 配置口遵守 [`CFG_ENV_HOLD` 和 `CFG_ENV_ADDR`](../conventions.md#模块配置口)。

## 4. 行为

### 4.1 状态

| 状态 | 位宽 | 复位值 | 含义 |
|---|---:|---|---|
| `phase` | — | RESET | RESET、RUN、QUIESCE 三者之一 |
| `enable`、`reset` | 各 1b | 0、1 | `CORE_CONTROL` 的两个字段 |
| `started` | 1b | 0 | 已经向前端发出启动命令 |
| `ls`、`le` | 各 20b | 0 | 循环首包、末包的地址 |
| `lc` | 32b | 1 | 循环剩余次数 |
| `drain`、`cause` | — | 0 | 正在排空，以及原因：DONE 或 ERR |
| `done_cnt` | — | 无 | `done` 之后还可以发射的包数 |
| `halted` | 1b | 0 | 已经停机 |

另外，本模块跟踪 E1 到 E4 每一级的包：是否为空包、起始地址、包长、控制转移和事件。`phase`、`enable`、`reset` 和 `pbus` 寄存器只由 tile 复位清除，上表的其余状态和各级的包，从 `phase` 为 RESET 的第一拍起等于复位值，并保持到 RESET 结束。§4.7 的 `long_wait_o`、`cevt_o`、`core_stall_o` 和配置口的应答不属于这些状态，RESET 和 QUIESCE 期间照常更新，例如 `cevt_o.disabled` 为 1。

`lc` 的复位值是 1：`le` 和 `ls` 复位后都是 0，等于起始地址，`lc` 为 1 才不会让第一个包被当成循环末包而反复执行。

- **`CTRL_RUN`**：本文称第 t 拍 **core 在运行**，当且仅当 `phase` 为 RUN，`enable` 和 `started` 为 1，`halted` 为 0。

### 4.2 启动、暂停和软复位

- **`CTRL_PHASE`**：`phase` 按下表转换。没有成立的条件时不变。

| 现在 | 条件 | 下一拍 |
|---|---|---|
| RESET | `reset` = 0，并且算上本拍已经连续 `CORE_RST_CYCLES` 个 `rst_n` 为 1 的拍处于 RESET | RUN |
| RUN | `reset` = 1 | QUIESCE |
| QUIESCE | `idle_i` 全部为 1，并且本拍不是 QUIESCE 的第一拍 | RESET |

- **`CTRL_RST_OUT`**：`core_rst_n_o` 为 0，当且仅当 `phase` 为 RESET。`quiesce_o` 为 1，当且仅当 `phase` 不是 RUN。
- **`CTRL_SOFT_RST`**：软件写 `reset` 为 1 之后，即使在 QUIESCE 期间又写回 0，仍然走完 QUIESCE 和 RESET，再回到 RUN。
- **`CTRL_START`**：`phase` 为 RUN，`enable` 为 1，`started` 和 `reset` 为 0 时，`started` 在下一拍变为 1，同时 `fcmd_o.flush` 为 1，`pc` 等于 `START_PC`，`lc` 等于 1，`jump` 为 0。
- **`CTRL_PAUSE`**：`enable` 变为 0 之后 core 不再运行，流水线保持原状；各级已经开始的对外事务照常继续。`enable` 重新变为 1 之后从原处继续，软件看不到差别。

### 4.3 推进和发射

- **`CTRL_ISS`**：第 t 拍 `pipe_o.iss` 为 1，当且仅当下面几条全部成立：

  1. core 在运行；
  2. `stall_i` 全部为 0；
  3. 没有 `CTRL_LINK_HOLD` 规定的等待；
  4. `d_pkt_i.valid` 为 1；
  5. 没有被 `CTRL_ZOL_REFETCH` 禁止；
  6. `drain` 为 0；
  7. `sys_i.err` 为 0。

- **`CTRL_STEP`**：第 t 拍 `pipe_o.step` 为 1，当且仅当 `iss` 为 1，或者 core 在运行、`stall_i` 全部为 0、`drain` 为 1、排空的推进拍还不满 11 拍。
- **`CTRL_BUBBLE`**：D 级没有包，又不在排空时，`step` 为 0，后端整体保持。这是 `CTRL_STEP` 的推论。前端的气泡因此不改变任何两个包之间的距离。
- **`CTRL_SEQ`**：`pipe_o.seq` 是 core 复位以来已经发射的包数的低 4 位，每一拍都有效。

### 4.4 控制转移

- **`CTRL_BR_COND`**：E1 级的包的转移成立，当且仅当 `kind` 为 `CT_BR_ALWAYS`，或 `kind` 为 `CT_BR_Z` 而 `a_i` 等于 0，或 `kind` 为 `CT_BR_NZ` 而 `a_i` 不等于 0。
- **`CTRL_BR_TARGET`**：目标地址按 `tsel` 取立即数目标、`bp_i` 或 `lr_i`，都取这个包在 E1 级时的值：到这个包发射的那一拍结束为止完成的写入可见，延迟槽中的写入不影响目标。
- **`CTRL_JUMP`**：第 t 拍 `iss` 为 1，E1 级的包的转移成立时，第 t + 1 拍 `fcmd_o.jump` 为 1，`slots` 为 4，`target` 为目标地址，`flush` 为 0，`lc` 为第 t + 1 拍的架构值，第 t 拍对 `lc` 的写入计算在内。

转移包之后发射的 5 个包是延迟槽。转移成立时，它们依次编号 1 到 5；条件转移不成立时，它们没有编号，在 `CTRL_ZOL_KEEP` 和 `CTRL_ZOL_REFETCH` 中按普通的包处理。编号 1 的包与转移包离开 E1 同拍发射，所以命令中还剩 4 个。延迟槽的编号随包进入 E1，供这两条规则使用。

- **`CTRL_LINK`**：E4 级的包是 `jl`，并且 `link_valid_i` 为 1 时，`lr_wr_o.we` 为 1，目的为 `lr`，数据为 `link_pc_i`，`stg` 为 4。其他情形 `lr_wr_o.we` 为 0。
- **`CTRL_LINK_HOLD`**：E4 级的包是 `jl`，`link_valid_i` 和 `drain` 都为 0 时，`step` 为 0。排空期间不等待，这时 `link_valid_i` 为 0 的 `jl` 不写 `lr`。

### 4.5 零开销循环

- **`CTRL_ZOL_WR`**：`wr_i` 中写 `ls`、`le`、`lc` 的写入，在推进拍结束时更新对应的寄存器，`ls`、`le` 取数据的低 20 位。E1 级和 E2 级的包同一拍写同一个寄存器时，E1 级的写入生效。写其他寄存器的写入忽略。
- **`CTRL_ZOL_DEC`**：起始地址等于 `le` 的包在 `lc` 不等于 1 时离开 E1，`lc` 减 1，按模 2^32 计算。比较和判断都用它在 E1 级时的架构值。
- **`CTRL_ZOL_SET`**：第 t 拍是推进拍，`wr_i` 中有对 `lc` 的写入时，第 t + 1 拍 `fcmd_o.set_lc` 为 1，`lc` 为第 t + 1 拍的架构值。排空时它可能和 `CTRL_ZOL_REFETCH` 的 `flush` 同拍为 1，这时 `lc` 可以是任何值，两条规则对 `lc` 的要求都不适用。
- **`CTRL_ZOL_KEEP`**：第 t 拍是推进拍，`wr_i` 中有对 `ls`、`le` 或 `lc` 的写入时，设 P 是第 t + 1 拍 E1 级的包。下面三条全部成立时，前端继续使用已经取到的内容，不重新取指：

  1. P 不是空包；
  2. P 不是编号 1 到 5 的延迟槽；
  3. 第 t 拍和第 t + 1 拍的 `le` 都离 P 足够远。`le` 的值离 P 足够远，是指它的第 19 到 4 位减去 P 的起始地址的第 19 到 4 位，按模 2^16 计算不小于 `FQ_DEPTH` + 4。

  第 3 条为前端的预取留出距离，它和 `ct_ifetch` 的 [`IF_ENV_ZOL`](ct_ifetch.md#3-环境假设) 一致。旧的 `le` 离 P 太近时，前端可能已经沿旧的循环回跳；新的 `le` 离 P 太近时，前端可能已经越过它。

- **`CTRL_ZOL_REFETCH`**：第 t 拍是推进拍，`wr_i` 中有对 `ls`、`le` 或 `lc` 的写入，而 `CTRL_ZOL_KEEP` 的条件不全部成立时，前端已经取到的内容可能用了旧值。不论写入来自 E1 级还是 E2 级的包，都按下面处理：

  1. 第 t 拍 D 级的包是否发射仍按 `CTRL_ISS`。它是第 t 拍 E1 级的包的后继，由那个包在 E1 级时的架构值决定，与新值无关，所以可以发射。排空时不发射，P 是空包。
  2. 第 t + 1、t + 2 拍 `iss` 为 0。
  3. 第 t + 2 拍 `fcmd_o.flush` 为 1，命令的其他字段由第 t + 1 拍 E1 级的包 P 按下表给出，自上而下取第一个成立的行。这时 `ls`、`le`、`lc` 已经是新值。

| P | `pc` | `jump` | `slots`、`target` |
|---|---|---|---|
| 空包（只在排空时出现） | 任意 | 0 | 任意 |
| 编号 5 的延迟槽 | 转移目标 | 0 | 任意 |
| 编号 k 的延迟槽，k 为 1 到 4 | P 的地址加包长 | 1 | 5 − k，转移目标 |
| 地址等于 `le`，并且 `lc` ≠ 1 | `ls` | 0 | 任意 |
| 其他 | P 的地址加包长 | 0 | 任意 |

命令中的 `lc` 是 P 离开 E1 之后的架构值，不计 P 离开 E1 的那一拍对 `lc` 的写入：P 的地址等于 `le` 并且 `lc` ≠ 1 时为 `lc` − 1，否则为 `lc`。P 是空包时可以是任何值。

P 离开 E1 的那一拍又有对 `ls`、`le` 或 `lc` 的写入时，不论来自 P 还是 E2 级的包，都再按 `CTRL_ZOL_SET`、`CTRL_ZOL_KEEP` 和本规则处理一次。

- **`CTRL_CMD_IDLE`**：`fcmd_o` 的 `flush`、`jump` 和 `set_lc` 在每一拍分别判断，没有规则要求它为 1 的位为 0。

### 4.6 停机

- **`CTRL_DONE`**：含有 `done` 的包在第 t 拍发射后，再发射 4 个包，从第 4 个包发射的下一拍起 `drain` 为 1，原因为 DONE。这 4 个包中的 `done` 没有作用。
- **`CTRL_ERR`**：某一拍 core 在运行，`d_pkt_i.valid` 和 `sys_i.err` 为 1，`drain` 为 0，并且没有被 `CTRL_ZOL_REFETCH` 禁止发射，则从下一拍起 `drain` 为 1，原因为 ERR。这个包不发射，也不产生任何动作。`done` 之后的 4 个包中遇到这种包时同样处理，原因为 ERR。
- **`CTRL_DRAIN`**：排空期间用空包推进 11 拍，使已经发射的包全部离开 E11。
- **`CTRL_HALT`**：core 在运行，排空已经推进满 11 拍，并且 `idle_i` 全部为 1 时，从下一拍起 `halted` 为 1，按原因把 `core_done_o` 或 `core_error_halt_o` 置 1。它们保持到 core 复位。

### 4.7 事件和状态输出

- **`CTRL_LONG_WAIT`**：第 t + 1 拍的 `long_wait_o` 等于第 t 拍 `stall_i` 中 `lock`、`ss`、`ms`、`scd`、`mcd`、`lockq`、`pbus` 各位的或。
- **`CTRL_EVT_STALL`**：第 t + 1 拍的 `cevt_o` 中，`stall_mem`、`stall_lock` 分别等于第 t 拍 `stall_i.mem`、`stall_i.lock` 各位的或，`stall_strm` 等于 `ss`、`ms` 的或，`stall_casc` 等于 `scd`、`mcd` 的或；第 t 拍 core 没有运行时，这四位都为 0。
- **`CTRL_EVT_RUN`**：第 t 拍 core 在运行时，第 t + 1 拍 `cevt_o.active` 为 1，`disabled` 为 0；没有运行时相反。
- **`CTRL_EVT_PKT`**：第 t 拍是推进拍时，第 t + 1 拍 `cevt_o` 的 `instr`、`iev` 等于 E1 级的包的 `sys_i.evt`、`iev_i`，`pm_oor` 为 1 当且仅当这个包的起始地址不小于 0x4000。其他情形这些位为 0。
- **`CTRL_STALL_OUT`**：第 t + 1 拍的 `core_stall_o` 为 1，当且仅当第 t 拍 core 在运行，并且 `stall_i` 不全为 0。
- **`CTRL_EN_OUT`**：`core_enable_o` 等于 `enable`，`pbus_en_o` 等于 `CORE_PROCESSOR_BUS.enable`。

### 4.8 寄存器

- **`CTRL_CFG_LAT`**：每次访问在受理的下一拍应答。写入从应答拍起生效，读到的是受理拍的值。
- **`CTRL_CFG_VAL`**：只读寄存器的内容按下表给出。

| 寄存器 | 内容 |
|---|---|
| `CORE_PC` | 最近一次发射的包的起始地址，core 复位后为 0 |
| `CORE_SP`、`CORE_LR`、`CORE_CR`、`CORE_SR` | `sp_i`、`lr_i`、`cr_i`、`sr_i` |
| `CORE_LS`、`CORE_LE`、`CORE_LC` | 架构的 `ls`、`le`、`lc` |
| `CORE_STATUS` 的各停顿位 | `stall_i` 的对应位，不论 core 是否在运行 |
| `CORE_STATUS.core_done`、`error_halt` | `core_done_o`、`core_error_halt_o` |
| `CORE_STATUS.reset` | `phase` 不是 RUN |
| `CORE_STATUS.enable` | core 在运行 |

软件要得到互相一致的一组调试寄存器，应当先把 `enable` 清 0。

## 5. 复位与异常

- **`CTRL_RST`**：tile 复位拍的下一拍，全部状态等于复位值，`phase` 为 RESET。此后软件写 `reset` 为 0 才离开。
- **`CTRL_CORE_RST`**：`phase` 为 RESET 期间，`fcmd_o` 的 `flush`、`jump`、`set_lc` 和 `pipe_o` 的 `step`、`iss`、`seq` 都为 0，`core_done_o` 和 `core_error_halt_o` 为 0。

| 情形 | 行为 | 依据 |
|---|---|---|
| core 停机之后写 `enable` 为 0 再写 1 | 仍然停机，需要软复位 | `CTRL_HALT` |
| 等待锁期间软复位 | `ct_lockq` 撤销或等到应答之后变为空闲，然后复位 | `CTRL_PHASE` |
| 排空期间暂停 | 停在原处，恢复之后继续排空 | `CTRL_RUN` |
| 排空期间对外事务一直不完成 | 一直等待，`core_done_o` 为 0，可以软复位 | `CTRL_HALT` |

## 6. 时序

| 路径 | 拍数 |
|---|---|
| 停顿条件消失到推进 | 同一拍 |
| 转移包离开 E1 到取指命令 | 1 拍 |
| 写入 `lc` 的推进拍到 `set_lc` | 1 拍 |
| 写入 `ls`、`le`、`lc` 的推进拍到重新取指的命令，`CTRL_ZOL_KEEP` 的条件不全部成立时 | 2 拍 |
| 写 `enable` 为 1 的应答拍满足 `CTRL_START` 的条件时，应答拍到启动命令 | 1 拍 |
| 最后一个包发射到停机 | 至少 13 拍 |

- **`CTRL_COMB`**：允许的组合路径只有下表列出的。

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `pipe_o` 的 `step`、`iss` | `stall_i`、`link_valid_i`、`d_pkt_i.valid`、`sys_i.err` |
| `lr_wr_o` | `link_valid_i`、`link_pc_i` |

<!-- /gen -->

`stall_i` 到 `step` 再到全部流水寄存器的使能是 core 中扇出最大的路径，`ct_ctrl` 内部在这条路径上只做一次多输入的或和一次与。

## 7. 未定义行为

- 写入 `ls`、`le` 或 `lc` 的推进拍，E1 级的包是循环末包时，`lc` 的新值和此后发射哪些包未定义。在 E1 级写入时，它就是写入的包；`vextract` 在 E2 级写入时，它是 `vextract` 的下一个包。E1 级是空包时没有这种情形。
- 同一个包在同一级有两处写 `ls`、`le`、`lc` 中的同一个寄存器时，新值未定义。
- 延迟槽中有成立的转移，或者转移包、延迟槽是循环末包时，此后发射哪些包未定义。`step` 仍按 `CTRL_STEP` 给出。
- 排空开始时 `jl` 还没有写 `lr`，则停机后 `lr` 的值未定义。
- 违反 §3 的任何一条环境假设时，从下一拍起到下一个复位拍为止，全部输出和状态未定义。
- 上电之后，到第一个复位拍为止，全部输出和状态未定义。

## 8. 验证对应表

共同约定中的 [`CFG_` 规则](../conventions.md#模块配置口)也在本模块上检查。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `CTRL_ENV_FETCH` | 激励约束 | 前端总是有包；随机气泡；`link_valid_i` 很晚才为 1 |
| `CTRL_ENV_DEC` | 激励约束 | 每种控制字 |
| `CTRL_ENV_OPND` | 激励约束 | 停顿期间保持不变；`wr_i[2]` 来自 E2 级的包 |
| `CTRL_ENV_STALL` | 激励约束 | 每个停顿原因单独出现；几个同时出现 |
| `CTRL_ENV_IDLE` | 激励约束 | 每一位最后变为 1 |
| `CTRL_RUN` | 断言 | 四个条件各自不成立 |
| `CTRL_PHASE` | 参考模型 | 表中每一行；`reset` 在 RESET 期间一直为 1；QUIESCE 立即结束和等待很久 |
| `CTRL_RST_OUT` | 断言 | 每种 `phase` |
| `CTRL_SOFT_RST` | 定向测试 | 写 1 之后隔 1 拍、若干拍写 0；运行中、停机后、暂停时软复位；软复位之后重新运行同一个程序 |
| `CTRL_START` | 参考模型 | 同一次写同时清 `reset` 并置 `enable`；先清 `reset` 再置 `enable`；RESET 期间就置 `enable` |
| `CTRL_PAUSE` | 参考模型 | 在转移、重新取指、排空、停顿的每一拍暂停和恢复，程序结果不变 |
| `CTRL_ISS` | 参考模型 | 七个条件各自单独不成立 |
| `CTRL_STEP` | 参考模型 | 排空期间有停顿、没有停顿 |
| `CTRL_BUBBLE` | 断言 | 气泡 1 拍、多拍 |
| `CTRL_SEQ` | 参考模型 | 回绕；排空期间不变；软复位之后 |
| `CTRL_BR_COND` | 参考模型 | 三种条件各自成立和不成立；`a_i` 只有最高位为 1 |
| `CTRL_BR_TARGET` | 参考模型 | 三种来源 |
| `CTRL_JUMP` | 参考模型 | E1 停顿若干拍之后成立；最近的两个转移相隔 6 个包；与写 `lc` 同包 |
| `CTRL_LINK` | 参考模型 | 直接和间接调用；延迟槽跨行 |
| `CTRL_LINK_HOLD` | 参考模型 | `link_valid_i` 在 `jl` 进入 E4 的当拍已经为 1、在 `jl` 因其他停顿留在 E4 期间变为 1、在只等它的停顿之后变为 1；排空期间没有到 |
| `CTRL_ZOL_WR` | 参考模型 | 三个写口、三个寄存器的各种组合；E2 级的写入单独出现；E1 级和 E2 级同一拍写不同的寄存器、写同一个寄存器；停顿期间不写 |
| `CTRL_ZOL_DEC` | 参考模型 | `lc` 为 0、1、2、大数；末包在 E1 停顿；末包之前一个包写 `lc` |
| `CTRL_ZOL_SET` | 参考模型 | 三个写口各自写 `lc`；写入来自 E2 级；与写 `ls`、`le` 同拍；写入包本身是转移包；连续两拍写；P 是循环末包 |
| `CTRL_ZOL_KEEP` | 参考模型 | P 是空包；P 不是空包时，后两条各自单独不成立；新、旧 `le` 与 P 的块号之差各取 `FQ_DEPTH` + 3 和 `FQ_DEPTH` + 4；`le` 在 P 之前，与 P 在同一块、不在同一块；只写 `ls`、只写 `le`、只写 `lc`；连续两个、三个包都写，全部保留或只有一次重新取指；P 是成立的转移包、是目标包；P 在条件不成立的转移之后；第 t + 1 拍有停顿；两种 `FQ_DEPTH` |
| `CTRL_ZOL_REFETCH` | 参考模型 | 表中每一行；延迟槽编号 1 到 5；写入包本身是转移包；写入来自 E2 级，这时 E1 级分别是普通的包、转移包、延迟槽；连续两个、三个包都写；第 t + 1、t + 2 拍有停顿；重新取指时排空 |
| `CTRL_CMD_IDLE` | 断言 | 每一拍；三位中只有一位为 1 的三种情形 |
| `CTRL_DONE` | 参考模型 | `done` 之后 4 个包中有转移、循环末包、第二个 `done`；第 5 个包没有实现 |
| `CTRL_ERR` | 参考模型 | 第一个包就没有实现；在延迟槽中；在 `done` 之后第 1 到第 4 个；在被禁止发射的错误路径上，不得停机 |
| `CTRL_DRAIN` | 参考模型 | 排空的每一拍有停顿 |
| `CTRL_HALT` | 参考模型 | `idle_i` 早已为 1、很久才为 1；两种原因 |
| `CTRL_LONG_WAIT` | 参考模型 | 七位各自单独为 1；只有 `mem` 或 `vec` 为 1 |
| `CTRL_EVT_STALL` | 参考模型 | 每一位；core 暂停时有停顿 |
| `CTRL_EVT_RUN` | 断言 | 启动、暂停、停机 |
| `CTRL_EVT_PKT` | 参考模型 | 包在 E1 停顿多拍只产生一次脉冲；每一种事件；地址为 0x3FFE 和 0x4000 |
| `CTRL_STALL_OUT` | 断言 | 有停顿、没有停顿、没有运行 |
| `CTRL_EN_OUT` | 断言 | 写 0 和写 1 |
| `CTRL_CFG_LAT` | 参考模型 | 写之后立即读 |
| `CTRL_CFG_VAL` | 参考模型 | 每个寄存器的每个字段；暂停之后读出的一组值与参考模型的架构状态相同 |
| `CTRL_RST` | 参考模型 | 三种 `phase` 中各自 tile 复位 |
| `CTRL_CORE_RST` | 断言 | 软复位期间的每一拍 |
| `CTRL_COMB` | 综合检查 | 静态时序分析中只有列出的组合路径 |

## 9. 示例

### 9.1 `done` 之后停机

包 D 含有 `done`，P1 到 P5 是它之后的包，没有停顿，`idle_i` 一直为 1。

| 拍 | 0 | 1 | 2 | 3 | 4 | 5 | … | 15 | 16 | 17 |
|---|---|---|---|---|---|---|---|---|---|---|
| D 级的包 | D | P1 | P2 | P3 | P4 | P5 | | P5 | P5 | P5 |
| `iss` | 1 | 1 | 1 | 1 | 1 | 0 | | 0 | 0 | 0 |
| `drain` | 0 | 0 | 0 | 0 | 0 | 1 | | 1 | 1 | 1 |
| `step` | 1 | 1 | 1 | 1 | 1 | 1 | | 1 | 0 | 0 |
| `core_done_o` | 0 | 0 | 0 | 0 | 0 | 0 | | 0 | 0 | 1 |

### 9.2 在延迟槽中写 `lc`

B 是转移包，转移成立，S1 到 S5 是它的延迟槽，S1 写 `lc`。

| 拍 | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| E1 级的包 | B | S1 | S2 | S2 | S2 | S2 | S2 | S2 |
| `iss` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 1 |
| `fcmd_o` | — | `jump`，4 | `set_lc` | `flush`、`jump`，3 | — | — | — | — |
| D 级的包 | S1 | S2 | — | — | — | — | — | S3 |

第 1 拍 S1 离开 E1，第 2 拍起 `lc` 为新值。第 2 拍 E1 级是编号 2 的延迟槽，不满足 `CTRL_ZOL_KEEP`，所以第 3 拍命令前端从 S3 开始重新取指，还剩 3 个延迟槽。D 级一行只标出会发射的包。

### 9.3 改写 `lc` 而不重新取指

W 写 `lc`，P1 到 P4 是它之后的包，都不是延迟槽，`le` 在 P1 所在的块之后第 6 块，`FQ_DEPTH` 为 2。

| 拍 | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| E1 级的包 | W | P1 | P2 | P3 |
| `iss` | 1 | 1 | 1 | 1 |
| `fcmd_o` | — | `set_lc` | — | — |
| D 级的包 | P1 | P2 | P3 | P4 |

第 1 拍起 `lc` 为新值，同一拍按 `CTRL_ZOL_KEEP` 判断，P2 照常发射。
