"""Pin stimulus and same-cycle functional coverage for ct_ups."""

from collections import defaultdict
from itertools import product
from typing import NamedTuple

from ports import Ports


class Format(NamedTuple):
    element: int
    width: int
    lanes: int

    @property
    def used(self):
        return self.element * self.lanes


# sample() and the coverage registry have no ports argument. Use the same
# parameter selection as run_model, with formats in ct_ups_e order (section 4).
SRC_W = Ports("ct_ups").params["SRC_W"]
FORMATS = tuple(
    Format(e, w, min(SRC_W // e, 1024 // w))
    for e, w in ((8, 32), (16, 64), (16, 32), (32, 64))
)
MODES = range(len(FORMATS))
CONTROLS = tuple(product(MODES, range(64), range(2), range(2)))

POINTS = {
    "UPS_LANE_1": "Walk a single nonzero element through every lane of every mode",
    "UPS_SHIFT_1": "Every mode and shift with both signs and both saturation settings",
    "UPS_SHIFT_2_SIGNED": "A negative element extends without overflow",
    "UPS_SHIFT_2_UNSIGNED": "An unsigned element with its top bit set fits after extension",
    "UPS_SHIFT_3_ZERO": "Zero source",
    "UPS_SHIFT_3_ONE": "Source element +1",
    "UPS_SHIFT_3_NEG_ONE": "Signed source element -1",
    "UPS_SHIFT_3_MAX": "Signed and unsigned source maxima in every mode",
    "UPS_SHIFT_3_MIN": "Signed source minimum in every mode",
    "UPS_OF_1": "Exact lower limit with no overflow in any lane",
    "UPS_OF_2": "Upper limit plus one is the only overflow",
    "UPS_OF_3": "Largest reachable fitting positive result for every mode and sign",
    "UPS_OF_4": "Only the shift increases by one, from fitting to overflowing",
    "UPS_OF_5": "Each lane alone overflows while all other lanes carry nonzero data",
    "UPS_OF_6": "Nonzero source overflows at every shift from W through 63",
    "UPS_OF_7": "All-zero source shifted by 63 in every mode",
    "UPS_SAT_1_POS_WRAP": "Positive overflow with saturation disabled",
    "UPS_SAT_1_POS_CLAMP": "Positive overflow with saturation enabled",
    "UPS_SAT_1_NEG_WRAP": "Negative overflow with saturation disabled",
    "UPS_SAT_1_NEG_CLAMP": "Negative overflow with saturation enabled",

    # Additional crossings and consecutive samples.
    "UPS_SHIFT_1_MID": "Shift 32 places fitting data in the upper half of a 64-bit lane",
    "UPS_SHIFT_2_FLIP": "Only sign changes, changing the result without overflow",
    "UPS_OF_1_REINTERPRET": "Changing signed minimum to unsigned flips only the flag",
    "UPS_OF_1_LAST": "Signed -1 fits exactly at shift 63 in a 64-bit lane",
    "UPS_OF_2_UNSIGNED": "Unsigned input reaches upper limit plus one with saturation on",
    "UPS_OF_4_NEGATIVE": "A fitting negative non-power of two overflows one shift later",
    "UPS_OF_5_MOVE": "The sole overflowing lane moves to its neighbor on the next cycle",
    "UPS_OF_6_EQUAL": "Both signs wrap to zero at exactly W",
    "UPS_OF_6_ABOVE": "Both signs saturate together beyond W",
    "UPS_SAT_1_MIXED": "Toggle saturation with both overflows and both fitting neighbors",
    "UPS_SAT_1_ALIAS": "At shift W-1, -1 and -3 give the same low bits and different flags",
    "UPS_SAT_1_IN_RANGE": "Only saturation changes, with nonzero fitting results unchanged",
}
EXCLUDED = {}
if SRC_W == 256:
    EXCLUDED["UPS_LANE_2"] = "Section 4 uses all 256 source bits in each of the four modes."
    POINTS["UPS_LANE_1_CLEAR"] = "Switch to a half-filled result and observe the upper half clear"
else:
    POINTS["UPS_LANE_2"] = "Vary every unused bit with fixed controls, active data and outputs"


# A single occurrence cannot cover a whole set of modes, shifts or lanes.
# Keep the required combinations explicit, including both source widths.
LANES = {(mode, lane) for mode, fmt in enumerate(FORMATS) for lane in range(fmt.lanes)}
CROSSES = {
    "UPS_LANE_1": LANES,
    "UPS_SHIFT_1": set(CONTROLS),
    "UPS_SHIFT_3_MAX": set(product(MODES, range(2))),
    "UPS_SHIFT_3_MIN": set(MODES),
    "UPS_OF_3": set(product(MODES, range(2), range(2))),
    "UPS_OF_5": {(mode, lane, negative, sat) for mode, lane in LANES
                 for negative, sat in product(range(2), repeat=2)},
    "UPS_OF_6": {(mode, shift) for mode, fmt in enumerate(FORMATS) for shift in range(fmt.width, 64)},
    "UPS_OF_7": set(product(MODES, range(2), range(2))),
    "UPS_OF_1_REINTERPRET": set(MODES),
    "UPS_OF_1_LAST": {mode for mode, fmt in enumerate(FORMATS) if fmt.width == 64},
    "UPS_OF_2_UNSIGNED": set(MODES),
    "UPS_OF_4_NEGATIVE": set(MODES),
    "UPS_SAT_1_MIXED": set(MODES),
    "UPS_SAT_1_ALIAS": set(MODES),
}


def edge_values(fmt, shift, sign):
    """Representable source values near the input and shifted signed limits."""
    top = 1 << (fmt.element - sign)
    low = -top if sign else 0
    values = {low, low + 1, 0, 1, top - 2, top - 1}
    if sign:
        values.add(-1)
    # The first positive overflow is ceil(2**(W-1) / 2**shift).
    limit = 1 << max(0, fmt.width - 1 - shift)
    for boundary in (limit, -limit):
        for value in range(boundary - 1, boundary + 2):
            if low <= value < top:
                values.add(value)
    return sorted(values)


def random_source(rng, fmt, shift, sign):
    """Mix full-width noise, isolated lanes, broadcasts and mixed edge cases."""
    source = rng.getrandbits(SRC_W)
    kind = rng.random()
    if kind < 0.35:
        return source

    mask = (1 << fmt.element) - 1
    edges = edge_values(fmt, shift, sign)
    # Leave the unused part of the port random even for sparse vectors.
    source &= ~((1 << fmt.used) - 1)
    if kind < 0.55:
        value = rng.choice(edges) or 1
        return source | ((value & mask) << (rng.randrange(fmt.lanes) * fmt.element))

    broadcast = rng.choice(edges) if kind < 0.65 else None
    for lane in range(fmt.lanes):
        value = broadcast
        if value is None:
            value = rng.choice(edges) if rng.random() < 0.8 else rng.getrandbits(fmt.element)
        source |= (value & mask) << (lane * fmt.element)
    return source


def random_trace(ports, rng):
    """Shuffle the full control space six times, with occasional one-input changes."""
    controls = list(CONTROLS)
    for sweep in range(6):
        rng.shuffle(controls)
        for mode, shift, sign, sat in controls:
            fmt = FORMATS[mode]
            source = (rng.getrandbits(SRC_W) if sweep == 0
                      else random_source(rng, fmt, shift, sign))
            inputs = ports.idle(mode_i=mode, sign_i=sign, sat_i=sat, sh_i=shift, src_i=source)
            yield inputs

            # There is no feedback or state. Change one field with all others fixed.
            change = rng.random()
            if change < 0.08:
                yield inputs | {"sat_i": 1 - sat}
            elif change < 0.16:
                yield inputs | {"sign_i": 1 - sign}
            elif change < 0.24 and shift < 63:
                yield inputs | {"sh_i": shift + 1}
            elif change < 0.32 and fmt.used < SRC_W:
                noise = rng.getrandbits(SRC_W - fmt.used) << fmt.used
                yield inputs | {"src_i": source ^ noise}


def lane_walk(ports):
    """Walk the source sign bit, observing each destination separately."""
    for mode, fmt in enumerate(FORMATS):
        for lane in range(fmt.lanes):
            sign_bit = (lane + 1) * fmt.element - 1
            yield ports.idle(mode_i=mode, sign_i=1, src_i=1 << sign_bit)


def overflow_walk(ports):
    """Keep every neighbor in range while moving one overflow across the vector."""
    for mode, fmt in enumerate(FORMATS):
        ones = sum(1 << (lane * fmt.element) for lane in range(fmt.lanes))
        mask = (1 << fmt.element) - 1
        for value, sat in product((2, -3), range(2)):
            neighbors = ones if value > 0 else ones * mask
            for lane in range(fmt.lanes):
                offset = lane * fmt.element
                source = (neighbors & ~(mask << offset)) | ((value & mask) << offset)
                yield ports.idle(mode_i=mode, sign_i=1, sat_i=sat, sh_i=fmt.width - 2, src_i=source)


def limits(ports):
    """Keep unrelated fields fixed on each side of a boundary."""
    for mode, fmt in enumerate(FORMATS):
        base = ports.idle(mode_i=mode)
        mask = (1 << fmt.element) - 1
        for sign, sat in product(range(2), repeat=2):
            bits = fmt.element - sign
            last = fmt.width - 1 - bits
            maximum = base | {"sign_i": sign, "sat_i": sat, "src_i": (1 << bits) - 1}
            yield maximum | {"sh_i": last}
            yield maximum | {"sh_i": last + 1}

        # The signed minimum and unsigned upper limit plus one share a bit pattern.
        top = base | {"src_i": 1 << (fmt.element - 1), "sh_i": fmt.width - fmt.element}
        yield top | {"sign_i": 1}
        yield top
        yield top | {"sat_i": 1}

        signed = base | {"sign_i": 1}
        for shift in (fmt.width - 3, fmt.width - 2):
            yield signed | {"src_i": -3 & mask, "sh_i": shift}
        for value in (-1, -3):
            yield signed | {"src_i": value & mask, "sh_i": fmt.width - 1}

        # Place the nearest fitting and overflowing values side by side.
        mixed = sum((v & mask) << (lane * fmt.element)
                    for lane, v in enumerate((-3, -2, 1, 2)))
        for sat in range(2):
            yield signed | {"sat_i": sat, "sh_i": fmt.width - 2, "src_i": mixed}
        for sign, sat in product(range(2), repeat=2):
            yield base | {"sign_i": sign, "sat_i": sat, "sh_i": 63}


def directed(ports):
    return [
        ("lane walk", lane_walk(ports)),
        ("overflow walk", overflow_walk(ports)),
        ("limits", limits(ports)),
    ]


class Sample:
    """Classify source elements for coverage. Only the model judges the outputs."""

    def __init__(self, cycle):
        self.inputs = inputs = cycle["in"]
        self.mode = inputs["mode_i"]
        self.shift = inputs["sh_i"]
        self.sign = inputs["sign_i"]
        self.sat = inputs["sat_i"]
        self.source = inputs["src_i"]
        self.result = cycle["out"]["res_o"]
        self.flag = cycle["out"]["of_o"]

        self.fmt = fmt = FORMATS[self.mode]
        self.limit = 1 << (fmt.width - 1)
        self.values = []
        for lane in range(fmt.lanes):
            raw = (self.source >> (fmt.element * lane)) & ((1 << fmt.element) - 1)
            if self.sign and raw >= 1 << (fmt.element - 1):
                raw -= 1 << fmt.element
            self.values.append(raw)

        # Keep all the bits here, including those that wrap away on res_o.
        self.exact = [value << self.shift for value in self.values]
        over = [lane for lane, value in enumerate(self.exact)
                if value < -self.limit or value >= self.limit]
        self.sole = over[0] if self.flag and len(over) == 1 else None


def sample_changes(prev, cur, toggled, hit):
    """Observe only adjacent samples with the specified fields held constant."""
    changed = {key for key in cur.inputs if cur.inputs[key] != prev.inputs[key]}
    fmt = cur.fmt
    if changed == {"src_i"}:
        delta = prev.source ^ cur.source
        pad_mask = (1 << (SRC_W - fmt.used)) - 1
        if (0 < prev.source >> fmt.used < pad_mask and 0 < cur.source >> fmt.used < pad_mask
                and delta & ((1 << fmt.used) - 1) == 0
                and prev.result == cur.result and prev.flag == cur.flag):
            toggled[cur.mode] |= delta >> fmt.used

        if (prev.sole is not None and cur.sole == prev.sole + 1
                and prev.result != cur.result):
            hit("UPS_OF_5_MOVE")
        if (cur.sign and not cur.sat and cur.shift == fmt.width - 1
                and prev.values[0] == -1 and cur.values[0] == -3
                and not prev.flag and cur.sole == 0 and prev.result == cur.result):
            hit("UPS_SAT_1_ALIAS", cur.mode)

    if changed == {"sign_i"}:
        if not prev.flag and not cur.flag and prev.result != cur.result:
            hit("UPS_SHIFT_2_FLIP")
        if (not cur.sign and not cur.sat and not prev.flag and cur.sole is not None
                and prev.exact[cur.sole] == -cur.limit and cur.exact[cur.sole] == cur.limit
                and prev.result == cur.result):
            hit("UPS_OF_1_REINTERPRET", cur.mode)

    if changed == {"sh_i"} and cur.shift == prev.shift + 1 and not prev.flag and cur.flag:
        hit("UPS_OF_4")
        if cur.sole is not None:
            magnitude = -cur.values[cur.sole]
            if magnitude > 0 and magnitude.bit_count() > 1:
                hit("UPS_OF_4_NEGATIVE", cur.mode)

    if changed == {"sat_i"}:
        if not prev.flag and not cur.flag and prev.result == cur.result and cur.result:
            hit("UPS_SAT_1_IN_RANGE")
        # One source unit to either side of each overflow boundary.
        step = 1 << cur.shift
        neighbors = {-cur.limit - step, -cur.limit, cur.limit - step, cur.limit}
        if (prev.flag and cur.flag and prev.result != cur.result
                and step < cur.limit and neighbors.issubset(cur.exact)):
            hit("UPS_SAT_1_MIXED", cur.mode)

    if (SRC_W == 256 and prev.fmt.width == fmt.width and prev.result >> 512
            and fmt.lanes * fmt.width == 512 and 0 < cur.result < 1 << 512):
        hit("UPS_LANE_1_CLEAR")


def sample_fitting(cur, hit):
    """Use fitting vectors so other lanes cannot hide a spurious overflow."""
    fmt = cur.fmt
    if not cur.source and not cur.result:
        hit("UPS_SHIFT_3_ZERO")
        if cur.shift == 63:
            hit("UPS_OF_7", (cur.mode, cur.sign, cur.sat))
    if cur.shift == 0 and cur.values.count(0) == fmt.lanes - 1:
        lane = next(i for i, value in enumerate(cur.values) if value)
        slot = ((1 << fmt.width) - 1) << (lane * fmt.width)
        if cur.result and cur.result & ~slot == 0:
            hit("UPS_LANE_1", (cur.mode, lane))

    if cur.sign and min(cur.values) < 0:
        hit("UPS_SHIFT_2_SIGNED")
    if not cur.sign and max(cur.values) >= 1 << (fmt.element - 1):
        hit("UPS_SHIFT_2_UNSIGNED")
    if 1 in cur.values:
        hit("UPS_SHIFT_3_ONE")
    if -1 in cur.values:
        hit("UPS_SHIFT_3_NEG_ONE")
    if -(1 << (fmt.element - 1)) in cur.values:
        hit("UPS_SHIFT_3_MIN", cur.mode)

    # With b positive bits the largest fitting result is b ones
    # immediately below the accumulator sign bit.
    bits = fmt.element - cur.sign
    if (1 << bits) - 1 in cur.values:
        hit("UPS_SHIFT_3_MAX", (cur.mode, cur.sign))
        if cur.shift == fmt.width - 1 - bits:
            hit("UPS_OF_3", (cur.mode, cur.sign, cur.sat))
    if -cur.limit in cur.exact:
        hit("UPS_OF_1")
        if fmt.width == 64 and cur.shift == 63:
            hit("UPS_OF_1_LAST", cur.mode)
    if fmt.width == 64 and cur.shift == 32 and cur.result:
        hit("UPS_SHIFT_1_MID")


def sample_overflow(cur, hit):
    """Distinguish the two directions even when they raise the same flag."""
    if cur.sole is not None:
        value = cur.exact[cur.sole]
        if all(cur.values):
            hit("UPS_OF_5", (cur.mode, cur.sole, value < 0, cur.sat))
        if value == cur.limit:
            hit("UPS_OF_2")
            if not cur.sign and cur.sat:
                hit("UPS_OF_2_UNSIGNED", cur.mode)

    positive = max(cur.exact) >= cur.limit
    negative = min(cur.exact) < -cur.limit
    if positive:
        hit("UPS_SAT_1_POS_CLAMP" if cur.sat else "UPS_SAT_1_POS_WRAP")
    if negative:
        hit("UPS_SAT_1_NEG_CLAMP" if cur.sat else "UPS_SAT_1_NEG_WRAP")
    if cur.shift >= cur.fmt.width and (positive or negative):
        hit("UPS_OF_6", (cur.mode, cur.shift))
        if positive and negative:
            if cur.shift == cur.fmt.width and not cur.sat and not cur.result:
                hit("UPS_OF_6_EQUAL")
            if cur.shift > cur.fmt.width and cur.sat and cur.result:
                hit("UPS_OF_6_ABOVE")


def sample(cycles, hit):
    """Credit a cross only after observing all its combinations in this trace."""
    seen = defaultdict(set)
    toggled = defaultdict(int)

    def observe(name, combination=None):
        if name in CROSSES:
            seen[name].add(combination)
        else:
            hit(name)

    prev = None
    for cycle in cycles:
        cur = Sample(cycle)
        if cur.result or cur.flag:
            observe("UPS_SHIFT_1", (cur.mode, cur.shift, cur.sign, cur.sat))
        if cur.flag:
            sample_overflow(cur, observe)
        else:
            sample_fitting(cur, observe)
        if prev is not None:
            sample_changes(prev, cur, toggled, observe)
        prev = cur

    for name, required in CROSSES.items():
        if seen[name] == required:
            hit(name)
    if SRC_W == 512 and all(toggled[mode] == (1 << (SRC_W - fmt.used)) - 1
                            for mode, fmt in enumerate(FORMATS) if fmt.used < SRC_W):
        hit("UPS_LANE_2")
