"""Pin-level test of dma_cfg. tb/lib/sim/testflow.py describes the run."""

import cocotb

import dma_cfg_cases as CASES
import testflow
from dma_cfg_env import Environment
from dma_cfg_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "cfg_ack_o": "CFG_ACK CFG_ONCE",
    "cfg_rdata_o": "CFG_RDATA CFG_RAZ_WI DCFG_CTL DCFG_STAT DCFG_COUNT",
    "ctl_o": "DCFG_CTL",
    "rst_req_o": "DCFG_RST CFG_ONCE",
    "tq_push_o": "DCFG_PUSH CFG_ONCE",
    "tq_task_o": "DCFG_PUSH",
    "err_o": "DCFG_ERR DCFG_OVF",
    "evt_err_o": "DCFG_EVT_ERR",
    "evt_strm_o": "DCFG_EVT",
    "evt_mem_o": "DCFG_EVT",
    "evt_lock_o": "DCFG_EVT",
    "evt_tok_o": "DCFG_EVT",
}


@cocotb.test()
async def test_dma_cfg(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
