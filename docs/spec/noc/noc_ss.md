# `noc_ss`：stream switch

> 状态：已冻结 ｜ 架构文档：[stream switch 微架构](../../arch/ss-uarch.md)

## 1. 功能概述

![noc_ss 框图](fig/noc_ss/noc-ss-block.png)

读图提示：左侧 25 个 slave 口是入口，右侧 23 个 master 口是出口。上方的线是电路交换，下方经过 6 个仲裁器的是包交换。`ss_join` 收集全部出口的就绪，决定字能否前进。

`noc_ss` 是一个 tile 的 stream switch，把 core、DMA、控制包处理器、trace 和四个方向的邻居连在一起。每个端口可以配置为电路交换或包交换，一个字可以同时送往几个出口。它是集成模块，自己没有逻辑，各部分的行为由各自的 spec 规定。

**不负责**：选路，由软件写配置寄存器决定；检查包头的奇校验；检查配置是否会死锁。

## 2. 接口

### 2.1 类型

<!-- gen:types -->

**`oxd_axis32_t`** — 32 位 stream 的一个字，方向为发送方到接收方。`tready` 单独作为反方向的端口

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `tvalid` | `[33]` | 字有效 |
| `tlast` | `[32]` | 包的最后一个字 |
| `tdata` | `[31:0]` | 数据 |

**`noc_pevt_t`** — 一个端口的四个事件

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `tlast` | `[3]` | 传输了一个带 TLAST 的字 |
| `stalled` | `[2]` | 有字而没有被接收 |
| `running` | `[1]` | 传输了一个字 |
| `idle` | `[0]` | 没有字 |

<!-- /gen -->

### 2.2 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `core_i` | 入 | `oxd_axis32_t` | — | — | 来自 core |
| `core_ready_o` | 出 | `1b` | 寄存器的组合 | `0` | 可以接收 core 的字 |
| `dma_i` | 入 | `oxd_axis32_t` × `2` | — | — | 来自 MM2S 通道 0、1 |
| `dma_ready_o` | 出 | `2b` | 寄存器的组合 | `0` | 可以接收 MM2S 通道的字 |
| `ctrl_i` | 入 | `oxd_axis32_t` | — | — | 来自控制包处理器 |
| `ctrl_ready_o` | 出 | `1b` | 寄存器的组合 | `0` | 可以接收控制包处理器的字 |
| `trace_i` | 入 | `oxd_axis32_t` × `2` | — | — | 来自 core 模块和 memory 模块的 trace |
| `trace_ready_o` | 出 | `2b` | 寄存器的组合 | `0` | 可以接收 trace 的字 |
| `south_i` | 入 | `oxd_axis32_t` × `6` | — | — | 来自南邻 |
| `south_ready_o` | 出 | `6b` | 寄存器的组合 | `0` | 可以接收南邻的字 |
| `west_i` | 入 | `oxd_axis32_t` × `4` | — | — | 来自西邻 |
| `west_ready_o` | 出 | `4b` | 寄存器的组合 | `0` | 可以接收西邻的字 |
| `north_i` | 入 | `oxd_axis32_t` × `4` | — | — | 来自北邻 |
| `north_ready_o` | 出 | `4b` | 寄存器的组合 | `0` | 可以接收北邻的字 |
| `east_i` | 入 | `oxd_axis32_t` × `4` | — | — | 来自东邻 |
| `east_ready_o` | 出 | `4b` | 寄存器的组合 | `0` | 可以接收东邻的字 |
| `core_o` | 出 | `oxd_axis32_t` | 寄存器的组合 | `0` | 送往 core |
| `core_ready_i` | 入 | `1b` | — | — | core 可以接收 |
| `dma_o` | 出 | `oxd_axis32_t` × `2` | 寄存器的组合 | `0` | 送往 S2MM 通道 0、1 |
| `dma_ready_i` | 入 | `2b` | — | — | S2MM 通道可以接收 |
| `ctrl_o` | 出 | `oxd_axis32_t` | 寄存器的组合 | `0` | 送往控制包处理器 |
| `ctrl_ready_i` | 入 | `1b` | — | — | 控制包处理器可以接收 |
| `south_o` | 出 | `oxd_axis32_t` × `4` | 寄存器的组合 | `0` | 送往南邻 |
| `south_ready_i` | 入 | `4b` | — | — | 南邻可以接收 |
| `west_o` | 出 | `oxd_axis32_t` × `4` | 寄存器的组合 | `0` | 送往西邻 |
| `west_ready_i` | 入 | `4b` | — | — | 西邻可以接收 |
| `north_o` | 出 | `oxd_axis32_t` × `6` | 寄存器的组合 | `0` | 送往北邻 |
| `north_ready_i` | 入 | `6b` | — | — | 北邻可以接收 |
| `east_o` | 出 | `oxd_axis32_t` × `4` | 寄存器的组合 | `0` | 送往东邻 |
| `east_ready_i` | 入 | `4b` | — | — | 东邻可以接收 |
| `cfg_req_i` | 入 | `1b` | — | — | 配置访问请求 |
| `cfg_we_i` | 入 | `1b` | — | — | 1 为写，0 为读 |
| `cfg_addr_i` | 入 | `20b` | — | — | tile 内字节偏移 |
| `cfg_wdata_i` | 入 | `32b` | — | — | 写数据 |
| `cfg_ack_o` | 出 | `1b` | 寄存器输出 | `0` | 配置访问完成，单拍脉冲 |
| `cfg_rdata_o` | 出 | `32b` | 寄存器输出 | `0` | 读数据，与 `cfg_ack_o` 同拍 |
| `evt_o` | 出 | `noc_pevt_t` × `8` | 寄存器输出 | `0` | 各事件选择器所选端口的事件 |

<!-- /gen -->

配置口的地址范围见 [`ss_cfg`](ss_cfg.md)。

### 2.3 实例

<!-- gen:instances -->

| 实例 | 模块 | 参数 | 作用 |
| --- | --- | --- | --- |
| `u_slv` × 25 | `ss_slave_port` | — | slave 口，编号同 §2.4 |
| `u_arb` × 6 | `ss_arb` | — | 包仲裁器 |
| `u_join` | `ss_join` | — | 全部“各接收方都就绪”的判断 |
| `u_mst` × 5 | `ss_master_port` | `DEPTH=3`、`LAT=1` | 本地 master 口，编号 0 到 4 |
| `u_mstx` × 18 | `ss_master_port` | — | 外部方向的 master 口，第 i 个的编号是 i + 5 |
| `u_fifo` | `oxd_fifo` | `WIDTH=33`、`DEPTH=16`、`LAT=1` | 可插入的 FIFO |
| `u_cfg` | `ss_cfg` | — | 配置寄存器 |
| `u_evt` | `ss_evt` | — | 端口事件 |

<!-- /gen -->

### 2.4 端口编号

配置寄存器和事件选择器使用下面的编号：

| slave 口编号 | 端口 | master 口编号 | 端口 |
|---|---|---|---|
| 0 | `core_i` | 0 | `core_o` |
| 1、2 | `dma_i[0]`、`dma_i[1]` | 1、2 | `dma_o[0]`、`dma_o[1]` |
| 3 | `ctrl_i` | 3 | `ctrl_o` |
| 4 | FIFO 的读端 | 4 | FIFO 的写端 |
| 5 到 10 | `south_i[0]` 到 `[5]` | 5 到 8 | `south_o[0]` 到 `[3]` |
| 11 到 14 | `west_i[0]` 到 `[3]` | 9 到 12 | `west_o[0]` 到 `[3]` |
| 15 到 18 | `north_i[0]` 到 `[3]` | 13 到 18 | `north_o[0]` 到 `[5]` |
| 19 到 22 | `east_i[0]` 到 `[3]` | 19 到 22 | `east_o[0]` 到 `[3]` |
| 23、24 | `trace_i[0]`、`trace_i[1]` | — | — |

### 2.5 连线

<!-- gen:connect -->

| 来源 | 去向 | 说明 |
| --- | --- | --- |
| `clk` | `*.clk` |  |
| `rst_n` | `*.rst_n` |  |
| `0` | `u_fifo.clr_i` |  |
| `core_i` | `u_slv[0].in_i`、`u_evt.s_word_i[0]` |  |
| `u_slv[0].in_ready_o` | `core_ready_o` |  |
| `dma_i[i]` | `u_slv[i+1].in_i`、`u_evt.s_word_i[i+1]` | i = 0 到 1 |
| `u_slv[i+1].in_ready_o` | `dma_ready_o[i]` | i = 0 到 1 |
| `ctrl_i` | `u_slv[3].in_i`、`u_evt.s_word_i[3]` |  |
| `u_slv[3].in_ready_o` | `ctrl_ready_o` |  |
| `u_fifo.out_valid_o` | `u_slv[4].in_i.tvalid`、`u_evt.s_word_i[4].tvalid` |  |
| `u_fifo.out_data_o[32]` | `u_slv[4].in_i.tlast`、`u_evt.s_word_i[4].tlast` |  |
| `u_fifo.out_data_o[31:0]` | `u_slv[4].in_i.tdata`、`u_evt.s_word_i[4].tdata` |  |
| `u_slv[4].in_ready_o` | `u_fifo.out_ready_i` |  |
| `south_i[i]` | `u_slv[i+5].in_i`、`u_evt.s_word_i[i+5]` | i = 0 到 5 |
| `u_slv[i+5].in_ready_o` | `south_ready_o[i]` | i = 0 到 5 |
| `west_i[i]` | `u_slv[i+11].in_i`、`u_evt.s_word_i[i+11]` | i = 0 到 3 |
| `u_slv[i+11].in_ready_o` | `west_ready_o[i]` | i = 0 到 3 |
| `north_i[i]` | `u_slv[i+15].in_i`、`u_evt.s_word_i[i+15]` | i = 0 到 3 |
| `u_slv[i+15].in_ready_o` | `north_ready_o[i]` | i = 0 到 3 |
| `east_i[i]` | `u_slv[i+19].in_i`、`u_evt.s_word_i[i+19]` | i = 0 到 3 |
| `u_slv[i+19].in_ready_o` | `east_ready_o[i]` | i = 0 到 3 |
| `trace_i[i]` | `u_slv[i+23].in_i`、`u_evt.s_word_i[i+23]` | i = 0 到 1 |
| `u_slv[i+23].in_ready_o` | `trace_ready_o[i]` | i = 0 到 1 |
| `u_slv[s].in_ready_o` | `u_evt.s_ready_i[s]` | s = 0 到 24 |
| `u_cfg.scfg_o[s]` | `u_slv[s].cfg_i` | s = 0 到 24 |
| `u_cfg.slot_o[s*4+3:s*4]` | `u_slv[s].slot_i` | s = 0 到 24 |
| `u_cfg.scfg_o` | `u_join.scfg_i` |  |
| `u_cfg.mcfg_o` | `u_join.mcfg_i` |  |
| `u_cfg.mcfg_o[m]` | `u_mst[m].cfg_i` | m = 0 到 4 |
| `u_cfg.mcfg_o[m+5]` | `u_mstx[m].cfg_i` | m = 0 到 17 |
| `u_cfg.esel_o` | `u_evt.sel_i` |  |
| `u_slv[s].head_o` | `u_mst[m].head_i[s]` | s = 0 到 24，m = 0 到 4 |
| `u_slv[s].head_o` | `u_mstx[m].head_i[s]` | s = 0 到 24，m = 0 到 17 |
| `u_slv[s].head_o` | `u_arb[a].head_i[s]` | s = 0 到 24，a = 0 到 5 |
| `u_slv[s].head_o.tvalid` | `u_join.head_valid_i[s]` | s = 0 到 24 |
| `u_slv[s].req_o[a]` | `u_arb[a].req_i[s]` | s = 0 到 24，a = 0 到 5 |
| `u_slv[s].msel_o` | `u_arb[a].msel_i[s]` | s = 0 到 24，a = 0 到 5 |
| `u_arb[a].gnt_o[s]` | `u_slv[s].gnt_i[a]` | s = 0 到 24，a = 0 到 5 |
| `u_arb[a].adv_o` | `u_slv[s].arb_adv_i[a]` | s = 0 到 24，a = 0 到 5 |
| `u_arb[a].adv_o` | `u_mst[m].arb_adv_i[a]` | a = 0 到 5，m = 0 到 4 |
| `u_arb[a].adv_o` | `u_mstx[m].arb_adv_i[a]` | a = 0 到 5，m = 0 到 17 |
| `u_arb[a].msel_o` | `u_mst[m].arb_msel_i[a]` | a = 0 到 5，m = 0 到 4 |
| `u_arb[a].msel_o` | `u_mstx[m].arb_msel_i[a]` | a = 0 到 5，m = 0 到 17 |
| `u_arb[a].word_o` | `u_mst[m].arb_word_i[a]` | a = 0 到 5，m = 0 到 4 |
| `u_arb[a].word_o` | `u_mstx[m].arb_word_i[a]` | a = 0 到 5，m = 0 到 17 |
| `u_arb[a].msel_o` | `u_join.msel_i[a]` | a = 0 到 5 |
| `u_join.arb_ready_o[a]` | `u_arb[a].sub_ready_i` | a = 0 到 5 |
| `u_join.sub_o` | `u_slv[s].sub_i` | s = 0 到 24 |
| `u_join.circ_adv_o[s]` | `u_slv[s].circ_adv_i` | s = 0 到 24 |
| `u_join.circ_adv_o` | `u_mst[m].circ_adv_i` | m = 0 到 4 |
| `u_join.circ_adv_o` | `u_mstx[m].circ_adv_i` | m = 0 到 17 |
| `u_mst[m].buf_ready_o` | `u_join.m_ready_i[m]` | m = 0 到 4 |
| `u_mstx[m].buf_ready_o` | `u_join.m_ready_i[m+5]` | m = 0 到 17 |
| `u_mst[0].out_o` | `core_o` |  |
| `core_ready_i` | `u_mst[0].out_ready_i`、`u_evt.m_ready_i[0]` |  |
| `u_mst[i+1].out_o` | `dma_o[i]` | i = 0 到 1 |
| `dma_ready_i[i]` | `u_mst[i+1].out_ready_i`、`u_evt.m_ready_i[i+1]` | i = 0 到 1 |
| `u_mst[3].out_o` | `ctrl_o` |  |
| `ctrl_ready_i` | `u_mst[3].out_ready_i`、`u_evt.m_ready_i[3]` |  |
| `u_mst[4].out_o.tvalid` | `u_fifo.in_valid_i` |  |
| `u_mst[4].out_o.tlast` | `u_fifo.in_data_i[32]` |  |
| `u_mst[4].out_o.tdata` | `u_fifo.in_data_i[31:0]` |  |
| `u_fifo.in_ready_o` | `u_mst[4].out_ready_i`、`u_evt.m_ready_i[4]` |  |
| `u_mstx[i].out_o` | `south_o[i]` | i = 0 到 3 |
| `south_ready_i[i]` | `u_mstx[i].out_ready_i`、`u_evt.m_ready_i[i+5]` | i = 0 到 3 |
| `u_mstx[i+4].out_o` | `west_o[i]` | i = 0 到 3 |
| `west_ready_i[i]` | `u_mstx[i+4].out_ready_i`、`u_evt.m_ready_i[i+9]` | i = 0 到 3 |
| `u_mstx[i+8].out_o` | `north_o[i]` | i = 0 到 5 |
| `north_ready_i[i]` | `u_mstx[i+8].out_ready_i`、`u_evt.m_ready_i[i+13]` | i = 0 到 5 |
| `u_mstx[i+14].out_o` | `east_o[i]` | i = 0 到 3 |
| `east_ready_i[i]` | `u_mstx[i+14].out_ready_i`、`u_evt.m_ready_i[i+19]` | i = 0 到 3 |
| `u_mst[m].out_o` | `u_evt.m_word_i[m]` | m = 0 到 4 |
| `u_mstx[m].out_o` | `u_evt.m_word_i[m+5]` | m = 0 到 17 |
| `cfg_req_i` | `u_cfg.cfg_req_i` |  |
| `cfg_we_i` | `u_cfg.cfg_we_i` |  |
| `cfg_addr_i` | `u_cfg.cfg_addr_i` |  |
| `cfg_wdata_i` | `u_cfg.cfg_wdata_i` |  |
| `u_cfg.cfg_ack_o` | `cfg_ack_o` |  |
| `u_cfg.cfg_rdata_o` | `cfg_rdata_o` |  |
| `u_evt.evt_o` | `evt_o` |  |

<!-- /gen -->

<!-- gen:open -->

| 端口 | 原因 |
| --- | --- |
| `u_fifo.count_o` | 没有使用方 |

<!-- /gen -->

## 3. 环境假设

配置口遵守 [`CFG_ENV_HOLD` 和 `CFG_ENV_ADDR`](../conventions.md#模块配置口)。 全部输入的 stream 遵守 [`HS_HOLD` 和 `HS_NO_WAIT`](../conventions.md#validready-握手)。

- **`NSS_ENV_EDGE`**：没有邻居的方向，输入的 `tvalid` 恒为 0，对应输出的 `tready` 恒为 0。
- **`NSS_ENV_FIFO`**：配置使包交换的字进入 master 口 4 时，`NSS_PROGRESS` 不成立。软件只把电路交换的路径接到 FIFO，并且同时让至少一个 master 口选中 slave 口 4。没有 master 口选中它时，FIFO 写满之后，接到 FIFO 的来源停住，选中同一来源的其他 master 口也收不到后面的字。
- **`NSS_ENV_CONFIG`**：改写一条路径上的端口配置和匹配槽时，这条路径上没有字，也没有传到一半的包。

## 4. 行为

§2.3 的实例按 §2.5 的连线组成 `noc_ss`，除此之外没有逻辑。

### 4.1 推论

下面的性质由各子模块的规则推出，在整个模块上检查：

- **`NSS_CIRC`**：电路交换时，slave 口握手的每个字按原来的次序、连同 `tlast`，恰好一次出现在每个选中它的 master 口上。由 `SSP_POP`、`SJN_CIRC`、`SMP_TAKE` 推出。
- **`NSS_PKT`**：包交换时，每个有去处的包恰好一次出现在每个接收它的 master 口上，字的次序不变，中间不插入别的包的字。丢掉包头的 master 口少第一个字。由 `SSP_ONE_PKT`、`SARB_REL`、`SMP_TAKE`、`SMP_DROP` 推出。
- **`NSS_BCAST`**：几个 master 口接收同一个字时，它们在同一拍写入各自的缓冲。由 `SJN_CIRC` 和 `SJN_READY` 推出。
- **`NSS_CAP`**：一条电路交换路径，从 slave 口到外部方向的 master 口最多存 10 个字，到本 tile 端点的 master 口最多存 8 个字。由两个缓冲的 `DEPTH` 推出。
- **`NSS_PROGRESS`**：全部出口最终就绪时，每个有去处的字最终离开。由 `SSP_POP`、`SARB_FAIR`、`SJN_READY` 推出，条件是遵守 `NSS_ENV_FIFO` 和 `NSS_ENV_CONFIG`。

## 5. 复位与异常

复位后全部端口没有使能，缓冲为空，`tready` 都为 0，直到软件写入配置。包传到一半时复位，剩余的字会被当作新的包，所以有字在途时必须复位路径上的全部 tile。

## 6. 时序

空载时，从 slave 口握手到字出现在 master 口输出的拍数：

| 路径 | 外部方向的出口 | 本 tile 端点的出口 |
|---|---:|---:|
| 电路交换 | 4 | 3 |
| 包交换的包头 | 5 | 4 |

包头之后的字每拍一个。同一个仲裁器前后两个包之间空一拍。

端口上允许的组合路径：没有。各 `tready` 输出只依赖寄存器：输入缓冲的状态和配置寄存器。

## 7. 未定义行为

- 违反配置口或 stream 口的环境假设时，从下一拍起到下一个复位拍为止，全部输出未定义。
- 违反 `NSS_ENV_CONFIG` 时：
  - 改写前后的这条路径上，字可能丢失、重复或送往错误的出口，之后的包可能没有按配置去掉包头。
  - 等待这条路径上的端口、仲裁器或 FIFO 的字可能一直等待，排在它们后面的字也一样。
  - 若其他路径与改写前后的这条路径不共用任何端口或仲裁器，且不存在直接或间接的数据、仲裁或反压依赖，则这些路径不受影响。

## 8. 验证对应表

共同约定中的 [`CFG_` 规则](../conventions.md#模块配置口)也在本模块上检查。 共同约定中的 [`HS_` 规则](../conventions.md#validready-握手)也在本模块上检查。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `NSS_ENV_EDGE` | 激励约束 | 每个方向各缺一次邻居 |
| `NSS_ENV_FIFO` | 激励约束 | 电路交换的路径经过 FIFO |
| `NSS_ENV_CONFIG` | 激励约束 | 路径排空之后改写配置，再传输 |
| `NSS_CIRC` | 参考模型 | 每个 slave 口到每个 master 口，slave 口 4 到 master 口 4 除外（FIFO 只接到自己，没有字能进入）；广播到 2 个、全部 master 口；经过 FIFO 的路径 |
| `NSS_PKT` | 参考模型 | 6 个仲裁器同时转发；多个来源共用一个仲裁器；包广播，其中一部分出口丢掉包头；没有去处的包夹在正常的包之间 |
| `NSS_BCAST` | 参考模型 | 其中一个接收方长时间反压 |
| `NSS_CAP` | 定向测试 | 出口不就绪时连续写入，数出能写入的字数 |
| `NSS_PROGRESS` | 定向测试 | 随机配置、随机反压下全部包按时离开 |
