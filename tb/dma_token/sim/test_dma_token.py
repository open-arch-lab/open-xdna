"""Pin-level test of dma_token. tb/lib/sim/testflow.py describes the run."""

import cocotb

import dma_token_cases as CASES
import testflow
from dma_token_env import Environment
from dma_token_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "tok_o": "DTOK_WORD HS_HOLD HS_NO_WAIT HS_ORDER",
    "pend_o": "DTOK_PEND",
    "done_o": "DTOK_DONE",
}


@cocotb.test()
async def test_dma_token(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
