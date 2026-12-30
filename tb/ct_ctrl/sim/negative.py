"""Check that the environment reports every fault of the stand-in."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "sim"))
from faults import check_module

# {fault: rule}, or {fault: (assertion, False)} if the assertion has to report it alone.
CASES = {
    1: ("CTRL_RUN", False),
    2: "CTRL_PHASE",
    3: ("CTRL_RST_OUT", False),
    4: "CTRL_SOFT_RST",
    5: "CTRL_START",
    6: "CTRL_PAUSE",
    7: "CTRL_ISS",
    8: "CTRL_STEP",
    9: ("CTRL_BUBBLE", False),
    10: "CTRL_SEQ",
    11: "CTRL_BR_COND",
    12: "CTRL_BR_TARGET",
    13: "CTRL_JUMP",
    14: "CTRL_LINK",
    15: "CTRL_LINK_HOLD",
    16: "CTRL_ZOL_WR",
    17: "CTRL_ZOL_DEC",
    18: "CTRL_ZOL_REFETCH",
    19: ("CTRL_CMD_IDLE", False),
    20: "CTRL_DONE",
    21: "CTRL_ERR",
    22: "CTRL_DRAIN",
    23: "CTRL_HALT",
    24: "CTRL_LONG_WAIT",
    25: "CTRL_EVT_STALL",
    26: ("CTRL_EVT_RUN", False),
    27: "CTRL_EVT_PKT",
    28: ("CTRL_STALL_OUT", False),
    29: ("CTRL_EN_OUT", False),
    30: "CTRL_CFG_LAT",
    31: "CTRL_CFG_VAL",
    32: "CTRL_RST",
    33: ("CTRL_CORE_RST", False),
    34: ("CFG_ACK", False),
    35: "CFG_ONCE",
    36: ("CFG_RDATA", False),
    37: "CFG_RAZ_WI",
}

if __name__ == "__main__":
    check_module("ct_ctrl", CASES)
