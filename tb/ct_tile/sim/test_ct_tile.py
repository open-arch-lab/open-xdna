"""Compute tile integration test."""

import cocotb

import ct_tile_cases as CASES
import testflow
from ct_tile_env import Environment
from ct_tile_model import Model

RULES = {
    "dm_s_req_o": "TILE_RUN",
    "lk_s_req_o": "TILE_RUN",
    "dm_w_req_o": "TILE_RUN",
    "lk_w_req_o": "TILE_RUN",
    "dm_n_req_o": "TILE_RUN",
    "lk_n_req_o": "TILE_RUN",
    "dm_e_rsp_o": "TILE_RUN",
    "lk_e_gnt_o": "TILE_RUN",
    "dm_n_rsp_o": "TILE_RUN",
    "lk_n_gnt_o": "TILE_RUN",
    "dm_s_rsp_o": "TILE_RUN",
    "lk_s_gnt_o": "TILE_RUN",
    "ss_s_ready_o": "TILE_RUN",
    "ss_s_o": "TILE_RUN",
    "ss_w_ready_o": "TILE_RUN",
    "ss_w_o": "TILE_RUN",
    "ss_n_ready_o": "TILE_RUN",
    "ss_n_o": "TILE_RUN",
    "ss_e_ready_o": "TILE_RUN",
    "ss_e_o": "TILE_RUN",
    "casc_n_ready_o": "TILE_RUN",
    "casc_w_ready_o": "TILE_RUN",
    "casc_s_valid_o": "TILE_RUN",
    "casc_s_data_o": "TILE_RUN",
    "casc_e_valid_o": "TILE_RUN",
    "casc_e_data_o": "TILE_RUN",
    "cfg_ack_o": "CFG_ACK",
    "cfg_rdata_o": "CFG_RDATA",
    "cfg_err_o": "CFGM_ERR",
    "irq_o": "CEVT_IRQ",
    "timer_o": "CEVT_TIMER",
    "evt_core_o": "CEVT_XEVT",
    "core_enable_o": "CTRL_EN_OUT",
    "core_done_o": "CTRL_HALT",
    "core_error_halt_o": "CTRL_HALT",
    "core_stall_o": "CTRL_STALL_OUT",
}


@cocotb.test()
async def test_ct_tile(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
