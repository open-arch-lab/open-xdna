"""Physical-cycle schedules for the second directed batch."""

from collections import defaultdict

from ct_lockq_stimulus import Lock, Packet, Stimulus


def release(number, val=1, *, cond=False, reg=False, r26=1, store=None):
    return Packet(Lock(number, val, True, cond, reg, r26), store)


def acquire(number, val=0, *, cond=False, reg=False, r26=1, store=None):
    return Packet(Lock(number, val, False, cond, reg, r26), store)


def control(number, *, rel=True, cond=False):
    return {"valid": 1, "rel": int(rel), "cond": int(cond), "id_reg": 0, "id": number}


def matches(values, pattern):
    for path, expected in pattern.items():
        actual = values
        for key in path:
            actual = actual[key]
        if actual != expected:
            return False
    return True


class Schedule:
    """An input timetable with hand-derived output intervals at physical cycle numbers."""

    def __init__(self, point, end, *, start=-1, neighbors=7):
        self.point, self.start, self.end, self.neighbors = point, start, end, neighbors
        self.issues, self.controls, self.operands, self.grants = {}, {}, {}, {}
        self.holds, self.resets, self.quiet = set(), set(), set()
        self.reset_steps = set()
        self.initial_registers, self.register_writes, self.register_reads = {}, {}, {}
        self.target_counts = {}
        self.outputs = defaultdict(dict)

    def issue(self, t, packet):
        self.issues[t] = packet

    def depart(self, first, *packets):
        """Issue packets one cycle before their consecutive E1 departures."""
        for t, packet in enumerate(packets, first - 1):
            self.issue(t, packet)

    def hold(self, first, last=None):
        self.holds.update(range(first, (first if last is None else last) + 1))

    def reset(self, first, last, *, step=False):
        self.resets.update(range(first, last + 1))
        if step:
            self.reset_steps.add(first)
        self.mark(first + 1, last + 1, idle_o=1)

    def quiesce(self, first, last):
        self.quiet.update(range(first, last + 1))

    def mark(self, first, last=None, **outputs):
        for t in range(first, (first if last is None else last) + 1):
            self.outputs[t].update({(name,): val for name, val in outputs.items()})

    def req(self, first, last, number, tag, *, rel=True, val=None, grant=True):
        """The named request is high for every cycle including its grant, when present."""
        direction, lock_id = divmod(number, 16)
        val = int(rel) if val is None else val
        for t in range(first, last + 1):
            self.outputs[t].update({("lk_req_o", direction, field): value
                                    for field, value in (("req", 1), ("id", lock_id),
                                                         ("tag", tag & 15), ("op", int(not rel)),
                                                         ("val", val & 127))})
        if grant:
            self.grant(last, number)

    def grant(self, t, number):
        self.grants[t] = 1 << (number // 16)

    def rows(self):
        """Expand the authored schedule to pin predicates, without consulting any DUT output."""
        stages = [None] * 11
        waits = [0] * 11
        seq = quiet_age = 0
        e1 = None
        for t in range(self.start, self.end + 1):
            reset, quiet = t in self.resets, t in self.quiet
            issue = t in self.issues
            step = not (reset or quiet or t in self.holds)
            assert not issue or step, (self.point, t)
            x = {("rst_n",): int(not reset), ("nbr_i",): self.neighbors,
                 ("quiesce_i",): int(quiet), ("lk_gnt_i",): self.grants.get(t, 0),
                 ("st_pend_i",): sum(1 << i for i, s in enumerate(stages[1:]) if s)}
            if not reset or t in self.reset_steps:
                x["pipe_i", "step"] = int(step or t in self.reset_steps)
                x["pipe_i", "iss"] = int(issue)
            packet = self.issues.get(t)
            if issue:
                x["pipe_i", "seq"] = seq
                x["ctl_i", "valid"] = int(packet.lock is not None)
                if packet.lock:
                    lock = packet.lock
                    x.update({("ctl_i", "rel"): int(lock.rel), ("ctl_i", "cond"): int(lock.cond),
                              ("ctl_i", "id_reg"): int(lock.id_reg)})
                    if not lock.id_reg:
                        x["ctl_i", "id"] = lock.lock_id
            if getattr(e1, "lock", None) is not None and not reset:
                lock = e1.lock
                x["b_i",] = lock.val & 127
                if lock.id_reg:
                    x["a_i",] = lock.lock_id
                if lock.cond:
                    x["r26_i",] = lock.r26
            x.update({("ctl_i", key): value for key, value in self.controls.get(t, {}).items()})
            x.update({(key,): value for key, value in self.operands.get(t, {}).items()})
            y = {("lk_req_o", d, "req"): 0 for d in range(4)}
            y.update({(name,): 0 for name in ("stall_o", "full_o", "evt_unavail_o")})
            y.update(self.outputs.get(t, {}))
            yield t, x, y

            if reset:
                stages, waits, seq, e1 = [None] * 11, [0] * 11, 0, None
            else:
                for i, store in enumerate(stages):
                    if store and store.access == i + 1:
                        if waits[i] == 0 and quiet_age < 2:
                            stages[i] = None
                        else:
                            waits[i] = max(0, waits[i] - 1)
                if step:
                    e1 = packet
                    store = packet.store if packet and packet.store and packet.store.available else None
                    stages = [store, *stages[:-1]]
                    waits = [store.delay if store else 0, *waits[:-1]]
                    seq = (seq + int(issue)) & 15
            quiet_age = quiet_age + 1 if quiet else 0

    def drive(self, ports, rng):
        s = Stimulus(ports, rng, self.target_counts)
        yield from s.hard_reset(4, neighbors=self.neighbors)
        yield from self.drive_rows(s)

    def drive_rows(self, s):
        registers = self.initial_registers.copy()
        writers = [()] * 11
        reads = {}
        for t, _, y in self.rows():
            # The target is an independent responder on these directed traces.
            # A zero postpones execution; a scheduled grant always follows a req.
            read_values = {pin: registers.get(reg, 0) & (127 if pin == "b_i" else 63 if pin == "a_i" else 1)
                           for pin, reg in reads.items()} if t not in self.resets else {}
            operands = {"lk_gnt_i": self.grants.get(t, 0)} | self.operands.get(t, {}) | read_values
            want = {path[0] if len(path) == 1 else path: val for path, val in y.items()}
            yield from s.beat(self.issues.get(t), advance=t not in self.holds,
                              rst=t in self.resets, quiesce=t in self.quiet,
                              service=False, ready=False, operands=operands,
                              d_control=self.controls.get(t), want=want,
                              reset_pipe={"step": 1, "iss": 0, "seq": 0} if t in self.reset_steps else None)
            if t in self.resets:
                registers, writers, reads = {}, [()] * 11, {}
            elif s.last_inputs["pipe_i"]["step"]:
                # E1 has already read this cycle. Later updates overwrite older
                # stage candidates, so a same-cycle collision keeps the youngest.
                for stage in range(11, 0, -1):
                    for write_stage, register, value in writers[stage-1]:
                        if stage == write_stage:
                            registers[register] = value
                writers = [self.register_writes.get(t, ()), *writers[:-1]]
                reads = self.register_reads.get(t, {})
