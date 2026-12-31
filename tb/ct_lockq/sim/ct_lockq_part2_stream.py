"""Fixed-seed mixed lock/store sequence and its port coverage predicate."""

from collections import deque

from ct_lockq_part2_cycles import Schedule, acquire, matches, release
from ct_lockq_stimulus import Lock, Packet, Stimulus, Store

POINT = "LKQ_ENQ_1_MIXED_LONG_TRACE"
START = 10


def stream():
    x = 0x1a2b3c4d
    for k in range(128):
        lock = Lock((x >> 8) & 63, ((x >> 16) & 63)-31, bool(x & 1), bool(x & 2), False, (x >> 2) & 1)
        packet = Packet(lock, Store() if x & (1 << 23) else None)
        delay = 1 + (x >> 25) % (7 if lock.rel else 33)
        yield packet, bool(x & (1 << 24)), (k+3) & 15, delay
        x = (1664525*x + 1013904223) & 0xffffffff


def plan():
    slots, requests = [], []
    for packet, bubble, tag, delay in stream():
        if bubble:
            slots.append(None)
        slots.append(packet)
        lock = packet.lock
        if (not lock.cond or lock.r26) and lock.lock_id // 16 != 1:
            requests.append((lock, tag, delay))
    return slots, requests


def preamble():
    c = Schedule(POINT, START-1, neighbors=5)
    c.depart(0, release(48), acquire(19), acquire(34))
    c.mark(2, evt_unavail_o=1)
    c.req(2, 3, 48, 0)
    c.req(6, 7, 34, 2, rel=False)
    return c


def request_fields(lock, tag):
    direction, number = divmod(lock.lock_id, 16)
    return {("lk_req_o", direction, key): value for key, value in
            (("req", 1), ("id", number), ("op", int(not lock.rel)), ("val", lock.val & 127), ("tag", tag))}


def anchors(offset):
    """The first real slots are issue, issue, bubble. E8 is reached after eight steps."""
    checked = {}
    if 3 <= offset <= 10:
        checked.update(request_fields(Lock(60, 12, True), 3))
    if 11 <= offset <= 34:
        checked["stall_o",] = 8
    if 12 <= offset <= 34:
        checked.update(request_fields(Lock(49, 13), 4))
    if offset in (2, 11, 35):
        checked.update({("lk_req_o", d, "req"): 0 for d in range(4)})
    if offset in (10, 35):
        checked["stall_o",] = 0
    return checked


def drive(ports, rng):
    s = Stimulus(ports, rng)
    yield from s.hard_reset(4, neighbors=5)
    yield from preamble().drive_rows(s)
    slots, requests = plan()
    inflight = iter(requests)
    slot = 0
    paused = False
    deadline = None
    direction = 0
    for offset in range(8000):
        current = ports.current()
        if deadline is None and any(req["req"] for req in current["lk_req_o"]):
            lock, _, delay = next(inflight)
            deadline, direction = offset + delay, lock.lock_id // 16
        grant = 1 << direction if offset == deadline else 0
        if slot == len(slots) and current["idle_o"]:
            break

        can_step = s.can_advance()
        pause = can_step and slot < len(slots) and slot % 11 in (2, 6) and not paused
        packet = slots[slot] if slot < len(slots) else None
        want = {key[0] if len(key) == 1 else key: val for key, val in anchors(offset).items()}
        yield from s.beat(packet, advance=not pause, service=False, ready=False,
                          operands={"lk_gnt_i": grant}, want=want or None)
        if grant:
            deadline = None
        if s.last_inputs["pipe_i"]["step"] and slot < len(slots):
            slot += 1
            paused = False
        elif pause:
            paused = True
    else:
        raise AssertionError("fixed-seed stream did not drain")

    tail = Schedule(POINT, 13, start=0, neighbors=5)
    tail.issue(0, release(63))
    tail.mark(0, idle_o=1)
    tail.req(3, 4, 63, 3)
    tail.mark(6, 13, idle_o=1)
    yield from tail.drive_rows(s)


def covered(cycles):
    rows = tuple(preamble().rows())
    if len(cycles) < 4 + len(rows) + 14 or any(beat["in"]["rst_n"] for beat in cycles[:4]):
        return False
    if not all(matches(beat["in"], x) and matches(beat["out"], y)
               for beat, (_, x, y) in zip(cycles[4:], rows)):
        return False

    slots, requests = plan()
    expected_requests = deque(requests)
    slot = 0
    paused = False
    deadline = None
    active = direction = None
    seq = 3
    e1 = None
    expected_event = False
    stages = (False,) * 4
    tail = cycles[-14:]
    for offset, beat in enumerate(cycles[4+len(rows):-14]):
        x, y = beat["in"], beat["out"]
        if not x["rst_n"] or x["quiesce_i"] or x["nbr_i"] != 5 or not matches(y, anchors(offset)):
            return False
        if x["st_pend_i"] != sum(1 << i for i, pending in enumerate(stages) if pending):
            return False
        if y["evt_unavail_o"] != expected_event:
            return False

        # Every actual request interval matches the next eligible issued lock.
        # The delay, the same-cycle grant and the mandatory gap are all observed.
        reqs = [d for d, value in enumerate(y["lk_req_o"]) if value["req"]]
        if active is None and reqs:
            if not expected_requests or len(reqs) != 1:
                return False
            active, tag, delay = expected_requests.popleft()
            direction = active.lock_id // 16
            deadline = offset + delay
        expected_grant = 1 << direction if offset == deadline else 0
        if x["lk_gnt_i"] != expected_grant:
            return False
        if active is not None:
            if reqs != [direction] or not matches(y, request_fields(active, tag)):
                return False
            if expected_grant:
                active, deadline = None, None
                if any(value["req"] for value in cycles[4+len(rows)+offset+1]["out"]["lk_req_o"]):
                    return False

        # Slot advancement, including a pause that does not consume a slot.
        can_step = not (y["stall_o"] or y["full_o"])
        pause = can_step and slot < len(slots) and slot % 11 in (2, 6) and not paused
        step = can_step and not pause
        packet = slots[slot] if slot < len(slots) else None
        if x["pipe_i"]["step"] != step or x["pipe_i"]["iss"] != (step and packet is not None):
            return False
        if step and packet:
            lock = packet.lock
            if (x["pipe_i"]["seq"] != seq or not matches(x, {
                ("ctl_i", "valid"): 1, ("ctl_i", "id"): lock.lock_id, ("ctl_i", "id_reg"): 0,
                ("ctl_i", "rel"): int(lock.rel), ("ctl_i", "cond"): int(lock.cond),
            })):
                return False
            seq = (seq+1) & 15
        lock = e1.lock if e1 else None
        if lock and (x["b_i"] != lock.val & 127 or (lock.cond and x["r26_i"] != lock.r26)):
            return False
        expected_event = bool(step and lock and (not lock.cond or lock.r26) and lock.lock_id // 16 == 1)
        # An E5 store completes on its first access cycle even during a pause.
        stages = (bool(e1 and e1.store), *stages[:3]) if step else (*stages[:3], False)
        if step:
            e1 = packet
            if slot < len(slots):
                slot += 1
            paused = False
        elif pause:
            paused = True

    if slot != len(slots) or active is not None or expected_requests:
        return False
    tail_req = request_fields(Lock(63, 1, True), 3)
    for t, beat in enumerate(tail):
        x, y = beat["in"], beat["out"]
        if (not x["rst_n"] or x["quiesce_i"] or x["nbr_i"] != 5 or not x["pipe_i"]["step"] or
                x["pipe_i"]["iss"] != (t == 0) or x["lk_gnt_i"] != (8 if t == 4 else 0)):
            return False
        if t == 0 and not (y["idle_o"] and x["pipe_i"]["seq"] == 3 and matches(x, {
            ("ctl_i", "valid"): 1, ("ctl_i", "rel"): 1, ("ctl_i", "cond"): 0,
            ("ctl_i", "id_reg"): 0, ("ctl_i", "id"): 63,
        })):
            return False
        if t == 1 and x["b_i"] != 1:
            return False
        want = {("lk_req_o", d, "req"): 0 for d in range(4)}
        want.update({("stall_o",): 0, ("full_o",): 0, ("evt_unavail_o",): 0})
        if t in (3, 4):
            want.update(tail_req)
        if t >= 6:
            want["idle_o",] = 1
        if not matches(y, want):
            return False
    return True
