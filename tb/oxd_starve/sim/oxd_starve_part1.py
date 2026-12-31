"""Part 1 of the plan of oxd_starve: every test point of the spec once.

"python -B scripts/testplan.py list 1" prints the points of this part.
"""

import random

from oxd_starve_stimulus import complete_wait, reset, waits


def directed(ports):
    """Return [(label, trace), ...]. Each trace starts with a reset.

    The count is not visible, so every trace ends with a complete wait: force_o rises too
    early if the count did not start from 0.
    """
    rng = random.Random(1)
    limit = ports.params["LIMIT"]
    low, high = {"force_o": 0}, {"force_o": 1}
    idle, wait = ports.idle(), ports.idle(wait_i=1)
    served = ports.idle(wait_i=1, served_i=1)
    full = complete_wait(ports)
    return [
        ("served in the first cycle", reset(ports, rng) + [(served, low)] + full),
        ("served one cycle before the limit", reset(ports, rng) + [(wait, low)] * (limit - 2) + [(served, low)] + full),
        ("served at the limit", reset(ports, rng) + [(wait, low)] * limit + [(served, high)] + full),
        ("reset while waiting", reset(ports, rng) + [wait] * 5 + [ports.idle(rst_n=0, wait_i=1)] + full),
        ("withdrawn", reset(ports, rng) + [wait] * 7 + [idle] + full),
        ("served", reset(ports, rng) + [wait] * 9 + [served] + full),
        ("beyond the limit", reset(ports, rng) + full + [(wait, high)] * 40),
        ("withdrawn one cycle before the limit",
         reset(ports, rng) + [(wait, low)] * (limit - 1) + [(idle, low)] + full),
    ]


def sample(cycles, hit):
    """Call hit(name) for every point that the cycles of one directed trace meet."""
    limit = 16
    before = None       # what cleared the count, it counts once a complete wait has followed
    follows = False     # the present wait began right after a service
    forced = 0
    for x, force, last, run in waits(cycles):
        forced = forced + 1 if force else 0
        if forced == 40:
            hit("STARVE_COUNT_2")
        if run == limit and force and not last:
            hit("STARVE_FORCE_1")
            if before:
                hit(before)
            if follows:
                hit("STARVE_COUNT_3")
            before = None
        if x["rst_n"] and x["wait_i"] and not x["served_i"]:
            continue
        follows = bool(x["rst_n"] and x["served_i"])
        if follows:
            before = {0: "STARVE_ENV_SERVED_1_FIRST", limit - 2: "STARVE_ENV_SERVED_1_BEFORE_LIMIT",
                      limit: "STARVE_ENV_SERVED_1_FORCED"}.get(run, "STARVE_COUNT_1_SERVED")
        elif run:
            before = "STARVE_COUNT_1_RESET" if not x["rst_n"] else \
                "STARVE_FORCE_2" if run == limit - 1 else "STARVE_COUNT_1_WITHDRAWN"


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
