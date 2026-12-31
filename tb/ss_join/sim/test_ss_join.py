"""Pin-level test of ss_join. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ss_join_cases as CASES
import testflow
from ss_join_env import Environment
from ss_join_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "circ_adv_o": "SJN_CIRC",
    "sub_o": "SJN_SUB",
    "arb_ready_o": "SJN_READY",
}


@cocotb.test()
async def test_ss_join(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
