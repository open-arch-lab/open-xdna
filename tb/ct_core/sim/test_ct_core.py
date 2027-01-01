"""Pin-level test of ct_core. tb/lib/sim/testflow.py describes the run."""

import cocotb

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "dm_req_o": "CCORE_ISA CCORE_LOCK_MEM LSU_REQ LSU_COMMIT",
    "lk_req_o": "CCORE_ISA CCORE_LOCK_MEM LKQ_REQ",
    "ss_ready_o": "CCORE_ISA STRM_RD_READY",
    "ms_o": "CCORE_ISA STRM_WR_BLK STRM_WR_NB HS_HOLD",
    "casc_n_ready_o": "CCORE_RST CASC_RX_SEL",
    "casc_w_ready_o": "CCORE_RST CASC_RX_SEL",
    "casc_s_valid_o": "CASC_WR CASC_TX_SEL HS_HOLD",
    "casc_s_data_o": "CASC_WR CASC_TX_SEL HS_HOLD",
    "casc_e_valid_o": "CASC_WR CASC_TX_SEL HS_HOLD",
    "casc_e_data_o": "CASC_WR CASC_TX_SEL HS_HOLD",
    "bus_req_o": "PBUS_START PBUS_REQ PBUS_DONE",
    "bus_we_o": "PBUS_START PBUS_REQ PBUS_DONE",
    "bus_addr_o": "PBUS_START PBUS_REQ PBUS_DONE",
    "bus_wdata_o": "PBUS_START PBUS_REQ PBUS_DONE",
    "cfg_ack_o": "CFG_ACK CTRL_CFG_LAT PM_CFG_BOUND CASC_CFG",
    "cfg_rdata_o": "CFG_RDATA CFG_RAZ_WI",
    "cevt_o": "CCORE_CYCLES CTRL_EVT_RUN CTRL_EVT_PKT CTRL_EVT_STALL",
    "evt_oor_o": "LSU_EVT",
    "evt_unavail_o": "LSU_EVT",
    "evt_lock_unavail_o": "LKQ_EVT",
    "core_enable_o": "CTRL_EN_OUT",
    "core_done_o": "CCORE_CYCLES CTRL_HALT",
    "core_error_halt_o": "CTRL_ERR CTRL_HALT",
    "core_stall_o": "CTRL_STALL_OUT",
}


@cocotb.test()
async def test_ct_core(dut):
    import ct_core_cases as CASES
    import testflow
    from ct_core_env import Environment
    from ct_core_model import Model

    import gc
    import os
    from ct_core_ports import PinAdapter

    # Long-lived per-cycle records need not be scanned on every minor collection.
    gc.set_threshold(50000, 20, 200)
    pins = PinAdapter(dut, testflow.Ports(os.environ["MODULE"]), RULES)
    await testflow.run_model(pins, Model, RULES, CASES, Environment)
