"""Cycle model of ct_lockq. The input sampling table is in README.md."""

from collections import deque
from dataclasses import dataclass


@dataclass
class Entry:
    serial: int
    lock_id: int
    release: bool
    val: int
    position: int = 2
    done: bool = False

    @property
    def direction(self):
        return self.lock_id >> 4


class Model:
    def __init__(self, ports):
        self.depth = ports.params["LOCK_Q_DEPTH"]
        self.rel = ports.names["OXD_LOCK_REL"]
        self.acq = ports.names["OXD_LOCK_ACQ"]
        self.defined = False

    def comb(self, inputs):
        """Give all defined fields from the state at the opening of the cycle."""
        if not self.defined:
            return {}
        requests = [{"req": 0, "id": None, "op": None, "val": None, "tag": None}
                    for _ in range(4)]
        if self.requesting:
            entry = self.queue[0]
            requests[entry.direction] = {
                "req": 1, "id": entry.lock_id & 15,
                "op": self.rel if entry.release else self.acq,
                "val": entry.val, "tag": entry.serial & 15,
            }
        e8 = self.in_flight[7]
        stalled = e8 is not None and not e8.release and not e8.done
        locked_e1 = self.e1 is not None and self.e1[1]["valid"]
        return {
            "lk_req_o": requests,
            "stall_o": (1 << e8.direction) if stalled else 0,
            "full_o": int(bool(locked_e1) and len(self.queue) == self.depth),
            "evt_unavail_o": self.event,
            "idle_o": int(not self.previous_request and
                          (self.previous_quiesce or (not self.queue and not locked_e1))),
        }

    def unavailable(self, entry):
        return entry.direction != 3 and not ((self.neighbors >> entry.direction) & 1)

    def step(self, inputs):
        """Update at the trailing edge, with queue decisions made before the shift."""
        if not inputs["rst_n"]:
            self.defined = True
            self.queue = deque()
            self.e1 = None
            self.in_flight = [None] * 11
            self.requesting = False
            self.previous_quiesce = False
            self.previous_request = False
            self.event = 0
            self.neighbors = inputs["nbr_i"]
            return
        if not self.defined:
            return

        self.neighbors = inputs["nbr_i"]
        self.previous_request = self.requesting
        self.previous_quiesce = bool(inputs["quiesce_i"])
        self.event = 0
        if self.queue:
            head = self.queue[0]
            if self.unavailable(head) or (self.requesting and
                                          inputs["lk_gnt_i"] & (1 << head.direction)):
                self.queue.popleft().done = True
                self.requesting = False
            elif not self.requesting:
                pending = inputs["st_pend_i"] >> (head.position - 2)
                self.requesting = not head.release or not pending

        if self.previous_quiesce:
            self.requesting = False

        pipe = inputs["pipe_i"]
        if pipe["step"]:
            for entry in self.queue:
                entry.position = min(entry.position + 1, 12)
            entry = None
            if self.e1 is not None:
                tag, ctl = self.e1
                if ctl["valid"] and (not ctl["cond"] or inputs["r26_i"]):
                    lock_id = inputs["a_i"] if ctl["id_reg"] else ctl["id"]
                    entry = Entry(tag, lock_id, bool(ctl["rel"]), inputs["b_i"])
                    self.queue.append(entry)
                    self.event = int(self.unavailable(entry))
            self.in_flight = [None, entry, *self.in_flight[1:10]]
            self.e1 = (pipe["seq"], dict(inputs["ctl_i"])) if pipe["iss"] else None
