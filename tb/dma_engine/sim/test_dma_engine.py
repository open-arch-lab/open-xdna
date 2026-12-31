"""Pin-level test of dma_engine. tb/lib/sim/testflow.py describes the run."""

import cocotb

import dma_engine_cases as CASES
import testflow
from dma_engine_env import Environment
from dma_engine_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "s2mm_ready_o": "DMAE_TIMING S2DP_READY",
    "mm2s_o": "DMAE_COPY M2DP_ORDER HS_HOLD",
    "mem_req_o": "DMAE_COPY DMAE_LOCK",
    "lk_req_o": "DMAE_LOCK CHCT_LKREQ",
    "tok_o": "CHCT_TOK_ORDER DTOK_WORD HS_HOLD",
    "cfg_ack_o": "CFG_ACK CFG_ONCE",
    "cfg_rdata_o": "CFG_RDATA CFG_RAZ_WI",
    "err_o": "DCFG_ERR",
    "evt_o": "CHCT_EVT DCFG_EVT",
}


@cocotb.test()
async def test_dma_engine(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
