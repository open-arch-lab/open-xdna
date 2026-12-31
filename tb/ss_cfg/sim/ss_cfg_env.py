"""Environment rules of ss_cfg for the stimulus, written from the spec."""


class Environment:
    def __init__(self, ports):
        self.pending = None

    def check(self, inputs, outputs):
        """Check requests through the response cycle, except during reset."""
        broken = set()
        if not inputs["rst_n"]:
            self.pending = None
            return broken

        request = inputs["cfg_req_i"]
        address = inputs["cfg_addr_i"]
        if request and (not 0x3F000 <= address <= 0x3FFFF or address == 0x3FF30 or address & 3):
            broken.add("CFG_ENV_ADDR")

        # Read accesses must hold the write data too. Only an actual ack
        # releases the request, even if the response is late.
        payload = (inputs["cfg_we_i"], address, inputs["cfg_wdata_i"])
        if self.pending is not None:
            if not request or payload != self.pending:
                broken.add("CFG_ENV_HOLD")
            if outputs["cfg_ack_o"]:
                self.pending = None
        elif request and not outputs["cfg_ack_o"]:
            self.pending = payload
        return broken
