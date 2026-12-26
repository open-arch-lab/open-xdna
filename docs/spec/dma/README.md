# DMA 引擎模块 spec

本目录存放 `rtl/dma/` 下各模块的 spec，由各种 tile 共用，本版的位宽和通道数按 Compute Tile 给出。模块划分见 [DMA 微架构](../../arch/dma-uarch.md)，各 spec 共同的约定见 [conventions.md](../conventions.md)，本目录共用的类型在 [types.yaml](yaml/types.yaml) 中定义。

每个模块的行为规则在本目录的 `<模块>.md`，参数、端口和寄存器在 `yaml/<模块>.yaml`，插图在 `fig/<模块>/`。

| 模块 spec | YAML | 状态 | 内容 |
|---|---|---|---|
| [dma_engine.md](dma_engine.md) | [dma_engine.yaml](yaml/dma_engine.yaml) | 已冻结 | DMA 的顶层：实例、通道编号和连线 |
| [dma_bd_store.md](dma_bd_store.md) | [dma_bd_store.yaml](yaml/dma_bd_store.yaml) | 已冻结 | BD 寄存器、装载仲裁、迭代计数和起始地址 |
| [dma_chan_ctrl.md](dma_chan_ctrl.md) | [dma_chan_ctrl.yaml](yaml/dma_chan_ctrl.yaml) | 已冻结 | 通道状态机、在途记录、锁请求、中止和软复位 |
| [dma_agen.md](dma_agen.md) | [dma_agen.yaml](yaml/dma_agen.yaml) | 已冻结 | 地址生成和切段 |
| [dma_s2mm_dp.md](dma_s2mm_dp.md) | [dma_s2mm_dp.yaml](yaml/dma_s2mm_dp.yaml) | 已冻结 | S2MM 的行槽和写请求 |
| [dma_mm2s_dp.md](dma_mm2s_dp.md) | [dma_mm2s_dp.yaml](yaml/dma_mm2s_dp.yaml) | 已冻结 | MM2S 的行槽、读请求、包头和 TLAST |
| [dma_token.md](dma_token.md) | [dma_token.yaml](yaml/dma_token.yaml) | 已冻结 | 任务完成令牌 |
| [dma_cfg.md](dma_cfg.md) | [dma_cfg.yaml](yaml/dma_cfg.yaml) | 已冻结 | 通道寄存器、状态和错误标志 |
