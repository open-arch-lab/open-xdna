"""Cycle model for the mv slot. Lane arithmetic comes from the ISA model."""

from dataclasses import dataclass
from functools import lru_cache

import golden


def mask(width):
    return (1 << width) - 1


ROUNDING = (0, 1, 2, 3, 8, 9, 10, 11, 12, 13)
X = range(12)
BM = range(18)
CM = range(9)
W = range(24)
W_SOURCE = tuple(i for i in range(32) if i & 7 < 6)  # OP_mWm_1
R = range(32)
PAIR = range(8)
SHIFT = range(4)


def scalar_destinations():
    """ISA 2.2.1, OP_mMvSclDst. CORE_ID is source-only."""
    for index in range(32):
        yield index << 2, (0, index)
    for index in range(8):
        yield index << 4 | 3, (1, index)
        for group in range(4):
            yield group << 5 | index << 2 | 2, (2 + group, index)
    for index in range(4):
        yield index << 5 | 11, (6, index)
    for index in (0, 2, 4, 8, 10, 12):
        yield index << 3 | 7, (7, index)
    for index in range(12):
        yield index << 3 | 1, (8, index)
    for index in range(10):
        yield index << 3 | 5, (9, index)


SCALAR = dict(scalar_destinations())


@dataclass(eq=False)
class Encoding:
    """One VMV_DECODE form. Fields give the low bit and the legal encodings."""

    op: str
    size: int
    fixed: int
    fields: dict
    sign: str = ""
    variant: str = ""
    ignored: int = 0
    alu: int | None = None

    def __post_init__(self):
        self.fixed_mask = mask(22) ^ self.ignored
        for low, choices in self.fields.values():
            self.fixed_mask &= ~(mask(max(choices).bit_length()) << low)

    def unpack(self, word):
        values = {}
        for key, (low, choices) in self.fields.items():
            value = word >> low & mask(max(choices).bit_length())
            if value not in choices:
                return None
            values[key] = value
        return Instruction(self, values)


@dataclass
class Instruction:
    form: Encoding
    fields: dict

    @property
    def op(self):
        return self.form.op

    def destination(self):
        """VMV_WR: translate the destination to ct_vsel_t, including half selection."""
        fields = self.fields
        if "x" in fields:
            return dict(file=0, idx=fields["x"], mask=3)
        if "w" in fields:
            return dict(file=0, idx=fields["w"] >> 1, mask=1 << (fields["w"] & 1))
        if "cm" in fields:
            return dict(file=2, idx=fields["cm"], mask=15)
        if "bm" in fields:
            number, high = divmod(fields["bm"], 2)
        elif "shuf" in fields:
            high, number = divmod(fields["shuf"], 8)
        else:
            return None
        return dict(file=2, idx=number, mask=12 if high else 3)

    def scalar_source(self):
        """Physical r number of vp, or the even number of an l pair."""
        fields = self.fields
        if "l" in fields:
            return 16 + 2 * fields["l"]
        if "sel" in fields:
            return 16 + (2 if self.form.size == 0 else 1) * fields["sel"]
        if "index" in fields:
            return 16 + fields["index"]
        return fields.get("r")


# VMV_DECODE, ISA 6.2.1-2. The low opcode bit selects .s for the paired ops.
ALU = {
    0: "vadd", 2: "vsub", 4: "vsel", 5: "vaddsub", 6: "vabs_gtz",
    8: "vmaxdiff_lt", 10: "vsub_lt", 12: "vsub_ge", 14: "vbneg_ltz",
    15: "veqz", 16: "vmin_ge", 19: "vband", 20: "vmax_lt", 23: "vbor",
    24: "vlt", 27: "vneg_gtz", 28: "vge",
}
PAIRED = (6, 8, 10, 12, 16, 20, 24, 28)
UNARY = ("vabs_gtz", "vneg_gtz", "vbneg_ltz", "veqz")
MASK_ONLY = ("vlt", "vge", "veqz")


def arithmetic_forms():
    for opcode, op in ALU.items():
        fields = {"b": (2, X)}
        if op not in UNARY:
            fields["a"] = (6, X)
        if op not in MASK_ONLY:
            fields["x"] = (18, X)
        if op in ("vsel", "vaddsub"):
            fields["sel"] = (15, PAIR)
        elif op not in ("vadd", "vsub", "vband", "vbor"):
            fields["cmp"] = (15, PAIR)
        for size in ([2] if op in ("vband", "vbor") else range(3)):
            for sign in (("d", "s") if opcode in PAIRED else ("",)):
                code = opcode + (sign == "s")
                yield Encoding(op, size, code << 10 | size, fields, sign, alu=opcode)
        if opcode in (16, 20, 24, 28):
            yield Encoding(op, 1, (opcode + 2) << 10 | 1, fields, "bf", alu=opcode + 2)


def permute_forms():
    """VMV_DECODE, ISA 6.3.1. A shuffle bm uses {high, index}, unlike a normal bm."""
    sources = {"a": (6, X), "b": (2, X), "r": (10, R)}
    dst = {"x": (18, X)}
    yield Encoding("vshift", 0, 0x10003, dst | sources)
    yield Encoding("vshift.align", 0, 0x8003, dst | sources | {"s": (16, SHIFT)})
    for target, tag in (("x", 0), ("shuf", 1)):
        dest = {target: (18, X if target == "x" else range(16))}
        yield Encoding("vshuffle", 0, tag << 17 | 3, dest | sources, variant=target)
        for size in range(4):
            scalar = {"l": (12, PAIR)} if size == 3 else {"r": (10, R)}
            ignored = 3 << 10 if size == 3 else 0
            base = size << 16
            yield Encoding("vbcstshfl", size, base | tag << 9 | 0x13d, dest | scalar,
                           variant=target, ignored=ignored)
            if tag:
                continue
            vector = dst | {"a": (6, X)}
            yield Encoding("vbcst", size, base | 0x3d, dst | scalar, ignored=ignored)
            yield Encoding("vinsert", size, base | 0x31, vector | scalar, ignored=ignored)
            yield Encoding("vpush.hi", size, base | 0x803d, vector | scalar, ignored=ignored)
            yield Encoding("vpush.lo", size, base | 0x303, dst | scalar | {"b": (2, X)},
                           ignored=ignored | 0x80c0)
            for immediate in (0, 1):
                key = "imm" if immediate else "r"
                yield Encoding("vextbcst", size, base | immediate << 15 | 0x39,
                               vector | {key: (10, R)}, variant=key)
            extract = {"a": (6, X), "index": (10, SHIFT)}
            extract |= {"pair": (19, PAIR)} if size == 3 else {"scalar": (15, SCALAR)}
            for bit, sign in enumerate(("d", "s")):
                yield Encoding("vextract", size, size << 13 | bit << 12 | 0x35,
                               extract, sign, ignored=0x78000 if size == 3 else 0)


def conversion_forms():
    """VMV_DECODE, ISA 6.4.1. Size is md for UPS and SRS."""
    src = {"src_w": (6, W_SOURCE)}
    yield Encoding("vconv", 1, 0x3e, {"bm": (17, BM)} | src)
    for md in (0, 1):
        for bit, sign in enumerate(("d", "s")):
            shift = {"s": (15, SHIFT)}
            yield Encoding("vsrsm", md, md << 9 | bit << 8 | 0x3a,
                           shift | {"w": (17, W), "src_bm": (10, BM)}, sign)
            for tag, variant in enumerate(("w2b", "x2c", "w2c"), 1):
                dest = {"bm": (17, BM)} if tag == 1 else {"cm": (18, CM)}
                source = {"a": (6, X)} if tag == 2 else src
                base = md << 14 | bit << 13 | tag << 11 | 0x3e
                yield Encoding("vups", md, base, dest | source | shift, sign, variant)


FORMS = (*arithmetic_forms(), *permute_forms(), *conversion_forms())


@lru_cache(maxsize=4096)
def decode(word):
    for form in FORMS:
        if word & form.fixed_mask == form.fixed:
            instruction = form.unpack(word)
            if instruction is not None:
                return instruction
    return None


def scalar_writes(cls, index, value, pair=False):
    """VMV_SWR: swr_o[0] always receives the low word."""
    return [dict(we=1, dst=dict(cls=cls, idx=index + i), stg=2, data=value >> (32 * i) & mask(32))
            for i in range(1 + pair)]


@dataclass
class Result:
    stage: int
    vector: dict | None
    scalar: tuple | list
    overflow: int | None


def execute(ins, inputs):
    """Read every operand and control at E1, including those used after E2."""
    form, fields = ins.form, ins.fields
    op, size = form.op, form.size
    a = inputs["op_i"]["mva"] & mask(512)
    b = inputs["op_i"]["mvb"]
    sop, cr = inputs["sop_i"], inputs["cr_i"]
    vp, shift = sop["vp"], sop["s1"]
    r = vp & mask(32)
    stage, overflow, scalar = 2, 0, ()
    if form.alu is not None:
        # VMV_ALU, VMV_CMP
        signed = cr["vadd_sign"] if form.sign == "d" else 1
        data, compare = golden.vector(form.alu, size, signed, b if op in UNARY else a, b, vp)
        if "cmp" in fields:
            pair = size == 0
            index = 16 + fields["cmp"] * (2 if pair else 1)
            scalar = scalar_writes(0, index, compare, pair)
    elif op == "vups":
        # VMV_UPS. Discard unused source bits before calling the 512-bit model.
        stage = 3
        mode = size if form.variant == "w2c" else size + 2
        source = a if form.variant == "x2c" else a & mask(256)
        signed = int(form.sign == "s" or cr["ups_sign"])
        data, overflow = ((None, None) if cr["sat"] == 2 else
                          golden.ups(mode, signed, cr["sat"], shift, source))
    elif op == "vsrsm":
        # VMV_SRS. Undefined controls leave write routing and stage defined.
        stage = 4
        signed = int(form.sign == "s" or cr["srs_sign"])
        if cr["sat"] == 2 or cr["rnd"] not in ROUNDING:
            data, overflow = None, None
        else:
            data, overflow = golden.srs(size + 2, signed, cr["sat"], cr["rnd"], shift, a)
    elif op == "vconv":
        # VMV_FP32
        data = sum((a >> (16 * i) & 0xffff) << (32 * i + 16) for i in range(16))
    # VMV_PERM
    elif op == "vshuffle":
        data = golden.shuffle(r & 63, a, b)
    elif op in ("vshift", "vshift.align"):
        data = golden.shift(shift & 7 if op == "vshift.align" else 0, r, a, b)
    elif op == "vextract":
        data = golden.lane("extract", size, a, index=r)
        if size == 3:
            scalar = scalar_writes(0, 16 + 2 * fields["pair"], data, True)
        else:
            width = 8 << size
            if (form.sign == "s" or cr["vadd_sign"]) and data & (1 << (width - 1)):
                data |= mask(32) ^ mask(width)
            scalar = scalar_writes(*SCALAR[fields["scalar"]], data)
    else:
        lane = {"vbcst": "bcst", "vbcstshfl": "bcstshfl", "vinsert": "insert",
                "vpush.lo": "push_lo", "vpush.hi": "push_hi", "vextbcst": "extbcst"}
        index = sop["r29"] if op in ("vbcstshfl", "vinsert") else fields.get("imm", r)
        data = golden.lane(lane[op], size, b if op == "vpush.lo" else a, vp, index)

    # VMV_WR. Mask-only comparisons and vextract have no vector destination.
    dest = ins.destination()
    vector = None
    if dest is not None:
        bypass = int(stage == 2 and dest["file"] == 0)
        vector = dict(we=1, byp=bypass, stg=stage, sel=dest, data=data)
    return Result(stage, vector, scalar, overflow)


class Model:
    def __init__(self, ports):
        self.enabled = ports.params["TIER2"]
        self.defined = False
        self.e1 = self.e2 = self.e3 = self.e4 = None

    def comb(self, inputs):
        if not self.defined:
            return {}
        if not self.enabled:
            # VMV_OFF, section 7. Explicit (bits, mask) keeps the payload in
            # the comparison even with we=0. Omitted fields pack as known zero.
            zero = {"we": (0, 1)}
            return dict(vwr_m_o=zero, vwr_c_o=zero, swr_o=[zero, zero], flag_o={})

        flags = {"ups_of": 0, "srs_of": 0}
        # VMV_FLAG is independent of step and of any later write conflict.
        if self.e1 and self.e1.op == "vups":
            flags["ups_of"] = execute(self.e1, inputs).overflow
        if self.e3 and self.e3.stage == 4:
            flags["srs_of"] = self.e3.overflow

        # VMV_WR, VMV_YOUNG. Younger E2 replaces the entire older write.
        m = c = {"we": 0}
        sw = [{"we": 0}, {"we": 0}]
        if self.e4 and self.e4.stage == 4:
            m = self.e4.vector
        if self.e3 and self.e3.stage == 3:
            c = self.e3.vector
        if self.e2 and self.e2.stage == 2:
            vector = self.e2.vector
            if vector and vector["sel"]["file"] == 0:
                m = vector
            elif vector:
                c = vector
            sw[:len(self.e2.scalar)] = self.e2.scalar
        return dict(vwr_m_o=m, vwr_c_o=c, swr_o=sw, flag_o=flags)

    def step(self, inputs):
        # VMV_RST, PIPE_RST, PIPE_STEP, PIPE_CTL, PIPE_EMPTY
        if not inputs["rst_n"]:
            self.defined = True
            self.e1 = self.e2 = self.e3 = self.e4 = None
        elif self.enabled and inputs["pipe_i"]["step"]:
            slot = inputs["t2_i"]
            self.e4, self.e3 = self.e3, self.e2
            self.e2 = execute(self.e1, inputs) if self.e1 else None
            issued = inputs["pipe_i"]["iss"] and slot["mv_v"]
            self.e1 = decode(slot["mv"]) if issued else None
