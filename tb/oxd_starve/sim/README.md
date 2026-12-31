# `oxd_starve` 仿真验证环境

逐拍比较参考模型和端口，另有只引用端口的断言。运行：

```sh
make sim MODULE=oxd_starve SEEDS=20
make dry MODULE=oxd_starve
make plan MODULE=oxd_starve
```

## 文件

- `oxd_starve_model.py`：按 spec 写的参考模型。
- `oxd_starve_env.py`：环境假设，逐拍检查激励。
- `plan.yaml`：验证清单，列出要覆盖的情形，名字以 spec 验证对应表的情形编号开头；格式见 `scripts/testplan.py`。
- `oxd_starve_part1.py`、`oxd_starve_part2.py`：清单中第一批和第二批情形的定向激励、手工推出的期望值、覆盖条件和随机激励。
- `oxd_starve_stimulus.py`：两份共用的激励函数、混合全部情形的随机激励和违反环境假设的激励。
- `oxd_starve_sva.sv`：端口断言和环境假设的监视。
- `oxd_starve_tb.sv`、`test_oxd_starve.py`：端口连线和测试入口。

## 规则与检查

| 规则 | 检查 |
|---|---|
| `STARVE_ENV_SERVED` | `oxd_starve_env.py` 和断言监视激励，违规激励确认它们会报错 |
| `STARVE_COUNT` | 参考模型 |
| `STARVE_FORCE` | 参考模型，断言 `STARVE_FORCE` |
