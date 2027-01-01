"""Pin-level test of ct_mov. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_mov_cases as CASES
import testflow
from ct_mov_env import Environment
from ct_mov_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "mova_o": "MOV_MOVA MOV_RST PIPE_STEP PIPE_CTL PIPE_EMPTY",
    "wr_o": "MOV_SRC MOV_VAL MOV_STAGE MOV_CNTR MOV_PAIR MOV_PORT MOV_RST PIPE_STEP PIPE_CTL PIPE_EMPTY",
    "wrh_o": "MOV_PAIR MOV_CNTR MOV_PORT MOV_RST PIPE_STEP PIPE_CTL PIPE_EMPTY",
    "conflict_o": "MOV_CONFLICT MOV_PORT MOV_RST PIPE_STEP",
}


@cocotb.test()
async def test_ct_mov(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
