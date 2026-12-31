"""Second-batch address, event and pipeline lifecycle traces."""

import random

from ct_lsu_part2_common import (
    LINE, MASK128, NEW, NO_EVENT, NO_RAW, NO_WB, OLD, OTHER, ROW, Register, commit,
    commits, load_writebacks, quiet, reqs, request, scalar, set_word,
)


def split_ports(t):
    t.put(0x0ffff, ROW)
    t.put(0x10000, OTHER)
    t.put(0x7ffff, LINE)
    p = t.driver.packet("Q", "V128", "W", addr=(0x0ffff, 0x10000, 0x7ffff), st_i=NEW)
    yield from t.start()
    yield from t.issue(p)
    yield from t.tick(step=1, want=NO_EVENT)
    yield from t.tick(step=1, want=dict(evt_oor_o=1, evt_unavail_o=0))
    yield from t.tick(step=1, want=NO_EVENT)
    yield from t.write(11, 2, 0xfff, 0x80, NEW << 224,
                       want=reqs(0, 4, 11) | request(0, 0, 0xfff) | request(4, 1, 0))
    yield from t.tick(step=1, grants={0: 0, 4: 1, 11: 2}, want=reqs())
    yield from t.wb(p, ("Q", 0, ROW >> 128), ("V128", 1, OTHER & MASK128))
    yield from t.readback(0x7ffff, NEW)


def alias_retry(t):
    t.put(0x20010)
    t.put(0x74000, OTHER)
    a, b = t.load(0x20010, "Q", reg=1), t.load(0x74000, "Q", reg=2)
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 4)
    yield from t.tick(step=1, want=reqs(6) | request(6, 0, 1))
    for _ in range(3):
        yield from t.tick(step=0, grants={}, want=reqs(6) | request(6, 0, 1) | dict(stall_o=4))
    yield from t.tick(step=1, grants={6: 0}, want=reqs(9) | request(9, 4, 0x400) | commit(6, 0))
    yield from t.wb(a, ("Q", 0, ROW >> 128))
    yield from t.wb(b, ("Q", 0, OTHER & MASK128))
    yield from t.finish()


def remap(t, subword=False):
    addr = 0x40005 if subword else 0x00010
    t.put(addr, ROW)
    a = t.store(addr, 0xab, "S8") if subword else t.load(addr, "Q", reg=1)
    yield from t.start()
    yield from t.issue(a)
    yield from t.reach(a, 5)
    if subword:
        yield from t.tick(step=1, grants={0: 0}, want=commit(0, 0))
        yield from t.tick(step=1, returns={0: (0, ROW, MASK128)}, want=NO_WB)
        yield from t.reset_at(nbr=6, want=reqs())
    else:
        yield from t.reset_at(nbr=6, grants={0: 0}, want=commit(0, 0))
    b = t.store(addr, 0xab, "S8") if subword else t.load(addr, "Q", reg=1)
    yield from t.tick(b, step=1, want=quiet(idle=1),
                      returns={} if subword else {0: (0, ROW, MASK128 << 128)})
    yield from t.tick(step=1, want=quiet(idle=0))
    yield from t.tick(step=1, want=quiet(idle=1) | dict(evt_oor_o=int(not subword), evt_unavail_o=1))
    if subword:
        for _ in range(11):
            yield from t.tick(step=1, want=quiet(idle=1))
    else:
        yield from t.reach(b, 4)
        for _ in range(3):
            yield from t.tick(step=1, want=quiet(idle=1))
        yield from t.wb(b, ("Q", 0, 0))
    yield from t.finish()


def unavailable_peer(t):
    t.driver.nbr = 5
    t.put(0x64000, LINE)
    t.put(0x74014)
    p = t.driver.packet("W", "V256", "W", addr=(0x10004, 0x64000, 0x74014), st_i=NEW,
                        sdst=dict(cls=0, idx=3))
    yield from t.start()
    yield from t.issue(p)
    yield from t.bubbles(1)
    yield from t.tick(step=1, want=dict(evt_oor_o=1, evt_unavail_o=1))
    yield from t.reach(p, 4)
    yield from t.write(11, 2, 0x401, 0x20, NEW << 160, want=reqs(7, 11) | request(7, 1, 0x400, wide=1))
    yield from t.wb(p, ("W", 0, 0), ("V256", 1, LINE))
    yield from t.readback(0x74014, NEW)


def unavailable_stream(t):
    t.put(0x7fffc, ROW)
    t.put(0x70000, OTHER)
    packets = [t.load(addr, reg=i+1) for i, addr in enumerate((0x7fffc, 0x80000, 0x70000, 0xfffff))]
    yield from t.start()
    for p in packets:
        yield from t.issue(p)
    for i in range(4):
        want = reqs(9) if i in (0, 2) else reqs()
        if i == 3:
            want |= scalar(1, 0x12345677)
        yield from t.tick(step=1, want=want)
    for i, data in ((2, 0), (3, 0x87654320), (4, 0)):
        yield from t.tick(step=1, want=scalar(i, data))
    yield from t.finish()


def unavailable_pending(t):
    t.driver.nbr = 5
    a, b = t.store(0x50005, 0xab, "S8"), t.store(0x70004)
    yield from t.start()
    yield from t.issue(a)
    yield from t.tick(b, step=1, want=dict(idle_o=0, st_pend_o=0))
    yield from t.tick(step=1, want=dict(st_pend_o=0, evt_unavail_o=1))
    yield from t.tick(step=1, want=dict(st_pend_o=1))
    yield from t.tick(step=1, want=dict(st_pend_o=2))
    yield from t.write(11, 6, 0, 2, NEW << 32, pending=4, want=reqs(11))
    yield from t.tick(step=1, grants={11: 6}, want=reqs() | dict(st_pend_o=8))
    for _ in range(8):
        yield from t.tick(step=1, want=reqs() | dict(st_pend_o=0))
    yield from t.readback(0x70004, NEW)


def events(t, mode):
    if mode in ("consecutive", "reset", "gating"):
        t.driver.nbr = 6
    t.put(0x70000, ROW)
    t.put(0x20010, OTHER)
    yield from t.start()
    if mode == "consecutive":
        packets = [t.load(addr, reg=i + 1) for i, addr in enumerate((0x00004, 0x30000, 0x80000, 0x70000))]
        for i, packet in enumerate(packets):
            want = (NO_EVENT, NO_EVENT, dict(evt_oor_o=1, evt_unavail_o=1),
                    dict(evt_oor_o=1, evt_unavail_o=0))[i]
            yield from t.issue(packet, want=want)
        yield from t.tick(step=1, want=dict(evt_oor_o=0, evt_unavail_o=1))
        yield from t.tick(step=1, want=NO_EVENT)
        for p, value in zip(packets, (0, 0x12345670, 0, 0x12345670)):
            yield from t.wb(p, ("W", 0, value))
    elif mode == "hold":
        a, b = t.load(0x20010), t.load(0x80000, reg=4)
        yield from t.issue(a)
        yield from t.issue(b, want=NO_EVENT)
        for i in range(5):
            yield from t.tick(step=0, want=dict(evt_oor_o=int(i == 0), evt_unavail_o=0))
        yield from t.tick(step=1, want=NO_EVENT)
        yield from t.tick(step=1, want=dict(evt_oor_o=0, evt_unavail_o=1))
        yield from t.wb(a, ("W", 0, 0x87654324))
        yield from t.wb(b, ("W", 0, 0))
    elif mode == "reset":
        yield from t.issue(t.load(0x00004))
        yield from t.tick(step=0, want=NO_EVENT)
        yield from t.reset_at(alter=lambda x: x["pipe_i"].update(step=1, iss=0),
                              inputs={("pipe_i", "step"): 1}, want=NO_EVENT)
        a = t.load(0x70000)
        yield from t.issue(a, want=quiet(idle=1))
        for _ in range(3):
            yield from t.tick(step=1, want=NO_EVENT)
        yield from t.wb(a, ("W", 0, 0x12345670))
    elif mode == "quiesce":
        yield from t.issue(t.load(0x20010))
        yield from t.tick(step=1, want=NO_EVENT)
        yield from t.tick(step=0, quiesce=1, want=reqs() | dict(evt_oor_o=1, evt_unavail_o=0, idle_o=0))
        for _ in range(2):
            yield from t.tick(step=0, quiesce=1, want=quiet(idle=1))
        for _ in range(4):
            yield from t.reset_at(quiesce=1)
        yield from t.tick(step=1, want=quiet(idle=1))
    else:
        a = t.load(0x70000)
        yield from t.issue(a)
        for i in range(8):
            poison = 0 if i % 2 == 0 else 0xfffff
            def unused(x):
                x["addr_i"][1:] = [poison, poison]
            extra = scalar(3, 0x12345670) if i == 6 else {}
            yield from t.tick(step=1, alter=unused, inputs={("addr_i", 1): poison, ("addr_i", 2): poison},
                              want=NO_EVENT | extra)
    yield from t.finish()


def pending_read(t):
    t.put(0x70004, OLD << 32)
    a = t.store(0x70005, 0xab, "S8")
    yield from t.start()
    yield from t.issue(a)
    yield from t.reach(a, 5)
    for _ in range(2):
        yield from t.tick(step=0, grants={}, want=reqs(9) | dict(st_pend_o=8))
    for i in range(6):
        yield from t.tick(step=0, grants={9: 0} if i == 0 else {},
                          returns={9: (0, OLD << 32, MASK128)} if i == 1 else {},
                          want=reqs() | dict(st_pend_o=8, stall_o=0))
    for stage in range(5, 10):
        yield from t.tick(step=1, want=dict(st_pend_o=1 << (stage-2)))
    yield from t.write(11, 2, 0, 2, 0x1234ab78 << 32, want=reqs(11), pending=256)
    yield from t.write(11, 2, 0, 2, 0x1234ab78 << 32, step=0, grants={}, pending=512)
    yield from t.tick(step=1, grants={11: 2}, want=reqs() | dict(st_pend_o=512))
    yield from t.tick(step=1, want=dict(st_pend_o=0))
    yield from t.readback(0x70004, 0x1234ab78)


def pending_shift(t):
    a, b = t.store(0x70004, OLD), t.store(0x74014, NEW)
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 4)
    yield from t.tick(step=1, want=dict(st_pend_o=6) | reqs(11))
    yield from t.tick(step=1, grants={11: 2}, want=dict(st_pend_o=12) | reqs(11))
    yield from t.tick(step=1, grants={11: 6}, want=dict(st_pend_o=8) | reqs())
    yield from t.tick(step=1, want=dict(st_pend_o=0))
    yield from t.readback(0x70004, OLD)
    yield from t.readback(0x74014, NEW)


def pending_reset(t):
    a = t.store(0x70005, 0xab, "S8")
    b = t.store(0x74009, 0x99, "S8")
    c = t.store(0x78004, OLD)
    d = t.store(0x7c004, NEW)
    for p in (a, b, c, d):
        addr = p.address[0] if p.ctl[0]["st"] and p.ctl[0]["op"] != t.driver.none else p.address[2]
        t.put(addr)
    yield from t.start()
    for gap, p in ((0, a), (2, b), (1, c), (2, d)):
        yield from t.gap(gap)
        yield from t.issue(p)
    yield from t.reach(a, 10)
    yield from t.reset_at(grants={11: 22}, alter=lambda x: x.update(long_wait_i=0),
                          want=dict(st_pend_o=0x129) | reqs(11))
    fresh = t.store(0x7c004, 0xaabbccdd)
    yield from t.tick(fresh, step=1, grants={11: 2}, want=quiet(idle=1))
    yield from t.tick(step=1, want=dict(st_pend_o=0))
    yield from t.tick(step=1, want=dict(st_pend_o=1))
    yield from t.tick(step=1, want=dict(st_pend_o=2))
    yield from t.write(11, 2, 0xc00, 2, 0xaabbccdd << 32, pending=4, want=reqs(11))
    yield from t.tick(step=1, grants={11: 2}, want=dict(st_pend_o=8))
    yield from t.tick(step=1, want=dict(st_pend_o=0))
    yield from t.readback(0x7c004, 0xaabbccdd)


def fill_and_refill(t):
    yield from t.start()
    packets = []
    for i in range(11):
        addr = 0x70000 + 32 * i
        t.put(addr, OLD + i)
        p = t.load(addr, reg=i)
        packets.append(p)
        want = scalar(i-7, OLD+i-7) if i >= 7 else None
        yield from t.issue(p, want=want)
    for i in range(10):
        want = scalar(i+4, OLD+i+4) if i < 7 else quiet(idle=1)
        yield from t.tick(step=1, want=want)
    t.put(0x74000, NEW)
    p = t.load(0x74000, reg=31)
    yield from t.issue(p, want=quiet(idle=1))
    yield from t.reach(p, 4)
    yield from t.tick(step=1, want=reqs(9) | request(9, 44, 0x400))
    yield from t.wb(p, ("W", 0, NEW))
    yield from t.finish()


def issue_release(t):
    t.put(0x40000, ROW)
    t.put(0x50000, OTHER)
    a = t.driver.packet("V256", "V256", addr=(0x40000, 0x50000, 0))
    b = t.store(0x70004)
    yield from t.start()
    yield from t.issue(a)
    yield from t.reach(a, 5)
    for i in range(5):
        grants = {0: 0} if i == 1 else {4: 1} if i == 4 else {}
        want = reqs(0, 4) if i == 0 else reqs(4) if i < 4 else reqs()
        stall = 3 if i == 0 else 2 if i < 4 else 0
        yield from t.tick(b, step=int(i == 4), issue=i == 4, grants=grants, want=want | dict(stall_o=stall),
                          inputs={("ctl_i",): b.ctl},
                          alter=lambda x: x.update(ctl_i=b.ctl))
    yield from t.wb(a, ("V256", 0, ROW), ("V256", 1, OTHER))
    yield from t.reach(b, 4)
    yield from t.write(11, 6, 0, 2, NEW << 32, want=reqs(11))
    yield from t.readback(0x70004, NEW)


def seq_gaps(t):
    def poison(x):
        if not x["pipe_i"]["iss"]:
            x["pipe_i"]["seq"] = 9
    opts = dict(alter=poison, inputs={("pipe_i", "seq"): 9})
    yield from t.start(alter=poison)
    yield from t.gap(14)
    packets = []
    for i in range(14, 18):
        addr = 0x74000 + 32 * (i - 14)
        t.put(addr, OLD + i)
        packets.append(t.load(addr, reg=i))
    yield from t.issue(packets[0])
    yield from t.bubbles(2, **opts)
    yield from t.issue(packets[1])
    for i, packet in enumerate(packets, 14):
        tag = 4 * (i & 15)
        req = request(9, tag, (packet.address[0] >> 4) & 0xfff)
        older = scalar(i - 1, OLD + i - 1) if i > 14 else NO_WB
        for _ in range(2):
            yield from t.tick(step=0, grants={}, want=reqs(9) | req | older, **opts)
        yield from t.tick(step=1, grants={}, want=req | older, **opts)
        yield from t.tick(step=0, grants={}, want=reqs(9) | commit(9, tag), **opts)
        yield from t.tick(step=1, grants={9: tag}, want=reqs() | commit(9, tag), **opts)
        if i < 16:
            yield from t.issue(packets[i - 12])
        else:
            yield from t.tick(step=1, **opts)
    yield from t.tick(step=1, want=scalar(17, OLD + 17), **opts)
    yield from t.bubbles(4, **opts)
    yield from t.tick(step=1, want=quiet(idle=1), **opts)


def ctl_poison(t, reset):
    a = t.load(0x74000, "V256", reg=5)
    b = t.store(0x70004)
    c = t.load(0x80000)
    t.put(0x74000, LINE)
    yield from t.start()
    if reset:
        def inject(x):
            x["pipe_i"].update(step=1, iss=1, seq=15)
            x["ctl_i"] = b.ctl
        yield from t.reset_at(alter=inject, inputs={("ctl_i",): b.ctl, ("pipe_i", "iss"): 1},
                              want=quiet(idle=1))
        for i in range(12):
            ctl = b.ctl if i % 2 else c.ctl
            yield from t.tick(step=1, alter=lambda x: x.update(ctl_i=ctl),
                              inputs={("ctl_i",): ctl}, want=quiet(idle=1))
    else:
        yield from t.issue(a)
        poison = [t.driver.packet().ctl, b.ctl, c.ctl]
        poison[0][0]["op"] = 15
        for i in range(9):
            ctl = poison[i % 3]
            yield from t.tick(step=0, issue=False, alter=lambda x: x.update(ctl_i=ctl),
                              inputs={("ctl_i",): ctl}, want=reqs() | NO_WB | NO_EVENT)
        yield from t.tick(step=1, issue=False, want=NO_EVENT)
        yield from t.wb(a, ("V256", 0, LINE))
    yield from t.finish()


def drain_48(t):
    t.put(0x70004, ROW)
    a = t.store(0x70004, 0xabcd, "S16")
    poison = t.store(0x74004).ctl
    opts = dict(alter=lambda x: x.update(ctl_i=poison), inputs={("ctl_i",): poison})
    yield from t.start()
    yield from t.issue(a)
    for i in range(9):
        advances = reqs(9) if i == 3 else reqs()
        yield from t.tick(step=1, want=advances, **opts)
    yield from t.write(11, 2, 0, 2, 0x1234abcd << 32, pending=256, want=reqs(11), **opts)
    for _ in range(34):
        yield from t.write(11, 2, 0, 2, 0x1234abcd << 32, step=0, grants={}, want=reqs(11), **opts)
    yield from t.tick(step=1, grants={11: 2}, want=reqs() | dict(st_pend_o=512, idle_o=0), **opts)
    for _ in range(37):
        yield from t.tick(step=1, want=quiet(idle=1), **opts)
    yield from t.readback(0x70004, 0x1234abcd)


def coupled_register(t, mode):
    r = Register()
    t.put(0x70000, ROW)
    t.put(0x74000, OTHER)
    a = t.load(0x70000, reg=3)
    b = t.store(0x74001, 0x99, "S8") if mode == "rbw" else t.load(0x74000, reg=3)
    yield from t.start()
    yield from t.issue(a)
    if mode in ("rbw", "reuse"):
        yield from t.issue(b)
    if mode == "youngest":
        yield from t.gap(6)
    yield from t.reach(a, 7)
    # The dependent return arrives at E6 on the first held cycle.
    holds = {"reuse": 3, "reset": 1, "rbw": 3, "youngest": 4}[mode]
    contributors = ((2, 0x33333333), (1, 0x22222222)) if mode == "youngest" else ()
    for i in range(holds):
        returns = None
        if mode in ("reuse", "rbw"):
            returns = {9: (4, OTHER, MASK128)} if i == 0 else {}
        out = yield from t.tick(step=0, returns=returns, want=scalar(3, 0x12345670))
        assert r.sample(t.driver.inputs, out, contributors) == OLD
    if mode == "reset":
        out = yield from t.reset_at(alter=lambda x: x["pipe_i"].update(step=0, iss=0),
                                    inputs={("pipe_i", "step"): 0}, want=scalar(3, 0x12345670))
        assert r.sample(t.driver.inputs, out) == OLD and r.updates == 0
        for _ in range(12):
            yield from t.tick(step=1, want=quiet(idle=1))
        return
    out = yield from t.tick(step=1, want=scalar(3, 0x12345670))
    value = 0x22222222 if mode == "youngest" else 0x12345670
    assert r.sample(t.driver.inputs, out, contributors) == value
    if mode == "rbw":
        b.data["sb_i"] = r.value
        yield from t.tick(step=1, want=NO_WB, inputs={("sb_i",): 0x12345670})
        yield from t.reach(b, 10)
        yield from t.write(11, 6, 0x400, 1, 0x87657020, want=reqs(11))
        yield from t.readback(0x74000, 0x87657020)
        return
    if mode == "reuse":
        a_value = t.store(0x78004, r.value)
        out = yield from t.issue(a_value, want=scalar(3, 0x87654320))
        assert r.sample(t.driver.inputs, out) == 0x87654320
        yield from t.issue(t.store(0x7c004, r.value), want=NO_WB)
        yield from t.readback(0x78004, 0x12345670)
        yield from t.readback(0x7c004, 0x87654320)
    else:
        yield from t.issue(t.store(0x78004, r.value))
        yield from t.readback(0x78004, 0x22222222)


def operand_handoff(t):
    t.put(0x40000, ROW)
    old = t.load(0x40000)
    a, b, c = t.store(0x74004, OLD), t.store(0x78004, NEW), t.store(0x7c004, 0xaabbccdd)
    yield from t.start()
    yield from t.issue(old)
    yield from t.gap(2)
    yield from t.issue(a)
    yield from t.issue(b)
    for _ in range(4):
        yield from t.tick(step=0, grants={}, want=reqs(0) | dict(stall_o=1),
                          inputs={("st_i",): NEW})
    yield from t.tick(c, step=1, grants={0: 0}, want=reqs(),
                      inputs={("st_i",): NEW})
    yield from t.tick(step=1, inputs={("st_i",): 0xaabbccdd})
    yield from t.readback(0x74004, OLD)
    yield from t.readback(0x78004, NEW)
    yield from t.readback(0x7c004, 0xaabbccdd)


def once_long(t):
    t.put(0x40000, ROW)
    t.put(0x70004)
    a = t.driver.packet("W", st="W", addr=(0x40000, 0, 0x70004), st_i=OLD, sdst=dict(cls=0, idx=3))
    b = t.store(0x70004, NEW)
    yield from t.start()
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 5)
    for i in range(36):
        grants = {11: 2} if i == 0 else {}
        yield from t.tick(step=0, grants=grants, grant=lambda p, _: p == 11,
                          want=reqs(0) | dict(stall_o=1, st_pend_o=12 if i == 0 else 4))
    yield from t.write(11, 6, 0, 2, NEW << 32, grants={0: 0}, want=reqs(11) | commit(0, 0))
    yield from t.tick(step=1, grants={11: 6}, want=reqs() | commit(11, 6))
    yield from t.wb(a, ("W", 0, 0x12345670))
    yield from t.readback(0x70004, NEW)


def idle_reads(t, reset):
    t.put(0x40000, ROW)
    t.put(0x50000, OTHER)
    t.put(0x74000, LINE)
    a = t.driver.packet("V256", "V256", addr=(0x40000, 0x50000, 0))
    older = t.load(0x74000, "V256", reg=1)
    yield from t.start()
    if reset:
        yield from t.issue(older)
        yield from t.gap(1)
    yield from t.issue(a)
    yield from t.reach(a, 5)
    yield from t.tick(step=0, grants={0: 0 if not reset else 8}, want=reqs(4) | dict(idle_o=0))
    tag = 8 if reset else 0
    observed = {0: (tag, ROW, (1 << 256) - 1)}
    if reset:
        yield from t.reset_at(grants={4: 9}, returns=observed,
                              want=commit(4, 9) | load_writebacks(older, ("V256", 0, LINE)))
        b = t.load(0x74000, "V256", reg=2)
        yield from t.tick(b, step=1, returns={4: (9, OTHER, (1 << 256) - 1)}, want=quiet(idle=1))
        yield from t.wb(b, ("V256", 0, LINE))
    else:
        yield from t.tick(step=1, grants={4: 1}, returns=observed, want=reqs() | dict(idle_o=0))
        yield from t.tick(step=1, returns={4: (1, OTHER, (1 << 256) - 1)}, want=dict(idle_o=0))
        yield from t.tick(step=1, want=load_writebacks(a, ("V256", 0, ROW), ("V256", 1, OTHER)) | dict(idle_o=1))
    yield from t.finish()


def idle_subword(t):
    t.put(0x70004, OLD << 32)
    a = t.store(0x70005, 0xab, "S8")
    yield from t.start()
    yield from t.issue(a)
    yield from t.reach(a, 7)
    for _ in range(34):
        yield from t.tick(step=0, want=reqs() | dict(idle_o=0, st_pend_o=32))
    yield from t.reach(a, 10)
    yield from t.write(11, 2, 0, 2, 0x1234ab78 << 32, want=dict(idle_o=0))
    yield from t.tick(step=1, grants={11: 2}, want=reqs() | dict(idle_o=0))
    yield from t.tick(step=1, want=quiet(idle=1))
    yield from t.readback(0x70004, 0x1234ab78)


def two_quiesces(t):
    t.put(0x70004, ROW)
    yield from t.start()
    a = t.load(0x70004)
    yield from t.issue(a)
    yield from t.reach(a, 5)
    yield from t.tick(step=0, grants={}, quiesce=1, want=reqs(9) | dict(idle_o=0))
    yield from t.tick(step=0, grants={9: 0}, quiesce=1, want=reqs() | commit(9, 0) | dict(idle_o=0))
    yield from t.tick(step=0, returns={9: (0, ROW, MASK128)}, quiesce=1, want=dict(idle_o=0))
    yield from t.tick(step=0, quiesce=1, want=dict(idle_o=1))
    for _ in range(4):
        yield from t.reset_at(quiesce=1)
    b = t.load(0x70004)
    yield from t.issue(b, want=quiet(idle=1))
    yield from t.reach(b, 4)
    yield from t.tick(step=0, quiesce=1, want=reqs(9) | request(9, 0, 0))
    yield from t.tick(step=0, grants={9: 0}, quiesce=1, want=reqs() | commits() | dict(idle_o=0))
    yield from t.tick(step=0, quiesce=1, want=reqs() | dict(idle_o=1))
    for _ in range(4):
        yield from t.reset_at(quiesce=1)
    c = t.load(0x70004, reg=7)
    yield from t.issue(c, want=quiet(idle=1))
    yield from t.reach(c, 4)
    yield from t.tick(step=1, want=reqs(9) | request(9, 0, 0))
    yield from t.wb(c, ("W", 0, 0x12345671))
    yield from t.finish()


CASES = (
    ("LSU_DIR_1_SPLIT_PORTS", split_ports),
    ("LSU_DIR_1_ALIAS_RETRY", alias_retry),
    ("LSU_DIR_1_RESET_REMAP", remap),
    ("LSU_UNAVAIL_1_VALID_PEER", unavailable_peer),
    ("LSU_UNAVAIL_2_VALID_INVALID_STREAM", unavailable_stream),
    ("LSU_UNAVAIL_3_NEW_MAPPING", remap, True),
    ("LSU_UNAVAIL_3_E2_PENDING", unavailable_pending),
    ("LSU_EVT_2_CONSECUTIVE_MASKS", events, "consecutive"),
    ("LSU_EVT_1_NEW_HOLD_AFTER_EXIT", events, "hold"),
    ("LSU_EVT_2_HARD_RESET_AT_EXIT", events, "reset"),
    ("LSU_EVT_2_POST_DEPARTURE_CANCEL", events, "quiesce"),
    ("LSU_EVT_2_VALID_GATING", events, "gating"),
    ("LSU_ST_PEND_1_HOLD_DURING_READ", pending_read),
    ("LSU_ST_PEND_2_CLEAR_AND_SHIFT", pending_shift),
    ("LSU_ST_PEND_1_MULTI_STAGE_RESET", pending_reset),
    ("PIPE_STEP_3_DRAIN_AND_REFILL", fill_and_refill),
    ("PIPE_ISS_2_RELEASE_ON_FINAL_GRANT", issue_release),
    ("PIPE_SEQ_1_TAGS_WITH_GAPS", seq_gaps),
    ("PIPE_CTL_1_HOLD_POISON_RELEASE", ctl_poison, False),
    ("PIPE_CTL_1_RESET_EDGE_POISON", ctl_poison, True),
    ("PIPE_EMPTY_1_DRAIN_48", drain_48),
    ("PIPE_WB_1_ADJACENT_DEST_REUSE", coupled_register, "reuse"),
    ("PIPE_WB_1_RESET_SUPERSEDES_WRITE", coupled_register, "reset"),
    ("PIPE_RBW_2_HELD_PRODUCER", coupled_register, "rbw"),
    ("PIPE_YOUNGEST_1_HOLD_AND_RELEASE", coupled_register, "youngest"),
    ("PIPE_OPND_HOLD_1_HANDOFF", operand_handoff),
    ("PIPE_ONCE_3_LONG_AFTER_COMPLETION", once_long),
    ("PIPE_IDLE_1_RVALID_SIMULTANEOUS", idle_reads, False),
    ("PIPE_IDLE_2_PENDING_AFTER_READ", idle_subword),
    ("PIPE_RST_1_STAGGERED_OLD_RETURNS", idle_reads, True),
    ("PIPE_QUIESCE_3_TWO_EPISODES", two_quiesces),
)


def mixed_96(t):
    """Known independent rows, with a ledger that orders the actual peer accesses."""
    rng = random.Random(0x58d1)
    t.driver.nbr = 5
    packets, writes, writebacks, events = [], {}, {}, {}
    addresses, committed, obligations = {}, set(), {}
    for i in range(96):
        kinds = ("W", "V128", "W") if i % 4 == 0 else (
            rng.choice(("NONE", "W", "V128", "V256")),
            rng.choice(("NONE", "V128", "V256")),
            rng.choice(("NONE", "W", "W", "V128", "V256", "Q")),
        )
        windows = (0, 1, 2, 3, 4, 5, 6, 7, 8)
        base = rng.choice(windows)
        addr = tuple(((base if i % 4 == 0 else rng.choice(windows)) << 16) +
                     32 * (3 * i + c) + 16 * rng.randrange(2) for c in range(3))
        data = (0x80000000 + i)
        payload = ROW ^ (data << 128) ^ data
        p = t.driver.packet(*kinds, addr=addr, st_i=data, vs_i=payload, vq_i=payload & MASK128)
        packets.append(p)
        expected = []
        oor, unavailable = False, False
        for c, kind in enumerate(kinds):
            a = addr[c]
            window = a >> 16
            d = (window & 3)
            valid = window < 8 and (d == 3 or t.driver.nbr & (1 << d))
            line = ROW ^ (i << 64) ^ (c << 120)
            if window < 8:
                t.put(a, line)
            if kind == "NONE":
                continue
            oor |= window < 4
            unavailable |= not valid
            high = bool(a & 16)
            if c < 2:
                value = line if kind == "V256" else (line >> (128 * high)) & MASK128
                if kind == "W":
                    value &= 0xffffffff
                expected.append((kind, c, value if valid else 0))
            else:
                if kind == "W":
                    mask = 0x10 if high else 1
                    line_after = set_word(line, 4 * high, data)
                elif kind == "V256":
                    mask, line_after = 255, payload
                else:
                    mask = 0xf0 if high else 0x0f
                    shift = 128 * high
                    line_after = (line & ~(MASK128 << shift)) | ((payload & MASK128) << shift)
                if valid:
                    writes[(i, c)] = a, line_after
            if valid:
                port = 3 * d + c
                row = (a & 0xffff) >> 4
                if kind == "V256":
                    row &= ~1
                assert (port, row) not in addresses
                addresses[port, row] = i, c
                obligations[i, c] = (c == 2, kind == "V256", mask if c == 2 else None)
        writebacks[id(p)] = load_writebacks(p, *expected)
        events[id(p)] = dict(evt_oor_o=int(oor), evt_unavail_o=int(unavailable))

    def witness(cycles):
        issues, accepted = [], set()
        bubble = stalled = False
        for previous, cycle in zip(cycles, cycles[1:stream_end]):
            inputs, outputs = cycle["in"], cycle["out"]
            if inputs["pipe_i"]["iss"]:
                issues.append(inputs["ctl_i"])
            bubble |= inputs["pipe_i"]["step"] and not inputs["pipe_i"]["iss"]
            stalled |= bool(outputs["stall_o"])
            for port, rsp in enumerate(inputs["dm_rsp_i"]):
                req = previous["out"]["dm_req_o"][port]
                commit = outputs["dm_req_o"][port]
                if rsp["gnt"] and commit["commit"]:
                    key = addresses.get((port, req["addr"]))
                    if (not req["req"] or key not in obligations or key in accepted or
                            not rsp["gtag"] == req["tag"] == commit["ctag"]):
                        return False
                    accepted.add(key)
        return issues == [p.ctl for p in packets] and accepted == obligations.keys() and bubble and stalled

    t.witnesses.append(witness)
    yield from t.start()
    budget = {}

    def grant(port, req):
        key = port, req["tag"]
        if key not in budget:
            budget[key] = rng.randrange(8)
        if budget[key]:
            budget[key] -= 1
            return False
        del budget[key]
        return True

    cursor, prior, hold, bubbles = 0, (), rng.randrange(4), rng.randrange(2)
    event = NO_EVENT
    for _ in range(4800):
        if cursor == len(packets) and not any(t.driver.stages):
            break
        p = packets[cursor] if cursor < len(packets) and not bubbles else None
        at_e1 = t.driver.stages[1]
        at_e7 = t.driver.stages[7]
        want = writebacks[id(at_e7)] if at_e7 is not None else NO_WB | NO_RAW
        out = yield from t.tick(p, grant=grant, advance=hold == 0, want=want | event)
        inputs = t.driver.inputs
        active = []
        for port, req in enumerate(out["dm_req_o"]):
            if req["req"]:
                key = addresses.get((port, req["addr"]))
                assert key in obligations, (port, req["addr"])
                i, c = key
                we, wide, mask = obligations[key]
                assert req["tag"] == ((i & 15) << 2) + c and req["we"] == we and req["wide"] == wide
                assert mask is None or req["wmask"] == mask
                active.append((port, req, key))
        for port, req, key in prior:
            rsp, sent = inputs["dm_rsp_i"][port], out["dm_req_o"][port]
            if rsp["gnt"] and sent["commit"]:
                assert rsp["gtag"] == sent["ctag"] == req["tag"] and key not in committed
                committed.add(key)
        prior = active
        event = NO_EVENT
        if inputs["pipe_i"]["step"]:
            if at_e1 is not None:
                event = events[id(at_e1)]
            cursor += inputs["pipe_i"]["iss"]
            bubbles = max(0, bubbles - 1) if bubbles else int(rng.random() < 0.22)
            hold = rng.randrange(4)
        elif hold:
            hold -= 1
    else:
        raise AssertionError("the 96-packet stream did not drain")
    assert committed == obligations.keys()
    stream_end = len(t.checks)
    for address, line in writes.values():
        yield from t.readback(address, line, "V256")
    yield from t.finish()
