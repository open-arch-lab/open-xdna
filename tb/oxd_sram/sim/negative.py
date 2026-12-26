import os
import sys
from pathlib import Path

TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
sys.path.insert(0, str(ROOT / "tb/lib/sim"))
from faults import compile_bank, run_baseline, run_cases


CASES = {
    1: "SRAM_WR", 2: "SRAM_WR", 3: "SRAM_RD",
    4: "SRAM_IDLE", 5: "SRAM_WR", 6: "SRAM_WR",
}


def main():
    root = ROOT
    standin = TB / "standin" / "oxd_sram.sv"
    params = os.environ.get("PARAMS", "DEPTH=512 ADDR_W=9")
    out = Path(os.environ.get("OUT", root / "build" / "oxd_sram-negative"))
    binary = compile_bank(root, standin, out, "oxd_sram", params=params)
    if not run_baseline(binary, out, "oxd_sram", params=params):
        raise SystemExit("baseline failed")
    results = run_cases(binary, out, "oxd_sram", CASES, params=params)
    if not all(results.values()):
        raise SystemExit(f"fault failures: {results}")
    print(f"Detected {sum(results.values())}/{len(results)} faults")


if __name__ == "__main__":
    main()
