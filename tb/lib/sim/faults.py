"""Compile one fault-bank simulator and run faults in parallel."""
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

from cocotb_tools.check_results import get_results
from cocotb_tools.runner import get_runner

# The parameter set of the make command, for callers that do not name one.
MAKE_PARAMS = os.environ.get("PARAMS", "")


def compile_bank(root, standin, out, module, params=""):
    out.mkdir(parents=True, exist_ok=True)
    command = ["make", "-C", str(root), "sim", f"MODULE={module}",
               f"RTL={standin}", f"DEFINES={module.upper()}_FAULT_BANK",
               f"OUT={out}", "WAVES=0"]
    if params:
        command.append(f"PARAMS={params}")
    with (out / "build.log").open("w") as log:
        subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
    binary = out / "sim"
    if not (binary / f"{module}_tb").is_file():
        raise RuntimeError(f"missing compiled simulator {binary}")
    return binary


def _rules_from_line(line):
    marker = re.search(r"(?:SVA(?: ERROR)?|scoreboard)\s+(.+)", line)
    if not marker:
        return []
    return re.findall(r"\b[A-Z][A-Z0-9]*_[A-Z][A-Z0-9_]*\b", marker.group(1))


def _run(binary, work, module, fault, seed, scoreboard=True, sva_rule=None, params=None):
    work.mkdir(parents=True, exist_ok=True)
    log = work / "run.log"
    # The runner puts the process environment, where make exports these, above extra_env.
    for name in ("SEED", "SCOREBOARD", "PARAMS"):
        os.environ.pop(name, None)
    try:
        plusargs = [f"+fault={fault}"]
        if sva_rule:
            plusargs.append(f"+sva={sva_rule}")
        result = get_runner("verilator").test(
            hdl_toplevel=f"{module}_tb", hdl_toplevel_lang="verilog",
            test_module=f"test_{module}", build_dir=binary, test_dir=work,
            seed=seed, plusargs=plusargs, log_file=log,
            extra_env={"SEED": str(seed), "SCOREBOARD": "1" if scoreboard else "0",
                       "PARAMS": MAKE_PARAMS if params is None else params},
        )
        count, failures = get_results(result)
        failed = count > 0 and failures > 0
    except (SystemExit, RuntimeError) as exc:
        count, failed = 0, bool(getattr(exc, "code", 1))
    return failed, count, log.read_text().splitlines() if log.is_file() else []


def run_one(binary, work, module, fault, expected, seed=3491, scoreboard=True, params=None):
    failed, _, lines = _run(binary, work, module, fault, seed, scoreboard,
                             expected if not scoreboard else None, params)
    rules = [rule for line in lines for rule in _rules_from_line(line)]
    return failed and expected in rules, rules


def run_baseline(binary, out, module, seed=3491, params=None):
    failed, count, _ = _run(binary, out / "baseline", module, 0, seed,
                             params=params)
    return count > 0 and not failed


def run_cases(binary, out, module, cases, seed=3491, params=None):
    def invoke(item):
        fault, expected = item
        if isinstance(expected, (tuple, list)):
            expected, scoreboard = expected
        else:
            scoreboard = True
        return fault, run_one(binary, out / f"fault{fault}", module,
                              fault, expected, seed, scoreboard, params)[0]
    with ThreadPoolExecutor(max_workers=min(4, len(cases))) as pool:
        return dict(pool.map(invoke, cases.items()))
