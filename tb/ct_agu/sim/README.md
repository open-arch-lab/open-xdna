# ct_agu simulation environment

`agu_model.py` is the cycle reference model for address generation, pointer
updates, two-dimensional and three-dimensional stepping, and reset behavior.
`agu_stimulus.py` supplies directed, legal random, and five illegal traces.
`agu_coverage.py` records the required directed cases and writes
`functional.json`.

`test_ct_agu.py` runs directed, illegal, and random traffic in one simulation
with `bench.py`. The model checks `AGU_MODE`, `AGU_STEP`, `AGU_WR_IDX`,
`AGU_RST`, `PIPE_STEP`, `PIPE_CTL`, `PIPE_EMPTY`, and `PIPE_RST`.
`ct_agu_sva.sv` is bound to the design and monitors `PIPE_ENV_STEP`,
`PIPE_ENV_CTL` and `PIPE_ENV_OPND`. It counts both monitor triggers and violations. The illegal
traces exercise each monitored assumption separately.

`standin/ct_agu.sv` is a synthesizable reference stand-in with sixteen
selectable faults. `negative.py` compiles the fault bank and requires each
fault to report its expected rule.

Run the normal checks with

```sh
make MODULE=ct_agu lint RTL=tb/ct_agu/sim/standin/ct_agu.sv
make MODULE=ct_agu sim RTL=tb/ct_agu/sim/standin/ct_agu.sv SEEDS=20
```

Run fault checks with

```sh
make MODULE=ct_agu check-negative FORMAL_TB=tb/ct_agu/sim
```
