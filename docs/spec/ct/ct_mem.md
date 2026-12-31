# `ct_mem`：存储模块

> 状态：已冻结 ｜ 架构文档：[CT 微架构 §1](../../arch/ct-uarch.md#1-顶层框图与模块划分)

## 1. 功能概述

![ct_mem 框图](fig/ct_mem/ct-mem-block.png)

`ct_mem` 是 Compute Tile 的存储模块：64 KB 数据存储、16 把锁和 DMA。本 tile 的 core 和东、北、南三个相邻 tile 的 core 都可以直接访问这里的数据存储和锁，DMA 在数据存储和 stream 之间搬数据。它是集成模块，自己没有逻辑。

**不负责**：处理器核和 stream switch，它们在 `ct_tile` 中与本模块并列。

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
| `col_i` | 入 | `7b` | — | — | 本 tile 的列号。静态输入 |
| `row_i` | 入 | `5b` | — | — | 本 tile 的行号。静态输入 |
| `dm_req_i` | 入 | `oxd_dm_req_t` × `12` | — | — | core 的访存请求，第 3g + c 个是 core g 的通道 c。g 依次为本 tile、东邻、北邻、南邻，通道依次为 lda、ldb、st |
| `dm_rsp_o` | 出 | `oxd_dm_rsp_t` × `12` | 寄存器的组合 | `0` | 对 core 的应答，编号同上 |
| `lk_req_i` | 入 | `oxd_lock_req_t` × `4` | — | — | core 的锁请求，依次来自本 tile、东邻、北邻、南邻 |
| `lk_gnt_o` | 出 | `4b` | 寄存器输出 | `0` | 锁应答，次序同上 |
| `s2mm_i` | 入 | `oxd_axis32_t` × `2` | — | — | S2MM 通道的输入 |
| `s2mm_ready_o` | 出 | `2b` | 寄存器输出 | `0` | S2MM 通道可以接收 |
| `mm2s_o` | 出 | `oxd_axis32_t` × `2` | 寄存器输出 | `0` | MM2S 通道的输出 |
| `mm2s_ready_i` | 入 | `2b` | — | — | MM2S 通道的下游可以接收 |
| `tok_o` | 出 | `oxd_axis32_t` × `4` | 寄存器的组合 | `0` | 各 DMA 通道的令牌包 |
| `tok_ready_i` | 入 | `4b` | — | — | 令牌包的字被取走 |
| `cfg_req_i` | 入 | `4b` | — | — | 配置访问请求，依次给 `ct_dm_arb`、`ct_lock`、`dma_bd_store`、`dma_cfg` |
| `cfg_we_i` | 入 | `1b` | — | — | 1 为写，0 为读 |
| `cfg_addr_i` | 入 | `20b` | — | — | tile 内字节偏移 |
| `cfg_wdata_i` | 入 | `32b` | — | — | 写数据 |
| `cfg_ack_o` | 出 | `4b` | 寄存器输出 | `0` | 配置访问完成，次序同 `cfg_req_i` |
| `cfg_rdata_o` | 出 | `32b` × `4` | 寄存器输出 | `0` | 读数据，次序同 `cfg_req_i` |
| `dma_evt_o` | 出 | `dma_evt_t` × `4` | 寄存器输出 | `0` | 各 DMA 通道的事件 |
| `dma_err_o` | 出 | `4b` | 寄存器的组合 | `0` | 各 DMA 通道有错误位为 1 |
| `conf_o` | 出 | `8b` | 寄存器输出 | `0` | 各物理 bank 发生冲突 |
| `lk_err_o` | 出 | `1b` | 寄存器的组合 | `0` | 有锁溢出或下溢尚未清除 |

<!-- /gen -->

各配置口的地址范围见 [`ct_dm_arb`](ct_dm_arb.md)、[`ct_lock`](ct_lock.md)、[`dma_bd_store`](../dma/dma_bd_store.md) 和 [`dma_cfg`](../dma/dma_cfg.md)。

### 2.3 实例

<!-- gen:instances -->

| 实例 | 模块 | 参数 | 作用 |
| --- | --- | --- | --- |
| `u_arb` | `ct_dm_arb` | — | 数据存储的仲裁和清零 |
| `u_ram` × 8 | `oxd_sram` | `DEPTH=512`、`ADDR_W=9` | 数据存储宏，第 2b + h 个是逻辑 bank b 的偶（h = 0）或奇（h = 1）物理 bank |
| `u_lock` | `ct_lock` | — | 16 把锁 |
| `u_dma` | `dma_engine` | — | DMA |

<!-- /gen -->

### 2.4 连线

<!-- gen:connect -->

| 来源 | 去向 | 说明 |
| --- | --- | --- |
| `clk` | `*.clk` |  |
| `rst_n` | `*.rst_n` |  |
| `col_i` | `u_dma.col_i` |  |
| `row_i` | `u_dma.row_i` |  |
| `dm_req_i` | `u_arb.core_req_i` |  |
| `u_arb.core_rsp_o` | `dm_rsp_o` |  |
| `u_dma.mem_req_o` | `u_arb.dma_req_i` |  |
| `u_arb.dma_rsp_o` | `u_dma.mem_rsp_i` |  |
| `u_arb.sram_ce_o[k]` | `u_ram[k].ce_i` | k = 0 到 7 |
| `u_arb.sram_we_o[k]` | `u_ram[k].we_i` | k = 0 到 7 |
| `u_arb.sram_addr_o[k]` | `u_ram[k].addr_i` | k = 0 到 7 |
| `u_arb.sram_wmask_o[k]` | `u_ram[k].wmask_i` | k = 0 到 7 |
| `u_arb.sram_wdata_o[k]` | `u_ram[k].wdata_i` | k = 0 到 7 |
| `u_ram[k].rdata_o` | `u_arb.sram_rdata_i[k]` | k = 0 到 7 |
| `lk_req_i[g]` | `u_lock.lk_req_i[g]` | g = 0 到 3 |
| `u_lock.lk_gnt_o[3:0]` | `lk_gnt_o` |  |
| `u_dma.lk_req_o[c]` | `u_lock.lk_req_i[c+4]` | c = 0 到 3 |
| `u_lock.lk_gnt_o[7:4]` | `u_dma.lk_gnt_i` |  |
| `u_lock.lk_pend_o[7:4]` | `u_dma.lk_pend_i` |  |
| `s2mm_i` | `u_dma.s2mm_i` |  |
| `u_dma.s2mm_ready_o` | `s2mm_ready_o` |  |
| `u_dma.mm2s_o` | `mm2s_o` |  |
| `mm2s_ready_i` | `u_dma.mm2s_ready_i` |  |
| `u_dma.tok_o` | `tok_o` |  |
| `tok_ready_i` | `u_dma.tok_ready_i` |  |
| `cfg_req_i[0]` | `u_arb.cfg_req_i` |  |
| `cfg_req_i[1]` | `u_lock.cfg_req_i` |  |
| `cfg_req_i[3:2]` | `u_dma.cfg_req_i` |  |
| `cfg_we_i` | `*.cfg_we_i` |  |
| `cfg_addr_i` | `*.cfg_addr_i` |  |
| `cfg_wdata_i` | `*.cfg_wdata_i` |  |
| `u_arb.cfg_ack_o` | `cfg_ack_o[0]` |  |
| `u_lock.cfg_ack_o` | `cfg_ack_o[1]` |  |
| `u_dma.cfg_ack_o` | `cfg_ack_o[3:2]` |  |
| `u_arb.cfg_rdata_o` | `cfg_rdata_o[0]` |  |
| `u_lock.cfg_rdata_o` | `cfg_rdata_o[1]` |  |
| `u_dma.cfg_rdata_o` | `cfg_rdata_o[3:2]` |  |
| `u_dma.evt_o` | `dma_evt_o` |  |
| `u_dma.err_o` | `dma_err_o` |  |
| `u_arb.conf_o` | `conf_o` |  |
| `u_lock.lk_err_o` | `lk_err_o` |  |

<!-- /gen -->

<!-- gen:open -->

| 端口 | 原因 |
| --- | --- |
| `u_lock.lk_pend_o[3:0]` | core 的锁队列不需要 |

<!-- /gen -->

## 3. 环境假设

配置口遵守 [`CFG_ENV_HOLD` 和 `CFG_ENV_ADDR`](../conventions.md#模块配置口)。 stream 输入遵守 [`HS_HOLD` 和 `HS_NO_WAIT`](../conventions.md#validready-握手)。

- **`MEM_ENV_CORE`**：每组 `dm_req_i` 遵守 [`DMARB_ENV_CORE`](ct_dm_arb.md#3-环境假设)，每个 `lk_req_i` 遵守 [`ct_lock` 的环境假设](ct_lock.md#3-环境假设)。
- **`MEM_ENV_STATIC`**：`col_i`、`row_i` 和每个方向有没有邻居，从第一个复位拍的下一拍起，只在上一拍的 `rst_n` 为 0 时可以改变。没有邻居的方向，`dm_req_i` 的 `req`、`commit` 和 `lk_req_i` 的 `req` 为 0。

## 4. 行为

§2.3 的实例按 §2.4 的连线组成 `ct_mem`，除此之外没有逻辑。

### 4.1 推论

- **`MEM_LOCKED`**：两个访问方用同一把锁交替使用一块缓冲区时，后一方读到前一方写入的全部数据。由 `CHCT_SAFE_REL`、`CHCT_NO_EARLY`、`DMARB_ORDER` 和锁的规则推出：release 执行时写入已经完成，acquire 成功之后才开始读。访问方是 core 时，这两点由 [`CCORE_LOCK_MEM`](ct_core.md#4-行为) 保证。
- **`MEM_SHARE`**：四个 core 和四个 DMA 通道同时访问不同的物理 bank 时，互不等待。由 `DMARB_PICK` 推出。

## 5. 复位与异常

`rst_n` 复位仲裁、锁和 DMA，不改变数据存储的内容。复位后锁值为 0，BD 全部无效。

## 6. 时序

各接口的时序见子模块的 spec。端口上允许的组合路径：`dm_req_i` 的 `commit` 和 `ctag` 到存储宏的使能，不到任何输出端口。全部输出由寄存器或存储宏的输出得到。

## 7. 未定义行为

- 数据存储的内容在上电之后未定义，直到被写入或清零。
- 违反 §3 的环境假设时，从下一拍起到下一个复位拍为止，全部输出和存储内容未定义。

## 8. 验证对应表

共同约定中的 [`CFG_` 规则](../conventions.md#模块配置口)也在本模块上检查。 共同约定中的 [`HS_` 规则](../conventions.md#validready-握手)也在本模块上检查。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `MEM_ENV_CORE` | 激励约束 | 四个 core 同时访问 |
| `MEM_ENV_STATIC` | 激励约束 | 每个方向各缺一次邻居 |
| `MEM_LOCKED` | 参考模型 | S2MM 写、core 读；core 写、MM2S 读；两个 core 之间；缓冲区跨几个 bank；随机冲突 |
| `MEM_SHARE` | 断言 | 8 个物理 bank 各有一个请求方，连续多拍 |
