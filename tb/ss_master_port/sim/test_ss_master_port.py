"""Pin-level test of ss_master_port. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ss_master_port_cases as CASES
import testflow
from ss_master_port_env import Environment
from ss_master_port_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "buf_ready_o": "SMP_BUF SMP_TAKE SMP_DROP SMP_HDR SMP_DRAIN",
    "out_o": "SMP_TAKE SMP_HDR SMP_DROP SMP_BUF SMP_DRAIN HS_HOLD HS_NO_WAIT HS_ORDER",
}


@cocotb.test()
async def test_ss_master_port(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
