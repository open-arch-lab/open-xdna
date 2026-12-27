# `ct_pbus` 形式验证环境

## 文件与运行

- `checks.sv` 只用端口和历史建立 E1 到 E7 的参考模型，通过 `bind` 接入 DUT。
- `run.sby` 定义 `prove` 和按规则拆分的覆盖任务，前者使用 `abc pdr`，后者使用 `smtbmc`。
- `standin/ct_pbus.sv` 是无初值可综合替身，植错只由宏启用。
- `negative.py` 使用公共 `faults.py`，先证明无错替身，再逐个运行植错。

```sh
make lint MODULE=ct_pbus RTL=tb/ct_pbus/formal/standin/ct_pbus.sv
make formal MODULE=ct_pbus RTL=tb/ct_pbus/formal/standin/ct_pbus.sv
make check-negative MODULE=ct_pbus RTL=tb/ct_pbus/formal/standin/ct_pbus.sv SIM_TB=tb/ct_pbus/formal
```

## 环境与证明

`PIPE_ENV_STEP` 保证推进拍没有参考停顿且 `iss` 必须伴随 `step`。`PIPE_ENV_CTL` 约束 `ld`、`st` 不同时为 1。`PIPE_ENV_OPND` 在上一拍停顿时保持 E1 操作数。`PIPE_ENV_QUIESCE` 在正常拍约束软复位请求保持到至少四个复位拍，并在计数完成后允许退出。`PBUS_ENV_ACK` 只约束应答发生时当前和上一拍均有参考请求，不假设一定应答。

`prove` 是无界 PDR。`PBUS_START` 比较请求时序，`PBUS_REQ` 比较读写方向、地址和写数据，`PBUS_REQ_STABLE` 检查访问期间端口保持，`PBUS_DONE` 检查应答后的 E5 不再访问，`PBUS_STALL` 和 `PBUS_IDLE` 比较停顿与空闲，`PBUS_WB` 检查 E7 读写回，`PBUS_QUIESCE` 检查软复位期间请求保持或禁止新请求，`PBUS_RST` 检查复位拍输出。

## 覆盖

括号内容为覆盖点数量、推算的最少拍数范围、日志的最深到达拍数。所有点均到达且没有 `Unreached cover statement`。

- `cover_env_ack`（2，9，16）覆盖第二拍应答和第八拍以后应答。
- `cover_start`（3，8 到 13，13）覆盖使能已开、等待使能后开始和连续两个访问。
- `cover_req`（6，8，8）覆盖读、写、地址低位非零、第 19 位为一，以及读写两种 E1 操作数已改变。
- `cover_done`（2，9 到 12，12）覆盖完成后 E5 继续停顿和使能变低仍完成。
- `cover_stall`（2，7 到 8，8）覆盖访问期间停顿和等待使能停顿。
- `cover_wb`（1，14，14）覆盖写回前停顿两拍以上且总线数据已变化。
- `cover_quiesce`（6，7 到 10，10）覆盖等待、请求和应答时进入软复位及三种情形最终空闲。
- `cover_idle`（2，4 到 10，10）覆盖正常排空和软复位期间仍有未完成访问。
- `cover_rst`（8，3 到 12，12）覆盖 E1 到 E7 各级访问复位及请求期间复位。
- `cover_pipe_step`（3，9 到 11，11）覆盖七级包的一拍停顿、多拍停顿和推进。
- `cover_pipe_ctl`（1，7，7）覆盖推进空包时 D 级有效控制字无副作用。
- `cover_pipe_quiesce`（4）覆盖四拍复位（预测 9，日志 9）、五拍复位（预测 10，日志 10）、复位后延迟退出（预测 11，日志 12）和退出后重新完成访问（预测 16，日志 18）。
