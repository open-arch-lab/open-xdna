# `dma_chan_ctrl`：DMA 通道控制

> 状态：已冻结 ｜ 架构文档：[DMA 微架构 §2.3](../../arch/dma-uarch.md#23-通道控制-dma_chan_ctrl)、[§2.7](../../arch/dma-uarch.md#27-锁请求口)

## 1. 功能概述

![dma_chan_ctrl 框图](fig/dma_chan_ctrl/dma-chan-ctrl-block.png)

读图提示：左侧的前段决定接下来搬哪个 BD，右侧的后段等已经开始的 BD 完成，中间的在途记录把两者连起来。锁请求口由两段共用。

`dma_chan_ctrl` 按任务和 BD 链的次序推进一个通道，并保证锁操作、数据和完成通知的先后关系：

- **前段**从任务队列取出任务，依次装载 BD、获得锁、让地址生成器切段。
- **后段**按 BD 的先后，等它的存储访问全部完成后放锁，再宣布它完成；任务的最后一个 BD 完成时，任务完成，需要时发令牌。

前段不等后段：上一个 BD 的数据还在路上，下一个 BD 就可以开始。同时在途的 BD 最多 `DMA_INFLIGHT` 个。

S2MM 和 MM2S 通道使用同一个模块，由静态输入 `mm2s_i` 区分。

**不负责**：算地址和搬数据；按 TLAST 结束、乱序和压缩，本版只检查并拒绝这些模式。

## 2. 接口

### 2.1 参数

<!-- gen:parameters -->

| 参数 | 类型 | 默认值 | 支持的值 | 说明 |
| --- | --- | --- | --- | --- |
| `DMA_INFLIGHT` | `int` | `2` | `2` | 在途 BD 的个数 |

<!-- /gen -->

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

**`dma_bd_t`** — 装载到通道中的 BD。没有写明的字段与寄存器中的编码相同

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `bad` | `[127]` | BD 无效：`valid_bd` 为 0，或长度为 0 |
| `addr` | `[126:113]` | 起始地址，单位为字，已经加上迭代偏移 |
| `len` | `[112:99]` | 字数 |
| `s0` | `[98:86]` | 第 0 维步长减 1 |
| `s1` | `[85:73]` | 第 1 维步长减 1 |
| `s2` | `[72:60]` | 第 2 维步长减 1 |
| `w0` | `[59:52]` | 第 0 维的字数，0 为不回绕 |
| `w1` | `[51:44]` | 第 1 维的步数，0 为不回绕 |
| `pkt` | `[43]` | MM2S 在数据之前发包头 |
| `ooo_id` | `[42:37]` | 填入包头的乱序 BD 号 |
| `pkt_id` | `[36:32]` | 包头的 stream ID |
| `pkt_type` | `[31:29]` | 包头的类型 |
| `no_tlast` | `[28]` | MM2S 的最后一个字不带 TLAST |
| `chain` | `[27]` | 有后继 BD |
| `next` | `[26:23]` | 后继 BD 的编号 |
| `rel_val` | `[22:16]`（有符号） | release 的增量，0 为不做 release |
| `rel_id` | `[15:12]` | release 的锁号 |
| `acq` | `[11]` | 先做 acquire |
| `acq_val` | `[10:4]`（有符号） | acquire 的比较值 |
| `acq_id` | `[3:0]` | acquire 的锁号 |

**`dma_seg_t`** — 一个段，即同一行内连续的 1 到 4 个字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `valid` | `[21]` | 有一个段 |
| `row` | `[20:9]` | 行号，单位 16 B，随 `valid` 有效 |
| `lane` | `[8:7]` | 第一个字在行内的位置，随 `valid` 有效 |
| `len` | `[6:4]` | 字数，1 到 4，随 `valid` 有效 |
| `rec` | `[3:2]` | 所属 BD 的在途记录号，随 `valid` 有效 |
| `first` | `[1]` | BD 的第一个段，随 `valid` 有效 |
| `last` | `[0]` | BD 的最后一个段，随 `valid` 有效 |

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

### 2.3 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `mm2s_i` | 入 | `1b` | — | — | 通道的方向，1 为 MM2S。静态输入 |
| `ctl_i` | 入 | `dma_ctl_t` | — | — | 通道控制寄存器 |
| `rst_req_i` | 入 | `1b` | — | — | 请求通道软复位，单拍脉冲 |
| `tq_valid_i` | 入 | `1b` | — | — | 任务队列非空 |
| `tq_task_i` | 入 | `dma_task_t` | — | — | 队首的任务，随 `tq_valid_i` 有效 |
| `tq_pop_o` | 出 | `1b` | 组合输出 | `0` | 取出队首的任务 |
| `bd_req_o` | 出 | `1b` | 组合输出 | `0` | BD 装载请求 |
| `bd_id_o` | 出 | `4b` | 组合输出 | `0` | 要装载的 BD 编号，随 `bd_req_o` 有效 |
| `bd_gnt_i` | 入 | `1b` | — | — | 装载请求在本拍受理 |
| `bd_valid_i` | 入 | `1b` | — | — | 装载的结果有效 |
| `bd_i` | 入 | `dma_bd_t` | — | — | 装载的结果，随 `bd_valid_i` 有效 |
| `load_o` | 出 | `1b` | 组合输出 | `0` | 把 `bd_i` 装入地址生成器和数据通路 |
| `load_rec_o` | 出 | `2b` | 寄存器的组合 | `0` | 这个 BD 的在途记录号，随 `load_o` 有效 |
| `run_o` | 出 | `1b` | 寄存器的组合 | `0` | 允许地址生成器送出段 |
| `seg_i` | 入 | `dma_seg_t` | — | — | 地址生成器当前的段 |
| `seg_ready_i` | 入 | `1b` | — | — | 数据通路可以接收一个段 |
| `seg_done_i` | 入 | `1b` | — | — | 一个段的存储访问完成，单拍脉冲 |
| `seg_rec_i` | 入 | `2b` | — | — | 完成的段所属的记录号，随 `seg_done_i` 有效 |
| `strm_done_i` | 入 | `1b` | — | — | MM2S：一个 BD 的最后一个字已经握手，单拍脉冲 |
| `strm_rec_i` | 入 | `2b` | — | — | 这个 BD 的记录号，随 `strm_done_i` 有效 |
| `lk_req_o` | 出 | `oxd_lock_req_t` | 寄存器的组合 | `0` | 锁请求 |
| `lk_gnt_i` | 入 | `1b` | — | — | 锁应答 |
| `lk_pend_i` | 入 | `1b` | — | — | 锁模块还可能给出迟到的应答 |
| `tok_set_o` | 出 | `1b` | 寄存器的组合 | `0` | 一个要发令牌的任务在本拍完成 |
| `tok_cid_o` | 出 | `8b` | 寄存器输出 | `0` | 令牌使用的 `controller_id` |
| `tok_pend_i` | 入 | `1b` | — | — | 有令牌还没有发出 |
| `tok_done_i` | 入 | `1b` | — | — | 令牌包的最后一个字在本拍握手 |
| `flush_o` | 出 | `1b` | 组合输出 | `0` | 软复位进行中，数据通路丢弃全部内容 |
| `close_o` | 出 | `1b` | 寄存器的组合 | `0` | 因错误中止并且没有在途的 BD，数据通路结束没有发完的包 |
| `dp_idle_i` | 入 | `1b` | — | — | 数据通路没有未了结的事 |
| `st_o` | 出 | `dma_st_t` | 组合输出 | `0` | 状态 |
| `evt_start_o` | 出 | `1b` | 寄存器输出 | `0` | 任务从队列取出，单拍脉冲 |
| `evt_bd_o` | 出 | `1b` | 寄存器输出 | `0` | 一个 BD 完成，单拍脉冲 |
| `evt_task_o` | 出 | `1b` | 寄存器输出 | `0` | 一个任务完成，单拍脉冲 |

<!-- /gen -->

## 3. 环境假设

- **`CHCT_ENV_STATIC`**：`mm2s_i` 从第一个复位拍的下一拍起，只在上一拍的 `rst_n` 为 0 时可以改变。`mm2s_i` 为 0 的拍，`strm_done_i` 为 0。
- **`CHCT_ENV_BD`**：`bd_gnt_i` 只能在 `bd_req_o` 为 1 的拍为 1。第 t 拍 `bd_gnt_i` 为 1 时，第 t + 1 拍的 `bd_valid_i` 为 1；其他拍 `bd_valid_i` 为 0。
- **`CHCT_ENV_SEG`**：`seg_i` 由遵守 [`dma_agen`](dma_agen.md) 规则的地址生成器给出，它的 `load_i`、`rec_i`、`run_i`、`clr_i`、`seg_ready_i` 依次接 `load_o`、`load_rec_o`、`run_o`、`flush_o`、`seg_ready_i`。
- **`CHCT_ENV_DONE`**：每个被接收的段，在接收之后得到恰好一次 `seg_done_i`，`seg_rec_i` 等于这个段的 `rec`。软复位期间丢弃的段可以没有。
- **`CHCT_ENV_STRM`**：MM2S 的每个 BD，在它的全部段被接收并完成之后，得到恰好一次 `strm_done_i`。软复位期间丢弃的 BD 可以没有。
- **`CHCT_ENV_LOCK`**：第 t 拍 `lk_req_o.req` 为 1，并且这个请求在第 t 拍执行时，第 t + 1 拍的 `lk_gnt_i` 为 1；其他情形 `lk_gnt_i` 为 0。一个请求从发出到撤销最多执行一次，执行之后继续保持也不再执行，见 [`LOCK_ONCE`](../ct/ct_lock.md#4-行为)。`lk_pend_i` 等于上一拍的 `lk_req_o.req`。
- **`CHCT_ENV_TOK`**：复位拍的下一拍 `tok_pend_i` 为 0。其他拍的下一拍，如果这一拍的 `tok_set_o` 为 1，或者 `tok_pend_i` 为 1 而 `tok_done_i` 为 0，`tok_pend_i` 为 1，否则为 0。`tok_done_i` 只能在 `tok_pend_i` 为 1 的拍为 1。
- **`CHCT_ENV_RST`**：`rst_req_i` 为单拍脉冲。`flush_o` 一直为 1 时，`dp_idle_i` 是否变为 1 取决于下游是否接收，没有时间上限。

## 4. 行为

### 4.1 状态

| 状态 | 位宽 | 复位值 | 含义 |
|---|---:|---|---|
| `st` | 枚举 | `IDLE` | 前段的状态：`IDLE`、`LOAD`、`CALC`、`ACQ`、`RUN`、`STOP` |
| `t_bd`、`t_tok`、`rep` | 4b、1b、8b | 0 | 当前任务的起始 BD、是否发令牌、剩余的重复次数 |
| `nxt` | 4b | 0 | 下一个要装载的 BD |
| `cid` | 8b | 0 | 当前任务使用的 `controller_id` |
| `tw` | 1b | 0 | 带令牌的任务已经离开前段，令牌还没有发完 |
| `rec[r]` | 见下表 | 空 | 在途记录，共 `DMA_INFLIGHT` 条，按编号循环使用 |
| `cur` | 2b | 0 | 最近分配的记录 |
| `wp`、`rp`、`cp` | 各 2b | 0 | 下一条要分配的记录、最老的还没有放锁的记录、最老的记录 |
| `gap` | 1b | 0 | 上一拍看到了锁应答，本拍不发请求 |
| `rbusy` | 1b | 0 | 软复位进行中 |
| `inv` | 1b | 0 | 错误位 |
| `cur_bd` | 4b | 0 | 最近一次装载的 BD |

每条记录的字段：

| 字段 | 含义 |
|---|---|
| `val` | 记录在使用 |
| `sd` | 全部段已经被接收 |
| `pend` | 已经接收、还没有完成的段数 |
| `rel` | 已经放锁，或不需要放锁而已经越过 |
| `strm` | MM2S 的最后一个字已经握手 |
| `rel_id`、`rel_val` | release 的锁号和增量 |
| `last`、`tok` | 是任务的最后一个 BD；任务要发令牌 |

指针的加 1 按 `DMA_INFLIGHT` 回绕。**有空闲记录**是指 `rec[wp].val` 为 0。

### 4.2 取出任务

- **`CHCT_TAKE`**：`tq_pop_o` 等于 `st` 为 `IDLE`、`tq_valid_i` 为 1、`tw` 为 0、`rbusy` 为 0 四者同时成立。`tq_pop_o` 为 1 的拍取出队首的任务，从下一拍起 `t_bd`、`t_tok`、`rep` 等于它的字段，`cid` 等于 `ctl_i.cid`。
- **`CHCT_MODE`**：取出任务的拍，`ctl_i` 的 `comp`、`ooo` 任意一个为 1，或 `fot` 不为 0 时，任务**不成立**，不装载 BD。

### 4.3 前段

- **`CHCT_BDREQ`**：下面两种情形之一成立，并且有空闲记录时，`bd_req_o` 为 1；其他情形为 0。
  1. `st` 为 `LOAD`，`bd_id_o` 等于 `nxt`；
  2. 本拍取出了一个成立的任务，`bd_id_o` 等于 `tq_task_i.bd`。
- **`CHCT_FRONT`**：第 t + 1 拍的 `st` 由第 t 拍决定，自上而下取第一个成立的行，没有列出的情形不变：

| 第 t 拍的 `st` | 第 t 拍的情形 | 第 t + 1 拍的 `st` | 其他动作 |
|---|---|---|---|
| 任意 | `rst_n` = 0，或 `rst_req_i` = 1 | `IDLE` | — |
| `IDLE` | 取出的任务不成立 | `STOP` | 置错误位 |
| `IDLE` | 取出任务，`bd_gnt_i` = 1 | `CALC` | 分配记录 |
| `IDLE` | 取出任务，`bd_gnt_i` = 0 | `LOAD` | `nxt` = `tq_task_i.bd` |
| `LOAD` | `bd_gnt_i` = 1 | `CALC` | 分配记录 |
| `CALC` | `bd_i.bad` = 1 | `STOP` | 置错误位，释放记录 `cur` |
| `CALC` | `bd_i.acq` = 1 | `ACQ` | 填写记录 `cur` |
| `CALC` | 其他 | `RUN` | 填写记录 `cur` |
| `ACQ` | acquire 得到应答 | `RUN` | — |
| `RUN` | 接收了最后一个段，有后继 | `LOAD` | 见 `CHCT_NEXT` |
| `RUN` | 接收了最后一个段，没有后继 | `IDLE` | `t_tok` 为 1 时 `tw` = 1 |

- **`CHCT_NEXT`**：BD 的后继由装载时的字段决定：`chain` 为 1 时是 `next`；否则 `rep` 不为 0 时是 `t_bd`，并且 `rep` 减 1；两者都不成立时没有后继。有后继时，`nxt` 等于后继的编号。
- **`CHCT_LOAD`**：`load_o` 等于 `st` 为 `CALC` 且 `bd_i.bad` 为 0；`load_rec_o` 等于 `cur`。
- **`CHCT_RUN`**：`run_o` 等于 `st` 为 `RUN`。
- **`CHCT_TW`**：第 t 拍 `tok_done_i` 为 1 时，第 t + 1 拍的 `tw` 为 0。

**接收了一个段**是指 `seg_i.valid` 和 `seg_ready_i` 都为 1。

### 4.4 在途记录

- **`CHCT_ALLOC`**：第 t 拍 `bd_gnt_i` 为 1 时，第 t + 1 拍的 `rec[wp].val` 为 1，其余字段为 0，`cur` 等于第 t 拍的 `wp`，`wp` 加 1，`cur_bd` 等于第 t 拍的 `bd_id_o`。
- **`CHCT_FILL`**：第 t 拍 `load_o` 为 1 时，第 t + 1 拍 `rec[cur]` 的 `rel_id`、`rel_val` 等于 `bd_i` 的对应字段，`last` 在没有后继时为 1，`tok` 等于 `t_tok`。
- **`CHCT_PEND`**：接收一个段时，它的记录的 `pend` 加 1；`seg_done_i` 为 1 时，记录 `seg_rec_i` 的 `pend` 减 1；两者同拍并且是同一条记录时不变。接收的段带 `last` 时，它的记录的 `sd` 变为 1。
- **`CHCT_STRM`**：`strm_done_i` 为 1 时，记录 `strm_rec_i` 的 `strm` 变为 1。

对 `val` 为 0 的记录，`CHCT_PEND` 和 `CHCT_STRM` 不起作用。

### 4.5 放锁和完成

记录 r **存储侧完成**，是指 `val`、`sd` 都为 1，并且 `pend` 为 0。

- **`CHCT_REL`**：记录 `rp` 存储侧完成并且它的 `rel` 为 0 时：`rel_val` 为 0，则下一拍 `rel` 为 1、`rp` 加 1；`rel_val` 不为 0，则发出 release 请求，得到应答的下一拍 `rel` 为 1、`rp` 加 1。`DMA_INFLIGHT` 条记录都在使用并且 `rel` 都为 1 时，`rp` 等于 `cp`，停在那里，直到这条记录完成、重新分配并且再次满足上面的条件。
- **`CHCT_ACQ`**：`st` 为 `ACQ` 并且 `rp` 等于 `cur` 时，发出 acquire 请求。`rp` 等于 `cur` 表示更早的 BD 都已经放锁。
- **`CHCT_LKREQ`**：`lk_req_o.req` 为 1，当且仅当 `gap` 为 0，并且 `CHCT_REL` 或 `CHCT_ACQ` 要求发出请求。两者不会同时成立。有效时的字段由下表决定，无效时未定义：

| | `op` | `id` | `val` | `tag` |
|---|---|---|---|---|
| release | `OXD_LOCK_REL` | `rec[rp].rel_id` | `rec[rp].rel_val` | `rp` |
| acquire | `OXD_LOCK_ACQ` | 装载的 `acq_id` | 装载的 `acq_val` | `cur` |

- **`CHCT_LKACK`**：第 t 拍的 `lk_req_o.req` 和 `lk_gnt_i` 都为 1 时，请求得到应答，第 t + 1 拍的 `gap` 为 1；其他情形下一拍的 `gap` 为 0。`lk_req_o.req` 为 0 时的 `lk_gnt_i` 忽略。
- **`CHCT_DONE`**：记录 `cp` 的 `val` 和 `rel` 都为 1，并且 `mm2s_i` 为 0 或 `strm` 为 1 的拍，这个 **BD 完成**：下一拍 `rec[cp].val` 为 0，`cp` 加 1。它的 `last` 为 1 时，同一拍**任务完成**。
- **`CHCT_TOKSET`**：任务完成并且记录的 `tok` 为 1 的拍，`tok_set_o` 为 1；其他拍为 0。`tok_cid_o` 等于 `cid`。
- **`CHCT_EVT`**：第 t 拍取出任务、BD 完成、任务完成时，第 t + 1 拍的 `evt_start_o`、`evt_bd_o`、`evt_task_o` 分别为 1；其他拍为 0。

### 4.6 中止和软复位

- **`CHCT_STOP`**：`st` 为 `STOP` 时，前段不再工作，更早的记录照常放锁和完成。`close_o` 等于 `st` 为 `STOP` 且全部记录的 `val` 为 0。
- **`CHCT_FLUSH`**：`flush_o` 等于 `rst_req_i` 或 `rbusy`。
- **`CHCT_RST`**：第 t 拍 `rst_req_i` 为 1 时，这一拍的取出、受理、应答和完成照常生效，第 t + 1 拍起：`st` 为 `IDLE`，全部记录的 `val` 为 0，`wp`、`rp`、`cp`、`tw`、`gap` 为 0，`rbusy` 为 1。
- **`CHCT_RST_END`**：第 t 拍 `rbusy` 为 1、`rst_req_i` 为 0、`lk_pend_i` 为 0、`dp_idle_i` 为 1、`tok_pend_i` 为 0 时，第 t + 1 拍的 `rbusy` 和 `inv` 为 0。
- **`CHCT_ERR`**：`CHCT_FRONT` 中“置错误位”的拍，下一拍起 `inv` 为 1，直到 `CHCT_RST_END` 或 `rst_n` 复位。`rst_req_i` 为 1 的拍取表中第一行，所以这一拍不置错误位，原来的 `inv` 不变。

### 4.7 状态输出

- **`CHCT_ST`**：`st_o` 的字段由本拍的状态决定：

| 字段 | 值 |
|---|---|
| `status` | `st` 为 `STOP` 时为 3；否则有记录正在搬数据时为 2；否则 `busy` 为 1 时为 1；否则为 0 |
| `lk_acq`、`lk_rel` | `lk_req_o.req` 为 1，并且 `op` 分别是 acquire、release |
| `tok` | `tok_pend_i` 和 `tq_valid_i` 都为 1 |
| `bd_inv` | `inv` |
| `busy` | `rbusy`、`tw`、`tok_pend_i` 任意一个为 1；或任意记录的 `val` 为 1；或 `st` 为 `LOAD`、`CALC`、`ACQ`、`RUN`；或 `st` 为 `STOP` 并且 `dp_idle_i` 为 0 |
| `cur_bd` | `cur_bd` |

记录 r 正在搬数据，是指 `val` 为 1，并且下面之一成立：r 等于 `cur` 且 `st` 为 `RUN`；`sd` 为 1 且 `pend` 不为 0；`sd` 为 1、`mm2s_i` 为 1 且 `strm` 为 0。

### 4.8 推论

- **`CHCT_LOCK_ORDER`**：同一通道的锁操作严格按 BD 的先后执行：所有更早 BD 的 release 都得到应答之后，才发出一个 BD 的 acquire。由 `CHCT_ACQ` 和 `CHCT_REL` 推出。
- **`CHCT_SAFE_REL`**：一个 BD 的 release 发出时，它和更早的 BD 的存储访问全部完成。由 `CHCT_REL` 推出。
- **`CHCT_NO_EARLY`**：获得 acquire 之前，不接收这个 BD 的任何段。由 `CHCT_RUN` 推出。
- **`CHCT_ONCE`**：每个 BD 只装载一次、只做一次 acquire 和一次 release。由 `CHCT_FRONT`、`CHCT_REL` 和 `CHCT_LKACK` 推出。
- **`CHCT_TOK_ORDER`**：令牌发出时，任务的数据已经搬完，锁已经放开。由 `CHCT_DONE` 推出。

## 5. 复位与异常

| 情形 | 行为 | 依据 |
|---|---|---|
| BD 无效 | 更早的 BD 照常完成；这个 BD 没有锁操作、数据和完成事件；通道停在 `STOP` | `CHCT_FRONT`、`CHCT_STOP` |
| 软复位时 acquire 恰好已经执行 | 锁值保持扣减后的值，应答忽略 | `CHCT_RST`、`CHCT_LKACK` |
| 软复位时任务恰好完成 | 令牌照常发出，复位等它发完才结束 | `CHCT_RST`、`CHCT_RST_END` |
| 软复位期间再次请求 | 过程继续，不重来 | `CHCT_RST_END` |
| 中止之后写入新任务 | 任务留在队列中，不执行 | `CHCT_TAKE` |

## 6. 时序

下表各行的前提是没有复位和软复位、任务成立、BD 有效，另外还要满足行中的条件：

| 路径 | 拍数 | 条件 | 依据 |
|---|---|---|---|
| 队列非空到装载受理 | 同一拍 | `st` 为 `IDLE`，`tw` 和 `rbusy` 为 0，有空闲记录，没有争用 | `CHCT_BDREQ` |
| 装载受理到第一个段，没有 acquire | 2 拍 | — | `CHCT_FRONT` |
| 装载受理到第一个段，有 acquire | 4 拍 | 进入 `ACQ` 的第一拍 `rp` 等于 `cur` 并且 `gap` 为 0，锁请求立即执行 | `CHCT_FRONT`、`CHCT_ACQ` |
| 最后一个段的握手到后继 BD 的第一个段 | 3 拍 | 后继没有 acquire，有空闲记录，装载立即受理 | `CHCT_FRONT` |
| 存储侧完成到 release 请求 | 同一拍 | 这条记录就是 `rp`，`rel` 为 0，`rel_val` 不为 0，`gap` 为 0 | `CHCT_REL` |
| release 应答到下一个 acquire 请求 | 2 拍 | 紧随其后的 BD 已经在 `ACQ` 等待 | `CHCT_LKACK` |

允许的组合路径只有下表列出的。

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `tq_pop_o`、`bd_req_o`、`bd_id_o` | `tq_valid_i`、`tq_task_i`、`ctl_i` |
| `load_o` | `bd_i.bad` |
| `flush_o` | `rst_req_i` |
| `st_o` | `tok_pend_i`、`tq_valid_i`、`dp_idle_i` |

<!-- /gen -->

## 7. 未定义行为

违反 §3 的任何一条环境假设时，从下一拍起到下一个复位拍为止，全部输出和状态未定义。

## 8. 验证对应表

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `CHCT_ENV_STATIC` | 激励约束 | 两个方向 |
| `CHCT_ENV_BD` | 激励约束 | 立即受理、等待多拍 |
| `CHCT_ENV_SEG` | 激励约束 | 每个 BD 1 个段、2 个段、多个段；行槽长时间不空闲 |
| `CHCT_ENV_DONE` | 激励约束 | 完成的延迟随机，与接收同拍 |
| `CHCT_ENV_STRM` | 激励约束 | 早于和晚于 release 的应答 |
| `CHCT_ENV_LOCK` | 激励约束 | 立即成功、长时间等待 |
| `CHCT_ENV_TOK` | 激励约束 | 立即发出、长时间反压 |
| `CHCT_ENV_RST` | 激励约束 | 数据通路立即空闲、很久才空闲 |
| `CHCT_TAKE` | 参考模型 | 四个条件各自单独不成立 |
| `CHCT_MODE` | 参考模型 | 四个模式位各自为 1 |
| `CHCT_BDREQ` | 参考模型 | 取出任务的同拍受理；没有空闲记录 |
| `CHCT_FRONT` | 参考模型 | 表中每一行 |
| `CHCT_NEXT` | 参考模型 | 链长 1、2、成环；`rep` 为 0、1、255；链与重复同时使用 |
| `CHCT_LOAD` | 断言 | 有效和无效的 BD |
| `CHCT_RUN` | 断言 | 每个状态 |
| `CHCT_TW` | 参考模型 | 令牌发出的下一拍取出下一个任务 |
| `CHCT_ALLOC` | 参考模型 | 全部记录在用、释放的下一拍分配 |
| `CHCT_FILL` | 参考模型 | 中间的 BD、最后一个 BD |
| `CHCT_PEND` | 参考模型 | 接收与完成同拍，同一条记录和不同记录 |
| `CHCT_STRM` | 参考模型 | 与下一个 BD 的段同拍 |
| `CHCT_REL` | 参考模型 | `rel_val` 为 0、正、负；连续两个 BD 都不放锁；全部记录都已经放锁，最老的 BD 还没有发完最后一个字 |
| `CHCT_ACQ` | 参考模型 | 更早的 BD 有 release、没有 release；中间隔着没有锁的 BD |
| `CHCT_LKREQ` | 参考模型 | release 与 acquire 紧接 |
| `CHCT_LKACK` | 断言 | 应答之后撤销一拍；复位后的迟到应答 |
| `CHCT_DONE` | 参考模型 | 两条记录先后完成；字先发完、应答先到 |
| `CHCT_TOKSET` | 参考模型 | 带和不带令牌的任务 |
| `CHCT_EVT` | 断言 | 三种事件同拍 |
| `CHCT_STOP` | 参考模型 | 中止时有 0、1 条更早的记录 |
| `CHCT_FLUSH` | 断言 | 请求的那一拍和之后 |
| `CHCT_RST` | 参考模型 | 在每个状态请求；与受理、应答、完成同拍 |
| `CHCT_RST_END` | 参考模型 | 三个条件各自最后满足；期间再次请求 |
| `CHCT_ERR` | 参考模型 | 两种原因；复位后清除；两种原因各与软复位的请求同拍 |
| `CHCT_ST` | 参考模型 | 每个字段、每种 `status` |
| `CHCT_LOCK_ORDER` | 断言 | 随机的 BD 链 |
| `CHCT_SAFE_REL` | 断言 | 完成延迟随机 |
| `CHCT_NO_EARLY` | 断言 | 锁长时间不成立 |
| `CHCT_ONCE` | 断言 | 随机的 BD 链 |
| `CHCT_TOK_ORDER` | 断言 | 两个方向 |

## 9. 示例

S2MM，两个 BD 都带锁，锁立即成功。第 0 拍，前一个 BD 的最后一个段完成。

| 拍 | 0 | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---|---|---|---|---|---|---|
| `seg_done_i` | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| `st` | `ACQ` | `ACQ` | `ACQ` | `ACQ` | `ACQ` | `ACQ` | `RUN` |
| `lk_req_o.req` | 0 | 1 | 1 | 0 | 1 | 1 | 0 |
| 操作 | — | release | release | — | acquire | acquire | — |
| `lk_gnt_i` | 0 | 0 | 1 | 0 | 0 | 1 | 0 |
| `run_o` | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
