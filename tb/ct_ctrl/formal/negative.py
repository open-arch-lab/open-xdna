"""Fault regression for the ct_ctrl formal stand-in."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "formal"))
from faults import run_faults

RULES = (
    'CTRL_RUN', 'CTRL_PHASE', 'CTRL_RST_OUT', 'CTRL_SOFT_RST',
    'CTRL_START', 'CTRL_PAUSE', 'CTRL_ISS', 'CTRL_STEP',
    'CTRL_BUBBLE', 'CTRL_SEQ', 'CTRL_BR_COND', 'CTRL_BR_TARGET',
    'CTRL_JUMP', 'CTRL_LINK', 'CTRL_LINK_HOLD', 'CTRL_ZOL_WR',
    'CTRL_ZOL_DEC', 'CTRL_ZOL_REFETCH', 'CTRL_CMD_IDLE', 'CTRL_DONE',
    'CTRL_ERR', 'CTRL_DRAIN', 'CTRL_HALT', 'CTRL_LONG_WAIT',
    'CTRL_EVT_STALL', 'CTRL_EVT_RUN', 'CTRL_EVT_PKT', 'CTRL_STALL_OUT',
    'CTRL_EN_OUT', 'CTRL_CFG_LAT', 'CTRL_CFG_VAL', 'CTRL_RST',
    'CTRL_CORE_RST', 'CFG_ACK', 'CFG_ONCE', 'CFG_RDATA',
    'CFG_RAZ_WI', 'CTRL_JUMP_LC', 'CTRL_ZOL_REFETCH_PC', 'CTRL_ZOL_REFETCH_LC',
    'CTRL_ZOL_REFETCH_BLOCK', 'CTRL_ZOL_REFETCH_TARGET',
)
ASSERTION = {"CTRL_RST": "CTRL_RST_PORTS", "CTRL_ZOL_REFETCH": "CTRL_ZOL_REFETCH_COMMAND"}
MUTANTS = {rule: (ASSERTION.get(rule, rule), f"BUG_{rule}") for rule in RULES}

if __name__ == "__main__":
    sys.exit(not run_faults("ct_ctrl", MUTANTS, "build/ct_ctrl/negative_formal",
                            public_files=["rtl/ct/ct_pkg.sv", "tb/lib/formal/cfg_port.sv",
                                          "tb/ct_ctrl/formal/decode_control.sv"]))
