# `ct_alu` simulation environment

The environment has a cycle reference model, directed and constrained-random stimulus, a
named coverage registry, a pin-level cocotb scoreboard, and a clean synthesizable stand-in.
`ct_alu_sva.sv` binds the `ALU_IDLE` assertion and the `PIPE_ENV_STEP`, `PIPE_ENV_CTL`, and
`PIPE_ENV_OPND` environment monitors to the DUT.

Run the checks with

```sh
make lint MODULE=ct_alu RTL=tb/ct_alu/sim/standin/ct_alu.sv
make sim MODULE=ct_alu SEEDS=20 RTL=tb/ct_alu/sim/standin/ct_alu.sv
source scripts/env.sh
python3 -B tb/ct_alu/sim/negative.py
```

The test runs directed stimulus, planned illegal traces, and random traces in one
simulation. `alu_model.py` checks `ALU_RESULT`, `ALU_DIVS`, `ALU_DIVS31`, `ALU_MUL`,
`ALU_CARRY`, `ALU_RST`, `PIPE_STEP`, `PIPE_CTL`, `PIPE_EMPTY`, and `PIPE_RST` outputs.
`alu_coverage.py` records the 700 directed bins and writes `functional.json`.

The formal environment proves only a part of the multiplication. The directed stimulus
therefore has 3000 products of operands with several ones, a third of them with chosen
cross products, so that a carry lost only for rare operands shows up in every run.

`PIPE_STEP` and `PIPE_CTL` are covered by comparisons of `wr_o`, `wr31_o`, `mul_o`, and
`carry_o`. `PIPE_EMPTY` is covered by the write-enable comparisons in `wr_o`, `wr31_o`,
and `carry_o`. `PIPE_RST` is covered by all four output comparisons after reset.

`ct_alu_sva.sv` checks the `ALU_IDLE` output rule and monitors the pipeline, control-word,
and operand-hold assumptions separately. `PIPE_ENV_OPND` checks all five operands while an
E1 package is present, including each beat after a stall and the advancing beat.
`negative.py` compiles the stand-in fault bank and checks 32 independent mutations with
rule-specific diagnostics. Operation faults 1-16, 31, and 32 are diagnosed as
`ALU_RESULT`. Carry faults 17-21 are diagnosed as `ALU_CARRY`. Division faults 22-24 are
diagnosed as `ALU_DIVS` or `ALU_DIVS31`. Multiplication faults 25-27 are diagnosed as
`ALU_MUL`. Control and pipeline faults 28-30 are diagnosed as `ALU_RESULT`, `ALU_IDLE`,
or `ALU_RST`.
