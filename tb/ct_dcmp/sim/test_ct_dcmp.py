"""Pin-level test of ct_dcmp. tb/lib/sim/testflow.py describes the run."""

from functools import partial

import cocotb

import ct_dcmp_cases as CASES
import testflow
from ct_dcmp_env import Environment
from ct_dcmp_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "skip_o": "DCMP_SKIP DCMP_REFILL DCMP_ORDER DCMP_POS DCMP_OFF DCMP_RST PIPE_STEP",
    "stall_o": "DCMP_STALL_MASK DCMP_STALL_ROOM DCMP_ARRIVE DCMP_LIVE DCMP_OFF DCMP_RST PIPE_STEP",
    "flag_o": "DCMP_UF DCMP_OF DCMP_WR DCMP_OFF DCMP_RST PIPE_STEP",
    "dp_wr_o": "DCMP_DP DCMP_WR DCMP_OFF DCMP_RST PIPE_STEP",
    "vwr_b_o": "DCMP_UNPACK DCMP_COMPR DCMP_SPARSE DCMP_WR DCMP_OFF DCMP_RST PIPE_STEP",
    "qwr_o": "DCMP_SPARSE DCMP_WR DCMP_OFF DCMP_RST PIPE_STEP",
}


@cocotb.test()
async def test_ct_dcmp(dut):
    await testflow.run_model(dut, Model, RULES, CASES, partial(Environment, rtl=True))
