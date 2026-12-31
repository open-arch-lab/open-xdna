"""Write the task dependent lines of a generated run.sby from the tables in tasks.py.

tb/<module>/formal/tasks.py holds the tables

    PROOFS = {task: [assertion, ...]}     every assertion of checks.sv is in one of them
    BOUNDED = {task: depth}               proofs that only reach this depth, on purpose
    COVERS = {task: (depth, [cover, ...])}
    DEFINES = {task: [macro, ...]}        for example NO_ENV_ASSUME, to leave out assumptions

Names may end in * for all names with this beginning.
"""

import fnmatch
import re
import runpy
from pathlib import Path

TIMEOUT = 120


class Table:
    def __init__(self, module):
        self.module = module
        self.folder = Path("tb", module, "formal")
        table = runpy.run_path(str(self.folder / "tasks.py"))
        self.proofs, self.bounded = table["PROOFS"], table["BOUNDED"]
        self.covers, self.defines = table["COVERS"], table.get("DEFINES", {})

    def problems(self):
        """Tables that contradict each other, and properties without a task."""
        known = set(self.proofs) | set(self.covers)
        if set(self.proofs) & set(self.covers):
            yield "a task is both a proof and a cover task"
        if set(self.bounded) - set(self.proofs) or set(self.defines) - known:
            yield "BOUNDED or DEFINES names an unknown task"
        text = "\n".join(p.read_text() for p in sorted(self.folder.glob("*.sv")))
        text = re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)
        covers = [names for _, names in self.covers.values()]
        for kind, lists in (("assert", self.proofs.values()), ("cover", covers)):
            chosen = [name for names in lists for name in names]
            for label in dict.fromkeys(re.findall(rf"\b(\w+)\s*:\s*{kind}\b", text)):
                if not any(fnmatch.fnmatchcase(label, name) for name in chosen):
                    yield f"no task for {kind} {label}"


def tasks(module, output):
    table = Table(module)
    problems = list(table.problems())
    if problems:
        raise SystemExit("\n".join([f"tb/{module}/formal/tasks.py:", *problems]))
    for name in (*table.proofs, *table.covers):
        output(name)


def options(module, task, output):
    table = Table(module)
    if task in table.covers:
        output("mode cover")
        output(f"depth {table.covers[task][0]}")
    elif task in table.bounded:
        output("mode bmc")
        output(f"depth {table.bounded[task]}")
    else:
        output("mode prove")
    output(f"timeout {TIMEOUT}")


def engines(module, task, output):
    table = Table(module)
    if task in table.bounded:
        output("smtbmc --nomem --keep-going boolector")     # report every assertion that fails, not only the first
    else:
        output("smtbmc --nomem boolector" if task in table.covers else "abc pdr")


def script(module, task, sources, output):
    """Read the design and remove every property that does not belong to the task."""
    table = Table(module)
    names = table.covers[task][1] if task in table.covers else table.proofs[task]
    defines = "".join(f" -D{name}" for name in table.defines.get(task, []))
    output("plugin -i slang")
    output(f"read_slang --top {module}{defines} {sources}")
    output(f"prep -top {module}")
    for name in names:
        output(f"select -assert-any c:*{name}")
    output("select -set target " + " ".join(f"c:*{name}" for name in names))
    output("chformal -assert -remove t:$check @target %d")
    output("chformal -cover -remove t:$check @target %d")
    output("opt_clean")
