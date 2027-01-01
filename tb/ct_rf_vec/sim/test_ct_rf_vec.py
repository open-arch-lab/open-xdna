"""Pin-level test of ct_rf_vec. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_rf_vec_cases as CASES
import testflow
from ct_rf_vec_env import Environment, MV_FIELDS, mv_sources
from ct_rf_vec_model import Model as ReferenceModel


class Model(ReferenceModel):
    """Apply RFV_RD_IDLE at the comparison boundary, keeping the reference intact."""

    def comb(self, inputs):
        expected = super().comb(inputs)
        # The reference captures rd_i with its packet on issue and holds
        # E1 across stalls. Current D controls cannot qualify an E1 read.
        e1 = self.pipe[1]
        if e1 and "op_o" in expected:
            for field in MV_FIELDS - mv_sources(e1):
                expected["op_o"][field] = None
        return expected


STORAGE = ("RFV_WR RFV_GROUP RFV_CROSS RFV_QH RFV_VMOV RFV_BYP RFV_RST "
           "PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_WB PIPE_RBW PIPE_YOUNGEST PIPE_RST")
READ = "RFV_RD RFV_RD_PACK RFV_RD_IDLE RFV_RD_SHARE PIPE_OPND_HOLD"
RULES = {
    "op_o": f"{READ} {STORAGE}",
    "r4_o": f"{READ} {STORAGE}",
    "wb_conflict_o": "RFV_WB_CONFLICT RFV_GROUP RFV_CROSS RFV_QH RFV_VMOV PIPE_WB",
    "rd_conflict_o": "RFV_RD_SHARE RFV_RST PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST",
}


@cocotb.test()
async def test_ct_rf_vec(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
