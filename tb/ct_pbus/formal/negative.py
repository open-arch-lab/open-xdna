"""Fault regression for the ct_pbus formal contract."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults

MUTANTS = {
    "start_delay": ("PBUS_START", "BUG_START_DELAY"),
    "start_en": ("PBUS_START", "BUG_START_EN"),
    "req_addr": ("PBUS_REQ", "BUG_REQ_ADDR"),
    "req_we": ("PBUS_REQ", "BUG_REQ_WE"),
    "req_data": ("PBUS_REQ", "BUG_REQ_DATA"),
    "req_change": ("PBUS_REQ_STABLE", "BUG_REQ_CHANGE"),
    "req_drop": ("PBUS_REQ_STABLE", "BUG_REQ_DROP"),
    "done_repeat": ("PBUS_DONE", "BUG_DONE_REPEAT"),
    "done_early": ("PBUS_DONE", "BUG_DONE_EARLY"),
    "stall_late": ("PBUS_STALL", "BUG_STALL_LATE"),
    "stall_early": ("PBUS_STALL", "BUG_STALL_EARLY"),
    "idle_pending": ("PBUS_IDLE", "BUG_IDLE_PENDING"),
    "idle_quiesce": ("PBUS_IDLE", "BUG_IDLE_QUIESCE"),
    "wb_data": ("PBUS_WB", "BUG_WB_DATA"),
    "wb_dst": ("PBUS_WB", "BUG_WB_DST"),
    "quiesce_start": ("PBUS_QUIESCE", "BUG_QUIESCE_START"),
    "quiesce_active": ("PBUS_QUIESCE_KEEP", "BUG_QUIESCE_ACTIVE"),
    "rst_req": ("PBUS_RST", "BUG_RST_REQ"),
    "rst_idle": ("PBUS_RST", "BUG_RST_IDLE"),
}


def main():
    ok = run_faults(
        "ct_pbus",
        MUTANTS,
        "build/negative",
        jobs=3,
        memory_limit_mb=1792,
        public_files=["rtl/common/oxd_pkg.sv", "rtl/ct/ct_pkg.sv"],
    )
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
