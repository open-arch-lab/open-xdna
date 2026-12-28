# ct_rf_scalar 形式验证

`checks.sv` 通过 `bind` 连接端口。`run.sby` 按规则和寄存器类别拆分任务。`standin/ct_rf_scalar.sv` 是可综合替身，`negative.py` 在替身中逐一启用植错宏，并核对失败的断言名和反例轨迹。

## 运行替身

在仓库根目录执行以下命令。单独运行一项时，在 `make formal` 命令后加 `TASKS=pipe_hold_dn` 等任务名。

```sh
export FORMAL_JOBS=2
ulimit -v 12582912
make lint MODULE=ct_rf_scalar RTL=tb/ct_rf_scalar/formal/standin/ct_rf_scalar.sv OUT=build/rfs_lint
make formal MODULE=ct_rf_scalar RTL=tb/ct_rf_scalar/formal/standin/ct_rf_scalar.sv OUT=build/rfs_formal
make check-negative MODULE=ct_rf_scalar SIM_TB=tb/ct_rf_scalar/formal \
  RTL=tb/ct_rf_scalar/formal/standin/ct_rf_scalar.sv OUT=build/rfs_negative
```

## 取样和假设

- 同步复位后的下一拍开始检查。`PIPE_ENV_STEP`、`PIPE_SEQ` 和 `RFS_ENV_WR` 约束非复位拍的发射、序号和写回级号。只有 `we` 为 1 才检查该口的 4 位级号。停顿期间写口可以变化。
- 发射拍末接收 `rd_i` 和三路 `agrd_i`。E1 在下一拍读，E7 在含发射拍的第七个推进拍结束后读。空包屏蔽依赖地址的字段，固定读口仍检查。
- 当拍的 `wr_i`、`agwr_i` 先经组内再经组间裁决。`wb_conflict_o` 当拍检查。推进拍写入的值从下一拍起参与比较。
- `RFS_ANY_TARGET` 只限定符号目标及其位号。R 每八个编号分一组，P、M、DN、DJ、DC、S、SPC 各一组。11 个分片合计覆盖 79 个寄存器的全部有效位。固定 R 口只在最后一个 R 分片选择。

## 同级写同址

按规范 §7，先对 10 个普通写口和三路 AGU 各 4 个独立写使能检查原始请求。两个有效请求写本模块的同一寄存器且级号相同时，即使其中一个或两个随后被裁决丢弃，该目标也有歧义。AGU 均按 E1 计，DCH 的编号按 8 取模。非本地目的不产生这种歧义，M 组的非本地写入仍参加组内裁决。

推进拍有歧义时跳过当拍的冲突输出比较。从下一拍开始，`PIPE_RBW` 和任意目标检查只屏蔽受影响的寄存器，直至该目标得到有定义的写回或复位。原拍的读仍检查推进前的值。停顿不改变参考值和有效标记，冲突输出应为 0。`cover_conflict` 包含组内及组间丢弃后仍有歧义、同级不同址、普通口与 AGU 同址、两路 AGU 同址和停顿的情形。

`COV_CONFLICT_OTHER_TARGET_RBW` 在一条轨迹中检查目标隔离。发射拍只有写口 0、4、7 有效，口 4 和口 7 在 E7 同写 R1，口 0 在 E1 把 R0 写成 1，同时发射对 R0 的读。这一拍不限制冲突输出。紧接的推进拍关闭所有写口，要求 `PIPE_RBW` 的 R0 比较及冲突比较均已启用，`op_o.a[0]` 为 1，`wb_conflict_o` 为 0。替身在 SMT 第 3 步命中。第 0 拍复位，第 1 拍 `pipe_i=0x30`，写口 4 和 7 分别写 1 和 0，第 2 拍 `pipe_i=0x20`，实测 `op_o.a=0x00000001`、`wb_conflict_o=0`。

## 检查对应表

下表的断言和覆盖点均在 `checks.sv`。PDR 使用 `abc pdr`。归纳使用 `smtbmc --nomem bitwuzla`，深度是基例和归纳的搜索上限，归纳成功的结果为无界证明。覆盖使用 `smtbmc --nomem yices`，只说明条件可达。

| 规范规则 | 断言或覆盖点 | 任务及方法 |
| --- | --- | --- |
| `RFS_ENV_WR`、`PIPE_ENV_STEP`、`PIPE_SEQ` | 同名假设 | 所有任务 |
| `RFS_RD_E1`、`RFS_RD_E7`、`RFS_EXT` | `RFS_RD_E1_ANY_*`、`RFS_RD_E7_ANY_*`、`RFS_EXT_ANY_*` | `rfs_any_*`，PDR |
| `RFS_FIXED`、`RFS_RD_AGU`、`RFS_RD_PAIR` | `RFS_FIXED_ANY_*`、`RFS_RD_AGU_ANY_*`、`RFS_RD_PAIR_ANY_LOW/HIGH` | `rfs_any_*`，PDR，含 LR 和三路 DNH |
| `RFS_RD_OTHER` | `RFS_RD_OTHER`、`RFS_RD_OTHER_MV/ST` | `rfs_rd_other*`，PDR |
| `RFS_WR`、`RFS_AGU_WR`、`PIPE_WB`、`PIPE_YOUNGEST` | `RFS_WR_ANY*`、`RFS_RD_AGU_ANY_*` 及其他读口比较 | `rfs_any_*`，PDR，通过写后读值检查各写源和裁决 |
| `RFS_GROUP`、`RFS_CROSS` | 同名断言比较冲突输出 | `rfs_group`、`rfs_cross`，归纳深度 4 |
| `RFS_CONFLICT` | `RFS_CONFLICT_DROP/NO_DROP/STALL` | `rfs_conflict_*`，归纳深度 4 |
| `PIPE_STEP`、`PIPE_CTL` | 用推进拍和发射有效位维护地址历史，检查 E1、E7 和 AGU 的输出以及停顿保持 | `rfs_any_*`、`rfs_rd_other*`、`pipe_hold_*`，不单列输入假设的重复断言 |
| `PIPE_RBW` | `PIPE_RBW` 单查 R0 位 0，其他位由各读口与更新前的参考值比较 | `pipe_rbw`、`rfs_any_*`，PDR |
| `PIPE_OPND_HOLD` | `PIPE_HOLD_ANY_*` | `pipe_hold_*`，归纳深度 12 |
| `RFS_RST`、`PIPE_RST` | `RFS_RST` 检查全部操作数，`PIPE_RST` 检查 E1 的 A、B、MV 和 ST | `rfs_rst`、`pipe_rst`，PDR |
| `RFS_COMB` | 组合路径由静态时序检查负责 | SBY 不检查结构路径 |
| 停顿可达性 | `COV_HOLD_*` | `cover_hold`，深度 12 |
| 环境、读写、冲突、复位可达性 | `COV_ENV_*`、`COV_WRITE_*`、`COV_READ_*`、`COV_CONFLICT`、`COV_NO_CONFLICT`、`COV_RESET*` | 其余 `cover_*`，深度 20，覆盖代表性情形，未逐一枚举规范第 8 节的所有组合 |

## 连续停顿与负例

推进拍结束后，地址和数据都可能变化。仅在前一拍和本拍均未推进、期间没有复位时，才把本拍的完整端口字段与上一拍快照比较。E1、E7 和 AGU 各自要求对应级有包。固定字段可在复位后的首对停顿拍检查。VP 低半按原编号选取，高半独立把最低位置 1，因此偶数和奇数编号都会检查高半。

`cover_hold` 在相同的连续停顿条件下检查复位后首对停顿、连续三拍停顿、分片内的在途读、奇偶 VP、E7、固定口和三路 AGU。以复位为第 0 拍，最早可在第 2 拍比较固定口，第 3 拍比较有效 E1，第 9 拍比较有效 E7。时钟沿立即断言和覆盖的 SMT 日志会在下一步报告采样结果。

负例先检查未植错替身的 `RFS_CONFLICT_STALL`，再要求 33 个错误版本各自在指定断言上产生反例。写口 7 的错误把合法 E5 当作 E1。停顿负例分别改变偶数 VP 对应的高半、E7 的 `sb`，均保留环境假设。
