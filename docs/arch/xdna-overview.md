# XDNA 架构概览（以 Ryzen 7 8845HS / XDNA1 为例）

> **概要**：本文介绍 AMD XDNA1 NPU（AIE-ML / AIE2 阵列）的整体结构：阵列规模、三类 tile 的组成、数据通路、控制通路和软件栈，最后说明 Open-XDNA 用 IT / MT / CT / NoC / CP 五个模块如何对应这些部件，以及有意做了哪些简化。
> 文中凡标“AIE2 事实”的内容都附出处；凡标“Open-XDNA 草案”的内容是本项目的设计选择，可修改。
> 相关文档：CT 的全部外部接口见 [ct-intf.md](ct-intf.md)；CT 内部微架构见 [ct-uarch.md](ct-uarch.md)；目录索引见 [README.md](README.md)。

**出处缩写**：`AM020` = AMD *Versal Adaptive SoC AIE-ML Architecture Manual* v1.5（页码为印刷页码）；`aie-rt` = Xilinx aie-rt 驱动库（AIE-ML 寄存器定义）；`TM` = mlir-aie `AIETargetModel`；`TXN` = mlir-aie NPU 事务编码；`SPEC` = 开源规范 [aie2-isa-spec](https://github.com/open-arch-lab/aie2-isa-spec)（按章节名引用）。本文只转述公开资料，不复制原文。

---

## 结论

- **阵列**：8845HS 的 NPU 物理上是 5 列 × 6 行的 AIE-ML 阵列；开源工具链 `mlir-aie` 的 `npu1` 目标只用其中 4 列：每列自下而上 1 个 Shim tile、1 个 Memory tile、4 个 Compute tile，合计 4 + 4 + 16 = 24 个 tile。
- **三级显式存储**：主机 DDR（L3）→ Memory tile 512 KB（L2）→ Compute tile 64 KB（L1）。没有 cache，所有搬运都由软件配置的 DMA 完成，同步靠硬件信号量锁。
- **三种核间通信**：32-bit stream switch（可电路交换、可分组交换）、相邻 tile 共享数据存储（core 直接 load/store）、512-bit cascade（累加器直传）。
- **控制**：主机驱动 `amdxdna` 把命令交给 NPU 内的管理微控制器（Xtensa）固件；固件逐条执行编译器生成的 `insts.bin` 事务（寄存器写、块写、轮询、等待完成令牌），通过 memory-mapped AXI 或 control packet 写阵列寄存器。
- **Open-XDNA**：数据搬运部件（IT、MT、NoC）按 AIE2 契约尽量完整复刻；CT 分两档渐进实现（先标量/AGU/访存/锁/流/ZOL，再补参数化向量/MAC）；闭源 CP 固件换成开源的极简命令处理器。对外接口只保留标准 `AXI4-MM`（DDR）和 `AXI4-Lite`（控制）。

---

## 1. 阵列规模与 tile 排布

<!-- FIG: xdna1-array-layout.png | 8845HS NPU 阵列平面图：横轴列 0–4（第 5 列灰显并标“物理存在、npu1 不用”），纵轴行 0–5；行 0 Shim(IT)、行 1 Memory tile(MT)、行 2–5 Compute tile(CT)；每格写 tile 类型与关键容量（CT 64 KB/16 KB、MT 512 KB）；右侧标 L3/L2/L1 三级存储；顶部画管理 μC（Xtensa）与主机接口。 -->

**AIE2 事实**：

| 项目 | 物理硅片 | `npu1` 目标（mlir-aie） | 出处 |
|---|---:|---:|---|
| 列数 | 5 | 4 | 父仓 `docs/xdna/01_infra.md`、`06_dieshot.md`；TM `BaseNPU1TargetModel` |
| 行数 | 6 | 6 | 同上 |
| Shim tile（行 0） | 5 | 4 | 同上 |
| Memory tile（行 1） | 5 | 4 | 同上 |
| Compute tile（行 2–5） | 20 | 16 | 同上 |
| Memory tile 总容量 | 2.5 MB | 2 MB | AM020 p10（每个 512 KB） |
| Compute tile 数据存储总量 | 1.25 MB | 1 MB | AM020 p7（每个 64 KB） |

要点：

1. **按列组织**。同一列的 tile 由 stream switch 上下贯通；MM-AXI 配置访问也是从该列底部的 Shim tile 逐个向北转发（AM020 p21）。
2. **`npu1` 没有 PL 接口 tile**。Versal 器件的接口行分 PL tile 和 NoC tile；NPU1 的行 0 全是带 DMA 的 NoC 型 Shim tile（TM `VirtualizedNPU1TargetModel`）。
3. **单一时钟域**。整个阵列一个时钟，对外接口处做跨时钟域（AM020 p11）。8845HS 的 NPU 频率父仓资料记为“最高约 1.3 GHz”，口径**待确认**。
4. **管理微控制器**。NPU 顶部有一个 Xtensa 控制核，运行签名固件 `npu_7.sbin`（父仓 `06_dieshot.md`、`08_command_processor.md`）。

---

## 2. 各类 tile 的组成

<!-- FIG: xdna1-tile-types.png | 三类 tile 并排的内部框图：Shim tile（stream switch + Shim DMA 2+2 + AXI-MM 主口 + 锁 16 + MM-AXI/控制包入口）；Memory tile（stream switch 仅南北 + 16 bank 512 KB + DMA 6+6 + 锁 64 + 东西邻 MT 存储/锁访问箭头）；Compute tile（stream switch 四向 + core + 64 KB memory module + DMA 2+2 + 锁 16 + cascade 入/出 + 相邻存储端口）。每个子块标数量与位宽。 -->

### 2.1 三类 tile 对比（AIE2 事实）

| 属性 | Shim tile（IT） | Memory tile（MT） | Compute tile（CT） | 出处 |
|---|---|---|---|---|
| 计算单元 | 无 | 无 | VLIW 标量 + 向量核 | AM020 p18–19 |
| 数据存储 | 无 | 512 KB，16 bank × 32 KB，128-bit 宽 | 64 KB，8 bank × 8 KB（512×128-bit 单端口） | AM020 p26、p71 |
| 程序存储 | 无 | 无 | 16 KB（1024 × 128-bit） | AM020 p60 |
| DMA 通道 | 2 S2MM + 2 MM2S，对接 AXI-MM 主口 | 6 S2MM + 6 MM2S | 2 S2MM + 2 MM2S | AM020 p49、p71、p27 |
| BD 数 | 16（共享） | 48（每通道可用 24） | 16 | AM020 p49、p71；TM `getNumBDs` |
| BD 寻址维度 | 3D + iteration | 4D + iteration，支持零填充 | 3D + iteration | AM020 p27、p71–74；TM `getBDMaxDims` |
| 锁 | 16 | 64 | 16 | AM020 p48、p75、p27 |
| stream switch | 有，含东西向 | 有，**仅南北向**（17 master / 18 slave） | 有，四向（23 master / 25 slave） | AM020 p21、p71；TM |
| 邻居直访 | — | DMA 通道 0–3 可访问东/西相邻 MT 的存储与锁 | core 可 load/store 北、南、西相邻 CT 的数据存储并访问其锁 | AM020 p74、p19 |
| cascade | — | — | 512-bit 入/出 | AM020 p24 |

### 2.2 Shim tile（接口 tile）

- **职责**：阵列与外部存储/片上互连之间的桥。它的 DMA 是 AXI4 主设备，把主机 DDR 读成 stream（MM2S）或把 stream 写回 DDR（S2MM）（AM020 p49）。
- **DMA**：两个读通道共享一个 128-bit AXI 读口，两个写通道共享一个 128-bit AXI 写口；每通道每拍 4 B；每通道任务队列深 4，支持 task-complete-token（AM020 p49）。
- **控制入口**：外部 MM-AXI 访问从这里进入阵列，先在接口行内水平走到目标列，再向北送进该列（AM020 p48）。
- **中断**：各 tile 的事件在每列汇总，经接口 tile 生成最多 4 根中断线（AM020 p53–54）。

### 2.3 Memory tile

- **职责**：片上 L2 共享缓冲，做数据分发、汇聚、重排（转置、切片、零填充）（AM020 p69–74）。
- **存储**：16 个 bank，每个 128-bit × 2K 深；每个 bank 每拍一读或一写，128-bit 粒度交错（AM020 p71–72）。
- **跨列**：没有东西向 stream；跨列交换 L2 数据靠 DMA 通道 0–3 直接读写东/西相邻 MT 的存储和锁。地址按西/本地/东分三段，锁号 0–63 / 64–127 / 128–191（AM020 p74）。

### 2.4 Compute tile

- **core**：6 发射槽变长 VLIW，标量 32-bit RISC 部分 + 512-bit SIMD 向量部分；2 个 256-bit load 单元、1 个 256-bit store 单元，各带一个 AGU（AM020 p55–61；SPEC 指令包编码与流水线章）。
- **memory module**：64 KB 数据存储、每 bank 独立轮转仲裁、DMA 2+2、16 把锁（AM020 p26–27）。
- **接口**：stream switch、相邻存储、cascade、锁、MM 配置、事件/trace。详见 [ct-intf.md](ct-intf.md)。

---

## 3. 数据通路

<!-- FIG: xdna-datapath.png | 一列的数据通路剖面：DDR →(AXI-MM 128b) Shim DMA MM2S →(32b stream, 向北) MT stream switch → MT S2MM → MT 512 KB → MT MM2S →(32b stream, 向北) CT stream switch → CT DMA S2MM → CT 64 KB → core load；反向箭头表示输出路径。旁边小图：CT↔CT 相邻共享存储（core 直接 load/store，锁同步）、CT→CT cascade 512b（西→东、北→南）、core 直连 stream（1 入 1 出 32b）。各箭头标位宽与“每拍字节数”。 -->

### 3.1 主干：DDR → Shim → MT → CT

**AIE2 事实**（AM020 p33–34 Figure 22/23；父仓 `docs/xdna/03_compile_flow.md`）：

1. Shim DMA 的 MM2S 通道按 BD 描述的地址模式读 DDR，转成 32-bit stream 送进 Shim 的 stream switch。
2. stream 向北经 stream switch 到达 MT，MT 的 S2MM 通道写进 512 KB 存储。
3. MT 的 MM2S 通道按 4D 地址模式（可插零）重新读出，经 stream switch 送到目标 CT。
4. CT 的 S2MM 通道把 stream 写进 64 KB 本地存储；core 用 load 指令读取。
5. 输出方向相反：core 写本地存储 → CT MM2S → MT → Shim S2MM → DDR。

每一级之间的“谁写完、谁可读”都靠锁：BD 可以配置“开始前 acquire 某锁、结束后 release 某锁”，core 侧用 `acq`/`rel` 指令配合，组成乒乓缓冲（AM020 p27；SPEC 同步与流指令章）。

### 3.2 stream switch 网络

- 每个 tile 一个 32-bit AXI4-Stream 交叉开关，配置为静态路由，带背压（AM020 p21）。
- **电路交换**：一个源口对一个或多个目的口的固定连接，无包头，延迟确定（AM020 p23）。
- **分组交换**：每个包带一个 32-bit 包头（含 5-bit stream ID），多条逻辑流共享物理口；每跳按 ID 匹配路由，包尾以 TLAST 标记（AM020 p23）。
- 相邻 tile 之间：向北 6 路、向南 4 路、东西各 4 路（AM020 p23 Table 3）。穿越一个开关 3–4 拍（AM020 p22）。

### 3.3 相邻共享存储

- CT 的 core 能直接 load/store 本 tile 以及北、南、西三个相邻 CT 的数据存储（最多 4 × 64 KB），不经过 stream switch（AM020 p19）。
- 工具链把四块存储映射到 core 地址 `0x40000`（南）、`0x50000`（西）、`0x60000`（北）、`0x70000`（本地）（TM `getMem*BaseAddress`）。AM020 p61 写的是 `0x00000–0x3FFFF`，二者关系**待实测**（父仓审计探针 P-01）。
- 生产者核写、消费者核读，用锁做乒乓同步（AM020 p28）。

### 3.4 cascade

- 相邻 CT 之间有一条 512-bit 单向通道，直接把上游核的累加器数据送到下游核，方向为西→东或北→南，可由寄存器选择（AM020 p20、p24；aie-rt `ACCUMULATOR_CONTROL`）。

### 3.5 core 直连 stream

- 每个 core 有 1 个 32-bit stream 输入口和 1 个输出口，直接挂在本 tile 的 stream switch 上；core 侧没有 FIFO（AM020 p24）。指令 `mov r, SS` / `mov ms, r` 读写它（SPEC 同步与流指令章）。

---

## 4. 控制通路

<!-- FIG: xdna-control-path.png | 控制面时序/框图：Host 程序 → XRT → amdxdna 驱动 →(mailbox) NPU 管理 μC 固件 → 解释 insts.bin（WRITE / BLOCKWRITE / MASKWRITE / MASKPOLL / TCT 等）→ 经 Shim 的 MM-AXI 入口或 control packet（stream TileControl 口）写各 tile 寄存器 → DMA/核启动 → task-complete-token 沿 stream 回传 → 固件 sync 完成 → 回报主机。标出两条配置路径（MM-AXI 逐 tile 北传；control packet 走 stream）。 -->

### 4.1 主机、驱动与固件（AIE2 事实）

1. 主机程序通过 XRT 打开 `/dev/accel/accel0`，加载 `final.xclbin`，分配缓冲区，提交一次执行（父仓 `02_software_stack.md`）。
2. 内核驱动 `amdxdna` 加载 NPU 固件，经 mailbox 与片上管理 μC 通信，管理硬件上下文和命令队列，并通过 IOMMU SVA 让 Shim DMA 访问主机内存（父仓 `02_software_stack.md`、`08_command_processor.md`）。
3. 固件执行 `insts.bin`：这是一串事务，操作码包括写寄存器、块写、带掩码写、轮询、加载 PDI、发 task-complete-token、DDR 地址补丁等（TXN `TxnEncoding.h`）。典型序列是“块写 Shim BD → 补丁 DDR 地址 → 写启动队列 → 等待完成令牌”（父仓 `03_compile_flow.md`）。

### 4.2 配置写入方式（AIE2 事实）

- **Memory-mapped AXI**：阵列内所有存储与寄存器都映射在 MM-AXI 上，32-bit 地址、32-bit 数据。地址 `[31:25]` 列号、`[24:20]` 行号、`[19:0]` tile 内偏移；每 tile 1 MB（AM020 p21、p48）。
- **Control packet**：把寄存器读写打成 stream 分组，经 stream switch 送到目标 tile 的 TileControl 口。控制包头含地址、字数、操作（写 / 读 / 带响应写）和回传 stream ID；读最多 4 字（TXN `aiex.npu.control_packet`；SPEC `mov.cph`）。
- **core 自身**：core 可通过 processor bus 读写本 tile 的寄存器（`lda.tm`/`st.tm`）（AM020 p57；SPEC 访存章）。

### 4.3 同步与完成（AIE2 事实）

- **锁**：6-bit 计数信号量，core、DMA、MM-AXI 都能操作（AM020 p27）。
- **task-complete-token**：DMA 通道（及其他“actor”）完成一个任务后，向 stream switch 发出一个单字令牌，按 8-bit controller ID（低 5 位作 packet ID）路由回发起者（AM020 p13–15）。
- **`done`**：core 执行 `done` 后停止并置 `Core_Done` 状态（SPEC 事件与停机；aie-rt `CORE_STATUS`）。

---

## 5. 软件栈与编译流程

<!-- FIG: xdna-sw-flow.png | 左编译期、右运行期两栏：IRON(Python) → mlir-aie（放置 / 路由 / ObjectFifo 展开为 BD+锁 / 地址分配）→ Peano(llvm-aie) 编单核 ELF → aiecc 打包 → final.xclbin（CDO：路由、BD、锁初值、ELF）+ insts.bin（运行期事务流）；右栏 Host → XRT → amdxdna → μC 固件 → 阵列。底部标出 Open-XDNA 复用的部分（IRON/mlir-aie/Peano 不变）与替换部分（薄 runtime + 开源 CP）。 -->

**AIE2 事实**（父仓 `02_software_stack.md`、`03_compile_flow.md`）：

1. **IRON**（Python 前端）：声明 tile、缓冲、`ObjectFifo` 数据流边，或下探到 `aie.flow`/`aie.packet_flow` 手工指定路由。
2. **mlir-aie**：把逻辑图放置到物理坐标，生成 stream switch 路由、DMA BD 链和锁配置，分配每块缓冲的地址和 bank。
3. **Peano（llvm-aie）**：把每个 CT 的内核代码编成 AIE2 ELF；编译器负责暴露流水线的全部时序约束（延迟、延迟槽、写口冲突）。
4. **产物**：`final.xclbin` 装静态配置（路由、BD、锁初值、各核 ELF，序列化为 CDO）；`insts.bin` 装运行期命令（启动 Shim DMA、等待完成）。

---

## 6. Open-XDNA 如何映射这些部件

<!-- FIG: open-xdna-mapping.png | 左列 AIE2 部件（Shim tile / Memory tile / Compute tile / stream switch+cascade+相邻存储 / μC 固件+mailbox），右列 Open-XDNA 模块（rtl/it、rtl/mt、rtl/ct、rtl/noc、rtl/cp），中间连线；每条连线标“完整复刻 / 渐进 / 替换”；底部画顶层：AXI4-Lite 控制口 → CP，AXI4-MM 主口 ← IT，阵列参数 NUM_COLS / NUM_CT_ROWS。 -->

### 6.1 五模块映射（Open-XDNA 草案）

| AIE2 部件 | Open-XDNA 模块 | 复刻程度 | 说明 |
|---|---|---|---|
| Shim tile（DMA、MM-AXI 入口、锁） | `rtl/it/` | 契约完整复刻 | Shim DMA 对外换成标准 `AXI4-MM` 主口；MM 配置入口接 CP |
| Memory tile | `rtl/mt/` | 契约完整复刻 | BRAM/URAM 多 bank；BD 链式 DMA（4D + 零填充）；64 锁；东西邻 MT 访问 |
| Compute tile | `rtl/ct/` | 两档渐进 | tier1：标量/AGU/访存/锁/流/ZOL；tier2：参数化向量/MAC |
| stream switch、cascade、相邻存储连线 | `rtl/noc/` | 基准按 AIE2，预留扩展插槽 | 每 tile 实例化同一个参数化 stream switch；cascade 与相邻存储是 tile 间连线 |
| 管理 μC + 固件 + mailbox | `rtl/cp/` + `fw/` | 替换 | 极简 RISC-V 或硬件 FSM，执行 `insts.bin` 的事务子集 |
| 驱动 + XRT | `fw/` 薄 runtime | 替换 | 只对齐 `xrt::bo` 与 `insts.bin` 语义 |

### 6.2 有意的简化（Open-XDNA 草案）

1. **规模参数化**：阵列列数、CT 行数是参数；FPGA 起步用 1 列（1 IT + 1 MT + 1–4 CT），4 列 × 4 CT 对齐 `npu1` 作为目标配置。
2. **单时钟、单复位**：不做列时钟门控、常开域和电源管理；软复位与使能保留为寄存器位。
3. **不做 ECC/奇偶**：存储纠错与注错、ECC scrubbing 不实现（保留状态位读 0）。
4. **不做压缩/解压与稀疏**：DMA 的压缩位、core 的稀疏加载在首版视为不支持（配置即报错或忽略，**待定**）。
5. **对外接口只有 AXI**：不做 Versal 的 PL 接口、NoC NMU/NSU；Shim DMA 直接出 `AXI4-MM`，控制入口是 `AXI4-Lite`。
6. **CP 去闭源化**：不做 mailbox、上下文切换、安全启动；CP 只解析 `insts.bin` 的常用事务（写、块写、掩码写、轮询、TCT 同步、地址补丁）。
7. **调试/trace 精简**：事件、性能计数器、trace 流先做最小集；CT 优先做“commit trace”（供与金模型对拍，见 [ct-uarch.md](ct-uarch.md)），硬件 trace 包格式后补。
8. **CT 向量位宽参数化**：tier2 的向量/MAC 宽度可从 AIE2 的 512-bit 缩小到 128/256-bit，以适配 FPGA DSP 资源；这会改变吞吐，但不改变指令语义（宽度不足时用多拍实现，**待定**）。

### 6.3 保持不变的契约（Open-XDNA 草案）

为了让同一份 IRON / mlir-aie / Peano 产物同时跑在 8845HS 和 Open-XDNA 上，以下内容按 AIE2 原样保留：

1. core 的 ISA、ELF 格式、程序/数据地址映射（以 SPEC 为准）。
2. tile 内寄存器偏移（BD、DMA 通道、锁、stream switch 配置、core 控制/状态），按 aie-rt 的 AIE-ML 定义。
3. MM 地址格式（列/行/偏移）、stream 包头与控制包头格式。
4. 锁语义、BD 字段语义、task-complete-token 格式。

不在以上清单里的内部实现（流水线组织、仲裁细节、FIFO 深度）可以自由选择，但会影响周期级行为，需在验证报告中注明差异。

---

## 参考

- AMD, *Versal Adaptive SoC AIE-ML Architecture Manual* (AM020), v1.5, 2026。
- Xilinx aie-rt（AIE-ML 寄存器定义与驱动），MIT 许可。
- Xilinx mlir-aie（`AIETargetModel`、NPU 事务编码）。
- 开源规范 [aie2-isa-spec](https://github.com/open-arch-lab/aie2-isa-spec)。
- A. Rico et al., *AMD XDNA NPU in Ryzen AI Processors*, IEEE Micro, 2024。
