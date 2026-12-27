# `ct_csr` simulation environment

## Files and commands

`csr_model.py` is the cycle reference model. `csr_stimulus.py` supplies directed, illegal,
and constrained-random traces. `test_ct_csr.py` drives the scoreboard and writes
`functional.json`. `ct_csr_tb.sv` adapts packed test signals to typed ports. `ct_csr_sva.sv`
binds the assertions and environment monitors. `standin/ct_csr.sv` is a synthesizable
implementation with an optional fault bank. `negative.py` runs the fault bank.

```sh
make lint MODULE=ct_csr RTL=tb/ct_csr/sim/standin/ct_csr.sv
make sim MODULE=ct_csr SEEDS=20 RTL=tb/ct_csr/sim/standin/ct_csr.sv
make check-negative MODULE=ct_csr FORMAL_TB=tb/ct_csr/sim
```

## Rule checks and coverage

The coverage counts are the named directed points registered by `csr_coverage.py`.
`CSR_OUT` is checked every defined scoreboard cycle and has no separate named bin.

| Rule | Check | Named points |
| --- | --- | ---: |
| `CSR_WR` | `csr_model.py` and scoreboard | 87 |
| `CSR_CONFLICT` | `csr_model.py` and scoreboard | 9 |
| `CSR_UPD` | `csr_model.py` and scoreboard | 9 |
| `CSR_UPD_CONFLICT` | `csr_model.py` and scoreboard | 21 |
| `CSR_STICKY` | `csr_model.py`, scoreboard, `a_CSR_STICKY` | 111 |
| `CSR_STEP` | `csr_model.py`, scoreboard, `a_CSR_STEP` | 9 |
| `CSR_OUT` | scoreboard on `cr_o` and `sr_o` | 0 |
| `CSR_RST` | `csr_model.py` and scoreboard | 2 |
| `PIPE_WB` | model through the `CSR_STEP` bins | 3 |
| `PIPE_YOUNGEST` | model through the `CSR_CONFLICT` bins | 9 |
| `PIPE_RST` | model and scoreboard | 1 |

The environment assumptions come from `pipeline.md` section 8 for `PIPE_ENV_STEP` and
from `ct_csr.md` section 3 for `CSR_ENV_STG`. The independent monitors are in
`ct_csr_sva.sv`, and their hit and error counters are exported by `ct_csr_tb.sv`.

## Fault bank

| Faults | Incorrect condition | Rule |
| --- | --- | --- |
| 1 | truncate CR index to four bits | `CSR_WR` |
| 2 | truncate SR index to four bits | `CSR_WR` |
| 3 | invert a decoded CR write | `CSR_WR` |
| 4 | exchange the two mask write values | `CSR_WR` |
| 5 | drop the high rounding bit | `CSR_WR` |
| 6 | alter the reserved saturation encoding | `CSR_WR` |
| 7 | exchange the two `ss0` write bits | `CSR_WR` |
| 8 | accept an extra write data bit | `CSR_WR` |
| 9 | discard the first write for every same-target conflict | `CSR_CONFLICT` |
| 10 | discard the first write at stage 7 conflicts | `CSR_CONFLICT` |
| 11 | discard a second write when the first target differs | `CSR_CONFLICT` |
| 12 | reject an `ms0` write at its update level | `CSR_UPD_CONFLICT` |
| 13 | allow an `ms0` write at a later level | `CSR_UPD_CONFLICT` |
| 14 | reject an `ms0` write at an early level | `CSR_UPD_CONFLICT` |
| 15 | reject an `ms0` write at a later level | `CSR_UPD_CONFLICT` |
| 16 | use the wrong `carry` conflict level | `CSR_UPD_CONFLICT` |
| 17 | use the wrong `ss0` conflict level | `CSR_UPD_CONFLICT` |
| 18 | lose `ss0.last` when `ok` is zero | `CSR_UPD` |
| 19 | drop `srMS0` when `carry` and `ms0` update together | `CSR_UPD` |
| 20 | drop one sticky flag source | `CSR_STICKY` |
| 21 | XOR sticky flags instead of OR | `CSR_STICKY` |
| 22 | overwrite sticky state with this beat's flags | `CSR_STICKY` |
| 23 | retain a sticky bit on a zero write with a flag | `CSR_STICKY` |
| 24 | lose flags only on a state-register write | `CSR_STICKY` |
| 25 | discard a second-port write after an idle first port | `CSR_WR` |
| 26 | turn boundary-stage idle writes into writes | `CSR_WR` |
| 27 | accept updates when their write-enable is zero | `CSR_WR` |
| 28 | apply writes and updates during a stall | `CSR_STEP` |
| 29 | apply sticky flags during a stall | `CSR_STEP` |
| 30 | apply effects only on issue beats | `CSR_STEP` |
| 31 | skip reset | `CSR_RST` |
| 32 | reset `crSCDEn` to zero | `CSR_RST` |
| 33 | retain `ss0` across reset | `CSR_RST` |

The scoreboard runs all 33 faults. Faults 21, 22, 28, and 29 also run with
`SCOREBOARD=0` and a selected independent assertion. The directed trace currently
hits 256 named points with no missing point.
