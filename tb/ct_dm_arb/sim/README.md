# `ct_dm_arb` 仿真验证环境

## 运行

```sh
make lint MODULE=ct_dm_arb RTL=tb/ct_dm_arb/sim/standin/ct_dm_arb.sv FORMAL_TB=build/none
COVER=0 make sim MODULE=ct_dm_arb RTL=tb/ct_dm_arb/sim/standin/ct_dm_arb.sv
make sim MODULE=ct_dm_arb RTL=tb/ct_dm_arb/sim/standin/ct_dm_arb.sv SEEDS=4
MODULE=ct_dm_arb python -B scripts/testplan.py check
```

接入被测 RTL 时省略 `RTL`。用 `SEED` 重放随机激励，用 `COVER=0` 跳过功能覆盖验收。
逐拍不一致时，`build/ct_dm_arb/sim/failure.json` 保存最近的端口记录。
`functional.json` 记录覆盖命中次数和断言前件命中次数。

## 逐拍检查

- `ct_dm_arb_stimulus.py` 提供 `Driver`。每份激励的 `directed(ports)` 返回 `(label, generator)`，生成器以 `Driver` 驱动每个时钟周期。用 `yield from d.cycle(..., expect={path: value})` 附上由 spec 手算的端口期望值，生成器恢复时会拿到该拍实际输出。配置事务保持到应答，SRAM 模型按实际宏访问更新数据。随机流至少 6,000 拍。
- `ct_dm_arb_env.py` 在记分板前逐拍检查四条环境假设，`ct_dm_arb_sva.sv` 独立监视。宽地址对齐只约束有效 core 请求。无效的 core 和 DMA 请求带随机字段，core 的提交仍按前一拍的请求判断。九段违规激励分别覆盖有效宽请求的奇地址、无前序请求的提交、已写 SRAM 字的返回错误、保持字段的四种变化，以及未对齐和未映射的地址。违规当拍继续比较仍有定义的位，复位的下一拍恢复完整检查。
- `ct_dm_arb_model.py` 文件开头记录输入采样表。模型从请求、提交和复位计算仲裁及访问，再用 SRAM 输入计算返回。每个 bank 只在片选有效时比较行地址和写使能，只在写访问时比较写掩码，写数据只比较掩码选中的 32 位字。窄读只比较地址所在的半行。
- `DMARB_WDONE` 通过上一拍 DMA 请求和授权检查完成脉冲。`DMARB_ONE` 将已提交的授权、配置访问和清零写转换为各 SRAM bank 的访问声明，检查同拍声明的唯一性。
- `DMARB_FULL_RATE` 通过输入请求占用的 bank 判断单独请求。`DMARB_FAIR` 用输入历史产生轮转检查时点，期间实际授权用于证明请求得到服务。
- `DMARB_CFG_BOUND` 用受理拍启动应答期限。`CFG_ACK` 用请求、复位和清零历史独立预测应答拍。`CFG_RDATA` 检查读应答以外的零值。
- `plan.yaml` 列出覆盖点、触发条件和预期结果。`ct_dm_arb_part1.py` 挂接第一部分的定向轨迹、端口采样和 6,000 拍随机组合。`ct_dm_arb_part1_cases.py` 描述各拍的请求和手算预期，覆盖以实际端口检查操作及后续读回。`ct_dm_arb_part1_subcycle.py` 在同一个边沿前多次采样 DMA 授权、片选和配置应答，并检查配置地址的环境监视条件。
- `standin/ct_dm_arb.sv` 提供可综合替身。清单的 `part: 0` 记录原有情形，`part: 1` 和 `part: 2` 指定新增情形的归属。

## 排除项

`CFG_RAZ_WI_1` 要求访问地址范围内未实现的偏移。本模块的所有合法对齐地址均已实现。控制寄存器未使用位的读零写忽略由 `CFG_RAZ_WI_2` 检查。
