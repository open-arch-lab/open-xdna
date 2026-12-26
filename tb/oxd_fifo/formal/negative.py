"""Fault matrix for the oxd_fifo formal contract."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults

MUTANTS = {
    "update": ("FIFO_COUNT", "BUG_UPDATE", "WIDTH=33 DEPTH=2 LAT=1 CNT_W=5"),
    "ready": ("FIFO_READY", "BUG_READY", "WIDTH=33 DEPTH=2 LAT=1 CNT_W=5"),
    "valid": ("FIFO_VALID", "BUG_VALID", "WIDTH=33 DEPTH=3 LAT=2 CNT_W=5"),
    "count": ("FIFO_COUNT", "BUG_COUNT", "WIDTH=33 DEPTH=2 LAT=1 CNT_W=5"),
    "data": ("FIFO_DATA", "BUG_DATA", "WIDTH=33 DEPTH=3 LAT=1 CNT_W=5"),
    "hold": ("FIFO_HOLD_DATA", "BUG_HOLD", "WIDTH=33 DEPTH=2 LAT=1 CNT_W=5"),
    "full": ("FIFO_FULL_LIMIT", "BUG_FULL", "WIDTH=33 DEPTH=2 LAT=1 CNT_W=5"),
    "rate": ("FIFO_RATE", "BUG_RATE", "WIDTH=33 DEPTH=2 LAT=1 CNT_W=5"),
    "clr_ready": ("FIFO_READY", "BUG_CLR_READY", "WIDTH=33 DEPTH=2 LAT=1 CNT_W=5"),
    "wait_valid": ("FIFO_VALID", "BUG_WAIT_VALID", "WIDTH=33 DEPTH=2 LAT=1 CNT_W=5"),
    "depth_limit": ("FIFO_READY", "BUG_DEPTH_LIMIT", "WIDTH=33 DEPTH=3 LAT=1 CNT_W=5"),
    "high_bit": ("FIFO_DATA", "BUG_HIGH_BIT", "WIDTH=512 DEPTH=2 LAT=1 CNT_W=5"),
    "clr_push": ("FIFO_COUNT", "BUG_CLR_PUSH", "WIDTH=33 DEPTH=2 LAT=1 CNT_W=5"),
    "lat_early": ("FIFO_VALID", "BUG_LAT_EARLY", "WIDTH=33 DEPTH=3 LAT=2 CNT_W=5"),
    "deep_swap": ("FIFO_DATA", "BUG_DEEP_SWAP", "WIDTH=33 DEPTH=16 LAT=1 CNT_W=5"),
    "unaccepted_data": ("FIFO_DATA", "BUG_UNACCEPTED_DATA", "WIDTH=33 DEPTH=2 LAT=1 CNT_W=5"),
    "full_room": ("FIFO_FULL_ROOM", "BUG_DEPTH_LIMIT", "WIDTH=33 DEPTH=3 LAT=1 CNT_W=5"),
    "hold_valid": ("FIFO_HOLD_VALID", "BUG_WAIT_VALID", "WIDTH=33 DEPTH=2 LAT=1 CNT_W=5"),
    "hold_clr": ("FIFO_HOLD_CLR", "BUG_HOLD_CLR", "WIDTH=33 DEPTH=2 LAT=1 CNT_W=5"),
}

if __name__ == "__main__":
    if not run_faults("oxd_fifo", MUTANTS,
                      Path(os.environ.get("OUT", "build/oxd_fifo")) / "negative_formal",
                      extra_defines=["FIFO_CONTROL_TASK", "FIFO_DATA_TASK", "FIFO_COVER_TASK"]):
        raise SystemExit(1)
