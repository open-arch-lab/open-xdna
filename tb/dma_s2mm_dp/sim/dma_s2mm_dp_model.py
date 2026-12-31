"""Cycle model for the S2MM data path."""

from collections import deque
from dataclasses import dataclass, field


@dataclass
class Slot:
    row: int
    lane: int
    length: int
    record: int
    first: int
    words: list = field(default_factory=list)

    @property
    def full(self):
        return len(self.words) >= self.length


class Model:
    def __init__(self, ports):
        self.rows = ports.params["DMA_ROWS"]
        self.defined = False
        self.reset()

    def reset(self):
        self.slots = deque()
        self.outstanding = deque()
        self.count = 0
        self.in_ready = 0

    def request(self):
        # S2DP_REQ, S2DP_NO_PARTIAL: only the oldest, complete slot can write.
        # S2DP_VALID: we follows req. The test entry masks undefined fields.
        if not self.slots or not self.slots[0].full:
            return dict(req=0, we=0, addr=0, wmask=0, wdata=0)

        slot = self.slots[0]
        mask = 0
        data = 0
        for lane, word in enumerate(slot.words[:slot.length], start=slot.lane):
            mask |= 1 << lane
            data |= word << (32 * lane)
        return dict(req=1, we=1, addr=slot.row & 0xfff, wmask=mask, wdata=data)

    def comb(self, inputs):
        """Return pre-edge outputs without changing state."""
        if not self.defined:
            return {}

        stream_valid = bool(inputs["in_i"]["tvalid"])
        done = bool(inputs["mem_rsp_i"]["wdone"])
        has_space = len(self.slots) < self.rows
        # S2DP_DONE: the response is combinational, its record is from the FIFO.
        record = self.outstanding[0] if done and self.outstanding else None
        return {
            "seg_ready_o": int(has_space),  # S2DP_ALLOC
            "in_ready_o": self.in_ready,  # S2DP_READY
            "mem_req_o": self.request(),  # S2DP_REQ
            "seg_done_o": int(done),
            "seg_rec_o": record,
            "idle_o": int(not self.slots and not self.outstanding),  # S2DP_IDLE
            "count_o": self.count,  # S2DP_COUNT
            "starve_o": int(self.in_ready and not stream_valid),  # S2DP_STALL
            "blocked_o": int(stream_valid and not self.in_ready and not has_space
                             and all(slot.full for slot in self.slots)),  # S2DP_STALL
        }

    def step(self, inputs):
        """Apply the independent events at the closing edge of this cycle."""
        if not inputs["rst_n"]:
            self.reset()
            self.defined = True
            return

        segment = inputs["seg_i"]
        stream = inputs["in_i"]
        response = inputs["mem_rsp_i"]
        allocate = segment["valid"] and len(self.slots) < self.rows
        grant = bool(response["gnt"] and self.slots and self.slots[0].full)

        # S2DP_FILL, S2DP_ORDER: before allocation, fill the oldest partial slot.
        if stream["tvalid"] and self.in_ready:
            slot = next((slot for slot in self.slots if not slot.full), None)
            if slot is not None:
                # S2DP_COUNT: the first word of a new BD restarts the count.
                if slot.first and not slot.words:
                    self.count = 1
                else:
                    self.count = (self.count + 1) & 0x3fff
                slot.words.append(stream["tdata"] & 0xffffffff)

        # S2DP_ALLOC: a same-cycle grant does not affect the allocation decision.
        if allocate:
            self.slots.append(Slot(segment["row"], segment["lane"], segment["len"],
                                   segment["rec"] & 3, segment["first"]))

        # S2DP_FREE and S2DP_DONE: keep records after their slots are released.
        if grant:
            self.outstanding.append(self.slots.popleft().record)
        if response["wdone"] and self.outstanding:
            self.outstanding.popleft()

        # S2DP_FLUSH: discard slots and count after the events, preserving writes.
        if inputs["flush_i"]:
            self.slots.clear()
            self.count = 0

        # S2DP_READY and S2DP_RATE: readiness is registered from the next slots.
        self.in_ready = int(any(not slot.full for slot in self.slots))
