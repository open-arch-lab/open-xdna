# CT 外部接口（边界条件）

本文列出 Compute Tile（CT）与外部的全部交互接口，包括 stream switch、相邻 CT（共享存储、cascade）、与 MT 的交互、锁、DMA、配置/控制、事件/trace/中断以及时钟复位。每个接口给出信号级定义（信号名、方向、位宽、握手）和行为规定。“实测”指在 Ryzen 7 8845HS 上的实机观察。整体架构见 [xdna-overview.md](xdna-overview.md)，CT 内部怎样实现这些接口见 [ct-uarch.md](ct-uarch.md)，目录索引见 [README.md](README.md)。

**兼容范围**：CT 的编程可见部分（端口数、普通包头与控制包请求头格式、锁语义、BD 字段、寄存器偏移、地址映射）与 AMD XDNA1（AIE-ML）二进制兼容，mlir-aie 生成的 CDO、控制包和指令流可不加修改地使用；物理实现细节（奇偶校验、ECC、FIFO 深度、门控时钟、压缩）可以不同，各节的“实现取舍”给出其中影响使用者的部分。task-complete-token、控制包响应和乱序包头中公开资料没有给出完整位域的部分，由 Open-XDNA 自行定义，只在收发两端都是 Open-XDNA 时有效（§3.3）。

---

## 0. 接口总览与通用约定

CT 的外部接口分 8 类：stream（4 个方向加 tile 内本地端点）、相邻存储（core 访问 3 个邻居，并被 3 个邻居访问）、cascade（北/西入，南/东出）、锁（core 访问 4 个方向的锁模块）、DMA（4 个 stream 端点）、配置（MM 寄存器窗口加 control packet）、事件/trace、时钟复位。

![CT 对外接口总览：ct_tile 四条边上的端口](fig/ct-intf/ct-intf-overview.png)

端口按物理方位画在对应的边上（上北、下南、左西、右东），每条线标信号前缀和位宽，线型区分 stream、相邻存储、锁、cascade 和配置。框内只画到 ct_core / ct_mem / noc_ss 三个子模块这一层。

### 0.1 接口清单

| 接口 | 规格（摘要） | Open-XDNA 信号前缀 | 章节 |
|---|---|---|---|
| stream（tile 之间） | 32-bit；北出 6/入 4，南出 4/入 6，东西各 4/4 | `ss_{n,s,e,w}_{i,o}` | §1 |
| stream（tile 内端点） | core 1/1、DMA 2/2、TileControl 1/1、FIFO 1/1、trace 0/2 | 由 `noc_ss` 内部连接 | §1 |
| 相邻存储 | core 侧 3 组主口（S/W/N），存储侧 3 组从口（被 E/N/S 核访问） | `dm_*` | §2.1 |
| cascade | 512-bit；入口北/西二选一，出口南/东二选一 | `casc_*` | §2.2 |
| 锁 | core 访问 S/W/N/本地 4 个锁模块；本地锁模块被 4 个核、DMA、MM 访问 | `lk_*` | §4 |
| DMA | 2 S2MM + 2 MM2S，16 BD | 无独立外部信号（走 stream + cfg） | §5 |
| 配置/控制 | MM-AXI 1 MB 窗口；control packet；core 控制/状态 | `cfg_*`、`core_*` | §6 |
| 事件/trace | 16-bit core 事件、定时器、中断；广播和硬件 trace 以后实现 | `evt_core_o`、`timer_o`、`irq_o` | §7 |
| 时钟复位 | 单时钟域；位置和邻居信息为静态输入 | `clk`、`rst_n`、`nbr_i`、`col_i`、`row_i` | §8 |

### 0.2 通用约定

1. **方向**：信号名后缀 `_i` / `_o` 均相对 CT tile；方向字母 `n/s/e/w` 指“对方在哪一侧”。
2. **握手**：stream、cascade 用 valid/ready，存储、锁、配置用 req/gnt。
   - valid/ready：`valid` 拉高后在 `ready` 到来之前保持数据不变；`valid & ready` 的那一拍传输一次；`ready` 可以依赖 `valid`，`valid` 不得依赖 `ready`（AXI4-Stream 规则）。唯一的例外在 tile 内部：core 的非阻塞 `MS` 写经一个内部尝试口进入本 tile Core slave 口的缓冲，只在该缓冲的寄存 ready 为 1 时置 valid，当拍即完成传输（[ct-uarch.md](ct-uarch.md) §4.2.5）。
   - req/gnt：请求方拉 `req` 并保持地址/数据，受理方用 `gnt` 应答；未受理则下一拍重发（败者停一拍后重试）。三类口的应答时序不同：存储口的授权寄存一拍并回带请求的标签，另有寄存的提交位（§2.1）；锁口在请求那一拍判定，应答只给一次、寄存一拍后请求方看到，请求方随即撤销请求至少一拍（§4.2）；配置口 `cfg_ack_o` 为可变延迟（§6.2）。
3. **类型**：接口用 `rtl/common/` 下 `oxd_pkg` 中的 packed struct 定义（Verilator 友好），不强制用 SV `interface`。
4. **参数**：位宽、端口数、FIFO 深度、边界寄存级数都是参数，默认值取各节给出的规格值。
5. **时钟与复位**：单时钟域 `clk`，同步低有效复位 `rst_n`。
6. **时序**：跨 tile 的组合路径（相邻存储仲裁、锁仲裁）是时序收敛的主要风险。授权、提交位和锁口的请求都从寄存器发出，没有同拍应答模式；存储口的请求还取决于本拍收到的授权，所以“邻 tile 的授权寄存器 → 本核停顿汇总与请求选择 → 另一个邻 tile 的仲裁 → 授权寄存器”这条组合路径跨两个 tile 边界，是时序预算的重点。理由见 [ct-uarch.md](ct-uarch.md) §4.4。

---

## 1. Stream switch

### 1.1 端口、数据与交换方式

**端口数**：

| 端口组 | master（switch 输出） | slave（switch 输入） | 对端 |
|---|---:|---:|---|
| North | 6 | 4 | 北邻 tile 的 South |
| South | 4 | 6 | 南邻 tile（CT 或 MT）的 North |
| East | 4 | 4 | 东邻 tile 的 West |
| West | 4 | 4 | 西邻 tile 的 East |
| Core | 1 | 1 | 本 tile core 的 `SS` / `MS` |
| DMA | 2 | 2 | 本 tile DMA 的 S2MM 0/1 / MM2S 0/1 |
| TileControl | 1 | 1 | 控制包处理器（入：控制包；出：读响应、写确认、错误响应、task-complete-token） |
| FIFO | 1 | 1 | 可插入的 16 深 FIFO |
| Trace | 0 | 2 | core trace、memory module trace |
| **合计** | **23** | **25** | |

阵列边缘缺失方向的端口不接外连：物理端口编号与配置寄存器保留，未接的 slave 口 valid 恒为 0，未接的 master 口 ready 恒为 0。

**数据与时延**：

- 每个端口 32 bit，带 TLAST；端口与 FIFO 的数据字宽为 33 bit（32 数据 + 1 TLAST），不含奇偶位。
- 时延与深度：参考硬件的规格是外部口、本地 slave 口 2 拍、4 深，本地 master 口 1 拍、2 深，穿越开关 3–4 拍、6–8 深（不含包仲裁）。Open-XDNA 的时延与此相同，每个端口缓冲多 1 项，即 5 深和 3 深，穿越开关 8–10 深，理由见 [ss-uarch.md](ss-uarch.md) §6.2。

**交换方式**：

1. 每个端口配置为电路交换或分组交换，二选一。
2. 电路交换：master 配置寄存器 `[4:0]` 写源 slave 号；一个 slave 可同时驱动多个 master（多播）。任一接收方不就绪，整个多播停住。
3. 分组交换：slave 口有 4 个 slot，每个 slot 含 `ID[4:0]`、`MASK[4:0]`、`MSEL[1:0]`、`ARBIT[2:0]`、`ENABLE`；包头 ID 与 slot 匹配后选中某个仲裁器（共 6 个，每个 4 个 msel），由仲裁器把输出口分给该包，直到 TLAST 才释放。
4. master 配置还有 `drop_header` 位：转发时去掉包头。
5. 另有 deterministic merge 寄存器，可把若干 slave 按固定包数轮流合并（`STREAM_SWITCH_DETERMINISTIC_MERGE_*`）。

**配置寄存器**（tile 内偏移，`m`、`s` 为物理 master / slave 端口序号）：

- Master 配置 `0x3F000 + 4·m`：`[31]` master 使能，`[30]` 分组使能，`[7]` drop header，`[6:3]` MSelEn 位图（该 arbiter 下接收哪几个 msel），`[2:0]` arbiter 号。电路交换时 `[4:0]` 为源 slave 号。
- Slave 配置 `0x3F100 + 4·s`：`[31]` slave 使能，`[30]` 分组使能。
- Slave slot `0x3F200 + 0x10·s + 4·i`（`i = 0..3`）：`[28:24]` packet ID，`[20:16]` mask，`[8]` slot 使能，`[5:4]` MSel，`[2:0]` arbiter。
- 匹配规则：`(header_id & mask) == (slot_id & mask)`；slot 按序号依次匹配，packet type 不参与匹配。master 只接收 arbiter 号相同、且 MSelEn 中对应 msel 位为 1 的包。
- 复位后所有端口和 slot 禁用。
- 示例：arbiter 2、MSel 0 和 3、drop header 的 master 配置字为 `0xC00000CA`；对应 slave 配置为 `0xC0000000`；ID `0x15`、mask `0x1F`、MSel 3、arbiter 2 的 slot 为 `0x151F0132`。

**包头格式**（发出包头的一方填写奇校验位；stream switch 转发时不检查，只有控制包处理器检查，见 §6.1）：

```text
 31      30:28   27:21        20:16       15    14:12       11:5     4:0
+------+-------+------------+-----------+-----+-----------+--------+-----------+
|parity| 000   | src_col[6:0]| src_row[4:0]| 0 | pkt_type[2:0]| 0000000| stream_id[4:0] |
+------+-------+------------+-----------+-----+-----------+--------+-----------+
parity = 奇校验
```

普通包头的 `[11:5]` 为 0（AM020）。Open-XDNA 的令牌、响应和乱序包头使用这几位，属于私有扩展，见 §3.3。

**core 直连口**：1 入 1 出，各 32 bit，core 侧没有额外的链路 FIFO（core 内已登记的流读结果槽不计入路径容量）。阻塞读写在空/满时停顿 core；非阻塞变体把成败写进 `srSS0` / `srMS0`。实测两 tile 间连续非阻塞写，接收端不读时前 18 次成功（在 8845HS 上实测）。

**背压**：每一跳都是 valid/ready 式握手，下游不就绪时上游等待，不会因此丢字。没有去处的包由 slave 口整包丢弃，见 §1.3。

### 1.2 信号定义

stream switch 本体放在 `rtl/noc/`（模块名 `noc_ss`，内部结构见 [ss-uarch.md](ss-uarch.md)），CT tile 顶层 `ct_tile` 实例化它。因此 CT 有两层 stream 边界：

- **tile 之间**（`ct_tile` 端口）：四个方向的 32-bit 流束。
- **tile 内部**（`ct_core` / `ct_mem` 与 `noc_ss` 之间）：core、DMA、TileControl、trace 端点。

**通用流类型** `oxd_axis32_t`（方向相对发送方）：

| 信号 | 位宽 | 说明 |
|---|---:|---|
| `tvalid` | 1 | 发送方数据有效 |
| `tdata` | 32 | 数据 |
| `tlast` | 1 | 包尾（电路交换下也透传） |
| `*_ready_*` | 1 | 接收方可接收（反向），是单独的端口，不在结构体中 |

**`ct_tile` 的 tile 间流端口**：

| 信号 | 方向 | 宽度 | 说明 |
|---|---|---|---|
| `ss_n_o[6]` | out | 6 × 流 | 送北邻 |
| `ss_n_i[4]` | in | 4 × 流 | 来自北邻 |
| `ss_s_o[4]` | out | 4 × 流 | 送南邻 |
| `ss_s_i[6]` | in | 6 × 流 | 来自南邻 |
| `ss_e_o[4]` / `ss_e_i[4]` | out / in | 4 × 流 | 东邻 |
| `ss_w_o[4]` / `ss_w_i[4]` | out / in | 4 × 流 | 西邻 |

（每个“流”包含 `tvalid/tdata/tlast` 同向。反向的就绪信号每条流一位，例如 `ss_n_o` 对应输入 `ss_n_ready_i`，`ss_n_i` 对应输出 `ss_n_ready_o`。）

**tile 内端点**（方向相对信号所在的模块）：

| 端点 | 信号 | 方向 | 说明 |
|---|---|---|---|
| core 输入 | `ct_core` 的 `ss_i` | in | 来自 switch master `Core0`；`mov r, SS` 消费 |
| core 输出 | `ct_core` 的 `ms_o` | out | 送 switch slave `Core0`；`mov ms, r` / `mov.ph` / `mov.cph` 产生 |
| DMA S2MM | `ct_mem` 的 `s2mm_i[2]` | in | 来自 switch master `DMA0/1` |
| DMA MM2S | `ct_mem` 的 `mm2s_o[2]` | out | 送 switch slave `DMA0/1` |
| 控制包入 | `noc_ctrl_pkt` 的 `in_i` | in | 来自 switch master `TileCtrl` |
| 控制响应 / 令牌出 | `noc_ctrl_pkt` 的 `out_o` | out | 送 switch slave `TileCtrl`；在控制响应与 4 个 DMA 通道的令牌之间按包轮转，选中后锁定到尾字握手（§3.3） |
| trace | — | — | switch slave `Trace0/1` 的 valid 恒为 0，硬件 trace 以后实现 |

### 1.3 实现取舍

- 流水线内部不传奇偶位：片内短距离连线上奇偶校验收益很小，为简化不实现；对软件无影响，包头奇校验位仍按格式处理。
- FIFO 深度和端口时延做成参数，默认值与 8845HS 实测延迟对齐，同时可用于 NoC 实验。
- 配置沿用 MM 寄存器 `0x3F000` 起的偏移和位域（实现子集），mlir-aie 生成的 CDO 与控制包无需修改。
- deterministic merge：本版不实现，计划放在 tier2，行为见 [ss-uarch.md](ss-uarch.md) §2.7；mlir-aie 的普通路由不写这些寄存器，tier1 相关寄存器读 0。
- stream switch 的异常配置（slot 重叠、包头不命中、无订阅、arbiter 号 6/7、drop header 的边界）按 [ss-uarch.md](ss-uarch.md) §2.1、§2.4、§6.5 的规定：slot 按 0→3 取第一个命中；未命中、无订阅、arbiter 号 6/7 的包整包丢弃。

---

## 2. 相邻 CT

![相邻 CT 之间的存储、锁与 cascade](fig/ct-intf/ct-neighbor-ports.png)

(a) 从中心 core 出发，看它访问的 4 块存储各在哪、core 地址基址和锁号段是多少；(b) 反过来看中心存储被哪 4 个 core 访问；(c) 是 cascade 的固定走向和 ACCUMULATOR_CONTROL 的两个选择位。

### 2.1 相邻共享数据存储

#### 访问关系与地址映射

- core 可访问 4 个 memory module：本 tile、北、南、西；阵列边缘少 1–2 个。反过来，每个 memory module 被本核及北、南、东三个邻核访问。
- memory module 每个方向的访问覆盖 2 个 load、1 个 store。core 的 load 口 2 × 256 bit、store 口 1 × 256 bit。
- memtile 与 CT 之间没有存储相邻关系：行 2 的 CT 的“南”不能是 MT。
- 地址映射：

| 方向 | 物理 memory module | core 地址范围 | 锁号（core 指令） |
|---|---|---|---|
| South | (col, row−1) | `0x40000–0x4FFFF` | 0–15 |
| West | (col−1, row) | `0x50000–0x5FFFF` | 16–31 |
| North | (col, row+1) | `0x60000–0x6FFFF` | 32–47 |
| East（本地） | (col, row) | `0x70000–0x7FFFF` | 48–63 |

- 低窗口 `0x00000–0x3FFFF` 是上表四个窗口的别名：块 `0x00000`、`0x10000`、`0x20000`、`0x30000` 依次等同 South、West、North、本地，即地址 `A` 按 `A ^ 0x40000` 访问。读写都落到对应的 memory module，读不返回 0，core 也不停顿。每次低窗口访问置位 `DM_ADDRESS_OUT_OF_RANGE` 事件及所在错误组的事件，高窗口访问不置。
- 指针后增不回绕：`0x3FFFC` 加 4 得 `0x40000`，`0x7FFFC` 加 4 得 `0x80000`，指针保留 20 位。
- 缺邻居的方向由 `ct_tile` 的静态输入 `nbr_i` 给出，南、西、北各一位。访问这些方向时 core 不发请求，在 core 侧就地完成访问：读返回 0，写丢弃，置 `DM_ACCESS_TO_UNAVAILABLE` 事件（及所在错误组事件），core 不停顿。参考硬件此时读回非零的不确定值（指令集规范 §1.2.1 第 3 条），Open-XDNA 取确定的 0。
- 普通访存的地址不小于 `0x80000` 时没有对应的存储，处理与缺邻居的方向相同。处理器总线只能用 `lda.tm`/`st.tm` 访问。
- 低窗口访问缺邻居的方向：先按别名转成高窗口，再按上一条处理，同时置 `DM_ADDRESS_OUT_OF_RANGE`。
- 访问不会跨窗口：地址按访问宽度向下对齐（8、16、32 bit 标量分别按 1、2、4 B，128 bit 按 16 B，256 bit 按 32 B，指令集规范 §5.3.2、§5.4.2），64 KB 窗口边界是 32 B 的整数倍，所以任何一次访问都落在同一个窗口内。
- 错误停核：tier1 不实现 `ERROR_HALT_*`（读 0、写忽略），低窗口和缺邻居访问只置事件，不能配置成停核。
- 访问冲突：每 bank 独立轮转仲裁，败者停一拍重试；任一口冲突使 core 整条 datapath 停顿。`CORE_STATUS` 有 `memory_stall_S/W/N/E` 四个位。

#### 接口信号

每个方向有 3 个通道，依次为 `lda`、`ldb`、`st`。每个通道的请求为类型 `oxd_dm_req_t`，应答为类型 `oxd_dm_rsp_t`，信号如下（方向相对 core）：

| 信号 | 方向 | 位宽 | 说明 |
|---|---|---:|---|
| `req` | out | 1 | 请求有效 |
| `we` | out | 1 | 1 = 写（只在 `st` 通道出现） |
| `addr` | out | 12 | 模块内 16 B 粒度地址 `addr[15:4]`（64 KB / 16 B） |
| `wide` | out | 1 | 1 = 256-bit 访问（占偶+奇两个 bank），0 = 128-bit 及以下 |
| `wdata` | out | 256 | 写数据 |
| `wmask` | out | 8 | 每 32-bit 字一个写使能 |
| `tag` | out | 6 | 事务标签：发射序号 `seq` 低 4 位 + 通道 2 位 |
| `commit` / `ctag` | out | 1 / 6 | 提交位及其标签，寄存器输出：初发取请求那一拍的 `step`，重发恒为 1 |
| `gnt` / `gtag` | in | 1 / 6 | 授权，寄存器输出，回带上一拍请求的标签 |
| `rvalid` / `rtag` | in | 1 / 6 | 读数据有效（访问后固定 `DM_RD_LAT` 拍，基准为 1；取更大值时 core 在结果未到时保持消费级，并按延迟增加保持寄存器项数）及其标签 |
| `rdata` | in | 256 | 读数据 |

`ct_tile` 上的相邻存储端口：

| 信号 | 方向 | 说明 |
|---|---|---|
| `dm_s_req_o` / `dm_s_rsp_i`、`dm_w_req_o` / `dm_w_rsp_i`、`dm_n_req_o` / `dm_n_rsp_i` | out / in | 本 core 访问南、西、北邻的 memory module |
| `dm_e_req_i` / `dm_e_rsp_o`、`dm_n_req_i` / `dm_n_rsp_o`、`dm_s_req_i` / `dm_s_rsp_o` | in / out | 东邻、北邻、南邻的 core 访问本 memory module |

协议要点：

1. 地址译码在 core 侧完成：`addr[19:16]` 选方向（4=S、5=W、6=N、7=E），只把模块内地址送出。低窗口访问（`addr[19:18]=00`）先把 `addr[18]` 置 1 再译码，同时置 `DM_ADDRESS_OUT_OF_RANGE` 事件，不停顿 core。无邻居的方向（阵列边缘）按上文规定在 core 侧完成，不发请求。
2. 8/16-bit 存储是读改写：由 core 内部完成，接口上只出现 32-bit 粒度的写掩码。
3. 读数据在访问后固定拍数返回并带标签；core 流水线按此安排 E5 读、E7 写回（见 [ct-uarch.md](ct-uarch.md)）。
4. **提前一拍仲裁与提交**：每个通道每拍只发一笔请求；还有等待重发的老访问时，不发出新的初次请求。core 在 E4 拍给出“下一拍（E5）要访问 SRAM”的请求和标签，存储侧在该拍仲裁，把授权和标签打入寄存器；core 在同一个时钟沿把本拍是否推进锁存为提交位。下一拍存储侧只在“`gtag` 与 `ctag` 相同、`gnt` = 1、`commit` = 1”时读写 SRAM；`commit` = 0 的授权作废，不访问 SRAM，也不移动轮转指针。core 在访问级没有匹配的有效授权时全流水冻结，从保持副本重发，提交位恒为 1。授权固定晚一拍，不提供同拍应答模式。完整规则见 [ct-uarch.md](ct-uarch.md) §4.2.3。
5. 请求从 core 发出前，E2–E4 的流水寄存器已经把地址和写数据送到 tile 边界，因此相邻 tile 的访问不增加 load 延迟（E5 读、E7 写回不变）。

#### 实现取舍

Open-XDNA 的每个访问通道合并为一个 256-bit 端口加 `wide` 位，由存储侧拆成偶/奇 bank 请求，而不是按偶/奇分两组物理端口。这样接口更少；对软件的功能和地址映射没有影响。

低窗口别名在 core 侧译码时处理，存储侧不感知；别名访问与同一物理地址的高窗口访问在 bank 仲裁中等价。

### 2.2 Cascade

#### 级联规则

- 512-bit 累加器级联。单跳只缓冲 2 个 512-bit 值：接收端暂停时，发送端前 2 次写入成功，第 3 次写入停顿，直到接收端读走一项；接收端延迟越久，第 3 次写入多停越久。北→南和西→东两个方向行为一致，值按写入顺序读出。
- 方向：北→南、西→东，有水平和垂直两种；阵列边缘的起点/终点接死。
- 方向选择寄存器 `ACCUMULATOR_CONTROL`（tile 偏移 `0x36060`）：`bit0 input`（0 = 北，1 = 西），`bit1 output`（0 = 南，1 = 东）。
- core 指令：`vmov $dst, SCD`（读，`lda` 槽）、`vmov MCD, $src`（写，`st` 槽）；`crSCDEn`/`crMCDEn` 复位为 1，为 0 时读全 0 / 写丢弃；FIFO 空/满时阻塞。`crSCDEn` 在 E5 采样，`crMCDEn` 在 E1 采样（指令集规范 §8.2.2）；`crMCDEn` 为 0 的写不握手、不等待。`CORE_STATUS` 有 `cascade_stall_SCD/MCD` 位。

#### 接口信号

| 信号 | 方向 | 位宽 | 说明 |
|---|---|---:|---|
| `casc_n_valid_i` / `casc_n_data_i` / `casc_n_ready_o` | in / in / out | 1 / `CASC_W` / 1 | 来自北邻（北邻的南出口） |
| `casc_w_valid_i` / `casc_w_data_i` / `casc_w_ready_o` | in / in / out | 1 / `CASC_W` / 1 | 来自西邻（西邻的东出口） |
| `casc_s_valid_o` / `casc_s_data_o` / `casc_s_ready_i` | out / out / in | 1 / `CASC_W` / 1 | 送南邻 |
| `casc_e_valid_o` / `casc_e_data_o` / `casc_e_ready_i` | out / out / in | 1 / `CASC_W` / 1 | 送东邻 |

- `CASC_W` 默认 512，是 ISA 契约宽度，**不随 tier2 向量位宽缩小**。tier1 固定 512 bit、不做串行化；只有后端布线确实需要时才加参数 `CASC_PHY_W`（如 128）做多拍串行，对 core 仍呈现 512-bit 语义。
- 入口二选一、出口二选一的选择器在 CT 内部，受 `ACCUMULATOR_CONTROL` 控制；未选中的出口 `valid=0`，未选中的入口 `ready=0`。
- 两项缓冲全部在接收侧 FIFO，深度 `CASC_FIFO_DEPTH`（默认 2），发送侧不额外存值。接收侧 ready 由寄存器给出，等于本拍开始时的项数小于 2；缓冲已满时，本拍取走一项，下一拍 ready 才变为 1。不需要 skid 项，单跳容量正好是 2，与实测一致。接收核是否在运行、`crSCDEn` 是什么值都不影响 FIFO 接收（容量仍为 2）；`ACCUMULATOR_CONTROL` 未选中的入口 ready = 0（容量 0）。

#### 实现取舍

北/西两个入口、南/东两个出口各有独立的 valid/data/ready，由 `ACCUMULATOR_CONTROL` 选择；语义宽度固定 512 bit，tier1 不做串行化；后端布线确实需要时可用 `CASC_PHY_W` 做多拍串行，软件看到的仍是 512-bit 一次传输。

---

## 3. 与 MT 的交互

![MT → CT 一次乒乓传输的时序](fig/ct-intf/ct-mt-handshake.png)

横轴是时间，每条泳道一个参与者；两侧各自的锁只管本侧缓冲，彼此看不见，中间靠 stream 的背压（tready=0）衔接。CT core 消费慢时，背压会一路传回 MT DMA。

### 3.1 传输模型

- CT 与 MT 之间**没有**相邻存储或锁的直接访问（MT DMA 只能访问东西相邻 MT）。两者只通过 stream switch 交换数据。
- 一次 MT→CT 传输由两侧 DMA 各自的 BD 完成：MT 的 MM2S BD 在 MT 的锁上 acquire/release；CT 的 S2MM BD 在 CT 的锁上 acquire/release；两侧锁互不可见，衔接靠 stream 背压。
- 典型 CT 侧乒乓（编译器 `ObjectFifo` 展开）：S2MM 的 BD0→BD1→BD0 环；每个 BD “acquire 空锁、写满一块、release 满锁”；core “acquire 满锁、读、release 空锁”。
- 分组交换时，S2MM 可按包头选择 BD（out-of-order 模式，包头中的编号来自发送方 BD 的 `out_of_order_bd_id`，§3.3），并可在 TLAST 处结束（finish-on-TLAST）；这两项是 tier2 功能（§5.2）。
- DMA 任务完成可发 task-complete-token：由 TileControl 出口注入，普通情况是单字包（`fot_mode = 10` 带计数时是以最后一个计数字结束的整包），`[4:0]` 是路由用的 packet ID，取自该 DMA 通道 CTRL 寄存器 `controller_id[7:0]` 的低 5 位，其余位的格式见 §3.3。

### 3.2 接口要求

- **没有 CT↔MT 专用信号**。交互完全由 §1 的 stream 端点、§4 的锁、§5 的 DMA 和 §6 的配置组成。
- 必须保证的行为：
  1. S2MM 的 BD 在获得自己的锁之前不从 stream 取负载；这时如果没有更早的 BD 还在收数，`tready=0`，把背压传回 MT。乱序模式的包头例外：要先取走包头才知道用哪个 BD。
  2. MM2S 的 BD 在获得自己的锁之前不读存储、不发数；更早的 BD 已经读出的数据照常发完。
  3. BD 结束条件：普通模式只看长度，TLAST 不影响 BD 边界。FoT 和乱序模式（tier2）见到负载的 TLAST 正常结束，与长度同拍到达也算正常；长度先到则置错误位并停止通道。细则见 §5.2。
  4. 任务完成且 `enable_token_issue=1` 时，从 TileControl 出口发一个令牌包。令牌按完整队列任务的完成产生，队列任务中首个和中间 BD 的完成不单独发令牌。格式与发送规则见 §3.3。

### 3.3 线上格式的兼容范围

CT 经 stream 产生或消费的字按兼容程度分三类：

1. **与 AM020 一致**：普通包头（`[11:5]` 为 0，§1.1）；控制包请求头（§6.1）。
2. **与 AMD 公开描述一致**：控制包读响应为包头加 1～4 个数据字，带响应写的确认只有包头，响应包头的 stream ID 取自控制头的 `resp_id`，控制包出错时响应的 packet type 为 7；task-complete-token 是经 TileControl 出口注入的单字包，`[4:0]` 取 `controller_id` 的低 5 位用于选路。
3. **Open-XDNA 私有扩展**：公开资料没有给出完整位域的部分由 Open-XDNA 定义。只有收发两端都是 Open-XDNA（包括 Open-XDNA 的 CP 固件）时才有效，不承诺与 AMD 端点兼容：
   - 令牌字：packet type = 0；源列、源行取发送 tile 的位置，填在 `[27:21]`、`[20:16]`（同普通包头）；`[7:5]` = `controller_id[7:5]`，`[8]` 方向（0 = S2MM，1 = MM2S），`[9]` 通道号的最低位，`[29:28]` 通道号的高 2 位（CT、IT 每个方向只有两个通道，恒为 0），`[10]` 带计数标志，`[11]` 清零。这些位只在令牌字上使用，路由只看 `[4:0]`。
   - 控制包响应：正常响应的 packet type = 0，`[5]` 区分读响应（0）与写确认（1）。
   - 出错响应：单字包，带 TLAST，packet type = 7，`[5]` 与正常响应相同，没有数据字。
   - 乱序 BD 号：MM2S 在 `enable_packet` 时总把自己 BD 的 `out_of_order_bd_id`（CT 在字 1，MT 在字 0，IT 在字 2）填到包头 `[10:5]`，该字段默认 0 时与普通包头相同；S2MM 乱序模式从包头 `[10:5]` 取 BD 号（§5.1）。

所有包头字都在字段填完之后重算 `[31]` 奇校验；数据字（读响应数据、计数字）不套用包头格式。

使用私有扩展时的规则：

- **区分令牌与响应**：不靠 packet type。CP 为令牌和控制包响应分配不相交的 stream ID，收到后按 ID 分流。
- **保留包头**：令牌、控制包响应和乱序包的整条路由都必须保留包头，不能沿用 shim South 方向默认丢头的配置；包头被丢掉时接收方无法识别，等待令牌的同步会永远等下去。
- **TileControl 出口**：在控制包响应和本 tile 全部 DMA 通道（CT、IT 4 个，MT 12 个）的令牌包之间按包轮转；选中一个来源后锁定到该包尾字握手，包不交织。
- **带计数的令牌**（`fot_mode = 10`，tier2）：令牌字与其后的计数字是同一个包，令牌字是包头，每个以 TLAST 结束的 BD 一个计数字，格式同 `FOT_COUNT_FIFO_POP`（`[31]` 固定为 1 表示有效、`[30]` 任务内最后一项、`[29:24]` BD 号、`[17:0]` 字数），不做包头奇校验，最后一个计数字带 TLAST。`fot_mode = 10` 要求 `enable_token_issue = 1`（§5.2）。出口按包锁定，所以 CP 不会看到其他包插在令牌和计数之间。任务没有计数时带计数标志为 0，令牌字本身带 TLAST。
- **令牌未发出时不启动新任务**：每个通道 1 个待发令牌寄存器。带令牌的任务在令牌包（含计数）的最后一个字发出之前，通道不启动下一个任务；不带令牌的任务之间可以首尾相接（[dma-uarch.md](dma-uarch.md) §2.3）。
- **软复位**：任务已经完成的令牌照常发出，不论是否已经开始注入；已开始注入的令牌包保留包源、计数和 TLAST，发到尾字握手为止，避免下游仲裁器一直等不到包尾。完整的复位规则见 §8.2。

---

## 4. 锁

![CT 本地锁模块：请求方、仲裁与判定](fig/ct-intf/ct-lock-access.png)

左边 4 个 core 口、下边 4 个 DMA 通道、右边 MM-AXI 都汇到 RR 仲裁，再由判定逻辑读改 16 把锁。右下小表把 core 指令里的锁号 0–63 换算成方向；注意邻核用自己的方向给这组锁编号。

### 4.1 锁的规格与访问方式

- **数量与状态**：每个 CT memory module 16 把信号量锁，状态 6 bit 无符号，无 acquired 位。
- **谁能访问**：四个方向的 core、本地 DMA、配置口（MM、控制包和 processor bus）；core 可访问 4 个方向的锁模块。
- **core 指令语义**：
  1. 锁号 0–63 按 S / W / N / 本地 E 分 4 组，每组 16。
  2. `acq id, v`：`v ≥ 0` 时等到 `L == v`，不修改；`v < 0` 时等到 `L ≥ −v`，原子减 `−v`。
  3. `rel id, d`：`L = (L + d) mod 64`，越界置 `Locks_Overflow` / `Locks_Underflow`。在 8845HS 上实测 63+1→0、0−1→63，两个状态位写 1 清。
  4. `acq.cond` / `rel.cond`：只看 `r26[0]`，为 1 时执行，为 0 时是空操作。其余位不起作用，例如 `r26` 为 2 时不执行（指令集规范 §8.1.2，在 8845HS 上实测）。
  5. 工具链调度模型把锁指令建模为占用 E2–E5（指令集规范 §3.4.2 第 5 条，这是调度约束）。Open-XDNA 的锁指令在进入 E2 时登记到 core 的按序锁事务队列，由队列向锁模块发请求；`acq` 的结果在 E8 消费，`rel` 等本包及更早包的存储写完成后才发请求（见 [ct-uarch.md](ct-uarch.md) §4.2.4）。
  6. 寄存器值取低 7 位按 7-bit 有符号数解释：64 → −64，65 → −63，127 → −1，128 → 0。
  7. 锁值 6 bit，`rel` 超出范围按模 64 回绕并置状态位：锁值 5 时，`rel +63` 得 4 并置溢出，`rel +64`（即 −64）得 5 并置下溢，`rel +65`（即 −63）得 6 并置下溢，`rel +127`（即 −1）得 4，不置状态位。
  8. `acq −64` 需要锁值 ≥ 64，永远无法满足：core 一直等待，锁值不变（锁值为 0 和 63 时都是如此）。实现上先把 7-bit 的 `v` 扩到 8 位再取反和相加，`−64` 取反得 64，不会溢出成 −64 而被误判为满足。
- **BD 中的锁字段**：`lock_acq_id[3:0]`、`lock_acq_value[11:5]`（7-bit 有符号）、`lock_acq_enable[12]`、`lock_rel_id[16:13]`、`lock_rel_value[24:18]`。DMA 只能用本地 16 把锁（4-bit id）。
- **MM-AXI 访问**：
  - 请求窗口：tile 偏移 `0x40000 + (id << 10) + (is_acq << 9) + ((val & 0x7F) << 2)`，即 acquire 加 `0x200`、release 不加（与 aie-rt 一致）。读该地址最多执行一次操作，bit0 返回是否成功。它不等待条件满足：条件不满足时不再等待，下一拍应答，读回 0；条件满足但在锁仲裁中没有胜出时，下一拍重新判断，应答因此推迟几拍。
  - 值寄存器 `LOCKn_VALUE` = `0x1F000 + 0x10 × n`（可直接写初值）；`LOCKS_OVERFLOW` `0x1F120`、`LOCKS_UNDERFLOW` `0x1F128`；`LOCKS_EVENT_SELECTION_0..7` `0x1F100`，不实现，读 0、写忽略。
- `CORE_STATUS` 有 `lock_stall_S/W/N/E` 四个位。

### 4.2 接口信号与协议

锁请求通道 `oxd_lock_req_t`（方向相对请求方）：

| 信号 | 方向 | 位宽 | 说明 |
|---|---|---:|---|
| `req` | out | 1 | 请求有效 |
| `id` | out | 4 | 模块内锁号 |
| `op` | out | 2 | `00` = REL，`01` = ACQ（按 `val` 符号区分相等/大于等于），其余保留 |
| `val` | out | 7 | 有符号值/增量 |
| `tag` | out | 4 | 事务标签：在一次请求期间保持不变，撤销之后的新请求可以使用相同的值（core 取锁事务 `seq` 的低位）。去重靠请求撤销（见协议第 2 条），标签只用于断言和 trace 关联 |
| `gnt` | in | 1 | 操作已生效（acquire 条件满足并完成，或 release 完成）；锁模块在请求那一拍判定，`gnt` 寄存一拍，请求方下一拍看到。每次握手只给一个 `gnt` 脉冲 |

`ct_tile` 锁端口：

| 信号 | 方向 | 说明 |
|---|---|---|
| `lk_s_req_o` / `lk_s_gnt_i`、`lk_w_req_o` / `lk_w_gnt_i`、`lk_n_req_o` / `lk_n_gnt_i` | out / in | 本 core 请求南、西、北邻锁模块 |
| `lk_e_req_i` / `lk_e_gnt_o`、`lk_n_req_i` / `lk_n_gnt_o`、`lk_s_req_i` / `lk_s_gnt_o` | in / out | 东、北、南邻 core 请求本锁模块 |

协议与语义：

1. **轮询式阻塞**：acquire 条件不满足时 `gnt=0`，请求方保持 `req` 每拍重试；core 的 `acq` 到 E8 仍未成功时停顿并置对应 `lock_stall_*`。软件看到的行为是停顿直到条件满足。
2. **只执行一次**：请求载荷为 `id` 4 + `op` 2 + `val` 7 + `tag` 4 = 17 bit，另有 `req`/`gnt`。每个请求方对每个目标锁模块最多一笔未决请求。`gnt` 晚一拍才到，请求方在看到它之前仍拉着同一个请求；锁模块对每个请求方记一个“已执行”位，置位后持续拉高的同一请求不再执行，也不再产生 `gnt`。请求方无条件接收 `gnt` 脉冲，下一拍撤销 `req` 至少一拍；锁模块看到 `req` 为低才清“已执行”位，此后标签可以复用。复位后先完成这次撤销再发新请求。相等获取不改锁值，负值获取成功才扣减。
3. **每把锁每拍一次判定**：锁模块每拍对同一把锁最多执行一个操作，不同锁并行处理、互不等待。每把锁一个仲裁器，覆盖全部 9 个请求方（4 个方向的 core、4 个 DMA 通道、配置口）：
   - 配置口直接写锁值（`LOCKn_VALUE`）与请求同拍时，直接写优先，这把锁本拍不执行其他请求，下一拍按写入后的值重新判定；其他锁不受影响；
   - 其余情况先按该锁的当前值滤掉条件不满足的 acquire，再在剩下的请求方之间轮转，指针越过胜者。这样条件不满足、排在前面的 `acq` 不会挡住同一把锁上的 `rel`；
   - DMA 与北侧 core 同时等同一把锁的新令牌时，两者胜负互有，不是固定优先级（8845HS 实测）。
4. **溢出**：release 越界按模 64 回卷并置溢出/下溢位（在 8845HS 上实测一致）。
5. **配置访问**：锁请求窗口和值寄存器按 §4.1 的偏移实现，由 §6 的配置总线进入。MM、控制包和 processor bus 只在 `ct_cfg` 内竞争，锁模块不区分来源。
6. **DMA**：4 个通道各一个本地锁请求口，在 tile 内部连接，不出 tile。锁模块另给每个通道一个 `pend`，表示上一拍有请求，通道中止时用它确认不会再有迟到的应答（[dma-uarch.md](dma-uarch.md) §2.7）。
7. **缺邻居的方向**：core 对不存在的锁模块不发请求，在队列中就地完成，`acq` 按成功处理，`rel` 丢弃，并置“访问不存在的锁模块”事件（编号 67），core 不停顿。
8. **验证**：定向测试覆盖 9 方同时争用同一把锁、core 冻结期间跨过 `gnt` 那一拍、配置口直接写锁值与请求同拍、同一请求方连续两次用相同标签做同一操作四种情形。

---

## 5. DMA

本节规定 CT DMA 的编程可见行为；DMA 引擎的内部结构、BD 衔接、时序和出错处理见 [dma-uarch.md](dma-uarch.md)。

![CT DMA 的 BD：位域、成链与执行顺序](fig/ct-intf/ct-dma-bd.png)

上半是 6 个 BD 字的位域，颜色区分地址、包头、锁和链接字段，白格是 §5.1 表中未列出的位。下半左边看通道怎样从 START_QUEUE 取任务并沿 next_bd 走完一条链，右边看链上每个 BD 内部先拿锁、再算地址搬数据、最后放锁的顺序。

### 5.1 通道、BD 与寄存器

- **通道**：2 个 S2MM（stream→存储）、2 个 MM2S（存储→stream），各一个 32-bit stream 口。
- **BD**：16 个，任意通道可用；BD 可链接下一个 BD；BD 可关联锁。BD 寄存器在 `0x1D000 + 0x20 × n`，每个 6 个字。
- **功能**：3 维地址 + iteration 偏移（手册称“4D 含 iteration-offset”）；任务队列（深 4）与 task-complete-token；S2MM finish-on-TLAST 与乱序包；S2MM 解压 / MM2S 压缩。

**BD 字段**（寄存器 `DMA_BD0_0..5`）：

| 字 | 位段 | 字段 | 说明 |
|---:|---|---|---|
| 0 | [27:14] | `base_address` | 起始地址，32-bit 字为单位（14 bit 覆盖 64 KB）；字节地址须 4 B 对齐，写字节地址 ÷ 4 |
| 0 | [13:0] | `buffer_length` | 长度，32-bit 字为单位，写实际字数（0–16383） |
| 1 | [31] | `enable_compression` | 本 BD 的压缩/解压使能（还需通道使能） |
| 1 | [30] | `enable_packet` | MM2S 输出前加包头 |
| 1 | [29:24] | `out_of_order_bd_id` | 乱序模式下的 BD 标识；Open-XDNA 的 MM2S 把它填到包头 `[10:5]`，接收端开启乱序时按它选 BD（§3.3） |
| 1 | [23:19] | `packet_id` | 包头 stream ID |
| 1 | [18:16] | `packet_type` | 包头类型 |
| 2 | [25:13] | `d1_stepsize` | 第 1 维步长，写“步长 − 1”（实际 1–8192 字） |
| 2 | [12:0] | `d0_stepsize` | 第 0 维步长，写“步长 − 1” |
| 3 | [28:21] | `d1_wrap` | 第 1 维步数，直接写（0–255）；0 表示该维不回绕，地址生成只由长度终止 |
| 3 | [20:13] | `d0_wrap` | 第 0 维长度，32-bit 字数，直接写（0–255）；0 表示不回绕 |
| 3 | [12:0] | `d2_stepsize` | 第 2 维步长，写“步长 − 1”；没有 d2 wrap |
| 4 | [24:19] | `iteration_current` | 当前迭代号，直接写（0–63） |
| 4 | [18:13] | `iteration_wrap` | 迭代周期，写“周期 − 1”（实际 1–64），`iteration_current` 到达该值后回绕 |
| 4 | [12:0] | `iteration_stepsize` | 迭代偏移步长，写“步长 − 1” |
| 5 | [31] | `tlast_suppress` | MM2S 不在结尾打 TLAST |
| 5 | [30:27] | `next_bd` | 下一个 BD |
| 5 | [26] | `use_next_bd` | 是否链接 |
| 5 | [25] | `valid_bd` | BD 有效 |
| 5 | [24:18] | `lock_rel_value` | release 增量（7-bit 二补码），0 表示不做 release |
| 5 | [16:13] | `lock_rel_id` | release 锁号 |
| 5 | [12] | `lock_acq_enable` | 是否先 acquire |
| 5 | [11:5] | `lock_acq_value` | acquire 值（7-bit 二补码），负值为 ≥ 比较并扣减，非负值为 = 比较 |
| 5 | [3:0] | `lock_acq_id` | acquire 锁号 |

编码规则：长度、`d0_wrap`、`d1_wrap`、`iteration_current` 写实际值；三个 `stepsize`、`iteration_wrap` 和 `repeat_count` 写“值减一”；其余字段直接编码。`tlast_suppress` 作用于 MM2S 传输结束。

编码示例：base 字节地址 `0x120`、长度 64 B、D0/D1/D2 步长 1/8/32 字、D0/D1 wrap 4/2、iteration current 2、wrap 4、步长 64 字，则字 0、2、3、4 依次为 `0x00120010`、`0x0000E000`、`0x0040801F`、`0x0010603F`。

**通道寄存器**：

| 寄存器 | 偏移 | 主要字段 |
|---|---|---|
| `DMA_S2MM_{0,1}_CTRL` | `0x1DE00`、`0x1DE08` | `fot_mode`[17:16]（2 bit）、`controller_id`[15:8]、`decompression_enable`[4]、`enable_out_of_order`[3]、`reset`[1]，bit 0 保留 |
| `DMA_S2MM_{0,1}_START_QUEUE` | `0x1DE04`、`0x1DE0C` | 只写。`enable_token_issue`[31]、`repeat_count`[23:16]、`start_bd_id`[3:0] |
| `DMA_MM2S_{0,1}_CTRL` | `0x1DE10`、`0x1DE18` | `controller_id`[15:8]、`compression_enable`[4]、`reset`[1]，无 FoT 和乱序字段 |
| `DMA_MM2S_{0,1}_START_QUEUE` | `0x1DE14`、`0x1DE1C` | 同 S2MM 的 START_QUEUE |
| `DMA_{S2MM,MM2S}_STATUS_{0,1}` | S2MM `0x1DF00`、`0x1DF04`；MM2S `0x1DF10`、`0x1DF14` | `cur_bd`[27:24]、`task_queue_size`[22:20]、`channel_running`[19]、`task_queue_overflow`[18]（写 1 清）、`error_bd_invalid`[11]、`stalled_lock_rel/acq`[3:2]、`status`[1:0]；S2MM 另有 `error_bd_unavailable`[10]、`error_fot_length_exceeded`[12]、`error_fot_bds_per_task`[13]，只用于 FoT 和乱序模式，tier1 中读 0；bit 5：S2MM 为 TCT 或 FoT 计数 FIFO 阻塞，MM2S 为 TCT 阻塞；bit 4：S2MM 为 stream 饥饿，MM2S 为 stream 反压 |
| `DMA_S2MM_CURRENT_WRITE_COUNT_{0,1}`、`FOT_COUNT_FIFO_POP_{0,1}` | `0x1DF18`–`0x1DF24` | 当前写计数 `[13:0]`；FIFO pop：`[31]` valid、`[30]` 任务内最后一项、`[29:24]` BD 号、`[17:0]` 本次写入的字数，valid = 0 时其余位无意义。tier1 中 FIFO pop 读 0 |

通道规则：

1. `fot_mode`：`00` 关闭，`01` 无计数，`10` 计数随任务完成令牌给出，`11` 计数通过寄存器读取。后三种在 tier2 实现，tier1 中的处理见 §5.2。
2. `repeat_count` 写“执行次数 − 1”，0 对应执行 1 次，255 对应 256 次。
3. 乱序模式（tier2）下 S2MM 忽略 `start_bd_id` 和 BD 的 `use_next_bd`，每个包用一个 BD，收完 `repeat_count + 1` 个包后不再取包头，最后一个 BD 完成时任务完成（[dma-uarch.md](dma-uarch.md) §3.5）；在每个包的包头字（使能后及每个 TLAST 之后的第一个字）取 BD 号，位置为包头 `[10:5]`（Open-XDNA 私有扩展，MM2S 侧的填法见 §3.3）；因此乱序模式要求到 S2MM 的路由保留包头。S2MM 取走包头一次并锁存，再按其中的编号装载 BD；包头不计入长度，也不写进存储。获得该 BD 的锁之前不消费负载。包头自身带 TLAST 的包没有数据，丢弃它，不装载 BD，也不计入包数。BD 号超出范围时置 `error_bd_unavailable`，BD 无效时置 `error_bd_invalid`，两者都把这个包丢弃到 TLAST，然后停止该通道。
4. 任务队列深 4。队列已满（已有 4 个任务）时写 `START_QUEUE`：该写入丢弃，置 `task_queue_overflow`，配置写照常应答。
5. `task_queue_overflow` 写 1 清零；各错误位只读，由通道软复位清零，因错误停止的通道要经复位才能重新启动，出错后的恢复用分区复位；`valid_bd = 0` 或 `buffer_length = 0` 的 BD 按 `error_bd_invalid` 处理。各类错误的中止过程见 [dma-uarch.md](dma-uarch.md) §3.4；通道中止后 `channel_running` 可能一直为 1，软件轮询时要同时检查 `status` 是否为 `11`。上面的位号与字段名来自参考硬件的寄存器定义；错误后停止通道、何时清除等处理策略是 Open-XDNA 的规定。

### 5.2 接口与实现范围

- DMA 位于 CT memory module 内（`ct_mem`），**没有独立的 tile 外部信号**：对外只有 §1 的 4 个 stream 端点、§6 的寄存器、§3 的令牌输出；对内连 bank 仲裁器和本地锁模块。
- 寄存器偏移与位域按 §5.1 实现。字段支持范围：

| 功能 | tier1 | 说明 |
|---|---|---|
| 3D 地址 + iteration、BD 链、`repeat_count`、任务队列深 4 | 支持 | 编译器默认产物依赖这些 |
| 锁 acquire/release | 支持 | 同上 |
| `enable_packet`（MM2S 加包头）、`tlast_suppress` | 支持 | 分组路由与 trace 需要 |
| task-complete-token | 支持 | `insts.bin` 的 sync 依赖它 |
| finish-on-TLAST、out-of-order BD | tier2 | 控制包 / trace 落盘场景才用。tier1 中 `fot_mode` 和 `enable_out_of_order` 可以读写，不为 0 时启动任务即报 `error_bd_invalid` 并停止该通道，不取任何字 |
| 压缩 / 解压 | 不支持 | 首版裁剪；通道 CTRL 的压缩位置 1 后启动任务即报 `error_bd_invalid` 并停止该通道 |

- 内部存储口：每个 DMA 通道一个固定 128-bit 的 bank 请求口，与 core 的存储口一起在 bank 级轮转仲裁。DMA 的 stream 口是 32 bit/拍，口宽与 stream 的差由通道内的行槽吸收。地址序列按“段”切分，一段是同一行内连续的 1～4 个字，对应一次 bank 访问（[dma-uarch.md](dma-uarch.md) §2.4、§2.5）：
  - S2MM 收满一段才写存储，收满之前到达的字对 core 和其他访问方都不可见；已分配的行槽都收满时反压 stream。
  - MM2S 在获得锁之后提前把后续的段读进行槽，stream 停顿时最多多读到行槽用完为止；下一个带锁 BD 的数据要等它自己获得锁之后才会读。
  - 锁的 release 在本 BD 对存储的访问全部完成之后发出：S2MM 是全部数据已写入存储，MM2S 是全部数据已读进行槽。BD 完成和令牌更晚：要等 release 已经得到应答，MM2S 还要等最后一个字在 stream 上握手。所以收到令牌时，数据已经搬完，锁也已经放开。
  - 同一通道内，一个 BD 的 acquire 在所有更早 BD 的 release 完成之后才发出。
- 地址生成：`d0_wrap`、`d1_wrap` 非零时是该维的计数上限，计到上限回绕并推进上一维；为 0 时该维不回绕，地址生成只由 `buffer_length` 终止。`buffer_length` 是整个 BD 的字数，不是某一维的边界。
- BD 结束条件：普通模式只看长度，TLAST 不影响 BD 边界。FoT 和乱序模式（tier2）见到负载的 TLAST 正常结束，与长度同拍到达也算正常；长度先到而包还没见到 TLAST 时，置 `error_fot_length_exceeded`，丢弃到 TLAST 后停止通道，不进入下一个 BD。计数记录实际收到的字数。
- FoT 计数 FIFO（tier2）：深度为参数 DEPTH（默认 8）。
  - `fot_mode = 10`：计数随令牌包发出（§3.3），要求 `enable_token_issue = 1`；该组合不成立时，取出任务时即按配置错误拒绝（置 `error_bd_invalid` 并停止通道），不取包头、不装载 BD。一个任务最多 DEPTH 个 BD，装载第 DEPTH + 1 个时置 `error_fot_bds_per_task` 并停止通道。任务开始时先清空 FIFO 中没有读走的旧计数。
  - `fot_mode = 11`：计数留在 FIFO 中，只由 `FOT_COUNT_FIFO_POP` 读出弹出。FIFO 满时 BD 的完成等待软件读走一项，置阻塞状态（状态寄存器 bit 5），不算错误，每个任务的 BD 数没有限制。`10` 模式的任务独占 FIFO 期间读这个寄存器得到 valid = 0，不弹出；FIFO 为空时也得到 valid = 0。独占的起止和中止时的处理见 [dma-uarch.md](dma-uarch.md) §3.5。

---

## 6. 配置与控制

![CT 的两套地址：tile 地址图 vs core 地址视图](fig/ct-intf/ct-cfg-map.png)

左边是 MM-AXI / 控制包使用的 tile 内偏移（不按比例），右边是 core load/store 看到的地址。两边只有本地数据存储（tile 0x00000 = core 0x70000）和寄存器区（core 经 0x80000 起的 tm 窗口）是同一批硬件；红框提醒同一个 0x40000 在两边含义完全不同。

### 6.1 地址空间与寄存器

**MM-AXI 访问**：

- 外部主设备经 MM-AXI 访问 tile 内全部存储与寄存器。地址 `[31:25]` 列、`[24:20]` 行、`[19:0]` tile 内偏移；32-bit 地址/数据；从南向北逐 tile 转发，命中即访问。
- 参考硬件中，MM-AXI 访问数据存储时会向 memory module 发两次请求；Open-XDNA 只发一次，见 §6.2。外部 MM 主设备可以停顿 core。

**CT tile 内地址分布**（只列主要块）：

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
| `0x3F000–0x3FF38` | stream switch master/slave 配置、slot、merge、事件端口选择、控制包处理器状态（`0x3FF30`）等 |
| `0x40000–0x43FFF` | 锁请求窗口（§4.1） |

**core 控制/状态**：

- `CORE_CONTROL`（`0x32000`）：`enable`[0]、`reset`[1]。
- `CORE_STATUS`（`0x32004`）：`enable`[0]、`reset`[1]、`memory_stall_S/W/N/E`[2..5]、`lock_stall_S/W/N/E`[6..9]、`stream_stall_SS0`[10]、`stream_stall_MS0`[12]、`cascade_stall_SCD/MCD`[14,15]、`debug_halt`[16]、`ecc_error_stall`[17]、`ecc_scrubbing_stall`[18]、`error_halt`[19]、`core_done`[20]、`processor_bus_stall`[21]。调试和 ECC 不实现，所以 `[16]`–`[18]` 恒为 0。
- core 执行 `done` 后停止并置 `core_done`（在 8845HS 上实测 trace 可见 `DISABLED` 转换）。`done` 之后紧跟的第 1–4 个包中的存储写入仍然生效，第 5 个包起不再生效（用 NOP 填充对照时全部生效）。这只说明存储写入的可见性。Open-XDNA 的规定（与 [ct-uarch.md](ct-uarch.md) §4.2 相同）：`done` 发射后再放行 4 个包，第 5 个包起不发射，所以第 5 个包起既没有寄存器写回，也没有存储写入；已发射的包全部完成（含 E7、E11 的写回）后置 `core_done`。
- 存储 zeroization：每块存储一个 `MEMORY_CONTROL` 寄存器位，写 1 开始，硬件完成后清 0。数据存储的在 `0x16010`，由 `ct_dm_arb` 实现；程序存储的在 `0x36070`，由 `ct_pm` 实现。两者都是每拍写一行 0，写 0 的拍存储不执行其他访问；其他访问从哪一拍起可以重新获得授权，见两个模块的 spec。
- `TILE_CONTROL`：tier1 不实现隔离，按“其他偏移”处理：读 0（即复位值 0，不隔离）、写忽略；分区之间的隔离由 CP 固件不跨分区配置路由来保证。

**processor bus**：core 用 `lda.tm`/`st.tm` 直接读写本 tile 寄存器，core 地址 `0x80000` 起对应 tile 寄存器空间。`CORE_PROCESSOR_BUS`（`0x32038`）`enable`[0] 须置位（读 tile 计时器前需写 1）。`CORE_PROCESSOR_BUS.enable` 为 0 时，`lda.tm`/`st.tm` 请求不被响应，core 停在该指令（整条流水线冻结，与其他停顿源相同），直到该位被置位或 core 复位。等待期间 core 只置自己的等待位，不占用 `cfg_*` 通路，所以外部仍能经 MM 或控制包写 `0x32038` 解除等待。

**control packet**：控制包经 stream 送到 TileControl 口。包头：

```text
 31      30:29  28:24        23:22    21:20   19:0
+------+------+------------+--------+-------+-------------+
|parity|  00  | resp_id[4:0]| op[1:0]| nw[1:0]| addr[19:0] |
+------+------+------------+--------+-------+-------------+
op: 0=写, 1=读, 2=带响应写, 3=保留；nw = 字数 − 1（最多 4 字）
```

控制包处理器的错误处理（tier1 实现，状态位都在 `0x3FF30`，写 1 清零，位域见 [ss-uarch.md](ss-uarch.md) §5）：

- 路由头本身已带 TLAST（还没有控制头）：置 `[3]`。没有可信的响应 ID，不访问、不响应，下一个字重新当作路由头识别。
- 路由头或控制头奇校验错：置 `[0]`（第一个头）或 `[1]`（第二个头），丢弃该包直到 TLAST（含当前字），不访问、不响应（`resp_id` 不可信）。
- 长度由操作决定。写（`op` = 0、2）在控制头之后带 `nw + 1` 个数据字，TLAST 在最后一个数据字上；读（`op` = 1）没有数据字，TLAST 在控制头上，`nw + 1` 是要读出的字数。
- 多字访问的地址逐字加 4，全部字必须在同一个 16 字节范围内。`op = 3`、地址低 2 位不为 0、访问跨出 16 字节范围时：置 `[2]`，丢弃该包直到 TLAST，不发起访问；`op` 为 1 或 2 时发出错响应。
- 两个头都有效后，先完整接收并检查长度，再发起访问。TLAST 早到（字数不足）或超长：置 `[3]`，超长部分丢弃到 TLAST，不发起访问；控制头要求响应时发出错响应。
- 读数据最多缓存 4 个字，全部访问成功才发正常响应。任一访问返回 SLVERR：置 `[2]`，终止剩余访问，已完成的写不回滚；控制头要求响应时只发一个出错响应（packet type 7 的单字包，§3.3），不发正常响应。
- 未实现的偏移按 §6.2 读 0、写忽略，不报错。
- 每笔 `cfg` 访问锁存一次、应答一次；有副作用的读（`FOT_COUNT_FIFO_POP`、锁请求窗口）只执行一次。多字访问的每个字单独检查，IT 的三个复位寄存器（[it-uarch.md](it-uarch.md) §2.6）对控制包的写入返回 SLVERR。

**响应格式**（位域见 §3.3）：

- 读响应：包头字（stream ID = 控制头 `resp_id`，`[5]` = 0）+ `nw + 1` 个数据字，最后一个数据字带 TLAST。
- 带响应写的确认：单字包，`[5]` = 1，带 TLAST。
- 出错响应：单字包，packet type = 7，带 TLAST。
- 响应和令牌共用 TileControl 出口，按包轮转、不交织（§3.3）。

### 6.2 配置总线与实现范围

**tile 配置总线** `cfg_*`（tile 内统一的简单请求/响应总线，方向相对 CT）：

| 信号 | 方向 | 位宽 | 说明 |
|---|---|---:|---|
| `cfg_req_i` | in | 1 | 请求有效，保持到 `cfg_ack_o` |
| `cfg_we_i` | in | 1 | 1 = 写 |
| `cfg_addr_i` | in | 20 | tile 内字节偏移（列/行已由上游译码） |
| `cfg_wdata_i` | in | 32 | 写数据 |
| `cfg_ack_o` | out | 1 | 完成（单拍脉冲），可变延迟：寄存器访问固定拍数，读 BD 寄存器遇到 DMA 通道同时装载 BD 时顺延几拍；锁请求窗口的读从锁模块受理起 1 到 9 拍；数据存储访问等 bank 仲裁或饥饿计数到上限；程序存储访问等取指口空闲或饥饿计数到上限 |
| `cfg_rdata_o` | out | 32 | 读数据（与 `ack` 同拍） |
| `cfg_err_o` | out | 1 | 访问错误（与 `ack` 同拍）。CT 中没有会出错的访问，恒为 0；未实现的偏移不报错，见下文实现子集。锁溢出、下溢是中断来源，不影响这个信号 |

- 上游有三个来源，逐次访问轮转；选中一个来源后锁定到 `cfg_ack_o`，再选下一个。响应由来源自己保存，等待返回通路或 TileControl 出口期间不占用 `cfg_*`：
  1. **MM 路径**：IT/CP 发出的 MM 访问（AXI4-Lite 语义）经列内配置链送到 `cfg_*`。地址格式为列 7 bit、行 5 bit、偏移 20 bit。
  2. **控制包路径**：控制包从 stream switch 的 TileControl 口送到控制包处理器 `noc_ctrl_pkt`（放在 `rtl/noc/`，各 tile 复用），由它转成配置访问；读结果和带响应写的确认从 TileControl 出口发回。它同时保存控制包处理状态寄存器 `0x3FF30`。
  3. **processor bus 路径**：已经使能的 `lda.tm`/`st.tm`，由 `ct_pbus` 发起，core 停顿到这一笔访问得到应答为止，其他来源的应答不算。它能访问的偏移与另外两个来源相同，对锁也一样。
- 访问数据存储时，`cfg` 是 bank 仲裁的一个请求方，优先级最低。一次访问只需获得一次 bank 授权，不复现参考硬件的两次请求。饥饿计数器（上限为参数，默认 16 拍）到上限时给 `cfg` 一次最高优先级（[ct-uarch.md](ct-uarch.md) §4.4）。
- 程序存储是单端口 SRAM，取指优先；`cfg` 访问在取指口空闲（core 未运行或取指队列满）时受理，饥饿计数到上限时插入一拍取指气泡受理。

**core 控制/状态信号**（方向相对 CT，供 CP/调试直接观测，同时可经寄存器读到）：

| 信号 | 方向 | 说明 |
|---|---|---|
| `core_enable_o` | out | `CORE_CONTROL.enable` 当前值 |
| `core_done_o` | out | `CORE_STATUS.core_done` |
| `core_error_halt_o` | out | `CORE_STATUS.error_halt` |
| `core_stall_o` | out | 上一拍 core 处于任一停顿（调试用） |

**实现子集**（tier1）：数据/程序存储、DMA、锁、stream switch 配置、`CORE_CONTROL/STATUS`、`ACCUMULATOR_CONTROL`、`CORE_PROCESSOR_BUS`、`CORE_PC/SP/LR/LS/LE/LC/CR/SR` 读、`MEMORY_CONTROL`。未实现的偏移（包括 `TILE_CONTROL`）读 0、写忽略，`cfg_err_o=0`，避免 mlir-aie 产生的无关写导致报错。

**实现取舍**：

- MM 访问在列内用配置链送达各 tile，tile 内统一为 `cfg_*` 总线，而不是每 tile 一个 MM-AXI switch。软件可见的只有地址格式，链式结构布线更简单。
- 调试 halt/单步在 tier1 不做，`DEBUG_*` 读 0；调试经 commit trace 和仿真完成。
- 不实现 ECC 和错误注入，见 [xdna-overview.md](xdna-overview.md) 的简化清单。

---

## 7. 事件、trace、性能计数、中断

### 7.1 事件体系

- core 对外有 16-bit 事件接口；读 64-bit tile 定时器；32-bit 执行 trace 接口。
- core 模块与 memory module 各有一套事件逻辑；事件动作（使能/关闭/复位 core、调试 halt/恢复/单步、错误 halt、计时器同步、计数器与 trace 启停、广播等）用 7-bit 事件号配置。
- 广播：core 模块北/南/西各 16 路，memory module 北/南/东各 16 路；core 模块东口与 memory module 西口在 tile 内相连；为防环，西出 = 内部∪东∪北∪南，东出 = 内部∪西∪北∪南，北出 = 内部∪南，南出 = 内部∪北。
- trace：每 tile 两条 trace 流（core、memory module），以 8 字分组交换包（1 头 + 7 数据）送进 stream switch；core 支持 event-time、event-PC、execution-trace 三种模式。
- 性能计数器：core 4 个，memory module 2 个，MT 4 个，IT 2 个。
- 三种 tile 的事件状态、性能计数器和中断遵循同一套规则，见 §7.4。
- 中断：事件 → 每列一级中断处理 → NoC 接口 tile 的二级处理 → 4 根中断线。
- `event #0..3` 指令对应事件号 33/34/68/69（8845HS 实测）。

### 7.2 接口信号

| 信号 | 方向 | 位宽 | tier1 | 说明 |
|---|---|---:|---|---|
| `evt_core_o` | out | 16 | 实现 | core 事件：4 个 `event` 指令、4 种停顿、运行与没有运行、流读写、cascade 读写、锁的 acquire 与 release，共 16 种。动作有效一拍，状态逐拍有效，见 §7.4 |
| 广播 | — | — | 以后实现 | 本版没有端口，对应的事件恒为 0 |
| `timer_o` | out | 64 | 实现 | tile 定时器（`TIMER_LOW/HIGH`），供 `lda.tm` 读 |
| 硬件 trace | — | — | 以后实现 | 本版没有端口，stream switch 的 `Trace0/1` 入口恒为空 |
| `irq_o` | out | 1 | 实现（简化） | `done`/错误汇总到 CP，取代“列内一级、NoC 接口 tile 二级、4 根中断线”的两级中断 |

### 7.3 实现取舍

- 中断简化为 `irq_o` 一根线，把 `done` 和错误汇总送到 CP；软件通过读寄存器区分原因，不再有两级中断处理和 4 根中断线。
- 硬件 trace 与广播对运行编译器产物不是必需，本版不设端口，加入时再定；可观测性由仿真侧的 commit trace 提供，它用 `bind` 采样，不占端口（[ct-uarch.md](ct-uarch.md) §4.5）。

### 7.4 事件状态与性能计数器的共同规则

本节适用于 CT 的两个模块、MT 和 IT。各 tile 的事件编号和寄存器偏移见各自的文档。

1. **事件的形态**：每个事件是一位信号，每拍有效或无效。表示动作的事件（BD 完成、锁操作执行）有效一拍；表示状态的事件（锁值等于比较值、端口空闲、等锁停顿）在状态成立的每一拍都有效。
2. **事件状态**：`EVENT_STATUS` 每个事件一位，事件有效时置 1 并保持，写 1 清零；同拍置位和清零时置位优先。事件 0 恒为假，事件 1 恒为真，所以第 0 字复位后为 2。没有实现的事件源恒为 0。
3. **性能计数器**：32 bit，每个计数器各选一个启动事件、一个停止事件和一个清零事件。第 t 拍采样事件并更新计数值，比较结果在第 t+1 拍作为事件输出，所以计数器可以选自己或别的计数器的事件，不形成组合环。
   - 启动和停止选不同的事件：启动事件有效的下一拍起每拍加 1，到停止事件有效的那一拍为止；两者同拍有效时停止优先；
   - 启动和停止选同一个事件：该事件每有效一拍加 1；
   - 事件选择为 0（恒假）即不动作；
   - 配置写启停选择寄存器时，它管理的计数器停止计数，等新的启动事件；
   - 同一拍更新的优先级：配置总线写计数值、清零事件、加 1。清零只改变计数值，不改变计数器是否正在计数；
   - 因为加 1 而变为等于比较寄存器时，下一拍对应的性能计数器事件有效一拍。配置写和清零使两者相等时不产生事件。
4. **错误状态位**：锁溢出、下溢和控制包处理状态与 DMA 错误位规则相同：写 1 清零，同一拍又发生同一种错误时保持为 1；所属模块复位优先于两者。
5. **组合、边沿、分组事件**随 trace 和广播一起实现，在此之前恒为 0。
6. **中断**：`irq_o` 是电平信号，等于下列状态寄存器的或，不再另外寄存。状态清除后撤销。其他事件（令牌阻塞、bank 冲突、停顿等）不产生中断。

| 来源 | 状态位 | 怎样清除 | CT | MT | IT |
|---|---|---|:---:|:---:|:---:|
| DMA 各通道的错误位，含任务队列溢出 | 通道状态寄存器的 `[8]`–`[13]`、`[16]`–`[18]` 中该 tile 具有的位；CT 在 tier1 中是 `[11]` 和 `[18]` | CT、MT 为通道软复位，IT 为 DMA 模块复位；`[16]`–`[18]` 也可以写 1 清零 | ✓ | ✓ | ✓ |
| 锁溢出、下溢 | 锁溢出、下溢状态寄存器 | 写 1 清零 | ✓ | ✓ | ✓ |
| 控制包错误 | 控制包处理状态寄存器，在 `SS_BASE + 0xF30`（[ss-uarch.md](ss-uarch.md) §5） | 写 1 清零 | ✓ | ✓ | ✓ |
| core 停止 | `CORE_STATUS` 的 `core_done`、`error_halt` | core 复位 | ✓ | — | — |

---

## 8. 时钟与复位

### 8.1 时钟、门控与复位规格

- 阵列单一时钟域。参考硬件中，接口 tile 的列时钟门控寄存器控制整列 MT 与 CT 的时钟，tile 的 MM-AXI、时钟门控与复位寄存器在常开域，可分别控制 core、stream switch、memory module。Open-XDNA 只有一个时钟，不做门控和常开域；CT 只有一个 tile 级复位输入，由所在列的 IT 控制（§8.2）。
- 配置寄存器都有确定的复位值：core 复位后 `CORE_CONTROL.reset = 1`、`enable = 0`，`crSCDEn` 与 `crMCDEn` 为 1；16 个 BD 的六个字为 0，全部无效；DMA 通道队列、计数 FIFO 和悬挂的令牌清空；16 把锁归零；stream switch 的 master、slave、slot 全部禁用，stream 与 cascade FIFO 为空。
- 程序存储和数据存储在复位时不清零。core 软复位和 DMA 通道软复位都保留存储内容，因此可以在已加载程序的 core 上复位后重新启动。
- 软复位：`CORE_CONTROL.reset`（core）、`DMA_*_CTRL.reset`（DMA 通道）。

### 8.2 接口信号与实现取舍

| 信号 | 方向 | 说明 |
|---|---|---|
| `clk` | in | 阵列唯一时钟 |
| `rst_n` | in | 同步、低有效、全 tile 复位（含配置寄存器）。接本列的 `col_rst_n_o`，全局复位和列复位都会使它有效；配置链的转发节点 `noc_mm_node` 除外，它只受全局复位控制（[it-uarch.md](it-uarch.md) §2.5、§2.6） |
| `nbr_i` | in | 3 bit，南、西、北方向有没有相邻的 CT；静态输入，复位期间必须稳定，之后不变 |
| `col_i`、`row_i` | in | 7 bit、5 bit，本 tile 的列号和行号，用于 `CORE_ID`、响应包头和令牌；静态输入 |

- 软复位全部做成寄存器位驱动的同步复位，分“复位请求”和“复位完成”两步，保证复位沿前后每个副作用只计一次：
  1. 请求后不再启动新任务、不再发起新事务；尚未提交的申请作废。
  2. 已提交的事务由接口继续完成，或者吸收它的响应；锁请求先撤销，排净应答后才允许复用标签。等待中、条件未满足的锁请求和尚未使能的处理器总线请求直接取消。
  3. 已呈现的 valid 不撤销。任务已经完成的令牌照常发出；已开始的令牌包保留包源、计数和 TLAST，发到尾字握手为止。
  4. 普通分组流要在包边界静止之后再单独软复位。沿途有停住的数据或半个包时，软复位清不掉 stream switch 中的 FIFO 和仲裁器的持有，要按 [it-uarch.md](it-uarch.md) §2.6 的次序复位整个分区，再重新配置。复位等待期间配置口照常可用，不能把“等包尾”作为放开配置口的前提，否则无法通过配置解除反压。
  5. 完成后才清状态：`CORE_CONTROL.reset` 清 core 流水线、事务队列和结果槽，标量、控制和状态寄存器回到复位值，向量寄存器的内容不变（core 侧细节见 [ct-uarch.md](ct-uarch.md) §4.2.8）；DMA 通道的任务队列在复位请求时清空，状态机、计数 FIFO 和错误位在完成后清除；MM2S 停在由通道插入包头的包中间时，补发一个带 TLAST 的字；S2MM 复位后把下一个到达的字当作新的数据（乱序模式下当作包头），不区分它是否来自复位前的半个包。完整过程见 [dma-uarch.md](dma-uarch.md) §3.6。
  6. stream 接口一侧记录的上一个字（数据和 TLAST，后者是 `srSS0` bit0 的来源）和已写入存储的数据不随软复位清除。
  7. core 软复位不回滚已经成功的 acquire，也不自动修改锁值。复位前须由任务控制方保证没有未配对的计数型 acquire（相关同步协议已归还计数，或与相关锁一起重置）；违反这一前提时，由系统重新初始化相关的锁和任务状态后再启动。
- 不做时钟门控和常开域；需要省电时用使能位停住状态机。
- 存储初值：上电时不保证清零（SRAM 上电内容不确定，复位也不清零），需要的初值由加载流程写入：对每个 ELF 装载段写满 `memsz`，前 `filesz` 字节照搬文件内容，其余写 0；mlir-aie 声明的缓冲区初值由配置流写入；其余存储内容不确定；默认配置流只读取已初始化的内存，因此不依赖复位清零。冷启动和分区交接时需要整片零初值的，由固件通过 `MEMORY_CONTROL` 的 zeroization 位触发（写 1 开始，硬件逐行写 0，忙期间读 1，完成后读 0），等两块存储都完成后再放行配置流。
- 仅重放配置流不会清除上一次留下的 slot、BD、锁和通道状态，重新分配分区前应先完成 tile 配置复位。

---

## 参考资料

- AMD, *AIE-ML Architecture Manual (AM020)*, v1.5。
- Xilinx/AMD aie-rt 驱动库（AIE-ML 寄存器定义）。
- mlir-aie（`AIETargetModel`、NPU 事务与控制包编码）。
- llvm-aie（AIE2 调度模型与指令信息）。
- aie2-isa-spec：https://github.com/open-arch-lab/aie2-isa-spec ，指令集与流水线时序。
