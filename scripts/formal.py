"""Run every .sby file of a module on the selected design sources.

usage: python -B scripts/formal.py [lint]

These placeholders are replaced before SBY reads the file:
  @FILES@    design files, one per line, for the [files] section
  @SOURCES@  the same files by base name, for a read command in [script]
  @DEFINES@  -D options built from DEFINES
  @PARAMS@   -G options built from PARAMS, for read_slang with an explicit --top
Other paths in [files] are relative to the repository root.

TASKS selects tasks by name. Without it SBY runs the tasks in the group "default", or
all of them if there is no such group.

With "lint" nothing is proven. Verilator reads the sources of every task with the same
top, macros and parameters. SBY itself does not warn about widths or undriven signals,
so a cover point can look at the wrong bits and still be reached.
"""

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# A checker has its own file name, sets initial values and may ignore signals in some tasks.
LINT = ["verilator", "--lint-only", "-Wall", "--assert", "-Wno-DECLFILENAME",
        "-Wno-PROCASSINIT", "-Wno-UNUSEDSIGNAL", "-Wno-UNUSEDPARAM"]


def prepare(root):
    """Fill in the placeholders and return the .sby files to run."""
    design = os.environ["DESIGN_SOURCES"].split()
    values = {
        "@FILES@": "\n".join(design),
        "@SOURCES@": " ".join(Path(src).name for src in design),
        "@DEFINES@": " ".join(f"-D{d}" for d in os.environ.get("DEFINES", "").split()),
        "@PARAMS@": " ".join(f"-G {p}" for p in os.environ.get("PARAMS", "").split()),
    }
    root.mkdir(parents=True, exist_ok=True)
    configs = []
    for script in sorted(Path(os.environ["FORMAL_TB"]).glob("*.sby")):
        text = script.read_text()
        for name, value in values.items():
            text = text.replace(name, value)
        config = root / script.name
        config.write_text(text)
        configs.append(config)
    return configs


def lint_task(work):
    """Return the Verilator messages for the sources that one SBY task reads."""
    commands = [line.split()[1:] for line in (work / "config.sby").read_text().splitlines()
                if line.startswith("read_slang ")]
    if len(commands) != 1:
        return [f"{work}: {len(commands)} read_slang commands, expected one"]
    args = []
    words = iter(commands[0])
    for word in words:
        if word == "--top":
            args += ["--top-module", next(words)]
        elif word == "-G":
            args.append(f"-G{next(words)}")
        else:
            args.append(word)
    result = subprocess.run([*LINT, *args], cwd=work / "src", capture_output=True, text=True)
    if result.returncode == 0:
        return []
    return [line for line in result.stderr.splitlines()
            if line.startswith("%") and "Exiting due to" not in line] or [result.stderr]


def lint(root, jobs, tasks):
    if root.exists():
        shutil.rmtree(root)
    works = []
    for config in prepare(root):
        # Only set up the directory of every task.
        prefix = root / config.stem
        subprocess.run(["sby", "--setup", "--prefix", str(prefix), str(config), *tasks],
                       check=True, stdout=subprocess.DEVNULL)
        works += [path.parent for path in sorted(root.glob(f"{config.stem}*/config.sby"))]
    messages = {}
    with ThreadPoolExecutor(jobs) as pool:
        for work, lines in zip(works, pool.map(lint_task, works)):
            for line in lines:
                messages.setdefault(line, []).append(work.name)
    for line, names in messages.items():
        more = f" and {len(names) - 1} more" if len(names) > 1 else ""
        print(f"{line} [{names[0]}{more}]")
    if messages:
        sys.exit(f"Lint of the formal checkers failed: {len(messages)} messages")
    if works:
        print(f"No warnings in the formal checkers, {len(works)} tasks")


def prove(root, jobs, tasks):
    configs = prepare(root)
    if not configs:
        sys.exit(f"No .sby file in {os.environ['FORMAL_TB']}")
    failed = []
    for config in configs:
        result = subprocess.run(["sby", "-f", "-j", str(jobs), "--prefix",
                                 str(root / config.stem), str(config), *tasks])
        if result.returncode:
            failed.append(config.name)
    if failed:
        sys.exit(f"Formal failed: {', '.join(failed)}")


def main():
    run, name = (lint, "formal_lint") if sys.argv[1:] == ["lint"] else (prove, "formal")
    run(Path(os.environ["OUT"], name), int(os.environ.get("FORMAL_JOBS", "4")),
        os.environ.get("TASKS", "").split())


if __name__ == "__main__":
    main()
