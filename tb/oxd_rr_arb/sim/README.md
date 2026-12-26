# `oxd_rr_arb` 动态验证

依据 [`oxd_rr_arb` 规格](../../../docs/spec/util/oxd_rr_arb.md)、YAML 端口定义和共同约定。模型从 `PARAMS` 读取 `N`，逐拍比较三个组合输出。首次复位拍前不比较，之后每个输出分别比较，`idx_o` 仅在 `any_o=1` 时定义，违反 `RR_ENV_ADV` 后只比较仍有定义的 `any_o`，直到复位恢复。

## 运行

```sh
make sim MODULE=oxd_rr_arb
make sim MODULE=oxd_rr_arb RTL=tb/oxd_rr_arb/sim/standin/oxd_rr_arb.sv SEEDS=20
python -B tb/oxd_rr_arb/sim/negative.py
```

`functional.json` 位于 `build/oxd_rr_arb/sim/`。`directed()` 对每个指针和每个胜者直接遍历，请求集合包含胜者及其后到指针前的全部查找编号，`N=25` 时产生 625 个 `RR_PICK` 覆盖点。每个随机种子至少 5000 拍，分四种请求密度并包含保持到采用的请求，复位输入字段随机化。

## 文件与规则

- `rr_arb_model.py` 实现组合 `comb()` 和时钟沿 `step()`，并在环境违规后只保留 `any_o` 定义。
- `rr_arb_stimulus.py` 覆盖空、单、全请求、所有指针/胜者、回绕、连续不采用后采用、全请求公平、组合路径、复位和违规激励。
- `rr_arb_coverage.py` 登记规则名覆盖点，覆盖只使用定向和违规记录，输出缺项即失败。
- `oxd_rr_arb_sva.sv` 绑定 `RR_ENV_ADV`、`RR_ANY`、`RR_PICK` 和基于端口历史的 `RR_FAIR`。违规后至复位拍停止公平性判断，`gnt_o` 的独热/请求子集约束仍持续检查。断言触发计数导出到顶层。
- `standin/oxd_rr_arb.sv` 提供 6 个植错，覆盖选择起点、指针更新/回绕、`any_o` 和公平性。
- `tb/lib/sim/bench.py` 负责时钟、上电和逐输出比较，`cover.py` 负责覆盖 JSON，`faults.py` 负责参数化替身编译、基线和并行植错诊断。

规则对应关系为 `RR_ANY` 由模型和断言共同检查，`RR_PICK` 由模型和组合覆盖检查，`RR_PTR` 由模型和定向序列检查，`RR_FAIR` 由绑定断言和全请求定向序列检查，`RR_ENV_ADV` 由约束激励及其违规监视检查。
