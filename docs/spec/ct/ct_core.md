# `ct_core`：处理器核

> 状态：已冻结 ｜ 架构文档：[CT 微架构 §1、§2](../../arch/ct-uarch.md)

## 1. 功能概述

![ct_core 框图](fig/ct_core/ct-core-block.png)

读图提示：从左到右是取指、译码、寄存器堆和执行单元，下方一排是对外接口单元。`ct_ctrl` 在上方，向全部单元广播推进信号，并收集停顿和空闲；这两类连线到达每个单元，图中没有逐条画出。没有画出的还有：标量寄存器堆与接口单元、向量单元之间的读写口，`ct_agu` 送给 `ct_lsu`、`ct_dcmp` 和 `ct_pbus` 的地址，`ct_dcmp` 取消访存的信号，`ct_csr` 送给各单元的控制位和收回的标志。全部连线见 §2.5。

`ct_core` 是 Compute Tile 的处理器核，执行 [aie2-isa-spec](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/README.md) 规定的指令。它是集成模块：只例化下面列出的模块并按本文连线，自己只有 §2.4 列出的内部逻辑。各单元的行为由各自的 spec 规定，一起推进的方式由[流水线约定](pipeline.md)规定。

`ct_core` 包含程序存储宏，不包含数据存储和锁，它们在 `ct_mem` 中。

## 2. 接口

### 2.1 参数

<!-- gen:parameters -->

| 参数 | 类型 | 默认值 | 支持的值 | 说明 |
| --- | --- | --- | --- | --- |
| `TIER2` | `int` | `1` | `0`、`1` | 1 表示实现 tier2 指令 |
| `FQ_DEPTH` | `int` | `2` | `2`、`3` | 取指队列的容量，单位为 16 B 块 |
| `LOCK_Q_DEPTH` | `int` | `8` | `7`、`8` | 锁事务队列的深度 |

<!-- /gen -->

`TIER2` 为 0 时，只支持 `FQ_DEPTH` 为 2、`LOCK_Q_DEPTH` 为 8。`TIER2` 为 1 时，这两个参数各自可以取表中的任何值。

### 2.2 类型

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
| `nbr_i` | 入 | `3b` | — | — | 南、西、北方向有邻居，第 0 位为南。静态输入 |
| `col_i` | 入 | `7b` | — | — | `CORE_ID` 中的列号。静态输入 |
| `row_i` | 入 | `5b` | — | — | `CORE_ID` 中的行号。静态输入 |
| `cntr_i` | 入 | `64b` | — | — | tile 定时器 |
| `dm_req_o` | 出 | `oxd_dm_req_t` × `12` | 组合输出 | `0` | 访存请求，第 3d + c 个为方向 d 的通道 c。方向依次为南、西、北、本地，通道依次为 lda、ldb、st |
| `dm_rsp_i` | 入 | `oxd_dm_rsp_t` × `12` | — | — | 访存应答，编号同上 |
| `lk_req_o` | 出 | `oxd_lock_req_t` × `4` | 寄存器的组合 | `0` | 锁请求，依次发往南、西、北、本地的锁模块 |
| `lk_gnt_i` | 入 | `4b` | — | — | 锁应答，次序同上 |
| `ss_i` | 入 | `oxd_axis32_t` | — | — | 来自 stream switch 的字 |
| `ss_ready_o` | 出 | `1b` | 寄存器的组合 | `0` | 本拍取走 `ss_i` 的字 |
| `ms_o` | 出 | `oxd_axis32_t` | 组合输出 | `0` | 送往 stream switch 的字 |
| `ms_ready_i` | 入 | `1b` | — | — | stream switch 可以接收 |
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
| `bus_req_o` | 出 | `1b` | 寄存器的组合 | `0` | 处理器总线的访问请求，保持到应答 |
| `bus_we_o` | 出 | `1b` | 寄存器的组合 | `0` | 1 为写，0 为读，随 `bus_req_o` 有效 |
| `bus_addr_o` | 出 | `20b` | 寄存器的组合 | `0` | tile 内字节偏移，随 `bus_req_o` 有效 |
| `bus_wdata_o` | 出 | `32b` | 寄存器的组合 | `0` | 写数据，随 `bus_req_o` 有效 |
| `bus_ack_i` | 入 | `1b` | — | — | 访问完成，单拍脉冲 |
| `bus_rdata_i` | 入 | `32b` | — | — | 读数据，与 `bus_ack_i` 同拍 |
| `cfg_req_i` | 入 | `3b` | — | — | 配置访问请求，依次给 `ct_pm`、`ct_ctrl`、`ct_casc_if` |
| `cfg_we_i` | 入 | `1b` | — | — | 1 为写，0 为读 |
| `cfg_addr_i` | 入 | `20b` | — | — | tile 内字节偏移 |
| `cfg_wdata_i` | 入 | `32b` | — | — | 写数据 |
| `cfg_ack_o` | 出 | `3b` | 寄存器输出 | `0` | 配置访问完成，次序同 `cfg_req_i` |
| `cfg_rdata_o` | 出 | `32b` × `3` | 寄存器输出 | `0` | 读数据，次序同 `cfg_req_i` |
| `cevt_o` | 出 | `ct_cevt_t` | 寄存器输出 | `0` | 送给事件块的信号 |
| `evt_oor_o` | 出 | `1b` | 寄存器输出 | `0` | 访问了低窗口，单拍脉冲 |
| `evt_unavail_o` | 出 | `1b` | 寄存器输出 | `0` | 访问了不存在的数据存储，单拍脉冲 |
| `evt_lock_unavail_o` | 出 | `1b` | 寄存器输出 | `0` | 访问了不存在的锁模块，单拍脉冲 |
| `core_enable_o` | 出 | `1b` | 寄存器输出 | `0` | `CORE_CONTROL.enable` 的当前值 |
| `core_done_o` | 出 | `1b` | 寄存器输出 | `0` | core 执行 `done` 之后已经停止 |
| `core_error_halt_o` | 出 | `1b` | 寄存器输出 | `0` | core 因错误停止 |
| `core_stall_o` | 出 | `1b` | 寄存器输出 | `0` | 上一拍有停顿原因 |

<!-- /gen -->

配置口共三个，地址范围见 [`ct_pm`](ct_pm.md)、[`ct_ctrl`](ct_ctrl.md) 和 [`ct_casc_if`](ct_casc_if.md)。三者共用地址、写数据和读写选择。

### 2.4 实例和内部信号

<!-- gen:instances -->

| 实例 | 模块 | 参数 | 作用 |
| --- | --- | --- | --- |
| `u_ifetch` | `ct_ifetch` | — | 取指，内部例化 `ct_align` |
| `u_pm` | `ct_pm` | — | 程序存储的仲裁和清零 |
| `u_pm_ram` | `oxd_sram` | `DEPTH=1024`、`ADDR_W=10` | 程序存储宏 |
| `u_decode` | `ct_decode` | — | 译码 |
| `u_ctrl` | `ct_ctrl` | — | 推进、转移、循环、停机、复位和 core 寄存器 |
| `u_rfs` | `ct_rf_scalar` | — | 标量寄存器堆 |
| `u_alu` | `ct_alu` | — | `alu` 槽标量运算 |
| `u_mov` | `ct_mov` | — | 标量搬运 |
| `u_agu` × 3 | `ct_agu` | — | 地址生成，依次为 AGU-A、AGU-B、AGU-S |
| `u_lsu` | `ct_lsu` | — | 访存 |
| `u_lockq` | `ct_lockq` | — | 锁事务队列 |
| `u_strm` | `ct_stream_if` | — | 流读和流写 |
| `u_casc` | `ct_casc_if` | — | cascade 读和写 |
| `u_csr` | `ct_csr` | — | 控制、状态寄存器 |
| `u_pbus` | `ct_pbus` | — | 处理器总线访问 |
| `u_rfv` | `ct_rf_vec` | — | 向量寄存器堆和 `vmov` |
| `u_vmv` | `ct_vmv` | — | `mv` 槽向量运算（tier2） |
| `u_vmac` | `ct_vmac` | — | `vec` 槽矩阵运算（tier2） |
| `u_vcvt` | `ct_vcvt` | — | `lda`、`st` 槽的格式转换（tier2） |
| `u_dcmp` | `ct_dcmp` | — | `ldb` 槽的解包和解压（tier2） |

<!-- /gen -->

<!-- gen:nets -->

| 信号 | 位宽 | 取自 | 逻辑 |
| --- | --- | --- | --- |
| `core_rst_n` | `1b` | `rst_n`、`u_ctrl.core_rst_n_o` | 两者的与 |

<!-- /gen -->

### 2.5 连线

<!-- gen:connect -->

| 来源 | 去向 | 说明 |
| --- | --- | --- |
| `clk` | `*.clk` |  |
| `rst_n` | `u_pm.rst_n`、`u_ctrl.rst_n`、`u_strm.tile_rst_n`、`u_casc.tile_rst_n` | tile 复位 |
| `core_rst_n` | `u_ifetch.rst_n`、`u_rfs.rst_n`、`u_alu.rst_n`、`u_mov.rst_n`、`u_agu[0].rst_n`、`u_agu[1].rst_n`、`u_agu[2].rst_n`、`u_lsu.rst_n`、`u_lockq.rst_n`、`u_strm.rst_n`、`u_casc.rst_n`、`u_csr.rst_n`、`u_pbus.rst_n`、`u_rfv.rst_n`、`u_vmv.rst_n`、`u_vmac.rst_n`、`u_vcvt.rst_n`、`u_dcmp.rst_n` | core 复位 |
| `u_ctrl.pipe_o` | `*.pipe_i` |  |
| `u_ctrl.pipe_o.iss` | `u_ifetch.iss_i` |  |
| `u_ctrl.quiesce_o` | `*.quiesce_i` |  |
| `nbr_i` | `u_lsu.nbr_i`、`u_lockq.nbr_i` |  |
| `u_ctrl.fcmd_o` | `u_ifetch.fcmd_i` |  |
| `u_ctrl.zol_o.ls` | `u_ifetch.ls_i` |  |
| `u_ctrl.zol_o.le` | `u_ifetch.le_i` |  |
| `u_ctrl.zol_o` | `u_mov.zol_i` |  |
| `u_ifetch.pm_req_o` | `u_pm.pm_req_i` |  |
| `u_ifetch.pm_addr_o` | `u_pm.pm_addr_i` |  |
| `u_pm.pm_rdy_o` | `u_ifetch.pm_rdy_i` |  |
| `u_pm.pm_rvalid_o` | `u_ifetch.pm_rvalid_i` |  |
| `u_pm.pm_rdata_o` | `u_ifetch.pm_rdata_i` |  |
| `u_pm.sram_ce_o` | `u_pm_ram.ce_i` |  |
| `u_pm.sram_we_o` | `u_pm_ram.we_i` |  |
| `u_pm.sram_addr_o` | `u_pm_ram.addr_i` |  |
| `u_pm.sram_wmask_o` | `u_pm_ram.wmask_i` |  |
| `u_pm.sram_wdata_o` | `u_pm_ram.wdata_i` |  |
| `u_pm_ram.rdata_o` | `u_pm.sram_rdata_i` |  |
| `u_ifetch.d_pkt_o` | `u_ctrl.d_pkt_i` |  |
| `u_ifetch.d_pkt_o.bits` | `u_decode.pkt_i` |  |
| `u_ifetch.link_valid_o` | `u_ctrl.link_valid_i` |  |
| `u_ifetch.link_pc_o` | `u_ctrl.link_pc_i` |  |
| `u_decode.rd_o` | `u_rfs.rd_i` |  |
| `u_decode.agrd_o` | `u_rfs.agrd_i` |  |
| `u_decode.agu_o[0]` | `u_agu[0].ctl_i` |  |
| `u_decode.agu_o[1]` | `u_agu[1].ctl_i` |  |
| `u_decode.agu_o[2]` | `u_agu[2].ctl_i` |  |
| `u_decode.alu_o` | `u_alu.ctl_i` |  |
| `u_decode.mov_o` | `u_mov.ctl_i` |  |
| `u_decode.mova_o` | `u_mov.mova_i` |  |
| `u_decode.br_o` | `u_ctrl.br_i` |  |
| `u_decode.sys_o` | `u_ctrl.sys_i` |  |
| `u_decode.iev_o` | `u_ctrl.iev_i` |  |
| `u_decode.lk_o` | `u_lockq.ctl_i` |  |
| `u_decode.ss_o` | `u_strm.ss_ctl_i` |  |
| `u_decode.ms_o` | `u_strm.ms_ctl_i` |  |
| `u_decode.tm_o` | `u_pbus.ctl_i` |  |
| `u_decode.ls_o` | `u_lsu.ctl_i` |  |
| `u_decode.scd_o` | `u_casc.scd_i` |  |
| `u_decode.mcd_o` | `u_casc.mcd_i` |  |
| `u_decode.vmov_o` | `u_rfv.vmov_i` |  |
| `u_decode.vrd_o` | `u_rfv.rd_i` |  |
| `u_decode.t2_o` | `*.t2_i` |  |
| `u_rfs.op_o` | `u_vmv.sop_i` |  |
| `u_rfs.op_o.a` | `u_alu.a_i`、`u_ctrl.a_i` |  |
| `u_rfs.op_o.a[5:0]` | `u_lockq.a_i` | 寄存器锁号 |
| `u_rfs.op_o.b` | `u_alu.b_i` |  |
| `u_rfs.op_o.b[6:0]` | `u_lockq.b_i` | 比较值或增量 |
| `u_rfs.op_o.r26[0]` | `u_lockq.r26_i` |  |
| `u_rfs.op_o.r27` | `u_alu.r27_i` |  |
| `u_rfs.op_o.r28[0]` | `u_strm.r28_i` |  |
| `u_rfs.op_o.r31` | `u_alu.r31_i` |  |
| `u_rfs.op_o.mv` | `u_mov.src_i` |  |
| `u_rfs.op_o.st` | `u_lsu.st_i`、`u_strm.st_i`、`u_pbus.data_i` |  |
| `u_rfs.op_o.cm` | `u_strm.cm_i` |  |
| `u_rfs.op_o.sb` | `u_lsu.sb_i` |  |
| `u_rfs.op_o.bp` | `u_ctrl.bp_i` |  |
| `u_rfs.op_o.lr` | `u_ctrl.lr_i` |  |
| `u_rfs.op_o.vc` | `u_vmac.conf_i` |  |
| `u_rfs.op_o.s1s` | `u_vcvt.s1_i` |  |
| `u_rfs.op_o.s7` | `u_vcvt.s7_i` |  |
| `u_rfs.op_o.dp` | `u_dcmp.dp_i` |  |
| `u_rfs.agop_o[0]` | `u_agu[0].op_i` |  |
| `u_rfs.agop_o[1]` | `u_agu[1].op_i` |  |
| `u_rfs.agop_o[2]` | `u_agu[2].op_i` |  |
| `u_rfs.agop_o[0].sp` | `u_ctrl.sp_i` |  |
| `u_agu[0].addr_o` | `u_lsu.addr_i[0]`、`u_pbus.addr_a_i` |  |
| `u_agu[1].addr_o` | `u_lsu.addr_i[1]`、`u_dcmp.addr_i` |  |
| `u_agu[2].addr_o` | `u_lsu.addr_i[2]`、`u_pbus.addr_s_i` |  |
| `u_dcmp.skip_o` | `u_agu[1].skip_i`、`u_lsu.skip_b_i` | 取消压缩、稀疏加载的访存和指针更新 |
| `0` | `u_agu[0].skip_i`、`u_agu[2].skip_i` |  |
| `u_alu.wr_o` | `u_rfs.wr_i[0]`、`u_csr.wr_i[0]`、`u_ctrl.wr_i[0]` |  |
| `u_alu.wr31_o` | `u_rfs.wr_i[1]` |  |
| `u_alu.mul_o` | `u_rfs.wr_i[2]` |  |
| `u_mov.mova_o` | `u_rfs.wr_i[3]`、`u_ctrl.wr_i[1]` |  |
| `u_lsu.swr_o` | `u_rfs.wr_i[4]` |  |
| `u_strm.wr_o` | `u_rfs.wr_i[5]` |  |
| `u_pbus.wr_o` | `u_rfs.wr_i[6]` |  |
| `u_mov.wr_o` | `u_rfs.wr_i[7]`、`u_csr.wr_i[1]`、`u_ctrl.wr_i[2]` |  |
| `u_mov.wrh_o` | `u_rfs.wr_i[8]` |  |
| `u_ctrl.lr_wr_o` | `u_rfs.wr_i[9]` |  |
| `u_dcmp.dp_wr_o` | `u_rfs.wr_i[10]` |  |
| `u_agu[0].wr_o` | `u_rfs.agwr_i[0]` |  |
| `u_agu[1].wr_o` | `u_rfs.agwr_i[1]` |  |
| `u_agu[2].wr_o` | `u_rfs.agwr_i[2]` |  |
| `u_vmv.swr_o` | `u_mov.vx_i` |  |
| `u_csr.cr_o` | `*.cr_i` |  |
| `u_csr.sr_o` | `*.sr_i` |  |
| `u_csr.sr_o.carry` | `u_alu.carry_i` |  |
| `u_csr.cr_o.scd_en` | `u_casc.scd_en_i` |  |
| `u_csr.cr_o.mcd_en` | `u_casc.mcd_en_i` |  |
| `u_csr.cr_o.unpack_sign` | `u_dcmp.unpack_sign_i` |  |
| `u_alu.carry_o` | `u_csr.carry_i` |  |
| `u_strm.ms0_o` | `u_csr.ms0_i` |  |
| `u_strm.ss0_o` | `u_csr.ss0_i` |  |
| `u_vmv.flag_o` | `u_csr.flag_i[0]` |  |
| `u_vmac.flag_o` | `u_csr.flag_i[1]` |  |
| `u_vcvt.flag_o` | `u_csr.flag_i[2]` |  |
| `u_dcmp.flag_o` | `u_csr.flag_i[3]` |  |
| `row_i` | `u_mov.core_id_i[4:0]`、`u_strm.core_id_i[4:0]` |  |
| `0` | `u_mov.core_id_i[15:5]`、`u_strm.core_id_i[15:5]` |  |
| `col_i` | `u_mov.core_id_i[22:16]`、`u_strm.core_id_i[22:16]` |  |
| `0` | `u_mov.core_id_i[31:23]`、`u_strm.core_id_i[31:23]` |  |
| `cntr_i` | `u_mov.cntr_i` |  |
| `u_rfv.op_o` | `u_vmv.op_i`、`u_vmac.op_i`、`u_vcvt.op_i` |  |
| `u_rfv.op_o.rs[255:0]` | `u_lsu.vs_i` |  |
| `u_rfv.r4_o` | `u_lsu.v4_i` |  |
| `u_rfv.op_o.rs[511:0]` | `u_casc.data_i` |  |
| `u_rfv.op_o.rq` | `u_lsu.vq_i` |  |
| `u_rfv.op_o.ru` | `u_dcmp.ru_i` |  |
| `u_lsu.vwra_o` | `u_rfv.wr_i[0]` |  |
| `u_casc.vwr_o` | `u_rfv.wr_i[1]` |  |
| `u_vcvt.vwr_a_o` | `u_rfv.wr_i[2]` |  |
| `u_lsu.vwrb_o` | `u_rfv.wr_i[3]` |  |
| `u_dcmp.vwr_b_o` | `u_rfv.wr_i[4]` |  |
| `u_vmv.vwr_m_o` | `u_rfv.wr_i[5]` |  |
| `u_vmac.vwr_o` | `u_rfv.wr_i[6]` |  |
| `u_vmv.vwr_c_o` | `u_rfv.wr_i[7]` |  |
| `u_vcvt.vwr_u_o` | `u_rfv.wr_i[8]` |  |
| `u_dcmp.qwr_o` | `u_rfv.qwr_i` |  |
| `u_vcvt.cv4_o` | `u_lsu.cv4_i` |  |
| `u_vcvt.cv6_o` | `u_lsu.cv6_i` |  |
| `u_lsu.raw_a_o` | `u_vcvt.raw_a_i` |  |
| `u_lsu.raw_b_o` | `u_dcmp.raw_b_i` |  |
| `u_lsu.raw_b6_o` | `u_dcmp.raw_b6_i` |  |
| `u_lsu.stall_o` | `u_ctrl.stall_i.mem` |  |
| `u_lockq.stall_o` | `u_ctrl.stall_i.lock` |  |
| `u_strm.stall_ss_o` | `u_ctrl.stall_i.ss` |  |
| `u_strm.stall_ms_o` | `u_ctrl.stall_i.ms` |  |
| `u_casc.stall_scd_o` | `u_ctrl.stall_i.scd` |  |
| `u_casc.stall_mcd_o` | `u_ctrl.stall_i.mcd` |  |
| `u_lockq.full_o` | `u_ctrl.stall_i.lockq` |  |
| `u_pbus.stall_o` | `u_ctrl.stall_i.pbus` |  |
| `u_dcmp.stall_o` | `u_ctrl.stall_i.vec` |  |
| `u_lsu.idle_o` | `u_ctrl.idle_i[0]` |  |
| `u_lockq.idle_o` | `u_ctrl.idle_i[1]` |  |
| `u_strm.idle_o` | `u_ctrl.idle_i[2]` |  |
| `u_casc.idle_o` | `u_ctrl.idle_i[3]` |  |
| `u_pbus.idle_o` | `u_ctrl.idle_i[4]` |  |
| `u_ctrl.long_wait_o` | `u_lsu.long_wait_i` |  |
| `u_lsu.st_pend_o` | `u_lockq.st_pend_i` |  |
| `u_ctrl.pbus_en_o` | `u_pbus.en_i` |  |
| `u_lsu.dm_req_o` | `dm_req_o` |  |
| `dm_rsp_i` | `u_lsu.dm_rsp_i` |  |
| `u_lockq.lk_req_o` | `lk_req_o` |  |
| `lk_gnt_i` | `u_lockq.lk_gnt_i` |  |
| `ss_i` | `u_strm.ss_i` |  |
| `u_strm.ss_ready_o` | `ss_ready_o` |  |
| `u_strm.ms_o` | `ms_o` |  |
| `ms_ready_i` | `u_strm.ms_ready_i` |  |
| `casc_n_valid_i` | `u_casc.casc_n_valid_i` |  |
| `casc_n_data_i` | `u_casc.casc_n_data_i` |  |
| `u_casc.casc_n_ready_o` | `casc_n_ready_o` |  |
| `casc_w_valid_i` | `u_casc.casc_w_valid_i` |  |
| `casc_w_data_i` | `u_casc.casc_w_data_i` |  |
| `u_casc.casc_w_ready_o` | `casc_w_ready_o` |  |
| `u_casc.casc_s_valid_o` | `casc_s_valid_o` |  |
| `u_casc.casc_s_data_o` | `casc_s_data_o` |  |
| `casc_s_ready_i` | `u_casc.casc_s_ready_i` |  |
| `u_casc.casc_e_valid_o` | `casc_e_valid_o` |  |
| `u_casc.casc_e_data_o` | `casc_e_data_o` |  |
| `casc_e_ready_i` | `u_casc.casc_e_ready_i` |  |
| `u_pbus.bus_req_o` | `bus_req_o` |  |
| `u_pbus.bus_we_o` | `bus_we_o` |  |
| `u_pbus.bus_addr_o` | `bus_addr_o` |  |
| `u_pbus.bus_wdata_o` | `bus_wdata_o` |  |
| `bus_ack_i` | `u_pbus.bus_ack_i` |  |
| `bus_rdata_i` | `u_pbus.bus_rdata_i` |  |
| `cfg_req_i[0]` | `u_pm.cfg_req_i` |  |
| `cfg_req_i[1]` | `u_ctrl.cfg_req_i` |  |
| `cfg_req_i[2]` | `u_casc.cfg_req_i` |  |
| `cfg_we_i` | `*.cfg_we_i` |  |
| `cfg_addr_i` | `*.cfg_addr_i` |  |
| `cfg_wdata_i` | `*.cfg_wdata_i` |  |
| `u_pm.cfg_ack_o` | `cfg_ack_o[0]` |  |
| `u_ctrl.cfg_ack_o` | `cfg_ack_o[1]` |  |
| `u_casc.cfg_ack_o` | `cfg_ack_o[2]` |  |
| `u_pm.cfg_rdata_o` | `cfg_rdata_o[0]` |  |
| `u_ctrl.cfg_rdata_o` | `cfg_rdata_o[1]` |  |
| `u_casc.cfg_rdata_o` | `cfg_rdata_o[2]` |  |
| `u_ctrl.cevt_o` | `cevt_o` |  |
| `u_lsu.evt_oor_o` | `evt_oor_o` |  |
| `u_lsu.evt_unavail_o` | `evt_unavail_o` |  |
| `u_lockq.evt_unavail_o` | `evt_lock_unavail_o` |  |
| `u_ctrl.core_enable_o` | `core_enable_o` |  |
| `u_ctrl.core_done_o` | `core_done_o` |  |
| `u_ctrl.core_error_halt_o` | `core_error_halt_o` |  |
| `u_ctrl.core_stall_o` | `core_stall_o` |  |

<!-- /gen -->

<!-- gen:open -->

| 端口 | 原因 |
| --- | --- |
| `u_rfs.wb_conflict_o` | 只供 trace 使用 |
| `u_mov.conflict_o` | 只供 trace 使用 |
| `u_rfv.wb_conflict_o` | 只供 trace 使用 |
| `u_rfv.rd_conflict_o` | 只供 trace 使用 |

<!-- /gen -->

## 3. 环境假设

- **`CCORE_ENV_RST`**：`rst_n` 每次至少保持 4 拍为 0。
- **`CCORE_ENV_STRAP`**：`nbr_i`、`col_i`、`row_i` 从第一个复位拍的下一拍起，只在上一拍的 `rst_n` 为 0 时可以改变。`nbr_i` 为 0 的方向，`dm_rsp_i`、`lk_gnt_i`、cascade 的 `valid` 和 `ready` 输入都为 0。
- **`CCORE_ENV_PROG`**：程序满足下列要求：
  - 遵守指令集手册的[发射约束](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/02_vliw_encoding_and_pipeline.md#342-发射约束结构冒险)（锁与访存的间隔除外，见 `CCORE_LOCK_MEM` 和 §4 末尾）、[延迟槽和转移目标的约束](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#442-分支与返回指令全表及-5-拍延迟槽语义)和[硬件循环的约束](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/03_scalar_and_control_isa.md#443-零开销硬件循环zero-overhead-loop-zol状态机)；
  - 转移包和它的延迟槽都不是循环末包（[`IF_ENV_SLOT`](ct_ifetch.md#3-环境假设)）；
  - 同一个包在同一级对同一个寄存器最多写一次，指令附带的写入（例如 `srCarry`，以及 `divs` 写的 `r31`）也算在内。互相重叠的寄存器（例如 `x2` 和 `wl2`）按同一个寄存器对待。同一个包在不同的级、不同的包在同一拍写同一个寄存器，不受这一条限制，见[流水线约定](pipeline.md#3-结果什么时候可见)；
  - 未定义的值（例如上电之后还没有写过的向量寄存器，没有写入也没有清零的存储）不用作指令、转移条件、转移目标、地址和其他控制信息；
  - 从启动到停机或复位为止，包括暂停期间，不清零程序存储，也不改写正在执行的程序（[`ct_pm` §7](ct_pm.md#7-未定义行为)、[`ct_ifetch` §7](ct_ifetch.md#7-未定义行为)）。
- 各对外接口分别遵守 `LSU_ENV_GNT`、`LSU_ENV_RD`、`LKQ_ENV_GNT`、`STRM_ENV_READY`、`CASC_ENV_READY`、`CASC_ENV_DIR`、`PBUS_ENV_ACK`，以及 [`HS_` 规则](../conventions.md#validready-握手)。
- 配置口遵守 [`CFG_ENV_HOLD` 和 `CFG_ENV_ADDR`](../conventions.md#模块配置口)。 三个配置口各自独立遵守。`cfg_req_i` 最多有一位为 1。

## 4. 行为

- **`CCORE_NET`**：实例、参数和连线与 §2.4、§2.5 完全相同，除此之外没有别的逻辑。
- **`CCORE_ISA`**：遵守 `CCORE_ENV_PROG` 的程序，执行之后的寄存器、存储、锁和流的内容，与指令集手册规定的结果相同。未定义的值（见[引用指令集](../conventions.md#引用指令集)和各单元 spec 第 7 章）和取决于它们的位除外。`jl` 在排空期间可能不写 `lr`（`CTRL_LINK_HOLD`），这一笔写回和停机后的 `lr` 也除外。`TIER2` 为 0 时，只对[译码 spec](ct_decode.md) 列出的 tier1 指令成立。
- **`CCORE_TIMING_FREE`**：访存、锁、流、cascade 和处理器总线的应答快慢，以及取指的气泡，都不改变程序中任何一条指令读到的寄存器值。前提是外部给出的数据（包括 DMA 和相邻 tile 在程序执行期间改写的存储内容）、非阻塞流操作是否成功、读到的定时器的值都相同。
- **`CCORE_LOCK_MEM`**：`rel` 所在的包和更早的包对数据存储的写全部完成之后，`rel` 才向锁模块发出请求，不论它们相隔几个包。`st.tm` 写的是配置寄存器，不算在内。访问不存在的锁模块的 `rel` 不发请求，也不等待（`LKQ_UNAVAIL`）。`acq` 之后第 4 个包起，加载和存储在 `acq` 成功之后才访问存储；`acq` 所在的包和之后 3 个包中的可能更早访问，程序要留出[手册规定的间隔](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/02_vliw_encoding_and_pipeline.md#342-发射约束结构冒险)。由 `LKQ_READY`、`LSU_ST_PEND`、`LKQ_STALL` 和 `LSU_COMMIT` 推出。
- **`CCORE_CYCLES`**：没有暂停和复位时，从启动命令的那一拍起，到 `core_done_o` 或 `core_error_halt_o` 变为 1 的前一拍为止，总拍数等于发射的包数，加 11 个排空拍，加不推进的拍数。不推进的拍是 `pipe_o.step` 为 0 的拍，只有下面几种原因，同一拍有几种时只计一次：
  - [流水线约定](pipeline.md#5-停顿)规定的停顿，以及 `jl` 的等待；
  - 前端气泡，即 D 级没有包，包括启动之后等待第一个包；
  - 改写 `ls`、`le`、`lc` 之后因重新取指而禁止发射的拍（`CTRL_ZOL_REFETCH`）；
  - 遇到没有实现的编码的那一拍（`CTRL_ERR`）；
  - 11 个排空拍之后等待各单元空闲的拍，包括判断停机的那一拍（`CTRL_HALT`），所以至少有 1 拍。

  由此推出，`done` 之后的第 4 个包在第 t 拍发射，此后没有停顿，各单元也早已空闲时，`core_done_o` 在第 t + 13 拍变为 1。
- **`CCORE_LOOP_FREE`**：内部没有组合环。由 `PIPE_STALL_PATH` 和各单元列出的组合路径推出。
- **`CCORE_SOFT_RST`**：软复位期间，已经被外部接受的每一笔访存、锁、流和 cascade 事务恰好完成一次。进入软复位的第一拍，也就是 `quiesce_o` 变为 1 的那一拍，访存还可以发出请求，按 `LSU_COMMIT` 决定是否提交；从下一拍起不再开始新的事务（`PIPE_QUIESCE`）。到这时还没有被接受的，只有已经给出 `valid` 的阻塞流写和 cascade 写保持到握手，对方一直不接收时，软复位一直等待；其余不再出现。复位之后，对外接口上没有属于复位之前的请求和应答。

对程序的下列要求来自事务的顺序执行，违反时可能自锁。自锁之后可以软复位，但如果有已经给出 `valid` 的阻塞流写或 cascade 写，软复位要先等对方接收：

1. 存储与 `rel` 之间、锁指令与流或 cascade 指令之间，遵守[工具链的间隔](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/02_vliw_encoding_and_pipeline.md#342-发射约束结构冒险)。
2. 非阻塞流读的同一个包和之后 5 个包内，cascade 读的同一个包和之后 3 个包内，阻塞流读的同一个包内，不放这样的阻塞流写或 cascade 写：它的接收方要等这个读先完成。

## 5. 复位与异常

`rst_n` 复位整个 core，包括程序存储的控制逻辑、cascade 缓冲和 core 寄存器，不改变程序存储的内容。`CORE_CONTROL.reset` 只复位由 `core_rst_n` 驱动的单元，过程见 [`ct_ctrl`](ct_ctrl.md#42-启动暂停和软复位)。

- **`CCORE_RST`**：`rst_n` 的复位拍的下一拍，端口表中的全部输出等于复位值。此后没有配置访问、对方也没有发起传输时，只有两位会改变：复位结束后的第 2 拍起，`casc_n_ready_o` 为 1，因为缓冲为空并且默认选中北邻；`cevt_o.disabled` 为 1，因为 core 没有运行。写明“随 X 有效”的输出只在 X 为 1 时比较，`ms_o` 的 `tlast` 和 `tdata` 只在 `tvalid` 为 1 时比较。

## 6. 时序

| 路径 | 拍数 |
|---|---|
| 顺序执行 | 每拍一个包 |
| 加载到在 E1 级读取结果的指令 | 7 个包，`vlda.ups` 为 9 个包 |
| 转移的延迟槽 | 5 个包，目标 16 B 对齐时之后没有气泡 |
| 循环回跳 | 首包和末包都 16 B 对齐时没有气泡 |
| 改写 `ls`、`le`、`lc` | 最多 5 拍气泡，跨行时最多 6 拍 |

表中后三行的前提是取指没有等待，并且 D 级的包每拍都能发射。在其他级读写的指令，间隔按[指令集手册 §3.4.1](https://github.com/open-arch-lab/aie2-isa-spec/blob/a18dd9e/02_vliw_encoding_and_pipeline.md#341-读写流水级与最小-raw-发射间隔)计算。

- **`CCORE_COMB`**：从输入端口到输出端口，允许的组合路径只有下表列出的。

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `dm_req_o` 的 `req`、`we`、`wide`、`addr`、`wmask`、`wdata`、`tag` | `dm_rsp_i.gnt`、`dm_rsp_i.gtag` |
| `ms_o` 的 `tvalid` | `dm_rsp_i.gnt`、`dm_rsp_i.gtag`、`ms_ready_i`、`casc_s_ready_i`、`casc_e_ready_i` |

<!-- /gen -->

到 `ms_o.tvalid` 的路径经过停顿汇总和 `step`，只在 E1 级有非阻塞流写时起作用。

## 7. 未定义行为

- 锁与访存的间隔不满足时，结果由 `CCORE_LOCK_MEM` 规定，不属于未定义行为，但可能自锁，见 §4 末尾。
- 违反 `CCORE_ENV_PROG` 时，后果由[流水线约定](pipeline.md#9-未定义行为)、[`ct_ctrl`](ct_ctrl.md#7-未定义行为)和[`ct_ifetch`](ct_ifetch.md#7-未定义行为)规定：受影响的寄存器和存储内容、之后发射哪些包未定义，软复位不受影响。
- 违反 `CCORE_ENV_RST`、`CCORE_ENV_STRAP` 时，从下一拍起到下一次符合要求的复位为止，全部输出和状态未定义。
- 违反某个对外接口的环境假设时，后果由相应单元的 spec 规定，并可能通过 `step` 影响整个 core。
- 上电之后，到第一个复位拍为止，全部输出和状态未定义。

## 8. 验证对应表

各单元的规则在单元级检查；`PIPE_` 规则在 core 级用 `bind` 的断言再检查一遍。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `CCORE_ENV_RST` | 激励约束 | 恰好 4 拍、更多拍 |
| `CCORE_ENV_STRAP` | 激励约束 | `nbr_i` 的 8 种取值 |
| `CCORE_ENV_PROG` | 激励约束 | 转移包紧接在循环末包之后；循环末包紧接在最后一个延迟槽之后；同一个包的两个槽在同一级写相邻的两个寄存器，或者在不同的级写同一个寄存器 |
| `CCORE_NET` | 连线检查 | 每一条连线 |
| `CCORE_ISA` | 参考模型 | 每条指令的定向程序；`vldb.4x` 与读累加器的 `vst.srs`、`vsrs` 同一个包；`TIER2` 为 0 时每条 tier1 指令的定向程序；遵守 `CCORE_ENV_PROG` 的随机程序；编译器生成的程序。逐个写回与指令集参考模型比较 |
| `CCORE_TIMING_FREE` | 参考模型 | 同一个程序在外部立即应答、随机推迟、长时间推迟下各运行一次。读到的外部数据、非阻塞操作的成败和定时器的值都相同时，写回序列相同，`CCORE_ISA` 除外的写回和值不比较 |
| `CCORE_LOCK_MEM` | 参考模型 | `acq` 之后第 0 到 5 个包为加载、存储，`acq` 立即成功、长时间等待，其中第 0 到 3 个包只核对每个事务恰好一次；`rel` 与每一类存储（写入级为 E5、E11，`TIER2` 为 1 时还有 E7）同包、在其后 1 到 10 个包，存储立即完成、被推迟 |
| `CCORE_CYCLES` | 参考模型 | 没有停顿的程序，核对停机的确切拍数；每种停顿原因单独出现的程序，包括压缩、稀疏加载的等待和 `vldb.4x` 的第二次访问；循环嵌套和函数调用；以没有实现的编码停机；排空推进满之后过一段时间才全部空闲 |
| `CCORE_LOOP_FREE` | 综合检查 | 综合和静态时序分析没有报告组合环 |
| `CCORE_SOFT_RST` | 参考模型 | 随机程序在随机时刻软复位，外部各接口的事务逐笔核对；复位之后重新运行 |
| `CCORE_RST` | 断言 | 运行中、停机后复位；复位之后几十拍没有配置访问和外部传输 |
| `CCORE_COMB` | 综合检查 | 静态时序分析中只有列出的组合路径 |
