"""Pipeline, peer reset and quiesce scenarios."""

import random

from ct_lsu_part1_common import (
    LINE, LOCAL, NEW, NO_EVENT, NO_RAW, NO_WB, OLD, commit, commits, load_packet, load_writebacks, quiet,
    rdata, read_result, reqs, request, scalar, store_packet,
)
from ct_lsu_part1_data import observe_word, write_shape
from ct_lsu_part1_protocol import adjacent_retry, first_local_load, retry


def store_lifetime(t, op, held=0, deny=False):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, OLD)
    value = 0xABCD if op in ("S8", "S16") else NEW
    stage = {"W": 5, "CV6": 7, "S8": 11, "S16": 11}[op]
    written = {"S8": 0x123456CD, "S16": 0x1234ABCD}.get(op, value)
    p = store_packet(d, op, LOCAL, value)
    yield from t.issue(p, want=quiet(idle=1))
    yield from t.tick(step=1, want=reqs() | dict(st_pend_o=0, idle_o=0))
    for e in range(2, stage):
        assert d.stages[e] is p
        want = dict(st_pend_o=1 << (e - 2), idle_o=0) | NO_WB
        if e == stage - 1:
            shape, words = write_shape(11, 2, LOCAL, op, written)
            yield from t.tick(step=1, want=want | shape, words=words)
        elif op in ("S8", "S16") and e == 4:
            yield from t.tick(step=1, want=want | reqs(9) | request(9, 0, 0))
        elif op in ("S8", "S16") and e == 5:
            yield from t.tick(step=1, grants={9: 0}, want=want | reqs() | commit(9, 0))
        else:
            yield from t.tick(step=1, want=want | reqs())
    if deny:
        yield from t.tick(advance=False, grant=0, grants={},
                          want=shape | commit(11, 2) | dict(st_pend_o=1 << (stage - 2), stall_o=8),
                          words=words)
    yield from t.tick(advance=not held, step=int(not held), grants={11: 2},
                      want=reqs() | commit(11, 2) | dict(st_pend_o=1 << (stage - 2), idle_o=0, stall_o=0))
    for _ in range(max(0, held - 1)):
        yield from t.tick(advance=False, grants={}, want=quiet(idle=1))
    yield from t.tick(step=1, want=quiet(idle=1))
    yield from t.drain()
    yield from observe_word(t, LOCAL, written & 0xffffffff)


def operand_request(t, op):
    d = t.driver
    yield from t.start()
    address = LOCAL + 20
    a = store_packet(d, op, address, NEW if op == "W" else LINE >> 128)
    b = store_packet(d, op, LOCAL + 64, OLD if op == "W" else LINE & ((1 << 128) - 1))
    if op == "W":
        yield from t.issue(a)
        yield from t.bubbles(2)
        yield from t.issue(b)
        shape, words = write_shape(11, 2, address, op, NEW)
        for _ in range(3):
            yield from t.tick(advance=False, grant=0, grants={}, want=shape, words=words,
                              inputs={("st_i",): OLD})
        yield from t.tick(step=1, grant=0, grants={}, want=shape, words=words, inputs={("st_i",): OLD})
    else:
        yield from t.issue(a)
        yield from t.bubbles(2)
        yield from t.issue(b)
        shape, words = write_shape(11, 2, address, op, LINE >> 128)
        yield from t.tick(step=1, want=shape, words=words)
        for _ in range(4):
            yield from t.tick(step=0, grant=0, grants={}, want=shape | commit(11, 2) | dict(stall_o=8),
                              words=words, inputs={("vq_i",): LINE & ((1 << 128) - 1)})
    yield from t.tick(step=1, grants={11: 2}, want=reqs() | commit(11, 2))
    yield from observe_word(t, address, NEW if op == "W" else 0x57565554)


def events(t):
    d = t.driver
    yield from t.start()
    p = load_packet(d, "U8", 0, 0x30000, reg=3)
    d.memory.set_line(0x30000, LINE)
    yield from t.issue(p, want=NO_EVENT)
    for _ in range(4):
        yield from t.tick(advance=False, want=NO_EVENT | reqs())
    yield from t.tick(step=1, want=NO_EVENT)
    yield from t.tick(step=1, want=dict(evt_oor_o=1, evt_unavail_o=0))
    yield from t.tick(step=1, want=NO_EVENT)
    yield from t.reach(p, 7)
    yield from t.tick(step=1, want=read_result(p, "U8", 0, 0x40) | NO_EVENT)
    yield from t.drain()


def multi_report(t):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, LINE)
    packet = d.packet(lda="U8", ldb="V128", addr=(0x30004, 0x80010, 0),
                      sdst=dict(cls=0, idx=3), vdst_b=dict(file=0, idx=5, mask=2))
    pre_access = reqs() | commits() | NO_WB | dict(stall_o=0)
    yield from t.issue(packet, want=pre_access | NO_EVENT)
    yield from t.tick(step=1, want=pre_access | NO_EVENT)
    yield from t.tick(step=1, want=pre_access | dict(evt_oor_o=1, evt_unavail_o=1))
    yield from t.tick(step=1, want=pre_access | NO_EVENT)
    yield from t.tick(step=1, want=pre_access | NO_EVENT | request(9, 0, 0))
    yield from t.tick(step=1, grants={9: 0}, want=pre_access | NO_EVENT | commit(9, 0))
    yield from t.tick(step=1, returns=rdata(9, 0, LINE, 0, 0), want=pre_access | NO_EVENT)
    yield from t.tick(step=1, want=reqs() | commits() | NO_EVENT |
                      load_writebacks(packet, ("U8", 0, 0x44), ("V128", 1, 0)))
    yield from t.drain()


def trailing_empty(t, store=False, long=False):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, LINE)
    p = store_packet(d, "W", LOCAL, NEW) if store else load_packet(d, "W", 0, LOCAL)
    yield from t.issue(p)
    for stage in range(1, 13 if long else 9):
        expected = quiet(idle=1) if stage >= 8 else NO_EVENT | NO_WB
        if stage == 4:
            expected = reqs(11 if store else 9)
        elif stage == 5:
            expected = reqs() | commit(11 if store else 9, 2 if store else 0)
        elif stage == 7 and not store:
            expected = scalar(3, 0x43424140)
        yield from t.tick(step=1, issue=False, want=expected)
    yield from t.drain()


def read_hold(t, stage):
    yield from t.start()
    p = yield from first_local_load(t, op="V256", reg=4)
    yield from t.tick(step=1, want=reqs(9) | request(9, 0, 0, wide=1))
    if stage == 5:
        yield from t.tick(advance=False, grants={9: 0}, want=reqs() | NO_WB | commit(9, 0))
        yield from t.tick(advance=False, returns=rdata(9, 0, LINE, 0, 1), want=NO_WB | NO_RAW)
        yield from t.tick(advance=False, returns={}, want=NO_WB | NO_RAW | dict(idle_o=1))
        yield from t.tick(step=1, want=NO_WB | NO_RAW)
    else:
        yield from t.tick(step=1, grants={9: 0}, want=NO_WB | commit(9, 0))
    result = read_result(p, "V256", 0, LINE)
    if stage == 6:
        yield from t.tick(advance=False, returns=rdata(9, 0, LINE, 0, 1), want=NO_WB | NO_RAW)
        for _ in range(2):
            yield from t.tick(advance=False, returns={}, want=NO_WB | NO_RAW)
        yield from t.tick(step=1, want=NO_WB | NO_RAW)
    else:
        yield from t.tick(step=1, want=NO_WB | NO_RAW)
    if stage == 7:
        for _ in range(3):
            yield from t.tick(advance=False, returns={}, want=result)
    yield from t.tick(step=1, want=result)
    yield from t.tick(step=1, want=NO_WB | NO_RAW)
    yield from t.drain()


def adjacent_return(t):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, LINE)
    d.memory.set_line(0x74014, NEW << 160)
    a = load_packet(d, "W", 0, LOCAL, reg=3)
    b = load_packet(d, "W", 0, 0x74014, reg=4)
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.bubbles(2)
    yield from t.tick(step=1, want=reqs(9) | request(9, 0, 0))
    yield from t.tick(step=1, grants={9: 0}, want=reqs(9) | request(9, 4, 0x401) | commit(9, 0))
    yield from t.tick(advance=False, grants={9: 4}, returns=rdata(9, 0, LINE, 0, 0),
                      want=reqs() | commit(9, 4) | NO_WB)
    yield from t.tick(step=1, returns=rdata(9, 4, NEW << 160, 0x401, 0), want=NO_WB)
    yield from t.tick(step=1, want=scalar(3, 0x43424140))
    yield from t.tick(step=1, want=scalar(4, NEW))
    yield from t.drain()


def quiesce(t, mode, *, store=False, hard_cycles=4, restart=False):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, LINE)
    p = store_packet(d, "W", LOCAL, NEW) if store else load_packet(d, "W", 0, LOCAL)
    port, tag = (11, 2) if store else (9, 0)
    shape, words = write_shape(port, tag, LOCAL, "W", NEW) if store else (reqs(port) | request(port, tag, 0), ())
    if mode != "EMPTY":
        yield from t.issue(p)
        yield from t.bubbles(2 if mode == "EARLY" else 3)
    if mode in ("RETRY", "WAIT", "LONG"):
        yield from t.tick(step=1, want=shape | commits(), words=words)
    if mode == "WAIT":
        yield from t.tick(step=1, grants={port: tag}, want=commit(port, tag) | reqs() | dict(idle_o=0))
        yield from t.tick(quiesce=1, step=0, returns=rdata(port, tag, LINE, 0, 0), want=reqs() | dict(idle_o=0))
    elif mode in ("RETRY", "LONG"):
        if mode == "LONG":
            for _ in range(40):
                yield from t.tick(step=0, grant=0, grants={}, want=shape | commit(port, tag) | dict(idle_o=0))
        yield from t.tick(quiesce=1, step=0, grant=0, grants={}, want=shape | commit(port, tag) | dict(idle_o=0),
                          words=words)
        yield from t.tick(quiesce=1, step=0, grants={port: tag}, want=reqs() | commit(port, tag) | dict(idle_o=0))
        if not store:
            yield from t.tick(quiesce=1, step=0, returns=rdata(port, tag, LINE, 0, 0),
                              want=reqs() | commits() | dict(idle_o=0))
    elif mode == "APP":
        yield from t.tick(quiesce=1, step=0, grants={}, want=shape | commits() | dict(idle_o=0), words=words)
        yield from t.tick(quiesce=1, step=0, grants={port: tag}, returns={},
                          want=reqs() | commits() | dict(idle_o=0))
    elif mode in ("INHIBIT", "EARLY"):
        yield from t.tick(quiesce=1, step=0, long_wait=int(mode == "INHIBIT"), want=reqs() | dict(idle_o=0))
    else:
        yield from t.tick(quiesce=1, step=0, want=quiet(idle=1))
    yield from t.tick(quiesce=1, step=0, long_wait=0, grants={}, returns={}, want=reqs() | commits() | dict(idle_o=1))
    for _ in range(hard_cycles):
        yield from t.start(quiesce=1, want=reqs() | commits() | dict(idle_o=1))
    yield from t.tick(quiesce=0, step=1, want=quiet(idle=1))
    if restart or store:
        address = LOCAL if store else LOCAL + 0x20
        if not store:
            d.memory.set_line(address, NEW)
        yield from observe_word(t, address, NEW if not store or mode == "RETRY" else 0x43424140)


def reset_access(t, mode, peer=False):
    d = t.driver
    yield from t.start()
    store = mode == "STORE"
    address = 0x44004
    d.memory.set_line(address, OLD << 32)
    port, tag = (2, 2) if store else (0, 0)
    p = store_packet(d, "W", address, NEW) if store else load_packet(d, "W", 0, address)
    shape, words = write_shape(port, tag, address, "W", NEW) if store else (
        reqs(port) | request(port, tag, 0x400), ())
    yield from t.issue(p)
    if mode == "STALLED":
        b = load_packet(d, "W", 0, LOCAL)
        yield from t.issue(b)
        yield from t.bubbles(2)
    else:
        yield from t.bubbles(3)
    yield from t.tick(step=1, want=shape, words=words)
    if mode == "RETURN":
        yield from t.tick(step=1, grants={port: tag}, want=reqs() | commit(port, tag))
        yield from t.start(peer_reset=peer, returns=rdata(port, tag, OLD << 32, 0x400, 0), want=NO_WB)
        yield from t.tick(step=1, returns={}, grants={}, want=quiet(idle=1))
    elif mode in ("REQ", "STALLED"):
        yield from t.start(grant=0, peer_reset=peer, grants={},
                           want=shape | commit(port, tag) | dict(stall_o=1))
        yield from t.tick(step=1, grants={} if peer else {port: tag}, returns={}, want=quiet(idle=1))
    else:
        yield from t.start(peer_reset=peer, grants={port: tag}, want=reqs() | commit(port, tag), words=())
        returns = rdata(port, tag, OLD << 32, 0x400, 0) if not store and not peer else {}
        yield from t.tick(step=1, grants={}, returns=returns, want=quiet(idle=1))
    if mode == "LOAD" and peer:
        address += 4
        d.memory.set_line(address, NEW << 64)
        value = NEW
    else:
        value = NEW if store and not peer else OLD
    fresh = load_packet(d, "W", 0, address, reg=17)
    yield from t.issue(fresh, want=quiet(idle=1))
    for _ in range(3):
        yield from t.tick(step=1, want=reqs() | NO_WB)
    yield from t.tick(step=1, want=reqs(0) | request(0, 0, 0x400) | NO_WB)
    yield from t.tick(step=1, grants={0: 0}, want=reqs() | NO_WB | commit(0, 0))
    yield from t.tick(step=1, want=NO_WB)
    yield from t.tick(step=1, want=scalar(17, value))
    yield from t.drain()


def stream(t, count, *, hold=0, gaps=0, reset=False, regs=None):
    d = t.driver
    yield from t.start()
    packets = []
    memory = []
    for i in range(count):
        addr = (0x40000 if i % 2 == 0 else LOCAL) + i * 32
        word = 0x90000000 + i
        memory.append(word)
        d.memory.set_line(addr, word)
        p = load_packet(d, "W", 0, addr, reg=regs[i] if regs else (i + 1) % 32)
        packets.append(p)
    timeline = []
    for p in packets:
        if timeline:
            timeline.extend([None] * gaps)
        timeline.append(p)
    indices = {id(p): i for i, p in enumerate(packets)}

    def output(c, delay, field):
        at = c - delay
        entry = timeline[at] if 0 <= at < len(timeline) else None
        if entry is None:
            return {"req": reqs(), "commit": commits(), "wb": NO_WB}[field]
        i = indices[id(entry)]
        port = 0 if i % 2 == 0 else 9
        tag = (i & 15) * 4
        return {"req": reqs(port) | request(port, tag, 2 * i), "commit": commits(port) | commit(port, tag),
                "wb": scalar(regs[i] if regs else (i + 1) % 32, memory[i])}[field]

    for c in range(len(timeline) + 12):
        p = timeline[c] if c < len(timeline) else None
        want = output(c, 4, "req") | output(c, 5, "commit") | output(c, 7, "wb") | NO_EVENT
        if c == 11 and reset:
            prior = indices[id(timeline[c - 6])]
            port = 0 if prior % 2 == 0 else 9
            yield from t.start(want=want, returns=rdata(port, prior * 4, memory[prior], 2 * prior, 0),
                               alter=lambda x: x.update(long_wait_i=0), inputs={("long_wait_i",): 0})
            yield from t.start(want=quiet(idle=1))
            yield from t.tick(step=1, want=quiet(idle=1))
            d.memory.set_line(LOCAL + 0x600, NEW)
            yield from observe_word(t, LOCAL + 0x600, NEW, first_after_reset=True)
            return
        if c == 11 and hold:
            prior = indices[id(timeline[c - 6])]
            port = 0 if prior % 2 == 0 else 9
            yield from t.tick(advance=False, want=want,
                              returns=rdata(port, prior * 4, memory[prior], 2 * prior, 0))
            # At this edge the E5 access completes and the E4 request did not commit.
            steady = output(c, 7, "wb") | reqs() | commits() | dict(stall_o=0)
            for _ in range(hold - 1):
                yield from t.tick(advance=False, want=steady)
            yield from t.tick(step=1, want=steady)
            # Its E5 retry adds a cycle before the stream advances again.
            pending = indices[id(timeline[c - 4])]
            port = 0 if pending % 2 == 0 else 9
            yield from t.tick(step=0, want=(output(c + 1, 7, "wb") | reqs(port) |
                                             request(port, pending * 4, pending * 2) | commits()))
            continue
        if gaps and p is None and c < len(timeline):
            poison = d.packet(st="W").ctl
            yield from t.tick(step=1, issue=False, want=want,
                              alter=lambda x, ctl=poison: x.update(ctl_i=ctl), inputs={("ctl_i",): poison})
        else:
            yield from t.tick(p, step=1, issue=p is not None, want=want)


def subword_rbw(t):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, 0x123456AB)
    d.memory.set_line(LOCAL + 32, 0x87654321)
    load = load_packet(d, "W", 0, LOCAL)
    store = store_packet(d, "S8", LOCAL + 33, OLD)
    yield from t.issue(load)
    yield from t.issue(store)
    yield from t.reach(load, 7)
    y = yield from t.tick(step=1, want=scalar(3, 0x123456AB))
    store.data["sb_i"] = y["swr_o"]["data"]
    yield from t.tick(step=1, inputs={("sb_i",): 0x123456AB}, want=NO_WB)
    yield from t.reach(store, 10)
    shape, words = write_shape(11, 6, LOCAL + 33, "S8", 0x8765AB21)
    yield from t.tick(step=1, want=shape, words=words)
    yield from t.tick(step=1, grants={11: 6}, want=commit(11, 6))
    yield from observe_word(t, LOCAL + 32, 0x8765AB21)


def wb_consumer(t, holds):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, 0xA1B2C3D4)
    d.memory.set_line(LOCAL + 32, NEW)
    a = load_packet(d, "W", 0, LOCAL)
    b = load_packet(d, "W", 0, LOCAL + 32, reg=4)
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.reach(a, 7)
    registers = {3: OLD}
    for step in [0] * holds + [1]:
        assert registers[3] == OLD
        y = yield from t.tick(advance=bool(step), step=step, want=scalar(3, 0xA1B2C3D4))
        if d.inputs["pipe_i"]["step"] and y["swr_o"]["we"]:
            registers[y["swr_o"]["dst"]["idx"]] = y["swr_o"]["data"]
    assert registers[3] == 0xA1B2C3D4
    yield from t.tick(step=1, want=scalar(4, NEW))
    p = store_packet(d, "W", LOCAL + 64, registers[3])
    yield from t.issue(p)
    yield from t.reach(p, 4)
    shape, words = write_shape(11, 10, LOCAL + 64, "W", 0xA1B2C3D4)
    yield from t.tick(step=1, want=shape, words=words)
    yield from t.tick(step=1, grants={11: 10}, want=commit(11, 10))
    yield from observe_word(t, LOCAL + 64, 0xA1B2C3D4)


def register_conflict(t, writers):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, 0x11111111)
    a = load_packet(d, "W", 0, LOCAL)
    yield from t.issue(a)
    for _ in range(6):
        yield from t.issue(d.packet())
    y = yield from t.tick(step=1, want=scalar(3, 0x11111111))
    # External ALU and move-unit writes are at E1 and E2 in this cycle.
    candidates = [(y["swr_o"]["stg"], y["swr_o"]["data"]), (1, 0x22222222)]
    if writers == 3:
        candidates.append((2, 0x33333333))
    selected = min(candidates)[1]
    store = store_packet(d, "W", LOCAL + 32, selected)
    yield from t.issue(store)
    yield from t.tick(step=1, inputs={("st_i",): 0x22222222})
    yield from t.reach(store, 4)
    shape, words = write_shape(11, 30, LOCAL + 32, "W", 0x22222222)
    yield from t.tick(step=1, want=shape, words=words)
    yield from t.tick(step=1, grants={11: 30}, want=commit(11, 30))
    yield from observe_word(t, LOCAL + 32, 0x22222222)


def rbw_same(t):
    d = t.driver
    yield from t.start()
    register = OLD
    p = store_packet(d, "W", LOCAL, register)
    yield from t.issue(p)
    # The simultaneous E1 ALU write takes effect at the ending edge.
    yield from t.tick(step=1, inputs={("st_i",): OLD})
    register = 0xA1B2C3D4
    b = store_packet(d, "W", LOCAL + 32, register)
    yield from t.issue(b)
    yield from t.reach(p, 4)
    shape, words = write_shape(11, 2, LOCAL, "W", OLD)
    yield from t.tick(step=1, want=shape, words=words)
    yield from t.tick(step=1, grants={11: 2}, want=commit(11, 2))
    yield from observe_word(t, LOCAL, OLD)
    yield from observe_word(t, LOCAL + 32, 0xA1B2C3D4)


def operand_hold(t, name, cycles):
    d = t.driver
    yield from t.start()
    stage, signal = {"E1_ADDR": (1, "addr_i"), "E1_ST": (1, "st_i"), "E1_VS": (1, "vs_i"),
                     "E2_VQ": (2, "vq_i"), "E7_SB": (7, "sb_i")}[name]
    op = {"addr_i": "W", "st_i": "W", "vs_i": "V256", "vq_i": "Q", "sb_i": "S8"}[signal]
    a = store_packet(d, op, LOCAL, OLD)
    b = store_packet(d, op, LOCAL + 32, NEW)
    d.memory.set_line(LOCAL, LINE)
    d.memory.set_line(LOCAL + 32, LINE)
    yield from t.issue(a)
    if stage > 1:
        yield from t.issue(b)
    yield from t.reach(a, stage)
    path = ("addr_i", 2) if signal == "addr_i" else (signal,)
    expect = LOCAL if signal == "addr_i" else OLD
    for _ in range(cycles):
        yield from t.tick(advance=False, inputs={path: expect})
    if stage == 1:
        yield from t.issue(b, inputs={path: expect})
    else:
        yield from t.tick(step=1, inputs={path: expect})
    yield from t.reach(b, stage)
    yield from t.tick(step=1, inputs={path: LOCAL + 32 if signal == "addr_i" else NEW})
    yield from t.drain()
    a_value = 0x43424178 if op == "S8" else OLD
    b_value = 0x434241F0 if op == "S8" else NEW
    yield from observe_word(t, LOCAL, a_value)
    yield from observe_word(t, LOCAL + 32, b_value)


def poison_d(t, mode):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, LINE)
    load = load_packet(d, "W", 0, LOCAL)
    poison = store_packet(d, "W", 0x80004, NEW)
    if mode in ("HOLD", "DRAIN"):
        yield from t.issue(load)
    for i in range(12 if mode == "WAIT" else 6):
        pattern = poison.ctl if mode in ("WAIT", "EMPTY") or i % 2 == 0 else [
            dict(op=15, st=1, sdst=dict(cls=15, idx=31), vdst=dict(file=3, idx=15, mask=15))
            for _ in range(3)
        ]
        advance = mode in ("EMPTY", "DRAIN")
        expect = (reqs(9) | request(9, 0, 0) if mode == "DRAIN" and i == 3
                  else reqs() | commit(9, 0) if mode == "DRAIN" and i == 4
                  else reqs() | commits() | NO_WB | NO_EVENT | dict(st_pend_o=0, stall_o=0))
        seq = 15 if i % 2 else 2
        def d_inputs(x, ctl=pattern, number=seq):
            x["ctl_i"] = ctl
            x["pipe_i"]["seq"] = number
        yield from t.tick(poison if mode == "WAIT" else None, advance=advance, step=int(advance),
                          issue=False, want=expect, alter=d_inputs,
                          inputs={("ctl_i",): pattern, ("pipe_i", "seq"): seq})
    if mode in ("HOLD", "DRAIN"):
        yield from t.reach(load, 7)
        yield from t.tick(step=1, want=scalar(3, 0x43424140))
    yield from t.drain()


def two_stores(t):
    d = t.driver
    yield from t.start()
    yield from t.issue(store_packet(d, "W", LOCAL, OLD))
    yield from t.issue(store_packet(d, "W", LOCAL + 32, NEW))
    yield from t.bubbles(2)
    a, w0 = write_shape(11, 2, LOCAL, "W", OLD)
    b, w1 = write_shape(11, 6, LOCAL + 32, "W", NEW)
    yield from t.tick(step=1, want=a, words=w0)
    yield from t.tick(step=1, want=b | commit(11, 2), words=w1, grants={11: 2})
    yield from t.tick(step=1, want=reqs() | commit(11, 6), grants={11: 6})
    yield from observe_word(t, LOCAL, OLD)
    yield from observe_word(t, LOCAL + 32, NEW)


def random_step(t):
    d = t.driver
    choices = random.Random(0x5037)
    yield from t.start()
    schedule = [choices.random() >= 0.25 for _ in range(64)]
    for i, advance in enumerate(schedule):
        p = load_packet(d, "W", 0, LOCAL + 32 * i)
        d.memory.set_line(LOCAL + 32 * i, i + 1)
        yield from t.tick(p, advance=advance)
    yield from t.drain()
    d.memory.set_line(LOCAL + 0x900, NEW)
    yield from observe_word(t, LOCAL + 0x900, NEW)

    def step_pattern(cycles):
        seq = 0
        observed = set()
        for enable, cycle in zip(schedule, cycles[1:65]):
            pipe = cycle["in"]["pipe_i"]
            step = int(enable and not cycle["out"]["stall_o"] and not cycle["in"]["quiesce_i"])
            if pipe["step"] != step or pipe["iss"] != step or step and pipe["seq"] != seq:
                return False
            observed.add(pipe["step"])
            seq = (seq + step) & 15
        return observed == {0, 1}
    t.witnesses.append(step_pattern)


def continuous_stall(t):
    d = t.driver
    yield from t.start()
    yield from first_local_load(t)
    p = store_packet(d, "W", LOCAL + 32, NEW)
    yield from t.tick(step=1, want=reqs(9))
    for _ in range(5):
        yield from t.tick(p, step=0, issue=False, grant=0, grants={},
                          alter=lambda x: x.update(ctl_i=p.ctl), inputs={("ctl_i",): p.ctl},
                          want=reqs(9) | commit(9, 0) | dict(stall_o=8))
    yield from t.issue(p, grants={9: 0}, want=reqs() | commit(9, 0) | dict(stall_o=0))
    yield from t.reach(p, 4)
    shape, words = write_shape(11, 6, LOCAL + 32, "W", NEW)
    yield from t.tick(step=1, want=shape, words=words)
    yield from t.tick(step=1, want=reqs() | commit(11, 6))
    yield from observe_word(t, LOCAL + 32, NEW)


def pipeline_cases():
    yield "LSU_EVT_1_HELD_E1", events, ()
    yield "LSU_EVT_2_MULTI_REPORT", multi_report, ()
    yield "LSU_WB_IDLE_1_STORE", trailing_empty, (), dict(store=True)
    yield "LSU_WB_IDLE_2_EMPTY", trailing_empty, ()
    for stage in (5, 6, 7):
        yield f"LSU_RDATA_1_HOLD_E{stage}", read_hold, (stage,)
    yield "LSU_RDATA_2_ADJACENT", adjacent_return, ()
    for name, op in (("E5", "W"), ("CV6", "CV6"), ("SUBWORD", "S16")):
        yield f"LSU_ST_PEND_1_CLASSES_{name}", store_lifetime, (op,)
        yield f"PIPE_IDLE_1_WRITE_{name}", store_lifetime, (op,)
    yield "LSU_ST_PEND_2_COMPLETION", store_lifetime, ("W",), dict(held=2, deny=True)
    yield "LSU_WB_S_2_STORE_NO_WB", store_lifetime, ("S8",)
    yield "LSU_QUIESCE_1_FIRST", quiesce, ("APP",)
    yield "LSU_QUIESCE_1_RETRY", quiesce, ("RETRY",)
    yield "LSU_QUIESCE_1_WAIT_READ", quiesce, ("WAIT",)
    yield "LSU_FIRST_1_QUIESCE", quiesce, ("INHIBIT",)
    yield "LSU_IDLE_1_FINAL_READ", retry, (0,)
    yield "LSU_IDLE_2_QUIESCE", quiesce, ("EARLY",)
    yield "LSU_IDLE_2_START_REQ", quiesce, ("APP",), dict(store=True)
    yield "LSU_RST_1_REQ_SENT", reset_access, ("REQ",)
    yield "LSU_RST_1_GRANT", reset_access, ("STORE",)
    yield "LSU_RST_1_READ_FLIGHT", reset_access, ("LOAD",)
    yield "LSU_RST_1_REQ_SENT_PEER_RESET", reset_access, ("REQ", True)
    yield "LSU_RST_1_GRANT_PEER_RESET", reset_access, ("STORE", True)
    yield "LSU_RST_1_READ_NO_RETURN", reset_access, ("LOAD", True)
    for peer in (False, True):
        yield "LSU_RST_1_RETURN_ON_RESET_" + ("PEER_RESET" if peer else "PEER_LIVE"), reset_access, ("RETURN", peer)
    yield "PIPE_STEP_1_ONE_HOLD", stream, (11,), dict(hold=1)
    yield "PIPE_STEP_1_MULTI_HOLD", stream, (11,), dict(hold=4)
    yield "PIPE_STEP_2_FULL_RATE", stream, (20,)
    yield "PIPE_STEP_3_ALTERNATE", stream, (4,), dict(gaps=1)
    yield "PIPE_ISS_1_NO_D_PACKET", poison_d, ("EMPTY",)
    yield "PIPE_ISS_2_STALL_D_VALID", adjacent_retry, (LOCAL, 0x74010, True)
    yield "PIPE_SEQ_1_WRAP", stream, (18,)
    yield "PIPE_SEQ_2_BUBBLE", stream, (2,), dict(gaps=3)
    yield "PIPE_SEQ_3_RESET", stream, (11,), dict(reset=True)
    yield "PIPE_CTL_1_POISON_HOLD", poison_d, ("HOLD",)
    yield "PIPE_CTL_1_POISON_DRAIN", poison_d, ("DRAIN",)
    yield "PIPE_EMPTY_1_LONG_DRAIN", trailing_empty, (), dict(long=True)
    yield "PIPE_EMPTY_2_BRACKETED", stream, (2,), dict(gaps=1, regs=(7, 9))
    yield "PIPE_WB_1_ONE_HOLD", wb_consumer, (1,)
    yield "PIPE_WB_1_MULTI_HOLD", wb_consumer, (3,)
    yield "PIPE_RBW_1_SAME_PACKET", rbw_same, ()
    yield "PIPE_RBW_2_ADJACENT_E7", subword_rbw, ()
    yield "PIPE_YOUNGEST_1_TWO", register_conflict, (2,)
    yield "PIPE_YOUNGEST_1_THREE", register_conflict, (3,)
    for stage in ("E1_ADDR", "E1_ST", "E1_VS", "E2_VQ", "E7_SB"):
        yield f"PIPE_OPND_HOLD_1_STAGE_{stage}", operand_hold, (stage, 3)
    yield "PIPE_ONCE_1_HELD_DONE", store_lifetime, ("W",), dict(held=5)
    yield "PIPE_ONCE_2_COMPLETE_AND_STEP", two_stores, ()
    yield "PIPE_ONCE_3_REPEATED_READY", store_lifetime, ("W",), dict(held=6)
    yield "PIPE_NO_SPEC_1_WAIT_IN_D", poison_d, ("WAIT",)
    yield "PIPE_STALL_2_RELEASE", adjacent_retry, (LOCAL, 0x74010)
    yield "PIPE_IDLE_1_READ", retry, (0,), dict(held=4)
    yield "PIPE_IDLE_2_DRAIN", unavailable_drain, ()
    yield "PIPE_RST_1_FULL", stream, (11,), dict(reset=True)
    yield "PIPE_RST_2_STALLED", reset_access, ("STALLED",)
    yield "PIPE_QUIESCE_1_APP", quiesce, ("APP",), dict(store=True)
    yield "PIPE_QUIESCE_1_RETRY", quiesce, ("RETRY",), dict(store=True)
    yield "PIPE_QUIESCE_1_INFLIGHT", quiesce, ("WAIT",)
    yield "PIPE_QUIESCE_2_LONG_DENIAL_BEFORE_START", quiesce, ("LONG",)
    yield "PIPE_QUIESCE_3_RESTART", quiesce, ("APP",), dict(restart=True)
    yield "PIPE_ENV_STEP_1_RANDOM", random_step, ()
    yield "PIPE_ENV_STEP_2_CONTINUOUS_STALL", continuous_stall, ()
    yield "PIPE_ENV_OPND_1_HOLD_ONE", operands_one, ()
    yield "PIPE_ENV_OPND_1_HOLD_MANY", operands_many, ()
    for op in ("CV4", "CV6"):
        yield f"LSU_RST_1_CONVERSION_APPLICATION_{op}", converted_reset, (op,)
    for label, count in (("FOUR", 4), ("SEVEN", 7)):
        yield f"PIPE_ENV_QUIESCE_1_DURATION_{label}", quiesce, ("EMPTY",), dict(hard_cycles=count)


def unavailable_drain(t):
    d = t.driver
    yield from t.start()
    yield from t.issue(store_packet(d, "W", LOCAL, NEW))
    yield from t.issue(load_packet(d, "W", 0, 0x80000, reg=5))
    yield from t.tick(step=1, want=reqs() | NO_EVENT | dict(idle_o=0))
    yield from t.tick(step=1, want=reqs() | dict(evt_oor_o=0, evt_unavail_o=1, idle_o=0))
    shape, words = write_shape(11, 2, LOCAL, "W", NEW)
    yield from t.tick(step=1, want=shape | dict(idle_o=0), words=words)
    yield from t.tick(step=1, want=reqs() | commit(11, 2) | dict(idle_o=0))
    for i in range(8):
        want = quiet(idle=1)
        if i == 2:
            want = want | scalar(5, 0)
        yield from t.tick(step=1, want=want)
    yield from observe_word(t, LOCAL, NEW)


def operands_many(t):
    for name in ("E1_VS", "E2_VQ", "E7_SB"):
        yield from operand_hold(t, name, 4)


def converted_reset(t, op):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, LINE)
    p = store_packet(d, op, LOCAL, 0x01020304)
    pin = "cv4_i" if op == "CV4" else "cv6_i"
    yield from t.issue(p)
    yield from t.reach(p, 4 if op == "CV4" else 6)
    shape, words = write_shape(11, 2, LOCAL, op, 0x01020304)
    yield from t.tick(advance=False, grants={}, want=shape, words=words)
    yield from t.start(grant=0, grants={}, want=shape,
                       alter=lambda x: x.update({pin: 0xAABBCCDD, "long_wait_i": 0}),
                       inputs={(pin,): 0xAABBCCDD, ("long_wait_i",): 0})
    yield from t.tick(step=1, grants={11: 2}, want=quiet(idle=1))
    yield from observe_word(t, LOCAL, 0x43424140)


def operands_one(t):
    d = t.driver
    yield from t.start()
    a = store_packet(d, "W", LOCAL, OLD)
    b = store_packet(d, "W", LOCAL + 32, NEW)

    def poison_vector(x):
        x["vs_i"] = LINE

    yield from t.issue(a)
    yield from t.tick(advance=False, inputs={("st_i",): OLD, ("vs_i",): LINE, ("addr_i", 2): LOCAL},
                      alter=poison_vector)
    yield from t.issue(b, inputs={("st_i",): OLD, ("vs_i",): LINE, ("addr_i", 2): LOCAL},
                       alter=poison_vector)
    yield from t.tick(step=1, inputs={("st_i",): NEW, ("vs_i",): LINE >> 64, ("addr_i", 2): LOCAL + 32},
                      alter=lambda x: x.update(vs_i=LINE >> 64))
    yield from t.drain()
    yield from observe_word(t, LOCAL, OLD)
    yield from observe_word(t, LOCAL + 32, NEW)
