"""Pin-level test of ss_cfg. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ss_cfg_cases as CASES
import testflow
from ss_cfg_env import Environment
from ss_cfg_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "cfg_ack_o": "SCFG_ACK CFG_ACK CFG_ONCE",
    "cfg_rdata_o": "SCFG_READ CFG_RDATA CFG_RAZ_WI",
    "scfg_o": "SCFG_OUT SCFG_WRITE CFG_ONCE CFG_RAZ_WI",
    "slot_o": "SCFG_OUT SCFG_WRITE CFG_ONCE CFG_RAZ_WI",
    "mcfg_o": "SCFG_OUT SCFG_WRITE CFG_ONCE CFG_RAZ_WI",
    "esel_o": "SCFG_OUT SCFG_WRITE CFG_ONCE CFG_RAZ_WI",
}


@cocotb.test()
async def test_ss_cfg(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
