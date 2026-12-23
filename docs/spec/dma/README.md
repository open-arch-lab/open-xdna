# DMA 引擎模块 spec

本目录存放 `rtl/dma/` 下各模块的 spec，由各种 tile 共用，本版的位宽和通道数按 Compute Tile 给出。模块划分见 [DMA 微架构](../../arch/dma-uarch.md)，各 spec 共同的约定见 [conventions.md](../conventions.md)，本目录共用的类型在 [types.yaml](types.yaml) 中定义。

| 模块 | 文件 | 状态 | 内容 |
|---|---|---|---|
| `dma_engine` | [dma_engine.md](dma_engine.md)、[dma_engine.yaml](dma_engine.yaml) | 草案 | DMA 的顶层：实例、通道编号和连线 |
| `dma_bd_store` | [dma_bd_store.md](dma_bd_store.md)、[dma_bd_store.yaml](dma_bd_store.yaml) | 草案 | BD 寄存器、装载仲裁、迭代计数和起始地址 |
| `dma_chan_ctrl` | [dma_chan_ctrl.md](dma_chan_ctrl.md)、[dma_chan_ctrl.yaml](dma_chan_ctrl.yaml) | 草案 | 通道状态机、在途记录、锁请求、中止和软复位 |
| `dma_agen` | [dma_agen.md](dma_agen.md)、[dma_agen.yaml](dma_agen.yaml) | 草案 | 地址生成和切段 |
| `dma_s2mm_dp` | [dma_s2mm_dp.md](dma_s2mm_dp.md)、[dma_s2mm_dp.yaml](dma_s2mm_dp.yaml) | 草案 | S2MM 的行槽和写请求 |
| `dma_mm2s_dp` | [dma_mm2s_dp.md](dma_mm2s_dp.md)、[dma_mm2s_dp.yaml](dma_mm2s_dp.yaml) | 草案 | MM2S 的行槽、读请求、包头和 TLAST |
| `dma_token` | [dma_token.md](dma_token.md)、[dma_token.yaml](dma_token.yaml) | 草案 | 任务完成令牌 |
| `dma_cfg` | [dma_cfg.md](dma_cfg.md)、[dma_cfg.yaml](dma_cfg.yaml) | 草案 | 通道寄存器、状态和错误标志 |
