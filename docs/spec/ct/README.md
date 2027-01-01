# Compute Tile 模块 spec

本目录存放 `rtl/ct/` 下各模块的 spec。模块划分和相互连线见 [CT 微架构 §1](../../arch/ct-uarch.md#1-顶层框图与模块划分)，各 spec 共同的约定见 [conventions.md](../conventions.md)。DMA 和 stream switch 的模块在 [dma/](../dma/README.md) 和 [noc/](../noc/README.md) 中。

每个模块的行为规则在本目录的 `<模块>.md`，参数、端口和寄存器在 `yaml/<模块>.yaml`，插图在 `fig/<模块>/`。

## 共用文件

| 文件 | 状态 | 内容 |
|---|---|---|
| [pipeline.md](pipeline.md) | 已冻结 | core 内各单元共同遵守的流水线约定：级、推进、停顿、写回 |
| [trace.md](trace.md) | 已冻结 | 仿真用的执行记录：格式和取样位置 |
| [types.yaml](yaml/types.yaml) | 已冻结 | 本目录各模块共用的类型，生成 `rtl/ct/ct_pkg.sv` |

## 集成模块

| 模块 spec | YAML | 状态 | 内容 |
|---|---|---|---|
| [ct_tile.md](ct_tile.md) | [ct_tile.yaml](yaml/ct_tile.yaml) | 已冻结 | Compute Tile 的顶层：六个模块的连线和对外端口 |
| [ct_core.md](ct_core.md) | [ct_core.yaml](yaml/ct_core.yaml) | 已冻结 | 处理器核的顶层 |
| [ct_mem.md](ct_mem.md) | [ct_mem.yaml](yaml/ct_mem.yaml) | 已冻结 | 存储模块的顶层：数据存储、锁和 DMA |

## 取指和控制

| 模块 spec | YAML | 状态 | 内容 |
|---|---|---|---|
| [ct_ifetch.md](ct_ifetch.md) | [ct_ifetch.yaml](yaml/ct_ifetch.yaml) | 已冻结 | 取指：地址产生、指令缓冲、零开销循环的回跳 |
| [ct_align.md](ct_align.md) | [ct_align.yaml](yaml/ct_align.yaml) | 已冻结 | 指令包对齐：从 32 字节窗口中取出一个包并展开成各个槽 |
| [ct_pm.md](ct_pm.md) | [ct_pm.yaml](yaml/ct_pm.yaml) | 已冻结 | 程序存储：取指口、配置口和清零 |
| [ct_decode.md](ct_decode.md) | [ct_decode.yaml](yaml/ct_decode.yaml) | 已冻结 | 指令译码：产生各单元的控制字和资源占用 |
| [ct_ctrl.md](ct_ctrl.md) | [ct_ctrl.yaml](yaml/ct_ctrl.yaml) | 已冻结 | 流水线控制：发射、停顿、转移、循环、启动和停止 |
| [ct_csr.md](ct_csr.md) | [ct_csr.yaml](yaml/ct_csr.yaml) | 已冻结 | 控制寄存器和状态寄存器 |

## 寄存器堆和标量运算

| 模块 spec | YAML | 状态 | 内容 |
|---|---|---|---|
| [ct_rf_scalar.md](ct_rf_scalar.md) | [ct_rf_scalar.yaml](yaml/ct_rf_scalar.yaml) | 已冻结 | 标量寄存器堆：读口、写口和旁路 |
| [ct_alu.md](ct_alu.md) | [ct_alu.yaml](yaml/ct_alu.yaml) | 已冻结 | 标量运算、比较和逐位除法 |
| [ct_mov.md](ct_mov.md) | [ct_mov.yaml](yaml/ct_mov.yaml) | 已冻结 | 标量搬运和常数 |
| [ct_agu.md](ct_agu.md) | [ct_agu.yaml](yaml/ct_agu.yaml) | 已冻结 | 地址生成和指针更新 |

## 向量运算

| 模块 spec | YAML | 状态 | 内容 |
|---|---|---|---|
| [ct_rf_vec.md](ct_rf_vec.md) | [ct_rf_vec.yaml](yaml/ct_rf_vec.yaml) | 已冻结 | 向量、累加器和掩码寄存器堆 |
| [ct_vmac.md](ct_vmac.md) | [ct_vmac.yaml](yaml/ct_vmac.yaml) | 已冻结 | `vec` 槽的矩阵乘加和累加器运算 |
| [ct_vmv.md](ct_vmv.md) | [ct_vmv.yaml](yaml/ct_vmv.yaml) | 已冻结 | `mv` 槽的向量运算：逐元素运算、比较、重排和精度转换 |
| [ct_vcvt.md](ct_vcvt.md) | [ct_vcvt.yaml](yaml/ct_vcvt.yaml) | 已冻结 | `lda`、`st` 槽的格式转换 |
| [ct_dcmp.md](ct_dcmp.md) | [ct_dcmp.yaml](yaml/ct_dcmp.yaml) | 已冻结 | `ldb` 槽的解包，以及压缩、稀疏加载的解压 |
| [ct_srs.md](ct_srs.md) | [ct_srs.yaml](yaml/ct_srs.yaml) | 已冻结 | 降精度运算，由 `ct_vmv` 和 `ct_vcvt` 例化 |
| [ct_ups.md](ct_ups.md) | [ct_ups.yaml](yaml/ct_ups.yaml) | 已冻结 | 升精度运算，由 `ct_vmv` 和 `ct_vcvt` 例化 |

## 访存和对外接口

| 模块 spec | YAML | 状态 | 内容 |
|---|---|---|---|
| [ct_lsu.md](ct_lsu.md) | [ct_lsu.yaml](yaml/ct_lsu.yaml) | 已冻结 | 访存单元：加载、存储、对齐和冲突处理 |
| [ct_lockq.md](ct_lockq.md) | [ct_lockq.yaml](yaml/ct_lockq.yaml) | 已冻结 | 锁事务队列：acquire 和 release 的发出与等待 |
| [ct_pbus.md](ct_pbus.md) | [ct_pbus.yaml](yaml/ct_pbus.yaml) | 已冻结 | 处理器总线访问 |
| [ct_stream_if.md](ct_stream_if.md) | [ct_stream_if.yaml](yaml/ct_stream_if.yaml) | 已冻结 | 核侧流接口 |
| [ct_casc_if.md](ct_casc_if.md) | [ct_casc_if.yaml](yaml/ct_casc_if.yaml) | 已冻结 | cascade 接口 |

## 存储模块和 tile 级部件

| 模块 spec | YAML | 状态 | 内容 |
|---|---|---|---|
| [ct_dm_arb.md](ct_dm_arb.md) | [ct_dm_arb.yaml](yaml/ct_dm_arb.yaml) | 已冻结 | 数据存储的仲裁：17 个请求方、8 个 bank |
| [ct_lock.md](ct_lock.md) | [ct_lock.yaml](yaml/ct_lock.yaml) | 已冻结 | 16 把信号量锁：请求仲裁、应答、寄存器访问 |
| [ct_cfg.md](ct_cfg.md) | [ct_cfg.yaml](yaml/ct_cfg.yaml) | 已冻结 | 配置访问的来源仲裁和地址译码 |
| [ct_evt.md](ct_evt.md) | [ct_evt.yaml](yaml/ct_evt.yaml) | 已冻结 | 事件、性能计数器、定时器和中断 |
