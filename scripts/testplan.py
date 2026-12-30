"""Check the simulation plan of MODULE, or share its work out.

usage: python -B scripts/testplan.py check | split [parts] | list [part]

tb/<module>/sim/plan.yaml says what simulation has to show, before any stimulus exists:

    points:
      CFG_ONCE_1_HELD:                      # test point of the spec, with a suffix of your own
        bug: once                           # the kind of RTL bug that would show here
        when: the request is held in the cycle of the acknowledge
        expect: no second access starts, and the next request is granted
        cost: 2                             # 1 easy, 2 needs a sequence, 3 needs a long setup
        part: 1                             # written by split
    none:                                   # kinds of bugs that cannot happen, and why
      hold: the module has no stall input
      fair: {CFG_ONCE: only one requester}
    excluded:                               # test points that make no sense for this module
      CFG_RAZ_WI_1: every address is implemented

Each point is a cover point that a directed trace has to hit, and one trace that hits it
must compare outputs with values derived by hand from the spec (tb/lib/sim/testflow.py).

"check" wants a point for every test point of the spec. It also goes through every rule
except the environment rules with every kind of bug below: there is a point, or a reason
in "none", either for the whole module or for this rule.

"split" gives every point without a part to one of two parts (or the number given) with
about the same cost, and keeps the points of a rule together where possible. Part 0 marks
points that the environment covered before the plan was extended.

Comment lines at the start of the file hold what all situations have in common, for
example the names of the requesters and the cycle that t stands for. They are kept.

"list" prints the points of one part, or all of them.
"""

import itertools
import os
import sys
from pathlib import Path

import yaml

from testpoints import missing, owner, testpoints

KINDS = {
    "boundary": "first and last element, exactly at a limit and one before or after it, wrap-around",
    "same_cycle": "two events in one cycle, their priority, an update that loses against another one",
    "back_to_back": "the next access starts while the last one is still under way and overwrites its data or tag",
    "once": "an event takes effect twice or never, a held request is accepted again, a pulse lasts too long",
    "hold": "a stall or a freeze: state that moves on, inputs sampled again, the cycle in which it ends",
    "cancel": "a withdrawn, killed or flushed access that still leaves a trace, or takes a valid one with it",
    "reset": "reset with content in every stage, together with a request, and the first cycle after it",
    "config": "a configuration write just before, during or after its use, and reads of it at that time",
    "select": "each number, bank, lane, field and mask bit: swapped, truncated, off by one, sign-extended",
    "isolate": "one port or channel disturbs another one, inputs that are not valid reach an output",
    "fair": "rotation and waiting times: when a pointer or a counter starts, moves, stops and clears",
    "idle": "values without activity, data that lingers, status such as busy or idle one cycle early or late",
}
FIELDS = {"bug", "when", "expect", "cost", "part"}


class Loader(yaml.SafeLoader):
    """Refuse a name that is written twice, the first entry would be lost."""


def mapping(loader, node):
    keys = [loader.construct_object(key) for key, _ in node.value]
    twice = sorted({str(key) for key in keys if keys.count(key) > 1})
    if twice:
        raise ValueError(f"written twice: {', '.join(twice)}")
    return yaml.SafeLoader.construct_mapping(loader, node, deep=True)


Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)


def plan_path(module):
    return Path(__file__).resolve().parents[1] / "tb" / module / "sim" / "plan.yaml"


def load(module):
    path = plan_path(module)
    if not path.is_file():
        sys.exit(f"{module} has no {path.name} in {path.parent}")
    try:
        plan = yaml.load(path.read_text(), Loader) or {}
    except (ValueError, yaml.YAMLError) as error:
        sys.exit(f"{path.name}: {error}")
    return {key: plan.get(key) or {} for key in ("points", "none", "excluded")}


def save(path, plan):
    """Write a plan and keep the comment lines that the file starts with."""
    lines = path.read_text().splitlines() if path.is_file() else []
    head = list(itertools.takewhile(lambda line: line.startswith("#") or not line.strip(), lines))
    text = yaml.safe_dump({key: value for key, value in plan.items() if value},
                          allow_unicode=True, sort_keys=False, width=110)
    path.write_text("".join(f"{line}\n" for line in head) + text)


def rule_of(name, situations):
    point = owner(name, situations)
    return situations[point][0] if point else None


def problems(plan, situations):
    """Return complaints about the plan."""
    points, none = plan["points"], plan["none"]
    errors, covered = [], set()
    for name, point in points.items():
        rule = rule_of(name, situations)
        if rule is None:
            errors.append(f"{name}: does not start with a test point")
            continue
        if not isinstance(point, dict) or point.keys() - FIELDS:
            errors.append(f"{name}: needs the fields bug, when, expect and cost")
            continue
        if point.get("bug") not in KINDS and "_ENV_" not in rule:
            errors.append(f"{name}: unknown kind of bug {point.get('bug')}")
        errors += [f"{name}: {field} is empty" for field in ("when", "expect")
                   if not str(point.get(field) or "").strip()]
        if point.get("cost") not in (1, 2, 3):
            errors.append(f"{name}: cost must be 1, 2 or 3")
        covered.add((rule, point.get("bug")))
    errors += missing(situations, points, plan["excluded"])

    rules = [rule for rule in dict.fromkeys(r for n, (r, _, _) in situations.items() if n not in plan["excluded"])
             if "_ENV_" not in rule]
    errors += [f"none: unknown kind of bug {kind}" for kind in none if kind not in KINDS]
    for kind in KINDS:
        reason = none.get(kind)
        for rule in rules:
            why = reason.get(rule) if isinstance(reason, dict) else reason
            if (rule, kind) in covered and why:
                errors.append(f"{rule}: has a point for {kind} and a reason for having none")
            elif (rule, kind) not in covered and not str(why or "").strip():
                errors.append(f"{rule}: no point for {kind}, and no reason in none")
        if isinstance(reason, dict):
            errors += [f"none: {kind} names the unknown rule {rule}" for rule in reason if rule not in rules]
    return errors


def split(points, situations, parts=2):
    """Give the points without a part to parts 1 to n, the cost of them being about even."""
    groups = {}
    for name, point in points.items():
        if point.get("part") is None:
            groups.setdefault(rule_of(name, situations), []).append(name)
    load_of = {part: 0 for part in range(1, parts + 1)}

    def cost(names):
        return sum(points[name]["cost"] for name in names)

    for names in sorted(groups.values(), key=cost, reverse=True):
        lightest = min(load_of, key=load_of.get)
        load_of[lightest] += cost(names)
        for name in names:
            points[name]["part"] = lightest
    # Whole rules rarely come out even, so single points move from the last rules.
    new = [name for names in groups.values() for name in names]
    while True:
        heavy, light = max(load_of, key=load_of.get), min(load_of, key=load_of.get)
        gap = load_of[heavy] - load_of[light]
        name = next((n for n in reversed(new) if points[n]["part"] == heavy and 2 * points[n]["cost"] <= gap), None)
        if name is None:
            return load_of
        points[name]["part"] = light
        load_of[heavy] -= points[name]["cost"]
        load_of[light] += points[name]["cost"]


def main():
    module, command = os.environ["MODULE"], sys.argv[1]
    argument = int(sys.argv[2]) if len(sys.argv) > 2 else None
    plan, situations = load(module), testpoints(module)
    if command == "list":
        for name, point in plan["points"].items():
            if argument in (None, point.get("part")):
                print(f"{name}  [{point.get('bug', '-')}]\n    when: {point['when']}\n    expect: {point['expect']}")
        return
    errors = problems(plan, situations)
    print(*errors, sep="\n", end="\n" if errors else "")
    kinds = {}
    for point in plan["points"].values():
        if isinstance(point, dict):
            kinds[point.get("bug")] = kinds.get(point.get("bug"), 0) + 1
    print(f"{module} plan: {len(plan['points'])} points for {len(situations)} test points, {len(errors)} problems")
    print("points per kind: " + ", ".join(f"{kind} {kinds.get(kind, 0)}" for kind in KINDS))
    if errors:
        sys.exit(1)
    if command == "split":
        load_of = split(plan["points"], situations, argument or 2)
        save(plan_path(module), plan)
        print("cost per part: " + ", ".join(f"{part}: {cost}" for part, cost in load_of.items()))


if __name__ == "__main__":
    main()
