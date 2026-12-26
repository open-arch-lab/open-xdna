# `ct_mov` 形式验证环境

## 文件与运行

- `checks.sv` 用端口历史建立 E1 到 E7 的参考模型，并通过 `bind` 连接 DUT。
- `run.sby` 定义一个无界 `prove` 任务和十个覆盖任务。覆盖任务按规则宏隔离。
- `standin/ct_mov.sv` 是可综合替身，植错仅在替身中由宏启用。
- `negative.py` 先证明无错替身，再运行 27 个植错版本。

运行方式如下。

```sh
make formal MODULE=ct_mov RTL=tb/ct_mov/formal/standin/ct_mov.sv
make lint MODULE=ct_mov RTL=tb/ct_mov/formal/standin/ct_mov.sv
make check-negative MODULE=ct_mov SIM_TB=tb/ct_mov/formal
```

## 证明

`prove` 使用 `abc pdr`，所有规则都是无界证明。环境约束只在 `defined && rst_n` 的时钟拍生效。`PIPE_ENV_OPND` 在上一拍处于停顿时保持操作数，`MOV_ENV_VX*` 约束 VX 输入的格式和空槽冲突。`MOV_PORT`、`MOV_CONFLICT` 比较最年轻获胜写和冲突计数，`MOV_SRC`、`MOV_VAL`、`MOV_STAGE` 检查源值、结果值和延迟级别，`MOV_CNTR`、`MOV_PAIR` 检查计数器双写，`MOV_PORT_VX` 检查 VX 胜出，`MOV_MOVA` 检查独立的 mova 写通路，`MOV_RST` 和 `MOV_RST_MOVA` 检查复位清除输出。

## 覆盖

覆盖任务使用 `smtbmc`，深度 20。日志中每个覆盖点均已到达，没有 `Unreached cover statement`。括号中是覆盖点数量、各点理论最少拍数范围和本次日志中最深到达拍数。范围大于单值是因为不同点需要不同的流水级数或停顿长度。

- `cover_env`（6，2，4）覆盖 VX 单写、双写、无写、停顿一拍、多拍和推进后操作数改变；无写第 2 拍可达，停顿和 VX 写需要后续拍。
- `cover_src`（28，3，3）覆盖 12 个 CR、10 个 SR、`ls`、`le`、`lc`、`CORE_ID`、普通寄存器和源改变。
- `cover_val`（9，3，3）覆盖四类操作、加法进位和立即数 `0`、`0x8000_0000`、`0x7fff_ffff`、`0xffff_ffff`。
- `cover_stage`（8，3 到 9，9）覆盖 dly 0 到 6 及写回前源被改变而结果保持；dly 6 需要走到 E7，所以最深第 9 拍。
- `cover_pair`（2，3，3）覆盖 `r16` 和 `r30` 的双写。
- `cover_cntr`（3，3 到 5，5）覆盖 E1 停顿、低半进位和停顿与进位同时发生；两拍停顿相关点最深第 5 拍。
- `cover_port`（28，4 到 9，9）覆盖 21 个 E1 到 E7 级对、七级同时有效、E3 到 E7 的 VX 胜出和 E1 的 VX 落败；涉及 E7 的级对最深第 9 拍。
- `cover_conflict`（3，2 到 4，4）覆盖推进拍有冲突、停顿拍多写者无冲突和推进拍无冲突；单写无冲突第 2 拍可达，其余点第 4 拍。
- `cover_mova`（11，3，3）覆盖十类目的寄存器和与 `mv` 同拍。
- `cover_rst`（7，4 到 10，10）覆盖 `mov.d6` 在 E1 到 E7 遇到复位，下一拍不写回；E7 在第 9 拍遇复位，第 10 拍才观察到结果。
