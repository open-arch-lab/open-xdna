# open-xdna 文档索引

## `arch/`：架构文档

- [xdna-overview.md](arch/xdna-overview.md)：XDNA1（8845HS）整体架构——阵列与三类 tile、数据通路、控制通路、软件栈，以及 Open-XDNA 五模块映射与简化。
- [ct-intf.md](arch/ct-intf.md)：Compute Tile 的外部接口规范（stream、相邻存储、cascade、MT 交互、锁、DMA、配置、事件、时钟复位），含信号级定义、行为规定和实现取舍。
- [ct-uarch.md](arch/ct-uarch.md)：Compute Tile 微架构——顶层框图、E1–E11 映射、tier1/tier2 计划和五个骨架决策。
- [ss-uarch.md](arch/ss-uarch.md)：stream switch（`noc_ss`）微架构——术语与 CT/MT/IT 端口表、逐模块的硬件微架构（slave 口、选择网络、仲裁器、master 口、FIFO、配置与事件）、电路与包交换的数据流、时序与缓冲、配置寄存器、六个骨架决策和验证方法。

插图按文档分子目录存放在 `arch/fig/<文档名>/`：SVG 是源文件，同名 PNG 由 SVG 渲染，文档只引用 PNG。绘图规范与配色见各图图例。

## `proposals/`：工作方式提案

- [rtl-design-verification-flow.md](proposals/rtl-design-verification-flow.md)：RTL 设计与验证工作流提案——文档分层（架构文档、模块 spec、机器可读的单一来源）、设计与验证的分工和分歧处理、四级验证、单个模块的开发流程，以及试点模块 `ct_lock`。
