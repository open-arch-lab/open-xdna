"""Fault matrix for the oxd_perf formal contract."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults

PUBLIC = ["tb/lib/formal/cfg_port.sv"]
BASE = "NUM_EVT=128 SEL_W=7"

PORT_FAULTS = {
    "num2_unimpl": ("CFG_RAZ_WI", "BUG_NUM2_UNIMPL", "NUM_CNT=2 " + BASE),
    "ack_next": ("CFG_ACK", "BUG_ACK_NEXT", "NUM_CNT=4 " + BASE),
    "ack_reset": ("CFG_ACK", "BUG_ACK_RESET", "NUM_CNT=4 " + BASE),
    "rdata_write": ("CFG_RDATA", "BUG_RDATA_WRITE", "NUM_CNT=4 " + BASE),
    "rdata_hold": ("CFG_RDATA", "BUG_RDATA_HOLD", "NUM_CNT=4 " + BASE),
    "raz_offset": ("CFG_RAZ_WI", "BUG_RAZ_OFFSET", "NUM_CNT=4 " + BASE),
    "raz_reserved": ("CFG_RAZ_WI", "BUG_RAZ_RESERVED", "NUM_CNT=4 " + BASE),
}

COUNTER0_FAULTS = {
    "match": ("PERF_MATCH", "BUG_MATCH", "NUM_CNT=4 " + BASE),
    "count_write": ("PERF_COUNT", "BUG_COUNT_WRITE", "NUM_CNT=4 " + BASE),
    "count_clr": ("PERF_COUNT", "BUG_COUNT_CLR", "NUM_CNT=4 " + BASE),
    "count_inc": ("PERF_COUNT", "BUG_COUNT_INC", "NUM_CNT=4 " + BASE),
    "run_stop": ("PERF_RUN", "BUG_RUN_STOP", "NUM_CNT=4 " + BASE),
    "run_start": ("PERF_RUN", "BUG_RUN_START", "NUM_CNT=4 " + BASE),
    "run_same": ("PERF_RUN", "BUG_RUN_SAME", "NUM_CNT=4 " + BASE),
    "control_event": ("PERF_RUN", "BUG_CONTROL_EVENT", "NUM_CNT=4 " + BASE),
    "cmp_write": ("PERF_REG", "BUG_CMP_WRITE", "NUM_CNT=4 " + BASE),
    "clr_write": ("PERF_REG", "BUG_CLR_WRITE", "NUM_CNT=4 " + BASE),
    "wrap": ("PERF_COUNT", "BUG_WRAP", "NUM_CNT=4 " + BASE),
    "reset_reg": ("PERF_REG", "BUG_RESET_REG", "NUM_CNT=4 " + BASE),
    "match_write": ("PERF_MATCH", "BUG_MATCH_WRITE", "NUM_CNT=4 " + BASE),
    "clr_inc": ("PERF_COUNT", "BUG_CLR_INC", "NUM_CNT=4 " + BASE),
    "new_selection": ("PERF_COUNT", "BUG_NEW_SELECTION", "NUM_CNT=4 " + BASE),
    "new_clr_selection": ("PERF_COUNT", "BUG_NEW_CLR_SELECTION", "NUM_CNT=4 " + BASE),
    "new_cmp_value": ("PERF_MATCH", "BUG_NEW_CMP_VALUE", "NUM_CNT=4 " + BASE),
    "inc_second": ("PERF_INC", "BUG_INC_SECOND", "NUM_CNT=4 " + BASE),
    "inc_after_same": ("PERF_INC", "BUG_INC_AFTER_SAME", "NUM_CNT=4 " + BASE),
}

COUNTER1_FAULTS = {
    "count1_write": ("PERF_COUNT", "BUG_COUNT1_WRITE", "NUM_CNT=4 " + BASE),
}

COUNTER3_FAULTS = {
    "cnt3": ("PERF_COUNT", "BUG_CNT3", "NUM_CNT=4 " + BASE),
}


def run_group(name, faults, defines, out):
    return run_faults(
        "oxd_perf", faults, out / name, jobs=4,
        extra_defines=defines, public_files=PUBLIC,
        clean_params="NUM_CNT=4 " + BASE,
    )


if __name__ == "__main__":
    root = Path(os.environ.get("OUT", "build/oxd_perf")) / "negative_formal"
    groups = [
        ("port", PORT_FAULTS, ["PERF_PORT_TASK"]),
        ("cnt0", COUNTER0_FAULTS, ["PERF_COUNTER_TASK", "PERF_INDEX=0"]),
        ("cnt1", COUNTER1_FAULTS, ["PERF_COUNTER_TASK", "PERF_INDEX=1"]),
        ("cnt3", COUNTER3_FAULTS, ["PERF_COUNTER_TASK", "PERF_INDEX=3"]),
    ]
    results = [run_group(name, faults, defines, root) for name, faults, defines in groups]
    total = sum(len(faults) for _, faults, _ in groups)
    print(f"Counterexamples {total if all(results) else 0}/{total}")
    if not all(results):
        raise SystemExit(1)
