"""Pin-level test of ct_srs. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_srs_cases as CASES
import testflow
from ct_srs_env import Environment
from ct_srs_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "of_o": "SRS_STEP SRS_OUT SRS_LANE SRS_SHIFT SRS_RANGE SRS_OF",
    "res_o": "SRS_STEP SRS_OUT SRS_LANE SRS_SHIFT SRS_RANGE SRS_SAT",
}


@cocotb.test()
async def test_ct_srs(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
