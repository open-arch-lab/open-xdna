"""Software configuration and independent stream endpoints."""

import random
from collections import defaultdict, deque

from noc_ss_env import Activity
from noc_ss_model import (DROP, EN, EVENTS, IN, MASTERS, OUT, PKT, SINKS, SLAVES,
                          SLOTS, SOURCES, ready, signals)
from ss_cfg_cases import HOLES, MASKS, ONES

DIRECTIONS = ("south", "west", "north", "east")
FIFO_RATES = ("FAST_FAST", "FAST_SLOW", "SLOW_FAST", "SLOW_SLOW")
POINTS = {name: name for name in (
    *("NSS_ENV_EDGE_1_" + name.upper() for name in DIRECTIONS),
    *("NSS_ENV_FIFO_1_" + rate for rate in FIFO_RATES), "NSS_ENV_CONFIG_1",
    "NSS_CIRC_1", "NSS_CIRC_2_TWO", "NSS_CIRC_2_ALL",
    *("NSS_CIRC_3_" + rate for rate in FIFO_RATES),
    "NSS_PKT_1", "NSS_PKT_2", "NSS_PKT_3", "NSS_PKT_4",
    "NSS_BCAST_1_LOCAL", "NSS_BCAST_1_EXTERNAL", "NSS_CAP_1", "NSS_PROGRESS_1",
    "HS_HOLD_1", "HS_HOLD_2", "HS_NO_WAIT_1", "HS_ORDER_1", "HS_ORDER_2",
    "CFG_ENV_HOLD_1", "CFG_ENV_HOLD_2", "CFG_ENV_ADDR_1",
    "CFG_ACK_1",
    "CFG_ONCE_1", "CFG_ONCE_2", "CFG_ONCE_3",
    "CFG_RDATA_1", "CFG_RDATA_2", "CFG_RDATA_3",
    "CFG_RAZ_WI_1", "CFG_RAZ_WI_2")}
EXCLUDED = {
    "CFG_ACK_2": "ss_cfg specifies a fixed one-cycle response",
    "CFG_ACK_3": "ss_cfg specifies a fixed one-cycle response",
}
_BOUNDARIES = {0x3F000, 0x3FF2C, 0x3FF34, 0x3FFFC}
# SEVT_OUT selectors 4 and 5 observe the FIFO write and read handshakes.
_FIFO_EVENTS = 0x0424


def access(ports, addr, data=None):
    cycle = ports.idle(cfg_req_i=1, cfg_addr_i=addr, cfg_we_i=int(data is not None), cfg_wdata_i=data or 0)
    yield cycle
    yield cycle


def reset(ports, absent=()):
    ports.absent = absent
    ports.offered = ()
    yield ports.idle(rst_n=0)


def slot(arb, k=0, sid=0, mask=0):
    return 0x100 | (sid << 24) | (mask << 16) | (k << 4) | arb


def packet(arb, mask=15, drop=False):
    return EN | PKT | (DROP if drop else 0) | (mask << 3) | arb


def config(ports, registers):
    for addr, data in registers.items():
        yield from access(ports, addr, data)


def stream(s, lengths, ids=(0,), tag=0):
    # The tag, source and running index make even single-word headers distinct.
    data = []
    for n, size in enumerate(lengths):
        for i in range(size):
            payload = (tag << 24) | (s << 19) | (len(data) << 5)
            payload |= ids[n % len(ids)] if i == 0 else (i * 17 + n) & 31
            data.append(dict(tvalid=1, tlast=int(i == size-1), tdata=payload))
    return data


class Source:
    def __init__(self, data, speed):
        self.data = deque(data)
        self.speed = speed
        self.holding = False

    def offer(self, rng, t):
        if self.data and not self.holding:
            if self.speed == "now" or (self.speed == "long" and t % 47 >= 24) or (
                    self.speed == "random" and rng.random() < 0.68):
                self.holding = True
        if self.holding:
            return self.data[0]

    def advance(self, accepted):
        if self.holding and accepted:
            self.data.popleft()
            self.holding = False


class Sink:
    def __init__(self, speed):
        self.speed = speed

    def take(self, rng, t):
        if callable(self.speed):
            return self.speed(t)
        if self.speed == "random":
            return rng.random() < 0.6
        if self.speed == "long":
            return t >= 48 and t % 4 != 0
        return True


def drive(ports, offers, accepts):
    ports.offered = tuple(offers)
    pins = ports.idle()
    for name, (base, size) in IN.items():
        if size == 1:
            if base in offers:
                pins[name + "_i"] = offers[base]
        else:
            for i in range(size):
                if base + i in offers:
                    pins[name + "_i"][i] = offers[base + i]
    for name, (base, size) in OUT.items():
        if name not in ports.absent:
            pins[name + "_ready_i"] = sum(int(accepts[base+i]) << i for i in range(size))
    return pins


def traffic(ports, rng, data, source_speed=None, sink_speed=None, reads=(), stop=None, tail=32):
    sources = {s: Source(stream_data, (source_speed or {}).get(s, "now"))
               for s, stream_data in data.items()}
    sinks = {m: Sink((sink_speed or {}).get(m, "now")) for m in SINKS}
    reads = deque(reads)
    request = None
    drained = 0
    for t in range(4096):
        offers = {s: w for s, source in sources.items() if (w := source.offer(rng, t))}
        done = not any(source.data for source in sources.values())
        accepts = {m: done or sink.take(rng, t) for m, sink in sinks.items()}
        pins = drive(ports, offers, accepts)
        if request is None and reads:
            request = reads.popleft()
        if request is not None:
            pins.update(cfg_req_i=1, cfg_addr_i=request)
        outputs = yield pins
        if t == stop:
            return
        if outputs["cfg_ack_o"]:
            request = None
        sr = ready(outputs, IN)
        for s, source in sources.items():
            source.advance(sr[s])
        if done:
            drained += 1
            if drained >= tail and request is None and not reads:
                ports.check_empty()
                return
    raise AssertionError(f"NSS_PROGRESS: blocked inputs {[s for s, src in sources.items() if src.data]}")


def smoke(ports):
    yield from reset(ports)
    yield from access(ports, SLAVES[0], EN)
    yield from access(ports, MASTERS[1], EN)
    yield from access(ports, MASTERS[1])
    yield from traffic(ports, random.Random(0), {0: stream(0, [1], tag=1)})


def typical(ports, rng, speed, fifo_source="now"):
    yield from reset(ports)
    regs = {SLAVES[0]: EN, SLAVES[4]: EN, MASTERS[7]: EN | 4, MASTERS[4]: EN,
            SLAVES[23]: EN | PKT, SLOTS[92]: slot(5, 3, 0, 31),
            MASTERS[1]: packet(5), MASTERS[22]: packet(5, 8, True),
            EVENTS[0]: 0x36211700, EVENTS[1]: 0x22270000 | _FIFO_EVENTS}
    yield from config(ports, regs)
    yield from traffic(ports, rng, {0: stream(0, [32], tag=1), 23: stream(23, [1, 4, 2, 9], [0, 0, 1])},
                       {0: fifo_source, 23: speed}, {7: speed, 22: speed}, regs, tail=48)


def random_round(ports, rng, interrupt=False, progress=False):
    yield from reset(ports)
    senders = rng.sample(SOURCES, rng.randint(5, 10))
    receivers = rng.sample(SINKS, rng.randint(9, 18))
    regs, data = {}, {}
    tag = rng.randrange(1, 256)

    # Two unrelated circuits, one of which may use the extra FIFO.
    for i in range(2):
        s = senders.pop()
        regs[SLAVES[s]] = EN
        src = s
        if i == 0 and rng.choice([False, True]):
            regs[SLAVES[4]] = EN
            src = 4
        regs[MASTERS[receivers.pop()]] = EN | src
        if src == 4:
            regs[MASTERS[4]] = EN | s
        if rng.choice([False, True]):
            regs[MASTERS[receivers.pop()]] = EN | s
        data[s] = stream(s, [rng.randint(16, 40)], tag=tag)

    arbs = rng.sample(range(6), rng.randint(1, min(6, len(receivers), len(senders))))
    for a in arbs:
        regs[MASTERS[receivers.pop()]] = packet(a)
    for m in receivers:
        regs[MASTERS[m]] = packet(rng.choice(arbs), rng.randrange(1, 16), rng.choice([False, True]))
    for i, s in enumerate(senders):
        regs[SLAVES[s]] = EN | PKT
        ids = rng.sample(range(32), 4)
        for j, sid in enumerate(ids):
            a = arbs[i % len(arbs)] if j == 0 else rng.choice(arbs + [6, 7])
            mask = 31 if j < 2 else rng.randrange(32)
            regs[SLOTS[4*s+j]] = slot(a, rng.randrange(4), sid, mask)
        lengths = [rng.randint(1, 4) if rng.random() < 0.87 else rng.randint(5, 32)
                   for _ in range(rng.randint(5, 10))]
        data[s] = stream(s, lengths, [ids[0]] + rng.choices(ids + [rng.randrange(32)], k=len(lengths)), tag)

    for addr in EVENTS:
        regs[addr] = sum(rng.randrange(64) << shift for shift in range(0, 32, 8))
    yield from config(ports, regs)
    speeds = ["now", "random", "random", "long"]
    sources = {s: rng.choice(speeds) for s in data}
    if progress:
        sinks = dict.fromkeys(SINKS, "random")
    else:
        sinks = {m: rng.choice(speeds) for m in SINKS}
        sinks[rng.choice([m for m in SINKS if MASTERS[m] in regs])] = "long"
    stop = rng.randint(7, 25) if interrupt else None
    yield from traffic(ports, rng, data, sources, sinks, rng.choices(list(regs), k=8), stop, tail=64)


def random_trace(ports, rng):
    length = 0
    while length < 5000:
        trace = random_round(ports, rng, length < 4600 and (length == 0 or rng.random() < 0.15))
        out = None
        while True:
            try:
                cycle = trace.send(out)
            except StopIteration:
                break
            length += 1
            out = yield cycle


def circuits(ports):
    rng = random.Random(21)
    yield from reset(ports)
    yield from config(ports, {SLAVES[s]: EN for s in SOURCES})
    for r in range(24):
        origin = {m: SOURCES[(i + r) % 24] for i, m in enumerate(SINKS)}
        regs = {MASTERS[m]: EN | s for m, s in origin.items()}
        for n, a in enumerate(EVENTS):
            regs[a] = sum((list(SOURCES) + [32 + m for m in SINKS])[(8*r + 4*n + j) % 46] << (8*j)
                          for j in range(4))
        yield from config(ports, regs)
        data = {s: stream(s, [2, 1, 2], tag=1+r) for s in origin.values()}
        yield from traffic(ports, rng, data, tail=7)

    # Observe both legs of the hidden link using an otherwise isolated path.
    yield from config(ports, {MASTERS[m]: 0 for m in SINKS})
    yield from access(ports, SLAVES[4], EN)
    yield from access(ports, EVENTS[1], _FIFO_EVENTS)
    for r, s in enumerate(SOURCES):
        m = SINKS[r % len(SINKS)]
        yield from config(ports, {MASTERS[m]: EN | 4, MASTERS[4]: EN | s})
        yield from traffic(ports, rng, {s: stream(s, [3, 1], tag=64+r)}, tail=10)
        yield from config(ports, {MASTERS[4]: 0, MASTERS[m]: 0})


def packets(ports):
    rng = random.Random(22)
    for r in range(6):
        yield from reset(ports)
        regs = {}
        for i, s in enumerate(SOURCES):
            regs[SLAVES[s]] = EN | PKT
            regs[SLOTS[4*s + r%4]] = slot((i+r) % 6, (i+r) % 4, s, 31)
        for i, m in enumerate(SINKS):
            regs[MASTERS[m]] = packet((i+r) % 6)
        yield from config(ports, regs)
        data = {s: stream(s, [4, 2], [s], 32+r) for s in SOURCES}
        yield from traffic(ports, rng, data, tail=40)

    # Only circuit writes enter the FIFO. Keep a circuit selection of s4
    # throughout. SJN_CIRC suppresses that leg while s4 decodes packets.
    for a in range(6):
        yield from reset(ports)
        regs = {SLAVES[0]: EN, SLAVES[4]: EN | PKT, SLOTS[16]: slot(a),
                MASTERS[3]: EN | 4, MASTERS[4]: EN, MASTERS[5]: packet(a)}
        yield from config(ports, regs)
        yield from traffic(ports, rng, {0: stream(0, [4, 2], tag=48+a)}, tail=12)


def simultaneous(ports):
    yield from reset(ports)
    regs, data = {}, {}
    for a in range(6):
        s = 19 + a
        regs[SLAVES[s]] = EN | PKT
        regs[SLOTS[4*s]] = slot(a, a % 4)
        regs[MASTERS[13+a]] = packet(a, 1 << (a % 4))
        data[s] = stream(s, [5, 3, 1], tag=55)
    # Observe the same unloaded packet train at both master latencies.
    regs[MASTERS[0]] = packet(0, 1)
    yield from config(ports, regs)
    yield from traffic(ports, random.Random(23), data)


def multicast(ports):
    rng = random.Random(24)
    yield from reset(ports)
    yield from config(ports, {SLAVES[1]: EN, MASTERS[2]: EN | 1, MASTERS[12]: EN | 1})
    yield from traffic(ports, rng, {1: stream(1, [16], tag=13)}, sink_speed={2: "long"})
    # Every external output plus the FIFO write port. The last external
    # destination proves delivery through s4 rather than a direct copy.
    regs = {SLAVES[4]: EN, EVENTS[1]: _FIFO_EVENTS, **{MASTERS[m]: EN | 1 for m in SINKS}}
    regs[MASTERS[22]] = EN | 4
    regs[MASTERS[4]] = EN | 1
    yield from config(ports, regs)
    yield from traffic(ports, rng, {1: stream(1, [20, 21], tag=14)}, sink_speed={7: "long"})

    yield from reset(ports)
    regs = {SLAVES[24]: EN | PKT, SLOTS[96]: slot(2, 2, 1, 31), SLOTS[97]: slot(7, 1, 2, 31),
            SLOTS[98]: slot(2, 0, 3, 31), SLOTS[99]: slot(5, 2, 1, 31),
            MASTERS[0]: packet(2, 4), MASTERS[21]: packet(2, 4, True)}
    yield from config(ports, regs)
    data = stream(24, [4, 3, 2, 1, 20, 2, 1, 2], [1, 2, 1, 3, 1, 4, 1, 1], 87)
    yield from traffic(ports, rng, {24: data}, sink_speed={21: "long"})


def pressure(ports, random_pauses=False):
    rng = random.Random(25)
    for r in (0, 2):
        yield from reset(ports)
        paths = {m: SOURCES[i+r] for i, m in enumerate(SINKS)}
        regs = {SLAVES[s]: EN for s in paths.values()}
        regs.update({MASTERS[m]: EN | s for m, s in paths.items()})
        yield from config(ports, regs)
        if random_pauses:
            # Bias the first part towards empty queues (visible valid gaps)
            # and the second towards full ones (ready gaps reach the source).
            def accept(t):
                return rng.random() < (0.92 if t < 60 else 0.35)

            data = {s: stream(s, [96], tag=97+r) for s in paths.values()}
            yield from traffic(ports, rng, data, dict.fromkeys(data, "random"), dict.fromkeys(paths, accept))
            continue
        # Let ready stay low before the first rising valid on every master.
        for _ in range(32):
            yield drive(ports, {}, dict.fromkeys(paths, False))
        # Exactly fill, keep offering at full capacity and then release.
        data = {s: stream(s, [28], tag=90+r) for s in paths.values()}
        yield from traffic(ports, rng, data, sink_speed={m: "long" for m in paths})
        # The last path fills at 10. Wait 32 cycles to raise valid and
        # another 32 to unblock, then insert a single low ready at 81.
        burst = {s: deque(stream(s, [32], tag=93+r)) for s in paths.values()}
        for t in range(122):
            offers, accepts = {}, {}
            for m, s in paths.items():
                cap = 8 if m < 5 else 10
                if burst[s] and (t < cap or t >= 42):
                    offers[s] = burst[s][0]
                accepts[m] = t >= 74 and t != 81
            out = yield drive(ports, offers, accepts)
            for s, bit in enumerate(ready(out, IN)):
                if bit and s in offers:
                    burst[s].popleft()
        assert not any(burst.values())
        ports.check_empty()


def boundary(ports, absent):
    yield from reset(ports, (absent,))
    active = [name for name in DIRECTIONS if name != absent]
    paths = {OUT[name][0]: IN[name][0] for name in active}
    regs = {SLAVES[s]: EN for s in paths.values()}
    regs.update({MASTERS[m]: EN | s for m, s in paths.items()})
    yield from config(ports, regs)
    yield from traffic(ports, random.Random(26), {s: stream(s, [4], tag=103) for s in paths.values()})


def restart(ports):
    rng = random.Random(27)
    yield from reset(ports)
    regs = {SLAVES[3]: EN | PKT, SLOTS[12]: slot(3), MASTERS[3]: packet(3)}
    yield from config(ports, regs)
    yield from traffic(ports, rng, {3: stream(3, [32], tag=112)}, stop=10)
    yield from reset(ports)
    yield from config(ports, regs)
    yield from traffic(ports, rng, {3: stream(3, [3, 2], tag=113)})


def registers(ports):
    yield from reset(ports)
    yield from access(ports, MASTERS[0], ONES)
    yield from access(ports, MASTERS[0], ONES)
    # With A=7 no arbiter can send to m4 (SJN_SUB, SMP_TAKE).
    # Keep a subscriber of s4 and disconnect m4 before changing it.
    yield from access(ports, MASTERS[1], EN | 4)
    yield from access(ports, MASTERS[4], ONES)
    yield from access(ports, MASTERS[4])
    yield from access(ports, MASTERS[4], 0)
    for addr in MASKS:
        if addr == MASTERS[4]:
            continue
        yield from access(ports, addr, ONES)
        yield from access(ports, addr)
    for addr in HOLES:
        yield from access(ports, addr, ONES)
        yield from access(ports, addr)
    for addr in sorted(_BOUNDARIES):
        yield from access(ports, addr)
    for _ in range(4):
        yield ports.idle()
    yield ports.idle(cfg_req_i=1, cfg_addr_i=MASTERS[0])
    yield ports.idle(rst_n=0)
    yield from access(ports, MASTERS[0])
    yield ports.idle(rst_n=0, cfg_req_i=1, cfg_addr_i=MASTERS[0])
    yield ports.idle()


def directed(ports):
    traces = [("core to dma", smoke(ports)), ("configuration", registers(ports)),
              ("circuit matrix", circuits(ports)), ("packet matrix", packets(ports)),
              ("six parallel packets", simultaneous(ports)), ("multicast", multicast(ports)),
              ("pressure", pressure(ports)), ("pressure random", pressure(ports, True)),
              ("restart", restart(ports)),
              ("random progress", random_round(ports, random.Random(234), progress=True))]
    traces += [(f"missing {name}", boundary(ports, name)) for name in DIRECTIONS]
    traces += [(speed, typical(ports, random.Random(12), speed)) for speed in ("now", "random", "long")]
    traces += [(f"slow to {speed}", typical(ports, random.Random(12), speed, "long"))
               for speed in ("now", "long")]
    return traces


def sample_cfg(cycles, hit):
    """SCFG_ACK fixes the response one cycle after acceptance, even at reset."""
    done = {}
    fields = ("cfg_we_i", "cfg_addr_i", "cfg_wdata_i")
    for t in range(len(cycles) - 2):
        start, response, after = cycles[t:t+3]
        pins, held = start["in"], response["in"]
        if not pins["rst_n"] or not pins["cfg_req_i"] or start["out"]["cfg_ack_o"]:
            continue
        if not response["out"]["cfg_ack_o"] or after["out"]["cfg_ack_o"]:
            continue
        payload = tuple(pins[k] for k in fields)
        if held["rst_n"] and (not held["cfg_req_i"] or payload != tuple(held[k] for k in fields)):
            continue
        done[t] = payload

    addresses, holes, reserved, turns, held_kinds = set(), set(), set(), set(), set()
    for t, (write, addr, data) in done.items():
        response, after = cycles[t+1:t+3]
        value = response["out"]["cfg_rdata_o"]
        hit("CFG_ACK_1")
        addresses.add(addr)
        if write and value == 0:
            hit("CFG_RDATA_2")
        if not write and value:
            hit("CFG_RDATA_1")
        if not response["in"]["rst_n"]:
            if not response["in"]["cfg_req_i"]:
                hit("CFG_ENV_HOLD_2")
            if not write and value and not after["out"]["cfg_rdata_o"]:
                hit("CFG_RDATA_3")
            continue

        held_kinds.add(write)
        following = after["in"]
        if t + 2 in done:
            turns.add(done[t+2] == done[t])
            if write and data == ONES and done[t+2][:2] == (0, addr) and cycles[t+3]["in"]["rst_n"]:
                readback = cycles[t+3]["out"]["cfg_rdata_o"]
                if addr in HOLES and readback == 0:
                    holes.add(addr)
                if addr in MASKS and readback == MASKS[addr]:
                    reserved.add(addr)
        if (not following["rst_n"] and following["cfg_req_i"]
                and done[t] == tuple(following[k] for k in fields)
                and t + 3 < len(cycles) and not cycles[t+3]["out"]["cfg_ack_o"]):
            hit("CFG_ONCE_2")
        idle = cycles[t+2:t+5]
        if len(idle) == 3 and all(c["in"]["rst_n"] and not c["in"]["cfg_req_i"]
                                  and not c["out"]["cfg_ack_o"] for c in idle):
            hit("CFG_ONCE_3")

    if len(held_kinds) == 2:
        hit("CFG_ENV_HOLD_1")
    if addresses >= _BOUNDARIES:
        hit("CFG_ENV_ADDR_1")
    if len(turns) == 2:
        hit("CFG_ONCE_1")
    if holes.issuperset(HOLES):
        hit("CFG_RAZ_WI_1")
    if reserved.issuperset(MASKS):
        hit("CFG_RAZ_WI_2")
    return {t: (addr, data) for t, (write, addr, data) in done.items() if write}


def delivered(tx):
    """Require every expected copy through TLAST, allowing just the selected header skips."""
    if not tx.closed:
        return False
    words = [w[1:] for w in tx.accepted]
    return all([w[1:] for w in tx.sent[m]] == words[int(m in tx.drop):] for m in tx.sinks)


def sample_lane(lane, words, rdy, overlap, random_pauses, seen):
    """Use a drained one-to-one path so both ends refer to the same ordered stream."""
    valid = [w["tvalid"] for w in words]
    times = [t for t, v in enumerate(valid) if v and rdy[t]]
    if any(b == a + 1 for a, b in zip(times, times[1:])):
        seen["HS_ORDER_1"].add(lane)
    if random_pauses and times:
        states = {(valid[t], rdy[t]) for t in range(times[0], times[-1])}
        if {(0, 1), (1, 0)} <= states:
            seen["HS_ORDER_2"].add(lane)

    low = stalled = 0
    for t, take in enumerate(rdy):
        if not take:
            low += 1
            if valid[t]:
                stalled += 1
            continue
        if stalled and valid[t] and all(w == words[t] for w in words[t-stalled:t]):
            if stalled == low == 1 and t >= 2:
                seen["single"].add(lane)
            if stalled >= 2:
                seen["multiple"].add(lane)
                if any(overlap[t-stalled:t]):
                    seen["HS_HOLD_2"].add(lane)
            if low - stalled >= 32 and stalled >= 32 and not valid[t-stalled-1]:
                seen["HS_NO_WAIT_1"].add(lane)
        low = stalled = 0


def sample_direct(bus, s, m, accepted, sent, random_pauses, seen):
    first = accepted[0][0]
    last = sent[-1][0]
    path = bus[first:last+1]
    if all(row[3][m] for row in path):
        delay = sent[0][0] - first
        assert delay == (3 if m < 5 else 4), f"NSS_CIRC s{s}->m{m}: latency {delay}"
        seen["circuit latency"].add(delay)

    # From empty to the first release, valid must never fall. Require
    # a further offered word refused at full and all accepted words drained.
    release = next((t for t in range(first, last+1) if bus[t][3][m]), last+1)
    if (release > first and all(bus[t][0][s]["tvalid"] for t in range(first, release))
            and not bus[release-1][1][s]):
        count = sum(bus[t][1][s] for t in range(first, release))
        expected = 8 if m < 5 else 10
        assert count == expected, f"NSS_CAP s{s}->m{m}: accepted {count}, expected {expected}"
        if (sent[0][0] == release
                and [w[0] for w in accepted[:count]] == list(range(first, first + count))
                and len(accepted) > count):
            seen["capacity"].add(count)

    if len(accepted) >= 2:
        # While the master is blocked, observe both further input transfers
        # and a valid word held by the upstream sender when it fills the path.
        blocked = [mw[m]["tvalid"] and not mr[m] for _, _, mw, mr in bus]
        pushing = [sw[s]["tvalid"] and sr[s] for sw, sr, _, _ in bus]
        sample_lane(("s", s), [row[0][s] for row in bus], [row[1][s] for row in bus],
                    blocked, random_pauses, seen)
        sample_lane(("m", m), [row[2][m] for row in bus], [row[3][m] for row in bus],
                    pushing, random_pauses, seen)


def fifo_handshakes(cycles, txs):
    """SEVT_OUT reports m4 and s4 one cycle later, in stream order."""
    def events(k):
        samples = (c["out"]["evt_o"][k] for c in cycles[1:])
        return [(t, e["tlast"]) for t, e in enumerate(samples) if e["running"]]

    writes, reads = events(4), events(5)
    where = f"NSS_CIRC FIFO from s{txs[0].s}"
    counts = len(txs), len(writes), len(reads)
    assert len(txs) == len(writes) == len(reads), f"{where}: accepted/written/read {counts}"
    for tx, (push, wlast), (pop, rlast) in zip(txs, writes, reads):
        start, data, last = tx.accepted[0]
        assert start + 3 <= push < pop and last == wlast == rlast, (
            f"{where}: word {data:#x}, start/write/read {start}/{push}/{pop}, TLAST {last}/{wlast}/{rlast}")
        for m in tx.second:
            assert pop + (3 if m < 5 else 4) <= tx.sent[m][0][0], f"{where}: early m{m} word {data:#x}"
    return writes


def sample_broadcast(bus, txs, writes, directed_burst, hit):
    # From empty, the slow master can absorb only its own output depth.
    # The other copies may cross their pins earlier, but never get further ahead.
    sinks = txs[0].sinks
    start = txs[0].accepted[0][0]
    slow = [m for m in sinks if not bus[start][3][m]]
    if len(slow) != 1 or slow[0] in txs[0].second:
        return
    m = slow[0]
    release = next((t for t in range(start, len(bus)) if bus[t][3][m]), None)
    if release is None:
        return
    first_valid = next((t for t in range(start, release) if bus[t][2][m]["tvalid"]), release)
    if release - first_valid < 32 or not all(row[2][m]["tvalid"] for row in bus[first_valid:release]):
        return
    peers = sinks - {m}
    counts = {p: sum(tx.sent[p][0][0] < release for tx in txs) for p in peers}
    if writes:
        counts[4] = sum(t < release for t, _ in writes)
    limit = 3 if m < 5 else 5
    assert max(counts.values()) <= limit, f"NSS_BCAST m{m} blocked: {counts}, limit {limit}"
    # In the directed bursts the first copy sees empty buffers. Sink.long
    # first accepts at 49 (48 is a multiple of four).
    if directed_burst:
        measured = (release - start, release - first_valid, len(txs))
        expected = (49, 46, 16) if m < 5 else (49, 45, 41)
        assert measured == expected, f"NSS_BCAST m{m}: {measured}, expected {expected}"
    if (min(counts.values()) == limit and len(txs) > limit and txs[0].sent[m][0][0] == release
            and all(row[3][p] for p in peers for row in bus[start:release])):
        hit("NSS_BCAST_1_LOCAL" if m < 5 else "NSS_BCAST_1_EXTERNAL")


def sample_circuits(cycles, bus, groups, cfg, random_pauses, previous, seen, hit):
    for s, txs in groups.items():
        tx = txs[0]
        if tx.packet or not tx.sinks:
            continue
        accepted = [x.accepted[0] for x in txs]
        writes = []
        if any(a.sent[m][0][0] >= b.sent[m][0][0] for a, b in zip(txs, txs[1:])
               for m in tx.sinks):
            continue
        for m in tx.sinks - set(tx.second):
            seen["pairs"].add((s, m))
            if previous.get(m) == (s, True):
                hit("NSS_ENV_CONFIG_1")
            previous[m] = (s, False)
        if tx.via:
            if not tx.second or cfg.reg[EVENTS[1]] & 0xffff != _FIFO_EVENTS:
                continue
            writes = fifo_handshakes(cycles, txs)
            seen["pairs"].add((s, 4))
            seen["pairs"].update((4, m) for m in tx.second)
            if tx.sinks == set(SINKS):
                hit("NSS_CIRC_2_ALL")
            for m in tx.second:
                if len(accepted) < 32:
                    continue
                first, last = accepted[0][0], accepted[-1][0]
                stop = txs[-1].sent[m][0][0]
                # Classify the producer by valid gaps, not backpressure.
                producer = "FAST" if all(row[0][s]["tvalid"] for row in bus[first:last+1]) else "SLOW"
                consumer = "FAST" if all(row[3][m] for row in bus[first:stop+1]) else "SLOW"
                if consumer == "SLOW" and not any(row[2][m]["tvalid"] and not row[3][m]
                                                  for row in bus[first:stop]):
                    continue
                rate = producer + "_" + consumer
                hit("NSS_ENV_FIFO_1_" + rate)
                hit("NSS_CIRC_3_" + rate)
        elif len(tx.sinks) == 1:
            m, = tx.sinks
            sample_direct(bus, s, m, accepted, [x.sent[m][0] for x in txs], random_pauses, seen)
        elif len(tx.sinks) == 2:
            hit("NSS_CIRC_2_TWO")
        if len(tx.sinks) > 1:
            sample_broadcast(bus, txs, writes, cycles[0]["label"] == "multicast", hit)


def packet_timing(bus, train, seen):
    """Measure an unloaded train with consecutive input and no competing request."""
    first = train[0]
    if len(train) < 2 or len(first.accepted) < 2 or first.drop or first.via:
        return
    if any(tx.route != first.route for tx in train):
        return
    start = first.accepted[0][0]
    stop = max(tx.sent[m][-1][0] for tx in train for m in tx.sinks)
    if not all(row[3][m] for row in bus[start:stop+1] for m in first.sinks):
        return
    inputs = [t for tx in train for t, _, _ in tx.accepted]
    if inputs != list(range(start, start + len(inputs))):
        return
    for m in first.sinks:
        delay = first.sent[m][0][0] - start
        where = f"NSS_PKT arb{first.route.arb} s{first.s}->m{m}"
        assert delay == (4 if m < 5 else 5), f"{where}: header latency {delay}"
        for tx in train:
            times = [w[0] for w in tx.sent[m]]
            assert all(b-a == 1 for a, b in zip(times, times[1:])), f"{where}: word times {times}"
        for a, b in zip(train, train[1:]):
            gap = b.sent[m][0][0] - a.sent[m][-1][0] - 1
            assert gap == 1, f"{where}: gap {gap}"
        seen["packet latency"].add(delay)


def sample_packets(bus, groups, seen, hit):
    active = defaultdict(set)
    contenders = defaultdict(list)
    trains = defaultdict(list)
    for s, txs in groups.items():
        if not txs[0].packet or txs[0].via:
            continue
        for tx in txs:
            if not tx.sinks:
                continue
            arb = tx.route.arb
            trains[arb].append(tx)
            if tx.drop and tx.sinks - tx.drop and len(tx.accepted) > 1:
                hit("NSS_PKT_3")
            for m in tx.sinks - tx.drop:
                for t, _, last in tx.sent[m]:
                    if not last:
                        active[t].add(arb)
                if tx is txs[0]:
                    contenders[arb, m].append(tx)
        for a, b, c in zip(txs, txs[1:], txs[2:]):
            if not b.sinks and a.sinks - a.drop and c.sinks - c.drop:
                hit("NSS_PKT_4")

    for train in trains.values():
        if train == groups[train[0].s]:
            packet_timing(bus, train, seen)
    if any(len(arbs) == 6 for arbs in active.values()) and seen["packet latency"] == {4, 5}:
        hit("NSS_PKT_1")
    for (_, m), txs in contenders.items():
        # Simultaneous first headers reach the same idle arbiter together.
        # The losing header must wait beyond the winner's last handshake.
        if len(txs) >= 3 and len({tx.accepted[0][0] for tx in txs}) == 1:
            ordered = sorted(txs, key=lambda tx: tx.sent[m][0][0])
            if all(a.sent[m][-1][0] < b.sent[m][0][0] for a, b in zip(ordered, ordered[1:])):
                hit("NSS_PKT_2")


def sample_edge(cycles, groups, hit):
    for name in DIRECTIONS:
        if any(c["in"][name + "_ready_i"] or any(w["tvalid"] for w in c["in"][name + "_i"])
               for c in cycles):
            continue
        if all(any(OUT[n][0] in tx.sinks for tx in groups.get(IN[n][0], ()))
               for n in DIRECTIONS if n != name):
            hit("NSS_ENV_EDGE_1_" + name.upper())


def sample_progress(bus, txs, hit):
    # A random round releases every sink for 64 cycles after the last
    # accept. An interrupted prefix cannot stand in for the drain.
    packets = [tx for tx in txs if tx.packet and any(tx.sent.values())]
    last = max(tx.accepted[-1][0] for tx in txs)
    if not packets or len(bus) - 1 - last != 64:
        return
    if not all(all(mr[m] for m in SINKS) and not any(sw[s]["tvalid"] for s in SOURCES)
               for sw, _, _, mr in bus[-64:]):
        return
    for m in {m for tx in packets for m in tx.sinks}:
        states = {(mw[m]["tvalid"], mr[m]) for _, _, mw, mr in bus[:-64]}
        if {(1, 0), (1, 1)} <= states:
            hit("NSS_PROGRESS_1")
            return


def sample(cycles, hit):
    """Replay checked pins with the environment's existing transaction tracker."""
    if not cycles:
        return
    label = cycles[0]["label"]
    writes = sample_cfg(cycles, hit)
    seen = defaultdict(set)
    # A completed delivery arms a possible rewrite. Only a completed
    # write to that master can arm a transfer from a different source.
    previous = {}
    activity = Activity()
    bus, txs = [], []
    start = 0

    def finish(end):
        if not txs or activity.live or activity.copies or not all(delivered(tx) for tx in txs):
            previous.clear()
            return
        groups = defaultdict(list)
        for tx in txs:
            groups[tx.s].append(tx)
        sample_circuits(cycles[start:end], bus, groups, activity.cfg,
                        label == "pressure random", previous, seen, hit)
        sample_packets(bus, groups, seen, hit)
        if label.startswith("missing "):
            sample_edge(cycles, groups, hit)
        if label == "random progress":
            sample_progress(bus, txs, hit)

    for t, cycle in enumerate(cycles):
        pins = cycle["in"]
        if not pins["rst_n"] or t in writes:
            if txs:
                finish(t)
            bus, txs = [], []
            start = t
            if not pins["rst_n"]:
                previous.clear()
                activity = Activity()
                start += 1
                continue
            addr, data = writes[t]
            if addr in MASTERS:
                m = MASTERS.index(addr)
                old = previous.pop(m, None)
                if old and not old[1] and old[0] != (data & 31) and data & (EN | PKT) == EN:
                    previous[m] = (data & 31, True)
        row = signals(pins, cycle["out"])
        new, sent, conflict = activity.observe(len(bus), pins, row)
        bus.append(row)
        txs.extend(new)
        if conflict or len(sent) != sum(row[2][m]["tvalid"] and row[3][m] for m in SINKS):
            raise AssertionError(f"NSS_CIRC/NSS_PKT: unmatched handshake or live rewrite at t={t}")
    finish(len(cycles))

    if len(seen["pairs"]) == 25 * 23 - 1 and seen["circuit latency"] == {3, 4}:
        hit("NSS_CIRC_1")
    if seen["capacity"] == {8, 10}:
        hit("NSS_CAP_1")
    lanes = {("s", s) for s in SOURCES} | {("m", m) for m in SINKS}
    if seen["single"] == seen["multiple"] == lanes:
        hit("HS_HOLD_1")
    for name in ("HS_HOLD_2", "HS_NO_WAIT_1", "HS_ORDER_1", "HS_ORDER_2"):
        if seen[name] == lanes:
            hit(name)
