"""Fault matrix for the ct_pm port contract."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults

MUTANTS = {
    # PM_GRANT
    "grant_ce": ("PM_GRANT", "BUG_GRANT_CE", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "grant_addr": ("PM_GRANT", "BUG_GRANT_ADDR", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "fetch_valid": ("PM_FETCH", "BUG_FETCH_VALID", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "fetch_data": ("PM_FETCH_DATA", "BUG_FETCH_DATA", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "fetch_last_row": ("PM_FETCH", "BUG_FETCH_LASTROW", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    # PM_RDY and PM_STARVE
    "rdy_reset": ("PM_RDY", "BUG_RDY_SECOND", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "rdy_force": ("PM_RDY", "BUG_RDY_FORCE", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "starve_early": ("PM_STARVE_15", "BUG_STARVE_EARLY", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "starve_late": ("PM_STARVE_16", "BUG_STARVE_LATE", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    # PM_CFG_WR and PM_CFG_RD
    "cfg_wr_mask": ("PM_CFG_WR", "BUG_CFG_WR_MASK", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_wr_last_row": ("PM_CFG_WR", "BUG_CFG_WR_LASTROW", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_wr_repeat": ("PM_CFG_WR", "BUG_CFG_WR_REPEAT", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_wr_depth1024": ("PM_CFG_WR", "BUG_CFG_WR_DEPTH1024", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_rd_data": ("PM_CFG_RD", "BUG_CFG_RD_DATA", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_rd_last_row": ("PM_CFG_RD", "BUG_CFG_RD_LASTROW", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_rd_repeat": ("PM_CFG_RD", "BUG_CFG_RD_REPEAT", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    # PM_ZERO, PM_ZERO_REG and PM_ZERO_WAIT
    "zero_addr": ("PM_ZERO", "BUG_ZERO_ADDR", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "zero_grant": ("PM_ZERO", "BUG_ZERO_GRANT", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "zero_reg_ack": ("PM_ZERO_REG", "BUG_ZERO_REG_ACK", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "zero_reg_rdata": ("PM_ZERO_REG", "BUG_ZERO_REG_RDATA", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "zero_wait_grant": ("PM_ZERO_WAIT", "BUG_ZERO_WAIT_GRANT", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "zero_wait_ack": ("PM_ZERO_WAIT", "BUG_ZERO_WAIT_ACK", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    # Bounds, fetch-loss spacing, and reset
    "bound_noack": ("PM_CFG_BOUND_IDLE", "BUG_BOUND_NOACK", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "bound_delay": ("PM_CFG_BOUND_IDLE", "BUG_BOUND_DELAY", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "loss_extra": ("PM_FETCH_LOSS", "BUG_LOSS_EXTRA", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "loss_gap": ("PM_FETCH_LOSS", "BUG_LOSS_GAP", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "rst_ce": ("PM_RST", "BUG_RST_CE", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "rst_second_ce": ("PM_RST", "BUG_RST_SECOND_CE", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "rst_mid_noack": ("PM_RST_MID", "BUG_RST_MID_NOACK", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "rst_mid_data": ("PM_RST_MID", "BUG_RST_MID_DROP_DATA", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    # Shared configuration-port rules
    "cfg_ack_miss": ("CFG_ACK", "BUG_CFG_ACK_MISS", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_ack_extra": ("CFG_ACK", "BUG_CFG_ACK_EXTRA", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_once_twice": ("CFG_ONCE", "BUG_CFG_ONCE_TWICE", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_once_retry": ("CFG_ONCE", "BUG_CFG_ONCE_RETRY", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_rdata_write": ("CFG_RDATA", "BUG_CFG_RDATA_WRITE", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "cfg_rdata_idle": ("CFG_RDATA", "BUG_CFG_RDATA_IDLE", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "raz_write": ("CFG_RAZ_WI", "BUG_RAZ_WRITE", "PM_DEPTH=1024 STARVE_LIMIT=16"),
    "raz_data": ("CFG_RAZ_WI", "BUG_RAZ_DATA", "PM_DEPTH=1024 STARVE_LIMIT=16"),
}

if __name__ == "__main__":
    if not run_faults("ct_pm", MUTANTS,
                      Path(os.environ.get("OUT", "build/ct_pm")) / "negative_formal",
                      extra_defines=["FORMAL", "CT_PM_CONTROL_TASK"]):
        raise SystemExit(1)
