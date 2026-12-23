"""Run the same pin tests against one selected fault per simulator process."""

import argparse
import os
import re
import resource
import subprocess
import time
from pathlib import Path

from cocotb_tools.check_results import get_results
from cocotb_tools.runner import get_runner

TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
STANDIN = (TB / "standin/ct_lock.sv").relative_to(ROOT)
CASES = {
    1: "LOCK_OP_RESULT", 2: "LOCK_UPDATE", 3: "LOCK_ONE_OP", 4: "LOCK_RR",
    5: "LOCK_PARALLEL", 6: "LOCK_WR_PRIO", 7: "LOCK_GNT", 8: "LOCK_ONCE",
    9: "LOCK_CANCEL", 10: "LOCK_PEND", 11: "LOCK_TAG", 12: "LOCK_REG_RD",
    13: "LOCK_REG_WR", 14: "LOCK_W1C", 15: "LOCK_WIN_RD", 16: "LOCK_WIN_WR",
    17: "LOCK_RAZ_WI", 18: "LOCK_ERR", 19: "LOCK_ACQ_NO_BLOCK",
    20: "LOCK_ACQ_NEG64", 21: "LOCK_GNT_EXCL", 22: "LOCK_REL_BOUND",
    23: "LOCK_WIN_BOUND", 24: "LOCK_RST", 25: "LOCK_RST_MID", 26: "LOCK_RST_FIRST",
    27: "CFG_ACK", 28: "CFG_ONCE", 29: "CFG_RDATA", 30: "CFG_RAZ_WI",
    31: "LOCK_REL_BOUND", 32: "LOCK_REL_BOUND",
}
SVA = {"LOCK_PEND", "LOCK_GNT_EXCL", "LOCK_REL_BOUND", "LOCK_WIN_BOUND",
       "CFG_ACK", "CFG_RDATA"}


def run(binary, out, seed, fault=0):
    name = f"{fault:02d}_{CASES[fault]}" if fault else f"startup_{seed}"
    work = out / name
    work.mkdir(parents=True, exist_ok=True)
    log = work / "run.log"
    args = ["+verilator+rand+reset+2", f"+verilator+seed+{seed}"]
    if fault:
        args.append(f"+fault={fault}")
    try:
        result = get_runner("verilator").test(
            hdl_toplevel="ct_lock_tb", hdl_toplevel_lang="verilog",
            test_module="test_ct_lock", build_dir=binary, test_dir=work,
            seed=seed, plusargs=args, log_file=log,
        )
        count, failures = get_results(result)
        failed = count > 0 and failures > 0
    except SystemExit as exc:
        # Verilator terminates the process on a fatal property failure.
        if not exc.code or not fault:
            raise
        failed = True

    if fault:
        rule = CASES[fault]
        prefix = r"SVA " if rule in SVA else r"AssertionError: scoreboard (?:[A-Z_]+ )*"
        matched = re.search(prefix + rule + r"\b", log.read_text())
        ok = failed and bool(matched)
    else:
        ok = count > 0 and not failed
    print(f"{'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f" see {log}"), flush=True)
    return ok


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--powerup-only", action="store_true",
                        help="replay the last make sim binary in OUT/sim with randomized registers")
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    start = time.monotonic()
    output = Path(os.environ.get("OUT", "build/ct_lock")).resolve()
    os.environ["WAVES"] = "0"
    if args.powerup_only:
        out = output / "powerup"
        binary = output / "sim"
    else:
        out = output / "negative"
        binary = out / "baseline/sim"
        out.mkdir(parents=True, exist_ok=True)
        with (out / "build.log").open("w") as log:
            subprocess.run(["make", "-C", str(ROOT), "sim", "MODULE=ct_lock",
                            f"RTL={STANDIN}", "DEFINES=CT_LOCK_FAULT_BANK",
                            f"OUT={binary.parent}", "WAVES=0"],
                           stdout=log, stderr=subprocess.STDOUT, check=True)
    if not (binary / "ct_lock_tb").is_file():
        raise SystemExit(f"Run make sim MODULE=ct_lock first. Missing binary in {binary}")
    for seed in (3491, 90137):
        if not run(binary, out, seed):
            raise SystemExit("Randomized power-up failed")
    if not args.powerup_only:
        failed = [i for i in CASES if not run(binary, out, 3491, i)]
        print(f"Detected {len(CASES) - len(failed)}/{len(CASES)} in {time.monotonic() - start:.2f}s")
        if failed:
            raise SystemExit(f"Missing or incorrect diagnoses for {failed}")


if __name__ == "__main__":
    main()
