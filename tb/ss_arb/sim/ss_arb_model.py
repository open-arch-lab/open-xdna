"""Cycle model of the packet arbiter."""


class Model:
    def __init__(self, ports):
        self.num_slaves = ports.params["NUM_S"]
        self.defined = False
        self.owner = None
        self.msel = 0
        self.pointer = 0

    def comb(self, inputs):
        """Evaluate the current cycle without changing the registers."""
        if not self.defined:
            return {}

        # SARB_WORD: the granted head is copied as a whole, even when invalid.
        if self.owner is None:
            word = {"tvalid": 0, "tlast": None, "tdata": None}
        else:
            word = dict(inputs["head_i"][self.owner])

        # SARB_OUT and SARB_ADV
        grant = 0 if self.owner is None else 1 << self.owner
        return {
            "gnt_o": grant,
            "msel_o": self.msel,
            "word_o": word,
            "adv_o": int(bool(word["tvalid"] and inputs["sub_ready_i"])),
        }

    def step(self, inputs):
        """Apply the synchronous reset or take the edge ending the cycle."""
        if not inputs["rst_n"]:
            self.defined = True
            self.owner = None
            self.msel = 0
            self.pointer = 0
            return

        # SARB_HOLD and SARB_REL: a busy cycle cannot adopt any new request,
        # including the cycle that consumes the tail (SARB_GAP).
        if self.owner is not None:
            head = inputs["head_i"][self.owner]
            if head["tvalid"] and inputs["sub_ready_i"] and head["tlast"]:
                self.owner = None
            return

        # SARB_PICK: scan once from the pointer. Advancing past the winner
        # means a persistent request will be reached before any port repeats
        # (SARB_FAIR).
        for offset in range(self.num_slaves):
            slave = (self.pointer + offset) % self.num_slaves
            if inputs["req_i"] & (1 << slave):
                self.owner = slave
                self.msel = inputs["msel_i"][slave]
                self.pointer = (slave + 1) % self.num_slaves
                break
