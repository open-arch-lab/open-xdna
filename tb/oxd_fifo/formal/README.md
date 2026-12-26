# `oxd_fifo` 形式验证环境

本目录包含端口级检查模块 `checks.sv`、SBY 任务表 `run.sby`、可综合替身
`standin/oxd_fifo.sv` 和植错回归 `negative.py`。运行前执行 `source scripts/env.sh`。

## 运行

```sh
make lint MODULE=oxd_fifo RTL=tb/oxd_fifo/formal/standin/oxd_fifo.sv
make formal MODULE=oxd_fifo RTL=tb/oxd_fifo/formal/standin/oxd_fifo.sv
python3 -B tb/oxd_fifo/formal/negative.py
```

`run.sby` 有五个任务，各自用宏只读入 `checks.sv` 中自己的一部分：

- `control`：`FIFO_COUNT`、`FIFO_READY`、`FIFO_VALID`、`FIFO_FULL`、`FIFO_HOLD`（`out_valid_o`）、`FIFO_RATE`。
  只用由端口握手推出的项数，不涉及数据，用 `abc pdr` 做无界证明。
- `data0`、`data1`、`data2`：`FIFO_DATA`、`FIFO_HOLD`（数据）。任选一次写入、任选一位来跟踪，用 `abc pdr`
  做无界证明。`WIDTH` 为 13、33 时三个任务各管位号除以 3 的一种余数，合起来是全部的位；`WIDTH` = 512 时
  只证明第 0、255、511 位，其余各位由动态验证逐位比较。
- `cover`：深度 40，确认下面的情形都能到达。

`FIFO_UPDATE` 由 `FIFO_COUNT` 和 `FIFO_DATA` 一起证明。除选定跟踪对象的常量外没有使用假设。

覆盖点逐条对应规格第 8 节，注释写明是哪一条。

植错回归先证明无错替身，再按断言名筛选反例。形式任务支持 WIDTH=13/33/512、
DEPTH=2/3/4/5/16、LAT=1/2 且 LAT 小于 DEPTH 的全部 27 组参数。
