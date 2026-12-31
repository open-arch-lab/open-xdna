"""Physical-cycle schedules and pin predicates for the first directed batch."""

from collections import defaultdict

from ct_lockq_stimulus import Lock, Packet, Stimulus

DIRECTIONS = ("south", "west", "north", "local")


def lock(number, *, rel=True, val=None, cond=False, reg=False, r26=1, store=None):
    return Packet(Lock(number, int(rel) if val is None else val, rel, cond, reg, r26), store)


def matches(actual, expected):
    for path, value in expected.items():
        got = actual
        for key in path:
            got = got[key]
        if got != value:
            return False
    return True


class Case:
    """A hand schedule. All indices denote physical cycles, including reset and hold."""

    def __init__(self, name, end, *, first=-1, nbr=7):
        self.name, self.first, self.end, self.nbr = name, first, end, nbr
        self.points = (name,)
        self.issues, self.controls, self.operands, self.grants = {}, {}, {}, {}
        self.counts, self.target = {}, {}
        self.holds, self.resets, self.quiet = set(), set(), set()
        self.ready = set()
        self.pending = {}
        self.expected = defaultdict(dict)
        self.reset_pipe = set()
        self.neighbors = {}
        self.writes = {}
        self.rf_reads = set()

    def send(self, t, number, **fields):
        packet = lock(number, **fields)
        self.issues[t] = packet
        return packet

    def hold(self, first, last):
        self.holds.update(range(first, last + 1))

    def reset(self, first, cycles=4, *, pipe_zero=False):
        beats = range(first, first + cycles)
        self.resets.update(beats)
        if pipe_zero:
            self.reset_pipe.update(beats)
        self.mark(first + 1, first + cycles, idle_o=1)

    def quiesce(self, first, last):
        self.quiet.update(range(first, last + 1))

    def mark(self, first, last=None, **expect):
        for t in range(first, first + 1 if last is None else last + 1):
            self.expected[t].update({(name,): val for name, val in expect.items()})

    def req(self, first, last, number, tag=0, *, rel=True, val=None, grant=True):
        d, low = divmod(number, 16)
        val = int(rel) if val is None else val
        req = {("lk_req_o", d, key): value for key, value in
               (("req", 1), ("id", low), ("op", int(not rel)), ("val", val & 127), ("tag", tag & 15))}
        for t in range(first, last + 1):
            self.expected[t].update(req)
        if grant:
            self.grants[last] = 1 << d

    def pend(self, first, stages):
        for t, e in enumerate(stages, first):
            self.pending[t] = self.pending.get(t, 0) | (1 << (e - 2))

    def pins(self):
        """Pin patterns derived from the written schedule, with no DUT state or labels."""
        e1 = None
        seq = 0
        nbr = self.nbr
        for t in range(self.first, self.end + 1):
            nbr = self.neighbors.get(t, nbr)
            rst = t in self.resets
            advancing = not (rst or t in self.holds or t in self.quiet)
            issuing = t in self.issues
            assert not issuing or advancing, (self.name, t)
            packet = self.issues.get(t)
            x = {
                ("rst_n",): int(not rst), ("nbr_i",): nbr,
                ("quiesce_i",): int(t in self.quiet),
                ("lk_gnt_i",): self.grants.get(t, 0), ("st_pend_i",): self.pending.get(t, 0),
            }
            if not rst or t in self.reset_pipe:
                x.update({("pipe_i", "step"): int(advancing), ("pipe_i", "iss"): int(issuing)})
            if issuing:
                x["pipe_i", "seq"] = seq
                lk = packet.lock
                x["ctl_i", "valid"] = int(lk is not None)
                if lk:
                    x.update({("ctl_i", "rel"): int(lk.rel), ("ctl_i", "cond"): int(lk.cond),
                              ("ctl_i", "id_reg"): int(lk.id_reg)})
                    if not lk.id_reg:
                        x["ctl_i", "id"] = lk.lock_id
            if not rst and e1 is not None and e1.lock is not None:
                lk = e1.lock
                x["b_i",] = lk.val & 127
                if lk.id_reg:
                    x["a_i",] = lk.lock_id
                if lk.cond:
                    x["r26_i",] = lk.r26
            for field, v in self.controls.get(t, {}).items():
                x["ctl_i", field] = v
            x.update({(n,): v for n, v in self.operands.get(t, {}).items()})
            y = {(n,): 0 for n in ("stall_o", "full_o", "evt_unavail_o")}
            y.update({("lk_req_o", d, "req"): 0 for d in range(4)})
            y.update(self.expected.get(t, {}))
            if rst:
                seq, e1 = 0, None
            elif advancing:
                e1 = packet
                seq = (seq + int(issuing)) & 15
            yield t, x, y

    def drive(self, ports, rng):
        s = Stimulus(ports, rng, self.counts)
        yield from s.hard_reset(4, neighbors=self.nbr)
        writes = [None] * 11
        r26 = 0
        for t, _, y in self.pins():
            if t in self.target:
                for lock_id, val in self.target[t].items():
                    s.peer.counts[lock_id >> 4][lock_id & 15] = val
            if t in self.neighbors:
                ports.nbr = self.neighbors[t]
            want = {path[0] if len(path) == 1 else path: val for path, val in y.items()}
            operands = self.operands.get(t, {})
            if t in self.rf_reads:
                operands = operands | {"r26_i": r26}
            yield from s.beat(
                self.issues.get(t), advance=t not in self.holds, rst=t in self.resets,
                quiesce=t in self.quiet, service=t + 1 in self.grants, ready=t in self.ready,
                d_control=self.controls.get(t), operands=operands,
                reset_pipe={"step": 0, "iss": 0, "seq": 0} if t in self.reset_pipe else None,
                want=want,
            )
            if t in self.resets:
                r26 = 0
                writes = [None] * 11
            elif s.last_inputs["pipe_i"]["step"]:
                # A write changes the value only after the read in the advancing beat.
                r26 = next((write[1] for e, write in enumerate(writes, 1)
                            if write is not None and write[0] == e), r26)
                writes = [self.writes.get(t), *writes[:-1]]
