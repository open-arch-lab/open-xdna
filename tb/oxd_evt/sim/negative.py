"""Run the oxd_evt fault bank and require a rule-specific diagnostic."""
import os
import sys
import time
from pathlib import Path

TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
sys.path.insert(0, str(ROOT / "tb/lib/sim"))
from faults import _run, compile_bank, run_baseline, run_cases


STANDIN = str(TB / "standin/oxd_evt.sv")
CASES = {
    1: "EVT_OUT",
    2: "EVT_GEN",
    3: "EVT_STATUS",
    4: "EVT_TIMER",
    5: ("EVT_TIMER_OUT", False),
    6: ("EVT_TIMER_OUT", False),
    7: "EVT_OUT",
    8: "EVT_STATUS_RD",
    9: ("CFG_ACK", False),
    10: "CFG_ONCE",
    11: ("CFG_RDATA", False),
    12: "CFG_RAZ_WI",
    13: "EVT_OUT",
    14: "EVT_GEN",
    15: "EVT_STATUS_RD",
    16: ("EVT_TIMER_OUT", False),
    17: "EVT_STATUS",
    18: "EVT_REG",
    19: ("EVT_TIMER_OUT", False),
    20: "EVT_TIMER_RD",
    21: ("CFG_ACK", False),
    22: ("CFG_RDATA", False),
}


def main():
    output = Path(os.environ.get("OUT", "build/oxd_evt")).resolve() / "negative"
    start = time.monotonic()
    os.environ["PYTHONPATH"] = str(ROOT / "tb/lib/sim") + os.pathsep + os.environ.get(
        "PYTHONPATH", ""
    )
    binary = compile_bank(ROOT, STANDIN, output / "default", "oxd_evt")
    if not run_baseline(binary, output / "default", "oxd_evt"):
        raise SystemExit("fault-free stand-in failed")
    failed, _, _ = _run(binary, output / "default" / "sva_baseline", "oxd_evt", 0,
                        3491, False, "EVT_TIMER_OUT")
    if failed:
        raise SystemExit("fault-free stand-in failed with SCOREBOARD=0")
    for rule in ("CFG_ACK", "CFG_RDATA"):
        failed, _, _ = _run(binary, output / "default" / ("sva_baseline_" + rule),
                            "oxd_evt", 0, 3491, False, rule)
        if failed:
            raise SystemExit("fault-free stand-in failed with " + rule)
    results = run_cases(binary, output / "default", "oxd_evt", CASES)
    for fault, ok in results.items():
        expected = CASES[fault][0] if isinstance(CASES[fault], tuple) else CASES[fault]
        print(f"{'PASS' if ok else 'FAIL'} fault {fault} {expected}")
    if not all(results.values()):
        raise SystemExit("missing fault diagnoses")
    print(f"Detected {sum(results.values())}/{len(results)} in "
          f"{time.monotonic() - start:.2f}s")


if __name__ == "__main__":
    main()
