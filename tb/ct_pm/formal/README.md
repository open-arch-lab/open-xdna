# `ct_pm` 形式验证

## 文件和边界

- `checks.sv` 定义控制端口断言、规则对应的覆盖点和清零历史跟踪器。检查器只观察端口、输入和自己的历史状态，不读取 DUT 内部信号，也不引用 `BUG_` 或 `FAULT` 标记。
- `run.sby` 在 `[tasks]` 中显式提供名为 `default` 的任务和名为 `prove_all` 的任务（后者同时加入默认组），两者都证明全部控制断言；它还提供按规则分组的 `prove_*` 任务和独立的 `cover_*` 任务。所有无界证明使用 ABC PDR。
- `standin/ct_pm.sv` 只用于本地检查器回归和负测。它不能替代真实 RTL 的集成证明。
- `negative.py` 通过公共 fault runner 验证 clean stand-in 和每个控制故障能被目标规则检出。内容字节追踪属于仿真边界，不在这个控制断言任务中伪造。

## 命令

在验证仓库根目录执行以下命令，工具路径由 `source scripts/env.sh` 设置。

```sh
source scripts/env.sh

# 默认无界证明，等价于 run.sby 的 default 任务
make MODULE=ct_pm TASKS=default formal

# 显式运行所有断言
make MODULE=ct_pm TASKS=prove_all formal

# 真实 RTL 集成时使用默认 RTL 参数
make MODULE=ct_pm TASKS=default formal

# 本地替身回归
make MODULE=ct_pm RTL=tb/ct_pm/formal/standin/ct_pm.sv TASKS=default formal

# 覆盖任务逐项运行
for task in cover_grant cover_rdy cover_starve cover_fetch cover_cfg_wr \
  cover_cfg_rd cover_zero cover_zero_middle cover_zero_last cover_zero_end \
  cover_zero_reg cover_zero_wait cover_cfg_once cover_cfg_rdata cover_rst \
  cover_rst_mid; do
  make MODULE=ct_pm RTL=tb/ct_pm/formal/standin/ct_pm.sv TASKS="$task" formal
done

OUT=build/ct_pm_negative python3 -B tb/ct_pm/formal/negative.py
make MODULE=ct_pm RTL=tb/ct_pm/formal/standin/ct_pm.sv lint
git diff --check
```

`default` 和 `prove_all` 都选择全部 `t:$check`，证明性质保持无界。按规则的 `prove_*` 任务只用于定位或单组复核，不会从默认入口中删去其他断言。覆盖任务使用独立 `mode cover`，不能把 cover 结果当作证明。

## 证明规则映射

| 任务 | 断言规则 |
| --- | --- |
| `prove_grant` | `PM_GRANT`、`PM_RDY`、`PM_RDY_EQUIV` |
| `prove_starve` | `PM_STARVE_*`、`PM_FETCH_LOSS` |
| `prove_fetch` | `PM_FETCH`、`PM_FETCH_DATA` |
| `prove_cfg_wr` | `PM_CFG_WR` |
| `prove_cfg_rd` | `PM_CFG_RD` |
| `prove_cfg_zero_reg` | `PM_ZERO_REG` |
| `prove_cfg_ack` | `CFG_ACK` |
| `prove_cfg_rdata` | `CFG_RDATA` |
| `prove_cfg_raz` | `CFG_RAZ_WI*` |
| `prove_zero` | `PM_ZERO`、`PM_ZERO_WAIT`、`CFG_ONCE`、`PM_ZERO_AUX_*` |
| `prove_bound` | `PM_CFG_BOUND*` |
| `prove_rst` | `PM_RST*` |

本地替身的 `default` 和 `prove_all` 结果均为 PASS，当前 `abc pdr` 外部命令耗时分别为 23.25 秒和 20.31 秒，未增加环境假设、未降低证明深度或改变断言表达式。prove 任务超时设为 900 秒，真实 RTL 既有 286 秒记录低于新时限三分之一 300 秒。真实 RTL 集成的既有记录显示 default、独立覆盖任务均 PASS，覆盖清零中间行、末行和结束边界分别约 48、180、195 秒。

## 覆盖任务和结果

每个任务都应在日志中出现 `DONE (PASS, rc=0)`，且不能出现 `Unreached cover statement`。既有覆盖回归结果如下。

| 任务 | 观察的覆盖规则 | 结果 |
| --- | --- | --- |
| `cover_grant` | `PM_GRANT_COVER_FETCH`、`PM_GRANT_COVER_CFG` | PASS |
| `cover_rdy` | `PM_RDY_COVER_NORMAL`、`PM_RDY_COVER_FIRST`、强制占用 | PASS |
| `cover_starve` | 上限前和强制占用的 `PM_STARVE` | PASS |
| `cover_fetch` | `PM_FETCH_COVER_RETURN` | PASS |
| `cover_cfg_wr` | `PM_CFG_WR_COVER_ACK` | PASS |
| `cover_cfg_rd` | `PM_CFG_RD_COVER_ACK` | PASS |
| `cover_zero` | `PM_ZERO_COVER_START`，第 0 行 | PASS |
| `cover_zero_middle` | `PM_ZERO_COVER_MIDDLE`，中间行 | PASS |
| `cover_zero_last` | `PM_ZERO_AUX_COVER_LAST`，最后一行 | PASS |
| `cover_zero_end` | `PM_ZERO_AUX_COVER_END`，清零结束 | PASS |
| `cover_zero_reg` | `PM_ZERO_REG_COVER_READ`、`PM_ZERO_REG_COVER_WRITE` | PASS |
| `cover_zero_wait` | `PM_ZERO_WAIT_COVER` | PASS |
| `cover_cfg_once` | `CFG_ONCE_COVER` | PASS |
| `cover_cfg_rdata` | `CFG_RDATA_COVER` | PASS |
| `cover_rst` | `PM_RST_COVER` | PASS |
| `cover_rst_mid` | `PM_RST_MID_COVER_FETCH`、`PM_RST_MID_COVER_CFG` | PASS |

清零覆盖从端口的全字节零写和地址逐拍递增重建历史，覆盖开始、中间行、最后一行和结束边界。reset-mid 覆盖从活动取指或配置访问进入复位，观察端口应答中止和取指返回语义。

## 复位采样

复位为同步低有效。`PM_RDY` 在 `rst_n=1` 时按参考状态检查，复位释放后的第一拍使用历史状态保持未就绪。复位中持续检查 `sram_ce_o=0`，并按上一拍历史检查取指返回有效和数据，以及尚未应答的配置访问不产生应答。复位采样不把下一拍的 `rst_n` 作为 `pm_rdy_o` 的组合输入。

## 集成事实

真实 RTL 仿真记录中，`SEEDS=100` 全部通过，功能覆盖为 36/36，产生 148748 个输出，DUT 行覆盖为 44/45，翻转覆盖为 1202/1236。形式证明和覆盖使用端口规则，仿真负责端到端字内容追踪，两者边界保持分离。
