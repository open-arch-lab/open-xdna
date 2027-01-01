"""Pin-level test of ct_vcvt. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_vcvt_cases as CASES
import testflow
from ct_vcvt_env import Environment
from ct_vcvt_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "cv4_o": "VCVT_CV VCVT_PACK VCVT_BF16 VCVT_DECODE VCVT_OFF VCVT_RST PIPE_STEP",
    "cv6_o": "VCVT_CV VCVT_SRS VCVT_DECODE VCVT_OFF VCVT_RST PIPE_STEP",
    "vwr_a_o": "VCVT_WR VCVT_YOUNG VCVT_SRS VCVT_PACK VCVT_BF16 VCVT_FLOOR VCVT_DECODE VCVT_OFF VCVT_RST PIPE_STEP",
    "vwr_u_o": "VCVT_WR VCVT_YOUNG VCVT_UPS VCVT_FP32 VCVT_DECODE VCVT_OFF VCVT_RST PIPE_STEP",
    "flag_o": "VCVT_FLAG VCVT_SRS VCVT_BF16 VCVT_FLOOR VCVT_UPS VCVT_DECODE VCVT_OFF VCVT_RST PIPE_STEP",
}


@cocotb.test()
async def test_ct_vcvt(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
