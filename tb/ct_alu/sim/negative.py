"""Run each ct_alu fault-bank mutation and require its rule diagnostic."""

import os
import sys
import time
from pathlib import Path

TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
sys.path.insert(0, str(ROOT / "tb/lib/sim"))
from faults import compile_bank, run_baseline, run_cases

STANDIN = str(TB / "standin/ct_alu.sv")
CASES = {
    1: ("ALU_RESULT", True),
    2: ("ALU_RESULT", True),
    3: ("ALU_RESULT", True),
    4: ("ALU_RESULT", True),
    5: ("ALU_RESULT", True),
    6: ("ALU_RESULT", True),
    7: ("ALU_RESULT", True),
    8: ("ALU_RESULT", True),
    9: ("ALU_RESULT", True),
    10: ("ALU_RESULT", True),
    11: ("ALU_RESULT", True),
    12: ("ALU_RESULT", True),
    13: ("ALU_RESULT", True),
    14: ("ALU_RESULT", True),
    15: ("ALU_RESULT", True),
    16: ("ALU_RESULT", True),
    17: ("ALU_CARRY", True),
    18: ("ALU_CARRY", True),
    19: ("ALU_CARRY", True),
    20: ("ALU_CARRY", True),
    21: ("ALU_CARRY", True),
    22: ("ALU_DIVS", True),
    23: ("ALU_DIVS31", True),
    24: ("ALU_DIVS", True),
    25: ("ALU_MUL", True),
    26: ("ALU_MUL", True),
    27: ("ALU_MUL", True),
    28: ("ALU_RESULT", True),
    29: ("ALU_IDLE", False),
    30: ("ALU_RST", True),
    31: ("ALU_RESULT", True),
    32: ("ALU_RESULT", True),
}


def main():
    output = Path(os.environ.get("OUT", "build/ct_alu")).resolve() / "negative"
    start = time.monotonic()
    os.environ["PYTHONPATH"] = str(ROOT / "tb/lib/sim") + os.pathsep + os.environ.get(
        "PYTHONPATH", "")
    binary = compile_bank(ROOT, STANDIN, output, "ct_alu")
    if not run_baseline(binary, output, "ct_alu"):
        raise SystemExit("fault-free stand-in failed")
    results = run_cases(binary, output, "ct_alu", CASES)
    for fault, ok in sorted(results.items()):
        print(f"{'PASS' if ok else 'FAIL'} fault {fault} {CASES[fault][0]}")
    if not all(results.values()):
        raise SystemExit("missing fault diagnoses")
    print(f"Detected {sum(results.values())}/{len(results)} in "
          f"{time.monotonic() - start:.2f}s")


if __name__ == "__main__":
    main()
