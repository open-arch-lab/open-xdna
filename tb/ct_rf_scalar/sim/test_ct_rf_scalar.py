"""Pin-level test of ct_rf_scalar. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_rf_scalar_cases as CASES
import testflow
from ct_rf_scalar_env import Environment
from ct_rf_scalar_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
COMMON = ("RFS_FIXED RFS_RD_E1 RFS_WR RFS_GROUP RFS_CROSS RFS_AGU_WR RFS_RST RFS_COMB "
          "PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_WB PIPE_RBW PIPE_YOUNGEST PIPE_OPND_HOLD PIPE_RST")
RULES = {
    "op_o": COMMON + " RFS_RD_E7 RFS_EXT RFS_RD_OTHER RFS_RD_PAIR",
    "agop_o": COMMON + " RFS_RD_AGU",
    "wb_conflict_o": "RFS_CONFLICT RFS_GROUP RFS_CROSS RFS_AGU_WR RFS_COMB PIPE_YOUNGEST",
}


@cocotb.test()
async def test_ct_rf_scalar(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
