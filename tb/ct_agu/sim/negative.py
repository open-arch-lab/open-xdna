"""Run the ct_agu fault bank and require rule-specific diagnostics."""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tb/lib/sim"))
from faults import compile_bank, run_baseline, run_cases


TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
STANDIN = str(TB / "standin/ct_agu.sv")
CASES = {
    1: "AGU_MODE",
    2: "AGU_MODE",
    3: "AGU_STEP",
    4: "AGU_STEP",
    5: "AGU_WR_IDX",
    6: "AGU_WR_IDX",
    7: "AGU_RST",
    8: "PIPE_STEP",
    9: "PIPE_CTL",
    10: "PIPE_EMPTY",
    11: "PIPE_RST",
    12: "AGU_STEP",
    13: "PIPE_CTL",
    14: "PIPE_EMPTY",
    15: "AGU_RST",
    16: "AGU_MODE",
}


def main():
    output = Path(os.environ.get("OUT", "build/ct_agu")).resolve() / "negative"
    start = time.monotonic()
    os.environ["PYTHONPATH"] = str(ROOT / "tb/lib/sim") + os.pathsep + os.environ.get(
        "PYTHONPATH", "")
    binary = compile_bank(ROOT, STANDIN, output / "default", "ct_agu")
    if not run_baseline(binary, output / "default", "ct_agu"):
        raise SystemExit("fault-free stand-in failed")
    results = run_cases(binary, output / "default", "ct_agu", CASES)
    for fault, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'} fault {fault} {CASES[fault]}")
    if not all(results.values()):
        raise SystemExit("missing fault diagnoses")
    print(f"Detected {sum(results.values())}/{len(results)} in "
          f"{time.monotonic() - start:.2f}s")


if __name__ == "__main__":
    main()
