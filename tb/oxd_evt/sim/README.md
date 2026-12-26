# oxd_evt simulation environment

`evt_model.py` is the cycle model for events, sticky status, the timer, and
configuration reads and writes. It marks every output undefined before the
first reset and after an environment violation until the next reset. The
`timer_set` hook writes the DUT and reference model after a clock edge.
The testbench uses this hook to write the DUT's `timer_q` register directly.
This pre-setting is needed because counting from reset cannot reach a carry out
of bit 31 or a 64-bit wraparound in a practical simulation. Both directed and
random traces use it to reach the low 32-bit carry, 64-bit wraparound, timer
matches with the compare value, and reads with a nonzero high 32-bit timer.
A DUT file that does not contain a register named `timer_q` causes the test to
report an error.

`evt_stimulus.py` supplies directed, illegal, and at least 5000-cycle random
traces. `evt_coverage.py` records the required directed cases and writes
`functional.json`. `test_oxd_evt.py` runs directed, illegal, and random traces
in one simulation with `bench.py` as the cycle scoreboard.

The scoreboard checks `EVT_OUT`, `EVT_GEN`, `EVT_STATUS`, `EVT_TIMER`,
`EVT_TIMER_RD`, `EVT_REG`, and `EVT_STATUS_RD`. `EVT_TIMER_OUT` is checked by
`oxd_evt_sva.sv`, which is bound from the testbench and can be selected with
`+sva=EVT_TIMER_OUT`. It checks timer increments, reset successors, and both
timer shadow read responses. Its four trigger counters are checked even when
`SCOREBOARD=0`. `tb/lib/sim/cfg_port_sva.sv` is instantiated by
`oxd_evt_sva.sv`. It checks `CFG_ACK`, `CFG_RDATA`, `CFG_ENV_HOLD`, and
`CFG_ENV_ADDR`, while the model checks `CFG_ONCE` and `CFG_RAZ_WI`.

The directed trace supplies every named functional point. No named functional
point depends only on random traffic. Random traffic still exercises additional
combinations and checks minimum length, number diversity, probabilities, and
reset density, but it is not used to credit named coverage points.

`standin/oxd_evt.sv` is a synthesizable reference stand-in with a fault bank.
`negative.py` compiles that bank and requires all injected faults to produce
their expected rule diagnostics.

Run the normal test with

```sh
make MODULE=oxd_evt sim RTL=tb/oxd_evt/sim/standin/oxd_evt.sv SEEDS=20
```

Run lint and fault checks with

```sh
make MODULE=oxd_evt lint RTL=tb/oxd_evt/sim/standin/oxd_evt.sv
make MODULE=oxd_evt check-negative FORMAL_TB=tb/oxd_evt/sim
```
