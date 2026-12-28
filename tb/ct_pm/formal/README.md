# `ct_pm` 形式验证

## 文件

- `checks.sv` 定义端口级控制断言、覆盖点和清零历史参考。检查器只读取端口、输入和自己的历史状态。
- `run.sby` 定义无界 prove、分组 prove 和独立 cover 任务。
- `standin/ct_pm.sv` 提供本地形式 lint 和控制负测的替身顶层。
- `negative.py` 运行控制故障检出回归。
- `tb/lib/formal/reset_history.sv` 提供同步低有效复位历史。

## 规则与参考状态

检查规则包括 `PM_GRANT`、`PM_RDY`、`PM_STARVE`、`PM_FETCH`、`PM_CFG_WR`、`PM_CFG_RD`、`PM_ZERO`、`PM_ZERO_REG`、`PM_ZERO_WAIT`、`PM_RST`、`PM_RST_MID`、`CFG_ONCE`、`CFG_RDATA`、`CFG_ACK`、`CFG_RAZ_WI` 和配置边界规则。清零参考状态从端口字节写入和地址推进重建，覆盖开始、中间行、最后一行和结束边界。复位历史用于同步低有效采样，复位期间检查 SRAM 片选、取指返回和未应答配置访问。

`PM_RDY` 在 `rst_n=1` 时比较正常状态、复位释放第一拍和强制占用状态。复位中不把 `rst_n` 直接接入 `pm_rdy_o` 的组合比较，`PM_RST_MID` 检查复位时 `sram_ce_o=0`、前一拍取指返回语义和配置应答中止。

## 任务与引擎

`run.sby` 的默认组由以下一行定义：

```text
prove_all cover_grant cover_rdy cover_starve cover_fetch cover_cfg_wr cover_cfg_rd cover_zero cover_zero_middle cover_zero_last cover_zero_end cover_zero_reg cover_zero_wait cover_cfg_once cover_cfg_rdata cover_rst cover_rst_mid : default
```

默认组包含 `prove_all` 和全部 `cover_*`，不包含任何 `prove_*` 细分任务。`prove_all`、`prove_grant`、`prove_starve`、`prove_fetch`、`prove_cfg_wr`、`prove_cfg_rd`、`prove_cfg_zero_reg`、`prove_cfg_ack`、`prove_cfg_rdata`、`prove_cfg_raz`、`prove_zero`、`prove_bound`、`prove_rst` 均可单独指定，使用 ABC PDR 无界证明，timeout 为 1500 秒。cover 任务使用独立 cover 模式和 Boolector，普通 cover timeout 为 300 秒，清零中间行、最后一行和结束边界任务 timeout 为 600 秒。

## 可复现命令

在验证仓库根目录执行：

```sh
source scripts/env.sh

# 默认组：prove_all 加全部 cover_*，不设置 TASKS
make MODULE=ct_pm formal

# 只运行全部断言的无界证明
make MODULE=ct_pm TASKS=prove_all formal

# 单独运行规则分组证明
make MODULE=ct_pm TASKS=prove_fetch formal
make MODULE=ct_pm TASKS=prove_cfg_wr formal

# 查看任务和默认组
sby --dumptasks tb/ct_pm/formal/run.sby
sby --dumpdefaults tb/ct_pm/formal/run.sby

# 本地替身形式 lint
make MODULE=ct_pm RTL=tb/ct_pm/formal/standin/ct_pm.sv lint

# 控制故障检出
OUT=build/ct_pm_negative python3 -B tb/ct_pm/formal/negative.py
```

每个 cover 任务可通过 `TASKS=<cover_name>` 单独运行，例如：

```sh
make MODULE=ct_pm TASKS=cover_zero_middle formal
make MODULE=ct_pm TASKS=cover_rst_mid formal
```

## 证明结果

真实 RTL 上 `prove_all` 使用 ABC PDR 通过，耗时约 411 秒。该任务的 run.sby timeout 配置为 1500 秒。
