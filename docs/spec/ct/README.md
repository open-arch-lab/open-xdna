# Compute Tile 模块 spec

本目录存放 `rtl/ct/` 下各模块的 spec。模块划分和相互连线见 [CT 微架构 §1](../../arch/ct-uarch.md#1-顶层框图与模块划分)，各 spec 共同的约定见 [conventions.md](../conventions.md)。DMA 和 stream switch 的模块在 [dma/](../dma/README.md) 和 [noc/](../noc/README.md) 中。

## 共用文件

| 文件 | 状态 | 内容 |
|---|---|---|
| [pipeline.md](pipeline.md) | 草案 | core 内各单元共同遵守的流水线约定：级、推进、停顿、写回 |
| [trace.md](trace.md) | 草案 | 仿真用的执行记录：格式和取样位置 |
| [types.yaml](types.yaml) | 草案 | 本目录各模块共用的类型，生成 `rtl/ct/ct_pkg.sv` |

## 集成模块

| 模块 | 文件 | 状态 | 内容 |
|---|---|---|---|
| `ct_tile` | [ct_tile.md](ct_tile.md)、[ct_tile.yaml](ct_tile.yaml) | 草案 | Compute Tile 的顶层：六个模块的连线和对外端口 |
| `ct_core` | [ct_core.md](ct_core.md)、[ct_core.yaml](ct_core.yaml) | 草案 | 处理器核的顶层 |
| `ct_mem` | [ct_mem.md](ct_mem.md)、[ct_mem.yaml](ct_mem.yaml) | 草案 | 存储模块的顶层：数据存储、锁和 DMA |

## 取指和控制

| 模块 | 文件 | 状态 | 内容 |
|---|---|---|---|
| `ct_ifetch` | [ct_ifetch.md](ct_ifetch.md)、[ct_ifetch.yaml](ct_ifetch.yaml) | 草案 | 取指：地址产生、指令缓冲、零开销循环的回跳 |
| `ct_align` | [ct_align.md](ct_align.md)、[ct_align.yaml](ct_align.yaml) | 草案 | 指令包对齐：从 32 字节窗口中取出一个包并展开成各个槽 |
| `ct_pm` | [ct_pm.md](ct_pm.md)、[ct_pm.yaml](ct_pm.yaml) | 草案 | 程序存储：取指口、配置口和清零 |
| `ct_decode` | [ct_decode.md](ct_decode.md)、[ct_decode.yaml](ct_decode.yaml) | 草案 | 指令译码：产生各单元的控制字和资源占用 |
| `ct_ctrl` | [ct_ctrl.md](ct_ctrl.md)、[ct_ctrl.yaml](ct_ctrl.yaml) | 草案 | 流水线控制：发射、停顿、转移、循环、启动和停止 |
| `ct_csr` | [ct_csr.md](ct_csr.md)、[ct_csr.yaml](ct_csr.yaml) | 草案 | 控制寄存器和状态寄存器 |

## 寄存器堆和标量运算

| 模块 | 文件 | 状态 | 内容 |
|---|---|---|---|
| `ct_rf_scalar` | [ct_rf_scalar.md](ct_rf_scalar.md)、[ct_rf_scalar.yaml](ct_rf_scalar.yaml) | 草案 | 标量寄存器堆：读口、写口和旁路 |
| `ct_alu` | [ct_alu.md](ct_alu.md)、[ct_alu.yaml](ct_alu.yaml) | 草案 | 标量运算、比较和逐位除法 |
| `ct_mov` | [ct_mov.md](ct_mov.md)、[ct_mov.yaml](ct_mov.yaml) | 草案 | 标量搬运和常数 |
| `ct_agu` | [ct_agu.md](ct_agu.md)、[ct_agu.yaml](ct_agu.yaml) | 草案 | 地址生成和指针更新 |

## 向量运算

| 模块 | 文件 | 状态 | 内容 |
|---|---|---|---|
| `ct_rf_vec` | [ct_rf_vec.md](ct_rf_vec.md)、[ct_rf_vec.yaml](ct_rf_vec.yaml) | 草案 | 向量、累加器和掩码寄存器堆 |
| `ct_vmac` | [ct_vmac.md](ct_vmac.md)、[ct_vmac.yaml](ct_vmac.yaml) | 草案 | `vec` 槽的矩阵乘加 |
| `ct_vmv` | [ct_vmv.md](ct_vmv.md)、[ct_vmv.yaml](ct_vmv.yaml) | 草案 | `mv` 槽的移位、重排、比较和选择 |
| `ct_vcvt` | [ct_vcvt.md](ct_vcvt.md)、[ct_vcvt.yaml](ct_vcvt.yaml) | 草案 | 加载和存储附带的格式转换 |

## 访存和对外接口

| 模块 | 文件 | 状态 | 内容 |
|---|---|---|---|
| `ct_lsu` | [ct_lsu.md](ct_lsu.md)、[ct_lsu.yaml](ct_lsu.yaml) | 草案 | 访存单元：加载、存储、对齐和冲突处理 |
| `ct_lockq` | [ct_lockq.md](ct_lockq.md)、[ct_lockq.yaml](ct_lockq.yaml) | 草案 | 锁事务队列：acquire 和 release 的发出与等待 |
| `ct_pbus` | [ct_pbus.md](ct_pbus.md)、[ct_pbus.yaml](ct_pbus.yaml) | 草案 | 处理器总线访问 |
| `ct_stream_if` | [ct_stream_if.md](ct_stream_if.md)、[ct_stream_if.yaml](ct_stream_if.yaml) | 草案 | 核侧流接口 |
| `ct_casc_if` | [ct_casc_if.md](ct_casc_if.md)、[ct_casc_if.yaml](ct_casc_if.yaml) | 草案 | cascade 接口 |

## 存储模块和 tile 级部件

| 模块 | 文件 | 状态 | 内容 |
|---|---|---|---|
| `ct_dm_arb` | [ct_dm_arb.md](ct_dm_arb.md)、[ct_dm_arb.yaml](ct_dm_arb.yaml) | 草案 | 数据存储的仲裁：17 个请求方、8 个 bank |
| `ct_lock` | [ct_lock.md](ct_lock.md)、[ct_lock.yaml](ct_lock.yaml) | 已冻结 | 16 把信号量锁：请求仲裁、应答、寄存器访问 |
| `ct_cfg` | [ct_cfg.md](ct_cfg.md)、[ct_cfg.yaml](ct_cfg.yaml) | 草案 | 配置访问的来源仲裁和地址译码 |
| `ct_evt` | [ct_evt.md](ct_evt.md)、[ct_evt.yaml](ct_evt.yaml) | 草案 | 事件、性能计数器、定时器和中断 |
