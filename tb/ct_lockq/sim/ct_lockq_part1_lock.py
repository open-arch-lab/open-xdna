"""Hand timelines for the lock-queue rules."""

from ct_lockq_part1_cycles import Case, DIRECTIONS
from ct_lockq_stimulus import Packet, Store


def isolated(name, number, *, first_req=2, grant=3, end=11, nbr=7, **lock):
    c = Case(name, end, nbr=nbr)
    c.send(-1, number, **lock)
    if first_req is not None:
        c.req(first_req, grant, number, rel=lock.get("rel", True), val=lock.get("val"))
    return c


def full_case(name, depth, *, conditional=False, reset=False):
    pop = depth + 2
    end = pop + 13 if reset else pop + 3 * depth + 3
    c = Case(name, end)
    for n in range(depth):
        c.send(n - 1, 48 + n)
    c.send(depth - 1, 63, rel=not conditional, cond=conditional, r26=0)
    if reset:
        c.req(2, depth, 48, grant=False)
        c.mark(depth, full_o=1)
        c.reset(depth)
        c.mark(depth + 1, end, idle_o=1)
        return c
    c.mark(depth, pop, full_o=1)
    c.hold(depth, pop)
    c.req(2, pop, 48)
    for n in range(1, depth):
        c.req(pop + 3 * n - 1, pop + 3 * n, 48 + n, n)
    if not conditional:
        c.req(pop + 3 * depth - 1, pop + 3 * depth, 63, depth)
    c.mark(end, idle_o=1)
    return c


def canceled(name, number, *, start, req_end=None, grant=None, stage_e8=False,
             reset_at=None, reset_len=4, rel=False, store=None, nbr=7, linger=0):
    """A soft reset timeline with independent request, grant and stall edges."""
    idle_at = start + (2 if req_end == start else 1)
    reset_at = idle_at + 1 if reset_at is None else reset_at
    resume = reset_at + reset_len + linger
    c = Case(name, resume + 12, nbr=nbr)
    val = int(rel)
    if not rel and grant is None:
        c.counts[number] = 1
    c.send(-1, number, rel=rel, val=val, store=store)
    if req_end is not None:
        c.req(2, req_end, number, rel=rel, val=val, grant=False)
    if grant is not None:
        c.grants[grant] = 1 << (number >> 4)
    if stage_e8:
        last_stall = grant if grant == start else reset_at
        c.hold(7, start - 1)
        c.mark(7, last_stall, stall_o=1 << (number >> 4))
    c.quiesce(start, resume - 1)
    c.mark(0, idle_at - 1, idle_o=0)
    c.mark(idle_at, resume, idle_o=1)
    c.reset(reset_at, reset_len)
    if store:
        c.pend(1, [2] * reset_at)
    return c, resume


def basics(depth):
    for d, side in enumerate(DIRECTIONS):
        yield isolated(f"LKQ_REQ_VALID_1_DIRECTION_{side}", 16 * d + 5, val=-7)
        c = isolated(f"LKQ_DONE_1_DIRECTION_{side}", 16 * d + 9, grant=9, rel=False)
        c.hold(7, 9)
        c.mark(7, 9, stall_o=1 << d)
        yield c
        yield isolated(f"LKQ_NO_STALL_1_DIRECTION_{side}", 16 * d + 1, rel=False)

    yield isolated("LKQ_ENV_GNT_1_IMMEDIATE", 49, rel=False)
    c = isolated("LKQ_ENV_GNT_1_DELAYED", 50, grant=42, end=47, rel=False)
    c.counts[50] = 1
    c.ready.add(40)
    c.hold(7, 42)
    c.mark(7, 42, stall_o=8)
    yield c
    c, _ = canceled("LKQ_ENV_GNT_1_AFTER_QUIESCE", 51, start=2, req_end=2, grant=3, rel=True)
    yield c
    c = Case("LKQ_ENV_PEND_1_SINGLE", 14, first=0)
    c.points = tuple(f"LKQ_ENV_PEND_1_SINGLE_{i}" for i in range(10))
    c.issues[0] = Packet(store=Store(11))
    c.pend(2, range(2, 12))
    c.mark(0, 14, idle_o=1)
    yield c
    for mask in range(8):
        c = Case(f"LKQ_ENV_NBR_1_MASK_{mask}", 34, first=-6, nbr=mask)
        c.reset(-5)
        for d in range(4):
            t = 8 * d
            c.send(t - 1, 16 * d + 5)
            if d == 3 or mask & (1 << d):
                c.req(t + 2, t + 3, 16 * d + 5, d)
            else:
                c.mark(t + 1, evt_unavail_o=1)
        yield c
    c = Case("LKQ_ENV_NBR_1_CHANGE_AFTER_RESET", 18, nbr=6)
    c.send(-1, 5)
    c.mark(1, evt_unavail_o=1)
    c.reset(4)
    c.neighbors[8] = 7
    c.send(8, 5)
    c.req(11, 12, 5)
    yield c
    for n in range(64):
        c = isolated(f"LKQ_ID_1_ALL_{n}", n)
        c.operands[0] = {"a_i": n ^ 63}
        yield c
    for source in ("immediate", "register"):
        reg = source == "register"
        c = isolated(f"LKQ_ID_2_SOURCE_{source}", 18 if reg else 35, reg=reg)
        c.operands[0] = {"a_i": 18}
        if reg:
            c.controls[-1] = {"id": 0}
        yield c
    for predicate in (0, 1):
        c = isolated(f"LKQ_COND_1_PREDICATE_{predicate}", 54, cond=True, r26=predicate,
                     first_req=2 if predicate else None, end=12)
        if not predicate:
            c.mark(1, 12, idle_o=1)
        yield c
    for form in ("acq", "acq_cond", "rel", "rel_cond"):
        cond = form.endswith("cond")
        c = isolated(f"LKQ_COND_2_FORMS_{form}", 52, rel=form.startswith("rel"), cond=cond, r26=int(cond))
        c.operands[0] = {"r26_i": int(cond)}
        yield c
    for val, name in ((-64, "neg64"), (-1, "neg1"), (0, "zero"), (63, "pos63")):
        yield isolated(f"LKQ_VAL_1_SIGNED_{name}", 57, val=val)

    c = Case("LKQ_ENQ_1_SEVEN", 24)
    for n in range(7):
        c.send(n - 1, 48 + n)
        c.req(2 + 3 * n, 3 + 3 * n, 48 + n, n)
    yield c
    c = isolated("LKQ_ENQ_2_POP_PUSH", 48)
    c.send(2, 49)
    c.req(5, 6, 49, 1)
    yield c
    c = isolated("LKQ_ENQ_3_E1_HOLD", 50, first_req=6, grant=7, end=16)
    c.hold(0, 3)
    yield c
    yield full_case("LKQ_FULL_1_POP_WHILE_FULL", depth)
    yield full_case("LKQ_FULL_2_FALSE_COND", depth, conditional=True)

    for name in ("acquire", "release"):
        c = isolated(f"LKQ_UNAVAIL_1_OP_{name}", 7, nbr=6, rel=name == "release", first_req=None)
        c.mark(1, evt_unavail_o=1)
        c.mark(2, 11, idle_o=1)
        yield c
    c = isolated("LKQ_UNAVAIL_2_SANDWICH", 49, nbr=6)
    c.send(0, 2)
    c.send(1, 19)
    c.mark(2, evt_unavail_o=1)
    c.req(6, 7, 19, 2)
    yield c

    c = isolated("LKQ_READY_1_OWN_STORE", 55, first_req=6, grant=7, store=Store())
    c.pend(1, range(2, 6))
    yield c
    c = Case("LKQ_READY_1_OLDER_STORE", 11, first=-2)
    c.issues[-2] = Packet(store=Store())
    c.send(-1, 56)
    c.pend(0, range(2, 6))
    c.req(5, 6, 56, 1)
    yield c
    c = Case("LKQ_READY_1_YOUNGER_STORE", 11, first=-2)
    c.send(-2, 48)
    c.send(-1, 57)
    c.issues[0] = Packet(store=Store())
    c.pend(2, range(2, 6))
    c.req(1, 3, 48)
    c.req(5, 6, 57, 1)
    yield c
    for e in range(2, 12):
        name = f"LKQ_READY_2_STAGES_{e}"
        c = Case(name, e + 5, first={2: -1, 3: -4}.get(e, -2))
        if e == 3:
            c.issues[-4] = Packet(store=Store())
            c.pend(-2, range(2, 6))
        if e >= 4:
            c.send(-2, 59)
            c.req(1, e - 2, 59)
        c.send(-1, 58)
        c.req(e, e + 1, 58, int(e != 2))
        yield c
    c = Case("LKQ_READY_3_PAST_E11", 16, first=-2)
    c.send(-2, 59)
    c.send(-1, 60)
    c.req(1, 10, 59)
    c.req(12, 13, 60, 1)
    yield c
    c = isolated("LKQ_READY_4_STORE_DURING_HOLD", 61, first_req=9, grant=10, end=14, store=Store(delay=3))
    c.hold(4, 10)
    c.pend(1, [2, 3, 4, 5, 5, 5, 5])
    yield c

    yield isolated("LKQ_REQ_1_FIRST", 62, rel=False)
    c = isolated("LKQ_REQ_2_WAIT", 21, val=-1, rel=False, grant=41, end=46)
    c.ready.add(39)
    c.hold(7, 41)
    c.mark(7, 41, stall_o=2)
    yield c
    c = isolated("LKQ_REQ_3_STEP_AND_HOLD", 41, val=2, rel=False, grant=7, end=12)
    c.counts[41] = 2
    c.hold(4, 5)
    yield c
    for side, number in (("same", 50), ("different", 18)):
        c = isolated(f"LKQ_GAP_1_DIRECTION_PAIR_{side}", 49)
        c.send(0, number)
        c.req(5, 6, number, 1)
        yield c
    for name, grant in (("before", 6), ("at", 7), ("after", 9)):
        c = isolated(f"LKQ_STALL_1_E8_EDGE_{name}", 37, rel=False, grant=grant)
        if grant >= 7:
            c.hold(7, grant)
            c.mark(7, grant, stall_o=4)
        yield c
    yield isolated("LKQ_STALL_2_RELEASE", 22, grant=10, end=15)
    c = isolated("LKQ_STALL_3_OLDER_HEAD", 49, grant=10, end=18)
    c.send(0, 20, rel=False)
    c.req(12, 13, 20, 1, rel=False)
    c.hold(8, 13)
    c.mark(8, 13, stall_o=2)
    yield c
    c = isolated("LKQ_EVT_1_HELD_E1", 7, nbr=6, first_req=None)
    c.hold(0, 3)
    c.mark(5, evt_unavail_o=1)
    yield c
    c = isolated("LKQ_EVT_2_FALSE_COND", 7, nbr=6, rel=False, cond=True, r26=0, first_req=None)
    c.mark(1, 11, idle_o=1)
    yield c


def reset_and_idle(depth):
    for name, number, start, last_req, grant, at_e8, rst in (
        ("NO_REQ", 48, 1, None, None, False, None),
        ("FIRST_REQ", 49, 2, 2, None, False, None),
        ("ACTIVE_REQ", 50, 12, 12, None, True, 17),
        ("WITH_GRANT", 51, 9, 9, 9, True, None),
        ("LATE_GRANT", 52, 9, 9, 10, True, 12),
    ):
        family = "2" if name == "LATE_GRANT" else "1"
        c, _ = canceled(f"LKQ_QUIESCE_{family}_{name}", number, start=start,
                        req_end=last_req, grant=grant, stage_e8=at_e8, reset_at=rst)
        yield c
    c = isolated("LKQ_IDLE_1_DRAIN", 53)
    c.mark(0, 4, idle_o=0)
    c.mark(5, 11, idle_o=1)
    yield c
    c, _ = canceled("LKQ_IDLE_2_QUIESCE", 54, start=0, rel=True)
    yield c
    yield full_case("LKQ_RST_1_FULL", depth, reset=True)
    c = isolated("LKQ_RST_1_REQ", 55, first_req=None, end=15)
    c.req(2, 2, 55, grant=False)
    c.grants[3] = 8
    c.reset(2)
    c.send(6, 56, val=0)
    c.req(9, 10, 56, val=0)
    yield c
    c = isolated("LKQ_RST_1_E8", 56, rel=False, first_req=None, end=23)
    c.counts[56] = 1
    c.req(2, 9, 56, rel=False, grant=False)
    c.hold(7, 8)
    c.mark(7, 9, stall_o=8)
    c.reset(9)
    c.mark(10, 23, idle_o=1)
    yield c
