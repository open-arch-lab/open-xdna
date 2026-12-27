"""Run the ct_pm stand-in fault bank and check rule-level diagnostics."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tb" / "lib" / "sim"))
from faults import compile_bank, run_baseline, run_cases


STANDIN = ROOT / "tb" / "ct_pm" / "sim" / "standin" / "ct_pm.sv"
OUT = ROOT / "build" / "ct_pm_fault_bank"

# The second item is the diagnostic expected from the pin scoreboard or SVA.
# A false third item runs the case with the scoreboard disabled.
CASES = {
    1: ("PM_GRANT", True),
    2: ("PM_GRANT", True),
    3: ("PM_RDY", True),
    4: ("PM_RDY", True),
    5: ("PM_STARVE", False),
    6: ("PM_STARVE", False),
    7: ("PM_FETCH", False),
    8: ("PM_FETCH", False),
    9: ("PM_CFG_WR", False),
    10: ("PM_CFG_WR", False),
    11: ("PM_CFG_RD", False),
    12: ("PM_CFG_RD", False),
    13: ("PM_ZERO", False),
    14: ("PM_ZERO", False),
    15: ("PM_ZERO_REG", False),
    16: ("PM_ZERO_REG", False),
    17: ("PM_ZERO_WAIT", False),
    18: ("PM_ZERO_WAIT", False),
    19: ("CFG_ONCE", False),
    20: ("CFG_ONCE", False),
    21: ("CFG_RDATA", False),
    22: ("CFG_RDATA", False),
    23: ("PM_RST", False),
    24: ("PM_RST", False),
    25: ("PM_RST_MID", False),
    26: ("PM_RST_MID", False),
    27: ("PM_GRANT", True),
    28: ("PM_GRANT", True),
    29: ("PM_RDY", True),
    30: ("PM_STARVE", False),
    31: ("PM_FETCH", False),
    32: ("PM_CFG_WR", False),
    33: ("CFG_RDATA", False),
    34: ("PM_RST", False),
    35: ("PM_RDY", True),
}


if __name__ == "__main__":
    binary = compile_bank(ROOT, STANDIN, OUT, "ct_pm")
    if not run_baseline(binary, OUT, "ct_pm"):
        raise SystemExit("clean stand-in did not pass")
    results = run_cases(binary, OUT, "ct_pm", CASES)
    failed = [fault for fault, detected in sorted(results.items()) if not detected]
    for fault, detected in sorted(results.items()):
        print(f"fault {fault:02d}: {'detected' if detected else 'MISSED'}")
    if failed:
        raise SystemExit(f"undetected faults: {failed}")
    print(f"negative PASS {len(results)}/{len(CASES)}")
