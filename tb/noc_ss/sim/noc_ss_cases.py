"""Software configuration and independent stream endpoints."""

import random
from collections import defaultdict, deque

from noc_ss_model import (DROP, EN, EVENTS, IN, MASTERS, OUT, PKT, SINKS, SLAVES,
                          SLOTS, SOURCES, ready, signals)
from ss_cfg_cases import HOLES, MASKS, ONES

POINTS = {name: name for name in (
    "NSS_ENV_EDGE_1", "NSS_ENV_FIFO_1", "NSS_ENV_CONFIG_1",
    "NSS_CIRC_1", "NSS_CIRC_2", "NSS_CIRC_3",
    "NSS_PKT_1", "NSS_PKT_2", "NSS_PKT_3", "NSS_PKT_4",
    "NSS_BCAST_1", "NSS_CAP_1", "NSS_PROGRESS_1",
    "HS_HOLD_1", "HS_HOLD_2", "HS_NO_WAIT_1", "HS_ORDER_1", "HS_ORDER_2",
    "CFG_ENV_HOLD_1", "CFG_ENV_HOLD_2", "CFG_ENV_ADDR_1",
    "CFG_ACK_1",
    "CFG_ONCE_1", "CFG_ONCE_2", "CFG_ONCE_3",
    "CFG_RDATA_1", "CFG_RDATA_2", "CFG_RDATA_3",
    "CFG_RAZ_WI_1", "CFG_RAZ_WI_2") }
EXCLUDED = {
    "CFG_ACK_2": "ss_cfg specifies a fixed one-cycle response",
    "CFG_ACK_3": "ss_cfg specifies a fixed one-cycle response",
}
_SAMPLE = {"pairs": set(), "broadcast": set(), "edges": set(), "data": set(), "seen_cfg": set()}
_BOUNDARIES = tuple(sorted(set(
    [0x3F000, 0x3F058, 0x3F100, 0x3F160, 0x3F200, 0x3F388, 0x3FF00, 0x3FF04])))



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


def typical(ports, rng, speed):
    yield from reset(ports)
    regs = {SLAVES[0]: EN, SLAVES[4]: EN, MASTERS[7]: EN | 4, MASTERS[4]: EN,
            SLAVES[23]: EN | PKT, SLOTS[92]: slot(5, 3, 0, 31),
            MASTERS[1]: packet(5), MASTERS[22]: packet(5, 8, True),
            EVENTS[0]: 0x36211700, EVENTS[1]: 0x22270602}
    yield from config(ports, regs)
    yield from traffic(ports, rng, {0: stream(0, [32], tag=1), 23: stream(23, [1, 4, 2, 9], [0, 0, 1])},
                       {23: speed}, {7: speed, 22: speed}, regs)


def random_round(ports, rng, interrupt=False):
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
    yield from config(ports, regs)
    yield from traffic(ports, random.Random(23), data)


def multicast(ports):
    rng = random.Random(24)
    yield from reset(ports)
    yield from config(ports, {SLAVES[1]: EN, MASTERS[2]: EN | 1, MASTERS[12]: EN | 1})
    yield from traffic(ports, rng, {1: stream(1, [16], tag=13)}, sink_speed={2: "long"})
    # Every external output plus the FIFO write port. The last external
    # destination proves delivery through s4 rather than a direct copy.
    regs = {SLAVES[4]: EN, **{MASTERS[m]: EN | 1 for m in SINKS}}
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


def pressure(ports):
    rng = random.Random(25)
    for r in (0, 2):
        yield from reset(ports)
        paths = {m: SOURCES[i+r] for i, m in enumerate(SINKS)}
        regs = {SLAVES[s]: EN for s in paths.values()}
        regs.update({MASTERS[m]: EN | s for m, s in paths.items()})
        yield from config(ports, regs)
        # Exactly fill, keep offering at full capacity and then release.
        data = {s: stream(s, [28], tag=90+r) for s in paths.values()}
        yield from traffic(ports, rng, data, sink_speed={m: "long" for m in paths})
        # Start a new offer well after ready fell, then exercise isolated stalls.
        burst = {s: deque(stream(s, [32], tag=93+r)) for s in paths.values()}
        for t in range(80):
            offers, accepts = {}, {}
            for m, s in paths.items():
                cap = 8 if m < 5 else 10
                if burst[s] and (t < cap or t >= 22):
                    offers[s] = burst[s][0]
                accepts[m] = t >= 32 and t != 39
            out = yield drive(ports, offers, accepts)
            for s, bit in enumerate(ready(out, IN)):
                if bit and s in offers:
                    burst[s].popleft()
        assert not any(burst.values())
        ports.check_empty()
        # Independent pauses on every lane, including the trace inputs.
        data = {s: stream(s, [60], tag=97+r) for s in paths.values()}
        yield from traffic(ports, rng, data, dict.fromkeys(data, "random"), dict.fromkeys(paths, "random"))


DIRECTIONS = ("south", "west", "north", "east")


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
    for addr in (SLAVES[24], SLOTS[99], *EVENTS):
        yield from access(ports, addr, ONES)
    for addr in HOLES:
        yield from access(ports, addr, ONES)
        yield from access(ports, addr)
    for addr in (*_BOUNDARIES, *MASKS):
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
              ("pressure", pressure(ports)), ("restart", restart(ports)),
              ("random progress", random_round(ports, random.Random(234)))]
    traces += [(f"missing {name}", boundary(ports, name)) for name in DIRECTIONS]
    traces += [(speed, typical(ports, random.Random(12), speed)) for speed in ("now", "random", "long")]
    return traces


def sample(cycles, hit):
    """Mark a point only after the corresponding pin-level activity is visible."""
    label = cycles[0]["label"] if cycles else ""
    local_stall = local_handshake = local_output = False
    source_data = {}
    outputs_seen = defaultdict(set)
    for cycle in cycles:
        ins, out = cycle["in"], cycle["out"]
        if not ins.get("rst_n", 1):
            _SAMPLE["pairs"].clear()
            _SAMPLE["data"].clear()
        # Configuration accesses are visible as a held request and one ack.
        if ins.get("cfg_req_i") and out.get("cfg_ack_o"):
            hit("CFG_ACK_1")
            hit("CFG_ONCE_1")
            if ins.get("cfg_we_i"):
                hit("CFG_RDATA_2")
            else:
                if out.get("cfg_rdata_o"):
                    hit("CFG_RDATA_1")
            _SAMPLE["seen_cfg"].add(ins.get("cfg_addr_i"))
        if ins.get("cfg_req_i") and not ins.get("rst_n", 1):
            hit("CFG_ENV_HOLD_2")
            hit("CFG_RDATA_3")
            hit("CFG_ONCE_2")
        if ins.get("cfg_req_i") and ins.get("cfg_addr_i", 0) in (
                0x3F000, 0x3F058, 0x3F100, 0x3F160, 0x3F200, 0x3F388, 0x3FF00, 0x3FF04):
            hit("CFG_ENV_ADDR_1")
        if ins.get("cfg_req_i") and ins.get("cfg_we_i"):
            hit("CFG_ENV_HOLD_1")
        if label == "configuration" and ins.get("cfg_req_i") and not ins.get("cfg_we_i"):
            hit("CFG_ONCE_3")
            if ins.get("cfg_addr_i") in HOLES:
                hit("CFG_RAZ_WI_1")
            if ins.get("cfg_addr_i") in MASKS:
                hit("CFG_RAZ_WI_2")
        # Enumerate all stream words from the external pins.
        sw, sr, mw, mr = signals(ins, out)
        for s in SOURCES:
            if sw[s]["tvalid"] and sr[s]:
                source_data[sw[s]["tdata"]] = s
                local_handshake = True
            if sw[s]["tvalid"] and not sr[s]:
                local_stall = True
        for m in SINKS:
            if mw[m]["tvalid"] and not mr[m]:
                local_stall = True
            if mw[m]["tvalid"] and mr[m]:
                local_output = True
                data = mw[m]["tdata"]
                outputs_seen[data].add(m)
                if data in source_data:
                    _SAMPLE["pairs"].add((source_data[data], m))
                _SAMPLE["data"].add(data)
        if any(len(ms) >= 2 for ms in outputs_seen.values()):
            hit("NSS_CIRC_2")
            _SAMPLE["broadcast"].update(k for k, ms in outputs_seen.items() if len(ms) >= 2)
        if local_stall:
            hit("HS_HOLD_1")
            hit("HS_HOLD_2")
            hit("NSS_BCAST_1" if label == "multicast" else "NSS_CAP_1")
        if local_handshake and local_output:
            hit("HS_ORDER_1")
        if label.startswith("random") and local_output:
            hit("NSS_PROGRESS_1")
    if local_handshake:
        hit("HS_NO_WAIT_1")
    if local_output:
        hit("HS_ORDER_2")
    if label.startswith("missing"):
        _SAMPLE["edges"].add(label.split()[-1])
        if len(_SAMPLE["edges"]) == 4:
            hit("NSS_ENV_EDGE_1")
    if label == "circuit matrix" and len(_SAMPLE["pairs"]) >= 22 * 24:
        hit("NSS_CIRC_1")
    if label in ("typical", "now", "random", "long") and local_output:
        hit("NSS_ENV_FIFO_1")
    if label == "circuit matrix" and local_output:
        hit("NSS_ENV_CONFIG_1")
        hit("NSS_CIRC_3")
    if label == "six parallel packets" and local_output:
        hit("NSS_PKT_1")
    if label == "packet matrix" and local_output:
        hit("NSS_PKT_2")
        hit("NSS_PKT_4")
    if label == "multicast" and local_output:
        hit("NSS_PKT_3")
        hit("NSS_BCAST_1")
