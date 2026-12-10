# CT 外部接口（边界条件）

> **概要**：本文列出 Compute Tile（CT）与外部的全部交互接口：stream switch、相邻 CT（共享存储、cascade）、与 MT 的交互、锁、DMA、配置/控制、事件/trace/中断、时钟复位。
> 每个接口先写 **AIE2 事实**（附出处），再写 **Open-XDNA 接口草案**（信号级：信号名、方向、位宽、握手），二者不同时写明理由。不确定处标“待确认 / 待实测”。
> 相关文档：整体架构见 [xdna-overview.md](xdna-overview.md)；CT 内部怎样实现这些接口见 [ct-uarch.md](ct-uarch.md)；目录索引见 [README.md](README.md)。

**出处缩写**：`AM020` = AMD AIE-ML Architecture Manual v1.5（印刷页码）；`aie-rt` = Xilinx aie-rt 的 AIE-ML 寄存器定义（`xaiemlgbl_params.h` 等）；`TM` = mlir-aie `AIETargetModel`；`TXN` = mlir-aie NPU 事务/控制包定义；`SPEC` = [aie2-isa-spec](https://github.com/open-arch-lab/aie2-isa-spec)（按章节名引用）；`审计` = 父仓对 SPEC 的审计报告及探针编号 P-xx；`实测` = 父仓 8845HS 实机验证记录。

---

## 结论

- CT 的外部接口共 **8 类**：stream（4 个方向 + tile 内本地端点）、相邻存储（core 访问 3 个邻居 + 被 3 个邻居访问）、cascade（北/西入，南/东出）、锁（core 访问 4 个方向的锁模块）、DMA（4 个 stream 端点）、配置（MM 寄存器窗口 + control packet）、事件/trace、时钟复位。
- 凡是编译器或固件能“看到”的东西（端口数、包头格式、锁语义、BD 字段、寄存器偏移、地址映射）都按 AIE2 原样保留；只有物理实现细节（奇偶位、ECC、FIFO 深度、门控时钟、压缩）做简化。
- 所有握手统一用 **valid/ready**（stream、cascade）或 **req/gnt**（存储、锁、配置）；单时钟域 `clk`、同步低有效复位 `rst_n`。
- 跨 tile 的组合路径（相邻存储仲裁、锁仲裁）是 FPGA 时序的主要风险。存储口采用“提前一拍请求、寄存器输出受理”（参数 `DM_GNT_LAT=1`），使跨 tile 路径全部寄存；理由见 [ct-uarch.md](ct-uarch.md) 的存储子系统决策。

---

## 0. 接口总览与通用约定

<!-- FIG: ct-intf-overview.png | CT tile 外框（虚线）内画 core、memory module（bank+锁+DMA）、stream switch（noc_ss 实例）、cfg/ctrl、事件块；外框四边引出：北边 stream 6出/4入、相邻存储端口、锁端口、cascade 入（北）；西边 stream 4/4、相邻存储/锁、cascade 入（西）；南边 stream 4出/6入、cascade 出（南）；东边 stream 4/4、cascade 出（东）；底部 cfg 总线、事件、clk/rst。每条线标位宽与 Open-XDNA 信号前缀（ss_/dm_/lk_/casc_/cfg_/evt_）。 -->

### 0.1 接口清单

| 接口 | AIE2 规格（摘要） | Open-XDNA 信号前缀 | 章节 |
|---|---|---|---|
| stream（tile 之间） | 32-bit；北出 6/入 4，南出 4/入 6，东西各 4/4 | `ss_{n,s,e,w}_{i,o}` | §1 |
| stream（tile 内端点） | core 1/1、DMA 2/2、TileControl 1/1、FIFO 1/1、trace 0/2 | 由 `noc_ss` 内部连接 | §1 |
| 相邻存储 | core 侧 3 组主口（S/W/N），存储侧 3 组从口（被 E/N/S 核访问） | `dm_*` | §2.1 |
| cascade | 512-bit；入口北/西二选一，出口南/东二选一 | `casc_*` | §2.2 |
| 锁 | core 访问 S/W/N/本地 4 个锁模块；本地锁模块被 4 个核、DMA、MM 访问 | `lk_*` | §4 |
| DMA | 2 S2MM + 2 MM2S，16 BD | 无独立外部信号（走 stream + cfg） | §5 |
| 配置/控制 | MM-AXI 1 MB 窗口；control packet；core 控制/状态 | `cfg_*`、`core_*` | §6 |
| 事件/trace | 16-bit core 事件；广播 16 路×方向；2 条 trace 流 | `evt_*`、`bc_*`、`ctr_*` | §7 |
| 时钟复位 | 单时钟域；常开域内的复位/门控寄存器 | `clk`、`rst_n` | §8 |

### 0.2 Open-XDNA 通用约定（草案）

1. **方向**：信号名后缀 `_i` / `_o` 均相对 CT tile；方向字母 `n/s/e/w` 指“对方在哪一侧”。
2. **握手**：
   - valid/ready：`valid` 拉高后在 `ready` 到来之前保持数据不变；`valid & ready` 的那一拍传输一次；`ready` 可以依赖 `valid`，`valid` 不得依赖 `ready`（AXI4-Stream 规则）。
   - req/gnt：请求方拉 `req` 并保持地址/数据，受理方用 `gnt` 应答；未受理则下一拍重发（与 AM020 p26 “败者停一拍后重试”一致）。`gnt` 与 `req` 的拍距由参数给出：锁和配置为同拍（0），存储口为 1（见 §2.1）。
3. **类型**：接口用 `rtl/common/` 下 `oxd_pkg` 中的 packed struct 定义（Verilator 友好），不强制用 SV `interface`。
4. **参数**：位宽、端口数、FIFO 深度、边界寄存级数都是参数，默认值取 AIE2 规格。

---

## 1. Stream switch

### 1.1 AIE2 事实

**端口数**（TM `getNumDest/SourceSwitchboxConnections`；aie-rt `STREAM_SWITCH_MASTER/SLAVE_CONFIG_*`；AM020 p21、p23）：

| 端口组 | master（switch 输出） | slave（switch 输入） | 对端 |
|---|---:|---:|---|
| North | 6 | 4 | 北邻 tile 的 South |
| South | 4 | 6 | 南邻 tile（CT 或 MT）的 North |
| East | 4 | 4 | 东邻 tile 的 West |
| West | 4 | 4 | 西邻 tile 的 East |
| Core | 1 | 1 | 本 tile core 的 `MS` / `SS` |
| DMA | 2 | 2 | 本 tile DMA 的 S2MM 0/1 / MM2S 0/1 |
| TileControl | 1 | 1 | 控制包处理器（入：控制包；出：读响应 / task-complete-token） |
| FIFO | 1 | 1 | 可插入的 16 深 FIFO |
| Trace | 0 | 2 | core trace、memory module trace |
| **合计** | **23** | **25** | |

阵列边缘缺失方向的端口数为 0（TM）。

**数据与时延**：

- 每个端口 32 bit，带 TLAST；内部 FIFO 字宽 34 bit（32 数据 + 1 奇偶 + 1 TLAST）（AM020 p21）。
- 外部口、本地 slave 口：2 拍、4 深；本地 master 口：1 拍、2 深；穿越开关 3–4 拍、6–8 深（不含包仲裁）（AM020 p22）。

**交换方式**（AM020 p23；aie-rt）：

1. 每个端口配置为电路交换或分组交换，二选一。
2. 电路交换：master 配置寄存器 `[6:0]` 写源 slave 号；一个 slave 可同时驱动多个 master（多播）。任一接收方不就绪，整个多播停住（AM020 p30）。
3. 分组交换：slave 口有 4 个 slot，每个 slot 含 `ID[4:0]`、`MASK[4:0]`、`MSEL[1:0]`、`ARBIT[2:0]`、`ENABLE`；包头 ID 与 slot 匹配后选中某个仲裁器（共 6 个，每个 4 个 msel），由仲裁器把输出口分给该包，直到 TLAST 才释放（TM `getNumSlaveSlots/Arbiters/MselsPerArbiter`；SPEC 同步与流指令章 AXI-Stream 小节）。
4. master 配置还有 `drop_header` 位：转发时去掉包头（aie-rt）。
5. 另有 deterministic merge 寄存器，可把若干 slave 按固定包数轮流合并（aie-rt `STREAM_SWITCH_DETERMINISTIC_MERGE_*`）。

**包头格式**（AM020 p23 Table 2；SPEC `mov.ph`）：

```text
 31      30:28   27:21        20:16       15    14:12       11:5     4:0
+------+-------+------------+-----------+-----+-----------+--------+-----------+
|parity| 000   | src_col[6:0]| src_row[4:0]| 0 | pkt_type[2:0]| 0000000| stream_id[4:0] |
+------+-------+------------+-----------+-----+-----------+--------+-----------+
parity = 奇校验
```

**core 直连口**：1 入 1 出，各 32 bit，core 侧无 FIFO（AM020 p24）。阻塞读写在空/满时停顿 core；非阻塞变体把成败写进 `srSS0` / `srMS0`（SPEC 同步与流指令章）。实测两 tile 间连续非阻塞写，接收端不读时前 18 次成功（实测记录）。

**背压**：每一跳都是 valid/ready 式握手，没有丢包（AM020 p21、p29）。

### 1.2 Open-XDNA 接口草案

stream switch 本体放在 `rtl/noc/`（模块名暂定 `noc_ss`），CT tile 顶层 `ct_tile` 实例化它。因此 CT 有两层 stream 边界：

- **tile 之间**（`ct_tile` 端口）：四个方向的 32-bit 流束。
- **tile 内部**（`ct_core` / `ct_mem` 与 `noc_ss` 之间）：core、DMA、TileControl、trace 端点。

**通用流类型** `oxd_axis32_t`（方向相对发送方）：

| 信号 | 位宽 | 说明 |
|---|---:|---|
| `tvalid` | 1 | 发送方数据有效 |
| `tdata` | 32 | 数据 |
| `tlast` | 1 | 包尾（电路交换下也透传） |
| `tready` | 1 | 接收方可接收（反向） |

**`ct_tile` 的 tile 间流端口**：

| 信号 | 方向 | 宽度 | 说明 |
|---|---|---|---|
| `ss_n_o[NUM_N_OUT]` | out | `NUM_N_OUT=6` × 流 | 送北邻 |
| `ss_n_i[NUM_N_IN]` | in | `NUM_N_IN=4` × 流 | 来自北邻 |
| `ss_s_o[NUM_S_OUT]` | out | `NUM_S_OUT=4` × 流 | 送南邻 |
| `ss_s_i[NUM_S_IN]` | in | `NUM_S_IN=6` × 流 | 来自南邻 |
| `ss_e_o[4]` / `ss_e_i[4]` | out / in | 4 × 流 | 东邻 |
| `ss_w_o[4]` / `ss_w_i[4]` | out / in | 4 × 流 | 西邻 |

（每个“流”包含 `tvalid/tdata/tlast` 同向、`tready` 反向。）

**tile 内端点**（`ct_core` / `ct_mem` 侧，方向相对 core/mem）：

| 端点 | 信号 | 方向 | 说明 |
|---|---|---|---|
| core 输入 | `core_ss_i` | in | 来自 switch master `Core0`；`mov r, SS` 消费 |
| core 输出 | `core_ms_o` | out | 送 switch slave `Core0`；`mov ms, r` / `mov.ph` / `mov.cph` 产生 |
| DMA S2MM | `dma_s2mm_i[2]` | in | 来自 switch master `DMA0/1` |
| DMA MM2S | `dma_mm2s_o[2]` | out | 送 switch slave `DMA0/1` |
| 控制包入 | `tctl_i` | in | 来自 switch master `TileCtrl` |
| 控制响应 / 令牌出 | `tctl_o` | out | 送 switch slave `TileCtrl` |
| trace | `trace_core_o`、`trace_mem_o` | out | 送 switch slave `Trace0/1`；tier1 可接常 0 |

**与 AIE2 的差异与理由**：

| 项 | AIE2 | Open-XDNA | 理由 |
|---|---|---|---|
| 奇偶位 | 34-bit FIFO 含 1 位奇偶 | 不传奇偶 | FPGA 内部连线，奇偶无收益；包头奇校验位仍按格式生成和检查 |
| FIFO 深度/时延 | 2–4 深、1–2 拍/口 | 参数 `SS_PORT_DEPTH`、`SS_PORT_LAT`，默认取 AIE2 值 | 需要与 8845HS 实测延迟曲线对齐，同时允许做 NoC 实验 |
| 配置方式 | MM 寄存器 0x3F000 起 | 同偏移、同位域（实现子集） | 让 mlir-aie 生成的 CDO/控制包无需修改 |
| deterministic merge | 有 | tier1 不实现（寄存器读 0） | 编译器默认流程未见使用，**待确认** |

---

## 2. 相邻 CT

<!-- FIG: ct-neighbor-ports.png | 3×3 CT 网格，中心为 CT(c,r)：画出中心 core 访问的 4 个 memory module（S=(c,r-1)、W=(c-1,r)、N=(c,r+1)、本地 E=(c,r)），每条箭头标 core 地址基址（0x40000/0x50000/0x60000/0x70000）与锁号段（0–15/16–31/32–47/48–63）；另用不同颜色画中心 memory module 被哪 4 个 core 访问（本核、东邻、北邻、南邻）；cascade 用粗箭头标北→南、西→东及 ACCUMULATOR_CONTROL 选择器。 -->

### 2.1 相邻共享数据存储

#### AIE2 事实

- core 可访问 4 个 memory module：本 tile、北、南、西；阵列边缘少 1–2 个（AM020 p19）。反过来，每个 memory module 被本核及北、南、东三个邻核访问（AM020 p18 Figure 7 标注）。
- memory module 每个方向都有偶/奇两组 bank 端口，覆盖 2 个 load、1 个 store（AM020 p26）。core 的 load 口 2 × 256 bit、store 口 1 × 256 bit（AM020 p24）。
- memtile 与 CT 之间没有存储相邻关系：行 2 的 CT 的“南”不能是 MT（TM `getMemSouth`）。
- 地址映射（TM `getMem*BaseAddress`；SPEC 概述章“数据存储地址映射”；审计 E-05）：

| 方向 | 物理 memory module | core 地址范围 | 锁号（core 指令） |
|---|---|---|---|
| South | (col, row−1) | `0x40000–0x4FFFF` | 0–15 |
| West | (col−1, row) | `0x50000–0x5FFFF` | 16–31 |
| North | (col, row+1) | `0x60000–0x6FFFF` | 32–47 |
| East（本地） | (col, row) | `0x70000–0x7FFFF` | 48–63 |

- AM020 p61 把 AGU 范围写成 `0x00000–0x3FFFF`；它是否为上表的别名**待实测**（审计 P-01）。
- 访问冲突：每 bank 独立轮转仲裁，败者停一拍重试；任一口冲突使 core 整条 datapath 停顿（AM020 p26、p57）。`CORE_STATUS` 有 `memory_stall_S/W/N/E` 四个位（aie-rt）。

#### Open-XDNA 接口草案

一个“存储口束” `oxd_dm_port_t` = 3 个通道 `{lda, ldb, st}`。每个通道信号（方向相对 core）：

| 信号 | 方向 | 位宽 | 说明 |
|---|---|---:|---|
| `req` | out | 1 | 请求有效 |
| `we` | out | 1 | 1 = 写（只在 `st` 通道出现） |
| `addr` | out | 12 | 模块内 16 B 粒度地址 `addr[15:4]`（64 KB / 16 B） |
| `wide` | out | 1 | 1 = 256-bit 访问（占偶+奇两个 bank），0 = 128-bit 及以下 |
| `wdata` | out | 256 | 写数据 |
| `wmask` | out | 8 | 每 32-bit 字一个写使能 |
| `gnt` | in | 1 | 受理应答：`DM_GNT_LAT=1` 时为上一拍请求的结果（寄存器输出） |
| `rvalid` | in | 1 | 读数据有效（受理后固定 `DM_RD_LAT` 拍） |
| `rdata` | in | 256 | 读数据 |

`ct_tile` 上的相邻存储端口：

| 信号 | 方向 | 说明 |
|---|---|---|
| `dm_core_s_o/i`、`dm_core_w_o/i`、`dm_core_n_o/i` | out/in | 本 core 访问南、西、北邻的 memory module |
| `dm_mem_e_i/o`、`dm_mem_n_i/o`、`dm_mem_s_i/o` | in/out | 东邻、北邻、南邻的 core 访问本 memory module |

协议要点：

1. 地址译码在 core 侧完成：`addr[19:16]` 选方向（4=S、5=W、6=N、7=E），只把模块内地址送出。越界访问（无邻居的方向、`0x0xxxx`）在 core 侧报错并置事件，不发请求（行为**待定**，与 P-01 结果对齐）。
2. 8/16-bit 存储是读改写（AM020 p57）：由 core 内部完成，接口上只出现 32-bit 粒度的写掩码。
3. 读数据在受理后固定拍数返回；core 流水线按此安排 E5 读、E7 写回（见 [ct-uarch.md](ct-uarch.md)）。
4. **提前一拍仲裁**（参数 `DM_GNT_LAT`，默认 1）：core 在 E4 拍给出“下一拍（E5）要访问 SRAM”的请求，存储侧在该拍仲裁并把结果打入寄存器，E5 拍 `gnt` 以寄存器输出返回；E5 拍真正读写 SRAM。`gnt=0` 时 core 全流水冻结，请求保持并在下一拍重新参与仲裁。这样跨 tile 的请求、应答两条路径都是寄存器到寄存器。`DM_GNT_LAT=0`（同拍组合应答）保留作调试与对照。
5. 请求从 core 发出前，E2–E4 的流水寄存器已经把地址和写数据送到 tile 边界，因此相邻 tile 的访问不增加 load 延迟（E5 读、E7 写回不变）。

**差异与理由**：AIE2 按“偶/奇”分两组物理端口；Open-XDNA 合并为一个 256-bit 通道加 `wide` 位，由存储侧拆成偶/奇 bank 请求，接口更少，功能等价。

### 2.2 Cascade

#### AIE2 事实

- 512-bit 累加器级联，输入和输出各有 2 深 512-bit FIFO（AM020 p24）。实测：接收端暂停时，发送端前 2 次写入成功、第 3 次停顿（实测记录）。官方“最多 4 个值”与实测“2 个”的差异**待确认**。
- 方向：北→南、西→东，有水平和垂直两种；阵列边缘的起点/终点接死（AM020 p20）。
- 方向选择寄存器 `ACCUMULATOR_CONTROL`（tile 偏移 `0x36060`）：`bit0 input`（0 = 北，1 = 西），`bit1 output`（0 = 南，1 = 东）（aie-rt `xaie_core.c`）。
- core 指令：`vmov $dst, SCD`（读，`lda` 槽）、`vmov MCD, $src`（写，`st` 槽）；`crSCDEn`/`crMCDEn` 复位为 1，为 0 时读全 0 / 写丢弃；FIFO 空/满时阻塞（SPEC 同步与流指令章 Cascade 小节）。`CORE_STATUS` 有 `cascade_stall_SCD/MCD` 位（aie-rt）。

#### Open-XDNA 接口草案

| 信号 | 方向 | 位宽 | 说明 |
|---|---|---:|---|
| `casc_n_i_valid` / `casc_n_i_data` / `casc_n_i_ready` | in / in / out | 1 / `CASC_W` / 1 | 来自北邻（北邻的南出口） |
| `casc_w_i_valid` / `casc_w_i_data` / `casc_w_i_ready` | in / in / out | 1 / `CASC_W` / 1 | 来自西邻（西邻的东出口） |
| `casc_s_o_valid` / `casc_s_o_data` / `casc_s_o_ready` | out / out / in | 1 / `CASC_W` / 1 | 送南邻 |
| `casc_e_o_valid` / `casc_e_o_data` / `casc_e_o_ready` | out / out / in | 1 / `CASC_W` / 1 | 送东邻 |

- `CASC_W` 默认 512，是 ISA 契约宽度，**不随 tier2 向量位宽缩小**。若 FPGA 布线吃紧，可加参数 `CASC_PHY_W`（如 128）做多拍串行，对 core 仍呈现 512-bit 语义（**待定**）。
- 入口二选一、出口二选一的选择器在 CT 内部，受 `ACCUMULATOR_CONTROL` 控制；未选中的出口 `valid=0`，未选中的入口 `ready=0`。
- 入、出各一个深度 `CASC_FIFO_DEPTH`（默认 2）的 FIFO，放在接收侧。

---

## 3. 与 MT 的交互

<!-- FIG: ct-mt-handshake.png | 时序/泳道图：泳道 MT-DMA(MM2S) / MT 锁 / stream / CT-DMA(S2MM) / CT 锁 / CT core。画一次乒乓：MT BD acquire(MT 锁) → 发 stream（带背压）→ CT S2MM BD acquire(CT 空锁) → 写 ping → TLAST/长度到 → release(CT 满锁) → core acq(满) → 计算 → rel(空)；MT 侧 release(MT 锁)；标出两侧锁互不可见、只靠 stream 背压衔接。 -->

### 3.1 AIE2 事实

- CT 与 MT 之间**没有**相邻存储或锁的直接访问（TM `getMemSouth` 排除 MT；AM020 p74 MT DMA 只能访问东西相邻 MT）。两者只通过 stream switch 交换数据。
- 一次 MT→CT 传输由两侧 DMA 各自的 BD 完成：MT 的 MM2S BD 在 MT 的锁上 acquire/release；CT 的 S2MM BD 在 CT 的锁上 acquire/release；两侧锁互不可见，衔接靠 stream 背压（AM020 p27、p33–34）。
- 典型 CT 侧乒乓（编译器 `ObjectFifo` 展开）：S2MM 的 BD0→BD1→BD0 环；每个 BD “acquire 空锁、写满一块、release 满锁”；core “acquire 满锁、读、release 空锁”（父仓 `03_compile_flow.md`；SPEC 锁小节示例）。
- 分组交换时，S2MM 可按包头选择 BD（out-of-order 模式，BD 字 1 的 `out_of_order_bd_id`），并可在 TLAST 处结束（finish-on-TLAST）（AM020 p27；aie-rt `DMA_S2MM_0_CTRL`）。
- DMA 任务完成可发 task-complete-token：一个 stream 字，经 TileControl 出口按 controller ID（低 5 位作 packet ID）路由（AM020 p13–15；aie-rt `START_QUEUE.enable_token_issue`）。

### 3.2 Open-XDNA 接口草案

- **不新增任何 CT↔MT 专用信号**。交互完全由 §1 的 stream 端点、§4 的锁、§5 的 DMA 和 §6 的配置组成，与 AIE2 一致。
- 必须保证的行为：
  1. S2MM 在锁未获得时不从 stream 取数（`tready=0`），把背压传回 MT。
  2. MM2S 在锁未获得时不发数（`tvalid=0`）。
  3. BD 结束条件：长度计满，或（FoT 模式）收到 TLAST。
  4. 任务完成且 `enable_token_issue=1` 时，从 `tctl_o` 发一个令牌字。令牌字的具体位格式**待确认**（需从 mlir-aie/aie-rt 或实机抓取）。

---

## 4. 锁

<!-- FIG: ct-lock-access.png | 本地锁模块（16×6-bit）居中，左侧 4 个 core 请求口（本核、东邻、北邻、南邻），下方 DMA 4 通道请求口，右侧 MM-AXI 请求窗口（0x40000 + id*0x400 + rel*0x200 + val<<2）与值寄存器 0x1F000；中间画 RR 仲裁与 acquire 判定（acq_eq / acq_ge / rel）；右上角小表：core 锁号 0–63 → 方向。 -->

### 4.1 AIE2 事实

- **数量与状态**：每个 CT memory module 16 把信号量锁，状态 6 bit 无符号，无 acquired 位（AM020 p27）。
- **谁能访问**：四个方向的 core、本地 DMA、MM-AXI 主设备（AM020 p27）；core 可访问 4 个方向的锁模块（AM020 p24）。
- **core 指令语义**（SPEC 同步与流指令章“锁”）：
  1. 锁号 0–63 按 S / W / N / 本地 E 分 4 组，每组 16。
  2. `acq id, v`：`v ≥ 0` 时等到 `L == v`，不修改；`v < 0` 时等到 `L ≥ −v`，原子减 `−v`。
  3. `rel id, d`：`L = (L + d) mod 64`，越界置 `Locks_Overflow` / `Locks_Underflow`。实测 63+1→0、0−1→63，两个状态位写 1 清（实测记录）。
  4. `acq.cond` / `rel.cond`：`r26 == 0` 时为空操作。
  5. 锁指令在 E2–E5 占用锁接口（SPEC 流水线章；LLVM `SEMAPHORE`）。
  6. `v = −64`、`acq_equal` 且 `v > 63` 的行为**未定义**（审计 U-18、P-14）。
- **BD 中的锁字段**：`lock_acq_id[3:0]`、`lock_acq_value[11:5]`（7-bit 有符号）、`lock_acq_enable[12]`、`lock_rel_id[16:13]`、`lock_rel_value[24:18]`（aie-rt `DMA_BD0_5`；TM）。DMA 只能用本地 16 把锁（4-bit id）。
- **MM-AXI 访问**（aie-rt `xaie_locks_aieml.c`）：
  - 请求窗口：tile 偏移 `0x40000 + id × 0x400 + (release ? 0x200 : 0) + (val & 0x7F) << 2`，读该地址返回 bit0 = 是否成功（非阻塞）。
  - 值寄存器 `LOCKn_VALUE` = `0x1F000 + 0x10 × n`（可直接写初值）；`LOCKS_OVERFLOW` `0x1F120`、`LOCKS_UNDERFLOW` `0x1F128`；`LOCKS_EVENT_SELECTION_0..7` `0x1F100`。
- `CORE_STATUS` 有 `lock_stall_S/W/N/E` 四个位（aie-rt）。

### 4.2 Open-XDNA 接口草案

锁请求通道 `oxd_lock_req_t`（方向相对请求方）：

| 信号 | 方向 | 位宽 | 说明 |
|---|---|---:|---|
| `req` | out | 1 | 请求有效 |
| `id` | out | 4 | 模块内锁号 |
| `op` | out | 2 | `00` = REL，`01` = ACQ（按 `val` 符号区分相等/大于等于），其余保留 |
| `val` | out | 7 | 有符号值/增量 |
| `gnt` | in | 1 | 本拍操作已生效（acquire 条件满足并完成，或 release 完成） |

`ct_tile` 锁端口：

| 信号 | 方向 | 说明 |
|---|---|---|
| `lk_core_s_o/i`、`lk_core_w_o/i`、`lk_core_n_o/i` | out/in | 本 core 请求南、西、北邻锁模块 |
| `lk_mem_e_i/o`、`lk_mem_n_i/o`、`lk_mem_s_i/o` | in/out | 东、北、南邻 core 请求本锁模块 |

协议与语义：

1. **轮询式阻塞**：acquire 条件不满足时 `gnt=0`，请求方保持 `req` 每拍重试；core 因此停顿并置对应 `lock_stall_*`。这与 AIE2 的软件可见行为一致（停顿直到满足）。
2. **原子性**：锁模块每拍对同一把锁最多执行一个操作；同拍多个请求按轮转仲裁。不同锁同拍可并行（**待确认** AIE2 是否如此；对功能无影响）。
3. **溢出**：release 越界按模 64 回卷并置溢出/下溢位，与 AIE2 实测一致。
4. **MM 访问**：锁请求窗口和值寄存器按 §4.1 的偏移实现，由 §6 的配置总线进入。
5. **DMA**：4 个通道各一个本地锁请求口，在锁模块内部连接，不出 tile。

---

## 5. DMA

<!-- FIG: ct-dma-bd.png | 上半：6 个 32-bit BD 字的位域条形图（字 0–5，字段名与位段，见 §5.1 表）；下半：BD 链示意（BD0 → next_bd → BD1 → … ，valid_bd / use_next_bd），以及单个 BD 的执行流程：acquire 锁 → 3D+iteration 地址生成 → stream↔bank 搬运 → release 锁 → （可选）发 task-complete-token。 -->

### 5.1 AIE2 事实

- **通道**：2 个 S2MM（stream→存储）、2 个 MM2S（存储→stream），各一个 32-bit stream 口（AM020 p27）。
- **BD**：16 个，任意通道可用；BD 可链接下一个 BD；BD 可关联锁（AM020 p27）。BD 寄存器在 `0x1D000 + 0x20 × n`，每个 6 个字（aie-rt；TM）。
- **功能**：3 维地址 + iteration 偏移（AM020 称“4D 含 iteration-offset”）；任务队列（深 4）与 task-complete-token；S2MM finish-on-TLAST 与乱序包；S2MM 解压 / MM2S 压缩（AM020 p27；TM `getDmaTaskQueueDepth=4`、`getBDMaxDims=3`）。

**BD 字段**（aie-rt `DMA_BD0_0..5`；TM `makeAIE2CoreTileBdLayout`）：

| 字 | 位段 | 字段 | 说明 |
|---:|---|---|---|
| 0 | [27:14] | `base_address` | 起始地址，32-bit 字为单位（14 bit 覆盖 64 KB） |
| 0 | [13:0] | `buffer_length` | 长度，32-bit 字为单位 |
| 1 | [31] | `enable_compression` | 压缩/解压使能 |
| 1 | [30] | `enable_packet` | MM2S 输出前加包头 |
| 1 | [29:24] | `out_of_order_bd_id` | 乱序模式下的 BD 标识 |
| 1 | [23:19] | `packet_id` | 包头 stream ID |
| 1 | [18:16] | `packet_type` | 包头类型 |
| 2 | [25:13] | `d1_stepsize` | 第 1 维步长 |
| 2 | [12:0] | `d0_stepsize` | 第 0 维步长 |
| 3 | [28:21] | `d1_wrap` | 第 1 维长度 |
| 3 | [20:13] | `d0_wrap` | 第 0 维长度 |
| 3 | [12:0] | `d2_stepsize` | 第 2 维步长 |
| 4 | [24:19] | `iteration_current` | 当前迭代号 |
| 4 | [18:13] | `iteration_wrap` | 迭代次数 |
| 4 | [12:0] | `iteration_stepsize` | 迭代偏移步长 |
| 5 | [31] | `tlast_suppress` | MM2S 不在结尾打 TLAST |
| 5 | [30:27] | `next_bd` | 下一个 BD |
| 5 | [26] | `use_next_bd` | 是否链接 |
| 5 | [25] | `valid_bd` | BD 有效 |
| 5 | [24:18] | `lock_rel_value` | release 增量（7-bit 有符号） |
| 5 | [16:13] | `lock_rel_id` | release 锁号 |
| 5 | [12] | `lock_acq_enable` | 是否先 acquire |
| 5 | [11:5] | `lock_acq_value` | acquire 值（7-bit 有符号） |
| 5 | [3:0] | `lock_acq_id` | acquire 锁号 |

（步长/长度的“减一”编码与单位以 aie-rt / mlir-aie 为准，实现前逐字段核对，**待确认**。）

**通道寄存器**（aie-rt；TM `getDmaControlAddress/StatusAddress`）：

| 寄存器 | 偏移 | 主要字段 |
|---|---|---|
| `DMA_S2MM_{0,1}_CTRL` | `0x1DE00`、`0x1DE08` | `fot_mode`（LSB16）、`controller_id`（LSB8，8 bit）、`decompression_enable`（LSB4）、`enable_out_of_order`（LSB3）、`reset`（LSB1） |
| `DMA_S2MM_{0,1}_START_QUEUE` | `0x1DE04`、`0x1DE0C` | `enable_token_issue`[31]、`repeat_count`（LSB16，最大 255）、`start_bd_id`（LSB0） |
| `DMA_MM2S_{0,1}_CTRL/START_QUEUE` | `0x1DE10`–`0x1DE1C` | 同上（无 FoT/乱序字段，**待确认**） |
| `DMA_{S2MM,MM2S}_STATUS_{0,1}` | `0x1DF00`–`0x1DF14` | `cur_bd`、`task_queue_size`、`channel_running`、`task_queue_overflow`、`error_bd_invalid/unavailable`、`stalled_lock_acq/rel`、`stalled_stream_starvation`、`stalled_tct` 等 |
| `DMA_S2MM_CURRENT_WRITE_COUNT_{0,1}`、`FOT_COUNT_FIFO_POP_{0,1}` | `0x1DF18`–`0x1DF24` | FoT 相关计数 |

### 5.2 Open-XDNA 接口草案

- DMA 位于 CT memory module 内（`ct_mem`），**没有独立的 tile 外部信号**：对外只有 §1 的 4 个 stream 端点、§6 的寄存器、§3 的令牌输出；对内连 bank 仲裁器和本地锁模块。
- 寄存器偏移与位域按 §5.1 原样实现。字段支持范围：

| 功能 | tier1 | 说明 |
|---|---|---|
| 3D 地址 + iteration、BD 链、`repeat_count`、任务队列深 4 | 支持 | 编译器默认产物依赖这些 |
| 锁 acquire/release | 支持 | 同上 |
| `enable_packet`（MM2S 加包头）、`tlast_suppress` | 支持 | 分组路由与 trace 需要 |
| task-complete-token | 支持 | `insts.bin` 的 sync 依赖它 |
| finish-on-TLAST、out-of-order BD | 后续 | 控制包 / trace 落盘场景才用，**待评估** |
| 压缩 / 解压 | 不支持 | 首版裁剪；置位时报 `error_bd_invalid`（**待定**） |

- 内部存储口：每个 DMA 通道一个 128-bit（或 32-bit，参数 `DMA_BANK_W`）bank 请求口，与 core 的存储口一起在 bank 级轮转仲裁（见 [ct-uarch.md](ct-uarch.md)）。AIE2 的 DMA 流口是 32 bit/拍，所以 DMA 侧窄口不影响吞吐。

---

## 6. 配置与控制

<!-- FIG: ct-cfg-map.png | CT tile 1 MB 地址空间条形图（0x00000–0xFFFFF）：0x00000 数据存储 64 KB；0x11000 mem 性能计数；0x14000 mem 事件/trace；0x16000 mem 控制；0x1D000 DMA BD；0x1DE00/0x1DF00 DMA 通道；0x1F000 锁；0x20000 程序存储 16 KB；0x30000–0x31FFF core 寄存器（调试）；0x32000 core 控制/状态；0x34000 core 事件/trace/定时器；0x36000 tile 控制；0x3F000 stream switch；0x40000 锁请求窗口。旁边并排画 core 自己的地址视图（0x40000–0x7FFFF 四向数据、0x80000 起 tm 窗口），用连线说明两者不同。 -->

### 6.1 AIE2 事实

**MM-AXI 访问**：

- 外部主设备经 MM-AXI 访问 tile 内全部存储与寄存器。地址 `[31:25]` 列、`[24:20]` 行、`[19:0]` tile 内偏移；32-bit 地址/数据；从南向北逐 tile 转发，命中即访问（AM020 p20–21、p48）。
- MM-AXI 访问数据存储时会向 memory module 发两次请求（AM020 p12）。外部 MM 主设备可以停顿 core（AM020 p25）。

**CT tile 内地址分布**（aie-rt `xaiemlgbl_params.h`，只列主要块）：

| 偏移 | 内容 |
|---|---|
| `0x00000–0x0FFFF` | 数据存储 64 KB |
| `0x11000` | memory module 性能计数器 |
| `0x12000` | ECC/奇偶注错与失败地址 |
| `0x14000` | memory module 定时器、事件、广播、trace |
| `0x16000`、`0x16010` | spare、`MEMORY_CONTROL` |
| `0x1D000–0x1D1FF` | DMA BD × 16 |
| `0x1DE00`、`0x1DF00` | DMA 通道控制、状态 |
| `0x1F000–0x1F12F` | 锁值、锁事件选择、溢出/下溢 |
| `0x20000–0x23FFF` | 程序存储 16 KB（`0x24000` 注错） |
| `0x30000–0x31FFF` | core 寄存器（调试访问，如 `CORE_PC` `0x31100`、`CORE_LR` `0x31130`、`CORE_LS/LE/LC` `0x31140–0x31160`、`CORE_CR/SR` `0x31170/0x31180`） |
| `0x31500` | core 性能计数器 |
| `0x32000–0x32038` | `CORE_CONTROL`、`CORE_STATUS`、`ENABLE_EVENTS`、`RESET_EVENT`、`DEBUG_CONTROL0..2`、`DEBUG_STATUS`、`PC_EVENT0..3`、`ERROR_HALT_*`、`CORE_PROCESSOR_BUS` |
| `0x34000` | core 定时器、事件、广播、trace |
| `0x36030–0x36070` | `TILE_CONTROL`（隔离 S/W/N/E）、`ACCUMULATOR_CONTROL`、`MEMORY_CONTROL`（zeroization） |
| `0x3F000–0x3FF00` | stream switch master/slave 配置、slot、merge、事件端口选择 |
| `0x40000–0x43FFF` | 锁请求窗口（§4.1） |

**core 控制/状态**（aie-rt）：

- `CORE_CONTROL`（`0x32000`）：`enable`[0]、`reset`[1]。
- `CORE_STATUS`（`0x32004`）：`enable`[0]、`reset`[1]、`memory_stall_S/W/N/E`[2..5]、`lock_stall_S/W/N/E`[6..9]、`stream_stall_SS0`[10]、`stream_stall_MS0`[12]、`cascade_stall_SCD/MCD`[14,15]、`debug_halt`[16]、`ecc_error_stall`[17]、`ecc_scrubbing_stall`[18]、`error_halt`[19]、`core_done`[20]、`processor_bus_stall`[21]。
- core 执行 `done` 后停止并置 `core_done`（SPEC 事件与停机；实测 trace 看到 `DISABLED` 转换）。`done` 后还会执行几个包**未定义**（审计 P-04）。
- 存储 zeroization：每块存储一个寄存器位，写 1 开始，硬件完成后清 0（AM020 p77）。

**processor bus**：core 用 `lda.tm`/`st.tm` 直接读写本 tile 寄存器，core 地址 `0x80000` 起对应 tile 寄存器空间（AM020 p57；SPEC 访存章；审计 E-05）。`CORE_PROCESSOR_BUS`（`0x32038`）`enable`[0] 须置位（父仓 `07_compute_tile_uarch_isa.md` 记录读计时器前需写 1）。

**control packet**：控制包经 stream 送到 TileControl 口。包头（SPEC `mov.cph`；TXN）：

```text
 31      30:29  28:24        23:22    21:20   19:0
+------+------+------------+--------+-------+-------------+
|parity|  00  | resp_id[4:0]| op[1:0]| nw[1:0]| addr[19:0] |
+------+------+------------+--------+-------+-------------+
op: 0=写, 1=读, 2=带响应写, 3=保留；nw = 字数 − 1（最多 4 字）
```

`TILE_CONTROL` 的 `packet_handler_status` 记录首/次包头奇偶错、TLAST 错、越权访问（aie-rt）。

### 6.2 Open-XDNA 接口草案

**tile 配置总线** `cfg_*`（tile 内统一的简单请求/响应总线，方向相对 CT）：

| 信号 | 方向 | 位宽 | 说明 |
|---|---|---:|---|
| `cfg_req_i` | in | 1 | 请求有效，保持到 `cfg_ack_o` |
| `cfg_we_i` | in | 1 | 1 = 写 |
| `cfg_addr_i` | in | 20 | tile 内字节偏移（列/行已由上游译码） |
| `cfg_wdata_i` | in | 32 | 写数据 |
| `cfg_ack_o` | out | 1 | 完成（单拍脉冲） |
| `cfg_rdata_o` | out | 32 | 读数据（与 `ack` 同拍） |
| `cfg_err_o` | out | 1 | 地址未实现或访问错误（与 `ack` 同拍） |

- 上游有两个来源，在 CT 内二选一仲裁：
  1. **MM 路径**：IT/CP 发出的 MM 访问（AXI4-Lite 语义）经列内配置链送到 `cfg_*`。保留 AIE2 的地址格式（列 7 bit、行 5 bit、偏移 20 bit）。
  2. **控制包路径**：`tctl_i` 收到控制包，由 CT 内的控制包处理器（模块放 `rtl/noc/`，各 tile 复用）转成 `cfg_*` 访问；读结果和带响应写的确认从 `tctl_o` 发回。
- 访问数据存储、程序存储时，`cfg` 是 bank 仲裁的一个请求方（优先级最低，**待定**）。

**core 控制/状态信号**（方向相对 CT，供 CP/调试直接观测，同时可经寄存器读到）：

| 信号 | 方向 | 说明 |
|---|---|---|
| `core_enable_o` | out | `CORE_CONTROL.enable` 当前值 |
| `core_done_o` | out | `CORE_STATUS.core_done` |
| `core_error_halt_o` | out | `CORE_STATUS.error_halt` |
| `core_stall_o` | out | 本拍 core 处于任一停顿（调试用） |

**实现子集**（tier1）：数据/程序存储、DMA、锁、stream switch 配置、`CORE_CONTROL/STATUS`、`ACCUMULATOR_CONTROL`、`CORE_PROCESSOR_BUS`、`CORE_PC/LR/LS/LE/LC/CR/SR` 读、`MEMORY_CONTROL`。其他偏移读 0、写忽略，`cfg_err_o=0`（避免 mlir-aie 产生的无关写导致报错；是否改为报错**待定**）。

**差异与理由**：

| 项 | AIE2 | Open-XDNA | 理由 |
|---|---|---|---|
| MM 拓扑 | 每 tile 一个 MM-AXI switch，南进北传 | 列内配置链，tile 内统一 `cfg_*` 总线 | 软件可见只有地址格式，链式结构对 FPGA 友好 |
| 调试 halt/单步 | 完整 | tier1 不做，`DEBUG_*` 读 0 | 先保证功能对拍；调试经 commit trace 和仿真完成 |
| ECC/注错 | 有 | 无 | 见 [xdna-overview.md](xdna-overview.md) 简化清单 |

---

## 7. 事件、trace、性能计数、中断

### 7.1 AIE2 事实

- core 对外有 16-bit 事件接口；读 64-bit tile 定时器；32-bit 执行 trace 接口（AM020 p25、p57）。
- core 模块与 memory module 各有一套事件逻辑；事件动作（使能/关闭/复位 core、调试 halt/恢复/单步、错误 halt、计时器同步、计数器与 trace 启停、广播等）用 7-bit 事件号配置（AM020 p39–40）。
- 广播：core 模块北/南/西各 16 路，memory module 北/南/东各 16 路；core 模块东口与 memory module 西口在 tile 内相连；为防环，西出 = 内部∪东∪北∪南，东出 = 内部∪西∪北∪南，北出 = 内部∪南，南出 = 内部∪北（AM020 p41）。
- trace：每 tile 两条 trace 流（core、memory module），以 8 字分组交换包（1 头 + 7 数据）送进 stream switch；core 支持 event-time、event-PC、execution-trace 三种模式（AM020 p36–37）。
- 性能计数器：core 4 个，memory module 2 个（AM020 p38）。
- 中断：事件 → 每列一级中断处理 → NoC 接口 tile 的二级处理 → 4 根中断线（AM020 p53–54）。
- `event #0..3` 指令对应事件号 33/34/68/69（实测记录；SPEC 事件与停机）。

### 7.2 Open-XDNA 接口草案

| 信号 | 方向 | 位宽 | tier1 | 说明 |
|---|---|---:|---|---|
| `evt_core_o` | out | 16 | 实现 | core 事件脉冲（含 `event` 指令、停顿、`done`） |
| `bc_{n,s,w}_i/o`（core 模块）、`bc_{n,s,e}_i/o`（mem 模块） | in/out | 16 每方向 | 接口保留，内部接 0 | 广播事件；后续做中断与跨 tile 触发时再实现 |
| `timer_o` | out | 64 | 实现 | tile 定时器（`TIMER_LOW/HIGH`），供 `lda.tm` 读 |
| `trace_core_o` / `trace_mem_o` | out | 流 | 接 0 | 硬件 trace 包后补 |
| `irq_o` | out | 1 | 实现（简化） | `done`/错误汇总到 CP，替代 AIE2 的两级中断 |
| `ctr_*`（commit trace） | out | 见 ct-uarch | 仅仿真 | 非架构接口，用于与金模型对拍 |

差异理由：硬件 trace 与广播对“跑通编译器产物”不是必需；先用仿真侧 commit trace 解决可观测性，硬件 trace 包格式留到 B3 上板调试阶段。

---

## 8. 时钟与复位

### 8.1 AIE2 事实

- 阵列单一时钟域（AM020 p11）；接口 tile 的列时钟门控寄存器控制整列 MT 与 CT 的时钟（AM020 p12）。
- tile 的 MM-AXI、时钟门控与复位寄存器在常开域，可分别控制 core、stream switch、memory module（AM020 p8）。
- 程序与数据存储在启动和复位时清零（AM020 p19）。
- 软复位：`CORE_CONTROL.reset`（core）、`DMA_*_CTRL.reset`（DMA 通道）（aie-rt）。

### 8.2 Open-XDNA 接口草案

| 信号 | 方向 | 说明 |
|---|---|---|
| `clk` | in | 阵列唯一时钟 |
| `rst_n` | in | 同步、低有效、全 tile 复位（含配置寄存器） |

- 软复位全部做成寄存器位驱动的同步复位：`CORE_CONTROL.reset` 只复位 core 流水线与架构寄存器；DMA 通道复位只复位该通道状态机与队列。
- 不做时钟门控和常开域；需要省电时用使能位停住状态机。
- 存储清零：上电时不保证清零（FPGA BRAM 初值可设 0，但复位后不再清）；提供 `MEMORY_CONTROL` zeroization 位，由硬件逐行写 0。这与 AIE2“复位即清零”有差异，**待评估**是否影响 mlir-aie 默认流程。

---

## 9. 差异汇总

| 接口 | AIE2 | Open-XDNA 草案 | 理由 |
|---|---|---|---|
| stream | 34-bit FIFO 含奇偶 | 33 bit（数据 + TLAST），FIFO 深度参数化 | FPGA 无需奇偶；NoC 实验需要可调深度 |
| 相邻存储 | 偶/奇分组端口 | 256-bit 通道 + `wide` 位，存储侧拆分 | 接口更简单，功能等价 |
| cascade | 512-bit 物理 | 语义 512-bit，可选多拍串行 | 适配 FPGA 布线 |
| 锁 | 硬件内部实现未公开 | req/gnt 轮询，每锁每拍一操作 | 软件可见语义一致 |
| DMA | 含压缩、FoT、乱序 | tier1 不含压缩，FoT/乱序后续 | 首版聚焦编译器默认产物 |
| 配置 | 每 tile MM-AXI switch | 列内链 + `cfg_*` 总线 + 控制包处理器 | 软件可见只有地址格式 |
| 事件/trace | 完整 | 事件、定时器先做；广播、trace 包后补 | 先保证功能 |
| 时钟复位 | 门控、常开域、复位清零 | 单时钟、单复位、zeroization 寄存器 | FPGA 简化 |

## 10. 待确认清单

1. `0x00000–0x3FFFF` 与 `0x40000–0x7FFFF` 的关系（审计 P-01），决定越界访问的处理。
2. cascade FIFO 深度：官方“入/出各 2 深，最多 4 值” vs 实测“第 3 次写停顿”。
3. task-complete-token 字的位格式。
4. stream switch master `configuration[6:0]` 在分组模式下的精确位分配（arbiter / msel 使能）。
5. DMA 各字段的“减一”编码、MM2S 控制寄存器字段、`fot_mode` 宽度。
6. 锁模块对同一把锁、不同锁同拍多请求的处理方式。
7. `done` 后执行包数（P-04）；`acq` 越界值（P-14）。
8. MM 写程序存储与取指同 bank 冲突时的优先级（AM020 p24 只说需仲裁）。
9. 复位后存储不清零是否影响 mlir-aie 默认流程。
