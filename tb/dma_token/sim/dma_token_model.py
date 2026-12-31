"""Cycle-by-cycle reference model for dma_token."""


class Model:
    def __init__(self, ports):
        self.defined = False
        self.pending = 0
        self.controller_id = 0

    def comb(self, inputs):
        """Expose the current state and the same-cycle handshake."""
        if not self.defined:
            return {}

        # DTOK_WORD: the packet is one word, including odd parity in bit 31.
        word = 0
        if self.pending:
            word = (
                (inputs["col_i"] << 21)
                | (inputs["row_i"] << 16)
                | (inputs["ch_i"] << 9)
                | (inputs["mm2s_i"] << 8)
                | self.controller_id
            )
            parity = 1 ^ (word.bit_count() & 1)
            word |= parity << 31

        return {
            "tok_o": {"tvalid": self.pending, "tlast": self.pending, "tdata": word},
            "pend_o": self.pending,                           # DTOK_PEND
            "done_o": self.pending & inputs["tok_ready_i"],   # DTOK_DONE
        }

    def step(self, inputs):
        """Apply DTOK_PEND at the rising edge that ends the cycle."""
        if not inputs["rst_n"]:
            self.defined = True
            self.pending = 0
            self.controller_id = 0
        elif inputs["set_i"]:
            self.pending = 1
            self.controller_id = inputs["cid_i"]
        elif self.pending and inputs["tok_ready_i"]:
            self.pending = 0
