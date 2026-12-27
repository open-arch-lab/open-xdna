"""Reference model for the scalar move pipeline."""

import copy

M32 = (1 << 32) - 1
R, SPC, CR, SR = 0, 7, 8, 9
NOP, REG, IMM, ADD, CNTR = range(5)
CR_FIELDS = ("vadd_sign", "f2f_mask", "f2i_mask", "fp_mask", "mcd_en",
             "pack_sign", "rnd", "scd_en", "srs_sign", "sat", "ups_sign",
             "unpack_sign")
SR_FIELDS = ("carry", "compr_uf", "f2f", "f2i", "fp", "ms0", "srs_of",
             "ss0", "sparse_of", "ups_of")


def sreg(cls=R, idx=0):
    return {"cls": cls, "idx": idx}


def swr(we=0, dst=None, data=0, stg=0):
    return {"we": we, "dst": sreg() if dst is None else dict(dst),
            "data": data & M32, "stg": stg}


def reg_code(value):
    return (int(value["cls"]) << 5) | int(value["idx"])


def pack_swr(value):
    return ((int(value["we"]) << 45) | (reg_code(value["dst"]) << 36) |
            ((int(value["data"]) & M32) << 4) | int(value["stg"]))


def pack_pipe(value):
    return ((int(value["step"]) << 5) | (int(value["iss"]) << 4) |
            int(value["seq"]))


def pack_ctl(value):
    return ((int(value["op"]) << 53) | (reg_code(value["dst"]) << 44) |
            (reg_code(value["src"]) << 35) | (int(value["dly"]) << 32) |
            (int(value["imm"]) & M32))


def pack_mova(value):
    return ((int(value["valid"]) << 20) | (reg_code(value["dst"]) << 11) |
            (int(value["imm"]) & 0x7ff))


def pack_cr(value):
    result = 0
    shifts = (13, 23, 18, 6, 11, 15, 2, 12, 17, 0, 16, 14)
    widths = (5, 5, 5, 5, 1, 1, 4, 1, 1, 2, 1, 1)
    for name, shift, width in zip(CR_FIELDS, shifts, widths):
        result |= (int(value.get(name, 0)) & ((1 << width) - 1)) << shift
    return result


def pack_sr(value):
    return ((int(value.get("carry", 0)) << 0) |
            (int(value.get("ss0_ok", 0)) << 1) |
            (int(value.get("ss0_last", 0)) << 2) |
            (int(value.get("ms0", 0)) << 3) |
            (int(value.get("srs_of", 0)) << 4) |
            (int(value.get("ups_of", 0)) << 5) |
            (int(value.get("compr_uf", 0)) << 6) |
            ((int(value.get("fp", 0)) & 0x1f) << 7) |
            ((int(value.get("f2i", 0)) & 0x1f) << 12) |
            ((int(value.get("f2f", 0)) & 0x1f) << 17) |
            (int(value.get("sparse_of", 0)) << 22))


def _src_value(ctl, values):
    source = ctl["src"]
    cls = int(source["cls"])
    idx = int(source["idx"])
    if cls == CR:
        if idx < 0 or idx >= len(CR_FIELDS):
            return int(values["src_i"]) & M32
        return int(values["cr_i"][CR_FIELDS[idx]])
    if cls == SR:
        if idx < 0 or idx >= len(SR_FIELDS):
            return int(values["src_i"]) & M32
        if idx == 7:
            sr = values["sr_i"]
            return (int(sr["ss0_ok"]) << 1) | int(sr["ss0_last"])
        return int(values["sr_i"][SR_FIELDS[idx]])
    if cls == SPC and idx in (0, 6, 8, 10):
        if idx == 0:
            return int(values["zol_i"]["ls"]) & 0xfffff
        if idx == 6:
            return int(values["core_id_i"])
        if idx == 8:
            return int(values["zol_i"]["le"]) & 0xfffff
        return int(values["zol_i"]["lc"])
    return int(values["src_i"]) & M32


def _signed11(value):
    value &= 0x7ff
    return value | (~0x7ff if value & 0x400 else 0)


def _candidate(inst, stage, values):
    op = inst["op"]
    if op == REG and inst["dly"] != stage - 1:
        return None
    if op not in (REG, IMM, ADD, CNTR):
        return None
    if op not in (REG,) and stage != 1:
        return None
    dst = inst["dst"]
    if op == REG:
        data = (_src_value(inst, values) if stage == 1 else inst["source"])
    elif op == IMM:
        data = inst["imm"]
    elif op == ADD:
        source = _src_value(inst, values) if stage == 1 else inst["source"]
        data = (source + inst["imm"]) & M32
    else:
        cntr = int(values["cntr_i"])
        low = swr(1, dst, cntr & M32, stage)
        high = swr(1, sreg(int(dst["cls"]), int(dst["idx"]) + 1),
                   cntr >> 32, stage)
        return low, high
    return swr(1, dst, data, stage), swr()


class MovModel:
    def __init__(self):
        self.known = False
        self.stages = [None] * 8
        self.env_poison = False
        self.previous_values = None

    def _vx_bad(self, values):
        vx = values["vx_i"]
        if vx[1]["we"] and not vx[0]["we"]:
            return True
        for item in vx:
            if item["we"] and (item["stg"] != 2 or item["dst"]["cls"] != R):
                return True
        e2 = self.stages[2]
        if vx[0]["we"] and e2 is None:
            return True
        if vx[0]["we"] and e2 is not None:
            if e2["op"] == REG and e2["dly"] == 1:
                return True
        return False

    def _opnd_bad(self, values):
        previous = self.previous_values
        if previous is None or not previous["rst_n"] or not values["rst_n"]:
            return False
        if previous["pipe_i"]["step"]:
            return False
        return any(previous[name] != values[name]
                   for name in ("src_i", "cr_i", "sr_i", "zol_i"))

    def comb(self, values):
        if not self.known:
            return {"mova_o": None, "wr_o": None, "wrh_o": None,
                    "conflict_o": None}
        mova = swr()
        if self.stages[1] is not None and self.stages[1].get("mova") is not None:
            ctl = self.stages[1]["mova"]
            mova = swr(1, ctl["dst"], _signed11(int(ctl["imm"])), 1)
        def expected_swr(value):
            mask = (1 << 46) - 1 if value["we"] else 1 << 45
            return pack_swr(value), mask
        if self.env_poison or self._vx_bad(values):
            return {"mova_o": expected_swr(mova), "wr_o": None,
                    "wrh_o": None, "conflict_o": None}
        writers = []
        for stage in range(1, 8):
            if self.stages[stage] is not None:
                item = _candidate(self.stages[stage], stage, values)
                if item is not None:
                    writers.append((stage, item[0], item[1]))
        vx = values["vx_i"]
        if vx[0]["we"]:
            writers.append((2, dict(vx[0]), dict(vx[1])))
        writers.sort(key=lambda item: item[0])
        if writers:
            winner = writers[0]
            wr, wrh = winner[1], winner[2]
        else:
            wr, wrh = swr(), swr()
        conflict = int(bool(values["pipe_i"]["step"]) and len(writers) > 1)
        return {"mova_o": expected_swr(mova), "wr_o": expected_swr(wr),
                "wrh_o": expected_swr(wrh), "conflict_o": conflict}

    def step(self, values):
        rst = not values["rst_n"]
        bad = self._vx_bad(values) if self.known else False
        opnd_bad = self._opnd_bad(values) if self.known else False
        if rst:
            self.stages = [None] * 8
            self.known = True
            self.env_poison = False
            self.previous_values = copy.deepcopy(values)
            return
        if bad or opnd_bad or self.env_poison:
            self.env_poison = True
        if not values["pipe_i"]["step"]:
            self.previous_values = copy.deepcopy(values)
            return
        if self.stages[1] is not None:
            if self.stages[1]["op"] in (REG, ADD):
                self.stages[1]["source"] = _src_value(self.stages[1], values)
        new = None
        if values["pipe_i"]["iss"]:
            ctl = values["ctl_i"]
            new = {"op": int(ctl["op"]), "dst": dict(ctl["dst"]),
                   "src": dict(ctl["src"]), "dly": int(ctl["dly"]),
                   "imm": int(ctl["imm"]) & M32,
                   "source": 0,
                   "mova": dict(values["mova_i"]) if values["mova_i"]["valid"] else None}
        self.stages = [None, new] + self.stages[1:7]
        self.previous_values = copy.deepcopy(values)
