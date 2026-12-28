"""Run the ct_rf_scalar stand-in fault bank and environment monitors."""

import os
import sys
import time
from pathlib import Path

TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
sys.path.insert(0, str(ROOT / "tb/lib/sim"))
from faults import _run, compile_bank, run_baseline, run_cases, run_one

STANDIN = str(TB / "standin/ct_rf_scalar.sv")
CASES = {
    1: ("RFS_CONFLICT", False),
    2: ("RFS_CONFLICT", False),
    3: ("RFS_CONFLICT", False),
    4: ("RFS_CONFLICT", False),
    5: ("PIPE_OPND_HOLD", False),
}


def monitor_case(binary, output, rule):
    failed, count, lines = _run(
        binary, output / ("monitor_" + rule), "ct_rf_scalar", 0, 3491,
        scoreboard=False, sva_rule=rule)
    del failed
    marker = "SVA ERROR " + rule
    return count > 0 and any(marker in line for line in lines)


def main():
    output = Path(os.environ.get("OUT", "build/ct_rf_scalar")).resolve() / "negative"
    start = time.monotonic()
    os.environ["PYTHONPATH"] = (str(ROOT / "tb/lib/sim") + os.pathsep +
                                 os.environ.get("PYTHONPATH", ""))
    binary = compile_bank(ROOT, STANDIN, output, "ct_rf_scalar")
    if not run_baseline(binary, output, "ct_rf_scalar"):
        raise SystemExit("fault-free stand-in failed")
    results = run_cases(binary, output, "ct_rf_scalar", CASES)
    monitor_results = {
        "PIPE_ENV_STEP": monitor_case(binary, output, "PIPE_ENV_STEP"),
        "RFS_ENV_WR": monitor_case(binary, output, "RFS_ENV_WR"),
    }
    for fault, ok in sorted(results.items()):
        print(f"{'PASS' if ok else 'FAIL'} fault {fault} {CASES[fault][0]} SVA")
    for rule, ok in monitor_results.items():
        print(f"{'PASS' if ok else 'FAIL'} monitor {rule}")
    detected = sum(results.values())
    total = len(results)
    print(f"Counterexamples {detected}/{total}")
    if detected != total or not all(monitor_results.values()):
        raise SystemExit("missing fault or environment diagnosis")
    print(f"negative elapsed {time.monotonic() - start:.2f}s")


if __name__ == "__main__":
    main()
