"""Pin-level test of ct_agu. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_agu_cases as CASES
import testflow
from ct_agu_env import Environment
from ct_agu_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "addr_o": "AGU_MODE AGU_SKIP AGU_COMB PIPE_STEP PIPE_CTL",
    "wr_o": "AGU_MODE AGU_STEP AGU_SKIP AGU_WR_IDX AGU_RST AGU_COMB PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST",
}


@cocotb.test()
async def test_ct_agu(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
