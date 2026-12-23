# 模块 spec

| 文件或目录 | 内容 |
|---|---|
| [conventions.md](conventions.md) | 所有模块 spec 的共同约定：文件组织、参数、规则名、拍的定义、复位、握手、模块配置口、检查方式 |
| [template.md](template.md) | 模块 spec 的模板和写作要求 |
| [yaml/common.yaml](yaml/common.yaml) | 各模块共用的类型，生成 `rtl/common/oxd_pkg.sv` |
| [ct/](ct/README.md) | Compute Tile 的各个模块 |
| [dma/](dma/README.md) | DMA 引擎的各个模块 |
| [noc/](noc/README.md) | stream switch 和控制包处理器的各个模块 |
| [common/](common/README.md) | 各种 tile 共用的模块：SRAM 封装、事件、性能计数器 |
| [util/](util/README.md) | 通用部件：FIFO、轮转仲裁器、饥饿计数器 |

各大模块的目录按同样的方式存放文件，由该目录的 README 逐个列出模块：

| 路径 | 内容 |
|---|---|
| `<目录>/<模块>.md` | 模块 spec：行为规则、时序和验证对应表 |
| `<目录>/yaml/<模块>.yaml` | 该模块的参数、端口和寄存器，供脚本生成表格和 RTL 的 package |
| `<目录>/yaml/types.yaml` | 该目录各模块共用的类型，`ct/`、`dma/`、`noc/` 中有 |
| `<目录>/fig/<模块>/` | 该模块的插图 |
