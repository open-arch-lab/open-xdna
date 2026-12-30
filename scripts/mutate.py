"""Edit the real RTL so that each version breaks one rule, then run the checks on it.

tb/<module>/mutants.py holds the table of faulty versions and calls main(). Entries are

    name: (rule, [(old, new), ...])            checked with the default parameters
    name: (rule, [(old, new), ...], "N=25")    checked with another parameter set

usage: python -B tb/<module>/mutants.py {all,sim,formal} [name ...]

A version counts as detected only if a check reports a behavior that differs from
the spec. Build errors, tool errors and timeouts do not count. A failed induction does
not count either (UNPROVEN): it may start from a state that the design never reaches, and
it also fails for a correct design if a proof is too weak. With "all" every
version has to be detected by at least one of the two environments, and the ones
that only one of them detects are listed. Every edit has to match the RTL exactly
once, so a change of the RTL shows which entries need work.

One environment may be unable to build a version that the other one detects. A valid
that waits for ready, for example, closes a combinational loop with a driver whose
ready waits for valid. With "all" such a version counts as detected.

skip names versions that one environment cannot reach in any reasonable time, with the
reason: {"formal": {name: reason}}. The other environment has to detect them.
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
    "formal": re.compile(r"(?m)^(?!.*\.induction:).*Assert failed in [^:]+: (?:\S+\.)?((?!\w+_ENV_)(?:[A-Z]+_[A-Z0-9_]+|expected_ports))\b"),
}


def run(module, kind, stages, out, name, rule, edits, params=""):
    rtl = next(Path("docs/spec").glob(f"*/yaml/{module}.yaml")).parent.parent.name
    text = Path("rtl", rtl, f"{module}.sv").read_text()
    for old, new in edits:
        if text.count(old) != 1:
            return name, rule, "STALE", f"edit matches {text.count(old)} times: {old[:60]}"
        text = text.replace(old, new)
    if kind == "formal":
        # Cover points do not judge the design, and most of the time would go into them.
        # The first counterexample settles the version, so the other tasks can stop.
        stages = [{**extra, "COVER": "0", "STOP_ON": DETECTED[kind].pattern} for extra in stages]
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
    if code and "DONE (TIMEOUT" in log.read_text():
        return name, rule, "TIMEOUT", str(log)
    if code and "DONE (UNKNOWN" in log.read_text() and "DONE (ERROR" not in log.read_text():
        return name, rule, "UNPROVEN", str(log)
    return name, rule, "MISSED" if not code else "INVALID", str(log)


def sweep(module, kind, mutants, stages, out, skip):
    start = time.monotonic()
    detected = set()
    broken = []
    for name in sorted(set(skip) & set(mutants)):
        print(f"{'skipped':9} {mutants[name][0]:18} {name:32} {skip[name]}", flush=True)
    mutants = {name: entry for name, entry in mutants.items() if name not in skip}
    with ThreadPoolExecutor(int(os.environ.get("JOBS", "3"))) as pool:
        jobs = [pool.submit(run, module, kind, stages, out / kind, name, *entry)
                for name, entry in mutants.items()]
        for job in jobs:
            name, rule, status, detail = job.result()
            print(f"{status:9} {rule:18} {name:32} {detail}", flush=True)
            if status == "detected":
                detected.add(name)
            elif status not in ("MISSED", "UNPROVEN"):
                broken.append(name)
    print(f"{kind}: detected {len(detected)}/{len(mutants)} in {time.monotonic() - start:.0f}s", flush=True)
    return detected, broken


def main(mutants, stages=None, skip=None):
    """Run the table. stages gives the environment variables of successive runs:
    later ones run only if the earlier ones pass."""
    skip = skip or {}
    unknown = {name for reasons in skip.values() for name in reasons} - set(mutants)
    if unknown:
        sys.exit(f"skip names unknown versions: {', '.join(sorted(unknown))}")
    module = os.environ["MODULE"]
    kinds = ["sim", "formal"] if sys.argv[1] == "all" else [sys.argv[1]]
    names = sys.argv[2:] or list(mutants)
    if not names:
        sys.exit("No faulty version listed")
    chosen = {name: mutants[name] for name in names}
    out = Path(os.environ["OUT"], "mutants")
    results = {kind: sweep(module, kind, chosen, (stages or {}).get(kind, [{}]), out,
                           skip.get(kind, {})) for kind in kinds}
    for kind in kinds:
        print(f"Not detected by {kind}: {', '.join(n for n in names if n not in results[kind][0]) or 'none'}")
    broken = sorted({n for _, bad in results.values() for n in bad}
                    - {n for found, _ in results.values() for n in found})
    # A version that every selected environment skips is not judged in this run.
    missed = [n for n in names if not any(n in found for found, _ in results.values())
              and not all(n in skip.get(kind, {}) for kind in kinds)]
    if broken or missed:
        sys.exit(f"Not usable: {', '.join(broken) or 'none'}. Not detected at all: {', '.join(missed) or 'none'}")
