"""Pin-level test of oxd_starve. tb/lib/sim/testflow.py describes the run."""

import cocotb

import oxd_starve_part1
import oxd_starve_part2
import testflow
from oxd_starve_env import Environment
from oxd_starve_model import Model
from oxd_starve_stimulus import random_trace, violations

PARTS = (oxd_starve_part1, oxd_starve_part2)

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "force_o": "STARVE_COUNT STARVE_FORCE",
}


@cocotb.test()
async def test_oxd_starve(dut):
    await testflow.run_plan(dut, Model, RULES, PARTS, random_trace, violations, Environment)
