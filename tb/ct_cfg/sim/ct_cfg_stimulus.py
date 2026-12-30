"""Directed and independently paced source/target traffic for ct_cfg."""

from dataclasses import dataclass
import random

from ct_cfg_model import REGIONS, SOURCES, target_of


ADDRESS_LIMIT = 1 << 20
WORD_RANGES = sorted((first, last & ~3) for ranges in REGIONS for first, last in ranges)
UNMAPPED = 0x10000


@dataclass(frozen=True)
class Request:
    address: int
    write: int
    data: int
    delay: int = 1
    read_data: int | None = None


class Trace:
    """Schedule source requests and target replies from a transaction calendar."""

    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.cycles = []
        self.pending = {}
        self.completion = None
        self.priority = 0
        self.beat(reset=True)

    def request(self, address, write=0, delay=1, data=None, read_data=None):
        if data is None:
            data = self.rng.getrandbits(32)
        return Request(address, write, data, delay, read_data)

    def beat(self, offers=None, *, reset=False, reset_requests=None):
        cycle = len(self.cycles)
        values = self.ports.noise(self.rng, rst_n=int(not reset))
        if reset:
            driven = {} if reset_requests is None else reset_requests
        else:
            assert not (offers and self.pending.keys() & offers.keys())
            self.pending.update(offers or {})
            driven = self.pending
        for index, name in enumerate(SOURCES):
            if reset and index not in driven:
                continue
            request = driven.get(index)
            values[f"{name}_req_i"] = int(request is not None)
            if request is not None:
                values[f"{name}_we_i"] = request.write
                values[f"{name}_addr_i"] = request.address
                values[f"{name}_wdata_i"] = request.data

        # CFG_RDATA also requires zero on all target lanes without a read ack.
        values["t_ack_i"] = 0
        read_data = [0] * self.ports.params["NUM_T"]
        if self.completion is not None:
            due, owner, target = self.completion
            if cycle == due - 1 and target is not None:
                values["t_ack_i"] = 1 << target
                request = self.pending[owner]
                if not request.write:
                    read_data[target] = (self.rng.getrandbits(32) if request.read_data is None
                                         else request.read_data)
        values["t_rdata_i"] = read_data
        self.cycles.append(values)

        if reset:
            self.pending.clear()
            self.completion = None
            self.priority = 0
        elif self.completion is None or cycle == self.completion[0]:
            if self.completion is not None:
                del self.pending[self.completion[1]]
                self.completion = None
            if self.pending:
                source = min(self.pending, key=lambda index: (index - self.priority) % len(SOURCES))
                request = self.pending[source]
                target = target_of(request.address)
                due = cycle + 2 + (request.delay if target is not None else 0)
                self.completion = (due, source, target)
                self.priority = (source + 1) % len(SOURCES)

    def drain(self):
        """Consume every outstanding response and allow the next source request."""
        while self.pending:
            self.beat()

    def idle(self, cycles=1):
        assert not self.pending
        for _ in range(cycles):
            self.beat()


def directed(ports):
    """Return independent traces that expose state changes on subsequent pins."""
    rng = random.Random(1)
    traces = []

    def start(label):
        trace = Trace(ports, rng)
        traces.append((label, trace.cycles))
        return trace

    trace = start("address boundaries and all byte offsets within each boundary word")
    boundaries = {addr for first, last in WORD_RANGES for addr in (first - 4, first, last, last + 4)}
    for word in sorted(addr for addr in boundaries if 0 <= addr < ADDRESS_LIMIT):
        for low in range(4):
            source = (word // 4 + low) % len(SOURCES)
            trace.beat({source: trace.request(word + low, write=low & 1)})
            trace.drain()
    for index, ranges in enumerate(REGIONS):
        first, _ = ranges[0]
        for write in (0, 1):
            source = index % len(SOURCES)
            trace.beat({source: trace.request(first, write=write, read_data=0x92345670 + index)})
            trace.drain()
    trace.idle(3)

    trace = start("write then read in every unmapped interval")
    first_missing = 0
    for first, last in [*WORD_RANGES, (ADDRESS_LIMIT, ADDRESS_LIMIT)]:
        if first_missing < first:
            address = ((first_missing + first - 4) // 2) & ~3
            trace.beat({1: trace.request(address, write=1, data=0xFFFFFFFF)})
            trace.drain()
            trace.beat({1: trace.request(address)})
            trace.drain()
        first_missing = last + 4
    trace.idle(2)

    for mapped_primer in (False, True):
        for priority in range(len(SOURCES)):
            for mask in range(1, 1 << len(SOURCES)):
                trace = start(f"priority {priority}, request mask {mask}, mapped primer {mapped_primer}")
                primer = (priority - 1) % len(SOURCES)
                trace.beat({primer: trace.request(0x34008 if mapped_primer else UNMAPPED)})
                trace.drain()
                trace.idle()
                trace.beat({
                    source: trace.request((0x16010, 0x36060, 0x3FF30)[source], write=source & 1)
                    for source in range(len(SOURCES)) if mask & (1 << source)
                })
                trace.drain()
                trace.idle(2)

    trace = start("continuous three-way contention with variable target latency")
    for cycle in range(140):
        trace.beat({
            source: trace.request(
                (0x16010, 0x3FF30, 0x40000)[source] | (cycle & 3),
                write=(cycle + source) & 1,
                delay=rng.randrange(2, 10),
                read_data=0x71000000 | (source << 16) | cycle,
            )
            for source in range(len(SOURCES)) if source not in trace.pending
        })
    trace.drain()
    trace.idle(3)

    trace = start("new contenders arrive on the first target request and the source ack")
    trace.beat({2: trace.request(0x31500, read_data=0xFFFFFFFF)})
    trace.beat({1: trace.request(0x40014, write=1)})
    trace.beat()
    trace.beat({0: trace.request(0x31503, read_data=0)})
    trace.drain()
    trace.idle(3)

    trace = start("new contenders arrive during a long wait and on the target response")
    trace.beat({2: trace.request(0x40003, delay=42, read_data=0xC010F00D)})
    for _ in range(20):
        trace.beat()
    trace.beat({1: trace.request(0x1D000, write=1)})
    for _ in range(21):
        trace.beat()
    trace.beat({0: trace.request(0x31500)})
    trace.drain()
    trace.idle(3)

    for source in range(len(SOURCES)):
        trace = start(f"source {source} consecutive mapped and unmapped requests")
        next_source = (source + 1) % len(SOURCES)
        same = trace.request(0x40002, delay=2)
        for request in (same, same, trace.request(0x1D201, write=1)):
            trace.beat({source: request})
            trace.drain()
        trace.idle(3)
        trace.beat({source: trace.request(UNMAPPED)})
        trace.drain()
        trace.beat({source: same})
        trace.drain()
        trace.beat({source: trace.request(UNMAPPED, write=1)})
        trace.beat({next_source: trace.request(0x36071, write=1)})
        trace.drain()
        trace.idle(3)
        same_write = trace.request(0x1D003, write=1)
        for _ in range(2):
            trace.beat({source: same_write})
            trace.drain()
        trace.idle(2)

    trace = start("walking data at the source and selected target lanes")
    for bit in range(32):
        for write in (0, 1):
            pattern = 1 << bit if write else 0xFFFFFFFF ^ (1 << bit)
            target = bit % len(REGIONS)
            address = REGIONS[target][0][0]
            trace.beat({bit % len(SOURCES): trace.request(address, write, data=pattern,
                                                         read_data=1 << bit)})
            trace.drain()
    trace.beat({2: trace.request(0xFFFFF, write=1)})
    trace.drain()
    trace.idle(3)

    # The offsets below count cycles after the selection cycle. The mapped
    # request is raised at +1, gets the target ack at +5 and replies at +6.
    for address, resets in (
        (0x36060, ((1, "first target request"), (3, "waiting"),
                   (5, "target ack"), (6, "source ack"), (7, "after source ack"))),
        (UNMAPPED, ((1, "targetless wait"), (2, "targetless source ack"),
                    (3, "after targetless source ack"))),
    ):
        for offset, label in resets:
            trace = start(f"reset at {label}")
            retained = trace.request(address, delay=4, read_data=0xDEADBEEF)
            trace.beat({0: retained})
            for _ in range(offset - 1):
                trace.beat()
            withdraw = label in ("source ack", "targetless source ack")
            trace.beat(reset=True, reset_requests={0: None if withdraw else retained})
            trace.beat({
                0: trace.request(0x36070) if withdraw else retained,
                1: trace.request(0x1D200, write=1),
                2: trace.request(0x31500),
            })
            trace.drain()
            trace.idle(3)

    for source in (1, 2):
        for write in (0, 1):
            trace = start(f"reset with source {source} {'write' if write else 'read'} ack")
            request = trace.request(0x34004, write, read_data=0x19876543)
            trace.beat({source: request})
            trace.beat()
            trace.beat()
            trace.beat(reset=True, reset_requests={source: None})
            trace.beat({source: request})
            trace.drain()
            trace.idle(3)

    trace = start("idle and consecutive reset cycles with held contenders")
    trace.beat({1: trace.request(0x4000C, write=1)})
    trace.drain()
    trace.idle(2)
    request = trace.request(0x1F010)
    trace.beat(reset=True)
    trace.beat(reset=True, reset_requests={1: request})
    trace.beat({0: trace.request(0x20000, write=1), 1: request, 2: trace.request(0x11000)})
    trace.drain()
    trace.idle(3)
    return traces


def random_trace(ports, rng):
    """Vary arrival pressure and response delays on separate random schedules."""
    trace = Trace(ports, rng)
    arrivals_until = replies_until = 0
    for cycle in range(6000):
        if cycle == arrivals_until:
            arrivals_until += rng.randrange(63, 189)
            arrivals = rng.sample((0.05, 0.22, 0.65, 0.95, 0.99), len(SOURCES))
        if cycle == replies_until:
            replies_until += rng.randrange(81, 243)
            quick_reply = rng.choice((0.20, 0.55, 0.90))
        if rng.random() < 0.015:
            trace.beat(reset=True)
            continue
        offers = {}
        for source, probability in enumerate(arrivals):
            if source in trace.pending or rng.random() >= probability:
                continue
            if rng.random() < 0.7:
                first, last = rng.choice(WORD_RANGES)
                address = rng.randrange(first, last + 4)
            else:
                address = rng.getrandbits(20)
            if rng.random() < quick_reply:
                delay = 1
            else:
                delay = rng.choice((rng.randrange(2, 10), rng.randrange(20, 81)))
            offers[source] = trace.request(address, rng.randrange(2), delay)
        trace.beat(offers)
    trace.drain()
    trace.idle(3)
    return trace.cycles


def violations(ports):
    """Break one assumption at a time and prove recovery with fresh accesses."""
    rng = random.Random(2)

    def recover(trace):
        trace.beat()
        trace.beat(reset=True)
        trace.beat({0: trace.request(0x31500, read_data=0x12AB34CD),
                    2: trace.request(0x3FF30, write=1)})
        trace.drain()
        trace.idle(2)

    bad_hold = []
    for source, field, offset in (
        (0, "req", 1), (1, "we", 2), (2, "addr", 2), (2, "wdata", 5),
    ):
        trace = Trace(ports, rng)
        trace.beat({source: trace.request(0x36070, delay=3, read_data=0xABCDEF01)})
        for _ in range(offset):
            trace.beat()
        trace.cycles[-1][f"{SOURCES[source]}_{field}_i"] ^= 1
        recover(trace)
        bad_hold.extend(trace.cycles)

    bad_target = []
    # Idle, too early, wrong lane, repeated response, and invalid target data
    # on a write response and on the inactive lane beside a valid read.
    for offset, ack, data_lane, write in (
        (None, 1 << 6, None, 0),
        (1, 1 << 6, None, 0),
        (2, 1 << 4, None, 0),
        (4, 1 << 6, None, 0),
        (3, None, 6, 1),
        (3, None, 4, 0),
    ):
        trace = Trace(ports, rng)
        if offset is None:
            trace.idle()
        else:
            trace.beat({1: trace.request(0x36060, write, delay=2)})
            for _ in range(offset):
                trace.beat()
        if ack is not None:
            trace.cycles[-1]["t_ack_i"] = ack
        if data_lane is not None:
            trace.cycles[-1]["t_rdata_i"][data_lane] = 0x61234567
        recover(trace)
        bad_target.extend(trace.cycles)
    return {"CFGM_ENV_T": bad_target, "CFG_ENV_HOLD": bad_hold}
