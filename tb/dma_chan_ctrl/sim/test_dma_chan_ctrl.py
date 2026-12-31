"""Pin-level test of dma_chan_ctrl. tb/lib/sim/testflow.py describes the run."""

import cocotb

import dma_chan_ctrl_cases as CASES
import testflow
from dma_chan_ctrl_env import Environment
from dma_chan_ctrl_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "tq_pop_o": "CHCT_TAKE CHCT_TW",
    "bd_req_o": "CHCT_BDREQ CHCT_MODE CHCT_NEXT CHCT_ALLOC",
    "bd_id_o": "CHCT_BDREQ CHCT_NEXT",
    "load_o": "CHCT_FRONT CHCT_LOAD",
    "load_rec_o": "CHCT_ALLOC CHCT_LOAD",
    "run_o": "CHCT_FRONT CHCT_RUN CHCT_NO_EARLY",
    "lk_req_o": "CHCT_FILL CHCT_PEND CHCT_REL CHCT_ACQ CHCT_LKREQ CHCT_LKACK CHCT_LOCK_ORDER CHCT_SAFE_REL CHCT_ONCE",
    "tok_set_o": "CHCT_DONE CHCT_TOKSET CHCT_TOK_ORDER",
    "tok_cid_o": "CHCT_TAKE CHCT_TOKSET",
    "flush_o": "CHCT_FLUSH CHCT_RST CHCT_RST_END",
    "close_o": "CHCT_FRONT CHCT_STOP",
    "st_o": "CHCT_ST CHCT_ERR CHCT_RST_END CHCT_STRM",
    "evt_start_o": "CHCT_TAKE CHCT_EVT CHCT_RST",
    "evt_bd_o": "CHCT_DONE CHCT_EVT CHCT_RST",
    "evt_task_o": "CHCT_FILL CHCT_DONE CHCT_EVT CHCT_RST",
}


@cocotb.test()
async def test_dma_chan_ctrl(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
