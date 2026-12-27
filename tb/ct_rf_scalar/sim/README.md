# `ct_rf_scalar` 仿真环境

## 文件

- `ct_rf_scalar_tb.sv` 将 packed 测试信号转换为 `ct_rf_scalar` 的类型端口，并导出 SVA 计数器。
- `rfs_model.py` 是逐拍标量寄存器堆参考模型。
- `rfs_stimulus.py` 生成定向、违规和约束随机激励。定向片段覆盖所有寄存器类别、读级、写口、裁决、AGU 写使能和停顿保持情形。
- `rfs_coverage.py` 从端口记录和模型历史计算功能覆盖，随机记录不计入覆盖。
- `test_ct_rf_scalar.py` 运行模型、SVA、环境监视和覆盖汇总。`SCOREBOARD=0` 时只保留断言和环境监视。
- `ct_rf_scalar_sva.sv` 用 `bind` 接入端口历史检查，并支持 `+sva=<规则名>`。
- `standin/ct_rf_scalar.sv` 是可综合替身和动态选择的错误库。
- `negative.py` 编译错误库，逐项运行行为植错，并检查两类环境违规报告。

## 运行

```sh
make lint MODULE=ct_rf_scalar RTL=tb/ct_rf_scalar/sim/standin/ct_rf_scalar.sv
make sim MODULE=ct_rf_scalar SEEDS=20 RTL=tb/ct_rf_scalar/sim/standin/ct_rf_scalar.sv
make check-negative MODULE=ct_rf_scalar SIM_TB=tb/ct_rf_scalar/sim FORMAL_TB=tb/ct_rf_scalar/sim RTL=tb/ct_rf_scalar/sim/standin/ct_rf_scalar.sv
```

断言可以单独选择，例如 `+sva=RFS_CONFLICT`、`+sva=PIPE_OPND_HOLD`、`+sva=PIPE_ENV_STEP` 或 `+sva=RFS_ENV_WR`。行为断言失败输出 `SVA <规则名>` 并终止，环境违规输出 `SVA ERROR <规则名>` 并累计错误，不终止。`SCOREBOARD=0` 关闭逐拍输出比较。

## 规则映射

| 规则 | 检查 | 文件 |
| --- | --- | --- |
| `RFS_RD_E1`、`RFS_RD_E7`、`RFS_RD_OTHER`、`RFS_RD_AGU`、`RFS_RD_PAIR`、`RFS_FIXED`、`RFS_EXT` | 逐拍模型、定向读回和覆盖点 | `rfs_model.py`、`rfs_stimulus.py`、`rfs_coverage.py` |
| `RFS_WR`、`RFS_GROUP`、`RFS_CROSS`、`RFS_AGU_WR` | 逐拍模型和定向读回 | `rfs_model.py`、`rfs_stimulus.py` |
| `RFS_CONFLICT` | 推进且定义拍的双向判据，停顿拍独立检查。判据覆盖组内不同级裁决和组间同目的不同级裁决 | `ct_rf_scalar_sva.sv` |
| `RFS_RST` | 复位后 79 个寄存器读回 | `rfs_model.py`、`rfs_stimulus.py` |
| `RFS_ENV_WR` | 每个有效标量写口的合法级号监视 | `ct_rf_scalar_sva.sv` |
| `RFS_COMB` | 输出组合路径由 lint 和结构检查判断 | 构建入口 |
| `PIPE_STEP`、`PIPE_WB`、`PIPE_RBW`、`PIPE_EMPTY`、`PIPE_RST` | 逐拍模型和定向流水线片段 | `rfs_model.py`、`rfs_stimulus.py` |
| `PIPE_OPND_HOLD` | 上一拍非推进且非复位时，固定字段和有效 E1/E7 依赖字段保持 | `ct_rf_scalar_sva.sv` |
| `PIPE_ENV_STEP` | `iss` 时检查 `step` 和 `seq` | `ct_rf_scalar_sva.sv` |
| `PIPE_CTL`、`PIPE_ENV_CTL`、`PIPE_ENV_OPND`、`PIPE_ENV_QUIESCE` | 本模块没有额外控制字、操作数或 quiesce 端口，适用部分由现有模型和激励约束覆盖 | `rfs_model.py`、`rfs_stimulus.py` |

未实现停顿输出、对外事务或 `quiesce_i`，因此 `PIPE_STALL`、`PIPE_STALL_PATH`、`PIPE_IDLE`、`PIPE_ONCE`、`PIPE_NO_SPEC` 和 `PIPE_QUIESCE` 不适用于本模块。

## 植错映射

| 编号 | 植错 | 预期检查 |
| ---: | --- | --- |
| 1 | 标量写口和 AGU 写口同目的时漏报跨口冲突 | `RFS_CONFLICT` |
| 2 | 不同组的同目的写入漏报跨组冲突 | `RFS_CONFLICT` |
| 3 | 停顿拍错误地报告写冲突 | `RFS_CONFLICT` |
| 4 | 0、1 号口同级写不同 `r`，且另有冲突时漏报真正冲突 | `RFS_CONFLICT` |
| 5 | 有效 E1 包停顿时改变 `op_o` | `PIPE_OPND_HOLD` |

同级同一寄存器的写入属于 spec 未定义情形，SVA 在该拍跳过 `RFS_CONFLICT`。环境违规当拍跳过 `RFS_CONFLICT`，下一拍起至下一个复位拍含复位拍均停止行为比较。替身在未定义写入后改变内部值，保证误比较时能够暴露问题。

## 环境假设

- 有效写口的 `stg` 必须落在该写口规定的写回级。`we=0` 的级号、目的和数据不受限制。
- `iss=1` 必须同时满足 `step=1`，并且 `seq` 从复位后的零开始逐次递增。违规监视只计数，不终止仿真。
- 复位拍的输入字段保持随机，环境监视不把复位随机字段当作违规报告。复位后从下一拍恢复定义状态。
- 停顿拍写口和 AGU 写口可以变化，状态保持。读地址依赖字段只在对应流水级有包时比较。

## 未完成项

本检出没有真实 `rtl/ct/ct_rf_scalar.sv`，所有结果均来自 `standin/ct_rf_scalar.sv`，未执行真实 RTL。参数化配置和形式环境由集成检出复核。
