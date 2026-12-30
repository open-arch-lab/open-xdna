"""Part 1 of the plan of oxd_starve: how the count starts, clears and saturates.

"python -B scripts/testplan.py list 1" prints the points of this part.
"""

import random

from oxd_starve_stimulus import complete_wait, reset


def directed(ports):
    """Return [(label, trace), ...]. Each trace starts with a reset.

    The count is not visible, so every trace ends with a complete wait: force_o rises too
    early if the count did not start from 0.
    """
    rng = random.Random(1)
    idle, wait = ports.idle(), ports.idle(wait_i=1)
    served = ports.idle(wait_i=1, served_i=1)
    full = complete_wait(ports)
    return [
        ("reset while waiting", reset(ports, rng) + [wait] * 5 + [ports.idle(rst_n=0, wait_i=1)] + full),
        ("withdrawn", reset(ports, rng) + [wait] * 7 + [idle] + full),
        ("served", reset(ports, rng) + [wait] * 9 + [served] + full),
        ("served twice", reset(ports, rng) + [wait] * 3 + [served] * 2 + full),
        ("beyond the limit", reset(ports, rng) + full + [(wait, {"force_o": 1})] * 40),
        ("idle before the wait", reset(ports, rng) + [(idle, {"force_o": 0})] * 40 + full),
    ]


def sample(cycles, hit):
    """Call hit(name) for every point that the cycles of one directed trace meet."""
    limit = 16
    run = 0             # cycles that the request has waited before this one
    before = None       # what cleared the count, it counts once a complete wait has followed
    idle = forced = 0
    after_service = -1  # the first cycle of the wait that followed a service at once
    for number, cycle in enumerate(cycles):
        x, force = cycle["in"], cycle["out"]["force_o"]
        if run == limit and force and before:
            hit(before)
            before = None
        forced = forced + 1 if force else 0
        if forced == 2:
            hit("STARVE_COUNT_1_LIMIT")
        if forced == 40:
            hit("STARVE_COUNT_2")
        if x["rst_n"] and x["wait_i"] and not x["served_i"]:
            if run == 0 and before == "STARVE_COUNT_1_SERVED":
                after_service = number
            if run == limit - 1 and not force:
                hit("STARVE_COUNT_1_OTHER")
                if before == "STARVE_COUNT_1_SERVED" and after_service == number - run:
                    hit("STARVE_COUNT_3")
            run = min(run + 1, limit)
            idle = 0
            continue
        if not x["rst_n"]:
            before = "STARVE_COUNT_1_RESET" if run else None
        elif x["wait_i"]:
            twice = number and cycles[number - 1]["in"]["served_i"] and cycles[number - 1]["in"]["rst_n"]
            before = "STARVE_COUNT_3_SERVED_TWICE" if twice else "STARVE_COUNT_1_SERVED"
        else:
            idle += 1
            before = "STARVE_COUNT_1_WITHDRAWN" if run else "STARVE_COUNT_1_IDLE" if idle >= 40 else before
        run = 0


def random_trace(ports, rng):
    """Short waits that end in every way, with a complete wait in between."""
    trace = reset(ports, rng)
    while len(trace) < 1500:
        trace += [ports.idle(wait_i=1)] * rng.randrange(18)
        trace += rng.choice([reset(ports, rng), [ports.idle()] * rng.randrange(1, 4),
                             [ports.idle(wait_i=1, served_i=1)] * rng.randrange(1, 3)])
        if rng.random() < 0.3:
            trace += [ports.idle(wait_i=1)] * (ports.params["LIMIT"] + 1)
    return trace
