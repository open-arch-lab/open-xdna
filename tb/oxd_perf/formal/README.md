# `oxd_perf` 形式验证环境

## 文件和运行方式

- `checks.sv` 只引用端口及其历史值。`PERF_PORT_TASK` 检查配置口，`PERF_COUNTER_TASK` 检查选定计数器，`PERF_COVER_TASK` 只放覆盖点。
- `run.sby` 生成 `port`、`cnt0` 至 `cnt3` 和两个覆盖任务 `cover0`、`cover{NUM_CNT-1}`。`standin/oxd_perf.sv` 是可综合替身，`negative.py` 运行植错回归。
- 常用命令如下。

```sh
make lint MODULE=oxd_perf RTL=tb/oxd_perf/formal/standin/oxd_perf.sv
make formal MODULE=oxd_perf RTL=tb/oxd_perf/formal/standin/oxd_perf.sv PARAMS="NUM_CNT=4 NUM_EVT=128 SEL_W=7"
make check-negative MODULE=oxd_perf SIM_TB=tb/oxd_perf/formal
```

## 规则和证明任务

| 规则 | 断言或检查 | 任务和方法 | 覆盖情形 |
|---|---|---|---|
| `PERF_ENV_EVT0` | `PERF_ENV_EVT0` | `port`，环境假设 | 启动、停止、清零分别选择事件 0 |
| `PERF_RUN` | `PERF_RUN` | `cnt0` 至 `cnt3`，`abc pdr` 无界 | 表中各行、启停同拍、运行中改写选择 |
| `PERF_INC` | `PERF_INC` | `cnt0` 至 `cnt3`，`abc pdr` 无界 | 连续、单拍和不同事件 |
| `PERF_COUNT` | `PERF_COUNT` | `cnt0` 至 `cnt3`，`abc pdr` 无界 | 表中各行、写清零加一同拍、回绕 |
| `PERF_MATCH` | `PERF_MATCH` | `cnt0` 至 `cnt3`，`abc pdr` 无界 | 加一相等、回绕相等、写入相等、清零相等 |
| `PERF_REG` | `PERF_REG` | `cnt0` 至 `cnt3`，`abc pdr` 无界 | 每个寄存器写全 1 后读回，`NUM_CNT=2` 的计数器 2、3 |
| `CFG_ACK` | `cfg_port.sv` | `port`，`abc pdr` 无界 | 固定一拍、等待应答和复位等待 |
| `CFG_ONCE` | `cfg_port.sv` | `port`，`abc pdr` 无界 | 应答后相同访问、新访问、下一拍复位和空闲 |
| `CFG_RDATA` | `cfg_port.sv` | `port`，`abc pdr` 无界 | 非零读值、写应答和复位应答 |
| `CFG_RAZ_WI` | `CFG_RAZ_WI` | `port`，`abc pdr` 无界 | 未实现地址、未实现计数器和保留位 |
| `CFG_ENV_HOLD` | `cfg_port.sv` | `port`，环境假设 | 等待应答、应答拍和复位释放 |
| `CFG_ENV_ADDR` | `cfg_port.sv` | `port`，环境假设 | 地址范围首尾地址 |
| `PERF_SPAN` | 由 `PERF_RUN`、`PERF_INC` 推出 | 无单独断言 | 仿真环境覆盖 b-a 为 1、2、100 |
| `PERF_NO_LOOP` | 结构检查 | `make struct` | `match_o` 由寄存器驱动，禁止组合环 |

覆盖任务使用 `smtbmc boolector`，深度 40。最后日志中 `NUM_CNT=2` 的 `cover0`、`cover1` 分别到达 64、36 个覆盖点，`NUM_CNT=4` 的 `cover0`、`cover3` 分别到达 59、37 个覆盖点，四个任务最深均为第 6 拍。
