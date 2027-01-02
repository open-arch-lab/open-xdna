"""Pin-level test of ct_ctrl. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_ctrl_cases as CASES
import testflow
from ct_ctrl_env import Environment
from ct_ctrl_model import Model

RULES = {
    "pipe_o": ("CTRL_RUN CTRL_PAUSE CTRL_ISS CTRL_STEP CTRL_BUBBLE CTRL_SEQ CTRL_LINK_HOLD "
               "CTRL_ZOL_KEEP CTRL_ZOL_REFETCH CTRL_DRAIN CTRL_DONE CTRL_ERR CTRL_CORE_RST"),
    "fcmd_o": ("CTRL_START CTRL_JUMP CTRL_BR_COND CTRL_BR_TARGET CTRL_CMD_IDLE "
               "CTRL_ZOL_SET CTRL_ZOL_KEEP CTRL_ZOL_REFETCH CTRL_CORE_RST"),
    "zol_o": "CTRL_ZOL_WR CTRL_ZOL_DEC CTRL_SOFT_RST CTRL_RST",
    "lr_wr_o": "CTRL_LINK CTRL_LINK_HOLD",
    "core_rst_n_o": "CTRL_RST_OUT CTRL_PHASE CTRL_RST CTRL_SOFT_RST",
    "quiesce_o": "CTRL_RST_OUT CTRL_PHASE CTRL_RST CTRL_SOFT_RST",
    "long_wait_o": "CTRL_LONG_WAIT CTRL_RST",
    "pbus_en_o": "CTRL_EN_OUT CTRL_CFG_LAT CTRL_RST",
    "cevt_o": "CTRL_EVT_RUN CTRL_EVT_PKT CTRL_EVT_STALL CTRL_RST",
    "core_enable_o": "CTRL_EN_OUT CTRL_CFG_LAT CTRL_RST",
    "core_done_o": "CTRL_DONE CTRL_DRAIN CTRL_HALT CTRL_CORE_RST CTRL_RST",
    "core_error_halt_o": "CTRL_ERR CTRL_DRAIN CTRL_HALT CTRL_CORE_RST CTRL_RST",
    "core_stall_o": "CTRL_STALL_OUT CTRL_RST",
    "cfg_ack_o": "CTRL_CFG_LAT CFG_ACK CFG_ONCE CTRL_RST",
    "cfg_rdata_o": "CTRL_CFG_LAT CTRL_CFG_VAL CFG_RDATA CFG_ONCE CFG_RAZ_WI CTRL_RST",
}


@cocotb.test()
async def test_ct_ctrl(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
