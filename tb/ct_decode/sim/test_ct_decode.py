"""Pin-level test of ct_decode. tb/lib/sim/testflow.py describes the run."""

import cocotb

import ct_decode_cases as CASES
import testflow
from ct_decode_env import Environment
from ct_decode_model import Model

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "rd_o": "DEC_RD DEC_SREG",
    "agrd_o": "DEC_AGU",
    "agu_o": "DEC_AGU DEC_IDLE",
    "alu_o": "DEC_ALU DEC_SREG DEC_IDLE",
    "mov_o": "DEC_MOV DEC_SREG DEC_IDLE",
    "mova_o": "DEC_MOVA DEC_SREG DEC_IDLE",
    "br_o": "DEC_BR DEC_IDLE",
    "sys_o": "DEC_SYS DEC_SLOT DEC_NO_TEMPLATE DEC_TIER1 DEC_TIER2 DEC_RESERVED DEC_ERR_ALL DEC_IDLE",
    "iev_o": "DEC_IEV DEC_IDLE",
    "lk_o": "DEC_LOCK DEC_IDLE",
    "ss_o": "DEC_STREAM DEC_IDLE",
    "ms_o": "DEC_STREAM DEC_IDLE",
    "tm_o": "DEC_TIER1 DEC_IDLE",
    "ls_o": "DEC_LS DEC_SREG DEC_VSEL DEC_IDLE",
    "scd_o": "DEC_SCD DEC_VSEL DEC_IDLE",
    "mcd_o": "DEC_TIER1 DEC_IDLE",
    "vmov_o": "DEC_VMOV DEC_VSEL DEC_IDLE",
    "vrd_o": "DEC_VRD DEC_VBYP DEC_VSEL DEC_IDLE",
    "t2_o": "DEC_T2 DEC_TIER2 DEC_IDLE",
}


@cocotb.test()
async def test_ct_decode(dut):
    await testflow.run_model(dut, Model, RULES, CASES, Environment)
