# `ct_lockq` 形式验证环境

运行：

```sh
make lint MODULE=ct_lockq RTL=tb/ct_lockq/formal/standin/ct_lockq.sv SIM_TB=build/none
make formal MODULE=ct_lockq
make formal MODULE=ct_lockq RTL=tb/ct_lockq/formal/standin/ct_lockq.sv
make formal MODULE=ct_lockq RTL=tb/ct_lockq/formal/standin/ct_lockq.sv PARAMS=LOCK_Q_DEPTH=7
make points MODULE=ct_lockq SIDE=formal
```

## 文件

- `checks.sv`：只引用端口的参考模型、断言、环境假设和覆盖点。
- `coverage.svh`：只在覆盖任务中展开的端口历史和覆盖点。
- `tasks.py`、`run.sby`：任务表，以及由任务表展开的 SBY 配置。
- `standin/ct_lockq.sv`：按 spec 写的替身，没有 RTL 时用来运行环境。

## 队列时序与有界检查

从第 0 拍普通复位开始，第 1 拍即可发射首包，第 2 拍首包离开 E1，第 3 拍进入 E2。
连续发射且暂不完成队首时，深度 7 的队列最早在第 9 拍满，深度 8 在第 10 拍满。
继续推进，首包第 12 拍在 E11，第 13 拍离开 E11。已在请求的首包可在第 13 拍收到应答。
第 14 拍换队首，请求全为 0。下一条已就绪的请求最早在第 15 拍出现，第 16 拍可收到应答。
SBY 把第 0 拍的采样记作第 1 步，所以这一过程的请求和应答分别在第 16、17 步可见。

| 任务 | 有界深度 | 同深度覆盖任务及情形 |
| --- | ---: | --- |
| `request` | 17 步 | `request_cover` 检查本包、较老包和较年轻包的待写位，E2 到 E11 就绪，队满时越过 E11，以及流水线停顿期间完成存储。越过 E11 后的首次请求最早在第 15 步出现。 |
| `stall` | 17 步 | `stall_cover` 检查四个方向单独停顿、到 E8 当拍和停住后应答，以及老指令挡在 E8 acquire 前面。队满且队首已离开 E11 的停顿最早在第 14 步出现。 |
| `stall_clear` | 17 步 | `stall_clear_cover` 检查到 E8 前已完成、E8 为 release，以及 E8 收到应答后停顿清除的当拍推进。最早分别在第 10、10、11 步出现。 |
| `tag` | 19 步 | `tag_cover` 检查四个标签位分别为 0 和 1 时首拍请求得到应答，以及满队列越过 E11 并完成队首后，下一条请求的标签。后一个情形在第 17 步可见，检查深度取 19。 |

这四项保留原断言，每项检查其深度内满足环境假设的全部轨迹，允许中途复位。
标签任务任意选取队列槽位和标签位，覆盖点逐位验证两种位值可达。更长的历史由仿真检查。

## 规则与证明范围

| 规则 | 任务及证明范围 |
| --- | --- |
| `LKQ_RST`、`PIPE_RST` | `reset` 无界。第一个复位拍仍使用原状态，下一拍检查所有复位输出。对端未复位时，允许复位后出现应答。 |
| `LKQ_EVT`、`LKQ_COND` | 事件和条件跳过的事件输出由 `events` 无界检查。跳过与登记、满、请求及停顿的关系由 `flow`、`full_idle`、`issue` 和 E8 检查共同验证。 |
| `LKQ_QUIESCE`、`PIPE_QUIESCE` | 请求切断及空闲保持由 `quiet` 无界检查。`late` 检查 24 步内迟到应答对 E8 的影响。`done_at_e8` 检查开始软复位同拍收到的有效应答。 |
| `LKQ_IDLE`、`PIPE_IDLE` | `idle_protocol`、`idle_reentry` 无界。`full_idle` 与 `retire` 检查 24 步内的普通排空、条件跳过及最后一条完成。 |
| `LKQ_ENQ`、`LKQ_FULL`、`LKQ_UNAVAIL` | `flow`、`full_idle`、`unavailable` 检查 24 步内的队首方向、队满占位和无邻居跳过。`enqueue_overlap` 检查 17 步内唯一队首先完成、同拍登记的下一条 acquire 按期请求。 |
| `LKQ_READY`、`LKQ_REQ`、`LKQ_GAP` | `request` 检查 release 就绪 17 步。`acquire_start`、`handshake`、`flow` 检查 acquire 启动、请求保持与间隔、操作码各 24 步。首请求标签由 `tag` 检查 19 步，独立 acquire 遇到序号回绕由 `tag_wrap` 检查 23 步。 |
| `LKQ_REQ_VALID` | `payload` 无界检查有效请求的非标签负载保持。`tag_hold` 检查标签保持 24 步。请求为 0 的拍忽略负载。 |
| `LKQ_DONE`、`PIPE_ONCE` | `retire` 检查 24 步内最后一条完成及停顿期间状态不反复。`done_at_e8` 检查 18 步内不推进时，E8 acquire 应答的下一拍清除停顿，包含软复位开始拍。 |
| `LKQ_STALL`、`LKQ_NO_STALL`、`PIPE_STALL`、`PIPE_EMPTY` | `stall`、`stall_clear` 检查 17 步，`empty_stall`、`no_stall` 检查 24 步。应答当拍仍占用 E8，下一拍才解除等待。 |
| `PIPE_STEP`、`PIPE_ISS`、`PIPE_CTL`、`PIPE_NO_SPEC` | `pipe_control`、`issue` 检查 24 步内的空包、未发射控制字、流水线保持和越权请求。 |
| `PIPE_OPND_HOLD` | `issue` 检查 24 步内的 E1 暂停后请求方向。`operand_hold` 检查 19 步内恢复推进所用的寄存器锁号位或 B 操作数位，涵盖登记后等待队首的情形。 |

环境使用 `PIPE_ENV_STEP`、`PIPE_ENV_OPND`、`PIPE_ENV_QUIESCE`、`LKQ_ENV_PEND`、`LKQ_ENV_NBR` 和 `LKQ_ENV_GNT`。
`PIPE_ENV_CTL` 所用控制字均可通过端口编码，无关字段取任意值。复位任务移除应答假设，在 spec 规定有定义的各拍检查输出。
`LKQ_ID`、`LKQ_VAL`、`PIPE_SEQ`、`PIPE_WB`、`PIPE_RBW`、`PIPE_YOUNGEST` 由仿真负责。
`LKQ_COMB` 和 `PIPE_STALL_PATH` 由综合检查。

## 覆盖范围

每种锁操作都覆盖了进入队列，release 的存储等待和 E8 acquire 停顿分别检查。
环境控制字的四个任务按高两位划分，每组枚举低字节的 256 种取值，包含无效字和无关字段。
共有 1167 个覆盖点，其中 1024 个用于控制字，其余 143 个用于协议与激励历史。
长请求和长时间未发射的代表见证各取连续八拍。停顿期间对端反复就绪用同一方向的两次合法应答见证，中间有请求间隔。
E1 是本模块唯一的读操作数级。`pipe_i.iss=0` 的推进拍从本模块端口体现为 E1 收到空包。
覆盖任务包括 E1 到 E11 同时有包时的停顿和复位、12 个连续空包、带事务的软复位以及重新发射。
从第 0 拍复位开始，E8 最早在第 9 拍有包，E1 到 E11 最早在第 12 拍同时有包。
回绕后的发射最早在第 17 拍，首请求第 20 拍，首次应答见证在 SBY 第 22 步。
没有标为不可覆盖的测试点。
