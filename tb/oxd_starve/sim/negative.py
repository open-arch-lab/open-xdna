"""Run a fault-free baseline and every stand-in fault."""
import argparse
import os
import time
import sys
from pathlib import Path

TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
sys.path.insert(0, str(ROOT / "tb/lib/sim"))
from faults import compile_bank, run_baseline, run_cases
STANDIN = str(TB / "standin/oxd_starve.sv")
CASES = {
    1: "STARVE_COUNT", 2: "STARVE_COUNT", 3: "STARVE_COUNT", 4: "STARVE_COUNT",
    5: "STARVE_FORCE", 6: "STARVE_FORCE", 7: "STARVE_FORCE",
}



def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--powerup-only", action="store_true")
    args = parser.parse_args()
    output = Path(os.environ.get("OUT", "build/oxd_starve")).resolve()
    out = output / ("powerup" if args.powerup_only else "negative")
    start = time.monotonic()
    os.environ["PYTHONPATH"] = str(ROOT / "tb/lib/sim") + os.pathsep + os.environ.get("PYTHONPATH", "")
    params = os.environ.get("PARAMS", "")
    binary = compile_bank(ROOT, STANDIN, out / "baseline", "oxd_starve", params)
    if not run_baseline(binary, out, "oxd_starve"):
        raise SystemExit("fault-free stand-in or environment monitor failed")
    if args.powerup_only:
        print(f"Power-up passed in {time.monotonic() - start:.2f}s")
        return
    results = run_cases(binary, out, "oxd_starve", CASES)
    for fault, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'} fault {fault} {CASES[fault]}")
    if not all(results.values()):
        raise SystemExit("missing fault diagnoses")
    print(f"Detected {sum(results.values())}/{len(results)} in {time.monotonic() - start:.2f}s")


if __name__ == "__main__":
    main()
