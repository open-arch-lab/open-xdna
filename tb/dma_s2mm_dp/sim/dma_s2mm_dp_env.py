"""Per-cycle checks for the S2MM data path input contracts."""

from collections import deque


class Environment:
    def __init__(self, ports):
        self.ports = ports
        self.cycle = 0
        self.initialized = False
        self.writes = deque()
        self.held_word = None

    def check(self, inputs, outputs):
        """Return the rules broken this cycle, including due responses on reset."""
        broken = set()
        segment = inputs["seg_i"]
        stream = inputs["in_i"]
        response = inputs["mem_rsp_i"]
        reset = not inputs["rst_n"]

        if segment["valid"] and not 1 <= segment["len"] <= 4 - segment["lane"]:
            broken.add("S2DP_ENV_SEG")

        if not reset:
            if self.held_word is not None and stream != self.held_word:
                broken.add("HS_HOLD")
            # HS_NO_WAIT is observable given the source's independent offer.
            # A low valid alone cannot distinguish an empty source from waiting.
            offer = getattr(self.ports, "stream_offer", None)
            if offer is not None and offer and not stream["tvalid"]:
                broken.add("HS_NO_WAIT")

        if self.initialized:
            if response["gnt"] and not outputs["mem_req_o"]["req"]:
                broken.add("S2DP_ENV_MEM")
            # Retire before accepting, so a new grant cannot complete at age zero.
            if response["wdone"]:
                if not self.writes or not 1 <= self.cycle - self.writes.popleft() <= 8:
                    broken.add("S2DP_ENV_MEM")
            if self.writes and self.cycle - self.writes[0] >= 8:
                broken.add("S2DP_ENV_MEM")
            if response["gnt"]:
                self.writes.append(self.cycle)

        if reset:
            self.initialized = True
            self.writes.clear()
        self.held_word = None
        if self.initialized and not reset and stream["tvalid"] and not outputs["in_ready_o"]:
            self.held_word = dict(stream)
        self.cycle += 1
        return broken
