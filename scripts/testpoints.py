"""List the test points of MODULE, or check that an environment covers them.

usage: python -B scripts/testpoints.py {list,check} [sim|formal]

The verification table of a spec names the situations that every rule has to meet.
Situation n of rule X is test point X_n. Tables of shared documents count as well if
the section refers to them. Rules that synthesis or the netlist check proves have none.

A cover point belongs to a test point if its name is the ID, or starts with the ID and
an underscore. Simulation checks this in every run (tb/lib/sim/testflow.py). For the
formal environment, "check formal" looks for the labels of the cover statements in
tb/<module>/formal/*.sv and for comments of the form

    // NOT_COVERED X_n: reason
"""

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "docs" / "spec"
METHODS = ("断言", "参考模型", "定向测试", "激励约束")
ROW = re.compile(r"^\|\s*`([A-Z][A-Z0-9_]*)`\s*\|\s*([^|]+?)\s*\|\s*(.+?)\s*\|\s*$")


def tables(text):
    """Yield the introduction and the rows of every verification table."""
    section, intro, rows = False, [], []
    for line in text.splitlines():
        if line.startswith("#"):
            section = "验证对应表" in line
        match = ROW.match(line)
        if match and match[2] in METHODS:
            rows.append(match.groups())
        elif section:
            intro.append(line)
    return "\n".join(intro), rows


def situations(rows, prefixes):
    points = {}
    for rule, method, text in rows:
        if not rule.startswith(prefixes):
            continue
        for number, item in enumerate(filter(None, map(str.strip, text.split("；"))), 1):
            points[f"{rule}_{number}"] = (rule, method, item)
    return points


def testpoints(module):
    """Return {ID: (rule, method, situation)}, those of the module first."""
    path = next(SPEC.glob(f"*/yaml/{module}.yaml")).parent.parent
    intro, rows = tables((path / f"{module}.md").read_text())
    points = situations(rows, ("",))
    if "pipeline.md#" in intro:
        points |= situations(tables((path / "pipeline.md").read_text())[1], ("PIPE_",))
    shared = tables((SPEC / "conventions.md").read_text())[1]
    prefixes = tuple(p for p in ("HS_", "CFG_") if f"[`{p}` 规则]" in intro)
    if prefixes:
        points |= situations(shared, prefixes)
    return points


def owner(name, points):
    """Return the ID of the test point that a cover point belongs to."""
    while name not in points and "_" in name:
        name = name.rpartition("_")[0]
    return name if name in points else None


def missing(points, covered, excluded):
    """Return complaints about uncovered points and useless exclusions."""
    seen = {owner(name, points) for name in covered}
    errors = [f"no cover point for {name}: {points[name][2]}"
              for name in points if name not in seen and name not in excluded]
    errors += [f"excluded but not a test point: {name}" for name in excluded if name not in points]
    errors += [f"excluded but covered: {name}" for name in excluded if name in seen]
    errors += [f"excluded without a reason: {name}" for name in excluded if not str(excluded[name]).strip()]
    return errors


def formal(module):
    text = "\n".join(p.read_text() for p in sorted((ROOT / "tb" / module / "formal").glob("*.sv*")))
    excluded = dict(re.findall(r"//\s*NOT_COVERED\s+(\w+)\s*:[ \t]*(.*)", text))
    code = re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)
    return re.findall(r"\b(\w+)\s*:\s*cover\b", code), excluded


def main():
    module, command = os.environ["MODULE"], sys.argv[1]
    points = testpoints(module)
    if command == "list":
        for name, (_, method, text) in points.items():
            print(f"{name}\t{method}\t{text}")
        return
    errors = missing(points, *formal(module))
    print(*errors, sep="\n", end="\n" if errors else "")
    print(f"{module} formal: {len(points)} test points, {len(errors)} problems")
    sys.exit(bool(errors))


if __name__ == "__main__":
    main()
