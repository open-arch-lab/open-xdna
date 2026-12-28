"""Legal directed and constrained-random traces for ct_rf_vec."""

import random

from rfv_model import (pack_pipe, pack_rd, pack_sel, pack_vmov, pack_wr,
                      is_legal_read_selector, is_legal_selector,
                      is_legal_write, WRITE_FILE_IDS, WRITE_STAGE_IDS, unpack_rd, unpack_sel,
                      move_kind, READ_MAX_SLICES, selector_slice_count,
                      unpack_wr)

X, Q, CM = 0, 1, 2
MASK256 = (1 << 256) - 1


def sel(file_id, index, mask):
    if not is_legal_selector(file_id, index, mask):
        raise ValueError(f"illegal selector alignment file={file_id} index={index} mask={mask:#x}")
    return pack_sel(file_id, index, mask)


def _mask_with_limit(mask, limit):
    result = 0
    for bit in range(4):
        if mask & (1 << bit) and result.bit_count() < limit:
            result |= 1 << bit
    return result


def _selector_with_limit(selector, limit):
    selected = unpack_sel(selector)
    if selected["file"] == Q:
        return sel(Q, selected["idx"], 1)
    return sel(selected["file"], selected["idx"],
               _mask_with_limit(selected["mask"], limit))


def _selector_fits(file_id, index, mask):
    if file_id == X:
        return (index < 12 and is_legal_selector(file_id, index, mask) and
                all(index + bit // 2 < 12
                    for bit in range(4) if mask & (1 << bit)))
    if file_id == Q:
        return index < 4 and mask == 1
    if file_id == CM:
        return index < 9 and bool(mask)
    return False


def rd_all(seed=1):
    x_wide = (seed % 6) * 2
    return pack_rd({
        "rs": sel(X, x_wide, 0xF), "rs_en": 1,
        "ru": sel(CM, seed % 9, 1), "ru_en": 1,
        "rq": seed % 4, "mva": sel(X, (seed + 2) % 12, 0x3),
        "mvb": sel(X, (seed + 4) % 12, 0x3), "mva_byp": seed & 1,
        "mvb_byp": (seed >> 1) & 1, "vca": sel(CM, (seed + 1) % 9, 0xF),
        "vcb": sel(CM, (seed + 3) % 9, 0x3), "vcq": (seed + 1) % 4,
        "ac1": sel(CM, (seed + 5) % 9, 0xF),
        "ac2": sel(CM, (seed + 7) % 9, 0xF),
    })


def wr(we=False, byp=False, stg=0, destination=0, data=0):
    return pack_wr({"we": we, "byp": byp, "stg": stg,
                    "sel": destination, "data": data})


def vmov(valid=False, byp_src=False, byp_dst=False, source=0, destination=0):
    return pack_vmov({"valid": valid, "byp_src": byp_src,
                      "byp_dst": byp_dst, "src": source, "dst": destination})


def _random_selector(rng, file_id=None, index=None, mask=None,
                     max_slices=4):
    file_id = rng.randrange(3) if file_id is None else file_id
    if file_id == X:
        choices = tuple(mask_value for mask_value in range(1, 16)
                        if mask_value.bit_count() <= max_slices)
        mask = rng.choice(choices) if mask is None else mask
        if mask.bit_count() > max_slices:
            raise ValueError(f"X selector exceeds field width mask={mask:#x}")
        if index is None:
            index = rng.randrange(0, 12, 2) if mask & 0xC else rng.randrange(12)
        if any(index + bit // 2 >= 12
               for bit in range(4) if mask & (1 << bit)):
            raise ValueError(f"X selector exceeds register file index={index} mask={mask:#x}")
        if not is_legal_selector(file_id, index, mask):
            raise ValueError(f"X selector has odd wide index={index} mask={mask:#x}")
    elif file_id == Q:
        index = rng.randrange(4) if index is None else index
        mask = 1
    else:
        index = rng.randrange(9) if index is None else index
        choices = tuple(mask_value for mask_value in range(1, 16)
                        if mask_value.bit_count() <= max_slices)
        mask = rng.choice(choices) if mask is None else mask
        if mask.bit_count() > max_slices:
            raise ValueError(f"CM selector exceeds field width mask={mask:#x}")
    return sel(file_id, index, mask)


def _random_selector_for_field(rng, field):
    limits = {"rs": 4, "ru": 1, "mva": 4, "mvb": 2,
              "vca": 4, "vcb": 2, "ac1": 4, "ac2": 4}
    return _random_selector(rng, max_slices=limits[field])


def _random_read(rng, target=None, force_enable=None):
    target = _random_selector_for_field(rng, "rs") if target is None else target
    fields = {
        "rs": target, "rs_en": rng.randrange(2),
        "ru": _random_selector_for_field(rng, "ru"),
        "ru_en": rng.randrange(2), "rq": rng.randrange(4),
        "mva": _random_selector_for_field(rng, "mva"),
        "mvb": _random_selector_for_field(rng, "mvb"),
        "mva_byp": rng.randrange(2),
        "mvb_byp": rng.randrange(2),
        "vcb": _random_selector_for_field(rng, "vcb"),
        "vcq": rng.randrange(4),
        "ac1": _random_selector_for_field(rng, "ac1"),
        "ac2": _random_selector_for_field(rng, "ac2"),
    }
    fields["vca"] = _random_selector_for_field(rng, "vca")
    if force_enable is not None:
        fields["rs_en"] = int(force_enable)
        fields["ru_en"] = int(force_enable)
    for field in ("rs", "ru"):
        if not fields[field + "_en"]:
            fields[field] = rng.getrandbits(10)
    return pack_rd(fields)


def _write_for_port(rng, port, destination=None, stage=None, data=None,
                    byp=None):
    allowed_files = WRITE_FILE_IDS[port]
    if destination is None:
        # Keep destinations concentrated to expose partial overlaps.
        if 0 in allowed_files and rng.random() < 0.72:
            mask = rng.choice((1, 2, 3, 12, 15))
            index_choices = range(0, 4, 2) if mask & 0xC else range(4)
            destination = _random_selector(rng, X, rng.choice(tuple(index_choices)),
                                           mask)
        elif 2 in allowed_files and rng.random() < 0.72:
            destination = _random_selector(rng, CM, rng.randrange(3),
                                           rng.randrange(1, 16))
        else:
            destination = _random_selector(rng, rng.choice(sorted(allowed_files)))
    if stage is None:
        stage = rng.choice(sorted(WRITE_STAGE_IDS[port]))
    if data is None:
        data = rng.getrandbits(1024)
    if byp is None:
        byp = rng.randrange(2)
    if not is_legal_write(port, destination, stage):
        raise ValueError(f"illegal generated write port={port} "
                         f"file={unpack_sel(destination)['file']} stage={stage}")
    return wr(True, byp, stage, destination, data)



# Register views from DEC_VSEL and DEC_VMOV. A move always has equal
# source and destination slice counts. A Q occupies one logical slice.
VIEWS = {
    "wl": (X, 12, (1,)), "wh": (X, 12, (2,)), "x": (X, 12, (3,)),
    "q": (Q, 4, (1,)), "am": (CM, 9, (1, 2, 4, 8)),
    "bm": (CM, 9, (3, 12)), "cm": (CM, 9, (15,)),
}
MOVES = {k: [sel(f, i, m) for i in range(n) for m in masks]
         for k, (f, n, masks) in VIEWS.items()}
BY_SIZE = {size: [s for items in MOVES.values() for s in items
                  if selector_slice_count(s) == size] for size in (1, 2, 4)}
ALL_SELECTORS = [sel(f, i, mask) for f, n in ((X, 12), (Q, 4), (CM, 9))
                 for i in range(n) for mask in range(1, 16)
                 if _selector_fits(f, i, mask)]


def move_ctl(src, dst):
    return vmov(True, move_kind(src) in ("wl", "x"),
                move_kind(dst) in ("wl", "x"), src, dst)


def _random_move(rng):
    if rng.random() < 0.60:
        return rng.getrandbits(22)
    choices = BY_SIZE[rng.choice((1, 1, 2, 4))]
    return move_ctl(rng.choice(choices), rng.choice(choices))


def read_for(selector, **changes):
    fields = unpack_rd(rd_all(0))
    for field, size in READ_MAX_SLICES.items():
        fields[field] = _selector_with_limit(selector, size)
    if unpack_sel(selector)["file"] == Q:
        fields["rq"] = fields["vcq"] = unpack_sel(selector)["idx"]
    fields.update(changes)
    return pack_rd(fields)


class Traffic:
    """A write held during stalls is sampled again on the release edge."""

    def __init__(self, rng):
        self.rng = rng
        self.trace = []
        self.seq = 0
        self.occupied = [False] * 9

    def add(self, rd=None, move=None, writes=None, *, issue=True, step=True,
            reset=False, label=""):
        rng = self.rng
        if issue and not step:
            raise ValueError("issue without step")
        if rd is None:
            rd = _random_read(rng) if issue else rng.getrandbits(88)
        if move is None:
            move = rng.getrandbits(22 if issue else 23)
        raw = [rng.getrandbits(1039) for _ in range(9)]
        for p, value in (writes or {}).items():
            item = unpack_wr(value)
            if item["we"] and not is_legal_write(p, item["sel"], item["stg"]):
                raise ValueError(f"invalid write {p}: {item}")
            raw[p] = value
        seq = self.seq if issue else rng.randrange(16)
        self.trace.append(dict(rst_n=int(not reset), pipe_i=pack_pipe(step, issue, seq),
                               rd_i=rd, vmov_i=move, wr_i=raw, label=label))
        if reset:
            self.seq = 0
            self.occupied = [False] * 9
        elif step:
            self.seq = (self.seq + issue) & 15
            self.occupied = [bool(issue)] + self.occupied[:-1]

    def fill(self, count=9, **kwargs):
        for _ in range(count):
            self.add(**kwargs)

    def write(self, selector, data, port=0, stage=7):
        self.add(read_for(selector), writes={port: wr(True, False, stage, selector, data)})

    def hold(self, count, writes=None):
        for _ in range(count):
            self.add(issue=False, step=False, writes=writes)


def _segments(first):
    """Four distinguishable 256-bit source segments, low segment first."""
    return sum(((MASK256 // 255) * (first + i)) << (256 * i) for i in range(4))


def drain_writes(t):
    # The unissued move would overwrite the in-flight write two advances
    # later. Read again after that edge to distinguish both errors.
    t.fill()
    for bank, index, mask in ((X, 10, 3), (Q, 3, 1), (CM, 8, 15)):
        src = sel(bank, index - 1, mask)
        dst = sel(bank, index, mask)
        t.write(src, _segments(0xA1))
        t.write(dst, _segments(0x31))
        rd = read_for(dst, vca=src)
        t.fill(9, rd=rd)
        writes = {0: wr(True, False, 7, dst, _segments(0x61))}
        if bank == Q:
            t.hold(3, writes)
        t.add(issue=False, writes=writes, move=move_ctl(src, dst))
        t.fill(3, rd=rd)


def cm_mask_writes(t):
    # Preload all four physical lanes. The ordinary E1 readers then see
    # the full register and the packed selection after each partial write.
    t.fill()
    for index, (port, stage) in enumerate(((0, 7), (1, 7), (6, 5), (6, 6),
                                            (7, 2), (7, 3), (8, 7), (8, 9))):
        full = sel(CM, index, 15)
        base = 16 * index + 1
        t.write(full, _segments(base))
        for mask, first in ((5, base + 4), (4, base + 8)):
            dst = sel(CM, index, mask)
            t.add(read_for(full, mva=dst, mva_byp=0),
                  writes={port: wr(True, False, stage, dst, _segments(first))})
            t.add(read_for(full))


def directed():
    rng = random.Random(0x5107)
    t = Traffic(rng)
    t.add(issue=False, step=False, label="power up")
    t.add(issue=False, step=False, reset=True, label="initial reset")
    t.fill()
    # Initialize every physical slice separately. Check it again before any
    # overlapping operation so uninitialized data cannot hide bad packing.
    for f, count, slices in ((X, 12, 2), (Q, 4, 1), (CM, 9, 4)):
        for i in range(count):
            for bit in range(slices):
                target = sel(f, i, 1 << bit)
                t.write(target, rng.getrandbits(1024))
    # A single cascade write at E7 is visible to the new E1 reader.
    cm4 = sel(CM, 4, 4)
    t.write(cm4, int("a5" * 32, 16))
    t.write(cm4, int("3c" * 32, 16), port=1, stage=7)
    t.add()
    for p in range(9):
        for f in sorted(WRITE_FILE_IDS[p]):
            for stage in sorted(WRITE_STAGE_IDS[p]):
                mask = 1 if f == Q else rng.choice((1, 3, 15))
                t.write(sel(f, 0, mask), rng.getrandbits(1024), p, stage)
    for f in (X, CM):
        for mask in (1, 3, 15):
            t.write(sel(f, 0, mask), rng.getrandbits(1024))
            t.add(read_for(sel(f, 0, 15)))
    # Each register and every nonempty legal selector, including sparse
    # masks. Keep E1 away from E7 while counting the RU register sweep.
    for target in ALL_SELECTORS:
        t.add(read_for(target), label="RFV_RD_PACK")
        t.fill(7, issue=False)
    x, high, pair = sel(X, 0, 1), sel(X, 0, 2), sel(X, 0, 3)
    other, cm, q = sel(X, 2, 1), sel(CM, 0, 1), sel(Q, 0, 1)
    t.fill()
    # Share and no-share windows use exactly six intervening advances
    # including the first issue. E7 and E1 are then sampled together.
    for selected in (pair, cm):
        t.add(read_for(other))
        t.fill(5)
        t.add(read_for(selected))
        t.add()
    for field, stage, target in (("rq", 2, q), ("ac1", 3, cm),
                                 ("ac2", 3, pair), ("ru", 7, high)):
        t.add(read_for(target))
        t.fill(stage - 2)
        t.add(read_for(cm), writes={0: wr(True, False, 7, target, rng.getrandbits(1024))})
        t.add(label="late read " + field)
    # All mask relations for a whole-write group loss. Expose both
    # destinations after the decision, even if the loser is disjoint.
    for f, older, younger in ((X, 0, 2), (X, 5, 9), (CM, 0, 7)):
        for idx, mask in ((0, 3), (0, 1), (2, 3)):
            a, b = sel(f, 0, 3), sel(f, idx, mask)
            if younger == 9:
                source = sel(X, 6, mask)
                t.write(source, rng.getrandbits(1024))
                t.add(move=move_ctl(source, b))
            t.add(read_for(a, mva_byp=1, mvb_byp=1))
            writes = {older: wr(True, True, 4 if older == 5 else 7,
                                a, rng.getrandbits(1024))}
            if younger != 9:
                writes[younger] = wr(True, False, 2, b, rng.getrandbits(1024))
            t.add(read_for(a), writes=writes)
            t.add(read_for(b))
            t.add()
    t.add(read_for(pair, ac1=cm), writes={
        5: wr(True, False, 4, pair, rng.getrandbits(512)),
        7: wr(True, False, 3, cm, rng.getrandbits(256))})
    t.fill(3)
    for old, young in ((x, sel(X, 2, 0)), (sel(X, 0, 0), other)):
        t.add(read_for(x), writes={0: wr(True, False, 7, old, 0x10),
                                   2: wr(True, False, 2, young, 0x20)})
        t.add(read_for(other))
        t.add()
    # Partial cross-group loss: the upper word keeps its original offset.
    for count in (1, 3):
        writes = {3: wr(True, True, 7, pair, rng.getrandbits(512)),
                  2: wr(True, False, 2, x, rng.getrandbits(256))}
        rd = read_for(pair, mva_byp=1, mvb_byp=1)
        t.add(rd)
        t.hold(count, writes)
        t.add(rd, writes=writes)
        t.add(rd)
    t.add(read_for(x), writes={3: wr(True, False, 7, x, 0xabc),
                               2: wr(True, False, 4, x, 0xdef),
                               5: wr(True, False, 2, x, 0x123)})
    t.add(read_for(x))
    for dst in (x, q):
        t.add(move=move_ctl(other, dst))
        t.add(read_for(dst, mva_byp=1, mvb_byp=1))
        t.add(read_for(dst), writes={0: wr(True, False, 7, dst, rng.getrandbits(256))})
        t.add()
    # The losing and surviving empty groups above are independent of
    # these physical aliases across even and odd X addresses.
    t.add(read_for(sel(X, 1, 1)), writes={
        3: wr(True, False, 7, sel(X, 1, 1), 0x73),
        2: wr(True, False, 2, sel(X, 0, 4), 0x24)})
    t.add()
    # Undefined overlap and the odd-index alias of the wide selector.
    for p, dst, wide in ((1, x, x), (3, sel(X, 1, 1), sel(X, 0, 4))):
        rd = read_for(dst, mva_byp=1, mvb_byp=1)
        t.add(rd)
        t.add(rd, writes={0: wr(True, True, 7, dst, 0x11),
                          p: wr(True, True, 7, wide, 0x22)})
        t.write(dst, rng.getrandbits(256))
        t.add(rd)
    for dst in (cm, q):
        rd = read_for(dst, mva_byp=1, mvb_byp=1)
        t.add(rd)
        t.add(rd, writes={0: wr(True, True, 7, dst, rng.getrandbits(256))})
        t.add()
    # Visit each physical source and destination in each equal-size view
    # class. Distinct data and an ordinary post-write read witness the copy.
    for sources in MOVES.values():
        for dests in MOVES.values():
            if selector_slice_count(sources[0]) != selector_slice_count(dests[0]):
                continue
            for i in range(max(len(sources), len(dests))):
                src, dst = sources[i % len(sources)], dests[(i + 1) % len(dests)]
                t.write(src, rng.getrandbits(1024))
                t.add(move=move_ctl(src, dst))
                t.add(read_for(dst))
                t.add(read_for(dst))
                t.add(read_for(other))
    # Adjacent VMOVs: consumers observe forwarded X/WL, but see the old
    # WH/CM/Q. The second destination is read back after E2 commits.
    for kind in ("x", "wl", "wh", "cm", "q"):
        src, dst, sink = MOVES[kind][:3]
        t.write(src, rng.getrandbits(1024))
        t.write(dst, rng.getrandbits(1024))
        t.add(move=move_ctl(src, dst))
        rd = read_for(dst, mva_byp=1, mvb_byp=1)
        t.add(rd, move=move_ctl(dst, sink))
        if kind == "x":
            t.hold(3)
        t.add(rd)
        t.add(read_for(sink))
        t.add()
    # One forwarded half and one stored half for an adjacent VMOV.
    t.write(other, rng.getrandbits(256))
    t.add(move=move_ctl(other, x))
    t.add(read_for(pair, mva_byp=1, mvb_byp=1), move=move_ctl(pair, sel(X, 8, 3)))
    t.add(read_for(pair))
    t.add(read_for(sel(X, 8, 3)))
    t.add()
    # An E1 move sees either both old halves (group loss) or the old
    # low half and the surviving forwarded high half (cross-group loss).
    for port in (0, 3):
        sink = sel(X, 8, 3)
        t.write(pair, rng.getrandbits(512))
        t.add(read_for(pair, mva_byp=1, mvb_byp=1), move=move_ctl(pair, sink))
        t.add(read_for(pair), writes={
            port: wr(True, True, 7, pair, rng.getrandbits(512)),
            2: wr(True, False, 2, x, rng.getrandbits(256))})
        t.add(read_for(sink))
        t.add()
    # E7 RU reads the same package's E7 write before commit. Its neighbor
    # must see the new value. A stalled write has exactly one commit.
    for length in (0, 1, 3):
        rd = read_for(cm, ru=x, rs_en=0)
        t.fill(9, rd=rd)
        writes = {0: wr(True, False, 7, x, rng.getrandbits(256))}
        t.hold(length, writes)
        t.add(rd, writes=writes)
        t.add(read_for(other))
        t.add()
    # Disabled selections change while active readers have known operands.
    for _ in range(12):
        t.add(read_for(cm, rs_en=0, ru_en=0,
                       rs=rng.getrandbits(10), ru=rng.getrandbits(10)))
    for rs_on, ru_on in ((0, 1), (1, 0)):
        t.add(read_for(cm, ru_en=ru_on))
        t.fill(5)
        t.add(read_for(x, rs_en=rs_on))
        t.add()
    t.hold(2)
    t.add(read_for(other))
    t.fill(11, issue=False)
    t.add(read_for(other))
    for _ in range(4):
        t.add(issue=False)
        t.add(read_for(cm))
    # Empty control words, even valid-looking VMOV controls, may not write.
    t.add(read_for(x))
    t.add(issue=False, move=move_ctl(other, x))
    t.fill(2, issue=False)
    t.add(read_for(x))
    t.add()
    for stall in (False, True):
        t.fill()
        retained = read_for(x, vcq=0, vca=cm)
        t.add(retained, move=move_ctl(other, x))
        if stall:
            t.hold(2)
        t.add(issue=False, step=not stall, reset=True)
        t.add(retained)
        t.fill(12, rd=retained)
    t.fill(11, issue=False)
    t.add(read_for(other))
    t.add()
    drain_writes(t)
    cm_mask_writes(t)
    return t.trace


def random_trace(seed, cycles=5000):
    rng = random.Random(seed)
    t = Traffic(rng)
    t.add(issue=False, reset=True)
    while len(t.trace) < cycles:
        if rng.random() < .016:
            t.add(reset=True, issue=False, step=rng.randrange(2))
            continue
        stages = {p: [s for s in sorted(WRITE_STAGE_IDS[p]) if t.occupied[s - 1]]
                  for p in range(9)}
        available = [p for p in stages if stages[p]]
        count = rng.randint(0, len(available)) if rng.random() < .42 else min(
            rng.randrange(4), len(available))
        writes = {}
        for p in rng.sample(available, count):
            stage = rng.choice(stages[p])
            dst = None
            if rng.random() < .28:
                f = rng.choice(sorted(WRITE_FILE_IDS[p]))
                dst = _random_selector(rng, f, mask=0 if f != Q and rng.random() < .08 else None)
            writes[p] = _write_for_port(rng, p, dst, stage)
        # Drive the pending write for the entire stall *and* release.
        if rng.random() < .12:
            t.hold(min(rng.randint(1, 5), cycles - len(t.trace) - 1), writes)
            if rng.random() < .08:
                t.add(reset=True, issue=False, step=False, writes=writes)
                continue
        issue = rng.random() < .87
        t.add(move=_random_move(rng) if issue else None, writes=writes, issue=issue)
    return t.trace


# Each violation is isolated by a reset. All other ports remain legal.
VIOLATIONS = {
    "stage": "RFV_ENV_WR", "file": "RFV_ENV_WR", "q_mask": "RFV_ENV_WR",
    "empty_stage": "RFV_ENV_WR", "odd_pair": "RFV_ENV_WR", "issue": "PIPE_ISS", "sequence": "PIPE_SEQ",
    "read_width": "PIPE_ENV_CTL", "move_width": "PIPE_ENV_CTL",
    "changing_data": "PIPE_ENV_OPND",
}


def violation_trace(case):
    if case not in VIOLATIONS:
        raise ValueError(case)
    t = Traffic(random.Random(0xA537))
    t.add(issue=False, reset=True)
    x = sel(X, 0, 1)
    t.fill(rd=read_for(x))
    t.write(x, 0xA51)
    if case == "empty_stage":
        t.fill(7, issue=False)
    if case == "changing_data":
        t.hold(1, {0: wr(True, False, 7, x, 123)})
    t.add(read_for(x))
    v = t.trace[-1]
    if case == "empty_stage":
        v["wr_i"][0] = wr(True, False, 7, x, 1)
    elif case == "stage":
        v["wr_i"][0] = wr(True, False, 3, x, 1)
    elif case == "file":
        v["wr_i"][2] = wr(True, False, 2, sel(CM, 0, 1), 1)
    elif case == "q_mask":
        v["wr_i"][0] = wr(True, False, 7, pack_sel(Q, 1, 3), 1)
    elif case == "odd_pair":
        v["wr_i"][0] = wr(True, False, 7, pack_sel(X, 1, 4), 1)
    elif case == "issue":
        v["pipe_i"] &= ~(1 << 5)
    elif case == "sequence":
        v["pipe_i"] ^= 1
    elif case == "read_width":
        v["rd_i"] = read_for(x, ru=sel(X, 0, 3))
    elif case == "move_width":
        v["vmov_i"] = move_ctl(x, sel(X, 0, 3))
    else:
        v["wr_i"][0] = wr(True, False, 7, x, 456)
    t.add(issue=False)
    t.add(issue=False, reset=True)
    t.fill(rd=read_for(x))
    t.write(x, 0x123)
    t.add()
    return t.trace
