"""Check that the environment reports every fault of the stand-in."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "sim"))
from faults import check_module

# {fault: rule}, or {fault: (assertion, False)} if the assertion has to report it alone.
CASES = {
    1: "CASC_RX_SEL",
    2: "CASC_RX_PUSH",
    3: "CASC_RD_EN",
    4: "CASC_RD_POP",
    5: "CASC_RD_STALL",
    6: "CASC_RD_WB",
    7: "CASC_WR",
    8: ("CASC_TX_SEL", False),
    9: "CASC_WR_STALL",
    10: "CASC_WR_OFF",
    11: "CASC_CFG",
    12: "CASC_QUIESCE",
    13: "CASC_IDLE",
    14: "CASC_RST",
    15: "CASC_TILE_RST",
    16: ("CASC_RATE", False),
    17: "PIPE_STEP",
    18: ("PIPE_ISS", False),
    19: ("PIPE_SEQ", False),
    20: "PIPE_CTL",
    21: "PIPE_EMPTY",
    22: ("PIPE_OPND_HOLD", False),
    23: "PIPE_ONCE",
    24: ("PIPE_NO_SPEC", False),
    25: ("PIPE_STALL", False),
    26: ("PIPE_IDLE", False),
    27: "PIPE_RST",
    28: "PIPE_QUIESCE",
    29: ("HS_HOLD_TX", False),
    30: ("HS_NO_WAIT_TX", False),
    31: "HS_ORDER",
    32: ("CFG_ACK", False),
    33: "CFG_ONCE",
    34: ("CFG_RDATA", False),
    35: "CFG_RAZ_WI",
    36: "CASC_RST",
    37: "CASC_RST",
    38: "CASC_RST",
    39: ("CASC_RATE", False),
    40: "CASC_CFG",
}

if __name__ == "__main__":
    check_module("ct_casc_if", CASES)
