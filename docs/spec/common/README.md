# 共用模块 spec

本目录存放 `rtl/common/` 下各模块的 spec。它们由几种 tile 共用，并且带有本项目的语义。各 spec 共同的约定见 [conventions.md](../conventions.md)，共用的类型在 [common.yaml](../common.yaml) 中定义。

| 模块 | 文件 | 状态 | 内容 |
|---|---|---|---|
| `oxd_sram` | [oxd_sram.md](oxd_sram.md)、[oxd_sram.yaml](oxd_sram.yaml) | 草案 | 单端口 SRAM 宏的封装 |
| `oxd_evt` | [oxd_evt.md](oxd_evt.md)、[oxd_evt.yaml](oxd_evt.yaml) | 草案 | 事件状态、64 位定时器和软件事件 |
| `oxd_perf` | [oxd_perf.md](oxd_perf.md)、[oxd_perf.yaml](oxd_perf.yaml) | 草案 | 按事件启停的性能计数器 |
