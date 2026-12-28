"""Deterministic per-register exercises and randomized packet generation."""
import random

from dec_model import (
    TEMPLATES, SLOT_W, representative, _catalog_canonical,
)
from dec_sweep import ROWS, SLOTS, audit, base, sweep

SINGLE = {"nop": "I16_NOP", "lda": "I32_LDA", "ldb": "I32_LDB", "st": "I32_ST",
          "alu": "I32_ALU", "mv": "I32_MV", "vec": "I32_VEC", "lng": "I48_LNG"}
_SINGLE_TEMPLATES = {slot: next(t for t in TEMPLATES if t.name == name)
                     for slot, name in SINGLE.items()}


def _template(slot):
    return _SINGLE_TEMPLATES[slot]


def catalog_boundary_raw(row, boundary=0):
    """All unconstrained bits low or high, including both split fragments."""
    return row.value | (((1 << SLOT_W[row.slot]) - 1) & ~row.mask if boundary else 0)


def catalog_trace(seed=0):
    result = []
    for row in ROWS:
        sample = base(row)
        for raw in dict.fromkeys((sample, catalog_boundary_raw(row), catalog_boundary_raw(row, 1))):
            tier2 = raw == sample and _catalog_canonical(row) is None
            result.append({"pkt_i": _template(row.slot).build({row.slot: raw}),
                           "label": "tier2_catalog" if tier2 else "catalog", "row": row.name})
    return result


def directed(seed=0, tier2=0):
    if tier2 != 0:
        raise ValueError("ct_decode supports only TIER2=0")
    audit()
    trace = list(special_packets())
    trace.extend(catalog_trace())
    for slot, raw in (("nop", 1), ("mv", 0), ("mv", 0x37b2),
                      ("vec", 0xe000), ("alu", 0xfcc04), ("ldb", 0x8060), ("vec", 0), ("ldb", 0xe0),
                      ("ldb", 0x161), ("lda", 0x29722), ("st", 0x1a0701),
                      ("mv", 0x36faf2), ("alu", 0xcdc98), ("alu", 0x22b84),
                      ("alu", 0x108), ("lng", 0x2f4ce5be161)):
        trace.append({"pkt_i": _template(slot).build({slot: raw}), "label": "boundary"})
    # §6.1.2. Cross register families as well as walking each field.
    for dst in (0, 64, 1, 2):  # wl0, wh0, amll0, q0
        for src in (384, 400, 1, 448):
            raw = (dst << 15) | (src << 6) | 0x3a
            trace.append({"pkt_i": _template("mv").build({"mv": raw}), "label": "vmov256"})
    for dst in (0, 1, 3):  # x0, bml0, bmh0
        for src in (384, 0, 16):
            raw = (dst << 16) | (src << 6) | 0x36
            trace.append({"pkt_i": _template("mv").build({"mv": raw}), "label": "vmov512"})
    for i, t in enumerate(TEMPLATES):
        fields = {slot: representative(slot, i + j) for j, slot in enumerate(t.slots)}
        pkt = t.build(fields)
        trace.append({"pkt_i": pkt, "label": "templates"})
        if "vec" in fields:
            # §7 VADD. This must be the only error in the packet.
            trace.append({"pkt_i": t.build(dict(fields, vec=0xe000))})
        # Flip fill bits, preserving the low length tag.
        for bit in range(4, t.width):
            if t.mask & (1 << bit):
                trace.append({"pkt_i": pkt ^ (1 << bit), "label": "fixed_bits"})
    for slot in SLOTS:
        for raw in sweep(slot):
            trace.append({"pkt_i": _template(slot).build({slot: raw}), "label": slot})
    return trace


def special_packets():
    # Keep every peer nonempty where possible, including LNG beside the
    # invalid NOP. No slot is allowed to hide another slot's error.
    full = next(t for t in TEMPLATES if t.width == 128 and "alu" in t.slots)
    long = next(t for t in TEMPLATES if t.width == 128 and "lng" in t.slots)
    padded = next(t for t in TEMPLATES if t.name == "I64_NOP_LNG")
    for t, errors in (
        (full, {"ldb": 2, "lda": 3, "st": 3, "alu": 0x48, "mv": 0, "vec": 0}),
        (long, {"lng": 3}), (padded, {"nop": 1}),
        (full, {"ldb": 0x80, "lda": 0x4200, "st": 0x4407, "mv": 1, "vec": 0xe000}),
    ):
        for slot, bad in errors.items():
            fields = {k: representative(k, i + 1) for i, k in enumerate(t.slots)}
            fields[slot] = bad
            yield {"pkt_i": t.build(fields)}
    # All-NOP, mixed events and simultaneous TM load/store. Issue distinct
    # events so an implementation overwriting a previous class is visible.
    yield {"pkt_i": full.build({"vec": 0x1e0, "mv": 0x38})}
    yield {"pkt_i": long.build({k: representative(k, i) for i, k in enumerate(long.slots)})}
    yield {"pkt_i": 0x11}  # Single fill bit set, same length as I16_NOP.
    yield {"pkt_i": full.build({"vec": 0x1e0, "ldb": 0x181, "lda": 0x600,
                                 "st": 0x7800, "alu": 0x404, "mv": 0x7a})}
    yield {"pkt_i": full.build({"vec": 0x1e0, "lda": 0xe18, "st": 0x27808, "mv": 0x38})}
    # Same fixed bits, only the UNPACK x register field changes.
    for raw in (0xd8, 0xe0):
        yield {"pkt_i": _template("ldb").build({"ldb": raw})}
    # Fixed, seed-independent full-width probes are part of the directed
    # suite. The separate SEED-driven regression contributes no coverage.
    for slot, width in SLOT_W.items():
        rng = random.Random(0xdec0de + width)
        for _ in range(64):
            yield {"pkt_i": _template(slot).build({slot: rng.getrandbits(width)})}


def illegal():
    # Walk each bit above every shorter length, including bit 127. Never
    # alter the low length tag. There is no excess bit for a 128-bit input.
    by_width = {t.width: t for t in TEMPLATES if t.width < 128}
    return [{"pkt_i": (1 << bit) | t.build({})}
            for width, t in sorted(by_width.items()) for bit in range(width, 128)]


def random_trace(seed, count=5000):
    rng = random.Random(int(seed))
    result = []
    for _ in range(count):
        t = rng.choice(TEMPLATES)
        fields = {slot: (rng.getrandbits(SLOT_W[slot]) if rng.randrange(3) == 0
                         else representative(slot, rng.randrange(32))) for slot in t.slots}
        result.append({"pkt_i": t.build(fields), "label": "random"})
    return result
