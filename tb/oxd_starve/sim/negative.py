"""Check that the environment reports every fault of the stand-in."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "sim"))
from faults import check_module

# {fault: rule}, or {fault: (assertion, False)} if the assertion has to report it alone.
CASES = {
    1: "STARVE_COUNT",
    2: "STARVE_COUNT",
    3: "STARVE_COUNT",
    4: "STARVE_COUNT",
    5: ("STARVE_FORCE", False),
    6: ("STARVE_FORCE", False),
    7: ("STARVE_FORCE", False),
}

if __name__ == "__main__":
    check_module("oxd_starve", CASES)
