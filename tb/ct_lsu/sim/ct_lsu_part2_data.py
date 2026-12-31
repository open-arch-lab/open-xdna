"""Second-batch alignment, data paths, writebacks and raw reads."""

from ct_lsu_part2_common import (
    LINE, MASK128, NEW, NO_RAW, NO_WB, OLD, OTHER, ROW, commit, commits,
    load_writebacks, quiet, reqs, request, set_word,
)


def byte_and_word(t):
    t.put(0x70000, LINE)
    p = t.driver.packet("S8", st="W", addr=(0x7000f, 0, 0x70013), st_i=NEW, sdst=dict(cls=0, idx=2))
    yield from t.start()
    yield from t.issue(p)
    yield from t.reach(p, 4)
    yield from t.write(11, 2, 1, 0x10, NEW << 128,
                       want=reqs(9, 11) | request(9, 0, 0))
    yield from t.tick(step=1, grants={9: 0, 11: 2}, want=reqs() | commit(9, 0) | commit(11, 2))
    yield from t.wb(p, ("S8", 0, 0x4f))
    yield from t.readback(0x70010, NEW)


def width_switch(t):
    t.put(0x74000, ROW)
    t.put(0x74020, OTHER)
    packets = [t.load(addr, op, reg=i + 1) for i, (op, addr) in
               enumerate((("V256", 0x7401f), ("Q", 0x7401f), ("W", 0x7402f)))]
    yield from t.start()
    for p in packets:
        yield from t.issue(p)
    yield from t.reach(packets[0], 4)
    for i in range(3):
        yield from t.tick(step=1, grants={9: 4 * (i - 1)} if i else {},
                          want=reqs(9) | request(9, 4 * i, 0x400 + i, wide=int(i == 0)))
    yield from t.tick(step=1, grants={9: 8}, want=reqs() | commit(9, 8) |
                      load_writebacks(packets[0], ("V256", 0, ROW)))
    for p, op, data in zip(packets[1:], ("Q", "W"), (ROW >> 128, 0x87654323)):
        yield from t.wb(p, (op, 0, data))
    yield from t.finish()


def held_wide(t):
    p = t.store(0x77fff, OTHER, "V256")
    other = t.load(0x78010)
    t.put(0x78010)
    yield from t.start()
    yield from t.issue(p)
    yield from t.gap(2)
    yield from t.issue(other)
    for _ in range(5):
        yield from t.write(11, 2, 0x7fe, 255, OTHER, step=0, grants={}, want=reqs(11))
    yield from t.write(11, 2, 0x7fe, 255, OTHER, grants={}, want=reqs(11))
    for _ in range(3):
        yield from t.write(11, 2, 0x7fe, 255, OTHER, step=0, grants={}, want=reqs(11) | commit(11, 2))
    yield from t.tick(step=1, grants={11: 2}, want=reqs())
    yield from t.wb(other, ("W", 0, 0x12345674))
    yield from t.readback(0x77fff, OTHER, "V256")


def convert_hold(t, op):
    stage = 4 if op == "CV4" else 6
    signal = "cv4_i" if stage == 4 else "cv6_i"
    t.put(0x74000)
    a, b = t.store(0x74000, OTHER, op), t.store(0x78000, LINE, op)
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, stage)
    for _ in range(4):
        yield from t.write(11, 2, 0x400, 255, OTHER, step=0, grants={}, want=reqs(11))
    yield from t.write(11, 2, 0x400, 255, OTHER, grants={}, want=reqs(11))
    for _ in range(4):
        yield from t.write(11, 2, 0x400, 255, OTHER, step=0, grants={}, want=reqs(11) | commit(11, 2),
                           inputs={(signal,): LINE})
    yield from t.write(11, 6, 0x800, 255, LINE, grants={11: 2}, want=reqs(11) | commit(11, 2))
    yield from t.tick(step=1, grants={11: 6}, want=reqs())
    yield from t.readback(0x74000, OTHER, "V256")
    yield from t.readback(0x78000, LINE, "V256")


def two_converts(t):
    t.put(0x74000)
    a, b = t.store(0x74000, OTHER, "CV6"), t.store(0x78000, LINE, "CV4")
    yield from t.start()
    yield from t.issue(a)
    yield from t.gap(1)
    yield from t.issue(b)
    yield from t.reach(b, 4)
    yield from t.write(11, 10, 0x800, 255, LINE, want=reqs(11),
                       inputs={("cv4_i",): LINE, ("cv6_i",): OTHER})
    yield from t.tick(step=1, grants={11: 10}, want=reqs() | commit(11, 10))
    yield from t.readback(0x74000, ROW, "V256")
    yield from t.readback(0x78000, LINE, "V256")


def source_mux(t):
    entries = [
        ("W", 0x70004, NEW, 2, NEW << 32, set_word(ROW, 1, NEW)),
        ("V128", 0x70030, OTHER, 0xf0, (OTHER & MASK128) << 128,
         (ROW & MASK128) | ((OTHER & MASK128) << 128)),
        ("Q", 0x70040, LINE & MASK128, 0x0f, LINE, (ROW & ~MASK128) | (LINE & MASK128)),
        ("V256", 0x70070, OTHER, 255, OTHER, OTHER),
        ("CV4", 0x70080, LINE, 255, LINE, LINE),
    ]
    yield from t.start()
    for i, (kind, addr, data, _, _, _) in enumerate(entries):
        t.put(addr)
        packet = t.store(addr, data, kind)
        if i == 4:
            yield from t.issue(packet, want=reqs(11) | request(11, 2, 0, mask=2), words=((11, 1, NEW),))
        else:
            yield from t.issue(packet)
    # The fifth issue coincides with the first request. Check that payload
    # in the combined issue/request cycle as well as the next four stores.
    for i, (kind, addr, _, mask, source, _) in enumerate(entries[1:], 1):
        row = (addr >> 4) & 0xfff
        yield from t.write(11, 4 * i + 2, row & (~1 if mask == 255 else 0xfff), mask, source,
                           grants={11: 4 * (i - 1) + 2}, want=reqs(11))
    yield from t.tick(step=1, grants={11: 18}, want=reqs() | commit(11, 18))
    for _, addr, _, _, _, result in entries:
        yield from t.readback(addr, result, "V256")


def first_retry_payload(t):
    t.put(0x74010)
    a = t.store(0x74010, OTHER & MASK128, "Q")
    b = t.store(0x78000, LINE & MASK128, "Q")
    payload = (OTHER & MASK128) << 128
    yield from t.start()
    yield from t.issue(a)
    yield from t.gap(2)
    yield from t.issue(b)
    yield from t.write(11, 2, 0x401, 0xf0, payload, want=reqs(11))
    yield from t.write(11, 2, 0x401, 0xf0, payload, step=0, grants={}, inputs={("vq_i",): LINE & MASK128},
                       want=commit(11, 2) | reqs(11))
    yield from t.tick(step=1, grants={11: 2}, want=reqs())
    yield from t.readback(0x74010, (ROW & MASK128) | payload, "V256")


def intervening_write(t):
    t.put(0x70004, OLD << 32)
    a, b = t.store(0x70005, 0xab, "S8"), t.store(0x70004, 0xcafebabe)
    yield from t.start()
    yield from t.issue(a)
    yield from t.gap(1)
    yield from t.issue(b)
    yield from t.reach(b, 4)
    yield from t.write(11, 10, 0, 2, 0xcafebabe << 32, want=reqs(11))
    yield from t.tick(step=1, grants={11: 10}, want=reqs() | commit(11, 10))
    yield from t.reach(a, 10)
    yield from t.write(11, 2, 0, 2, 0x1234ab78 << 32, want=reqs(11))
    yield from t.tick(step=1, grants={11: 2}, want=reqs() | commit(11, 2))
    yield from t.readback(0x70004, 0x1234ab78)


def subword_overlap(t):
    t.put(0x70004, OLD << 32)
    t.put(0x74008, NEW << 64)
    a, b = t.store(0x70005, 0xab, "S8"), t.store(0x7400b, 0xcd, "S8")
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 6)
    yield from t.tick(step=0, grants={9: 4}, returns={9: (0, OLD << 32, MASK128)}, want=NO_WB)
    yield from t.tick(step=0, grants={}, returns={9: (4, NEW << 64, MASK128)}, want=NO_WB)
    yield from t.tick(step=1, grants={}, want=NO_WB)
    yield from t.reach(a, 10)
    yield from t.write(11, 2, 0, 2, 0x1234ab78 << 32, want=reqs(11))
    yield from t.write(11, 6, 0x400, 4, 0xcd654321 << 64, grants={11: 2}, want=reqs(11))
    yield from t.tick(step=1, grants={11: 6}, want=reqs())
    yield from t.readback(0x70004, 0x1234ab78)
    yield from t.readback(0x74008, 0xcd654321)


def subword_hold(t):
    t.put(0x70014, OLD << 160)
    a = t.store(0x70016, 0xabcd, "S16")
    yield from t.start()
    yield from t.issue(a)
    yield from t.reach(a, 7)
    for _ in range(4):
        yield from t.tick(step=0, want=NO_WB | dict(st_pend_o=0x20))
    yield from t.tick(step=1, want=NO_WB)
    yield from t.tick(step=1, alter=lambda x: x.update(sb_i=0x5555),
                      inputs={("sb_i",): 0x5555}, want=NO_WB)
    yield from t.reach(a, 10)
    yield from t.write(11, 2, 1, 0x20, 0xabcd5678 << 160, want=reqs(11))
    for _ in range(35):
        yield from t.write(11, 2, 1, 0x20, 0xabcd5678 << 160, step=0, grants={}, want=reqs(11))
    yield from t.tick(step=1, grants={11: 2}, want=reqs() | commit(11, 2))
    yield from t.readback(0x70014, 0xabcd5678)


def void_subword(t):
    t.put(0x70004, OLD << 32)
    a = t.store(0x70005, 0xab, "S8")
    yield from t.start()
    yield from t.issue(a)
    yield from t.reach(a, 4)
    yield from t.tick(step=0, grants={}, want=reqs(9))
    yield from t.tick(step=1, grants={9: 0}, want=reqs() | commits())
    t.put(0x70004, NEW << 32)
    yield from t.tick(step=0, grants={}, returns={}, want=reqs(9))
    yield from t.tick(step=1, grants={9: 0}, want=reqs() | commit(9, 0))
    yield from t.tick(step=1, returns={9: (0, NEW << 32, MASK128)}, want=NO_WB)
    yield from t.reach(a, 10)
    yield from t.write(11, 2, 0, 2, 0x8765ab21 << 32, want=reqs(11))
    yield from t.readback(0x70004, 0x8765ab21)


def reset_subword(t):
    t.put(0x70004, OLD << 32)
    a = t.store(0x70005, 0xab, "S8")
    yield from t.start()
    yield from t.issue(a)
    yield from t.reach(a, 8)
    yield from t.reset_at(want=reqs())
    yield from t.tick(step=1, want=quiet(idle=1))
    t.put(0x70004, NEW << 32)
    b = t.store(0x70005, 0xfedc, "S16")
    yield from t.issue(b)
    yield from t.reach(b, 10)
    yield from t.write(11, 2, 0, 2, 0x8765fedc << 32, want=reqs(11))
    yield from t.readback(0x70004, 0x8765fedc)


def hold_return(t):
    t.put(0x74000, LINE)
    p = t.load(0x74000, "V256")
    yield from t.start()
    yield from t.issue(p)
    yield from t.reach(p, 5)
    def poison(x):
        rsp = x["dm_rsp_i"][9]
        if not rsp["rvalid"]:
            rsp.update(rtag=63, rdata=OTHER)

    poisoned = dict(alter=poison, inputs={("dm_rsp_i", 9, "rtag"): 63,
                                          ("dm_rsp_i", 9, "rdata"): OTHER})
    for i in range(40):
        yield from t.tick(step=0, grants={9: 0} if i == 0 else {},
                          returns={9: (0, LINE, (1 << 256) - 1)} if i == 1 else {},
                          want=reqs() | NO_WB | NO_RAW, **({} if i == 1 else poisoned))
    yield from t.tick(step=1, returns={}, want=NO_WB | NO_RAW, **poisoned)
    yield from t.tick(step=1, returns={}, want=NO_WB | NO_RAW, **poisoned)
    expected = load_writebacks(p, ("V256", 0, LINE))
    for _ in range(5):
        yield from t.tick(step=0, returns={}, want=expected, **poisoned)
    yield from t.tick(step=1, returns={}, want=expected, **poisoned)
    yield from t.finish()


def pair_returns(t, mode):
    for addr, data in ((0x40000, ROW), (0x54020, OTHER), (0x48000, LINE), (0x5c020, OTHER ^ LINE)):
        t.put(addr, data)
    a = t.driver.packet("V256", "V256", addr=(0x40000, 0x54020, 0))
    b = t.driver.packet("V256", "V256", addr=(0x48000, 0x5c020, 0))
    yield from t.start()
    yield from t.issue(a)
    if mode == "both":
        yield from t.issue(b)
    yield from t.reach(a, 5)
    yield from t.tick(step=0, grants={0: 0}, returns={}, want=reqs(4))
    yield from t.tick(step=0, grants={}, returns={0: (0, ROW, (1 << 256) - 1)}, want=reqs(4))
    yield from t.tick(step=1, grants={4: 1}, returns={}, want=reqs(0, 4) if mode == "both" else reqs())
    yield from t.tick(step=1, grants={0: 4, 4: 5} if mode == "both" else {},
                      returns={4: (1, OTHER, (1 << 256) - 1)}, want=NO_WB)
    yield from t.wb(a, ("V256", 0, ROW), ("V256", 1, OTHER))
    if mode == "both":
        yield from t.wb(b, ("V256", 0, LINE), ("V256", 1, OTHER ^ LINE))
    yield from t.finish()


def reused_return(t):
    t.put(0x40000)
    t.put(0x44000, OTHER)
    a, b = t.load(0x40000, "V256", reg=1), t.load(0x44000, "V256", reg=2)
    yield from t.start()
    yield from t.issue(a)
    yield from t.reach(a, 5)
    yield from t.reset_at(grants={0: 0}, want=commit(0, 0))
    yield from t.tick(b, step=1, returns={0: (0, ROW, (1 << 256) - 1)}, want=quiet(idle=1))
    yield from t.reach(b, 4)
    yield from t.tick(step=1, want=reqs(0) | request(0, 0, 0x400, wide=1))
    yield from t.wb(b, ("V256", 0, OTHER))
    yield from t.finish()


def read_stream(t, packets, results):
    yield from t.start()
    for packet in packets:
        yield from t.issue(packet)
    for packet, values in zip(packets, results):
        yield from t.wb(packet, *values)
    yield from t.finish()


def sparse_channels(t):
    t.put(0x70000, ROW)
    t.put(0x74000, OTHER)
    t.put(0x78010, LINE)
    t.put(0x7c000, OTHER ^ LINE)
    a = t.load(0x70000, "V256")
    b = t.driver.packet("W", "V128", addr=(0x74004, 0x78010, 0), sdst=dict(cls=0, idx=4))
    c = t.load(0x7c000, "V256", 1)
    yield from read_stream(t, (a, b, c), ((("V256", 0, ROW),),
                                           (("W", 0, 0x87654321), ("V128", 1, LINE >> 128)),
                                           (("V256", 1, OTHER ^ LINE),)))


def sign_switch(t):
    t.put(0x70000, 0xaa80017f)
    ops = ("S8", "U8", "S16", "U16", "W")
    values = (0xffffffaa, 0xaa, 0xffffaa80, 0xaa80, 0xaa80017f)
    yield from read_stream(t, [t.load(0x70003, op, reg=i + 1) for i, op in enumerate(ops)],
                           [((op, 0, value),) for op, value in zip(ops, values)])


def scalar_store_gap(t):
    t.put(0x70000, ROW)
    t.put(0x74004, OLD << 32)
    t.put(0x78000, OTHER)
    a, b, c = t.load(0x70000, reg=1), t.store(0x74005, 0xab, "S8"), t.load(0x78000, "U8", reg=31)
    b.ctl[0]["sdst"] = dict(cls=0, idx=7)
    yield from read_stream(t, (a, b, c), ((("W", 0, 0x12345670),), (), (("U8", 0, 0x20),)))
    yield from t.readback(0x74004, 0x1234ab78)


def scalar_peer(t):
    t.put(0x70014, 0x80017fff << 160)
    t.put(0x64000, LINE)
    a = t.driver.packet("S16", "V256", addr=(0x70017, 0x64000, 0), sdst=dict(cls=0, idx=15))
    yield from t.start()
    yield from t.issue(a)
    yield from t.reach(a, 7)
    for step in (0, 0, 1):
        yield from t.tick(step=step, want=load_writebacks(a, ("S16", 0, 0xffff8001), ("V256", 1, LINE)))
    yield from t.finish()


def unavailable_sign(t):
    t.put(0x70000, 0x80014232)
    t.put(0x74000, 0x89abcdef)
    a, b, c = t.load(0x70002, "U16", reg=1), t.load(0x80002, "S16", reg=2), t.load(0x74000, reg=3)
    yield from read_stream(t, (a, b, c), ((("U16", 0, 0x8001),), (("S16", 0, 0),), (("W", 0, 0x89abcdef),)))


def wide_to_narrow(t):
    rows = ((0x70000, ROW), (0x74010, OTHER), (0x78000, LINE), (0x7c000, OTHER ^ LINE))
    for addr, data in rows:
        t.put(addr, data)
    ops = ("V256", "V128", "Q", "V256")
    values = (ROW, OTHER >> 128, LINE & MASK128, OTHER ^ LINE)
    yield from read_stream(t, [t.load(addr, op, reg=i) for i, ((addr, _), op) in enumerate(zip(rows, ops))],
                           [((op, 0, value),) for op, value in zip(ops, values)])


def paired(t):
    t.put(0x40010, ROW)
    t.put(0x54000, OTHER)
    p = t.driver.packet("V128", "V256", addr=(0x40010, 0x54000, 0),
                        vdst_a=dict(file=0, idx=1, mask=1), vdst_b=dict(file=0, idx=3, mask=2))
    yield from t.start()
    yield from t.issue(p)
    yield from t.reach(p, 5)
    yield from t.tick(step=0, grants={4: 1}, want=reqs(0) | dict(stall_o=1))
    yield from t.tick(step=1, grants={0: 0}, returns={4: (1, OTHER, (1 << 256) - 1)}, want=reqs())
    yield from t.reach(p, 7)
    for step in (0, 0, 1):
        yield from t.tick(step=step, want=load_writebacks(p, ("V128", 0, ROW >> 128), ("V256", 1, OTHER)))
    yield from t.finish()


def unavailable_half(t):
    t.driver.nbr = 3
    t.put(0x50000, OTHER)
    t.put(0x70000)
    a = t.load(0x50000, "V256", 1)
    b = t.driver.packet("V128", "V128", addr=(0x70000, 0x64010, 0))
    yield from read_stream(t, (a, b), ((("V256", 1, OTHER),), (("V128", 0, ROW & MASK128), ("V128", 1, 0))))


def raw_pair(t, lane):
    t.put(0x7401f, LINE)
    t.put(0x70000, OTHER)
    if lane == 0:
        p = t.driver.packet("RAW", "V128", addr=(0x7401f, 0x70000, 0))
        other = ("V128", 1, OTHER & MASK128)
    else:
        p = t.driver.packet("Q", "RAW", addr=(0x70000, 0x7401f, 0))
        other = ("Q", 0, OTHER & MASK128)
    yield from read_stream(t, (p,), ((("RAW", lane, LINE), other),))


def raw_width_switch(t):
    for addr, data in ((0x70000, ROW), (0x74000, OTHER), (0x78010, LINE)):
        t.put(addr, data)
    ops = ("V256", "RAW", "V128")
    packets = [t.load(addr, op, 1, reg=i) for i, (addr, op) in enumerate(zip((0x70000, 0x74000, 0x78010), ops))]
    yield from t.start()
    for p in packets:
        yield from t.issue(p)
    yield from t.bubbles(1)
    for p, op, data in zip(packets, ops, (ROW, OTHER, LINE >> 128)):
        yield from t.wb(p, (op, 1, data))
    yield from t.tick(step=1, want=NO_WB | NO_RAW)
    yield from t.finish()


def raw_both(t):
    t.driver.nbr = 3
    t.put(0x50000, OTHER)
    t.put(0x74000, LINE)
    a = t.load(0x50000, "V256", 1)
    b = t.driver.packet("RAW", "V256", addr=(0x74000, 0x64000, 0))
    yield from read_stream(t, (a, b), ((("V256", 1, OTHER),), (("RAW", 0, LINE), ("V256", 1, 0))))


def held_dual(t, reset):
    for addr, data in ((0x40000, ROW), (0x50000, OTHER), (0x44000, LINE), (0x54000, OTHER ^ LINE)):
        t.put(addr, data)
    a = t.driver.packet("V256", "V256", addr=(0x40000, 0x50000, 0))
    b = t.driver.packet("V256", "V256", addr=(0x44000, 0x54000, 0))
    yield from t.start()
    yield from t.issue(a)
    if reset:
        yield from t.bubbles(1)
    yield from t.issue(b)
    yield from t.reach(a, 7)
    want = load_writebacks(a, ("V256", 0, ROW), ("V256", 1, OTHER))
    returns = {0: (4, LINE, (1 << 256) - 1), 4: (5, OTHER ^ LINE, (1 << 256) - 1)}
    if reset:
        yield from t.tick(step=0, grants={0: 4, 4: 5}, returns={},
                          want=want | commit(0, 4) | commit(4, 5))
        yield from t.reset_at(returns=returns, want=want)
        c = t.load(0x54010, "V128", 1, 3)
        yield from t.tick(c, step=1, want=quiet(idle=1))
        yield from t.wb(c, ("V128", 1, (OTHER ^ LINE) >> 128))
    else:
        for i in range(6):
            yield from t.tick(step=0, returns=returns if i == 0 else {}, want=want)
        yield from t.tick(step=1, want=want)
        yield from t.wb(b, ("V256", 0, LINE), ("V256", 1, OTHER ^ LINE))
    yield from t.finish()


CASES = (
    ("LSU_ALIGN_1_BYTE_AND_WORD", byte_and_word),
    ("LSU_ALIGN_1_WIDTH_SWITCH", width_switch),
    ("LSU_ALIGN_1_HELD_WIDE", held_wide),
    *((f"LSU_WDATA_2_CONVERT_HOLD_{op}", convert_hold, op) for op in ("CV4", "CV6")),
    ("LSU_WDATA_1_TWO_CONVERTS", two_converts),
    ("LSU_WDATA_1_FULL_RATE_SOURCE_MUX", source_mux),
    ("LSU_WDATA_2_FIRST_RETRY_PAYLOAD", first_retry_payload),
    ("LSU_SUBWORD_2_INTERVENING_WRITE", intervening_write),
    ("LSU_SUBWORD_3_RETURN_AND_SB_OVERLAP", subword_overlap),
    ("LSU_SUBWORD_3_HOLD_E7_E11", subword_hold),
    ("LSU_SUBWORD_2_VOID_READ", void_subword),
    ("LSU_SUBWORD_3_RESET_BEFORE_WRITE", reset_subword),
    ("LSU_RDATA_1_HOLD_40", hold_return),
    ("LSU_RDATA_2_BOTH_RETURNS", pair_returns, "both"),
    ("LSU_RDATA_2_REUSED_TAG", reused_return),
    ("LSU_RDATA_2_SPARSE_CHANNELS", sparse_channels),
    ("LSU_RDATA_1_EXACT_RETURN_EDGE", pair_returns, "edge"),
    ("LSU_WB_S_1_SIGN_SWITCH", sign_switch),
    ("LSU_WB_S_2_LOAD_STORE_LOAD", scalar_store_gap),
    ("LSU_WB_S_1_WITH_PEER_WRITE", scalar_peer),
    ("LSU_WB_S_1_UNAVAIL_SIGN", unavailable_sign),
    ("LSU_WB_V_2_WIDE_TO_NARROW", wide_to_narrow),
    ("LSU_WB_V_1_PAIRED", paired),
    ("LSU_WB_V_2_UNAVAILABLE_HALF", unavailable_half),
    ("LSU_WB_V_1_RESET_ON_E7", held_dual, True),
    ("LSU_RAW_1_RAW_WITHOUT_REGISTER_LDA", raw_pair, 0),
    ("LSU_RAW_1_RAW_WITHOUT_REGISTER_LDB", raw_pair, 1),
    ("LSU_RAW_1_WIDTH_SWITCH", raw_width_switch),
    ("LSU_RAW_1_BOTH_CHANNELS", raw_both),
    ("LSU_RAW_1_HELD_OUTPUT", held_dual, False),
)
