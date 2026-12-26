"""Run all condition-specific oxd_perf stand-in faults."""
import os
import sys
from pathlib import Path

TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
sys.path.insert(0, str(ROOT / "tb/lib/sim"))
from faults import compile_bank, run_baseline, run_cases


CASES = {
    1: "PERF_RUN",
    2: "PERF_RUN",
    3: "PERF_RUN",
    4: "PERF_COUNT",
    5: "PERF_INC",
    6: "PERF_COUNT",
    7: "PERF_MATCH",
    8: ("CFG_ACK", False),
    9: ("CFG_ACK", False),
    10: ("CFG_RDATA", False),
    11: "PERF_REG",
    12: "PERF_COUNT",
    13: "PERF_COUNT",
    14: "PERF_MATCH",
    15: "PERF_INC",
    16: "PERF_COUNT",
    17: ("CFG_RDATA", False),
    18: "PERF_RUN",
    19: "CFG_RAZ_WI",
    20: "CFG_ONCE",
    21: "PERF_REG",
}


def run_group(params, cases, out):
    standin = TB / "standin/oxd_perf.sv"
    binary = compile_bank(ROOT, standin, out, "oxd_perf", params=params)
    if not run_baseline(binary, out, "oxd_perf", params=params):
        raise SystemExit(f"baseline failed for {params}")
    results = run_cases(binary, out, "oxd_perf", cases, params=params)
    failures = [fault for fault, detected in results.items() if not detected]
    print(f"{params}: detected {len(cases) - len(failures)}/{len(cases)} faults")
    if failures:
        raise SystemExit(f"fault failures for {params}: {failures}")


def main():
    root_out = Path(os.environ.get("OUT", ROOT / "build/oxd_perf-negative"))
    n4_cases = {fault: rule for fault, rule in CASES.items() if fault not in (12, 19)}
    run_group("NUM_CNT=4", n4_cases, root_out / "n4")
    run_group("NUM_CNT=2", {12: CASES[12], 19: CASES[19]}, root_out / "n2")
    print(f"Detected {len(CASES)}/{len(CASES)} faults")


if __name__ == "__main__":
    main()
