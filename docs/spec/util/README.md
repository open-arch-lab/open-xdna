# 通用部件 spec

本目录存放 `rtl/util/` 下各部件的 spec。它们不含本项目特有的语义，可以在任何模块中例化。各 spec 共同的约定见 [conventions.md](../conventions.md)。

每个模块的行为规则在本目录的 `<模块>.md`，参数、端口和寄存器在 `yaml/<模块>.yaml`，插图在 `fig/<模块>/`。

| 模块 spec | YAML | 状态 | 内容 |
|---|---|---|---|
| [oxd_fifo.md](oxd_fifo.md) | [oxd_fifo.yaml](yaml/oxd_fifo.yaml) | 已冻结 | 两侧握手信号都由寄存器驱动的 FIFO |
| [oxd_rr_arb.md](oxd_rr_arb.md) | [oxd_rr_arb.yaml](yaml/oxd_rr_arb.yaml) | 已冻结 | 轮转仲裁器，由使用方决定何时越过胜者 |
| [oxd_starve.md](oxd_starve.md) | [oxd_starve.yaml](yaml/oxd_starve.yaml) | 已冻结 | 饥饿计数器，给最低优先级的请求方一个等待上限 |
