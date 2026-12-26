# `ct_evt`：事件、计数器和中断

> 状态：已冻结 ｜ 架构文档：[CT 外部接口 §7](../../arch/ct-intf.md#7-事件trace性能计数中断)

## 1. 功能概述

![ct_evt 框图](fig/ct_evt/ct-evt-block.png)

`ct_evt` 收集 Compute Tile 的事件。它是集成模块，例化两组事件块和性能计数器：core 模块一组，memory 模块一组，各有自己的事件编号和寄存器。它还提供 tile 定时器，并把错误和停机汇总成一根中断线。

**不负责**：广播、组合事件和硬件 trace，本版不实现，对应的事件恒为 0。

## 2. 接口

### 2.1 类型

<!-- gen:types -->

**`ct_iev_t`** — 指令类事件的分类，一个包可以同时属于几类

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `call` | `[10]` | `jl` |
| `ret` | `[9]` | `ret` |
| `vec` | `[8]` | `vec` 槽或 `mv` 槽的向量指令 |
| `load` | `[7]` | 从数据存储加载 |
| `store` | `[6]` | 向数据存储写入 |
| `sget` | `[5]` | 流读 |
| `sput` | `[4]` | 流写 |
| `cget` | `[3]` | cascade 读 |
| `cput` | `[2]` | cascade 写 |
| `acq` | `[1]` | `acq` 或 `acq.cond` |
| `rel` | `[0]` | `rel` 或 `rel.cond` |

**`ct_cevt_t`** — core 送给事件块的信号，都由寄存器输出

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `stall_mem` | `[21]` | 上一拍因数据存储停顿 |
| `stall_strm` | `[20]` | 上一拍因流读或流写停顿 |
| `stall_casc` | `[19]` | 上一拍因 cascade 停顿 |
| `stall_lock` | `[18]` | 上一拍因锁停顿 |
| `active` | `[17]` | core 正在运行 |
| `disabled` | `[16]` | core 没有运行 |
| `instr` | `[15:12]` | `event #0` 到 `event #3` |
| `iev`（`ct_iev_t`） | `[11:1]` | 指令类事件 |
| `pm_oor` | `[0]` | 发射的包地址超出程序存储 |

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

**`noc_pevt_t`** — 一个端口的四个事件

| 字段 | 位 | 说明 |
| --- | --- | --- |
| `tlast` | `[3]` | 传输了一个带 TLAST 的字 |
| `stalled` | `[2]` | 有字而没有被接收 |
| `running` | `[1]` | 传输了一个字 |
| `idle` | `[0]` | 没有字 |

<!-- /gen -->

### 2.2 端口

<!-- gen:ports -->

| 信号 | 方向 | 类型或位宽 | 输出方式 | 复位值 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `clk` | 入 | `1b` | — | — | 时钟 |
| `rst_n` | 入 | `1b` | — | — | 同步、低有效复位 |
| `cevt_i` | 入 | `ct_cevt_t` | — | — | core 的事件 |
| `evt_oor_i` | 入 | `1b` | — | — | core 访问了低窗口 |
| `evt_unavail_i` | 入 | `1b` | — | — | core 访问了不存在的数据存储 |
| `evt_lock_unavail_i` | 入 | `1b` | — | — | core 访问了不存在的锁模块 |
| `core_done_i` | 入 | `1b` | — | — | core 执行 `done` 之后已经停止 |
| `core_error_halt_i` | 入 | `1b` | — | — | core 因错误停止 |
| `pevt_i` | 入 | `noc_pevt_t` × `8` | — | — | stream switch 的端口事件 |
| `par_evt_i` | 入 | `1b` | — | — | 控制包奇校验错 |
| `err_evt_i` | 入 | `1b` | — | — | 控制包格式、长度或访问错误 |
| `cpkt_err_i` | 入 | `1b` | — | — | 控制包处理器有错误尚未清除 |
| `dma_evt_i` | 入 | `dma_evt_t` × `4` | — | — | 各 DMA 通道的事件 |
| `dma_err_i` | 入 | `4b` | — | — | 各 DMA 通道有错误位为 1 |
| `conf_i` | 入 | `8b` | — | — | 各物理 bank 发生冲突 |
| `lk_err_i` | 入 | `1b` | — | — | 有锁溢出或下溢尚未清除 |
| `cfg_req_i` | 入 | `4b` | — | — | 配置访问请求，依次给 core 模块的事件块、计数器，memory 模块的事件块、计数器 |
| `cfg_we_i` | 入 | `1b` | — | — | 1 为写，0 为读 |
| `cfg_addr_i` | 入 | `20b` | — | — | tile 内字节偏移 |
| `cfg_wdata_i` | 入 | `32b` | — | — | 写数据 |
| `cfg_ack_o` | 出 | `4b` | 寄存器输出 | `0` | 配置访问完成，次序同 `cfg_req_i` |
| `cfg_rdata_o` | 出 | `32b` × `4` | 寄存器输出 | `0` | 读数据，次序同 `cfg_req_i` |
| `timer_o` | 出 | `64b` | 寄存器输出 | `0` | tile 定时器 |
| `evt_core_o` | 出 | `16b` | 寄存器输出 | `0` | 送往 tile 外的 core 事件 |
| `irq_o` | 出 | `1b` | 组合输出 | `0` | 中断，电平 |

<!-- /gen -->

### 2.3 事件编号

编号与参考硬件相同。没有列出的编号恒为 0。

| 编号 | core 模块的事件 | 来源 |
|---|---|---|
| 1 | 恒为 1 | `oxd_evt` |
| 4 | 定时器等于比较值 | `oxd_evt` |
| 5–8 | 性能计数器 0 到 3 到达比较值 | `u_perf_c` |
| 23–26 | 因数据存储、流、cascade、锁停顿 | `cevt_i` |
| 28、29 | core 正在运行、没有运行 | `cevt_i` |
| 33、34 | `event #0`、`event #1` | `cevt_i` |
| 35–45 | 调用、返回、向量、加载、存储、流读、流写、cascade 读、cascade 写、acquire、release 指令 | `cevt_i` |
| 56、57 | 控制包奇校验错、控制包错误 | `noc_ctrl_pkt` |
| 60 | 访问低窗口 | `ct_lsu` |
| 65 | 发射的包地址超出程序存储 | `cevt_i` |
| 66、67 | 访问不存在的数据存储、锁模块 | `ct_lsu`、`ct_lockq` |
| 68、69 | `event #2`、`event #3` | `cevt_i` |
| 74–105 | 选择器 k 的空闲、传输、停顿、包尾，编号依次为 74 + 4k 到 77 + 4k | `noc_ss` |
| 124–127 | 软件事件 | `oxd_evt` |

| 编号 | memory 模块的事件 | 来源 |
|---|---|---|
| 1 | 恒为 1 | `oxd_evt` |
| 4 | 定时器等于比较值 | `oxd_evt` |
| 5、6 | 性能计数器 0、1 到达比较值 | `u_perf_m` |
| 19–22 | 通道 c 取出任务，编号为 19 + c，下同 | `dma_engine` |
| 23–26、27–30 | 通道 c 完成一个 BD、完成一个任务 | `dma_engine` |
| 31–34 | 通道 c 等待锁 | `dma_engine` |
| 35–38、39–42 | 通道 c 的 stream 停顿、存储停顿 | `dma_engine` |
| 77–84 | 物理 bank 0 到 7 冲突 | `ct_dm_arb` |
| 97–100 | 通道 c 出错 | `dma_engine` |
| 101 | 有锁溢出或下溢尚未清除 | `ct_lock` |
| 102 | 任意通道的令牌阻塞了后面的任务 | `dma_engine` |
| 124–127 | 软件事件 | `oxd_evt` |

通道 c 依次为 S2MM 0、S2MM 1、MM2S 0、MM2S 1。

### 2.4 实例和内部信号

<!-- gen:instances -->

| 实例 | 模块 | 参数 | 作用 |
| --- | --- | --- | --- |
| `u_evt_c` | `oxd_evt` | — | core 模块的事件块，它的定时器是 tile 定时器 |
| `u_perf_c` | `oxd_perf` | `NUM_CNT=4` | core 模块的性能计数器 |
| `u_evt_m` | `oxd_evt` | — | memory 模块的事件块 |
| `u_perf_m` | `oxd_perf` | `NUM_CNT=2` | memory 模块的性能计数器 |

<!-- /gen -->

<!-- gen:nets -->

| 信号 | 位宽 | 取自 | 逻辑 |
| --- | --- | --- | --- |
| `tok_stall` | `1b` | `dma_evt_i[0].tok_stall`、`dma_evt_i[1].tok_stall`、`dma_evt_i[2].tok_stall`、`dma_evt_i[3].tok_stall` | 四者的或 |
| `irq` | `1b` | `dma_err_i`、`lk_err_i`、`cpkt_err_i`、`core_done_i`、`core_error_halt_i` | 全部位的或 |

<!-- /gen -->

### 2.5 连线

<!-- gen:connect -->

| 来源 | 去向 | 说明 |
| --- | --- | --- |
| `clk` | `*.clk` |  |
| `rst_n` | `*.rst_n` |  |
| `cevt_i.stall_mem` | `u_evt_c.src_i[23]` |  |
| `cevt_i.stall_strm` | `u_evt_c.src_i[24]` |  |
| `cevt_i.stall_casc` | `u_evt_c.src_i[25]` |  |
| `cevt_i.stall_lock` | `u_evt_c.src_i[26]` |  |
| `cevt_i.active` | `u_evt_c.src_i[28]` |  |
| `cevt_i.disabled` | `u_evt_c.src_i[29]` |  |
| `cevt_i.instr[0]` | `u_evt_c.src_i[33]` |  |
| `cevt_i.instr[1]` | `u_evt_c.src_i[34]` |  |
| `cevt_i.iev.call` | `u_evt_c.src_i[35]` |  |
| `cevt_i.iev.ret` | `u_evt_c.src_i[36]` |  |
| `cevt_i.iev.vec` | `u_evt_c.src_i[37]` |  |
| `cevt_i.iev.load` | `u_evt_c.src_i[38]` |  |
| `cevt_i.iev.store` | `u_evt_c.src_i[39]` |  |
| `cevt_i.iev.sget` | `u_evt_c.src_i[40]` |  |
| `cevt_i.iev.sput` | `u_evt_c.src_i[41]` |  |
| `cevt_i.iev.cget` | `u_evt_c.src_i[42]` |  |
| `cevt_i.iev.cput` | `u_evt_c.src_i[43]` |  |
| `cevt_i.iev.acq` | `u_evt_c.src_i[44]` |  |
| `cevt_i.iev.rel` | `u_evt_c.src_i[45]` |  |
| `par_evt_i` | `u_evt_c.src_i[56]` |  |
| `err_evt_i` | `u_evt_c.src_i[57]` |  |
| `evt_oor_i` | `u_evt_c.src_i[60]` |  |
| `cevt_i.pm_oor` | `u_evt_c.src_i[65]` |  |
| `evt_unavail_i` | `u_evt_c.src_i[66]` |  |
| `evt_lock_unavail_i` | `u_evt_c.src_i[67]` |  |
| `cevt_i.instr[2]` | `u_evt_c.src_i[68]` |  |
| `cevt_i.instr[3]` | `u_evt_c.src_i[69]` |  |
| `u_perf_c.match_o` | `u_evt_c.src_i[8:5]` |  |
| `pevt_i[k].idle` | `u_evt_c.src_i[k*4+74]` | k = 0 到 7 |
| `pevt_i[k].running` | `u_evt_c.src_i[k*4+75]` | k = 0 到 7 |
| `pevt_i[k].stalled` | `u_evt_c.src_i[k*4+76]` | k = 0 到 7 |
| `pevt_i[k].tlast` | `u_evt_c.src_i[k*4+77]` | k = 0 到 7 |
| `0` | `u_evt_c.src_i[4:0]`、`u_evt_c.src_i[22:9]`、`u_evt_c.src_i[27]`、`u_evt_c.src_i[32:30]`、`u_evt_c.src_i[55:46]`、`u_evt_c.src_i[59:58]`、`u_evt_c.src_i[64:61]`、`u_evt_c.src_i[73:70]`、`u_evt_c.src_i[127:106]` | 没有实现的事件源，以及由 `oxd_evt` 自己产生的事件 |
| `u_perf_m.match_o` | `u_evt_m.src_i[6:5]` |  |
| `dma_evt_i[c].start_task` | `u_evt_m.src_i[c+19]` | c = 0 到 3 |
| `dma_evt_i[c].bd_done` | `u_evt_m.src_i[c+23]` | c = 0 到 3 |
| `dma_evt_i[c].task_done` | `u_evt_m.src_i[c+27]` | c = 0 到 3 |
| `dma_evt_i[c].lock_stall` | `u_evt_m.src_i[c+31]` | c = 0 到 3 |
| `dma_evt_i[c].strm_stall` | `u_evt_m.src_i[c+35]` | c = 0 到 3 |
| `dma_evt_i[c].mem_stall` | `u_evt_m.src_i[c+39]` | c = 0 到 3 |
| `dma_evt_i[c].error` | `u_evt_m.src_i[c+97]` | c = 0 到 3 |
| `conf_i` | `u_evt_m.src_i[84:77]` |  |
| `lk_err_i` | `u_evt_m.src_i[101]` |  |
| `tok_stall` | `u_evt_m.src_i[102]` |  |
| `0` | `u_evt_m.src_i[4:0]`、`u_evt_m.src_i[18:7]`、`u_evt_m.src_i[76:43]`、`u_evt_m.src_i[96:85]`、`u_evt_m.src_i[127:103]` | 没有实现的事件源，以及由 `oxd_evt` 自己产生的事件 |
| `u_evt_c.evt_o` | `u_perf_c.evt_i` |  |
| `u_evt_m.evt_o` | `u_perf_m.evt_i` |  |
| `u_evt_c.timer_o` | `timer_o` |  |
| `u_evt_c.evt_o[33]` | `evt_core_o[0]` |  |
| `u_evt_c.evt_o[34]` | `evt_core_o[1]` |  |
| `u_evt_c.evt_o[68]` | `evt_core_o[2]` |  |
| `u_evt_c.evt_o[69]` | `evt_core_o[3]` |  |
| `u_evt_c.evt_o[23]` | `evt_core_o[4]` |  |
| `u_evt_c.evt_o[26]` | `evt_core_o[5]` |  |
| `u_evt_c.evt_o[24]` | `evt_core_o[6]` |  |
| `u_evt_c.evt_o[25]` | `evt_core_o[7]` |  |
| `u_evt_c.evt_o[28]` | `evt_core_o[8]` |  |
| `u_evt_c.evt_o[29]` | `evt_core_o[9]` |  |
| `u_evt_c.evt_o[40]` | `evt_core_o[10]` |  |
| `u_evt_c.evt_o[41]` | `evt_core_o[11]` |  |
| `u_evt_c.evt_o[42]` | `evt_core_o[12]` |  |
| `u_evt_c.evt_o[43]` | `evt_core_o[13]` |  |
| `u_evt_c.evt_o[44]` | `evt_core_o[14]` |  |
| `u_evt_c.evt_o[45]` | `evt_core_o[15]` |  |
| `irq` | `irq_o` |  |
| `cfg_req_i[0]` | `u_evt_c.cfg_req_i` |  |
| `u_evt_c.cfg_ack_o` | `cfg_ack_o[0]` |  |
| `u_evt_c.cfg_rdata_o` | `cfg_rdata_o[0]` |  |
| `cfg_req_i[1]` | `u_perf_c.cfg_req_i` |  |
| `u_perf_c.cfg_ack_o` | `cfg_ack_o[1]` |  |
| `u_perf_c.cfg_rdata_o` | `cfg_rdata_o[1]` |  |
| `cfg_req_i[2]` | `u_evt_m.cfg_req_i` |  |
| `u_evt_m.cfg_ack_o` | `cfg_ack_o[2]` |  |
| `u_evt_m.cfg_rdata_o` | `cfg_rdata_o[2]` |  |
| `cfg_req_i[3]` | `u_perf_m.cfg_req_i` |  |
| `u_perf_m.cfg_ack_o` | `cfg_ack_o[3]` |  |
| `u_perf_m.cfg_rdata_o` | `cfg_rdata_o[3]` |  |
| `cfg_we_i` | `*.cfg_we_i` |  |
| `cfg_addr_i` | `*.cfg_addr_i` |  |
| `cfg_wdata_i` | `*.cfg_wdata_i` |  |

<!-- /gen -->

<!-- gen:open -->

| 端口 | 原因 |
| --- | --- |
| `u_evt_m.timer_o` | memory 模块的定时器只在事件块内部和寄存器中使用 |

<!-- /gen -->

## 3. 环境假设

配置口遵守 [`CFG_ENV_HOLD` 和 `CFG_ENV_ADDR`](../conventions.md#模块配置口)。 其他输入没有假设。

## 4. 行为

§2.4 的实例和内部信号按 §2.5 的连线组成 `ct_evt`，除此之外没有逻辑。事件比来源晚一拍出现在事件块的输出上，规则见 [`oxd_evt`](../common/oxd_evt.md)；计数规则见 [`oxd_perf`](../common/oxd_perf.md)。

- **`CEVT_MAP`**：每个事件源接到 §2.3 规定的编号。
- **`CEVT_IRQ`**：`irq_o` 每一拍等于下列输入的或：`dma_err_i` 的各位、`lk_err_i`、`cpkt_err_i`、`core_done_i`、`core_error_halt_i`。它是电平，来源清除后随之变为 0。
- **`CEVT_XEVT`**：`evt_core_o` 的各位是 core 模块的下列事件：

| 位 | 事件编号 | 位 | 事件编号 |
|---|---|---|---|
| 0–3 | 33、34、68、69 | 8、9 | 28、29 |
| 4 | 23 | 10、11 | 40、41 |
| 5–7 | 26、24、25 | 12–15 | 42、43、44、45 |

- **`CEVT_TIMER`**：`timer_o` 是 core 模块事件块的定时器。memory 模块的定时器独立计数，两者从同一次复位开始计数，都没有被各自的 `TIMER_CONTROL` 清零时相等，包括写 `reset` 和由 `reset_event` 选中的事件清零。

## 5. 复位与异常

`rst_n` 复位两组事件块和计数器。core 软复位和 DMA 通道软复位不影响本模块，已经置位的状态由软件清除。

## 6. 时序

| 路径 | 拍数 | 说明 |
|---|---|---|
| 事件源到 `evt_core_o` | 固定 1 拍 | `EVT_OUT` |
| 错误来源到 `irq_o` | 同一拍 | `CEVT_IRQ` |

允许的组合路径只有下表列出的，其中的输入都由寄存器得到。

<!-- gen:comb -->

| 输出 | 同一拍可以依赖的输入 |
| --- | --- |
| `irq_o` | `dma_err_i`、`lk_err_i`、`cpkt_err_i`、`core_done_i`、`core_error_halt_i` |

<!-- /gen -->

## 7. 未定义行为

- 违反配置口的环境假设时，从下一拍起到下一个复位拍为止，全部输出未定义。

## 8. 验证对应表

共同约定中的 [`CFG_` 规则](../conventions.md#模块配置口)也在本模块上检查。

| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `CEVT_MAP` | 连线检查 | §2.3 的每个编号；没有列出的编号接 0 |
| `CEVT_IRQ` | 断言 | 每个来源单独为 1；全部为 0 |
| `CEVT_XEVT` | 连线检查 | 每一位 |
| `CEVT_TIMER` | 参考模型 | 复位后两个定时器相等；只清零其中一个 |
