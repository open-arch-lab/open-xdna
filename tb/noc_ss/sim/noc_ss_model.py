"""End-to-end stream checker. Port numbers are from noc_ss section 2.4."""

import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import NamedTuple

sys.path.append(str(Path(__file__).resolve().parents[2] / "ss_cfg" / "sim"))
from ss_cfg_cases import EVENTS, MASKS, MASTERS, SLAVES, SLOTS

EN = 1 << 31
PKT = 1 << 30
DROP = 1 << 7
LOCAL = {"core": (0, 1), "dma": (1, 2), "ctrl": (3, 1)}
IN = LOCAL | {"south": (5, 6), "west": (11, 4), "north": (15, 4), "east": (19, 4), "trace": (23, 2)}
OUT = LOCAL | {"south": (5, 4), "west": (9, 4), "north": (13, 6), "east": (19, 4)}
SOURCES = tuple(s for s in range(25) if s != 4)
SINKS = tuple(m for m in range(23) if m != 4)
INVALID = dict(tvalid=0, tdata=None, tlast=None)


def words(pins, groups):
    values = [None] * (25 if groups is IN else 23)
    for name, (base, size) in groups.items():
        value = pins[name + ("_i" if groups is IN else "_o")]
        values[base:base + size] = [value] if size == 1 else value
    return values


def ready(pins, groups):
    values = [0] * (25 if groups is IN else 23)
    for name, (base, size) in groups.items():
        bits = pins[name + ("_ready_o" if groups is IN else "_ready_i")]
        for i in range(size):
            values[base + i] = bits >> i & 1
    return values


def signals(inputs, outputs):
    return words(inputs, IN), ready(outputs, IN), words(outputs, OUT), ready(inputs, OUT)


def latency(m):
    return 1 if m < 5 else 2


class Config:
    """Only a request in a non-response cycle updates the software image."""

    def __init__(self):
        self.reg = dict.fromkeys(MASKS, 0)
        self.ack = self.data = 0

    def write(self, addr, data):
        if addr in MASKS:
            self.reg[addr] = data & MASKS[addr]

    def advance(self, inputs):
        self.ack = int(inputs["cfg_req_i"] and not self.ack)
        self.data = 0
        if self.ack:
            addr = inputs["cfg_addr_i"]
            if inputs["cfg_we_i"]:
                self.write(addr, inputs["cfg_wdata_i"])
            else:
                self.data = self.reg.get(addr, 0)

    def circuit(self, s):
        return tuple(m for m, addr in enumerate(MASTERS)
                     if self.reg[addr] & (EN | PKT | 31) == EN | s)

    def packet(self, s, data):
        for address in SLOTS[4*s:4*s+4]:
            slot = self.reg[address]
            if slot & 0x100 and not (data ^ (slot >> 24)) & (slot >> 16) & 31:
                a, k = slot & 7, slot >> 4 & 3
                sinks = tuple(m for m, addr in enumerate(MASTERS)
                              if a < 6 and self.reg[addr] & (EN | PKT | 7) == EN | PKT | a
                              and self.reg[addr] & (8 << k))
                return Route(s, a, k, sinks)
        return Route(s, -1, -1, ())

    def shared(self):
        # A source can change arbiters at every packet boundary. Keep all
        # packet traffic unordered if any pair of sources can contend.
        used = set()
        for s, addr in enumerate(SLAVES):
            if self.reg[addr] == EN | PKT:
                arbs = {self.reg[a] & 7 for a in SLOTS[4*s:4*s+4]
                        if self.reg[a] & 0x100 and self.reg[a] & 7 < 6}
                if used & arbs:
                    return True
                used.update(arbs)
        return False

    def events(self, sw, sr, mw, mr):
        result = []
        for addr in EVENTS:
            for shift in (0, 8, 16, 24):
                sel = self.reg[addr] >> shift
                port = sel & 31
                bus, rdy = (mw, mr) if sel & 32 else (sw, sr)
                if port >= len(bus):
                    result.append({})
                elif port == 4:
                    result.append(None)
                else:
                    word = bus[port]
                    valid, take = word["tvalid"], rdy[port]
                    result.append(dict(idle=1-valid, stalled=valid & (1-take), running=valid & take,
                                       tlast=valid & take & word["tlast"]))
        return result


class Route(NamedTuple):
    source: int
    arb: int
    msel: int
    sinks: tuple


class Beat(NamedTuple):
    earliest: int
    word: dict
    route: Route
    header: bool


class Model:
    FOLLOWS = True

    def __init__(self, ports):
        self.ports = ports
        self.defined = False
        ports.check_empty = self.check_empty

    def reset(self):
        self.defined = True
        self.t = 0
        self.cfg = Config()
        self.events = [{} for _ in range(8)]
        self.waiting = [deque() for _ in SLAVES]
        self.due = [deque() for _ in MASTERS]
        self.fifo = deque()
        self.last_launch = [-10] * 25
        self.open = {}
        self.contended = False
        self.pending = [defaultdict(deque) for _ in MASTERS]
        self.locked = {}
        self.stalled = {}

    def check_empty(self):
        sources = [s for s, queue in enumerate(self.waiting) if queue]
        sinks = [m for m, queue in enumerate(self.due) if queue or any(self.pending[m].values())]
        assert not (sources or sinks or self.open or self.fifo or self.locked or self.stalled), (
            f"NSS_PROGRESS: s={sources}, m={sinks}, incomplete={list(self.open)}, FIFO={len(self.fifo)}")


    def accept(self, s, word):
        """Derive recipients once from accepted input, including a held packet route."""
        packet = bool(self.cfg.reg[SLAVES[s]] & PKT)
        header = packet and s not in self.open
        if not packet:
            route = Route(s, -1, -1, self.cfg.circuit(s))
        else:
            route = self.cfg.packet(s, word["tdata"]) if header else self.open[s]
            if word["tlast"]:
                self.open.pop(s, None)
            else:
                self.open[s] = route
        beat = Beat(self.t + 2, word, route, header)
        if packet and self.contended:
            for m in route.sinks:
                if not (header and self.cfg.reg[MASTERS[m]] & DROP):
                    self.pending[m][s].append(beat)
        else:
            self.waiting[s].append(beat)

    def candidate(self, m, actual):
        """Only an eligible source's next word may start a packet."""
        if m in self.stalled:
            return self.stalled[m]
        queues = self.pending[m]
        first = None
        for s in ([self.locked[m]] if m in self.locked else queues):
            if not queues.get(s):
                continue
            beat = queues[s][0]
            if beat.earliest + int(beat.header) + latency(m) > self.t:
                continue
            if first is None:
                first = beat
            if beat.word == actual:
                return beat
        return first

    def expect(self, m, actual):
        if self.due[m]:
            when, word = self.due[m][0]
            return word if when <= self.t else INVALID
        beat = self.candidate(m, actual)
        if beat is None:
            return INVALID
        if actual["tvalid"] or m in self.stalled:
            return beat.word
        return None

    def input_ready(self, s):
        cfg = self.cfg.reg[SLAVES[s]]
        if not cfg & EN:
            return 0
        if self.contended and cfg & PKT:
            return None
        return int(len(self.waiting[s]) < 5)

    def comb(self, inputs, outputs):
        if not self.defined:
            return {}
        result = dict(cfg_ack_o=self.cfg.ack, cfg_rdata_o=self.cfg.data, evt_o=self.events)
        for name, (base, size) in IN.items():
            bits = [self.input_ready(s) for s in range(base, base + size)]
            result[name + "_ready_o"] = (None if None in bits else
                                         sum(bit << i for i, bit in enumerate(bits)))
        mw = words(outputs, OUT)
        for name, (base, size) in OUT.items():
            group = [self.expect(m, mw[m]) for m in range(base, base + size)]
            result[name + "_o"] = group[0] if size == 1 else group
        return result

    def launch(self):
        # An uncontended word has a common launch date for the whole fanout.
        # Destination credits include words still travelling to the pins.
        for s, queue in enumerate(self.waiting):
            if not queue:
                continue
            earliest, word, route, header = queue[0]
            if header and route.sinks:
                earliest = max(earliest, self.last_launch[s] + 1) + 1
            if self.t < earliest or (not route.sinks and not self.cfg.reg[SLAVES[s]] & PKT):
                continue
            if any(len(self.due[m]) >= (3 if m < 5 else 5) for m in route.sinks):
                continue
            self.last_launch[s] = self.t
            queue.popleft()
            for m in route.sinks:
                if not (header and self.cfg.reg[MASTERS[m]] & DROP):
                    self.due[m].append((self.t + latency(m), word))

    def step(self, inputs, outputs):
        if not inputs["rst_n"]:
            self.reset()
            return
        if not self.defined:
            return
        sw, sr, mw, mr = signals(inputs, outputs)
        self.events = self.cfg.events(sw, sr, mw, mr)
        # Vector ready ports can contain known and unknown bits together.
        for s in SOURCES:
            expected = self.input_ready(s)
            if expected is not None:
                assert sr[s] == expected, f"SSP_READY s={s} expected {expected}, got {sr[s]}"
        read_fifo = (bool(self.fifo) and self.cfg.reg[SLAVES[4]] & EN
                     and len(self.waiting[4]) < 5)
        write_fifo = (bool(self.due[4]) and self.due[4][0][0] <= self.t and len(self.fifo) < 16)
        self.launch()
        if read_fifo:
            self.accept(4, self.fifo.popleft())
        if write_fifo:
            self.fifo.append(self.due[4].popleft()[1])
        for m in SINKS:
            if not mw[m]["tvalid"]:
                continue
            if self.due[m]:
                if mr[m]:
                    self.due[m].popleft()
                continue
            beat = self.candidate(m, mw[m])
            s = beat.route.source
            if not mr[m]:
                self.stalled[m] = beat
                continue
            self.stalled.pop(m, None)
            self.pending[m][s].popleft()
            if beat.word["tlast"]:
                self.locked.pop(m, None)
            else:
                self.locked[m] = s
        for s in SOURCES:
            if sw[s]["tvalid"] and sr[s]:
                self.accept(s, sw[s])
        self.cfg.advance(inputs)
        if self.cfg.ack and inputs["cfg_we_i"]:
            self.contended = self.cfg.shared()
        self.t += 1
