"""First-batch directed traces, pin coverage predicates and random scenarios."""

import random
from collections import defaultdict
from functools import lru_cache

from ct_lockq_part1_cycles import matches
from ct_lockq_part1_lock import basics, reset_and_idle
from ct_lockq_part1_pipeline import advancement, environment, quiesce, rf_and_once, stall_idle_reset
from ct_lockq_stimulus import Lock, Packet, Stimulus, Store, random_packet


def cases(depth):
    yield from basics(depth)
    yield from reset_and_idle(depth)
    yield from advancement()
    yield from rf_and_once()
    yield from stall_idle_reset(depth)
    yield from quiesce()
    yield from environment()


def directed(ports):
    rng = random.Random(41)
    return [(case.name, case.drive(ports, rng)) for case in cases(ports.params["LOCK_Q_DEPTH"])]


@lru_cache(maxsize=1)
def pin_patterns():
    patterns = defaultdict(list)
    seen = set()
    for depth in (7, 8):
        for case in cases(depth):
            rows = tuple((inputs, outputs) for _, inputs, outputs in case.pins())
            fingerprint = (case.name, tuple((tuple(x.items()), tuple(y.items())) for x, y in rows))
            if fingerprint not in seen:
                seen.add(fingerprint)
                patterns[len(rows) + 4].append((case.points, rows))
    return patterns


def sample(cycles, hit):
    """Match the input and output timeline around each specified witness."""
    for points, rows in pin_patterns().get(len(cycles), ()):
        if (all(not beat["in"]["rst_n"] for beat in cycles[:4]) and
            all(matches(beat["in"], x) and matches(beat["out"], y)
                for beat, (x, y) in zip(cycles[4:], rows, strict=True))):
            for point in points:
                hit(point)


def random_trace(ports, rng):
    """Mix packet bursts and sparse issue against independent responder traffic."""
    s = Stimulus(ports, rng)
    yield from s.hard_reset(4, neighbors=rng.randrange(8))
    offered = None
    hold = 0
    issue_until = service_until = issue_rate = service_rate = ready_rate = release_rate = 0
    for cycle in range(4200):
        if cycle == issue_until:
            issue_until += rng.randint(29, 103)
            issue_rate, release_rate = rng.choice(((0.96, 0.81), (0.80, 0.53), (0.36, 0.34)))
        if cycle == service_until:
            service_until += rng.randint(19, 97)
            service_rate, ready_rate = rng.choice(((0.99, 0.85), (0.50, 0.26), (0.14, 0.05)))
        if rng.random() < 0.017:
            offered = None
            yield from s.hard_reset(rng.choice((1, 1, 4)), neighbors=rng.randrange(8))
            # Deassert reset for a beat even when two reset scenarios are adjacent.
            yield from s.beat(advance=False)
            continue
        if rng.random() < 0.014:
            offered = None
            yield from s.soft_reset(rng.choice((4, 4, 7)))
            for _ in range(rng.randrange(4)):
                yield from s.beat(quiesce=True)
            yield from s.beat(advance=False)
            continue
        if not hold and rng.random() < 0.13:
            hold = rng.choice((1, 1, 4, 6))
        if offered is None and rng.random() < issue_rate:
            if rng.random() < 0.22:
                # Keep release/older-store and acquire/stall scenarios close together.
                number = rng.choice((5, 21, 37, 53, 54, 60))
                offered = Packet(Lock(number, rng.choice((-64, -1, 0, 1, 63)),
                                      rel=rng.random() < release_rate, cond=bool(rng.getrandbits(1)),
                                      id_reg=bool(rng.getrandbits(1)), r26=rng.getrandbits(1)),
                                 Store(rng.choice((5, 7, 11)), rng.choice((0, 1, 3))))
            else:
                offered = random_packet(rng, 0.85, release_rate)
        yield from s.beat(offered, advance=not hold, service=rng.random() < service_rate,
                          ready=rng.random() < ready_rate)
        if s.last_inputs["pipe_i"]["iss"]:
            offered = None
        hold = max(0, hold - 1)
    yield from s.hard_reset()
    yield from s.beat(advance=False)
