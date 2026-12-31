"""Pin-level test of ct_stream_if. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_stream_if_cases as CASES
import testflow
from ct_stream_if_env import Environment
from ct_stream_if_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "ss_ready_o": "STRM_RD_ORDER STRM_RD_BLK STRM_RD_NB STRM_RD_READY STRM_QUIESCE STRM_RST",
    "ms_o": "STRM_VALID STRM_WORD STRM_LAST STRM_WR_BLK STRM_WR_NB STRM_WR_IDLE STRM_RST",
    "wr_o": "STRM_RD_WB STRM_RD_NB STRM_HIST STRM_RST",
    "ss0_o": "STRM_SS0 STRM_RST",
    "ms0_o": "STRM_MS0 STRM_RST",
    "stall_ss_o": "STRM_RD_STALL STRM_RST",
    "stall_ms_o": "STRM_WR_STALL STRM_RST",
    "idle_o": "STRM_IDLE STRM_RST",
}


@cocotb.test()
async def test_ct_stream_if(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
