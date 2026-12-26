# `ss_evt`：端口事件

> 状态：已冻结 ｜ 架构文档：[stream switch 微架构 §2.6](../../arch/ss-uarch.md#26-配置与事件-ss_cfgss_evt)

## 1. 功能概述

![ss_evt 框图](fig/ss_evt/ss-evt-block.png)

`ss_evt` 有 8 个选择器，每个选择器监视 stream switch 的一个端口，产生空闲、传输、停顿、包尾四个事件，送给 tile 的事件块。软件据此统计端口的利用率和反压。

监视点在端口的外侧：slave 口看上游送来的字，master 口看送往下游的字。

**不负责**：给事件编号，由 tile 的事件块规定。

## 2. 接口

### 2.1 参数

<!-- gen:parameters -->

| 参数 | 类型 | 默认值 | 支持的值 | 说明 |
| --- | --- | --- | --- | --- |
| `NUM_S` | `int` | `25` | `25` | slave 口的数量 |
| `NUM_M` | `int` | `23` | `23` | master 口的数量 |

<!-- /gen -->

### 2.2 类型

<!-- gen:types -->

**`oxd_axis32_t`** — 32 位 stream 的一个字，方向为发送方到接收方。`tready` 单独作为反方向的端口

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `tvalid` | `[33]` | 字有效 |
| `tlast` | `[32]` | 包的最后一个字 |
| `tdata` | `[31:0]` | 数据 |

**`noc_esel_t`** — 一个事件选择器的配置

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `mst` | `[5]` | 1 选 master 口，0 选 slave 口 |
| `idx` | `[4:0]` | 端口编号 |

**`noc_pevt_t`** — 一个端口的四个事件

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `tlast` | `[3]` | 传输了一个带 TLAST 的字 |
| `stalled` | `[2]` | 有字而没有被接收 |
| `running` | `[1]` | 传输了一个字 |
| `idle` | `[0]` | 没有字 |

<!-- /gen -->

### 2.3 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `sel_i` | 入 | `noc_esel_t` × `8` | — | — | 各事件选择器的配置 |
| `s_word_i` | 入 | `oxd_axis32_t` × `NUM_S` | — | — | 各 slave 口上的字，来自上游 |
| `s_ready_i` | 入 | `NUM_S` | — | — | 各 slave 口可以接收 |
| `m_word_i` | 入 | `oxd_axis32_t` × `NUM_M` | — | — | 各 master 口送出的字 |
| `m_ready_i` | 入 | `NUM_M` | — | — | 各 master 口的下游可以接收 |
| `evt_o` | 出 | `noc_pevt_t` × `8` | 寄存器输出 | `0` | 各选择器所选端口的事件 |

<!-- /gen -->

## 3. 环境假设

没有。任何输入都是合法的。

## 4. 行为

第 k 个选择器所选的端口：`sel_i[k].mst` 为 1 时是编号为 `idx` 的 master 口，`tvalid`、`tlast`、`tready` 取自 `m_word_i` 和 `m_ready_i`；为 0 时是编号为 `idx` 的 slave 口，取自 `s_word_i` 和 `s_ready_i`。

- **`SEVT_OUT`**：第 t + 1 拍的 `evt_o[k]` 由第 t 拍所选端口的信号决定：

| 字段 | 为 1 的条件 |
|---|---|
| `idle` | `tvalid` = 0 |
| `running` | `tvalid` = 1 且 `tready` = 1 |
| `stalled` | `tvalid` = 1 且 `tready` = 0 |
| `tlast` | `tvalid` = 1、`tready` = 1 且 `tlast` = 1 |

- **`SEVT_NONE`**：所选的编号不存在时，即 slave 口编号不小于 `NUM_S`、或 master 口编号不小于 `NUM_M`，四个字段都为 0。

## 5. 复位与异常

第 t 拍 `rst_n` 为 0 时，第 t + 1 拍的 `evt_o` 为 0。没有使能的端口 `tvalid` 为 0 时按空闲处理，上游在没有使能的 slave 口上送来的字按停顿处理。

## 6. 时序

端口信号到 `evt_o` 固定 1 拍。没有从输入到输出的组合路径。

## 7. 未定义行为

没有。

## 8. 验证对应表

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `SEVT_OUT` | 参考模型 | 每个端口被选中一次；四个字段各自为 1；几个选择器选同一个端口；运行中改变选择 |
| `SEVT_NONE` | 定向测试 | slave 口编号 25、31；master 口编号 23、31 |
