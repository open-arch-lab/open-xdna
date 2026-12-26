# `ss_join`：接收方汇合

> 状态：已冻结 ｜ 架构文档：[stream switch 微架构 §2.2](../../arch/ss-uarch.md#22-电路选择网络)

## 1. 功能概述

![ss_join 框图](fig/ss_join/ss-join-block.png)

`ss_join` 回答“一个字的全部接收方是否都就绪”。同一个字可以送往几个 master 口，它们必须在同一拍一起接收，所以这个判断要看到全部 master 口的配置和就绪，放在一个模块里：

- 对每个 slave 口，判断电路交换的字能不能在本拍离开。
- 对每个仲裁器，判断接收当前包的 master 口是否都就绪。
- 给出每个仲裁器的每个 msel 有没有 master 口接收，slave 口据此丢弃没有去处的包。

本模块全部是组合逻辑，没有时钟和状态。

**不负责**：选择数据，由 [`ss_master_port`](ss_master_port.md) 负责。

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

**`noc_scfg_t`** — 一个 slave 口的配置

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `en` | `[1]` | 使能 |
| `pkt` | `[0]` | 1 为包交换，0 为电路交换 |

**`noc_mcfg_t`** — 一个 master 口的配置

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `en` | `[9]` | 使能 |
| `pkt` | `[8]` | 1 为包交换，0 为电路交换 |
| `drop` | `[7]` | 包交换时丢掉包头 |
| `sel` | `[6:0]` | 电路交换时低 5 位是源 slave 的编号；包交换时低 3 位是所属的仲裁器，高 4 位是 MSelEn，第 k 位为 1 表示接收 msel 为 k 的包 |

<!-- /gen -->

### 2.3 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `head_valid_i` | 入 | `NUM_S` | — | — | 各 slave 口队首有字 |
| `scfg_i` | 入 | `noc_scfg_t` × `NUM_S` | — | — | 各 slave 口的配置 |
| `mcfg_i` | 入 | `noc_mcfg_t` × `NUM_M` | — | — | 各 master 口的配置 |
| `m_ready_i` | 入 | `NUM_M` | — | — | 各 master 口的输出缓冲可以接收 |
| `msel_i` | 入 | `2b` × `6` | — | — | 各仲裁器正在转发的包的 msel |
| `circ_adv_o` | 出 | `NUM_S` | 组合输出 | — | 各 slave 口的电路交换字在本拍被取走 |
| `sub_o` | 出 | `4b` × `6` | 组合输出 | — | 第 a 个元素的第 k 位为 1 表示至少有一个 master 口接收仲裁器 a 上 msel 为 k 的包 |
| `arb_ready_o` | 出 | `6b` | 组合输出 | — | 接收各仲裁器当前包的 master 口全部就绪 |

<!-- /gen -->

## 3. 环境假设

没有。任何输入都是合法的。

## 4. 行为

下面用 `mcfg_i[m].sel` 的三个部分：S = `sel[4:0]` 是源 slave 的编号，A = `sel[2:0]` 是所属的仲裁器，E = `sel[6:3]` 是 MSelEn。

### 4.1 电路交换

master 口 m **选中** slave 口 s，是指 `mcfg_i[m].en` 为 1、`mcfg_i[m].pkt` 为 0，并且 S 等于 s。

- **`SJN_CIRC`**：`circ_adv_o[s]` 为 1，当且仅当下面四条都成立：
  1. `head_valid_i[s]` 为 1；
  2. `scfg_i[s].en` 为 1，`scfg_i[s].pkt` 为 0；
  3. 至少有一个 master 口选中 s；
  4. 选中 s 的每个 master 口 m 的 `m_ready_i[m]` 都为 1。

### 4.2 包交换

master 口 m **接收** (a, k)，是指 `mcfg_i[m].en` 为 1、`mcfg_i[m].pkt` 为 1、A 等于 a，并且 E 的第 k 位为 1。

- **`SJN_SUB`**：`sub_o[a][k]` 为 1，当且仅当至少有一个 master 口接收 (a, k)。
- **`SJN_READY`**：`arb_ready_o[a]` 为 1，当且仅当接收 (a, `msel_i[a]`) 的每个 master 口 m 的 `m_ready_i[m]` 都为 1。没有 master 口接收时为 1。

`arb_ready_o[a]` 不判断仲裁器 a 是否正在转发，由 `ss_arb` 判断。

## 5. 复位与异常

| 情形 | 行为 | 依据 |
|---|---|---|
| S 不小于 `NUM_S` | 不选中任何 slave 口 | `SJN_CIRC` |
| A 为 6 或 7 | 不接收任何包 | `SJN_SUB` |
| master 口为电路交换，而它的源 slave 口为包交换 | 没有字从这条路径经过 | `SJN_CIRC` 第 2 条 |
| 丢掉包头的 master 口，在包头这个字上没有就绪 | 仍然等它就绪 | `SJN_READY` |

## 6. 时序

全部输出都是输入的组合，各自依赖的输入见下表。

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `circ_adv_o` | `head_valid_i`、`scfg_i`、`mcfg_i`、`m_ready_i` |
| `sub_o` | `mcfg_i` |
| `arb_ready_o` | `mcfg_i`、`m_ready_i`、`msel_i` |

<!-- /gen -->

## 7. 未定义行为

没有。

## 8. 验证对应表

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `SJN_CIRC` | 参考模型 | 没有、一个、几个、全部 master 口选中同一个 slave 口；只有一个接收方未就绪；四个条件各自单独不成立 |
| `SJN_SUB` | 参考模型 | 24 种组合；同一个 master 口接收几个 msel；A 为 6、7 |
| `SJN_READY` | 参考模型 | 没有、一个、几个接收方；接收同一个仲裁器上其他 msel 的 master 口未就绪 |

## 9. 示例

master 口 5 和 19 都是电路交换，源 slave 口都是 2。slave 口 2 的队首有字：

| `m_ready_i[5]` | `m_ready_i[19]` | `circ_adv_o[2]` |
|---|---|---|
| 1 | 0 | 0 |
| 1 | 1 | 1 |
