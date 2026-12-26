# `oxd_rr_arb` 形式验证环境

文件包括 `checks.sv` 端口级参考模型、`standin/oxd_rr_arb.sv` 可综合替身、
`run.sby` 任务表和 `negative.py` 植错回归。检查模块只引用端口和复位历史，
并通过 `bind` 接到被测模块。

## 运行

```sh
source scripts/env.sh
make formal MODULE=oxd_rr_arb RTL=rtl/util/oxd_rr_arb.sv
python3 -B tb/oxd_rr_arb/formal/negative.py
make lint MODULE=oxd_rr_arb RTL=tb/oxd_rr_arb/formal/standin/oxd_rr_arb.sv
```

`run.sby` 的 `prove` 用 ABC PDR 无界证明 `RR_ANY`、`RR_PICK`、`RR_PTR` 和
索引规则，`safety` 在没有 `RR_ENV_ADV` 假设时证明 `RR_ANY`、`RR_PICK_ONEHOT`
和 `RR_PICK_REQ`，`fair` 在有环境假设时证明 `RR_FAIR`，`cover` 在深度 8
检查第 8 节的覆盖情形。N=25 的 `RR_FAIR` 使用独立任务，N≤5 才检查连续
N 拍全请求且胜者各不相同的覆盖情形。

`RR_PICK` 用参考模型指针推出下一位胜者并比较 `gnt_o` 和 `idx_o`。
`RR_PTR` 从已经观察到的 `gnt_o` 和 `adv_i` 推出指针，再比较下一次选择。
两个指针来源独立，前者检查行为模型，后者检查输出历史是否自洽。

植错回归先证明无错误替身，再在 N=4 和 N=5 检查每个错误版本，包括输出
索引、无采用时指针更新、边界胜者指针、复位指针、违规环境下的 grant，
以及 `MONITOR_ENV` 反例。
