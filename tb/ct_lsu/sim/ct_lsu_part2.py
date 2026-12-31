"""Second-batch directed and randomized LSU verification."""

from collections import deque

from ct_lsu_part2_common import Trace, matches
from ct_lsu_part2_data import CASES as DATA
from ct_lsu_part2_pipeline import CASES as PIPELINE
from ct_lsu_part2_pipeline import mixed_96
from ct_lsu_part2_protocol import CASES as PROTOCOL
from ct_lsu_stimulus import Driver, collision_packets, random_packet

_trials = {}


def cases():
    return (*PROTOCOL, *DATA, *PIPELINE, ("PIPE_STEP_2_MIXED_96", mixed_96))


def directed(ports):
    _trials.clear()
    for name, scenario, *args in cases():
        trace = Trace(ports, [])
        _trials["part2 " + name] = (name, trace)
        yield name, scenario(trace, *args)


def sample(cycles, hit):
    if not cycles:
        return
    candidate = _trials.get(cycles[0]["label"])
    if candidate is None:
        return
    name, trace = candidate
    if matches(cycles, trace.checks) and all(check(cycles) for check in trace.witnesses):
        hit(name)


def packet_run(driver, rng, hot):
    """Schedule related packets by advancing slot so stalls preserve their overlap."""
    address = hot + rng.choice((1, 6, 17, 22))
    adjacent = hot + ((address - hot) ^ 16)
    alias = hot - 0x40000
    if rng.randrange(4) == 0:
        return collision_packets(driver, hot)
    template = rng.randrange(4)
    if template == 0:
        return [driver.packet("W", "V256", "CV4", addr=(address, address, adjacent)),
                driver.packet("V128", "RAW", "CV6", addr=(alias, address, address)),
                driver.packet("RAW", "V128", "W", addr=(address, adjacent, address))]
    if template == 1:
        distance = rng.choice((5, 6, 7))
        result = [driver.packet(rng.choice(("S8", "S16")), subword=True, addr=(address, 0, 0))]
        result.extend(random_packet(driver, hot) if rng.random() < 0.25 else None
                      for _ in range(distance - 1))
        result.append(driver.packet("W", "V128", addr=(address, adjacent, 0)))
        return result
    if template == 2:
        return [driver.packet("RAW", "V256", "Q", addr=(adjacent, address, adjacent)),
                driver.packet("S8", "RAW", "V128", addr=(address, alias, address)),
                driver.packet("Q", "V128", "V256", addr=(address, adjacent, address))]
    return [driver.packet("V256", "V256", addr=(hot, alias, 0)),
            driver.packet("U16", "V128", "W", addr=(hot + 0x80000, adjacent, address))]


def random_trace(ports, rng):
    driver = Driver(ports, rng)
    yield from driver.reset(nbr=rng.choice((0, 3, 5, 7, 7)))
    runs = deque()
    quiesce_pending = False
    grant_until = hold_until = wait_until = 0
    for cycle in range(3600):
        if cycle >= grant_until:
            grant_until = cycle + rng.randint(12, 74)
            grant_rates = tuple(rng.choice((0.12, 0.35, 0.75, 1, 1)) for _ in range(4))
        if cycle >= hold_until:
            hold_until = cycle + rng.randint(6, 53)
            advance_rate = rng.choice((0.0, 0.55, 0.9, 1, 1, 1))
        if cycle >= wait_until:
            wait_until = cycle + rng.randint(4, 31)
            wait_rate = rng.choice((0, 0, 0.18, 0.6, 1))

        def grant(port, _req):
            return rng.random() < grant_rates[port // 3]

        if rng.random() < 0.005:
            # A tile reset may extend a soft reset before rst_n has been released.
            yield from driver.reset(rng.randint(1, 3), nbr=rng.randrange(8),
                                    peer_reset=rng.random() < 0.45, grant=grant,
                                    quiesce=quiesce_pending)
            runs.clear()
            continue
        if rng.random() < 0.004:
            yield from driver.soft_reset(rng.randint(4, 6), grant=grant)
            quiesce_pending = True
            runs.clear()
            continue
        if not runs:
            if rng.random() < 0.77:
                base = rng.choice((0x40000, 0x50000, 0x60000, 0x70000, 0x70000))
                hot = base + 0x4000 * rng.randrange(4) + 32 * rng.randrange(4)
                runs.extend(packet_run(driver, rng, hot))
            else:
                runs.extend([None] * rng.randint(1, 5))
        yield from driver.tick(runs[0], advance=rng.random() < advance_rate,
                               grant=grant, long_wait=rng.random() < wait_rate)
        quiesce_pending = False
        if driver.inputs["pipe_i"]["step"]:
            runs.popleft()
    # drain() can return immediately after reset without driving a release cycle.
    if quiesce_pending:
        yield from driver.tick()
    yield from driver.drain()
    yield from driver.reset(peer_reset=True)
