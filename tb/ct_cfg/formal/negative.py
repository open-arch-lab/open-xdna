"""Check that every fault of the stand-in gives a counterexample for its assertion."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "formal"))
from faults import run_faults

MUTANTS = {
    "map_perf_last": ("CFGM_MAP", "BUG_MAP_PERF_LAST"),
    "pick_wrap": ("CFGM_PICK", "BUG_PICK_WRAP"),
    "req_addr": ("CFGM_REQ_CMD", "BUG_REQ_ADDR"),
    "req_wdata_bit": ("CFGM_REQ_WDATA", "BUG_REQ_WDATA_BIT"),
    "req_change_in_wait": ("CFGM_REQ_HOLD", "BUG_REQ_CHANGE_IN_WAIT"),
    "req_wdata_in_wait": ("CFGM_REQ_HOLD_WDATA", "BUG_REQ_WDATA_IN_WAIT"),
    "req_linger": ("CFGM_REQ_DROP", "BUG_REQ_LINGER"),
    "req_while_idle": ("CFGM_REQ_IDLE", "BUG_REQ_WHILE_IDLE"),
    "done_drop_ack": ("CFGM_DONE", "BUG_DONE_DROP_ACK"),
    "done_msb": ("CFGM_DONE_RDATA", "BUG_DONE_MSB"),
    "none_drop_ack": ("CFGM_NONE", "BUG_NONE_DROP_ACK"),
    "ack_before_target": ("CFGM_ACK", "BUG_ACK_BEFORE_TARGET"),
    "rdata_after_ack": ("CFGM_ACK_RDATA", "BUG_RDATA_AFTER_ACK"),
    "err_on_read": ("CFGM_ERR", "BUG_ERR_ON_READ"),
    "idle_addr_on_hole": ("CFGM_IDLE_OUT", "BUG_IDLE_ADDR_ON_HOLE"),
    "idle_wdata_on_hole": ("CFGM_IDLE_OUT_WDATA", "BUG_IDLE_WDATA_ON_HOLE"),
    "multi_noc": ("CFGM_ONE", "BUG_MULTI_NOC"),
    "fair_skip_cp": ("CFGM_FAIR", "BUG_FAIR_SKIP_CP"),
    "repeat_target": ("CFGM_ATOMIC", "BUG_REPEAT_TARGET"),
    "lost_target_start": ("CFGM_ATOMIC_COMPLETE", "BUG_LOST_TARGET_START"),
    "rst_wait": ("CFGM_RST_PORTS", "BUG_RST_WAIT"),
    "abort_response": ("CFGM_RST_ABORT", "BUG_ABORT_RESPONSE"),
    "req_unaligned": ("CFG_ENV_ADDR", "BUG_REQ_UNALIGNED"),
    "ack_without_request": ("CFG_ACK", "BUG_ACK_WITHOUT_REQUEST"),
    "reaccept_map": ("CFG_ONCE", "BUG_REACCEPT_MAP"),
    "reaccept_hole": ("CFG_ONCE_NONE", "BUG_REACCEPT_HOLE"),
    "rdata_on_write": ("CFG_RDATA", "BUG_RDATA_ON_WRITE"),
    "raz_wi_target": ("CFG_RAZ_WI_NO_TARGET", "BUG_RAZ_WI_TARGET"),
    "raz_wi_read": ("CFG_RAZ_WI_RDATA", "BUG_RAZ_WI_READ"),
}

if __name__ == "__main__":
    # The full clean proof uses the separate tasks in run.sby.
    sys.exit(not run_faults("ct_cfg", MUTANTS, "build/ct_cfg/negative_formal",
                            clean_rule="CFGM_RST_PORTS"))
