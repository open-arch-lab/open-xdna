"""Directed, constrained-random, and intentionally invalid pin sequences."""
import random

from rr_arb_model import RRArbModel


def beat(req=0, adv=0):
    return {"rst_n": 1, "req_i": req, "adv_i": adv}


def reset(rng, n):
    return {"rst_n": 0, "req_i": rng.randrange(1 << n), "adv_i": rng.getrandbits(1)}


def winner_request(ptr, winner, n):
    req = 1 << winner
    probe = (winner + 1) % n
    while probe != ptr:
        req |= 1 << probe
        probe = (probe + 1) % n
    return req


def directed(n):
    rng = random.Random(0xA77)
    b = [reset(rng, n), reset(rng, n)]
    # RR_ANY and same-cycle combinational behavior.
    b += [beat(0), beat(1), beat((1 << n) - 1)]
    b += [beat(1 << (n - 1), 0), beat(1 << (n - 1), 1),
          beat((1 << (n - 2)) | (1 << ((n - 3) % n)), 0)]
    # Every pointer and every winner, with adv=0 preserving the pointer.
    for ptr in range(n):
        for winner in range(n):
            b.append(beat(winner_request(ptr, winner, n), 0))
        b.append(beat(1 << ptr, 1))
    # Consecutive non-adopted choices, followed by adoption.
    b += [beat(0), beat(0b1011 & ((1 << n) - 1), 0),
          beat(0b1011 & ((1 << n) - 1), 0),
          beat(0b1011 & ((1 << n) - 1), 0),
          beat(0b1011 & ((1 << n) - 1), 1), beat(0b1011 & ((1 << n) - 1), 0)]
    # All requests held and adopted in round-robin order.
    b.append(beat(0))
    b.extend(beat((1 << n) - 1, 1) for _ in range(n))
    # Move the pointer, reset it, and read the reset value through selection.
    b += [beat(1, 1), beat((1 << n) - 1, 0), reset(rng, n)]
    b += [beat((1 << n) - 1, 0)]
    # A deliberately invalid adv_i. Outputs after it keep only any_o defined.
    b += [beat(0, 1), beat(1 << min(2, n - 1), 0), beat(0), reset(rng, n),
          beat((1 << n) - 1, 0)]
    return b


def random_trace(seed, n, cycles=5000):
    rng = random.Random(seed)
    ref = RRArbModel(n)
    b = []

    def add(inp):
        b.append(inp)
        ref.step(inp)

    add(reset(rng, n))
    add(reset(rng, n))
    densities = (1 / n, 0.25, 0.50, 0.95)
    block = cycles // len(densities)
    for density in densities:
        for _ in range(block):
            if rng.random() < 0.04:
                add(reset(rng, n))
                continue
            req = 0
            for lane in range(n):
                if rng.random() < density:
                    req |= 1 << lane
            inp = beat(req, int(bool(req) and rng.random() < 0.62))
            add(inp)

    # A competing hold segment. Launches remain pending until the model winner
    # adopts them, while other pending requesters continue to compete.
    pending = 0
    max_age = 0
    ages = [0] * n
    for cycle in range(1000):
        launches = 0
        for lane in range(n):
            if not (pending >> lane & 1) and rng.random() < 0.25:
                launches |= 1 << lane
        if cycle == 0 and not launches:
            launches = 1 << rng.randrange(n)
        pending |= launches
        req = pending
        inp = beat(req, int(bool(req) and rng.random() < 0.90))
        idx = ref.comb(inp).get("idx_o")
        add(inp)
        if inp["adv_i"] and idx is not None:
            pending &= ~(1 << idx)
        for lane in range(n):
            if not (pending >> lane & 1):
                ages[lane] = 0
            else:
                ages[lane] += 1
                max_age = max(max_age, ages[lane])
    if max_age < n - 1:
        pending = (1 << n) - 1
        for _ in range(n + 1):
            req = pending
            inp = beat(req, 1)
            idx = ref.comb(inp).get("idx_o")
            add(inp)
            if idx is not None:
                pending &= ~(1 << idx)
    return b


def illegal(n):
    return [beat(0), beat(0, 1), beat(1 << min(1, n - 1)), beat(0),
            reset(random.Random(0xBAD), n), beat((1 << n) - 1)]
