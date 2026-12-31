"""Second simulation batch. Coverage comes from complete pin timelines."""

import random
from collections import defaultdict
from functools import lru_cache

from ct_lockq_part2_cycles import matches
from ct_lockq_part2_lock import fields, queue_and_readiness
from ct_lockq_part2_pipeline import operands, quiesce, request_and_stall, stage_and_tags
from ct_lockq_part2_stream import POINT, covered, drive
from ct_lockq_stimulus import Lock, Packet, Stimulus, Store, random_packet


def schedules(depth):
    groups = defaultdict(list)
    for cases in (fields(depth), queue_and_readiness(depth), request_and_stall(),
                  stage_and_tags(depth), operands(), quiesce()):
        for case in cases:
            groups[case.point].append(case)
    return groups


def directed(ports):
    def trace(group):
        rng = random.Random(28)
        for case in group:
            yield from case.drive(ports, rng)

    traces = [(name, trace(group)) for name, group in schedules(ports.params["LOCK_Q_DEPTH"]).items()]
    return traces + [(POINT, drive(ports, random.Random(29)))]


@lru_cache(maxsize=1)
def patterns():
    by_length = defaultdict(list)
    for depth in (7, 8):
        for name, group in schedules(depth).items():
            sections = [tuple(case.rows()) for case in group]
            by_length[sum(4+len(rows) for rows in sections)].append((name, sections))
    return by_length


def section_matches(cycles, sections):
    start = 0
    for rows in sections:
        if any(beat["in"]["rst_n"] for beat in cycles[start:start+4]):
            return False
        start += 4
        if not all(matches(beat["in"], x) and matches(beat["out"], y)
                   for beat, (_, x, y) in zip(cycles[start:start+len(rows)], rows, strict=True)):
            return False
        start += len(rows)
    return True


def sample(cycles, hit):
    for name, sections in patterns().get(len(cycles), ()):
        if section_matches(cycles, sections):
            hit(name)
    if covered(cycles):
        hit(POINT)


def random_trace(ports, rng):
    """Interleave unrelated issue, store, response, hold and reset schedules."""
    source = Stimulus(ports, rng)
    yield from source.hard_reset(4, neighbors=rng.randrange(8))
    packet = None
    issue_until = service_until = hold = 0
    for t in range(4200):
        if t >= issue_until:
            issue_rate, release_rate = rng.choice(((0.99, 0.85), (0.96, 0.95), (0.75, 0.35)))
            issue_until = t+rng.randrange(12, 75)
        if t >= service_until:
            service, ready = rng.choice(((0.98, 0.98), (0.25, 0.9), (0.06, 0.14)))
            service_until = t+rng.randrange(15, 93)

        if rng.randrange(100) < 2:
            packet, hold = None, 0
            if rng.getrandbits(1):
                yield from source.hard_reset(rng.choice((1, 4)), neighbors=rng.randrange(8))
            else:
                yield from source.soft_reset(rng.choice((4, 4, 7)))
                for _ in range(rng.randrange(6)):
                    yield from source.beat(quiesce=True)
                # Release quiesce with reset high before another random episode.
                yield from source.beat(advance=False)
            continue
        if not hold and rng.randrange(9) == 0:
            hold = rng.choice((1, 1, 2, 4, 12))
        if packet is None and rng.random() < issue_rate:
            if rng.randrange(5) == 0:
                # Repeated IDs, cut points between direction banks, and old
                # subword stores overlap the independently chosen hold/service.
                lock = Lock(rng.choice((15, 16, 31, 32, 47, 48, 62, 63)),
                            rng.choice((-64, -63, -1, 0, 1, 63)), rng.random() < release_rate,
                            rng.getrandbits(1), rng.getrandbits(1), rng.getrandbits(1))
                packet = Packet(lock, Store(11, rng.randrange(3)))
            else:
                packet = random_packet(rng, 0.94, release_rate)
        before = source.seq
        yield from source.beat(packet, advance=hold == 0, service=rng.random() < service,
                               ready=rng.random() < ready)
        if source.seq != before:
            packet = None
        hold = max(0, hold-1)
    yield from source.hard_reset(4)
    yield from source.beat(advance=False)
