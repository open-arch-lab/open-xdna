# open-xdna 文档索引

## `arch/`：架构文档

- [xdna-overview.md](arch/xdna-overview.md)：XDNA1（8845HS）整体架构——阵列与三类 tile、数据通路、控制通路、软件栈，以及 Open-XDNA 五模块映射与简化。
- [ct-intf.md](arch/ct-intf.md)：Compute Tile 的外部接口规范（stream、相邻存储、cascade、MT 交互、锁、DMA、配置、事件、时钟复位），含信号级定义、行为规定和实现取舍。
- [ct-uarch.md](arch/ct-uarch.md)：Compute Tile 微架构——顶层框图、E1–E11 映射、tier1/tier2 计划和五个骨架决策。
- [ss-uarch.md](arch/ss-uarch.md)：stream switch（`noc_ss`）微架构——术语与 CT/MT/IT 端口表、逐模块的硬件微架构（slave 口、选择网络、仲裁器、master 口、FIFO、配置与事件）、电路与包交换的数据流、时序与缓冲、配置寄存器、六个骨架决策和验证方法。
- [dma-uarch.md](arch/dma-uarch.md)：DMA（`dma_engine`）微架构——CT/MT/IT 参数表、通道内部结构（BD 存储、任务队列、状态机、地址生成与切段、行槽、锁、令牌）、任务执行过程与出错处理、逐拍时序、寄存器、七个骨架决策和验证方法。
- [mt-uarch.md](arch/mt-uarch.md)：Memory Tile 微架构——16 个 bank 的映射与仲裁、通道的存储口、东西邻居的存储和锁访问、64 把锁、清零与复位、本地与跨列的时序和带宽、六个骨架决策和验证方法。
- [it-uarch.md](arch/it-uarch.md)：Interface Tile 微架构——南向端口选择、AXI4 突发的合并与读写适配、配置入口与配置链、列复位与模块复位、中断、时序和带宽、七个骨架决策和验证方法。

插图按文档分子目录存放在 `arch/fig/<文档名>/`：SVG 是源文件，同名 PNG 由 SVG 渲染，文档只引用 PNG。绘图规范与配色见各图图例。

## `proposals/`：工作方式提案

- [rtl-design-verification-flow.md](proposals/rtl-design-verification-flow.md)：RTL 设计与验证工作流提案——文档分层（架构文档、模块 spec、机器可读的单一来源）、设计与验证的分工和分歧处理、四级验证、单个模块的开发流程，以及试点模块 `ct_lock`。
