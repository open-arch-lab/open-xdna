"""Pin-level test of dma_agen. tb/lib/sim/testflow.py describes the run."""

import cocotb

import dma_agen_cases as CASES
import testflow
from dma_agen_env import Environment
from dma_agen_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "seg_o": "AGEN_LOAD AGEN_CLR AGEN_ADDR AGEN_LEN AGEN_SEG AGEN_STEP AGEN_COVER AGEN_RATE",
}


@cocotb.test()
async def test_dma_agen(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
