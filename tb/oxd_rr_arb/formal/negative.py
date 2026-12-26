"""Fault matrix for the oxd_rr_arb formal contract."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults


def variants(rule, macro):
    return [
        (rule, macro, "N=4 IDX_W=5"),
        (rule, macro, "N=5 IDX_W=5"),
    ]


def env_variants(rule, macro):
    return [
        (rule, macro, "N=4 IDX_W=5", True),
        (rule, macro, "N=5 IDX_W=5", True),
    ]


MUTANTS = {
    "any": variants("RR_ANY", "BUG_ANY"),
    "pick": variants("RR_PICK", "BUG_PICK"),
    "ptr": variants("RR_PTR", "BUG_PTR"),
    "fair": variants("RR_FAIR", "BUG_FAIR"),
    "idx": variants("RR_PICK", "BUG_IDX"),
    "no_adv": variants("RR_PTR", "BUG_NO_ADV"),
    "last_ptr": variants("RR_PTR", "BUG_LAST_PTR"),
    "reset_ptr": variants("RR_PTR", "BUG_PTR_RESET"),
    "env_req": env_variants("RR_PICK_REQ", "BUG_ENV_REQ"),
    "env_onehot": env_variants("RR_PICK_ONEHOT", "BUG_ENV_ONEHOT"),
    "monitor_env": variants("RR_ENV_ADV", "MONITOR_ENV"),
}


if __name__ == "__main__":
    if not run_faults(
        "oxd_rr_arb", MUTANTS,
        Path(os.environ.get("OUT", "build/oxd_rr_arb")) / "negative_formal",
    ):
        raise SystemExit(1)
