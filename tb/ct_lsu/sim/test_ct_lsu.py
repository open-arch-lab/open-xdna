"""Pin-level test of ct_lsu. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_lsu_cases as CASES
import testflow
from ct_lsu_env import Environment
from ct_lsu_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "dm_req_o": ("LSU_REQ_VALID LSU_REQ LSU_WDATA LSU_SUBWORD LSU_ORDER LSU_FIRST LSU_RETRY "
                 "LSU_COMMIT LSU_VOID LSU_4X_SECOND LSU_DROP LSU_QUIESCE LSU_RST"),
    "swr_o": "LSU_WB_S LSU_WB_IDLE LSU_RDATA",
    "vwra_o": "LSU_WB_V LSU_WB_IDLE LSU_RDATA",
    "vwrb_o": "LSU_WB_V LSU_WB_4X LSU_WB_IDLE LSU_RDATA",
    "raw_a_o": "LSU_RAW LSU_RDATA",
    "raw_b_o": "LSU_RAW LSU_SKIP LSU_RDATA",
    "raw_b6_o": "LSU_RAW6 LSU_RDATA",
    "stall_o": "LSU_STALL LSU_DONE LSU_UNAVAIL",
    "st_pend_o": "LSU_ST_PEND LSU_DROP",
    "evt_oor_o": "LSU_EVT LSU_DIR",
    "evt_unavail_o": "LSU_EVT LSU_UNAVAIL",
    "idle_o": "LSU_IDLE LSU_QUIESCE LSU_RST",
}


@cocotb.test()
async def test_ct_lsu(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
