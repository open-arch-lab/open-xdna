"""Edit the real RTL so that each version breaks one rule, then run the checks on it.

tb/<module>/mutants.py holds the table of faulty versions and calls main(). Entries are

    name: (rule, [(old, new), ...])            checked with the default parameters
    name: (rule, [(old, new), ...], "N=25")    checked with another parameter set

usage: python -B tb/<module>/mutants.py {all,sim,formal} [name ...]

A version counts as detected only if a check reports a behavior that differs from
the spec. Build errors, tool errors and timeouts do not count. With "all" every
version has to be detected by at least one of the two environments, and the ones
that only one of them detects are listed. Every edit has to match the RTL exactly
once, so a change of the RTL shows which entries need work.
"""

import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DETECTED = {
    "sim": re.compile(r"(?:AssertionError: scoreboard|SVA) ((?:[A-Z]+_[A-Z0-9_]+ ?)+)"),
    # Environment rules are checked on generated inputs and say nothing about the RTL.
    "formal": re.compile(r"Assert failed in [^:]+: (?:\S+\.)?((?!\w+_ENV_)(?:[A-Z]+_[A-Z0-9_]+|expected_ports))\b"),
}


def run(module, kind, stages, out, name, rule, edits, params=""):
    rtl = next(Path("docs/spec").glob(f"*/yaml/{module}.yaml")).parent.parent.name
    text = Path("rtl", rtl, f"{module}.sv").read_text()
    for old, new in edits:
        if text.count(old) != 1:
            return name, rule, "STALE", f"edit matches {text.count(old)} times: {old[:60]}"
        text = text.replace(old, new)
    work = out / name
    work.mkdir(parents=True, exist_ok=True)
    source = work / f"{module}.sv"
    source.write_text(text)
    for stage, extra in enumerate(stages):
        log = work / f"run{stage}.log"
        with log.open("w") as stream:
            code = subprocess.run(
                ["make", kind, f"MODULE={module}", f"RTL={source}", f"PARAMS={params}",
                 f"OUT={work}/out{stage}", "SEEDS=1"],
                env={**os.environ, **extra}, stdout=stream, stderr=subprocess.STDOUT).returncode
        found = [m.strip() for m in DETECTED[kind].findall(log.read_text()) if "ERROR" not in m]
        if code:
            break
    if code and found:
        return name, rule, "detected", " ".join(dict.fromkeys(found))
    return name, rule, "MISSED" if not code else "INVALID", str(log)


def sweep(module, kind, mutants, stages, out):
    start = time.monotonic()
    detected = set()
    broken = []
    with ThreadPoolExecutor(int(os.environ.get("JOBS", "3"))) as pool:
        jobs = [pool.submit(run, module, kind, stages, out / kind, name, *entry)
                for name, entry in mutants.items()]
        for job in jobs:
            name, rule, status, detail = job.result()
            print(f"{status:9} {rule:18} {name:32} {detail}", flush=True)
            if status == "detected":
                detected.add(name)
            elif status != "MISSED":
                broken.append(name)
    print(f"{kind}: detected {len(detected)}/{len(mutants)} in {time.monotonic() - start:.0f}s", flush=True)
    return detected, broken


def main(mutants, stages=None):
    """Run the table. stages gives the environment variables of successive runs:
    later ones run only if the earlier ones pass."""
    module = os.environ["MODULE"]
    kinds = ["sim", "formal"] if sys.argv[1] == "all" else [sys.argv[1]]
    names = sys.argv[2:] or list(mutants)
    if not names:
        sys.exit("No faulty version listed")
    chosen = {name: mutants[name] for name in names}
    out = Path(os.environ["OUT"], "mutants")
    results = {kind: sweep(module, kind, chosen, (stages or {}).get(kind, [{}]), out) for kind in kinds}
    for kind in kinds:
        print(f"Not detected by {kind}: {', '.join(n for n in names if n not in results[kind][0]) or 'none'}")
    broken = sorted({n for _, bad in results.values() for n in bad})
    missed = [n for n in names if not any(n in found for found, _ in results.values())]
    if broken or missed:
        sys.exit(f"Not usable: {', '.join(broken) or 'none'}. Not detected at all: {', '.join(missed) or 'none'}")
