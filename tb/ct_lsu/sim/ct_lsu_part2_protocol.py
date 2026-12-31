"""Second-batch requests, arbitration, visibility and pending-store cases."""

from ct_lsu_part2_common import (
    LINE, MASK128, NEW, OLD, OTHER, ROW, commit, commits, load_writebacks,
    quiet, reqs, request, set_word,
)


def request_and_commit(t):
    a, b = t.store(0x70004, OLD), t.store(0x74014, NEW)
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 4)
    yield from t.write(11, 2, 0, 2, OLD << 32, want=reqs(11))
    yield from t.write(11, 6, 0x401, 0x20, NEW << 160,
                       grants={11: 2}, want=reqs(11) | commit(11, 2))
    yield from t.tick(step=1, grants={11: 6}, want=reqs() | commit(11, 6))
    yield from t.readback(0x70004, OLD)
    yield from t.readback(0x74014, NEW)


def disabled_lanes(t):
    t.put(0x70000)
    a, b = t.store(0x70014), t.store(0x70000, OTHER & MASK128, "Q")
    read = t.load(0x70000, "V256")
    yield from t.start()
    for p in (a, b, read):
        yield from t.issue(p)
    yield from t.reach(a, 4)
    yield from t.write(11, 2, 1, 0x20, NEW << 160, want=reqs(11))
    yield from t.write(11, 6, 0, 0x0f, OTHER, grants={11: 2}, want=reqs(11) | commit(11, 2))
    yield from t.tick(step=1, grants={11: 6}, want=reqs(9) | commit(11, 6))
    result = set_word((ROW & ~MASK128) | (OTHER & MASK128), 5, NEW)
    yield from t.wb(read, ("V256", 0, result))
    yield from t.finish()


def void_store(t, visibility=False):
    t.put(0x70004, OLD << 32)
    a, b = t.store(0x70004), t.load(0x70004)
    yield from t.start()
    yield from t.issue(a)
    if visibility:
        yield from t.issue(b)
    yield from t.reach(a, 4)
    yield from t.write(11, 2, 0, 2, NEW << 32, step=0, grants={}, want=reqs(11))
    yield from t.tick(step=1, grants={11: 2}, want=reqs() | commits())
    if t.driver.memory.lines[(3, 0)] != OLD << 32:
        raise AssertionError("the void grant changed the peer word")
    denied = 4 if visibility else 1
    for i in range(denied + 1):
        want = reqs(11) | dict(stall_o=8) | (commit(11, 2) if i else commits())
        yield from t.write(11, 2, 0, 2, NEW << 32, step=0, grants={}, want=want)
    yield from t.tick(step=1, grants={11: 2}, want=reqs(9) if visibility else reqs())
    if visibility:
        yield from t.wb(b, ("W", 0, NEW))
        yield from t.finish()
    else:
        yield from t.readback(0x70004, NEW)


def reset_store(t, retry=False):
    t.put(0x70004, ROW)
    t.put(0x74014, OTHER)
    a, b = t.store(0x70004, OLD), t.store(0x74014, NEW)
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 4)
    yield from t.write(11, 2, 0, 2, OLD << 32)
    if retry:
        yield from t.write(11, 2, 0, 2, OLD << 32, step=0, grants={}, want=dict(stall_o=8))
    yield from t.reset_at(grants={11: 2}, alter=lambda x: x.update(long_wait_i=0), want=reqs(11) | commit(11, 2) |
                          request(11, 6, 0x401, mask=0x20))
    fresh = t.store(0x74014, 0xA5A55A5A)
    yield from t.tick(fresh, step=1, grants={11: 6}, want=quiet(idle=1))
    yield from t.reach(fresh, 4)
    yield from t.write(11, 2, 0x401, 0x20, 0xA5A55A5A << 160, want=commits())
    yield from t.tick(step=1, grants={11: 2}, want=reqs() | commit(11, 2))
    yield from t.readback(0x70000, set_word(ROW, 1, OLD), "V256")
    yield from t.readback(0x74000, set_word(OTHER, 5, 0xA5A55A5A), "V256")


def adjacent_drops(t):
    for addr in (0x70004, 0x74009, 0x78014):
        t.put(addr)
    a, b, c = t.store(0x70004, 0xab, "S8"), t.store(0x74009, 0xcd, "S8"), t.store(0x78014)
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.gap(4)
    yield from t.issue(c)
    yield from t.gap(1)
    yield from t.reach(a, 10)
    yield from t.write(11, 26, 0x801, 0x20, NEW << 160, want=reqs(11) | dict(st_pend_o=0x84))
    yield from t.write(11, 26, 0x801, 0x20, NEW << 160, step=0, grants={},
                       want=reqs(11) | commit(11, 26))
    yield from t.write(11, 6, 0x400, 4, 0x1234cd72 << 64, grants={11: 26},
                       want=reqs(11) | commit(11, 26))
    yield from t.write(11, 6, 0x400, 4, 0x1234cd72 << 64, step=0, grants={})
    yield from t.tick(step=1, grants={11: 6}, want=reqs() | commit(11, 6))
    yield from t.readback(0x70004, 0x12345671)
    yield from t.readback(0x74008, 0x1234cd72)
    yield from t.readback(0x78014, NEW)


def older_pair(t):
    yield from t.start()
    for gap in (3, 4, 5):
        t.put(0x74004)
        t.put(0x70020)
        seq = t.driver.seq
        sub = t.store(0x74004, 0xab, "S8")
        cv = t.store(0x70020, OTHER, "CV6")
        yield from t.issue(sub)
        yield from t.gap(gap - 1)
        yield from t.issue(cv)
        yield from t.reach(cv if gap <= 4 else sub, 6 if gap <= 4 else 10)
        order = [(2, ((seq + gap) & 15) * 4 + 2, 255, OTHER, cv)]
        word = 0x123456ab
        if gap != 4:
            item = (0x400, seq * 4 + 2, 2, word << 32, sub)
            order.insert(int(gap < 4), item)
        for index, (addr, tag, mask, data, packet) in enumerate(order):
            grants = {} if index == 0 else {11: order[index - 1][1]}
            yield from t.write(11, tag, addr, mask, data, grants=grants, want=reqs(11))
        yield from t.tick(step=1, grants={11: order[-1][1]}, want=reqs())
        yield from t.readback(0x74004, 0x12345671 if gap == 4 else word)
        yield from t.readback(0x70020, OTHER, "V256")


def three_writes(t, mode):
    yield from t.start()
    for addr in (0x70004, 0x74020, 0x78014, 0x7c010, 0x50000):
        t.put(addr)
    a = t.store(0x70004, 0xab, "S8")
    b = t.store(0x74020, OTHER, "CV6")
    if mode == "reads":
        c = t.driver.packet(lda="Q", ldb="V128", st="W", addr=(0x7c010, 0x50000, 0x78014), st_i=NEW)
    else:
        c = t.store(0x78014)
    yield from t.issue(a)
    yield from t.gap(3)
    yield from t.issue(b)
    yield from t.gap(1)
    yield from t.issue(c)
    yield from t.reach(a, 9)
    if mode == "pending":
        yield from t.tick(step=1, want=dict(st_pend_o=0x8a))
    else:
        yield from t.bubbles(1)
    if mode == "reset":
        yield from t.write(11, 26, 0x801, 0x20, NEW << 160, step=0, want=reqs(11))
        yield from t.reset_at(grants={}, alter=lambda x: x.update(long_wait_i=0), want=reqs(11) | commits())
        fresh = t.store(0x74020, LINE, "CV6")
        yield from t.tick(fresh, step=1, want=quiet(idle=1))
        yield from t.reach(fresh, 6)
        yield from t.write(11, 2, 0x402, 255, LINE, want=reqs(11))
        yield from t.tick(step=1, grants={11: 2}, want=commit(11, 2) | reqs())
        yield from t.readback(0x74020, LINE, "V256")
        yield from t.readback(0x78014, 0x12345675)
    else:
        extra = (4, 9) if mode == "reads" else ()
        yield from t.write(11, 26, 0x801, 0x20, NEW << 160, pending=4, want=reqs(11, *extra))
        if mode == "reads":
            yield from t.tick(step=0, grants={9: 24, 11: 26}, want=reqs(4) | dict(stall_o=2))
            yield from t.tick(step=0, grants={}, want=reqs(4) | dict(stall_o=2, st_pend_o=0))
            yield from t.tick(step=1, grants={4: 25}, want=reqs() | commit(4, 25))
            yield from t.wb(c, ("Q", 0, ROW >> 128), ("V128", 1, ROW & MASK128))
        else:
            yield from t.write(11, 26, 0x801, 0x20, NEW << 160, step=0, grants={},
                               pending=8, want=reqs(11))
            yield from t.tick(step=1, grants={11: 26}, want=reqs() | dict(st_pend_o=8))
            yield from t.tick(step=1, want=reqs() | dict(st_pend_o=0))
        yield from t.readback(0x78014, NEW)
        yield from t.readback(0x74020, ROW, "V256")
    yield from t.readback(0x70004, 0x12345671)


def held_drop(t, unavailable):
    t.put(0x74020)
    a = t.store(0x74020, OTHER, "CV6")
    b = t.store(0x80000 if unavailable else 0x70004)
    c = t.store(0x78014, OLD)
    yield from t.start()
    yield from t.issue(a)
    yield from t.gap(1)
    yield from t.issue(b)
    yield from t.reach(a, 6)
    if unavailable:
        for _ in range(7):
            yield from t.tick(step=0, grants={}, want=reqs() | dict(st_pend_o=0, stall_o=0))
        yield from t.tick(c, step=1, want=reqs() | dict(st_pend_o=0))
        yield from t.reach(c, 4)
        yield from t.write(11, 14, 0x801, 0x20, OLD << 160, want=reqs(11))
        yield from t.readback(0x78014, OLD)
    else:
        yield from t.write(11, 10, 0, 2, NEW << 32, pending=4, want=reqs(11))
        for _ in range(9):
            yield from t.write(11, 10, 0, 2, NEW << 32, step=0, grants={}, pending=8, want=reqs(11))
        yield from t.tick(step=1, grants={11: 10}, want=reqs() | dict(st_pend_o=8))
        for _ in range(4):
            yield from t.tick(step=1, want=reqs() | dict(st_pend_o=0))
        yield from t.readback(0x70004, NEW)
    yield from t.readback(0x74020, ROW, "V256")


def bank_schedule(t, mode):
    yield from t.start()
    if mode == "physical":
        addresses = 0x44000, 0x54010, 0x64004
        kinds, ports = ("V256", "V128", "W"), (0, 4, 8)
        schedule = [((0, 1, 2), (), 0), ((), (0, 1, 2), 0)]
    elif mode == "row":
        addresses = 0x74010, 0x75ff0, 0
        kinds, ports = ("Q", "V128", "NONE"), (9, 10, 11)
        schedule = [((0,), (), 0), ((0,), (), 8), ((1,), (0,), 8), ((), (1,), 0)]
    elif mode == "alias":
        addresses = 0x1401f, 0x54010, 0
        kinds, ports = ("V256", "V128", "NONE"), (3, 4, 5)
        schedule = [((0,), (), 0), ((1,), (0,), 2), ((), (1,), 0)]
    else:
        upper = mode == "upper"
        disabled = mode == "no_bridge"
        addresses = (0x74010, 0x7401f, 0x74004) if upper else (0x70004, 0x70000, 0x70014)
        kinds = ("Q" if upper else "W", "NONE" if disabled else "V256", "W")
        ports = 9, 10, 11
        if disabled:
            schedule = [((0, 2), (), 0), ((0,), (2,), 8), ((), (0,), 0)]
        else:
            schedule = [((0,), (), 0)] + [((0,), (), 8)] * (4 if upper else 1)
            schedule += [((1,), (0,), 8)] + [((1,), (), 8)] * (2 if upper else 0)
            schedule += [((2,), (1,), 8), ((), (2,), 0)]
    for i, addr in enumerate(addresses):
        t.put(addr, ROW if (addr & 31) < 16 or mode in ("upper", "alias", "bridge", "no_bridge") else OTHER)
    p = t.driver.packet(*kinds, addr=addresses, st_i=NEW, vdst_a=dict(file=1, idx=1, mask=1) if kinds[0] == "Q" else None,
                        sdst=dict(cls=0, idx=3) if kinds[0] == "W" else None)
    yield from t.issue(p)
    yield from t.reach(p, 4)
    prior = ()
    for requests, grants, stall in schedule:
        want = reqs(*(ports[i] for i in requests)) | dict(stall_o=stall)
        for i in prior:
            want |= commit(ports[i], i)
        yield from t.tick(step=int(not stall), grants={ports[i]: i for i in grants}, want=want)
        prior = requests
    if mode == "physical":
        reads = (("V256", 0, ROW), ("V128", 1, OTHER >> 128))
    elif mode == "row":
        reads = (("Q", 0, OTHER >> 128), ("V128", 1, OTHER >> 128))
    elif mode == "alias":
        reads = (("V256", 0, ROW), ("V128", 1, ROW >> 128))
    elif mode == "upper":
        reads = (("Q", 0, ROW >> 128), ("V256", 1, ROW))
    else:
        reads = (("W", 0, 0x12345671),) + (() if disabled else (("V256", 1, ROW),))
    yield from t.wb(p, *reads)
    if kinds[2] == "W":
        yield from t.readback(addresses[2], NEW)
    else:
        yield from t.finish()


def transitive(t):
    yield from bank_schedule(t, "bridge")
    yield from bank_schedule(t, "no_bridge")


def next_batch(t):
    for addr, data in ((0x74000, ROW), (0x74020, OTHER)):
        t.put(addr, data)
    a = t.driver.packet("Q", "V128", addr=(0x74000, 0x74010, 0))
    b = t.driver.packet("Q", "V128", addr=(0x74010, 0x74030, 0))
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 4)
    yield from t.tick(step=1, grants={}, want=reqs(9, 10))
    yield from t.tick(step=1, grants={9: 0, 10: 1}, want=reqs(9) | commit(10, 1))
    yield from t.tick(step=0, grants={9: 4}, want=reqs(10) | dict(stall_o=8))
    yield from t.tick(step=1, grants={10: 5}, want=reqs() | commit(10, 5))
    yield from t.wb(a, ("Q", 0, ROW & MASK128), ("V128", 1, ROW >> 128))
    yield from t.wb(b, ("Q", 0, ROW >> 128), ("V128", 1, OTHER >> 128))
    yield from t.finish()


def wait_release(t):
    t.put(0x50000)
    t.put(0x74010, OTHER)
    a, b = t.load(0x50000), t.load(0x74010, reg=4)
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 4)
    yield from t.tick(step=1, want=reqs(3))
    yield from t.tick(step=0, grants={}, long_wait=1, want=reqs(3) | dict(stall_o=2))
    yield from t.tick(step=1, grants={3: 0}, long_wait=0, want=reqs(9) | commit(3, 0))
    yield from t.tick(step=0, grants={}, want=reqs(9) | commit(9, 4) | dict(stall_o=8))
    yield from t.tick(step=1, grants={9: 4}, want=reqs())
    yield from t.wb(a, ("W", 0, 0x12345670))
    yield from t.wb(b, ("W", 0, 0x87654324))
    yield from t.finish()


def port_void(t):
    t.put(0x50000)
    t.put(0x64010, OTHER)
    a = t.driver.packet("Q", "V128", addr=(0x50000, 0x64010, 0))
    yield from t.start()
    yield from t.issue(a)
    yield from t.reach(a, 4)
    yield from t.tick(step=0, grants={}, want=reqs(3, 7))
    yield from t.tick(step=0, grants={3: 0}, long_wait=1, want=reqs() | commits())
    yield from t.tick(step=1, grants={}, want=reqs(7) | commits())
    yield from t.tick(step=0, grants={7: 1}, want=reqs(3) | commit(7, 1) | dict(stall_o=2))
    yield from t.tick(step=1, grants={3: 0}, want=reqs() | commit(3, 0))
    yield from t.wb(a, ("Q", 0, ROW & MASK128), ("V128", 1, OTHER >> 128))
    yield from t.finish()


def void_owner(t, overlap=False):
    t.put(0x70000)
    t.put(0x74010, OTHER)
    a, b = t.load(0x70000, "Q", reg=1), t.load(0x74010, "Q", reg=2)
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 4)
    if overlap:
        yield from t.tick(step=1, grants={}, want=request(9, 0, 0))
        yield from t.tick(step=0, grants={9: 0}, want=request(9, 4, 0x401) | commit(9, 0))
        yield from t.tick(step=1, grants={9: 4}, returns={9: (0, ROW, MASK128)}, want=reqs() | commits())
        yield from t.tick(step=0, grants={}, want=request(9, 4, 0x401) | dict(stall_o=8))
    else:
        yield from t.tick(step=0, grants={}, want=request(9, 0, 0))
        yield from t.tick(step=1, grants={9: 0}, want=reqs() | commits())
        yield from t.tick(step=0, grants={}, want=request(9, 0, 0) | dict(stall_o=8))
        yield from t.tick(step=1, grants={9: 0}, want=request(9, 4, 0x401) | commit(9, 0))
    yield from t.tick(step=1, grants={9: 4}, want=reqs() | commit(9, 4))
    yield from t.wb(a, ("Q", 0, ROW & MASK128))
    yield from t.wb(b, ("Q", 0, OTHER >> 128))
    yield from t.finish()


def denial_counter(t):
    t.put(0x70000)
    p = t.load(0x70000)
    yield from t.start()
    yield from t.issue(p)
    yield from t.reach(p, 4)
    for _ in range(33):
        yield from t.tick(step=0, grants={}, long_wait=0, want=reqs(9) | commits())
    yield from t.tick(step=1, grants={9: 0}, want=reqs() | commits())
    yield from t.tick(step=0, grants={}, want=reqs(9) | dict(stall_o=8))
    yield from t.tick(step=1, grants={9: 0}, want=reqs() | commit(9, 0))
    yield from t.wb(p, ("W", 0, 0x12345670))
    yield from t.finish()


def void_bridge(t):
    t.put(0x70000)
    t.put(0x50000, OTHER)
    a = t.driver.packet("W", "V256", "W", addr=(0x70004, 0x70000, 0x70014), st_i=NEW)
    b = t.load(0x50000, reg=4)
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 4)
    yield from t.tick(step=0, grants={}, want=reqs(9))
    yield from t.tick(step=1, grants={9: 0}, want=reqs() | commits())
    yield from t.tick(step=0, grants={}, want=reqs(9) | dict(stall_o=8))
    yield from t.tick(step=0, grants={9: 0}, want=reqs(10) | commit(9, 0))
    yield from t.tick(step=0, grants={10: 1}, want=reqs(11) | commit(10, 1))
    yield from t.tick(step=1, grants={11: 2}, want=reqs(3) | commit(11, 2))
    yield from t.tick(step=1, grants={3: 4}, want=reqs() | commit(3, 4))
    yield from t.wb(a, ("W", 0, 0x12345671), ("V256", 1, ROW))
    yield from t.wb(b, ("W", 0, 0x87654320))
    yield from t.readback(0x70014, NEW)


def subword_order(t, mode):
    gaps = (5, 6, 7) if mode == "gaps" else (6,)
    yield from t.start()
    for gap in gaps:
        t.put(0x70004, set_word(ROW, 1, OLD))
        a = t.store(0x70004 if mode == "two" else 0x70005, 0xabcd if mode == "two" else 0xab,
                    "S16" if mode == "two" else "S8")
        b = t.driver.packet(lda="W", ldb="V128", addr=(0x70004, 0x70010, 0),
                            sdst=dict(cls=0, idx=3)) if mode == "two" else t.load(0x70004)
        seq = t.driver.seq
        load_tag = 4 * ((seq + gap) & 15)
        tag = 4 * seq + 2
        yield from t.issue(a)
        yield from t.gap(gap - 1)
        yield from t.issue(b)
        yield from t.reach(a, 10)
        merged = 0x1234abcd if mode == "two" else 0x1234ab78
        requested = (11, 10) if mode == "two" else (11,)
        if gap == 5:
            yield from t.write(11, tag, 0, 2, merged << 32,
                               grants={9: load_tag}, want=reqs(11) | commit(9, load_tag))
        elif gap == 7:
            # The E4 load on the following cycle must wait for the older E11 write.
            yield from t.write(11, tag, 0, 2, merged << 32, want=reqs(11))
        else:
            yield from t.write(11, tag, 0, 2, merged << 32, want=reqs(*requested))
        denials = 37 if mode == "long" else 2
        for i in range(denials):
            yield from t.write(11, tag, 0, 2, merged << 32, step=0,
                               grants={10: load_tag + 1} if mode == "two" and i == 0 else {},
                               want=reqs(11) | dict(stall_o=8))
        yield from t.tick(step=int(gap != 6), grants={11: tag},
                          want=reqs() if gap == 5 else reqs(9) | request(9, load_tag, 0))
        if gap != 5:
            yield from t.tick(step=1, grants={9: load_tag}, want=reqs())
        reads = (("W", 0, OLD if gap == 5 else merged),)
        if mode == "two":
            reads += (("V128", 1, ROW >> 128),)
        yield from t.wb(b, *reads)
        yield from t.readback(0x70004, merged)


def visible_stream(t):
    t.put(0x74000, ROW)
    packets = [t.driver.packet("W", st="CV6" if i == 0 else "NONE", addr=(0x74004, 0, 0x74000),
                               sdst=dict(cls=0, idx=i + 1), cv6_i=OTHER) for i in range(6)]
    yield from t.start()
    for i, p in enumerate(packets):
        want = reqs(9) if i in (4, 5) else None
        yield from t.issue(p, want=want)
    # P0 CV6 and P2 lda arrive together. The CV6 owns the first request.
    yield from t.tick(step=1, want=reqs(11))
    yield from t.tick(step=0, grants={11: 2}, want=reqs(9) | commit(11, 2))
    yield from t.tick(step=1, grants={9: 8}, want=reqs(9) |
                      load_writebacks(packets[0], ("W", 0, 0x12345671)))
    for i in range(1, 6):
        yield from t.tick(step=1, want=load_writebacks(packets[i], ("W", 0, 0x12345671 if i == 1 else 0x87654321)))
    yield from t.finish()


def wide_partial(t):
    line = sum((0x100 + i) << (32 * i) for i in range(8))
    t.put(0x70000, line)
    a = t.driver.packet("V256", st="W", addr=(0x70000, 0, 0x70014), st_i=0xaabbccdd,
                        vdst_a=dict(file=0, idx=1, mask=1))
    b = t.load(0x70000, "V256", reg=2)
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 4)
    yield from t.tick(step=1, grants={}, want=reqs(9))
    yield from t.tick(step=0, grants={9: 0}, want=reqs(11))
    for _ in range(2):
        yield from t.write(11, 2, 1, 0x20, 0xaabbccdd << 160, step=0, grants={}, want=reqs(11))
    yield from t.tick(step=1, grants={11: 2}, want=reqs(9) | commit(11, 2))
    yield from t.wb(a, ("V256", 0, line))
    yield from t.wb(b, ("V256", 0, set_word(line, 5, 0xaabbccdd)))
    yield from t.finish()


def long_visibility(t):
    t.put(0x70004, set_word(ROW, 1, OLD))
    a, b, c = t.store(0x70005, 0xab, "S8"), t.load(0x70000, "V128", 1, 1), t.load(0x70000, "V128", 1, 2)
    yield from t.start()
    yield from t.issue(a)
    yield from t.gap(4)
    yield from t.issue(b)
    yield from t.issue(c)
    yield from t.reach(a, 10)
    yield from t.write(11, 2, 0, 2, 0x1234ab78 << 32, grants={10: 21}, want=reqs(11))
    for i in range(40):
        yield from t.write(11, 2, 0, 2, 0x1234ab78 << 32, step=0, grants={},
                           returns={10: (21, set_word(ROW, 1, OLD), MASK128)} if i == 0 else {},
                           want=reqs(11) | dict(stall_o=8))
    yield from t.tick(step=0, grants={11: 2}, want=reqs(10) | commit(11, 2))
    yield from t.tick(step=1, grants={10: 25}, want=reqs() | commit(10, 25))
    yield from t.wb(b, ("V128", 1, set_word(ROW, 1, OLD) & MASK128))
    yield from t.wb(c, ("V128", 1, set_word(ROW, 1, 0x1234ab78) & MASK128))
    yield from t.finish()


def wrap_retry(t):
    t.put(0x50000)
    t.put(0x64010, OTHER)
    yield from t.start()
    yield from t.gap(15)
    a = t.driver.packet(lda="Q", st="W", addr=(0x50000, 0, 0x70004), st_i=NEW)
    b = t.load(0x64010, "V256", reg=1)
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 4)
    yield from t.tick(step=1, grants={}, want=reqs(3, 11) | request(3, 60, 0))
    for i in range(3):
        yield from t.tick(step=0, grants={11: 62} if i == 0 else {},
                          want=reqs(3) | commit(3, 60) | dict(stall_o=2))
    yield from t.tick(step=1, grants={3: 60}, want=reqs(6) | request(6, 0, 0x400, wide=1) | commit(3, 60))
    yield from t.wb(a, ("Q", 0, ROW & MASK128))
    yield from t.wb(b, ("V256", 0, OTHER))
    yield from t.readback(0x70004, NEW)


def mask_lane(t, index):
    addr, data = 0x74003 + 4 * index, 0x96000000 + index
    t.put(addr)
    p = t.store(addr, data)
    yield from t.start()
    yield from t.issue(p)
    yield from t.reach(p, 4)
    yield from t.write(11, 2, 0x400 + index // 4, 1 << index, data << (32 * index), want=reqs(11))
    yield from t.readback(addr, set_word(ROW, index, data), "V256")


def dual_phase(t):
    t.put(0x70004, OLD << 32)
    a, b = t.store(0x70005, 0xab, "S8"), t.store(0x74000, OTHER, "CV6")
    yield from t.start()
    yield from t.issue(a)
    yield from t.gap(4)
    yield from t.issue(b)
    yield from t.reach(a, 10)
    yield from t.write(11, 2, 0, 2, 0x1234ab78 << 32, want=reqs(11))
    yield from t.write(11, 22, 0x400, 255, OTHER, grants={11: 2}, want=reqs(11) | commit(11, 2))
    yield from t.tick(step=1, grants={11: 22}, want=reqs() | commit(11, 22))
    yield from t.readback(0x70004, 0x1234ab78)
    yield from t.readback(0x74000, OTHER, "V256")


def reset_reuse(t):
    t.put(0x64010)
    a, b = t.load(0x64010, "V256"), t.load(0x70014)
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 4)
    yield from t.tick(step=1, want=request(6, 0, 0x400, wide=1))
    yield from t.reset_at(grants={}, want=reqs(6) | commit(6, 0) | dict(stall_o=4))
    c = t.store(0x74004)
    yield from t.tick(c, step=1, grants={6: 0}, want=quiet(idle=1))
    yield from t.reach(c, 4)
    yield from t.write(11, 2, 0x400, 2, NEW << 32, want=reqs(11))
    yield from t.readback(0x74004, NEW)


CASES = (
    ("LSU_REQ_VALID_1_REQUEST_AND_COMMIT", request_and_commit),
    ("LSU_REQ_VALID_1_DISABLED_LANES", disabled_lanes),
    ("LSU_REQ_VALID_1_VOID_TO_RETRY", void_store),
    ("LSU_REQ_VALID_1_RESET_MASK", reset_store),
    ("LSU_DROP_1_ADJACENT_BATCHES", adjacent_drops),
    ("LSU_DROP_2_OLDER_PAIR", older_pair),
    ("LSU_DROP_3_READ_NOT_DROPPED", three_writes, "reads"),
    ("LSU_DROP_4_HELD_COLLISION", held_drop, True),
    ("LSU_DROP_3_CLEAR_ON_RESET", three_writes, "reset"),
    ("LSU_BANK_1_DIRECTION_IS_PHYSICAL", bank_schedule, "physical"),
    ("LSU_BANK_1_IGNORE_ROW_BITS", bank_schedule, "row"),
    ("LSU_BANK_2_UPPER_NARROW_FIRST", bank_schedule, "upper"),
    ("LSU_BANK_2_ALIAS_MATCH", bank_schedule, "alias"),
    ("LSU_BANK_1_NEXT_BATCH", next_batch),
    ("LSU_FIRST_1_RELEASE_AND_DENY", wait_release),
    ("LSU_FIRST_2_VOID_PER_PORT", port_void),
    ("LSU_FIRST_2_NEW_OWNER", void_owner),
    ("LSU_FIRST_1_DENIAL_COUNTER", denial_counter),
    ("LSU_ORDER_2_WRITE_AND_TWO_LOADS", subword_order, "two"),
    ("LSU_ORDER_2_LAST_STAGE_WAIT", subword_order, "long"),
    ("LSU_ORDER_3_TRANSITIVE_BLOCK", transitive),
    ("LSU_ORDER_4_VOID_WIDE_RELEASE", void_bridge),
    ("LSU_ORDER_2_READ_BEFORE_OLDER_STORE_GAP", subword_order, "gaps"),
    ("LSU_VISIBLE_1_STAGGERED_STREAM", visible_stream),
    ("LSU_VISIBLE_2_WIDE_PARTIAL", wide_partial),
    ("LSU_VISIBLE_2_LONG_WRITE_WAIT", long_visibility),
    ("LSU_VISIBLE_2_VOIDED_STORE", void_store, True),
    ("LSU_REQ_1_WRAP_RETRY", wrap_retry),
    *((f"LSU_REQ_1_ALL_MASK_LANES_{i}", mask_lane, i) for i in range(8)),
    ("LSU_REQ_1_DUAL_PHASE_ST_PORT", dual_phase),
    ("LSU_REQ_1_RESET_REUSE", reset_reuse),
    ("LSU_RDATA_2_VOID_OVERLAP", void_owner, True),
    ("LSU_ST_PEND_3_COLLISION_VECTOR", three_writes, "pending"),
    ("LSU_ST_PEND_3_DROP_NOT_REVIVED", held_drop, False),
    ("PIPE_ONCE_2_RESET_WITH_SIDE_EFFECT", reset_store, True),
)
