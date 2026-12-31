"""Part 2 of the plan of oxd_starve: events at the limit, twice in a row and without a request.

"python -B scripts/testplan.py list 2" prints the points of this part.
"""

import random

from oxd_starve_stimulus import complete_wait, reset, waits


def directed(ports):
    """Return [(label, trace), ...]. Each trace starts with a reset."""
    rng = random.Random(2)
    limit = ports.params["LIMIT"]
    low, high = {"force_o": 0}, {"force_o": 1}
    idle, wait = ports.idle(), ports.idle(wait_i=1)
    served = ports.idle(wait_i=1, served_i=1)
    full = complete_wait(ports)
    return [
        ("served twice", reset(ports, rng) + [(wait, low)] * 3 + [(served, low)] * 2 + full),
        ("served when the count reaches the limit",
         reset(ports, rng) + [(wait, low)] * (limit - 1) + [(served, low)] + full),
        ("served at the limit, twice",
         reset(ports, rng) + ([(wait, low)] * limit + [(served, high)]) * 2 + [(idle, low)]),
        ("not served", reset(ports, rng) + full + [(wait, high)] * 5),
        ("withdrawn at the limit", reset(ports, rng) + full + [(idle, high)] + [(idle, low)] * 3),
        ("reset at the limit", reset(ports, rng) + full + [(ports.idle(rst_n=0, wait_i=1), high)] + full),
        ("idle before the wait", reset(ports, rng) + [(idle, low)] * 40 + full),
    ]


def sample(cycles, hit):
    """Call hit(name) for every point that the cycles of one directed trace meet."""
    limit = 16
    before = None       # what cleared the count, it counts once a complete wait has followed
    idle = forced = rises = 0
    served = False      # the last cycle was a service
    for x, force, last, run in waits(cycles):
        forced = forced + 1 if force else 0
        if forced == 2 and run == limit:
            hit("STARVE_COUNT_1_LIMIT")
        if forced == 5 and run == limit:
            hit("STARVE_FORCE_1_STAYS")
        if run == limit and force and not last:
            rises += 1
            if before:
                hit(before)
            before = None
        waiting = x["rst_n"] and x["wait_i"] and not x["served_i"]
        if waiting and run == limit - 1 and not force and not served:
            hit("STARVE_COUNT_1_OTHER")
        if not x["rst_n"]:
            before = "STARVE_FORCE_1_RESET" if force and run == limit else None
        elif x["served_i"]:
            before = "STARVE_COUNT_3_SERVED_TWICE" if served else "STARVE_FORCE_1_SERVED_ON_RISE" if run == limit - 1 else None
            if rises == 2 and force:
                hit("STARVE_FORCE_1_TWICE")
        elif not waiting:
            if idle == 1 and not force and forced == 0 and rises:
                hit("STARVE_FORCE_2_WHILE_FORCED")
            if idle == 39 and not rises:
                hit("STARVE_FORCE_1_IDLE")
                before = "STARVE_COUNT_1_IDLE"
        idle = 0 if waiting or x["served_i"] or not x["rst_n"] else idle + 1
        served = bool(x["rst_n"] and x["served_i"])


def random_trace(ports, rng):
    """Waits that end within two cycles of the limit."""
    trace = reset(ports, rng)
    while len(trace) < 1500:
        trace += [ports.idle(wait_i=1)] * (ports.params["LIMIT"] + rng.randrange(-2, 3))
        trace.append(rng.choice([ports.idle(), ports.idle(wait_i=1, served_i=1), ports.idle(rst_n=0, wait_i=1)]))
    return trace
