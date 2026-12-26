# oxd_fifo simulation environment

`test_oxd_fifo.py` drives directed boundary, clear, full, hold, wrap and rate
sequences, then constrained-random traffic. `fifo_model.py` is the cycle model.
`fifo_coverage.py` derives named bins from directed pin records and writes
`functional.json`. `oxd_fifo_sva.sv` checks `FIFO_READY`, `FIFO_VALID`,
`FIFO_COUNT`, `FIFO_HOLD`, `FIFO_FULL` and `FIFO_RATE` from port histories.
`standin/oxd_fifo.sv` is a synthesizable model with eleven selectable faults, and
`negative.py` checks each diagnostic.

The SVA module checks `FIFO_READY`, `FIFO_VALID`, `FIFO_COUNT`, `FIFO_HOLD`,
`FIFO_FULL` and `FIFO_RATE`. Pass `+sva=FIFO_FULL` (or another rule name) to
enable one assertion while debugging. `SCOREBOARD=0` disables pin comparisons
while retaining stimulus and SVA checks, which is used by `negative.py` for the
control faults. Coverage bins include boundary count/input combinations,
full/withdraw/clear/reset cases, pointer full and empty positions, head hold,
LAT-specific new-head ages, and the continuous-rate window.

Run the default configuration with `make sim MODULE=oxd_fifo SEEDS=20`. Parameters
come from `PARAMS`; `LAT=2`-only bins are omitted for `LAT=1`. Run the fault bank
with `make check-negative MODULE=oxd_fifo FORMAL_TB=tb/oxd_fifo/sim`.
