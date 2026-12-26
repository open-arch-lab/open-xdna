# `ct_align` 形式验证环境

## 文件和命令

- `checks.sv` 按端口计算包长、完整性和包内容，并绑定 `ALIGN_LEN`、`ALIGN_OK`、`ALIGN_PKT`、`ALIGN_INVALID` 四条断言。`CT_ALIGN_COVER_TASK` 下的生成语句提供全部覆盖点。
- `standin/ct_align.sv` 是可综合的组合替身，植错只在替身宏中生效。`run.sby` 有 `prove`、8 个按起点拆分的 `cover_ok`、`cover_pkt` 和 `cover_invalid` 任务，`negative.py` 运行 12 个植错。

```sh
make lint MODULE=ct_align RTL=tb/ct_align/formal/standin/ct_align.sv
make formal MODULE=ct_align RTL=tb/ct_align/formal/standin/ct_align.sv
make check-negative MODULE=ct_align RTL=tb/ct_align/formal/standin/ct_align.sv SIM_TB=tb/ct_align/formal
```

## 规则和证明

`prove` 任务用 `abc pdr` 做组合无界证明，`ALIGN_LEN` 检查前缀到 2、4、6、8、10、12、14、16 B 的映射，`ALIGN_OK` 检查第 0 块有效且包完整或第 1 块也有效，`ALIGN_PKT` 检查有效包的移位内容、长度和高位清零，`ALIGN_INVALID` 检查包完全在第 0 块内时第 1 块的内容和有效位无影响。四条断言均在任意输入下成立，不使用环境假设。

手册 §3.2.1 的 16 个前缀逐项核对为 `0/2/4/6/8/a/c/e→16`、`1→2`、`3→8`、`5/d→6`、`7→12`、`9→4`、`b→10`、`f→14`。覆盖任务用 `smtbmc boolector`，深度 4，8 个 `cover_ok` 任务分别到达 65、65、64、64、64、64、64、64 个点，`cover_pkt` 到达 64 个点，`cover_invalid` 到达 4 个点，共 582 个点，均在第 0 步。

`negative.py` 的 12 个错误版本按规则分为 `ALIGN_LEN` 2 个、`ALIGN_OK` 2 个、`ALIGN_PKT` 4 个、`ALIGN_INVALID` 4 个，均由对应正式断言检出。
