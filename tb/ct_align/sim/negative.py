"""Run the ct_align stand-in fault bank."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tb" / "lib" / "sim"))
from faults import compile_bank, run_baseline, run_cases


CASES = {
    1: ("ALIGN_LEN", False),
    2: "ALIGN_LEN",
    3: ("ALIGN_OK", False),
    4: "ALIGN_OK",
    5: ("ALIGN_PKT", False),
    6: "ALIGN_PKT",
    7: "ALIGN_PKT",
    8: "ALIGN_INVALID",
    9: "ALIGN_INVALID",
    10: "ALIGN_PKT",
    11: "ALIGN_PKT",
    12: "ALIGN_PKT",
}


def main():
    os.environ["DIRECTED_ONLY"] = "1"
    root = Path(__file__).resolve().parents[3]
    output = Path(os.environ.get("OUT", root / "build" / "ct_align_negative"))
    binary = compile_bank(root, Path(__file__).parent / "standin" / "ct_align.sv",
                          output, "ct_align")
    if not run_baseline(binary, output, "ct_align"):
        raise SystemExit("fault-free stand-in failed")
    results = run_cases(binary, output, "ct_align", CASES)
    detected = sum(results.values())
    print("Detected %d/%d faults" % (detected, len(results)))
    if detected != len(results):
        raise SystemExit("fault detection failed: %s" % results)


if __name__ == "__main__":
    main()
