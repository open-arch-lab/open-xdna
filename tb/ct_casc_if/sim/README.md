# `ct_casc_if` 仿真验证环境

使用冻结的 `ct_casc_if` 规范、流水线约定和模块共同约定。每拍先驱动输入并比较可定义的输出，再在上升沿采样断言和更新模型。定向轨迹负责功能覆盖，随机轨迹每个种子至少 8192 拍，接收、读发射、读使能和发送端就绪的概率采用不同的分段周期。

```sh
make lint MODULE=ct_casc_if RTL=tb/ct_casc_if/sim/standin/ct_casc_if.sv
make sim MODULE=ct_casc_if RTL=tb/ct_casc_if/sim/standin/ct_casc_if.sv SEEDS=20
make check-negative MODULE=ct_casc_if RTL=tb/ct_casc_if/sim/standin/ct_casc_if.sv FORMAL_TB=tb/ct_casc_if/sim
```

接真实设计时使用 `make sim MODULE=ct_casc_if SEEDS=20`。结果目录为 `build/ct_casc_if`，逐拍比较或断言失败时可查看 `failure.json`，覆盖命中数见 `functional.json`。单个异常种子可通过 `SEED=<种子>` 重跑。

## 采样与未定义值

| 输入 | 取值时间 |
| --- | --- |
| `pipe_i`、`scd_i`、`mcd_i` | 拍末推进，发射时采集 D 级控制字和序号 |
| `data_i`、`mcd_en_i`、发送端 `ready` | 当前 E1 拍决定发送和停顿，拍末握手完成 |
| `scd_en_i` | 进入 E5 后首拍采样，E5 至 E7 按发射顺序使用拍初已有的数据 |
| 接收端 `valid` 和数据 | 选中端握手拍末入队 |
| `cfg_*` | 受理拍末采样，下一拍应答并给出读结果或新方向 |
| `quiesce_i`、两个复位 | 同步采样，下一拍生效 |

发送口仅在 `valid` 为 1 时比较数据。写回仅在 `we` 为 1 时比较目的寄存器、旁路位和写回级，读停顿时继续比较这些字段。违反环境假设的当拍按组合依赖屏蔽受影响的字段。违反 `CASC_ENV_DIR` 后，从下一拍至 tile 复位拍只比较配置口。其他违规在同一窗口内屏蔽全部输出。tile 复位的下一拍恢复。

上电后的第一个复位拍独立检查两个复位是否同时拉低。同步复位已运行的单元时，仍比较复位当拍有定义的输出，包括这拍到达的配置应答。cascade 口和配置口的输入假设以 `tile_rst_n` 为准，流水线输入假设以 `rst_n` 为准。软复位等待监视器继续检查 `quiesce_i` 的保持和复位拍数。

## 规则与检查

| 规则 | 检查 |
| --- | --- |
| `CASC_ENV_READY`、`HS_NO_WAIT` 输入侧 | 对测试平台的就绪／有效源固定其供给、分别求两种对端值下的结果，检查是否相同。违规轨迹把真实依赖接到 DUT 端口 |
| `CASC_ENV_RST`、`CASC_ENV_DIR` | 监视上电首个复位拍和以后的两个复位关系，以及方向写受理时被换掉的输入和 E1 未完成写 |
| `CASC_RX_SEL`、`CASC_RX_PUSH` | 逐拍比较 FIFO 方向、容量和入队顺序。满缓冲的取数拍还保持反压 |
| `CASC_RD_EN`、`CASC_RD_POP`、`CASC_RD_STALL`、`CASC_RD_WB` | 比较 E5 采样、最老读优先、E7 停顿与写回格式，并实际读回保留数据 |
| `CASC_WR`、`CASC_WR_STALL`、`CASC_WR_OFF` | 比较 E1 输出、反压、握手后抑制重复以及关闭使能后的丢弃 |
| `CASC_TX_SEL`、`CASC_RATE` | 从配置历史重建方向。以输入历史计算流水线请求和 FIFO 字数，检查连续读取的读停顿和缓冲中恰有一项时同拍取数与补充所需的 `ready`，包括 E7 等待读取的停顿拍 |
| `CASC_CFG`、`CFG_ONCE`、`CFG_RAZ_WI` | 逐拍比较应答、方向生效和保留位，写后经配置口读回 |
| `CASC_QUIESCE`、`CASC_IDLE`、`CASC_RST`、`CASC_TILE_RST` | 比较软复位入口、待发写的收尾、空闲以及两个复位域。用后续传输检查接收 FIFO 和方向 |
| `PIPE_STEP`、`PIPE_CTL`、`PIPE_EMPTY`、`PIPE_ONCE`、`PIPE_RST`、`PIPE_QUIESCE` | 模型比较推进、空包和停顿时的外部行为。覆盖停顿后恢复和复位后重新发射 |
| `PIPE_ISS`、`PIPE_SEQ`、`PIPE_NO_SPEC` | 断言用推进与发射历史定位 E1 和 E7，检查只由已发射包产生的可见行为。序号允许性由发射序号计数器检查，另检验回绕到零时写仍可发出 |
| `PIPE_OPND_HOLD`、`PIPE_STALL`、`PIPE_IDLE` | 比较 E1 停顿前的操作数，以输入历史检查两个停顿和空闲的完整条件 |
| `PIPE_ENV_STEP`、`PIPE_ENV_CTL`、`PIPE_ENV_OPND`、`PIPE_ENV_QUIESCE` | 分别监视推进与序号、合法译码控制字、停顿期间操作数、软复位开始前的空闲和等待期内的复位长度。等待期间覆盖读未取数、读取数后未写回、写未获接收三种忙时 tile 复位，均在复位释放首拍发射新包 |
| `HS_HOLD`、`HS_NO_WAIT`、`HS_ORDER` | 分别监视上下游握手保持、发送方独立拉高有效及字序，双向验证长短反压 |
| `CFG_ENV_HOLD`、`CFG_ENV_ADDR`、`CFG_ACK`、`CFG_RDATA` | 用配置请求历史检查地址、保持、恰好一拍应答、读结果及其余拍清零 |
| `CASC_COMB`、`PIPE_STALL_PATH` | 规范指定静态时序检查 |

覆盖条件由端口轨迹计算。控制寄存器写入距离用已发射包的 E1 推进沿和随后可见的 `scd_en_i` 更新重建。缺邻居用相应输入恒零和使能操作持续停顿作为端口证据。替身的故障库按规则单独注入。每条行为断言都有关闭逐拍比较、单独启用该断言的负向用例。

## 排除项

| 测试点 | 原因 |
| --- | --- |
| `PIPE_ISS_1` | D 级包有效位在译码和发射控制接口上 |
| `PIPE_WB_1` | 本模块只有写回意图口，旧寄存器值由外部向量寄存器堆读出。E7 写回意图在停顿期间的保持另有覆盖 |
| `PIPE_RBW_1`、`PIPE_RBW_2` | 寄存器读先于写的结果需要观察向量寄存器堆 |
| `PIPE_YOUNGEST_1` | 本模块只有 E7 的一个向量写回口 |
| `CFG_ACK_2`、`CFG_ACK_3` | 受理与固定下一拍的应答之间没有额外等待拍。复位与应答同拍在配置保持和读数据测试点中覆盖 |
| `CFG_RAZ_WI_1` | 配置窗口只含一个对齐字，并已实现。寄存器保留位另有定向读写 |
