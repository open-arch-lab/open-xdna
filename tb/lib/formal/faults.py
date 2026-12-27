"""Common bounded fault-regression runner for small port-only formal contracts."""

import re
import resource
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def _assertions(module, public_files):
    """Return the names of the assertions in checks.sv and the public files, or none if a
    list of names could leave one out: some have no name, or a macro decides which exist."""
    sources = [Path(f"tb/{module}/formal/checks.sv"), *map(Path, public_files or [])]
    text = re.sub(r"//[^\n]*|/\*[\s\S]*?\*/", "",
                  "\n".join(source.read_text() for source in sources))
    always = conditional = ""
    depth = 0
    for line in text.splitlines(keepends=True):
        depth += len(re.findall(r"`ifn?def\b", line)) - len(re.findall(r"`endif\b", line))
        if depth:
            conditional += line
        else:
            always += line
    names = re.findall(r"\b(\w+)\s*:\s*assert\b", always)
    if re.search(r"\bassert\b", conditional) or len(names) != len(re.findall(r"\bassert\b", always)):
        return []
    return list(dict.fromkeys(names))


def _config(module, rule, macro, depth, mode, params="", no_env=False,
            extra_defines=None, public_files=None):
    here = Path(f"tb/{module}/formal")
    defines = []
    if no_env:
        defines.append("-DNO_ENV_ASSUME")
    if macro:
        defines.append(f"-D{macro}")
    if extra_defines:
        defines.extend(f"-D{name}" for name in extra_defines)
    flags = " ".join(defines)
    parameter_flags = " ".join(f"-G {item}" for item in params.split())
    public_files = list(public_files or [])
    public_sources = " ".join(Path(item).name for item in public_files)
    if rule is None:
        select = "select -assert-any t:$check"
    else:
        target = f"c:*{rule}"
        select = f"""select -clear
select -set all t:$check
select -set target {target}
select -assert-any @target
select -none
chformal -assert -remove @all @target %d
opt_clean
select -clear
select -assert-any t:$check"""
    file_lines = [str(here / 'standin' / (module + '.sv')),
                  str(here / 'checks.sv'),
                  'tb/lib/formal/reset_history.sv'] + public_files
    file_lines_text = "\n".join(file_lines)
    return f"""[options]
mode {mode}
depth {depth}
timeout 120

[engines]
{"abc pdr" if mode == "prove" else "smtbmc --nomem boolector"}

[script]
plugin -i slang
read_slang --top {module} {parameter_flags} {flags} {module}.sv reset_history.sv {public_sources} checks.sv
prep -top {module}
{select}

[files]
{file_lines_text}
"""


def _run(config, path, timeout=150):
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


def run_faults(module, mutants, out, jobs=4, extra_defines=None,
               memory_limit_mb=1792, clean_params="", public_files=None,
               clean_rule=None):
    """Run the clean stand-in first, then each macro/rule mutation in parallel."""
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    limit = memory_limit_mb * 1024**2
    if soft == resource.RLIM_INFINITY or soft > limit:
        resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
    root = Path(out)

    # One proof of all assertions takes much longer than one for each, side by side.
    # Task macros select a part of the assertions already.
    if clean_rule:
        proofs = [clean_rule]
    elif extra_defines:
        proofs = [None]
    else:
        proofs = _assertions(module, public_files) or [None]

    def clean(item):
        index, rule = item
        result, _, status = _run(_config(module, rule, None, 22, "prove", clean_params,
                                         extra_defines=extra_defines,
                                         public_files=public_files), root / f"clean{index}")
        return status if status != "PASS" else "ERROR" if result.returncode else "PASS"

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        states = list(pool.map(clean, enumerate(proofs)))
    if any(state != "PASS" for state in states):
        print("FAIL clean stand-in: " + ", ".join(
            f"{rule or 'all rules'} {state}" for rule, state in zip(proofs, states) if state != "PASS"))
        return False
    print("PASS clean stand-in", flush=True)

    cases = []
    for fault, spec in mutants.items():
        if isinstance(spec, tuple):
            spec = [spec]
        for item in spec:
            rule, macro, *options = item
            params = options[0] if options else ""
            no_env = options[1] if len(options) > 1 else False
            cases.append((fault, rule, macro, params, no_env))

    def mutation(item):
        fault, rule, macro, params, no_env = item
        path = root / fault
        if params:
            path = root / f"{fault}_{params.replace(' ', '_').replace('=', '')}"
        result, text, status = _run(
            _config(module, rule, macro, 21, "bmc", params, no_env,
                    extra_defines, public_files), path
        )
        found = re.search(
            r"Assert failed in [^:]+: (?:[^\s:]+\.)*" +
            re.escape(rule) + r"(?:\s|$)", text)
        passed = result.returncode == 2 and status == "FAIL" and found and \
            (path / "engine_0/trace.yw").is_file()
        print(f"PASS {fault} ({rule})" if passed else
              f"FAIL {fault} ({rule}, SBY status {status})", flush=True)
        return bool(passed)

    with ThreadPoolExecutor(max_workers=min(jobs, len(cases))) as pool:
        results = list(pool.map(mutation, cases))
    print(f"Counterexamples {sum(results)}/{len(results)}", flush=True)
    return all(results)
