"""Pin-level test of noc_ctrl_pkt. tb/lib/sim/testflow.py describes the run."""

import cocotb

import noc_ctrl_pkt_cases as CASES
import testflow
from noc_ctrl_pkt_env import Environment
from noc_ctrl_pkt_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "in_ready_o": "CPKT_READY CPKT_RECV CPKT_END CPKT_RESP_DONE CPKT_RST",
    "tok_ready_o": "CPKT_ARB CPKT_OUT CPKT_LOCK CPKT_RST",
    "out_o": "CPKT_RESP CPKT_HDR CPKT_ARB CPKT_OUT CPKT_LOCK CPKT_CLEAR CPKT_RST HS_HOLD HS_NO_WAIT HS_ORDER",
    "acc_req_o": "CPKT_RECV CPKT_ILLEGAL CPKT_ACC CPKT_ACC_NEXT CPKT_NO_PARTIAL CPKT_FREE CPKT_RST",
    "acc_we_o": "CPKT_ACC",
    "acc_addr_o": "CPKT_ACC CPKT_ACC_NEXT CPKT_CLEAR",
    "acc_wdata_o": "CPKT_RECV CPKT_ACC CPKT_ACC_NEXT CPKT_CLEAR",
    "cfg_ack_o": "CPKT_REG CFG_ACK CFG_ONCE",
    "cfg_rdata_o": "CPKT_REG CPKT_ERR CFG_RDATA CFG_RAZ_WI CFG_ONCE",
    "par_evt_o": "CPKT_EVT CPKT_RECV",
    "err_evt_o": "CPKT_EVT CPKT_RECV CPKT_ILLEGAL CPKT_ACC_NEXT",
    "err_o": "CPKT_ERR CPKT_REG CFG_ONCE",
}


@cocotb.test()
async def test_noc_ctrl_pkt(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
