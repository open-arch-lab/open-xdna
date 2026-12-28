# ct_decode 仿真验证

本环境按 [ct_decode 规范](../../../docs/spec/ct/ct_decode.md) 和 AIE2 指令集手册 `310c841` 检查单拍组合译码。唯一支持的参数为 `TIER2=0`。定向覆盖结果见[实测报告](coverage_report.md)，模板、位段和取值范围见[指令表](instruction_table.md)。

## 运行

在仓库根目录执行以下命令。`RTL` 指向独立替身，切换被测文件只需更换该路径。负例始终使用本目录的替身。

```sh
source scripts/env.sh
sim=tb/ct_decode/sim
rtl=$sim/standin/ct_decode.sv
make -C . lint MODULE=ct_decode RTL=$rtl FORMAL_TB=$sim PARAMS=TIER2=0 OUT=build/decoder
make -C . sim MODULE=ct_decode RTL=$rtl PARAMS=TIER2=0 SEED=1234 SEEDS=20 OUT=build/decoder
make -C . check-negative MODULE=ct_decode RTL=$rtl FORMAL_TB=$sim PARAMS=TIER2=0 SEED=1234 OUT=build/decoder
python -B $sim/dec_sweep.py
python -B $sim/instruction_table.py --check
python -B $sim/report_coverage.py build/decoder/sim \
    --same build/decoder/negative/baseline --different build/decoder/sim/seed_1235
```

`SEED` 控制随机输入和仿真上电值。首个种子写入 `OUT/sim/`，其余种子各用一个 `seed_<编号>/` 子目录。覆盖报告命令重放端口记录，核对相同种子、不同种子和三组单项缺失对照，再更新 `coverage_report.md`。上例用清洁替身复跑作为同种子对照。更新编码后运行不带 `--check` 的 `instruction_table.py` 重新生成指令表。

## 重新生成编码快照

`gen_isa_encoding.py` 从 `aie2-isa-spec` 仓库的 `model/include/aie2/encoding_tables.hpp` 读取原始编码表。脚本校验源文件的 SHA-256 和记录数后，覆盖同目录的 `isa_encoding_data.py`。仅在需要重建快照时，从仓库根目录运行以下命令，将 `ISA_SPEC_DIR` 指向本地手册仓库。

```sh
ISA_SPEC_DIR=../docs/aie2-isa-spec python -B tb/ct_decode/sim/gen_isa_encoding.py
```

## 采样与比较

`ct_decode_tb.sv` 只向被测单元传递 `TIER2` 和 `pkt_i[127:0]`。公共 `Bench` 在 0 ns 将测试时钟置低，换包后等待 1 ns 比较 19 个组合输出，再产生采样沿。包在采样沿前后保持稳定，`test_ct_decode.py` 读回输入并核对驱动值。下个包不依赖前一拍。模块没有复位、请求有效位、仲裁或内部状态。

- `ct_decode_env.sv` 用 §3.2 的低四位前缀独立求包长。每次越界，`DEC_ENV_LEN` 打印 `SVA ERROR DEC_ENV_LEN` 并累加，不终止。`LengthChecks` 逐拍核验长度、越界标志和累计次数，`SCOREBOARD=0` 时仍运行。8 种合法长度都要出现，7 种短包从第一位越界位到第 127 位逐位置 1，共 448 次。128 位没有更高位。
- 越界输入按 §3 只检查环境，不比较输出，不记正常包覆盖。长度合规时每拍检查 `sys_o.err`。模型判错时按 §7 只比较该位。其余包按 §§4.2、4.4 比较空闲值和使用中的字段。`_apply_idle_masks`、`_agu_masks` 列出忽略的位，`check_agrd` 另查三路指针和修饰寄存器地址相等，包括未规定编号的地址。
- `isa_encoding_data.py` 保存原始编码快照。`SOURCE_SHA256` 标识原始导入表。`isa_encoding.py` 按 §8.3 保留完整流写目标位，排除 `MOV_OR` 汇编别名。`dec_model.py` 用模板、固定位及全部操作数合法性选出唯一编码行，再按 `OPERAND_FIELDS` 重组字段。`dec_sweep.py` 穷举可能重叠的条件和寄存器编号。运行、制表和自检均只需本目录表数据。
- `dec_stimulus.py` 构造全模板、逐槽、逐寄存器、立即数边界及跨单元定向输入。另有不计入覆盖的随机回归，每种子至少 5,000 拍。`dec_coverage.py` 从已经比较的同拍引脚值判定命中，任一登记点缺失都失败。
- `standin/ct_decode.sv` 单独按位拆槽、译出控制字，未使用的载荷刻意保留非零值。常规构建不包含植错逻辑。`negative.py` 用公共 `faults.py` 构建一次，先跑清洁对照和关闭逐拍比较的监视对照，再逐项运行。每例须有唯一对应的 `AssertionError: scoreboard` 规则、指定端口、已定义字段差异和同包清洁样本。编译失败或其他报错均不算检出。

## 指令固定位和多槽寻址

`directed` 保留前 19,193 个定向包，在末尾追加两组输入。定向包总数为 24,950，功能覆盖的登记点和判定条件不变。以下序号从 0 开始，对应 `ct_decode_pins.jsonl.gz` 中的实测记录。

- 序号 19,193 至 24,774 由 `fixed_bit_packets` 生成。对 `dec_sweep.ROWS` 中的 607 个非别名编码行，取 `base(row)` 作为合法基值，按槽内位号从低到高依次翻转 `row.mask` 中的每一位。每次只改变一个固定位，保留原单槽模板及其余所有位。不同来源得到相同包值时，仍各保留一拍，共 5,582 拍。翻转后按新编码判断归属。Tier 1 比较全部有定义字段，保留编码和 Tier 2 只比较 `sys_o.err`。
- 序号 24,775 至 24,949 由 `multi_agu_packets` 生成。37 种至少包含两个寻址槽的模板均检查寄存器后自增，以及寄存器变址、二维、三维的轮换。三路同时寻址时，`p` 字段分别取 4、5、6，`m` 字段分别取 1、2、3，各通道轮换编号。9 种包含全部寻址槽的模板还轮流让一个槽空闲，另一个使用立即数。每个通道均检查 `agrd_o` 和 `agu_o` 的地址一致性，包括没有使用的地址字段。

例如，手册 §§4.4.1、4.4.2 中 `JZ` 的位 16 决定分支条件。序号 19,473 把 `lng=0x6` 变成 `0x10006`，应译为 `JNZ`。序号 20,599 则把 `RET` 的槽内位 7 从 0 改为 1，得到保留编码 `alu=0xb0`，应报错。

## 规则与检查

下表中参考模型函数位于 `dec_model.py`，比较和诊断位于 `test_ct_decode.py`，覆盖函数位于 `dec_coverage.py`。§8 的行为规则均由参考模型检查。环境规则由独立断言监视。

| 规则 | 主要检查 | 负例观察量 |
|---|---|---|
| DEC_ENV_LEN | `ct_decode_env.sv` 的 `DEC_ENV_LEN`、`LengthChecks` | 越界包的长度、原值、断言计数 |
| DEC_SLOT | `CatalogTemplate.match`、`decoded_slot` | 128 位包的长槽搬运丢失 |
| DEC_NO_TEMPLATE | `DecodeModel.comb`、`packet_hits` | 错收填充位为 1 的包 |
| DEC_IDLE | `_apply_idle_masks`、`IDLE` | 空操作误激活 ALU |
| DEC_TIER1 | `_catalog_row`、`instruction_hits` | 错拒 `PADDB_sp_imm` |
| DEC_TIER2 | `decode_slot`、`packet_hits` | 错收向量加法 |
| DEC_RESERVED | `row_legal`、`register_hits` | 错收全零 `mv` |
| DEC_ERR_ALL | `DecodeModel.comb`、`packet_hits` | 忽略 `lng` 旁非法 `nop` |
| DEC_SREG | `reg6`、`reg7`、`reg7_mem`、`reg7_mova` | `CORE_ID` 源寄存器类别 |
| DEC_RD | `_set_rd`、`read_sources` | 间接跳转指针编号 |
| DEC_AGU | `address`、`_agu_masks`、`check_agrd`、`limits` | 栈指针步进符号扩展 |
| DEC_ALU | `_scalar_control`、`instruction_hits` | 加法负立即数 |
| DEC_MOV | `_move`、`instruction_hits` | `mov.d6` 的延迟 |
| DEC_MOVA | `decode_slot`、`instruction_hits` | 11 位立即数符号 |
| DEC_BR | `_scalar_control`、`instruction_hits` | 间接 `jl` 的链接位 |
| DEC_LS | `_memory`、`memory_hits` | 通道 0 半字存储方向 |
| DEC_VSEL | `_vsel_from_w5`、`view` | 128 位加载的高半选择 |
| DEC_VRD | `_set_vrd_rs`、`memory_hits` | `MCD` 的向量源使能 |
| DEC_VMOV | `_set_vmov`、`instruction_hits` | `wh` 到 `q` 的源旁路 |
| DEC_LOCK | `_scalar_control`、`instruction_hits` | 条件锁号 63 |
| DEC_STREAM | `decode_slot`、`memory_hits` | 控制包头的 TLAST 低位 |
| DEC_SCD | `decode_slot`、`memory_hits` | `vmov.lo` 的高半清零位 |
| DEC_SYS | `_scalar_control`、`instruction_hits` | `event #3` 的独热码 |
| DEC_IEV | `decode_slot`、`packet_hits` | 同拍流读写事件 |

## 复查证据

- `ct_decode_env.json` 分列正常和越界的各长度计数，并保存每次越界的实测包。`ct_decode_coverage.json` 分列激励、非零掩码的端口比较数、命中次数及首个见证。`ct_decode_pins.jsonl.gz` 按见证序号保存定向和违规样本，越界时输出集为空。
- `report_coverage.py` 生成 `ct_decode_controls.json`，检查截短、逐项移除和单拍补回的结果。
- `OUT/negative/ct_decode_negative.json` 保存每例实测输入、清洁样本序号、模型值、实际值、比较掩码、目标字段和差异位。`baseline/`、`monitor/`、`fault<编号>/` 中的 `run.log` 与 `results.xml` 可核对逐例诊断。
