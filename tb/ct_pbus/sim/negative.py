"""Run the ct_pbus stand-in fault bank and check rule-specific diagnostics."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "sim"))
from faults import _run, compile_bank, run_baseline, run_cases


ROOT = Path(__file__).resolve().parents[3]
STANDIN = Path(__file__).resolve().parent / "standin" / "ct_pbus.sv"
OUTPUT = ROOT / "build" / "ct_pbus_negative"


# Faults 12, 21 and 30 deliberately run with the scoreboard disabled.  Their
# selected SVA is therefore the only checker allowed to diagnose the fault.
CASES = {
    1: ("PBUS_ENV_ACK", False),
    2: ("PIPE_NO_SPEC", False),
    3: "PBUS_REQ",
    4: "PBUS_REQ",
    5: "PBUS_REQ",
    6: "PBUS_REQ",
    7: "PBUS_WB",
    8: "PBUS_WB",
    9: "PBUS_WB",
    10: ("PBUS_WB", False),
    11: "PBUS_STALL",
    12: ("PIPE_STALL", False),
    13: "PBUS_IDLE",
    14: ("PIPE_IDLE", False),
    15: "PBUS_REQ",
    16: "PBUS_REQ",
    17: "PBUS_REQ",
    18: "PBUS_REQ",
    19: "PBUS_QUIESCE",
    20: ("PBUS_START", False),
    21: ("PBUS_DONE", False),
    22: "PBUS_WB",
    23: "PBUS_REQ",
    24: "PBUS_REQ",
    25: "PBUS_REQ",
    26: "PBUS_REQ",
    27: "PBUS_REQ",
    28: "PBUS_WB",
    29: "PBUS_WB",
    30: ("PBUS_RST", False),
    31: ("PBUS_RST", False),
    32: ("PBUS_QUIESCE", False),
    33: "PBUS_IDLE",
    34: "PBUS_WB",
}


SVA_RULES = (
    "PBUS_ENV_ACK", "PBUS_START", "PBUS_REQ", "PBUS_DONE",
    "PBUS_STALL", "PBUS_WB", "PBUS_QUIESCE", "PBUS_IDLE", "PBUS_RST",
    "PIPE_ISS", "PIPE_SEQ", "PIPE_OPND_HOLD", "PIPE_NO_SPEC",
    "PIPE_STALL", "PIPE_IDLE",
)


def main():
    os.environ.setdefault("MODULE", "ct_pbus")
    binary = compile_bank(ROOT, STANDIN, OUTPUT / "default", "ct_pbus")
    if not run_baseline(binary, OUTPUT / "default", "ct_pbus"):
        raise SystemExit("fault-free stand-in failed")

    for rule in SVA_RULES:
        failed, _, lines = _run(
            binary, OUTPUT / "default" / ("sva_" + rule), "ct_pbus", 0,
            seed=3491, scoreboard=False, sva_rule=rule)
        text = "\n".join(lines)
        if failed or f"SVA {rule}" in text:
            raise SystemExit(f"fault-free selected SVA failed: {rule}")

    results = run_cases(binary, OUTPUT / "default", "ct_pbus", CASES)
    for fault in sorted(CASES):
        rule = CASES[fault][0] if isinstance(CASES[fault], tuple) else CASES[fault]
        print(f"{'PASS' if results[fault] else 'FAIL'} fault {fault} {rule}")
    detected = sum(results.values())
    print(f"Detected {detected}/{len(CASES)} faults")
    if detected != len(CASES):
        raise SystemExit("missing fault diagnoses")


if __name__ == "__main__":
    main()
