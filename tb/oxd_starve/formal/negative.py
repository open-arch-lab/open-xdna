"""Fault matrix for the oxd_starve formal contract."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "lib" / "formal"))
from faults import run_faults

MUTANTS = {
    "count_increment": ("STARVE_COUNT", "BUG_STARVE_COUNT"),
    "count_revoke": ("STARVE_COUNT", "BUG_REVOKE"),
    "count_value": ("STARVE_COUNT", "BUG_VALUE"),
    "count_wrap": ("STARVE_COUNT", "BUG_WRAP"),
    "count_reset": ("STARVE_COUNT", "BUG_RESET"),
    "count_cancel": ("STARVE_COUNT", "BUG_CANCEL"),
    "count_wait0_served": ("STARVE_COUNT", "BUG_COUNT_WAIT0_SERVED"),
    "force_early": ("STARVE_FORCE", "BUG_FORCE_EARLY"),
    "force_late": ("STARVE_FORCE", "BUG_FORCE_LATE"),
    "force_oneshot": ("STARVE_FORCE", "BUG_FORCE_ONE"),
    "env_served": ("STARVE_ENV_SERVED", "BUG_STARVE_ENV"),
}

if __name__ == "__main__":
    if not run_faults("oxd_starve", MUTANTS,
                      Path(os.environ.get("OUT", "build/oxd_starve")) / "negative_formal"):
        raise SystemExit(1)
