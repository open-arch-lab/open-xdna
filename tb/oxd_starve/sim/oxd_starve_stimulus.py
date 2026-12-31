"""Stimulus for oxd_starve that both parts of the plan use, and what mixes everything.

One list entry holds the values of all inputs in one cycle.

ports.idle(name=value, ...) gives all other inputs 0, ports.noise(rng, name=value, ...)
gives them random values. ports.names has the values of the enumerators.
"""

import random


def reset(ports, rng, cycles=1):
    """Reset cycles in which all other inputs are random."""
    return [ports.noise(rng, **{name: 0 for name in ports.resets}) for _ in range(cycles)]


def complete_wait(ports):
    """A wait up to the limit. From a count of 0, force_o rises only after LIMIT cycles."""
    wait = ports.idle(wait_i=1)
    return [(wait, {"force_o": 0})] * ports.params["LIMIT"] + [(wait, {"force_o": 1})]


def waits(cycles):
    """Yield (inputs, force_o, force_o one cycle before, cycles that the request has waited before this one)."""
    run = last = 0
    for cycle in cycles:
        x, force = cycle["in"], cycle["out"]["force_o"]
        yield x, force, last, run
        run = min(run + 1, 16) if x["rst_n"] and x["wait_i"] and not x["served_i"] else 0
        last = force


def random_trace(ports, rng):
    """Return at least 5000 cycles that keep all environment rules."""
    trace = reset(ports, rng)
    run = 0
    while len(trace) < 5000:
        if rng.random() < 0.02:
            trace += reset(ports, rng)
            run = 0
            continue
        # Most waits get close to the limit, where an error would show.
        near = run >= ports.params["LIMIT"] - 3
        wait = rng.random() < (0.8 if near else 0.98)
        served = wait and rng.random() < (0.2 if near else 0.02)
        trace.append(ports.idle(wait_i=int(wait), served_i=int(served)))
        run = run + 1 if wait and not served else 0
    return trace


def violations(ports):
    """Return {rule: [inputs, ...]}. Each trace starts with a reset and breaks only this rule."""
    rng = random.Random(2)
    return {
        # Section 7: served_i has no effect without a request.
        "STARVE_ENV_SERVED": reset(ports, rng) + [ports.idle(wait_i=1)] * 3 + [ports.idle(served_i=1)]
        + [ports.idle(wait_i=1)] * (ports.params["LIMIT"] + 1),
    }
