"""Check the simulation plan of MODULE, or list its situations.

usage: python -B scripts/testplan.py check [limit] | list [part]

tb/<module>/sim/plan.yaml says what simulation has to show, before any stimulus exists:

    points:
      CFG_ONCE_1_HELD:                      # test point of the spec, with a suffix of your own
        bug: once                           # the kind of RTL bug that would show here
        when: the request is held in the cycle of the acknowledge
        expect: no second access starts, and the next request is granted
        part: 1
      ARB_PICK_1_WINNER:
        bug: select
        each: 0..15                         # one situation for each requester, or a list [READ, WRITE]
        when: requester n is alone
        expect: requester n is granted
        part: 1
    none:                                   # kinds of bugs that cannot happen, and why
      hold: the module has no stall input
      fair: {CFG_ONCE: only one requester}
    excluded:                               # test points that make no sense for this module
      CFG_RAZ_WI_1: every address is implemented

Each point is a cover point that a directed trace has to hit, and one trace that hits it
must compare outputs with values derived by hand from the spec (tb/lib/sim/testflow.py).
"each" stands for the points NAME_0 to NAME_15, or NAME_READ and NAME_WRITE. All of them
have to be hit.

"part" is the batch that a point belongs to:

    1  at least one point for every test point of the spec. It runs on the RTL before the
       rest is written, so a wrong reading of the spec shows early.
    2  where RTL usually goes wrong: two events in one cycle, a withdrawn or repeated
       access, a reset or a limit in the middle. "by_hand: false" leaves the check of a
       point to the reference model, where only one rule is at work.
    3  known, but not covered yet. The test leaves these points out.

Plans from before the batches use part 0 as well, and share out parts 1 and 2 by work.

"check" wants a point for every test point of the spec. It also goes through every rule
except the environment rules with every kind of bug below: there is a point, or a reason
in "none", either for the whole module or for this rule. Rules that tb/<module>/sides.yaml
leaves to the formal proof (scripts/testpoints.py) only need their points of part 1.
With a limit, such as 0.5, part 1 needs every test point, and part 2 may have at most half
as many entries as there are test points.

Comment lines at the start of the file hold what all situations have in common, for
example the names of the requesters and the cycle that t stands for. They are kept.

"list" prints the points of one part, or all of them.
"""

import itertools
import os
import re
import sys
from pathlib import Path

import yaml

from testpoints import missing, owner, sides, testpoints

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
FIELDS = {"bug", "when", "expect", "cost", "part", "each", "by_hand"}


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


def values(point):
    """The suffixes that "each" stands for."""
    each = point["each"]
    limits = re.fullmatch(r"(\d+)\.\.(\d+)", str(each))
    return range(int(limits[1]), int(limits[2]) + 1) if limits else each


def cover_points(points, parts=None):
    """Return {name of a cover point: its entry in the plan}, with all that "each" stands for."""
    found = {}
    for name, point in points.items():
        if parts is None or point.get("part", 0) in parts:
            found |= {f"{name}_{value}": point for value in values(point)} if "each" in point else {name: point}
    return found


def malformed(name, point):
    """Yield complaints about one entry."""
    if "each" in point:
        each = point["each"]
        if isinstance(each, list) and (not each or not all(re.fullmatch(r"\w+", str(value)) for value in each)
                                       or len({*map(str, each)}) < len(each)) \
                or not isinstance(each, list) and (not re.fullmatch(r"\d+\.\.\d+", str(each)) or len(values(point)) < 2):
            yield f"{name}: each must be a range such as 0..7 or a list of different names"
    if point.get("part", 0) not in (0, 1, 2, 3):
        yield f"{name}: part must be 1, 2 or 3"
    if point.get("by_hand", True) is not True and (point["by_hand"] is not False or point.get("part") == 1):
        yield f"{name}: by_hand can only be false, and not in part 1"
    if point.get("cost", 1) not in (1, 2, 3):
        yield f"{name}: cost must be 1, 2 or 3"


def problems(plan, situations, limit=None, side=None):
    """Return complaints about the plan. side is {test point: formal, sim or both}."""
    points, none, side = plan["points"], plan["none"], side or {}
    errors, covered = [], set()
    for name, point in points.items():
        rule = rule_of(name, situations)
        if rule is None:
            errors.append(f"{name}: does not start with a test point")
            continue
        if not isinstance(point, dict) or point.keys() - FIELDS:
            errors.append(f"{name}: needs the fields bug, when, expect and part")
            continue
        if point.get("bug") not in KINDS and "_ENV_" not in rule:
            errors.append(f"{name}: unknown kind of bug {point.get('bug')}")
        errors += [f"{name}: {field} is empty" for field in ("when", "expect")
                   if not str(point.get(field) or "").strip()]
        errors += malformed(name, point)
        if limit is not None and point.get("part") in (2, 3) and side.get(owner(name, situations)) == "formal":
            errors.append(f"{name}: the formal proof covers this rule, simulation only needs part 1")
        covered.add((rule, point.get("bug")))
    if errors:
        return errors
    every = cover_points(points)
    if len(every) < sum(len(values(p)) if "each" in p else 1 for p in points.values()):
        errors.append("two entries stand for the same point")
    errors += missing(situations, every, plan["excluded"])
    if limit is not None:
        first = {owner(name, situations) for name, point in points.items() if point.get("part", 0) in (0, 1)}
        errors += [f"{name}: no point in part 1" for name in situations if name not in first | {*plan["excluded"]}]
        second, most = sum(p.get("part") == 2 for p in points.values()), int(limit * len(situations))
        if second > most:
            errors.append(f"part 2 has {second} entries, at most {most} are allowed. Move the least important ones to part 3")

    proven = {rule for rule in {r for r, _, _ in situations.values()}
              if all(side.get(name) == "formal" for name, (r, _, _) in situations.items() if r == rule)}
    rules = [rule for rule in dict.fromkeys(r for n, (r, _, _) in situations.items() if n not in plan["excluded"])
             if "_ENV_" not in rule and rule not in proven]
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
            errors += [f"none: {kind} names the unknown rule {rule}" for rule in reason if rule not in rules and rule not in proven]
    return errors


def main():
    module, command = os.environ["MODULE"], sys.argv[1]
    argument = sys.argv[2] if len(sys.argv) > 2 else None
    plan, situations = load(module), testpoints(module)
    if command == "list":
        for name, point in plan["points"].items():
            if argument in (None, str(point.get("part"))):
                each = f" each {point['each']}" if "each" in point else ""
                model = "" if point.get("by_hand", True) else ", no values by hand"
                print(f"{name}{each}  [{point.get('bug', '-')}{model}]\n    when: {point['when']}\n    expect: {point['expect']}")
        return
    errors = problems(plan, situations, float(argument) if argument else None, sides(module))
    print(*errors, sep="\n", end="\n" if errors else "")
    points = [point for point in plan["points"].values() if isinstance(point, dict)]
    count = len(plan["points"]) if errors else len(cover_points(plan["points"], (0, 1, 2)))
    print(f"{module} plan: {count} points for {len(situations)} test points, {len(errors)} problems")
    print("points per kind: " + ", ".join(f"{kind} {sum(p.get('bug') == kind for p in points)}" for kind in KINDS))
    print("entries per part: " + ", ".join(f"{part}: {sum(p.get('part', 0) == part for p in points)}" for part in range(4)))
    sys.exit(bool(errors))


if __name__ == "__main__":
    main()
