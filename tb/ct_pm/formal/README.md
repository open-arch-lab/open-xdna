# `ct_pm` 第一段形式验证

## 文件

- `checks.sv` 定义控制任务、内容任务和端口级覆盖点。覆盖点只观察模块端口及检查器自己的历史状态。
- `run.sby` 保持 `default` 和 `content` 两个证明任务，并为控制行为提供独立的 `cover_*` 任务。
- `negative.py` 运行 clean stand-in 和十个控制故障的有界反例回归。
- `standin/ct_pm.sv` 只用于负测和 stand-in 覆盖回归，不替代真实 RTL 的证明。

## 命令

在 `open-xdna` 根目录执行以下命令。`source scripts/env.sh` 为工具环境设置路径。

```sh
source scripts/env.sh
make MODULE=ct_pm TASKS='default content cover_grant cover_rdy cover_starve cover_fetch cover_cfg_wr cover_cfg_rd cover_zero cover_zero_reg cover_zero_wait cover_cfg_once cover_cfg_rdata cover_rst cover_rst_mid' formal
make MODULE=ct_pm RTL=tb/ct_pm/formal/standin/ct_pm.sv \
  TASKS='default content cover_grant cover_rdy cover_starve cover_fetch cover_cfg_wr cover_cfg_rd cover_zero cover_zero_reg cover_zero_wait cover_cfg_once cover_cfg_rdata cover_rst cover_rst_mid' formal
OUT=build/ct_pm_negative python3 -B tb/ct_pm/formal/negative.py
make MODULE=ct_pm RTL=tb/ct_pm/formal/standin/ct_pm.sv lint
git diff --check
```

`default` 使用 `abc pdr`，`content` 使用 `smtbmc --nomem bitwuzla`。覆盖任务使用独立的 `mode cover` 和 `smtbmc --nomem boolector`，`cover_zero` 深度为 1035，其余覆盖任务深度为 40。

## 覆盖任务

| 任务 | 覆盖规则 | stand-in 结果 |
| --- | --- | --- |
| `cover_grant` | `PM_GRANT_COVER_FETCH`、`PM_GRANT_COVER_CFG` | PASS |
| `cover_rdy` | `PM_RDY_COVER_NORMAL`、`PM_RDY_COVER_FIRST` | PASS |
| `cover_starve` | `PM_STARVE_COVER_BEFORE`、`PM_STARVE_COVER_FORCE` | PASS |
| `cover_fetch` | `PM_FETCH_COVER_RETURN` | PASS |
| `cover_cfg_wr` | `PM_CFG_WR_COVER_ACK` | PASS |
| `cover_cfg_rd` | `PM_CFG_RD_COVER_ACK` | PASS |
| `cover_zero` | `PM_ZERO_COVER_START`、`PM_ZERO_COVER_MIDDLE`、`PM_ZERO_COVER_LAST` | PASS，分别到达第 0、512、1023 行 |
| `cover_zero_reg` | `PM_ZERO_REG_COVER_READ`、`PM_ZERO_REG_COVER_WRITE` | PASS |
| `cover_zero_wait` | `PM_ZERO_WAIT_COVER` | PASS |
| `cover_cfg_once` | `CFG_ONCE_COVER` | PASS |
| `cover_cfg_rdata` | `CFG_RDATA_COVER` | PASS |
| `cover_rst` | `PM_RST_COVER` | PASS |
| `cover_rst_mid` | `PM_RST_MID_COVER_FETCH`、`PM_RST_MID_COVER_CFG` | PASS |

逐任务日志均为 `DONE (PASS, rc=0)`，没有 `Unreached cover statement`。`cover_zero` 使用独立的 `zero_contract` 端口历史跟踪器，清零轨迹必须从观察到的第 0 行连续走到中间行和最后一行。

## 复位采样

复位为同步低有效。`PM_RDY` 只在 `rst_n=1` 时与参考状态比较，复位释放后的第一拍由 `prev_rst_q=0` 保持未就绪。`PM_RST_MID` 在活动状态进入复位时检查 `sram_ce_o=0`、前一拍取指的返回有效语义和未应答配置访问不产生应答，复位拍不再要求 `pm_rdy_o` 组合保持上一拍。

## 边界

真实 RTL 的 `make formal` 使用构建命令选择的设计源文件。`negative.py` 始终通过公共 runner 使用 stand-in，并要求 clean PASS 以及十个故障各自产生目标规则反例。覆盖检查器只绑定端口，`zero_contract` 也只从 SRAM 端口重建清零历史，不读取 DUT 内部信号，不引用 `BUG_` 或 `FAULT`。
