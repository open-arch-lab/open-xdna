# `ct_mov` 仿真环境

## 文件

- `mov_model.py`：逐拍参考模型，按 E1 采样源和计数器。
- `mov_stimulus.py`：定向、随机和违规激励，包含 `PIPE_ENV_OPND` 停顿保持段。
- `ct_mov_sva.sv`：端口级行为规则和环境假设断言。
- `ct_mov_tb.sv`、`test_ct_mov.py`：Cocotb 顶层、逐拍比较和报告生成。
- `mov_coverage.py`：只登记定向记录的功能覆盖点。
- `standin/ct_mov.sv`：可综合替身及 18 个植错。
- `negative.py`：运行替身植错并按规则名检查诊断。

## 运行

```sh
make sim MODULE=ct_mov
make sim MODULE=ct_mov RTL=tb/ct_mov/sim/standin/ct_mov.sv SEEDS=20
python3 -B tb/ct_mov/sim/negative.py
```

用 `SCOREBOARD=0` 关闭逐拍比较，使用 `+sva=RULE` 只启用一个断言。
环境断言的违规激励会打印 `SVA ERROR MOV_ENV_VX` 或
`SVA ERROR PIPE_ENV_OPND`，行为断言失败会打印对应的 `SVA RULE` 并终止。

## 规则与覆盖

`MOV_SRC`、`MOV_VAL`、`MOV_STAGE`、`MOV_PAIR`、`MOV_CNTR`、`MOV_PORT`、
`MOV_MOVA` 的逐拍规则由模型检查，覆盖点在 E1 或写回级按端口和模型状态登记。
`MOV_CONFLICT`、`MOV_RST` 由 `ct_mov_sva.sv` 断言检查，且有同名覆盖点。
`MOV_ENV_VX` 和 `PIPE_ENV_OPND` 由独立环境断言检查，覆盖登记空、单项、双项
结果，以及停顿一拍、多拍保持和推进后更换。
无效控制字段在定向和随机激励中随机化，延迟 7 的写回覆盖点会等到写回比较完成。
`MOV_CNTR.dly_nonzero`、`MOV_CNTR.imm_nonzero`、`MOV_VAL.*_dly7` 和无效字段点也会登记。
`MOV_DST.e1_*`、`MOV_DST.late_*`、`MOV_SRC.class_*` 和 `MOV_MOVA.class_*`
只在对应指令自己的写回被比较后命中，覆盖全部合法寄存器类别。
`PIPE_STEP.full_stall_one`、`PIPE_STEP.full_stall_many` 检查全流水线停顿，
`PIPE_EMPTY.quiet_after_empty` 检查空包后的七拍排空。
