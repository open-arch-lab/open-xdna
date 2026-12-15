# noc_ss 微架构（stream switch）

本文描述 Open-XDNA 的 stream switch 模块 `noc_ss` 的内部微架构，内容依次为模块划分与端口表、电路交换与包交换的数据通路、时序与缓冲、配置寄存器、六个决定 RTL 骨架的设计问题、分层实现计划和验证方法。`noc_ss` 放在 `rtl/noc/`，每个 tile 实例化一份，CT、MT、IT 只是端口表和寄存器基址不同。公开资料规定了编程可见的部分（端口数与物理序号、寄存器位域、包头格式、各端口的缓冲深度与时延），switch 的内部组织没有公开，因此本文的内部组织是 Open-XDNA 自己的设计方案，尚未实现。文中“实测”指在 Ryzen 7 8845HS 上的实机观察。CT 一侧的端口信号见 [ct-intf.md](ct-intf.md) §1，CT 内部的其他模块见 [ct-uarch.md](ct-uarch.md)，整体架构见 [xdna-overview.md](xdna-overview.md)，目录索引见 [../README.md](../README.md)。

---

## 1. 模块划分与端口表

`noc_ss` 是一个 32-bit 的可配置交叉开关。数据从 slave 口进入 switch，从 master 口离开。每个 slave 口和 master 口各有一个端口处理器，中间是电路交换的选择网络和包交换的仲裁器，旁边是配置寄存器、事件选择和一个可串接的 FIFO。

![noc_ss 顶层框图](fig/noc-ss-uarch/noc-ss-top.png)

读图提示：左列是 slave 口（数据进入），右列是 master 口（数据离开），两列都按 bundle 分组并标出物理序号；中间上半部分是电路交换的 master 选择器，下半部分是 6 个包仲裁器；底部是配置寄存器、事件端口选择和 FIFO0 环路。虚线框（`*`）是 tier2 模块。

### 1.1 模块清单

| 模块（`rtl/noc/`） | 职责 | 主要参数 | 分层 |
|---|---|---|---|
| `noc_ss` | 顶层，按端口表实例化下面的模块 | `SS_KIND`（CT/MT/IT）、`SS_BASE`、边缘存在位 | tier1 |
| `ss_slave_port` ×NS | 输入缓冲；包模式下识别包头、按 4 个 slot 匹配、向仲裁器请求 | `SS_PORT_DEPTH` | tier1 |
| `ss_master_port` ×NM | 输出缓冲；电路模式选源 slave，包模式从所属仲裁器收字；drop header | `SS_PORT_DEPTH` | tier1 |
| `ss_arb` ×6 | 包级轮转仲裁，持有到 TLAST；输出带 msel 标记 | `SS_NUM_ARB=6`、`SS_NUM_MSEL=4` | tier1 |
| `ss_fifo` | 可串接的 16 深 FIFO（master FIFO0 → slave FIFO0） | `SS_FIFO_DEPTH=16` | tier1（MT 无） |
| `ss_cfg` | 寄存器译码：master/slave 配置、slot、事件选择、状态 | `SS_BASE` | tier1 |
| `ss_evt` | 8 个事件端口选择器，各给出 Idle / Running / Stalled / TLAST | — | tier1 |
| `ss_dmerge` | deterministic merge，两组各 4 个位置 | — | tier2 |

### 1.2 端口表

端口表是编程可见的契约：寄存器偏移按物理序号计算，mlir-aie 生成的配置直接写这些序号。表中每格为“数量（物理序号）”。阵列边缘缺失的方向仍保留序号，只是在 tile 内接死（见 §5.6）。

| Bundle | CT master | CT slave | MT master | MT slave | IT master | IT slave |
|---|---:|---:|---:|---:|---:|---:|
| Core | 1（0） | 1（0） | 0 | 0 | 0 | 0 |
| DMA | 2（1–2） | 2（1–2） | 6（0–5） | 6（0–5） | 0 | 0 |
| TileControl | 1（3） | 1（3） | 1（6） | 1（6） | 1（0） | 1（0） |
| FIFO | 1（4） | 1（4） | 0 | 0 | 1（1） | 1（1） |
| South | 4（5–8） | 6（5–10） | 4（7–10） | 6（7–12） | 6（2–7） | 8（2–9） |
| West | 4（9–12） | 4（11–14） | 0 | 0 | 4（8–11） | 4（10–13） |
| North | 6（13–18） | 4（15–18） | 6（11–16） | 4（13–16） | 6（12–17） | 4（14–17） |
| East | 4（19–22） | 4（19–22） | 0 | 0 | 4（18–21） | 4（18–21） |
| Trace | 0 | 2（23–24） | 0 | 1（17） | 0 | 1（22） |
| **合计** | **23** | **25** | **17** | **18** | **22** | **23** |

端点与对端的对应关系：

1. **Core**：master `Core0` 送 core 的 `SS` 输入，core 的 `MS` 输出进 slave `Core0`。
2. **DMA**：master 送 S2MM 通道，MM2S 通道进 slave。
3. **TileControl**：master 送控制包处理器；读响应和 task-complete-token 从同名 slave 注入。
4. **FIFO**：master `FIFO0` 写入 `ss_fifo`，`ss_fifo` 的读端回到 slave `FIFO0`。
5. **Trace**：CT 的两个 trace slave 分别来自 core trace 和 memory trace；MT、IT 各一个。
6. **MT** 没有东西向 stream，也没有 FIFO 和 core 端点。
7. **IT South** 的 6 出 / 8 入接 shim 的 mux/demux，再由它们接 shim DMA 和对外端点。mux/demux 是 IT 的独立模块（寄存器 `0x1F000`/`0x1F004`），不属于 `noc_ss`。

---

## 2. 数据通路

### 2.1 电路交换

1. master 配置 `[31]` 使能、`[30]=0` 时为电路模式，`[4:0]` 给出源 slave 的物理序号；对应 slave 配置 `[31]` 使能、`[30]=0`。
2. 每个 master 口前有一个按 `[4:0]` 选择的 slave 选择器。多个 master 可以选同一个 slave，形成一对多的电路广播。
3. **广播按“全部就绪才前进”处理**：slave 口的队头字只有在所有选中它的 master 口都能接收时才出队，各分支在同一拍拿到同一个字。任一分支不就绪，整组广播停住。
4. 电路模式下 TLAST 照常透传，drop header 位不起作用。
5. 没有任何 master 选中的使能 slave 口不出队，上游被反压（见 §5.5）。

### 2.2 包交换

![一个包经过 noc_ss 的路径](fig/noc-ss-uarch/noc-ss-packet-path.png)

读图提示：从左到右依次是 slave 口识别包头、按 slot 顺序匹配得到 `(arbiter, msel)`、仲裁器轮转授权并持有到 TLAST、订阅了该 `(arbiter, msel)` 的 master 口收字；最右侧是 drop header 的取舍。

**包头格式**与 [ct-intf.md](ct-intf.md) §1.1 相同：`[31]` 全字奇校验，`[27:21]` 源列，`[20:16]` 源行，`[14:12]` packet type，`[4:0]` stream ID，其余位为 0。包以 TLAST 结束；包模式口复位或使能后的第一个字、以及每个 TLAST 之后的第一个字都当作包头。

**slave 口（匹配）**：

1. slave 配置 `[31]` 使能、`[30]=1` 时为包模式。每个 slave 口有 4 个 slot，每个 slot 含 `id[28:24]`、`mask[20:16]`、`enable[8]`、`msel[5:4]`、`arbiter[2:0]`。
2. 包头到达队头时，按 slot 0→3 的顺序比较：第一个满足 `enable` 且 `(header_id & mask) == (slot_id & mask)` 的 slot 命中。只比较 stream ID，packet type 和源坐标不参与匹配。
3. 命中给出 `(arbiter, msel)`，slave 口向该仲裁器请求，获准后把整个包（含包头）送出，直到 TLAST 再回到识别包头的状态。
4. 一个包都不命中时整包丢弃（见 §5.5）。

**仲裁器**：

1. 每个 switch 有 6 个仲裁器，每个仲裁器的输出带一个 2-bit msel 标记。
2. 仲裁以包为单位：在请求它的 slave 口之间轮转选择，授权持有到该包的 TLAST，再选下一个（轮转规则见 §5.3）。
3. 同一仲裁器同一时刻只转发一个包，所以共用一个仲裁器的 master 口不能同时收不同的包。

**master 口（订阅）**：

1. master 配置 `[31]` 使能、`[30]=1` 时为包模式，`[2:0]` 选所属仲裁器，`[6:3]` 是 MSelEn 位图。
2. master 口接收所属仲裁器转发的、msel 标记在 MSelEn 中置位的包。多个 master 可以订阅同一组 `(arbiter, msel)`，形成包广播；就绪规则与电路广播相同：全部订阅者就绪，仲裁器才前进一个字。
3. `[7]` drop header 置位时，master 口丢掉每个包的第一个字，只转发数据字和 TLAST。中间跳通常保留包头，最终出口按需丢头；mlir-aie 默认对 DMA 和 shim South 出口丢头，对 core、TileControl 和普通转发口留头。

**配置示例**（CT，tile 内偏移，取自 mlir-aie 对一条 CT(1,2) Core0 → North5 → CT(1,3) South5 → Core0 路径生成的配置）：

| 模式 | Tile | 偏移 | 写入值 | 作用 |
|---|---|---:|---:|---|
| 电路 | CT(1,2) | 0x3F048 | 0x80000000 | North5 master 选 slave 0（Core0） |
| 电路 | CT(1,2) | 0x3F100 | 0x80000000 | Core0 slave 使能 |
| 电路 | CT(1,3) | 0x3F000 | 0x8000000A | Core0 master 选 slave 10（South5） |
| 电路 | CT(1,3) | 0x3F128 | 0x80000000 | South5 slave 使能 |
| 包 | CT(1,2) | 0x3F048 | 0xC0000008 | North5 master 留头，arbiter 0，MSelEn = 1 |
| 包 | CT(1,2) | 0x3F100 | 0xC0000000 | Core0 slave 包模式 |
| 包 | CT(1,2) | 0x3F200 | 0x151F0100 | Core0 slot0：ID 21、全 mask、arbiter 0、msel 0 |
| 包 | CT(1,3) | 0x3F000 | 0xC0000088 | Core0 master 丢头，arbiter 0，MSelEn = 1 |
| 包 | CT(1,3) | 0x3F128 | 0xC0000000 | South5 slave 包模式 |
| 包 | CT(1,3) | 0x3F2A0 | 0x151F0100 | South5 slot0，同上 |

### 2.3 TileControl、FIFO0 与 trace

1. **TileControl**：对 switch 来说是普通端口。控制包（路由头 + 控制头 + 0～4 个数据字）经 master `TileControl` 交给控制包处理器；处理器产生的读响应和 task-complete-token 从 slave `TileControl` 注入，再按包头路由回发起者。控制包的格式和处理在 [ct-intf.md](ct-intf.md) §6。
2. **FIFO0**：`ss_fifo` 是 16 项、每项 33 bit（32 数据 + TLAST）的 FIFO，串在 master `FIFO0` 与 slave `FIFO0` 之间。路由经过它时多出 16 字的弹性容量，用来平衡广播分支或吸收突发。CT、IT 各有一个，MT 没有。
3. **Trace**：trace slave 只作输入。tier1 的 trace 源接常 0。

### 2.4 deterministic merge（tier2）

deterministic merge 让一个仲裁器不再轮转，而是按固定顺序和包数从若干 slave 取包，例如 A 连续 2 包、B 连续 3 包，再重复。每个 switch 有两组（对应仲裁器 0 和 1），每组 4 个位置，每个位置给出一个 slave 物理序号和一个 6-bit 包数；每组另有一个使能字。tier1 不实现，相关寄存器读回 0、写入忽略；mlir-aie 的普通路由不写这些寄存器。

---

## 3. 时序与缓冲

### 3.1 各段深度与时延

| 位置 | 深度（字） | 空载时延（拍） |
|---|---:|---:|
| 外部方向 slave 口或 master 口（N/S/E/W） | 4 | 2 |
| 本地 slave 口（Core、DMA、TileControl、FIFO、Trace） | 4 | 2 |
| 本地 master 口（Core、DMA、TileControl、FIFO） | 2 | 1 |
| 任一 slave 口 → 外部 master 口 | 8 | 4 |
| 任一 slave 口 → 本地 master 口 | 6 | 3 |
| 包交换的仲裁（每个包的首字） | — | +1 |
| FIFO0 | 16 | 待实测 |

前五行是参考硬件 CT 的规格值，也是 Open-XDNA 的默认参数（`SS_PORT_DEPTH`、`SS_PORT_LAT`）。MT、IT 的方向口按同类设计取相同的默认值，各本地端点的精确值未公开，同样做成参数。

![一跳的流水与缓冲](fig/noc-ss-uarch/noc-ss-timing.png)

读图提示：上半部分是一个字从 tile A 的 slave 口经交叉开关、master 口跨到 tile B 的逐拍位置，电路交换每跳 4 拍、包交换多 1 拍仲裁；下半部分是相邻两个 CT 之间 core 到 core 路径的缓冲容量，按规格相加为 14 字，实测为 18 字。

### 3.2 与实测的对照

1. **每跳时延**：相邻 CT 之间每跳 = 外部 slave 口 2 拍 + 外部 master 口 2 拍 = 4 拍；包交换加 1 拍仲裁为 5 拍。实测 4 个字的包在 CT 之间单向传输、两端用 core 定时器校准，跳数 H = 2、3、4、6 时零负载时延为 22、27、32、42 拍，满足 `T₀(H) = 5H + 12`：每跳 5 拍与上面的推算一致，12 拍是端点和包序列化的固定部分。电路交换每跳 4 拍尚未单独测（§8 第 2 项）。
2. **缓冲容量**：相邻 CT 之间 core 到 core 的电路路径，按规格相加为 本地 slave 口 4 + 外部 master 口 4 + 外部 slave 口 4 + 本地 master 口 2 = 14 字。实测接收端不读时，发送端连续非阻塞写前 18 次成功，多出 4 字。这 4 字落在哪一段尚未确定。若每个端口缓冲都为寄存的 ready 多留 1 项（§5.2），四段正好多 4 字，但这只是一种可能的解释，需要逐段替换端点做差分实测（§8 第 1 项）。
3. **吞吐**：每条 lane 每拍一个字。包头和仲裁开销降低短包的有效吞吐。实测 4 到 1 汇聚时，接收核逐包计数的饱和吞吐约 0.80 flit/拍（受接收端指令槽限制）；两级汇聚时上游两条流比本地流更早拥塞，符合两次二选一公平分配的模式。

### 3.3 反压

每一段都是 valid/ready 握手，不丢字。下游 ready 拉低时，压力沿路径逐段向上游传播；广播的速度受最慢分支约束。包交换中，被仲裁器持有的包在 TLAST 之前会占住该仲裁器，其他 slave 的包只能等待。

---

## 4. 配置寄存器

偏移为 tile 内字节偏移；CT、IT 的基址 `SS_BASE = 0x3F000`，MT 为 `0xB0000`，下表以 CT 为例。`m`、`s` 为 §1.2 的物理序号，`i = 0..3` 为 slot 号。复位后所有端口和 slot 禁用。

| 寄存器 | 偏移 | 位域 |
|---|---|---|
| Master 配置 | `0x3F000 + 4·m` | `[31]` 使能，`[30]` 包模式，`[7]` drop header，`[6:3]` MSelEn，`[2:0]` arbiter；电路模式 `[4:0]` 为源 slave |
| Slave 配置 | `0x3F100 + 4·s` | `[31]` 使能，`[30]` 包模式 |
| Slave slot | `0x3F200 + 0x10·s + 4·i` | `[28:24]` ID，`[20:16]` mask，`[8]` 使能，`[5:4]` msel，`[2:0]` arbiter |
| Deterministic merge | `0x3F800/804/808`、`0x3F810/814/818` | 每组两个配置字各含两个位置（低位置 slave `[4:0]`、包数 `[13:8]`；高位置 slave `[20:16]`、包数 `[29:24]`），第三字为使能 |
| 事件端口选择 | `0x3FF00`、`0x3FF04` | 每字 4 个选择器，每 8 位中 `[4:0]` 端口序号、`[5]` 1 = master |
| Parity 状态 / 注入 | `0x3FF10`、`0x3FF20` | 按端点的位图；状态写 1 清零 |
| 控制包处理状态 | `0x3FF30` | `[3]` TLAST 错，`[2]` SLVERR，`[1:0]` 第二 / 第一个头的奇偶错；写 1 清零 |
| 自适应时钟门控 | `0x3FF34`、`0x3FF38` | 状态 `[0]`，超时 `[3:0]` |

实现范围：

1. tier1 实现 master/slave 配置、slot 和事件端口选择。
2. Parity 状态读 0、注入写入忽略：Open-XDNA 的 stream 链路不带奇偶位（[ct-intf.md](ct-intf.md) §1.3）。
3. 控制包处理状态由 `ct_cfg` 的控制包处理器产生，`ss_cfg` 只做地址译码转发。
4. 时钟门控寄存器读回复位值，不实现门控。
5. 通信进行中修改路由寄存器的行为不作规定；mlir-aie 的流程在启动 core 和 DMA 之前完成配置。

**事件**：8 个选择器各选一个 master 或 slave 口，输出 4 个事件：Idle（无有效字）、Running（本拍有传输）、Stalled（有效但下游不就绪）、TLAST（本拍传输的是 TLAST 字）。事件号按选择器连续编号，CT 第 0 组的 Idle 为 74。事件送 `ct_evt`。

---

## 5. 骨架决策

下面六个问题决定了 `noc_ss` 的 RTL 骨架。每个问题给出约束、备选方案、选择与理由。

### 5.1 交叉开关：全连接还是按合法组合裁剪

**约束**：CT 有 23 个 master、25 个 slave。mlir-aie 只生成一部分组合，例如 core 不能自环、DMA 只能回环到同组同 lane、trace 只连 FIFO、South 和 DMA0、MT 的 N/S 之间要求同 lane。不合法组合写进寄存器后的硬件行为没有资料。

| 方案 | 做法 | 代价 |
|---|---|---|
| A | 全连接：每个 master 口一个 25 选 1 的选择器 | 面积稍大，所有组合都能走通 |
| B | 只连 mlir-aie 允许的组合 | 面积小，不合法配置的行为与参考硬件可能不同 |

**选择 A，并保留裁剪参数**。CT 的选择器规模为 23 × 25 × 33 bit，在 tile 面积中占比很小；全连接让任何寄存器配置都有确定行为，便于验证。参数 `SS_CONN_MASK` 按端口表给出合法组合，需要省面积时把不合法的输入接 0。

### 5.2 端口缓冲：组合 ready 还是寄存 ready

**约束**：

1. 外部方向口跨越 tile 边界，ready 若是组合信号，会和对端 tile 内的逻辑串成长路径。
2. 广播时 slave 口的出队条件是多个 master 口 ready 的与，交叉开关本身也会拉长 ready 路径。

| 方案 | 做法 |
|---|---|
| A | 端口缓冲用组合 ready（满即不收），深度等于规格值 |
| B | 每个端口缓冲的 ready 由寄存器输出，缓冲多留 1 项吸收 ready 晚一拍期间进来的字 |

**选择 B**。所有端口缓冲的 ready 都从寄存器发出：跨 tile 的 ready 路径被切断，广播的“与”也只在寄存器输出之间做，便于时序收敛。代价是每个缓冲多 1 项。这样算出相邻 CT 的 core 到 core 路径容量为 18 字，与实测一致；但实测还没把这 4 字定位到具体段（§3.2）。额外项数做成参数 `SS_SKID`，默认 1，实测给出逐段数据后再调。

### 5.3 仲裁：轮转粒度与指针更新

**约束**：参考硬件的包仲裁以包为单位，授权持有到 TLAST；实测的两级汇聚结果符合包级轮转。轮转指针按 slave 还是按 msel 更新、复位后的初始优先级都未公开。

**选择**：每个仲裁器对 slave 口做包级轮转，授权在 TLAST 后释放，指针移到本次获准 slave 的下一个；复位后指针为 0。包头在 slave 口队头时完成 slot 匹配和请求，仲裁结果打一拍寄存器后生效，这就是包交换每跳多出的 1 拍。轮转规则做成参数，等仲裁顺序实测（§8 第 3 项）后对齐。

### 5.4 广播：分支同步方式

**约束**：参考硬件的广播在任一接收方不就绪时整组停住。

| 方案 | 做法 |
|---|---|
| A | 全部就绪才前进：slave 队头字在所有目的口都能接收时一次出队 |
| B | 各分支独立：每个分支记录自己已取到哪个字，快分支可以先走 |

**选择 A**，与参考硬件的描述一致，逻辑最简单：每个 slave 口只需要一个出队条件，不需要逐分支的状态。代价是慢分支拖慢快分支，需要时用 FIFO0 在路由中插入缓冲。快慢分支的逐拍行为还没实测（§8 第 5 项）。

### 5.5 异常配置：未命中、空订阅与保留仲裁号

公开资料没有说明以下情形的行为，Open-XDNA 的选择如下，均待实测（§8 第 4 项）：

1. **包头不命中任何 slot**：整包丢弃，直到 TLAST。不选“停住”，是为了不让一个错误的包永久堵住该 slave 口。另用参数保留“停住”选项。
2. **命中的 `(arbiter, msel)` 没有任何 master 订阅**：与第 1 条同样处理，整包丢弃。
3. **arbiter 号为 6、7**：寄存器字段是 3 位，只有 0～5 对应实际仲裁器。命中 6、7 按“无订阅”处理；master 选 6、7 则收不到任何包。
4. **电路模式下没有 master 选中的使能 slave 口**：不出队，上游被反压。与包模式不同，电路没有包边界，无法丢“一个包”。

被丢弃的包计入一个调试计数器（仅仿真可见），不产生架构事件。

### 5.6 一个模块覆盖三类 tile 与阵列边缘

**约束**：CT、MT、IT 的端口表和基址不同（§1.2、§4），寄存器偏移必须按固定的物理序号计算；阵列边缘的 tile 缺少某些方向的邻居。

**选择**：

1. `noc_ss` 只写一份，用 `SS_KIND` 从 `rtl/common/` 的端口表包中取出各 bundle 的数量和起始序号，生成端口处理器和寄存器译码。
2. 阵列边缘缺失方向的端口保留序号和寄存器，在 tile 内接死：slave 口输入 valid 接 0；master 口 ready 接 0。路由若误配到边缘方向会停住，可以从事件端口选择的 Stalled 事件看到，不静默丢数据。

---

## 6. 分层实现计划

| 功能 | tier1 | tier2 | 验证 Oracle |
|---|---|---|---|
| CT 端口表、端口缓冲、全连接交叉开关 | ✓ | | 端口表与寄存器偏移逐项比对 |
| 电路交换与电路广播 | ✓ | | mlir-aie 生成的电路配置 + 双 tile 测试 |
| 包交换：4 slot 匹配、6 仲裁器 × 4 msel、drop header、包广播 | ✓ | | mlir-aie 生成的包配置（留头 / 丢头）+ 双 tile 测试 |
| TileControl 端口与控制包转发 | ✓ | | mlir-aie 生成的控制包字 |
| FIFO0 | ✓ | | 定向测试 |
| 事件端口选择 | ✓ | | 定向测试 |
| MT、IT 端口表 | | ✓（随 MT、IT 实现） | 端口表比对 + mlir-aie 生成的 shim / MT 路由 |
| deterministic merge | | ✓ | 定向测试；行为待实测 |
| 包头奇校验检查与 parity 事件 | | 可选 | — |

---

## 7. 验证方法

1. **配置兼容**：把 mlir-aie 为电路、包（留头和丢头两种）、shim 到 MT 路由生成的配置写入多 tile 测试平台，检查数据按预期到达、TLAST 和包头的保留或去除正确。
2. **控制包**：用 mlir-aie 测试集里的控制包字（例如首头 `0x8000001B` 即路由 ID 27，第二头 `0x0001F000` 写 1 字、`0x09B1F020` 带响应写 4 字、`0x02700400` 读 4 字）验证 TileControl 端口的转发和响应回注路由。
3. **时延与容量**：在仿真中重现 §3.2 的两个实测数字：4 字包每跳 5 拍（与端点模型合起来满足 `T₀(H) = 5H + 12`），相邻 CT 的 core 到 core 电路路径接收端不读时接受 18 字。
4. **仲裁公平性**：重现两级汇聚中上游流先拥塞的现象，作为包级轮转的定性检查。
5. **随机测试**：随机生成合法的路由配置和流量，与一个只描述 §2 规则的事务级参考模型逐包比较到达顺序和内容。

---

## 8. 待确认 / 待实测

1. 各端口缓冲的实际容量，以及相邻 CT 路径 18 字与规格 14 字的差额落在哪一段。
2. 每跳流水分解：电路和包各自的单跳时延、转弯的代价、首字与尾字的时刻、包头的成本。
3. 仲裁顺序：多个源争同一 master 时的轮转粒度（按 slave、按 msel 还是按包长）和初始优先级。
4. slot 重叠时的优先级、包头不命中、arbiter 6/7 的硬件行为（§5.5）。
5. 广播快慢分支的逐拍行为和队头阻塞，共用仲裁器的不同 master 是否互相影响。
6. drop header 在只有包头、包头加 1 字以及 TLAST 延迟到达时的行为。
7. deterministic merge 的起始位置、回绕、某位置暂时无包时是等待还是跳过、包数为 0 的含义。
8. 读响应和 task-complete-token 从 TileControl 注入时的字序与包头内容。
9. 包头奇校验错误、控制包第二个头奇偶错时的检测位置、事件和数据是否继续递交。
10. 参考硬件交叉开关的物理组织（选择器层次、仲裁器与缓冲的相对位置、ready 回传的流水级数）。

## 参考资料

- AMD, *AIE-ML Architecture Manual (AM020)*, v1.5：stream switch 结构、端口缓冲深度与时延、包头格式、电路广播与包交换。
- AMD, *Versal Adaptive SoC AIE-ML Register Reference (AM025)*：stream switch 寄存器位域与复位值。
- AMD, *AI Engine-ML Kernel and Graph Programming Guide (UG1603)*：包仲裁开销、deterministic merge。
- Xilinx/AMD aie-rt 驱动库（AIE-ML 端口表、stream switch 配置与事件定义）。
- mlir-aie：目标模型中的端口表与合法连接、路由生成、控制包生成。
- aie2-isa-spec：https://github.com/open-arch-lab/aie2-isa-spec ，core 侧 stream 指令（`mov.ph`、`mov.cph`、`SS`/`MS`）。
