"""Run the ct_mov fault bank and require rule-specific diagnostics."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib/sim"))
from faults import compile_bank, run_baseline, run_cases

TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
STANDIN = str(TB / "standin/ct_mov.sv")
CASES = {
    1: "MOV_SRC", 2: "MOV_SRC", 3: "MOV_VAL", 4: "MOV_VAL",
    5: ("MOV_STAGE", False), 6: "MOV_PAIR", 7: ("MOV_CNTR", False),
    8: "MOV_PORT", 9: ("MOV_CONFLICT", False), 10: "MOV_MOVA",
    11: ("MOV_RST", False), 12: "MOV_PORT", 13: "MOV_PAIR", 14: "MOV_SRC",
    15: ("MOV_STAGE", False), 16: "MOV_CNTR", 17: "MOV_MOVA", 18: ("MOV_CONFLICT", False),
}


def main():
    output = Path(os.environ.get("OUT", "build/ct_mov")).resolve() / "negative"
    start = time.monotonic()
    binary = compile_bank(ROOT, STANDIN, output, "ct_mov")
    if not run_baseline(binary, output, "ct_mov"):
        raise SystemExit("fault-free stand-in failed")
    results = run_cases(binary, output, "ct_mov", CASES)
    for fault, ok in sorted(results.items()):
        print(f"{'PASS' if ok else 'FAIL'} fault {fault} {CASES[fault]}")
    if not all(results.values()):
        raise SystemExit("missing fault diagnoses")
    print(f"Detected {sum(results.values())}/{len(results)} in "
          f"{time.monotonic() - start:.2f}s")


if __name__ == "__main__":
    main()
