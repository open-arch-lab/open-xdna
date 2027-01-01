"""Pin-level stimulus and functional coverage for ct_srs."""

import random
from itertools import product
from typing import NamedTuple

from ports import Ports
from ct_srs_model import ROUNDING, defined


# SRS_LANE in ct_srs_e order, (accumulator bits, result bits).
WIDTHS = ((32, 8), (64, 16), (32, 16), (64, 32))
SATURATION = (0, 1, 3)
SHIFTS = tuple(product(range(4), range(64)))
# sample() receives plain integers, whose leading zero lanes cannot reveal the port width.
SOURCE_BITS = Ports("ct_srs").params["SRC_W"]
REMAINDERS = ("ZERO", "LESS", "HALF", "MORE")
EDGES = ("LOW", "HIGH", "BELOW", "ABOVE")
POINTS = {
    "SRS_STEP_1": "Four operations advance without a stall through the fourth result",
    "SRS_STEP_2_ONE": "All stages occupied, exactly one stall cycle, then resume",
    "SRS_STEP_2_MANY": "All stages occupied, at least two stall cycles, then resume",
    "SRS_STEP_3": "E1 data and control change between stalled cycles before a fresh issue",
    "SRS_OUT_1": "Four consecutive operations give alternating flags and four distinct results",
    "SRS_OF_1": "The only nonzero source lane sets overflow",
    "SRS_OF_2": "A lone negative source rounds to zero for an unsigned target and sets overflow",
    "SRS_OF_3": "A lone source overflows on a left shift",
    "SRS_OF_4": "The only nonzero quotient is at the upper bound and rounding sets overflow",
    "SRS_SAT_2": "A lone signed minimum sets overflow under symmetric saturation",
    # Additional interactions and corner cases.
    "SRS_STEP_1_FILL": "The first issue returns after stalls before the second and third advances",
    "SRS_STEP_2_RESTALL": "Two full stalls separated by exactly one advance",
    "SRS_STEP_3_HELD": "E1 remains unchanged throughout a stall and on release",
    "SRS_STEP_1_BAD_SAT": "Reserved saturation between two distinct defined operations",
    "SRS_STEP_1_BAD_RND": "Reserved rounding between two distinct defined operations",
    "SRS_STEP_2_BAD_RND": "Reserved rounding stalls in E3 while a defined result is held in E4",
    "SRS_OUT_1_MODES": "All four modes in the alternating, distinct, uninterrupted sequence",
    "SRS_LANE_1_PADDING": "A nonzero upper half is immediately followed by narrow zero padding",
    "SRS_SHIFT_1_REVERSAL": "The same 64-bit source changes from shift 59 to 60 and overflows",
    "SRS_SHIFT_2_STICKY": "Shift 59 distinguishes an exact tie from a tie plus the least bit",
    "SRS_OF_1_EVERY": "Each lane in every mode is the sole cause of overflow",
    "SRS_OF_3_POS": "A positive left shift exceeds signed 64-bit range with saturation",
    "SRS_OF_3_NEG": "A negative left shift exceeds signed 64-bit range with saturation",
    "SRS_OF_4_RECOVER": "Rounding brings a signed quotient one below the lower limit into range",
    "SRS_SAT_2_SWITCH": "The signed minimum switches from regular to symmetric saturation",
}
for mode in range(4):
    POINTS[f"SRS_LANE_1_M{mode}"] = f"Mode {mode}, every lane alone nonzero at input and output"
for mode, shift in SHIFTS:
    POINTS[f"SRS_SHIFT_1_M{mode}_SH{shift}"] = f"Mode {mode}, shift {shift}, nonzero source"
for rnd, rem, parity, sign in product(ROUNDING, REMAINDERS, ("EVEN", "ODD"), ("POS", "NEG")):
    POINTS[f"SRS_SHIFT_2_R{rnd}_{rem}_{parity}_{sign}"] = (
        f"Rounding {rnd}, remainder {rem}, floor quotient {parity}, source {sign}, no clipping"
    )
for signed, sat in product(range(2), SATURATION):
    POINTS[f"SRS_RANGE_1_SIGN{signed}_SAT{sat}"] = f"Target sign {signed}, saturation {sat}"
    for mode, edge in product(range(4), EDGES):
        POINTS[f"SRS_RANGE_2_M{mode}_SIGN{signed}_SAT{sat}_{edge}"] = (
            f"Mode {mode}, sign {signed}, saturation {sat}, isolated endpoint {edge}"
        )
for direction, sat in product(("POS", "NEG"), SATURATION):
    POINTS[f"SRS_SAT_1_{direction}_SAT{sat}"] = f"Overflow direction {direction}, saturation {sat}"
EXCLUDED = {}


def limits(target, signed, sat):
    """SRS_RANGE, including the asymmetric endpoint removed by symmetric saturation."""
    if not signed:
        return 0, (1 << target) - 1
    half = 1 << (target - 1)
    return -half + (sat == 3), half - 1


def pack_lanes(width, values):
    mask = (1 << width) - 1
    return sum((value & mask) << (lane * width) for lane, value in enumerate(values))


def signed_lanes(source, width):
    """Decode each accumulator independently, even for an unsigned target."""
    mask = (1 << width) - 1
    sign_bit = 1 << (width - 1)
    values = []
    for pos in range(0, SOURCE_BITS, width):
        bits = (source >> pos) & mask
        values.append(bits - (1 << width) if bits & sign_bit else bits)
    return values


def near_limit(rng, shift, low, high):
    """Choose a quotient near an endpoint and a remainder near zero, half or one unit."""
    endpoint = rng.choice((low, high, 0, rng.randint(-8, 8)))
    if shift >= 60:
        return (endpoint >> (64 - shift)) + rng.randint(-1, 1)
    quotient = endpoint + rng.randint(-1, 1)
    if not shift:
        return quotient
    half = 1 << (shift - 1)
    remainder = rng.choice((0, 1, half - 1, half, half + 1, 2 * half - 1))
    return (quotient << shift) + remainder


def source_vector(rng, bits, mode, signed, sat, shift):
    """Mix independent lane noise, source extremes, target boundaries and isolated lanes."""
    width, target = WIDTHS[mode]
    count = bits // width
    low, high = limits(target, signed, sat)
    pattern = rng.randrange(8)
    if pattern < 2:
        return rng.getrandbits(bits)
    if pattern == 2:
        edge = 1 << (width - 1)
        choices = (-edge, -edge + 1, edge - 1, edge - 2, -1, 0, 1)
        values = (rng.choice(choices) for _ in range(count))
    elif pattern == 3:
        # Keep most lanes small so a single overflowing lane can determine of_o.
        values = [rng.randint(-7 if signed else 0, 7) for _ in range(count)]
        values[rng.randrange(count)] = rng.getrandbits(width)
    elif pattern == 4:
        values = [0] * count
        values[rng.randrange(count)] = near_limit(rng, shift, low, high)
    elif pattern == 5:
        values = [rng.choice((-1, 1)) * (1 << rng.randrange(width)) + rng.randint(-1, 1)
                  for _ in range(count)]
    else:
        # Packing also exercises wraparound when a requested quotient cannot fit.
        values = (near_limit(rng, shift, low, high) for _ in range(count))
    return pack_lanes(width, values)


def random_operation(ports, rng, next_shift):
    """Build one E1 operand and all its controls together."""
    bits = ports.params["SRC_W"]
    if rng.random() < 0.12:
        # Include all reserved sat_i and rnd_i combinations with arbitrary data.
        return ports.noise(rng)

    sat = rng.choice(SATURATION)
    rnd = rng.choice(ROUNDING)
    signed = rng.getrandbits(1)
    kind = rng.random()
    if kind < 0.2:
        # Exercise the full rounding cross with either source sign, without clipping.
        mode = rng.randrange(4)
        width, _ = WIDTHS[mode]
        signed = 1
        shift = rng.randint(2, min(59, width - 4))
        half = 1 << (shift - 1)
        residues = (0, half - 1, half, half + 1)
        values = [(rng.choice((-5, -4, 2, 3)) << shift) + rng.choice(residues)
                  for _ in range(bits // width)]
        source = pack_lanes(width, values)
    else:
        if kind < 0.7:
            mode, shift = next_shift
        else:
            mode = rng.randrange(4)
            shift = rng.choice((0, 0, 1, 2, 3, 8, 15, 16, 30, 31, 32, 33, 58, 59, 60, 61, 62, 63))
        source = source_vector(rng, bits, mode, signed, sat, shift)
    return ports.idle(mode_i=mode, sign_i=signed, sat_i=sat, rnd_i=rnd, sh_i=shift, src_i=source)


def random_trace(ports, rng):
    """No feedback or reset port. Vary advancement and E1 replacement independently."""
    shifts = []
    operation = None
    for t in range(8192):
        if t % 64 == 0:
            advance = rng.choice((0.2, 0.55, 0.85, 0.98, 1.0))
        if t % 47 == 0:
            replace = rng.choice((0.0, 0.3, 0.8, 1.0))
        if not shifts:
            shifts = list(SHIFTS)
            rng.shuffle(shifts)
        if operation is None:
            operation = random_operation(ports, rng, shifts[-1])
        enable = int(rng.random() < advance)
        yield operation | {"en_i": enable}
        # A discarded or undefined operation must not consume a mode/shift pair.
        if enable and defined(operation) and operation["src_i"]:
            if (operation["mode_i"], operation["sh_i"]) == shifts[-1]:
                shifts.pop()
        if enable or rng.random() < replace:
            operation = None
    # Observe both outputs of even the last accepted operation.
    for _ in range(3):
        yield ports.noise(rng, en_i=1)


def single(ports, mode, value, *, lane=0, signed=1, sat=0, rnd=0, shift=0):
    """One selected lane with all neighbours at zero."""
    width, _ = WIDTHS[mode]
    source = (value & ((1 << width) - 1)) << (lane * width)
    return ports.idle(en_i=1, mode_i=mode, sign_i=signed, sat_i=sat, rnd_i=rnd,
                      sh_i=shift, src_i=source)


def directed(ports):
    rng = random.Random(1)

    def drain():
        return [ports.noise(rng, en_i=1) for _ in range(3)]

    # Each source overflows in isolation. Truncation leaves a visible lane tag.
    sweep = []
    for mode, (width, target) in enumerate(WIDTHS):
        for lane in range(ports.params["SRC_W"] // width):
            value = (1 << (target - 1)) + lane + 1
            sweep.append(single(ports, mode, value, lane=lane))
    # Stall on both sides of the first defined flag. The next flag is different.
    sweep[1:1] = [ports.noise(rng, en_i=0), single(ports, 3, 7),
                  ports.noise(rng, en_i=0), ports.noise(rng, en_i=0)]
    yield "lane sweep", sweep + drain()

    bounds = []
    for mode, (_, target) in enumerate(WIDTHS):
        for signed, sat in product(range(2), SATURATION):
            low, high = limits(target, signed, sat)
            for value in (high, high + 1, low, low - 1):
                bounds.append(single(ports, mode, value, signed=signed, sat=sat))
        for sat in (1, 3):
            bounds.append(single(ports, mode, -(1 << (target - 1)), sat=sat))
    yield "range endpoints", bounds + drain()

    rounding = []
    for mode, (_, target) in enumerate(WIDTHS):
        for sat in SATURATION:
            low, high = limits(target, 1, sat)
            # An unsigned negative rounding to zero, a carry out, and a carry back in.
            rounding.append(single(ports, mode, -1, signed=0, sat=sat, rnd=12, shift=4))
            for value in ((high << 4) + 7, (high << 4) + 8, (low << 4) - 1):
                rounding.append(single(ports, mode, value, sat=sat, rnd=12, shift=4))
    yield "isolated rounding", rounding + drain()

    wide = []
    for mode in (1, 3):
        for value in (5 << 58, (5 << 58) + 1):
            wide.append(single(ports, mode, value, rnd=12, shift=59))
        for value in ((1 << 63) - 1, -(1 << 63)):
            for shift in (59, 60, 61, 62, 63):
                wide.append(single(ports, mode, value, sat=3, rnd=12, shift=shift))
    yield "wide shifts", wide + drain()


class Observation(NamedTuple):
    issue: int
    inputs: dict
    result_cycle: int
    overflow: int | None
    result: int | None


def completed(cycles):
    """Join each accepted E1 with the first cycles in which it drives E3 and E4."""
    enabled = [t for t, cycle in enumerate(cycles) if cycle["in"]["en_i"]]
    for issue, second, third in zip(enabled, enabled[1:], enabled[2:]):
        if third + 1 == len(cycles):
            break
        inputs = cycles[issue]["in"]
        flag = data = None
        if defined(inputs):
            flag = cycles[second + 1]["out"]["of_o"]
            data = cycles[third + 1]["out"]["res_o"]
        # Keep reserved operations in sequence without sampling their undefined values.
        yield Observation(issue, inputs, third + 1, flag, data)


def sample_pipeline(cycles, ops, hit):
    """Count a stall only after even the operation issued on release has returned."""
    if len(ops) >= 3:
        first, second, third = ops[:3]
        if (first.issue == 0 and second.issue > 1 and third.issue > second.issue + 1
                and first.overflow and first.result and second.overflow == 0
                and all(c["out"]["of_o"] for c in cycles[second.issue + 1:third.issue + 1])):
            hit("SRS_STEP_1_FILL")

    last_stall = None
    for j in range(3, len(ops)):
        window = ops[j - 3:j + 1]
        e4, e3, e2, release = window
        if any(op.result is None for op in window):
            continue
        distinct = len({op.result for op in window}) == 4
        if release.result_cycle - e4.issue == 6:
            hit("SRS_STEP_1")
            if distinct and all(a.overflow != b.overflow for a, b in zip(window, window[1:])):
                hit("SRS_OUT_1")
                if len({op.inputs["mode_i"] for op in window}) == 4:
                    hit("SRS_OUT_1_MODES")

        stalled = cycles[e2.issue + 1:release.issue]
        if not stalled or not distinct or e3.overflow == e2.overflow:
            continue
        held = cycles[release.issue]["out"]
        if not all(defined(c["in"]) and c["out"] == held for c in stalled):
            continue
        hit("SRS_STEP_2_ONE" if len(stalled) == 1 else "SRS_STEP_2_MANY")
        if last_stall == j - 1:
            hit("SRS_STEP_2_RESTALL")
        last_stall = j

        bundles = [c["in"] for c in stalled]
        if all(i == release.inputs | {"en_i": 0} for i in bundles):
            hit("SRS_STEP_3_HELD")
        for a, b in zip(bundles, bundles[1:]):
            changed = any(a[k] != b[k] for k in ("mode_i", "sign_i", "sat_i", "rnd_i", "sh_i"))
            if changed and len({a["src_i"], b["src_i"], release.inputs["src_i"]}) == 3:
                hit("SRS_STEP_3")
                break


def sample_reserved(cycles, ops, hit):
    """The bracketing operations must both return, with distinguishable outputs."""
    for before, bad, after in zip(ops, ops[1:], ops[2:]):
        if bad.result is not None or before.result is None or after.result is None:
            continue
        if before.result == after.result or before.overflow == after.overflow:
            continue
        bad_sat = bad.inputs["sat_i"] == 2
        bad_rnd = bad.inputs["rnd_i"] not in ROUNDING
        if bad_sat == bad_rnd:
            continue
        if after.issue - before.issue == 2:
            hit("SRS_STEP_1_BAD_SAT" if bad_sat else "SRS_STEP_1_BAD_RND")
        # When the reserved operation reaches E3 only res_o can be checked.
        held = cycles[before.result_cycle:bad.result_cycle]
        if bad_rnd and len(held) > 1 and all(c["out"]["res_o"] == before.result for c in held):
            hit("SRS_STEP_2_BAD_RND")


def sample_neighbors(ops, hit):
    half = SOURCE_BITS // 4
    for prev, curr in zip(ops, ops[1:]):
        if prev.result is None or curr.result is None or prev.result == curr.result:
            continue
        if curr.issue != prev.issue + 1 or curr.result_cycle != prev.result_cycle + 1:
            continue
        a, b = prev.inputs, curr.inputs
        width, target = WIDTHS[a["mode_i"]]
        if a["mode_i"] >= 2 and b["mode_i"] < 2 and prev.result >> half and curr.result >> half == 0:
            hit("SRS_LANE_1_PADDING")

        if width == 64 and a["sh_i"] == 59:
            if b == a | {"sh_i": 60} and not prev.overflow and curr.overflow:
                hit("SRS_SHIFT_1_REVERSAL")
            # A positive even quotient with no fractional bits below the half bit.
            if (a["rnd_i"] == 12 and a["src_i"] == 5 << 58
                    and b == a | {"src_i": a["src_i"] + 1}):
                hit("SRS_SHIFT_2_STICKY")

        minimum = (1 << width) - (1 << (target - 1))
        if (a["sign_i"] and a["sat_i"] == 1 and a["sh_i"] == 0 and a["src_i"] == minimum
                and b == a | {"sat_i": 3} and not prev.overflow and curr.overflow):
            hit("SRS_SAT_2_SWITCH")


def sample_rounding(op, values, low, high, hit):
    """Classify the floor quotient and nonnegative remainder, never the rounded result."""
    shift = op.inputs["sh_i"]
    if not 0 < shift < 60:
        return
    half = 1 << (shift - 1)
    for value in values:
        if not value:
            continue
        q, r = divmod(value, 1 << shift)
        # Neither candidate result can clip, so the rounding choice reaches res_o.
        if not low <= q < high:
            continue
        if r == 0:
            rem = "ZERO"
        elif r < half:
            rem = "LESS"
        elif r == half:
            rem = "HALF"
        else:
            rem = "MORE"
        parity = "ODD" if q & 1 else "EVEN"
        sign = "NEG" if value < 0 else "POS"
        hit(f"SRS_SHIFT_2_R{op.inputs['rnd_i']}_{rem}_{parity}_{sign}")


def sample_isolated(op, value, low, high, hit):
    """All other lanes are zero. No other overflow can mask the selected lane."""
    inputs = op.inputs
    mode, signed, sat = inputs["mode_i"], inputs["sign_i"], inputs["sat_i"]
    shift = inputs["sh_i"]
    if shift == 0:
        # No shift makes y visible directly on the input, even if res_o clips.
        for edge, boundary in zip(EDGES, (low, high, low - 1, high + 1)):
            if value == boundary and op.overflow == (value < low or value > high):
                hit(f"SRS_RANGE_2_M{mode}_SIGN{signed}_SAT{sat}_{edge}")
        if signed and op.overflow:
            if value > high:
                hit(f"SRS_SAT_1_POS_SAT{sat}")
            if value < low:
                hit(f"SRS_SAT_1_NEG_SAT{sat}")
            if sat == 3 and value == low - 1:
                hit("SRS_SAT_2")
    elif shift >= 60:
        if op.overflow:
            hit("SRS_OF_3")
            if signed and sat:
                wide = value << (64 - shift)
                if wide >= 1 << 63:
                    hit("SRS_OF_3_POS")
                if wide < -(1 << 63):
                    hit("SRS_OF_3_NEG")
    else:
        q, r = divmod(value, 1 << shift)
        # With q=-1 only -1 and 0 are possible. Disable clamping to distinguish them.
        if not signed and not sat and q == -1 and r and op.overflow and op.result == 0:
            hit("SRS_OF_2")
        if q == high and r and op.overflow:
            hit("SRS_OF_4")
        if signed and q == low - 1 and r and not op.overflow:
            hit("SRS_OF_4_RECOVER")


def sample(cycles, hit):
    """Sample completed operations only. The scoreboard checks all defined output bits."""
    ops = list(completed(cycles))
    sample_pipeline(cycles, ops, hit)
    sample_reserved(cycles, ops, hit)
    sample_neighbors(ops, hit)

    isolated = [set() for _ in WIDTHS]
    overflow = [set() for _ in WIDTHS]
    for op in ops:
        if op.result is None:
            continue
        inputs = op.inputs
        mode, signed, sat = inputs["mode_i"], inputs["sign_i"], inputs["sat_i"]
        width, target = WIDTHS[mode]
        low, high = limits(target, signed, sat)
        source = inputs["src_i"]
        values = signed_lanes(source, width)
        if source:
            hit(f"SRS_SHIFT_1_M{mode}_SH{inputs['sh_i']}")
            hit(f"SRS_RANGE_1_SIGN{signed}_SAT{sat}")
            sample_rounding(op, values, low, high, hit)

        active = [lane for lane, value in enumerate(values) if value]
        if len(active) == 1:
            lane = active[0]
            lane_mask = ((1 << target) - 1) << (lane * target)
            if op.result and not op.result & ~lane_mask:
                isolated[mode].add(lane)
            if op.overflow:
                overflow[mode].add(lane)
                hit("SRS_OF_1")
            sample_isolated(op, values[lane], low, high, hit)
        elif not active:
            sample_isolated(op, 0, low, high, hit)

    for mode, (width, _) in enumerate(WIDTHS):
        if len(isolated[mode]) == SOURCE_BITS // width:
            hit(f"SRS_LANE_1_M{mode}")
    if all(len(lanes) == SOURCE_BITS // width for lanes, (width, _) in zip(overflow, WIDTHS)):
        hit("SRS_OF_1_EVERY")
