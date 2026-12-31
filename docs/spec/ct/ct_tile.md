# `ct_tile`：Compute Tile

> 状态：已冻结 ｜ 架构文档：[CT 微架构 §1](../../arch/ct-uarch.md#1-顶层框图与模块划分)、[CT 外部接口](../../arch/ct-intf.md)

## 1. 功能概述

![ct_tile 框图](fig/ct_tile/ct-tile-block.png)

读图提示：左侧是处理器核，右侧是存储模块，下方是 stream switch。`ct_cfg` 把三个来源的寄存器访问分给各模块，`ct_evt` 收集各模块的事件。

`ct_tile` 是阵列中的一个 Compute Tile。它是集成模块，例化六个模块并按本文连线，自己没有逻辑。与相邻 tile 的连接有四类：

- **共享数据存储和锁**：本 core 可以访问南、西、北邻的数据存储和锁；东、北、南邻的 core 可以访问本 tile 的。
- **stream**：四个方向各若干条 32 位 stream。
- **cascade**：512 位，从北邻和西邻接收，送往南邻和东邻。
- **配置**：外部主设备经 `cfg_*` 访问本 tile 的全部寄存器和存储。

**不负责**：译码配置访问的列号和行号；广播事件和硬件 trace，本版没有对应的端口。

## 2. 接口

### 2.1 类型

<!-- gen:types -->

**`oxd_lock_op_e`** — 锁操作

| 名称 | 值 | 说明 |
| --- | --- | --- |
| `OXD_LOCK_REL` | `0` | release |
| `OXD_LOCK_ACQ` | `1` | acquire，按 `val` 的符号区分“相等”和“大于等于” |

**`oxd_lock_req_t`** — 锁请求，方向为请求方到锁模块

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `req` | `[17]` | 请求有效 |
| `id` | `[16:13]` | 模块内锁号 |
| `op`（`oxd_lock_op_e`） | `[12:11]` | 操作 |
| `val` | `[10:4]`（有符号） | acquire 的比较值，或 release 的增量 |
| `tag` | `[3:0]` | 事务标签，只用于断言和 trace |

**`oxd_axis32_t`** — 32 位 stream 的一个字，方向为发送方到接收方。`tready` 单独作为反方向的端口

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `tvalid` | `[33]` | 字有效 |
| `tlast` | `[32]` | 包的最后一个字 |
| `tdata` | `[31:0]` | 数据 |

**`oxd_dm_req_t`** — core 的一个访存通道到数据存储的请求。读写数据按 32 B 对齐的一行排列，`[127:0]` 对应地址位 `[4]` 为 0 的一半，`[255:128]` 对应为 1 的一半

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `req` | `[291]` | 请求有效 |
| `we` | `[290]` | 1 为写，0 为读 |
| `wide` | `[289]` | 1 为 256 位访问，占用两个 bank；0 为 128 位及以下 |
| `addr` | `[288:277]` | 存储模块内的地址 `[15:4]`，单位 16 B。`req` 和 `wide` 都为 1 时最低位为 0 |
| `wmask` | `[276:269]` | 每 32 位一个写使能 |
| `tag` | `[268:263]` | 事务标签：高 4 位为发射序号的低 4 位，低 2 位为通道号 |
| `wdata` | `[262:7]` | 写数据 |
| `commit` | `[6]` | 上一拍请求的提交位 |
| `ctag` | `[5:0]` | 上一拍请求的标签 |

**`oxd_dm_rsp_t`** — 数据存储对一个访存通道的应答

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `gnt` | `[269]` | 上一拍的请求获得授权 |
| `gtag` | `[268:263]` | 获得授权的请求的标签，随 `gnt` 有效 |
| `rvalid` | `[262]` | 读数据有效 |
| `rtag` | `[261:256]` | 读数据所属请求的标签，随 `rvalid` 有效 |
| `rdata` | `[255:0]` | 读数据，随 `rvalid` 有效。窄访问只有地址所在的一半有效 |

<!-- /gen -->

### 2.2 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `nbr_i` | 入 | `3b` | — | — | 南、西、北方向有邻居，第 0 位为南。静态输入 |
| `col_i` | 入 | `7b` | — | — | 本 tile 的列号。静态输入 |
| `row_i` | 入 | `5b` | — | — | 本 tile 的行号。静态输入 |
| `dm_s_req_o` | 出 | `oxd_dm_req_t` × `3` | 组合输出 | `0` | 本 core 对南邻数据存储的请求，依次为 lda、ldb、st 通道 |
| `dm_s_rsp_i` | 入 | `oxd_dm_rsp_t` × `3` | — | — | 南邻数据存储的应答 |
| `lk_s_req_o` | 出 | `oxd_lock_req_t` | 寄存器的组合 | `0` | 本 core 对南邻锁模块的请求 |
| `lk_s_gnt_i` | 入 | `1b` | — | — | 南邻锁模块的应答 |
| `dm_w_req_o` | 出 | `oxd_dm_req_t` × `3` | 组合输出 | `0` | 本 core 对西邻数据存储的请求，依次为 lda、ldb、st 通道 |
| `dm_w_rsp_i` | 入 | `oxd_dm_rsp_t` × `3` | — | — | 西邻数据存储的应答 |
| `lk_w_req_o` | 出 | `oxd_lock_req_t` | 寄存器的组合 | `0` | 本 core 对西邻锁模块的请求 |
| `lk_w_gnt_i` | 入 | `1b` | — | — | 西邻锁模块的应答 |
| `dm_n_req_o` | 出 | `oxd_dm_req_t` × `3` | 组合输出 | `0` | 本 core 对北邻数据存储的请求，依次为 lda、ldb、st 通道 |
| `dm_n_rsp_i` | 入 | `oxd_dm_rsp_t` × `3` | — | — | 北邻数据存储的应答 |
| `lk_n_req_o` | 出 | `oxd_lock_req_t` | 寄存器的组合 | `0` | 本 core 对北邻锁模块的请求 |
| `lk_n_gnt_i` | 入 | `1b` | — | — | 北邻锁模块的应答 |
| `dm_e_req_i` | 入 | `oxd_dm_req_t` × `3` | — | — | 东邻 core 对本 tile 数据存储的请求，依次为 lda、ldb、st 通道 |
| `dm_e_rsp_o` | 出 | `oxd_dm_rsp_t` × `3` | 寄存器的组合 | `0` | 对东邻 core 的应答 |
| `lk_e_req_i` | 入 | `oxd_lock_req_t` | — | — | 东邻 core 对本 tile 锁模块的请求 |
| `lk_e_gnt_o` | 出 | `1b` | 寄存器输出 | `0` | 对东邻 core 的锁应答 |
| `dm_n_req_i` | 入 | `oxd_dm_req_t` × `3` | — | — | 北邻 core 对本 tile 数据存储的请求，依次为 lda、ldb、st 通道 |
| `dm_n_rsp_o` | 出 | `oxd_dm_rsp_t` × `3` | 寄存器的组合 | `0` | 对北邻 core 的应答 |
| `lk_n_req_i` | 入 | `oxd_lock_req_t` | — | — | 北邻 core 对本 tile 锁模块的请求 |
| `lk_n_gnt_o` | 出 | `1b` | 寄存器输出 | `0` | 对北邻 core 的锁应答 |
| `dm_s_req_i` | 入 | `oxd_dm_req_t` × `3` | — | — | 南邻 core 对本 tile 数据存储的请求，依次为 lda、ldb、st 通道 |
| `dm_s_rsp_o` | 出 | `oxd_dm_rsp_t` × `3` | 寄存器的组合 | `0` | 对南邻 core 的应答 |
| `lk_s_req_i` | 入 | `oxd_lock_req_t` | — | — | 南邻 core 对本 tile 锁模块的请求 |
| `lk_s_gnt_o` | 出 | `1b` | 寄存器输出 | `0` | 对南邻 core 的锁应答 |
| `ss_s_i` | 入 | `oxd_axis32_t` × `6` | — | — | 来自南邻的 stream |
| `ss_s_ready_o` | 出 | `6b` | 寄存器的组合 | `0` | 可以接收南邻的字 |
| `ss_s_o` | 出 | `oxd_axis32_t` × `4` | 寄存器的组合 | `0` | 送往南邻的 stream |
| `ss_s_ready_i` | 入 | `4b` | — | — | 南邻可以接收 |
| `ss_w_i` | 入 | `oxd_axis32_t` × `4` | — | — | 来自西邻的 stream |
| `ss_w_ready_o` | 出 | `4b` | 寄存器的组合 | `0` | 可以接收西邻的字 |
| `ss_w_o` | 出 | `oxd_axis32_t` × `4` | 寄存器的组合 | `0` | 送往西邻的 stream |
| `ss_w_ready_i` | 入 | `4b` | — | — | 西邻可以接收 |
| `ss_n_i` | 入 | `oxd_axis32_t` × `4` | — | — | 来自北邻的 stream |
| `ss_n_ready_o` | 出 | `4b` | 寄存器的组合 | `0` | 可以接收北邻的字 |
| `ss_n_o` | 出 | `oxd_axis32_t` × `6` | 寄存器的组合 | `0` | 送往北邻的 stream |
| `ss_n_ready_i` | 入 | `6b` | — | — | 北邻可以接收 |
| `ss_e_i` | 入 | `oxd_axis32_t` × `4` | — | — | 来自东邻的 stream |
| `ss_e_ready_o` | 出 | `4b` | 寄存器的组合 | `0` | 可以接收东邻的字 |
| `ss_e_o` | 出 | `oxd_axis32_t` × `4` | 寄存器的组合 | `0` | 送往东邻的 stream |
| `ss_e_ready_i` | 入 | `4b` | — | — | 东邻可以接收 |
| `casc_n_valid_i` | 入 | `1b` | — | — | 来自北邻的 cascade 数据有效 |
| `casc_n_data_i` | 入 | `512b` | — | — | 来自北邻的 cascade 数据 |
| `casc_n_ready_o` | 出 | `1b` | 寄存器的组合 | `0` | 可以接收北邻的 cascade 数据 |
| `casc_w_valid_i` | 入 | `1b` | — | — | 来自西邻的 cascade 数据有效 |
| `casc_w_data_i` | 入 | `512b` | — | — | 来自西邻的 cascade 数据 |
| `casc_w_ready_o` | 出 | `1b` | 寄存器的组合 | `0` | 可以接收西邻的 cascade 数据 |
| `casc_s_valid_o` | 出 | `1b` | 寄存器的组合 | `0` | 送往南邻的 cascade 数据有效 |
| `casc_s_data_o` | 出 | `512b` | 寄存器的组合 | `0` | 送往南邻的 cascade 数据，随 `casc_s_valid_o` 有效 |
| `casc_s_ready_i` | 入 | `1b` | — | — | 南邻可以接收 |
| `casc_e_valid_o` | 出 | `1b` | 寄存器的组合 | `0` | 送往东邻的 cascade 数据有效 |
| `casc_e_data_o` | 出 | `512b` | 寄存器的组合 | `0` | 送往东邻的 cascade 数据，随 `casc_e_valid_o` 有效 |
| `casc_e_ready_i` | 入 | `1b` | — | — | 东邻可以接收 |
| `cfg_req_i` | 入 | `1b` | — | — | 配置访问请求 |
| `cfg_we_i` | 入 | `1b` | — | — | 1 为写，0 为读 |
| `cfg_addr_i` | 入 | `20b` | — | — | tile 内字节偏移 |
| `cfg_wdata_i` | 入 | `32b` | — | — | 写数据 |
| `cfg_ack_o` | 出 | `1b` | 寄存器输出 | `0` | 配置访问完成，单拍脉冲 |
| `cfg_rdata_o` | 出 | `32b` | 寄存器输出 | `0` | 读数据，与 `cfg_ack_o` 同拍 |
| `cfg_err_o` | 出 | `1b` | 寄存器输出 | `0` | 访问出错，与 `cfg_ack_o` 同拍。本版恒为 0 |
| `irq_o` | 出 | `1b` | 寄存器的组合 | `0` | 中断，电平 |
| `timer_o` | 出 | `64b` | 寄存器输出 | `0` | tile 定时器 |
| `evt_core_o` | 出 | `16b` | 寄存器输出 | `0` | core 事件 |
| `core_enable_o` | 出 | `1b` | 寄存器输出 | `0` | `CORE_CONTROL.enable` 的当前值 |
| `core_done_o` | 出 | `1b` | 寄存器输出 | `0` | core 执行 `done` 之后已经停止 |
| `core_error_halt_o` | 出 | `1b` | 寄存器输出 | `0` | core 因错误停止 |
| `core_stall_o` | 出 | `1b` | 寄存器输出 | `0` | 上一拍有停顿原因 |

<!-- /gen -->

配置口的地址映射见 [`CFGM_MAP`](ct_cfg.md#42-地址译码)。

相邻 tile 的端口这样对接，A 的北邻是 B：

| A 的端口 | B 的端口 |
|---|---|
| `dm_n_req_o`、`lk_n_req_o`、`ss_n_o` | `dm_s_req_i`、`lk_s_req_i`、`ss_s_i` |
| `dm_n_req_i`、`lk_n_req_i`、`ss_n_i` | `dm_s_req_o`、`lk_s_req_o`、`ss_s_o` |
| `casc_n_valid_i`、`casc_n_data_i` | `casc_s_valid_o`、`casc_s_data_o` |

应答和 `ready` 按相反方向对接。东邻的 `dm_w_req_o` 接本 tile 的 `dm_e_req_i`，西东方向的其他端口同理。

### 2.3 实例

<!-- gen:instances -->

| 实例 | 模块 | 参数 | 作用 |
| --- | --- | --- | --- |
| `u_core` | `ct_core` | — | 处理器核 |
| `u_mem` | `ct_mem` | — | 数据存储、锁和 DMA |
| `u_ss` | `noc_ss` | — | stream switch |
| `u_cp` | `noc_ctrl_pkt` | — | 控制包处理器 |
| `u_cfg` | `ct_cfg` | — | 配置访问的仲裁和译码 |
| `u_evt` | `ct_evt` | — | 事件、计数器、定时器和中断 |

<!-- /gen -->

### 2.4 连线

<!-- gen:connect -->

| 来源 | 去向 | 说明 |
| --- | --- | --- |
| `clk` | `*.clk` |  |
| `rst_n` | `*.rst_n` |  |
| `nbr_i` | `u_core.nbr_i` |  |
| `col_i` | `u_core.col_i`、`u_mem.col_i`、`u_cp.col_i` |  |
| `row_i` | `u_core.row_i`、`u_mem.row_i`、`u_cp.row_i` |  |
| `u_core.dm_req_o[2:0]` | `dm_s_req_o` |  |
| `dm_s_rsp_i` | `u_core.dm_rsp_i[2:0]` |  |
| `u_core.lk_req_o[0]` | `lk_s_req_o` |  |
| `lk_s_gnt_i` | `u_core.lk_gnt_i[0]` |  |
| `u_core.dm_req_o[5:3]` | `dm_w_req_o` |  |
| `dm_w_rsp_i` | `u_core.dm_rsp_i[5:3]` |  |
| `u_core.lk_req_o[1]` | `lk_w_req_o` |  |
| `lk_w_gnt_i` | `u_core.lk_gnt_i[1]` |  |
| `u_core.dm_req_o[8:6]` | `dm_n_req_o` |  |
| `dm_n_rsp_i` | `u_core.dm_rsp_i[8:6]` |  |
| `u_core.lk_req_o[2]` | `lk_n_req_o` |  |
| `lk_n_gnt_i` | `u_core.lk_gnt_i[2]` |  |
| `u_core.dm_req_o[11:9]` | `u_mem.dm_req_i[2:0]` |  |
| `u_mem.dm_rsp_o[2:0]` | `u_core.dm_rsp_i[11:9]` |  |
| `u_core.lk_req_o[3]` | `u_mem.lk_req_i[0]` |  |
| `u_mem.lk_gnt_o[0]` | `u_core.lk_gnt_i[3]` |  |
| `dm_e_req_i` | `u_mem.dm_req_i[5:3]` |  |
| `u_mem.dm_rsp_o[5:3]` | `dm_e_rsp_o` |  |
| `lk_e_req_i` | `u_mem.lk_req_i[1]` |  |
| `u_mem.lk_gnt_o[1]` | `lk_e_gnt_o` |  |
| `dm_n_req_i` | `u_mem.dm_req_i[8:6]` |  |
| `u_mem.dm_rsp_o[8:6]` | `dm_n_rsp_o` |  |
| `lk_n_req_i` | `u_mem.lk_req_i[2]` |  |
| `u_mem.lk_gnt_o[2]` | `lk_n_gnt_o` |  |
| `dm_s_req_i` | `u_mem.dm_req_i[11:9]` |  |
| `u_mem.dm_rsp_o[11:9]` | `dm_s_rsp_o` |  |
| `lk_s_req_i` | `u_mem.lk_req_i[3]` |  |
| `u_mem.lk_gnt_o[3]` | `lk_s_gnt_o` |  |
| `ss_s_i` | `u_ss.south_i` |  |
| `u_ss.south_ready_o` | `ss_s_ready_o` |  |
| `u_ss.south_o` | `ss_s_o` |  |
| `ss_s_ready_i` | `u_ss.south_ready_i` |  |
| `ss_w_i` | `u_ss.west_i` |  |
| `u_ss.west_ready_o` | `ss_w_ready_o` |  |
| `u_ss.west_o` | `ss_w_o` |  |
| `ss_w_ready_i` | `u_ss.west_ready_i` |  |
| `ss_n_i` | `u_ss.north_i` |  |
| `u_ss.north_ready_o` | `ss_n_ready_o` |  |
| `u_ss.north_o` | `ss_n_o` |  |
| `ss_n_ready_i` | `u_ss.north_ready_i` |  |
| `ss_e_i` | `u_ss.east_i` |  |
| `u_ss.east_ready_o` | `ss_e_ready_o` |  |
| `u_ss.east_o` | `ss_e_o` |  |
| `ss_e_ready_i` | `u_ss.east_ready_i` |  |
| `u_ss.core_o` | `u_core.ss_i` |  |
| `u_core.ss_ready_o` | `u_ss.core_ready_i` |  |
| `u_core.ms_o` | `u_ss.core_i` |  |
| `u_ss.core_ready_o` | `u_core.ms_ready_i` |  |
| `u_ss.dma_o` | `u_mem.s2mm_i` |  |
| `u_mem.s2mm_ready_o` | `u_ss.dma_ready_i` |  |
| `u_mem.mm2s_o` | `u_ss.dma_i` |  |
| `u_ss.dma_ready_o` | `u_mem.mm2s_ready_i` |  |
| `u_ss.ctrl_o` | `u_cp.in_i` |  |
| `u_cp.in_ready_o` | `u_ss.ctrl_ready_i` |  |
| `u_cp.out_o` | `u_ss.ctrl_i` |  |
| `u_ss.ctrl_ready_o` | `u_cp.out_ready_i` |  |
| `u_mem.tok_o` | `u_cp.tok_i` |  |
| `u_cp.tok_ready_o` | `u_mem.tok_ready_i` |  |
| `0` | `u_ss.trace_i` | 硬件 trace 不实现 |
| `casc_n_valid_i` | `u_core.casc_n_valid_i` |  |
| `casc_n_data_i` | `u_core.casc_n_data_i` |  |
| `u_core.casc_n_ready_o` | `casc_n_ready_o` |  |
| `casc_w_valid_i` | `u_core.casc_w_valid_i` |  |
| `casc_w_data_i` | `u_core.casc_w_data_i` |  |
| `u_core.casc_w_ready_o` | `casc_w_ready_o` |  |
| `u_core.casc_s_valid_o` | `casc_s_valid_o` |  |
| `u_core.casc_s_data_o` | `casc_s_data_o` |  |
| `casc_s_ready_i` | `u_core.casc_s_ready_i` |  |
| `u_core.casc_e_valid_o` | `casc_e_valid_o` |  |
| `u_core.casc_e_data_o` | `casc_e_data_o` |  |
| `casc_e_ready_i` | `u_core.casc_e_ready_i` |  |
| `cfg_req_i` | `u_cfg.cfg_req_i` |  |
| `cfg_we_i` | `u_cfg.cfg_we_i` |  |
| `cfg_addr_i` | `u_cfg.cfg_addr_i` |  |
| `cfg_wdata_i` | `u_cfg.cfg_wdata_i` |  |
| `u_cfg.cfg_ack_o` | `cfg_ack_o` |  |
| `u_cfg.cfg_rdata_o` | `cfg_rdata_o` |  |
| `u_cfg.cfg_err_o` | `cfg_err_o` |  |
| `u_cp.acc_req_o` | `u_cfg.cp_req_i` |  |
| `u_cp.acc_we_o` | `u_cfg.cp_we_i` |  |
| `u_cp.acc_addr_o` | `u_cfg.cp_addr_i` |  |
| `u_cp.acc_wdata_o` | `u_cfg.cp_wdata_i` |  |
| `u_cfg.cp_ack_o` | `u_cp.acc_ack_i` |  |
| `u_cfg.cp_rdata_o` | `u_cp.acc_rdata_i` |  |
| `u_cfg.cp_err_o` | `u_cp.acc_err_i` |  |
| `u_core.bus_req_o` | `u_cfg.bus_req_i` |  |
| `u_core.bus_we_o` | `u_cfg.bus_we_i` |  |
| `u_core.bus_addr_o` | `u_cfg.bus_addr_i` |  |
| `u_core.bus_wdata_o` | `u_cfg.bus_wdata_i` |  |
| `u_cfg.bus_ack_o` | `u_core.bus_ack_i` |  |
| `u_cfg.bus_rdata_o` | `u_core.bus_rdata_i` |  |
| `u_cfg.t_we_o` | `u_core.cfg_we_i`、`u_mem.cfg_we_i`、`u_ss.cfg_we_i`、`u_cp.cfg_we_i`、`u_evt.cfg_we_i` |  |
| `u_cfg.t_addr_o` | `u_core.cfg_addr_i`、`u_mem.cfg_addr_i`、`u_ss.cfg_addr_i`、`u_cp.cfg_addr_i`、`u_evt.cfg_addr_i` |  |
| `u_cfg.t_wdata_o` | `u_core.cfg_wdata_i`、`u_mem.cfg_wdata_i`、`u_ss.cfg_wdata_i`、`u_cp.cfg_wdata_i`、`u_evt.cfg_wdata_i` |  |
| `u_cfg.t_req_o[3:0]` | `u_mem.cfg_req_i` |  |
| `u_mem.cfg_ack_o` | `u_cfg.t_ack_i[3:0]` |  |
| `u_mem.cfg_rdata_o` | `u_cfg.t_rdata_i[3:0]` |  |
| `u_cfg.t_req_o[6:4]` | `u_core.cfg_req_i` |  |
| `u_core.cfg_ack_o` | `u_cfg.t_ack_i[6:4]` |  |
| `u_core.cfg_rdata_o` | `u_cfg.t_rdata_i[6:4]` |  |
| `u_cfg.t_req_o[10:7]` | `u_evt.cfg_req_i` |  |
| `u_evt.cfg_ack_o` | `u_cfg.t_ack_i[10:7]` |  |
| `u_evt.cfg_rdata_o` | `u_cfg.t_rdata_i[10:7]` |  |
| `u_cfg.t_req_o[11]` | `u_ss.cfg_req_i` |  |
| `u_ss.cfg_ack_o` | `u_cfg.t_ack_i[11]` |  |
| `u_ss.cfg_rdata_o` | `u_cfg.t_rdata_i[11]` |  |
| `u_cfg.t_req_o[12]` | `u_cp.cfg_req_i` |  |
| `u_cp.cfg_ack_o` | `u_cfg.t_ack_i[12]` |  |
| `u_cp.cfg_rdata_o` | `u_cfg.t_rdata_i[12]` |  |
| `u_core.cevt_o` | `u_evt.cevt_i` |  |
| `u_core.evt_oor_o` | `u_evt.evt_oor_i` |  |
| `u_core.evt_unavail_o` | `u_evt.evt_unavail_i` |  |
| `u_core.evt_lock_unavail_o` | `u_evt.evt_lock_unavail_i` |  |
| `u_core.core_done_o` | `u_evt.core_done_i`、`core_done_o` |  |
| `u_core.core_error_halt_o` | `u_evt.core_error_halt_i`、`core_error_halt_o` |  |
| `u_core.core_enable_o` | `core_enable_o` |  |
| `u_core.core_stall_o` | `core_stall_o` |  |
| `u_ss.evt_o` | `u_evt.pevt_i` |  |
| `u_cp.par_evt_o` | `u_evt.par_evt_i` |  |
| `u_cp.err_evt_o` | `u_evt.err_evt_i` |  |
| `u_cp.err_o` | `u_evt.cpkt_err_i` |  |
| `u_mem.dma_evt_o` | `u_evt.dma_evt_i` |  |
| `u_mem.dma_err_o` | `u_evt.dma_err_i` |  |
| `u_mem.conf_o` | `u_evt.conf_i` |  |
| `u_mem.lk_err_o` | `u_evt.lk_err_i` |  |
| `u_evt.timer_o` | `u_core.cntr_i`、`timer_o` |  |
| `u_evt.evt_core_o` | `evt_core_o` |  |
| `u_evt.irq_o` | `irq_o` |  |

<!-- /gen -->

<!-- gen:open -->

| 端口 | 原因 |
| --- | --- |
| `u_ss.trace_ready_o` | 硬件 trace 不实现 |

<!-- /gen -->

## 3. 环境假设

配置口遵守 [`CFG_ENV_HOLD`](../conventions.md#模块配置口)，不受 `CFG_ENV_ADDR` 限制，地址可以是任意值：低 2 位不参与译码，转发给目标时换成 0；没有目标的地址按 [`CFGM_NONE`](ct_cfg.md#4-行为) 应答。§8 的 `CFG_ENV_ADDR` 在本模块上只表示要覆盖每个目标的首尾地址，不限制激励。改变 cascade 方向的写遵守 [`CASC_ENV_DIR`](ct_casc_if.md#3-环境假设)。全部 stream 和 cascade 输入遵守 [`HS_HOLD` 和 `HS_NO_WAIT`](../conventions.md#validready-握手)。

- **`TILE_ENV_RST`**：`rst_n` 每次至少保持 4 拍为 0。通过共享存储、锁、stream 或 cascade 有往来的 tile 一起复位：各自可以在不同的拍开始和结束，但至少有连续 4 拍全部处于复位；从第一个结束复位，到最后一个结束复位，它们之间没有往来。先开始复位的 tile 在首个复位拍按各接口的复位规则中止未完成的事务，本拍到期的授权、应答和返回仍照常给出。从下一拍起，它因复位撤销请求、不再保持 `valid` 和数据，或不再给出已中止事务的应答和返回，都不算违反另一方的环境假设。
- **`TILE_ENV_STATIC`**：`nbr_i`、`col_i`、`row_i` 从第一个复位拍的下一拍起，只在上一拍的 `rst_n` 为 0 时可以改变。
- **`TILE_ENV_EDGE`**：没有邻居的方向，全部输入恒为 0。`nbr_i` 只表示南、西、北三个方向，因为 core 的存储和锁请求只发往这三个方向的邻居。东面没有邻居时，东面的存储请求、锁请求、stream 和 cascade 输入同样恒为 0。
- **`TILE_ENV_DM`**：发给邻居的请求，应答遵守 [`LSU_ENV_GNT` 和 `LSU_ENV_RD`](ct_lsu.md#3-环境假设) 以及 [`ct_lock`](ct_lock.md) 的应答规则；来自邻居的请求遵守 [`MEM_ENV_CORE`](ct_mem.md#3-环境假设)。对接的一方也是 `ct_tile` 时自然成立。

## 4. 行为

§2.3 的实例按 §2.4 的连线组成 `ct_tile`，除此之外没有逻辑。

### 4.1 从复位到运行

软件按下面的次序启动一个 tile，每一步都是寄存器或存储访问：

1. 复位结束。core 停止，锁为 0，DMA 空闲，stream switch 的端口都没有使能。
2. 需要时写两个 `MEMORY_CONTROL`，把程序存储和数据存储清零，读到 0 表示完成。
3. 写程序存储和数据存储，装入程序和初值。
4. 写锁的初值、BD、stream switch 的端口配置和匹配槽。端口配置写入后立即生效，包交换的 slave 口会丢弃没有去处的包，所以先写 master 口和匹配槽，最后使能 slave 口。
5. 写 `CORE_CONTROL`，先清除 `reset`，再置 `enable`；写任务队列启动 DMA。
6. 等待令牌、中断，或轮询 `CORE_STATUS`。

### 4.2 推论

下面的性质由各子模块的规则推出，在整个模块上检查：

- **`TILE_RUN`**：编译器生成的程序和配置，在按编译器的布局连接的一组 tile 上运行，存储中的结果与指令集参考模型相同。程序和配置本身会互相等待的不在此列，例如 core 停在 `acq` 上，而要释放这把锁的 DMA 还在等同一个 core 发出剩下的数据。这时 core 一直停住，配置访问仍按 `TILE_CFG_FREE` 完成。
- **`TILE_CFG_SAME`**：同一次访问从三个来源中的任何一个发起，结果和副作用都相同。由 `CFGM_MAP` 和 `CFGM_ATOMIC` 推出。
- **`TILE_CFG_FREE`**：core 停在锁、stream、cascade 或处理器总线未使能上时，外部的配置访问照常完成。由 `CFGM_FAIR`、`DMARB_CFG_BOUND` 和 [`ct_pbus`](ct_pbus.md) 推出：处理器总线没有使能时，不发出请求。
- **`TILE_LOOP_FREE`**：一个 tile 内部，以及任意排列的几个 tile 之间，没有组合环。

## 5. 复位与异常

`rst_n` 复位整个 tile，两种存储的内容不变。复位的下一拍，全部 `valid`、`ready`、请求和应答输出为 0，`irq_o` 为 0。

只复位有往来的一部分 tile，会使没有复位的 tile 留下没有结尾的数据，或者一直等待不会返回的应答，所以同一个分区的 tile 按 `TILE_ENV_RST` 一起复位。复位开始得较晚的 tile，在自己开始复位之前可能已经看到对方撤销了请求或应答，这段时间它的输出和状态未定义。

## 6. 时序

| 路径 | 拍数 | 说明 |
|---|---|---|
| 外部写寄存器到应答 | 最少 3 拍 | `CFGM_REQ`、`CFGM_DONE` |
| 本 core 的 stream 写到相邻 tile 的 core 可以读 | 最少 7 拍，电路交换 | 本 tile 4 拍，邻居 3 拍 |
| 访问邻居的数据存储 | 与访问本地相同 | `DMARB_GNT`、`DMARB_RD` |

- **`TILE_COMB`**：从输入端口到输出端口，允许的组合路径只有下表列出的。

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `dm_s_req_o`、`dm_w_req_o`、`dm_n_req_o` 的 `req`、`we`、`wide`、`addr`、`wmask`、`wdata`、`tag` | `dm_s_rsp_i.gnt`、`dm_s_rsp_i.gtag`、`dm_w_rsp_i.gnt`、`dm_w_rsp_i.gtag`、`dm_n_rsp_i.gnt`、`dm_n_rsp_i.gtag` |

<!-- /gen -->

## 7. 未定义行为

- 两种存储的内容在上电之后未定义，直到被写入或清零。
- 违反 §3 的环境假设时，从下一拍起到下一次符合 `TILE_ENV_RST` 的复位为止，全部输出和状态未定义。
- 上电之后，到第一次符合 `TILE_ENV_RST` 的复位为止，全部输出未定义。

## 8. 验证对应表

共同约定中的 [`CFG_` 规则](../conventions.md#模块配置口)也在本模块上检查。 共同约定中的 [`HS_` 规则](../conventions.md#validready-握手)也在本模块上检查。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `TILE_ENV_RST` | 激励约束 | 恰好 4 拍、更多拍；两个相邻 tile 在不同的拍开始和结束复位 |
| `TILE_ENV_STATIC` | 激励约束 | `nbr_i` 的 8 种取值 |
| `TILE_ENV_EDGE` | 激励约束 | 四个方向各缺一次 |
| `TILE_ENV_DM` | 激励约束 | 邻居为 `ct_tile`、为随机延迟的模型 |
| `TILE_RUN` | 参考模型 | 单个 tile、两个相邻 tile 用共享存储、stream、cascade 各通信一次；编译器生成的例子 |
| `TILE_CFG_SAME` | 定向测试 | 每个目标模块的一个寄存器，从三个来源各读写一次 |
| `TILE_CFG_FREE` | 定向测试 | core 停在每一种原因上时，读写寄存器和数据存储 |
| `TILE_LOOP_FREE` | 综合检查 | 2 × 2 个 tile 互相连接后综合，没有报告组合环 |
| `TILE_COMB` | 综合检查 | 静态时序分析中只有列出的组合路径 |
