# ct_agu 端口形式验证

环境依据 `docs/spec/ct/ct_agu.md`、`docs/spec/ct/yaml/ct_agu.yaml`、`docs/spec/ct/pipeline.md` 和 `docs/spec/conventions.md`。检查器只读取端口，`RTL` 可以替换为可综合替身或实际实现。

## 文件与运行

- `checks.sv` 保存 E1 控制字、逐拍参考模型和立即断言，并通过 `bind` 接入 `ct_agu`。
- `covers.sv` 保存模式、步进、编号、停顿、空包和复位可达性条件。
- `run.sby` 运行 `mode`、`step`、`index`、`reset` 四个 `abc pdr` 无界证明任务以及 `cover` 的 Boolector 可达性任务。
- `standin/ct_agu.sv` 是按 spec 编写的可综合替身，宏植错只在该文件中生效。
- `negative.py` 先证明干净替身，再逐个选择目标断言检查 23 个植错。

```sh
source scripts/env.sh
make lint MODULE=ct_agu RTL=tb/ct_agu/formal/standin/ct_agu.sv
make formal MODULE=ct_agu RTL=tb/ct_agu/formal/standin/ct_agu.sv
python -B tb/ct_agu/formal/negative.py
make formal MODULE=ct_agu RTL=tb/ct_agu/formal/standin/ct_agu.sv TASKS=cover
```

## 断言和证明

`AGU_MODE_WE` 每拍比较四个写使能，覆盖空包和 `CT_AG_NONE`。`AGU_MODE_ADDR` 检查七个有地址模式，`AGU_MODE_PTR` 检查一维指针和 `sp` 更新。`AGU_STEP_PTR`、`AGU_STEP_DC`、`AGU_STEP_DCH` 分别检查二维和三维步进，`AGU_WR_IDX_P`、`AGU_WR_IDX_M` 检查两个编号，`AGU_RST_WE` 检查复位拍的下一拍。全部 9 条断言由 PDR 无界证明。`PIPE_STEP`、`PIPE_CTL`、`PIPE_EMPTY`、`PIPE_RST` 的行为由这些模型和断言共同覆盖。

环境假设来自 `docs/spec/ct/pipeline.md` §8 的 `PIPE_ENV_STEP`、`PIPE_ENV_CTL` 和 `PIPE_ENV_OPND`，只在 `defined && rst_n` 时生效。`PIPE_ENV_STEP` 约束 `iss` 时的 `step` 和 `seq`，`PIPE_ENV_CTL` 约束发射控制字，`PIPE_ENV_OPND` 约束 E1 停顿后的 `op_i` 保持。`op_i` 和 `imm` 在其他拍不作限制。

## 覆盖

覆盖任务含 51 条条件。模式、加数回绕和负立即数各有条件。二维覆盖小于、等于、大于和 `dn=0`。三维覆盖三行、两个大于情形、三种步长两两不同、spec 示例四拍序列和 `dn=dnh=1` 的完整四拍块。编号覆盖 `p` 和 `m` 的 0 到 7，以及三维 `m` 的 0 到 3。其余条件覆盖复位中的三维包、三拍停顿、连续发射、停顿时控制字变化、空包、停顿复位和复位拍发射。

SBY 报告的实际覆盖步数为 3 到 7。模式、编号和单拍行为为 3，复位或空包序列为 3 到 5，连续序列和三拍停顿为 7。步骤计数包含上电起点，复位拍记为第 0 步。

## 结构检查

`make struct` 调用 `scripts/check_reg_out.py`。该脚本会按 YAML 的 `from: [op_i]` 检查组合输出锥，因此可以检查 `AGU_COMB`。本模块没有寄存器输出性质需要额外扩展脚本。
