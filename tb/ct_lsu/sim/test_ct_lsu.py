"""Pin-level test of ct_lsu. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_lsu_part1
import ct_lsu_part2
import testflow
from ct_lsu_env import Environment
from ct_lsu_model import Model
from ct_lsu_stimulus import random_trace, violations

PARTS = (ct_lsu_part1, ct_lsu_part2)

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "dm_req_o": (
        "LSU_REQ_VALID LSU_ALIGN LSU_DIR LSU_UNAVAIL LSU_BANK LSU_DONE LSU_RETRY LSU_FIRST LSU_COMMIT "
        "LSU_VOID LSU_ORDER LSU_ONE_REQ LSU_REQ LSU_WDATA LSU_SUBWORD LSU_DROP LSU_QUIESCE LSU_RST "
        "PIPE_STEP PIPE_SEQ PIPE_CTL PIPE_EMPTY PIPE_ONCE PIPE_NO_SPEC PIPE_RST PIPE_QUIESCE"
    ),
    "swr_o": (
        "LSU_RDATA LSU_WB_S LSU_WB_IDLE LSU_UNAVAIL LSU_VISIBLE LSU_RST PIPE_STEP PIPE_CTL PIPE_EMPTY "
        "PIPE_RST"
    ),
    "vwra_o": (
        "LSU_RDATA LSU_WB_V LSU_WB_IDLE LSU_UNAVAIL LSU_VISIBLE LSU_RST PIPE_STEP PIPE_CTL PIPE_EMPTY "
        "PIPE_RST"
    ),
    "vwrb_o": (
        "LSU_RDATA LSU_WB_V LSU_WB_IDLE LSU_UNAVAIL LSU_VISIBLE LSU_RST PIPE_STEP PIPE_CTL PIPE_EMPTY "
        "PIPE_RST"
    ),
    "raw_a_o": "LSU_RDATA LSU_RAW LSU_UNAVAIL LSU_VISIBLE LSU_RST PIPE_STEP PIPE_EMPTY PIPE_RST",
    "raw_b_o": "LSU_RDATA LSU_RAW LSU_UNAVAIL LSU_VISIBLE LSU_RST PIPE_STEP PIPE_EMPTY PIPE_RST",
    "stall_o": (
        "LSU_STALL LSU_ORDER LSU_DROP LSU_UNAVAIL LSU_DONE LSU_RST PIPE_STALL PIPE_EMPTY PIPE_RST"
    ),
    "st_pend_o": "LSU_ST_PEND LSU_DROP LSU_DONE LSU_UNAVAIL LSU_RST PIPE_STEP PIPE_EMPTY PIPE_RST",
    "evt_oor_o": "LSU_EVT LSU_DIR LSU_RST PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST",
    "evt_unavail_o": "LSU_EVT LSU_UNAVAIL LSU_RST PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST",
    "idle_o": (
        "LSU_IDLE LSU_DONE LSU_RDATA LSU_DROP LSU_UNAVAIL LSU_QUIESCE LSU_RST PIPE_IDLE PIPE_QUIESCE "
        "PIPE_RST"
    ),
}


@cocotb.test()
async def test_ct_lsu(dut):
    await testflow.run_plan(dut, Model, RULES, PARTS, random_trace, violations, Environment)
