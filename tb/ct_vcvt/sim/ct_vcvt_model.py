"""Cycle model for the two conversion slots. Lane arithmetic comes from the ISA model."""

from dataclasses import dataclass

import golden


ROUNDING = (0, 1, 2, 3, 8, 9, 10, 11, 12, 13)
WIDTH = {"w": 256, "am": 256, "x": 512, "bm": 512, "cm": 1024}
COUNT = {"w": 24, "am": 36, "x": 12, "bm": 18, "cm": 9}
SRS = ("vsrs", "vst.srs")
PACK = ("vpack", "vst.pack")
BF16 = ("vconv", "vst.conv")
SHORT = ("vpack", "vconv", "vfloor")


@dataclass(frozen=True)
class Instruction:
    # Register numbers include the slice bits, as encoded in the slot.
    op: str
    src: str = ""
    source: int = 0
    dst: str = ""
    dest: int = 0
    mode: int = 0
    sgn: int = 0

    def valid(self):
        return ((not self.src or self.source < COUNT[self.src]) and
                (not self.dst or self.dest < COUNT[self.dst]))

    def select(self):
        return selection(self.dst, self.dest)


def selection(view, code):
    """VCVT_WR, ISA sections 2.3 and 2.4."""
    slices = WIDTH[view] // 256
    accum = view in ("am", "bm", "cm")
    idx, part = divmod(code, (4 if accum else 2) // slices)
    return dict(file=2 if accum else 0, idx=idx, mask=((1 << slices) - 1) << (slices * part))


def address_kind(ag):
    """ISA 5.1.1, ag_nospill. Reserved patterns can identify register operations."""
    if ag & 3 == 1:
        return "post_imm"
    if ag & 7 == 0:
        return "3d" if not ag & 32 else None
    return {2: "post_reg", 3: "idx_imm", 4: "idx_reg", 6: "2d"}.get(ag & 7)


def store_slot(word):
    """VCVT_DECODE, ISA 5.6.1 and 6.4.1. Distinguish st stores from register forms."""
    ag, low = word >> 12, word & 0xfff
    reg, pair = word >> 16, (word >> 3) & 31
    md, sgn = (low >> 9) & 1, (low >> 8) & 1
    if word & 0xf303 == 1:
        if reg & 1:
            return Instruction("vfloor", "am", (low >> 2) & 63, "x", reg >> 1)
        return Instruction("vfloor", "w", pair, "x", reg >> 1)
    if word & 0xff07 == 7:
        return Instruction("vconv", "bm", pair, "w", reg)
    if low & 0x30f == 0xa:
        size, sign = (low >> 10) & 1, low >> 11
        if ag & 15 == 15:
            return Instruction("vpack", "x", pair >> 1, "w", reg, size, sign)
        if address_kind(ag):
            return Instruction("vst.pack", "x", pair >> 1, mode=size, sgn=sign)
    if low & 15 == 2 or low & 7 == 6:
        src, code = ("bm", pair) if low & 4 else ("cm", pair >> 1)
        mode = md + (2 if src == "bm" else 0)
        if ag & 15 == 7:
            return Instruction("vsrs", src, code, "w", reg, mode, sgn)
        if ag & 31 == 15 and src == "cm":
            return Instruction("vsrs", src, code, "x", reg >> 1, 2 + md, sgn)
        if address_kind(ag):
            return Instruction("vst.srs", src, code, mode=mode, sgn=sgn)
    if low & 0xf07 == 0x407 and address_kind(ag):
        return Instruction("vst.conv", "bm", pair)
    return None


def load_slot(word):
    """VCVT_DECODE, ISA 5.6.1."""
    if not address_kind(word >> 12):
        return None
    md, pair = (word >> 9) & 1, (word >> 3) & 31
    if word & 7 == 4:
        return Instruction("vlda.ups", dst="bm", dest=pair, mode=2 + md, sgn=(word >> 8) & 1)
    if word & 0x107 == 0x100:
        return Instruction("vlda.ups", dst="cm", dest=pair >> 1, mode=md, sgn=pair & 1)
    if word & 0xf07 == 0x200:
        return Instruction("vlda.conv", dst="bm", dest=pair)
    return None


def decode(t2, slot):
    if t2[slot + "_v"]:
        inst = (store_slot if slot == "st" else load_slot)(t2[slot])
        if inst and inst.valid():
            return inst
    return None


def convert_st(inst, inputs):
    """Return the result and the corresponding flag, both using E1 operands."""
    src = inputs["op_i"]["rs"] & ((1 << WIDTH[inst.src]) - 1)
    cr = inputs["cr_i"]
    if inst.op in SRS:    # VCVT_SRS, including zero extension of a bm source
        if cr["sat"] == 2 or cr["rnd"] not in ROUNDING:
            return None, None
        return golden.srs(inst.mode, inst.sgn | cr["srs_sign"], cr["sat"], cr["rnd"], inputs["s1_i"], src)
    if inst.op in PACK:    # VCVT_PACK
        if cr["sat"] == 2:
            return None, 0
        return golden.pack(inst.mode, inst.sgn | cr["pack_sign"], cr["sat"], src), 0
    if inst.op in BF16:    # VCVT_BF16, VCVT_FLAG
        if cr["rnd"] not in ROUNDING:
            return None, None
        result, flags = golden.to_bf16(cr["rnd"], src)
        return result, flags & cr["f2f_mask"]
    # VCVT_FLOOR, VCVT_FLAG
    result, flags = golden.floor(inputs["s1_i"], src)
    return result, flags & cr["f2i_mask"]


def write(stage, inst, data):
    # VCVT_WR. An undefined conversion still has a destination and a write enable.
    return dict(we=1, byp=0, stg=stage, sel=inst.select(), data=data)


@dataclass
class Packet:
    st: Instruction | None = None
    lda: Instruction | None = None
    result: int | None = None
    flag: int | None = None
    ups_args: tuple = ()
    expanded: int | None = None

    def ups(self, saturation):
        # VCVT_UPS, section 7. Reserved crSat leaves both data and overflow undefined.
        if saturation == 2:
            return None, None
        mode, sign, shift, raw = self.ups_args
        return golden.ups(mode, sign, saturation, shift, raw)


class Model:
    def __init__(self, ports):
        self.enabled = ports.params["TIER2"]
        self.defined = False
        self.clear()

    def clear(self):
        self.e = [Packet() for _ in range(10)]    # index 0 unused, last consumer in E9

    def comb(self, inputs):
        if not self.defined:
            return {}
        if not self.enabled:    # VCVT_OFF
            # Explicit (value, mask) for we keeps Ports.expected from suppressing
            # the other fields. All bits, including unused write data, are zero.
            return dict(cv4_o=0, cv6_o=0, vwr_a_o={"we": (0, 1)}, vwr_u_o={"we": (0, 1)}, flag_o={})

        e = self.e
        flags = {}    # VCVT_FLAG. Omitted fields of a packed struct are zero.
        if e[1].st and e[1].st.op in BF16:
            flags["f2f"] = convert_st(e[1].st, inputs)[1]
        if e[2].st and e[2].st.op == "vfloor":
            flags["f2i"] = e[2].flag
        if e[3].st and e[3].st.op in SRS:
            flags["srs_of"] = e[3].flag
        if e[8].ups_args:
            flags["ups_of"] = e[8].ups(inputs["cr_i"]["sat"])[1]

        # VCVT_YOUNG, PIPE_YOUNGEST. Select data independently of the flag paths.
        a = u = {"we": 0}
        if e[2].st and e[2].st.op in SHORT:
            a = write(2, e[2].st, e[2].result)
        elif e[4].st and e[4].st.op == "vsrs":
            a = write(4, e[4].st, e[4].result)
        if e[7].lda and e[7].lda.op == "vlda.conv":
            # VCVT_FP32 uses this cycle's raw input, including on stalled cycles.
            data = sum(((inputs["raw_a_i"] >> (16 * k)) & 0xffff) << (32 * k + 16) for k in range(16))
            u = write(7, e[7].lda, data)
        elif e[9].lda and e[9].lda.op == "vlda.ups":
            u = write(9, e[9].lda, e[9].expanded)

        # VCVT_CV
        cv4 = e[4].result if e[4].st and e[4].st.op in ("vst.pack", "vst.conv") else None
        cv6 = e[6].result if e[6].st and e[6].st.op == "vst.srs" else None
        return dict(cv4_o=cv4, cv6_o=cv6, vwr_a_o=a, vwr_u_o=u, flag_o=flags)

    def step(self, inputs):
        if not inputs["rst_n"]:    # VCVT_RST, PIPE_RST
            self.defined = True
            self.clear()
            return
        pipe = inputs["pipe_i"]
        if not self.enabled or not pipe["step"]:    # PIPE_STEP, PIPE_WB
            return

        e = self.e
        if e[1].st:
            e[1].result, e[1].flag = convert_st(e[1].st, inputs)
        if e[7].lda and e[7].lda.op == "vlda.ups":
            inst = e[7].lda
            e[7].ups_args = (inst.mode, inst.sgn | inputs["cr_i"]["ups_sign"], inputs["s7_i"], inputs["raw_a_i"])
        if e[8].ups_args:    # VCVT_UPS samples crSat one stage later
            e[8].expanded = e[8].ups(inputs["cr_i"]["sat"])[0]

        # PIPE_CTL, PIPE_EMPTY. A bubble moves through the same stages as a real packet.
        t2 = inputs["t2_i"]
        packet = Packet(decode(t2, "st"), decode(t2, "lda")) if pipe["iss"] else Packet()
        self.e = [None, packet] + e[1:9]
