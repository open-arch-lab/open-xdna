# `ct_align` 仿真环境

## 文件与运行

- `align_model.py` 是按包首半字前缀和有效位计算 `ok_o`、`len_o`、`pkt_o` 的参考模型。
- `align_stimulus.py` 产生 16 个前缀、8 个起点和 4 种有效位的定向向量，
  并产生每个种子 5000 拍的随机向量。定向内容包含全零、全一、包内/包外单独置位、
  包后置位和 16 个互不相同的半字。
- `ct_align_tb.sv` 提供测试时钟和 DUT 顶层端口，`ct_align_sva.sv` 在时钟沿独立采样断言并统计触发次数。
- `align_coverage.py` 从非随机记录登记功能覆盖，`coverage.json` 由测试结束时写出。
- `standin/ct_align.sv` 是可综合替身，`negative.py` 用 `DIRECTED_ONLY=1` 只用定向向量逐个检出植错。

真实 RTL 使用 `make sim MODULE=ct_align RTL=rtl/ct/ct_align.sv SEEDS=20`，替身使用
`make sim MODULE=ct_align RTL=tb/ct_align/sim/standin/ct_align.sv SEEDS=20`。
负测使用
`make check-negative MODULE=ct_align RTL=tb/ct_align/sim/standin/ct_align.sv \
FORMAL_TB=tb/ct_align/sim`。

## 规则检查对应关系

| 规则 | 逐拍比较 | 断言 | 覆盖点 |
| --- | --- | --- | --- |
| `ALIGN_LEN` | `len_o` 在 `ok_o` 为 1 时比较 | `a_ALIGN_LEN` | `prefix{p}_offset{o}` |
| `ALIGN_OK` | `ok_o` 每拍比较 | `a_ALIGN_OK` | 长度、起点、有效位、`end_block0`、`over_2b` |
| `ALIGN_PKT` | `pkt_o` 在 `ok_o` 为 1 时比较 | `a_ALIGN_PKT` | 每种长度的完整、跨块、包后非零 |
| `ALIGN_INVALID` | 无效块变化仍比较 `ok_o` 和有效输出 | — | 无效块随机、全一、有效位变化 |

`+sva=ALIGN_LEN`、`+sva=ALIGN_OK`、`+sva=ALIGN_PKT` 只启用对应断言，
`SCOREBOARD=0` 关闭逐拍比较而保留断言。

## 植错

| 编号 | 规则 | 情形 |
| ---: | --- | --- |
| 1 | `ALIGN_LEN` | 前缀 1、任意起点译成错误包长 |
| 2 | `ALIGN_LEN` | 前缀 7、起点 0 译成错误包长 |
| 3 | `ALIGN_OK` | 前缀 1 且第 0 块无效时给出完整 |
| 4 | `ALIGN_OK` | 前缀 2、起点 7 时忽略第 1 块有效位 |
| 5 | `ALIGN_PKT` | 前缀 3、起点 0 的包外高位错误 |
| 6 | `ALIGN_PKT` | 前缀 5、起点 0 的包内位错误 |
| 7 | `ALIGN_PKT` | 前缀 9、起点 0 的包外高位错误 |
| 8 | `ALIGN_INVALID` | 第 1 块无效时其内容影响输出 |
| 9 | `ALIGN_INVALID` | 第 1 块有效位影响完整落在第 0 块的包 |
| 10 | `ALIGN_PKT` | 前缀 2、起点 2 取相邻半字 |
| 11 | `ALIGN_PKT` | 前缀 4、起点 0 丢失最后半字 |
| 12 | `ALIGN_PKT` | 前缀 6、起点 7 跨块包内容错误 |
