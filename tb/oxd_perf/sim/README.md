# oxd_perf 仿真验证环境

依据 `docs/spec/common/oxd_perf.md`、`docs/spec/common/yaml/oxd_perf.yaml` 和
`docs/spec/conventions.md`，环境覆盖计数器、事件选择、比较脉冲以及配置口规则。

## 文件和运行

- `perf_model.py` 是逐拍参考模型，区分受理拍和应答拍，并在环境假设违规后按规范停止比较。
- `perf_stimulus.py` 生成定向事件、寄存器读写、复位、违规和分段随机激励。随机段每段重新选择事件组，事件编号只用 1 到 127。
- `perf_coverage.py` 从定向记录和模型重放登记功能覆盖点。`test_oxd_perf.py` 运行激励，检查逐拍结果并写出 `functional.json`。
- `oxd_perf_sva.sv` 检查 `PERF_ENV_EVT0`，配置口通用检查由 `tb/lib/sim/cfg_port_sva.sv` 提供。
- `standin/oxd_perf.sv` 是可综合替身，错误通过 `+fault=N` 选择。`negative.py` 用公共 `run_cases` 检查替身错误。

默认参数运行 `make MODULE=oxd_perf sim PARAMS='NUM_CNT=4'`。`NUM_CNT=2` 同样运行，
未实现计数器的地址也会读写。配置口断言可用 `+sva=CFG_ACK`、`+sva=CFG_RDATA`、
`+sva=CFG_ENV_HOLD`、`+sva=CFG_ENV_ADDR` 或 `+sva=PERF_ENV_EVT0` 选择，省略时启用全部。
`SCOREBOARD=0` 关闭逐拍比较，只保留激励、断言和记录，配置口及环境假设的植错以此证明
断言独立有效。

定向激励包含事件 0 的启动、停止和清零选择，启停同拍、连续和单拍事件、计数写与清零及
加一同拍、比较值相等和回绕、寄存器全 1 读回、同一访问紧随应答重复、应答拍复位以及每个
事件编号和未实现地址。随机激励每段独立选择事件有效率和配置访问率，也独立改变复位概率。
违规激励分别触发 `PERF_ENV_EVT0`、`CFG_ENV_ADDR` 和 `CFG_ENV_HOLD`，违规后保持至少五拍再复位。

## 规则与检查

| 规则 | 逐拍比较 | 断言 | 覆盖点 |
| --- | --- | --- | --- |
| `PERF_ENV_EVT0` | — | `oxd_perf_sva.sv:a_PERF_ENV_EVT0` | `start_0`、`stop_0`、`clear_0` |
| `PERF_RUN` | `match_o`、`cfg_rdata_o` | — | `reset`、`select_write`、`select_write_with_start`、`same_event`、`stop`、`start`、`start_and_stop`、`hold_1`、`hold_0` |
| `PERF_INC` | `match_o`、`cfg_rdata_o` | — | `same_one_beat`、`same_many_beats`、`different` |
| `PERF_COUNT` | `match_o`、`cfg_rdata_o` | — | `reset`、`write`、`clear`、`increment`、`hold`、`write_clear_increment`、`wrap` |
| `PERF_MATCH` | `match_o` | — | `increment`、`wrap`、`write_equal`、`clear_equal` |
| `PERF_REG` | `cfg_rdata_o` | — | `ones_read_<offset>`，`NUM_CNT=2` 时 `absent_write_<offset>`、`absent_read_<offset>` |
| `PERF_SPAN` | `match_o`、`cfg_rdata_o` | — | `1`、`2`、`100` |
| `PERF_NO_LOOP` | — | — | 无运行时覆盖点，由综合检查负责 |
| `CFG_ACK` | `cfg_ack_o` | `tb/lib/sim/cfg_port_sva.sv` 的 `CFG_ACK` 断言 | `fixed`、`reset_on_ack` |
| `CFG_ONCE` | `cfg_ack_o`、`cfg_rdata_o` | — | `next_beat_new`、`next_beat_same`、`reset_after_ack`、`after_idle` |
| `CFG_RDATA` | `cfg_rdata_o` | `tb/lib/sim/cfg_port_sva.sv` 的 `CFG_RDATA` 断言 | `nonzero`、`write_ack`、`ack_in_reset` |
| `CFG_ENV_HOLD` | — | `tb/lib/sim/cfg_port_sva.sv` 的环境监视 | `ack_beat`、`withdrawn_in_reset` |
| `CFG_ENV_ADDR` | — | `tb/lib/sim/cfg_port_sva.sv` 的环境监视 | `first`、`last` |
| `CFG_RAZ_WI` | `cfg_ack_o`、`cfg_rdata_o` | — | `write_<offset>`、`read_<offset>` |

`perf_coverage.py` 只接受定向和违规记录，随机记录不会命中覆盖点。`test_oxd_perf.py`
在结束时检查逐拍输出、断言触发计数、环境违规计数和覆盖 JSON。

## 植错清单

| 编号 | 规则 | 条件和错误 |
| ---: | --- | --- |
| 1 | `PERF_RUN` | 计数器 0 停止时的启动事件被忽略 |
| 2 | `PERF_RUN` | 计数器 1 的停止事件使 `run` 保持为 1 |
| 3 | `PERF_RUN` | 计数器 0 运行时改写选择寄存器仍保持运行 |
| 4 | `PERF_COUNT` | 计数器 0 为 5 时清零事件改为加一 |
| 5 | `PERF_INC` | 计数器 1 为 9 时漏掉一次加一 |
| 6 | `PERF_COUNT` | 计数器 0 写入 9 时错误地写入 10 |
| 7 | `PERF_MATCH` | 非零加一结果等于比较值时不产生脉冲 |
| 8 | `CFG_ACK` | 清零寄存器写入的应答拍不应答 |
| 9 | `CFG_ACK` | 每次复位的第一个复位拍产生一次无请求应答 |
| 10 | `CFG_RDATA` | 清零寄存器写应答带非零数据 |
| 11 | `PERF_REG` | 计数器 1 读返回按位取反的数据 |
| 12 | `PERF_COUNT` | `NUM_CNT=2` 时未实现地址写入改动计数器 0 |
| 13 | `PERF_COUNT` | 写、清零、加一同拍时丢失计数写 |
| 14 | `PERF_MATCH` | 比较值写入相等时错误产生脉冲 |
| 15 | `PERF_INC` | 计数器 0 同事件首次加一被漏掉 |
| 16 | `PERF_COUNT` | 计数器 0 非零后复位不清零 |
| 17 | `CFG_RDATA` | 复位后第二个无应答拍带非零数据 |
| 18 | `PERF_RUN` | `PERFORMANCE_CONTROL2` 写错误清零运行状态 |
| 19 | `CFG_RAZ_WI` | `NUM_CNT=2` 时未实现地址读返回非零 |
| 20 | `CFG_ONCE` | 计数器写访问在应答后紧随的相同访问上多加 1 |
| 21 | `PERF_REG` | 计数器 0 比较值写全 1 后被清成 0 |

`negative.py` 编译 `NUM_CNT=4` 和 `NUM_CNT=2` 两组替身，分别运行 19 个和 2 个植错，
其中 4 个配置口植错关闭逐拍比较，只由 `CFG_ACK` 或 `CFG_RDATA` 断言检出。`NUM_CNT=2` 和 `NUM_CNT=4` 均运行同一套规则，
配置口断言在合法流中有有效触发记录。
