"""Cycle model for ct_vmac. Arithmetic and unmasked flags come from the ISA model."""

from dataclasses import dataclass
from functools import lru_cache

import golden


LOW512 = (1 << 512) - 1
WIDE = {(0, 0, 1), (2, 3, 2)}
NARROW = {(0, 1, 5), (1, 2, 2), (1, 3, 5)}

# VMAC_INT, VMAC_FLOAT. Bits 0, 1, 2 negate the product, acc1 and acc2.
NEGATE = {
    "vmul": 0, "vnegmul": 1, "vmac": 0, "vmsc": 1, "vnegmac": 3, "vnegmsc": 2,
    "vaddmac": 0, "vaddmsc": 1, "vsubmac": 4, "vsubmsc": 5,
    "vadd": 0, "vsub": 4, "vnegadd": 6, "vnegsub": 2, "vneg": 2,
}


def mode(conf):
    return (conf >> 1 & 3, conf >> 3 & 3, conf >> 5 & 7)


def form_for(shape):
    if shape in WIDE:
        return "wide"
    if shape in NARROW:
        return "narrow"
    return "dense"


@dataclass(frozen=True)
class Instruction:
    """CM numbers or encoded BM numbers (2 * CM + half). vclr.bm denotes vclr on BM."""

    name: str
    dst: int
    acc1: int | None = None
    acc2: int | None = None
    form: str | None = None
    left: int | None = None
    right: int | None = None

    @property
    def floating(self):
        return self.name.endswith(".f")

    @property
    def bm(self):
        return self.floating or self.name == "vclr.bm"

    @property
    def index(self):
        return self.dst >> self.bm

    @property
    def stage(self):
        return 6 if self.bm else 5

    @property
    def selection(self):
        mask = (12 if self.dst & 1 else 3) if self.bm else 15
        return dict(file=2, idx=self.index, mask=mask)


# VMAC_DECODE. ISA 7.2.2 and 7.3.2, indexed by the two static sign bits.
MAC = ("vmac", "vnegmsc", "vmsc", "vnegmac")
DUAL = ("vaddmac", "vaddmsc", "vsubmac", "vsubmsc")
ADD = ("vadd", "vnegsub", "vsub", "vnegadd")


def product(word, name, dst, first=None, second=None):
    """ISA 7.2.1. A left nibble above 11 is only a Y register with a QX source."""
    left, right = word >> 12 & 15, word >> 8 & 15
    if right < 12:
        if left >= 12:
            return None
        form = "dense"
    else:
        right -= 12
        form = "wide" if left >= 12 else "narrow"
        if form == "wide":
            left -= 10    # encoded 12..15 are Y2..Y5
    return Instruction(name, dst, first, second, form, left, right)


@lru_cache(maxsize=4096)
def decode(word):
    """Return None for a reserved register number, a reserved opcode or nopv."""
    core = word >> 8 & 255
    if word & 3 == 0:
        first, dst = word >> 17 & 15, word >> 4 & 15
        dual, signs = word >> 16 & 1, word >> 2 & 3
        if dst > 8:
            return None
        if first == 15 and not dual and signs in (0, 2):
            return product(word, "vnegmul" if signs else "vmul", dst)
        if first > 8:
            return None
        if core == 0xf0:
            if dual and signs == 1:
                return Instruction("vneg", dst, first)
            if not dual and not word >> 21:
                if signs == 2 and not first:
                    return Instruction("vclr", dst)
                if not signs:    # ISA 6.1.1
                    return Instruction("vmov.d", dst, first)
            return None
        if not dual and 0xe0 <= core <= 0xe8:
            return Instruction(ADD[signs], dst, first, core & 15)
        if dual:
            return product(word, DUAL[signs], first, first, dst)
        return product(word, MAC[signs], dst, first)

    first, dst = word >> 16 & 31, word >> 3 & 31
    if dst >= 18:
        return None
    if word & 3 == 2:
        second = core & 31
        if first >= 18 or second >= 18 or core & 0x60:
            return None
        signs = core >> 7 | (word >> 1 & 2)
        return Instruction(ADD[signs] + ".f", dst, first, second)
    if core == 0xf0 and word & 7 == 1:
        if first == 31 and not word >> 21:
            return Instruction("vclr.bm", dst)
        return Instruction("vneg.f", dst, first) if first < 18 else None
    negative = word & 4
    if first == 31 and not word & 2:
        return product(word, "vnegmul.f" if negative else "vmul.f", dst)
    if first >= 18:
        return None
    if word & 2:
        return product(word, "vaddmsc.f" if negative else "vaddmac.f", first, first, dst)
    return product(word, "vmsc.f" if negative else "vmac.f", dst, first)


@dataclass
class Packet:
    ins: Instruction
    conf: int = 0
    x: int = 0
    y: int = 0
    q: int = 0
    data: int | None = None
    flags: int | None = None


class Model:
    def __init__(self, ports):
        self.enabled = ports.params["TIER2"]
        self.defined = False
        self.e = [None] * 8    # E1..E7, index 0 unused

    def accumulator(self, number, value, floating):
        # VMAC_ACC, VMAC_BYP. Only integer consumers accept the concurrent E5 write.
        if floating:
            return value & LOW512
        producer = self.e[5]
        if producer and producer.ins.stage == 5 and producer.ins.dst == number:
            return producer.data
        return value

    def execute(self, packet, op):
        ins, conf = packet.ins, packet.conf
        # VMAC_MOVE. vmov.d always sees the register file, even on an E5 match.
        if ins.name in ("vclr", "vclr.bm"):
            return 0, 0
        if ins.name == "vmov.d":
            return op["ac1"], 0

        # VMAC_ACC. A cleared first input breaks even an undefined bypass dependency.
        first, second = 0, None
        if ins.acc1 is not None and not conf & 1:
            first = self.accumulator(ins.acc1, op["ac1"], ins.floating)
        if ins.acc2 is not None:
            second = self.accumulator(ins.acc2, op["ac2"], ins.floating)
        if first is None or (ins.acc2 is not None and second is None):
            return None, None

        # Section 7. The ISA model checks the mode itself, but has no slot encoding.
        shape = mode(conf)
        if ins.form and (form_for(shape) != ins.form or (shape[0] == 2) != ins.floating):
            return None, None
        args = (conf, packet.x, packet.y, packet.q, first, second, ins.form is not None,
                NEGATE[ins.name.removesuffix(".f")])
        if ins.floating:    # VMAC_FLOAT
            return golden.matrix_float(*args) or (None, None)
        return golden.matrix(*args), 0    # VMAC_INT

    def comb(self, inputs):
        if not self.defined:
            return {}
        if not self.enabled:
            # VMAC_OFF. The explicit (value, mask) on we keeps Ports.expected
            # from masking the other fields, which are all defined in this mode.
            return dict(vwr_o=dict(we=(0, 1), byp=0, stg=0, sel={}, data=0), flag_o={})

        # VMAC_WR, VMAC_YOUNG. Both outputs remain active during a stall.
        write = dict(we=0, byp=None, stg=None, sel=None, data=None)
        for stage in (5, 6):
            packet = self.e[stage]
            if packet and packet.ins.stage == stage:
                write = dict(we=1, byp=0, stg=stage, sel=packet.ins.selection, data=packet.data)
                break
        # VMAC_FP_FLAG. Discarding a write never discards its E7 flags.
        fp = 0
        packet = self.e[7]
        if packet and packet.ins.floating:
            fp = None if packet.flags is None else packet.flags & inputs["cr_i"]["fp_mask"]
        return dict(vwr_o=write, flag_o=dict(fp=fp))

    def step(self, inputs):
        if not inputs["rst_n"]:    # VMAC_RST, PIPE_RST
            self.e = [None] * 8
            self.defined = True
            return
        pipe = inputs["pipe_i"]
        if not self.enabled or not pipe["step"]:    # PIPE_STEP
            return
        op, slot = inputs["op_i"], inputs["t2_i"]
        e1, e3 = self.e[1], self.e[3]
        if e1:    # VMAC_SRC
            e1.conf = inputs["conf_i"]
            e1.x = op["vca"] if e1.ins.form == "wide" else op["vca"] & LOW512
            e1.y, e1.q = op["vcb"], op["vcq"]
        if e3:
            e3.data, e3.flags = self.execute(e3, op)
        # PIPE_CTL, PIPE_EMPTY
        ins = decode(slot["vec"]) if pipe["iss"] and slot["vec_v"] else None
        self.e = [None, Packet(ins) if ins else None] + self.e[1:7]
