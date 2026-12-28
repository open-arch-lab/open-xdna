"""Directed, illegal, and constrained-random traces for ct_rf_scalar."""

import random

from rfs_model import (MASK20, MASK32, RfsModel, pack_agrd, pack_agwr,
                       pack_pipe, pack_rd, pack_wr, reg_name, target_of,
                       unpack_agwr, unpack_wr)

CLASSES = {"r": 0, "p": 1, "m": 2, "dn": 3, "dj": 4, "dc": 5,
           "s": 6, "sp": 7}
WIDTHS = {"r": 32, "p": 20, "m": 20, "dn": 20, "dj": 20,
          "dc": 20, "s": 6, "sp": 20, "lr": 20, "dp": 20}
SPECIAL = {"dp": (7, 2), "lr": (7, 4), "sp": (7, 12)}
EXTERNAL_SPECIAL = {"ls": (7, 0), "CORE_ID": (7, 6),
                    "le": (7, 8), "lc": (7, 10)}
SPECIAL_OR_EXTERNAL = tuple(SPECIAL) + tuple(EXTERNAL_SPECIAL)
PORT_STAGES = ((1,), (1,), (2,), (1,), (7,), (7,), (7,), tuple(range(1, 8)),
               (1, 2), (4,))


def write_value(kind, data):
    """Keep directed narrow writes nonzero in their most significant bit."""
    width = WIDTHS[kind]
    data &= (1 << width) - 1
    if width < 32:
        data |= 1 << (width - 1)
    return data


def validate_writes(writes):
    for port, write in enumerate(writes):
        value = int(write)
        if value >> 45 & 1 and (value & 15) not in PORT_STAGES[port]:
            raise ValueError(f"invalid trace stage p{port}: {value & 15}")


def empty_wr(rng):
    return pack_wr(False, rng.randrange(16), rng.randrange(32),
                   rng.getrandbits(32), rng.randrange(16))


def empty_agwr(rng):
    fields = {"p_we": 0, "sp_we": 0, "dc_we": 0, "dch_we": 0,
              "p_idx": rng.randrange(8), "m_idx": rng.randrange(8),
              "ptr": rng.getrandbits(20), "dc": rng.getrandbits(20),
              "dch": rng.getrandbits(20)}
    return pack_agwr(fields)


def invalid_destination(kind, index):
    """Return an out-of-range scalar destination encoding."""
    if kind == "s":
        return 6, index
    return CLASSES[kind], index


def invalid_probe_kind(kind, index):
    """Map an invalid index to the legal register sharing its low bits."""
    return index & (3 if kind == "s" else 7)


def rd_for(kind, index):
    fields = {"a": 0, "b": 1, "mv": (0, 0), "st": (0, 0), "bp": 0,
              "cm": 0, "sb": 0, "vc": 0, "vp": 0, "s1": 0, "s7": 0}
    cls = CLASSES.get(kind, 7)
    if kind == "sp":
        cls, index = 7, 12
    elif kind in ("lr", "dp"):
        cls, index = SPECIAL[kind]
    fields["a"] = index if kind == "r" else 0
    fields["b"] = (index + 1) & 31 if kind == "r" else 1
    fields["mv"] = (cls, index)
    fields["st"] = (cls, index)
    fields["bp"] = index if kind == "p" else 0
    fields["cm"] = index if kind == "m" else 0
    fields["sb"] = index if kind == "r" else 0
    fields["vc"] = index if kind == "r" else 0
    fields["vp"] = index & 31 if kind == "r" else 0
    fields["s1"] = index if kind == "s" else 0
    fields["s7"] = index if kind == "s" else 0
    return pack_rd(fields)


def rd_random(rng):
    fields = {"a": rng.randrange(32), "b": rng.randrange(32),
              "mv": (rng.randrange(16), rng.randrange(32)),
              "st": (rng.randrange(16), rng.randrange(32)),
              "bp": rng.randrange(8), "cm": rng.randrange(8),
              "sb": rng.randrange(32), "vc": rng.randrange(32),
              "vp": rng.randrange(32), "s1": rng.randrange(4),
              "s7": rng.randrange(4)}
    return pack_rd(fields)


def rd_biased(rng, recent):
    if not recent:
        return rd_random(rng)
    fields = {"a": rng.randrange(32), "b": rng.randrange(32),
              "mv": (rng.randrange(16), rng.randrange(32)),
              "st": (rng.randrange(16), rng.randrange(32)),
              "bp": rng.randrange(8), "cm": rng.randrange(8),
              "sb": rng.randrange(32), "vc": rng.randrange(32),
              "vp": rng.randrange(32), "s1": rng.randrange(4),
              "s7": rng.randrange(4)}
    by_kind = {}
    for kind, index in recent:
        by_kind.setdefault(kind, []).append(index)
    def pick(kind, limit):
        choices = by_kind.get(kind)
        return rng.choice(choices) if choices else rng.randrange(limit)
    def pick_any():
        kind, index = rng.choice(recent)
        if kind in SPECIAL:
            return SPECIAL[kind]
        return CLASSES.get(kind, 7), index
    fields["a"] = pick("r", 32)
    fields["b"] = pick("r", 32)
    fields["mv"] = pick_any()
    fields["st"] = pick_any()
    fields["bp"] = pick("p", 8)
    fields["cm"] = pick("m", 8)
    fields["sb"] = pick("r", 32)
    fields["vc"] = pick("r", 32)
    fields["vp"] = pick("r", 32) & 31
    fields["s1"] = pick("s", 4)
    fields["s7"] = pick("s", 4)
    return pack_rd(fields)


class Builder:
    def __init__(self, seed=0):
        self.rng = random.Random(seed)
        self.seq = 0
        self.beats = []
        self.model = RfsModel()
        self.reset_count = 0
        self._reset_prev = {}

    def _reset_vary(self, name, value, mask):
        value &= mask
        previous = self._reset_prev.get(name)
        if previous is not None and value == previous:
            value = (value + 1) & mask
        self._reset_prev[name] = value
        return value

    def add(self, rst_n=1, step=True, issue=False, seq=None, rd=None,
            agrd=None, wr=None, agwr=None, validate=True):
        if not rst_n:
            self.reset_count += 1
            pipe_fields = {
                "step": self._reset_vary("pipe.step", self.rng.getrandbits(1), 1),
                "issue": self._reset_vary("pipe.issue", self.rng.getrandbits(1), 1),
                "seq": self._reset_vary("pipe.seq", self.rng.getrandbits(4), 15),
            }
            pipe = pack_pipe(pipe_fields["step"], pipe_fields["issue"],
                             pipe_fields["seq"])
            if rd is None:
                rd_fields = {"a": self.rng.randrange(32), "b": self.rng.randrange(32),
                             "mv": (self.rng.randrange(16), self.rng.randrange(32)),
                             "st": (self.rng.randrange(16), self.rng.randrange(32)),
                             "bp": self.rng.randrange(8), "cm": self.rng.randrange(8),
                             "sb": self.rng.randrange(32), "vc": self.rng.randrange(32),
                             "vp": self.rng.randrange(32), "s1": self.rng.randrange(4),
                             "s7": self.rng.randrange(4)}
                for name, mask in (("a", 31), ("b", 31), ("bp", 7), ("cm", 7),
                                   ("sb", 31), ("vc", 31), ("vp", 31),
                                   ("s1", 3), ("s7", 3)):
                    rd_fields[name] = self._reset_vary(f"rd.{name}", rd_fields[name], mask)
                for name, mask in (("mv_cls", 15), ("mv_idx", 31),
                                   ("st_cls", 15), ("st_idx", 31)):
                    cls, idx = rd_fields["mv" if name.startswith("mv") else "st"]
                    rd_fields[name] = self._reset_vary(f"rd.{name}",
                                                        cls if name.endswith("cls") else idx,
                                                        mask)
                rd_fields["mv"] = (rd_fields["mv_cls"], rd_fields["mv_idx"])
                rd_fields["st"] = (rd_fields["st_cls"], rd_fields["st_idx"])
                rd = pack_rd(rd_fields)
            if agrd is None:
                agrd_parts = []
                for index in range(3):
                    p_idx = self._reset_vary(f"agrd{index}.p", self.rng.randrange(8), 7)
                    m_idx = self._reset_vary(f"agrd{index}.m", self.rng.randrange(8), 7)
                    agrd_parts.append(pack_agrd(p_idx, m_idx))
                agrd = sum(part << (6 * index) for index, part in enumerate(agrd_parts))
            if wr is None:
                wr = []
                for index in range(10):
                    wr.append(pack_wr(
                        self._reset_vary(f"wr{index}.we", self.rng.getrandbits(1), 1),
                        self._reset_vary(f"wr{index}.cls", self.rng.randrange(16), 15),
                        self._reset_vary(f"wr{index}.idx", self.rng.randrange(32), 31),
                        self._reset_vary(f"wr{index}.data", self.rng.getrandbits(32), MASK32),
                        self._reset_vary(f"wr{index}.stg", self.rng.randrange(16), 15)))
            if agwr is None:
                agwr = []
                for index in range(3):
                    agwr.append(pack_agwr({
                        name: self._reset_vary(f"agwr{index}.{name}", self.rng.getrandbits(width),
                                               (1 << width) - 1)
                        for name, width in (("p_we", 1), ("sp_we", 1), ("dc_we", 1),
                                            ("dch_we", 1), ("p_idx", 3), ("m_idx", 3),
                                            ("ptr", 20), ("dc", 20), ("dch", 20))}))
            self.seq = 0
        else:
            current = self.seq if issue and seq is None else (
                self.rng.randrange(16) if seq is None else seq & 15)
            pipe = pack_pipe(step, issue, current)
            if issue:
                self.seq = (current + 1) & 15
            rd = rd_random(self.rng) if rd is None else rd
            if agrd is None:
                agrd = sum((self.rng.randrange(64) << (6 * i)) for i in range(3))
            wr = [empty_wr(self.rng) for _ in range(10)] if wr is None else wr
            agwr = [empty_agwr(self.rng) for _ in range(3)] if agwr is None else agwr
            if validate:
                validate_writes(wr)
        item = {"rst_n": int(rst_n), "pipe_i": pipe, "rd_i": rd,
                "agrd_i": agrd, "wr_i": sum(int(w) << (46 * i)
                                              for i, w in enumerate(wr)),
                "agwr_i": sum(int(w) << (70 * i)
                               for i, w in enumerate(agwr))}
        self.beats.append(item)
        self.model.step(item)

    def check_declared(self, wr, agwr, reads):
        """Check a declared write is distinct, defined, and read before overwrite."""
        items = []
        for value in wr:
            write = unpack_wr(value)
            target = target_of(write)
            if write["we"] and target is not None:
                items.append((target, write["stg"], write["data"]))
        for value in agwr:
            write = unpack_agwr(value)
            for enabled, target, data in (
                    (write["p_we"], ("p", write["p_idx"]), write["ptr"]),
                    (write["sp_we"], ("sp", 0), write["ptr"]),
                    (write["dc_we"], ("dc", write["m_idx"]), write["dc"]),
                    (write["dch_we"], ("dc", (write["m_idx"] + 4) & 7),
                     write["dch"])):
                if enabled:
                    items.append((target, 1, data))
        for left, right in ((items[i], items[j]) for i in range(len(items))
                            for j in range(i)):
            if left[:2] == right[:2]:
                raise ValueError("declared write has same-level same-register tie")
        read_targets = set()
        for kind, index in reads:
            if kind in SPECIAL:
                read_targets.add((kind, 0))
            else:
                read_targets.add((kind, index))
        for target, _, data in items:
            old, known = self.model._read(target)
            width = {"r": 32, "p": 20, "m": 20, "dn": 20, "dj": 20,
                     "dc": 20, "s": 6, "sp": 20, "lr": 20, "dp": 20}[target[0]]
            if known and old == (data & ((1 << width) - 1)):
                raise ValueError(f"declared write does not change {target}")
            if target not in read_targets:
                raise ValueError(f"declared write is not read: {target}")

    def reset(self):
        self.add(rst_n=0)

    def issue(self, kind="r", index=0):
        self.add(rd=rd_for(kind, index), agrd=sum(pack_agrd(index & 7, index & 7)
                                                  << (6 * i) for i in range(3)),
                 issue=True)

    def write(self, port, kind, index, data, stage=None):
        if kind in SPECIAL:
            cls, index = SPECIAL[kind]
        else:
            cls = CLASSES[kind]
        data = write_value(kind, data)
        old, known = self.model._read((kind, 0) if kind in SPECIAL else (kind, index))
        if known and data == old:
            data ^= 1
        stage = PORT_STAGES[port][0] if stage is None else stage
        wr = [empty_wr(self.rng) for _ in range(10)]
        wr[port] = pack_wr(True, cls, index, data, stage)
        self.add(wr=wr, agwr=[empty_agwr(self.rng) for _ in range(3)])

    def agu_write(self, index, p=None, sp=None, dc=None, dch=None, m_idx=0):
        if p is not None:
            p = (p & MASK20) | (1 << 19)
        if sp is not None:
            sp = (sp & MASK20) | (1 << 19)
        if dc is not None:
            dc = (dc & MASK20) | (1 << 19)
        if dch is not None:
            dch = (dch & MASK20) | (1 << 19)
        agwr = []
        for _ in range(3):
            agwr.append(empty_agwr(self.rng))
        agwr[0] = pack_agwr({"p_we": p is not None, "sp_we": sp is not None,
                             "dc_we": dc is not None, "dch_we": dch is not None,
                             "p_idx": index & 7, "m_idx": m_idx & 7,
                             "ptr": p if p is not None else (sp or 0),
                             "dc": dc or 0, "dch": dch or 0})
        self.add(agwr=agwr)


def _write_and_read(t, port, kind, index, value, stage=None, narrow_top=True):
    if kind in SPECIAL:
        cls, write_index = SPECIAL[kind]
    else:
        cls, write_index = CLASSES[kind], index
    width = WIDTHS[kind]
    value = write_value(kind, value) if narrow_top else value & ((1 << width) - 1)
    old, known = t.model._read((kind, 0) if kind in SPECIAL else (kind, index))
    if known and value == old:
        value ^= 1
    write_stage = PORT_STAGES[port][0] if stage is None else stage
    wr = [empty_wr(t.rng) for _ in range(10)]
    wr[port] = pack_wr(True, cls, write_index, value, write_stage)
    t.check_declared(wr, [empty_agwr(t.rng) for _ in range(3)],
                     [(kind, index)])
    t.add(wr=wr, agwr=[empty_agwr(t.rng) for _ in range(3)])
    t.issue(kind, index)
    t.add()


def _out_of_range_probe(t, port, kind, index, serial):
    """Write an invalid index, then read the legal low-bit alias back."""
    legal_index = invalid_probe_kind(kind, index)
    seed = write_value(kind, 0x61000000 | (serial << 4) | legal_index)
    _write_and_read(t, 7, kind, legal_index, seed)
    cls, invalid_index = invalid_destination(kind, index)
    data = write_value(kind, 0x62000000 | (serial << 4) | legal_index)
    wr = [empty_wr(t.rng) for _ in range(10)]
    wr[port] = pack_wr(True, cls, invalid_index, data,
                       PORT_STAGES[port][0])
    t.add(wr=wr)
    t.issue(kind, legal_index)
    t.add()


def _out_of_range_non_cross_probe(t, kind, index, serial):
    """Pair one invalid destination with a different valid local write."""
    legal_index = invalid_probe_kind(kind, index)
    cls, invalid_index = invalid_destination(kind, index)
    wr = [empty_wr(t.rng) for _ in range(10)]
    wr[7] = pack_wr(True, cls, invalid_index,
                    write_value(kind, 0x66000000 | (serial << 4) | legal_index), 1)
    wr[0] = pack_wr(True, CLASSES["r"], (serial + 17) & 31,
                    0x67000000 | serial, 1)
    t.add(wr=wr)
    t.issue("r", (serial + 17) & 31)
    t.add()


def _external_probe(t, port, name, serial):
    """Write a named non-local special destination and read a local witness."""
    cls, index = EXTERNAL_SPECIAL[name]
    wr = [empty_wr(t.rng) for _ in range(10)]
    wr[port] = pack_wr(True, cls, index, 0x63000000 | (serial << 4) | port,
                       PORT_STAGES[port][0])
    t.add(wr=wr)
    t.issue("r", (serial + port) & 31)
    t.add()


def _special_agu_pair(t, port, value, agu_index):
    """Put a scalar sp write and an AGU sp write on the same advancing beat."""
    wr = [empty_wr(t.rng) for _ in range(10)]
    # p7 permits stage 2, which makes the AGU stage-1 winner defined.
    wr[port] = pack_wr(True, SPECIAL["sp"][0], SPECIAL["sp"][1],
                       write_value("sp", value),
                       2 if port == 7 else PORT_STAGES[port][0])
    agwr = [empty_agwr(t.rng) for _ in range(3)]
    agwr[agu_index] = pack_agwr({
        "p_we": False, "sp_we": True, "dc_we": False, "dch_we": False,
        "p_idx": agu_index, "m_idx": agu_index,
        "ptr": write_value("sp", value ^ 0x001234), "dc": 0, "dch": 0})
    t.add(wr=wr, agwr=agwr)
    t.issue("sp", 0)
    t.add()


def _lr_jl_pair(t, port, serial):
    """Pair an lr write with the L/JL write port and read lr afterwards."""
    if port == 9:
        port = 0
    wr = [empty_wr(t.rng) for _ in range(10)]
    wr[port] = pack_wr(True, SPECIAL["lr"][0], SPECIAL["lr"][1],
                       write_value("lr", 0x64000000 | serial),
                       PORT_STAGES[port][0])
    wr[9] = pack_wr(True, SPECIAL["lr"][0], SPECIAL["lr"][1],
                    write_value("lr", 0x65000000 | serial), 4)
    t.add(wr=wr)
    t.issue("lr", 0)
    t.add()


def directed():
    t = Builder(0x5CA1)
    t.reset()
    value = 0x10203040
    registers = [("r", i) for i in range(32)] + [(kind, i)
                 for kind in ("p", "m", "dn", "dj", "dc") for i in range(8)] + \
                [("s", i) for i in range(4)] + [("sp", 0), ("lr", 0), ("dp", 0)]
    # All ports write several distinct register classes and each write is read back.
    for port in range(10):
        for kind, index in registers[port::10]:
            width = WIDTHS[kind]
            _write_and_read(t, port, kind, index, value & ((1 << width) - 1) |
                            (1 << 31))
            value = (value + 0x13579B) & MASK32
    # Every write port writes every local register class at least once.
    class_representatives = (("r", 6), ("p", 2), ("m", 2), ("dn", 2),
                             ("dj", 2), ("dc", 2), ("s", 2), ("sp", 0))
    for port in range(10):
        for offset, (kind, index) in enumerate(class_representatives):
            width = WIDTHS[kind]
            data = ((port + 1) * 0x12345 + offset + 1) & ((1 << width) - 1)
            _write_and_read(t, port, kind, index,
                            data | (1 << 31))

    _write_and_read(t, 7, "s", 3, 0x80000001)
    for port, low in ((1, 0x12), (6, 0x1A), (8, 0x22), (9, 0x2A)):
        _write_and_read(t, port, "s", 3, 0x80000000 | low)

    # Each port writes each of the ten local register kinds.
    all_kinds = (("r", 9), ("p", 3), ("m", 3), ("dn", 3), ("dj", 3),
                 ("dc", 3), ("s", 1), ("dp", 0), ("lr", 0), ("sp", 0))
    for port in range(10):
        for offset, (kind, index) in enumerate(all_kinds):
            width = WIDTHS[kind]
            data = ((port + 2) * 0x1357 + offset + 3) & ((1 << width) - 1)
            _write_and_read(t, port, kind, index,
                            data | (1 << 31))

    # Dedicated register ports are exercised by name, including frequent
    # same-cycle scalar/AGU sp and scalar/JL lr writes.
    for port in range(10):
        for offset, name in enumerate(("dp", "lr", "sp")):
            _write_and_read(t, port, name, 0, 0x2E000000 | (port << 8) | offset)
    for agu_index in range(3):
        _special_agu_pair(t, 7, 0x2E100000 | agu_index, agu_index)
    for port in range(9):
        _lr_jl_pair(t, port, port)

    # Every named non-local special destination is written through every
    # scalar port, then a local register is read as an unchanged-state witness.
    serial = 0
    for port in range(10):
        for name in EXTERNAL_SPECIAL:
            _external_probe(t, port, name, serial)
            serial += 1

    # Exercise every out-of-range s index and every out-of-range index in the
    # five eight-entry narrow classes.  Each probe uses the legal low-bit
    # alias as a nonzero readback witness.
    serial = 0
    for index in range(4, 32):
        _out_of_range_probe(t, serial % 10, "s", index, serial)
        serial += 1
    for kind in ("p", "m", "dn", "dj", "dc"):
        for index in range(8, 32):
            _out_of_range_probe(t, serial % 10, kind, index, serial)
            serial += 1
    for serial, (kind, index) in enumerate(
            (("s", 4), ("p", 8), ("m", 9), ("dn", 10), ("dj", 11), ("dc", 12))):
        _out_of_range_non_cross_probe(t, kind, index, serial)

    # Every port also carries a valid write aimed outside this register file.
    # These writes must neither change local state nor enter cross arbitration.
    external = ((8, 0), (9, 0), (10, 0), (11, 0), (12, 0), (13, 0),
                (14, 0), (15, 0), (7, 0), (7, 6))
    for port, (cls, index) in enumerate(external):
        wr = [empty_wr(t.rng) for _ in range(10)]
        wr[port] = pack_wr(True, cls, index, 0x2F000000 | port,
                           PORT_STAGES[port][0])
        t.add(wr=wr)
    for kind, index in registers:
        t.issue(kind, index)
        t.add()
    for stage in range(1, 8):
        _write_and_read(t, 7, "r", 8 + stage, 0x5B000000 | stage)
    _write_and_read(t, 8, "r", 18, 0x5C000002)
    _write_and_read(t, 8, "r", 19, 0x5C000003, stage=2)
    for port in range(10):
        if port == 7:
            continue
        wr = [empty_wr(t.rng) for _ in range(10)]
        wr[port] = pack_wr(True, 8, port & 3, 0x5D000000 | port,
                           PORT_STAGES[port][0])
        t.add(wr=wr)
        t.issue("r", 30)
        t.add()

    # Ensure every register is written and read with a distinct value.
    for n, (kind, index) in enumerate(registers):
        data = ((n + 1) * 0x10203) & MASK32
        _write_and_read(t, 7, kind, index, data | 0x80000000)
    # Read all address forms at once, including unsupported classes.
    for index in range(32):
        t.issue("r", index)
        t.add()
    for cls, index in ((7, 0), (7, 6), (7, 8), (7, 10), (8, 0), (9, 0),
                       (10, 0), (11, 0), (12, 0), (13, 0), (14, 0), (15, 0),
                       (7, 1), (7, 3), (7, 13), (7, 31), (6, 4),
                       (1, 8), (2, 8), (3, 8), (4, 8), (5, 8)):
        t.add(rd=pack_rd({"a": 0, "b": 0, "mv": (cls, index),
                          "st": (cls, index), "bp": 0, "cm": 0, "sb": 0,
                          "vc": 0, "vp": 0, "s1": 0, "s7": 0}), issue=True)
        t.add()
    # E7 sb observes writes at E1, E3, E5, and E6.
    t.reset()
    for index in range(7):
        t.write(7, "r", index, 0x20500000 | index, stage=1)
    for stage in range(1, 8):
        rd = {"a": 0, "b": 1, "mv": (0, 0), "st": (0, 0), "bp": 0,
              "cm": 0, "sb": stage - 1, "vc": 0, "vp": 0, "s1": 0,
              "s7": (stage - 1) & 3}
        wr = [empty_wr(t.rng) for _ in range(10)]
        if stage in (1, 3, 5, 6):
            wr[7] = pack_wr(True, 0, stage - 1,
                           0x20700000 | stage, stage)
        t.add(rd=pack_rd(rd), wr=wr, issue=True)
    t.add()

    # The first package is kept in flight while its sb register is changed
    # exactly at E3.  The other six packages use different sb addresses.
    t.reset()
    for cycle in range(7):
        rd = {"a": 0, "b": 1, "mv": (0, 0), "st": (0, 0), "bp": 0,
              "cm": 0, "sb": 24 + cycle, "vc": 0, "vp": 0,
              "s1": 0, "s7": cycle & 3}
        wr = [empty_wr(t.rng) for _ in range(10)]
        if cycle == 3:
            wr[7] = pack_wr(True, 0, 24, 0x2F410003, 3)
        t.add(rd=pack_rd(rd), wr=wr, issue=True)
    t.add()

    # Repeat the timing probe with the write at E6.  This is separate from
    # the E3 case so a missing intermediate write cannot satisfy both cases.
    t.reset()
    for cycle in range(7):
        rd = {"a": 0, "b": 1, "mv": (0, 0), "st": (0, 0), "bp": 0,
              "cm": 0, "sb": 8 + cycle, "vc": 0, "vp": 0,
              "s1": 0, "s7": (cycle + 1) & 3}
        wr = [empty_wr(t.rng) for _ in range(10)]
        if cycle == 6:
            wr[7] = pack_wr(True, 0, 8, 0x2F420006, 6)
        t.add(rd=pack_rd(rd), wr=wr, issue=True)
    t.add()

    # E7 s7 observes distinct package addresses and writes from E1 through E7.
    t.reset()
    for index in range(7):
        t.write(7, "r", index, 0x20500000 | index, stage=1)
    for index in range(4):
        t.write(7, "s", index, 0x20600000 | index, stage=1)
    for stage in range(1, 8):
        rd = {"a": 0, "b": 1, "mv": (6, 0), "st": (6, 0), "bp": 0,
              "cm": 0, "sb": stage - 1, "vc": 0, "vp": 0, "s1": 0,
              "s7": (stage - 1) & 3}
        wr = [empty_wr(t.rng) for _ in range(10)]
        wr[7] = pack_wr(True, 6, 0, write_value("s", 0x21000000 + stage), stage)
        t.add(rd=pack_rd(rd), wr=wr, issue=True)
    t.add()
    # Extension and pair reads for every narrow class, both top-bit values.
    for kind in ("p", "m", "dn", "dj", "dc", "s", "sp", "lr", "dp"):
        count = 4 if kind == "s" else 8 if kind in ("p", "m", "dn", "dj", "dc") else 1
        for index in range(count):
            width = WIDTHS[kind]
            for bit in (0, width - 1):
                low = index + 1
                if bit == 0:
                    data = low & ((1 << (width - 1)) - 1)
                else:
                    data = (1 << bit) | low
                _write_and_read(t, 7, kind, index, data | 0x80000000,
                                narrow_top=(bit != 0))
    # AGU write combinations and same-register reads.
    for mask in range(16):
        fields = {"p_we": mask & 1 != 0, "sp_we": mask & 2 != 0,
                  "dc_we": mask & 4 != 0, "dch_we": mask & 8 != 0,
                  "p_idx": mask & 7, "m_idx": mask & 7, "ptr": 0x90000 + mask,
                  "dc": 0xA0000 + mask, "dch": 0xB0000 + mask}
        t.add(agwr=[pack_agwr(fields), empty_agwr(t.rng), empty_agwr(t.rng)])
    for m in range(8):
        t.add(agrd=sum(pack_agrd(m, m) << (6 * i) for i in range(3)), issue=True)
        t.add()
    # Group arbitration.  Every losing destination is read after the update.
    def group_write(assignments, reads):
        wr = [empty_wr(t.rng) for _ in range(10)]
        for port, cls, index, data, stage in assignments:
            reg = reg_name(cls, index)
            if reg is not None:
                data = write_value(reg[0], data)
            wr[port] = pack_wr(True, cls, index, data, stage)
        t.add(wr=wr)
        for kind, index in reads:
            t.issue(kind, index)
            t.add()

    group_write(((0, 0, 1, 0x40000001, 1),
                 (1, 0, 2, 0x40000002, 1),
                 (2, 0, 3, 0x40000003, 2)),
                (("r", 1), ("r", 2), ("r", 3)))
    # divs contributes two E1 writes while mul is the older E2 contender.
    group_write(((0, 0, 30, 0x40010001, 1),
                 (1, 0, 31, 0x40010002, 1),
                 (2, 0, 31, 0x40010003, 2)),
                (("r", 30), ("r", 31)))
    group_write(((0, 0, 4, 0x40100000, 1), (2, 0, 4, 0x40100001, 2)),
                (("r", 4),))
    t.write(0, "r", 4, 0x40100002)
    t.issue("r", 4)
    t.add()
    group_write(((0, 0, 4, 0x40110000, 1), (2, 0, 4, 0x40110003, 2)),
                (("r", 4),))
    group_write(((0, 2, 5, 0x40120000, 1), (1, 3, 1, 0x40120001, 1)),
                (("m", 5), ("dn", 1)))
    group_write(((3, 0, 5, 0x40200000, 1), (4, 0, 5, 0x40200001, 7)),
                (("r", 5),))
    group_write(((3, 0, 15, 0x40210000, 1),
                 (4, 0, 16, 0x40210001, 7),
                 (5, 0, 17, 0x40210002, 7)),
                (("r", 15), ("r", 16), ("r", 17)))
    group_write(((7, 0, 6, 0x40300000, 7), (8, 0, 6, 0x40300001, 2)),
                (("r", 6),))
    group_write(((7, 0, 13, 0x40310000, 1), (8, 0, 13, 0x40310001, 2)),
                (("r", 13),))
    group_write(((7, 8, 0, 0x40400000, 1), (8, 0, 7, 0x40400001, 2)),
                (("r", 7),))
    group_write(((0, 0, 8, 0x40500000, 1), (1, 0, 9, 0x40500001, 1),
                 (2, 0, 10, 0x40500002, 2)),
                (("r", 8), ("r", 9), ("r", 10)))
    group_write(((7, 0, 11, 0x40600000, 1), (8, 0, 12, 0x40600001, 1)),
                (("r", 11), ("r", 12)))
    group_write(((0, 2, 0, 0x40700000, 1), (2, 2, 0, 0x40700003, 2)),
                (("m", 0), ("r", 13)))
    group_write(((3, 2, 1, 0x40800000, 1), (4, 2, 1, 0x40800001, 7)),
                (("m", 1),))
    group_write(((3, 2, 2, 0x40810000, 1), (4, 0, 20, 0x40810001, 7)),
                (("m", 2), ("r", 20)))
    group_write(((0, 0, 18, 0x40900000, 1), (7, 0, 18, 0x40900001, 2)),
                (("r", 18),))
    group_write(((0, 0, 19, 0x40A00000, 1), (9, 0, 19, 0x40A00001, 4)),
                (("r", 19),))
    group_write(((0, 2, 4, 0x40B00000, 1), (2, 2, 4, 0x40B00001, 2)),
                (("m", 4),))

    # All ten pairings between the five producer groups write p0.
    cross_cases = (
        ((0, 1, 7), (4, 7, 7)),
        ((0, 1, 1), (7, 1, 2)),
        ((0, 1, 1), (9, 4, 1)),
        ((2, 2, 1), (10, 1, 1)),
        ((4, 7, 1), (7, 1, 2)),
        ((3, 1, 1), (9, 4, 1)),
        ((4, 7, 1), (10, 1, 1)),
        ((7, 2, 1), (9, 4, 1)),
        ((8, 2, 1), (10, 1, 1)),
        ((9, 4, 1), (10, 1, 1)),
    )
    for left, right in cross_cases:
        wr = [empty_wr(t.rng) for _ in range(10)]
        for port, stage, index in (left, right):
            if port == 10:
                continue
            wr[port] = pack_wr(True, 1, 0,
                               write_value("p", 0x42000000 | (port << 8) | index),
                               stage)
        agwr = [empty_agwr(t.rng) for _ in range(3)]
        if left[0] == 10 or right[0] == 10:
            agwr[0] = pack_agwr({"p_we": True, "sp_we": False,
                                 "dc_we": False, "dch_we": False,
                                 "p_idx": 0, "m_idx": 0,
                                 "ptr": 0x42100000 | left[0] << 8 | right[0],
                                 "dc": 0, "dch": 0})
        t.add(wr=wr, agwr=agwr)
        t.issue("p", 0)
        t.add()
    # mova and load write the same dj, and two non-r X/A writes tie in cross.
    group_write(((3, 4, 2, 0x43000001, 1), (4, 4, 2, 0x43000002, 7)),
                (("dj", 2),))
    group_write(((0, 2, 3, 0x43100001, 1), (3, 2, 3, 0x43100002, 1)), ())
    # The X loser must not participate in cross arbitration.
    group_write(((0, 0, 1, 0x43200001, 1), (2, 0, 1, 0x43200002, 2),
                 (4, 0, 2, 0x43200003, 7)), (("r", 1), ("r", 2)))

    # AGU write combinations, three simultaneous AGUs, and every dc index.
    for mask in (1, 2, 8, 5):
        fields = {"p_we": bool(mask & 1), "sp_we": bool(mask & 2),
                  "dc_we": bool(mask & 4), "dch_we": bool(mask & 8),
                  "p_idx": mask & 7, "m_idx": mask & 3,
                  "ptr": 0x44000000 | mask, "dc": 0x44100000 | mask,
                  "dch": 0x44200000 | mask}
        t.add(agwr=[pack_agwr(fields), empty_agwr(t.rng), empty_agwr(t.rng)])
    agwrs = []
    for index in range(3):
        agwrs.append(pack_agwr({"p_we": True, "sp_we": False,
                                "dc_we": False, "dch_we": False,
                                "p_idx": index, "m_idx": 0,
                                "ptr": 0x80000 | index, "dc": 0,
                                "dch": 0}))
    t.add(agwr=agwrs)
    for index in range(3):
        t.issue("p", index)
        t.add()
    for index in range(4):
        t.agu_write(index, dc=0x46000000 | index, m_idx=index)
        t.agu_write(index, dch=0x47000000 | index, m_idx=index)
        t.issue("dc", index)
        t.add()

    # One-cycle stall with a changing write value and a conflicting pair.
    t.reset()
    t.write(7, "r", 20, 0x50000000, stage=1)
    t.issue("r", 20)
    t.add()
    wr = [empty_wr(t.rng) for _ in range(10)]
    wr[0] = pack_wr(True, 0, 21, 0x51000000, 1)
    wr[2] = pack_wr(True, 0, 21, 0x51000001, 2)
    t.add(step=False, wr=wr)
    wr = [empty_wr(t.rng) for _ in range(10)]
    wr[0] = pack_wr(True, 0, 22, 0x51000002, 1)
    wr[2] = pack_wr(True, 0, 22, 0x51000003, 2)
    t.add(step=False, wr=wr)
    t.add()

    # STALL.1: one and only one non-progress beat holds the old operand while
    # a write-back-level write is waiting to update the register.
    t.reset()
    t.write(7, "r", 20, 0x51100000, stage=1)
    t.issue("r", 20)
    wr = [empty_wr(t.rng) for _ in range(10)]
    wr[7] = pack_wr(True, 0, 20, 0x51100001, 7)
    t.add(step=False, rd=rd_for("r", 20), wr=wr)
    t.add(wr=wr)
    t.issue("r", 20)
    t.add()

    # Same-cycle independent write combinations for every pair of write ports.
    pair_number = 0
    for left in range(10):
        for right in range(left + 1, 10):
            first = (pair_number * 2) & 7
            second = (first + 1) & 7
            wr = [empty_wr(t.rng) for _ in range(10)]
            left_kind = "p" if left < 7 else "r"
            right_kind = "p" if right < 7 else "r"
            left_stage = PORT_STAGES[left][0]
            right_stage = PORT_STAGES[right][0]
            if left in (7, 8) and right in (7, 8):
                left_stage = right_stage = 1
            wr[left] = pack_wr(True, CLASSES[left_kind], first,
                               write_value(left_kind, 0x48000000 | pair_number),
                               left_stage)
            wr[right] = pack_wr(True, CLASSES[right_kind], second,
                                write_value(right_kind, 0x48100000 | pair_number),
                                right_stage)
            t.add(wr=wr)
            t.issue(left_kind, first)
            t.add()
            t.issue(right_kind, second)
            t.add()
            pair_number += 1

    # Each scalar write port is combined once with each of the three AGU ports.
    _write_and_read(t, 7, "dc", 0, 0x80012345)
    for port in range(10):
        for agu_index in range(3):
            wr = [empty_wr(t.rng) for _ in range(10)]
            kind = "p" if port < 7 else "r"
            wr[port] = pack_wr(True, CLASSES[kind], port & 7,
                               write_value(kind, 0x49000000 | (port << 4) | agu_index),
                               PORT_STAGES[port][0])
            agwr = [empty_agwr(t.rng) for _ in range(3)]
            agwr[agu_index] = pack_agwr({
                "p_we": False, "sp_we": False, "dc_we": True,
                "dch_we": False, "p_idx": 0, "m_idx": (port + agu_index) & 7,
                "ptr": 0, "dc": 0x80000 | ((port << 4) | agu_index),
                "dch": 0})
            t.add(wr=wr, agwr=agwr)
            t.issue(kind, port & 7)
            t.add()
            t.issue("dc", (port + agu_index) & 7)
            t.add()

    # Every write port carries all invalid levels and classes while disabled.
    for port in range(10):
        for stage in range(16):
            wr = [empty_wr(t.rng) for _ in range(10)]
            wr[port] = pack_wr(False, stage, t.rng.randrange(32),
                               t.rng.getrandbits(32), stage)
            t.add(wr=wr)

    # A disabled port is paired with an enabled port in the same producer
    # group.  Its arbitrary stage is deliberately older so a faulty
    # implementation that forgets `we` would alter the winner.
    disabled_pairs = ((0, 2, 1), (1, 2, 1), (2, 0, 0),
                      (3, 4, 6), (4, 6, 6), (5, 6, 6), (6, 4, 6),
                      (7, 8, 0), (8, 7, 0), (9, 7, 0))
    for disabled, enabled, disabled_stage in disabled_pairs:
        wr = [empty_wr(t.rng) for _ in range(10)]
        wr[disabled] = pack_wr(False, t.rng.randrange(16),
                               t.rng.randrange(32), t.rng.getrandbits(32),
                               disabled_stage)
        enabled_kind = "r" if enabled < 3 else "p"
        enabled_index = (disabled + enabled) & 7
        wr[enabled] = pack_wr(True, CLASSES[enabled_kind], enabled_index,
                              0x2F100000 | disabled, PORT_STAGES[enabled][0])
        t.add(wr=wr)
    for kind, index in registers:
        t.issue(kind, index)
        t.add()

    # During a long stall all three AGU write bundles keep changing, including
    # fields whose enable is zero.  No state update occurs on these beats.
    for agu_index in range(3):
        for mask in range(16):
            fields = {"p_we": bool(mask & 1), "sp_we": bool(mask & 2),
                      "dc_we": bool(mask & 4), "dch_we": bool(mask & 8),
                      "p_idx": (mask + agu_index) & 7,
                      "m_idx": (mask + 2 * agu_index) & 7,
                      "ptr": 0x80000 | ((agu_index << 4) | mask),
                      "dc": 0x80000 | ((agu_index << 5) | mask),
                      "dch": 0x80000 | ((agu_index << 6) | mask)}
            agwr = [empty_agwr(t.rng) for _ in range(3)]
            agwr[agu_index] = pack_agwr(fields)
            t.add(step=False, agwr=agwr)

    # E7 observes values written after E1, and excludes a write sampled on
    # the E7 edge itself.  Both r and s are exercised with separate A ports.
    t.reset()
    e7_rd = {"a": 0, "b": 1, "mv": (0, 0), "st": (0, 0), "bp": 0,
             "cm": 0, "sb": 0, "vc": 0, "vp": 0, "s1": 0, "s7": 0}
    t.add(rd=pack_rd(e7_rd), issue=True)
    for offset in range(1, 7):
        wr = [empty_wr(t.rng) for _ in range(10)]
        if offset == 1:
            wr[4] = pack_wr(True, 0, 0, 0x2F200000 | offset, 7)
            wr[5] = pack_wr(True, 6, 0,
                           write_value("s", 0x2F300000 | offset), 7)
        t.add(wr=wr)
    wr = [empty_wr(t.rng) for _ in range(10)]
    wr[4] = pack_wr(True, 0, 0, 0x2F200007, 7)
    wr[5] = pack_wr(True, 6, 0, write_value("s", 0x2F300007), 7)
    t.add(wr=wr)
    t.add()
    # Reset with active writes after all state has been made nonzero.
    t.reset()
    for n, (kind, index) in enumerate(registers):
        t.write(7, kind, index, 0x70000000 + n)
    t.add(rst_n=0)
    for kind, index in registers:
        t.issue(kind, index)
        t.add()
    return t.beats


def _legal_random(rng, seq, recent):
    step = rng.random() > 0.22
    issue = step and rng.random() < 0.55
    pipe = pack_pipe(step, issue, seq if issue else rng.randrange(16))
    wr = []
    for port, stages in enumerate(PORT_STAGES):
        we = rng.random() < 0.45
        if we:
            choice = rng.random()
            if choice < 0.28:
                invalid_kind = rng.choice(("s", "p", "m", "dn", "dj", "dc"))
                cls, idx = invalid_destination(
                    invalid_kind,
                    rng.randrange(4, 32) if invalid_kind == "s" else rng.randrange(8, 32))
            elif choice < 0.58:
                name = rng.choice(SPECIAL_OR_EXTERNAL)
                cls, idx = (SPECIAL | EXTERNAL_SPECIAL)[name]
            elif choice < 0.72:
                cls = rng.choice((8, 9, 10, 11, 12, 13, 14, 15))
                idx = rng.randrange(32)
            else:
                cls = rng.randrange(8)
                idx = rng.randrange(32 if cls == 0 else 8 if cls < 6 else 4)
            stage = rng.choice(stages)
            data = rng.getrandbits(32) | (1 << rng.randrange(28, 32))
            reg = reg_name(cls, idx)
            if reg is not None:
                data = write_value(reg[0], data)
        else:
            cls, idx, stage = (rng.randrange(16), rng.randrange(32),
                               rng.randrange(16))
            data = rng.getrandbits(32)
        wr.append(pack_wr(we, cls, idx, data, stage))
    # Force a visible lr/JL competition on advancing beats.  Port 9 is the L
    # (JL) write port, while the other scalar port supplies the companion lr.
    if step and rng.random() < 0.23:
        partner = rng.randrange(9)
        wr[partner] = pack_wr(True, SPECIAL["lr"][0], SPECIAL["lr"][1],
                              write_value("lr", rng.getrandbits(32)),
                              PORT_STAGES[partner][0])
        wr[9] = pack_wr(True, SPECIAL["lr"][0], SPECIAL["lr"][1],
                        write_value("lr", rng.getrandbits(32)), 4)

    agwr_fields = []
    for _ in range(3):
        agwr_fields.append({
            "p_we": rng.random() < 0.2, "sp_we": rng.random() < 0.2,
            "dc_we": rng.random() < 0.2, "dch_we": rng.random() < 0.2,
            "p_idx": rng.randrange(8), "m_idx": rng.randrange(8),
            "ptr": rng.getrandbits(20), "dc": rng.getrandbits(20),
            "dch": rng.getrandbits(20)})
    # Keep scalar sp and an AGU sp write together often enough to exercise the
    # dedicated cross-port path in random traffic as well as directed traffic.
    if step and rng.random() < 0.24:
        port = rng.randrange(10)
        agu = rng.randrange(3)
        wr[port] = pack_wr(True, SPECIAL["sp"][0], SPECIAL["sp"][1],
                           write_value("sp", rng.getrandbits(32)),
                           2 if port == 7 else PORT_STAGES[port][0])
        agwr_fields[agu]["sp_we"] = True
        agwr_fields[agu]["ptr"] = rng.getrandbits(20)
    agwr = [pack_agwr(fields) for fields in agwr_fields]
    if issue:
        seq = (seq + 1) & 15
    validate_writes(wr)
    for write in wr:
        decoded = unpack_wr(write)
        target = target_of(decoded)
        if decoded["we"] and target is not None:
            recent.append(target)
    for write in agwr:
        decoded = unpack_agwr(write)
        if decoded["p_we"]:
            recent.append(("p", decoded["p_idx"]))
        if decoded["sp_we"]:
            recent.append(("sp", 0))
        if decoded["dc_we"]:
            recent.append(("dc", decoded["m_idx"]))
        if decoded["dch_we"]:
            recent.append(("dc", (decoded["m_idx"] + 4) & 7))
    del recent[:-64]
    return {"rst_n": 1, "pipe_i": pipe, "rd_i": rd_biased(rng, recent),
            "agrd_i": sum(rng.randrange(64) << (6 * i) for i in range(3)),
            "wr_i": sum(w << (46 * i) for i, w in enumerate(wr)),
            "agwr_i": sum(w << (70 * i) for i, w in enumerate(agwr))}, seq


def random_trace(seed, cycles=5200):
    rng = random.Random(seed)
    t = Builder(seed ^ 0xA51C)
    t.reset()
    seq = 0
    recent = []
    for _ in range(cycles - 1):
        if rng.random() < 0.012:
            t.reset()
            seq = 0
            recent.clear()
            continue
        item, seq = _legal_random(rng, seq, recent)
        t.beats.append(item)
    return t.beats


def illegal():
    groups = []
    for kind in range(3):
        t = Builder(0x7100 + kind)
        t.reset()
        if kind == 0:
            t.add(issue=True)
            t.add(step=False, issue=True, seq=t.seq)
        elif kind == 1:
            t.add(issue=True, seq=7)
        else:
            wr = [empty_wr(t.rng) for _ in range(10)]
            wr[0] = pack_wr(True, 0, 0, 1, 3)
            t.add(wr=wr, validate=False)
        for _ in range(7):
            t.add()
        t.reset()
        t.write(0, "r", 0, 0x12345678)
        t.issue("r", 0)
        t.add()
        groups.append(t.beats)
    return groups
