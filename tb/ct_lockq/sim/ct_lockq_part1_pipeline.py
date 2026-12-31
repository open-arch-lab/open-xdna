"""Hand timelines for the shared pipeline rules."""

from ct_lockq_part1_cycles import Case, DIRECTIONS
from ct_lockq_part1_lock import canceled, full_case, isolated
from ct_lockq_stimulus import Packet, Store


def advancement():
    for name, length in (("one", 1), ("many", 4)):
        c = Case(f"PIPE_STEP_1_ALL_STAGES_{name}", length + 10, first=-11, nbr=6)
        c.issues.update({t: Packet() for t in range(-11, 0)})
        c.send(-7, 58, rel=False)
        c.send(-1, 3)
        c.hold(0, length - 1)
        c.hold(length + 1, length + 3)
        c.req(-4, length + 3, 58, 4, rel=False)
        c.counts[58] = 1
        c.ready.add(length + 1)
        c.mark(length + 1, evt_unavail_o=1)
        c.mark(length + 1, length + 3, stall_o=8)
        yield c
    for name, numbers, spacing in (
        ("PIPE_STEP_2_CONTINUOUS", (48, 49, 50), 1),
        ("PIPE_STEP_3_ALTERNATE", (51, 52, 53), 2),
    ):
        c = Case(name, 15, first=0)
        for n, number in enumerate(numbers):
            c.send(n * spacing, number)
            c.req(3 + 3 * n, 4 + 3 * n, number, n)
        yield c
    c = Case("PIPE_ISS_1_NO_D_PACKET", 16, first=0)
    c.hold(0, 3)
    c.mark(0, 16, idle_o=1)
    yield c
    c = Case("PIPE_ISS_2_BLOCKED", 16, first=-8)
    c.send(-8, 48, rel=False)
    c.hold(0, 1)
    c.controls.update({t: {"valid": 1, "rel": 1, "cond": 0, "id_reg": 0, "id": 16}
                       for t in (0, 1)})
    c.send(2, 16)
    c.req(-5, 1, 48, rel=False)
    c.req(5, 6, 16, 1)
    c.mark(0, 1, stall_o=8)
    yield c
    c = Case("PIPE_SEQ_1_WRAP", 14, first=-15)
    c.issues.update({t: Packet() for t in range(-15, 0)})
    c.send(0, 49, val=0)
    c.send(1, 50, val=0)
    c.req(3, 4, 49, 15, val=0)
    c.req(6, 7, 50, 0, val=0)
    yield c
    c = Case("PIPE_SEQ_2_BUBBLE", 14, first=0)
    c.send(0, 51, val=0)
    c.send(3, 52, val=0)
    c.req(3, 4, 51, 0, val=0)
    c.req(6, 7, 52, 1, val=0)
    yield c
    c = Case("PIPE_SEQ_3_RESTART", 14, first=-13)
    c.issues.update({t: Packet() for t in range(-13, -4)})
    c.reset(-4)
    c.send(0, 53, val=0)
    c.req(3, 4, 53, val=0)
    yield c
    c = Case("PIPE_CTL_1_UNISSUED", 12, first=0)
    c.send(0, 54)
    c.req(3, 4, 54)
    for k in range(1, 13):
        c.controls[k] = {"valid": 1, "id": (13 * k + 9) % 64, "rel": k % 2}
    yield c
    c = Case("PIPE_EMPTY_1_LONG_DRAIN", 14, first=0)
    c.send(0, 55)
    c.req(3, 4, 55)
    c.controls.update({t: dict(valid=0, rel=0, cond=0, id_reg=0, id=0) for t in range(1, 15)})
    c.mark(6, 14, idle_o=1)
    yield c
    c = Case("PIPE_EMPTY_2_SAME_OP", 16, first=0)
    c.send(0, 56)
    c.send(3, 56)
    c.req(3, 4, 56)
    c.req(6, 7, 56, 1)
    yield c


def rf_and_once():
    for name, length in (("one", 1), ("many", 4)):
        c = Case(f"PIPE_WB_1_FROZEN_WRITE_{name}", 12, first=-length - 7)
        c.issues[-length - 7] = Packet()
        c.writes[-length - 7] = (7, 1)
        c.send(-length - 1, 58, rel=False, cond=True, r26=0)
        c.hold(-length, -1)
        c.send(0, 59, rel=False, cond=True)
        c.rf_reads.update(range(-length, 2))
        c.req(3, 4, 59, 2, rel=False)
        yield c
    c = Case("PIPE_RBW_1_SAME_PACKET", 12)
    c.send(-1, 60, cond=True, r26=0)
    c.writes[-1] = (1, 1)
    c.send(0, 61, cond=True)
    c.rf_reads.update((0, 1))
    c.req(3, 4, 61, 1)
    yield c
    c = Case("PIPE_RBW_2_ADJACENT", 12)
    c.issues[-1] = Packet()
    c.writes[-1] = (1, 1)
    c.send(0, 62, cond=True)
    c.rf_reads.add(1)
    c.req(3, 4, 62, 1)
    yield c
    for name in ("two", "three"):
        c = Case(f"PIPE_YOUNGEST_1_COLLISION_{name}", 12, first=-7)
        c.writes.update({-7: (7, 0), -1: (1, 1)})
        if name == "three":
            c.writes[-2] = (2, 0)
        c.issues.update({t: Packet() for t in c.writes})
        c.send(0, 63, cond=True)
        c.rf_reads.add(1)
        c.req(3, 4, 63, len(c.writes))
        yield c
    c = isolated("PIPE_OPND_HOLD_1_E1", 54, first_req=7, grant=8, end=16, val=-3, reg=True, cond=True)
    c.hold(0, 4)
    yield c
    c = isolated("PIPE_ONCE_1_DONE_THEN_HOLD", 49, end=21, rel=False)
    c.hold(2, 7)
    yield c
    yield isolated("PIPE_ONCE_2_DONE_AND_STEP", 50, rel=False)
    c = isolated("PIPE_ONCE_3_READY_REPEATS", 18, end=22, rel=False, val=3)
    c.hold(2, 10)
    # Equality acquire leaves the count unchanged on t2. The other port may update it on t3.
    c.target.update({t: {18: value} for t, value in ((2, 3), (4, 0), (5, 3), (6, 0), (8, 3), (9, 0))})
    yield c
    c = Case("PIPE_NO_SPEC_1_D_HELD", 53, first=0)
    c.hold(0, 39)
    c.controls.update({t: dict(valid=1, rel=1, cond=0, id_reg=0, id=51) for t in range(40)})
    c.issues[40] = Packet()
    c.mark(0, 53, idle_o=1)
    yield c


def stall_idle_reset(depth):
    for d, side in enumerate(DIRECTIONS):
        c = isolated(f"PIPE_STALL_1_ONE_BIT_{side}", 16 * d + 2, rel=False, grant=10, end=15)
        c.hold(7, 10)
        c.mark(7, 10, stall_o=1 << d)
        yield c
    yield full_case("PIPE_STALL_1_ONE_BIT_full", depth)
    c = Case("PIPE_STALL_2_CLEAR_AND_STEP", 15, first=-8)
    c.send(-8, 52, rel=False)
    c.req(-5, 0, 52, rel=False)
    c.hold(0, 0)
    c.mark(0, stall_o=8)
    c.send(1, 22)
    c.req(4, 5, 22, 1)
    yield c
    for op in ("acquire", "release", "unavailable"):
        absent = op == "unavailable"
        c = isolated(f"PIPE_IDLE_1_TXN_{op}", 4 if absent else 52,
                     nbr=6 if absent else 7, first_req=None if absent else 2, rel=op != "acquire")
        idle = 2 if absent else 5
        c.mark(0, idle - 1, idle_o=0)
        c.mark(idle, 11, idle_o=1)
        if absent:
            c.mark(1, evt_unavail_o=1)
        yield c
    c = Case("PIPE_IDLE_2_DRAIN", 12, first=0)
    c.send(0, 54)
    c.req(3, 4, 54)
    c.mark(1, 5, idle_o=0)
    c.mark(6, 12, idle_o=1)
    yield c
    c = Case("PIPE_RST_1_PIPE_FULL", 15, first=-11)
    c.issues.update({t: Packet() for t in range(-11, 0)})
    c.send(-8, 55, rel=False)
    c.send(-1, 56)
    c.req(-5, -4, 55, 3, rel=False)
    c.reset(0, pipe_zero=True)
    c.mark(1, 15, idle_o=1)
    yield c
    c = Case("PIPE_RST_2_HELD", 18, first=-4, nbr=6)
    c.send(-4, 9)
    c.hold(-3, -1)
    c.reset(0)
    c.mark(-3, 0, idle_o=0)
    c.mark(1, 18, idle_o=1)
    yield c


def quiesce():
    for name, start, last_req, grant in (
        ("E1", 0, None, None), ("queued", 1, None, None), ("requesting", 2, 2, None),
        ("granted", 4, 3, 3), ("E8_wait", 8, 8, None),
    ):
        c, _ = canceled(f"PIPE_QUIESCE_1_ACQ_STAGE_{name}", 49, start=start,
                        req_end=last_req, grant=grant, stage_e8=name == "E8_wait")
        yield c
    for name, start, last_req, grant in (
        ("E1", 0, None, None), ("store_wait", 1, None, None), ("eligible", 1, None, None),
        ("requesting", 2, 2, None), ("granted", 4, 3, 3),
    ):
        c, _ = canceled(f"PIPE_QUIESCE_1_REL_STAGE_{name}", 50, rel=True, start=start,
                        req_end=last_req, grant=grant, store=Store() if name == "store_wait" else None)
        yield c
    c, _ = canceled("PIPE_QUIESCE_2_LONG_TARGET", 51, start=43, req_end=43, stage_e8=True, reset_at=48)
    yield c
    for name, linger in (("RESUME", 0), ("LINGER_AFTER_RESET", 3)):
        c, t = canceled(f"PIPE_QUIESCE_3_{name}", 19, start=9, req_end=9, stage_e8=True, linger=linger)
        c.send(t, 52, val=0)
        c.req(t + 3, t + 4, 52, val=0)
        c.mark(t + 6, c.end, idle_o=1)
        yield c


def environment():
    c = Case("PIPE_ENV_STEP_1_INSERT", 18, first=0)
    x = 5
    t = 0
    for n in range(8):
        if x & 4:
            c.hold(t, t)
            t += 1
        if n < 4:
            c.send(t, 48 + n)
        t += 1
        x = (5 * x + 1) % 16
    for n, first in enumerate((4, 7, 10, 13)):
        c.req(first, first + 1, 48 + n, n)
    yield c
    c = isolated("PIPE_ENV_STEP_2_STALL", 53, rel=False, grant=10, end=15)
    c.hold(7, 10)
    c.mark(7, 10, stall_o=8)
    yield c
    c = Case("PIPE_ENV_CTL_1_FORMS_no_lock", 12, first=0)
    c.issues[0] = Packet()
    c.mark(0, 12, idle_o=1)
    yield c
    for op in ("acq", "acq_cond", "rel", "rel_cond"):
        rel = op.startswith("rel")
        cond = op.endswith("cond")
        for src in ("imm", "reg"):
            reg = src == "reg"
            numbers = (54,) if reg else range(64)
            c = Case(f"PIPE_ENV_CTL_1_FORMS_{op}_{src}", len(numbers) * 12, first=0)
            for n, number in enumerate(numbers):
                t = 12 * n
                c.send(t, number, rel=rel, cond=cond, reg=reg)
                c.operands[t + 1] = {"r26_i": 1}
                c.req(t + 3, t + 4, number, n, rel=rel)
            yield c
    for name, count in (("one", 1), ("many", 4)):
        c = Case(f"PIPE_ENV_OPND_1_STABLE_{name}", 13, first=-count - 1)
        c.send(-count - 1, 55, val=-9, reg=True, cond=True)
        c.hold(-count, -1)
        c.send(0, 58, val=5, reg=True, r26=0)
        c.operands[1] = {"r26_i": 0}
        c.req(2, 3, 55, val=-9)
        c.req(5, 6, 58, 1, val=5)
        yield c
    for name, length in (("four", 4), ("many", 7)):
        c, _ = canceled(f"PIPE_ENV_QUIESCE_1_RESET_LEN_{name}", 48, rel=True, start=2,
                        req_end=2, reset_at=5, reset_len=length)
        yield c
