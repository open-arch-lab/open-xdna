"""Run the fault bank and require a rule-specific diagnostic for each fault."""
import os
import sys
import time
from pathlib import Path

TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
sys.path.insert(0, str(ROOT / "tb/lib/sim"))
from faults import compile_bank, run_baseline, run_cases

STANDIN = str(TB / "standin/oxd_fifo.sv")
CASES = {
    1: ("FIFO_UPDATE", True),
    2: ("FIFO_READY", False),
    3: ("FIFO_VALID", False),
    4: ("FIFO_HOLD", False),
    5: ("FIFO_COUNT", False),
    6: ("FIFO_DATA", True),
    7: ("FIFO_FULL", False),
    8: ("FIFO_RATE", False),
    9: ("FIFO_UPDATE", True),
    10: ("FIFO_VALID", False),
    11: ("FIFO_DATA", True),
}

PARAMETER_CASES = {
    "WIDTH=33 DEPTH=2 LAT=1": {fault: value for fault, value in CASES.items()
                               if fault not in (10, 11)},
    "WIDTH=33 DEPTH=3 LAT=2": {10: CASES[10]},
    "WIDTH=33 DEPTH=5 LAT=1": {11: CASES[11]},
}


def main():
    output = Path(os.environ.get("OUT", "build/oxd_fifo")).resolve() / "negative"
    start = time.monotonic()
    os.environ["PYTHONPATH"] = str(ROOT / "tb/lib/sim") + os.pathsep + os.environ.get("PYTHONPATH", "")
    results = {}
    for params, cases in PARAMETER_CASES.items():
        os.environ["PARAMS"] = params
        tag = params.replace("=", "").replace(" ", "_")
        binary = compile_bank(ROOT, STANDIN, output / tag, "oxd_fifo", params)
        if not run_baseline(binary, output / tag, "oxd_fifo", params=params):
            raise SystemExit(f"fault-free stand-in failed for {params}")
        results.update(run_cases(binary, output / tag, "oxd_fifo", cases,
                                 params=params))
    for fault, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'} fault {fault} {CASES[fault][0]}")
    if not all(results.values()):
        raise SystemExit("missing fault diagnoses")
    print(f"Detected {sum(results.values())}/{len(results)} in {time.monotonic() - start:.2f}s")


if __name__ == "__main__":
    main()
