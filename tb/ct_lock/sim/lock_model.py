"""Cycle oracle for ct_lock. The only external data are sampled pin values."""

from dataclasses import dataclass, field
from typing import NamedTuple

BASE = 0x1F000
OVF, UNF = 0x1F120, 0x1F128
WINDOW = 0x40000
VALUES = {BASE + 16 * n: n for n in range(16)}
HOLES = sorted(set(range(BASE, 0x1F130, 4)) - VALUES.keys() - {OVF, UNF})
REL, ACQ = 0, 1


class Op(NamedTuple):
    n: int
    v: int
    op: int = REL
    tag: int = 0

    def eligible(self, value):
        if self.op == REL:
            return True
        return value == self.v if self.v >= 0 else value >= -self.v

    def pack(self, valid=True):
        return (int(valid) << 17) | self.n << 13 | self.op << 11 | (self.v & 127) << 4 | self.tag


class Cfg(NamedTuple):
    addr: int
    data: int = 0
    we: bool = False

    def window(self):
        if WINDOW <= self.addr < WINDOW + 0x4000:
            v = (self.addr >> 2) & 127
            return Op((self.addr >> 10) & 15, v - 128 if v >= 64 else v,
                      (self.addr >> 9) & 1)
        return None


def value(n):
    return BASE + n * 16


def write(addr, data):
    return Cfg(addr, data, True)


def win(n, v, op=REL):
    return Cfg(WINDOW + n * 1024 + op * 512 + (v % 128) * 4)


class Outputs(NamedTuple):
    gnt: int = 0
    pend: int = 0
    ack: int = 0
    data: int = 0
    err: int = 0


@dataclass
class Beat:
    # State and pins in t, choices made at the ending edge and outputs in t+1.
    rst: bool
    ports: dict
    cfg: Cfg | None
    y: Outputs | None
    locks: tuple
    first: tuple
    ovf: int
    unf: int
    done: int
    accept: bool = False
    active: Cfg | None = None
    direct: int | None = None
    window: Op | None = None
    candidates: dict | None = None
    winners: dict | None = None
    overflow: int = 0
    underflow: int = 0
    result: Outputs | None = None

    # Keep ignored payloads for pin-level coverage. Arbitration only sees
    # ports with req=1 and a configuration transaction with cfg_req_i=1.
    idle_ports: dict = field(default_factory=dict)
    idle_cfg: Cfg = Cfg(0)

    def request_bits(self):
        return (sum(p.pack() << (18 * i) for i, p in self.ports.items())
                | sum(p.pack(False) << (18 * i) for i, p in self.idle_ports.items()))

    def operation(self, lane):
        return self.window if lane == 8 else self.ports[lane]


class Model:
    def __init__(self):
        self.reset()
        self.y = None

    def reset(self):
        self.locks = [0] * 16
        self.first = [0] * 16
        self.done = self.ovf = self.unf = 0
        self.busy = None
        self.y = Outputs()

    def step(self, rst, ports, cfg, violation=False):
        b = Beat(rst, dict(ports), cfg, self.y, tuple(self.locks), tuple(self.first),
                 self.ovf, self.unf, self.done, candidates={}, winners={})
        if rst:
            self.reset()
        elif violation or self.y is None:
            # Section 7. The pins sampled in this beat still have their old meaning.
            self.y = None
        else:
            self.execute(b)
        b.result = self.y
        return b

    def execute(self, b):
        b.accept = self.busy is None and b.cfg is not None and not b.y.ack
        if b.accept:
            self.busy = b.cfg
        c = b.active = self.busy
        reads = {OVF: b.ovf, UNF: b.unf}
        reads.update({addr: b.locks[n] for addr, n in VALUES.items()})
        ack = int(c is not None)
        data = 0
        if c and c.we:
            b.direct = VALUES.get(c.addr)
            if b.direct is not None:
                self.locks[b.direct] = c.data % 64
            if c.addr == OVF:
                self.ovf &= ~c.data
            if c.addr == UNF:
                self.unf &= ~c.data
        elif c:
            b.window = c.window()
            data = reads.get(c.addr, 0)

        pend = sum(1 << i for i in b.ports)
        pool = {i: p for i, p in b.ports.items() if not (b.done >> i & 1)}
        if b.window:
            pool[8] = b.window
        for i, p in pool.items():
            if p.eligible(b.locks[p.n]):
                b.candidates.setdefault(p.n, []).append(i)

        gnt = 0
        for n, lanes in b.candidates.items():
            if n == b.direct:
                continue
            i = min(lanes, key=lambda k: (k - b.first[n]) % 9)
            b.winners[n] = i
            self.first[n] = (i + 1) % 9
            if i < 8:
                gnt |= 1 << i
            p = pool[i]
            if p.op == REL:
                wraps, self.locks[n] = divmod(b.locks[n] + p.v, 64)
                b.overflow |= (wraps > 0) << n
                b.underflow |= (wraps < 0) << n
            elif p.v < 0:
                self.locks[n] -= abs(p.v)

        if b.window and 8 in b.candidates.get(b.window.n, ()):
            ack = data = int(b.winners[b.window.n] == 8)
        if ack:
            self.busy = None
        self.ovf |= b.overflow
        self.unf |= b.underflow
        self.done = (b.done & pend) | gnt
        self.y = Outputs(gnt, pend, ack, data, int(bool(self.ovf or self.unf)))
