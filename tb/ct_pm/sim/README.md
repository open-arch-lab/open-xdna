# ct_pm 第二段仿真验证

本目录在第一段逐拍模型和存储宏测试平台上增加功能覆盖、端口 SVA 和植错负测。

## 文件和运行命令

- `pm_coverage.py` 从 `Bench.records` 的 `inputs`、`expected` 和 `actual` 记录计算 JSON 覆盖。测试会把结果写入 `functional_coverage.json`，也可直接运行 `python3 -B tb/ct_pm/sim/pm_coverage.py`。
- `ct_pm_sva.sv` 通过 `bind` 只连接 `ct_pm` 端口。默认检查全部规则，单规则运行使用 `+sva=PM_GRANT` 形式的 plusarg。
- `negative.py` 编译 `standin/ct_pm.sv` 的故障库，先运行无错替身，再运行 34 个故障。scoreboard 关闭的用例仍由选中的 SVA 报告失败。
- `../mutants.py` 是 34 个故障编号到规则名的目录，故障选择只发生在替身和负测脚本中。
- `ct_pm_tb.sv` 提供 1024 行、每行 128 位的存储宏模型，不例化 `oxd_sram`。

常用命令如下。

```sh
source scripts/env.sh
make lint MODULE=ct_pm RTL=tb/ct_pm/sim/standin/ct_pm.sv
SEEDS=20 make sim MODULE=ct_pm RTL=tb/ct_pm/sim/standin/ct_pm.sv
SEEDS=100 make sim MODULE=ct_pm RTL=tb/ct_pm/sim/standin/ct_pm.sv
python3 -B tb/ct_pm/sim/negative.py
make check-negative MODULE=ct_pm RTL=tb/ct_pm/sim/standin/ct_pm.sv
```

SVA 单规则回归由 runner 复用已经编译的 `ct_pm_tb`，给仿真进程增加例如 `+sva=PM_CFG_WR`。覆盖 JSON 的 `prefix` 字段分别保存完整定向记录前 10、100、500 拍的实际命中点数。

## 规则和检查

| 规则 | 端口检查或覆盖条件 |
| --- | --- |
| PM_GRANT | 取指、程序配置、清零和无 grant 的存储宏选择及地址 |
| PM_RDY | 复位后第一拍、清零期间和强制配置拍的 ready |
| PM_STARVE | 达到等待阈值的程序配置受理 |
| PM_FETCH | 取指受理后一拍的 `pm_rvalid_o` |
| PM_CFG_WR | 接受拍的选中字写掩码和写数据，以及两拍后应答 |
| PM_CFG_RD | 接受拍的读选择，以及两拍后应答 |
| PM_ZERO | 每个连续清零 grant 都是全字零写 |
| PM_ZERO_REG | `MEMORY_CONTROL` 访问应答 |
| PM_ZERO_WAIT | 清零输出存在时待处理程序请求不取得程序 SRAM grant |
| PM_RST | 复位拍 `sram_ce_o=0` |
| PM_RST_MID | 运行中首个复位拍的 `sram_ce_o`、取指返回保持和未完成配置应答中止 |
| CFG_ENV_HOLD、CFG_ENV_ADDR | 配置字段保持和有效地址环境 |

SVA 每条规则都有 seen 计数和 `final` 检查。`PM_RST_MID` 使用同步采样的 `prev_rst_n_q`，复位拍也逐拍比较 `pm_rdy_o`，期望值由复位前寄存器状态计算。

## 未定义字段

模型和 scoreboard 只比较规格定义的字段。没有 SRAM grant 时跳过 `sram_we_o`、`sram_addr_o`、`sram_wmask_o`、`sram_wdata_o`。取指和程序配置读 grant 的写掩码、写数据也跳过。程序配置写只比较选中字的写掩码和写数据，清零 grant 比较完整 `4'b1111` 和全零写数据。`pm_rdy_o`、`pm_rvalid_o`、`pm_rdata_o`、`cfg_ack_o`、`cfg_rdata_o` 始终按模型逐拍比较。

## 结果格式

覆盖结果是 JSON，包含每个点的规则名、条件、总命中数、定向与随机命中数和行内字集合，并包含 10、100、500 拍前缀统计。负测逐行打印 `fault NN: detected`，最后输出 `negative PASS 34/34`。SVA 失败打印 `SVA ERROR <规则名>`，seen 缺失打印 `SVA <规则名> unseen`。
