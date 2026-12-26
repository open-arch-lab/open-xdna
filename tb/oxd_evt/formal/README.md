# `oxd_evt` 形式验证环境

本目录包含端口级检查器、SBY 任务表、覆盖点、可综合替身和植错回归。运行前执行 `source scripts/env.sh`。

## 文件和运行

- `checks.sv` 分成 `CFG_TASK`、`EVENT_TASK`、`STATUS_TASK`、`TIMER_TASK`、`REGISTER_TASK` 五个检查模块。
- `covers.sv` 是 `cover` 任务专用的逐项可达性条件。
- `run.sby` 运行五个证明任务和一个覆盖任务。
- `standin/oxd_evt.sv` 是无 `initial` 的可综合替身，寄存器上电状态由形式工具任意选择。植错只在该文件的 `BUG_*` 宏下生效。
- `negative.py` 先验证无错替身，再按断言名筛选每个植错的反例。

```sh
make lint MODULE=oxd_evt RTL=tb/oxd_evt/formal/standin/oxd_evt.sv
make formal MODULE=oxd_evt RTL=tb/oxd_evt/formal/standin/oxd_evt.sv FORMAL_JOBS=3
make check-negative MODULE=oxd_evt SIM_TB=tb/oxd_evt/formal
```

## 证明任务

所有证明任务使用 `abc pdr` 做无界证明，SBY 超时为 120 秒。`cfg` 选择 `CFG_ACK`、`CFG_RDATA`、`CFG_ONCE`。`event` 选择 `EVT_OUT` 和 `EVT_GEN`，参考模型逐拍处理固定事件、普通源和四个软件事件。`status` 用一个 128 位 sticky 参考模型，`EVT_STATUS_RD` 同时检查 sticky 更新后读回值和读操作的时序。`timer` 用独立的参考计数器和 `EVT_TIMER` 检查 `timer_o` 的每拍结果，这同时覆盖 `EVT_TIMER_OUT` 的端口等值要求；模型还检查控制清零和 `reset_event` 清零。`EVT_TIMER_RD` 检查低位读影子和复位后未读低位时的高位读。`register` 检查 `TIMER_CONTROL`、两个比较值寄存器和空隙地址，读回采用受理拍的参考值。

配置口检查器只假设规格第 3 节允许的 `CFG_ENV_HOLD` 和 `CFG_ENV_ADDR`，且假设只在 `rst_n` 为 1 的拍生效。地址比较使用低 12 位，基址由第一次访问确定并保持到复位。`cfg` 任务检查 `CFG_ACK`、`CFG_RDATA`、`CFG_ONCE` 三条带断言的配置口规则，`CFG_RAZ_WI` 作为覆盖情形检查；其他任务只复用握手产生的受理脉冲。

## 覆盖任务

`cover` 使用 `smtbmc --nomem boolector`，深度 8，带同样的配置口环境假设。覆盖条件逐项对应规格第 8 节和固定一拍配置口表，包含事件表六行、普通源同拍多源、四个软件事件和四个保留编号、六种状态读回序列、定时器四行及同拍两种清零、低位前读高位、三个 RW 寄存器全 1/全 0 后读回、空隙地址、状态读时事件置位、清除后下一次读和复位前后访问。低 32 位进位、64 位回绕以及低位为 `0xffffffff` 的读序列依赖规格第 8 节所述仿真专用初值，形式环境不伪造端口初值，`EVT_TIMER` 的无界归纳覆盖完整 64 位加法。

覆盖结果表示条件可达，不代表行为已经证明。行为结论以五个 `abc pdr` 任务为准。
