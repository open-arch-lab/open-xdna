"""Exhaustive ownership proof and a deterministic per-operand decoder sweep."""
from collections import Counter
from functools import lru_cache
from itertools import combinations

from dec_model import (
    SLOT_ENCODINGS, OPERAND_FIELDS, TEMPLATES, SLOT_W,
    _catalog_canonical, _catalog_row, _operand_ok, field_widths, row_legal,
)
from isa_encoding import TABLE_SHA256

ROWS = tuple(row for row in SLOT_ENCODINGS if row.name != "MOV_OR")
SLOTS = ("ldb", "lda", "st", "alu", "mv", "lng")


def insert(row, raw, key, value):
    for f in OPERAND_FIELDS[row.operand_begin:row.operand_begin + row.operand_count]:
        if f.name == key:
            mask = (1 << f.width) - 1
            raw &= ~(mask << f.lsb)
            raw |= ((value >> f.operand_lsb) & mask) << f.lsb
    return raw


@lru_cache(None)
def constraints(row):
    """Project only fields with holes. Full-width domains cannot break a tie."""
    result = []
    for key, width in field_widths(row).items():
        if key in ("imm", "i", "cpmaddr", "c11s", "c7s"):
            continue
        values = [v for v in range(1 << width) if _operand_ok(row, key, v, width)]
        if len(values) < 1 << width:
            mask = insert(row, 0, key, -1)
            result.append((mask, tuple(insert(row, 0, key, v) for v in values)))
    return tuple(result)


def intersection(a, b):
    """Exhaust all assignments of the intersection, pruning fixed-bit conflicts.

    The remaining unconstrained bits are independent, so one representative
    suffices (avoid all-zero MV/VEC, reserved by DEC_RESERVED).
    """
    if (a.value ^ b.value) & a.mask & b.mask:
        return None
    tests = sorted(constraints(a) + constraints(b), key=lambda t: len(t[1]))

    def visit(i, raw, mask):
        if i == len(tests):
            if not raw and a.slot in ("mv", "vec"):
                raw = ((1 << SLOT_W[a.slot]) - 1) & ~mask
            return raw if row_legal(a, raw) and row_legal(b, raw) else None
        bits, choices = tests[i]
        for encoded in choices:
            if not (raw ^ encoded) & mask & bits:
                hit = visit(i + 1, raw | encoded, mask | bits)
                if hit is not None:
                    return hit
        return None

    return visit(0, a.value | b.value, a.mask | b.mask)


@lru_cache(None)
def base(row):
    raw = intersection(row, row)
    if raw is None:
        raise AssertionError(f"unreachable {row.name}")
    return raw


def audit():
    for a, b in combinations(TEMPLATES, 2):
        if not (a.value ^ b.value) & a.mask & b.mask:
            raise AssertionError(f"overlapping templates {a.name}, {b.name}")
    owners = Counter()
    for row in ROWS:
        if row.value & ~row.mask or row.mask >> SLOT_W[row.slot]:
            raise AssertionError(f"invalid mask {row.name}")
        sample = base(row)
        owners[row.slot, sample] += 1
    for a, b in combinations(ROWS, 2):
        if a.slot == b.slot:
            hit = intersection(a, b)
            if hit is not None:
                raise AssertionError(f"overlapping {a.slot} {hit:#x}: {a.name}, {b.name}")
    return {
        "table_entries": len(SLOT_ENCODINGS), "skipped_aliases": len(SLOT_ENCODINGS) - len(ROWS),
        "audited_entries": len(ROWS), "unresolved": (), "max_owners_per_raw": max(owners.values()),
        "packet_templates": len(TEMPLATES), "source_sha256": TABLE_SHA256,
    }


def row_samples(row):
    """Walk every encoded register value, including holes and row changes."""
    seed = base(row)
    yield seed
    variable = 0
    for key, width in field_widths(row).items():
        variable |= insert(row, 0, key, -1)
        count = 1 << width
        values = range(count)
        if key in ("imm", "i", "cpmaddr", "c11s", "c7s") and width > 7:
            values = (0, 1, count // 2 - 1, count // 2, count - 1,
                      *(1 << i for i in range(width)))
        for value in values:
            raw = insert(row, seed, key, value)
            if (raw & row.mask) != row.value:
                continue  # MS mode bits fixed by this particular row.
            legal = _operand_ok(row, key, value, width)
            if (_catalog_row(row.slot, raw) == row) != legal:
                raise AssertionError(f"{row.name}.{key}={value:#x} raw={raw:#x}")
            yield raw
    free = ((1 << SLOT_W[row.slot]) - 1) & ~(row.mask | variable)
    bits = free
    while bits:
        if _catalog_row(row.slot, seed ^ bits) != row:
            raise AssertionError(f"don't-care field {row.name} {bits:#x}")
        yield seed ^ bits
        bits = (bits - 1) & free


def sweep(slot):
    """Return unique samples with every Tier-1 operand field exercised."""
    return sorted({raw for r in ROWS if r.slot == slot and _catalog_canonical(r)
                   for raw in row_samples(r)})


if __name__ == "__main__":
    print(audit())
    for slot in SLOTS:
        rows = [r for r in ROWS if r.slot == slot and _catalog_canonical(r)]
        print(slot, len(rows), "rows,", len(sweep(slot)), "distinct samples")
