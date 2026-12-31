# `dma_bd_store`：BD 的存储和装载

> 状态：已冻结 ｜ 架构文档：[DMA 微架构 §2.1](../../arch/dma-uarch.md#21-bd-存储-dma_bd_store)

## 1. 功能概述

![dma_bd_store 框图](fig/dma_bd_store/dma-bd-store-block.png)

`dma_bd_store` 保存全部 BD，由各通道共享。通道每次装载一个完整的 BD：受理的那一拍读出六个字，下一拍算好起始地址，连同其余字段一起给出。装载的同时推进这个 BD 的迭代计数。

读口由各通道和配置读共用，轮转仲裁，每拍受理一个；配置写有单独的写口，不参加仲裁。

**不负责**：检查 BD 会不会访问错误的地址；阻止软件改写正在使用的 BD。

## 2. 接口

### 2.1 参数

<!-- gen:parameters -->

| 参数 | 类型 | 默认值 | 支持的值 | 说明 |
| --- | --- | --- | --- | --- |
| `NUM_CH` | `int` | `4` | `4` | 通道数 |
| `N_BD` | `int` | `16` | `16` | BD 的个数 |

<!-- /gen -->

### 2.2 类型

<!-- gen:types -->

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

<!-- /gen -->

### 2.3 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `req_i` | 入 | `NUM_CH` | — | — | 各通道的装载请求，受理之前可以撤销 |
| `id_i` | 入 | `4b` × `NUM_CH` | — | — | 各通道要装载的 BD 编号，随 `req_i` 有效 |
| `gnt_o` | 出 | `NUM_CH` | 组合输出 | `0` | 本拍受理哪个通道的请求，最多一位为 1 |
| `valid_o` | 出 | `NUM_CH` | 寄存器输出 | `0` | 上一拍受理的装载，结果在 `bd_o` 上 |
| `bd_o` | 出 | `dma_bd_t` | 寄存器的组合 | `0` | 装载的结果，随 `valid_o` 有效 |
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
| `0x1D000 + 0x20 × n`（n = 0…15） | `DMA_BDn_0` | RW | `0` | `base_address` `[27:14]` 起始地址，单位为字<br>`buffer_length` `[13:0]` 字数 | BD n 的第 0 个字 |
| `0x1D004 + 0x20 × n`（n = 0…15） | `DMA_BDn_1` | RW | `0` | `enable_compression` `[31]` 保存但不起作用<br>`enable_packet` `[30]` MM2S 在数据之前发包头<br>`out_of_order_bd_id` `[29:24]` 填入包头的乱序 BD 号<br>`packet_id` `[23:19]` 包头的 stream ID<br>`packet_type` `[18:16]` 包头的类型 | BD n 的第 1 个字 |
| `0x1D008 + 0x20 × n`（n = 0…15） | `DMA_BDn_2` | RW | `0` | `d1_stepsize` `[25:13]` 第 1 维步长减 1<br>`d0_stepsize` `[12:0]` 第 0 维步长减 1 | BD n 的第 2 个字 |
| `0x1D00C + 0x20 × n`（n = 0…15） | `DMA_BDn_3` | RW | `0` | `d1_wrap` `[28:21]` 第 1 维的步数，0 为不回绕<br>`d0_wrap` `[20:13]` 第 0 维的字数，0 为不回绕<br>`d2_stepsize` `[12:0]` 第 2 维步长减 1 | BD n 的第 3 个字 |
| `0x1D010 + 0x20 × n`（n = 0…15） | `DMA_BDn_4` | RW | `0` | `iteration_current` `[24:19]` 当前迭代号<br>`iteration_wrap` `[18:13]` 迭代周期减 1<br>`iteration_stepsize` `[12:0]` 迭代步长减 1 | BD n 的第 4 个字 |
| `0x1D014 + 0x20 × n`（n = 0…15） | `DMA_BDn_5` | RW | `0` | `tlast_suppress` `[31]` MM2S 的最后一个字不带 TLAST<br>`next_bd` `[30:27]` 后继 BD 的编号<br>`use_next_bd` `[26]` 有后继 BD<br>`valid_bd` `[25]` BD 有效<br>`lock_rel_value` `[24:18]` release 的增量，7 位有符号数，0 为不做 release<br>`lock_rel_id` `[16:13]` release 的锁号<br>`lock_acq_enable` `[12]` 先做 acquire<br>`lock_acq_value` `[11:5]` acquire 的比较值，7 位有符号数<br>`lock_acq_id` `[3:0]` acquire 的锁号 | BD n 的第 5 个字 |

<!-- /gen -->

地址范围是 `0x1D000` 到 `0x1D1FF`。译码只使用地址的低 9 位。每个 BD 的第 6、7 个字没有实现。

## 3. 环境假设

配置口遵守 [`CFG_ENV_HOLD` 和 `CFG_ENV_ADDR`](../conventions.md#模块配置口)。

- **`BDST_ENV_REQ`**：第 t 拍 `req_i[c]` 为 1 而 `gnt_o[c]` 为 0 时，第 t + 1 拍的 `req_i[c]` 仍为 1，`id_i[c]` 不变；或者 `req_i[c]` 变为 0，这是通道收到软复位而撤销请求，可以出现在任何一拍。第 t 拍是复位拍时没有这个要求。

## 4. 行为

### 4.1 状态

| 状态 | 位宽 | 复位值 | 含义 |
|---|---:|---|---|
| `bd[n]` | §2.4 的各字段 | 0 | BD n 除 `iteration_current` 之外的字段 |
| `cur[n]` | 6b | 0 | BD n 的 `iteration_current` |

### 4.2 仲裁

请求方共 `NUM_CH` + 1 个：编号 c 是通道 c，编号 `NUM_CH` 是等待应答的配置读。

- **`BDST_ARB`**：每拍按 [`oxd_rr_arb`](../util/oxd_rr_arb.md) 的次序选出一个请求方，并且每次都越过它。胜者是通道时，`gnt_o` 的对应位为 1，否则 `gnt_o` 为 0。配置读从受理拍起参加仲裁。

### 4.3 装载

第 t 拍 `gnt_o[c]` 为 1，称为通道 c 装载 BD n，n 等于 `id_i[c]`。

- **`BDST_LOAD`**：第 t + 1 拍的 `valid_o` 只有第 c 位为 1，`bd_o` 由第 t 拍的 `bd[n]` 和 `cur[n]` 按下表得到。没有装载时，下一拍的 `valid_o` 为 0。

| `bd_o` 的字段 | 值 |
|---|---|
| `bad` | `valid_bd` 为 0，或 `buffer_length` 为 0 |
| `addr` | 见 `BDST_ADDR` |
| `len`、`s0`、`s1`、`s2`、`w0`、`w1` | `buffer_length`、`d0_stepsize`、`d1_stepsize`、`d2_stepsize`、`d0_wrap`、`d1_wrap` |
| `pkt`、`ooo_id`、`pkt_id`、`pkt_type`、`no_tlast` | `enable_packet`、`out_of_order_bd_id`、`packet_id`、`packet_type`、`tlast_suppress` |
| `chain`、`next` | `use_next_bd`、`next_bd` |
| `rel_val`、`rel_id`、`acq`、`acq_val`、`acq_id` | `lock_rel_value`、`lock_rel_id`、`lock_acq_enable`、`lock_acq_value`、`lock_acq_id` |

- **`BDST_ADDR`**：`iteration_wrap` 为 0 时，`addr` 等于 `base_address`；否则等于 `base_address` + `cur[n]` × (`iteration_stepsize` + 1)，保留低 14 位。
- **`BDST_ITER`**：第 t + 1 拍的 `cur[n]` 由第 t 拍决定，自上而下取第一个成立的行：

| 第 t 拍的情形 | 第 t + 1 拍的 `cur[n]` |
|---|---|
| `rst_n` = 0 | 0 |
| 受理了对 BD n 第 4 个字的写 | 写入数据的 `[24:19]` |
| 装载 BD n，`iteration_wrap` 为 0，或 `cur[n]` 等于 `iteration_wrap` | 0 |
| 装载 BD n，其他 | `cur[n]` + 1，按 6 位回绕 |
| 其他 | 不变 |

### 4.4 配置访问

- **`BDST_WRITE`**：对 BD 的写在受理拍的下一拍应答，并从下一拍起生效。同一拍的装载和配置读看到写之前的值。
- **`BDST_READ`**：对 BD 的读参加仲裁，胜出的下一拍应答，返回胜出那一拍的值。第 4 个字的 `iteration_current` 等于 `cur[n]`。没有实现的字同样参加仲裁，读得 0。

### 4.5 推论

- **`BDST_WAIT`**：没有撤销的装载请求和配置读最多等待 `NUM_CH` 拍。由 `BDST_ARB` 推出。
- **`BDST_ONCE`**：每次装载只推进一次迭代计数。由 `BDST_ITER` 推出。

## 5. 复位与异常

- **`BDST_RST`**：复位拍不仲裁，也不受理配置访问，`gnt_o` 为 0。前一拍受理的装载和配置写，以及前一拍胜出的配置读，照常在第一个复位拍给出结果。已经受理而还没有胜出的配置读中止，不再应答。复位拍的下一拍，`gnt_o` 以外的全部输出为 0，`gnt_o` 按 `BDST_ARB` 由这一拍的请求决定。

| 情形 | 行为 | 依据 |
|---|---|---|
| 装载无效的 BD | 照常给出，`bad` 为 1，迭代计数照常推进 | `BDST_LOAD`、`BDST_ITER` |
| 受理的下一拍通道软复位 | 结果照常给出，由通道忽略；迭代计数保持推进后的值 | `BDST_LOAD` |
| `iteration_wrap` 不为 0，`cur[n]` 大于它 | 继续加 1，直到回绕后等于 `iteration_wrap` | `BDST_ITER` |

## 6. 时序

| 路径 | 拍数 | 说明 |
|---|---|---|
| 装载请求到受理，请求没有撤销时 | 0 到 `NUM_CH` 拍 | `BDST_WAIT` |
| 受理到结果 | 固定 1 拍 | `BDST_LOAD` |
| 配置写受理到应答 | 固定 1 拍 | `BDST_WRITE` |
| 配置读受理到应答 | 1 到 `NUM_CH` + 1 拍 | `BDST_READ` |

允许的组合路径只有下表列出的。

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `gnt_o` | `rst_n`、`req_i`、`cfg_req_i`、`cfg_we_i` |

<!-- /gen -->

## 7. 未定义行为

违反 §3 的任何一条环境假设时，从下一拍起到下一个复位拍为止，全部输出和状态未定义。

## 8. 验证对应表

共同约定中的 [`CFG_` 规则](../conventions.md#模块配置口)也在本模块上检查。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `BDST_ENV_REQ` | 激励约束 | 立即受理、等待多拍后受理、撤销 |
| `BDST_ARB` | 参考模型 | 全部通道与配置读同时请求；连续多轮 |
| `BDST_LOAD` | 参考模型 | 每个 BD、每个通道；每个字段取全 0、全 1 |
| `BDST_ADDR` | 参考模型 | `cur` 为 0、1、63；步长最大；回绕 14 位；`iteration_wrap` 为 0 而 `cur` 不为 0 |
| `BDST_ITER` | 参考模型 | 表中每一行；装载与配置写同拍；`cur` 大于 `iteration_wrap` |
| `BDST_WRITE` | 参考模型 | 写与同一个 BD 的装载同拍；相邻 BD 互不影响 |
| `BDST_READ` | 参考模型 | 每个字；推进后的 `iteration_current`；第 6、7 个字 |
| `BDST_RST` | 参考模型 | 复位拍有装载请求和等待的配置读；受理的下一拍复位 |
| `BDST_WAIT` | 断言 | 全部请求方一直请求 |
| `BDST_ONCE` | 断言 | 等待多拍后受理 |

## 9. 示例

BD 3 的 `base_address` = 16，迭代步长 64 字（字段为 63），`iteration_wrap` = 3，`cur` = 2。通道 1 连续装载三次：

| 装载 | `addr` | 装载之后的 `cur[3]` |
|---|---:|---:|
| 第一次 | 144 | 3 |
| 第二次 | 208 | 0 |
| 第三次 | 16 | 1 |
