"""Fault matrix for the oxd_evt formal contract."""

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults

GROUPS = {
    "cfg": ("CFG_TASK", None, {
        "cfg_unimplemented": ("CFG_ACK", "BUG_CFG_ACK", ""),
        "cfg_reset": ("CFG_ACK", "BUG_CFG_ACK_RESET", ""),
        "cfg_idle": ("CFG_ACK", "BUG_CFG_ACK_IDLE", ""),
        "cfg_write_rdata": ("CFG_RDATA", "BUG_CFG_RDATA", ""),
        "cfg_next_rdata": ("CFG_RDATA", "BUG_CFG_RDATA_NEXT", ""),
        "cfg_once": ("CFG_ONCE", "BUG_CFG_ONCE", ""),
    }),
    "event": ("EVENT_TASK", None, {
        "evt_out_source": ("EVT_OUT", "BUG_EVT_OUT_SRC", ""),
        "evt_out_fixed": ("EVT_OUT", "BUG_EVT_OUT_FIXED", ""),
        "evt_gen_bad": ("EVT_GEN", "BUG_EVT_GEN_BAD", ""),
        "evt_gen_reserved": ("EVT_GEN", "BUG_EVT_GEN_RESERVED", ""),
    }),
    "status": ("STATUS_TASK", "EVT_STATUS_RD", {
        "evt_status_clear": ("EVT_STATUS_RD", "BUG_EVT_STATUS_CLEAR", ""),
        "evt_status_event": ("EVT_STATUS_RD", "BUG_EVT_STATUS_EVENT", ""),
        "evt_status_rd_same": ("EVT_STATUS_RD", "BUG_EVT_STATUS_RD_SAME", ""),
        "evt_status_rd_index": ("EVT_STATUS_RD", "BUG_EVT_STATUS_RD_INDEX", ""),
    }),
    "timer": ("TIMER_TASK", "EVT_TIMER", {
        "evt_timer_control": ("EVT_TIMER", "BUG_EVT_TIMER_CTRL", ""),
        "evt_timer_event": ("EVT_TIMER", "BUG_EVT_TIMER_EVENT", ""),
        "evt_timer_out": ("EVT_TIMER", "BUG_EVT_TIMER_OUT", ""),
        "evt_timer_hold": ("EVT_TIMER", "BUG_EVT_TIMER_OUT_HOLD", ""),
        "evt_timer_rd_low": ("EVT_TIMER_RD", "BUG_EVT_TIMER_RD_LOW", ""),
        "evt_timer_rd_shadow": ("EVT_TIMER_RD", "BUG_EVT_TIMER_RD_SHADOW", ""),
    }),
    "register": ("REGISTER_TASK", "EVT_REG", {
        "evt_reg_write": ("EVT_REG", "BUG_EVT_REG_WRITE", ""),
        "evt_reg_raz": ("EVT_REG", "BUG_EVT_REG_RAZ", ""),
        "evt_reg_base": ("EVT_REG", "BUG_EVT_REG_BASE", ""),
        "evt_reg_ctrl_read": ("EVT_REG", "BUG_EVT_REG_CTRL_READ", ""),
    }),
}

if __name__ == "__main__":
    root = Path(os.environ.get("OUT", "build/oxd_evt")) / "negative_formal"
    def run_group(item):
        name, (task_define, clean_rule, mutants) = item
        return run_faults("oxd_evt", mutants, root / name, jobs=1,
                          extra_defines=[task_define],
                          public_files=["tb/lib/formal/cfg_port.sv"],
                          clean_rule=clean_rule)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run_group, GROUPS.items()))
    ok = all(results)
    if not ok:
        raise SystemExit(1)
