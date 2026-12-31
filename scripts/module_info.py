"""Print what the Makefile and the scripts need to know about MODULE.

usage: python -B scripts/module_info.py {sources RTL,configs,comb,static}

sources  design files in compile order: packages, instantiated modules, RTL
configs  one line per supported parameter set, the default set first
comb     outputs that the spec allows to depend on inputs in the same cycle
static   inputs that the chip ties to a fixed value
"""

import ast
import itertools
import os
import re
import sys
from pathlib import Path

INSTANCE = r"\b({})\s+(?:#\s*\(|\w+\s*(?:\[[^\]]*\]\s*)*\()"


def read(path):
    """The text without comments and strings, so names in them do not count."""
    if not path.is_file():
        return ""
    return re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"', " ", path.read_text(), flags=re.S)


def sources(module, rtl):
    files = {p.stem: p for p in sorted(Path("rtl").glob("*/*.sv"))}
    modules = {n: p for n, p in files.items() if not n.endswith("_pkg") and n != module}
    instance = re.compile(INSTANCE.format("|".join(modules) or "$^"))
    order = []

    def visit(path, pattern, known):
        # Post-order: whatever a file uses is listed before it.
        for name in dict.fromkeys(pattern.findall(read(path))):
            if known[name] != path and known[name] not in order:
                visit(known[name], pattern, known)
        if path not in order:
            order.append(path)

    # Files named after a stand-in or a mutant belong to it.
    for part in sorted(rtl.parent.glob(rtl.stem + "_*.sv")):
        if not part.stem.endswith("_pkg"):
            visit(part, instance, modules)
    visit(rtl, instance, modules)
    design, order = order, []

    packages = {n: p for n, p in files.items() if n.endswith("_pkg")}
    package = re.compile(rf"\b({'|'.join(packages)})\b")
    block = next(Path("docs/spec").glob(f"*/yaml/{module}.yaml")).parent.parent.name
    # The testbenches may use these even if the design does not.
    needed = ["oxd_pkg", f"{block}_pkg", f"{module}_pkg"]
    needed += [n for path in design for n in package.findall(read(path))]
    for name in needed:
        if name in packages:
            visit(packages[name], package, packages)
    return order + design


def evaluate(expression, values):
    """Evaluate a restriction. Its operators mean the same in SystemVerilog."""
    allowed = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.BinOp, ast.Add, ast.Sub, ast.Mult,
               ast.LShift, ast.Compare, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq,
               ast.Name, ast.Load, ast.Constant)
    # Python chains comparisons and SystemVerilog does not.
    tree = ast.parse(expression.replace("&&", " and ").replace("||", " or "), mode="eval")
    for node in ast.walk(tree):
        if (not isinstance(node, allowed) or isinstance(node, ast.Compare) and len(node.ops) > 1
                or isinstance(node, ast.Name) and node.id not in values
                or isinstance(node, ast.Constant) and type(node.value) is not int):
            raise ValueError(f"unsupported restriction '{expression}'")
    return bool(eval(compile(tree, "require", "eval"), {"__builtins__": {}}, dict(values)))


def supported(data, values):
    """Whether a complete parameter set is within the supported values."""
    params = data.get("parameters", [])
    return (all(values[p["name"]] in p["allowed"] for p in params)
            and all(evaluate(r, values) for r in data.get("require", [])))


def configs(data):
    """Supported parameter sets. Parameters with a single value are left out."""
    params = data.get("parameters", [])
    names = [p["name"] for p in params]
    choices = [sorted(p["allowed"], key=lambda v, p=p: v != p["default"]) for p in params]
    sets = [dict(zip(names, c)) for c in itertools.product(*choices)]
    free = [p["name"] for p in params if len(p["allowed"]) > 1]
    return [{n: s[n] for n in free} for s in sets if supported(data, s)]


def spec(module):
    import yaml  # the other commands run before the Python environment is active
    files = list(Path("docs/spec").glob(f"*/yaml/{module}.yaml"))
    return yaml.safe_load(files[0].read_text()) if files else {"ports": []}


def main():
    module, command = os.environ["MODULE"], sys.argv[1]
    if command == "sources":
        print(" ".join(map(str, sources(module, Path(sys.argv[2])))))
    elif command == "configs":
        for values in configs(spec(module)):
            print(" ".join(f"{k}={v}" for k, v in values.items()))
    elif command == "comb":
        print(" ".join(p["name"] for p in spec(module)["ports"] if p.get("timing") == "comb"))
    elif command == "static":
        from comb_paths import is_static
        print(" ".join(p["name"] for p in spec(module)["ports"] if p["dir"] == "in" and is_static(p)))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
