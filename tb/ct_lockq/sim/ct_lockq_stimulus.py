"""Packet-based stimulus. Each yielded beat accepts the actual outputs of that beat."""

import os
import random
from dataclasses import dataclass

from ports import Ports


class LockQPorts(Ports):
    """The current neighbor mask and the registered DUT outputs at the start of a beat."""

    def __init__(self, current):
        super().__init__("ct_lockq")
        self.current = current
        default_nbr = (int(os.environ.get("SEED", "1234"), 0) + 3) & 7
        self.nbr = int(os.environ.get("LKQ_NBR", str(default_nbr)), 0)
        if not 0 <= self.nbr <= 7:
            raise ValueError("LKQ_NBR must be in 0..7")

    def idle(self, **values):
        return super().idle(**({"nbr_i": self.nbr} | values))

    def noise(self, rng, **values):
        return super().noise(rng, **({"nbr_i": self.nbr} | values))


def reset(ports, rng, cycles=1):
    """Isolated reset beats with no in-flight store or grant. Use hard_reset in a stream."""
    return [ports.noise(rng, rst_n=0, st_pend_i=0, lk_gnt_i=0, quiesce_i=0)
            for _ in range(cycles)]


@dataclass(frozen=True)
class Lock:
    lock_id: int
    val: int = 0
    rel: bool = False
    cond: bool = False
    id_reg: bool = False
    r26: int = 1

    def __post_init__(self):
        if not 0 <= self.lock_id < 64 or not -64 <= self.val <= 63 or self.r26 not in (0, 1):
            raise ValueError("expected a 6-bit lock ID, signed 7-bit val and a 1-bit r26")


@dataclass(frozen=True)
class Store:
    access: int = 5
    delay: int = 0
    available: bool = True

    def __post_init__(self):
        if self.access not in (5, 7, 11) or self.delay < 0:
            raise ValueError("store access must be E5, E7 or E11 and delay must be nonnegative")


@dataclass(frozen=True)
class Packet:
    lock: Lock | None = None
    store: Store | None = None


@dataclass(eq=False)
class InFlight:
    packet: Packet
    remaining: int
    pending: bool


class LockPeer:
    """One ct_lock request port per direction with optional competing traffic."""

    def __init__(self, acq, rel, counts=None):
        self.acq, self.rel = acq, rel
        self.counts = [[0] * 16 for _ in range(4)]
        for lock_id, value in (counts or {}).items():
            self.counts[lock_id >> 4][lock_id & 15] = value
        self.done = [False] * 4
        self.losses = [0] * 4
        self.grant = 0

    def observe(self, requests, service, ready):
        """Execute at most once per held request, delivering a registered grant."""
        self.grant = 0
        for d, req in enumerate(requests):
            if not req["req"]:
                self.done[d] = False
                self.losses[d] = 0
                continue
            if self.done[d]:
                continue
            lock_id, op = req["id"], req["op"]
            val = req["val"] if req["val"] < 64 else req["val"] - 128
            count = self.counts[d][lock_id]
            if op == self.rel:
                result = (count + val) % 64
            elif op == self.acq and val >= 0 and count == val:
                result = count
            elif op == self.acq and val < 0 and count + val >= 0:
                result = count + val
            else:
                if op == self.acq and ready and val != -64:
                    # An external release sets up the condition for the following beat.
                    self.counts[d][lock_id] = abs(val)
                continue
            if not service and self.losses[d] < 8:
                # Another port wins with a zero increment. Round robin bounds the wait.
                self.losses[d] += 1
                continue
            self.counts[d][lock_id] = result
            self.done[d] = True
            self.grant |= 1 << d


class Stimulus:
    def __init__(self, ports, rng, counts=None):
        self.ports, self.rng = ports, rng
        self.peer = LockPeer(ports.names["OXD_LOCK_ACQ"], ports.names["OXD_LOCK_REL"], counts)
        self.stages = [None] * 11
        self.last_issue = None
        self.seq = 0
        self.started = False
        self.quiesce_age = 0

    def store_completes(self, e, slot):
        return (slot is not None and slot.pending and e == slot.packet.store.access and
                slot.remaining == 0 and self.quiesce_age < 2)

    def can_advance(self, quiesce=False):
        outputs = self.ports.current()
        return not (quiesce or outputs["stall_o"] or outputs["full_o"] or any(
            slot is not None and slot.pending and slot.packet.store.access == e
            and not self.store_completes(e, slot)
            for e, slot in enumerate(self.stages, 1)
        ))

    def beat(self, packet=None, *, advance=True, rst=False, quiesce=False,
             service=True, ready=True, want=None, d_control=None, operands=None, reset_pipe=None):
        """Drive one beat. want annotates this beat. packet is offered when advancing."""
        rng = self.rng
        step = not rst and advance and self.can_advance(quiesce)
        issue = step and packet is not None
        pend = sum(1 << i for i, slot in enumerate(self.stages[1:])
                   if slot is not None and slot.pending)
        values = self.ports.noise(rng, rst_n=int(not rst), st_pend_i=pend,
                                  quiesce_i=int(quiesce), lk_gnt_i=self.peer.grant)
        if rst and reset_pipe is not None:
            values["pipe_i"] = reset_pipe
        if not rst:
            values["pipe_i"] = {"step": int(step), "iss": int(issue),
                                "seq": self.seq if issue else rng.randrange(16)}
        if issue:
            lock = packet.lock
            values["ctl_i"]["valid"] = int(lock is not None)
            if lock is not None:
                values["ctl_i"].update(rel=int(lock.rel), cond=int(lock.cond), id_reg=int(lock.id_reg))
                if not lock.id_reg:
                    values["ctl_i"]["id"] = lock.lock_id
        slot = self.stages[0]
        if not rst and slot is not None and slot.packet.lock is not None:
            lock = slot.packet.lock
            values["b_i"] = lock.val & 127
            if lock.id_reg:
                values["a_i"] = lock.lock_id
            if lock.cond:
                values["r26_i"] = lock.r26

        if d_control is not None:
            values["ctl_i"].update(d_control)
        if operands is not None:
            values.update(operands)
        out = yield values if want is None else (values, want)
        if self.started:
            self.peer.observe(out["lk_req_o"], service, ready)
        self.started = True
        self.last_inputs = values
        if rst:
            self.stages = [None] * 11
            self.last_issue = None
            self.seq = 0
        else:
            for e, slot in enumerate(self.stages, 1):
                if self.store_completes(e, slot):
                    slot.pending = False
                elif slot is not None and slot.pending and e == slot.packet.store.access:
                    slot.remaining = max(0, slot.remaining - 1)
            if step:
                incoming = None
                if issue:
                    store = packet.store
                    incoming = InFlight(packet, store.delay if store else 0,
                                        bool(store and store.available))
                    self.last_issue = incoming
                    self.seq = (self.seq + 1) & 15
                self.stages = [incoming, *self.stages[:-1]]
                batch = [slot for e, slot in enumerate(self.stages, 1)
                         if slot is not None and slot.packet.store is not None and
                         slot.packet.store.access == e + 1]
                for slot in batch[1:]:
                    slot.pending = False
        self.quiesce_age = self.quiesce_age + 1 if quiesce else 0
        return out

    def hard_reset(self, cycles=1, *, quiesce=False, want=None, neighbors=None):
        """Keep the peer live. Apply a new neighbor mask after the last reset beat."""
        for n in range(cycles):
            out = yield from self.beat(rst=True, quiesce=quiesce, want=want if n == 0 else None)
        if neighbors is not None:
            self.ports.nbr = neighbors
        return out

    def soft_reset(self, cycles=4):
        """Wait for the registered idle indication and then reset for at least four beats."""
        if cycles < 4:
            raise ValueError("soft reset requires at least four reset beats")
        yield from self.beat(quiesce=True)
        for _ in range(16):
            out = yield from self.beat(quiesce=True)
            if out["idle_o"]:
                return (yield from self.hard_reset(cycles, quiesce=True))
        raise AssertionError("soft reset did not reach idle")

    def issue(self, packet, *, want=None, limit=256, **policy):
        """Wait for and drive one issue beat. want is compared on the issue beat."""
        for _ in range(limit):
            if self.can_advance():
                return (yield from self.beat(packet, want=want, **policy))
            yield from self.beat(**policy)
        raise AssertionError("packet could not issue")

    def stall_at(self, stage, cycles, *, want=None, **policy):
        """Hold the last issued packet at stage. want is compared on the first held beat."""
        target = self.last_issue
        if target is None or not 1 <= stage <= 11 or cycles < 1:
            raise ValueError("stall_at requires an issued packet, an E stage and a positive count")
        for _ in range(256):
            if self.stages[stage - 1] is target:
                break
            yield from self.beat(**policy)
        else:
            raise AssertionError(f"packet did not reach E{stage}")
        for n in range(cycles):
            out = yield from self.beat(advance=False, want=want if n == 0 else None, **policy)
        return out

    def until_grant(self, *, want=None, limit=256, **policy):
        """Wait through the next incoming grant. want is compared on the grant beat."""
        for _ in range(limit):
            if self.peer.grant:
                return (yield from self.beat(want=want, **policy))
            yield from self.beat(**policy)
        raise AssertionError("lock request did not receive a grant")

    def access(self, packet, *, want=None, **policy):
        """Issue an isolated lock packet and wait for its grant."""
        yield from self.issue(packet, **policy)
        return (yield from self.until_grant(want=want, **policy))


def random_packet(rng, lock_rate, release_rate):
    lock = None
    if rng.random() < lock_rate:
        lock = Lock(rng.randrange(64), rng.randrange(-64, 64), rng.random() < release_rate,
                    bool(rng.getrandbits(1)), bool(rng.getrandbits(1)), rng.getrandbits(1))
    store = None
    if rng.random() < 0.33:
        store = Store(rng.choice((5, 5, 7, 11)), rng.choice((0, 0, 0, 1, 2, 6)),
                      rng.random() < 0.9)
    return Packet(lock, store)


def random_trace(ports, rng):
    """Mix independently bursty issue and service with stalls and both kinds of reset."""
    from ct_lockq_examples import examples

    yield from examples(ports)
    source = Stimulus(ports, rng)
    yield from source.hard_reset()
    packet = None
    freeze = 0
    issue_change = service_change = 0
    for cycle in range(14000):
        if cycle == issue_change:
            issue_rate, lock_rate, release_rate = rng.choice((
                (0.99, 0.99, 0.90), (0.93, 0.94, 0.55), (0.48, 0.54, 0.27)))
            issue_change += rng.randrange(19, 103)
        if cycle == service_change:
            service_rate, ready_rate = rng.choice(((0.97, 0.95), (0.50, 0.65), (0.09, 0.06)))
            service_change += rng.randrange(23, 113)
        if rng.random() < 0.012:
            packet = None
            yield from source.hard_reset(neighbors=rng.randrange(8))
            continue
        if rng.random() < 0.009:
            packet = None
            yield from source.soft_reset(rng.choice((4, 4, 5, 7)))
            yield from source.beat(advance=False)
            continue
        if not freeze and rng.random() < 0.12:
            freeze = rng.choice((1, 1, 2, 3, 8))
        if packet is None and rng.random() < issue_rate:
            packet = random_packet(rng, lock_rate, release_rate)
        seq = source.seq
        yield from source.beat(packet, advance=not freeze, service=rng.random() < service_rate,
                               ready=rng.random() < ready_rate)
        if seq != source.seq:
            packet = None
        freeze = max(0, freeze - 1)
    yield from source.hard_reset()
    # Consume the possible trailing grant before another trace supplies isolated reset inputs.
    yield from source.beat(advance=False)


class Violation(dict):
    """A single deliberately illegal beat. The monitor must find exactly rule."""

    def __init__(self, rule, values):
        super().__init__(values)
        self.rule = rule


def violations(ports):
    """Each sequence breaks one observable assumption, then restores state with reset."""
    rng = random.Random(2)

    def pipe(step=0, iss=0, seq=0):
        return {"step": step, "iss": iss, "seq": seq}

    def idle(**values):
        return ports.noise(rng, **({"pipe_i": pipe(), "st_pend_i": 0,
                                    "lk_gnt_i": 0, "quiesce_i": 0} | values))

    lock = {"valid": 1, "rel": 1, "cond": 0, "id_reg": 0, "id": 48}
    issue = idle(pipe_i=pipe(1, 1), ctl_i=lock)
    hold = idle(b_i=0)
    cases = {
        "LKQ_ENV_GNT": ([], idle(lk_gnt_i=1)),
        "LKQ_ENV_PEND": ([], idle(st_pend_i=1)),
        "PIPE_ENV_STEP": ([], idle(pipe_i=pipe(iss=1))),
        "PIPE_ENV_OPND": ([issue, hold], dict(hold, b_i=1, pipe_i=pipe(1))),
        "PIPE_ENV_QUIESCE": ([idle(quiesce_i=1)], idle()),
    }
    traces = {rule: reset(ports, rng) + prefix + [Violation(rule, beat), idle()] +
              reset(ports, rng) + [idle()] for rule, (prefix, beat) in cases.items()}
    changed = ports.nbr ^ 1
    traces["LKQ_ENV_NBR"] = (reset(ports, rng) + [idle()] +
        [Violation("LKQ_ENV_NBR", idle(nbr_i=changed)), idle(nbr_i=changed),
         dict(reset(ports, rng)[0], nbr_i=changed), idle()])
    traces["PIPE_ENV_CTL"] = (
        "DEC_IDLE permits any unused fields with valid=0. DEC_LOCK and the ISA lock "
        "encoding permit both ID sources and all four operation forms; immediate IDs "
        "fill all six bits and the register form leaves id unused."
    )
    return traces
