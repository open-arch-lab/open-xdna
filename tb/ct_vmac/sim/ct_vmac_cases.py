"""Pin stimulus and functional coverage for the vec slot."""

import random
from dataclasses import dataclass, replace

from params import parameter_value
from ct_vmac_model import LOW512, decode, form_for, mode


ENABLED = parameter_value("TIER2", 1)
FORMS = ("dense", "narrow", "wide")
# ISA 7.1.2. Each count is the number of variants for (amode, bmode).
VARIANTS = {(0, 0): 2, (0, 1): 6, (0, 2): 2, (0, 3): 2,
            (1, 0): 2, (1, 2): 3, (1, 3): 6, (2, 3): 3}
MODES = [(a, b, v) for (a, b), count in VARIANTS.items() for v in range(count)]
INT_MODES, FP_MODES = MODES[:-3], MODES[-3:]
COMPLEX = ((1, 0, 1), (1, 3, 4))
INT_PRODUCT = ("vmul", "vnegmul", "vmac", "vmsc", "vnegmac", "vnegmsc",
               "vaddmac", "vaddmsc", "vsubmac", "vsubmsc")
ACC = ("vadd", "vsub", "vnegadd", "vnegsub", "vneg")
FP_PRODUCT = tuple(name + ".f" for name in ("vmul", "vnegmul", "vmac", "vmsc", "vaddmac", "vaddmsc"))
FP_ACC = tuple(name + ".f" for name in ACC)
MOVES = ("vclr", "vclr.bm", "vmov.d")
PRODUCT = INT_PRODUCT + FP_PRODUCT
INTEGER = INT_PRODUCT + ACC
FLOAT = FP_PRODUCT + FP_ACC
PLAIN = ACC + FP_ACC + MOVES


def encode(name, dst, first=0, second=0, form="dense", left=4, right=0, control=0):
    """Assemble the 26-bit slot. For dual MACs dst is also acc1."""
    if name == "vmov.d":
        return first << 17 | 0xf000 | dst << 4
    if name == "vclr":
        return 0xf008 | dst << 4
    if name == "vclr.bm":
        return 0x1ff001 | dst << 3
    word = control << 21
    if name == "vneg":
        return word | first << 17 | 0x1f004 | dst << 4
    if name == "vneg.f":
        return word | first << 16 | 0xf001 | dst << 3
    if name in ACC:
        signs = {"vadd": 0, "vsub": 8, "vnegadd": 12, "vnegsub": 4}
        return word | first << 17 | 0xe000 | second << 8 | dst << 4 | signs[name]
    if name in FP_ACC:
        signs = {"vadd.f": 2, "vsub.f": 6, "vnegadd.f": 0x8006, "vnegsub.f": 0x8002}
        return word | first << 16 | second << 8 | dst << 3 | signs[name]

    if form != "dense":
        right += 12
    if form == "wide":
        left += 10
    word |= left << 12 | right << 8
    if name in INT_PRODUCT:
        if name in ("vmul", "vnegmul"):
            first = 15
        if name.startswith(("vadd", "vsub")):
            first, dst = dst, second
            word |= 1 << 16
        signs = {"vmul": 0, "vnegmul": 8, "vmac": 0, "vmsc": 8, "vnegmac": 12, "vnegmsc": 4,
                 "vaddmac": 0, "vaddmsc": 4, "vsubmac": 8, "vsubmsc": 12}
        return word | first << 17 | dst << 4 | signs[name]
    if name in ("vmul.f", "vnegmul.f"):
        first = 31
    if name.startswith("vadd"):
        first, dst = dst, second
        word |= 2
    negative = name in ("vnegmul.f", "vmsc.f", "vaddmsc.f")
    return word | first << 16 | dst << 3 | 1 | negative << 2


def config(shape):
    a, b, variant = shape
    return a << 1 | b << 3 | variant << 5


def widths(shape):
    a, b, _ = shape
    if (a, b) == (1, 0):
        return 32, 16
    return (8, 8, 16, 16)[b], (4, 8, 8, 16)[b]


def splat(value, width, bits=512):
    return value * (((1 << bits) - 1) // ((1 << width) - 1))


def lanes(rng, width, bits=512, floating=False):
    """Mix arbitrary bits, signed limits, small values and powers of two with neighbors."""
    kind = rng.randrange(6)
    if not kind:
        return rng.getrandbits(bits)
    sign = 1 << (width - 1)
    fp = (0, 1, 0x007fffff, 0x00800000, 0x3f800000, 0x7f7fffff,
          0x7f800000, 0x7f800001, 0x7fc10000, 0x7fffffff)
    result = 0
    for low in range(0, bits, width):
        if floating and width <= 32 and kind <= 2:
            value = (rng.choice(fp) >> (32 - width)) | rng.choice((0, sign))
        elif kind == 3:
            value = rng.choice((0, 1, -1, sign, sign - 1))
        elif kind == 4:
            value = rng.choice((-1, 1)) * (1 << rng.randrange(width)) + rng.randint(-2, 2)
        else:
            value = rng.getrandbits(rng.randint(1, width)) * rng.choice((-1, 1))
        result |= (value & (2 * sign - 1)) << low
    return result


@dataclass
class Request:
    word: int
    conf: int
    x: int | None = None
    y: int | None = None
    q: int | None = None
    first: int | None = None
    second: int | None = None
    mask: int | None = None

    @property
    def ins(self):
        return decode(self.word)


def random_request(rng, names, hot):
    name = rng.choice(names)
    fp = name in FLOAT or name == "vclr.bm"

    def reg():
        idx = rng.choice(hot) if rng.random() < 0.65 else rng.randrange(9)
        return 2 * idx + rng.randrange(2) if fp else idx

    dst, first, second = reg(), reg(), reg()
    control = rng.randrange(32)
    conf = rng.getrandbits(32)
    if name not in PRODUCT:
        if name in ACC and rng.random() < 0.9:
            conf &= ~4
        return Request(encode(name, dst, first, second, control=control), conf)

    # Choose legal shapes directly so dense modes are as common as sparse ones.
    # Also exercise mismatches, unlisted modes and FP narrow (no legal mode).
    if rng.random() < 0.91:
        shape = rng.choice(FP_MODES if fp else INT_MODES)
        form = form_for(shape)
        conf = (conf & ~0xfe) | config(shape)
        if fp and rng.random() < 0.14:
            form = "narrow"
    else:
        shape = mode(conf)
        form = rng.choice(FORMS)
    if rng.random() < 0.6:
        conf &= ~0x401
    if shape in COMPLEX and rng.random() < 0.5:
        conf = (conf & ~0xff0000) | rng.choice((10, 160, 80, 250, 156, 198)) << 16
    left = rng.randrange(2, 6) if form == "wide" else rng.randrange(12)
    right = rng.randrange(12 if form == "dense" else 4)
    word = encode(name, dst, first, second, form, left, right, control)
    wx, wy = (16, 16) if fp else widths(shape)
    x = lanes(rng, wx, 1024 if form == "wide" else 512, fp)
    if form != "wide":
        x |= rng.getrandbits(512) << 512
    y = x & LOW512 if form != "wide" and left == right else lanes(rng, wy, 512, fp)
    q = rng.getrandbits(128)
    if form != "dense" and rng.random() < 0.45:
        q = sum(rng.choice((3, 5, 6, 9, 10, 12)) << i for i in range(0, 128, 4))
    return Request(word, conf, x, y, q)


class Driver:
    """Carry one request through E1, E3 and E7. CM reads precede actual writes."""

    def __init__(self, ports, rng):
        self.ports, self.rng = ports, rng
        self.enabled = ports.params["TIER2"]
        self.cm = [rng.getrandbits(1024) for _ in range(9)]
        self.seq = 0
        self.e = [None] * 8
        self.held = None

    def read(self, number, bm):
        if not bm:
            return self.cm[number]
        half = self.cm[number >> 1] >> (512 * (number & 1)) & LOW512
        return half | self.rng.getrandbits(512) << 512

    def operands(self, values):
        op, cr = values["op_i"], values["cr_i"]
        e1, e3, e7 = self.e[1], self.e[3], self.e[7]
        if e1:
            values["conf_i"] = e1.conf
            for key, value in (("vca", e1.x), ("vcb", e1.y), ("vcq", e1.q)):
                if value is not None:
                    op[key] = value
        if e3:
            for key, number, override in (("ac1", e3.ins.acc1, e3.first), ("ac2", e3.ins.acc2, e3.second)):
                if number is not None:
                    op[key] = self.read(number, e3.ins.bm) if override is None else override
        if e7 and e7.mask is not None:
            cr["fp_mask"] = e7.mask
        elif self.rng.random() < 0.4:
            cr["fp_mask"] = self.rng.choice((0, 31, 31, 31))

    def commit(self, write):
        if not write["we"]:
            return
        sel = write["sel"]
        index = sel["idx"]
        if sel["mask"] == 15:
            self.cm[index] = write["data"]
        else:
            shift = 512 if sel["mask"] == 12 else 0
            self.cm[index] &= ~(LOW512 << shift)
            self.cm[index] |= (write["data"] & LOW512) << shift

    def beat(self, request=None, *, step=True, other=False, reset=False):
        """A step with no request inserts a bubble, or issues a non-vec packet."""
        rng = self.rng
        issue = step and (request is not None or other)
        pipe = dict(step=int(step), iss=int(issue), seq=self.seq if issue else rng.randrange(16))
        values = self.ports.noise(rng, rst_n=int(not reset), pipe_i=pipe)
        slot = values["t2_i"]
        if issue:
            slot.update(lda_v=0, ldb_v=0, st_v=0, mv_v=0, vec_v=int(request is not None))
            if request:
                slot["vec"] = request.word
        elif not self.enabled:
            slot["vec_v"] = 0

        if not reset:
            if self.held is None:
                self.operands(values)
            else:
                values.update(self.held)
        actual = yield values
        if reset:
            self.seq = 0
            self.e = [None] * 8
            self.held = None
        elif step:
            self.commit(actual["vwr_o"])
            self.seq = (self.seq + issue) & 15
            self.e = [None, request] + self.e[1:7]
            self.held = None
        else:
            self.held = {k: values[k] for k in ("op_i", "conf_i", "cr_i")}
        return actual["vwr_o"]


def random_trace(ports, rng):
    driver = Driver(ports, rng)
    yield from driver.beat(reset=True)
    reset_left = 0
    for tick in range(9000 if driver.enabled else 5000):
        # Independent runs of high/low issue density, progress and vec occupancy.
        if tick % 89 == 0:
            p_step = rng.choice((0.35, 0.72, 0.95, 1.0, 1.0))
        if tick % 137 == 0:
            p_issue = rng.choice((0.08, 0.65, 0.93, 1.0, 1.0, 1.0))
        if tick % 67 == 0:
            p_vec = rng.choice((0.5, 0.95, 1.0, 1.0, 1.0))
            hot = rng.sample(range(9), rng.choice((1, 2, 3, 9)))
            names = rng.choice((INTEGER, FLOAT, MOVES, PRODUCT, INTEGER + FLOAT + MOVES,
                                INTEGER + FLOAT + MOVES, INT_PRODUCT))
        if not reset_left and rng.random() < 0.009:
            reset_left = rng.choice((1, 1, 1, 2, 4, 5, 8))
        step = rng.random() < p_step
        issue = step and rng.random() < p_issue
        request = None
        if issue and driver.enabled and rng.random() < p_vec:
            request = random_request(rng, names, hot)
        write = yield from driver.beat(request, step=step, other=issue, reset=bool(reset_left))
        if reset_left:
            reset_left -= 1
        elif step and rng.random() < 0.3:
            # Background register traffic supplies fresh accumulator lane patterns.
            data = lanes(rng, rng.choice((32, 64)), 1024, rng.random() < 0.3)
            idx = rng.randrange(9)
            if not write["we"] or write["sel"]["idx"] != idx:
                driver.cm[idx] = data
    for _ in range(12):
        yield from driver.beat()


def pack_lanes(values, width):
    return sum(value << (i * width) for i, value in enumerate(values))


def power(exponent):
    """Positive normal bfloat16 power of two."""
    return (exponent + 127) << 7


def reductions():
    """ISA 7.2.3. Replicate one dot product across all 16 result lanes."""
    def dot(terms, *, name="vmul.f", acc=0, mask=31, elem=False):
        depth = 2 if elem else 8
        terms = terms + [(0, 0)] * (depth - len(terms))
        if elem:
            x = pack_lanes([a for a, _ in terms for _ in range(16)], 16)
        else:
            x = pack_lanes([a for a, _ in terms] * 4, 16)
        y = pack_lanes([b for _, b in terms for _ in range(32 // depth)], 16)
        return Request(encode(name, 0, 2), 0x3c if elem else 0x1c, x, y,
                       first=splat(acc, 32), mask=mask)

    def add(first, second=0, name="vadd.f"):
        return Request(encode(name, 0, 2, 4), 0, first=splat(first, 32), second=splat(second, 32), mask=31)

    one = power(0)
    tiny = (power(-64), power(-64))
    invalid = (0x7f80, 0)
    huge = (0x7f7f, 0x7f7f)
    yield "SUBNORMAL_MAC", dot([(1, 0x7f00)], name="vmac.f", acc=0x3c800002, elem=True)
    yield "ROUND_TO_NORMAL", dot([tiny] * 4 + [(0x8000 | power(-75), power(-76))])
    for gap in (23, 24):
        yield f"CANCEL_{gap}", dot([(one, one), (0xbf80, one), (power(-gap), one),
                                   (0x8000 | power(-gap), one)])
    for label, opposite in (("EXACT", 0xbf800000), ("LOSS", 0xbf7fffff)):
        yield f"ADD_{label}", add(0x3f800000, opposite)
        yield f"MAC_{label}", dot([(one, one)], name="vmac.f", acc=opposite)
    yield "NAN_KEEP", dot([invalid] + [tiny] * 5)
    yield "NAN_CLEAR", dot([invalid] + [tiny] * 3)
    yield "NAN_ADD", add(0x7fffffff, 0xff800001)
    yield "NAN_SUB", add(0x7fc30001, 0x7f800000, "vsub.f")
    yield "NAN_NEG", add(0x7fffffff, name="vneg.f")
    yield "MASK_INF", dot([huge], mask=2)
    yield "MASK_HUGE", dot([huge], mask=16)
    yield "INVALID", dot([invalid])
    yield "OVERFLOW", dot([huge])
    yield "UNDERFLOW", dot([(0x80, 0x80)])
    yield "ZERO", dot([(0, one)])
    yield "SUBNORMAL_PAIR", dot([(1, 1)])
    yield "NORMAL", dot([(one, one)])
    yield "MASK_TINY", dot([(0x80, 0x80)], mask=8)
    yield "INF_SUM", add(0x7f800000, 0xff800000)
    yield "MAX_FINITE", add(0x7f7fffff)
    yield "ABOVE_MAX", add(0x7f7fffff, 0x73800000)
    yield "BELOW_NORMAL", add(0x00800000, 0x80000001)
    yield "MIN_NORMAL", add(0x00800000)
    for gap in (0, 23, 24, 25, 200):
        yield f"GAP_{gap}", add(0x3f800000 if gap < 200 else 0x71800000,
                                (127 - gap if gap < 200 else 27) << 23)


REDUCTIONS = dict(reductions())


def suffix(name):
    return name.upper().replace(".", "_")


def shape_id(shape):
    return "".join(map(str, shape))


def decode_point(name, form):
    if form:
        return f"VMAC_DECODE_1_{suffix(name)}_{form.upper()}"
    return f"VMAC_DECODE_2_{suffix(name)}"


def reduction_point(label):
    if label.startswith("GAP"):
        return f"VMAC_FLOAT_10_{label}"
    if label in ("MAX_FINITE", "ABOVE_MAX", "BELOW_NORMAL", "MIN_NORMAL"):
        return f"VMAC_FLOAT_9_{label}"
    return f"VMAC_FLOAT_2_{label}"


def instruction_points():
    points = {
        "VMAC_SRC_1_X": "A defined product reads X in E1",
        "VMAC_SRC_1_Y": "A defined sparse product reads both halves of Y in E1",
        "VMAC_SRC_2": "Dense product with nontrivial Q noise",
        "VMAC_ACC_2_LOW": "Read a low BM half at E3",
        "VMAC_ACC_2_HIGH": "Read a high BM half at E3",
        "VMAC_BYP_2_FIRST": "Only acc1 matches with two sources",
        "VMAC_BYP_2_SECOND": "Only acc2 matches with two sources",
        "VMAC_BYP_2_BOTH": "Both active sources match",
        "VMAC_BYP_3_FP": "A floating reader sees the old BM half on a CM match",
        "VMAC_BYP_3_MOVE": "vmov.d reads the old value on a CM match",
        "VMAC_BYP_4": "E5 writes a different CM from both E3 sources",
        "VMAC_BYP_5": "A bypass spans a stall and the release edge",
        "VMAC_BYP_5_CHAIN": "Two successive acc1 bypasses with a common CM",
        "VMAC_BYP_2_ZERO": "zero_acc discards matching acc1 while acc2 is forwarded",
        "VMAC_BYP_2_UNDEFINED": "zero_acc breaks dependency on an undefined E5 result",
        "VMAC_FLOAT_3": "Nonzero subnormal bf16 participates in a multiply-add",
        "VMAC_FLOAT_4_SIGN": "Negative NaN result",
        "VMAC_FLOAT_4_PAYLOAD": "NaN retains a nontrivial payload",
        "VMAC_FLOAT_5": "Sum of positive and negative infinity",
        "VMAC_FLOAT_6": "Infinity times zero",
        "VMAC_FLOAT_7": "Exact cancellation of nonzero terms",
        "VMAC_FLOAT_8": "Rounding carries into the next exponent",
        "VMAC_FLOAT_6_UNSELECTED": "Sparse mask excludes every Inf times zero",
        "VMAC_FLOAT_6_OVERFULL": "Overfull groups suppress Inf times zero",
        "VMAC_FLOAT_6_SELECTED": "One bit of a pair selects Inf times zero",
        "VMAC_FP_FLAG_1_UNION": "Multiple lanes raise all five flags together",
        "VMAC_FP_FLAG_2": "E7 enables a raised flag disabled in E6",
        "VMAC_FP_FLAG_2_CLEAR": "Identical overflows with full then empty E7 mask",
        "VMAC_FP_FLAG_2_VCLR": "BM clear immediately after a flagged operation",
        "VMAC_FP_FLAG_3": "Nonzero flags survive a discarded FP write",
        "VMAC_FP_FLAG_3_STALL": "The discarded producer holds nonzero flags through an E7 stall",
        "VMAC_WR_1_INT": "Integer writes on adjacent clocks",
        "VMAC_WR_1_FP": "Floating writes on adjacent clocks",
        "VMAC_YOUNG_1": "Adjacent floating and integer issues collide at E6/E5",
        "VMAC_YOUNG_1_DISTINCT": "Younger CM wins even with different indices",
        "VMAC_YOUNG_1_HELD": "E5/E6 collision held for several clocks",
        "VMAC_RST_1": "Reset with vec instructions in every stage, observe the flush",
        "VMAC_DECODE_3_BAD_INT": "Unlisted integer shape still writes its destination",
        "VMAC_DECODE_3_BAD_FP": "Unlisted floating shape still writes its destination",
        "VMAC_DECODE_3_WRONG_FORM": "Listed shape paired with the wrong form",
        "VMAC_DECODE_3_BAD_ACC": "Integer accumulator with amode 2 or 3",
    }
    for name in PRODUCT + PLAIN:
        for form in FORMS if name in PRODUCT else (None,):
            points[decode_point(name, form)] = f"{name} {form or ''} reaches its write port"
    for field in ("CM_DST", "BM_DST", "CM_ACC1", "CM_ACC2", "BM_ACC1", "BM_ACC2",
                  "X_LEFT", "Y_LEFT", "X_RIGHT", "QX", "CONF"):
        for end in ("MIN", "MAX"):
            points[f"VMAC_DECODE_3_{field}_{end}"] = f"{end} register number for {field}"
    for field in ("VCA", "AC1", "AC2"):
        points[f"VMAC_ENV_HIGH_1_{field}"] = f"Nontrivial upper bits of {field} on a half-width read"
    for source in (1, 2):
        for stage in (1, 2):
            points[f"VMAC_ACC_1_AC{source}_E{stage}"] = f"ac{source} differs between E{stage} and E3"
    for name in INTEGER + ("vclr", "vmov.d"):
        points[f"VMAC_BYP_1_{suffix(name)}"] = f"Forward a {name} write to an integer reader two packets later"
    for shape in INT_MODES:
        for signs in range(4):
            points[f"VMAC_INT_1_{shape_id(shape)}_{signs:02b}"] = f"{shape} with sgn_x,sgn_y={signs:02b}"
        if form_for(shape) != "dense":
            for pattern in range(16):
                points[f"VMAC_INT_4_{shape_id(shape)}_{pattern:X}"] = f"{shape} selects {pattern:04b} in every group"
    for limit in ("MIN", "MAX"):
        for signed in ("SIGNED", "UNSIGNED"):
            points[f"VMAC_INT_2_{signed}_{limit}"] = f"All {signed} operands at {limit}"
    for name in INTEGER:
        for bits in range(32):
            points[f"VMAC_INT_3_{suffix(name)}_{bits:05b}"] = f"{name} sub2..0,shift16,zero_acc={bits:05b}"
    for shape in COMPLEX:
        for bit in range(8):
            points[f"VMAC_INT_5_{shape_id(shape)}_{bit}"] = f"{shape} with only sub_mask bit {bit} set"
    for width in (32, 64):
        points[f"VMAC_INT_6_{width}"] = f"Positive carry out of a {width}-bit lane"
    for field in ("SRC", "DST", "CLR_CM", "CLR_BM"):
        for reg in range(18 if field == "CLR_BM" else 9):
            points[f"VMAC_MOVE_1_{field}_{reg}"] = f"Move or clear {field} number {reg}"
    for shape in FP_MODES:
        points[f"VMAC_FLOAT_1_{shape_id(shape)}"] = f"Floating mode {shape}"
    for label in REDUCTIONS:
        points[reduction_point(label)] = f"Floating reduction {label} at writeback and E7"
    for flag in (1, 2, 4, 8, 16):
        points[f"VMAC_FP_FLAG_1_{flag}"] = f"E7 shows only flag {flag}"
    for stage in (5, 6):
        points[f"VMAC_WR_2_E{stage}"] = f"Hold E{stage} write for multiple cycles"
    return points


# PIPE_ISS concerns the controller's D-valid and stall conditions, neither is
# visible here. The issue/step and sequence checks are part of PIPE_ENV_STEP.
EXCLUDED = {
    "PIPE_ISS_1": "No D packet valid input. iss=0 alone does not distinguish an absent packet.",
    "PIPE_ISS_2": "No D packet valid input or stall request input/output.",
    "PIPE_RBW_1": "Only the vec slot is executed. There is no second slot in this unit.",
}
for rule, count, reason in (
    ("ONCE", 3, "No external transactions."),
    ("NO_SPEC", 1, "No speculative external requests."),
    ("STALL", 2, "No stall output."),
    ("IDLE", 2, "No idle output."),
    ("QUIESCE", 3, "No quiesce input or external transactions."),
):
    for number in range(1, count + 1):
        EXCLUDED[f"PIPE_{rule}_{number}"] = reason


POINTS = {
    "PIPE_STEP_2": "Consecutive advances with real issues",
    "PIPE_STEP_3": "Real issues alternate with bubbles",
    "PIPE_SEQ_1": "Issued sequence wraps from 15 to 0",
    "PIPE_SEQ_2": "A bubble consumes no sequence number",
    "PIPE_SEQ_3": "First issue after reset uses sequence 0",
    "PIPE_CTL_1_DRAIN": "Random active vec bits ignored on bubble advances",
    "PIPE_CTL_1_HOLD": "Changing D controls ignored while stalled",
    "PIPE_EMPTY_1": "At least eleven consecutive bubbles drain live work",
    "PIPE_RST_1": "Reset with all eleven stages occupied",
    "PIPE_RST_2": "Reset while stalled",
    "PIPE_ENV_STEP_1": "A stall interrupts advancing packets",
    "PIPE_ENV_STEP_2": "Several consecutive non-advancing clocks before release",
    "PIPE_ENV_CTL_1": "An issued control word for each supported vec operation and form, plus non-vec",
    "PIPE_ENV_QUIESCE_1_FOUR": "Reset for exactly four clocks",
    "PIPE_ENV_QUIESCE_1_LONG": "Reset for more than four clocks",
}
for length in ("ONE", "MANY"):
    POINTS[f"PIPE_STEP_1_{length}"] = f"Full E1..E11 pipeline stalled for {length} clocks"
if ENABLED:
    POINTS.update(instruction_points())
    POINTS.update({
        "PIPE_EMPTY_2": "Same instruction on both sides of a bubble",
        "PIPE_RBW_2": "Adjacent vmov.d reader sees the old CM before the E5 write",
        "PIPE_YOUNGEST_1": "Younger CM and older BM target overlapping slices",
    })
    for length in ("ONE", "MANY"):
        for stage in (5, 6):
            POINTS[f"PIPE_WB_1_E{stage}_{length}"] = f"Read old CM throughout a {length} cycle E{stage} write stall"
        POINTS[f"PIPE_ENV_OPND_1_{length}"] = f"Hold operands for {length} clocks, change after release"
    POINTS["PIPE_WB_1_REUSE"] = "Read old data on release and the new slice one advance later"
    for stage in (1, 3, 7):
        POINTS[f"PIPE_OPND_HOLD_1_E{stage}"] = f"E{stage} read stalled for multiple clocks"
    EXCLUDED.update(VMAC_ENV_OFF_1="Requires TIER2=0.", VMAC_OFF_1="Requires TIER2=0.")
else:
    POINTS.update(VMAC_ENV_OFF_1="Other inputs vary while vec_v stays zero",
                  VMAC_OFF_1="Every defined output bit stays zero on every clock")
    for name in instruction_points():
        # Keep the rule and its first numeric component, e.g. VMAC_FP_FLAG_2.
        parts = name.split("_")
        end = next(i for i, part in enumerate(parts) if part.isdigit())
        EXCLUDED["_".join(parts[:end + 1])] = "VMAC_ENV_OFF forbids issuing vec instructions."
    for name in ("PIPE_EMPTY_2", "PIPE_RBW_2", "PIPE_YOUNGEST_1", "PIPE_WB_1",
                 "PIPE_ENV_OPND_1", "PIPE_OPND_HOLD_1"):
        EXCLUDED[name] = "With TIER2=0 there is no vec reader or writer."


class Beat:
    """One advancing cycle, with the preceding stall cycles at the same stages."""

    def __init__(self, cycle, stalls):
        self.inputs = cycle["in"]
        self.pipe = self.inputs["pipe_i"]
        self.slot = self.inputs["t2_i"]
        self.op = self.inputs["op_i"]
        self.mask = self.inputs["cr_i"]["fp_mask"]
        self.write = cycle["out"]["vwr_o"]
        self.fp = cycle["out"]["flag_o"]["fp"]
        self.stalls = stalls
        self.issued = self.pipe["iss"]
        self.ins = decode(self.slot["vec"]) if self.issued and self.slot["vec_v"] else None
        self.visible = False    # assigned after following this issue to its writeback
        self.forwarded_first = False
        self.defined = False

    def writes(self, ins):
        w = self.write
        return w["we"] and w["sel"] == ins.selection and w["stg"] == ins.stage

    def held_write(self):
        return self.write["we"] and all(c["out"]["vwr_o"] == self.write for c in self.stalls)


def defined(ins, conf):
    shape = mode(conf)
    if ins.form:
        return shape in (FP_MODES if ins.floating else INT_MODES) and form_for(shape) == ins.form
    return ins.name not in ACC or shape[0] < 2


def noisy(bits, width):
    return bits not in (0, (1 << width) - 1)


def registers(hit, ins, word):
    def ends(field, number, maximum, minimum=0):
        if number == minimum:
            hit(f"VMAC_DECODE_3_{field}_MIN")
        if number == maximum:
            hit(f"VMAC_DECODE_3_{field}_MAX")

    prefix, maximum = ("BM", 17) if ins.bm else ("CM", 8)
    ends(prefix + "_DST", ins.dst, maximum)
    ends(prefix + "_ACC1", ins.acc1, maximum)
    ends(prefix + "_ACC2", ins.acc2, maximum)
    if ins.name not in MOVES:
        ends("CONF", word >> 21, 31)
    if ins.form:
        if ins.form == "wide":
            ends("Y_LEFT", ins.left, 5, 2)
        else:
            ends("X_LEFT", ins.left, 11)
        if ins.form == "dense":
            ends("X_RIGHT", ins.right, 11)
        else:
            ends("QX", ins.right, 3)
    if ins.name == "vmov.d":
        hit(f"VMAC_MOVE_1_SRC_{ins.acc1}")
        hit(f"VMAC_MOVE_1_DST_{ins.dst}")
    if ins.name in ("vclr.bm", "vclr"):
        hit(f"VMAC_MOVE_1_CLR_{prefix}_{ins.dst}")


def sparse_mask(shape, pattern, pair=3):
    """For 16-bit elements either bit of the pair selects the element."""
    if shape[1] == 3:
        byte = sum(pair << (2 * i) for i in range(4) if pattern >> i & 1)
        return splat(byte, 8, 128)
    return splat(pattern, 4, 128)


def limit(width, signed, maximum):
    if signed:
        return (1 << (width - 1)) - int(maximum)
    return (1 << width) - 1 if maximum else 0


def sample_integer(hit, ins, conf, src, acc, data, bypass):
    shape = mode(conf)
    key = shape_id(shape)
    controls = (conf >> 9 & 30) | (conf & 1)
    hit(f"VMAC_INT_3_{suffix(ins.name)}_{controls:05b}")
    width = 32 << shape[0]
    if ins.name == "vadd" and not controls and not bypass:
        mask = (1 << width) - 1
        if (acc["ac1"] & mask) + (acc["ac2"] & mask) > mask and (data & mask) < (acc["ac1"] & mask):
            hit(f"VMAC_INT_6_{width}")
    if not ins.form:
        return
    signs = conf >> 8 & 3
    hit(f"VMAC_INT_1_{key}_{signs:02b}")
    if ins.name == "vmac" and ins.form == "dense" and not bypass and not controls and signs in (0, 3):
        wx, wy = widths(shape)
        for maximum in (True, False):
            if (src["vca"] & LOW512 == splat(limit(wx, signs, maximum), wx)
                    and src["vcb"] == splat(limit(wy, signs, maximum), wy)
                    and acc["ac1"] == splat(limit(width, signs, maximum), width, 1024)):
                hit(f"VMAC_INT_2_{'SIGNED' if signs else 'UNSIGNED'}_{'MAX' if maximum else 'MIN'}")
    if ins.form != "dense":
        for pattern in range(16):
            if src["vcq"] == sparse_mask(shape, pattern):
                hit(f"VMAC_INT_4_{key}_{pattern:X}")
    if shape in COMPLEX:
        mask = conf >> 16 & 255
        if mask.bit_count() == 1:
            hit(f"VMAC_INT_5_{key}_{mask.bit_length() - 1}")


def reduction_key(ins, conf, x, y, first, second, mask):
    return (ins.name, ins.form, conf, x & LOW512 if ins.form else None, y if ins.form else None,
            first & LOW512 if ins.acc1 is not None else None, second & LOW512 if ins.acc2 is not None else None, mask)


# Match actual E1/E3 operands and the actual E7 mask, independent of the trace name.
EXAMPLES = {reduction_key(r.ins, r.conf, r.x, r.y, r.first, r.second, r.mask): name
            for name, r in REDUCTIONS.items()}


def sample_float(hit, beats, k):
    ins = beats[k].ins
    conf, src, acc = beats[k + 1].inputs["conf_i"], beats[k + 1].op, beats[k + 3].op
    e6, e7 = beats[k + 6:k + 8]
    data = e6.write["data"]
    if ins.form:
        hit(f"VMAC_FLOAT_1_{shape_id(mode(conf))}")
    if e7.fp == 31:
        hit("VMAC_FP_FLAG_1_UNION")
    if (ins.name == "vmul.f" and ins.form == "wide" and conf == 0x5c and e7.mask == 31
            and src["vca"] == splat(0x7f80, 16, 1024) and not src["vcb"]):
        if not src["vcq"] and not e7.fp & 4:
            hit("VMAC_FLOAT_6_UNSELECTED")
        if src["vcq"] == (1 << 128) - 1 and not e7.fp & 4:
            hit("VMAC_FLOAT_6_OVERFULL")
        if src["vcq"] == splat(2, 8, 128) and e7.fp & 4:
            hit("VMAC_FLOAT_6_SELECTED")
    key = reduction_key(ins, conf, src["vca"], src["vcb"], acc["ac1"], acc["ac2"], e7.mask)
    if (k and beats[k - 1].visible and beats[k - 1].ins == ins and e6.fp and e6.mask == 31
            and not e7.mask and not e7.fp and EXAMPLES.get(key[:-1] + (31,)) == "OVERFLOW"):
        prior = beats[k]
        if prior.inputs["conf_i"] == conf and all(prior.op[n] == src[n] for n in ("vca", "vcb")):
            hit("VMAC_FP_FLAG_2_CLEAR")
    label = EXAMPLES.get(key)
    if not label:
        return
    hit(reduction_point(label))
    special = {"SUBNORMAL_MAC": 3, "INF_SUM": 5, "INVALID": 6, "CANCEL_23": 7, "ROUND_TO_NORMAL": 8}
    if label in special:
        hit(f"VMAC_FLOAT_{special[label]}")
    if label == "NAN_NEG" and data & (1 << 31):
        hit("VMAC_FLOAT_4_SIGN")
    if label == "NAN_KEEP" and data & 0x7ffffe:
        hit("VMAC_FLOAT_4_PAYLOAD")


def length_of(stalls):
    return "ONE" if len(stalls) == 1 else "MANY"


def sample_write_stall(hit, beats, k, old):
    """The non-bypassing move makes the value read on release observable at E5."""
    read = beats[k + 3]
    write = read.write
    if not read.stalls or not read.held_write() or not stable_read(read, ("ac1",)):
        return
    stage = write["stg"]
    index = beats[k].ins.acc1
    writer = k + 3 - stage
    if writer < 0 or not beats[writer].visible or write["sel"]["idx"] != index:
        return
    shift = 512 if write["sel"]["mask"] == 12 else 0
    mask = LOW512 if stage == 6 else -1
    if (old >> shift) & mask == write["data"]:
        return
    hit(f"PIPE_WB_1_E{stage}_{length_of(read.stalls)}")
    following = beats[k + 1].ins
    if (k + 6 < len(beats) and following and following.name == "vmov.d" and following.acc1 == index
            and beats[k + 6].writes(following) and beats[k + 6].write["data"] == beats[k + 4].op["ac1"]
            and (beats[k + 4].op["ac1"] >> shift) & mask == write["data"]):
        hit("PIPE_WB_1_REUSE")


def sample_reads(hit, beats, k, conf, data):
    """Require a distinguishable E5 value and a completed consumer write."""
    current = beats[k]
    ins = current.ins
    e1, e2, e3 = beats[k + 1:k + 4]
    producer = beats[k - 2] if k >= 2 else None
    cm = producer.ins.dst if producer and producer.ins and producer.ins.stage == 5 else None
    used = [ins.acc1, ins.acc2]
    if ins.name != "vmov.d" and conf & 1:
        used[0] = None
    matches = [num is not None and (num >> ins.bm) == cm for num in used]
    for index, num in enumerate(used):
        if num is None:
            continue
        field = f"ac{index + 1}"
        raw = e3.op[field]
        if ins.bm:
            hit("VMAC_ACC_2_HIGH" if num & 1 else "VMAC_ACC_2_LOW")
            if noisy(raw >> 512, 512):
                hit(f"VMAC_ENV_HIGH_1_{field.upper()}")
        elif matches[index] and ins.name != "vmov.d":
            continue
        mask = LOW512 if ins.bm else -1
        if all((stage.op[field] ^ raw) & mask for stage in (e1, e2)):
            for stage in (1, 2):
                hit(f"VMAC_ACC_1_{field.upper()}_E{stage}")

    if ins.name == "vmov.d" and k and data == e3.op["ac1"]:
        sample_write_stall(hit, beats, k, data)
        older = beats[k - 1]
        if (older.visible and older.ins.stage == 5 and older.ins.dst == ins.acc1
                and data != beats[k + 4].write["data"] and cm != ins.acc1):
            hit("PIPE_RBW_2")
    if cm is None or not e3.writes(producer.ins):
        return False
    if not producer.defined:
        if ins.name in INTEGER and conf & 1 and ins.acc1 == cm:
            hit("VMAC_BYP_2_UNDEFINED")
        return False
    value = e3.write["data"]
    if not any(matches):
        if ins.name in INTEGER and None not in used and value not in (e3.op["ac1"], e3.op["ac2"]):
            hit("VMAC_BYP_4")
        return False
    if ins.floating:
        for num, field, match in zip(used, ("ac1", "ac2"), matches):
            if match and ((value >> (512 * (num & 1))) ^ e3.op[field]) & LOW512:
                hit("VMAC_BYP_3_FP")
        return False
    if ins.name == "vmov.d":
        if data == e3.op["ac1"] and data != value:
            hit("VMAC_BYP_3_MOVE")
        return False
    if any(match and value == e3.op[field] for match, field in zip(matches, ("ac1", "ac2"))):
        return True
    current.forwarded_first = matches[0]
    if beats[k - 1].issued:
        hit(f"VMAC_BYP_1_{suffix(producer.ins.name)}")
    if None not in used:
        which = "BOTH" if all(matches) else "FIRST" if matches[0] else "SECOND"
        hit(f"VMAC_BYP_2_{which}")
    if matches[1] and ins.acc1 == cm and conf & 1:
        hit("VMAC_BYP_2_ZERO")
    if e3.stalls and e3.held_write():
        hit("VMAC_BYP_5")
    if producer.forwarded_first and producer.ins.acc1 == cm and matches[0]:
        hit("VMAC_BYP_5_CHAIN")
    return True


def stable_read(beat, keys):
    return all(all(c["in"]["op_i"][key] == beat.op[key] for key in keys) for c in beat.stalls)


def sample_result(hit, beats, k, controls):
    issue = beats[k]
    ins = issue.ins
    e1, e3 = beats[k + 1], beats[k + 3]
    conf = e1.inputs["conf_i"]
    wb = beats[k + ins.stage]
    e7 = beats[k + 7] if k + 7 < len(beats) else None
    legal = defined(ins, conf)
    issue.defined = legal
    if ins.name in INTEGER and k >= 2:
        older = beats[k - 2]
        if older.ins and older.ins.stage == 5 and not older.defined:
            if older.ins.dst == ins.acc2 or (older.ins.dst == ins.acc1 and not conf & 1):
                issue.defined = False

    if ins.floating and issue.defined and e7:
        if e7.fp.bit_count() == 1:
            hit(f"VMAC_FP_FLAG_1_{e7.fp}")
        if e7.fp & ~wb.mask:
            hit("VMAC_FP_FLAG_2")
        if len(e7.stalls) >= 2 and e7.fp and all(
                c["in"]["cr_i"]["fp_mask"] == e7.mask and c["out"]["flag_o"]["fp"] == e7.fp
                for c in e7.stalls):
            hit("PIPE_OPND_HOLD_1_E7")
    if ins.bm and not wb.writes(ins):
        young = beats[k + 1].ins
        if young and young.stage == 5 and wb.writes(young):
            if ins.index == young.index:
                hit("PIPE_YOUNGEST_1")
            if ins.floating and young.name in INTEGER:
                hit("VMAC_YOUNG_1")
                if ins.index != young.index:
                    hit("VMAC_YOUNG_1_DISTINCT")
                if len(wb.stalls) >= 2 and wb.held_write():
                    hit("VMAC_YOUNG_1_HELD")
            if ins.floating and legal and e7 and e7.fp:
                hit("VMAC_FP_FLAG_3")
                if e7.stalls and all(c["out"]["flag_o"]["fp"] == e7.fp for c in e7.stalls):
                    hit("VMAC_FP_FLAG_3_STALL")
        return

    if not wb.writes(ins):
        return
    point = decode_point(ins.name, ins.form)
    controls.add(point)
    if not legal:
        # There is no legal mode for any narrow floating mnemonic.
        if ins.floating and ins.form == "narrow":
            hit(point)
        if not ins.form:
            hit("VMAC_DECODE_3_BAD_ACC")
        elif mode(conf) not in MODES:
            hit("VMAC_DECODE_3_BAD_FP" if ins.floating else "VMAC_DECODE_3_BAD_INT")
        elif form_for(mode(conf)) != ins.form:
            hit("VMAC_DECODE_3_WRONG_FORM")
        return
    if not issue.defined:
        return
    issue.visible = True
    hit(point)
    registers(hit, ins, issue.slot["vec"])
    data = wb.write["data"]
    if len(wb.stalls) >= 2 and wb.held_write():
        hit(f"VMAC_WR_2_E{ins.stage}")
    if k and beats[k - 1].visible and not wb.stalls and not issue.stalls:
        prev = beats[k - 1].ins
        if prev.name in INTEGER and ins.name in INTEGER:
            hit("VMAC_WR_1_INT")
        if prev.floating and ins.floating:
            hit("VMAC_WR_1_FP")
    if k >= 2 and not beats[k - 1].issued and beats[k - 2].visible and ins.name == beats[k - 2].ins.name:
        hit("PIPE_EMPTY_2")
    if ins.form:
        if ins.form == "wide":
            if noisy(e1.op["vca"] >> 512, 512):
                hit("VMAC_SRC_1_Y")
        else:
            hit("VMAC_SRC_1_X")
            if noisy(e1.op["vca"] >> 512, 512):
                hit("VMAC_ENV_HIGH_1_VCA")
        if ins.form == "dense" and noisy(e1.op["vcq"], 128):
            hit("VMAC_SRC_2")
        if e1.stalls and stable_read(e1, ("vca", "vcb", "vcq")) and all(
                c["in"]["conf_i"] == conf for c in e1.stalls):
            if len(e1.stalls) >= 2:
                hit("PIPE_OPND_HOLD_1_E1")
            following = beats[k + 2]
            if (following.inputs["conf_i"] != conf
                    and all(following.op[key] != e1.op[key] for key in ("vca", "vcb", "vcq"))):
                hit(f"PIPE_ENV_OPND_1_{length_of(e1.stalls)}")
    bypass = sample_reads(hit, beats, k, conf, data)
    if ins.acc2 is not None and not bypass and not conf & 1 and len(e3.stalls) >= 2 and stable_read(e3, ("ac1", "ac2")):
        hit("PIPE_OPND_HOLD_1_E3")
    if ins.name in INTEGER:
        sample_integer(hit, ins, conf, e1.op, e3.op, data, bypass)
    if ins.floating and e7:
        sample_float(hit, beats, k)
    if (ins.name == "vclr.bm" and k and beats[k - 1].defined and wb.fp
            and e7 and e7.mask == 31 and not e7.fp):
        hit("VMAC_FP_FLAG_2_VCLR")


def sample_epoch(hit, beats, controls):
    """Work in units of advances. No observation can cross a synchronous reset."""
    last_seq = None
    bubbles = 0
    for k, beat in enumerate(beats):
        if beat.ins and k + beat.ins.stage < len(beats):
            sample_result(hit, beats, k, controls)
        if beat.issued:
            seq = beat.pipe["seq"]
            if last_seq is None and seq == 0:
                hit("PIPE_SEQ_3")
            if last_seq == 15 and seq == 0:
                hit("PIPE_SEQ_1")
            if last_seq is not None and bubbles and seq == (last_seq + 1) & 15:
                hit("PIPE_SEQ_2")
            if not beat.ins and k + 7 < len(beats):
                controls.add("non-vec")
            last_seq = seq
            bubbles = 0
        else:
            bubbles += 1
            if (bubbles >= 11 and last_seq is not None and not beat.write["we"] and not beat.fp
                    and all(not b.stalls for b in beats[k - 10:k + 1])):
                hit("PIPE_EMPTY_1")
        if k + 7 >= len(beats):
            continue
        if beat.stalls and k and beats[k - 1].issued and beat.issued:
            hit("PIPE_ENV_STEP_1")
        if len(beat.stalls) >= 2:
            hit("PIPE_ENV_STEP_2")
            if len({c["in"]["t2_i"]["vec"] for c in beat.stalls}) > 1:
                hit("PIPE_CTL_1_HOLD")
        if (last_seq is not None and all(not b.issued for b in beats[k:k + 8])
                and noisy(beat.slot["vec"], 26) and beat.slot["vec_v"] == ENABLED
                and not beats[k + 5].write["we"] and not beats[k + 6].write["we"] and not beats[k + 7].fp):
            hit("PIPE_CTL_1_DRAIN")
        if k >= 11 and beat.stalls and all(b.issued for b in beats[k - 11:k]):
            hit(f"PIPE_STEP_1_{length_of(beat.stalls)}")
        if k >= 3 and all(b.issued and not b.stalls for b in beats[k - 3:k + 1]):
            hit("PIPE_STEP_2")
        if k >= 4 and [b.issued for b in beats[k - 4:k + 1]] == [1, 0, 1, 0, 1]:
            hit("PIPE_STEP_3")


def sample(cycles, hit):
    """Reconstruct issue, read, write and flag times solely from the port trace."""
    if not ENABLED:
        active = cycles[1:]    # ignore initial power-on values
        if active and all(not any(c["out"]["flag_o"].values()) and not any(
                c["out"]["vwr_o"][k] for k in ("we", "byp", "stg", "data"))
                and not any(c["out"]["vwr_o"]["sel"].values()) for c in active):
            hit("VMAC_OFF_1")
        if (all(not c["in"]["t2_i"]["vec_v"] for c in cycles)
                and len({c["in"]["conf_i"] for c in active}) > 10
                and all(len({c["in"][port][field] for c in active}) > 10 for port, field in (
                    ("t2_i", "vec"), ("cr_i", "fp_mask"), ("op_i", "vca"), ("op_i", "vcb"),
                    ("op_i", "vcq"), ("op_i", "ac1"), ("op_i", "ac2")))):
            hit("VMAC_ENV_OFF_1")

    beats, stalls, controls = [], [], set()
    resets = 0
    for index, cycle in enumerate(cycles):
        inputs = cycle["in"]
        if not inputs["rst_n"]:
            if not resets and index + 1 < len(cycles):
                after = cycles[index + 1]["out"]
                if not after["vwr_o"]["we"] and not any(after["flag_o"].values()):
                    if stalls:
                        hit("PIPE_RST_2")
                    if len(beats) >= 11 and all(b.issued for b in beats[-11:]):
                        hit("PIPE_RST_1")
                    if ENABLED and len(beats) >= 11 and all(b.ins for b in beats[-11:]):
                        hit("VMAC_RST_1")
            sample_epoch(hit, beats, controls)
            beats, stalls = [], []
            resets += 1
            continue
        if resets == 4:
            hit("PIPE_ENV_QUIESCE_1_FOUR")
        if resets > 4:
            hit("PIPE_ENV_QUIESCE_1_LONG")
        resets = 0
        if inputs["pipe_i"]["step"]:
            beats.append(Beat(cycle, stalls))
            stalls = []
        else:
            stalls.append(cycle)
    sample_epoch(hit, beats, controls)
    if controls == {"non-vec"} | {key for key in POINTS if key.startswith(("VMAC_DECODE_1_", "VMAC_DECODE_2_"))}:
        hit("PIPE_ENV_CTL_1")


def integer_sweeps(rng):
    """Full sign-control cross. Rotate dual-MAC destinations to avoid accidental bypass."""
    for name in INTEGER:
        for combination in range(32):
            conf = config((0, 1, 0)) | (combination >> 1) << 10 | (combination & 1)
            conf |= rng.getrandbits(18) << 14 | rng.getrandbits(2) << 8
            word = encode(name, combination % 3, 5, 6, control=rng.randrange(32))
            yield Request(word, conf, rng.getrandbits(1024), rng.getrandbits(512),
                          first=rng.getrandbits(1024), second=rng.getrandbits(1024))

    for signed in (False, True):
        for maximum in (False, True):
            conf = config((0, 3, 0)) | (0x300 if signed else 0)
            x = splat(limit(16, signed, maximum), 16)
            yield Request(encode("vmac", 0, 4), conf, x | rng.getrandbits(512) << 512, x,
                          first=splat(limit(32, signed, maximum), 32, 1024))

    for amode in (0, 1):
        width = 32 << amode
        yield Request(encode("vadd", 0, 1, 2), amode << 1,
                      first=(1 << 1024) - 1, second=splat(1, width, 1024))
    for shape in COMPLEX:
        for bit in range(8):
            conf = config(shape) | 0x300 | (1 << (16 + bit))
            yield Request(encode("vmul", 0), conf, rng.getrandbits(1024), rng.getrandbits(512))
    for shape in INT_MODES:
        form = form_for(shape)
        if form == "dense":
            continue
        for pattern in range(16):
            for pair in ((1, 2, 3) if shape[1] == 3 else (3,)):
                yield Request(encode("vmul", 0, form=form), config(shape), rng.getrandbits(1024),
                              rng.getrandbits(512), sparse_mask(shape, pattern, pair))


def stream(ports, requests, stalls=None):
    """Run a list of issues, optionally delaying specified advances."""
    driver = Driver(ports, random.Random(71))
    yield from driver.beat(reset=True)
    for index, request in enumerate([*requests, *([None] * 11)]):
        for _ in range((stalls or {}).get(index, 0)):
            yield from driver.beat(step=False)
        yield from driver.beat(request)


def read_during_write(ports, stage, count):
    """The first E3 reads during E5 or E6, the next E3 just after release."""
    if stage == 5:
        producer = Request(encode("vmov.d", 1, 3), 0)
    else:
        producer = replace(REDUCTIONS["NORMAL"], word=encode("vmul.f", 3))
    old = Request(encode("vmov.d", 7, 1), 0)
    new = Request(encode("vmov.d", 8, 1), 0)
    return stream(ports, [producer] + [None] * (stage - 4) + [old, new], {stage: count})


def flag_edges():
    """Change only the mask across overflows, then combine independent lane exceptions."""
    yield REDUCTIONS["OVERFLOW"]
    yield replace(REDUCTIONS["OVERFLOW"], mask=0)
    yield Request(encode("vmul.f", 1), 0x3c, pack_lanes([0x7f80, 0x7f7f, 0x80], 16),
                  pack_lanes([0, 0x7f7f, 0x80], 16), mask=31)
    yield Request(encode("vclr.bm", 1), 0, mask=31)
    for mask in (0, (1 << 128) - 1, splat(2, 8, 128)):
        yield Request(encode("vmul.f", 1, form="wide"), 0x5c, splat(0x7f80, 16, 1024), 0, mask, mask=31)


def directed(ports):
    if not ports.params["TIER2"]:
        return []
    clear = [Request(encode("vclr.bm", i), i) for i in range(18)]
    return [
        ("integer controls and masks", stream(ports, integer_sweeps(random.Random(53)))),
        ("floating reductions", stream(ports, REDUCTIONS.values())),
        ("floating flags and sparse selection", stream(ports, flag_edges())),
        ("clear each BM", stream(ports, clear)),
        *((f"old CM E{stage} stall {n}", read_during_write(ports, stage, n)) for stage in (5, 6) for n in (1, 4)),
    ]
