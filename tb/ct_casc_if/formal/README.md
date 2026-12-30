# `ct_casc_if` 形式验证环境

## 运行

默认使用设计 RTL。以下命令使用替身复现证明、覆盖和故障回归。

```sh
make lint MODULE=ct_casc_if RTL=tb/ct_casc_if/formal/standin/ct_casc_if.sv
make formal MODULE=ct_casc_if RTL=tb/ct_casc_if/formal/standin/ct_casc_if.sv
make points MODULE=ct_casc_if SIDE=formal
make check-negative MODULE=ct_casc_if RTL=tb/ct_casc_if/formal/standin/ct_casc_if.sv SIM_TB=tb/ct_casc_if/formal
```

`COVER=0` 只跑证明。可用 `TASKS` 选择任务。组合路径规则 `CASC_COMB` 和 `PIPE_STALL_PATH` 由 `make struct MODULE=ct_casc_if` 检查。

## 规则与检查

首次共同复位后的下一拍开始检查。采样时点见 `checks.sv` 开头。输入握手更新下一拍的接收队列，E1 发送用当拍输入，E5 首拍采样读使能，E7 停顿看拍初的完成状态。方向配置从应答拍生效。

| 任务 | 无界 PDR 检查 |
|---|---|
| `reset_cfg` | 共同复位端口值、tile 复位清空、方向寄存器读回、`CFG_ACK`、`CFG_ONCE`、`CFG_RDATA`、`CFG_RAZ_WI`。移除 `CASC_ENV_DIR`，配置口在该违规后仍检查 |
| `rx_control` | `CASC_RX_SEL`、`CASC_RD_POP`、`CASC_RD_STALL`、`CASC_QUIESCE` 的停取、`CASC_RATE` |
| `pipeline` | `CASC_RD_WB` 的使能与级号、`PIPE_CTL` 的目的寄存器、`PIPE_STEP`、`PIPE_EMPTY`、`PIPE_WB` 的 E7 控制保持、`PIPE_STALL` |
| `tx_control` | `CASC_WR` 的有效信号、`CASC_TX_SEL`、`CASC_WR_STALL`、`CASC_WR_OFF`、`CASC_QUIESCE` 的待发写、`CASC_IDLE`、`CASC_RST` 与 `PIPE_RST`、`PIPE_NO_SPEC`、`PIPE_IDLE`、`PIPE_QUIESCE`、`PIPE_ONCE`、级联输出 `HS_HOLD` 与 `HS_NO_WAIT` |
| `tx_data` | `CASC_WR` 的发送位和 `HS_HOLD` 的数据保持 |
| `rx_format` | `CASC_RD_EN` 禁用时全零，以及 `CASC_RD_WB` 的未使用半字清零 |
| `rx_lane_00` 到 `rx_lane_31` | `CASC_RX_PUSH`、`HS_ORDER`、`PIPE_WB` 的数据保持。每项证明 16 位中任意一位，合计跨越 512 位 |

控制参考模型记录队列项数和包的位置。接收数据模型任选一次握手，记录前面剩余几项、任选一位数据和随后获得这项数据的读。空队列有效入队检验数据捕获，有更老的项时检验顺序。覆盖和故障回归使用同一跟踪方法。输出写的顺序由 E1 包、有效信号、数据和一次性握手的检查共同保证。

`CASC_ENV_RST`、`CASC_ENV_DIR`、`CASC_ENV_READY`、`CFG_ENV_HOLD`、`CFG_ENV_ADDR` 和 `PIPE_ENV_*` 由激励约束。流水线停顿假设使用参考停顿，以免错误的停顿输出自行阻断触发条件。缺邻居由固定拓扑位约束，存在的邻居可任意给出就绪或提供数据，并遵守 `HS_HOLD`。外部驱动的组合独立性由自由输入建模。对不依赖输入载荷保持的性质，证明任务允许未握手的输入载荷变化。

`PIPE_ISS` 和 `PIPE_SEQ` 属于流水线驱动端。`PIPE_OPND_HOLD` 由相应操作数约束和覆盖检查。第 3、4 个包更新使能的覆盖分别观察该包在 E1 执行后、目标读进入 E5 或 E6 时的使能变化。E7 停顿覆盖可观察写回端口保持，目的寄存器读到旧值以及多写口仲裁由寄存器堆验证。

## 覆盖边界与最短拍数

共 88 个清单测试点。80 个有可达的覆盖，8 个标为 `NOT_COVERED`。

| 测试点 | 原因 |
|---|---|
| `PIPE_ISS_1`、`PIPE_ISS_2` | 端口上没有 D 级包存在标志和停顿前的可发射条件 |
| `PIPE_RBW_1`、`PIPE_RBW_2` | 本模块没有寄存器堆读口 |
| `PIPE_YOUNGEST_1` | 其他写回源和寄存器堆仲裁均在接口之外 |
| `CFG_ACK_2`、`CFG_ACK_3` | 无额外等待拍。复位若紧接受理，已有应答出现在第一个复位拍，由 `CFG_ENV_HOLD_2` 和 `CFG_RDATA_3` 覆盖 |
| `CFG_RAZ_WI_1` | 地址范围内唯一对齐地址已实现，寄存器保留位由 `CFG_RAZ_WI_2` 覆盖 |

以下把首次共同复位记为第 0 拍，SBY 的步数为拍数加 1。最早第 1 拍可发射和受理配置，第 2、6、8 拍分别可见 E1、E5、E7。接收复位后需一拍恢复，最早第 2 拍握手。E5 首次取数和连续 16 次收取的末拍分别为第 6 和第 21 拍。完整排空至少到第 13 拍。长时间就绪模式采用 8 拍，随机中断用握手之间实际出现的独立 `valid`、`ready` 间隙作见证。

### 配置访问

| 最短拍数 | 覆盖标签 |
|---|---|
| 1 | `CFG_ENV_ADDR_1`、`CFG_ENV_HOLD_1_WAIT` |
| 2 | `CFG_ACK_1`、`CFG_ENV_HOLD_1_ACK`、`CFG_ENV_HOLD_2`、`CFG_RDATA_2` |
| 3 | `CASC_CFG_2_READ`、`CASC_CFG_2_WRITE`、`CFG_ONCE_1_NEW`、`CFG_ONCE_1_SAME`、`CFG_ONCE_2` |
| 4 | `CASC_CFG_1`、`CFG_RAZ_WI_2`、`CFG_RDATA_1`、`CFG_RDATA_3` |
| 5 | `CFG_ONCE_3` |

### 接收与读

| 最短拍数 | 覆盖标签 |
|---|---|
| 2 | `CASC_RX_PUSH_1_EMPTY`、`CASC_RX_SEL_1_N`、`CASC_RX_SEL_1_W` |
| 3 | `CASC_RX_PUSH_1_HALF` |
| 4 | `CASC_RX_PUSH_1_FULL`、`CASC_RX_SEL_2` |
| 6 | `CASC_RD_EN_1_THIRD`、`CASC_RX_PUSH_2`、`CASC_RX_SEL_3` |
| 7 | `CASC_RD_EN_1_FOURTH`、`CASC_RD_POP_3_E5` |
| 8 | `CASC_RD_POP_1`、`CASC_RD_POP_2_OFF_ON_OFF`、`CASC_RD_POP_2_ON_OFF_ON`、`CASC_RD_POP_3_E6`、`CASC_RD_STALL_1_AT` |
| 8 | `CASC_RD_STALL_1_BEFORE`、`CASC_RD_WB_1_HI`、`CASC_RD_WB_1_LO`、`CASC_RD_WB_1_MOV`、`CASC_RD_WB_2` |
| 9 | `CASC_RD_EN_2`、`CASC_RD_POP_3_E7`、`CASC_RD_STALL_1_AFTER` |
| 21 | `CASC_RATE_1` |

### 发送与链路握手

| 最短拍数 | 覆盖标签 |
|---|---|
| 2 | `CASC_ENV_READY_2_E`、`CASC_ENV_READY_2_S`、`CASC_TX_SEL_1_E`、`CASC_TX_SEL_1_S`、`CASC_WR_1` |
| 2 | `CASC_WR_OFF_1`、`HS_HOLD_1_N_ONE`、`HS_HOLD_1_W_ONE`、`HS_HOLD_2_W` |
| 3 | `HS_HOLD_1_E_ONE`、`HS_HOLD_1_S_ONE`、`HS_HOLD_1_W_MULTI`、`HS_HOLD_2_E`、`HS_HOLD_2_N` |
| 3 | `HS_HOLD_2_S`、`HS_ORDER_1_E`、`HS_ORDER_1_N`、`HS_ORDER_1_S`、`HS_ORDER_1_W` |
| 4 | `CASC_ENV_DIR_1_RX`、`CASC_ENV_DIR_1_TX`、`CASC_ENV_READY_1_HIGH_E`、`CASC_ENV_READY_1_HIGH_S`、`CASC_ENV_READY_1_MIXED_E` |
| 4 | `CASC_WR_2`、`HS_HOLD_1_E_MULTI`、`HS_HOLD_1_N_MULTI`、`HS_HOLD_1_S_MULTI` |
| 5 | `CASC_ENV_READY_1_MIXED_S`、`HS_ORDER_2_E`、`HS_ORDER_2_S` |
| 6 | `HS_ORDER_2_N`、`HS_ORDER_2_W` |
| 8 | `CASC_ENV_READY_1_LOW_E`、`CASC_ENV_READY_1_LOW_S`、`CASC_ENV_READY_2_N`、`CASC_ENV_READY_2_W`、`CASC_WR_STALL_1` |
| 8 | `HS_NO_WAIT_1_E`、`HS_NO_WAIT_1_N`、`HS_NO_WAIT_1_S`、`HS_NO_WAIT_1_W` |
| 9 | `CASC_WR_3` |

### 复位与软复位

| 最短拍数 | 覆盖标签 |
|---|---|
| 1 | `CASC_ENV_RST_2` |
| 2 | `CASC_ENV_RST_1`、`CASC_TILE_RST_1`、`PIPE_QUIESCE_1_E1`、`PIPE_QUIESCE_1_RX_ACCEPT`、`PIPE_QUIESCE_1_TX_NEW` |
| 2 | `PIPE_RST_2` |
| 3 | `CASC_IDLE_2`、`CASC_IDLE_3`、`CASC_QUIESCE_1_WRITE`、`PIPE_QUIESCE_1_E2`、`PIPE_QUIESCE_1_TX_DONE` |
| 3 | `PIPE_QUIESCE_1_TX_WAIT` |
| 4 | `CASC_TILE_RST_2`、`PIPE_QUIESCE_1_E3` |
| 5 | `PIPE_QUIESCE_1_E4` |
| 6 | `PIPE_ENV_QUIESCE_1_FOUR`、`PIPE_QUIESCE_1_E5_WAIT` |
| 7 | `PIPE_ENV_QUIESCE_1_MORE`、`PIPE_QUIESCE_1_E5_DONE`、`PIPE_QUIESCE_1_E6_DONE`、`PIPE_QUIESCE_1_E6_WAIT`、`PIPE_QUIESCE_3_WRITE` |
| 8 | `CASC_QUIESCE_1_READ`、`PIPE_QUIESCE_1_E7_DONE`、`PIPE_QUIESCE_1_E7_WAIT` |
| 10 | `PIPE_QUIESCE_2` |
| 12 | `CASC_RST_1`、`PIPE_RST_1` |
| 13 | `CASC_IDLE_1`、`PIPE_QUIESCE_3_READ` |
| 14 | `CASC_QUIESCE_2` |

### 流水线

| 最短拍数 | 覆盖标签 |
|---|---|
| 1 | `PIPE_ENV_CTL_1_BMH`、`PIPE_ENV_CTL_1_BML`、`PIPE_ENV_CTL_1_BOTH`、`PIPE_ENV_CTL_1_HI`、`PIPE_ENV_CTL_1_LO` |
| 1 | `PIPE_ENV_CTL_1_NONE`、`PIPE_ENV_CTL_1_WRITE`、`PIPE_ENV_CTL_1_X` |
| 2 | `PIPE_ONCE_2_WRITE`、`PIPE_SEQ_3`、`PIPE_STALL_1_WRITE` |
| 3 | `PIPE_CTL_1_DRAIN`、`PIPE_CTL_1_HOLD`、`PIPE_EMPTY_2_READ`、`PIPE_EMPTY_2_WRITE`、`PIPE_ENV_STEP_1_SINGLE` |
| 3 | `PIPE_IDLE_1_WRITE`、`PIPE_OPND_HOLD_1_WRITE`、`PIPE_SEQ_2`、`PIPE_STALL_2_WRITE`、`PIPE_STEP_3` |
| 4 | `PIPE_ENV_OPND_1_SINGLE`、`PIPE_ENV_STEP_1_MULTI`、`PIPE_ENV_STEP_2`、`PIPE_STEP_2` |
| 5 | `PIPE_ENV_OPND_1_MULTI`、`PIPE_ONCE_1_WRITE`、`PIPE_ONCE_3` |
| 6 | `PIPE_ONCE_2_READ` |
| 7 | `PIPE_OPND_HOLD_1_READ` |
| 8 | `PIPE_ENV_OPND_1_E5_SINGLE`、`PIPE_IDLE_1_READ`、`PIPE_NO_SPEC_1_READ`、`PIPE_NO_SPEC_1_WRITE`、`PIPE_STALL_1_READ` |
| 9 | `PIPE_ENV_OPND_1_E5_MULTI`、`PIPE_STALL_2_READ`、`PIPE_WB_1_SINGLE` |
| 10 | `PIPE_ONCE_1_READ`、`PIPE_WB_1_MULTI` |
| 12 | `PIPE_EMPTY_1` |
| 13 | `PIPE_IDLE_2`、`PIPE_STEP_1_SINGLE` |
| 14 | `PIPE_STEP_1_MULTI` |
| 17 | `PIPE_SEQ_1` |

## 故障回归

`negative.py` 把每个植入错误对应到一条要报告的断言。公共运行器先验证干净替身的接收数据断言，然后单独启用每个错误。通过条件是指定断言报错且存在反例波形。40 个错误覆盖 39 个断言标签，core 复位分别测试遗留读和遗留写。数据错误注入在第 0 位所在的证明区间。外部流水线驱动约束、寄存器堆内的读写仲裁及外部邻居行为没有替身内部故障。
