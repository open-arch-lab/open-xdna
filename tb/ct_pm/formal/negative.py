"""Fault matrix for the ct_pm port contract."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults

MUTANTS = {
    "fetch_valid": ("PM_FETCH", "BUG_FETCH_VALID", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "fetch_data": ("PM_FETCH_DATA", "BUG_FETCH_DATA", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "fetch_last_row": ("PM_FETCH", "BUG_FETCH_LASTROW", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_wr_mask": ("PM_CFG_WR", "BUG_CFG_WR_MASK", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_wr_last_row": ("PM_CFG_WR", "BUG_CFG_WR_LASTROW", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_wr_repeat": ("PM_CFG_WR", "BUG_CFG_WR_REPEAT", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_wr_depth1024": ("PM_CFG_WR", "BUG_CFG_WR_DEPTH1024", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_rd_data": ("PM_CFG_RD", "BUG_CFG_RD_DATA", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_rd_last_row": ("PM_CFG_RD", "BUG_CFG_RD_LASTROW", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_rd_repeat": ("PM_CFG_RD", "BUG_CFG_RD_REPEAT", "PM_DEPTH=1024 STARVE_LIMIT=16"),
}

if __name__ == "__main__":
    if not run_faults("ct_pm", MUTANTS,
                      Path(os.environ.get("OUT", "build/ct_pm")) / "negative_formal",
                      extra_defines=["FORMAL", "CT_PM_CONTROL_TASK"]):
        raise SystemExit(1)
