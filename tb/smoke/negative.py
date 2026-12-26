"""Require a failing make and the matching diagnostic for each injected fault."""

import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CASES = [
    ("function", "sim", "FAULT=1", r"AssertionError: scoreboard mismatch"),
    ("protocol", "sim", "FAULT=2", r"SVA grant without request on lane 0"),
    ("parameter", "lint", "LINT_FLAGS=-GN=1", r"%Error-USERFATAL: .*smoke requires 2 <= N <= 8"),
    ("timing", "sta", "PERIOD=0.10", r"Timing violation \(max\) -"),
    ("warning", "lint", "LINT_FLAGS=-DBAD_LINT", r"%Warning-UNUSEDSIGNAL: .*stray_grant"),
    ("dpi", "sim", "FAULT=3", r"DPI acquire mismatch: ok=0 count=7"),
    ("loop", "synth", "RTL=tb/smoke/smoke_loop.sv", r"ERROR: Found \d+ problems in 'check -assert'"),
]


def run_case(case):
    name, target, injection, pattern = case
    root = Path(os.environ["OUT"]) / "negative"
    log = root / f"{name}.log"
    start = time.monotonic()
    with log.open("w") as output:
        result = subprocess.run(
            ["make", "-C", str(Path.cwd()), "--no-print-directory", target,
             injection, f"OUT={root / name}"],
            stdout=output, stderr=subprocess.STDOUT,
        )
    diagnostic = next((s.strip() for s in log.read_text().splitlines() if re.search(pattern, s)), "")
    expected = result.returncode != 0 and bool(diagnostic)
    print(f"{'PASS' if expected else 'FAIL'} {name} rc={result.returncode} "
          f"{time.monotonic() - start:.2f}s {diagnostic or log}", flush=True)
    return None if expected else name


def main():
    root = Path(os.environ["OUT"]) / "negative"
    root.mkdir(parents=True, exist_ok=True)
    # Each simulation compiles up to four files at once.
    with ThreadPoolExecutor(max_workers=2) as pool:
        failures = [name for name in pool.map(run_case, CASES) if name]
    if failures:
        raise SystemExit(f"Unexpected results: {', '.join(failures)}. See {root}")


if __name__ == "__main__":
    main()
