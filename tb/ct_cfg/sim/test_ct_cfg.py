"""Pin-level test of ct_cfg. tb/lib/sim/testflow.py describes the run."""

from unittest.mock import patch

import cocotb

import testflow
from ct_cfg_coverage import EXCLUDED, POINTS, sample
from ct_cfg_model import Model
from ct_cfg_stimulus import directed, random_trace, violations
from testpoints import missing, testpoints

# The rules that a mismatch of each output points to, separated by spaces.
ACK_RULES = "CFGM_PICK CFGM_DONE CFGM_NONE CFGM_ACK CFGM_FAIR CFGM_RST CFG_ACK CFG_ONCE"
RDATA_RULES = "CFGM_DONE CFGM_NONE CFGM_ACK CFGM_RST CFG_RDATA CFG_RAZ_WI"
PAYLOAD_RULES = "CFGM_PICK CFGM_REQ CFGM_IDLE_OUT CFGM_RST"
RULES = {
    "cfg_ack_o": ACK_RULES,
    "cfg_rdata_o": RDATA_RULES,
    "cfg_err_o": "CFGM_ERR CFGM_RST",
    "cp_ack_o": ACK_RULES,
    "cp_rdata_o": RDATA_RULES,
    "cp_err_o": "CFGM_ERR CFGM_RST",
    "bus_ack_o": ACK_RULES,
    "bus_rdata_o": RDATA_RULES,
    "t_req_o": ("CFGM_MAP CFGM_PICK CFGM_REQ CFGM_DONE CFGM_NONE CFGM_ONE CFGM_FAIR "
                "CFGM_ATOMIC CFGM_RST CFG_ENV_ADDR CFG_ACK CFG_ONCE CFG_RAZ_WI"),
    "t_we_o": PAYLOAD_RULES,
    "t_addr_o": PAYLOAD_RULES + " CFGM_MAP CFG_ENV_ADDR",
    "t_wdata_o": PAYLOAD_RULES,
}


def runner_testpoints(module):
    points = testpoints(module)
    problems = missing(points, POINTS, EXCLUDED)
    assert not problems, "\n".join(problems)
    # The shared runner expects a violation trace for every _ENV_ rule.
    # Here CFG_ENV_ADDR constrains the forwarded output, with its own SVA.
    return {name: entry for name, entry in points.items() if entry[0] != "CFG_ENV_ADDR"}


@cocotb.test()
async def test_ct_cfg(dut):
    with patch.object(testflow, "testpoints", runner_testpoints):
        await testflow.run(dut, Model, RULES, directed, random_trace, violations, sample, POINTS, EXCLUDED)
