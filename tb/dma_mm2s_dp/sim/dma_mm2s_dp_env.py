"""Check the external protocols at each clock edge."""

from collections import deque
from dataclasses import dataclass


@dataclass
class Segment:
    words_left: int
    requested: bool = False
    returned: bool = False


class Environment:
    def __init__(self, ports):
        self.previous_rst = None
        self.coordinates = None
        self.cycle = 0
        self._clear_transactions()

    def _clear_transactions(self):
        self.loaded = {}
        self.discarded = set()
        self.slots = deque()
        self.reads = deque()

    def check(self, inputs, outputs):
        """Return rule names for input violations visible on this beat."""
        t = self.cycle
        self.cycle += 1
        reset = not inputs["rst_n"]
        coords = (inputs["col_i"], inputs["row_i"])
        broken = set()
        if self.previous_rst and coords != self.coordinates:
            broken.add("M2DP_ENV_STATIC")
        defined = self.previous_rst is not None
        if defined or reset:
            self.previous_rst = inputs["rst_n"]
            self.coordinates = coords
        if not defined:
            return broken

        seg = inputs["seg_i"]
        flush = inputs["flush_i"]
        if not flush and outputs["idle_o"]:
            self.discarded.clear()
        done_rec = outputs["strm_rec_o"] if outputs["strm_done_o"] else None

        # M2DP_ENV_SEG: the originating load precedes the valid segment.
        if seg["valid"] and (not 1 <= seg["len"] <= 4 or seg["lane"] + seg["len"] > 4
                             or seg["rec"] not in self.loaded):
            broken.add("M2DP_ENV_SEG")
        if inputs["load_i"]:
            rec = inputs["load_rec_i"]
            if rec != done_rec and (rec in self.loaded or rec in self.discarded):
                broken.add("M2DP_ENV_SEG")

        # M2DP_ENV_CLOSE: track occupied slots, including ones already read.
        if inputs["close_i"] and self.slots:
            broken.add("M2DP_ENV_CLOSE")
        head = self.slots[0] if self.slots else None
        take_word = (head is not None and head.returned and not flush and not inputs["close_i"]
                     and (not outputs["out_o"]["tvalid"] or inputs["out_ready_i"]))

        # M2DP_ENV_MEM: handle returns before grants to enforce the minimum
        # delay. Check the oldest deadline even on the first reset beat.
        rsp = inputs["mem_rsp_i"]
        if rsp["rvalid"]:
            if not self.reads:
                broken.add("M2DP_ENV_MEM")
            else:
                accepted, slot = self.reads.popleft()
                if not 1 <= t - accepted <= 8:
                    broken.add("M2DP_ENV_MEM")
                if slot is not None:
                    slot.returned = True
        if self.reads and t - self.reads[0][0] >= 8:
            broken.add("M2DP_ENV_MEM")
        if rsp["gnt"]:
            if not outputs["mem_req_o"]["req"]:
                broken.add("M2DP_ENV_MEM")
            else:
                slot = next((item for item in self.slots if not item.requested), None)
                if slot is not None:
                    slot.requested = True
                self.reads.append((t, slot))

        if reset:
            self._clear_transactions()
            return broken

        if take_word:
            head.words_left -= 1
            if not head.words_left:
                self.slots.popleft()
        if seg["valid"] and outputs["seg_ready_o"]:
            header = seg["first"] and self.loaded.get(seg["rec"], 0)
            self.slots.append(Segment(seg["len"] + int(header)))

        if done_rec is not None:
            self.loaded.pop(done_rec, None)
            self.discarded.discard(done_rec)
        if inputs["load_i"]:
            self.loaded[inputs["load_rec_i"]] = inputs["bd_i"]["pkt"]
        if flush:
            self.discarded.update(self.loaded)
            self.loaded.clear()
            self.slots.clear()
            self.reads = deque((accepted, None) for accepted, _ in self.reads)
        return broken
