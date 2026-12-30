"""Check that the environment reports every fault of the stand-in."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "sim"))
from faults import check_module

# {fault: rule}, or {fault: (assertion, False)} if the assertion has to report it alone.
CASES = {
    1: "CFGM_MAP",
    2: "CFGM_PICK",
    3: "CFGM_REQ",
    4: "CFGM_DONE",
    5: "CFGM_NONE",
    6: ("CFGM_ACK", False),
    7: ("CFGM_ERR", False),
    8: ("CFGM_IDLE_OUT", False),
    9: ("CFGM_ONE", False),
    10: ("CFGM_FAIR", False),
    11: "CFGM_ATOMIC",
    12: "CFGM_RST",
    13: ("CFG_ACK", False),
    14: "CFG_ONCE",
    15: ("CFG_RDATA", False),
    16: "CFG_RAZ_WI",
    17: ("CFG_ENV_ADDR_TARGET", False),
}

if __name__ == "__main__":
    check_module("ct_cfg", CASES)
