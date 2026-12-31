"""Pin-level test of noc_ss. tb/lib/sim/testflow.py describes the run."""

import cocotb

import noc_ss_cases as CASES
import testflow
from noc_ss_env import Environment
from noc_ss_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    **{name + "_ready_o": "SSP_READY NSS_CAP NSS_PROGRESS" for name in CASES.IN},
    **{name + "_o": "NSS_CIRC NSS_PKT NSS_BCAST HS_HOLD HS_NO_WAIT HS_ORDER" for name in CASES.OUT},
    "cfg_ack_o": "CFG_ACK CFG_ONCE SCFG_ACK",
    "cfg_rdata_o": "CFG_RDATA CFG_RAZ_WI SCFG_READ",
    "evt_o": "SEVT_OUT SEVT_NONE",
}


@cocotb.test()
async def test_noc_ss(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
