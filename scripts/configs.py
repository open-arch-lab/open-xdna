"""Run the checks of MODULE on every supported parameter set.

usage: python -B scripts/configs.py [target ...]   (default: lint sim sta struct formal)

JOBS parameter sets run at the same time. The log of each one is in
build/<module>/configs/.
"""

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from module_info import configs, spec


def main():
    module = os.environ["MODULE"]
    targets = sys.argv[1:] or ["lint", "sim", "sta", "struct", "formal"]
    sets = [" ".join(f"{k}={v}" for k, v in c.items()) for c in configs(spec(module))]
    if not sets:
        sys.exit(f"{module}: no supported parameter set")
    logs = Path("build", module, "configs")
    logs.mkdir(parents=True, exist_ok=True)
    # A Make started from a recipe must not share the job slots of its parent.
    env = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MFLAGS", "OUT", "PARAMS")}

    def run(params):
        start = time.monotonic()
        log = logs / f"{params.replace(' ', '_').replace('=', '') or 'default'}.log"
        with log.open("w") as stream:
            code = subprocess.run(["make", "-k", f"MODULE={module}", f"PARAMS={params}", *targets],
                                  env=env, stdout=stream, stderr=subprocess.STDOUT).returncode
        return params, code, time.monotonic() - start, log

    failed = 0
    with ThreadPoolExecutor(int(os.environ.get("JOBS") or 3)) as pool:
        for params, code, seconds, log in pool.map(run, sets):
            failed += code != 0
            print(f"{'FAIL' if code else 'pass'} {params or 'default':40} {seconds:5.0f}s {log}", flush=True)
    print(f"{module}: {len(sets) - failed}/{len(sets)} parameter sets passed {' '.join(targets)}")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
