"""Pin-level test of dma_bd_store. tb/lib/sim/testflow.py describes the run."""

import cocotb

import dma_bd_store_cases as CASES
import testflow
from dma_bd_store_env import Environment
from dma_bd_store_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "gnt_o": "BDST_ARB BDST_WAIT BDST_RST",
    "valid_o": "BDST_LOAD BDST_RST",
    "bd_o": "BDST_LOAD BDST_ADDR BDST_WRITE BDST_RST",
    "cfg_ack_o": "BDST_READ BDST_WRITE CFG_ACK CFG_ONCE BDST_RST",
    "cfg_rdata_o": "BDST_READ BDST_ITER BDST_ONCE CFG_RDATA CFG_RAZ_WI BDST_RST",
}


@cocotb.test()
async def test_dma_bd_store(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
