"""Pin-level test of ct_ups. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_ups_cases as CASES
import testflow
from ct_ups_env import Environment
from ct_ups_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "res_o": "UPS_LANE UPS_SHIFT UPS_OF UPS_SAT",
    "of_o": "UPS_LANE UPS_SHIFT UPS_OF",
}


@cocotb.test()
async def test_ct_ups(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
