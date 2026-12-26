# `oxd_starve` 动态验证

本环境依据 [`oxd_starve` 规格](../../../docs/spec/util/oxd_starve.md)、YAML 端口定义和共同约定编写。参考模型只从端口及其历史值重建连续等待计数，复位首拍以前的输出不比较。撤销、服务、复位和环境违规服务之后都追加至少 `LIMIT+1` 拍等待，确保 `force_o` 的早一拍、晚一拍、回绕和不清零都能在端口上显现。

## 运行

```sh
make sim MODULE=oxd_starve
make sim MODULE=oxd_starve RTL=tb/oxd_starve/sim/standin/oxd_starve.sv \
    DEFINES=OXD_STARVE_FAULT_BANK SEEDS=20
python -B tb/oxd_starve/sim/negative.py
```

`functional.json` 输出在 `build/oxd_starve/sim/functional.json`。`negative.py` 编译一次错误替身，随后并行运行 7 个故障。复位拍的 `wait_i` 和 `served_i` 都随机驱动，活动拍满足 `STARVE_ENV_SERVED`，另有一拍故意违规并继续比较定义输出。

## 文件与规则

- `starve_model.py` 实现统一的 `comb(inputs)` 和 `step(inputs)` 接口。
- `starve_stimulus.py` 生成定向、每种子 5000 拍以上的约束随机和违规激励。
- `starve_coverage.py` 登记 12 个具名覆盖点，包括撤销后和违规服务后的完整重等待观察。
- `oxd_starve_sva.sv` 绑定 `STARVE_ENV_SERVED` 和 `STARVE_FORCE`。行为断言失败打印 `SVA STARVE_FORCE` 并 `$fatal`，环境违规打印 `SVA ERROR STARVE_ENV_SERVED` 并计数。
- `oxd_starve_tb.sv` 实例化参数化 DUT 并导出断言计数。
- `standin/oxd_starve.sv` 提供 7 个错误版本，覆盖撤销不清零、单点不清零、计满回绕、复位不清零以及 force 早、晚和单周期。负测不向测试或模型传递错误编号，只从失败行提取全部规则名。
- `tb/lib/sim/bench.py` 负责时钟、上电、逐拍模型比较，按输出分别跳过未定义值，`cover.py` 负责覆盖登记、断言触发和 JSON，`faults.py` 负责参数化错误替身编译、基线运行、并行运行和逐行规则诊断。
