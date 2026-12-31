"""Run the simulation environment of MODULE with its reference model as the design.

usage: python -B scripts/dry.py

Nothing is compiled, so this works before the RTL exists. It finds values derived by hand
that disagree with the model, stimulus that breaks an environment rule and points of the
plan that are not hit. It says nothing about the design, and the assertions do not run.
PARTS, COVER, SEED and PARAMS have the same meaning as for make sim.
"""

import importlib
import os
import sys
from pathlib import Path


def main():
    module = os.environ["MODULE"]
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "tb" / module / "sim"), str(root / "tb/lib/sim"), str(root / "scripts")]
    import testflow
    test = importlib.import_module(f"test_{module}")
    judged = hasattr(test, "CASES")     # by the model alone, see run_model in testflow.py
    missing = [name for name in ("CASES" if judged else "PARTS", "RULES", "Model", "Environment") if not hasattr(test, name)]
    if missing:
        sys.exit(f"test_{module}.py has no {', '.join(missing)}, so it cannot run without the design")
    if judged:
        run = testflow.run_model(None, test.Model, test.RULES, test.CASES, test.Environment, getattr(test, "Design", None))
    else:
        run = testflow.run_plan(None, test.Model, test.RULES, test.PARTS, test.random_trace, test.violations,
                                test.Environment)
    out = root / os.environ.get("OUT", f"build/{module}") / "dry"
    out.mkdir(parents=True, exist_ok=True)
    os.chdir(out)       # for failure.json and functional.json
    try:
        run.send(None)
    except StopIteration:
        print(f"The stimulus of {module} is legal and reaches every point" if judged else
              f"The model of {module} agrees with everything derived by hand")
    except AssertionError as error:
        sys.exit(f"{error}\nThe last cycles are in {out.relative_to(root)}/failure.json")
    else:
        sys.exit(f"The environment of {module} waits for the simulator")


if __name__ == "__main__":
    main()
