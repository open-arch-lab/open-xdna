# oxd_starve 形式验证

本目录按 `docs/spec/util/oxd_starve.md` 和 YAML 接口规范检查 `oxd_starve` 的端口行为。检查器只读取端口信号和由端口历史计算的参考计数器，使用同步上升沿立即断言。

## 运行

```sh
make formal MODULE=oxd_starve
make formal MODULE=oxd_starve RTL=tb/oxd_starve/formal/standin/oxd_starve.sv
python -B tb/oxd_starve/formal/negative.py
python -B tb/lib/formal/check_reg_out_examples.py
```

`run.sby` 的 `prove` 任务对两条行为规则使用 ABC PDR，均为无界证明，并用 `NO_ENV_ASSUME` 让所有输入保持自由。`cover` 任务用 Boolector 深度 22 检查第 8 节的三个服务拍、`STARVE_COUNT` 的三种清零条件、计满后连续保持、服务后下一拍重启和复位覆盖。`STARVE_ENV_SERVED` 作为复位解除后的环境假设只约束 `rst_n=1`，也可用监视宏检查，负向回归确认非法输入会被它检出。

## 文件

- `checks.sv` 逐拍参考模型、规则断言、环境假设和覆盖点。
- `run.sby` 无界证明和覆盖任务，使用 `@SOURCES@`、`@PARAMS@` 与 `@DEFINES@`。
- `standin/oxd_starve.sv` 可综合替身，提供计数、复位和强制输出植错宏。
- `negative.py` 列出十一个植错，公共运行逻辑在 `tb/lib/formal/faults.py`。
- `tb/lib/formal/reset_history.sv` 共用同步复位历史逻辑。
