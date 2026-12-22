# 架构文档

本目录说明 Open-XDNA 做什么、为什么这样做。各模块逐拍的行为规定在 [模块 spec](../spec/README.md) 中。

首次阅读建议从整体架构开始，再读 CT 的两份文档；stream switch 和 DMA 由三种 tile 共用，读 MT、IT 之前先读它们。

| 文件 | 内容 |
|---|---|
| [xdna-overview.md](xdna-overview.md) | XDNA1（8845HS）整体架构：阵列与三类 tile、数据通路、控制通路、软件栈，以及 Open-XDNA 五个模块的对应与简化 |
| [ct-intf.md](ct-intf.md) | Compute Tile 的外部接口：stream、相邻存储、cascade、与 MT 的交互、锁、DMA、配置、事件、时钟复位 |
| [ct-uarch.md](ct-uarch.md) | Compute Tile 微架构：顶层框图、E1–E11 映射、tier1/tier2 计划和五个骨架决策 |
| [ss-uarch.md](ss-uarch.md) | stream switch（`noc_ss`）微架构：端口表、各部件、电路交换与包交换、时序与缓冲、配置寄存器 |
| [dma-uarch.md](dma-uarch.md) | DMA（`dma_engine`）微架构：三种 tile 的参数、通道内部结构、任务执行过程、逐拍时序、寄存器 |
| [mt-uarch.md](mt-uarch.md) | Memory Tile 微架构：16 个 bank 的映射与仲裁、东西邻居的访问、64 把锁、清零与复位、时序和带宽 |
| [it-uarch.md](it-uarch.md) | Interface Tile 微架构：南向端口选择、AXI4 突发与读写适配、配置入口与配置链、复位、中断 |

插图按文档分目录存放在 `fig/<文档名>/`。SVG 是源文件，同名 PNG 由它渲染，文档只引用 PNG。
