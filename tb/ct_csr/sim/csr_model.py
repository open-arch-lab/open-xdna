"""Pin-level reference model for the CT control and status register bank."""

CR_WIDTHS = (1, 5, 5, 5, 1, 1, 4, 1, 1, 2, 1, 1)
SR_WIDTHS = (1, 1, 5, 5, 5, 1, 1, 2, 1, 1)
CR_RESET = (0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0)
CR_NAMES = ("vadd_sign", "f2f_mask", "f2i_mask", "fp_mask", "mcd_en",
            "pack_sign", "rnd", "scd_en", "srs_sign", "sat", "ups_sign",
            "unpack_sign")
SR_NAMES = ("carry", "compr_uf", "f2f", "f2i", "fp", "ms0", "srs_of",
            "ss0", "sparse_of", "ups_of")
STICKY = {8: 18, 2: 13, 3: 8, 4: 3, 1: 2, 9: 1, 6: 0}
LEVEL = {("sr", 0): 1, ("sr", 5): 3, ("sr", 7): 8}
REGS = [("cr", i) for i in range(12)] + [("sr", i) for i in range(10)]
WIDTH = {("cr", i): w for i, w in enumerate(CR_WIDTHS)}
WIDTH.update({("sr", i): w for i, w in enumerate(SR_WIDTHS)})


def decode_wr(value):
    value = int(value)
    return {"we": value >> 45 & 1, "cls": value >> 41 & 15,
            "idx": value >> 36 & 31, "data": value >> 4 & 0xffffffff,
            "stg": value & 15}


def target(write):
    if not write["we"] or write["cls"] not in (8, 9):
        return None
    reg = ("cr" if write["cls"] == 8 else "sr", write["idx"])
    return reg if reg in WIDTH else None


def _set(state, known, reg, value, mask=None):
    width = WIDTH[reg]
    if mask is None:
        mask = (1 << width) - 1
    state[reg] = int(value) & ((1 << width) - 1)
    known[reg] = int(mask) & ((1 << width) - 1)


def _flag_value(flag, index):
    width = SR_WIDTHS[index]
    return int(flag) >> STICKY[index] & ((1 << width) - 1)


def _pack(state, known):
    cr_fields = ((1, 27, 23), (2, 22, 18), (8, 17, 17), (10, 16, 16),
                 (5, 15, 15), (11, 14, 14), (0, 13, 13), (7, 12, 12),
                 (4, 11, 11), (3, 10, 6), (6, 5, 2), (9, 1, 0))
    sr_fields = ((8, 22, 22), (2, 21, 17), (3, 16, 12), (4, 11, 7),
                 (1, 6, 6), (9, 5, 5), (6, 4, 4), (5, 3, 3),
                 (7, 2, 1), (0, 0, 0))
    outputs = []
    for kind, fields, total in (("cr", cr_fields, 28), ("sr", sr_fields, 23)):
        value = 0
        mask = 0
        for index, high, low in fields:
            width = high - low + 1
            if kind == "sr" and index == 7:
                value |= (state[kind, index] & 1) << 2
                value |= (state[kind, index] & 2)
                mask |= (known[kind, index] & 1) << 2
                mask |= (known[kind, index] & 2)
            else:
                value |= (state[kind, index] & ((1 << width) - 1)) << low
                mask |= (known[kind, index] & ((1 << width) - 1)) << low
        outputs.append((value, mask & ((1 << total) - 1)))
    return outputs


class CsrModel:
    """Cycle oracle. Undefined register bits are carried separately from values."""

    def __init__(self, params=None):
        del params
        self.state = None
        self.known = None
        self.bad = False
        self.seq = 0

    def _reset(self):
        self.state = {r: 0 for r in REGS}
        self.known = {r: (1 << WIDTH[r]) - 1 for r in REGS}
        for i, value in enumerate(CR_RESET):
            _set(self.state, self.known, ("cr", i), value)
        self.bad = False
        self.seq = 0

    @staticmethod
    def _illegal(values, writes):
        pipe = int(values["pipe_i"])
        step = pipe >> 5 & 1
        iss = pipe >> 4 & 1
        seq = pipe & 15
        first, second = writes
        if iss and not step:
            return True
        if iss and seq != values.get("_seq", seq):
            return True
        if first["we"] and first["stg"] != 1:
            return True
        if first["we"] and first["cls"] == 9:
            return True
        if second["we"] and not 1 <= second["stg"] <= 7:
            return True
        return False

    def comb(self, values):
        if self.state is None or self.bad:
            return {"cr_bits": None, "sr_bits": None}
        cr, sr = _pack(self.state, self.known)
        return {"cr_bits": cr, "sr_bits": sr}

    def step(self, values):
        if not int(values["rst_n"]):
            self._reset()
            return
        if self.state is None or self.bad:
            return
        writes = [decode_wr(int(values["wr_i"]) & ((1 << 46) - 1)),
                  decode_wr(int(values["wr_i"]) >> 46)]
        values = dict(values)
        values["_seq"] = self.seq
        if self._illegal(values, writes):
            self.bad = True
            return
        pipe = int(values["pipe_i"])
        if pipe >> 4 & 1:
            self.seq = (self.seq + 1) & 15
        if not (pipe >> 5 & 1):
            return

        old = dict(self.state)
        old_known = dict(self.known)
        updates = {}
        carry = int(values["carry_i"])
        ms0 = int(values["ms0_i"])
        ss0 = int(values["ss0_i"])
        if carry >> 1 & 1:
            updates[("sr", 0)] = carry & 1
        if ms0 >> 1 & 1:
            updates[("sr", 5)] = ms0 & 1
        if ss0 >> 2 & 1:
            updates[("sr", 7)] = (ss0 & 3)

        # Tier2 flags set sticky bits unless the same register is being written.
        all_flags = (int(values["flag_i"]) & ((1 << 19) - 1))
        all_flags |= int(values["flag_i"]) >> 19 & ((1 << 19) - 1)
        all_flags |= int(values["flag_i"]) >> 38 & ((1 << 19) - 1)
        targets = [target(w) for w in writes]
        for index in STICKY:
            reg = ("sr", index)
            if reg in targets:
                continue
            flag = _flag_value(all_flags, index)
            self.state[reg] = old[reg] | flag
            self.known[reg] = old_known[reg] | flag

        for reg, value in updates.items():
            _set(self.state, self.known, reg, value)

        def write_value(write, reg):
            return write["data"] & ((1 << WIDTH[reg]) - 1)

        first, second = writes
        second_reg = targets[1]
        if second_reg is not None:
            update_level = LEVEL.get(second_reg)
            if not (second_reg in updates and update_level < second["stg"]):
                if second_reg in updates and update_level == second["stg"]:
                    _set(self.state, self.known, second_reg, 0, 0)
                else:
                    _set(self.state, self.known, second_reg,
                         write_value(second, second_reg))
        first_reg = targets[0]
        if first_reg is not None:
            if first_reg == second_reg and second["stg"] == 1:
                _set(self.state, self.known, first_reg, 0, 0)
            else:
                _set(self.state, self.known, first_reg,
                     write_value(first, first_reg))
