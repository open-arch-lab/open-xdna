# `dma_cfg`：DMA 通道寄存器

> 状态：已冻结 ｜ 架构文档：[DMA 微架构 §2.9](../../arch/dma-uarch.md#29-寄存器状态与事件-dma_cfg)

## 1. 功能概述

![dma_cfg 框图](fig/dma_cfg/dma-cfg-block.png)

`dma_cfg` 是 DMA 各通道的寄存器界面：保存控制寄存器，把写任务队列寄存器变成入队脉冲，把写 `reset` 位变成软复位请求，汇总各通道的状态供软件读取，并产生错误标志和状态类事件。

通道编号 0、1 是 S2MM 通道 0、1，编号 2、3 是 MM2S 通道 0、1。

**不负责**：BD 寄存器，由 [`dma_bd_store`](dma_bd_store.md) 负责；执行任务，由 [`dma_chan_ctrl`](dma_chan_ctrl.md) 负责。

## 2. 接口

### 2.1 类型

<!-- gen:types -->

**`dma_ctl_t`** — 一个通道的控制寄存器

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `fot` | `[11:10]` | `fot_mode`，只有 S2MM 通道有，MM2S 恒为 0 |
| `cid` | `[9:2]` | `controller_id`，填入令牌 |
| `comp` | `[1]` | 压缩或解压使能 |
| `ooo` | `[0]` | 乱序模式使能，只有 S2MM 通道有，MM2S 恒为 0 |

**`dma_task_t`** — 一个任务

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `token` | `[12]` | 任务完成时发令牌 |
| `rep` | `[11:4]` | 执行次数减 1 |
| `bd` | `[3:0]` | 起始 BD 的编号 |

**`dma_st_t`** — 通道控制部分的状态，供状态寄存器读出

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `status` | `[10:9]` | 0 空闲，1 在做搬数据以外的事，2 正在搬数据，3 因错误中止 |
| `lk_acq` | `[8]` | 正在等待 acquire |
| `lk_rel` | `[7]` | 正在等待 release 的应答 |
| `tok` | `[6]` | 令牌还没有发出，后面的任务因此等待 |
| `bd_inv` | `[5]` | 错误位：BD 或任务配置无效 |
| `busy` | `[4]` | 还有没有做完的事，不包括排队的任务 |
| `cur_bd` | `[3:0]` | 最近一次装载的 BD 编号 |

<!-- /gen -->

### 2.2 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `cfg_req_i` | 入 | `1b` | — | — | 配置访问请求 |
| `cfg_we_i` | 入 | `1b` | — | — | 1 为写，0 为读 |
| `cfg_addr_i` | 入 | `20b` | — | — | tile 内字节偏移 |
| `cfg_wdata_i` | 入 | `32b` | — | — | 写数据 |
| `cfg_ack_o` | 出 | `1b` | 寄存器输出 | `0` | 配置访问完成，单拍脉冲 |
| `cfg_rdata_o` | 出 | `32b` | 寄存器输出 | `0` | 读数据，与 `cfg_ack_o` 同拍 |
| `ctl_o` | 出 | `dma_ctl_t` × `4` | 寄存器输出 | `0` | 各通道的控制寄存器 |
| `rst_req_o` | 出 | `4b` | 寄存器输出 | `0` | 请求通道软复位，单拍脉冲 |
| `tq_push_o` | 出 | `4b` | 寄存器输出 | `0` | 向任务队列写入一个任务，单拍脉冲 |
| `tq_task_o` | 出 | `dma_task_t` | 寄存器输出 | `0` | 写入的任务，随 `tq_push_o` 有效 |
| `tq_ready_i` | 入 | `4b` | — | — | 各任务队列未满 |
| `tq_count_i` | 入 | `5b` × `4` | — | — | 各任务队列中的任务数 |
| `st_i` | 入 | `dma_st_t` × `4` | — | — | 各通道控制部分的状态 |
| `strm_stall_i` | 入 | `4b` | — | — | 各通道的 stream 停顿 |
| `mem_stall_i` | 入 | `4b` | — | — | 各通道的存储停顿 |
| `count_i` | 入 | `14b` × `2` | — | — | 各 S2MM 通道当前的 BD 已经收到的字数 |
| `err_o` | 出 | `4b` | 寄存器的组合 | `0` | 各通道有错误位为 1 |
| `evt_err_o` | 出 | `4b` | 寄存器输出 | `0` | 各通道有错误位由 0 变为 1，单拍脉冲 |
| `evt_strm_o` | 出 | `4b` | 寄存器输出 | `0` | 上一拍的 `strm_stall_i` |
| `evt_mem_o` | 出 | `4b` | 寄存器输出 | `0` | 上一拍的 `mem_stall_i` |
| `evt_lock_o` | 出 | `4b` | 寄存器输出 | `0` | 各通道正在等待锁的应答 |
| `evt_tok_o` | 出 | `4b` | 寄存器输出 | `0` | 各通道的令牌还没有发出，后面的任务因此等待 |

<!-- /gen -->

### 2.3 寄存器

<!-- gen:registers -->

| 偏移 | 名称 | 访问 | 复位值 | 字段 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `0x1DE00 + 0x8 × n`（n = 0…1） | `DMA_S2MM_c_CTRL` | RW | `0` | `fot_mode` `[17:16]` 不为 0 时启动任务会报错<br>`controller_id` `[15:8]` 填入令牌<br>`decompression_enable` `[4]` 为 1 时启动任务会报错<br>`enable_out_of_order` `[3]` 为 1 时启动任务会报错<br>`reset` `[1]` 由 0 写成 1 时请求软复位 | S2MM 通道 c 的控制 |
| `0x1DE04 + 0x8 × n`（n = 0…1） | `DMA_S2MM_c_START_QUEUE` | WO | — | `enable_token_issue` `[31]` 任务完成时发令牌<br>`repeat_count` `[23:16]` 执行次数减 1<br>`start_bd_id` `[3:0]` 起始 BD 的编号 | S2MM 通道 c 的任务队列，写入即入队，读为 0 |
| `0x1DE10 + 0x8 × n`（n = 0…1） | `DMA_MM2S_c_CTRL` | RW | `0` | `controller_id` `[15:8]` 填入令牌<br>`compression_enable` `[4]` 为 1 时启动任务会报错<br>`reset` `[1]` 由 0 写成 1 时请求软复位 | MM2S 通道 c 的控制 |
| `0x1DE14 + 0x8 × n`（n = 0…1） | `DMA_MM2S_c_START_QUEUE` | WO | — | `enable_token_issue` `[31]` 任务完成时发令牌<br>`repeat_count` `[23:16]` 执行次数减 1<br>`start_bd_id` `[3:0]` 起始 BD 的编号 | MM2S 通道 c 的任务队列，写入即入队，读为 0 |
| `0x1DF00 + 0x4 × n`（n = 0…1） | `DMA_S2MM_STATUS_c` | RW1C | `0` | `cur_bd` `[27:24]` 最近一次装载的 BD 编号<br>`task_queue_size` `[22:20]` 排队的任务数，不含正在执行的<br>`channel_running` `[19]` 还有任务没有结束<br>`task_queue_overflow` `[18]` 队列已满时写入了任务，写 1 清零<br>`error_bd_invalid` `[11]` BD 或任务配置无效，只读<br>`stalled_tct` `[5]` 令牌还没有发出，后面的任务因此等待<br>`stalled_stream_starvation` `[4]` 可以接收而没有数据<br>`stalled_lock_rel` `[3]` 正在等待 release 的应答<br>`stalled_lock_acq` `[2]` 正在等待 acquire<br>`status` `[1:0]` 0 空闲，1 在做搬数据以外的事，2 正在搬数据，3 因错误中止 | S2MM 通道 c 的状态 |
| `0x1DF10 + 0x4 × n`（n = 0…1） | `DMA_MM2S_STATUS_c` | RW1C | `0` | `cur_bd` `[27:24]` 最近一次装载的 BD 编号<br>`task_queue_size` `[22:20]` 排队的任务数，不含正在执行的<br>`channel_running` `[19]` 还有任务没有结束<br>`task_queue_overflow` `[18]` 队列已满时写入了任务，写 1 清零<br>`error_bd_invalid` `[11]` BD 或任务配置无效，只读<br>`stalled_tct` `[5]` 令牌还没有发出，后面的任务因此等待<br>`stalled_stream_backpressure` `[4]` 有数据而没有被接收<br>`stalled_lock_rel` `[3]` 正在等待 release 的应答<br>`stalled_lock_acq` `[2]` 正在等待 acquire<br>`status` `[1:0]` 0 空闲，1 在做搬数据以外的事，2 正在搬数据，3 因错误中止 | MM2S 通道 c 的状态 |
| `0x1DF18 + 0x4 × n`（n = 0…1） | `DMA_S2MM_CURRENT_WRITE_COUNT_c` | RO | `0` | `count` `[13:0]` 字数 | S2MM 通道 c 当前的 BD 已经收到的字数 |
| `0x1DF20 + 0x4 × n`（n = 0…1） | `DMA_S2MM_FOT_COUNT_FIFO_POP_c` | RO | `0` | `valid` `[31]` 恒为 0，表示没有计数 | 按 TLAST 结束时的计数，不实现 |

<!-- /gen -->

地址范围是 `0x1D200` 到 `0x1DFFF`。译码只使用地址的低 12 位。

只供 finish-on-TLAST 和乱序模式使用的位没有实现，按 [`CFG_RAZ_WI`](../conventions.md#模块配置口) 处理：S2MM 状态寄存器的 `[10]`、`[12]`、`[13]`，`DMA_S2MM_FOT_COUNT_FIFO_POP_c` 的 `[30]`、`[29:24]`、`[17:0]`。这两种模式的实现范围见 [ct-intf.md](../../arch/ct-intf.md) §5.2。

## 3. 环境假设

配置口遵守 [`CFG_ENV_HOLD` 和 `CFG_ENV_ADDR`](../conventions.md#模块配置口)。其他输入没有假设。

## 4. 行为

### 4.1 状态

| 状态 | 位宽 | 复位值 | 含义 |
|---|---:|---|---|
| `ctl[c]` | `dma_ctl_t` | 0 | 控制寄存器的各字段 |
| `rst[c]` | 1b | 0 | 控制寄存器的 `reset` 位 |
| `ovf[c]` | 1b | 0 | 任务队列溢出 |
| `inv_q[c]` | 1b | 0 | 上一拍的 `st_i[c].bd_inv` |

全部访问都在受理拍的下一拍应答。

### 4.2 控制和入队

- **`DCFG_CTL`**：受理了对通道 c 控制寄存器的写时，从下一拍起 `ctl[c]` 和 `rst[c]` 等于写入的字段，读返回当前的字段。`ctl_o[c]` 等于 `ctl[c]`，MM2S 通道的 `fot` 和 `ooo` 恒为 0。
- **`DCFG_RST`**：第 t 拍受理了对通道 c 控制寄存器的写，写入的 `reset` 为 1，并且 `rst[c]` 为 0 时，第 t + 1 拍的 `rst_req_o[c]` 为 1，`ovf[c]` 为 0。其他情形下一拍的 `rst_req_o[c]` 为 0。
- **`DCFG_PUSH`**：第 t 拍受理了对通道 c 任务队列寄存器的写，并且 `rst[c]` 为 0 时，第 t + 1 拍的 `tq_push_o[c]` 为 1，`tq_task_o` 的 `token`、`rep`、`bd` 等于写入数据的 `[31]`、`[23:16]`、`[3:0]`。其他情形下一拍的 `tq_push_o[c]` 为 0。`rst[c]` 为 1 时的写入丢弃，不置溢出位。
- **`DCFG_OVF`**：第 t 拍 `tq_push_o[c]` 为 1 而 `tq_ready_i[c]` 为 0 时，这个任务丢弃，第 t + 1 拍的 `ovf[c]` 为 1。第 t 拍受理了对通道 c 状态寄存器的写，并且写入数据的 `[18]` 为 1 时，第 t + 1 拍的 `ovf[c]` 为 0。其他情形除 `DCFG_RST` 外保持不变。`tq_push_o` 为 1 的拍也是入队那次写的应答拍，这一拍不受理别的访问，所以置位和清除不会同拍。

### 4.3 状态寄存器

- **`DCFG_STAT`**：读通道 c 的状态寄存器，返回受理拍的下列值，没有列出的位为 0：

| 位 | 值 |
|---|---|
| `[27:24]` | `st_i[c].cur_bd` |
| `[22:20]` | `tq_count_i[c]` 的低 3 位 |
| `[19]` | `st_i[c].busy` 或 `tq_count_i[c]` 不为 0 |
| `[18]` | `ovf[c]` |
| `[11]` | `st_i[c].bd_inv` |
| `[5]` | `st_i[c].tok` |
| `[4]` | `strm_stall_i[c]` |
| `[3]`、`[2]` | `st_i[c].lk_rel`、`st_i[c].lk_acq` |
| `[1:0]` | `st_i[c].status` |

- **`DCFG_COUNT`**：读通道 c 的当前写计数，返回受理拍的 `count_i[c]`。

### 4.4 错误和事件

- **`DCFG_ERR`**：`err_o[c]` 等于 `ovf[c]` 或 `inv_q[c]`。状态寄存器的 `[11]` 取受理拍的 `st_i[c].bd_inv`，不经过 `inv_q[c]`：`st_i[c].bd_inv` 在第 t 拍变为 1 时，第 t 拍受理的读在第 t + 1 拍的 `cfg_rdata_o[11]` 为 1，第 t + 1 拍的 `err_o[c]` 也为 1。
- **`DCFG_EVT_ERR`**：第 t 拍 `st_i[c].bd_inv` 为 1 而 `inv_q[c]` 为 0，或 `ovf[c]` 按 `DCFG_OVF` 由 0 变为 1 时，第 t + 1 拍的 `evt_err_o[c]` 为 1，否则为 0。
- **`DCFG_EVT`**：第 t + 1 拍的 `evt_strm_o[c]`、`evt_mem_o[c]`、`evt_lock_o[c]`、`evt_tok_o[c]` 依次等于第 t 拍的 `strm_stall_i[c]`、`mem_stall_i[c]`、`st_i[c].lk_acq` 或 `st_i[c].lk_rel`、`st_i[c].tok`。

## 5. 复位与异常

| 情形 | 行为 | 依据 |
|---|---|---|
| `reset` 位一直为 1 时再次写 1 | 不产生新的请求；要再次复位，先写 0 | `DCFG_RST` |
| 软复位还没有结束就写回 `reset` = 0，然后写入任务 | 任务入队，复位结束后执行 | `DCFG_PUSH` |

软件轮询时应当同时检查 `status` 是否为 3：通道中止之后，只要队列中还有任务，`channel_running` 就一直为 1。

## 6. 时序

| 路径 | 拍数 | 说明 |
|---|---|---|
| 受理写到入队脉冲或软复位请求 | 固定 1 拍 | `DCFG_PUSH`、`DCFG_RST` |
| 受理到应答 | 固定 1 拍 | §4.1 |
| 停顿到事件 | 固定 1 拍 | `DCFG_EVT` |

没有从输入到输出的组合路径。

## 7. 未定义行为

- 违反配置口的环境假设时，从下一拍起到下一个复位拍为止，全部输出未定义。

## 8. 验证对应表

共同约定中的 [`CFG_` 规则](../conventions.md#模块配置口)也在本模块上检查。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `DCFG_CTL` | 参考模型 | 每个通道的每个字段；MM2S 的 `[17:16]` 和 `[3]` 写 1 |
| `DCFG_RST` | 参考模型 | 0 写成 1、1 写成 1、1 写成 0；复位时溢出位为 1 |
| `DCFG_PUSH` | 参考模型 | 每个通道；`rst` 为 1 时写入 |
| `DCFG_OVF` | 参考模型 | 队列已满时写入；写 1 清除、写 0 不变；溢出的下一拍就清除 |
| `DCFG_STAT` | 参考模型 | 每一位为 0 和为 1；写 1 到只读位 |
| `DCFG_COUNT` | 参考模型 | 两个通道取不同的值 |
| `DCFG_ERR` | 断言 | 两种错误各自出现、同时出现 |
| `DCFG_EVT_ERR` | 参考模型 | 两种错误同拍、先后出现；错误位已经为 1 时再次溢出 |
| `DCFG_EVT` | 断言 | 每个通道的每种停顿 |
