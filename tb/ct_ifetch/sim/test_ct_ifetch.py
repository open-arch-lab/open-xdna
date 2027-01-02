"""Pin-level test of ct_ifetch. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_ifetch_cases as CASES
import testflow
from ct_ifetch_design import Design
from ct_ifetch_env import Environment
from ct_ifetch_model import Model

RULES = {
    "d_pkt_o": ("IF_RST IF_FLUSH IF_JUMP IF_SEQ IF_ZOL_NEW IF_SET_LC IF_ALIGN_ANY IF_PM_WRAP IF_D_HOLD IF_D_NEXT "
                "IF_LAT_FLUSH IF_LAT_SEQ IF_LAT_ZOL IF_LAT_JUMP IF_LAT_CARRY IF_LAT_LE IF_LAT_STALL IF_LAT_WAIT"),
    "link_valid_o": "IF_RST IF_LINK IF_SET_LC IF_LINK_FREE IF_LAT_LINK IF_LAT_WAIT",
    "link_pc_o": "IF_LINK IF_SET_LC",
    "pm_req_o": "IF_RST IF_REQ_IDLE",
    "pm_addr_o": "",
}


@cocotb.test()
async def test_ct_ifetch(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment, Design)
