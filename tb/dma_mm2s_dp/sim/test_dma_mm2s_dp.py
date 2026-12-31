"""Pin-level test of dma_mm2s_dp. tb/lib/sim/testflow.py describes the run."""

import cocotb

import dma_mm2s_dp_cases as CASES
import testflow
from dma_mm2s_dp_env import Environment
from dma_mm2s_dp_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "seg_ready_o": "M2DP_ALLOC M2DP_FLUSH",
    "mem_req_o": "M2DP_VALID M2DP_REQ M2DP_FLUSH",
    "seg_done_o": "M2DP_DATA M2DP_FLUSH",
    "seg_rec_o": "M2DP_DATA",
    "out_o": "M2DP_INFO M2DP_HDR M2DP_OUT M2DP_WORD M2DP_ZERO M2DP_OPEN M2DP_ORDER M2DP_HDR_LATE M2DP_CLOSED M2DP_RATE HS_HOLD HS_NO_WAIT HS_ORDER",
    "strm_done_o": "M2DP_DONE",
    "strm_rec_o": "M2DP_DONE",
    "idle_o": "M2DP_OPEN M2DP_IDLE M2DP_FLUSH",
    "blocked_o": "M2DP_STALL",
    "starve_o": "M2DP_STALL",
}


@cocotb.test()
async def test_dma_mm2s_dp(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
