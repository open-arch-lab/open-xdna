# 共用模块 spec

本目录存放 `rtl/common/` 下各模块的 spec。它们由几种 tile 共用，并且带有本项目的语义。各 spec 共同的约定见 [conventions.md](../conventions.md)，共用的类型在 [common.yaml](../yaml/common.yaml) 中定义。

每个模块的行为规则在本目录的 `<模块>.md`，参数、端口和寄存器在 `yaml/<模块>.yaml`，插图在 `fig/<模块>/`。

| 模块 spec | YAML | 状态 | 内容 |
|---|---|---|---|
| [oxd_sram.md](oxd_sram.md) | [oxd_sram.yaml](yaml/oxd_sram.yaml) | 已冻结 | 单端口 SRAM 宏的封装 |
| [oxd_evt.md](oxd_evt.md) | [oxd_evt.yaml](yaml/oxd_evt.yaml) | 已冻结 | 事件状态、64 位定时器和软件事件 |
| [oxd_perf.md](oxd_perf.md) | [oxd_perf.yaml](yaml/oxd_perf.yaml) | 已冻结 | 按事件启停的性能计数器 |
