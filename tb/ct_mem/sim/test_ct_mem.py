"""Pin-level test of ct_mem. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_mem_cases as CASES
import testflow
from ct_mem_env import Environment
from ct_mem_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "dm_rsp_o": "DMARB_GNT DMARB_RD MEM_LOCKED",
    "lk_gnt_o": "LOCK_GNT MEM_LOCKED",
    "s2mm_ready_o": "S2DP_READY MEM_SHARE",
    "mm2s_o": "DMAE_COPY HS_HOLD HS_ORDER",
    "tok_o": "DTOK_WORD CHCT_TOKSET",
    "cfg_ack_o": "CFG_ACK CFG_ONCE",
    "cfg_rdata_o": "CFG_RDATA CFG_RAZ_WI",
    "dma_evt_o": "CHCT_EVT DCFG_EVT",
    "dma_err_o": "DCFG_ERR",
    "conf_o": "DMARB_CONF MEM_SHARE",
    "lk_err_o": "LOCK_ERR",
}


@cocotb.test()
async def test_ct_mem(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
