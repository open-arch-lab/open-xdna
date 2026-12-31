"""Directed checks for lock fields, FIFO order, availability and store dependencies."""

from ct_lockq_part2_cycles import Schedule, acquire, release
from ct_lockq_stimulus import Packet, Store


def fields(depth):
    for label, left in (("south_west", 15), ("west_north", 31), ("north_local", 47), ("local_south", 63)):
        c = Schedule(f"LKQ_ID_1_BANK_CROSSING_{label}", 10, start=-3)
        right = (left + 1) % 64
        c.depart(-2, release(60))
        c.depart(0, release(left, reg=True), release(right, reg=True))
        c.req(0, 2, 60, 0)
        c.req(4, 5, left, 1)
        c.req(7, 8, right, 2)
        yield c

    c = Schedule("LKQ_ID_2_D_E1_SOURCE", 11)
    c.depart(0, release(31, reg=True), release(32), release(48, reg=True))
    c.controls.update({-1: {"id": 3}, 1: {"id": 7}})
    c.operands[1] = {"a_i": 47}
    for k, number in enumerate((31, 32, 48)):
        c.req(2 + 3*k, 3 + 3*k, number, k)
    yield c

    c = Schedule("LKQ_ID_2_LIVE_HEAD", 21)
    c.depart(0, acquire(33, reg=True))
    c.depart(2, release(17, reg=True), release(63, reg=True))
    c.issue(6, Packet())
    c.hold(7, 13)
    c.mark(7, 13, stall_o=4)
    c.req(2, 13, 33, 0, rel=False)
    c.req(15, 16, 17, 1)
    c.req(18, 19, 63, 2)
    yield c

    c = Schedule("LKQ_ID_2_RESET_SOURCE", 11)
    c.depart(0, acquire(47, reg=True))
    c.req(2, 2, 47, 0, rel=False, grant=False)
    c.grant(3, 47)
    c.reset(2, 5)
    c.issue(6, release(48, 0))
    c.req(9, 10, 48, 0, val=0)
    yield c

    c = Schedule("LKQ_COND_1_E1_VS_D", 8, start=-4, neighbors=6)
    c.depart(-3, release(37))
    c.depart(0, release(48, cond=True, r26=0), release(1), release(49))
    c.req(-1, 0, 37, 0)
    c.mark(2, evt_unavail_o=1)
    c.req(4, 5, 49, 3)
    yield c

    for r26 in (0, 1):
        c = Schedule("LKQ_COND_2_E8_REEVALUATION", 14, start=-2)
        c.issue(-2, Packet())  # E1 producer establishes the initial condition.
        c.depart(0, acquire(50, cond=True, r26=r26))
        c.issue(1, Packet())   # E1 write on t+2, observed from t+3.
        c.issue(6, Packet())
        for t in range(3, 12):
            c.operands[t] = {"r26_i": 1-r26}
        if r26:
            c.hold(7, 10)
            c.mark(7, 10, stall_o=8)
            c.req(2, 10, 50, 1, rel=False)
        yield c

    c = Schedule("LKQ_COND_2_FALSE_BETWEEN", 9, neighbors=6)
    c.depart(0, release(51), acquire(4, cond=True, r26=0), release(21))
    c.req(2, 3, 51, 0)
    c.req(5, 6, 21, 2)
    yield c

    g = 2*depth + 1
    c = Schedule("LKQ_COND_2_HOLES_AT_CAPACITY", g + 3*depth + 2)
    packets = [release(48)]
    for i in range(1, depth):
        packets.extend((release(63, cond=True, r26=0), release(48+i)))
    c.depart(0, *packets, release(62))
    c.hold(g-2, g)
    c.mark(g-2, g, full_o=1)
    c.req(2, g, 48, 0)
    for i in range(1, depth):
        c.req(g+3*i-1, g+3*i, 48+i, 2*i)
    c.req(g+3*depth-1, g+3*depth, 62, 2*depth-1)
    yield c

    values = [value for n in range(64) for value in (-64+n, 63-n)]
    yield streaming("LKQ_VAL_1_FULL_RATE_SIGNED", [(49, v) for v in values], 3, depth)

    c = Schedule("LKQ_VAL_1_ACQ_EXTREME", 74)
    c.target_counts[50] = 63
    c.depart(0, acquire(50, -64))
    c.req(2, 65, 50, 0, rel=False, val=-64, grant=False)
    c.hold(7, 64)
    c.mark(7, 68, stall_o=8)
    c.quiesce(65, 71)
    c.mark(66, idle_o=0)
    c.mark(67, 74, idle_o=1)
    c.reset(68, 71)
    yield c

    c = Schedule("LKQ_VAL_1_POP_AND_CAPTURE", 12)
    c.depart(0, release(51, -1))
    c.depart(3, release(52, 63), release(53, -64))
    c.req(2, 3, 51, 0, val=-1)
    c.req(5, 6, 52, 1, val=63)
    c.req(8, 9, 53, 2, val=-64)
    yield c

    c = Schedule("LKQ_VAL_1_HELD_FIELDS", 24)
    c.depart(0, acquire(38, -63))
    c.depart(2, release(55, 0), release(56, 63), release(57, -1))
    c.hold(7, 15)
    c.mark(7, 15, stall_o=4)
    c.req(2, 15, 38, 0, rel=False, val=-63)
    for k, value in enumerate((0, 63, -1)):
        c.req(17+3*k, 18+3*k, 55+k, k+1, val=value)
    yield c


def streaming(point, fields, first_grant, depth):
    """At saturation every grant frees one slot at the following edge."""
    last_grant = first_grant + 3*(len(fields)-1)
    c = Schedule(point, last_grant+4)
    number, value = fields[0]
    c.req(2, first_grant, number, 0, val=value)
    for k, (number, value) in enumerate(fields[1:], 1):
        c.req(first_grant+3*k-1, first_grant+3*k, number, k, val=value)

    # At cycle t, enqueued departures and completed hand-scheduled grants
    # before t are already visible in full_o. The current grant is still busy.
    outstanding = offered = 0
    e1 = False
    for t in range(-1, c.end+1):
        full = outstanding == depth and e1
        if full:
            c.hold(t)
            c.mark(t, full_o=1)
        else:
            outstanding += int(e1)
            e1 = offered < len(fields)
            if e1:
                c.issue(t, release(*fields[offered]))
                offered += 1
        outstanding -= int(t in c.grants)
    c.mark(last_grant+1, idle_o=0)
    c.mark(last_grant+2, c.end, idle_o=1)
    return c


def queue_and_readiness(depth):
    yield streaming("LKQ_ENQ_1_FULL_RING", [((21*k+3) % 64, (37*k+11) % 128-64)
                                          for k in range(96)], depth+2, depth)

    c = Schedule("LKQ_ENQ_2_POP_PUSH_WITH_TAIL", 15)
    c.depart(0, release(49), release(34))
    c.depart(3, release(19), release(4))
    for k, number in enumerate((49, 34, 19, 4)):
        c.req(2+3*k, 3+3*k, number, k)
    yield c

    c = Schedule("LKQ_ENQ_3_HELD_THROUGH_TWO_POPS", 15)
    c.depart(0, release(49), release(50), release(51))
    c.hold(2, 8)
    c.req(2, 3, 49, 0)
    c.req(5, 6, 50, 1)
    c.req(11, 12, 51, 2)
    yield c

    c = Schedule("LKQ_ENQ_3_RESET_ON_DEPARTURE", 10, start=-4)
    c.issue(-4, release(52))
    c.hold(-3, -1)
    c.reset(0, 3, step=True)
    c.issue(4, release(53, 0))
    c.req(7, 8, 53, 0, val=0)
    yield c

    c = Schedule("LKQ_ENQ_1_DRAIN_E1_COUNT", 14)
    c.issue(0, release(54))
    c.hold(1, 4)
    c.mark(0, idle_o=1)
    c.mark(1, 9, idle_o=0)
    c.req(7, 8, 54, 0)
    c.mark(10, 14, idle_o=1)
    yield c

    c = Schedule("LKQ_UNAVAIL_1_QUIESCE_AFTER_OLDER_GNT", 18, neighbors=6)
    c.depart(0, release(49), acquire(2))
    c.req(2, 9, 49, 0)
    c.mark(2, evt_unavail_o=1)
    c.hold(8)
    c.quiesce(9, 15)
    c.mark(8, 10, stall_o=1)
    c.mark(10, idle_o=0)
    c.mark(11, 18, idle_o=1)
    c.reset(12, 15)
    yield c

    c = Schedule("LKQ_UNAVAIL_2_TWO_MISSING_HEADS", 11, neighbors=4)
    c.depart(0, release(48), acquire(2), release(19), release(52))
    c.req(2, 3, 48, 0)
    c.mark(2, 3, evt_unavail_o=1)
    c.req(7, 8, 52, 3)
    yield c

    for d, label in enumerate(("south", "west", "north")):
        c = Schedule(f"LKQ_UNAVAIL_1_NBR_BITS_{label}", 12, neighbors=1 << d)
        number = 16*d+9
        c.depart(0, release(number))
        c.depart(2, release(16*((d+1) % 3)+9), release(57))
        c.req(2, 5, number, 0)
        c.mark(3, evt_unavail_o=1)
        c.req(8, 9, 57, 2)
        yield c

    c = Schedule("LKQ_UNAVAIL_1_WAIT_IN_E8", 46, neighbors=5)
    c.depart(0, release(49), acquire(19))
    c.req(2, 40, 49, 0)
    c.mark(2, evt_unavail_o=1)
    c.hold(8, 41)
    c.mark(8, 41, stall_o=2)
    c.mark(42, idle_o=1)
    yield c

    c = Schedule("LKQ_READY_1_CLEAR_ONE_KEEP_ONE", 17, start=-2)
    c.depart(-1, Packet(store=Store(delay=2)), release(55, store=Store(delay=2)))
    c.hold(3, 7)
    c.hold(9, 11)
    c.req(13, 14, 55, 1)
    yield c

    c = Schedule("LKQ_READY_2_YOUNGER_WALKS", 17, start=-2)
    c.depart(-1, release(49), release(58), Packet(store=Store(11)), release(59))
    c.req(1, 5, 49, 0)
    c.req(7, 8, 58, 1)
    c.req(13, 14, 59, 3)
    yield c

    c = Schedule("LKQ_READY_3_LAST_STAGE_STALE_BIT", 17, start=-2)
    c.depart(-1, release(49), release(58, store=Store(11)), Packet(store=Store(11, 2)))
    c.req(1, 10, 49, 0)
    c.hold(11, 13)
    c.req(12, 13, 58, 1)
    yield c

    c = Schedule("LKQ_READY_4_SELF_LOCK_THEN_RESET", 57, start=-2)
    c.depart(-1, Packet(store=Store(11)), release(49), acquire(34))
    c.hold(8, 48)
    c.mark(8, 51, stall_o=4)
    c.quiesce(49, 54)
    c.mark(49, idle_o=0)
    c.mark(50, 57, idle_o=1)
    c.reset(51, 54)
    yield c

    c = Schedule("LKQ_READY_1_ACQ_IGNORES_STORE", 15, start=-2)
    c.depart(-1, Packet(store=Store(11)), acquire(34, store=Store()))
    c.req(2, 3, 34, 1, rel=False)
    yield c

    c = Schedule("LKQ_READY_4_CLEAR_WITHOUT_STEP", 45)
    c.depart(0, release(58, store=Store(delay=32)))
    c.hold(4, 39)
    c.req(38, 39, 58, 0)
    c.mark(40, idle_o=0)
    c.mark(41, 45, idle_o=1)
    yield c

    c = Schedule("LKQ_READY_4_RESET_BEFORE_REQ", 10, start=-8)
    c.depart(-7, release(58, store=Store(delay=2)))
    c.hold(-3, -1)
    c.reset(0, 3)
    c.issue(4, release(59, 0))
    c.req(7, 8, 59, 0, val=0)
    yield c

    c = Schedule("LKQ_READY_4_SINGLE_START_DURING_HOLD", 24)
    c.depart(0, release(57, store=Store(delay=3)))
    c.hold(4, 20)
    c.req(9, 10, 57, 0)
    c.mark(11, idle_o=0)
    c.mark(12, 24, idle_o=1)
    yield c
