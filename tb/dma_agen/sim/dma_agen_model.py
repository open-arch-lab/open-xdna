"""Cycle model for the address generator."""

WORD_ADDRESS_MASK = (1 << 14) - 1
INVALID_SEGMENT = dict(valid=0, row=None, lane=None, len=None, rec=None,
                       first=None, last=None)


class Model:
    def __init__(self, ports):
        self.zero_bd = ports.zero(ports.inputs["bd_i"])
        self.defined = False
        self._reset()

    def _reset(self):
        self.active = False
        self.words_sent = 0
        self.bd = self.zero_bd
        self.record = 0

    def _segment(self):
        bd = self.bd
        k = self.words_sent
        w0, w1 = bd["w0"], bd["w1"]

        # AGEN_ADDR: express k as indices in the enabled dimensions.
        i0, i1, i2 = k, 0, 0
        if w0:
            i1, i0 = divmod(k, w0)
            if w1:
                i2, i1 = divmod(i1, w1)
        address = (bd["addr"] + i0 * (bd["s0"] + 1)
                   + i1 * (bd["s1"] + 1) + i2 * (bd["s2"] + 1))
        row, lane = divmod(address & WORD_ADDRESS_MASK, 4)

        # AGEN_LEN: a non-unit inner stride forces a singleton.
        count = 1
        if bd["s0"] == 0:
            count = min(4 - lane, bd["len"] - k)
            if w0:
                count = min(count, w0 - i0)

        # AGEN_SEG: describe the current segment before the clock edge.
        return dict(valid=1, row=row, lane=lane, len=count, rec=self.record,
                    first=int(k == 0), last=int(k + count == bd["len"]))

    def comb(self, inputs):
        """Compute the current output without changing state."""
        if not self.defined:
            return {}
        if self.active and inputs["run_i"]:
            return {"seg_o": self._segment()}
        return {"seg_o": dict(INVALID_SEGMENT)}

    def step(self, inputs):
        """Apply state updates in their priority order."""
        if not inputs["rst_n"]:
            self._reset()
            self.defined = True
        elif inputs["clr_i"]:  # AGEN_CLR
            self.active = False
        elif inputs["load_i"]:  # AGEN_LOAD
            self.active = True
            self.bd = self.zero_bd | inputs["bd_i"]
            self.record = inputs["rec_i"] & 3
            self.words_sent = 0
        elif self.active and inputs["run_i"] and inputs["seg_ready_i"]:
            # AGEN_STEP, including the transfer rate in AGEN_RATE.
            segment = self._segment()
            self.words_sent += segment["len"]
            if segment["last"]:
                self.active = False
