# `ct_lockq` 仿真验证环境

## 第一批

```sh
MODULE=ct_lockq python -B scripts/testplan.py list 1
PARTS=1 COVER=0 make sim MODULE=ct_lockq RTL=tb/ct_lockq/sim/standin/ct_lockq.sv
make lint MODULE=ct_lockq RTL=tb/ct_lockq/sim/standin/ct_lockq.sv FORMAL_TB=build/none
PARTS=1 make sim MODULE=ct_lockq RTL=tb/ct_lockq/sim/standin/ct_lockq.sv SEEDS=4
PARTS=1 make sim MODULE=ct_lockq RTL=tb/ct_lockq/sim/standin/ct_lockq.sv PARAMS=LOCK_Q_DEPTH=7
```

`ct_lockq_part1_lock.py` 和 `ct_lockq_part1_pipeline.py` 按物理拍列出激励和手工期望。`ct_lockq_part1_cycles.py` 将发射、保持、复位、授权和期望区间转成逐拍检查。`sample` 从实际端口记录比较发射、时序、pending、应答及能检出错误的输出拍。寄存器写回和锁对端的计数是激励模型的状态，从送到 E1 的操作数及锁请求核对这些状态的可见结果。默认种子的定向激励在一次运行中覆盖八种邻居掩码，包括复位后的掩码切换。

## 逐拍采样表

| 输入 | 取值的拍 |
|---|---|
| `clk` | 上升沿结束当拍，更新从下一拍起可见 |
| `rst_n` | 每个物理拍的末尾，同步复位优先 |
| `nbr_i` | 首个复位后，只有上一拍是复位拍时才允许改变 |
| `pipe_i.step` | 每个非复位拍的末尾决定 E1 至 E11 是否一起推进 |
| `pipe_i.iss`、`pipe_i.seq`、`ctl_i` | 发射拍的末尾，标签和 D 级控制字进 E1 |
| `a_i`、`b_i`、`r26_i` | 属于当拍 E1 的包，包离开 E1 的拍用于登记和事件 |
| `st_pend_i` | 队首 release 尚未开始请求时，按当拍 E2 至 E11 的在途位置判断是否可请求 |
| `lk_gnt_i` | 每个物理拍的末尾，可完成当拍正在请求的队首 |
| `quiesce_i` | 每个物理拍的末尾，为 1 则封锁下一拍的请求 |

所有输出在上升沿前比较。无效请求仅比较 `req`。故意违反假设的拍仍比较有定义的输出，随后暂停比较至复位生效。停顿后恢复推进的第一拍仍保持原包的已读操作数。

## 激励

`ct_lockq_stimulus.py` 提供 `Stimulus`、`Packet`、`Lock`、`Store`。在生成器中用 `yield from` 调用，方法的返回值是从 DUT 读取的输出。锁数值用有符号整数表示，包的锁号范围为 0 至 63。

```python
def trace(ports, rng):
    s = Stimulus(ports, rng)
    yield from s.hard_reset()
    yield from s.issue(Packet(Lock(52, val=-1), store=Store(access=5)))
    yield from s.stall_at(1, 3, want={"evt_unavail_o": 0})
    yield from s.until_grant()
    yield from s.beat(want={"stall_o": 0})
```

要逐拍控制时，用 `beat(packet=..., advance=False, want=...)`。`advance` 是推进许可，当前 DUT 或存储停顿仍会挡住推进。`issue` 等到包实际发射才返回，`access` 适用于预计会得到应答的单笔访问。`stall_at` 从最近发射的包到达指定 E 级起停指定拍数。每个方法的 `want` 附在它所说明的拍，字段可用 `("lk_req_o", 3, "val")` 形式。端口上的有符号值以位模式比较，例如 −1 是 127。

用 `hard_reset(neighbors=mask)` 在最后一个复位拍之后换邻居掩码。`LKQ_NBR` 设定仿真开始时的掩码。外部锁维护计数并根据已观测的请求给出下一拍应答。存储按包推进，在访问级接受服务，完成后的下一拍撤销 pending。独立分段调整发射压力和锁服务压力。

## 检查

| 规则 | 检查 |
|---|---|
| `LKQ_ID`、`LKQ_VAL`、`LKQ_COND`、`LKQ_ENQ`、`LKQ_FULL` | 参考模型跟踪 E1 及队列占用 |
| `LKQ_UNAVAIL`、`LKQ_READY`、`LKQ_REQ`、`LKQ_DONE`、`LKQ_GAP`、`LKQ_REQ_VALID` | 比较当拍请求与有效负载 |
| `LKQ_STALL`、`LKQ_EVT`、`LKQ_QUIESCE`、`LKQ_IDLE`、`LKQ_RST`、`LKQ_NO_STALL` | 比较全部有定义的输出 |
| `LKQ_COMB`、`PIPE_STALL_PATH` | 综合后的结构检查 |
| `PIPE_STEP`、`PIPE_CTL`、`PIPE_EMPTY`、`PIPE_ONCE`、`PIPE_NO_SPEC`、`PIPE_IDLE`、`PIPE_RST`、`PIPE_QUIESCE` | 参考模型跟踪包、一次性事务和复位 |
| `PIPE_ISS`、`PIPE_SEQ`、`PIPE_OPND_HOLD`、`PIPE_STALL` | 激励监视器检查可见的端口条件 |
| `LKQ_ENV_GNT`、`LKQ_ENV_NBR`、`PIPE_ENV_STEP`、`PIPE_ENV_OPND`、`PIPE_ENV_QUIESCE` | 每拍在比较输出前检查实际端口 |
| `LKQ_ENV_PEND` | 逐包检查位随级推进，不在空级置位，且同一包的已清除 pending 位不会重新置位 |
| `PIPE_ENV_CTL` | 检查发射拍控制字的编码。按 `DEC_IDLE`、`DEC_LOCK` 和锁指令编码，控制字位宽内没有保留编码，无法构造端口级违规激励 |
