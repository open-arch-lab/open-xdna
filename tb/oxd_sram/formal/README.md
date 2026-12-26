# `oxd_sram` 形式验证环境

本目录包含端口历史检查模块 `checks.sv`、输入历史覆盖模块 `checks_cover.sv`、
SBY 任务表 `run.sby`、可综合替身 `standin/oxd_sram.sv` 和植错回归
`negative.py`。公共植错运行器在 `tb/lib/formal/faults.py` 中。运行前执行
`source scripts/env.sh`。

## 运行

```sh
make lint MODULE=oxd_sram RTL=tb/oxd_sram/formal/standin/oxd_sram.sv
make formal MODULE=oxd_sram RTL=tb/oxd_sram/formal/standin/oxd_sram.sv
make check-negative MODULE=oxd_sram SIM_TB=tb/oxd_sram/formal
```

`run.sby` 用 `bit0` 到 `bit127` 定义 128 个数据位任务。每个任务给检查模块
传入 `BIT_INDEX`，`row` 是无初值、保持不变的任意行，因此每个任务覆盖所有行。
默认组运行 `bit0`、`bit31`、`bit32`、`bit63`、`bit64`、`bit95`、`bit96` 和
`bit127` 共 8 位。全部位可以这样运行

```sh
make formal MODULE=oxd_sram TASKS="$(printf 'bit%d ' {0..127})"
```

每个数据位任务使用 `abc pdr` 做无界证明。`SRAM_RD` 检查已写位读回最后写入值。
`SRAM_WR` 在最后一次写入后又发生其他写入时检查同一内容仍被保持。
`SRAM_IDLE` 在最后一次写入后出现 `ce_i=0,we_i=1` 时检查内容仍被保持。
三条断言都只使用端口历史和选定行的参考值，没有环境假设。在替身上，单个 `DEPTH=512`
位任务用 `FORMAL_JOBS=1` 实测 13.6 秒，默认 8 位组加覆盖用
`FORMAL_JOBS=4` 实测 45.1 秒。`DEPTH=1024` 的默认 8 位组加覆盖用 4 路实测 97.1 秒，
其中覆盖点最大到达步数为 4。按上面命令在 `DEPTH=512`、4 路运行全部 128 位实测
603.56 秒，128 个任务全部通过。`DEPTH=1024` 默认组的覆盖点最大到达步数也是 4。

## 覆盖

`cover` 任务使用 `smtbmc --nomem boolector`。覆盖模块只保存输入历史，
`prep` 后删除 `rdata_o` 的输出扇出并清理存储内容。覆盖点对应 spec 第 8 节
的情形如下

- `cover_wr_mask_0` 到 `cover_wr_mask_15` 覆盖 16 种写掩码。
- `cover_wr_first_row` 和 `cover_wr_last_row` 覆盖首行、末行的非空写入。
- `cover_wr_same_row` 覆盖同一行的连续写入和不同掩码。
- `cover_rd_after_wr` 覆盖写后立即读同一行。
- `cover_rd_other_row` 覆盖已写过的两个不同的行连续读取。
- `cover_rd_partial_row` 覆盖只写过部分掩码的行读取。
- `cover_idle_we` 覆盖空闲写使能后读取已写行。

`negative.py` 先证明无错替身，再运行 9 个植错版本，并按 `SRAM_RD`、`SRAM_WR`
或 `SRAM_IDLE` 断言名核对反例。支持 spec 规定的 `DEPTH=512,ADDR_W=9` 和
`DEPTH=1024,ADDR_W=10` 两组参数。
