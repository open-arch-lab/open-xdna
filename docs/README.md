# Open-XDNA 文档

| 目录 | 内容 | 什么时候读 |
|---|---|---|
| [arch/](arch/README.md) | 架构文档：整体结构、CT 外部接口和各模块的微架构 | 想了解 Open-XDNA 做什么、为什么这样设计 |
| [spec/](spec/README.md) | 模块 spec：每个 RTL 模块的端口、逐拍行为和验证要求，以及 spec 模板 | 编写或验证某个 RTL 模块 |
| [proposals/](proposals/README.md) | 工作方式提案：RTL 设计与验证的流程 | 参与开发之前 |

每个目录的 README 列出该目录下的全部文档。新增、改名或删除文档时，同步修改所在目录的 README；`make docs-check` 检查索引是否完整、链接是否有效。
