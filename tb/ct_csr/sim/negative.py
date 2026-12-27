"""Run the ct_csr stand-in fault bank."""

import os
import sys
import time
from pathlib import Path

TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
sys.path.insert(0, str(ROOT / "tb/lib/sim"))
from faults import compile_bank, run_baseline, run_cases


RULES = {
    **{fault: "CSR_WR" for fault in range(1, 9)},
    **{fault: "CSR_CONFLICT" for fault in range(9, 12)},
    **{fault: "CSR_UPD_CONFLICT" for fault in range(12, 18)},
    **{fault: "CSR_UPD" for fault in range(18, 20)},
    **{fault: "CSR_STICKY" for fault in range(20, 25)},
    **{fault: "CSR_WR" for fault in range(25, 28)},
    **{fault: "CSR_STEP" for fault in range(28, 31)},
    **{fault: "CSR_RST" for fault in range(31, 34)},
}
CASES = {fault: (rule, True) for fault, rule in RULES.items()}
SVA_CASES = {
    21: ("CSR_STICKY", False),
    22: ("CSR_STICKY", False),
    28: ("CSR_STEP", False),
    29: ("CSR_STEP", False),
}


def main():
    output = Path(os.environ.get("OUT", "build/ct_csr")).resolve() / "negative"
    start = time.monotonic()
    os.environ["PYTHONPATH"] = (str(ROOT / "tb/lib/sim") + os.pathsep +
                              os.environ.get("PYTHONPATH", ""))
    binary = compile_bank(ROOT, str(TB / "standin/ct_csr.sv"), output, "ct_csr")
    if not run_baseline(binary, output, "ct_csr"):
        raise SystemExit("fault-free stand-in failed")
    results = run_cases(binary, output, "ct_csr", CASES)
    sva_results = run_cases(binary, output, "ct_csr", SVA_CASES)
    for fault, ok in sorted(results.items()):
        print(f"{'PASS' if ok else 'FAIL'} fault {fault} {RULES[fault]} scoreboard")
    for fault, ok in sorted(sva_results.items()):
        print(f"{'PASS' if ok else 'FAIL'} fault {fault} {SVA_CASES[fault][0]} SVA")
    if not all(results.values()) or not all(sva_results.values()):
        raise SystemExit("missing fault diagnoses")
    elapsed = time.monotonic() - start
    print(f"Detected {sum(results.values())}/{len(results)} scoreboard, "
          f"{sum(sva_results.values())}/{len(sva_results)} SVA in {elapsed:.2f}s")


if __name__ == "__main__":
    main()
