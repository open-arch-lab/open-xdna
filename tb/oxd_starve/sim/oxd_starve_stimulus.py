"""Stimulus for oxd_starve. One list entry holds the values of all inputs in one cycle.

ports.idle(name=value, ...) gives all other inputs 0, ports.noise(rng, name=value, ...)
gives them random values. ports.names has the values of the enumerators.
"""

import random


def reset(ports, rng, cycles=1):
    """Reset cycles in which all other inputs are random."""
    return [ports.noise(rng, **{name: 0 for name in ports.resets}) for _ in range(cycles)]


def directed(ports):
    """Return [(label, [inputs, ...]), ...]. Each trace starts with a reset."""
    rng = random.Random(1)
    limit = ports.params["LIMIT"]
    idle, wait = ports.idle(), ports.idle(wait_i=1)
    served = ports.idle(wait_i=1, served_i=1)
    # A complete wait shows on force_o whether the count started from 0.
    full = [wait] * (limit + 1)
    return [
        ("reset", reset(ports, rng, 2) + full),
        ("reset while waiting", reset(ports, rng) + [wait] * 5 + [ports.idle(rst_n=0, wait_i=1)] + full),
        ("wait beyond the limit", reset(ports, rng) + [wait] * (limit + 4) + [idle] + full),
        ("served in the first cycle", reset(ports, rng) + [served] + full),
        ("served in the cycle before the limit", reset(ports, rng) + [wait] * (limit - 2) + [served] + full),
        ("served at the limit", reset(ports, rng) + [wait] * limit + [served] + full),
        ("withdrawn before the limit", reset(ports, rng) + [wait] * (limit - 1) + [idle] + full),
        ("withdrawn at the limit", reset(ports, rng) + [wait] * limit + [idle] + full),
    ]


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
