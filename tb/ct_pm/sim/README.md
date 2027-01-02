# ct_pm 仿真验证

本目录提供 `ct_pm` 的端口参考模型、逐拍激励、功能覆盖、端口 SVA 和存储宏测试平台。模型只使用端口输入和已定义的输出字段，测试平台的存储宏为 1024 行、每行 128 位，不例化 `oxd_sram`。

## 文件与命令

- `pm_model.py` 实现同步复位、取指、程序配置读写、`MEMORY_CONTROL` 和 1024 拍清零的参考状态机。
- `pm_stimulus.py` 生成定向与每个种子至少 5000 拍的约束随机记录。记录包含配置字段保持、八次背靠背配置突发、持续取指、第一行和最后一行边界、等待 2 到 14 拍、STARVE_LIMIT=16、清零边界和复位边界。
- `pm_coverage.py` 从独立 `Bench.records` 统计 45 个带规则名的 JSON 覆盖点，定向命中与随机命中分别记录。
- `ct_pm_sva.sv` 通过 `bind` 连接端口。`+sva=规则名` 可选择单条规则，`seen` 计数和 `final` 检查保证规则实际触发。
- `ct_pm_tb.sv` 提供存储宏行为模型。
- `standin/ct_pm.sv` 是可综合的无错替身，`negative.py` 仅用于选择替身故障和检查负测结果。

```sh
source scripts/env.sh
make lint MODULE=ct_pm RTL=tb/ct_pm/sim/standin/ct_pm.sv
SEEDS=20 make sim MODULE=ct_pm RTL=tb/ct_pm/sim/standin/ct_pm.sv
SEEDS=100 make sim MODULE=ct_pm RTL=tb/ct_pm/sim/standin/ct_pm.sv
python3 -B tb/ct_pm/sim/negative.py
make check-negative MODULE=ct_pm RTL=tb/ct_pm/sim/standin/ct_pm.sv
```

仿真输出 `functional_coverage.json` 和逐拍 `cycle_report.json`。失败记录包含输入、模型期望和 DUT 端口值。

## 规则映射

| 规则 | 模型和覆盖检查 |
| --- | --- |
| PM_GRANT | 复位、无访问、取指、程序配置和清零的 SRAM 仲裁及地址 |
| PM_RDY | 复位后第一拍、清零期间和 STARVE_LIMIT=16 强制配置拍 |
| PM_STARVE | 连续取指达到等待上限后的配置使用拍 |
| PM_FETCH | 取指使用后下一拍的返回有效和数据 |
| PM_CFG_WR | 四个字的写掩码、选中字写数据、写后应答 |
| PM_CFG_RD | 四个字的读地址、存储宏使用和读应答 |
| PM_ZERO | 清零期间每拍写全 128 位零 |
| PM_ZERO_REG | `MEMORY_CONTROL` 清零前、清零中和清零后的读写 |
| PM_ZERO_WAIT | 清零期间受理的程序读写在清零结束后才取得程序 SRAM |
| PM_CFG_BOUND | 配置请求的最大等待和取指间断后的使用 |
| PM_FETCH_LOSS | 连续取指和连续配置读写都保持有效，两次 SRAM 不可用的取指拍至少相隔 STARVE_LIMIT+3 拍 |
| PM_RST | 同步复位拍的 SRAM 关闭和连续复位输出 |
| PM_RST_MID | 取指或配置未完成时进入复位的边界行为 |
| CFG_ENV_HOLD、CFG_ENV_ADDR | 受理到应答期间字段保持及合法对齐地址 |

覆盖点由记录中的端口现象计算。`37_PM_ZERO_LAST_WRITE` 在地址 1023 的全字零写同拍发起 bit0=1 控制写，并检查不出现第二次清零及下一次访问应答。`38_PM_ZERO_LAST_READ` 在同一最后行周期发起状态读，检查后续应答为 zero bit=1，并在清零完成后再次读回 0。`39_PM_GRANT_BOUNDARY_CFG_WAIT` 检查第一行和最后一行取指与已有配置等待同拍，`40_PM_STARVE_BOUNDARY_WORD` 检查第一个字和最后一个字的强制服务，`41_PM_CFG_WR_ROW0_WORD1` 检查 word1 单字掩码以及 word0 写前写后相同，`42_PM_CFG_RD_LAST_WORD2` 检查最后一行 word2 返回自身值。`43_PM_ZERO_END_FETCH_READ` 与 `44_PM_ZERO_END_FETCH_WRITE` 分别要求清零期间受理的读写在结束后的第一拍与取指竞争。配置 grant 明确排除清零写。清零等待点同时要求请求在清零期间被受理且相应读写 grant 出现在清零最后一拍之后。配置边界间断点要求取指间断位于受理和 SRAM 使用之间。取指损失点要求读、写各有连续配置区间并从记录中计算拒绝取指拍的间隔。

## 未定义字段比较策略

没有 SRAM grant 时跳过 `sram_we_o`、`sram_addr_o`、`sram_wmask_o` 和 `sram_wdata_o`。取指和程序配置读 grant 时，写掩码和写数据未定义并跳过。程序配置写只比较选中字的掩码和数据，清零写比较完整 `4'b1111` 和全零 128 位数据。`sram_ce_o`、`pm_rdy_o`、`pm_rvalid_o`、`pm_rdata_o`、`cfg_ack_o` 和 `cfg_rdata_o` 逐拍比较。

复位采用同步采样读法。上电到首个复位沿不比较，首个复位拍只强制 `sram_ce_o=0`，连续复位后检查不活动输出，复位后的第一拍检查 `pm_rdy_o=0`。复位低电平不额外施加组合 ready 约束。

## 结果格式

覆盖 JSON 的每个点包含 `rule`、`condition`、`hits`、`directed_hits` 和 `random_hits`，并列出定向缺失点。SVA 失败输出 `SVA ERROR <规则名>`，seen 缺失输出 `SVA <规则名> unseen`。负测输出每个替身选择对应的检测规则和最终汇总。
