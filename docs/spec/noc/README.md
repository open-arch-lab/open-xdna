# stream switch 模块 spec

本目录存放 `rtl/noc/` 下各模块的 spec，由各种 tile 共用。模块划分见 [stream switch 微架构](../../arch/ss-uarch.md)，各 spec 共同的约定见 [conventions.md](../conventions.md)，本目录共用的类型在 [types.yaml](yaml/types.yaml) 中定义。

每个模块的行为规则在本目录的 `<模块>.md`，参数、端口和寄存器在 `yaml/<模块>.yaml`，插图在 `fig/<模块>/`。

| 模块 spec | YAML | 状态 | 内容 |
|---|---|---|---|
| [noc_ss.md](noc_ss.md) | [noc_ss.yaml](yaml/noc_ss.yaml) | 已冻结 | stream switch 的顶层：实例、端口编号和连线 |
| [ss_slave_port.md](ss_slave_port.md) | [ss_slave_port.yaml](yaml/ss_slave_port.yaml) | 已冻结 | 入口：输入缓冲、包头匹配、丢弃没有去处的包 |
| [ss_arb.md](ss_arb.md) | [ss_arb.yaml](yaml/ss_arb.yaml) | 已冻结 | 按包轮转的仲裁器 |
| [ss_join.md](ss_join.md) | [ss_join.yaml](yaml/ss_join.yaml) | 已冻结 | 判断一个字的全部接收方是否都就绪 |
| [ss_master_port.md](ss_master_port.md) | [ss_master_port.yaml](yaml/ss_master_port.yaml) | 已冻结 | 出口：选择来源、丢掉包头、输出缓冲 |
| [ss_cfg.md](ss_cfg.md) | [ss_cfg.yaml](yaml/ss_cfg.yaml) | 已冻结 | 端口、匹配槽和事件选择器的配置寄存器 |
| [ss_evt.md](ss_evt.md) | [ss_evt.yaml](yaml/ss_evt.yaml) | 已冻结 | 端口的空闲、传输、停顿、包尾事件 |
| [noc_ctrl_pkt.md](noc_ctrl_pkt.md) | [noc_ctrl_pkt.yaml](yaml/noc_ctrl_pkt.yaml) | 已冻结 | 控制包处理器，以及响应包和令牌包的出口 |
