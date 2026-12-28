"""Deterministic per-register exercises and randomized packet generation."""
from collections import Counter
import random

from dec_model import (
    TEMPLATES, SLOT_W, representative, classify_instruction, is_tier2_encoding,
    _catalog_canonical, decode_slot, idle_outputs,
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
    audit()
    trace = catalog_trace()
    for slot in SLOTS:
        for raw in sweep(slot):
            trace.append({"pkt_i": _template(slot).build({slot: raw}), "label": slot})
    for slot, raw in (("nop", 1), ("mv", 0), ("vec", 0), ("ldb", 0xe0),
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
        # Flip fill bits, preserving the low length tag.
        for bit in range(4, t.width):
            if t.mask & (1 << bit):
                trace.append({"pkt_i": pkt ^ (1 << bit), "label": "fixed_bits"})
    return trace


def illegal():
    return [{"pkt_i": (1 << t.width) | t.build({}), "label": "illegal_len"}
            for t in TEMPLATES if t.width < 128]


def random_trace(seed, count=5000):
    rng = random.Random(int(seed))
    result = []
    for _ in range(count):
        t = rng.choice(TEMPLATES)
        fields = {slot: (rng.getrandbits(SLOT_W[slot]) if rng.randrange(3) == 0
                         else representative(slot, rng.randrange(32))) for slot in t.slots}
        result.append({"pkt_i": t.build(fields), "label": "random"})
    return result


AG_MODE_NAMES = ("none", "idx_dj", "idx_imm", "post_m", "post_imm",
                 "2d", "3d", "sp_off", "sp_inc")


def coverage(trace):
    by_name, by_slot, by_addr, reserved, rules = (Counter() for _ in range(5))
    for item in trace:
        pkt = int(item["pkt_i"])
        for t in TEMPLATES:
            fields = t.match(pkt)
            if fields is not None:
                break
        else:
            rules["DEC_NO_TEMPLATE"] += 1
            continue
        rules["DEC_SLOT"] += 1
        for slot, raw in fields.items():
            name = classify_instruction(slot, raw)
            if name is None:
                if is_tier2_encoding(slot, raw):
                    rules["DEC_TIER2"] += 1
                else:
                    reserved[f"{slot}:reserved"] += 1
                    rules["DEC_RESERVED"] += 1
                continue
            by_name[name] += 1
            by_slot[slot] += 1
            rules["DEC_TIER1"] += 1
            if slot in ("lda", "ldb", "st"):
                out = idle_outputs()
                decode_slot(slot, raw, out)
                mode = out["agu_o"][("lda", "ldb", "st").index(slot)] >> 26
                by_addr[f"{slot}:ag_{AG_MODE_NAMES[mode]}"] += 1
    return {"instruction": by_name, "slot": by_slot, "addressing": by_addr,
            "reserved": reserved, "rule": rules}
