"""Check that every fault of the stand-in gives a counterexample for its assertion."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "formal"))
from faults import run_faults

# {name: (assertion, macro)}, or {name: (assertion, macro, parameters, no assumptions)}
MUTANTS = {
    "count_increment": ("STARVE_COUNT", "BUG_STARVE_COUNT"),
    "count_revoke": ("STARVE_COUNT", "BUG_REVOKE"),
    "count_value": ("STARVE_COUNT", "BUG_VALUE"),
    "count_wrap": ("STARVE_COUNT", "BUG_WRAP"),
    "count_reset": ("STARVE_COUNT", "BUG_RESET"),
    "count_cancel": ("STARVE_COUNT", "BUG_CANCEL"),
    "count_wait0_served": ("STARVE_COUNT", "BUG_COUNT_WAIT0_SERVED", "", True),
    "force_early": ("STARVE_FORCE", "BUG_FORCE_EARLY"),
    "force_late": ("STARVE_FORCE", "BUG_FORCE_LATE"),
    "force_oneshot": ("STARVE_FORCE", "BUG_FORCE_ONE"),
}

if __name__ == "__main__":
    sys.exit(not run_faults("oxd_starve", MUTANTS, "build/oxd_starve/negative_formal",
                            public_files=[]))
