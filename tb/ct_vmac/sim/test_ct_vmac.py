"""Pin-level test of ct_vmac. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_vmac_cases as CASES
import testflow
from ct_vmac_env import Environment
from ct_vmac_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "vwr_o": ("VMAC_DECODE VMAC_OFF VMAC_SRC VMAC_ACC VMAC_BYP VMAC_INT VMAC_MOVE VMAC_FLOAT "
              "VMAC_WR VMAC_YOUNG VMAC_RST PIPE_YOUNGEST PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST"),
    "flag_o": "VMAC_OFF VMAC_FLOAT VMAC_FP_FLAG VMAC_YOUNG VMAC_RST PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST",
}


@cocotb.test()
async def test_ct_vmac(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
