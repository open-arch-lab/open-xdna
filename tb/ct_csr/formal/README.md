# `ct_csr` 形式验证环境

本环境按 [`ct_csr` 规范](../../../docs/spec/ct/ct_csr.md)、[`ct_csr.yaml`](../../../docs/spec/ct/yaml/ct_csr.yaml) 和 [`pipeline.md`](../../../docs/spec/ct/pipeline.md) 实现。检查器只读取端口，替身只用于自测。

## 文件和命令

- `checks.sv` 保存复位历史、环境假设、定义位和 15 条逐拍断言，并通过 `bind` 接入 DUT。
- `covers.sv` 记录复位后的输入和输出历史，包含 140 个可达性条件。
- `run.sby` 有 `wr`、`upd`、`sticky`、`ctl` 四个 `abc pdr` 无界证明任务和一个 `smtbmc boolector` 覆盖任务。
- `standin/ct_csr.sv` 是可综合的参考替身，错误只在 `BUG_*` 宏下生效。
- `negative.py` 先验证无错误替身，再运行 25 个植错并按预期断言名检查反例。

```sh
make lint MODULE=ct_csr RTL=tb/ct_csr/formal/standin/ct_csr.sv
make formal MODULE=ct_csr RTL=tb/ct_csr/formal/standin/ct_csr.sv
make check-negative MODULE=ct_csr RTL=tb/ct_csr/formal/standin/ct_csr.sv \
    SIM_TB=tb/ct_csr/formal
```

## 证明任务

四个证明任务都用 `abc pdr`，因此 15 条断言全部是无界证明，没有有界检查或只靠可达性的行为断言。`wr` 任务含 5 条 `CSR_WR_CR_P0`、`CSR_WR_CR_P1`、`CSR_WR_SR`、`CSR_WR_NONE`、`CSR_CONFLICT`。`upd` 含 6 条更新和更新冲突断言，`sticky` 含 2 条粘滞断言，`ctl` 含 `CSR_STEP` 和 `CSR_RST` 各 1 条。最近一次完整替身运行中，四个证明任务用时分别为 19、2、17、4 秒，覆盖任务用时 56 秒，所有任务均返回 `DONE (PASS, rc=0)`。

每条断言的两个方向由下面的配对覆盖。写入方向由三个端口写断言检查，未写入、无效类别和写入之外的字段保持方向由 `CSR_WR_NONE` 检查。控制寄存器冲突由 `CSR_CONFLICT` 检查级号较小者的结果，非冲突寄存器保持由 `CSR_WR_NONE` 补充。三个更新断言检查更新值写入方向，`CSR_WR_NONE` 检查其它状态寄存器没有被更新误改。三个 `CSR_UPD_CONFLICT_*` 断言分别检查写入较早、写入较晚和 `srSS0` 的优先级结果，保持方向仍由 `CSR_WR_NONE` 检查。`CSR_STICKY_SET` 同时检查置位和零标志无作用，`CSR_STICKY_WRITE` 检查软件覆盖，`CSR_STEP` 检查停顿期间保持，`CSR_RST` 检查复位值。

逐条对应如下。表中“互补”列写出同一规则的另一个方向由哪条断言观察。

| 断言 | 正向检查 | 互补检查 |
| --- | --- | --- |
| `CSR_WR_CR_P0` | P0 控制写入数据 | `CSR_WR_NONE` 检查其它字段保持 |
| `CSR_WR_CR_P1` | P1 控制写入数据 | `CSR_WR_NONE` 检查其它字段保持 |
| `CSR_WR_SR` | 状态写入在获胜条件下生效 | `CSR_WR_NONE` 检查非目标状态字段保持 |
| `CSR_WR_NONE` | 非写入字段保持 | 三个写断言分别检查目标字段确实改变 |
| `CSR_CONFLICT` | 同目标时较小级号写入胜出 | `CSR_WR_NONE` 检查不同目标不受影响 |
| `CSR_UPD_CARRY` | `carry_i` 写入 `srCarry` | `CSR_WR_NONE` 检查其它状态字段保持 |
| `CSR_UPD_MS0` | `ms0_i` 写入 `srMS0` | `CSR_WR_NONE` 检查其它状态字段保持 |
| `CSR_UPD_SS0` | `ss0_i.ok/last` 写入 `srSS0` | `CSR_WR_NONE` 检查其它状态字段保持 |
| `CSR_UPD_CONFLICT_CARRY` | 级号更大写入时更新胜出 | `CSR_WR_SR` 检查写入胜出或同级未定义 |
| `CSR_UPD_CONFLICT_MS0` | 级号小于 3 写入胜出、级号大于 3 更新胜出 | `CSR_WR_SR` 检查同级未定义和其它寄存器保持 |
| `CSR_UPD_CONFLICT_SS0` | E8 更新与写入同时出现时写入胜出 | `CSR_WR_SR` 检查普通状态写入 |
| `CSR_STICKY_SET` | 置位 OR 合并且零标志无作用 | `CSR_STICKY_WRITE` 检查软件写覆盖 |
| `CSR_STICKY_WRITE` | 软件写直接覆盖粘滞寄存器 | `CSR_STICKY_SET` 检查没有软件写时的置位 |
| `CSR_STEP` | 非推进拍所有已定义字段保持 | 各写入、更新和粘滞断言只在推进拍检查改变 |
| `CSR_RST` | 复位下一拍为规定值 | `CSR_RST_START` 要求复位拍上 12 个控制寄存器和 10 个状态寄存器都不是复位值，`CSR_RST_DONE` 检查下一拍全部回到复位值 |

| 任务 | 断言 | 引擎 | 结论 |
| --- | --- | --- | --- |
| `wr` | 5 | `abc pdr` | 无界 PASS，19 s |
| `upd` | 6 | `abc pdr` | 无界 PASS，2 s |
| `sticky` | 2 | `abc pdr` | 无界 PASS，17 s |
| `ctl` | 2 | `abc pdr` | 无界 PASS，4 s |
| `cover` | 140 | `smtbmc boolector` | 全部到达，59 s |

## 环境假设

- `PIPE_ENV_STEP` 和 `PIPE_ENV_STEP_SEQ` 对应流水线约定 §8 的 `PIPE_ENV_STEP`、`PIPE_SEQ`，只在 `defined && rst_n` 时生效。它们分别约束 `iss` 时必须 `step`，以及发射序号从复位后的 0 逐包递增。
- `CSR_ENV_STG` 对应 `ct_csr.md` §3。有效写入时，`wr_i[0]` 为 E1 且不能写状态寄存器，`wr_i[1]` 为 E1 到 E7。假设只在首次复位后的正常拍生效。
- 上电到第一次复位以前和环境假设违规后的行为由 spec 定义为未定义，因此不额外比较这些拍。没有改动公共脚本，也没有为停顿期间写口增加保持假设。

## 覆盖条件和最少步数

覆盖任务深度为 8，所有 140 个条件均到达。SBY 报告的步数从复位前的任意初态计数，以下表中的 `1` 到 `4` 是每条条件实际达到的最少步数。

| 条件族 | 覆盖条件 | 数量和最少步数 |
| --- | --- | --- |
| `CSR_ENV_STG` | `wr_i[0]` 有效为级 1，`wr_i[1]` 依次为级 1 到 7 | 8 条，全部 3 |
| 环境额外情形 | `wr_i[0].we=0` 且类别为 `CT_RC_SR`，两个写口无效且级号都为 0、都为 15，以及两种 0/15 交叉组合 | 5 条，全部 3 |
| `CSR_WR` 控制寄存器 | 12 个寄存器各写全 0、全 1、随机低位和高位非 0，输出字段都与写入前不同 | 48 条。全 0 按编号 `0..11` 为 `4,4,4,4,3,4,4,3,4,4,4,4`，全 1 为 `3,3,3,3,4,3,3,4,3,3,3,3`，随机和高位非 0 全部 3 |
| `CSR_WR` 状态寄存器 | 10 个寄存器各写全 0、全 1、随机低位和高位非 0，输出字段都与写入前不同 | 40 条。全 0 全部 4，全 1、随机和高位非 0 全部 3 |
| `CSR_CONFLICT` | 两写口同拍写同一控制寄存器且数据不同，以及写不同控制寄存器 | 2 条，全部 3，反例中的两个输入数据明确不同 |
| `CSR_UPD` | `carry`、`ms0`、`ss0` 各自取 0 和 1，三个更新同时发生 | 7 条，`CSR_UPD_CARRY_ZERO`、`CSR_UPD_MS0_ZERO`、`CSR_UPD_SS0_ZERO` 为 4，其余为 3 |
| `CSR_UPD_CONFLICT` | `srCarry` 与级号更大的写入，`srMS0` 与级号更小和更大的写入，`srSS0` 与写入 | 4 条，全部 3，输出值与更新或获胜写入相同且和旧值不同 |
| `CSR_STICKY` | 19 个粘滞位逐位置位，三个来源同时置同一位，写 0 与对应置位同拍，三个来源全零保持 | 22 条，逐位置位和三个来源同时为 3，写 0 同拍与全零保持为 4 |
| `CSR_STEP` | 写入出现在至少两拍连续停顿，两个输出保持停顿前值 | 1 条，4 |
| `CSR_OUT` | 连续两拍 `cr_o` 和 `sr_o` 都发生变化 | 1 条，4 |
| `CSR_RST` | 复位拍上全部寄存器非复位值，下一拍全部回到复位值 | 2 条，分别为 1 和 2 |

生成覆盖标签带有 `gen_cr_write[0..11]`、`gen_sr_write[0..9]`、`gen_sticky_bit[0..18]` 和 `gen_env_stage[0..6]` 前缀。每个生成实例都单独选中，未合并成恒真条件。

## 植错

25 个植错全部由正式断言检出，映射如下。`CSR_WR_NONE` 的两种额外错误分别是写 `srFPFlags` 清除 `srCarry`，以及 `carry_i.we` 改动 `srMS0`，用于验证逐寄存器保持检查。

- 写入和类别 11 例：`wr_low4`、`cr_class0`、`cr_p0`、`cr_p1`、`cr_rnd3`、`cr_sat_bit`、`sr_class0`、`sr_write`、`sr_f2f_high`、`sr_fp_clear_carry`、`ss0_swap`。
- 冲突和更新 7 例：`conflict_stg7`、`upd_carry`、`upd_ms0`、`upd_ss0`、`upd_conflict_carry`、`upd_conflict_ms0`、`upd_conflict_ss0`。
- 粘滞、停顿和复位 7 例：`sticky_src3`、`sticky_src2`、`sticky_write0`、`upd_carry_touch_ms0`、`stall_flags`、`reset_scd0`、`reset_step_only`。

## 未覆盖或未证明部分

没有未证明的端口行为断言，也没有未到达的覆盖条件。`ct_csr` 没有 `TIER2` 参数，`TIER2` 为 0 时 `flag_i` 恒为 0，粘滞位没有软件写入时保持复位值 0，这由 `CSR_RST` 和 `CSR_STICKY_SET` 合起来保证。
