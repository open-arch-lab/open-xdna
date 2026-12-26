"""Directed, constrained-random, and intentionally invalid pin sequences."""
import random


def active(wait=False, served=False):
    return {"rst_n": 1, "wait_i": int(wait), "served_i": int(served)}


def reset(rng):
    # Reset ignores all other inputs, so both fields are deliberately random.
    return {"rst_n": 0, "wait_i": rng.getrandbits(1), "served_i": rng.getrandbits(1)}


def reset_run(rng, count=1):
    return [reset(rng) for _ in range(count)]


def wait_run(limit, service_at=None):
    return [active(True, service_at == n) for n in range(limit)]

def clear():
    return active(False, False)


def directed(limit):
    rng = random.Random(0x5A17)
    b = reset_run(rng, 2)
    # A plain run reaches the deadline and keeps waiting beyond it.
    b += wait_run(limit + 4)
    # Each independent case starts with an explicit clear beat.
    b += [clear(), active(True, True)] + wait_run(limit + 1)
    b += [clear()] + wait_run(limit - 1) + [active(False)] + wait_run(limit + 1)
    b += [clear(), active(True, True)] + wait_run(limit + 1)
    b += [clear()] + wait_run(limit - 2) + [active(True, True)] + wait_run(limit + 1)
    b += [clear()] + wait_run(limit) + [active(True, True)] + wait_run(limit + 1)
    # Reset itself is also followed by a complete deadline observation.
    b += [clear(), reset(rng), active(True)] + wait_run(limit + 1)
    return b


def random_trace(seed, cycles=5000, limit=16):
    rng = random.Random(seed)
    b = reset_run(rng, 2)
    run = 0
    for _ in range(cycles):
        if rng.random() < 0.045:
            b.append(reset(rng))
            run = 0
            continue
        wait = rng.random() < (0.94 if run < limit + 5 else 0.70)
        served = wait and rng.random() < (0.025 if run < limit else 0.18)
        b.append(active(wait, served))
        run = run + 1 if wait and not served else 0
    # Guarantee a dangerous long wait in every seed without reducing variety.
    b += wait_run(limit + 1)
    b += [active(True, True)] + wait_run(limit + 1)
    return b


def illegal(limit, rng=None):
    rng = rng or random.Random(0xBAD)
    return (reset_run(rng, 2) + wait_run(limit + 2) +
            [active(False, True)] + wait_run(limit + 1))
