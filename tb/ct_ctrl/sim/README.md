# `ct_ctrl` 仿真验证环境

```sh
make lint MODULE=ct_ctrl RTL=tb/ct_ctrl/sim/standin/ct_ctrl.sv
make sim MODULE=ct_ctrl RTL=tb/ct_ctrl/sim/standin/ct_ctrl.sv SEEDS=20
make check-negative MODULE=ct_ctrl RTL=tb/ct_ctrl/sim/standin/ct_ctrl.sv FORMAL_TB=tb/ct_ctrl/sim
```

检查实际设计时，去掉 `RTL` 参数。每个种子运行定向程序、6000 拍随机激励及逐条违规序列。定向与随机序列共用取指、执行级、配置和事务驱动。取指使用实际命令与发射信号更新地址、延迟槽、循环计数和 link。程序字节、包长及译码相互对应，E1 数据在包离开该级前保持。PM 等待和五路事务用端口级时序模型产生，分别保留独立调度历史。

## 检查

| 规则 | 检查 |
| --- | --- |
| `CTRL_ENV_FETCH` | SVA 检查复位、D 级保持和冲刷。Python 检查程序字节、取指地址、link、延迟槽以及相关拍数。 |
| `CTRL_ENV_DEC` | SVA 检查包长、保持和 ALU 模板的系统字段。Python 按所用的 ISA 指令模板核对完整控制字。 |
| `CTRL_ENV_OPND` | SVA 检查空 E1 的循环写和冻结时的操作数。Python 用执行级历史核对写口与地址来源。 |
| `CTRL_ENV_STALL` | 对照外部事件调度和处理器总线事务监视停顿。调度在采样本拍 DUT 输出之前产生。 |
| `CTRL_ENV_IDLE` | SVA 检查 QUIESCE 期间空闲位保持。Python 按已发射的事务、访问级别和完成拍核对五个空闲位。 |
| `CFG_ENV_HOLD`、`CFG_ENV_ADDR` | 应答前保持请求及数据，地址落在模块范围且对齐，复位拍按共同约定处理。 |
| `CTRL_RUN`、`CTRL_RST_OUT`、`CTRL_BUBBLE`、`CTRL_CMD_IDLE` | SVA 从输入历史推导有效窗口，检查运行、复位、气泡及无命令拍。 |
| `CTRL_EVT_RUN`、`CTRL_STALL_OUT`、`CTRL_EN_OUT`、`CTRL_CORE_RST` | SVA 从运行条件、停顿、配置写和复位历史推导端口值。 |
| `CFG_ACK`、`CFG_RDATA` | SVA 从配置请求和响应时序检查应答脉冲及读数据有效拍。 |
| `CTRL_PHASE`、`CTRL_SOFT_RST`、`CTRL_START`、`CTRL_PAUSE`、`CTRL_RST` | 逐拍模型检查各状态转移，定向检查复位后启动、软复位重启及暂停恢复。 |
| `CTRL_ISS`、`CTRL_STEP`、`CTRL_SEQ` | 逐拍比较发射、推进和序号。 |
| `CTRL_BR_COND`、`CTRL_BR_TARGET`、`CTRL_JUMP`、`CTRL_LINK`、`CTRL_LINK_HOLD` | 逐拍模型检查条件、来源、命令与链接回写，后续包观测重定向效果。 |
| `CTRL_ZOL_WR`、`CTRL_ZOL_DEC`、`CTRL_ZOL_REFETCH` | 逐拍比较循环寄存器和取指命令，覆盖延迟槽、末包、排空与相邻写入。 |
| `CTRL_DONE`、`CTRL_ERR`、`CTRL_DRAIN`、`CTRL_HALT` | 逐拍检查尾包、排空推进和停机，定向激励组合停顿、暂停、外部事务与软复位。 |
| `CTRL_LONG_WAIT`、`CTRL_EVT_STALL`、`CTRL_EVT_PKT` | 逐拍比较等待与事件位，观察架构边界及包冻结后的事件。 |
| `CTRL_CFG_LAT`、`CTRL_CFG_VAL`、`CFG_ONCE`、`CFG_RAZ_WI` | 比较受理拍值、应答拍写效果，以及未实现地址和未分配位的行为。 |
| `CTRL_COMB` | 静态检查规则，属于综合与时序检查。 |

有意违规前，其他约束照常监视。违规拍仍比较有定义的输出；按 §7 屏蔽后续拍直到复位拍，复位下一拍恢复比较。无意违规立即报告规则名。

## 覆盖与故障

`ct_ctrl_coverage.py` 从实际端口采样恢复推进、配置、分支、写入和停机历史。点名以验证表编号开头。每次仿真的 `functional.json` 记录覆盖次数和断言前提命中次数，`random_activity.json` 记录随机段的行为前提。

`CFG_ACK_2` 适用于有额外等待拍的配置口，`CTRL_CFG_LAT` 固定在受理下一拍应答。子情形中，`CT_BR_ALWAYS` 恒成立，不能构造不成立；`movx` 和 `mova` 在循环寄存器中只能写 `lc`，`ls` 和 `le` 由第三写口写。最早的 link 与倒数第二个延迟槽进入 D 同拍，也就是非排空的 `jl` 最早到 E4 的拍。提前可用按 E4 实际推进观察，另分别检查 E4 入级当拍可用和等待后可用。

`negative.py` 对每条逐拍行为规则选择一个植入错误。断言类故障关闭参考模型比较，只启用指定断言。其余故障用常规检查捕获。替身默认运行正常行为，普通定向与随机程序与故障编号无关。
