"""Directed request, stage timing, scalar operand and quiesce checks."""

from ct_lockq_part2_cycles import Schedule, acquire, control, release
from ct_lockq_stimulus import Packet, Store


def request_and_stall():
    c = Schedule("LKQ_REQ_3_GRANT_IN_GAP_PREP", 9)
    c.depart(0, release(50))
    c.depart(3, release(36))
    c.issue(4, Packet())
    c.req(2, 3, 50, 0)
    c.req(5, 6, 36, 1)
    yield c

    c = Schedule("LKQ_REQ_1_REPEATED_IDENTICAL", 26)
    c.depart(0, *(release(54) for _ in range(8)))
    for k in range(8):
        c.req(2+3*k, 3+3*k, 54, k)
    yield c

    c = Schedule("LKQ_REQ_2_QUIESCE_CUTS_WAIT", 51)
    c.depart(0, acquire(21))
    c.hold(2, 36)
    c.quiesce(37, 48)
    c.req(2, 37, 21, 0, rel=False, grant=False)
    c.grant(38, 21)
    c.mark(38, idle_o=0)
    c.mark(39, 51, idle_o=1)
    c.reset(45, 48)
    yield c

    c = Schedule("LKQ_REQ_3_RESET_WITH_OLD_GNT", 19, start=-4)
    c.depart(-3, acquire(55))
    c.req(-1, 0, 55, 0, rel=False)
    c.reset(0, 3)
    c.issue(4, acquire(55))
    c.req(7, 15, 55, 0, rel=False)
    c.hold(12, 15)
    c.mark(12, 15, stall_o=8)
    yield c

    c = Schedule("LKQ_STALL_1_GNT_HOLDS_E1", 6, start=-11, neighbors=5)
    c.depart(-10, acquire(7))
    c.issue(-4, release(17))
    c.req(-8, 0, 7, 0, rel=False)
    c.hold(-3, 0)
    c.mark(-3, 0, stall_o=1)
    c.mark(2, evt_unavail_o=1)
    c.mark(3, idle_o=1)
    yield c

    c = Schedule("LKQ_STALL_3_DIFF_DIR_SAME_ID", 15)
    c.depart(0, release(53), acquire(5))
    c.req(2, 8, 53, 0)
    c.req(10, 11, 5, 1, rel=False)
    c.hold(8, 11)
    c.mark(8, 11, stall_o=1)
    yield c

    c = Schedule("LKQ_STALL_3_HELD_SUCCESS", 23)
    c.depart(0, acquire(50), acquire(19))
    c.req(2, 10, 50, 0, rel=False)
    c.req(12, 14, 19, 1, rel=False)
    c.hold(7, 16)
    c.mark(7, 10, stall_o=8)
    yield c

    c = Schedule("LKQ_STALL_3_NO_SKIP", 53, start=-2)
    c.depart(-1, release(48), acquire(16), acquire(32))
    c.req(1, 40, 48, 0)
    c.req(42, 43, 16, 1, rel=False)
    c.req(45, 48, 32, 2, rel=False)
    c.hold(7, 43)
    c.hold(45, 48)
    c.mark(7, 43, stall_o=2)
    c.mark(45, 48, stall_o=4)
    yield c

    c = Schedule("LKQ_STALL_3_RESET_HELD_E1", 19, start=-10)
    c.depart(-9, acquire(17))
    c.issue(-3, acquire(48))
    c.req(-7, 0, 17, 0, rel=False, grant=False)
    c.grant(1, 17)
    c.hold(-2, -1)
    c.mark(-2, 0, stall_o=2)
    c.reset(0, 3)
    c.issue(4, acquire(40))
    c.req(7, 15, 40, 0, rel=False)
    c.hold(12, 15)
    c.mark(12, 15, stall_o=4)
    yield c

    c = Schedule("LKQ_STALL_1_HOLD_BEFORE_E8", 48)
    c.depart(0, acquire(5))
    c.req(2, 43, 5, 0, rel=False)
    c.hold(6, 40)
    c.hold(42, 43)
    c.mark(42, 43, stall_o=1)
    yield c


def stage_and_tags(depth):
    c = Schedule("PIPE_STEP_1_RELEASE_AGE_FREEZE", 41)
    c.depart(0, release(56, store=Store(11)))
    for first in (1, 12, 25):
        c.hold(first, first+7)
    c.req(36, 37, 56, 0)
    yield c

    c = Schedule("PIPE_STEP_2_GNT_ADVANCE_TO_STALL", 15)
    c.depart(0, acquire(51), acquire(22))
    c.req(2, 6, 51, 0, rel=False)
    c.req(8, 10, 22, 1, rel=False)
    c.hold(8, 10)
    c.mark(8, 10, stall_o=2)
    yield c

    c = Schedule("PIPE_STEP_3_NONSTEP_VS_BUBBLE", 8, start=-7)
    c.depart(-6, acquire(23))
    c.hold(0)
    c.controls[0] = c.controls[1] = control(49)
    c.req(-4, 4, 23, 0, rel=False)
    c.hold(2, 4)
    c.mark(2, 4, stall_o=2)
    yield c

    c = Schedule("PIPE_SEQ_1_LIVE_TAG_ALIAS", 32)
    c.issue(0, release(18, 0, store=Store(11)))
    for t in range(1, 16):
        c.issue(t, Packet())
    c.issue(16, acquire(19))
    c.req(13, 24, 18, 0, val=0)
    c.req(26, 27, 19, 0, rel=False)
    c.hold(24, 27)
    c.mark(24, 27, stall_o=2)
    yield c

    c = Schedule("PIPE_SEQ_1_STALE_SUCCESS_AT_WRAP", 35)
    c.issue(0, acquire(52))
    for t in range(1, 16):
        c.issue(t, Packet())
    c.issue(16, acquire(52))
    c.req(3, 4, 52, 0, rel=False)
    c.req(19, 30, 52, 0, rel=False)
    c.hold(24, 30)
    c.mark(24, 30, stall_o=8)
    yield c

    c = Schedule("PIPE_SEQ_2_ISSUE_VS_ENQUEUE", 13)
    c.issue(0, release(49, 0))
    c.issue(2, release(50, 0, cond=True, r26=0))
    c.issue(3, Packet())
    c.issue(5, release(51, 0))
    c.req(3, 4, 49, 0, val=0)
    c.req(8, 9, 51, 3, val=0)
    yield c

    c = Schedule("PIPE_SEQ_3_RESET_WRAP_AND_STALE_GRANT", 19, start=-18)
    for t in range(-18, -3):
        c.issue(t, Packet())
    c.issue(-3, acquire(52))
    c.req(0, 0, 52, 15, rel=False, grant=False)
    c.grant(1, 52)
    c.reset(0, 3)
    c.issue(4, acquire(53))
    c.req(7, 14, 53, 0, rel=False)
    c.hold(12, 14)
    c.mark(12, 14, stall_o=8)
    yield c

    c = Schedule("PIPE_SEQ_1_NEW_ISSUE_ON_OLD_GRANT", 15, start=-12)
    for t in (*range(-12, 0), 1, 2):
        c.issue(t, Packet())
    c.issue(0, acquire(52))
    c.issue(4, release(18, 0))
    c.issue(5, release(34, 0))
    c.req(3, 4, 52, 12, rel=False)
    c.req(7, 8, 18, 15, val=0)
    c.req(10, 11, 34, 0, val=0)
    yield c

    c = Schedule("PIPE_EMPTY_1_POISON_FULL_DRAIN", depth+39, neighbors=6)
    c.depart(0, *(release(48+k) for k in range(depth)))
    for t in range(depth, depth+40):
        c.controls[t] = control(63) if (t-depth) & 1 else control(3, rel=False, cond=True)
        c.operands[t] = {"r26_i": 0}
    c.req(2, 12, 48, 0)
    for k in range(1, depth):
        c.req(11+3*k, 12+3*k, 48+k, k)
    c.mark(14+3*(depth-1), c.end, idle_o=1)
    yield c

    c = Schedule("PIPE_EMPTY_2_FROZEN_POISON", 10, start=-15)
    c.depart(-14, acquire(49))
    c.req(-12, 0, 49, 0, rel=False)
    c.hold(-7, 0)
    c.mark(-7, 0, stall_o=8)
    for t in range(-7, 1):
        c.controls[t] = control(50) if (t+7) % 2 == 0 else control(51, rel=False, cond=True)
    c.issue(2, release(52))
    c.req(5, 6, 52, 1)
    yield c

    c = Schedule("PIPE_EMPTY_1_FIRST_EMPTY_CYCLE", 22)
    c.depart(0, release(50))
    c.req(2, 3, 50, 0)
    c.hold(11, 13)
    c.mark(5, 14, idle_o=1)
    c.issue(14, acquire(49))
    c.req(17, 18, 49, 1, rel=False)
    yield c


def operands():
    # Non-locking writers drive no lock control. Their read-after-write effects
    # are supplied as E1 operands on the prescribed reader cycles.
    c = Schedule("PIPE_WB_1_DELAYED_VISIBILITY", 8, start=-7)
    c.issue(-7, Packet())  # lda reaches E7 at t=0.
    c.depart(-1, release(48, cond=True, r26=0), release(49, cond=True, r26=0),
             release(50, cond=True, r26=1))
    c.register_writes[-7] = ((7, "r26", 1),)
    c.register_reads.update({t: {"r26_i": "r26"} for t in (-2, -1, 0)})
    c.req(3, 4, 50, 3)
    yield c

    c = Schedule("PIPE_WB_1_E1_VAL_WRITE", 9)
    c.depart(0, release(53, 63), release(54, -64))  # The first packet also writes m0.
    c.initial_registers["m0"] = 63
    c.register_writes[-1] = ((1, "m0", -64),)
    c.register_reads.update({t: {"b_i": "m0"} for t in (-1, 0)})
    c.req(2, 3, 53, 0, val=63)
    c.req(5, 6, 54, 1, val=-64)
    yield c

    c = Schedule("PIPE_RBW_1_REG_ID_AND_VAL", 9)
    c.depart(0, release(31, 63, reg=True), release(32, -64, reg=True))
    c.initial_registers.update(m0=31, m1=63)
    c.register_writes[-1] = ((1, "m0", 32), (1, "m1", -64))
    c.register_reads.update({t: {"a_i": "m0", "b_i": "m1"} for t in (-1, 0)})
    c.req(2, 3, 31, 0, val=63)
    c.req(5, 6, 32, 1, val=-64)
    yield c

    c = Schedule("PIPE_RBW_2_OLDER_ACTIVE", 11)
    c.depart(0, release(31, reg=True))
    c.issue(1, Packet())  # mova writes m0=32 as A starts requesting.
    c.depart(3, release(32, reg=True))
    c.initial_registers.update(m0=31, m1=1)
    c.register_writes[1] = ((1, "m0", 32),)
    c.register_reads.update({t: {"a_i": "m0", "b_i": "m1"} for t in (-1, 2)})
    c.req(2, 5, 31, 0)
    c.req(7, 8, 32, 2)
    yield c

    for bit, label in enumerate(("young_zero", "young_one")):
        c = Schedule(f"PIPE_YOUNGEST_1_PRIORITY_FLIP_{label}", 8, start=-7)
        c.issue(-7, Packet())  # E7 lda writes the inverse of the youngest value.
        c.issue(-2, Packet())  # E2 mul writes that same inverse.
        c.depart(0, release(57, cond=True, r26=1-bit), release(58, cond=True, r26=bit))
        c.initial_registers["r26"] = 1-bit
        c.register_writes.update({-7: ((7, "r26", 1-bit),), -2: ((2, "r26", 1-bit),),
                                  -1: ((1, "r26", bit),)})
        c.register_reads.update({t: {"r26_i": "r26"} for t in (-1, 0)})
        c.req(2+bit, 3+bit, 57+bit, 2+bit)
        yield c

    c = Schedule("PIPE_YOUNGEST_1_HELD_COLLISION", 8, start=-12)
    c.issue(-12, Packet())  # E7 lda writes 1.
    c.issue(-7, Packet())   # E2 mov writes 0.
    c.issue(-6, release(51, cond=True, r26=1))
    c.hold(-5, -1)
    c.issue(0, release(52, cond=True, r26=0))
    c.initial_registers["r26"] = 1
    c.register_writes.update({-12: ((7, "r26", 1),), -7: ((2, "r26", 0),)})
    c.register_reads.update({t: {"r26_i": "r26"} for t in (-6, 0)})
    c.req(2, 3, 51, 2)
    yield c

    c = Schedule("PIPE_WB_1_GNT_ON_WB", 8, start=-7)
    c.issue(-7, Packet())
    c.depart(-4, release(35))
    c.depart(0, release(49, cond=True, r26=0), release(50, cond=True, r26=1))
    c.register_writes[-7] = ((7, "r26", 1),)
    c.register_reads.update({t: {"r26_i": "r26"} for t in (-1, 0)})
    c.req(-2, 0, 35, 1)
    c.req(3, 4, 50, 3)
    yield c

    c = Schedule("PIPE_YOUNGEST_1_CONSECUTIVE_COLLISIONS", 9, start=-7)
    c.issue(-7, Packet())
    c.issue(-6, Packet())
    c.depart(0, release(49, cond=True, r26=0), release(50, cond=True, r26=1),
             release(51, cond=True, r26=0))
    c.register_writes.update({-7: ((7, "r26", 0),), -6: ((7, "r26", 1),),
                              -1: ((1, "r26", 1),), 0: ((1, "r26", 0),)})
    c.register_reads.update({t: {"r26_i": "r26"} for t in (-1, 0, 1)})
    c.req(3, 4, 50, 3)
    yield c


def quiesce():
    for q, label in enumerate(("before_ready", "ready", "first_req")):
        c = Schedule(f"LKQ_QUIESCE_1_READY_EDGE_{label}", 12, start=-5)
        c.depart(-4, release(54, store=Store()))
        if q:
            c.hold(0, q-1)
        c.quiesce(q, 8)
        if q == 2:
            c.req(2, 2, 54, 0, grant=False)
            c.mark(3, idle_o=0)
        c.mark(q+1+int(q == 2), 12, idle_o=1)
        c.reset(5, 8)
        yield c

    c = Schedule("LKQ_QUIESCE_1_GNT_WITH_WAITERS", 27)
    c.depart(0, acquire(52), release(21))
    c.issue(6, release(38))
    c.req(2, 10, 52, 0, rel=False)
    c.hold(7, 9)
    c.mark(7, 10, stall_o=8)
    c.quiesce(10, 19)
    c.mark(11, idle_o=0)
    c.mark(12, 20, idle_o=1)
    c.reset(16, 19)
    c.issue(20, release(48, 0))
    c.req(23, 24, 48, 0, val=0)
    yield c

    for d, label in enumerate(("south", "west", "north", "local")):
        c = Schedule(f"LKQ_QUIESCE_2_LATE_VS_QUEUE_{label}", 18)
        a, b = 16*d+2, 16*((d+1) % 4)+3
        c.depart(0, acquire(a), acquire(b))
        c.req(2, 8, a, 0, rel=False, grant=False)
        c.grant(9, a)
        c.hold(7)
        c.mark(7, 11, stall_o=1 << d)
        c.quiesce(8, 14)
        c.mark(9, idle_o=0)
        c.mark(10, 18, idle_o=1)
        c.reset(11, 14)
        yield c

    for q, label in enumerate(("grant", "gap", "next_first"), 3):
        c = Schedule(f"PIPE_QUIESCE_1_GAP_EDGE_{label}", 15)
        c.depart(0, release(49), release(34))
        c.req(2, 3, 49, 0)
        c.quiesce(q, 12)
        c.mark(4 if q < 5 else 6, idle_o=0)
        c.mark(5 if q < 5 else 7, 15, idle_o=1)
        if q == 5:
            c.req(5, 5, 34, 1, grant=False)
        c.reset(9, 12)
        yield c

    c = Schedule("PIPE_QUIESCE_2_LONG_BLOCKED_RELEASE", 58)
    c.depart(0, release(59, store=Store(11, 34)))
    c.hold(10, 43)
    c.quiesce(44, 54)
    c.mark(44, idle_o=0)
    c.mark(45, 58, idle_o=1)
    c.reset(51, 54)
    yield c

    c = Schedule("PIPE_QUIESCE_3_TWICE", 27)
    c.issue(-1, release(50))
    c.quiesce(0, 5)
    c.mark(0, idle_o=0)
    c.mark(1, 6, idle_o=1)
    c.reset(2, 5)
    c.issue(6, acquire(21))
    c.quiesce(9, 18)
    c.req(9, 9, 21, 0, rel=False, grant=False)
    c.grant(10, 21)
    c.mark(10, idle_o=0)
    c.mark(11, 19, idle_o=1)
    c.reset(12, 18)
    c.issue(19, release(48, 0))
    c.req(22, 23, 48, 0, val=0)
    yield c

    c = Schedule("PIPE_QUIESCE_3_CLEAN_FIRST_ISSUE", 21, start=-10)
    c.depart(-9, acquire(19), release(50))
    c.issue(-3, release(51))
    c.req(-7, 0, 19, 0, rel=False, grant=False)
    c.hold(-2, -1)
    c.mark(-2, 3, stall_o=2)
    c.quiesce(0, 6)
    c.mark(1, idle_o=0)
    c.mark(2, 7, idle_o=1)
    c.reset(3, 6)
    c.issue(7, acquire(40))
    c.req(10, 17, 40, 0, rel=False)
    c.hold(15, 17)
    c.mark(15, 17, stall_o=4)
    yield c

    c = Schedule("PIPE_QUIESCE_1_D_WITHDRAWN", 14, start=-3)
    c.hold(-3, -1)
    for t in range(-3, 0):
        c.controls[t] = control(63)
    c.controls[0] = {"valid": 0}
    c.quiesce(0, 5)
    c.mark(-3, 6, idle_o=1)
    c.reset(2, 5)
    c.issue(6, release(49, 0))
    c.req(9, 10, 49, 0, val=0)
    yield c

    c = Schedule("PIPE_QUIESCE_1_CLEAR_PEND_ON_PAUSE", 15, start=-6)
    c.depart(-5, release(56, store=Store()))
    c.issue(-2, release(21))
    c.hold(-1)
    c.quiesce(0, 6)
    c.mark(0, idle_o=0)
    c.mark(1, 7, idle_o=1)
    c.reset(3, 6)
    c.issue(7, release(48, 0))
    c.req(10, 11, 48, 0, val=0)
    yield c

    c = Schedule("LKQ_QUIESCE_2_IDLE_WHILE_FROZEN", 57, start=-10)
    c.depart(-9, acquire(35), release(51))
    c.issue(-3, release(22))
    c.req(-7, 0, 35, 0, rel=False, grant=False)
    c.grant(1, 35)
    c.hold(-2, -1)
    c.mark(-2, 50, stall_o=4)
    c.quiesce(0, 53)
    c.mark(1, idle_o=0)
    c.mark(2, 57, idle_o=1)
    c.reset(50, 53)
    yield c

    c = Schedule("LKQ_QUIESCE_2_RESET_MIN_EDGE", 15, start=-10)
    c.depart(-9, acquire(52))
    c.req(-7, 0, 52, 0, rel=False, grant=False)
    c.grant(1, 52)
    c.hold(-2, -1)
    c.mark(-2, 3, stall_o=8)
    c.quiesce(0, 6)
    c.mark(1, idle_o=0)
    c.mark(2, 7, idle_o=1)
    c.reset(3, 6)
    c.issue(7, release(55, 0))
    c.req(10, 11, 55, 0, val=0)
    yield c
