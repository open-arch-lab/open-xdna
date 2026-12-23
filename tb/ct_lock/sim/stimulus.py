"""Directed traces, legal weighted traffic, and isolated environment violations."""

import random
from lock_model import ACQ, REL, HOLES, OVF, UNF, Cfg, Model, Op, value, win, write


def rels(n=0):
    return {i: Op(n, 1) for i in range(8)}


class Trace:
    def __init__(self, seed=0):
        # Keep don't-care data independent of the valid-transaction sequence.
        self.noise = random.Random(seed ^ 0x1D1E)
        self.model = Model()
        self.beats = []
        self.errors = {}

    def arbitrary_op(self):
        r = self.noise
        return Op(r.getrandbits(4), r.randrange(-64, 64), r.getrandbits(2), r.getrandbits(4))

    def arbitrary_cfg(self):
        r = self.noise
        return Cfg(r.getrandbits(20), r.getrandbits(32), bool(r.getrandbits(1)))

    def random_reset(self):
        ports = {i: self.arbitrary_op() for i in range(8) if self.noise.getrandbits(1)}
        self.reset(ports, self.arbitrary_cfg() if self.noise.getrandbits(1) else None)

    def tick(self, ports=None, cfg=None, rst=False, error=None):
        if error:
            self.errors[len(self.beats)] = error
        b = self.model.step(rst, ports or {}, cfg, violation=bool(error))
        b.idle_ports = {i: self.arbitrary_op() for i in range(8) if i not in b.ports}
        if cfg is None:
            b.idle_cfg = self.arbitrary_cfg()
        self.beats.append(b)
        return b

    def reset(self, ports=None, cfg=None):
        self.tick(ports, cfg, rst=True)

    def access(self, c, ports=None, held=None):
        b = self.tick(ports, c)
        assert b.accept, "access helper called with busy configuration port"
        for _ in range(9):
            if self.tick(held, c).y.ack:
                return
        raise AssertionError("oracle missed configuration deadline")

    def read(self, *addrs):
        for addr in addrs:
            self.access(Cfg(addr))

    def snapshot(self, n):
        self.read(value(n), OVF, UNF)


def bounds(t):
    # Set first=1, then put requester 0 last in the nine-way rotation.
    for delay, write_count in [(8, 0), (9, 1), (15, 8), (15, 7)]:
        t.reset()
        t.tick({0: Op(0, 1)})
        t.tick()
        for k in range(delay + 1):
            if k // 2 < write_count:
                cfg = write(value(0), k // 2)
            elif write_count < 8:
                cfg = win(0, 1)
            else:
                cfg = None
            t.tick(rels(), cfg)
        t.tick(rst=delay == 9)
        t.read(value(0))
    # A direct write on the original deadline displaces lane 7 by one.
    t.reset()
    t.tick({7: Op(0, 1)})
    t.tick()
    t.access(win(0, 1), rels(), rels())
    for _ in range(6):
        t.tick(rels())
    t.access(write(value(0), 17), rels(), rels())
    t.tick()
    t.read(value(0))
    # All eight regular lanes must precede the window.
    t.reset()
    t.access(win(0, 1), rels(), rels())
    t.read(value(0))


def operations(t):
    for i in range(8):
        for p in (Op(i, 1), Op(i, 0, ACQ)):
            t.random_reset()
            t.tick({i: p})
            t.tick()
            t.snapshot(i)
    for n, window in [(0, False), (15, True)]:
        for start, v, op in [
                (0, -64, REL), (62, -63, REL), (1, -1, REL), (0, 0, REL),
                (0, 63, REL), (63, 1, REL), (63, 63, REL), (63, -64, REL),
                (63, -63, ACQ), (1, -1, ACQ), (0, 0, ACQ), (63, 63, ACQ)]:
            t.reset()
            t.access(write(value(n), 0xFFFF_FFC0 + start))
            t.read(value(n))
            if window:
                t.access(win(n, v, op))
            else:
                t.tick({1: Op(n, v, op)})
                t.tick()
            t.snapshot(n)
    for start in (0, 63):
        t.reset()
        t.access(write(value(1), start))
        for _ in range(18):
            t.tick({4: Op(1, -64, ACQ)})
        t.access(win(1, -64, ACQ))
        t.snapshot(1)


def rotation(t):
    for kind in ("release", "equal", "win_ok", "win_fail", "win_write", "direct"):
        t.reset()
        t.tick({3: Op(2, 5)})
        t.tick()
        if kind in ("release", "equal"):
            t.tick({5: Op(2, 0) if kind == "release" else Op(2, 5, ACQ)})
            t.tick()
        elif kind == "win_ok":
            t.access(win(2, 5, ACQ))
        elif kind == "win_fail":
            t.access(win(2, -6, ACQ))
        elif kind == "win_write":
            t.access(write(win(2, 4).addr, 99))
        else:
            t.access(write(value(2), 13))
        # Distinguish hold (4), advance (6) and restart (0).
        t.tick({i: Op(2, 1) for i in (0, 3, 4, 5, 6)})
        t.snapshot(2)
    t.reset()
    t.tick({7: Op(0, 1)})
    t.tick()
    t.access(win(0, 1), rels(), rels())
    t.reset()
    t.tick({7: Op(3, 1)})
    t.tick()
    t.tick({i: Op(3, 1) for i in (0, 1, 2)})
    t.tick({i: Op(3, 1) for i in (1, 2)})
    t.tick({2: Op(3, 1)})
    t.tick()


def handshake(t, seed):
    rng = random.Random(seed)
    for tag in [0, 15, 15] + rng.sample(range(16), 16):
        t.tick({0: Op(1, 1, REL, tag)})
        t.tick()
    t.read(value(1))
    t.reset()
    t.tick({i: Op(i + 1, 2) for i in range(8)})
    # Change every granted lane's id to the same new value on withdrawal.
    withdrawn = t.tick()
    withdrawn.idle_cfg = withdrawn.idle_cfg._replace(addr=withdrawn.idle_cfg.addr | 0x80000)
    for i, p in withdrawn.idle_ports.items():
        withdrawn.idle_ports[i] = p._replace(n=0)
    t.access(write(value(1), 4), {0: Op(1, 5), 1: Op(3, 1), 2: Op(1, 2)})
    t.read(value(1), value(3))
    t.reset()
    p = {2: Op(1, -1, ACQ)}
    t.tick(p)
    t.access(write(value(1), 2), p, p)
    for _ in range(4):
        t.tick(p)
    t.tick()
    t.read(value(1))
    t.reset()
    p = {2: Op(1, 0, ACQ)}
    t.tick({0: Op(1, 0), **p})
    t.access(write(value(1), 4), p, p)
    t.tick(p)
    t.tick()
    t.read(value(1))
    t.reset()
    t.access(write(value(0), 9), {4: Op(0, 1)})
    t.read(value(0))
    for hold in (0, 1, 2, 8, 10):
        t.reset()
        p = {1: Op(0, 3)}
        for _ in range(hold + 2):
            t.tick(p)
        t.read(value(0))
    t.reset()
    t.tick(p)
    t.tick()
    t.tick(p)
    t.read(value(0))


def acquisition(t):
    t.reset()
    waits = {i: Op(0, -1, ACQ) for i in range(7)}
    t.tick(waits)
    t.tick({7: Op(0, 1), **waits})
    t.tick({0: waits[0], 1: waits[1]})
    t.tick({0: waits[0], 6: Op(0, 1)})
    for _ in range(5):
        t.tick({0: waits[0]})
    t.read(value(0))
    t.reset()
    c = win(0, -1, ACQ)
    t.access(c, {0: Op(0, 1)})
    t.read(value(0))
    t.reset()
    t.access(write(value(0), 1))
    t.tick({0: Op(0, -1, ACQ)}, c)
    t.tick({1: Op(0, 1)}, c)
    t.tick(cfg=c)
    t.access(c)
    t.read(value(0))
    t.reset()
    t.access(write(value(0), 4))
    t.access(win(0, -1, ACQ), {0: Op(0, 1)})
    t.read(value(0))
    t.reset()
    t.tick({2: Op(3, 1, ACQ), 4: Op(3, -1, ACQ)})
    t.tick({7: Op(3, 1)})
    t.read(value(3))


def registers(t):
    t.reset()
    t.access(Cfg(value(3)), {0: Op(3, 63)})
    t.access(Cfg(OVF), {0: Op(3, 1)})
    t.access(Cfg(UNF), {0: Op(3, -1)})
    t.access(write(value(3), 0xFFFF_FFE7))
    t.snapshot(3)
    t.access(write(OVF, 8))
    t.read(OVF, UNF)
    t.access(write(UNF, 8))
    t.read(OVF, UNF)
    for addr in (OVF, UNF):
        t.reset()
        t.tick({i: Op(i, -1) for i in range(4)})
        t.tick()
        t.tick({i: Op(i, 1) for i in range(4)})
        t.tick()
        t.access(write(addr, 0))
        t.read(OVF, UNF)
        t.access(write(addr, 1))
        t.read(OVF, UNF)
        t.access(write(addr, 6))
        t.read(OVF, UNF)
        # Bit 3 is re-set despite W1C, bit 4 is new and unmasked.
        base, v = (63, 1) if addr == OVF else (0, -1)
        for n in (3, 4):
            t.access(write(value(n), base))
        t.access(write(value(5), 63 - base))
        t.access(write(addr, 0xFFFF_0008), {3: Op(3, v), 4: Op(4, v), 5: Op(5, -v)})
        t.read(OVF, UNF)
        t.read(value(3), value(4), value(5))
    t.reset()
    # Set both sticky banks and nonzero values before probing holes.
    for base in (0, 8):
        t.tick({i: Op(base + i, -1) for i in range(8)})
        t.tick()
        t.tick({i: Op(base + i, 1) for i in range(8)})
        t.tick()
    for n in range(16):
        t.access(write(value(n), 0xFFFF_FFE0 + n))
        t.read(value(n))
    for addr in HOLES:
        t.access(write(addr, 0xFFFF_FFFF))
        t.read(addr)
        t.read(value(min((addr - value(0)) // 16, 15)), OVF, UNF)
    t.read(*(value(n) for n in range(16)), OVF, UNF)


def config(t):
    t.reset()
    t.access(win(0, 1))
    t.access(win(0, 1))
    t.tick()
    t.tick()
    t.tick()
    t.read(value(0))
    t.access(write(win(0, 2).addr, 0x123))
    t.read(value(0))
    t.access(write(win(0, 2).addr, 0x123), {5: Op(0, 3)})
    t.read(value(0))
    t.access(Cfg(0x40000))
    t.access(Cfg(0x43FFC))
    c = win(3, 2)
    t.access(c)
    t.reset(cfg=c)
    t.access(c)
    t.read(value(3))


def resets(t):
    t.reset()
    p = {0: Op(0, -1)}
    t.tick(p, win(5, 2))
    t.reset()
    t.read(value(0), OVF, UNF, value(5))
    t.access(write(value(1), 13))
    t.tick(cfg=Cfg(value(1)))
    t.reset()
    t.tick(cfg=win(1, -1, ACQ))
    t.reset()
    c = win(0, 1)
    t.tick(rels(), c)
    t.reset(rels(), c)
    t.access(c)
    t.read(value(0))
    t.reset()
    t.tick(p)
    t.reset(p, write(value(0), 15))
    t.tick(p, Cfg(OVF))
    t.tick(cfg=Cfg(OVF))
    t.snapshot(0)
    t.tick(p)
    t.reset({0: Op(2, 9), 5: Op(1, -6, 3)}, Cfg(0))
    t.tick({0: Op(2, 9)})
    t.snapshot(2)
    # Dirty all locks, then probe the reset value and rotation of each.
    for n in range(16):
        t.tick({3: Op(n, -1)})
        t.tick()
    t.reset()
    for n in range(16):
        t.read(value(n))
        t.tick({0: Op(n, 0, ACQ), 4: Op(n, 1)})
        t.tick()
    t.read(OVF, UNF)
    # Aborted delayed access with no restart. A late ack is unsolicited.
    t.reset()
    t.tick(rels(), c)
    t.reset()
    for _ in range(12):
        t.tick()


def examples(t):
    # Cross-check the oracle against literal timing rows in sections 9.1/9.2.
    t.reset()
    t.access(write(value(3), 1))
    p = Op(3, -1, ACQ)
    for ports, expected in [
            ({0: p, 4: p}, (1, 0, 0)),
            ({0: p, 4: p}, (0, 1, 1)),
            ({4: p}, (0, 1, 0)),
            ({1: Op(3, 1), 4: p}, (0, 1, 0)),
            ({4: p}, (1, 2, 2)),
            ({}, (0, 5, 16))]:
        b = t.tick(ports)
        assert (b.locks[3], b.first[3], b.y.gnt) == expected
    t.read(value(3))
    t.reset()
    t.access(write(value(5), 2))
    for k, expected in enumerate(((2, 0, 0), (10, 1, 0), (11, 0, 4))):
        b = t.tick({2: Op(5, 1)}, write(value(5), 10)) if k < 2 else t.tick()
        assert (b.locks[5], b.y.ack, b.y.gnt) == expected
    t.read(value(5))


def directed(seed):
    t = Trace(seed)
    rng = random.Random(seed)
    # Poison the pre-reset history through legal pins, independent of simulator
    # initialization. Never compare any output until the first reset has passed.
    for _ in range(4):
        t.tick({i: Op(rng.randrange(16), rng.randrange(-64, 64)) for i in range(8)})
        t.tick()
    t.random_reset()
    # A plausible release on each inactive interface must have no effect.
    probe = t.tick({0: Op(2, 1)})
    probe.idle_cfg = win(3, 5)
    probe.idle_ports[7] = Op(3, 1, REL, 15)
    probe.idle_ports[1] = probe.idle_ports[1]._replace(op=2)
    probe.idle_ports[2] = probe.idle_ports[2]._replace(op=3)
    t.read(value(3))
    t.tick({0: Op(2, 1)})
    t.reset()
    bounds(t)
    operations(t)
    config(t)
    rotation(t)
    handshake(t, seed)
    acquisition(t)
    registers(t)
    resets(t)
    examples(t)
    t.tick()
    return t


def random_trace(seed, cycles=1200):
    rng = random.Random(seed)
    t = Trace(seed)
    t.random_reset()
    ports, cfg = {}, None
    hot = 0
    for _ in range(cycles):
        if rng.random() < 0.025:
            t.random_reset()
            ports, cfg = {}, None
            continue
        if rng.random() < 0.14:
            hot = rng.randrange(16)

        def payload(n):
            current = t.model.locks[n]
            v = rng.choice([-64, -63, -1, 0, 1, 63, current, -current,
                            rng.randrange(-64, 64)])
            return Op(n, v, rng.randrange(2), rng.randrange(16))

        new = {}
        for i in range(8):
            if i in ports:
                if rng.random() < (0.56 if t.model.done >> i & 1 else 0.84):
                    new[i] = ports[i]
            elif rng.random() < 0.66:
                new[i] = payload(hot if rng.random() < 0.75 else rng.randrange(16))
        ports = new
        if not t.model.busy and not t.model.y.ack:
            n = rng.choice([p.n for p in ports.values()] or [hot])
            pick = rng.random()
            if pick < 0.33:
                cfg = write(value(n), rng.choice([0, 1, 62, 63, rng.getrandbits(32)]))
            elif pick < 0.70:
                p = payload(n)
                cfg = win(n, p.v, rng.choice([REL, REL, p.op]))
            elif pick < 0.80:
                cfg = write(rng.choice([OVF, UNF]), rng.getrandbits(32))
            elif pick < 0.92:
                cfg = Cfg(rng.choice([value(n), OVF, UNF]), rng.getrandbits(32))
            else:
                cfg = None
        t.tick(ports, cfg)
    while t.model.busy or t.model.y.ack:
        t.tick(cfg=cfg)
    t.read(*(value(n) for n in range(16)), OVF, UNF)
    t.tick()
    return t


def illegal():
    t = Trace()
    # Exercise each field separately, including changes on the response beat.
    p = Op(0, -1)
    c = win(3, 3)
    for change in (p._replace(n=1), p._replace(v=1), p._replace(op=ACQ), p._replace(tag=1)):
        t.reset()
        t.tick({0: p}, c)
        t.tick({0: change}, c, error="LOCK_ENV_HOLD")
        t.tick(cfg=Cfg(1), error="CFG_ENV_ADDR")
        t.tick()
    for op in (2, 3):
        t.reset()
        t.tick({0: p}, c)
        t.tick({2: Op(2, 5, op)}, c, error="LOCK_ENV_OP")
        t.tick()
    for change in (None, c._replace(we=True), c._replace(addr=value(0)), c._replace(data=7)):
        t.reset()
        t.tick({0: p}, c)
        t.tick(cfg=change, error="CFG_ENV_HOLD")
        t.tick()
    t.reset()
    t.tick(rels(), win(0, 1))
    t.tick(error="CFG_ENV_HOLD")
    for addr in (0x1EFFC, 0x1F130, 0x3FFFC, 0x44000, 0x1F001, 0x40002):
        t.reset()
        t.tick({0: p})
        t.tick(cfg=Cfg(addr), error="CFG_ENV_ADDR")
        t.tick()
    t.reset()
    t.snapshot(0)
    t.tick()
    return t
