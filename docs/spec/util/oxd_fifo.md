# `oxd_fifo`：寄存 ready 的 FIFO

> 状态：已冻结 ｜ 架构文档：[stream switch 微架构 §6.2](../../arch/ss-uarch.md#62-端口缓冲组合-ready-还是寄存-ready)

## 1. 功能概述

![oxd_fifo 框图](fig/oxd_fifo/oxd-fifo-block.png)

`oxd_fifo` 是用触发器实现的先进先出缓冲。两侧都是 valid/ready 口，`in_ready_o` 和 `out_valid_o` 由寄存器直接驱动，所以两侧的握手信号之间没有组合路径，跨 tile 边界使用时不会串成长路径。

写入的数据最早在 `LAT` 拍之后出现在队首，之后每拍可以进一项、出一项。`LAT` 为 2 时，端口的输入和输出各有一级寄存器的余地，用在跨 tile 的长连线上。不论写入是否连续，都能填满 `DEPTH` 项。

stream switch 的端口缓冲、cascade 的接收缓冲和 DMA 的任务队列都使用本模块。

**不负责**：给出“即将满”之类的提前量；跨时钟域。

## 2. 接口

### 2.1 参数

<!-- gen:parameters -->

| 参数 | 类型 | 默认值 | 支持的值 | 说明 |
| --- | --- | --- | --- | --- |
| `WIDTH` | `int` | `33` | `13`、`33`、`512` | 数据位宽 |
| `DEPTH` | `int` | `2` | `2`、`3`、`4`、`5`、`16` | 容量，单位为项 |
| `LAT` | `int` | `1` | `1`、`2` | 写入到出现在队首的最少拍数，必须小于 `DEPTH` |
| `CNT_W` | `int` | `5` | `5` | `count_o` 的位宽，要能表示 `DEPTH` |

<!-- /gen -->

`LAT` 必须小于 `DEPTH`，所以 `DEPTH` 为 2 时 `LAT` 只能是 1。

### 2.2 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `clr_i` | 入 | `1b` | — | — | 清空 |
| `in_valid_i` | 入 | `1b` | — | — | 写入有效 |
| `in_ready_o` | 出 | `1b` | 寄存器输出 | `0` | 可以写入 |
| `in_data_i` | 入 | `WIDTH` | — | — | 写入的数据 |
| `out_valid_o` | 出 | `1b` | 寄存器输出 | `0` | 队首有效 |
| `out_ready_i` | 入 | `1b` | — | — | 取走队首 |
| `out_data_o` | 出 | `WIDTH` | 寄存器的组合 | `0` | 队首的数据，随 `out_valid_o` 有效 |
| `count_o` | 出 | `CNT_W` | 寄存器输出 | `0` | 当前项数 |

<!-- /gen -->

## 3. 环境假设

没有。`in_ready_o` 为 0 的拍不写入，写入方可以保持请求，也可以改变数据或撤销请求，没有写入的数据不影响任何输出。

## 4. 行为

### 4.1 状态

| 状态 | 位宽 | 复位值 | 含义 |
|---|---:|---|---|
| `cnt` | `CNT_W` | 0 | 当前项数，取值 0 到 `DEPTH` |
| `mem` | `WIDTH` × `DEPTH` | 不复位 | 按写入先后排列的数据，第 0 项是队首 |
| `age` | 每项一个 | — | 这一项从写入那一拍起经过的拍数，写入的下一拍为 1 |
| `rdy` | 1b | 0 | `in_ready_o` 的值 |

第 t 拍的**写入** `push` = `in_valid_i` 且 `in_ready_o`，**取出** `pop` = `out_valid_o` 且 `out_ready_i`。

### 4.2 每拍的更新

第 t + 1 拍的状态由下表决定，自上而下取第一个成立的行：

| 第 t 拍的情形 | 第 t + 1 拍的 `cnt` | 数据 |
|---|---|---|
| `rst_n` = 0 | 0 | 全部丢弃 |
| `clr_i` = 1 | 0 | 全部丢弃，包括第 t 拍写入的一项 |
| 其他 | `cnt` + `push` − `pop` | `pop` 时去掉队首；`push` 时把 `in_data_i` 加到队尾 |

- **`FIFO_UPDATE`**：状态必须按上表更新。
- **`FIFO_READY`**：第 t + 1 拍的 `in_ready_o` 为 1，当且仅当第 t 拍的 `rst_n` 为 1，并且第 t + 1 拍的 `cnt` 小于 `DEPTH`。
- **`FIFO_VALID`**：`out_valid_o` 为 1，当且仅当 `cnt` 大于 0，并且队首的 `age` 不小于 `LAT`。
- **`FIFO_DATA`**：`out_valid_o` 为 1 时，`out_data_o` 等于队首的数据。
- **`FIFO_COUNT`**：`count_o` 等于 `cnt`。
- **`FIFO_HOLD`**：输出一侧遵守 [`HS_HOLD` 和 `HS_NO_WAIT`](../conventions.md#validready-握手)，`clr_i` 为 1 的拍除外：没有取走的队首随之丢弃，下一拍的 `out_valid_o` 为 0。

### 4.3 推论

- **`FIFO_FULL`**：输出端一直不取时，恰好能写入 `DEPTH` 项，不多不少。由 `FIFO_UPDATE` 和 `FIFO_READY` 推出。
- **`FIFO_RATE`**：输入和输出都不中断时，每拍写入一项、取出一项。由 `FIFO_UPDATE`、`FIFO_VALID` 和 `FIFO_READY` 推出：`cnt` 保持在 `LAT`，小于 `DEPTH`，所以 `in_ready_o` 一直为 1。

## 5. 复位与异常

| 情形 | 行为 | 依据 |
|---|---|---|
| 复位的下一拍 | `in_ready_o` 为 0，复位结束的下一拍变为 1 | `FIFO_READY` |
| `clr_i` 与写入、取出同一拍 | 握手照常完成，写入的一项随之丢弃 | `FIFO_UPDATE` |
| `clr_i` 为 1 而队首没有取走 | 队首丢弃，下一拍 `out_valid_o` 为 0 | `FIFO_HOLD` |
| 已满时的写入请求 | `in_ready_o` 为 0，不写入。一直保持的请求在有空位之后写入，撤销的请求没有作用 | `FIFO_READY`、`FIFO_UPDATE` |

## 6. 时序

| 路径 | 拍数 | 说明 |
|---|---|---|
| 写入到出现在队首 | `LAT` 拍，前面没有其他项时 | `FIFO_VALID` |
| 取出到 `in_ready_o` 恢复为 1 | 1 拍 | `FIFO_READY` |

没有从输入到输出的组合路径。

## 7. 未定义行为

没有。任何输入都有定义的结果。

## 8. 验证对应表

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `FIFO_UPDATE` | 参考模型 | 表中三行；`cnt` 为 0、1、`DEPTH` − 1、`DEPTH` 时，`in_valid_i` 和 `out_ready_i` 的四种组合；`clr_i` 与写入、取出同拍；已满时改变数据、撤销请求 |
| `FIFO_READY` | 断言 | 写满后只取一项；复位后的第一拍 |
| `FIFO_VALID` | 断言 | 从空变为非空，从非空变为空；`LAT` = 2 时，队首取走后新的队首恰好写入 1 拍、2 拍 |
| `FIFO_DATA` | 参考模型 | 指针在每个位置回绕；队首停留多拍 |
| `FIFO_COUNT` | 断言 | 每一个取值 |
| `FIFO_HOLD` | 断言 | 队首停留多拍；队首没有取走时 `clr_i` 为 1 |
| `FIFO_FULL` | 断言 | 连续写入和间断写入各填满一次 |
| `FIFO_RATE` | 断言 | 连续 32 拍以上不中断 |

## 9. 示例

`DEPTH` = 2、`LAT` = 1，从空开始，第 0 到 2 拍连续写入 A、B、C，输出端从第 3 拍开始取。

| 拍 | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| `in_valid_i` | 1 | 1 | 1 | 1 | 1 | 0 |
| `in_data_i` | A | B | C | C | C | — |
| `in_ready_o` | 1 | 1 | 0 | 0 | 1 | 1 |
| `count_o` | 0 | 1 | 2 | 2 | 1 | 1 |
| `out_valid_o` | 0 | 1 | 1 | 1 | 1 | 1 |
| `out_data_o` | — | A | A | A | B | C |
| `out_ready_i` | 0 | 0 | 0 | 1 | 1 | 0 |
