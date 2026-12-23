# stream switch 模块 spec

本目录存放 `rtl/noc/` 下各模块的 spec，由各种 tile 共用。模块划分见 [stream switch 微架构](../../arch/ss-uarch.md)，各 spec 共同的约定见 [conventions.md](../conventions.md)，本目录共用的类型在 [types.yaml](types.yaml) 中定义。

| 模块 | 文件 | 状态 | 内容 |
|---|---|---|---|
| `noc_ss` | [noc_ss.md](noc_ss.md)、[noc_ss.yaml](noc_ss.yaml) | 草案 | stream switch 的顶层：实例、端口编号和连线 |
| `ss_slave_port` | [ss_slave_port.md](ss_slave_port.md)、[ss_slave_port.yaml](ss_slave_port.yaml) | 草案 | 入口：输入缓冲、包头匹配、丢弃没有去处的包 |
| `ss_arb` | [ss_arb.md](ss_arb.md)、[ss_arb.yaml](ss_arb.yaml) | 草案 | 按包轮转的仲裁器 |
| `ss_join` | [ss_join.md](ss_join.md)、[ss_join.yaml](ss_join.yaml) | 草案 | 判断一个字的全部接收方是否都就绪 |
| `ss_master_port` | [ss_master_port.md](ss_master_port.md)、[ss_master_port.yaml](ss_master_port.yaml) | 草案 | 出口：选择来源、丢掉包头、输出缓冲 |
| `ss_cfg` | [ss_cfg.md](ss_cfg.md)、[ss_cfg.yaml](ss_cfg.yaml) | 草案 | 端口、匹配槽和事件选择器的配置寄存器 |
| `ss_evt` | [ss_evt.md](ss_evt.md)、[ss_evt.yaml](ss_evt.yaml) | 草案 | 端口的空闲、传输、停顿、包尾事件 |
| `noc_ctrl_pkt` | [noc_ctrl_pkt.md](noc_ctrl_pkt.md)、[noc_ctrl_pkt.yaml](noc_ctrl_pkt.yaml) | 草案 | 控制包处理器，以及响应包和令牌包的出口 |
