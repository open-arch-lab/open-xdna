"""Packet stimulus and end-to-end pin coverage for ct_vcvt."""

from dataclasses import dataclass, field
from itertools import product
import random

import golden
from params import parameter_value
from ct_vcvt_env import OTHER_SLOTS
from ct_vcvt_model import BF16, COUNT, PACK, ROUNDING, SHORT, SRS, WIDTH, Instruction, address_kind, decode, selection


ENABLED = parameter_value("TIER2", 1)
ST_OPS = ("vsrs", "vst.srs", "vpack", "vst.pack", "vconv", "vst.conv", "vfloor")
LD_OPS = ("vlda.ups", "vlda.conv")
ADDR = ("idx_reg", "idx_imm", "post_reg", "post_imm", "2d", "3d")
ADDRESSES = {kind: [ag for ag in range(512) if address_kind(ag) == kind] for kind in ADDR}
F32 = (0, 1, 0x7fff, 0x8000, 0x18000, 0x7fffff, 0x800000, 0x3f800000, 0x3f808000,
       0x3f818000, 0x7f7f7fff, 0x7f7f8000, 0x7f7fffff, 0x7f800000, 0x7f800001, 0x7fc00000)
F16 = (0, 1, 0x7f, 0x80, 0x3f00, 0x3f80, 0x3fc0, 0x4eff, 0x4f00, 0x4f01, 0x7f7f, 0x7f80, 0x7f81, 0x7fc0)
SHIFTS = (0, 1, 2, 7, 8, 15, 16, 23, 24, 30, 31, 32, 33, 47, 48, 58, 59, 60, 61, 62, 63)


def mask(width):
    return (1 << width) - 1


def vector(width, values):
    return sum((value & mask(width)) << (i * width) for i, value in enumerate(values))


def lanes(word, width, count):
    return [(word >> (width * i)) & mask(width) for i in range(count)]


def encode(op, src=0, dst=0, md=0, sgn=0, kind="cm", shift=0, ag=4, unused=0):
    """Encode the D-stage slot. shift names a register, not a shift count."""
    address = ag << 12
    control = (shift << 10) | (md << 9) | (sgn << 8)
    if op in SRS:
        if op == "vsrs":
            address = (dst << 17 | 0xf000) if kind == "x" else (dst << 16 | 0x7000)
        source = (src << 3 | 6) if kind == "bm" else (src << 4 | 2)
        return address | control | source
    if op in PACK:
        if op == "vpack":
            address = dst << 16 | 0xf000
        return address | sgn << 11 | md << 10 | src << 4 | 10
    if op in BF16:
        return (dst << 16 if op == "vconv" else address | 0x400) | src << 3 | 7
    if op == "vfloor":
        source = (1 << 16 | src << 2) if kind == "am" else (src << 3 | unused << 2)
        return dst << 17 | shift << 10 | source | 1
    if op == "vlda.conv":
        return address | 0x200 | dst << 3
    if op == "vlda.ups":
        if kind == "bm":
            return address | control | dst << 3 | 4
        return address | shift << 10 | md << 9 | 0x100 | dst << 4 | sgn << 3
    raise ValueError(op)


def register(rng, kind):
    limit = COUNT[kind]
    return rng.choice((0, limit - 1)) if rng.random() < .35 else rng.randrange(limit)


def forms(op):
    """Source/destination view, size, static sign and addressing suffix."""
    views = {"vsrs": ("cm", "bm", "x"), "vst.srs": ("cm", "bm"),
             "vfloor": ("w", "am"), "vlda.ups": ("cm", "bm")}
    variants = range(2) if op in (*SRS, *PACK, "vlda.ups") else (0,)
    dimensions = ("base", "2d", "3d") if op.startswith(("vst.", "vlda.")) else ("base",)
    return product(views.get(op, ("",)), variants, variants, dimensions)


def random_word(rng, op, form=None):
    kind, md, sgn, dim = form or rng.choice(list(forms(op)))
    ag = rng.choice(ADDRESSES[rng.choice(ADDR[:4]) if dim == "base" else dim])
    shift = rng.randrange(4)
    if op in SRS:
        return encode(op, register(rng, "bm" if kind == "bm" else "cm"),
                      register(rng, "x" if kind == "x" else "w"), md, sgn, kind, shift, ag)
    if op in PACK:
        return encode(op, register(rng, "x"), register(rng, "w"), md, sgn, ag=ag)
    if op in BF16:
        return encode(op, register(rng, "bm"), register(rng, "w"), ag=ag)
    if op == "vfloor":
        return encode(op, register(rng, kind), register(rng, "x"), kind=kind, shift=shift, unused=rng.randrange(2))
    return encode(op, dst=register(rng, kind or "bm"), md=md, sgn=sgn, kind=kind, shift=shift, ag=ag)


def integer_data(rng, width, total, bounds):
    """Mix full words, single active lanes and neighbors of integer limits."""
    count = total // width
    if rng.random() < .2:
        return rng.getrandbits(total)
    pool = [0, 1, -1, 1 << (width - 1), (1 << (width - 1)) - 1]
    pool += [b + delta for b in bounds for delta in (-1, 0, 1)]
    if rng.random() < .2:
        return (rng.choice(pool) & mask(width)) << (width * rng.randrange(count))
    return vector(width, (rng.choice(pool) if rng.random() < .85 else rng.getrandbits(width)
                          for _ in range(count)))


def floating_data(rng, width):
    special = F32 if width == 32 else F16
    style = rng.randrange(5)
    if style == 0:
        return rng.getrandbits(16 * width)
    if style == 1 and width == 32:
        # Both signs, both parities of the retained LSB and all four remainders.
        words = [sign << 31 | rng.randrange(1, 255) << 23 | rng.getrandbits(6) << 17 | odd << 16 | rem
                 for sign, odd, rem in product(range(2), range(2), (0, 0x7fff, 0x8000, 0x8001))]
        rng.shuffle(words)
        return vector(32, words)
    values = [rng.choice(special) | rng.randrange(2) << (width - 1) for _ in range(16)]
    if style == 2:
        values = [0x3f80 << (width - 16)] * 15 + values[:1]
        rng.shuffle(values)
    return vector(width, values)


def source_data(rng, inst, shift, cr):
    if inst.op in BF16:
        return floating_data(rng, 32)
    if inst.op == "vfloor":
        return floating_data(rng, 16)
    if inst.op in PACK:
        width = 8 << inst.mode
        limit = 1 << (width // 2 - int(inst.sgn or cr["pack_sign"]))
        return integer_data(rng, width, 512, (-limit, -limit + 1, 0, limit - 1))
    width = 32 << (inst.mode & 1)
    target = (8, 16, 16, 32)[inst.mode]
    limit = 1 << (target - int(inst.sgn or cr["srs_sign"]))
    distance = shift if shift < 60 else shift - 64
    unit = 1 << max(0, distance)
    edge = limit * unit >> max(0, -distance)
    return integer_data(rng, width, WIDTH[inst.src], (-edge, edge - unit, edge, unit // 2, -unit // 2))


def shift_value(rng):
    return rng.randrange(64) if rng.random() < .5 else rng.choice(SHIFTS)


@dataclass
class Request:
    """A packet carries its two words, optional read data and stage-specific controls."""
    st: int | None = None
    lda: int | None = None
    rs: int | None = None
    raw: int | None = None
    s1: int | None = None
    s7: int | None = None
    cr1: dict = field(default_factory=dict)
    cr7: dict = field(default_factory=dict)
    cr8: dict = field(default_factory=dict)


class Pipeline:
    """Issue one bundle at a time and deliver its operands only at their read stages."""

    def __init__(self, ports, rng):
        self.ports, self.rng = ports, rng
        self.enabled = ports.params["TIER2"]
        self.clear()

    def clear(self):
        self.seq = 0
        self.e = [None] * 9
        self.held = None
        self.written = {}

    def commit(self, outputs):
        """PIPE_WB. Remember the slices written on the preceding advance for E1 reads."""
        self.written.clear()
        for name in ("vwr_a_o", "vwr_u_o"):
            port = outputs[name]
            if port["we"]:
                sel, data = port["sel"], port["data"]
                for part in range(4):
                    if sel["mask"] & (1 << part):
                        self.written[sel["file"], sel["idx"], part] = data & mask(256)
                        data >>= 256

    def control(self, t2, request):
        if request is None:
            # Even a well-formed conversion on an unissued slot must be ignored.
            if self.enabled and self.rng.random() < .5:
                t2.update(st_v=1, lda_v=1, st=random_word(self.rng, self.rng.choice(ST_OPS)),
                          lda=random_word(self.rng, self.rng.choice(LD_OPS)))
            if not self.enabled:
                t2.update(st_v=0, lda_v=0)
            return
        for slot, word in (("st", request.st), ("lda", request.lda)):
            t2[slot + "_v"] = int(word is not None)
            if word is not None:
                t2[slot] = word
            elif self.enabled and self.rng.random() < .4:
                t2[slot] = random_word(self.rng, self.rng.choice(ST_OPS if slot == "st" else LD_OPS))
        for slot, valid in OTHER_SLOTS.items():
            if not self.enabled:
                t2[slot + "_v"] = 0
            if t2[slot + "_v"]:
                while not valid(t2[slot]):
                    t2[slot] = self.rng.getrandbits({"ldb": 16, "mv": 22, "vec": 26}[slot])

    def operands(self, values):
        rng, cr = self.rng, values["cr_i"]
        one, seven, eight = self.e[1], self.e[7], self.e[8]
        if rng.random() < .88:
            cr["rnd"] = rng.choice(ROUNDING)
        if rng.random() < .84:
            cr["sat"] = rng.choice((0, 1, 3))
        for key in ("f2f_mask", "f2i_mask"):
            if rng.random() < .55:
                cr[key] = rng.choice((0, 31, 31, 1 << rng.randrange(5)))
        if one:
            cr.update(one.cr1)
        if seven:
            cr.update(seven.cr7)
        if eight:
            cr.update(eight.cr8)
        shifts = [shift_value(rng) for _ in range(4)]
        if one and one.st is not None:
            inst = decode({"st_v": 1, "st": one.st}, "st")
            if inst.op in (*SRS, "vfloor"):
                index = (one.st >> 10) & 3
                if one.s1 is not None:
                    shifts[index] = one.s1
                values["s1_i"] = shifts[index]
            src = one.rs if one.rs is not None else source_data(rng, inst, values["s1_i"], cr)
            width = WIDTH[inst.src]
            if self.written and one.rs is None:
                sel = selection(inst.src, inst.source)
                parts = [k for k in range(4) if sel["mask"] & (1 << k)]
                slices = lanes(src, 256, width // 256)
                for lane, part in enumerate(parts):
                    key = sel["file"], sel["idx"], part
                    slices[lane] = self.written.get(key, slices[lane])
                src = vector(256, slices)
            values["op_i"]["rs"] = (rng.getrandbits(1024 - width) << width) | src
        if seven and seven.lda is not None:
            inst = decode({"lda_v": 1, "lda": seven.lda}, "lda")
            if inst.op == "vlda.ups":
                index = (seven.lda >> 10) & 3
                values["s7_i"] = shifts[index] if seven.s7 is None else seven.s7
                width = (8, 16, 16, 32)[inst.mode]
                edge = 1 << max(0, (32 << (inst.mode & 1)) - 1 - values["s7_i"])
                values["raw_a_i"] = integer_data(rng, width, 256, (edge, -edge))
            if seven.raw is not None:
                values["raw_a_i"] = seven.raw
        if self.held:
            for key in ("cr_i", "s1_i", "s7_i"):
                values[key] = self.held[key]
            values["op_i"]["rs"] = self.held["op_i"]["rs"]
            if seven and seven.lda is not None:
                values["raw_a_i"] = self.held["raw_a_i"]

    def cycle(self, request=None, step=1, reset=False):
        pipe = dict(step=step, iss=int(request is not None), seq=self.seq if request else self.rng.randrange(16))
        values = self.ports.noise(self.rng, rst_n=int(not reset), pipe_i=pipe)
        self.control(values["t2_i"], request)
        self.operands(values)
        if reset:
            self.clear()
        elif step:
            self.seq = (self.seq + pipe["iss"]) & 15
            self.e = [None, request] + self.e[1:8]
            self.held = None
        else:
            self.held = values
        return values


def rate(rng, choices):
    """Each probability has its own segment boundaries."""
    while True:
        value = rng.choice(choices)
        for _ in range(rng.randint(14, 67)):
            yield value


def slot_stream(rng, operations):
    # Choose the family independently each time. Shuffle its encodings without
    # replacement so even the sign and address variants of vst.srs recur.
    remaining = {op: [] for op in operations}
    while True:
        op = rng.choice(operations)
        if not remaining[op]:
            remaining[op] = list(forms(op))
            rng.shuffle(remaining[op])
        yield random_word(rng, op, remaining[op].pop())


def random_trace(ports, rng):
    store_words, load_words = slot_stream(rng, ST_OPS), slot_stream(rng, LD_OPS)
    pipe = Pipeline(ports, rng)
    advance = rate(rng, (.28, .65, .9, .99, 1, 1))
    issue = rate(rng, (.03, .5, .85, .98, 1, 1, 1))
    stores = rate(rng, (.15, .7, 1, 1, 1))
    loads = rate(rng, (.1, .7, 1, 1, 1))
    resets = 1
    for tick in range(9600):
        if not resets and rng.random() < .012:
            resets = rng.choice((1, 1, 1, 2, 4, rng.randint(5, 9)))
        step = int(rng.random() < next(advance))
        send = rng.random() < next(issue)
        st, lda = rng.random() < next(stores), rng.random() < next(loads)
        packet = None
        if tick and step and send:
            packet = Request(next(store_words) if st and pipe.enabled else None,
                             next(load_words) if lda and pipe.enabled else None)
        outputs = yield pipe.cycle(packet, step, reset=bool(resets))
        if step and not resets:
            pipe.commit(outputs)
        resets = max(0, resets - 1)
    for _ in range(12):
        outputs = yield pipe.cycle()
        pipe.commit(outputs)


def mnemonic(op, kind, md, sgn, dim):
    prefix = op.upper().replace(".", "_") + ("" if dim == "base" else "_" + dim.upper())
    sign = "S" if sgn else "D"
    if op in SRS:
        return f"{prefix}_{sign}{(8 if kind == 'cm' else 16) << md}_S{32 << md}"
    if op in PACK:
        return f"{prefix}_{sign}{4 << md}_{sign}{8 << md}"
    if op == "vlda.ups":
        return f"{prefix}_S{32 << md}_{sign}{(8 if kind == 'cm' else 16) << md}"
    return prefix


EXCLUDED = {
    "PIPE_ISS_1": "No d_pkt.valid input. Only the controller can distinguish an absent D packet.",
    "PIPE_ISS_2": "Neither the issue conditions nor stall requests enter this module.",
    "PIPE_ENV_QUIESCE_1": "There is no quiesce_i. Ordinary core reset has no minimum length.",
}
for rule, count, reason in (
        ("ONCE", 3, "Conversions have no external handshake or side effect before step."),
        ("NO_SPEC", 1, "The LSU owns external accesses. This unit has no transaction interface."),
        ("STALL", 2, "The converter never requests a stall."),
        ("IDLE", 2, "There is no idle_o or outstanding transaction."),
        ("QUIESCE", 3, "There is no quiesce_i or soft-reset protocol.")):
    for index in range(1, count + 1):
        EXCLUDED[f"PIPE_{rule}_{index}"] = reason

COMMON = {
    "PIPE_STEP_1_ONE": "E1 through E11 occupied, one hold and release",
    "PIPE_STEP_1_MANY": "E1 through E11 occupied, consecutive holds and release",
    "PIPE_STEP_2": "An uninterrupted run of advances with an issued packet",
    "PIPE_STEP_3": "Real packets alternate with bubbles over six advances",
    "PIPE_SEQ_1": "Issued sequence wraps from 15 to 0",
    "PIPE_SEQ_2": "Sequence advances by one across an intervening bubble",
    "PIPE_SEQ_3": "First issue after reset has sequence zero",
    "PIPE_CTL_1_HOLD": "Changing non-issued D controls during a hold",
    "PIPE_CTL_1_DRAIN": "Changing non-issued D controls on draining advances",
    "PIPE_EMPTY_1": "At least eleven successive bubbles drain all packets",
    "PIPE_RST_1": "Full pipeline reset, then quiet outputs",
    "PIPE_RST_2": "Reset during a hold, then quiet outputs",
    "PIPE_RST_1_FOUR": "Exactly four reset cycles followed by a quiet restart",
    "PIPE_RST_1_LONG": "More than four reset cycles followed by a quiet restart",
    "PIPE_ENV_STEP_1": "A hold between advancing cycles",
    "PIPE_ENV_STEP_2": "No issue throughout a multi-cycle hold through release",
    "VCVT_ENV_RAW_1": "Changing raw words on successive cycles without a conversion load",
}
ACTIVE = {
    "VCVT_ENV_RS_1": "Nonconstant bits above the E1 source reach a completed conversion",
    "VCVT_DECODE_3": "Unrelated live slots vary while conversions complete",
    "VCVT_SRS_3": "Only the ignored upper half of a bm source would overflow",
    "VCVT_SRS_4": "The E1 SRS controls change in E2 before the result is visible",
    "VCVT_BF16_2": "A finite fp32 rounds to infinity",
    "VCVT_BF16_3": "Nonzero fp32 subnormal",
    "VCVT_BF16_4": "NaN has no retained fraction bits",
    "VCVT_BF16_5": "Signed or unsigned zero",
    "VCVT_BF16_6": "An infinite fp32 input",
    "VCVT_FLOOR_2_HIGH": "Finite scaled input above INT32_MAX",
    "VCVT_FLOOR_2_LOW": "Finite scaled input below INT32_MIN",
    "VCVT_FLOOR_3": "Negative noninteger after scaling, within the output range",
    "VCVT_FLOOR_4": "Nonzero bf16 subnormal",
    "VCVT_FLOOR_5": "NaN input",
    "VCVT_FLOOR_6": "Infinite bf16 input",
    "VCVT_FLOOR_7_W": "Floor reads w",
    "VCVT_FLOOR_7_AM": "Floor reads am",
    "VCVT_UPS_3": "Saturation switches between E7 and E8 on overflow",
    "VCVT_UPS_4": "Shift changes immediately after E7",
    "VCVT_FP32_1": "Distinct random bf16 bit patterns reach the E7 write",
    "VCVT_FLAG_3": "Every flag is clear with no flag producer in its stage",
    "VCVT_WR_2_HIGH": "Write the upper w slice",
    "VCVT_WR_2_LOW": "Write the lower w slice",
    "VCVT_YOUNG_1": "vpack wins over vsrs issued two packets earlier",
    "VCVT_YOUNG_2": "vlda.conv wins over vlda.ups issued two packets earlier",
    "VCVT_CV_1": "Three adjacent converted stores reach consecutive result cycles",
    "VCVT_RST_1": "Conversions in every stage at reset, then no writes or flags",
    "PIPE_EMPTY_2": "The same conversion completes on both sides of a bubble",
    "PIPE_RBW_1": "Read the accumulator in E1 and write it later from the same packet",
    "PIPE_RBW_2": "An adjacent packet reads the older load destination before writeback",
    "PIPE_YOUNGEST_1_A": "E2 wins over E4 for the same w slice",
    "PIPE_YOUNGEST_1_U": "E7 wins over E9 for the same bm half",
    # Additional combinations at boundaries between stages and producers.
    "VCVT_CV_2_BOTH": "Both store buses active across a multi-cycle hold",
    "VCVT_FLAG_3_ALL": "Four different instructions set the four conversion flags together",
    "VCVT_YOUNG_1_OF": "Losing vsrs still signaled overflow in E3",
    "VCVT_YOUNG_2_OF": "Losing vlda.ups still signaled overflow in E8",
    "VCVT_YOUNG_1_BOTH": "Both write ports resolve collisions on the same edge",
    "VCVT_FLOOR_7_UNUSED": "A w source with the unused bit set writes x",
    "VCVT_UPS_3_HOLD": "Overflow in stalled E8 with saturation different from E7",
    "VCVT_RST_1_REUSE": "A new conversion issues immediately after reset and writes back",
    "VCVT_WR_1_BOTH": "Both write ports active while both store buses carry results",
    "VCVT_SRS_3_NEG": "Unsigned destination, a negative source rounds to zero and still overflows",
    "VCVT_YOUNG_1_HELD": "Both younger results held through a multi-cycle double collision",
    "VCVT_YOUNG_1_PAIR": "A second double collision immediately after the stalled pair completes",
    "VCVT_YOUNG_1_NEXT": "Adjacent issue, vpack writes one advance before vsrs",
    "VCVT_YOUNG_2_NEXT": "Adjacent issue, vlda.conv writes one advance before vlda.ups",
    "VCVT_FLAG_2_CHANGE": "The floor mask changes between E1 and E2 on a bit that is set",
    "VCVT_FLAG_3_HELD": "Four nonzero flags remain visible through a hold and release",
    "VCVT_FLAG_3_ZERO": "All flag producers absent one advance after a nonzero flag",
    "VCVT_UPS_2_CHANGE": "Dynamic UPS sign changes after E7 with a negative signed lane",
    "VCVT_BF16_3_NEG_ZERO": "Negative subnormal rounds to negative zero",
    "VCVT_FLOOR_2_EXACT": "Scaled input is exactly INT32_MIN",
    "VCVT_CV_1_MIXED": "Pack and conversion in consecutive E4 results",
}


def bins(point, labels, description):
    for label in labels:
        ACTIVE[f"{point}_{label}"] = f"{description} ({label})"


for op in ST_OPS + LD_OPS:
    bins("VCVT_DECODE_1", sorted({mnemonic(op, *form) for form in forms(op)}), "Completed mnemonic")
    bins("PIPE_ENV_CTL_1", [op.upper().replace(".", "_")], "Legal issued control reaches its output")
for role, kinds in (("SRC", WIDTH), ("DST", ("w", "x", "bm", "cm"))):
    for kind in kinds:
        bins(f"VCVT_DECODE_2_{role}_{kind.upper()}", ("MIN", "MAX"), "Register encoding endpoint")
for operand in ("S1", "S7", "PTR"):
    bins(f"VCVT_DECODE_2_SRC_{operand}", ("MIN", "MAX"), "Source register endpoint")
bins("VCVT_DECODE_1_AG", ADDR, "Addressing form on a completed memory operation")
for kind in ("CM_W", "CM_X", "BM_W"):
    bins(f"VCVT_SRS_1_{kind}", (0, 1), "SRS source and result views by md")
for slot in ("SRS", "UPS"):
    bins(f"VCVT_{slot}_2", [f"{a}_{b}" for a, b in product(range(2), repeat=2)], "Slot sign and CR sign")
bins("VCVT_PACK_1", (8, 16), "Source width")
bins("VCVT_PACK_2", [f"{a}_{b}_{s}" for a, b, s in product(range(2), range(2), range(4))],
     "Slot sign, CR sign and saturation, including destination-only writes at sat=2")
for width in (8, 16):
    bins(f"VCVT_PACK_3_{width}", ("LOW", "HIGH"), "Every lane exercised around the limit")
for rounding, sign in product(ROUNDING, ("POS", "NEG")):
    bins(f"VCVT_BF16_1_R{rounding}_{sign}", ("ZERO", "LESS", "HALF", "MORE"), "Normal input by remainder")
bins("VCVT_FLOOR_1", ("M32", "M1", "0", "1", "31"), "Signed floor shift")
bins("VCVT_UPS_1", range(4), "Expansion mode")
bins("VCVT_FLAG_1", ("SRS", "UPS", "F2F", "F2I"), "A single lane produces the flag")
for name in ("F2F", "F2I"):
    bins(f"VCVT_FLAG_2_{name}", range(5), "One-hot mask isolates one flag bit")
    bits = range(5) if name == "F2F" else (0, 2, 3, 4)
    bins(f"VCVT_FLAG_2_{name}_BLOCK", bits, "A generated flag is masked out")
bins("VCVT_SRS_1_SHIFT", (0, 1, 59, 60, 63), "Change of direction or endpoint shift")
bins("VCVT_UPS_1_SHIFT", (0, 31, 32, 63), "UPS shift boundary")
bins("VCVT_WR_1", ("A2", "A4", "U7", "U9"), "Write enable with stage")
bins("VCVT_CV_2", (4, 6), "Valid store data held through multi-cycle stall and release")
bins("PIPE_OPND_HOLD_1", ("E1", "E7", "E8"), "Multi-cycle hold in an operand read stage")
for duration in ("ONE", "MANY"):
    bins(f"VCVT_WR_1_{duration}", ("A2", "A4", "U7", "U9"), "Write held through release")
    bins("PIPE_WB_1", [duration], "Write held while an E1 reader still sees the old destination")
    bins("PIPE_ENV_OPND_1", [duration], "Live operand held through release and replaced after advance")

OFF = {"VCVT_ENV_OFF_1": "Conversion valids off, other inputs varying",
       "VCVT_OFF_1": "All five outputs entirely zero on every defined cycle"}
POINTS = COMMON | (ACTIVE if ENABLED else OFF)
if ENABLED:
    EXCLUDED.update({name: "Requires TIER2=0, checked in that configuration." for name in OFF})
else:
    for name in ACTIVE:
        base = name.split("_")
        number = next(i for i, part in enumerate(base) if part.isdigit())
        EXCLUDED["_".join(base[:number + 1])] = "TIER2=0 forbids conversion instructions and writes."


EMPTY = Instruction("")


class Beat:
    """An observation. Keep issue and result pins together for later stage lookups."""

    def __init__(self, cycle):
        self.i, self.o = cycle["in"], cycle["out"]
        self.t2, pipe = self.i["t2_i"], self.i["pipe_i"]
        self.reset = not self.i["rst_n"]
        self.step, self.seq = pipe["step"], pipe["seq"]
        self.iss = bool(pipe["iss"] and not self.reset)
        self.st = (decode(self.t2, "st") if self.iss else None) or EMPTY
        self.lda = (decode(self.t2, "lda") if self.iss else None) or EMPTY
        self.a, self.u = self.o["vwr_a_o"], self.o["vwr_u_o"]
        self.flags = self.o["flag_o"]
        self.cr, self.rs = self.i["cr_i"], self.i["op_i"]["rs"]
        self.holds = []

    def quiet(self):
        return not (self.a["we"] or self.u["we"] or any(self.flags.values()))

    def off(self):
        return (self.quiet() and not (self.o["cv4_o"] or self.o["cv6_o"]) and
                all(not (w["byp"] or w["stg"] or w["data"] or any(w["sel"].values())) for w in (self.a, self.u)))


def writes(port, stage, inst):
    return port["we"] and port["stg"] == stage and port["sel"] == inst.select()


def defined(inst, read):
    if inst.op in (*SRS, *PACK) and read.cr["sat"] == 2:
        return False
    return inst.op not in (*BF16, *SRS) or read.cr["rnd"] in ROUNDING


def decode_hits(hit, issued, slot, inst):
    word = issued.t2[slot]
    address = address_kind(word >> 12) if inst.op.startswith(("vst.", "vlda.")) else None
    dim = address if address in ("2d", "3d") else "base"
    kind = inst.dst if slot == "lda" else inst.src
    if inst.op in SRS and inst.dst == "x":
        kind = "x"
    hit("VCVT_DECODE_1_" + mnemonic(inst.op, kind, inst.mode & 1, inst.sgn, dim))
    hit("PIPE_ENV_CTL_1_" + inst.op.upper().replace(".", "_"))
    if address:
        hit("VCVT_DECODE_1_AG_" + address)
        if word >> 18 in (0, 7):
            hit("VCVT_DECODE_2_SRC_PTR_" + ("MAX" if word >> 18 else "MIN"))
    if inst.op in (*SRS, "vfloor", "vlda.ups"):
        index = (word >> 10) & 3
        if index in (0, 3):
            read = "S1" if slot == "st" else "S7"
            hit(f"VCVT_DECODE_2_SRC_{read}_" + ("MAX" if index else "MIN"))
    for role, view, code in (("SRC", inst.src, inst.source), ("DST", inst.dst, inst.dest)):
        if view and code in (0, COUNT[view] - 1):
            end = "MAX" if code else "MIN"
            hit(f"VCVT_DECODE_2_{role}_{view.upper()}_{end}")


def srs_hits(hit, inst, read, later, overflow):
    md = inst.mode & 1
    view = "BM_W" if inst.src == "bm" else "CM_X" if inst.dst == "x" else "CM_W"
    hit(f"VCVT_SRS_1_{view}_{md}")
    cr, shift = read.cr, read.i["s1_i"]
    if shift in (0, 1, 59, 60, 63):
        hit(f"VCVT_SRS_1_SHIFT_{shift}")
    hit(f"VCVT_SRS_2_{inst.sgn}_{cr['srs_sign']}")
    sign = inst.sgn | cr["srs_sign"]
    if (cr["rnd"] != later.cr["rnd"] and cr["sat"] != later.cr["sat"] and
            not inst.sgn and cr["srs_sign"] != later.cr["srs_sign"]):
        hit("VCVT_SRS_4")
    if inst.src == "bm" and not overflow:
        # Classify only the unused half. No expected port value is derived here.
        if golden.srs(inst.mode, sign, cr["sat"], cr["rnd"], shift, read.rs >> 512)[1]:
            hit("VCVT_SRS_3")
    width = 32 << md
    nonzero = [v for v in lanes(read.rs, width, WIDTH[inst.src] // width) if v]
    if len(nonzero) == 1 and overflow:
        hit("VCVT_FLAG_1_SRS")
        if not sign and nonzero[0] == mask(width) and shift in range(1, 60) and cr["rnd"] == 2:
            hit("VCVT_SRS_3_NEG")


def pack_hits(hit, inst, read, boundaries):
    width = 8 << inst.mode
    hit(f"VCVT_PACK_1_{width}")
    # Require every lane to visit both sides and the exact limit under saturation.
    if not read.cr["sat"] or not (inst.sgn or read.cr["pack_sign"]):
        return
    top = (1 << (width // 2 - 1)) - 1
    bottom = -top - int(read.cr["sat"] == 1)
    for name, limit in (("LOW", bottom), ("HIGH", top)):
        seen = boundaries.setdefault((width, name), set())
        for lane, value in enumerate(lanes(read.rs, width, 512 // width)):
            for delta in (-1, 0, 1):
                if value == (limit + delta) & mask(width):
                    seen.add((lane, delta))
        if len(seen) == 3 * (512 // width):
            hit(f"VCVT_PACK_3_{width}_{name}")


def mask_hits(hit, field, control, flags, generated, infinity=False):
    for bit in range(5):
        if generated & ~control & ~flags & (1 << bit):
            hit(f"VCVT_FLAG_2_{field}_BLOCK_{bit}")
    if control.bit_count() == 1:
        bit = control.bit_length() - 1
        # ISA 6.4.2: even an infinity input never sets f2i.Infinity.
        if flags == control or (field == "F2I" and bit == 1 and infinity and not flags):
            hit(f"VCVT_FLAG_2_{field}_{bit}")


def bf16_hits(hit, read, result):
    flags, cr = read.flags["f2f"], read.cr
    values = lanes(read.rs, 32, 16)
    generated = golden.to_bf16(cr["rnd"], read.rs & mask(512))[1]
    mask_hits(hit, "F2F", cr["f2f_mask"], flags, generated)
    if flags and values.count(0x3f800000) == 15:
        hit("VCVT_FLAG_1_F2F")
    for value, converted in zip(values, lanes(result, 16, 16)):
        mag = value & 0x7fffffff
        if 0x800000 <= mag < 0x7f800000:
            sign = "NEG" if value >> 31 else "POS"
            rem = value & 0xffff
            category = "ZERO" if not rem else "LESS" if rem < 0x8000 else "HALF" if rem == 0x8000 else "MORE"
            hit(f"VCVT_BF16_1_R{cr['rnd']}_{sign}_{category}")
            if converted & 0x7fff == 0x7f80:
                hit("VCVT_BF16_2")
        elif 0 < mag < 0x800000:
            hit("VCVT_BF16_3")
            if value >> 31 and converted == 0x8000:
                hit("VCVT_BF16_3_NEG_ZERO")
        elif 0x7f800000 < mag < 0x7f810000:
            hit("VCVT_BF16_4")
        elif not mag:
            hit("VCVT_BF16_5")
        elif mag == 0x7f800000:
            hit("VCVT_BF16_6")


def floor_hits(hit, issued, read, now):
    flags = now.flags["f2i"]
    shift = (read.i["s1_i"] ^ 32) - 32
    if shift in (-32, -1, 0, 1, 31):
        hit("VCVT_FLOOR_1_" + str(shift).replace("-", "M"))
    hit("VCVT_FLOOR_7_" + issued.st.src.upper())
    if issued.st.src == "w" and issued.t2["st"] & 4:
        hit("VCVT_FLOOR_7_UNUSED")
    values = lanes(read.rs, 16, 16)
    generated = golden.floor(read.i["s1_i"], read.rs & mask(256))[1]
    mask_hits(hit, "F2I", read.cr["f2i_mask"], flags, generated, any(v & 0x7fff == 0x7f80 for v in values))
    if flags & read.cr["f2i_mask"] & ~now.cr["f2i_mask"]:
        hit("VCVT_FLAG_2_CHANGE")
    if flags and 0 <= shift < 31 and values.count(0x3f80) == 15:
        hit("VCVT_FLAG_1_F2I")
    for value in values:
        mag = value & 0x7fff
        if mag >= 0x7f80:
            hit("VCVT_FLOOR_6" if mag == 0x7f80 else "VCVT_FLOOR_5")
            continue
        if 0 < mag < 128:
            hit("VCVT_FLOOR_4")
        # Exact integer ratios avoid host floating-point rounding close to int32 limits.
        exponent, fraction = divmod(mag, 128)
        power = max(1, exponent) - 134 + shift
        numerator = (fraction + (128 if exponent else 0)) << max(0, power)
        denominator = 1 << max(0, -power)
        if value >> 15:
            numerator = -numerator
        if numerator >= (denominator << 31):
            hit("VCVT_FLOOR_2_HIGH")
        elif numerator < -(denominator << 31):
            hit("VCVT_FLOOR_2_LOW")
        elif numerator == -(denominator << 31):
            hit("VCVT_FLOOR_2_EXACT")
        elif numerator < 0 and numerator % denominator:
            hit("VCVT_FLOOR_3")


def ups_hits(hit, inst, read, later):
    hit(f"VCVT_UPS_1_{inst.mode}")
    hit(f"VCVT_UPS_2_{inst.sgn}_{read.cr['ups_sign']}")
    width = (8, 16, 16, 32)[inst.mode]
    values = lanes(read.i["raw_a_i"], width, 256 // width)
    if read.i["s7_i"] in (0, 31, 32, 63):
        hit(f"VCVT_UPS_1_SHIFT_{read.i['s7_i']}")
    if (not inst.sgn and read.cr["ups_sign"] != later.cr["ups_sign"] and
            any(value >> (width - 1) for value in values)):
        hit("VCVT_UPS_2_CHANGE")
    if later.flags["ups_of"]:
        if read.cr["sat"] != 2 and bool(read.cr["sat"]) != bool(later.cr["sat"]):
            hit("VCVT_UPS_3")
            if later.holds:
                hit("VCVT_UPS_3_HOLD")
        if sum(bool(v) for v in values) == 1:
            hit("VCVT_FLAG_1_UPS")
    if read.i["s7_i"] != later.i["s7_i"] and read.i["raw_a_i"]:
        hit("VCVT_UPS_4")


def st_result(e, stage):
    """The D word at e[stage] and E1 data at e[stage-1] belong to the same packet."""
    inst = e[stage].st
    if not defined(inst, e[stage - 1]):
        return None
    if stage == 4 and inst.op in ("vst.pack", "vst.conv"):
        return e[0].o["cv4_o"]
    if stage == 6 and inst.op == "vst.srs":
        return e[0].o["cv6_o"]
    if (stage == 2 and inst.op in SHORT) or (stage == 4 and inst.op == "vsrs"):
        if writes(e[0].a, stage, inst):
            return e[0].a["data"]
    return None


def same_through_release(beat, getter):
    return bool(beat.holds) and all(getter(h) == getter(beat) for h in beat.holds)


def write_hits(hit, now, name, stage):
    hit(f"VCVT_WR_1_{name}{stage}")
    if same_through_release(now, lambda beat: beat.a if name == "A" else beat.u):
        length = "ONE" if len(now.holds) == 1 else "MANY"
        hit(f"VCVT_WR_1_{length}_{name}{stage}")


def completed(hit, e, boundaries, varied):
    now = e[0]
    for stage in (2, 4, 6):
        issued, read = e[stage], e[stage - 1]
        inst = issued.st
        result = st_result(e, stage)
        # Even at reserved saturation the register form has a defined write request.
        if inst.op in PACK and (result is not None or
                               (stage == 2 and inst.op == "vpack" and writes(now.a, 2, inst))):
            hit(f"VCVT_PACK_2_{inst.sgn}_{read.cr['pack_sign']}_{read.cr['sat']}")
        if result is None:
            continue
        decode_hits(hit, issued, "st", inst)
        high = read.rs >> WIDTH[inst.src]
        if high and high != mask(1024 - WIDTH[inst.src]):
            varied["rs"].add(high)
            if len(varied["rs"]) > 1:
                hit("VCVT_ENV_RS_1")
        for slot in OTHER_SLOTS:
            if issued.t2[slot + "_v"]:
                varied[slot].add(issued.t2[slot])
        if all(len(varied[slot]) > 1 for slot in OTHER_SLOTS):
            hit("VCVT_DECODE_3")
        if len(read.holds) >= 2 and same_through_release(read, lambda b: (b.rs, b.i["s1_i"], b.cr)):
            hit("PIPE_OPND_HOLD_1_E1")
        if read.holds and e[stage - 2].st.op and read.rs != e[stage - 2].rs:
            if same_through_release(read, lambda b: b.rs):
                hit("PIPE_ENV_OPND_1_" + ("ONE" if len(read.holds) == 1 else "MANY"))
        if inst.op in SRS:
            srs_hits(hit, inst, read, e[stage - 2], e[stage - 3].flags["srs_of"])
        elif inst.op in PACK:
            pack_hits(hit, inst, read, boundaries)
        elif inst.op in BF16:
            bf16_hits(hit, read, result)
        else:
            floor_hits(hit, issued, read, now)
        if inst.dst:
            write_hits(hit, now, "A", stage)
            if inst.dst == "w":
                hit("VCVT_WR_2_HIGH" if now.a["sel"]["mask"] == 2 else "VCVT_WR_2_LOW")
            if e[stage + 1].reset and not issued.holds:
                hit("VCVT_RST_1_REUSE")
        if stage == 2 and inst.op in SHORT and not e[3].iss and e[4].st.op == inst.op:
            if st_result(e[2:], 2) is not None and not e[1].a["we"]:
                hit("PIPE_EMPTY_2")

    for stage, op in ((7, "vlda.conv"), (9, "vlda.ups")):
        issued, read = e[stage], e[stage - 7]
        inst = issued.lda
        if inst.op != op or not writes(now.u, stage, inst) or (stage == 9 and e[1].cr["sat"] == 2):
            continue
        decode_hits(hit, issued, "lda", inst)
        write_hits(hit, now, "U", stage)
        if stage == 7:
            raw = lanes(read.i["raw_a_i"], 16, 16)
            if len(set(raw)) == 16 and any(v >> 15 for v in raw) and any(not v >> 15 for v in raw):
                hit("VCVT_FP32_1")
            for gap in (0, 1):
                source = e[7 - gap].st
                if (source.op == "vconv" and source.source == inst.dest and
                        st_result(e[5 - gap:], 2) is not None and
                        e[6 - gap].rs & mask(512) != now.u["data"]):
                    hit(f"PIPE_RBW_{gap + 1}")
        else:
            ups_hits(hit, inst, read, e[1])
            if len(read.holds) >= 2 and same_through_release(read, lambda b: (b.i["raw_a_i"], b.i["s7_i"], b.cr)):
                hit("PIPE_OPND_HOLD_1_E7")
            if len(e[1].holds) >= 2 and same_through_release(e[1], lambda b: b.cr["sat"]):
                hit("PIPE_OPND_HOLD_1_E8")


def overlapping(hit, e):
    now = e[0]
    if (e[1].st.op not in BF16 and e[2].st.op != "vfloor" and e[3].st.op not in SRS and
            e[8].lda.op != "vlda.ups" and not any(now.flags.values())):
        hit("VCVT_FLAG_3")
        if not e[1].reset and e[3].st.op == "vfloor" and e[1].flags["f2i"]:
            hit("VCVT_FLAG_3_ZERO")
    if (e[1].st.op in BF16 and e[2].st.op == "vfloor" and e[3].st.op in SRS and
            e[8].lda.op == "vlda.ups" and defined(e[1].st, now) and defined(e[3].st, e[2]) and
            now.cr["sat"] != 2 and all(now.flags[k] for k in ("f2f", "f2i", "ups_of", "srs_of"))):
        hit("VCVT_FLAG_3_ALL")
        if same_through_release(now, lambda b: b.flags):
            hit("VCVT_FLAG_3_HELD")

    a_conflict = (e[4].st.op == "vsrs" and e[2].st.op in SHORT and st_result(e, 2) is not None
                  and defined(e[4].st, e[3]))
    u_conflict = (e[9].lda.op == "vlda.ups" and e[7].lda.op == "vlda.conv" and
                  e[1].cr["sat"] != 2 and writes(now.u, 7, e[7].lda))
    if a_conflict:
        if e[2].st.op == "vpack" and e[3].iss:
            hit("VCVT_YOUNG_1")
            if e[1].flags["srs_of"]:
                hit("VCVT_YOUNG_1_OF")
        if e[4].st.dst == "w" and now.a["sel"] == e[4].st.select():
            hit("PIPE_YOUNGEST_1_A")
    if u_conflict:
        if e[8].iss:
            hit("VCVT_YOUNG_2")
            if e[1].flags["ups_of"]:
                hit("VCVT_YOUNG_2_OF")
        if e[9].lda.dst == "bm" and now.u["sel"] == e[9].lda.select():
            hit("PIPE_YOUNGEST_1_U")
    if a_conflict and u_conflict:
        hit("VCVT_YOUNG_1_BOTH")
        if len(now.holds) >= 2 and same_through_release(now, lambda b: (b.a, b.u)):
            hit("VCVT_YOUNG_1_HELD")
        if (not now.holds and len(e[1].holds) >= 2 and e[5].st.op == "vsrs" and
                e[3].st.op in SHORT and st_result(e[1:], 2) is not None and
                e[10].lda.op == "vlda.ups" and e[8].lda.op == "vlda.conv" and
                writes(e[1].u, 7, e[8].lda) and now.a != e[1].a and now.u != e[1].u):
            hit("VCVT_YOUNG_1_PAIR")
    if (e[4].st.op == "vsrs" and e[3].st.op == "vpack" and
            st_result(e, 4) is not None and st_result(e[1:], 2) is not None):
        hit("VCVT_YOUNG_1_NEXT")
    if (e[9].lda.op == "vlda.ups" and e[8].lda.op == "vlda.conv" and e[1].cr["sat"] != 2 and
            writes(now.u, 9, e[9].lda) and writes(e[1].u, 7, e[8].lda)):
        hit("VCVT_YOUNG_2_NEXT")

    active = []
    for stage, stores in ((4, ("vst.pack", "vst.conv")), (6, ("vst.srs",))):
        if e[stage].st.op not in stores or st_result(e, stage) is None:
            continue
        port = f"cv{stage}_o"
        active.append(stage)
        if len(now.holds) >= 2 and same_through_release(now, lambda b: b.o[port]):
            hit(f"VCVT_CV_2_{stage}")
        if (stage == 4 and e[5].st.op in stores and e[5].st.op != e[4].st.op and
                not now.holds and st_result(e[1:], 4) is not None):
            hit("VCVT_CV_1_MIXED")
        if all(e[stage + j].st.op in stores and st_result(e[j:], stage) is not None
               and not e[j].holds and not e[stage + j].holds for j in range(3)):
            hit("VCVT_CV_1")
    if len(active) == 2:
        if len(now.holds) >= 2 and same_through_release(now, lambda b: (b.o["cv4_o"], b.o["cv6_o"])):
            hit("VCVT_CV_2_BOTH")
        if st_result(e, 2) is not None and now.u["we"] and (now.u["stg"] == 7 or e[1].cr["sat"] != 2):
            hit("VCVT_WR_1_BOTH")


def old_then_new(hit, e):
    """Observe a w read while stalled at writeback and another immediately after release."""
    held = e[2]
    if not held.holds or e[3].st.src != "w" or e[2].st.src != "w":
        return
    if not (e[4].st.dst == e[6].st.dst == "w" and
            e[4].st.dest == e[6].st.dest == e[3].st.source == e[2].st.source):
        return
    old, new = st_result(e[4:], 2), st_result(e[2:], 2)
    if old is None or new is None or old == new or st_result(e[1:], 2) is None or st_result(e, 2) is None:
        return
    if (held.rs & mask(256) == old and e[1].rs & mask(256) == new and
            same_through_release(held, lambda b: (b.a, b.rs))):
        hit("PIPE_WB_1_ONE" if len(held.holds) == 1 else "PIPE_WB_1_MANY")


def pipeline_hits(hit, e, depth):
    now = e[0]
    if depth >= 11 and all(b.iss for b in e[1:]) and now.holds:
        if not ENABLED or (now.a["we"] or now.u["we"]):
            hit("PIPE_STEP_1_ONE" if len(now.holds) == 1 else "PIPE_STEP_1_MANY")
    if depth >= 11 and all(not b.holds for b in e[:11]) and any(b.iss for b in e[1:]):
        hit("PIPE_STEP_2")
    if depth >= 6 and all(e[k].iss != e[k + 1].iss for k in range(1, 6)):
        hit("PIPE_STEP_3")
    if depth >= 11 and not any(b.iss for b in e[1:]) and now.quiet():
        hit("PIPE_EMPTY_1")
        if len({b.t2["st"] for b in e[1:]}) > 8 and len({b.t2["lda"] for b in e[1:]}) > 8:
            hit("PIPE_CTL_1_DRAIN")
    if now.holds and depth:
        hit("PIPE_ENV_STEP_1")
        if any(b.t2 != now.holds[0].t2 for b in now.holds):
            hit("PIPE_CTL_1_HOLD")
        if len(now.holds) >= 2 and all(not h.i["pipe_i"]["iss"] and not h.step for h in now.holds):
            hit("PIPE_ENV_STEP_2")


def sample(cycles, hit):
    """e[k] is the issue observed k advances ago. Holds never add a stage."""
    history, holds, boundaries = [], [], {}
    varied = {key: set() for key in ("rs", *OTHER_SLOTS)}
    previous = last_issue = None
    depth = reset_length = 0
    off = True
    for cycle in cycles:
        now = Beat(cycle)
        if previous is not None and previous.reset and now.quiet():
            if full_reset:
                hit("PIPE_RST_1")
            if busy_reset:
                hit("VCVT_RST_1")
            if held_reset:
                hit("PIPE_RST_2")
            if not now.reset and reset_length >= 4:
                hit("PIPE_RST_1_FOUR" if reset_length == 4 else "PIPE_RST_1_LONG")
        if history and not ENABLED:
            off &= now.off()
            if previous.t2 != now.t2 and previous.rs != now.rs and not (now.t2["st_v"] or now.t2["lda_v"]):
                hit("VCVT_ENV_OFF_1")
        if now.reset:
            reset_length += 1
            full_reset = depth >= 11 and all(b.iss for b in history)
            busy_reset = full_reset and all(b.st.op or b.lda.op for b in history)
            held_reset = bool(holds) and not now.step and any(b.iss for b in history)
            history, holds, last_issue, depth = [now] * 11, [], None, 0
        else:
            reset_length = 0
            e = [now] + history
            if not e[7].lda.op and not previous.reset and previous.i["raw_a_i"] != now.i["raw_a_i"]:
                if not (previous.step and e[8].lda.op):
                    hit("VCVT_ENV_RAW_1")
            if not now.step:
                holds.append(now)
            else:
                now.holds, holds = holds, []
                pipeline_hits(hit, e, depth)
                if now.iss:
                    if last_issue is None and now.seq == 0:
                        hit("PIPE_SEQ_3")
                    if last_issue and last_issue.seq == 15 and now.seq == 0:
                        hit("PIPE_SEQ_1")
                    if last_issue and not e[1].iss and now.seq == (last_issue.seq + 1) % 16:
                        hit("PIPE_SEQ_2")
                    last_issue = now
                if ENABLED:
                    completed(hit, e, boundaries, varied)
                    overlapping(hit, e)
                    old_then_new(hit, e)
                history = e[:11]
                depth += 1
        previous = now
    if not ENABLED and off and len(cycles) > 1:
        hit("VCVT_OFF_1")


def write_and_read(ports, delay):
    """Keep the first write visible to a reader until the second one commits."""
    pipe = Pipeline(ports, random.Random(101 + delay))
    yield pipe.cycle(reset=True)
    write = encode("vpack", src=3, dst=23, md=1)
    read = encode("vfloor", src=23, dst=4, kind="w", unused=1)
    initial = Request(write, rs=vector(16, [0x40, 0x3f] * 16), cr1={"sat": 0})
    replace = Request(write, rs=vector(16, [0x80, 0x40] * 16), cr1={"sat": 0})
    yield pipe.cycle(initial)
    yield pipe.cycle()
    old = yield pipe.cycle(replace)
    yield pipe.cycle(Request(read, s1=0, rs=old["vwr_a_o"]["data"]))
    for _ in range(delay):
        yield pipe.cycle(step=0)
    # The next reader takes its data from the actual write at the release edge.
    new = yield pipe.cycle(Request(read, s1=0))
    pipe.commit(new)
    for _ in range(3):
        yield pipe.cycle()


def simultaneous_flags(ports):
    """At t=9 both stores, both writes and four flag sources overlap during a stall."""
    pipe = Pipeline(ports, random.Random(77))
    yield pipe.cycle(reset=True)
    for shift in (31, 63):
        yield pipe.cycle(Request(lda=encode("vlda.ups", kind="bm", shift=1),
                                 raw=1, s7=shift, cr7={"sat": 0}, cr8={"sat": 3}))
    yield pipe.cycle(Request(lda=encode("vlda.conv"), raw=mask(256)))
    yield pipe.cycle(Request(encode("vst.srs", kind="bm"), rs=17, s1=0, cr1={"rnd": 0, "sat": 1}))
    yield pipe.cycle()
    yield pipe.cycle(Request(encode("vst.conv"), rs=0x3f800000, cr1={"rnd": 12}))
    # One negative input, unsigned destination, round toward zero.
    yield pipe.cycle(Request(encode("vst.srs"), rs=mask(32), s1=3,
                             cr1={"srs_sign": 0, "rnd": 2, "sat": 1}))
    yield pipe.cycle(Request(encode("vfloor", kind="am"), rs=0x7f81, s1=0, cr1={"f2i_mask": 4}))
    yield pipe.cycle(Request(encode("vconv"), rs=0x7f800001, cr1={"rnd": 0, "f2f_mask": 4}))
    for _ in range(3):
        yield pipe.cycle(step=0)
    for _ in range(10):
        yield pipe.cycle()


def double_collision(ports):
    """Two pairs contend for exactly the same slices on consecutive advances."""
    pipe = Pipeline(ports, random.Random(123))
    yield pipe.cycle(reset=True)
    for value in (1, 2):
        yield pipe.cycle(Request(lda=encode("vlda.ups", kind="bm", dst=17, shift=1), raw=value, s7=63))
    for value in (0x3f80, 0x7f81):
        yield pipe.cycle(Request(lda=encode("vlda.conv", dst=17), raw=value))
    yield pipe.cycle()
    for value in (256, 511):
        yield pipe.cycle(Request(encode("vsrs", dst=23, sgn=1), rs=value, s1=0, cr1={"rnd": 0, "sat": 1}))
    for value in (1, 2):
        yield pipe.cycle(Request(encode("vpack", dst=23), rs=value, cr1={"sat": 1}))
    for _ in range(3):
        yield pipe.cycle(step=0)
    for _ in range(5):
        yield pipe.cycle()


def directed(ports):
    if not ports.params["TIER2"]:
        return []
    return [("read_old_one", write_and_read(ports, 1)), ("read_old_many", write_and_read(ports, 4)),
            ("simultaneous_flags", simultaneous_flags(ports)), ("double_collision", double_collision(ports))]
