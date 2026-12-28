# ct_rf_scalar 形式验证环境

本目录包含 `ct_rf_scalar` 的端口级形式检查、可综合替身、SBY 任务和植错回归。RTL 未在本环境中修改，真实 RTL 只通过 `RTL=` 切换。

## 文件

- `checks.sv` 保存逐拍参考模型和带规则名的立即断言。模型用一个任意常量目标 `any_code_const` 和任意数据位 `any_bit_const`，动态目标任务覆盖全部合法寄存器和位。读地址历史只用于把断言连接到实际读地址，停顿保持比较上一拍端口快照。
- `standin/ct_rf_scalar.sv` 是完整宽度的可综合替身，包含 32 个 R、各 8 个 20 位窄寄存器、4 个 S 和 `sp/lr/dp`。`BUG_*` 宏只在植错回归中生效。
- `run.sby` 是主任务文件。任意目标按 R 编号高两位分成四项，P、M、DN、DJ、DC、S、SPC 各一项，共覆盖 79 个合法寄存器的全部位。停顿保持使用同样的拆分，按端口地址条件检查 E1、E7、固定字段、VP 和三路 AGU 输出。冲突任务使用 `smtbmc bitwuzla` 深度 2，停顿保持使用 `smtbmc bitwuzla` 深度 2，R 四份任务时限 1800 秒，其余窄类任意目标任务时限 900 秒，数据和控制任务使用 `abc pdr`。
- `negative.py` 运行干净替身和 33 个植错。新增的反例包括同级不同目的冲突、窄寄存器高位扩展、空包 `agop.sp` 和写口 7 高位非法级号。

## 运行

```sh
make lint MODULE=ct_rf_scalar \
  RTL=tb/ct_rf_scalar/formal/standin/ct_rf_scalar.sv OUT=build/lint
make formal MODULE=ct_rf_scalar FORMAL_TB=tb/ct_rf_scalar/formal \
  RTL=tb/ct_rf_scalar/formal/standin/ct_rf_scalar.sv OUT=build/formal
make check-negative MODULE=ct_rf_scalar \
  SIM_TB=tb/ct_rf_scalar/formal FORMAL_TB=tb/ct_rf_scalar/formal \
  RTL=tb/ct_rf_scalar/formal/standin/ct_rf_scalar.sv OUT=build/negative
```

按类别运行单个任意目标任务的例子是 `TASKS='rfs_any_r_0_7' make formal ...`。主任务没有隐藏的第二个 SBY 文件。

## 规则与证明任务

| 规则 | 检查名 | 证明方式 |
| --- | --- | --- |
| `PIPE_ENV_STEP`、`PIPE_SEQ` | `PIPE_ENV_STEP`、`PIPE_SEQ` | 作为环境假设，随各证明任务生效 |
| `RFS_ENV_WR` | `RFS_ENV_WR` | 直接比较 `wr_i[n].stg` 的完整 4 位，随各证明任务生效 |
| `RFS_RD_E1` 全部读字段 | `RFS_RD_E1_ANY_*`、`RFS_EXT_ANY_*` | 11 个任意目标任务，`abc pdr` 无界 |
| `RFS_RD_PAIR`、`RFS_RD_E7` | `RFS_RD_PAIR_ANY_*`、`RFS_RD_E7_ANY_*` | 任意目标任务，`abc pdr` 无界 |
| `RFS_RD_AGU` | `RFS_RD_AGU_ANY_*` | 任意目标任务，`abc pdr` 无界 |
| `RFS_FIXED` | `RFS_FIXED_ANY_*`、`RFS_FIXED_ANY_AGOP_SP` | 任意目标任务，`abc pdr` 无界，空包 `sp` 也比较 |
| `RFS_RD_OTHER` | `RFS_RD_OTHER_MV`、`RFS_RD_OTHER_ST` | `abc pdr` 无界 |
| `RFS_WR` 和保持 | `RFS_WR_ANY*` | 11 个任意目标任务，`abc pdr` 无界 |
| `RFS_GROUP`、`RFS_CROSS` | `RFS_GROUP`、`RFS_CROSS` | `abc pdr` 无界，同级同目的未定义，同级不同目的不屏蔽，`rfs_cross` 的寄存器内容由四个 `rfs_any_r_*` 任务中的 `RFS_WR_ANY` 覆盖 |
| `RFS_AGU_WR` | `RFS_AGU_WR*` | 任意目标任务，`abc pdr` 无界 |
| `RFS_CONFLICT` 两个方向 | `RFS_CONFLICT_DROP`、`RFS_CONFLICT_NO_DROP`、`RFS_CONFLICT_STALL` | `smtbmc bitwuzla` 深度 2，完成 basecase 与 k=2 归纳 |
| `PIPE_OPND_HOLD` | `PIPE_HOLD_ANY_*` | 11 个目标拆分，逐读端口、逐 AGU 端口和跟踪位，`smtbmc bitwuzla` 有界深度 2 |
| `PIPE_STEP` | `PIPE_STEP` | `abc pdr` 无界 |
| `PIPE_RST`、`RFS_RST` | `PIPE_RST`、`RFS_RST` | `abc pdr` 无界，直接比较 `op_o`/`agop_o` 端口 |
| 可达性 | `COV_ENV_*`、`COV_WRITE_*`、`COV_READ_*`、`COV_CONFLICT*`、`COV_RESET*` | `smtbmc yices` 深度 20 |

R 的四个拆分覆盖 `r0-r31` 的 32 位，P/M/DN/DJ/DC 各覆盖 `0-7` 的 20 位，S 覆盖 `s0-s3` 的 6 位，SPC 覆盖 `dp/lr/sp` 的 20 位，合计 79 个寄存器的全部有效位。

## 本次校验结果

以下结果来自最后一次干净替身全量运行。`make lint` 报告 `No warnings in the formal checkers, 39 tasks`，SBY 39 项全部为 `PASS`。所有数据和控制任务使用 `abc pdr`，R 四项任意目标任务分别使用 1800 秒时限且全部通过，窄寄存器任意目标任务使用 900 秒时限且全部通过。

| 任务组 | 实际状态记录中的耗时/深度字段 | 证明方式 |
| --- | ---: | --- |
| `rfs_any_r_0_7`、`rfs_any_r_8_15`、`rfs_any_r_16_23`、`rfs_any_r_24_31` | 736、802、763、1047 | `abc pdr` 无界 |
| `rfs_any_p`、`rfs_any_m`、`rfs_any_dn`、`rfs_any_dj`、`rfs_any_dc`、`rfs_any_s`、`rfs_any_spc` | 327、335、302、362、399、124、492 | `abc pdr` 无界 |
| `pipe_hold_*` 11 项 | 全部 PASS | `smtbmc bitwuzla`，深度 2 |
| `rfs_conflict_*` 3 项 | 全部 PASS | `smtbmc bitwuzla`，深度 2，含 basecase 与归纳 |
| `cover_*` 5 项 | 全部 PASS | `smtbmc yices`，深度 20 |
| 其余读、写、组、复位、步进、RBW 任务 | 全部 PASS | `abc pdr` 无界 |

`make check-negative` 共运行 33 个植错，结果为 `Counterexamples 33/33`。本轮只修改 `formal/checks.sv`、`formal/run.sby`、`formal/standin/ct_rf_scalar.sv`、`formal/negative.py` 和本 README，未修改 RTL。
