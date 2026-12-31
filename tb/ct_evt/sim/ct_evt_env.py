"""Check the configuration master against ct_evt §3 and §7."""

# ct_evt §2.2 request order and the child specs §2.3 and §3.
CFG_WINDOWS = ((0x34000, 0x1000), (0x31500, 0x100), (0x14000, 0x1000), (0x11000, 0x100))
CFG_FIELDS = ("cfg_we_i", "cfg_addr_i", "cfg_wdata_i")


class Environment:
    def __init__(self, ports):
        self.pending = [None] * len(CFG_WINDOWS)

    def check(self, inputs, outputs):
        """Check every lane through its actual response, including the response cycle."""
        if not inputs["rst_n"]:
            self.pending = [None] * len(CFG_WINDOWS)
            return set()

        broken = set()
        fields = tuple(inputs[name] for name in CFG_FIELDS)
        address = inputs["cfg_addr_i"]
        for lane, (base, size) in enumerate(CFG_WINDOWS):
            mask = 1 << lane
            req = inputs["cfg_req_i"] & mask
            ack = outputs["cfg_ack_o"] & mask
            previous = self.pending[lane]
            if req and (address & 3 or not base <= address < base + size):
                broken.add("CFG_ENV_ADDR")
            if previous is not None and (not req or previous != fields):
                broken.add("CFG_ENV_HOLD")
            if ack:
                self.pending[lane] = None
            elif previous is None and req:
                self.pending[lane] = fields
        return broken
