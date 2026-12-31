"""Request and lifetime scenarios with hand-written cycle schedules."""

import random

from ct_lsu_part1_common import (
    LINE, LOCAL, MASK128, NEW, NO_RAW, NO_WB, OLD, commit, commits, load_packet, load_writebacks, rdata,
    read_result, reqs, request, scalar, store_packet, vector,
)
from ct_lsu_part1_data import observe_word, write_shape


def first_local_load(t, *, address=LOCAL, op="W", reg=3):
    d = t.driver
    d.memory.set_line(address, LINE)
    p = load_packet(d, op, 0, address, reg)
    yield from t.issue(p, want=reqs() | dict(idle_o=1))
    yield from t.bubbles(3, want=reqs() | dict(idle_o=0))
    return p


def retry(t, count, *, direction=3, held=0, long_wait=0):
    """An initial request, count denials and then a committed grant."""
    yield from t.start()
    address = 0x40000 + (direction << 16)
    port = direction * 3
    p = yield from first_local_load(t, address=address)
    initial = reqs(port) | request(port, 0, 0)
    yield from t.tick(step=1, want=initial | commits() | dict(idle_o=0), grants={})
    for _ in range(count):
        yield from t.tick(step=0, issue=False, grant=0, long_wait=long_wait, grants={},
                          want=initial | commit(port, 0) | dict(stall_o=1 << direction))
    yield from t.tick(advance=not held, step=int(not held), grants={port: 0},
                      want=reqs() | commit(port, 0) | dict(stall_o=0, idle_o=0))
    for i in range(held):
        yield from t.tick(advance=False, grants={}, returns=rdata(port, 0, LINE, 0, 0) if i == 0 else {},
                          want=reqs() | commits() | dict(stall_o=0, idle_o=int(i > 0)))
    if held:
        yield from t.tick(step=1, want=reqs() | dict(stall_o=0, idle_o=1))
    yield from t.tick(step=1, want=NO_WB | dict(idle_o=int(bool(held))),
                      returns={} if held else rdata(port, 0, LINE, 0, 0))
    yield from t.tick(step=1, want=read_result(p, "W", 0, 0x43424140) | dict(idle_o=1))
    yield from t.drain()


def random_denial(t):
    d = t.driver
    chooser = random.Random(0x1A52)
    yield from t.start()
    for packet_index in range(48):
        seq = packet_index & 15
        tag = seq * 4
        address = LOCAL + packet_index * 32
        d.memory.set_line(address, LINE + packet_index)
        p = load_packet(d, "W", 0, address, reg=packet_index % 32)
        yield from t.issue(p)
        yield from t.bubbles(3)
        shape = reqs(9) | request(9, tag, packet_index * 2)
        yield from t.tick(step=1, want=shape)
        for attempt in range(9):
            granted = chooser.random() < 0.5 or attempt == 8
            yield from t.tick(step=int(granted), grant=int(granted), grants={9: tag} if granted else {},
                              want=(reqs() if granted else shape) | commit(9, tag)
                              | dict(stall_o=0 if granted else 8))
            if granted:
                break
        yield from t.tick(step=1, returns=rdata(9, tag, LINE + packet_index, packet_index * 2, 0))
        yield from t.tick(step=1, want=read_result(p, "W", 0, 0x43424140 + packet_index))
    yield from t.drain()


def initial_matrix(t, *, initial_step, granted, hold_after=False):
    yield from t.start()
    p = yield from first_local_load(t)
    req = reqs(9) | request(9, 0, 0)
    yield from t.tick(advance=initial_step, step=int(initial_step), want=req | commits())
    active = not granted
    after = int(granted if initial_step else not hold_after)
    want = (req if active else reqs()) | (commit(9, 0) if initial_step else commits())
    yield from t.tick(advance=not hold_after, step=after, grant=int(granted),
                      grants={9: 0} if granted else {}, want=want | dict(stall_o=8 if initial_step and active else 0))
    if not granted and initial_step:
        yield from t.tick(step=1, grants={9: 0}, want=reqs() | commit(9, 0) | dict(stall_o=0))
    elif not initial_step:
        if hold_after:
            yield from t.tick(step=1, grants={9: 0} if active else {}, want=reqs() | commits())
        else:
            assert not after or not hold_after
        yield from t.tick(step=0 if granted or hold_after else 1,
                          grants={} if granted or hold_after else {9: 0},
                          want=(req | commits() | dict(stall_o=8) if granted or hold_after
                                else reqs() | commit(9, 0) | dict(stall_o=0)))
        if granted or hold_after:
            yield from t.tick(step=1, grants={9: 0}, want=reqs() | commit(9, 0) | dict(stall_o=0))
    yield from t.tick(step=1, returns=rdata(9, 0, LINE, 0, 0), want=NO_WB)
    yield from t.tick(step=1, want=read_result(p, "W", 0, 0x43424140))
    yield from t.drain()


def void(t, holds, store=False):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, LINE)
    p = store_packet(d, "W", LOCAL, NEW) if store else load_packet(d, "W", 0, LOCAL)
    port, tag = (11, 2) if store else (9, 0)
    shape, words = write_shape(port, tag, LOCAL, "W", NEW) if store else (reqs(port) | request(port, tag, 0), ())
    yield from t.issue(p)
    yield from t.bubbles(3)
    yield from t.tick(advance=False, want=shape | commits(), words=words)
    for i in range(holds):
        yield from t.tick(advance=False, grants={port: tag} if not i else {}, returns={},
                          want=reqs() | commits() | dict(stall_o=0))
        if store:
            assert d.memory.line(3, 0) == LINE, "void store changed the independent memory peer"
    yield from t.tick(step=1, grants={port: tag} if not holds else {}, returns={},
                      want=reqs() | commits() | dict(stall_o=0))
    yield from t.tick(step=0, grants={}, returns={}, want=shape | commits() | dict(stall_o=8), words=words)
    if store:
        assert d.memory.line(3, 0) == LINE, "the word changed before the retry committed"
    yield from t.tick(step=1, grants={port: tag}, want=reqs() | commit(port, tag) | dict(stall_o=0))
    if store:
        yield from observe_word(t, LOCAL, NEW)
    else:
        yield from t.tick(step=1, returns=rdata(9, 0, LINE, 0, 0), want=NO_WB)
        yield from t.tick(step=1, want=scalar(3, 0x43424140))
        yield from t.drain()


def long_wait(t):
    yield from t.start()
    yield from first_local_load(t)
    for _ in range(3):
        yield from t.tick(advance=False, long_wait=1, want=reqs() | commits() | dict(stall_o=0))
    yield from t.tick(step=1, long_wait=0, want=reqs(9) | request(9, 0, 0))
    yield from t.tick(step=1, grants={9: 0}, want=reqs() | commit(9, 0))
    yield from t.tick(step=1, returns=rdata(9, 0, LINE, 0, 0))
    yield from t.tick(step=1, want=scalar(3, 0x43424140))
    yield from t.drain()


def adjacent_retry(t, older=0x50000, younger=LOCAL, ready_d=False):
    """Two adjacent loads and an optional still-unissued store waiting in D."""
    d = t.driver
    yield from t.start()
    ports = (((older >> 16) & 3) * 3, ((younger >> 16) & 3) * 3)
    rows = ((older & 0xffff) >> 4, (younger & 0xffff) >> 4)
    d.memory.set_line(older, LINE)
    d.memory.set_line(younger, LINE ^ (0x11 << (8 * (younger & 31))))
    a, b = load_packet(d, "W", 0, older, reg=3), load_packet(d, "W", 0, younger, reg=4)
    pending = store_packet(d, "W", 0x70044, NEW) if ready_d else None
    yield from t.issue(a)
    yield from t.issue(b)
    yield from t.bubbles(2)
    x, z = ports
    first = reqs(x) | request(x, 0, rows[0])
    second = reqs(z) | request(z, 4, rows[1])
    yield from t.tick(step=1, want=first | commits())
    yield from t.tick(pending, step=0, issue=False, grant=0, grants={},
                      alter=(lambda values: values.update(ctl_i=pending.ctl)) if ready_d else None,
                      inputs={("ctl_i",): pending.ctl} if ready_d else None,
                      want=first | commit(x, 0) | dict(stall_o=1 << (x // 3)))
    yield from t.tick(pending, step=1, issue=ready_d, grants={x: 0},
                      want=second | commit(x, 0) | dict(stall_o=0))
    yield from t.tick(step=1, grants={z: 4}, want=reqs() | commit(z, 4))
    old = (LINE >> (8 * (older & 31))) & 0xffffffff
    new = ((LINE >> (8 * (younger & 31))) & 0xffffffff) ^ 0x11
    yield from t.tick(step=1, want=scalar(3, old))
    yield from t.tick(step=1, want=scalar(4, new))
    if ready_d:
        shape, words = write_shape(11, 10, 0x70044, "W", NEW)
        yield from t.tick(step=1, want=shape, words=words)
        yield from t.tick(step=1, want=reqs() | commit(11, 10), grants={11: 10})
        yield from observe_word(t, 0x70044, NEW)
    else:
        yield from t.drain()


def ordered(t, roles, *, ops=("W", "V128", "W"), addrs=None, bridge=False, void_first=False):
    """One batch with a dependency chain; observe each successor on the grant beat."""
    d = t.driver
    yield from t.start()
    if bridge:
        ops = ("W", "V256", "W")
        addrs = (LOCAL + 4, LOCAL, LOCAL + 20)
    elif addrs is None:
        addrs = tuple(LOCAL + 4 * roles.index(lane) if lane in roles else 0 for lane in range(3))
    d.memory.set_line(addrs[roles[0]], LINE)
    dest = dict(sdst=dict(cls=0, idx=3)) if ops[0] == "W" else dict(
        vdst_a=dict(file=1 if ops[0] == "Q" else 0, idx=3, mask=1))
    p = d.packet(lda=ops[0] if 0 in roles else "NONE", ldb=ops[1] if 1 in roles else "NONE",
                 st=ops[2] if 2 in roles else "NONE", addr=addrs, st_i=NEW, **dest)
    direction = ((addrs[roles[0]] >> 16) & 3)
    base = 3 * direction
    def fields(lane):
        if lane == 2:
            return write_shape(base + lane, lane, addrs[lane], "W", NEW)
        row = (addrs[lane] & 0xffff) >> 4
        wide = int(ops[lane] == "V256")
        return reqs(base + lane) | request(base + lane, lane, row & ~wide, wide=wide), ()
    yield from t.issue(p)
    yield from t.bubbles(3, want=reqs() | commits() | NO_WB)
    first, words = fields(roles[0])
    yield from t.tick(advance=not void_first, step=int(not void_first), grants={},
                      want=first | commits() | NO_WB | dict(stall_o=0), words=words)
    if void_first:
        port = base + roles[0]
        yield from t.tick(step=1, grants={port: roles[0]}, returns={},
                          want=reqs() | commits() | NO_WB | dict(stall_o=0))
        yield from t.tick(step=0, grants={}, returns={},
                          want=first | commits() | NO_WB | dict(stall_o=1 << direction), words=words)
    for i, role in enumerate(roles):
        more = i + 1 < len(roles)
        shape, words = fields(roles[i + 1]) if more else (reqs(), ())
        yield from t.tick(step=int(not more), grants={base + role: role},
                          want=shape | commits() | commit(base + role, role) | NO_WB |
                          dict(stall_o=(1 << direction) if more else 0),
                          words=words)
    yield from t.tick(step=1, want=reqs() | commits() | NO_WB)
    reads = []
    for lane in roles:
        if lane == 2:
            continue
        op = ops[lane]
        if op == "W":
            data = LINE >> (8 * (addrs[lane] & 28)) & 0xffffffff
        elif op == "V256":
            data = LINE
        else:
            data = LINE >> (128 * ((addrs[lane] >> 4) & 1)) & MASK128
        reads.append((op, lane, data))
    yield from t.tick(step=1, want=reqs() | commits() | load_writebacks(p, *reads))
    if 2 in roles:
        yield from observe_word(t, addrs[2], NEW)
    else:
        yield from t.drain()


def bank_pair(t, bank, wide=False):
    if wide:
        address = 0x74000
        yield from ordered(t, (0, 1), ops=("V256", "V128", "W"),
                           addrs=(address, address + 16 * bank, 0))
    else:
        direction, subbank, half = bank // 8, bank // 2 % 4, bank % 2
        address = 0x40000 + (direction << 16) + (subbank << 14) + 16 * half
        yield from ordered(t, (0, 1), ops=("Q", "V128", "W"), addrs=(address, address, 0))


def independent(t, addresses, schedule, *, a_op="W", store=False):
    """Grant independent operations in the specified E5 cycles."""
    d = t.driver
    yield from t.start()
    a, b, s = addresses
    d.memory.set_line(a, LINE)
    b_line = LINE ^ int.from_bytes(bytes([0xB9] * 32), "little")
    d.memory.set_line(b, b_line)
    if store:
        d.memory.set_line(s, LINE)
    dest = dict(sdst=dict(cls=0, idx=3)) if a_op == "W" else dict(vdst_a=dict(file=1, idx=1, mask=1))
    packet = d.packet(lda=a_op, ldb="V128", st="W" if store else "NONE",
                      addr=addresses, st_i=NEW, vdst_b=dict(file=0, idx=5, mask=2), **dest)
    directions = tuple((addr >> 16) & 3 for addr in addresses)
    ports = tuple(3 * direction + lane for lane, direction in enumerate(directions))
    pending = (0, 1, 2) if store else (0, 1)

    def requests(lanes):
        want = reqs(*(ports[lane] for lane in lanes))
        words = ()
        for lane in lanes:
            if lane == 2:
                shape, words = write_shape(ports[lane], lane, s, "W", NEW)
                want.update({key: value for key, value in shape.items() if key[1] == ports[lane]})
            else:
                want.update(request(ports[lane], lane, (addresses[lane] & 0xffff) >> 4))
        return want, words

    yield from t.issue(packet, want=reqs() | NO_WB)
    yield from t.bubbles(3, want=reqs() | commits() | NO_WB)
    initial, words = requests(pending)
    yield from t.tick(step=1, grants={}, want=initial | commits() | NO_WB | dict(stall_o=0), words=words)
    for granted in schedule:
        grants = {ports[lane]: lane for lane in granted}
        cmt = commits(*(ports[lane] for lane in pending))
        for lane in pending:
            cmt.update(commit(ports[lane], lane))
        pending = tuple(lane for lane in pending if lane not in granted)
        stall = sum(1 << direction for direction in {directions[lane] for lane in pending})
        retrying, words = requests(pending)
        yield from t.tick(step=int(not pending), grants=grants, grant=lambda port, req: port in grants,
                          want=retrying | cmt | NO_WB | dict(stall_o=stall), words=words)
    a_data = LINE & (0xffffffff if a_op == "W" else MASK128)
    b_data = b_line >> (128 * ((b >> 4) & 1)) & MASK128
    yield from t.tick(step=1, want=reqs() | commits() | NO_WB | dict(stall_o=0))
    yield from t.tick(step=1, want=reqs() | commits() |
                      load_writebacks(packet, (a_op, 0, a_data), ("V128", 1, b_data)))
    if store:
        yield from observe_word(t, s, NEW)
    else:
        yield from t.drain()


def write_collisions(t, kind, hold=0):
    d = t.driver
    older, cv, newer = 0x70004, 0x74020, 0x78014
    if kind == "SUBWORD":
        newer = 0x74014
    elif kind == "CV6":
        newer = 0x70004
    elif kind == "UNAVAILABLE":
        newer = 0x80004
    yield from t.start()
    for addr in (older, cv, newer):
        if addr < 0x80000:
            d.memory.set_line(addr, LINE)
    sub = kind in ("SUBWORD", "THREE")
    both = kind == "THREE"
    p0 = store_packet(d, "S8" if sub else "CV6", older if sub else cv, 0xAB)
    p_last = store_packet(d, "W", newer, NEW)
    gap = 6 if sub else 2
    yield from t.issue(p0)
    for i in range(1, gap):
        packet = store_packet(d, "CV6", cv, LINE ^ NEW) if both and i == 4 else d.packet()
        want = reqs(9) | request(9, 0, 0) if sub and i == 4 else reqs() | commit(9, 0) if sub and i == 5 else None
        yield from t.issue(packet, want=want)
    yield from t.issue(p_last, returns=rdata(9, 0, LINE, 0, 0) if sub else {})
    yield from t.reach(p_last, 3)
    if sub:
        yield from t.tick(step=1, want={"st_pend_o": (1 << 7) | (1 << 1) | ((1 << 3) if both else 0)})
    else:
        yield from t.tick(step=1)
    tag = gap * 4 + 2
    shape, words = write_shape(11, tag, newer, "W", NEW) if kind != "UNAVAILABLE" else (reqs(), ())
    for _ in range(hold):
        yield from t.tick(advance=False, grants={}, grant=0, want=shape | dict(st_pend_o=4), words=words)
    yield from t.tick(step=1, grant=0, grants={}, want=shape | dict(st_pend_o=0 if kind == "UNAVAILABLE" else 4),
                      words=words)
    yield from t.tick(step=1, grants={} if kind == "UNAVAILABLE" else {11: tag},
                      want=reqs() | (commits() if kind == "UNAVAILABLE" else commit(11, tag)) | dict(stall_o=0))
    yield from t.tick(step=1, want=reqs() | commits() | dict(st_pend_o=0, idle_o=1, stall_o=0))
    yield from t.drain()
    if sub:
        yield from observe_word(t, older, 0x47464544)
    if both or not sub:
        yield from observe_word(t, cv, 0x43424140)
    if newer < 0x80000:
        yield from observe_word(t, newer, NEW)


def bubble_grants(t):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, LINE)
    d.memory.set_line(0x74010, LINE ^ (1 << 128))
    p = d.packet(lda="W", ldb="V128", addr=(LOCAL, 0x74010, 0), sdst=dict(cls=0, idx=3))
    yield from t.issue(p)
    yield from t.bubbles(3)
    for i in range(6):
        accepted = {9: 0} if i == 1 else {10: 1} if i == 3 else {}
        pending = (9, 10) if i == 0 else (10,) if i < 3 else ()
        wanted = reqs(*pending) | commits() | dict(stall_o=0)
        if 9 in pending:
            wanted.update(request(9, 0, 0))
        if 10 in pending:
            wanted.update(request(10, 1, 0x401))
        yield from t.tick(advance=False, issue=False, grant=lambda port, req: port in accepted,
                          grants=accepted, returns={}, want=wanted)
    yield from t.tick(step=1, want=reqs() | commits())
    yield from t.tick(step=0, grants={}, want=reqs(9, 10) | request(9, 0, 0) |
                      request(10, 1, 0x401) | dict(stall_o=8))
    yield from t.tick(step=1, grants={9: 0, 10: 1}, want=reqs() | commit(9, 0) | commit(10, 1))
    yield from t.tick(step=1, want=NO_WB)
    b = vector(1, p.ctl[1]["vdst"], (LINE >> 128) ^ 1)
    yield from t.tick(step=1, want=scalar(3, 0x43424140) |
                      {key: value for key, value in b.items() if key[0] == "vwrb_o"})
    yield from t.drain()


def advancing_bubbles(t):
    d = t.driver
    yield from t.start()
    packets = [load_packet(d, "Q", 0, LOCAL + 32 * i) for i in range(3)]
    for i, p in enumerate(packets):
        d.memory.set_line(LOCAL + 32 * i, LINE ^ i)
        yield from t.issue(p)
    yield from t.tick(step=1, issue=False, want=reqs())
    for i in range(7):
        want = reqs(9) | request(9, i * 4, i * 2) if i < 3 else reqs()
        want |= commit(9, (i - 1) * 4) if 1 <= i <= 3 else commits()
        if 3 <= i < 6:
            want |= read_result(packets[i - 3], "Q", 0, (LINE ^ (i - 3)) & ((1 << 128) - 1))
        yield from t.tick(step=1, issue=False, want=want)
    yield from t.drain()


def subword_before_load(t):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, OLD << 32)
    a = store_packet(d, "S8", LOCAL + 5, 0xAB)
    b = load_packet(d, "W", 0, LOCAL + 4)
    yield from t.issue(a)
    for _ in range(5):
        yield from t.issue(d.packet())
    yield from t.issue(b)
    yield from t.reach(a, 10)
    shape, words = write_shape(11, 2, LOCAL + 5, "S8", 0x1234AB78)
    yield from t.tick(step=1, want=shape, words=words)
    yield from t.tick(step=0, grants={11: 2}, want=reqs(9) | request(9, 24, 0) |
                      commit(11, 2) | dict(stall_o=8))
    yield from t.tick(step=1, grants={9: 24}, want=reqs() | commit(9, 24) | dict(stall_o=0))
    yield from t.tick(step=1, returns=rdata(9, 24, 0x1234AB78 << 32, 0, 0), want=NO_WB)
    yield from t.tick(step=1, want=scalar(3, 0x1234AB78))
    yield from t.drain()
