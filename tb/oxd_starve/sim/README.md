# `oxd_starve` 仿真验证环境

逐拍比较参考模型和端口，另有只引用端口的断言。运行：

```sh
make sim MODULE=oxd_starve SEEDS=20
make check-negative MODULE=oxd_starve
```

## 文件

- `oxd_starve_model.py`：按 spec 写的参考模型。
- `oxd_starve_stimulus.py`：定向激励、随机激励和违反环境假设的激励。
- `oxd_starve_coverage.py`：覆盖点，名字以 spec 验证对应表的情形编号开头。
- `oxd_starve_sva.sv`：端口断言和环境假设的监视。
- `oxd_starve_tb.sv`、`test_oxd_starve.py`：端口连线和测试入口。
- `standin/oxd_starve.sv`、`negative.py`：带植入错误的替身，以及它们应当触发的规则。

## 规则与检查

| 规则 | 检查 |
|---|---|
| `STARVE_ENV_SERVED` | 断言监视激励，违规激励确认它会报错 |
| `STARVE_COUNT` | 参考模型 |
| `STARVE_FORCE` | 参考模型，断言 `STARVE_FORCE` |
