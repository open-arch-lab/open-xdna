"""Pin-level test of ss_evt. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ss_evt_cases as CASES
import testflow
from ss_evt_env import Environment
from ss_evt_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "evt_o": "SEVT_OUT SEVT_NONE",
}


@cocotb.test()
async def test_ss_evt(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
