# CT 微架构（整体框图与骨架决策，草案）

> **概要**：本文从整体框图出发描述 Open-XDNA Compute Tile（CT）的内部微架构：顶层模块划分、模块间连线与位宽、E1–E11 流水线在各模块上的分布、tier1/tier2 分层实现计划，以及五个需要先定下来的骨架问题（取指与 ZOL、停顿模型、寄存器堆端口、存储子系统、对拍用 commit trace），每个给出备选和推荐。
> 本文是**设计草案**：AIE2 的公开资料只规定软件可见行为（延迟、延迟槽、停顿语义），内部组织大多未公开；凡是 Open-XDNA 自己的选择都标“草案/推荐”，凡是 AIE2 事实都附出处。
> 相关文档：整体架构见 [xdna-overview.md](xdna-overview.md)；CT 的外部接口见 [ct-intf.md](ct-intf.md)；目录索引见 [README.md](README.md)。

**出处缩写**：`AM020` = AMD AIE-ML Architecture Manual v1.5（印刷页码）；`SPEC` = [aie2-isa-spec](https://github.com/open-arch-lab/aie2-isa-spec)（按章节名引用）；`LLVM` = llvm-aie 的 AIE2 调度模型 `AIE2Schedule.td` 与 `AIE2InstrInfo.cpp`；`aie-rt` = Xilinx aie-rt AIE-ML 寄存器定义；`审计` = 父仓对 SPEC 的审计（问题号 E/U/N-xx，探针号 P-xx）；`实测` = 父仓 8845HS 实机验证记录。

---

## 结论

- **顶层划分**：`ct_tile` = `ct_core`（取指、对齐、译码、6 槽执行、寄存器堆、控制）+ `ct_mem`（8 个数据 bank、bank 仲裁、16 把锁、DMA）+ `noc_ss`（stream switch，来自 `rtl/noc/`）+ `ct_cfg`（寄存器译码与控制包桥）+ `ct_evt`（事件、定时器、计数器）。
- **流水线**：前端 F1–F3 + D，后端 E1–E11。后端是“延迟线”式暴露流水线：每条指令带着结果沿固定拍数走到自己的写回级，没有记分牌。
- **核心原则（推荐）**：后端只在“有包发射”的拍推进；任何停顿或前端气泡都让后端整体冻结。这样所有暴露延迟都按“发射的包数”计，与编译器的假设一致，前端实现可以有气泡而不改变语义。
- **五个骨架决策的推荐**：
  1. 取指：32 B 对齐窗口 + 2 项 16 B 取指队列；延迟槽在发射侧计数；ZOL 在 F1 以 16 B 块地址比较回跳，前端超前量控制在 96 B 以内，从而满足 112 B 规则。
  2. 停顿：全流水冻结（默认），参数保留“只冻前端”模式，待探针 P-06 定论。
  3. 寄存器堆：触发器实现，写口按“生产者类别”分（对应 LLVM 的 `WX/WA/WM` 等写口资源）；不同写口同拍写同一寄存器时按“后发射者胜”并在 trace 中标记。
  4. 存储：每个物理 bank 一个轮转仲裁器，256-bit 访问成对仲裁；core 请求在 E4 提前一拍仲裁、E5 访问 SRAM，跨 tile 路径全部寄存；每 bank 映射为 2 个 RAMB36。
  5. 对拍：发射 trace + 写回事件 trace（按发射序号打戳），金模型按同一发射序列重放并逐事件比较；`done` 时再做一次全状态快照比较。
- **分层**：tier1 先做标量/AGU/访存/锁/stream/ZOL/cascade 搬运，能跑 Peano 编出的控制流与数据搬运内核；tier2 再加参数化 1D 向量（`mv` 槽）和矩阵 MAC（`vec` 槽）。

---

## 1. 顶层框图与模块划分

<!-- FIG: ct-top-block.png | CT tile 顶层框图（本文核心图）。左上 ct_core：PM(16 KB, 128b) → ifetch(F1/F2) → align(F3, 32B 窗口) → decode(D, 6 槽) → 后端六条执行通道 ldb/lda/st/alu/mv/vec，各配 AGU-B/AGU-A/AGU-S；寄存器堆块（R/P/M/DN/DJ/DC/S/特殊，tier2 的 W/X、CM 用虚线）；ctrl 块（分支/延迟槽计数/ZOL/done/stall 汇总）；stream_if（SS/MS）与 casc_if（SCD/MCD）。右上 ct_mem：8 个 bank（4 逻辑 bank × 偶/奇）+ 每 bank RR 仲裁 + lock(16) + DMA(S2MM×2, MM2S×2, BD×16)。下方 noc_ss（stream switch）。右下 ct_cfg（cfg 总线 + 控制包桥）与 ct_evt。所有连线标位宽：PM 128b；load 2×256b；store 256b；DMA 128b；stream 32b+TLAST；cascade 512b；锁请求 {id4, op2, val7}；cfg 20b 地址/32b 数据。tier2 模块用虚线框。 -->

### 1.1 模块清单（草案）

| 模块（`rtl/ct/`） | 职责 | 主要参数 | 分层 |
|---|---|---|---|
| `ct_tile` | 顶层，连接下面所有模块和 tile 外部接口 | 阵列位置、边缘存在位 | tier1 |
| `ct_pm` | 16 KB 程序存储，1024 × 128 bit；A 口取指，B 口配置读写 | `PM_DEPTH` | tier1 |
| `ct_ifetch` | PC/块地址生成、分支与 ZOL 重定向、取指队列 | `FQ_DEPTH=2` | tier1 |
| `ct_align` | 32 B 窗口内按 `Inst[3:0]` 前缀切出一个包（16–128 bit） | — | tier1 |
| `ct_decode` | 78 种包模板 → 6 个槽字段；槽内译码 → 控制字 | — | tier1（`mv`/`vec` 完整译码在 tier2） |
| `ct_ctrl` | 延迟槽计数、ZOL 状态（`ls/le/lc`）、`done`、停顿汇总与全局冻结 | `STALL_MODE` | tier1 |
| `ct_rf_scalar` | `r0..r31`、`s0..s3`、`p/m/dn/dj/dc 0..7`、`sp/lr/ls/le/lc` 等 | 端口数见 §4.3 | tier1 |
| `ct_alu` | `alu` 槽：32-bit 运算、`mul`（2 拍）、比较、移位、`acq/rel`、`event`、`done`、间接跳转 | — | tier1 |
| `ct_agu` ×3 | AGU-A / AGU-B / AGU-S：1D/2D/3D 地址与指针后改写，1 拍 | 地址宽 20 | tier1 |
| `ct_lsu` | `lda`/`ldb`/`st` 三条访存通道：请求下发、读数据对齐、子字读改写 | `DM_GNT_LAT` | tier1（UPS/SRS/PACK 在 tier2） |
| `ct_stream_if` | 核侧 `SS`/`MS`：阻塞/非阻塞、包头/控制包头组装、`srSS0/srMS0` | — | tier1 |
| `ct_casc_if` | 核侧 `SCD`/`MCD` 与入/出 FIFO、方向选择 | `CASC_W=512` | tier1（搬运）/ tier2（写累加器） |
| `ct_csr` | `cr*`/`sr*` 控制状态寄存器；processor bus（`lda.tm`/`st.tm`） | — | tier1 |
| `ct_rf_vec` | `w/x/y`（24 × 256）、`q0..q3`、`cm/bm/am`（9 × 1024） | `VEC_W` | tier2 |
| `ct_vmv` | `mv` 槽 1D 向量 ALU、shuffle、移位、`vups`/`vsrsm` | `VEC_W` | tier2 |
| `ct_vmac` | `vec` 槽矩阵乘累加与累加器运算 | `MAC_LANES` | tier2 |
| `ct_dm_bank` ×8 | 512 × 128 bit 单端口 bank，32-bit 字写使能 | — | tier1 |
| `ct_dm_arb` | 每物理 bank 一个轮转仲裁器，偶/奇成对仲裁 256-bit 访问 | 请求方数 | tier1 |
| `ct_lock` | 16 把 6-bit 信号量；4 个 core 口 + 4 个 DMA 口 + 配置口 | — | tier1 |
| `ct_dma` | 2 S2MM + 2 MM2S、16 BD、任务队列、task-complete-token | `DMA_BANK_W=128` | tier1 |
| `ct_cfg` | 1 MB 寄存器窗口译码；MM 与控制包两个来源的仲裁 | — | tier1 |
| `ct_evt` | 16-bit 事件、64-bit 定时器、性能计数器；广播与 trace 包后补 | — | tier1（最小集） |
| `ct_trace` | commit trace 输出，仅仿真（`ifdef OXD_TRACE`） | — | tier1 |

### 1.2 模块间连线与位宽（草案）

| 从 → 到 | 信号组 | 位宽 | 说明 |
|---|---|---:|---|
| `ct_ifetch` → `ct_pm` | 块地址 | 10 | 16 B 块号（16 KB / 16 B） |
| `ct_pm` → `ct_ifetch` | 取指数据 | 128 | 每拍一块 |
| `ct_ifetch` → `ct_align` | 取指队列输出 | 2 × 128 + 有效位 | 32 B 窗口 |
| `ct_align` → `ct_decode` | 包 + PC + 长度 | 128 + 20 + 5 | 每拍至多一个包 |
| `ct_decode` → 各执行通道 | 槽控制字 | 每槽若干 | `ldb` 16、`lda` 21、`st` 21、`alu` 20、`mv` 22、`vec` 26 bit 字段的译码结果 |
| `ct_rf_scalar` ↔ 执行通道 | 读/写口 | 32 / 20 | 见 §4.3 |
| `ct_agu` → `ct_lsu` | 有效地址 | 20 | 每 AGU 一个 |
| `ct_lsu` → `ct_dm_arb`（本地/3 个邻居） | 存储请求 | 地址 12 + 写数据 256 + 掩码 8 | 3 通道 × 4 方向 |
| `ct_dm_arb` → `ct_lsu` | `gnt`、读数据 | 1 + 256 | `gnt` 寄存器输出（§4.4） |
| `ct_alu` → `ct_lock`（本地/3 个邻居） | 锁请求 | 4 + 2 + 7 | §4 of [ct-intf.md](ct-intf.md) |
| `ct_stream_if` ↔ `noc_ss` | `SS` 入、`MS` 出 | 32 + TLAST | valid/ready |
| `ct_casc_if` ↔ 邻 tile | cascade | 512 | valid/ready，入/出各 2 深 FIFO |
| `ct_dma` ↔ `noc_ss` | S2MM×2 入、MM2S×2 出 | 32 + TLAST | valid/ready |
| `ct_dma` ↔ `ct_dm_arb` | 存储请求 | 128 | 每通道一个口，内部 4 字缓冲 |
| `ct_dma` ↔ `ct_lock` | 锁请求 | 4 + 2 + 7 | 每通道一个口 |
| `ct_cfg` ↔ 全部模块 | 配置读写 | 20 地址 + 32 数据 | `ct_pm` 走 B 口，数据存储走仲裁器最低优先级 |
| `ct_ctrl` → 全部流水寄存器 | `adv`（推进使能） | 1 | 全局冻结信号，见 §4.2 |

---

## 2. 流水线 E1–E11 在各模块上的映射

<!-- FIG: ct-pipeline-map.png | 横轴流水级 F1 F2 F3 D E1 … E11，纵轴模块（ifetch/align/decode/ctrl/rf/alu/agu/lsu/dm_arb+bank/stream_if/casc_if/lock/vmv/vmac）；每格标该级在该模块做什么（见 §2.1 表），并用色块标写回点：E1 标量、E2 mul、E4 lr/vsrs、E5 vmac/SRAM、E6 vmac.f、E7 load/SS/SCD、E8 srSS0、E9 vlda.ups、E11 子字写；在 E2–E4 的 lsu 行标“跨 tile 传输寄存器”，在 E4→E5 标“提前一拍仲裁”；底部一条贯穿的 adv（推进使能）线。 -->

### 2.1 各级职责（草案；写回拍为 AIE2 事实，出自 SPEC 流水线章“读写流水级、写回拍与最小 RAW 发射间隔总表”）

| 级 | 主要模块 | 动作 |
|---|---|---|
| F1 | `ct_ifetch` | 选下一个 16 B 块地址：顺序 / 分支重定向 / ZOL 回跳 |
| F2 | `ct_pm` | 读程序存储，128 bit 进取指队列 |
| F3 | `ct_align` | 在 32 B 窗口中按前缀确定包长，切出一个包；延迟槽与 ZOL 末包识别 |
| D | `ct_decode`、`ct_ctrl` | 模板拆槽、槽内译码；检查发射条件（流空/满预判、lr 待定等） |
| E1 | `ct_rf_scalar`、`ct_alu`、`ct_agu`、`ct_vmv`、`ct_stream_if`（`MS`） | 读寄存器；标量运算写回；AGU 算地址并写回指针；分支决议；`mv` 单拍运算；`MS` 写出 |
| E2 | `ct_alu`、`ct_lock` | `mul` 写回；锁请求发出（`acq/rel` 占 E2–E5） |
| E3 | `ct_lsu`、`ct_vmac` | 访存请求在流水寄存器中向 tile 边界传送；`vmac` 读累加器输入 |
| E4 | `ct_lsu`、`ct_dm_arb`、`ct_ctrl` | 访存请求提前一拍参与 bank 仲裁；`jl` 写 `lr`；`vsrs` 写回；`done` 生效 |
| E5 | `ct_dm_bank`、`ct_vmac` | SRAM 读/写；`vmac` 写回 |
| E6 | `ct_lsu`、`ct_vmac` | 读数据返回与对齐；`vmac.f` 写回 |
| E7 | `ct_rf_*`、`ct_stream_if`、`ct_casc_if` | load、`SS`、`SCD` 写回 |
| E8 | `ct_csr` | `srSS0` 更新；`vlda.ups` 读 `crSat` |
| E9 | `ct_rf_vec` | `vlda.ups` 写回 |
| E10 | — | 无架构动作（子字存储序列中间级） |
| E11 | `ct_lsu`、`ct_dm_arb` | 子字存储（`st.s8/s16`）写回 SRAM |

### 2.2 实现原则（草案）

1. **延迟线**：每条指令在 E1 读源操作数，结果放进一条按写回拍对齐的移位寄存器，到点写回寄存器堆。不检查数据相关（AIE2 没有互锁，SPEC 概述章“流水线暴露”）。
2. **同包先读后写**：E1 读寄存器发生在本拍任何写回之前，所以同一个包里 `add r4, ...; mov r6, r4` 读到旧 `r4`（实测确认）。
3. **AIE2 自身流水最长 8 级、load/store 承担 5 拍存储延迟**（AM020 p57）。Open-XDNA 的 E 级编号直接沿用 SPEC 的 E1–E11，不保证与 AIE2 物理级一一对应。

---

## 3. 分层实现计划

<!-- FIG: ct-tier-plan.png | 两层台阶图：tier1 方块（取指/对齐/译码、标量 ALU、3×AGU、LD/ST、锁、stream、ZOL/分支、cascade 搬运、DMA、cfg、commit trace）与 tier2 方块（向量寄存器堆、mv 1D 向量、vec 矩阵 MAC、UPS/SRS/PACK、稀疏/压缩可选）；每块旁标对应验证 Oracle（Peano 测试内核 / 金模型 / 8845HS），右侧标切片 B2 的里程碑。 -->

| 功能 | tier1 | tier2 | 验证 Oracle |
|---|---|---|---|
| 取指、变长包对齐、78 模板拆槽 | ✓ | | 全模板编码样本 + Peano 反汇编 |
| 标量 `alu` 槽、`lng` 槽、`mul`、比较、移位、除法步进 | ✓ | | 金模型 `alu_ops` + 实测用例 |
| 分支、调用、5 延迟槽、ZOL | ✓ | | 控制流内核 + 金模型 |
| 3 × AGU（1D/2D/3D）、标量与 256-bit 访存、子字读改写 | ✓ | | 金模型 `agu_mem_ops` |
| 锁 `acq/rel`、`SS/MS`、包头/控制包头 | ✓ | | 金模型 `sync_stream_ops` + 双 tile 测试 |
| cascade 搬运（512-bit 进出 `x`/`bm`） | ✓ | | 双 tile 测试 |
| `lda.tm`/`st.tm`、`event`、`done` | ✓ | | 实测用例 |
| 向量寄存器堆 `w/x/y`、`cm/bm/am`、`q` | | ✓（`VEC_W` 参数化） | 金模型 |
| `mv` 槽：1D 向量 ALU、shuffle、移位、`vups`、`vsrsm` | | ✓ | 金模型 `vec_mv_ops`、`shuffle_modes` |
| `vec` 槽：`vmac` 等（int8/int16/cint16/bf16 子集） | | ✓（`MAC_LANES` 参数化） | 金模型 `matrix_vec_ops` + FFT 内核 |
| 访存内嵌 UPS/SRS/PACK/CONV | | ✓ | 金模型 |
| 稀疏/压缩加载 | | 可选 | — |

tier1 期间遇到 tier2 指令：译码为“未实现”，置 `error_halt` 并在 commit trace 报告，不静默执行。

---

## 4. 骨架决策

下面五个问题决定了 RTL 的骨架，需要在动手前定下来。每个问题列出约束（事实）、备选、推荐和需要的验证。

### 4.1 取指：变长包缓冲、5 个分支延迟槽、ZOL 时序

<!-- FIG: ct-fetch-zol.png | 上：取指前端结构——PM(128b) → 2 项 16B 取指队列 → 32B 对齐窗口 → 包长前缀判别 → D；旁边画发射侧延迟槽计数器与重定向目标寄存器。下：两条时序图——(a) 分支在 E1 决议、随后 5 个延迟槽包发射、第 5 个后切到目标，标出前端可能的气泡及“后端冻结”；(b) ZOL：写 ls/le/lc 的包在 E1，取指指针此刻最多领先 96 B，le 距写入点 ≥112 B，F1 在块地址 == le 时下一块取 ls，lc_shadow 递减。 -->

**约束（事实）**：

1. 包长 16–128 bit，由 `Inst[3:0]` 前缀唯一确定；包按 16-bit 对齐紧密排列，可以跨 16 B 边界（SPEC 指令包编码与流水线章“指令包长度与字节序”）。
2. 程序存储 128-bit 宽，每拍可取一次；AM020 提到短格式配合“小指令缓冲”使用（AM020 p24、p60）。
3. 控制转移指令后 5 个包无条件执行（SPEC 标量与控制流章“分支与返回指令全表及 5 拍延迟槽语义”）；`jl` 在 E4 写 `lr`，`lr` 指向第 5 个延迟槽之后的包。
4. ZOL：`le` 是循环末包的起始地址；到达 `le` 且 `lc > 1` 时回跳 `ls`，`lc` 减 1，无气泡（SPEC “零开销硬件循环”小节）。写 `ls/le/lc` 的包与 `le` 至少相距 112 B，LLVM 注释解释为 7 个 16 B 包（LLVM `AIE2InstrInfo.cpp`；审计 U-03）。违反后果未定义（P-03）。
5. 工具链把循环末包放在 16 B 对齐地址上（父仓 `07_compute_tile_uarch_isa.md` 的反汇编；不对齐曾导致核挂死）。SPEC 尚未规定目标对齐（审计 U-05、P-05）。

**备选**：

| 子问题 | 方案 A | 方案 B | 方案 C |
|---|---|---|---|
| 包缓冲 | 2 项 16 B 取指队列 + 32 B 对齐窗口 | 程序存储拆成偶/奇两个 64-bit 宽 bank，每拍取任意 16 B 对齐窗口 | 装载时预译码成定长 128-bit 槽格式存 PM |
| 延迟槽 | 让前端深度恰好产生 5 个延迟槽 | 发射侧计数：分支决议后放行 5 个包再切换 | — |
| ZOL 检测 | F1 按 16 B 块地址比较 `le`，命中下一块取 `ls` | F3 按包起始地址比较，配“循环首块缓冲”消除气泡 | — |

**推荐**：

1. **包缓冲选 A**。结构最简单，与 PM 128-bit 宽度天然匹配；32 B 窗口足以切出任何跨块的 ≤16 B 包。C 会破坏“PM 内容 = ELF 字节”的对应关系，调试和 MM 回读都受影响。
2. **延迟槽选 B（发射侧计数）**。分支在 E1 决议后，`ct_ctrl` 记录目标并让随后 5 个包照常发射，第 5 个包切出后冲掉前端、F1 改取目标。前端深度从此与架构语义解耦，可以随时序需要增减级数。
3. **ZOL 选 A（F1 块地址比较）**，前提是 `le` 16 B 对齐（工具链观察）。F1 维护一个影子计数 `lc_f`：块地址等于 `le` 且 `lc_f > 1` 时下一块取 `ls` 所在块，`lc_f` 减 1；架构 `lc` 在末包发射时同步更新。`ls` 不必 16 B 对齐：F1 取 `ls` 所在块，并把块内起始偏移随块送给对齐器。`le` 不对齐时退回 F3 检测（会有 1–2 拍气泡，但见第 5 点，功能不变）。
4. **112 B 规则的落实**：写 `ls/le/lc` 发生在 E1。此刻取指指针最多领先写入包 `D(16 B) + 对齐窗口(32 B) + F2(16 B) + F1(16 B) = 80 B`，写入生效后下一拍 F1 才用新值比较，再加 16 B 余量为 96 B < 112 B。因此只要编译器遵守 112 B，F1 比较一定看到新值。设计约束：**前端超前量不得超过 96 B**，以后加深前端时必须重算。
5. **前端气泡对语义不可见**：配合 §4.2 的“后端只在发射拍推进”，分支切换、`le` 不对齐、`lr` 待定等引起的前端气泡只损失性能，不改变任何暴露延迟。

**`jl` 的 `lr`**：`lr` 是第 5 个延迟槽之后的地址，需要 F3 先切出第 5 个槽。若 `jl` 到 E4 时还没切出（只在前端有气泡时发生），`ct_ctrl` 冻结后端直到地址可知。

**需要的验证**：P-03（112 B 违反后果）、P-05（分支/`ls` 目标对齐）、P-02（`lc = 0`）。RTL 对违反 112 B 的情形可选“安全模式”：检测到 `ls/le/lc` 在前端已越过 `le` 后才写入，则冲掉前端重取（只影响周期数）。

### 4.2 停顿模型：全流水冻结还是只冻前端

<!-- FIG: ct-stall-model.png | 两种模式对比的时序图：同一段代码 vlda(t) 后第 3 拍发生 bank 冲突停顿 1 拍；(a) 全流水冻结——vlda 的 E7 写回随之推后 1 拍，消费者在“第 7 个发射包”看到新值；(b) 只冻前端——vlda 继续推进，在第 6 个发射包已写回。下方列出停顿来源汇总到 ct_ctrl.adv 的 OR 树：锁、SS 空/MS 满、SCD 空/MCD 满、bank 未受理、processor bus、cfg 访问、事件 halt、前端无包。 -->

**约束（事实）**：

1. 停顿来源至少包括：外部 MM 主设备、锁、stream 空/满、数据存储冲突、事件动作（AM020 p25）；`CORE_STATUS` 另列 cascade、ECC、processor bus、debug/error halt（aie-rt）。
2. “任一口发生 bank 冲突，整条 datapath 停顿”（AM020 p57）。
3. 停顿期间在途指令是冻结还是继续推进，SPEC 没有定义（审计 U-12），需要探针 P-06 测：在 `vlda` 发射后第 3 拍制造 bank 冲突，看第 5–7 个包读到旧值还是新值。

**备选**：

1. **全流水冻结**：任何停顿让 F1–E11 全部保持；在途指令之间的相对拍距不变。
2. **只冻前端**：停止发射，已发射指令继续走完。
3. **混合**：按来源区分（例如锁只冻前端，bank 冲突全冻）。

**推荐：方案 1（全流水冻结），并把它推广为“后端只在发射拍推进”**。

- 理由一：AM020 p57 的“整条 datapath 停顿”直接支持方案 1。
- 理由二：编译器按“发射包数”计算暴露延迟。全冻结时，停顿和前端气泡都不改变包与包之间的拍距，编译器的假设恒成立；只冻前端时，停顿会让后发射的包“提前”看到新值，结果取决于停顿发生的时机。
- 理由三：实现简单。`ct_ctrl` 汇总所有停顿来源和“本拍无包可发”，产生一根推进使能 `adv`，所有后端流水寄存器用它做使能。
- 参数 `STALL_MODE` 保留方案 2，P-06 若证明 AIE2 是方案 2 或 3，再切换并补齐差异。

**实现要点**：

1. `adv` 扇出大，是时序关键路径。所有停顿来源尽量来自寄存器：bank `gnt` 已按 §4.4 寄存；锁 `gnt` 寄存一拍后再参与；stream 空/满用 FIFO 的寄存状态位。
2. SRAM、锁这类“外部”动作在冻结期间可能已经发生（例如 bank 已受理并读出）。返回数据放进保持寄存器，等 `adv` 恢复后再沿流水推进。
3. 只有被冻结的那条通道重试：例如 `lda` 已受理、`st` 未受理时，下一拍只重发 `st`。
4. `done` 在 E4 生效：停止发射，已发射的包继续执行到底。此时 `done` 后有 3 个包会执行，AIE2 的确切数目待 P-04。

### 4.3 寄存器堆端口与同拍写回冲突

<!-- FIG: ct-rf-ports.png | 每个寄存器堆一个方框（R 32×32、P 8×20、M/DN/DJ/DC 各 8×20、S 4×6、tier2 的 W 24×256、CM 9×1024），左侧画读口（按槽标注：alu×3、mv×2、st×1、lda/ldb/st AGU 各若干），右侧画写口并按写回拍上色（WX@E1/E2、WM@E1、WA@E7、AGU 后改写@E1 ×3、vec@E5/E6、ups@E9 等），标出同拍冲突的优先级“后发射者胜”和 trace 标记点。 -->

**约束（事实）**：

1. 一个包最多 6 个槽并发（SPEC 发射槽小节）。
2. 写回拍各不相同：标量 E1、`mul` E2、`jl` 的 `lr` E4、load/`SS` E7、子字存储写 SRAM E11 等（SPEC 流水线章）。
3. LLVM 把寄存器堆端口建模为资源：`R_WX_PORT`、`R_WA_PORT`、`RS_WM_PORT`（R 与 S 共用）、`P/M/DJ/DN/DC_WM_PORT`、`W_WA_PORT`、`W_WM_PORT`、`CM_WA_PORT`、`CM_WM_PORT`，读口 `R_RV_PORT`、`P_RM_PORT`、`W_RS_PORT`、`CM_RM_PORT`（LLVM `AIE2Schedule.td`）。例如 `mul`（t）与单拍 `add`（t+1）会在同一拍争 `R_WX_PORT`，编译器负责避开（SPEC 结构冒险清单；审计 E-07）。
4. 违反端口冲突的硬件后果未定义（审计 U-07、P-07）。

**端口需求估算（草案，实现前按 SPEC 逐指令核对）**：

| 寄存器堆 | 规格 | 读口 | 写口 |
|---|---|---|---|
| R | 32 × 32 | 约 6–7（`alu` 3、`mv` 2、`st` 1、`lda` 子字存储 1） | 3：WX（`alu`，E1/E2）、WA（`lda`/`SS`，E7）、WM（`mv` 搬运，E1，与 S 共用） |
| P | 8 × 20 | 4（3 个 AGU + 搬运） | 3 个 AGU 后改写（E1）+ 1 个搬运口；load 写 P 是否另占口**待核** |
| M / DJ / DN | 各 8 × 20 | 每 AGU 3D 寻址需 1 个 M、2 个 DJ、2 个 DN → 合计约 3 / 6 / 6 | 各 1 个搬运口 |
| DC | 8 × 20 | 每 AGU 2 个 → 6 | 3 个 AGU × 2 维计数更新 + 1 个搬运口 |
| S | 4 × 6 | UPS/SRS 读 | 与 R 共用 WM |
| W/X（tier2） | 24 × 256 | `vec` 2–4、`mv` 2、`st` 1 | 至少 3（load A、load B、`mv`） |
| CM（tier2） | 9 × 1024 | `vec`（E3）1、`mv`/`st`（SRS）1 | `vec`（E5/E6）、`vlda.ups`（E9）、`SCD`（E7） |

**备选**：

1. **按生产者类别分写口**（与 LLVM 资源一一对应），各口只由一类单元驱动，同口冲突由编译器避免。
2. **统一写回总线 + 仲裁**：所有结果进一个写回队列，冲突时推迟写回。
3. **每寄存器多版本**：保留最近写入，按发射序选取。

**推荐：方案 1，全部用触发器实现**。

- 标量与 AGU 寄存器堆很小（R 1 Kb，P/M/DJ/DN/DC 共 800 bit），多读口用多路选择器实现，FPGA 成本低。
- 方案 2 会改变写回拍，直接破坏暴露延迟语义，不可取；方案 3 成本高、收益只在违规代码上。
- **同一写口同拍两写**：编译器保证不发生；RTL 加断言（仿真报错），硬件按“后发射者胜”。
- **不同写口同拍写同一寄存器**（例如 E7 的 load 与 E1 的 `add` 同写 `r0`）：AIE2 行为未定义（P-07）。Open-XDNA 规定“后发射的指令胜”（与程序序一致），并在 commit trace 中输出 `wb_conflict` 标记，方便与金模型和实机比较。
- tier2 的 W/CM 寄存器堆宽，读口多路选择器面积大：随 `VEC_W` 参数缩小；若仍超预算，W 可改用按读口复制的 LUTRAM。

### 4.4 存储子系统：仲裁、相邻 tile 接口、BRAM 映射

<!-- FIG: ct-dm-arb.png | 一个 memory module 的请求汇聚图：左侧 17 个请求方（本核 lda/ldb/st、东邻核 ×3、北邻核 ×3、南邻核 ×3、DMA S2MM0/1 与 MM2S0/1、cfg），经地址译码分发到 8 个物理 bank（bank0–7，偶/奇成对）；每 bank 一个 RR 仲裁器，偶/奇成对共享轮转指针；下方时序条：E1 AGU → E2/E3 跨 tile 寄存 → E4 请求提前仲裁 → E5 gnt(寄存) + SRAM 访问 → E6 数据返回 → E7 写回；右侧小表：每 bank = 2 × RAMB36（512×72），PM = 4 × RAMB36。 -->

**约束（事实）**：

1. 64 KB = 8 个 512 × 128-bit 单端口 bank；编程视角两两交错（16 B 粒度，`0x0000` 偶、`0x0010` 奇）成 4 个 16 KB 逻辑 bank；每 bank 按 32-bit 字写使能（AM020 p26、p61）。
2. 每 bank 独立轮转仲裁，每拍受理一个请求，败者停一拍后硬件重试；core 任一口冲突则整条 datapath 停顿（AM020 p26、p57）。
3. core 2 × 256-bit load + 1 × 256-bit store；标量访问只走一个 load 口和 store 口；8/16-bit 存储读改写（AM020 p24、p57）。load E5 读 SRAM、E7 写回；子字存储 E5 读、E11 写（SPEC 流水线章）。
4. 每个 memory module 被 4 个 core（本核、东、北、南邻）、本地 DMA、MM 主设备访问（AM020 p18、p27）。
5. MM 访问数据存储时会对 memory module 发两次请求（AM020 p12）。

**地址分解（草案）**：core 地址 `A[19:0]`：

- `A[19:16]` = 4/5/6/7 → 方向 S/W/N/本地（SPEC 概述章“数据存储地址映射”）。
- `A[15:14]` → 逻辑 bank（4 个，各 16 KB）。
- `A[4]` → 偶/奇物理 bank。
- `A[13:5]` → bank 内行（512 行 × 16 B，偶/奇各一行）。
- 256-bit 访问同时占同一逻辑 bank 的偶、奇两个物理 bank；128-bit 及以下只占一个。

**备选**：

| 子问题 | 方案 A | 方案 B |
|---|---|---|
| 仲裁粒度 | 每物理 bank 一个 RR 仲裁器，偶/奇成对共享轮转指针，256-bit 请求须两边同时受理 | 每逻辑 bank 一个仲裁器（偶/奇当作一个 256-bit 宽存储） |
| 仲裁时机 | E5 同拍仲裁（组合 `gnt`） | E4 提前一拍仲裁，`gnt` 寄存后在 E5 生效 |
| DMA 存储口宽 | 32 bit，每拍一字 | 128 bit，通道内 4 字缓冲 |
| core 与 DMA 优先级 | 纯 RR（与 AM020 一致） | core 优先，DMA 补空 |

**推荐**：

1. **仲裁粒度选 A**。与 AM020“每 bank 一个仲裁器”一致，两个 128-bit 访问分别落在同一逻辑 bank 的偶/奇时不会误判冲突。成对共享轮转指针保证 256-bit 请求不会因两边轮转位置不同而长期拿不全。
2. **仲裁时机选 B（提前一拍）**。E1 算出地址后，E2–E4 的流水寄存器把请求送到目标 tile 边界；E4 请求参与下一拍（E5）的仲裁，结果打进寄存器；E5 拍 `gnt` 作为寄存器输出返回 core，同时 SRAM 用寄存过的地址访问。跨 tile 的请求和应答都从寄存器出发，`adv` 的停顿来源也是寄存器，适合 FPGA 时序。load 延迟仍是 E5 读、E7 写回。冻结期间，被拒的请求从保持寄存器重发，下一拍再仲裁。接口定义见 [ct-intf.md](ct-intf.md) §2.1（`DM_GNT_LAT=1`）。
3. **DMA 口选 128 bit**。DMA stream 口每拍 32 bit（AM020 p27），通道内攒 4 字再访问一次 bank，bank 占用降到 1/4，减少与 core 的冲突。
4. **优先级选纯 RR**，与 AM020 一致；参数保留“core 优先”用于实验。
5. **子字存储**：E5 读整字、E11 写回期间，同一地址的其他访问可见性由编译器保证（LLVM `PART_WORD_STORE` 资源；审计 N-09）；RTL 不加额外互锁，只在 trace 中记录。
6. **cfg 访问**：作为最低优先级请求方，长期抢不到时由一个饥饿计数器临时提升优先级（避免 CP 读不到数据存储）。

**相邻 tile 接口**：`ct_mem` 对外暴露 3 组从口（东、北、南邻核），`ct_core` 对外暴露 3 组主口（南、西、北），每组含 `lda/ldb/st` 三个通道；阵列边缘缺失的方向在 `ct_tile` 内接死，core 访问该方向报错。锁的相邻接口结构相同。

**FPGA 映射（估算，目标板未定）**：

| 存储 | 组织 | AMD UltraScale+ 映射 | 每 CT |
|---|---|---|---:|
| 数据 bank | 8 × 512 × 128 bit，32-bit 写使能 | 每 bank 2 个 RAMB36（512 × 72，简单双口当单口用，字节写使能） | 16 RAMB36 |
| 程序存储 | 1024 × 128 bit | 4 个 RAMB36（1024 × 36）；真双口：A 口取指、B 口配置 | 4 RAMB36 |
| 取指队列、FIFO、寄存器堆 | 小容量 | 触发器 / LUTRAM | — |

- 每 CT 约 20 个 RAMB36；4 × 4 阵列约 320 个，另加 MT（每个 512 KB ≈ 116 RAMB36 或 15 个 URAM）。
- 程序存储用真双口 BRAM 后，配置写与取指不冲突，这比 AIE2“分 bank 互斥访问”（AM020 p24）简单。
- 若改用 Intel/Lattice 等器件，只需替换 `rtl/common/` 下的存储原语封装。

### 4.5 与 ISS 对拍用的 commit trace 接口

<!-- FIG: ct-commit-trace.png | 左：RTL ct_core 内的 ct_trace 采样点（D→E1 发射点、各寄存器写口、lsu 访存点、锁/stream/cascade 端口、ct_ctrl 停顿原因）；中：trace 记录流（issue 记录、wb 事件、mem 事件、side-effect 事件，均带发射序号 seq）；右：金模型（aie2-isa-spec/model）按相同发射序列重放，逐事件比较，done 时全状态快照比较；标出外部不确定性（stream 到达时刻、锁等待拍数）由 RTL 侧作为输入喂给模型。 -->

**约束（事实）**：

1. 暴露流水线下，一条指令的“提交”没有单一时刻：结果在各自写回拍才可见，在途期间后续指令读到旧值（SPEC 流水线章）。传统 RVFI 式“每条指令退休时给出最终效果”不能表达这种时序。
2. 金模型已有按拍挂起的写回队列（`model/include/aie2/scalar_pipeline.hpp` 中 `ScalarPipeline`），可以按拍重放；是否已有完整的 ELF 加载与取指 ISS **待确认**。
3. 停顿长度取决于外部（stream 何时到、锁何时释放），模型无法独立预测。

**备选**：

1. **RVFI 式退休 trace**：每包一条记录，含最终写回值。简单，但无法验证暴露延迟（读旧值的行为）。
2. **发射 trace + 写回事件 trace**：每发射一个包记一条 issue 记录；每个写口、每次访存、每个副作用各记一条事件，全部带发射序号 `seq`（只在 `adv=1` 的拍递增）。模型按相同发射序列重放，逐事件比较值和 `seq`。
3. **状态快照**：只在 `done`/halt 时比较全部寄存器和存储。

**推荐：方案 2 为主，方案 3 兜底**。方案 2 能直接验证“第几个包之后才看到新值”，这正是暴露流水线最容易出错的地方；方案 3 用来快速判断整体结果对不对。外部时序（停顿拍数、stream 输入数据、锁等待）由 RTL trace 提供给模型作为输入，模型只验证功能效果。

**接口草案**（`ct_trace`，`ifdef OXD_TRACE`，非架构接口，不综合进 FPGA 正式版本）：

| 记录 | 信号 | 位宽 | 说明 |
|---|---|---:|---|
| 公共 | `ctr_seq` | 64 | 发射序号（冻结拍不增） |
| 公共 | `ctr_cycle` | 64 | 真实时钟拍数（供性能对比） |
| issue | `ctr_iss_valid` / `ctr_iss_pc` / `ctr_iss_len` / `ctr_iss_bits` | 1 / 20 / 5 / 128 | 本拍发射的包；`len` 以字节计 |
| issue | `ctr_iss_flags` | 8 | 延迟槽序号、ZOL 回跳、分支已决议等 |
| 写回 | `ctr_wb_valid[NWP]` / `ctr_wb_rf[NWP]` / `ctr_wb_idx[NWP]` / `ctr_wb_data[NWP]` / `ctr_wb_seq[NWP]` | 每写口 | `rf` 为寄存器堆编号；`seq` 为生产者的发射序号；`data` 宽度按寄存器堆 |
| 写回 | `ctr_wb_conflict` | 1 | 不同写口同拍写同一寄存器（§4.3） |
| 访存 | `ctr_mem_valid[3]` / `ctr_mem_we` / `ctr_mem_addr` / `ctr_mem_wdata` / `ctr_mem_wmask` / `ctr_mem_rdata` | 每通道 | SRAM 实际访问拍记录 |
| 副作用 | `ctr_lock_*`、`ctr_ss_*`、`ctr_ms_*`、`ctr_scd_*`、`ctr_mcd_*`、`ctr_evt` | — | 锁操作结果、流/级联收发字、事件 |
| 状态 | `ctr_stall_cause` | 16 | 本拍停顿原因位图（与 `CORE_STATUS` 对应） |
| 状态 | `ctr_done` / `ctr_err` | 1 / 8 | `done` 生效、错误码（未实现指令、越界访问等） |

- 仿真时由 SV DPI-C 把记录实时送给金模型比较，同时可写文件离线比较。
- 写回数据宽（W 256 bit、CM 1024 bit）只在仿真存在，不占 FPGA 资源。
- 以后上板需要硬件 trace 时，再把其中一部分压缩成 AIE2 风格的 trace 包（[ct-intf.md](ct-intf.md) §7）。

---

## 5. 待确认 / 待实测

1. 停顿期间在途指令的行为（P-06），决定 `STALL_MODE` 默认值是否保留。
2. 112 B 规则违反后果（P-03）、分支与 `ls` 目标对齐（P-05）、`lc = 0`（P-02）。
3. 写口冲突与结构冒险违反后果（P-07）。
4. `done` 后执行包数（P-04）；当前草案为 3 个。
5. store→load 可见距离（P-13），影响 E5/E7/E11 的写入可见点。
6. P 寄存器被 load 写入时占用哪个写口；各寄存器堆读口精确数目（实现前按 SPEC 逐指令统计）。
7. 金模型是否已有完整 ISS（ELF 加载、取指、译码、全槽执行），决定对拍桥接的工作量。
8. AIE2 实际前端深度与是否存在取指气泡（性能对比用，不影响功能）。
