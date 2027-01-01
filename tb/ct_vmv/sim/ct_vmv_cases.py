"""Packet stimulus and pin-level coverage for ct_vmv."""

import random
import re
from collections import defaultdict
from dataclasses import dataclass

from params import parameter_value

from ct_vmv_env import operands
from ct_vmv_model import FORMS, ROUNDING, SCALAR, decode, mask


ENABLED = parameter_value("TIER2", 1)
SHIFTS = (0, 1, 63, 64, 127, 128, 0xffffffff)
BF16 = (0, 0x8000, 1, 0x807f, 0x7f, 0x80, 0x3f80, 0xbf80, 0x7f7f,
        0x7f80, 0xff80, 0x7f81, 0x7fc0, 0xffff)
BY_OP = defaultdict(list)
for encoding in FORMS:
    BY_OP[encoding.op].append(encoding)


def encode(form, regs, ignored=0):
    word = form.fixed | (ignored & form.ignored)
    for key, (low, choices) in form.fields.items():
        value = regs[key]
        assert value in choices
        word |= value << low
    return word


@dataclass
class Packet:
    word: int
    values: dict


def random_packet(rng):
    # Alternate uniform forms with uniform families and extra long operations.
    roll = rng.random()
    if roll < .5:
        form = rng.choice(FORMS)
    elif roll < .8:
        form = rng.choice(BY_OP[rng.choice(tuple(BY_OP))])
    else:
        form = rng.choice(BY_OP[rng.choice(("vups", "vsrsm"))])
    regs = {}
    for key, (_, choices) in form.fields.items():
        pool = tuple(choices)
        regs[key] = rng.choice((min(pool), max(pool))) if rng.random() < .28 else rng.choice(pool)
    return Packet(encode(form, regs, rng.getrandbits(22)), {})


def lanes(values, width):
    return sum((v & mask(width)) << (i * width) for i, v in enumerate(values))


def random_vector(rng, width, floating):
    """Mix raw bits, small signed magnitudes, powers of two and lane boundaries."""
    kind = rng.randrange(5)
    if kind == 0:
        return rng.getrandbits(512)
    top = 1 << (width - 1)
    edges = (0, 1, -1, top, top - 1, top + 1, -2)
    values = []
    for _ in range(512 // width):
        if floating and kind <= 3:
            value = rng.choice(BF16)
        elif kind == 1:
            value = rng.choice(edges)
        elif kind == 2:
            value = rng.choice((-1, 1)) * rng.getrandbits(rng.randint(1, width))
        elif kind == 3:
            value = (rng.choice((-1, 1)) << rng.randrange(width)) + rng.randint(-2, 2)
        else:
            value = rng.getrandbits(width)
        values.append(value)
    return lanes(values, width)


def source_width(form):
    if form.op == "vsrsm":
        return 32 << form.size
    if form.op == "vups":
        return (8 if form.variant == "w2c" else 16) << form.size
    return 8 << form.size


def random_values(rng, form):
    width = source_width(form)
    floating = form.sign == "bf" or form.op == "vconv"
    a = random_vector(rng, width, floating)
    b = random_vector(rng, width, floating)
    if form.alu is not None and not floating and rng.random() < .45:
        delta = rng.choice((0, 1, -1, 1 << (width - 1)))
        b = lanes(((a >> i) + delta for i in range(0, 512, width)), width)
    vp = rng.choice((rng.getrandbits(64), rng.getrandbits(64), rng.randrange(65),
                     rng.choice(SHIFTS), 1 << rng.randrange(64), mask(64)))
    index = rng.choice((rng.getrandbits(32), rng.randrange(65), mask(32)))
    shift = rng.choice((rng.randrange(64), rng.randrange(64), rng.randrange(10),
                        rng.choice((0, 15, 16, 31, 32, 59, 60, 61, 62, 63))))
    sat = rng.choice((0, 1, 3)) if rng.random() < .94 else 2
    rnd = rng.choice(ROUNDING) if rng.random() < .9 else rng.randrange(16)
    return dict(a=a, b=b, vp=vp, r29=index, s1=shift, sat=sat, rnd=rnd)


# A real packet with no tier2 mv slot. None denotes an empty step.
NO_MV = Packet(-1, {})


def replace_bits(value, low, width, data):
    return (value & ~(mask(width) << low)) | ((data & mask(width)) << low)


def read_slices(ins, values, write):
    """Map a packed write back to the reader's 256-bit slices."""
    if not write["we"]:
        return
    fields, sel = ins.fields, write["sel"]
    reads = [(key, 0, fields[key], 0, 2) for key in ("a", "b") if key in fields]
    if "src_w" in fields:
        w = fields["src_w"]
        reads.append(("a", 0, (w & 7) * 2 + (w >> 3 & 1), w >> 4, 1))
    if "src_bm" in fields:
        bm = fields["src_bm"]
        reads.append(("a", 2, bm >> 1, 2 * (bm & 1), 2))
    for key, file, idx, first, count in reads:
        if file == sel["file"] and idx == sel["idx"]:
            for index in range(first, first + count):
                if sel["mask"] >> index & 1:
                    offset = (sel["mask"] & mask(index)).bit_count()
                    data = write["data"] >> (256 * offset)
                    values[key] = replace_bits(values[key], 256 * (index - first), 256, data)


class Pipeline:
    """D supplies a packet. E1 reads it one advancing edge later."""

    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.enabled = ports.params["TIER2"]
        self.seq = 0
        self.e1 = None
        self.held = None
        self.previous = None

    def read(self, inputs):
        """Produce one coherent set of register reads, including RFV_BYP."""
        if self.held is not None:
            inputs.update(self.held)
            return
        if self.e1 is None:
            return
        ins = decode(self.e1.word)
        fields = ins.fields
        values = random_values(self.rng, ins.form) | self.e1.values
        vec, sop, cr = inputs["op_i"], inputs["sop_i"], inputs["cr_i"]
        cr.update({k: v for k, v in values.items() if k in cr})
        if "s" in fields:
            sop["s1"] = values["s1"]
        if ins.op in ("vinsert", "vbcstshfl"):
            sop["r29"] = values["r29"]
        source = ins.scalar_source()
        if source is not None:
            sop["vp"] = values["vp"]
            if source & 1:
                sop["vp"] = (sop["vp"] & mask(32)) * (1 + (1 << 32))
            if source == 29:
                sop["r29"] = sop["vp"] & mask(32)
            if source == 28:
                sop["r29"] = sop["vp"] >> 32

        # PIPE_RBW: register writes become visible after the advancing edge.
        if self.previous:
            for write in self.previous["swr_o"]:
                if not write["we"]:
                    continue
                cls, idx = write["dst"]["cls"], write["dst"]["idx"]
                if cls == 6 and fields.get("s") == idx:
                    sop["s1"] = write["data"] & 63
                if cls != 0:
                    continue
                if idx == 29:
                    sop["r29"] = write["data"]
                if source is not None:
                    for half, reg in enumerate((source, source | 1)):
                        if reg == idx:
                            sop["vp"] = replace_bits(sop["vp"], 32 * half, 32, write["data"])
            for name in ("vwr_m_o", "vwr_c_o"):
                read_slices(ins, values, self.previous[name])

        # RFV_BYP: only the matching E2 x write is visible before the edge.
        if ins.op not in ("vups", "vsrsm") and fields.get("src_w", 0) < 16:
            now = self.ports.now()["vwr_m_o"]
            if now["we"] and now["byp"]:
                read_slices(ins, values, now)
        if "a" in fields and fields["a"] == fields.get("b"):
            values["b"] = values["a"]
        if "a" in fields or "src_bm" in fields or "src_w" in fields:
            width = 256 if "src_w" in fields else 512
            vec["mva"] = (vec["mva"] & ~mask(width)) | (values["a"] & mask(width))
        if "b" in fields:
            vec["mvb"] = values["b"]

    def beat(self, packet=None, step=True, reset=False):
        rng = self.rng
        issued = bool(step and packet is not None)
        active = issued and packet is not NO_MV and self.enabled
        inputs = self.ports.noise(rng, rst_n=int(not reset))
        inputs["pipe_i"] = dict(step=int(step), iss=int(issued),
                                seq=self.seq if issued else rng.randrange(16))
        slot = inputs["t2_i"]
        if issued:
            for key in ("lda_v", "ldb_v", "st_v", "vec_v"):
                slot[key] = 0
            slot["mv_v"] = int(active)
            if active:
                slot["mv"] = packet.word
        if not self.enabled:
            slot["mv_v"] = 0
        if not reset:
            self.read(inputs)
        outputs = yield inputs
        if reset:
            self.seq = 0
            self.e1 = self.held = self.previous = None
        elif step:
            self.seq = (self.seq + issued) & 15
            self.e1 = packet if active else None
            self.previous = outputs
            self.held = None
        else:
            self.held = {key: inputs[key] for key in ("op_i", "sop_i", "cr_i")}


def random_trace(ports, rng):
    pipe = Pipeline(ports, rng)
    yield from pipe.beat(reset=True)
    # Independent dwell times allow bursts of stalls, full throughput and drains.
    next_step = next_issue = next_mv = 0
    reset = False
    for cycle in range(9000):
        if cycle == next_step:
            step_rate = rng.choice((.22, .6, .88, 1.0))
            next_step += rng.randint(19, 73)
        if cycle == next_issue:
            issue_rate = rng.choice((.06, .6, .93, 1.0, 1.0))
            next_issue += rng.randint(22, 96)
        if cycle == next_mv:
            mv_rate = rng.choice((.6, .96, 1.0, 1.0))
            next_mv += rng.randint(32, 110)
        reset = rng.random() < (.45 if reset else .012)
        step = rng.random() < step_rate
        packet = None
        if step and rng.random() < issue_rate:
            packet = random_packet(rng) if pipe.enabled and rng.random() < mv_rate else NO_MV
        yield from pipe.beat(packet, step, reset)
    for _ in range(12):
        yield from pipe.beat()


# A point covering a set is hit only after every member has been observed.
OFF_POINTS = {
    "VMV_ENV_OFF_1": "mv_v stays low while the slot, operands and controls vary",
    "VMV_OFF_1": "All output bits are zero on every defined cycle",
}

ACTIVE_POINTS = {
    "VMV_DECODE_1": "Every mnemonic including both vextbcst forms and shuffle destinations writes back",
    "VMV_DECODE_2_DST": "Both register endpoints of every destination field",
    "VMV_DECODE_2_SRC": "Both register endpoints of every source field",
    "VMV_DECODE_3_ZERO": "All ignored bits clear for every form with ignored bits",
    "VMV_DECODE_3_ONE": "All ignored bits set for every form with ignored bits",
    "VMV_ALU_1": "Every ALU opcode at all supported element widths",
    "VMV_ALU_2_D": "Every dynamic ALU form with both values of vadd_sign",
    "VMV_ALU_2_S": "Every signed ALU form with both values of vadd_sign",
    "VMV_ALU_3_EQUAL": "Equal operand lanes at all integer widths",
    "VMV_ALU_3_UNIT": "Operands one apart at all integer widths",
    "VMV_ALU_3_OPPOSITE": "Strictly opposite signs at all integer widths",
    "VMV_ALU_3_MAX": "Signed maximum at all integer widths",
    "VMV_ALU_3_MIN": "Signed minimum at all integer widths",
    "VMV_ALU_4_ZERO": "Both signed zeros together in each bf16 operation",
    "VMV_ALU_4_SUBNORMAL": "Subnormal in each bf16 operation",
    "VMV_ALU_4_INF": "Infinity in each bf16 operation",
    "VMV_ALU_4_NAN": "NaN in each bf16 operation",
    "VMV_CMP_1": "Exactly one true bit at every mask position for all three sizes",
    "VMV_CMP_2": "Comparison writes at all three sizes",
    "VMV_PERM_1": "All 64 modes of both shuffles, 128 distinct input bytes for vshuffle",
    **{f"VMV_PERM_2_{amount}": f"Both shifts use unsigned amount {amount}" for amount in SHIFTS},
    "VMV_PERM_3": "All eight alignments with a nonzero shift below 64",
    "VMV_PERM_4": "Each addressable lane at each size for insert, extract and both extbcst forms",
    "VMV_PERM_5": "Each indexed operation wraps at and beyond its lane count",
    "VMV_PERM_6": "vextract writes every scalar register class and a register pair",
    "VMV_UPS_1": "All six source, destination and width combinations",
    "VMV_UPS_2": "All four combinations of sgn and crUPSSign",
    "VMV_UPS_3_OVER": "Defined UPS overflow in E1 followed by writeback",
    "VMV_UPS_3_FIT": "Defined UPS without overflow in E1 followed by writeback",
    **{f"VMV_UPS_4_{sat}": f"Overflowing UPS with crSat={sat}" for sat in (0, 1, 3)},
    "VMV_SRS_1": "Both SRS modes write back",
    "VMV_SRS_2": "All four combinations of sgn and crSRSSign",
    "VMV_SRS_3": "Rounding, saturation and sign change after E1 of a dynamic SRS",
    "VMV_FP32_1": "FP32 conversions of varied bit patterns with distinct lanes",
    "VMV_WR_1_X": "E2 x write with bypass",
    "VMV_WR_1_W": "E4 w write without bypass",
    "VMV_WR_1_BM": "E2 bm writes by shuffle, broadcast shuffle and conversion",
    "VMV_WR_1_UPS": "E3 accumulator write by UPS",
    "VMV_WR_2": "A write stays visible for multiple stalled cycles and release",
    "VMV_SWR_1_SINGLE": "Only scalar port zero writes",
    "VMV_SWR_1_PAIR": "Both scalar ports write consecutive r registers",
    "VMV_SWR_2": "Scalar write followed immediately by an instruction with both scalar enables low",
    "VMV_YOUNG_1": "E2 vadd defeats E4 vsrsm with a real intervening packet",
    "VMV_YOUNG_2": "E2 vshuffle to bm defeats E3 vups",
    "VMV_FLAG_1": "E3 SRS overflow followed by loss of its E4 write",
    "VMV_FLAG_2_UPS": "Exactly one nonzero UPS lane and UPS overflow",
    "VMV_FLAG_2_SRS": "Exactly one nonzero SRS lane and SRS overflow",
    "VMV_RST_1": "Reset with four live instructions followed by cleared writes and flags",
    "PIPE_STEP_1_ONE": "Full pipeline held exactly one cycle before release",
    "PIPE_STEP_1_MANY": "Full pipeline held multiple cycles before release",
    "PIPE_STEP_2": "Four successive advances with visible writes",
    "PIPE_STEP_3": "Alternating instructions and bubbles reach E2",
    "PIPE_SEQ_1": "Sequence 15 followed by 0 without reset",
    "PIPE_SEQ_2": "Consecutive issue numbers separated by an empty advance",
    "PIPE_SEQ_3": "First issue after reset has sequence zero",
    "PIPE_CTL_1": "Varying unissued mv words with mv_v high during holds and drains have no effect",
    "PIPE_EMPTY_1": "At least eleven empty advances drain all writes and flags",
    "PIPE_EMPTY_2": "Matching instructions write on both sides of an empty E2",
    "PIPE_WB_1_ONE": "One-cycle E2 hold with a non-bypassed old read and a new read after release",
    "PIPE_WB_1_MANY": "Multi-cycle E2 hold with a non-bypassed old read and a new read after release",
    "PIPE_RBW_2": "Adjacent writer and non-bypassed reader of the same x see read-before-write",
    "PIPE_YOUNGEST_1": "Overlapping writes to the same register resolved for both vector ports",
    "PIPE_OPND_HOLD_1": "Active E1 reads held through multiple stalls and release",
    "PIPE_RST_1": "All eleven stages occupied on reset, next cycle empty",
    "PIPE_RST_2": "Reset interrupts a stalled write, next cycle empty",
    "PIPE_ENV_STEP_1": "Non-advancing cycle between two advances with a live E1",
    "PIPE_ENV_CTL_1": "Every mv encoding form and an issued packet without mv",
    "PIPE_ENV_OPND_1_ONE": "After one stalled cycle E1 holds through release then changes",
    "PIPE_ENV_OPND_1_MANY": "After several stalled cycles E1 holds through release then changes",
    # Interactions and boundaries beyond the individual table entries.
    "VMV_FLAG_1_BOTH": "UPS and SRS overflow flags high together during a stall and release",
    "VMV_YOUNG_1_REUSE": "After losing E4 arbitration another SRS writes on the very next advance",
    "VMV_YOUNG_2_STALL": "Winning shuffle held through a stalled collision on the accumulator port",
    "VMV_WR_1_PARALLEL": "Simultaneous x, accumulator and paired scalar writes",
    "VMV_SRS_1_ROUND": "All rounding modes with positive and negative halfway lanes",
    "VMV_SRS_1_SHIFT": "All four left shifts and the adjacent right shift by 59",
    "VMV_UPS_1_LIMIT": "Same positive input at the last fitting shift and the next shift",
    "VMV_PERM_6_EXTEND": "Negative byte and halfword extracts for all sign and vadd_sign combinations",
    "PIPE_RBW_2_BYPASS": "An E2 x write feeds the next ALU operation in E1 via bypass",
}

EXCLUDED = {
    "PIPE_ISS_1": "D packet validity is not a ct_vmv input.",
    "PIPE_ISS_2": "No D packet valid or issue condition is visible on this interface.",
    "PIPE_RBW_1": "Only mv is consumed. Other slots and register-file updates are outside ct_vmv.",
    "PIPE_ENV_STEP_2": "There is no stall request output to constrain step.",
    **{f"PIPE_{rule}_{index}": "No external transaction, stall, idle or quiesce interface (pipeline section 10)."
       for rule, count in (("ONCE", 3), ("NO_SPEC", 1), ("STALL", 2), ("IDLE", 2),
                           ("QUIESCE", 3), ("ENV_QUIESCE", 1))
       for index in range(1, count + 1)},
}

POINTS = ACTIVE_POINTS if ENABLED else OFF_POINTS
if ENABLED:
    EXCLUDED.update({name: "VMV_OFF applies only to TIER2=0." for name in OFF_POINTS})
else:
    for name in ACTIVE_POINTS:
        base = re.match(r".+?_[0-9]+", name)[0]
        EXCLUDED[base] = "VMV_ENV_OFF disables the mv slot. VMV_OFF covers every output on every cycle."


@dataclass
class Advance:
    """An advancing cycle with the stalls immediately preceding it."""

    inputs: dict
    outputs: dict
    holds: list

    @property
    def issued(self):
        return self.inputs["pipe_i"]["iss"]

    @property
    def ins(self):
        slot = self.inputs["t2_i"]
        return decode(slot["mv"]) if self.issued and slot["mv_v"] else None


def epochs(cycles):
    """Index stages by edges that actually advanced, never across a reset."""
    steps, holds = [], []
    for i, cycle in enumerate(cycles):
        inputs = cycle["in"]
        if not inputs["rst_n"]:
            if i + 1 < len(cycles):
                yield steps, holds, cycles[i + 1]["out"]
            steps, holds = [], []
        elif inputs["pipe_i"]["step"]:
            steps.append(Advance(inputs, cycle["out"], holds))
            holds = []
        else:
            holds.append(cycle)
    yield steps, holds, None


def writes(outputs):
    return (outputs["vwr_m_o"], outputs["vwr_c_o"], *outputs["swr_o"])


def quiet(outputs):
    return not any(w["we"] for w in writes(outputs)) and not any(outputs["flag_o"].values())


def completed(ins, stage, outputs):
    """Require a visible write from this producer. A collision loser cannot count."""
    dest = ins.destination()
    if dest:
        write = outputs["vwr_c_o" if dest["file"] else "vwr_m_o"]
        if not write["we"] or write["stg"] != stage or write["sel"] != dest:
            return False
    if ins.op == "vextract" or "cmp" in ins.fields:
        low, high = outputs["swr_o"]
        pair = "pair" in ins.fields or ("cmp" in ins.fields and ins.form.size == 0)
        if not low["we"] or low["stg"] != 2 or high["we"] != pair:
            return False
    return True


def defined(ins, cr):
    if ins.op in ("vups", "vsrsm") and cr["sat"] == 2:
        return False
    return ins.op != "vsrsm" or cr["rnd"] in ROUNDING


def elements(value, width, bits=512):
    return [value >> i & mask(width) for i in range(0, bits, width)]


def sample_alu(seen, form, a, b, outputs):
    size = form.size
    width = 8 << size
    seen["VMV_ALU_1"].add(form)
    if "cmp" in form.fields:
        low, high = outputs["swr_o"]
        compare = low["data"] | (high["data"] << 32 if high["we"] else 0)
        seen["VMV_CMP_2"].add(size)
        if compare.bit_count() == 1:
            seen["VMV_CMP_1"].add((size, compare.bit_length() - 1))
    if "a" not in form.fields:
        return
    for x, y in zip(elements(a, width), elements(b, width)):
        if form.sign == "bf":
            if {x, y} == {0, 0x8000}:
                seen["VMV_ALU_4_ZERO"].add(form)
            for magnitude in (x & 0x7fff, y & 0x7fff):
                if 0 < magnitude < 0x80:
                    seen["VMV_ALU_4_SUBNORMAL"].add(form)
                if magnitude == 0x7f80:
                    seen["VMV_ALU_4_INF"].add(form)
                if magnitude > 0x7f80:
                    seen["VMV_ALU_4_NAN"].add(form)
            continue
        top = 1 << (width - 1)
        x, y = (x ^ top) - top, (y ^ top) - top
        if x == y:
            seen["VMV_ALU_3_EQUAL"].add(size)
        if abs(x - y) == 1:
            seen["VMV_ALU_3_UNIT"].add(size)
        if x * y < 0:
            seen["VMV_ALU_3_OPPOSITE"].add(size)
        if top - 1 in (x, y):
            seen["VMV_ALU_3_MAX"].add(size)
        if -top in (x, y):
            seen["VMV_ALU_3_MIN"].add(size)


def sample_permute(seen, ins, a, b, sop, cr, outputs):
    op, size = ins.op, ins.form.size
    r = sop["vp"] & mask(32)
    if op == "vshuffle" and len(set(elements(a, 8) + elements(b, 8))) == 128:
        seen["VMV_PERM_1"].add((op, r & 63))
    if op == "vbcstshfl":
        seen["VMV_PERM_1"].add((op, sop["r29"] & 63))
    if op in ("vshift", "vshift.align"):
        if r in SHIFTS:
            seen[f"VMV_PERM_2_{r}"].add(op)
        if op == "vshift.align" and 0 < r < 64:
            seen["VMV_PERM_3"].add(sop["s1"] & 7)
    if op not in ("vinsert", "vextract", "vextbcst"):
        return
    index = sop["r29"] if op == "vinsert" else ins.fields.get("imm", r)
    count = 64 >> size
    kind = "imm" if "imm" in ins.fields else op
    if index < count:
        seen["VMV_PERM_4"].add((kind, size, index))
    if index >= count:
        seen["VMV_PERM_5"].add((kind, size, index == count))
    if op == "vextract":
        dst = outputs["swr_o"][0]["dst"]
        seen["VMV_PERM_6"].add("pair" if size == 3 else dst["cls"])
        width = 8 << size
        if size < 2 and a >> (width * (index % count + 1) - 1) & 1:
            seen["VMV_PERM_6_EXTEND"].add((size, ins.form.sign, cr["vadd_sign"]))


def sample_conversion(seen, hit, ins, a, e1, e2, e3):
    form = ins.form
    cr = e1.inputs["cr_i"]
    shift = e1.inputs["sop_i"]["s1"]
    width = source_width(form)
    if ins.op == "vups":
        overflow = e1.outputs["flag_o"]["ups_of"]
        seen["VMV_UPS_1"].add((form.variant, form.size))
        seen["VMV_UPS_2"].add((form.sign, cr["ups_sign"]))
        hit("VMV_UPS_3_OVER" if overflow else "VMV_UPS_3_FIT")
        if overflow:
            hit(f'VMV_UPS_4_{cr["sat"]}')
        bits = 512 if form.variant == "x2c" else 256
        if overflow and elements(a, width, bits).count(0) == bits // width - 1:
            hit("VMV_FLAG_2_UPS")
        if form.variant == "x2c" and form.size == 0 and a == 1:
            seen["VMV_UPS_1_LIMIT"].add((shift, overflow))
    else:
        seen["VMV_SRS_1"].add(form.size)
        seen["VMV_SRS_2"].add((form.sign, cr["srs_sign"]))
        controls = ("rnd", "sat", "srs_sign")
        if form.sign == "d" and all(cr[k] != e2.inputs["cr_i"][k] for k in controls):
            hit("VMV_SRS_3")
        overflow = e3.outputs["flag_o"]["srs_of"]
        values = elements(a, width)
        if overflow and values.count(0) == len(values) - 1:
            hit("VMV_FLAG_2_SRS")
        if shift == 1 and 3 in values and mask(width) - 2 in values:
            seen["VMV_SRS_1_ROUND"].add(cr["rnd"])
        seen["VMV_SRS_1_SHIFT"].add(shift)


DEST_FIELDS = {"x", "cmp", "bm", "cm", "w", "scalar", "pair", "shuf"}


def sample_result(steps, i, seen, hit):
    """D is steps[i]. Look forward to E1 operands and a completed write."""
    d, e1, e2 = steps[i:i + 3]
    ins = d.ins
    form = ins.form
    stage = {"vups": 3, "vsrsm": 4}.get(ins.op, 2)
    if i + stage >= len(steps):
        return
    outputs = steps[i + stage].outputs
    if not completed(ins, stage, outputs):
        return
    cr = e1.inputs["cr_i"]
    if not defined(ins, cr):
        return
    seen["VMV_DECODE_1"].add(form)
    word = d.inputs["t2_i"]["mv"]
    if form.ignored and word & form.ignored == 0:
        seen["VMV_DECODE_3_ZERO"].add(form)
    if form.ignored and word & form.ignored == form.ignored:
        seen["VMV_DECODE_3_ONE"].add(form)
    for key in form.fields:
        group = "DST" if key in DEST_FIELDS else "SRC"
        seen[f"VMV_DECODE_2_{group}"].add((form, key, ins.fields[key]))
        if key == "scalar":
            seen["scalar_destinations"].add(ins.fields[key])
    a = e1.inputs["op_i"]["mva"] & mask(512)
    b = e1.inputs["op_i"]["mvb"]
    if form.alu is not None:
        sample_alu(seen, form, a, b, outputs)
        if form.sign in ("d", "s"):
            seen["VMV_ALU_2_" + form.sign.upper()].add((form, cr["vadd_sign"]))
    elif ins.op in ("vups", "vsrsm"):
        sample_conversion(seen, hit, ins, a, e1, e2, steps[i + 3])
    elif ins.op == "vconv":
        if len(set(elements(a, 16, 256))) == 16:
            seen["VMV_FP32_1"].add(a & mask(256))
    else:
        sample_permute(seen, ins, a, b, e1.inputs["sop_i"], cr, outputs)

    m, c, low, high = writes(outputs)
    if stage == 4 and not m["byp"]:
        hit("VMV_WR_1_W")
    if stage == 3 and not c["byp"]:
        hit("VMV_WR_1_UPS")
    if stage == 2:
        if "x" in ins.fields and m["byp"]:
            hit("VMV_WR_1_X")
        if c["we"] and c["stg"] == 2 and not c["byp"]:
            seen["VMV_WR_1_BM"].add(ins.op)
        if low["we"] and not high["we"]:
            hit("VMV_SWR_1_SINGLE")
        if high["we"] and low["we"] and high["dst"] == dict(cls=0, idx=low["dst"]["idx"] + 1):
            hit("VMV_SWR_1_PAIR")
        if low["we"] and e1.ins and i + 3 < len(steps):
            following = steps[i + 3]
            if not following.holds and not any(w["we"] for w in following.outputs["swr_o"]):
                hit("VMV_SWR_2")


def finish_sets(seen, hit):
    """Reduce complete sets within one trace. Partial sweeps never earn a hit."""
    def require(name, expected):
        if seen[name].issuperset(expected):
            hit(name)

    require("VMV_DECODE_1", FORMS)
    require("PIPE_ENV_CTL_1", (*FORMS, None))
    for group in ("SRC", "DST"):
        if group == "DST" and not seen["scalar_destinations"].issuperset(scalar_endpoints()):
            continue
        require("VMV_DECODE_2_" + group,
                ((f, key, end(pool)) for f in FORMS for key, (_, pool) in f.fields.items()
                 if (key in DEST_FIELDS) == (group == "DST") for end in (min, max)))
    for suffix in ("ZERO", "ONE"):
        require("VMV_DECODE_3_" + suffix, (f for f in FORMS if f.ignored))
    require("VMV_ALU_1", (f for f in FORMS if f.alu is not None))
    for sign in ("d", "s"):
        require("VMV_ALU_2_" + sign.upper(),
                ((f, bit) for f in FORMS if f.alu is not None and f.sign == sign for bit in range(2)))
    for suffix in ("EQUAL", "UNIT", "OPPOSITE", "MAX", "MIN"):
        require("VMV_ALU_3_" + suffix, range(3))
    for suffix in ("ZERO", "SUBNORMAL", "INF", "NAN"):
        require("VMV_ALU_4_" + suffix, (f for f in FORMS if f.sign == "bf"))
    require("VMV_CMP_1", ((size, lane) for size in range(3) for lane in range(64 >> size)))
    require("VMV_CMP_2", range(3))
    require("VMV_PERM_1", ((op, mode) for op in ("vshuffle", "vbcstshfl") for mode in range(64)))
    for amount in SHIFTS:
        require(f"VMV_PERM_2_{amount}", ("vshift", "vshift.align"))
    require("VMV_PERM_3", range(8))
    require("VMV_PERM_4", ((op, size, lane)
                           for op in ("vextract", "vinsert", "vextbcst", "imm") for size in range(4)
                           for lane in range(min(32 if op == "imm" else 64, 64 >> size))))
    require("VMV_PERM_5", ((op, size, at_limit)
                           for op in ("vextract", "vinsert", "vextbcst", "imm") for size in range(4)
                           if op != "imm" or size >= 2 for at_limit in (True, False)))
    require("VMV_PERM_6", (*range(10), "pair"))
    signs = {(s, bit) for s in ("d", "s") for bit in range(2)}
    require("VMV_PERM_6_EXTEND", ((size, s, bit) for size in range(2) for s, bit in signs))
    require("VMV_UPS_1", ((v, md) for v in ("x2c", "w2b", "w2c") for md in range(2)))
    require("VMV_UPS_2", signs)
    require("VMV_UPS_1_LIMIT", ((30, 0), (31, 1)))
    require("VMV_SRS_1", (0, 1))
    require("VMV_SRS_2", signs)
    require("VMV_SRS_1_ROUND", ROUNDING)
    require("VMV_SRS_1_SHIFT", range(59, 64))
    if len(seen["VMV_FP32_1"]) >= 4:
        hit("VMV_FP32_1")
    require("VMV_WR_1_BM", ("vshuffle", "vbcstshfl", "vconv"))
    require("PIPE_YOUNGEST_1", ("x", "cm"))


def overlapping(first, second):
    return first["idx"] == second["idx"] and first["mask"] & second["mask"]


def sample_arbitration(steps, t, seen, hit):
    """Only consider conflicts where the younger E2 result actually wins."""
    current = steps[t]
    m, c, low, high = writes(current.outputs)
    if all(w["we"] for w in (m, c, low, high)):
        hit("VMV_WR_1_PARALLEL")
    younger = steps[t - 2].ins if t >= 2 else None
    if not younger or not completed(younger, 2, current.outputs):
        return
    e3 = steps[t - 3].ins if t >= 3 else None
    if e3 and e3.op == "vups" and c["we"] and c["stg"] == 2:
        if overlapping(c["sel"], e3.destination()):
            seen["PIPE_YOUNGEST_1"].add("cm")
        if younger.op == "vshuffle":
            hit("VMV_YOUNG_2")
            if current.holds and all(h["out"]["vwr_c_o"] == c for h in current.holds):
                hit("VMV_YOUNG_2_STALL")
    e4 = steps[t - 4].ins if t >= 4 else None
    if e4 and e4.op == "vsrsm" and m["we"] and m["stg"] == 2:
        if overlapping(m["sel"], e4.destination()):
            seen["PIPE_YOUNGEST_1"].add("x")
        if younger.op == "vadd" and steps[t - 3].issued:
            hit("VMV_YOUNG_1")
        if defined(e4, steps[t - 3].inputs["cr_i"]) and steps[t - 1].outputs["flag_o"]["srs_of"]:
            hit("VMV_FLAG_1")
        if e3 and e3.op == "vsrsm" and t + 1 < len(steps) and completed(e3, 4, steps[t + 1].outputs):
            hit("VMV_YOUNG_1_REUSE")


def sample_read(steps, t, hit):
    """Observe the bypass case and old/new reads of the same x around writeback."""
    e1 = steps[t - 1].ins
    current = steps[t]
    m = current.outputs["vwr_m_o"]
    if not e1 or not m["we"] or not m["byp"] or e1.fields.get("a") != m["sel"]["idx"]:
        return
    read = current.inputs["op_i"]["mva"] & mask(512)
    if e1.form.alu is not None and read == m["data"]:
        if t + 1 < len(steps) and completed(e1, 2, steps[t + 1].outputs):
            hit("PIPE_RBW_2_BYPASS")
    if e1.op != "vups" or read == m["data"] or t + 2 >= len(steps):
        return
    old = steps[t - 1].outputs["vwr_m_o"]
    if not old["we"] or old["sel"] != m["sel"] or old["data"] != read:
        return
    if not completed(e1, 3, steps[t + 2].outputs):
        return
    hit("PIPE_RBW_2")
    following = current.ins
    if not current.holds or not following or following.fields.get("a") != m["sel"]["idx"]:
        return
    if not all(h["out"]["vwr_m_o"] == m and h["in"]["op_i"]["mva"] & mask(512) == read
               for h in current.holds):
        return
    if steps[t + 1].inputs["op_i"]["mva"] & mask(512) == m["data"]:
        hit("PIPE_WB_1_ONE" if len(current.holds) == 1 else "PIPE_WB_1_MANY")


def sample_hold(steps, t, hit):
    current = steps[t]
    holds = current.holds
    count = len(holds)
    if not count or not t:
        return
    suffix = "ONE" if count == 1 else "MANY"
    if t >= 11 and all(s.issued for s in steps[t - 11:t]) and all(s.ins for s in steps[t - 4:t]):
        if any(w["we"] for w in writes(current.outputs)):
            hit("PIPE_STEP_1_" + suffix)
    if count > 1:
        for name in ("vwr_m_o", "vwr_c_o"):
            write = current.outputs[name]
            if write["we"] and all(h["out"][name] == write for h in holds):
                hit("VMV_WR_2")
    ins = steps[t - 1].ins
    if ins is None:
        return
    hit("PIPE_ENV_STEP_1")
    held = operands(ins, current.inputs)
    if all(operands(ins, h["in"]) == held for h in holds):
        if count > 1:
            hit("PIPE_OPND_HOLD_1")
        if current.ins and t + 1 < len(steps):
            new = operands(current.ins, steps[t + 1].inputs)
            if any(key in held and key in new and held[key] != new[key] for key in ("a", "b", "s", "vp")):
                hit("PIPE_ENV_OPND_1_" + suffix)
    if ins.op == "vups" and t >= 3 and steps[t - 3].ins and steps[t - 3].ins.op == "vsrsm":
        if defined(ins, current.inputs["cr_i"]) and defined(steps[t - 3].ins, steps[t - 2].inputs["cr_i"]):
            flags = current.outputs["flag_o"]
            if flags["ups_of"] and flags["srs_of"] and all(h["out"]["flag_o"] == flags for h in holds):
                hit("VMV_FLAG_1_BOTH")


def sample_pipeline(steps, interrupted, after_reset, seen, hit):
    if after_reset is not None and quiet(after_reset):
        if (len(steps) >= 4 and all(s.ins for s in steps[-4:])
                and steps[-4].ins.op == "vsrsm" and steps[-3].ins.op in ("vups", "vsrsm")
                and steps[-2].ins.op not in ("vups", "vsrsm")):
            hit("VMV_RST_1")
        if len(steps) >= 11 and all(s.issued for s in steps[-11:]):
            hit("PIPE_RST_1")
        if interrupted and any(w["we"] for w in writes(interrupted[-1]["out"])):
            hit("PIPE_RST_2")

    last_seq = None
    empty = consecutive = 0
    for t, current in enumerate(steps):
        if current.issued:
            seq = current.inputs["pipe_i"]["seq"]
            if last_seq is None and seq == 0:
                hit("PIPE_SEQ_3")
            if last_seq == 15 and seq == 0:
                hit("PIPE_SEQ_1")
            if last_seq is not None and empty and seq == (last_seq + 1) % 16:
                hit("PIPE_SEQ_2")
            last_seq, empty = seq, 0
            seen["PIPE_ENV_CTL_1"].add(current.ins.form if current.ins else None)
        else:
            empty += 1
            if empty >= 11 and quiet(current.outputs):
                hit("PIPE_EMPTY_1")
        consecutive = 0 if current.holds or not any(w["we"] for w in writes(current.outputs)) else consecutive + 1
        if consecutive >= 4:
            hit("PIPE_STEP_2")
        if current.ins and t + 2 < len(steps):
            sample_result(steps, t, seen, hit)
        if t:
            sample_read(steps, t, hit)
        sample_hold(steps, t, hit)
        sample_arbitration(steps, t, seen, hit)

        # Observe an ignored, plausible D word after it would have reached E2.
        if not current.issued and t + 2 < len(steps) and quiet(steps[t + 2].outputs):
            words = [("held_words", h["in"]) for h in current.holds]
            for group, inputs in words + [("drain_words", current.inputs)]:
                slot = inputs["t2_i"]
                ins = decode(slot["mv"]) if slot["mv_v"] else None
                if ins and ins.form.alu is not None:
                    seen[group].add(slot["mv"])

        if t >= 4:
            first, gap, second = steps[t - 4:t - 1]
            if (first.ins and not gap.issued and second.ins and first.ins.op == second.ins.op
                    and first.ins.form.alu is not None and quiet(steps[t - 1].outputs)
                    and completed(first.ins, 2, second.outputs) and completed(second.ins, 2, current.outputs)):
                hit("PIPE_EMPTY_2")
                if t >= 6 and steps[t - 6].ins and not steps[t - 5].issued and quiet(gap.outputs):
                    if completed(steps[t - 6].ins, 2, first.outputs):
                        hit("PIPE_STEP_3")


def sample_off(cycles, hit):
    """The first reset edge starts the interval in which all bits are defined."""
    defined_cycles = cycles[1:]
    if not defined_cycles:
        return
    if all(not c["in"]["t2_i"]["mv_v"] for c in cycles):
        varied = (("t2_i", "mv"), ("op_i", "mva"), ("sop_i", "vp"), ("cr_i", "rnd"))
        if all(len({c["in"][bus][field] for c in cycles}) > 8 for bus, field in varied):
            hit("VMV_ENV_OFF_1")

    def zero(value):
        if isinstance(value, dict):
            return all(map(zero, value.values()))
        if isinstance(value, list):
            return all(map(zero, value))
        return value == 0

    if all(zero(c["out"]) for c in defined_cycles):
        hit("VMV_OFF_1")


def sample(cycles, hit):
    if not ENABLED:
        sample_off(cycles, hit)
        return
    seen = defaultdict(set)
    for steps, interrupted, after_reset in epochs(cycles):
        sample_pipeline(steps, interrupted, after_reset, seen, hit)
    if min(len(seen["held_words"]), len(seen["drain_words"])) >= 2:
        hit("PIPE_CTL_1")
    finish_sets(seen, hit)


# Directed programs use the same D/E1 driver, without any expected data.
STALL = object()
RESET = object()


def program(ports, packets):
    pipe = Pipeline(ports, random.Random(35))
    yield from pipe.beat(reset=True)
    for packet in packets:
        if packet is STALL:
            yield from pipe.beat(step=False)
        elif packet is RESET:
            yield from pipe.beat(reset=True)
        else:
            yield from pipe.beat(packet)
    for _ in range(5):
        yield from pipe.beat()


def instruction(op, size=0, sign="", variant="", regs=None, **values):
    form = next(f for f in BY_OP[op] if (f.size, f.sign, f.variant) == (size, sign, variant))
    # Separate sources from destinations so repeated probes keep their lane patterns.
    default = dict(x=3, a=1, b=2, r=7, scalar=4, src_bm=6)
    fields = {key: default.get(key, 0) for key in form.fields}
    fields.update(regs or {})
    return Packet(encode(form, fields), dict(sat=1, rnd=0) | values)


def scalar_endpoints():
    for cls in range(10):
        codes = [code for code, (kind, _) in SCALAR.items() if kind == cls]
        yield min(codes)
        yield max(codes)


def endpoints():
    yield NO_MV
    for form in FORMS:
        for bit, end in enumerate((min, max)):
            regs = {k: end(pool) for k, (_, pool) in form.fields.items()}
            word = encode(form, regs, form.ignored if bit else 0)
            yield Packet(word, dict(vadd_sign=bit, sat=1, rnd=0))
    # The encoded scalar endpoints need not be the endpoints within a class.
    for code in scalar_endpoints():
        yield instruction("vextract", 1, "s", regs={"scalar": code}, a=0x8001, vp=0)


def comparisons():
    for form in FORMS:
        if form.sign == "bf":
            a = lanes([0, 0x8000, 1, 0x807f, 0x7f80, 0xff80, 0x7f81, 0x3f80] * 4, 16)
            b = lanes([0x8000, 0, 0, 0x8000, 0xff80, 0x7f80, 0x3f80, 0x7fc0] * 4, 16)
            yield instruction(form.op, 1, "bf", a=a, b=b)
    for size in range(3):
        width = 8 << size
        for index in range(64 >> size):
            source = mask(512) ^ (mask(width) << (index * width))
            yield instruction("veqz", size, b=source)


def permutations():
    a = int.from_bytes(bytes(range(1, 65)), "little")
    b = int.from_bytes(bytes(range(65, 129)), "little")
    for mode in range(64):
        variant = "shuf" if mode & 1 else "x"
        yield instruction("vshuffle", variant=variant, a=a, b=b, vp=0xa5000000 | mode)
        yield instruction("vbcstshfl", mode % 4, variant=variant, vp=0x0123456789abcdef, r29=0xc0 | mode)
    for amount in SHIFTS:
        yield instruction("vshift", a=a, b=b, vp=amount)
        for pre in range(8):
            yield instruction("vshift.align", a=a, b=b, vp=amount, s1=pre | 0x38)
    for size in range(4):
        count = 64 >> size
        for index in range(32):
            yield instruction("vextbcst", size, variant="imm", regs={"imm": index}, a=a)
        for index in range(count + 2):
            yield instruction("vinsert", size, a=a, r29=index, vp=mask(64))
            yield instruction("vextract", size, "d", a=a, vp=index)
            yield instruction("vextbcst", size, variant="r", a=a, vp=index)
        if size < 2:
            for sign in ("d", "s"):
                for bit in range(2):
                    yield instruction("vextract", size, sign, a=1 << ((8 << size) - 1), vp=0, vadd_sign=bit)


def precision():
    for shift in (30, 31):
        yield instruction("vups", 0, "s", "x2c", a=1, s1=shift)
    for md in (0, 1):
        width = 32 << md
        yield instruction("vsrsm", md, "s", a=1 << (512 - width // 2), s1=0)
        for rnd in ROUNDING:
            source = lanes([3, -3, 5, -5, 1, -1, 2, -2] * (64 // width), width)
            yield instruction("vsrsm", md, "d", a=source, s1=1, rnd=rnd, srs_sign=1)
        for shift in range(59, 64):
            yield instruction("vsrsm", md, "s", s1=shift, sat=3)


def conflicts():
    add = instruction("vadd", 1, a=13, b=17)
    ups = instruction("vups", 0, "s", "x2c", a=1, s1=31)
    srs = instruction("vsrsm", 0, "s", regs={"w": 7}, a=1 << 30, s1=0)
    # Overlap wh3 and x3, then immediately use the same port again.
    yield from (srs, srs, add, None, STALL, None, None)
    # Both flags live on the same stalled beat, then E2 beats E3 on cm0.
    yield from (srs, None, ups, STALL, STALL, instruction("vshuffle", variant="shuf"),
                None, STALL, None, None)
    # The first UPS reads old x3 throughout the hold, the second reads new x3.
    for duration in (1, 3):
        read = instruction("vups", 0, "s", "x2c", regs={"a": 3}, s1=0)
        yield from (add, instruction("vsub", a=41, b=9), read)
        yield from [STALL] * duration
        yield from (read, None, None, None)
    yield from (add, None, add, None, add, None, None)
    # Reset with an active write or flag in every local stage.
    yield from [add] * 8
    yield from (srs, srs, instruction("vshuffle", variant="shuf"), ups, STALL, RESET, add)


def directed(ports):
    if not ports.params["TIER2"]:
        return []
    return [(generate.__name__, program(ports, generate()))
            for generate in (endpoints, comparisons, permutations, precision, conflicts)]
