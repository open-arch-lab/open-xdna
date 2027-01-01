"""Pin-level test of ct_vmv. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_vmv_cases as CASES
import testflow
from ct_vmv_env import Environment
from ct_vmv_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
COMMON = "VMV_DECODE VMV_OFF VMV_RST PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST"
RULES = {
    "vwr_m_o": f"VMV_ALU VMV_PERM VMV_SRS VMV_WR VMV_YOUNG {COMMON}",
    "vwr_c_o": f"VMV_PERM VMV_UPS VMV_FP32 VMV_WR VMV_YOUNG {COMMON}",
    "swr_o": f"VMV_ALU VMV_CMP VMV_PERM VMV_SWR {COMMON}",
    "flag_o": f"VMV_UPS VMV_SRS VMV_FLAG {COMMON}",
}


@cocotb.test()
async def test_ct_vmv(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
