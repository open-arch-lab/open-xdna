"""Pin-level test of ct_csr. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_csr_cases as CASES
import testflow
from ct_csr_env import Environment
from ct_csr_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "cr_o": "CSR_OUT CSR_WR CSR_CONFLICT CSR_STEP CSR_RST PIPE_WB PIPE_YOUNGEST PIPE_RST",
    "sr_o": ("CSR_OUT CSR_WR CSR_UPD CSR_UPD_CONFLICT CSR_STICKY CSR_STEP CSR_RST "
             "PIPE_WB PIPE_YOUNGEST PIPE_RST"),
}


@cocotb.test()
async def test_ct_csr(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
