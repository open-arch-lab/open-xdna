"""Legal directed and constrained-random traces for ct_agu."""

import random

MASK = (1 << 20) - 1
NONE, IDX_DJ, IDX_IMM, POST_M, POST_IMM, D2, D3, SP_OFF, SP_INC = range(9)
MODES = (IDX_DJ, IDX_IMM, POST_M, POST_IMM, D2, D3, SP_OFF, SP_INC)


def pack_ctl(mode=0, p=0, m=0, imm=0):
    return (mode << 26) | ((p & 7) << 23) | ((m & 7) << 20) | (imm & MASK)


def pack_op(**kwargs):
    names = ("p", "sp", "m", "dj", "dn", "dc", "djh", "dnh", "dch")
    value = 0
    for name in names:
        value = (value << 20) | (kwargs.get(name, 0) & MASK)
    return value


def _different(rng, used):
    value = rng.randrange(1 << 20)
    while value in used:
        value = rng.randrange(1 << 20)
    return value


class Builder:
    def __init__(self, seed=0):
        self.rng = random.Random(seed)
        self.seq = 0
        self.beats = []
        self.current_op = None
        self.current_ctl = None

    def random_op(self, **overrides):
        used = set()
        fields = {}
        for name in ("p", "sp", "m", "dj", "dn", "dc", "djh", "dnh", "dch"):
            fields[name] = _different(self.rng, used)
            used.add(fields[name])
        fields.update(overrides)
        return pack_op(**fields)

    def random_ctl(self, legal=True):
        mode = self.rng.randrange(9 if legal else 16)
        m = self.rng.randrange(4) if mode == D3 else self.rng.randrange(8)
        return pack_ctl(mode, self.rng.randrange(8), m, self.rng.getrandbits(20))

    def stall_ctl(self, reference):
        while True:
            candidate = self.random_ctl(legal=False)
            if ((candidate >> 26 & 15) != (reference >> 26 & 15)
                    and (candidate >> 23 & 7) != (reference >> 23 & 7)
                    and (candidate >> 20 & 7) != (reference >> 20 & 7)
                    and (candidate & MASK) != (reference & MASK)):
                return candidate

    def add(self, rst_n=1, step=None, issue=None, ctl=None, op=None):
        if rst_n == 0:
            step = self.rng.getrandbits(1)
            issue = self.rng.getrandbits(1)
            ctl = self.random_ctl(legal=False)
            op = self.random_op()
            seq = self.rng.getrandbits(4)
        else:
            step = int(bool(step))
            issue = int(bool(issue))
            if issue:
                seq = self.seq
                self.seq = (self.seq + 1) & 15
            else:
                seq = self.rng.getrandbits(4)
            if ctl is None:
                ctl = self.random_ctl(legal=False)
            if op is None:
                op = self.current_op if self.current_op is not None else self.random_op()
        pipe = (step << 5) | (issue << 4) | seq
        self.beats.append({"rst_n": int(rst_n), "pipe_i": pipe,
                           "ctl_i": ctl, "op_i": op})
        if rst_n == 0:
            self.current_ctl = None
            self.current_op = None
            self.seq = 0
        elif step:
            if issue:
                self.current_ctl = ctl
                self.current_op = op
            else:
                self.current_ctl = None
                self.current_op = None

    def reset(self, count=1):
        for _ in range(count):
            self.add(rst_n=0)

    def package(self, ctl, op, stalls=0, finish=True):
        """Issue one or more package operations, preserving E1 operands on stalls."""
        if self.current_ctl is None:
            self.add(step=1, issue=1, ctl=ctl, op=op)
        else:
            self.add(step=1, issue=1, ctl=ctl, op=self.current_op)
            self.current_op = op
            self.current_ctl = ctl
        for _ in range(stalls):
            self.add(step=0, issue=0, ctl=self.stall_ctl(ctl), op=op)
        if finish:
            self.add(step=1, issue=0, ctl=self.random_ctl(legal=False), op=op)

    def packages(self, items, stalls=None):
        """Run a contiguous package chain with optional stalls after each package."""
        if not items:
            return
        if stalls is None:
            stalls = [0] * len(items)
        ctl, op = items[0]
        self.add(step=1, issue=1, ctl=ctl, op=op)
        for index, (ctl, op) in enumerate(items):
            for _ in range(stalls[index]):
                self.add(step=0, issue=0, ctl=self.stall_ctl(ctl), op=op)
            if index + 1 < len(items):
                next_ctl, next_op = items[index + 1]
                self.add(step=1, issue=1, ctl=next_ctl, op=op)
            else:
                self.add(step=1, issue=0, ctl=self.random_ctl(legal=False), op=op)


def _mode_cases(t):
    values = (0, 1, 19, 20, MASK - 1)
    for mode in MODES:
        for index, value in enumerate(values):
            ctl = pack_ctl(mode, 1, 2, value)
            base = 0 if value & (1 << 19) else MASK - 3
            used = set()
            fields = {}
            m_value = value if mode == POST_M else value + 1
            dj_value = value if mode == IDX_DJ else value + 2
            for name, candidate in (("p", base), ("sp", base + 17),
                                    ("m", m_value), ("dj", dj_value)):
                candidate &= MASK
                while candidate in used:
                    candidate = (candidate + 1) & MASK
                fields[name] = candidate
                used.add(candidate)
            for name in ("dn", "dc", "dnh", "dch", "djh"):
                fields[name] = _different(t.rng, used)
                used.add(fields[name])
            op = pack_op(**fields)
            if mode in (SP_OFF, SP_INC):
                fields["p"] = 17
                used = {fields["p"]}
                m_value = value if mode == POST_M else value + 1
                dj_value = value if mode == IDX_DJ else value + 2
                for name, candidate in (("sp", base), ("m", m_value),
                                        ("dj", dj_value)):
                    candidate &= MASK
                    while candidate in used:
                        candidate = (candidate + 1) & MASK
                    fields[name] = candidate
                    used.add(candidate)
                for name in ("dn", "dc", "dnh", "dch", "djh"):
                    fields[name] = _different(t.rng, used)
                    used.add(fields[name])
                op = pack_op(**fields)
            t.package(ctl, op, stalls=1 if index == 0 else 4 if index == 1 else 0)
    t.package(pack_ctl(NONE, 0, 0, 0), t.random_op())


def _step_cases(t):
    cases = [
        (D2, {"p": 0, "m": 7, "dj": 5, "dn": 2, "dc": 1, "dch": 0}),
        (D2, {"p": MASK - 2, "m": 7, "dj": 5, "dn": 2, "dc": 2, "dch": MASK}),
        (D3, {"p": 0, "m": 9, "dj": 5, "dn": 2, "dc": 1, "dch": 1, "dnh": 2, "djh": 7}),
        (D3, {"p": MASK - 2, "m": 9, "dj": 5, "dn": 2, "dc": 2, "dch": 1, "dnh": 2, "djh": 7}),
        (D3, {"p": MASK - 2, "m": 9, "dj": 5, "dn": 2, "dc": 2, "dch": 2, "dnh": 2, "djh": 7}),
    ]
    for mode, base in cases:
        for value in (0, 1, MASK - 1, MASK):
            fields = dict(base)
            fields["p"] = value
            fields["dc"] = 0 if mode != D2 else base["dc"]
            ctl = pack_ctl(mode, 3, 5 if mode == D2 else 2, base["m"])
            t.package(ctl, t.random_op(**fields))
    comparisons = [
        {"dn": 0, "dc": 0}, {"dn": 3, "dc": 3}, {"dn": 3, "dc": 4},
        {"dn": 0x80000, "dc": 0}, {"dn": 0, "dc": 0x80000},
        {"dn": 2, "dc": 2, "dnh": 0, "dch": 0},
        {"dn": 2, "dc": 2, "dnh": 3, "dch": 3},
        {"dn": 2, "dc": 2, "dnh": 3, "dch": 4},
        {"dn": 0x80000, "dc": 0x80000, "dnh": 2, "dch": 0},
        {"dn": 0, "dc": 0, "dnh": 0x80000, "dch": 0},
        {"dn": 2, "dc": 2, "dnh": 0x7FFFF, "dch": 0x80000},
    ]
    for values in comparisons:
        fields = {"p": 100, "m": 7, "dj": 11, "dn": 2, "dc": 2,
                  "djh": 13, "dnh": 2, "dch": 2}
        fields.update(values)
        t.package(pack_ctl(D2, 1, 2, 0), t.random_op(**fields))
        t.package(pack_ctl(D3, 1, 2, 0), t.random_op(**fields))
    for dch in (1, 3):
        t.package(pack_ctl(D2, 1, 2, 0), t.random_op(p=10, m=4, dj=5, dn=1,
                                                     dc=1, dch=dch, dnh=2))
    for counter in (0xFF, 0xFFF, 0xFFFF, 0x7FFFF):
        t.package(pack_ctl(D2, 1, 2, 0),
                  t.random_op(p=100, m=7, dj=5, dn=counter + 1, dc=counter))
        t.package(pack_ctl(D3, 1, 2, 0),
                  t.random_op(p=100, m=7, dj=5, dn=counter + 1, dc=counter,
                              dnh=3, dch=0, djh=9))
        t.package(pack_ctl(D3, 1, 2, 0),
                  t.random_op(p=100, m=7, dj=5, dn=1, dc=1,
                              dnh=counter + 1, dch=counter, djh=9))
    rows = [
        (D2, {"dc": 0, "dn": 2}, "dj"),
        (D2, {"dc": 2, "dn": 2}, "m"),
        (D3, {"dc": 0, "dn": 2}, "dj"),
        (D3, {"dc": 2, "dn": 2, "dch": 0, "dnh": 2}, "djh"),
        (D3, {"dc": 2, "dn": 2, "dch": 2, "dnh": 2}, "m"),
    ]
    for mode, condition, step_name in rows:
        for kind in ("pos", "neg", "zero", "wrap_up", "wrap_down"):
            step = {"pos": 3, "neg": MASK - 2, "zero": 0,
                    "wrap_up": 3, "wrap_down": MASK - 2}[kind]
            base = MASK - 2 if kind == "wrap_up" else 0
            fields = {"p": base, "m": step, "dj": step, "djh": step,
                      "dn": 2, "dc": 0, "dnh": 2, "dch": 0}
            fields.update(condition)
            fields[step_name] = step
            t.package(pack_ctl(mode, 1, 2, step), t.random_op(**fields))


def _blocks(t):
    ctl = pack_ctl(D2, 2, 3, 0)
    op = {"p": 0, "m": 29, "dj": 5, "dn": 2, "dc": 0,
          "djh": 0, "dnh": 0, "dch": 0}
    items = []
    state = dict(op)
    for _ in range(8):
        items.append((ctl, t.random_op(**state)))
        step = state["dj"] if state["dc"] < state["dn"] else state["m"]
        state["p"] = (state["p"] + step) & MASK
        state["dc"] = state["dc"] + 1 if state["dc"] < state["dn"] else 0
    t.packages(items)
    ctl = pack_ctl(D3, 1, 1, 0)
    state = {"p": 0, "m": 31, "dj": 3, "dn": 1, "dc": 0,
             "djh": 7, "dnh": 1, "dch": 0}
    items = []
    for _ in range(4):
        items.append((ctl, t.random_op(**state)))
        if state["dc"] < state["dn"]:
            state["p"] += state["dj"]
            state["dc"] += 1
        elif state["dch"] < state["dnh"]:
            state["p"] += state["djh"]
            state["dc"] = 0
            state["dch"] += 1
        else:
            state["p"] += state["m"]
            state["dc"] = 0
            state["dch"] = 0
        state["p"] &= MASK
    t.packages(items)


def _indexes_and_pipeline(t):
    for p in range(8):
        t.package(pack_ctl(POST_M, p, (p + 1) & 7, 0),
                  t.random_op(p=100 + p, m=7, dj=3, dn=1, dc=0))
    for m in range(8):
        t.package(pack_ctl(D2, (m + 1) & 7, m, 0),
                  t.random_op(p=100, m=7, dj=3, dn=1, dc=0))
    for m in range(4):
        t.package(pack_ctl(D3, (m + 1) & 7, m, 0),
                  t.random_op(p=100, m=7, dj=3, dn=1, dc=0, dnh=1, dch=0))
    t.package(pack_ctl(D3, 1, 1, 0), t.random_op(p=100, m=7, dj=3, dn=1, dc=0))
    t.reset()
    t.package(pack_ctl(D2, 1, 2, 0), t.random_op(p=1, m=2, dj=3, dn=1, dc=0))
    t.reset()
    t.package(pack_ctl(D3, 1, 2, 0), t.random_op(p=1, m=2, dj=3, dn=1, dc=0, dnh=1, dch=0))
    t.reset()
    t.add(step=1, issue=1, ctl=pack_ctl(POST_IMM, 1, 2, 3), op=t.random_op())
    t.reset()
    t.package(pack_ctl(D2, 1, 2, 0), t.random_op(p=1, m=2, dj=3, dn=1, dc=0), stalls=2)
    t.reset()
    t.add(step=1, issue=1, ctl=pack_ctl(D2, 1, 2, 0), op=t.random_op(p=1, m=2, dj=3, dn=1, dc=0))
    t.add(step=1, issue=0, ctl=pack_ctl(D2, 1, 2, 0), op=t.current_op)
    t.add(step=0, issue=0, ctl=pack_ctl(POST_M, 1, 2, 0), op=t.random_op())
    t.add(rst_n=0)
    t.add(step=1, issue=1, ctl=pack_ctl(D3, 1, 2, 0),
          op=t.random_op(p=1, m=2, dj=3, dn=1, dc=0, dnh=1, dch=0))
    t.add(rst_n=0)
    t.add(step=1, issue=1, ctl=pack_ctl(POST_M, 1, 2, 0), op=t.random_op())
    t.add(rst_n=0)
    t.beats[-1]["pipe_i"] = 0x30
    t.beats[-1]["ctl_i"] = pack_ctl(POST_M, 1, 2, 0)
    t.add(step=1, issue=1, ctl=pack_ctl(D2, 1, 2, 0), op=t.random_op(p=1, m=2, dj=3, dn=1, dc=0))
    t.add(step=0, issue=0, op=t.current_op)
    t.add(rst_n=0)
    t.add(step=1, issue=1, ctl=pack_ctl(POST_M, 1, 2, 0), op=t.random_op())
    t.add(step=1, issue=1, ctl=pack_ctl(POST_IMM, 2, 3, 1), op=t.current_op)
    t.add(step=1, issue=0, ctl=pack_ctl(POST_M, 1, 2, 0), op=t.current_op)
    for _ in range(12):
        t.add(step=1, issue=0, ctl=pack_ctl(POST_M, 1, 2, 0), op=t.current_op)
    t.add(step=1, issue=1, ctl=pack_ctl(POST_M, 1, 2, 0), op=t.current_op)
    for _ in range(13):
        t.add(step=1, issue=0, ctl=pack_ctl(POST_M, 1, 2, 0))
    t.package(pack_ctl(POST_M, 1, 2, 0), t.random_op(p=1, m=2, dj=3, dn=1, dc=0))
    t.package(pack_ctl(POST_IMM, 2, 3, 1), t.random_op(p=1, m=2, dj=3, dn=1, dc=0))
    t.reset()
    t.add(step=1, issue=1, ctl=pack_ctl(D2, 1, 2, 0), op=t.random_op(p=1, m=2, dj=3, dn=1, dc=0))
    t.add(step=0, issue=0, op=t.current_op)
    t.add(step=1, issue=0, op=t.current_op)
    t.reset()


def directed():
    t = Builder(0xA6D)
    t.reset(2)
    _mode_cases(t)
    _step_cases(t)
    _blocks(t)
    _indexes_and_pipeline(t)
    return t.beats


def random_trace(seed, cycles=5000):
    rng = random.Random(seed)
    t = Builder(seed ^ 0xC71)
    current_ctl = None
    current_op = None

    def next_op(mode, index):
        if mode not in (D2, D3):
            return t.random_op()
        pattern = index % 24
        fields = {"p": rng.randrange(1 << 20), "m": rng.randrange(1 << 20),
                  "dj": rng.randrange(1 << 20), "dn": rng.randrange(1 << 20),
                  "dc": rng.randrange(1 << 20), "djh": rng.randrange(1 << 20),
                  "dnh": rng.randrange(1 << 20), "dch": rng.randrange(1 << 20)}
        if pattern == 0:
            fields.update(dn=3, dc=3)
        elif pattern == 1:
            fields.update(dn=3, dc=3, dnh=2, dch=2)
        elif pattern == 2:
            fields.update(dn=2, dc=3)
        elif pattern == 3:
            fields.update(dn=0x80000, dc=0)
        elif pattern == 4:
            fields.update(dn=0, dc=0, dnh=0, dch=0)
        elif pattern == 5:
            fields.update(p=MASK - 1, dj=3, m=3, djh=3, dc=3, dn=2,
                          dch=0, dnh=2)
        elif pattern == 6:
            fields.update(p=0, dj=MASK - 2, m=MASK - 2, djh=MASK - 2,
                          dc=3, dn=2, dch=0, dnh=2)
        elif pattern == 7:
            fields.update(dc=3, dn=2, dnh=3, dch=3)
        elif pattern == 8:
            fields.update(dc=3, dn=2, dnh=3, dch=4)
        elif pattern == 9:
            fields.update(p=MASK - 1, dj=3, dc=0, dn=2)
        elif pattern == 10:
            fields.update(p=0, m=MASK - 2, dc=3, dn=2, dch=3, dnh=3)
        elif pattern == 11:
            fields.update(p=MASK - 1, m=3, dc=3, dn=2, dch=3, dnh=3)
        elif pattern == 12:
            fields.update(p=0, dj=MASK - 2, dc=0, dn=2)
        return t.random_op(**fields)

    for index in range(cycles):
        block = index // 500
        if index == 100:
            t.reset()
            for _ in range(5):
                t.package(pack_ctl(D3, 1, 1, 0), t.random_op(
                    p=MASK - 1, m=7, dj=3, dn=1, dc=1,
                    djh=3, dnh=2, dch=0))
            for _ in range(5):
                t.package(pack_ctl(D3, 1, 1, 0), t.random_op(
                    p=MASK - 1, m=7, dj=3, dn=2, dc=0,
                    djh=3, dnh=2, dch=0))
            for _ in range(5):
                t.package(pack_ctl(D3, 1, 1, 0), t.random_op(
                    p=1, m=7, dj=3, dn=1, dc=1,
                    djh=MASK - 2, dnh=2, dch=0))
            for _ in range(5):
                t.package(pack_ctl(D3, 1, 1, 0), t.random_op(
                    p=1, m=7, dj=MASK - 2, dn=2, dc=0,
                    djh=3, dnh=2, dch=0))
            t.reset()
            current_ctl = None
            current_op = None
            continue
        if index == 300:
            t.reset()
            ctl = pack_ctl(POST_M, 1, 2, 0)
            op = t.random_op(p=100, m=7, dj=3, dn=1, dc=0)
            t.add(step=1, issue=1, ctl=ctl, op=op)
            t.add(step=0, issue=0, ctl=t.stall_ctl(ctl), op=op)
            t.add(rst_n=0)
            current_ctl = None
            current_op = None
            continue
        if index == 700:
            t.reset()
            ctl = pack_ctl(D2, 1, 2, 0)
            op = t.random_op(p=100, m=7, dj=3, dn=1, dc=0)
            t.add(step=1, issue=1, ctl=ctl, op=op)
            t.add(rst_n=0)
            t.beats[-1]["pipe_i"] = 0x30
            t.beats[-1]["ctl_i"] = ctl
            current_ctl = None
            current_op = None
            continue
        reset = (index % 500 in (0, 2) or
                 rng.random() < (0.04 if block in (2, 7) else 0.002))
        if reset:
            t.add(rst_n=0)
            current_ctl = None
            current_op = None
            continue
        step_probability = (0.68, 0.16, 0.78, 0.42, 0.62)[block % 5]
        step = rng.random() < step_probability
        issue_probability = (0.72, 0.85, 0.28, 0.78, 0.45)[block % 5]
        issue = step and rng.random() < issue_probability
        if current_ctl is None:
            op = current_op or t.random_op()
        else:
            op = current_op
        ctl = t.random_ctl(legal=True) if issue else t.random_ctl(legal=False)
        if index % 500 == 1:
            step, issue = True, True
            ctl = pack_ctl(D2 if block % 2 == 0 else D3, 1, 1, 0)
        t.add(step=step, issue=issue, ctl=ctl, op=op)
        if step:
            if issue:
                current_ctl = ctl
                current_op = next_op(ctl >> 26 & 15, index)
            else:
                current_ctl = None
                current_op = None
    return t.beats


def illegal():
    result = []
    for kind in range(5):
        t = Builder(0xD00 + kind)
        t.reset()
        t.package(pack_ctl(D2, 1, 2, 0), t.random_op(p=1, m=2, dj=3, dn=1, dc=0))
        if kind == 0:
            t.add(step=0, issue=1, ctl=pack_ctl(D2, 1, 2, 0), op=t.current_op)
        elif kind == 1:
            t.add(step=1, issue=1, ctl=pack_ctl(D2, 1, 2, 0), op=t.current_op)
            t.beats[-1]["pipe_i"] ^= 1
        elif kind == 2:
            t.add(step=1, issue=1, ctl=pack_ctl(9, 1, 2, 0), op=t.current_op)
        elif kind == 3:
            t.add(step=1, issue=1, ctl=pack_ctl(D3, 1, 4, 0), op=t.current_op)
        else:
            t.add(step=1, issue=1, ctl=pack_ctl(D2, 1, 2, 0), op=t.current_op)
            t.add(step=0, issue=0, ctl=t.stall_ctl(pack_ctl(D2, 1, 2, 0)),
                  op=t.random_op())
            t.add(step=0, issue=0, ctl=t.stall_ctl(pack_ctl(D2, 1, 2, 0)),
                  op=t.random_op())
        for _ in range(7):
            t.add(step=1, issue=0, ctl=pack_ctl(POST_M, 1, 2, 0), op=t.current_op)
        t.reset()
        for _ in range(4):
            t.add(step=1, issue=1, ctl=pack_ctl(POST_M, 1, 2, 0), op=t.random_op())
        result.append(t.beats)
    return result
