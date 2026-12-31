"""Pin-level test of ct_evt. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_evt_cases as CASES
import testflow
from ct_evt_env import Environment
from ct_evt_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "cfg_ack_o": "CFG_ACK CFG_ONCE",
    "cfg_rdata_o": "CFG_RDATA CFG_RAZ_WI CEVT_MAP",
    "timer_o": "CEVT_TIMER",
    "evt_core_o": "CEVT_XEVT CEVT_MAP",
    "irq_o": "CEVT_IRQ",
}


@cocotb.test()
async def test_ct_evt(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
