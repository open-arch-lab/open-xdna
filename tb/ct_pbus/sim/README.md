# `ct_pbus` 仿真验证环境

本目录提供 `ct_pbus` 的逐拍参考模型、定向与随机激励、功能覆盖、端口
SVA、可综合替身和植错回归。替换被测文件时只需设置 `RTL=...`，测试平台
不读取被测实现的内部信号。

## 文件

- `ct_pbus_tb.sv` 连接顶层端口并实例化被测 `ct_pbus`。
- `pbus_model.py` 保存七级流水、E5 总线事务和 E7 写回，逐拍比较所有有定义输出。
- `pbus_stimulus.py` 提供定向场景和每种参数分段的 5000 拍随机场景。
- `pbus_coverage.py` 从定向记录登记 67 个带规则名的覆盖点并生成 JSON。
- `ct_pbus_sva.sv` 通过 `bind` 连接端口级行为断言。`+sva=规则名` 可单独启用一条。
- `standin/ct_pbus.sv` 是无植错时的可综合替身，`+fault=N` 选择植错。
- `negative.py` 编译植错库，检查基线、单条 SVA 和全部 34 个植错。

## 运行

```sh
source scripts/env.sh
make sim MODULE=ct_pbus RTL=tb/ct_pbus/sim/standin/ct_pbus.sv SEED=1234 SEEDS=20
make lint MODULE=ct_pbus RTL=tb/ct_pbus/sim/standin/ct_pbus.sv
make check-negative MODULE=ct_pbus RTL=tb/ct_pbus/sim/standin/ct_pbus.sv \
    FORMAL_TB=tb/ct_pbus/sim
```

逐拍比较失败的格式是 `AssertionError: scoreboard <规则名>`。行为断言失败打印
`SVA <规则名>` 并终止，环境断言使用 `SVA ERROR <规则名>` 计数。上电到第一
个复位拍前不比较，复位拍及其下一拍按功能规则比较。`PBUS_WB.data_change`
和 `PBUS_WB.stall_many` 只在 `step=1` 的 E7 目标拍登记，`PIPE_CTL.none`
等空包到达 E5 后才登记，`PBUS_RST.waiting` 只使用当前 E5 包的等待历史。

## 规则对应关系

| 规则 | 检查 |
| --- | --- |
| `PBUS_ENV_ACK` | 激励约束，`a_PBUS_ENV_ACK` |
| `PBUS_START` | 参考模型，`a_PBUS_START` |
| `PBUS_REQ` | 参考模型和请求保持断言 `a_PBUS_REQ` |
| `PBUS_DONE` | 参考模型，`a_PBUS_DONE` |
| `PBUS_STALL` | 参考模型，`a_PBUS_STALL` |
| `PBUS_WB` | 参考模型，`a_PBUS_WB` |
| `PBUS_QUIESCE` | 参考模型，`a_PBUS_QUIESCE` |
| `PBUS_IDLE` | 参考模型，`a_PBUS_IDLE` |
| `PBUS_RST` | 参考模型，`a_PBUS_RST` |
| `PIPE_ISS` | `a_PIPE_ISS` |
| `PIPE_SEQ` | `a_PIPE_SEQ` |
| `PIPE_CTL`、`PIPE_EMPTY` | 参考模型和功能覆盖 |
| `PIPE_OPND_HOLD` | `a_PIPE_OPND_HOLD` |
| `PIPE_NO_SPEC` | `a_PIPE_NO_SPEC` |
| `PIPE_STALL` | `a_PIPE_STALL` |
| `PIPE_IDLE` | `a_PIPE_IDLE` |
| `PIPE_WB`、`PIPE_ONCE` | 参考模型和功能覆盖 |

## 植错对应关系

植错 1、2、19、20 检查启动时序，3--6、15--18、23--27 检查总线请求和
E1 操作数，7--10、22、28、29、34 检查写回，11、12 检查停顿，13、14、33
检查空闲，21 检查应答完成，30、31 检查复位，32 检查软复位。植错 12、21、
30 还分别用 `PIPE_STALL`、`PBUS_DONE`、`PBUS_RST` 单独关闭逐拍比较验证，
其余植错由逐拍比较检出。
