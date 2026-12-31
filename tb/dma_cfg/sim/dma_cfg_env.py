"""Configuration initiator obligations from the shared conventions."""

FIRST_ADDR = 0x1D200
LAST_ADDR = 0x1DFFC
CFG_FIELDS = ("cfg_we_i", "cfg_addr_i", "cfg_wdata_i")


class Environment:
    def __init__(self, ports):
        self.pending = None

    def check(self, inputs, outputs):
        """Return the environment rules broken on this cycle."""
        # CFG_ENV_HOLD explicitly exempts reset, including a coincident response.
        if not inputs["rst_n"]:
            self.pending = None
            return set()

        broken = set()
        request = inputs["cfg_req_i"]
        acknowledge = outputs["cfg_ack_o"]
        payload = tuple(inputs[name] for name in CFG_FIELDS)
        address = inputs["cfg_addr_i"]

        # CFG_ENV_ADDR applies to every active request, including the response cycle.
        if request and (not FIRST_ADDR <= address <= LAST_ADDR or address & 3):
            broken.add("CFG_ENV_ADDR")

        # CFG_ENV_HOLD starts at acceptance and includes the actual response cycle.
        if self.pending is not None:
            if not request or payload != self.pending:
                broken.add("CFG_ENV_HOLD")
            if acknowledge:
                self.pending = None
        elif request and not acknowledge:
            self.pending = payload
        return broken
