"""Short, hand-timed checks of the scoreboard before the randomized stream."""

import random

from ct_lockq_stimulus import Lock, Packet, Stimulus, Store


def outputs(direction=None, lock_id=0, op=0, val=0, tag=0, *, stall=0, full=0, event=0, idle=0):
    want = {("lk_req_o", d, "req"): int(d == direction) for d in range(4)}
    if direction is not None:
        want.update({("lk_req_o", direction, name): value for name, value in
                     (("id", lock_id), ("op", op), ("val", val), ("tag", tag))})
    return want | {"stall_o": stall, "full_o": full, "evt_unavail_o": event, "idle_o": idle}


def immediate_and_gap(s):
    yield from s.hard_reset()
    yield from s.beat(Packet(Lock(54, 63, id_reg=True)), want=outputs(idle=1))  # t0: issue
    yield from s.beat(Packet(Lock(49, -64, rel=True)), want=outputs())           # t1: enqueue
    yield from s.beat(Packet(Lock(23, -1, cond=True, r26=0)), want=outputs())    # t2: head ready
    acq = outputs(3, 6, 1, 63, 0)
    rel = outputs(3, 1, 0, 64, 1)
    yield from s.beat(want=acq)                                                 # t3: ACQ request
    yield from s.beat(want=acq)                                                 # t4: ACQ grant
    yield from s.beat(want=outputs())                                           # t5: REL head ready
    yield from s.beat(want=rel)                                                 # t6: REL request
    yield from s.beat(want=rel)                                                 # t7: REL grant
    yield from s.beat(want=outputs())                                           # t8: ACQ at E8
    yield from s.beat(want=outputs(idle=1))                                     # t9: idle


def wait_for_store(s):
    yield from s.hard_reset()
    yield from s.beat(Packet(Lock(50, -1, rel=True), Store(delay=2)), want=outputs(idle=1))
    for _ in range(8):
        yield from s.beat(want=outputs())  # t1..8: store completes at t7, ready at t8
    rel = outputs(3, 2, 0, 127, 0)
    yield from s.beat(want=rel)            # t9: request
    yield from s.beat(want=rel)            # t10: grant
    yield from s.beat(want=outputs())     # t11: last beat with prior request
    yield from s.beat(want=outputs(idle=1))


def hold_and_quiesce(s, quiesce_at=None):
    yield from s.hard_reset()
    yield from s.beat(Packet(Lock(57, 1, cond=True)), want=outputs(idle=1), ready=False)
    for _ in range(2):
        yield from s.beat(ready=False, want=outputs())
    acq = outputs(3, 9, 1, 1, 0)
    waiting = outputs(3, 9, 1, 1, 0, stall=8)
    for _ in range(5):
        yield from s.beat(ready=False, want=acq)  # t3..7: request before E8
    yield from s.beat(want=waiting)             # t8: E8 stalls, peer release updates lock
    yield from s.beat(want=waiting, quiesce=quiesce_at == 9)  # t9: peer executes
    if quiesce_at == 9:
        yield from s.beat(quiesce=True, want=outputs(stall=8))          # t10: ignored grant
        yield from s.beat(quiesce=True, want=outputs(stall=8, idle=1))  # t11: still at E8
        yield from s.hard_reset(4, quiesce=True, want=outputs(stall=8, idle=1))
    elif quiesce_at == 10:
        yield from s.beat(quiesce=True, want=waiting)            # t10: grant with quiesce
        yield from s.beat(quiesce=True, want=outputs())          # t11: E8 has completed
        yield from s.beat(quiesce=True, want=outputs(idle=1))
        yield from s.hard_reset(4, quiesce=True, want=outputs(idle=1))
        yield from s.beat(quiesce=True, want=outputs(idle=1))    # rst_n may rise before quiesce falls
    else:
        yield from s.beat(want=waiting)  # t10: completion is visible after this beat
        yield from s.beat(want=outputs())
        yield from s.hard_reset(want=outputs(idle=1))
    yield from s.beat(want=outputs(idle=1))


def missing_neighbor(s, direction):
    yield from s.hard_reset()
    rel = Packet(Lock(48, rel=True))
    yield from s.beat(rel, want=outputs(idle=1))
    yield from s.beat(Packet(Lock((direction << 4) | 5)), want=outputs())
    yield from s.beat(advance=False, want=outputs())         # t2: missing lock held in E1
    yield from s.beat(rel, want=outputs(3))                  # t3: missing lock leaves E1
    yield from s.beat(want=outputs(3, event=1))              # t4: first release is granted
    yield from s.beat(want=outputs())                        # t5: missing lock completes
    yield from s.beat(want=outputs())                        # t6: second release becomes ready
    yield from s.beat(want=outputs(3, tag=2))                # t7: second release requests
    yield from s.beat(want=outputs(3, tag=2))                # t8: grant
    yield from s.beat(want=outputs())                        # t9: gap after the grant
    yield from s.beat(want=outputs(idle=1))                  # t10: missing lock in E8, no stall


def full_queue(s, depth, reset_while_full):
    yield from s.hard_reset()
    yield from s.beat(Packet(Lock(48, rel=True)), want=outputs(idle=1))
    for t in range(1, depth + 1):
        packet = Packet(Lock(49, rel=True)) if t < depth else Packet(Lock(50, cond=True, r26=0))
        yield from s.beat(packet, service=False, want=outputs(3) if t >= 3 else outputs())
    if reset_while_full:
        yield from s.hard_reset(want=outputs(3, full=1))
        yield from s.beat(want=outputs(idle=1))  # old grant may arrive here after the reset
        return
    for _ in range(depth + 1, 13):
        # Eight competing ports win at t3..10. Head executes t11 and is granted t12.
        yield from s.beat(service=False, want=outputs(3, full=1))
    yield from s.hard_reset(want=outputs())  # t13: space visible, all requests low
    yield from s.beat(want=outputs(idle=1))


def younger_store_after_exit(s):
    yield from s.hard_reset()
    yield from s.beat(Packet(Lock(48, rel=True)), want=outputs(idle=1))
    yield from s.beat(Packet(Lock(49, rel=True)), want=outputs())
    yield from s.beat(Packet(store=Store(11, delay=2)), want=outputs())
    for _ in range(10):
        yield from s.beat(service=False, want=outputs(3))  # t3..12: old head holds
    yield from s.beat(want=outputs())              # t13: new head has left E11
    yield from s.beat(want=outputs(3, 1, tag=1))   # t14: younger E11 store cannot block
    yield from s.beat(want=outputs(3, 1, tag=1))
    yield from s.beat(want=outputs())
    yield from s.beat(want=outputs(idle=1))


def wrap_and_immediate(s, direction):
    yield from s.hard_reset()
    for _ in range(16):
        yield from s.beat(Packet(), want=outputs(idle=1))
        yield from s.beat(want=outputs(idle=1))
    yield from s.beat(Packet(Lock((direction << 4) | 7)), want=outputs(idle=1))
    for _ in range(2):
        yield from s.beat(want=outputs())
    acq = outputs(direction, 7, 1)
    yield from s.beat(want=acq)
    yield from s.beat(want=acq)
    yield from s.beat(want=outputs())
    for _ in range(4):
        yield from s.beat(want=outputs(idle=1))


def examples(ports):
    rng = random.Random(8)

    def source(counts=None):
        return Stimulus(ports, rng, counts)

    yield from immediate_and_gap(source({54: 63}))
    yield from wait_for_store(source())
    yield from younger_store_after_exit(source())
    for quiesce_at in (None, 9, 10):
        yield from hold_and_quiesce(source(), quiesce_at)
    for direction in range(3):
        if not ports.nbr & (1 << direction):
            yield from missing_neighbor(source(), direction)
        else:
            yield from wrap_and_immediate(source(), direction)
    depth = ports.params["LOCK_Q_DEPTH"]
    yield from full_queue(source(), depth, True)
    yield from full_queue(source(), depth, False)
