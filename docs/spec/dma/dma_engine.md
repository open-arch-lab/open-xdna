# `dma_engine`：DMA 引擎

> 状态：已冻结 ｜ 架构文档：[DMA 微架构](../../arch/dma-uarch.md)

## 1. 功能概述

![dma_engine 框图](fig/dma_engine/dma-engine-block.png)

读图提示：右侧上下两组分别是两个 S2MM 通道和两个 MM2S 通道，每个通道有自己的任务队列、控制、地址生成、数据通路和令牌，互相独立。左侧的 BD 存储和寄存器由四个通道共享。

`dma_engine` 是 Compute Tile 的 DMA：2 个 S2MM 通道从 stream 收数据写进数据存储，2 个 MM2S 通道从数据存储读数据送往 stream。软件把要搬的地址、长度和锁写进 BD，再把起始 BD 写进通道的任务队列，之后由硬件完成。它是集成模块，自己没有逻辑，各部分的行为由各自的 spec 规定。

**不负责**：存储的仲裁，由 [`ct_dm_arb`](../ct/ct_dm_arb.md) 负责；锁，由 [`ct_lock`](../ct/ct_lock.md) 负责；按 TLAST 结束、乱序、压缩，本版不实现，启用它们的任务会报错。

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

**`oxd_bank_req_t`** — 不需要提交位的请求方（DMA 通道、配置访问）对数据存储的 128 位请求

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `req` | `[145]` | 请求有效 |
| `we` | `[144]` | 1 为写，0 为读 |
| `addr` | `[143:132]` | 存储模块内的地址 `[15:4]`，单位 16 B |
| `wmask` | `[131:128]` | 每 32 位一个写使能 |
| `wdata` | `[127:0]` | 写数据 |

**`oxd_bank_rsp_t`** — 数据存储对 `oxd_bank_req_t` 的应答

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `gnt` | `[130]` | 本拍的请求被受理 |
| `wdone` | `[129]` | 一次写已经执行，每次受理的写恰好一拍 |
| `rvalid` | `[128]` | 读数据有效，每次受理的读恰好一拍 |
| `rdata` | `[127:0]` | 读数据，随 `rvalid` 有效 |

**`dma_evt_t`** — 一个通道的事件

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `start_task` | `[7]` | 任务从队列取出 |
| `bd_done` | `[6]` | 一个 BD 完成 |
| `task_done` | `[5]` | 一个任务完成 |
| `lock_stall` | `[4]` | 正在等待锁的应答 |
| `strm_stall` | `[3]` | S2MM 可以接收而没有数据，MM2S 有数据而没有被接收 |
| `mem_stall` | `[2]` | S2MM 因行槽全部等待写出而反压，MM2S 因数据没有读回而不能送出 |
| `error` | `[1]` | 某个错误位由 0 变为 1 |
| `tok_stall` | `[0]` | 令牌还没有发出，后面的任务因此等待 |

<!-- /gen -->

### 2.2 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `col_i` | 入 | `7b` | — | — | 本 tile 的列号，填入包头和令牌。静态输入 |
| `row_i` | 入 | `5b` | — | — | 本 tile 的行号，填入包头和令牌。静态输入 |
| `s2mm_i` | 入 | `oxd_axis32_t` × `2` | — | — | 各 S2MM 通道的输入 |
| `s2mm_ready_o` | 出 | `2b` | 寄存器输出 | `0` | 各 S2MM 通道可以接收 |
| `mm2s_o` | 出 | `oxd_axis32_t` × `2` | 寄存器输出 | `0` | 各 MM2S 通道的输出 |
| `mm2s_ready_i` | 入 | `2b` | — | — | 各 MM2S 通道的下游可以接收 |
| `mem_req_o` | 出 | `oxd_bank_req_t` × `4` | 寄存器的组合 | `0` | 各通道的存储请求。`addr`、`wmask` 随 `req` 有效，`wdata` 随 `wmask` 有效 |
| `mem_rsp_i` | 入 | `oxd_bank_rsp_t` × `4` | — | — | 存储对各通道的应答 |
| `lk_req_o` | 出 | `oxd_lock_req_t` × `4` | 寄存器的组合 | `0` | 各通道的锁请求 |
| `lk_gnt_i` | 入 | `4b` | — | — | 各通道的锁应答 |
| `lk_pend_i` | 入 | `4b` | — | — | 锁模块还可能给出迟到的应答 |
| `tok_o` | 出 | `oxd_axis32_t` × `4` | 寄存器的组合 | `0` | 各通道的令牌包 |
| `tok_ready_i` | 入 | `4b` | — | — | 令牌包的字被取走 |
| `cfg_req_i` | 入 | `2b` | — | — | 配置访问请求，依次给 `dma_bd_store`、`dma_cfg` |
| `cfg_we_i` | 入 | `1b` | — | — | 1 为写，0 为读 |
| `cfg_addr_i` | 入 | `20b` | — | — | tile 内字节偏移 |
| `cfg_wdata_i` | 入 | `32b` | — | — | 写数据 |
| `cfg_ack_o` | 出 | `2b` | 寄存器输出 | `0` | 配置访问完成，次序同 `cfg_req_i` |
| `cfg_rdata_o` | 出 | `32b` × `2` | 寄存器输出 | `0` | 读数据，次序同 `cfg_req_i` |
| `err_o` | 出 | `4b` | 寄存器的组合 | `0` | 各通道有错误位为 1 |
| `evt_o` | 出 | `dma_evt_t` × `4` | 寄存器输出 | `0` | 各通道的事件 |

<!-- /gen -->

通道编号 0、1 是 S2MM 通道 0、1，编号 2、3 是 MM2S 通道 0、1，所有按通道排列的端口都使用这个次序。配置口的地址范围见 [`dma_bd_store`](dma_bd_store.md) 和 [`dma_cfg`](dma_cfg.md)。

### 2.3 实例

<!-- gen:instances -->

| 实例 | 模块 | 参数 | 作用 |
| --- | --- | --- | --- |
| `u_bd` | `dma_bd_store` | — | BD 的存储和装载 |
| `u_cfg` | `dma_cfg` | — | 通道寄存器 |
| `u_tq` × 4 | `oxd_fifo` | `WIDTH=13`、`DEPTH=4`、`LAT=1` | 任务队列 |
| `u_ctl` × 4 | `dma_chan_ctrl` | — | 通道控制 |
| `u_ag` × 4 | `dma_agen` | — | 地址生成 |
| `u_s2` × 2 | `dma_s2mm_dp` | — | S2MM 数据通路，通道 0、1 |
| `u_m2` × 2 | `dma_mm2s_dp` | — | MM2S 数据通路，通道 2、3 |
| `u_tok` × 4 | `dma_token` | — | 令牌 |

<!-- /gen -->

### 2.4 连线

<!-- gen:connect -->

| 来源 | 去向 | 说明 |
| --- | --- | --- |
| `clk` | `*.clk` |  |
| `rst_n` | `*.rst_n` |  |
| `col_i` | `*.col_i` |  |
| `row_i` | `*.row_i` |  |
| `0` | `u_ctl[c].mm2s_i`、`u_tok[c].mm2s_i` | c = 0 到 1 |
| `1` | `u_ctl[c].mm2s_i`、`u_tok[c].mm2s_i` | c = 2 到 3 |
| `0` | `u_tok[c*2].ch_i` | c = 0 到 1 |
| `1` | `u_tok[c*2+1].ch_i` | c = 0 到 1 |
| `cfg_req_i[0]` | `u_bd.cfg_req_i` |  |
| `cfg_req_i[1]` | `u_cfg.cfg_req_i` |  |
| `cfg_we_i` | `*.cfg_we_i` |  |
| `cfg_addr_i` | `*.cfg_addr_i` |  |
| `cfg_wdata_i` | `*.cfg_wdata_i` |  |
| `u_bd.cfg_ack_o` | `cfg_ack_o[0]` |  |
| `u_cfg.cfg_ack_o` | `cfg_ack_o[1]` |  |
| `u_bd.cfg_rdata_o` | `cfg_rdata_o[0]` |  |
| `u_cfg.cfg_rdata_o` | `cfg_rdata_o[1]` |  |
| `u_cfg.tq_push_o[c]` | `u_tq[c].in_valid_i` | c = 0 到 3 |
| `u_cfg.tq_task_o` | `u_tq[c].in_data_i` | c = 0 到 3 |
| `u_cfg.rst_req_o[c]` | `u_tq[c].clr_i`、`u_ctl[c].rst_req_i` | c = 0 到 3 |
| `u_tq[c].in_ready_o` | `u_cfg.tq_ready_i[c]` | c = 0 到 3 |
| `u_tq[c].count_o` | `u_cfg.tq_count_i[c]` | c = 0 到 3 |
| `u_tq[c].out_valid_o` | `u_ctl[c].tq_valid_i` | c = 0 到 3 |
| `u_tq[c].out_data_o` | `u_ctl[c].tq_task_i` | c = 0 到 3 |
| `u_ctl[c].tq_pop_o` | `u_tq[c].out_ready_i` | c = 0 到 3 |
| `u_cfg.ctl_o[c]` | `u_ctl[c].ctl_i` | c = 0 到 3 |
| `u_ctl[c].bd_req_o` | `u_bd.req_i[c]` | c = 0 到 3 |
| `u_ctl[c].bd_id_o` | `u_bd.id_i[c]` | c = 0 到 3 |
| `u_bd.gnt_o[c]` | `u_ctl[c].bd_gnt_i` | c = 0 到 3 |
| `u_bd.valid_o[c]` | `u_ctl[c].bd_valid_i` | c = 0 到 3 |
| `u_bd.bd_o` | `*.bd_i` |  |
| `u_ctl[c].load_o` | `u_ag[c].load_i` | c = 0 到 3 |
| `u_ctl[c].load_rec_o` | `u_ag[c].rec_i` | c = 0 到 3 |
| `u_ctl[c+2].load_o` | `u_m2[c].load_i` | c = 0 到 1 |
| `u_ctl[c+2].load_rec_o` | `u_m2[c].load_rec_i` | c = 0 到 1 |
| `u_ctl[c].run_o` | `u_ag[c].run_i` | c = 0 到 3 |
| `u_ctl[c].flush_o` | `u_ag[c].clr_i` | c = 0 到 3 |
| `u_ag[c].seg_o` | `u_ctl[c].seg_i` | c = 0 到 3 |
| `u_ag[c].seg_o` | `u_s2[c].seg_i` | c = 0 到 1 |
| `u_ag[c+2].seg_o` | `u_m2[c].seg_i` | c = 0 到 1 |
| `u_s2[c].seg_ready_o` | `u_ag[c].seg_ready_i`、`u_ctl[c].seg_ready_i` | c = 0 到 1 |
| `u_m2[c].seg_ready_o` | `u_ag[c+2].seg_ready_i`、`u_ctl[c+2].seg_ready_i` | c = 0 到 1 |
| `u_s2[c].seg_done_o` | `u_ctl[c].seg_done_i` | c = 0 到 1 |
| `u_s2[c].seg_rec_o` | `u_ctl[c].seg_rec_i` | c = 0 到 1 |
| `u_m2[c].seg_done_o` | `u_ctl[c+2].seg_done_i` | c = 0 到 1 |
| `u_m2[c].seg_rec_o` | `u_ctl[c+2].seg_rec_i` | c = 0 到 1 |
| `0` | `u_ctl[c].strm_done_i`、`u_ctl[c].strm_rec_i` | S2MM 不使用；c = 0 到 1 |
| `u_m2[c].strm_done_o` | `u_ctl[c+2].strm_done_i` | c = 0 到 1 |
| `u_m2[c].strm_rec_o` | `u_ctl[c+2].strm_rec_i` | c = 0 到 1 |
| `u_ctl[c].flush_o` | `u_s2[c].flush_i` | c = 0 到 1 |
| `u_ctl[c+2].flush_o` | `u_m2[c].flush_i` | c = 0 到 1 |
| `u_ctl[c+2].close_o` | `u_m2[c].close_i` | c = 0 到 1 |
| `u_s2[c].idle_o` | `u_ctl[c].dp_idle_i` | c = 0 到 1 |
| `u_m2[c].idle_o` | `u_ctl[c+2].dp_idle_i` | c = 0 到 1 |
| `s2mm_i[c]` | `u_s2[c].in_i` | c = 0 到 1 |
| `u_s2[c].in_ready_o` | `s2mm_ready_o[c]` | c = 0 到 1 |
| `u_m2[c].out_o` | `mm2s_o[c]` | c = 0 到 1 |
| `mm2s_ready_i[c]` | `u_m2[c].out_ready_i` | c = 0 到 1 |
| `u_s2[c].mem_req_o` | `mem_req_o[c]` | c = 0 到 1 |
| `u_m2[c].mem_req_o` | `mem_req_o[c+2]` | c = 0 到 1 |
| `mem_rsp_i[c]` | `u_s2[c].mem_rsp_i` | c = 0 到 1 |
| `mem_rsp_i[c+2]` | `u_m2[c].mem_rsp_i` | c = 0 到 1 |
| `u_ctl[c].lk_req_o` | `lk_req_o[c]` | c = 0 到 3 |
| `lk_gnt_i[c]` | `u_ctl[c].lk_gnt_i` | c = 0 到 3 |
| `lk_pend_i[c]` | `u_ctl[c].lk_pend_i` | c = 0 到 3 |
| `u_ctl[c].tok_set_o` | `u_tok[c].set_i` | c = 0 到 3 |
| `u_ctl[c].tok_cid_o` | `u_tok[c].cid_i` | c = 0 到 3 |
| `u_tok[c].pend_o` | `u_ctl[c].tok_pend_i` | c = 0 到 3 |
| `u_tok[c].done_o` | `u_ctl[c].tok_done_i` | c = 0 到 3 |
| `u_tok[c].tok_o` | `tok_o[c]` | c = 0 到 3 |
| `tok_ready_i[c]` | `u_tok[c].tok_ready_i` | c = 0 到 3 |
| `u_ctl[c].st_o` | `u_cfg.st_i[c]` | c = 0 到 3 |
| `u_s2[c].starve_o` | `u_cfg.strm_stall_i[c]` | c = 0 到 1 |
| `u_s2[c].blocked_o` | `u_cfg.mem_stall_i[c]` | c = 0 到 1 |
| `u_m2[c].blocked_o` | `u_cfg.strm_stall_i[c+2]` | c = 0 到 1 |
| `u_m2[c].starve_o` | `u_cfg.mem_stall_i[c+2]` | c = 0 到 1 |
| `u_s2[c].count_o` | `u_cfg.count_i[c]` | c = 0 到 1 |
| `u_cfg.err_o` | `err_o` |  |
| `u_ctl[c].evt_start_o` | `evt_o[c].start_task` | c = 0 到 3 |
| `u_ctl[c].evt_bd_o` | `evt_o[c].bd_done` | c = 0 到 3 |
| `u_ctl[c].evt_task_o` | `evt_o[c].task_done` | c = 0 到 3 |
| `u_cfg.evt_lock_o[c]` | `evt_o[c].lock_stall` | c = 0 到 3 |
| `u_cfg.evt_strm_o[c]` | `evt_o[c].strm_stall` | c = 0 到 3 |
| `u_cfg.evt_mem_o[c]` | `evt_o[c].mem_stall` | c = 0 到 3 |
| `u_cfg.evt_err_o[c]` | `evt_o[c].error` | c = 0 到 3 |
| `u_cfg.evt_tok_o[c]` | `evt_o[c].tok_stall` | c = 0 到 3 |

<!-- /gen -->

<!-- gen:open -->

| 端口 | 原因 |
| --- | --- |
| `u_ctl[0].close_o` | S2MM 不使用 |
| `u_ctl[1].close_o` | S2MM 不使用 |

<!-- /gen -->

## 3. 环境假设

配置口遵守 [`CFG_ENV_HOLD` 和 `CFG_ENV_ADDR`](../conventions.md#模块配置口)。 全部 stream 输入遵守 [`HS_HOLD` 和 `HS_NO_WAIT`](../conventions.md#validready-握手)。

- **`DMAE_ENV_MEM`**：存储的应答遵守 [`S2DP_ENV_MEM`](dma_s2mm_dp.md#3-环境假设) 和 [`M2DP_ENV_MEM`](dma_mm2s_dp.md#3-环境假设)。
- **`DMAE_ENV_LOCK`**：锁的应答遵守 [`CHCT_ENV_LOCK`](dma_chan_ctrl.md#3-环境假设)。
- **`DMAE_ENV_STATIC`**：`col_i` 和 `row_i` 从第一个复位拍的下一拍起，只在上一拍的 `rst_n` 为 0 时可以改变。
- **`DMAE_ENV_BD`**：软件不改写排队或正在执行的任务会用到的 BD。

## 4. 行为

§2.3 的实例按 §2.4 的连线组成 `dma_engine`，除此之外没有逻辑。

### 4.1 推论

下面的性质由各子模块的规则推出，在整个模块上检查：

- **`DMAE_COPY`**：一个 BD 完成时，S2MM 收到的第 k 个字已经写到 [`AGEN_ADDR`](dma_agen.md#42-每个字的地址) 给出的第 k 个地址；MM2S 送出的第 k 个字等于从这个地址读到的值。BD 之外的地址不变。
- **`DMAE_SEQ`**：同一通道的 BD 按任务的次序、链的次序和重复的次序执行。
- **`DMAE_LOCK`**：获得一个 BD 的 acquire 之前，不访问它的缓冲区；release 执行时，对它的缓冲区的访问全部完成。由 `CHCT_NO_EARLY` 和 `CHCT_SAFE_REL` 推出。
- **`DMAE_INDEP`**：四个通道除了共享 BD 装载和存储带宽之外互不影响：一个通道停在锁、反压或错误上时，其他通道照常完成。

## 5. 复位与异常

`rst_n` 复位整个引擎：BD 和通道寄存器清零，任务、记录、行槽和令牌丢弃。通道软复位只影响一个通道，过程见 [`CHCT_RST`](dma_chan_ctrl.md#46-中止和软复位)，不影响 BD 的内容、锁值和存储的内容。

出错的通道停在中止状态，软件应当作废这次运行的结果，并复位整个分区后重新开始。

## 6. 时序

没有冲突、锁立即成功时，从入队脉冲（第 0 拍）算起：

| 事件 | 有 acquire | 没有 acquire |
|---|---:|---:|
| S2MM 可以收第一个字 | 第 6 拍 | 第 4 拍 |
| MM2S 的第一个字出现在 stream 上 | 第 10 拍 | 第 8 拍 |

相邻两个 BD 之间 stream 上的空拍，L 是每个 BD 的字数：

| 情形 | S2MM | MM2S |
|---|---:|---:|
| 带锁，每段 4 个字，L ≥ 12 | 8 | 0 |
| 带锁，每段 4 个字，L = 8 | 8 | 2 |
| 带锁，每段 4 个字，L = 4 | 8 | 5 |
| 带锁，每段 1 个字 | 8 | 8 |
| 不带锁，每段 4 个字，L ≥ 8 | 0 | 0 |
| 不带锁，每段 1 个字，L ≥ 4 | 2 | 2 |

- **`DMAE_TIMING`**：在上述条件下，拍数必须等于两张表中的值。

输入端口到输出端口之间没有组合路径，全部输出都由寄存器得到。

## 7. 未定义行为

- 违反配置口、stream 口、`DMAE_ENV_MEM`、`DMAE_ENV_LOCK` 或 `DMAE_ENV_STATIC` 时，从下一拍起到下一个复位拍为止，全部输出和状态未定义。
- 违反 `DMAE_ENV_BD` 时，使用这个 BD 的任务搬运哪些字未定义，其他通道不受影响。

## 8. 验证对应表

共同约定中的 [`CFG_` 规则](../conventions.md#模块配置口)也在本模块上检查。 共同约定中的 [`HS_` 规则](../conventions.md#validready-握手)也在本模块上检查。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `DMAE_ENV_MEM` | 激励约束 | 无冲突、随机冲突 |
| `DMAE_ENV_LOCK` | 激励约束 | 锁立即成功、长时间等待 |
| `DMAE_ENV_STATIC` | 激励约束 | 不同的行列号 |
| `DMAE_ENV_BD` | 激励约束 | 收到令牌后改写 BD，再次启动 |
| `DMAE_COPY` | 参考模型 | 随机的合法 BD；两个 BD 乒乓；四个通道同时工作 |
| `DMAE_SEQ` | 参考模型 | 链、重复、迭代的组合；连续多个任务，带和不带令牌交替 |
| `DMAE_LOCK` | 断言 | 与 core 交替使用同一块缓冲区 |
| `DMAE_INDEP` | 定向测试 | 一个通道依次停在每一种原因上 |
| `DMAE_TIMING` | 定向测试 | 两张表的每一格 |
