"""Run a fault-free baseline and every stand-in fault."""
import os
import sys
import time
from pathlib import Path

TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
sys.path.insert(0, str(ROOT / "tb/lib/sim"))
from faults import compile_bank, run_baseline, run_cases

STANDIN = str(TB / "standin/oxd_rr_arb.sv")
CASES = {
    1: "RR_PICK", 2: "RR_PTR", 3: "RR_PTR", 4: "RR_ANY",
    5: "RR_FAIR", 6: "RR_PICK",
}


def main():
    output = Path(os.environ.get("OUT", "build/oxd_rr_arb")).resolve()
    out = output / "negative"
    start = time.monotonic()
    os.environ["PYTHONPATH"] = str(ROOT / "tb/lib/sim") + os.pathsep + os.environ.get("PYTHONPATH", "")
    params = os.environ.get("PARAMS", "")
    binary = compile_bank(ROOT, STANDIN, out / "baseline", "oxd_rr_arb", params)
    if not run_baseline(binary, out, "oxd_rr_arb"):
        raise SystemExit("fault-free stand-in failed")
    results = run_cases(binary, out, "oxd_rr_arb", CASES)
    for fault, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'} fault {fault} {CASES[fault]}")
    if not all(results.values()):
        raise SystemExit("missing fault diagnoses")
    print(f"Detected {sum(results.values())}/{len(results)} in {time.monotonic() - start:.2f}s")


if __name__ == "__main__":
    main()
