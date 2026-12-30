"""Part 2 of the plan of oxd_starve: when force_o rises and falls, and when service comes.

"python -B scripts/testplan.py list 2" prints the points of this part.
"""

import random

from oxd_starve_stimulus import complete_wait, reset


def directed(ports):
    """Return [(label, trace), ...]. Each trace starts with a reset."""
    rng = random.Random(2)
    limit = ports.params["LIMIT"]
    low, high = {"force_o": 0}, {"force_o": 1}
    idle, wait = ports.idle(), ports.idle(wait_i=1)
    served = ports.idle(wait_i=1, served_i=1)
    full = complete_wait(ports)
    return [
        ("served in the first cycle", reset(ports, rng) + [(served, low)] + full),
        ("served one cycle before the limit", reset(ports, rng) + [(wait, low)] * (limit - 2) + [(served, low)] + full),
        ("served when the count reaches the limit",
         reset(ports, rng) + [(wait, low)] * (limit - 1) + [(served, low)] + full),
        ("served at the limit, twice",
         reset(ports, rng) + ([(wait, low)] * limit + [(served, high)]) * 2 + [(idle, low)]),
        ("not served", reset(ports, rng) + full + [(wait, high)] * 5),
        ("withdrawn one cycle before the limit",
         reset(ports, rng) + [(wait, low)] * (limit - 1) + [(idle, low)] + full),
        ("withdrawn at the limit", reset(ports, rng) + full + [(idle, high)] + [(idle, low)] * 3),
        ("reset at the limit", reset(ports, rng) + full + [(ports.idle(rst_n=0, wait_i=1), high)] + full),
        ("no request", reset(ports, rng) + [(idle, low)] * 40),
    ]


def sample(cycles, hit):
    """Call hit(name) for every point that the cycles of one directed trace meet."""
    limit = 16
    run = 0             # cycles that the request has waited before this one
    before = []         # points that count once a complete wait has followed
    idle = rises = 0
    for number, cycle in enumerate(cycles):
        x, force = cycle["in"], cycle["out"]["force_o"]
        last = cycles[number - 1] if number else None
        if force and last and not last["out"]["force_o"]:
            rises += 1
            if run == limit:
                hit("STARVE_FORCE_1")
                for name in before:
                    hit(name)
                before = []
            if rises == 2 and x["served_i"]:
                hit("STARVE_FORCE_1_TWICE")
        if run == limit and force and number >= 5 and all(c["out"]["force_o"] for c in cycles[number - 4:number]):
            hit("STARVE_FORCE_1_STAYS")
        if x["rst_n"] and x["wait_i"] and not x["served_i"]:
            run, idle = min(run + 1, limit), 0
            continue
        if not x["rst_n"]:
            before = ["STARVE_FORCE_1_RESET"] if force and run == limit else []
        elif x["served_i"]:
            before = {0: ["STARVE_ENV_SERVED_1_FIRST"], limit - 2: ["STARVE_ENV_SERVED_1_BEFORE_LIMIT"],
                      limit - 1: ["STARVE_FORCE_1_SERVED_ON_RISE"], limit: ["STARVE_ENV_SERVED_1_FORCED"]}.get(run, [])
        else:
            idle += 1
            if run == limit - 1:
                before = ["STARVE_FORCE_2"]
            if idle == 2 and not force and last["out"]["force_o"]:
                hit("STARVE_FORCE_2_WHILE_FORCED")
            if idle == 40 and not rises:
                hit("STARVE_FORCE_1_IDLE")
        run = 0


def random_trace(ports, rng):
    """Waits that end within two cycles of the limit."""
    trace = reset(ports, rng)
    while len(trace) < 1500:
        trace += [ports.idle(wait_i=1)] * (ports.params["LIMIT"] + rng.randrange(-2, 3))
        trace.append(rng.choice([ports.idle(), ports.idle(wait_i=1, served_i=1), ports.idle(rst_n=0, wait_i=1)]))
    return trace
