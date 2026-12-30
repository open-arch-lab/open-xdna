"""Pin-level test of oxd_starve. tb/lib/sim/testflow.py describes the run."""

import cocotb

import testflow
from oxd_starve_coverage import EXCLUDED, POINTS, sample
from oxd_starve_model import Model
from oxd_starve_stimulus import directed, random_trace, violations

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "force_o": "STARVE_COUNT STARVE_FORCE",
}


@cocotb.test()
async def test_oxd_starve(dut):
    await testflow.run(dut, Model, RULES, directed, random_trace, violations, sample, POINTS, EXCLUDED)
