# `ss_arb`：包仲裁器

> 状态：已冻结 ｜ 架构文档：[stream switch 微架构 §2.3](../../arch/ss-uarch.md#23-包仲裁器-ss_arb-6)

## 1. 功能概述

![ss_arb 框图](fig/ss_arb/ss-arb-block.png)

`ss_arb` 每次把自己授权给一个 slave 口，逐字转发它的一个完整的包，包尾离开后再选下一个。一个 stream switch 有 6 个仲裁器，它们互相独立，所以最多同时有 6 个包在穿过。

转发时，字送给挂在本仲裁器上、并且接收当前 msel 的全部 master 口。它们都就绪的那一拍才前进一个字，所以包广播的速度由最慢的接收方决定。

**不负责**：决定哪些 master 口接收，由 [`ss_join`](ss_join.md) 和 [`ss_master_port`](ss_master_port.md) 按配置判断；丢弃没有去处的包，由 [`ss_slave_port`](ss_slave_port.md) 负责；按固定次序合并几个来源的 deterministic merge，本版不实现。

## 2. 接口

### 2.1 参数

<!-- gen:parameters -->

| 参数 | 类型 | 默认值 | 支持的值 | 说明 |
| --- | --- | --- | --- | --- |
| `NUM_S` | `int` | `25` | `25` | slave 口的数量 |

<!-- /gen -->

### 2.2 类型

<!-- gen:types -->

**`oxd_axis32_t`** — 32 位 stream 的一个字，方向为发送方到接收方。`tready` 单独作为反方向的端口

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `tvalid` | `[33]` | 字有效 |
| `tlast` | `[32]` | 包的最后一个字 |
| `tdata` | `[31:0]` | 数据 |

<!-- /gen -->

### 2.3 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `req_i` | 入 | `NUM_S` | — | — | 各 slave 口的请求 |
| `msel_i` | 入 | `2b` × `NUM_S` | — | — | 各请求的 msel，随 `req_i` 有效 |
| `head_i` | 入 | `oxd_axis32_t` × `NUM_S` | — | — | 各 slave 口队首的字 |
| `sub_ready_i` | 入 | `1b` | — | — | 接收 `msel_o` 的 master 口全部就绪 |
| `gnt_o` | 出 | `NUM_S` | 寄存器输出 | `0` | 正在转发哪个 slave 口的包，最多一位为 1 |
| `msel_o` | 出 | `2b` | 寄存器输出 | `0` | 正在转发的包的 msel |
| `word_o` | 出 | `oxd_axis32_t` | 组合输出 | `0` | 被授权的 slave 口队首的字，没有授权时 `tvalid` 为 0 |
| `adv_o` | 出 | `1b` | 组合输出 | `0` | `word_o` 在本拍被取走 |

<!-- /gen -->

## 3. 环境假设

- **`SARB_ENV_REQ`**：`gnt_o[s]` 为 1 的拍，`req_i[s]` 必须为 0。
- **`SARB_ENV_HOLD`**：`gnt_o[s]` 为 1 期间，`head_i[s]` 遵守 `HS_HOLD`，其中的接收条件是 `adv_o` 为 1。

`req_i` 可以在授权之前撤销。

## 4. 行为

### 4.1 状态

| 状态 | 位宽 | 复位值 | 含义 |
|---|---:|---|---|
| `gnt` | `NUM_S` | 0 | 正在转发哪个 slave 口的包，独热。为 0 表示空闲 |
| `msel` | 2b | 0 | 正在转发的包的 msel |
| `ptr` | 5b | 0 | 下一次从哪个 slave 口开始查找 |

### 4.2 选择

- **`SARB_PICK`**：第 t 拍 `gnt` 为 0、`req_i` 不为 0 时，从 `ptr` 开始按编号递增查找，超过 `NUM_S` − 1 后回到 0，胜者 s 是遇到的第一个 `req_i[s]` 为 1 的编号。第 t + 1 拍的 `gnt` 只有第 s 位为 1，`msel` 等于第 t 拍的 `msel_i[s]`，`ptr` 等于 s + 1，s 是 `NUM_S` − 1 时为 0。
- **`SARB_HOLD`**：`gnt` 不为 0 期间，`req_i` 不起作用，`ptr` 不变。

查找和指针的更新方式与 [`oxd_rr_arb`](../util/oxd_rr_arb.md) 相同，每个空闲拍的选择都被采用。

### 4.3 转发

- **`SARB_WORD`**：`gnt[s]` 为 1 时，`word_o` 等于 `head_i[s]`；`gnt` 为 0 时，`word_o.tvalid` 为 0，其余位未定义。
- **`SARB_ADV`**：`adv_o` 等于 `word_o.tvalid` 且 `sub_ready_i`。
- **`SARB_REL`**：第 t 拍 `adv_o` 和 `word_o.tlast` 都为 1 时，第 t + 1 拍的 `gnt` 为 0。其他情形下 `gnt` 保持，直到复位。
- **`SARB_OUT`**：`gnt_o` 等于 `gnt`，`msel_o` 等于 `msel`。`gnt` 为 0 时 `msel` 保持上一个包的值。

### 4.4 推论

- **`SARB_GAP`**：同一个仲裁器转发的前后两个包之间，恰好有一拍 `gnt` 为 0，如果这一拍已经有请求。由 `SARB_REL` 和 `SARB_PICK` 推出。
- **`SARB_FAIR`**：一个请求保持到授权为止，期间其他每个 slave 口最多被授权一次。由 `SARB_PICK` 推出。

## 5. 复位与异常

| 情形 | 行为 | 依据 |
|---|---|---|
| 复位时包转发到一半 | 授权撤销，包的剩余部分不再转发 | `SARB_PICK` 的复位值 |
| 转发期间队首变空 | `adv_o` 为 0，授权保持 | `SARB_ADV`、`SARB_REL` |
| 转发期间改写配置，使没有 master 口接收当前 msel | `sub_ready_i` 为 1，包的剩余部分被取走而不送往任何出口 | `SARB_ADV` |

## 6. 时序

| 路径 | 拍数 | 说明 |
|---|---|---|
| 请求到授权 | 1 拍，仲裁器空闲并且胜出时 | `SARB_PICK` |
| 包尾离开到下一次授权 | 2 拍 | `SARB_GAP` |

允许的组合路径只有下表列出的，`req_i` 和 `msel_i` 到任何输出都没有组合路径。

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `word_o` | `head_i` |
| `adv_o` | `head_i`、`sub_ready_i` |

<!-- /gen -->

## 7. 未定义行为

违反 §3 的任何一条环境假设时，从下一拍起到下一个复位拍为止，全部输出和状态未定义。

## 8. 验证对应表

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `SARB_ENV_REQ` | 激励约束 | 包尾离开的下一拍立即再次请求 |
| `SARB_ENV_HOLD` | 激励约束 | 反压期间队首保持 |
| `SARB_PICK` | 参考模型 | 单个请求、全部请求；每个 `ptr` 取值；胜者为 `NUM_S` − 1；请求在授权之前撤销 |
| `SARB_HOLD` | 参考模型 | 转发期间出现和消失的请求 |
| `SARB_WORD` | 参考模型 | 每个 slave 口各转发一次 |
| `SARB_ADV` | 断言 | 队首无效、接收方未就绪、两者都满足 |
| `SARB_REL` | 参考模型 | 单字包；包尾被反压多拍 |
| `SARB_OUT` | 断言 | 每一拍 |
| `SARB_GAP` | 断言 | 同一个 slave 口、不同 slave 口的背靠背包 |
| `SARB_FAIR` | 断言 | 全部 slave 口一直请求 |

## 9. 示例

slave 口 1 和 7 同时请求，`ptr` 为 0。口 1 的包有两个字，接收方一直就绪。

| 拍 | 0 | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| `req_i[1]` | 1 | 0 | 0 | 0 | 0 |
| `req_i[7]` | 1 | 1 | 1 | 1 | 0 |
| 授权的 slave 口 | — | 1 | 1 | — | 7 |
| `word_o.tlast` | — | 0 | 1 | — | 0 |
| `adv_o` | 0 | 1 | 1 | 0 | 1 |
