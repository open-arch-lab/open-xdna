# `ct_casc_if`：cascade 接口

> 状态：已冻结 ｜ 架构文档：[CT 微架构 §4.2.4、§4.2.5](../../arch/ct-uarch.md)、[CT 接口 §2.2](../../arch/ct-intf.md)

## 1. 功能概述

![ct_casc_if 框图](fig/ct_casc_if/ct-casc-if-block.png)

读图提示：左侧从北邻或西邻二选一接收，存进接收缓冲，供 `vmov SCD` 读取；右侧在 E1 级把 `vmov MCD` 的数据送往南邻或东邻。

`ct_casc_if` 执行 cascade 读和 cascade 写，连接相邻 tile 的 512 位级联通路。输入和输出方向由寄存器 `ACCUMULATOR_CONTROL` 选择。接收侧有 `CASC_FIFO_DEPTH` 项缓冲，发送侧没有缓冲。

接收缓冲和方向寄存器属于 tile，不受 core 软复位影响：core 没有运行时也能接收，软复位之后缓冲中的数据仍然保留。

## 2. 接口

### 2.1 参数

<!-- gen:parameters -->

| 参数 | 类型 | 默认值 | 支持的值 | 说明 |
| --- | --- | --- | --- | --- |
| `CASC_FIFO_DEPTH` | `int` | `2` | `2` | 接收缓冲的容量 |

<!-- /gen -->

### 2.2 类型

<!-- gen:types -->

**`ct_pipe_t`** — 流水线推进信号，由 `ct_ctrl` 广播

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `step` | `[5]` | 后端在本拍结束时推进一级 |
| `iss` | `[4]` | D 级的包在本拍发射。为 1 时 `step` 也为 1 |
| `seq` | `[3:0]` | D 级的包如果发射，它的发射序号的低 4 位 |

**`ct_vf_e`** — 向量寄存器堆的选择

| 名称 | 值 | 说明 |
| --- | --- | --- |
| `CT_VF_X` | `0` | `x0` 到 `x11`，及其 `w`、`y` 视图 |
| `CT_VF_Q` | `1` | `q0` 到 `q3` |
| `CT_VF_CM` | `2` | `cm0` 到 `cm8`，及其 `bm`、`am` 视图 |

**`ct_vsel_t`** — 向量寄存器的一段。数据总线上从最低位开始依次放被选中的切片

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `file`（`ct_vf_e`） | `[9:8]` | 寄存器堆 |
| `idx` | `[7:4]` | `x`、`q` 或 `cm` 的编号。选中 `y` 时为低半 `x` 的编号 |
| `mask` | `[3:0]` | 选中的 256 位切片。`cm` 的第 i 位对应 `[256i+255:256i]`；`x` 的第 0、1 位对应 `wl`、`wh`，第 2、3 位对应下一个 `x` 的 `wl`、`wh`；`q` 为 `0001` |

**`ct_vwr_t`** — 对向量寄存器的一次写

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `we` | `[1039]` | 写有效 |
| `byp` | `[1038]` | 结果同时送到 `mv` 槽向量旁路，随 `we` 有效 |
| `stg` | `[1037:1034]` | 生产者所在的级，随 `we` 有效 |
| `sel`（`ct_vsel_t`） | `[1033:1024]` | 目的寄存器，随 `we` 有效 |
| `data` | `[1023:0]` | 写入的值，从最低位开始依次对应选中的切片，随 `we` 有效 |

**`ct_scd_ctl_t`** — cascade 读的控制字

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `valid` | `[12]` | 有效 |
| `zlo` | `[11]` | `vmov.hi`：低半写 0 |
| `zhi` | `[10]` | `vmov.lo`：高半写 0 |
| `dst`（`ct_vsel_t`） | `[9:0]` | 目的寄存器。`vmov.lo`、`vmov.hi` 时选中整个 `cm` |

<!-- /gen -->

### 2.3 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `tile_rst_n` | 入 | `1b` | — | — | tile 复位，同步、低有效。用于接收缓冲和寄存器 |
| `pipe_i` | 入 | `ct_pipe_t` | — | — | 流水线推进信号 |
| `scd_i` | 入 | `ct_scd_ctl_t` | — | — | D 级 cascade 读的控制字 |
| `mcd_i` | 入 | `1b` | — | — | D 级的包有 cascade 写 |
| `data_i` | 入 | `512b` | — | — | cascade 写的数据，E1 级的值 |
| `scd_en_i` | 入 | `1b` | — | — | `crSCDEn` 的当前值 |
| `mcd_en_i` | 入 | `1b` | — | — | `crMCDEn` 的当前值 |
| `quiesce_i` | 入 | `1b` | — | — | core 软复位等待期 |
| `casc_n_valid_i` | 入 | `1b` | — | — | 来自北邻的数据有效 |
| `casc_n_data_i` | 入 | `512b` | — | — | 来自北邻的数据 |
| `casc_n_ready_o` | 出 | `1b` | 寄存器的组合 | `0` | 可以接收北邻的数据 |
| `casc_w_valid_i` | 入 | `1b` | — | — | 来自西邻的数据有效 |
| `casc_w_data_i` | 入 | `512b` | — | — | 来自西邻的数据 |
| `casc_w_ready_o` | 出 | `1b` | 寄存器的组合 | `0` | 可以接收西邻的数据 |
| `casc_s_valid_o` | 出 | `1b` | 组合输出 | `0` | 送往南邻的数据有效 |
| `casc_s_data_o` | 出 | `512b` | 组合输出 | — | 送往南邻的数据，随 `casc_s_valid_o` 有效 |
| `casc_s_ready_i` | 入 | `1b` | — | — | 南邻可以接收 |
| `casc_e_valid_o` | 出 | `1b` | 组合输出 | `0` | 送往东邻的数据有效 |
| `casc_e_data_o` | 出 | `512b` | 组合输出 | — | 送往东邻的数据，随 `casc_e_valid_o` 有效 |
| `casc_e_ready_i` | 入 | `1b` | — | — | 东邻可以接收 |
| `vwr_o` | 出 | `ct_vwr_t` | 寄存器的组合 | `0` | E7 级 cascade 读的写回 |
| `stall_scd_o` | 出 | `1b` | 寄存器的组合 | `0` | cascade 读没有数据 |
| `stall_mcd_o` | 出 | `1b` | 组合输出 | `0` | cascade 写没有空间 |
| `idle_o` | 出 | `1b` | 寄存器的组合 | `1` | 没有未了结的 cascade 事务，条件见 `CASC_IDLE` |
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
| `0x36060` | `ACCUMULATOR_CONTROL` | RW | `0` | `output` `[1]` 输出方向：0 为南，1 为东<br>`input` `[0]` 输入方向：0 为北，1 为西 | — |

<!-- /gen -->

地址范围是 `0x36060` 到 `0x36063`。

## 3. 环境假设

`pipe_i` 和 D 级控制字遵守[流水线约定 §8](pipeline.md#8-单元测试的环境假设)。 `data_i`、`mcd_en_i` 是 E1 级的值，`scd_en_i` 是当前值，只在推进拍之后改变。

- `casc_n_valid_i`、`casc_w_valid_i` 及其数据遵守 [`HS_HOLD` 和 `HS_NO_WAIT`](../conventions.md#validready-握手)。
- **`CASC_ENV_READY`**：`casc_s_ready_i`、`casc_e_ready_i` 不组合依赖本模块的输出。没有邻居的方向，`valid` 和 `ready` 输入恒为 0。
- **`CASC_ENV_RST`**：`tile_rst_n` 为 0 的拍，`rst_n` 也为 0。上电之后的第一个复位拍，两者都为 0。对 cascade 口和配置口的假设用 `tile_rst_n`，对其他输入的假设用 `rst_n`。
- **`CASC_ENV_DIR`**：受理改变方向的写的那一拍，被换掉的输入方向上 `valid` 为 0，E1 级没有尚未送出的 cascade 写。
- 配置口遵守 [`CFG_ENV_HOLD` 和 `CFG_ENV_ADDR`](../conventions.md#模块配置口)。配置口的复位是 `tile_rst_n`，core 软复位期间照常受理和应答。

## 4. 行为

### 4.1 接收

- **`CASC_RX_SEL`**：`ACCUMULATOR_CONTROL.input` 为 0 时选中北邻，为 1 时选中西邻。选中的输入口在缓冲未满时 `ready` 为 1，没有选中的输入口 `ready` 为 0。未满按本拍开始时的项数判断，不计本拍取走的一项。`tile_rst_n` 的复位拍的下一拍，两个 `ready` 都为 0。
- **`CASC_RX_PUSH`**：每次握手把一个 512 位数据放进缓冲，从下一拍起可以被读取。数据按握手的先后读出。

### 4.2 cascade 读

- **`CASC_RD_EN`**：每条 cascade 读在它处于 E5 级时采样 `scd_en_i`。采样到 0 的读不取数据，结果为全 0，也不停顿。
- **`CASC_RD_POP`**：采样到 1 的读，从进入 E5 的那一拍起按发射顺序取数据：更老的 cascade 读都已经取到（或不需要取），并且缓冲不空的第一拍，取走最老的一项。
- **`CASC_RD_STALL`**：第 t 拍 `stall_scd_o` 为 1，当且仅当 E7 级的包有采样到 1 的 cascade 读，它在第 t 拍之前没有取到数据。
- **`CASC_RD_WB`**：E7 级的包有 cascade 读时，`vwr_o.we` 为 1，`sel` 为控制字中的 `dst`，`byp` 为 0，`stg` 为 7。`data` 在 `stall_scd_o` 为 0 的拍有效，按下表排列。没有 cascade 读时 `vwr_o.we` 为 0。

| 指令 | `data[511:0]` | `data[1023:512]` |
|---|---|---|
| `vmov` | 结果 | 0 |
| `vmov.lo`（`zhi` = 1） | 结果 | 0 |
| `vmov.hi`（`zlo` = 1） | 0 | 结果 |

### 4.3 cascade 写

- **`CASC_WR`**：E1 级的包有 cascade 写，`mcd_en_i` 为 1，并且还没有送出时，选中的输出口 `valid` 为 1，数据为 `data_i`，不论流水线是否停顿。握手之后，这个包停在 E1 期间 `valid` 为 0。其他情形两个输出口的 `valid` 都为 0。
- **`CASC_TX_SEL`**：`ACCUMULATOR_CONTROL.output` 为 0 时选中南邻，为 1 时选中东邻。没有选中的输出口 `valid` 恒为 0。
- **`CASC_WR_STALL`**：`stall_mcd_o` 为 1，当且仅当 `CASC_WR` 要求 `valid` 为 1，而选中的输出口 `ready` 为 0。
- **`CASC_WR_OFF`**：`mcd_en_i` 为 0 时，cascade 写丢弃数据，不停顿，从下一拍起算作已经送出。

### 4.4 寄存器

- **`CASC_CFG`**：每次访问在受理的下一拍应答。写入从应答拍起生效，读到的是受理拍的值。

### 4.5 软复位和空闲

- **`CASC_QUIESCE`**：第 t 拍 `quiesce_i` 为 1 时，第 t + 1 拍不从缓冲取数据，优先于 `CASC_RD_POP`。已经取到而没有写回的数据在复位时丢弃，留在缓冲中的数据保留。E1 级的 cascade 写已经送出 `valid`，保持到握手完成。
- **`CASC_IDLE`**：`idle_o` 为 1，当且仅当 E1 级没有尚未送出的 cascade 写，并且下面两条之一成立：E1 到 E7 没有尚未取到数据的 cascade 读；上一拍 `quiesce_i` 为 1。取到数据、送出和采样使能的那一拍仍算作尚未完成，从下一拍起才算完成。采样到 0 的读，从采样的下一拍起算作完成。

## 5. 复位与异常

- **`CASC_RST`**：`rst_n` 的复位拍的下一拍，E1 到 E11 为空包，停顿、写回和输出 `valid` 为 0，`idle_o` 为 1。
- **`CASC_TILE_RST`**：`tile_rst_n` 的复位拍的下一拍，接收缓冲为空，`ACCUMULATOR_CONTROL` 为 0。只有 `rst_n` 为 0 时，两者不被清除，接收和配置访问照常进行。

阵列边缘没有邻居的方向上，使能的 cascade 读或写会一直停顿。软件应当把对应的使能清 0，或者不使用这个方向。

## 6. 时序

| 路径 | 拍数 |
|---|---|
| 接收握手到数据可以取走 | 1 拍 |
| 取到数据到 `stall_scd_o` 变为 0 | 1 拍 |
| cascade 写进入 E1 到送出 | 同一拍 |

- **`CASC_RATE`**：缓冲中有数据并且没有其他停顿时，连续的、使能为 1 的 cascade 读每拍取一项。缓冲中恰好有一项，并且从这一拍起，选中方向的 `valid` 每拍为 1，每拍都按 `CASC_RD_POP` 取走一项时，它的 `ready` 一直为 1，每拍接收一项。
- **`CASC_COMB`**：允许的组合路径只有下表列出的。

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `casc_s_valid_o`、`casc_e_valid_o` | `mcd_en_i` |
| `casc_s_data_o`、`casc_e_data_o` | `data_i` |
| `stall_mcd_o` | `mcd_en_i`、`casc_s_ready_i`、`casc_e_ready_i` |

<!-- /gen -->

## 7. 未定义行为

- 违反 `CASC_ENV_DIR` 时，从下一拍起到下一次 tile 复位为止，配置口以外的全部输出未定义。配置口照常应答。
- 违反其他环境假设时，从下一拍起到下一次 tile 复位为止，全部输出和状态未定义。
- 上电之后，到第一个复位拍为止，全部输出和状态未定义。

## 8. 验证对应表

[流水线约定](pipeline.md#10-验证对应表)中适用于本模块的规则也在本模块上检查。 共同约定中的 [`HS_` 规则](../conventions.md#validready-握手)也在本模块上检查。 共同约定中的 [`CFG_` 规则](../conventions.md#模块配置口)也在本模块上检查。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `CASC_ENV_READY` | 激励约束 | 一直为 1、随机、长时间为 0；没有邻居 |
| `CASC_ENV_RST` | 激励约束 | 只有 core 复位；两者同时 |
| `CASC_ENV_DIR` | 激励约束 | 空闲时来回切换 |
| `CASC_RX_SEL` | 参考模型 | 两个方向；没有选中的方向一直有 `valid`；缓冲满的当拍取走一项，`ready` 仍为 0 |
| `CASC_RX_PUSH` | 参考模型 | 空、半满、满；同拍放入和取走 |
| `CASC_RD_EN` | 参考模型 | 读之后第 3 个包和第 4 个包改写 `crSCDEn`；关闭期间缓冲中有数据，重新打开后照常读出 |
| `CASC_RD_POP` | 参考模型 | 连续三条读；使能的和关闭的交替；数据在 E5、E6、E7 时到达 |
| `CASC_RD_STALL` | 参考模型 | 数据在到达 E7 之前、恰好、之后到达 |
| `CASC_RD_WB` | 参考模型 | 三种指令；使能为 0 |
| `CASC_WR` | 参考模型 | 立即握手；等待多拍；握手之后因其他原因停在 E1 |
| `CASC_TX_SEL` | 断言 | 两个方向 |
| `CASC_WR_STALL` | 参考模型 | 与其他停顿同时出现 |
| `CASC_WR_OFF` | 参考模型 | `ready` 为 0 时 |
| `CASC_CFG` | 参考模型 | 写之后立即读；core 软复位期间访问 |
| `CASC_QUIESCE` | 参考模型 | 等待数据时、写等待时开始软复位；之后重新运行读到缓冲中保留的数据 |
| `CASC_IDLE` | 参考模型 | 排空结束；软复位等待期；`mcd_en_i` 为 0 的写停在 E1 时开始软复位 |
| `CASC_RST` | 参考模型 | 各级都有 cascade 操作时复位 |
| `CASC_TILE_RST` | 参考模型 | 只复位 core 时继续接收；tile 复位时缓冲满 |
| `CASC_RATE` | 断言 | 连续 16 次传输 |
| `CASC_COMB` | 综合检查 | 静态时序分析中只有列出的组合路径 |
