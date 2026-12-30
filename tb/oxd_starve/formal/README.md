# `oxd_starve` 形式验证环境

运行：

```sh
make formal MODULE=oxd_starve
make check-negative MODULE=oxd_starve
```

## 文件

- `checks.sv`：只引用端口的参考模型、断言、环境假设和覆盖点。
- `tasks.py`、`run.sby`：任务表，以及由任务表展开的 SBY 配置。
- `standin/oxd_starve.sv`、`negative.py`：带植入错误的替身，以及它们应当违反的断言。

## 规则与检查

写明每条规则是无界证明还是有界检查，有界的写出深度。

| 规则 | 检查 |
|---|---|
| `STARVE_ENV_SERVED` | 假设，只用于覆盖任务。行为规则的证明不需要它 |
| `STARVE_COUNT` | 断言 `STARVE_COUNT`，无界证明 |
| `STARVE_FORCE` | 断言 `STARVE_FORCE`，无界证明 |
