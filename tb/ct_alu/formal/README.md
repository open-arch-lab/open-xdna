# ct_alu 端口形式验证

环境依据 `docs/spec/ct/ct_alu.md`、`docs/spec/ct/pipeline.md`、对应 YAML 文件和 `docs/spec/conventions.md`。检查器只读取 `ct_alu` 端口，`RTL` 可替换为可综合替身或实际实现。

## 文件与运行

- `checks.sv` 保存 E1 控制字、逐拍参考模型、环境假设和 23 条立即断言，并通过 `bind` 接入 `ct_alu`。
- `covers.sv` 保存运算、除法、乘法、进位、空包、复位和流水线条件的可达性检查，并通过 `bind` 接入 `ct_alu`。
- `run.sby` 运行 7 个 `abc pdr` 无界证明任务和一个 Boolector 覆盖任务。
- `standin/ct_alu.sv` 是按 spec 编写的可综合替身，植错宏只在该文件中生效。
- `negative.py` 先证明干净替身，再逐个选择目标断言检查植错。

```sh
source scripts/env.sh
make lint MODULE=ct_alu RTL=tb/ct_alu/formal/standin/ct_alu.sv
make formal MODULE=ct_alu RTL=tb/ct_alu/formal/standin/ct_alu.sv
make formal MODULE=ct_alu RTL=tb/ct_alu/formal/standin/ct_alu.sv TASKS=cover
python -B tb/ct_alu/formal/negative.py
make check-negative MODULE=ct_alu RTL=tb/ct_alu/formal/standin/ct_alu.sv \
    SIM_TB=tb/ct_alu/formal FORMAL_TB=tb/ct_alu/formal
```

## 断言与证明

| 任务 | 规则 | 方法 | 实测用时 |
| --- | --- | --- | ---: |
| `result` | `ALU_RESULT_WE`, `ALU_RESULT_DST`, `ALU_RESULT_STG`, `ALU_RESULT_DATA_ADD`, `ALU_RESULT_DATA_CMP`, `ALU_RESULT_DATA_SHIFT`, `ALU_RESULT_DATA_LOGIC`, `ALU_RESULT_DATA_CLB` | `abc pdr`，8 条无界证明 | 12 s |
| `divs` | `ALU_RESULT_DATA_DIVS`, `ALU_DIVS_WE`, `ALU_DIVS_DST`, `ALU_DIVS_DATA`, `ALU_DIVS31` | `abc pdr`，5 条无界证明 | 7 s |
| `carry` | `ALU_CARRY_WE`, `ALU_CARRY_VAL`, `ALU_IDLE`, `ALU_RST_WE` | `abc pdr`，4 条无界证明 | 3 s |
| `mul_ctl` | `ALU_MUL_WE`, `ALU_MUL_DST`, `ALU_MUL_STG` | `abc pdr`，3 条无界证明 | 2 s |
| `mul_a` | `ALU_MUL_DATA_A_ONEHOT` | `abc pdr`，1 条无界证明 | 22 s |
| `mul_b` | `ALU_MUL_DATA_B_ONEHOT` | `abc pdr`，1 条无界证明 | 20 s |
| `mul_low4` | `ALU_MUL_DATA_LOW4` | `abc pdr`，1 条无界证明 | 3 s |

共 23 条断言，全部完成无界证明。`PIPE_ENV_STEP` 假设发射时必须推进流水线，出自流水线约定 §8。`PIPE_ENV_STEP_SEQ` 假设发射包的序号等于当前序号，出自流水线约定 §8。`PIPE_ENV_CTL` 出自流水线约定 §8，按 `ct_decode.md` §4.4 限制 `use_imm` 和目的类别。指令没有用到的字段可以是任何值，所以没有第二个操作数的运算不限制 `use_imm`，`NOP` 也不限制目的。`PIPE_ENV_OPND` 出自流水线约定 §8，保持的含义见流水线约定 §3 的 `PIPE_OPND_HOLD`，包括停顿期间和停顿之后的那个推进拍。假设只在 `defined && rst_n` 时生效，复位前的历史不参与断言和覆盖。

乘法证明了三个性质。两个性质分别覆盖一个操作数只有一位为 1 时的完整乘积，第三个性质覆盖乘积低 4 位。两个操作数都有多位为 1 时，乘积的第 4 位以上没有证明，这部分由仿真承担。

`SELEQZ` 和 `SELNEZ` 的结果必然等于被选择的操作数，因此覆盖分别列出选择 `a_i` 和选择 `b_i` 两条。其余普通运算的覆盖要求结果非零且不同于两个源操作数，`MOVA` 只要求结果不同于 `b_i`。

## 覆盖结果

覆盖任务使用 Boolector，限制深度为 12。下面是替身上的最少达到步数，SBY 的步数从上电起点计数。

| 覆盖条件 | 步数 | 覆盖条件 | 步数 | 覆盖条件 | 步数 |
| --- | ---: | --- | ---: | --- | ---: |
| `ALU_CARRY_ABS_0` | 3 | `ALU_CARRY_ABS_1` | 3 | `ALU_CARRY_ADC_0` | 3 |
| `ALU_CARRY_ADC_1` | 3 | `ALU_CARRY_ADD_0` | 3 | `ALU_CARRY_ADD_1` | 3 |
| `ALU_CARRY_CHAIN_ADC` | 5 | `ALU_CARRY_CHAIN_SBC` | 5 | `ALU_CARRY_JNZD_0` | 3 |
| `ALU_CARRY_JNZD_1` | 3 | `ALU_CARRY_SBC_0` | 3 | `ALU_CARRY_SBC_1` | 3 |
| `ALU_CARRY_SUB_0` | 3 | `ALU_CARRY_SUB_1` | 3 | `ALU_DIVS31_GE` | 3 |
| `ALU_DIVS31_LT` | 3 | `ALU_DIVS_BIT_DROPPED` | 3 | `ALU_DIVS_FOUR` | 7 |
| `ALU_DIVS_GE` | 3 | `ALU_DIVS_LT` | 3 | `ALU_IDLE_EMPTY` | 2 |
| `ALU_IDLE_EMPTY_AFTER` | 4 | `ALU_IDLE_NOP` | 3 | `ALU_MUL_BACK_TO_BACK` | 6 |
| `ALU_MUL_STALL_E2` | 7 | `ALU_RESULT_ABS` | 3 | `ALU_RESULT_ADC` | 3 |
| `ALU_RESULT_ADD` | 3 | `ALU_RESULT_ADD_IMM` | 3 | `ALU_RESULT_AND` | 3 |
| `ALU_RESULT_ASHL` | 3 | `ALU_RESULT_ASHL_M31` | 3 | `ALU_RESULT_ASHL_M32` | 3 |
| `ALU_RESULT_ASHL_M33` | 3 | `ALU_RESULT_ASHL_P31` | 3 | `ALU_RESULT_ASHL_P32` | 3 |
| `ALU_RESULT_ASHL_P33` | 3 | `ALU_RESULT_CLB` | 3 | `ALU_RESULT_CLZ` | 3 |
| `ALU_RESULT_DST_CR` | 3 | `ALU_RESULT_DST_LC` | 3 | `ALU_RESULT_DST_R` | 3 |
| `ALU_RESULT_EQZ` | 3 | `ALU_RESULT_EQ_0` | 3 | `ALU_RESULT_EQ_1` | 3 |
| `ALU_RESULT_EXTS16` | 3 | `ALU_RESULT_EXTS8` | 3 | `ALU_RESULT_EXTU16` | 3 |
| `ALU_RESULT_EXTU8` | 3 | `ALU_RESULT_GEU_0` | 3 | `ALU_RESULT_GEU_1` | 3 |
| `ALU_RESULT_GE_0` | 3 | `ALU_RESULT_GE_1` | 3 | `ALU_RESULT_JNZD` | 3 |
| `ALU_RESULT_LSHL` | 3 | `ALU_RESULT_LSHL_M31` | 3 | `ALU_RESULT_LSHL_M32` | 3 |
| `ALU_RESULT_LSHL_M33` | 3 | `ALU_RESULT_LSHL_P31` | 3 | `ALU_RESULT_LSHL_P32` | 3 |
| `ALU_RESULT_LSHL_P33` | 3 | `ALU_RESULT_LTU_0` | 3 | `ALU_RESULT_LTU_1` | 3 |
| `ALU_RESULT_LT_0` | 3 | `ALU_RESULT_LT_1` | 3 | `ALU_RESULT_MOVA` | 3 |
| `ALU_RESULT_MOVI` | 3 | `ALU_RESULT_MOVI_IMM` | 3 | `ALU_RESULT_NEZ` | 3 |
| `ALU_RESULT_NE_0` | 3 | `ALU_RESULT_NE_1` | 3 | `ALU_RESULT_OR` | 3 |
| `ALU_RESULT_SBC` | 3 | `ALU_RESULT_SELEQZ_A` | 3 | `ALU_RESULT_SELEQZ_B` | 3 |
| `ALU_RESULT_SELNEZ_A` | 3 | `ALU_RESULT_SELNEZ_B` | 3 | `ALU_RESULT_SUB` | 3 |
| `ALU_RESULT_UNUSED_IMM` | 3 | `ALU_RESULT_XOR` | 3 | `ALU_RST_E1` | 6 |
| `ALU_RST_E2` | 7 | `PIPE_CTL_NO_ISS` | 3 | `PIPE_CTL_STALL` | 3 |
| `PIPE_EMPTY_AFTER` | 4 | `PIPE_RST_ISS` | 3 | `PIPE_RST_STALLED` | 5 |
| `PIPE_STEP_STALL_3` | 7 |  |  |  |  |

所有 88 条覆盖条件均已达到。实际覆盖结果与上述最少步数相同。连续四个 `divs`、两拍进位链、乘法回写和复位序列使用历史寄存器记录完整序列，输出拍始终使用该包保存的 E1 控制字。

## 组合路径

`checks.sv` 的参考模型只用端口信号及其历史值。`make struct` 仍由公共 `scripts/check_reg_out.py` 按 YAML 检查 `ALU_COMB` 的组合输出锥。
