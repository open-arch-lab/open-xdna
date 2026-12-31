"""Pin-level test of ss_arb. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ss_arb_cases as CASES
import testflow
from ss_arb_env import Environment
from ss_arb_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "gnt_o": "SARB_PICK SARB_HOLD SARB_REL SARB_OUT SARB_GAP SARB_FAIR",
    "msel_o": "SARB_PICK SARB_OUT",
    "word_o": "SARB_WORD",
    "adv_o": "SARB_ADV",
}


@cocotb.test()
async def test_ss_arb(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
