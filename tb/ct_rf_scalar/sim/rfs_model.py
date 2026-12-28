"""Cycle reference model for the scalar register file."""

MASK20 = (1 << 20) - 1
MASK32 = (1 << 32) - 1
CLASSES = ("r", "p", "m", "dn", "dj", "dc", "s")
WIDTHS = {"r": 32, "p": 20, "m": 20, "dn": 20, "dj": 20,
          "dc": 20, "s": 6, "sp": 20, "lr": 20, "dp": 20}
SPECIAL = {0: None, 2: ("dp", 0), 4: ("lr", 0), 6: None,
           8: None, 10: None, 12: ("sp", 0)}


def pack_pipe(step, issue, seq):
    return (int(step) << 5) | (int(issue) << 4) | (seq & 15)


def pack_rd(fields):
    value = 0
    value |= (fields["a"] & 31) << 48
    value |= (fields["b"] & 31) << 43
    value |= (fields["mv"][0] & 15) << 39
    value |= (fields["mv"][1] & 31) << 34
    value |= (fields["st"][0] & 15) << 30
    value |= (fields["st"][1] & 31) << 25
    value |= (fields["bp"] & 7) << 22
    value |= (fields["cm"] & 7) << 19
    value |= (fields["sb"] & 31) << 14
    value |= (fields["vc"] & 31) << 9
    value |= (fields["vp"] & 31) << 4
    value |= (fields["s1"] & 3) << 2
    value |= fields["s7"] & 3
    return value


def unpack_rd(value):
    value = int(value)
    return {"a": value >> 48 & 31, "b": value >> 43 & 31,
            "mv": (value >> 39 & 15, value >> 34 & 31),
            "st": (value >> 30 & 15, value >> 25 & 31),
            "bp": value >> 22 & 7, "cm": value >> 19 & 7,
            "sb": value >> 14 & 31, "vc": value >> 9 & 31,
            "vp": value >> 4 & 31, "s1": value >> 2 & 3,
            "s7": value & 3}


def pack_agrd(p, m):
    return (p & 7) << 3 | (m & 7)


def unpack_agrd(value):
    return int(value) >> 3 & 7, int(value) & 7


def pack_wr(we=0, cls=0, idx=0, data=0, stg=0):
    return ((int(we) << 45) | ((cls & 15) << 41) | ((idx & 31) << 36) |
            ((data & MASK32) << 4) | (stg & 15))


def unpack_wr(value):
    value = int(value)
    return {"we": value >> 45 & 1, "cls": value >> 41 & 15,
            "idx": value >> 36 & 31, "data": value >> 4 & MASK32,
            "stg": value & 15}


def pack_agwr(fields):
    return ((fields["p_we"] << 69) | (fields["sp_we"] << 68) |
            (fields["dc_we"] << 67) | (fields["dch_we"] << 66) |
            ((fields["p_idx"] & 7) << 63) | ((fields["m_idx"] & 7) << 60) |
            ((fields["ptr"] & MASK20) << 40) | ((fields["dc"] & MASK20) << 20) |
            (fields["dch"] & MASK20))


def unpack_agwr(value):
    value = int(value)
    return {"p_we": value >> 69 & 1, "sp_we": value >> 68 & 1,
            "dc_we": value >> 67 & 1, "dch_we": value >> 66 & 1,
            "p_idx": value >> 63 & 7, "m_idx": value >> 60 & 7,
            "ptr": value >> 40 & MASK20, "dc": value >> 20 & MASK20,
            "dch": value & MASK20}


def reg_name(cls, idx):
    if cls == 0 and idx < 32:
        return "r", idx
    if 1 <= cls <= 5 and idx < 8:
        return CLASSES[cls], idx
    if cls == 6 and idx < 4:
        return "s", idx
    if cls == 7:
        return SPECIAL.get(idx)
    return None


def target_of(write):
    if not write["we"]:
        return None
    return reg_name(write["cls"], write["idx"])


def flat(reg):
    kind, idx = reg
    offsets = {"r": 0, "p": 32, "m": 40, "dn": 48, "dj": 56,
               "dc": 64, "s": 72}
    if kind in offsets:
        return offsets[kind] + idx
    return {"sp": 76, "lr": 77, "dp": 78}[kind]


def extend(value, kind):
    if kind in ("m", "dj") and value & (1 << 19):
        return value | ~MASK20
    return value


def _field(value, shift, width):
    return (value >> shift) & ((1 << width) - 1)


def pack_op(fields):
    value = 0
    for name, shift, width in (("a", 456, 32), ("b", 424, 32), ("mv", 392, 32),
                               ("st", 360, 32), ("bp", 340, 20), ("cm", 320, 20),
                               ("r26", 288, 32), ("r27", 256, 32), ("r28", 224, 32),
                               ("r29", 192, 32), ("r31", 160, 32), ("lr", 140, 20),
                               ("sb", 108, 32), ("vc", 76, 32), ("vp", 12, 64),
                               ("s1", 6, 6), ("s7", 0, 6)):
        value |= (fields[name] & ((1 << width) - 1)) << shift
    return value


def pack_agop(fields):
    value = 0
    for name, shift in (("p", 160), ("sp", 140), ("m", 120), ("dj", 100),
                        ("dn", 80), ("dc", 60), ("djh", 40), ("dnh", 20),
                        ("dch", 0)):
        value |= (fields[name] & MASK20) << shift
    return value


class RfsModel:
    def __init__(self, params=None):
        del params
        self.state = None
        self.known = None
        self.bad = False
        self.seq = 0
        self.e1 = None
        self.e7 = [None] * 7
        self.just_reset = False

    def _reset(self):
        self.state = {}
        for kind, count in (("r", 32), ("p", 8), ("m", 8), ("dn", 8),
                            ("dj", 8), ("dc", 8), ("s", 4)):
            for index in range(count):
                self.state[kind, index] = 0
        for kind in ("sp", "lr", "dp"):
            self.state[kind, 0] = 0
        self.known = {reg: True for reg in self.state}
        self.bad = False
        self.seq = 0
        self.e1 = None
        self.e7 = [None] * 7
        self.just_reset = True

    def _read(self, reg):
        if reg is None or reg not in self.state:
            return 0, True
        return self.state[reg], self.known[reg]

    def _read_addr(self, cls, idx):
        reg = reg_name(cls, idx)
        value, known = self._read(reg)
        if reg is None:
            return 0, True
        return extend(value, reg[0]) & MASK32, known

    def _op_fields(self):
        values = {name: 0 for name in
                  ("a", "b", "mv", "st", "bp", "cm", "r26", "r27", "r28",
                   "r29", "r31", "lr", "sb", "vc", "vp", "s1", "s7")}
        mask = 0
        fixed = (("r26", ("r", 26), 32, 288), ("r27", ("r", 27), 32, 256),
                 ("r28", ("r", 28), 32, 224), ("r29", ("r", 29), 32, 192),
                 ("r31", ("r", 31), 32, 160), ("lr", ("lr", 0), 20, 140))
        for name, reg, width, shift in fixed:
            value, known = self._read(reg)
            values[name] = value
            if known:
                mask |= ((1 << width) - 1) << shift
        if self.e1 is not None:
            rd, agrd = self.e1
            for name, reg, width, shift in (
                    ("a", ("r", rd["a"]), 32, 456),
                    ("b", ("r", rd["b"]), 32, 424),
                    ("mv", reg_name(*rd["mv"]), 32, 392),
                    ("st", reg_name(*rd["st"]), 32, 360),
                    ("bp", ("p", rd["bp"]), 20, 340),
                    ("cm", ("m", rd["cm"]), 20, 320),
                    ("vc", ("r", rd["vc"]), 32, 76),
                    ("s1", ("s", rd["s1"]), 6, 6)):
                value, known = self._read(reg)
                if reg is not None:
                    value = extend(value, reg[0])
                values[name] = value
                if known:
                    mask |= ((1 << width) - 1) << shift
            low, kl = self._read(("r", rd["vp"]))
            high, kh = self._read(("r", rd["vp"] | 1))
            values["vp"] = (high & MASK32) << 32 | (low & MASK32)
            if kl:
                mask |= MASK32 << 12
            if kh:
                mask |= MASK32 << 44
        if self.e7 is not None and self.e7[6] is not None:
            rd, _ = self.e7[6]
            for name, reg, width, shift in (("sb", ("r", rd["sb"]), 32, 108),
                                            ("s7", ("s", rd["s7"]), 6, 0)):
                value, known = self._read(reg)
                values[name] = value
                if known:
                    mask |= ((1 << width) - 1) << shift
        return pack_op(values), mask

    def _ag_fields(self, index):
        values = {name: 0 for name in ("p", "sp", "m", "dj", "dn", "dc",
                                       "djh", "dnh", "dch")}
        mask = 0
        sp, known = self._read(("sp", 0))
        values["sp"] = sp
        if known:
            mask |= MASK20 << 140
        if self.e1 is None:
            return pack_agop(values), mask
        _, agrds = self.e1
        pidx, midx = agrds[index]
        regs = {"p": ("p", pidx), "m": ("m", midx), "dj": ("dj", midx),
                "dn": ("dn", midx), "dc": ("dc", midx), "djh": ("dj", (midx + 4) & 7),
                "dnh": ("dn", (midx + 4) & 7), "dch": ("dc", (midx + 4) & 7)}
        for name, reg, shift in ((name, reg, shift) for name, reg, shift in
                                 (("p", regs["p"], 160), ("m", regs["m"], 120),
                                  ("dj", regs["dj"], 100), ("dn", regs["dn"], 80),
                                  ("dc", regs["dc"], 60), ("djh", regs["djh"], 40),
                                  ("dnh", regs["dnh"], 20), ("dch", regs["dch"], 0))):
            value, known = self._read(reg)
            values[name] = value
            if known:
                mask |= MASK20 << shift
        return pack_agop(values), mask

    def comb(self, values):
        if self.state is None or self.bad:
            return {"op_bits": None, "agop_bits": None, "wb_conflict": None}
        if not int(values["rst_n"]):
            op, op_mask = self._op_fields()
            ag_values = [self._ag_fields(i) for i in range(3)]
            writes = [unpack_wr(int(values["wr_i"]) >> (46 * i) & ((1 << 46) - 1))
                      for i in range(10)]
            if self._violation(values, writes):
                wb_result = None
            else:
                wb, wb_mask = self._wb_value(values)
                wb_result = (wb, wb_mask)
            return {"op_bits": (op, op_mask),
                    "agop_bits": (sum(value << (180 * i)
                                       for i, (value, _) in enumerate(ag_values)),
                                  sum(mask << (180 * i)
                                      for i, (_, mask) in enumerate(ag_values))),
                    "wb_conflict": wb_result}
        if self.just_reset:
            writes = [unpack_wr(int(values["wr_i"]) >> (46 * i) & ((1 << 46) - 1))
                      for i in range(10)]
            if self._violation(values, writes):
                wb_result = None
            else:
                wb, wb_mask = self._wb_value(values)
                wb_result = (wb, wb_mask)
            return {"op_bits": (0, (1 << 488) - 1),
                    "agop_bits": (0, (1 << 540) - 1),
                    "wb_conflict": wb_result}
        op, op_mask = self._op_fields()
        ag_values = [self._ag_fields(i) for i in range(3)]
        writes = [unpack_wr(int(values["wr_i"]) >> (46 * i) & ((1 << 46) - 1))
                  for i in range(10)]
        if self._violation(values, writes):
            wb_result = None
        else:
            wb, wb_mask = self._wb_value(values)
            wb_result = (wb, wb_mask)
        return {"op_bits": (op, op_mask),
                "agop_bits": (sum(value << (180 * i)
                                    for i, (value, _) in enumerate(ag_values)),
                              sum(mask << (180 * i)
                                  for i, (_, mask) in enumerate(ag_values))),
                "wb_conflict": wb_result}

    def _violation(self, values, writes):
        if not int(values["rst_n"]):
            legal = ((1,), (1,), (2,), (1,), (7,), (7,), (7,), range(1, 8),
                     (1, 2), (4,))
            return any(w["we"] and w["stg"] not in legal[i]
                       for i, w in enumerate(writes))
        pipe = int(values["pipe_i"])
        step, issue, seq = pipe >> 5 & 1, pipe >> 4 & 1, pipe & 15
        if issue and not step:
            return True
        if issue and seq != self.seq:
            return True
        legal = ((1,), (1,), (2,), (1,), (7,), (7,), (7,), range(1, 8), (1, 2), (4,))
        return any(w["we"] and w["stg"] not in legal[i] for i, w in enumerate(writes))

    @staticmethod
    def _group(i):
        return 0 if i < 3 else 1 if i < 7 else 2 if i < 9 else 3

    def _group_active(self, i, writes):
        w = writes[i]
        target = target_of(w)
        group = self._group(i)
        if group in (0, 1):
            return target is not None and target[0] == "r"
        if group == 2:
            return bool(w["we"])
        return bool(w["we"])

    def _group_survives(self, i, writes):
        if not self._group_active(i, writes):
            return True
        return not any(j != i and self._group(j) == self._group(i) and
                       self._group_active(j, writes) and
                       writes[j]["stg"] < writes[i]["stg"] for j in range(10))

    def _candidates(self, values, writes):
        candidates = []
        dropped = False
        for i, write in enumerate(writes):
            if not write["we"]:
                continue
            if not self._group_survives(i, writes):
                dropped = True
                continue
            target = target_of(write)
            if target is not None:
                candidates.append((target, write["stg"], write["data"], i))
        agwrs = [unpack_agwr(int(values["agwr_i"]) >> (70 * i) & ((1 << 70) - 1))
                 for i in range(3)]
        for agwr in agwrs:
            for enabled, target, data in (
                    (agwr["p_we"], ("p", agwr["p_idx"]), agwr["ptr"]),
                    (agwr["sp_we"], ("sp", 0), agwr["ptr"]),
                    (agwr["dc_we"], ("dc", agwr["m_idx"]), agwr["dc"]),
                    (agwr["dch_we"], ("dc", (agwr["m_idx"] + 4) & 7), agwr["dch"])):
                if enabled:
                    candidates.append((target, 1, data, 10))
        return candidates, dropped

    @staticmethod
    def _all_write_items(values, writes):
        items = []
        for write in writes:
            target = target_of(write)
            if target is not None:
                items.append((target, write["stg"]))
        agwrs = [unpack_agwr(int(values["agwr_i"]) >> (70 * i) & ((1 << 70) - 1))
                 for i in range(3)]
        for agwr in agwrs:
            for enabled, target in (
                    (agwr["p_we"], ("p", agwr["p_idx"])),
                    (agwr["sp_we"], ("sp", 0)),
                    (agwr["dc_we"], ("dc", agwr["m_idx"])),
                    (agwr["dch_we"], ("dc", (agwr["m_idx"] + 4) & 7))):
                if enabled:
                    items.append((target, 1))
        return items

    def _wb_value(self, values):
        writes = [unpack_wr(int(values["wr_i"]) >> (46 * i) & ((1 << 46) - 1))
                  for i in range(10)]
        if not (int(values["pipe_i"]) >> 5 & 1):
            return 0, 1
        candidates, dropped = self._candidates(values, writes)
        conflict = dropped
        all_items = self._all_write_items(values, writes)
        undefined = any(left == right for pos, left in enumerate(all_items)
                        for right in all_items[:pos])
        for target in set(item[0] for item in candidates):
            selected = [item for item in candidates if item[0] == target]
            minimum = min(item[1] for item in selected)
            if any(item[1] > minimum for item in selected):
                conflict = True
            if sum(item[1] == minimum for item in selected) > 1:
                undefined = True
                conflict = True
        if undefined:
            return 0, 0
        return int(conflict), 1

    def step(self, values):
        rst = int(values["rst_n"])
        if not rst:
            self._reset()
            return
        if self.state is None or self.bad:
            return
        writes = [unpack_wr(int(values["wr_i"]) >> (46 * i) & ((1 << 46) - 1))
                  for i in range(10)]
        if self._violation(values, writes):
            self.bad = True
            return
        pipe = int(values["pipe_i"])
        step, issue = pipe >> 5 & 1, pipe >> 4 & 1
        if step:
            undefined_targets = set()
            all_items = []
            for write in writes:
                target = target_of(write)
                if target is not None:
                    all_items.append((target, write["stg"]))
            agwrs = [unpack_agwr(int(values["agwr_i"]) >> (70 * i) & ((1 << 70) - 1))
                     for i in range(3)]
            for agwr in agwrs:
                for enabled, target in (
                        (agwr["p_we"], ("p", agwr["p_idx"])),
                        (agwr["sp_we"], ("sp", 0)),
                        (agwr["dc_we"], ("dc", agwr["m_idx"])),
                        (agwr["dch_we"], ("dc", (agwr["m_idx"] + 4) & 7))):
                    if enabled:
                        all_items.append((target, 1))
            for pos, (target_left, stage_left) in enumerate(all_items):
                for target_right, stage_right in all_items[:pos]:
                    if target_left == target_right and stage_left == stage_right:
                        undefined_targets.add(target_left)
            candidates, _ = self._candidates(values, writes)
            for target in set(item[0] for item in candidates) | undefined_targets:
                if target in undefined_targets:
                    self.known[target] = False
                    continue
                selected = [item for item in candidates if item[0] == target]
                minimum = min(item[1] for item in selected)
                winners = [item for item in selected if item[1] == minimum]
                if len(winners) == 1:
                    self.state[target] = winners[0][2] & ((1 << WIDTHS[target[0]]) - 1)
                    self.known[target] = True
                else:
                    self.known[target] = False
            new_e7 = ((unpack_rd(int(values["rd_i"])),
                       [unpack_agrd(int(values["agrd_i"]) >> (6 * i) & 63)
                        for i in range(3)]) if issue else None)
            self.e7 = [new_e7] + self.e7[:6]
            self.e1 = ((unpack_rd(int(values["rd_i"])),
                        [unpack_agrd(int(values["agrd_i"]) >> (6 * i) & 63)
                         for i in range(3)]) if issue else None)
            if issue:
                self.seq = (self.seq + 1) & 15
        self.just_reset = False
