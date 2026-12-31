"""Pin-level test of ss_slave_port. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ss_slave_port_cases as CASES
import testflow
from ss_slave_port_env import Environment
from ss_slave_port_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "in_ready_o": "SSP_READY SSP_BUF SSP_POP",
    "head_o": "SSP_HEAD SSP_BUF SSP_POP SSP_DROP_RATE HS_ORDER",
    "req_o": "SSP_REQ SSP_MATCH SSP_ROUTE SSP_STATE SSP_ONE_PKT",
    "msel_o": "SSP_REQ SSP_MATCH SSP_ROUTE",
}


@cocotb.test()
async def test_ss_slave_port(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
