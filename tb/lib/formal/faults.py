"""Common bounded fault-regression runner for small port-only formal contracts."""

import re
import resource
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def _config(module, rule, macro, depth, mode):
    here = Path(f"tb/{module}/formal")
    defines = []
    if rule is None or rule in ("STARVE_COUNT", "STARVE_FORCE"):
        defines.append("-DNO_ENV_ASSUME")
    if macro:
        defines.append(f"-D{macro}")
    flags = " ".join(defines)
    target = f"contract.{rule}"
    select = "select -assert-any t:$check" if rule is None else (
        f"select -assert-count 1 c:{target}\n"
        f"chformal -assert -remove t:$check c:{target} %d\nopt_clean"
    )
    return f"""[options]
mode {mode}
depth {depth}
timeout 40

[engines]
smtbmc --nomem boolector

[script]
plugin -i slang
read_slang --top {module} {flags} {module}.sv reset_history.sv checks.sv
prep -top {module}
{select}

[files]
{here / 'standin' / (module + '.sv')}
{here / 'checks.sv'}
tb/lib/formal/reset_history.sv
"""


def _run(config, path, timeout=55):
    log = path.with_suffix(".log")
    path.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w") as output:
        result = subprocess.run(
            ["sby", "-f", "-j", "1", "--prefix", str(path)],
            input=config, text=True, stdout=output, stderr=subprocess.STDOUT,
            timeout=timeout,
        )
    status = path / "status"
    return result, log.read_text(), status.read_text().split()[0] if status.is_file() else "ERROR"


def run_faults(module, mutants, out, jobs=4):
    """Run the clean stand-in first, then each macro/rule mutation in parallel."""
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    limit = 1792 * 1024**2
    if soft == resource.RLIM_INFINITY or soft > limit:
        resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
    root = Path(out)
    good_path = root / "clean"
    good, _, good_status = _run(_config(module, None, None, 22, "prove"), good_path)
    if good.returncode or good_status != "PASS":
        print("FAIL clean stand-in")
        return False
    print("PASS clean stand-in", flush=True)

    def mutation(item):
        fault, (rule, macro) = item
        path = root / fault
        result, text, status = _run(_config(module, rule, macro, 21, "bmc"), path)
        target = f"contract.{rule}"
        found = re.search(r"Assert failed in [^:]+: " + re.escape(target) + r"(?:\s|$)", text)
        passed = result.returncode == 2 and status == "FAIL" and found and \
            (path / "engine_0/trace.yw").is_file()
        print(f"{'PASS' if passed else 'FAIL'} {fault} ({rule})", flush=True)
        return bool(passed)

    with ThreadPoolExecutor(max_workers=min(jobs, len(mutants))) as pool:
        results = list(pool.map(mutation, mutants.items()))
    print(f"Counterexamples {sum(results)}/{len(results)}", flush=True)
    return all(results)
