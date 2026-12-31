"""Check the BD store's input assumptions at the pins."""

CFG_FIRST = 0x1D000
CFG_LAST = 0x1D1FF


def cfg_payload(inputs):
    return (inputs["cfg_we_i"], inputs["cfg_addr_i"], inputs["cfg_wdata_i"])


class Environment:
    def __init__(self, ports):
        self.waiting = 0
        self.ids = ()
        self.cfg_pending = None

    def check(self, inputs, outputs):
        """Return the named assumptions broken by this cycle's inputs."""
        broken = set()

        # BDST_ENV_REQ: dropping req withdraws the request. Keeping it preserves its ID.
        req = inputs["req_i"]
        ids = inputs["id_i"]
        held = self.waiting & req
        if any(held & (1 << c) and bd != ids[c] for c, bd in enumerate(self.ids)):
            broken.add("BDST_ENV_REQ")
        if not inputs["rst_n"]:
            self.waiting = 0
            self.cfg_pending = None
            return broken
        self.waiting = req & ~outputs["gnt_o"]
        self.ids = tuple(ids)

        # CFG_ENV_ADDR applies even on the acknowledgement cycle.
        cfg_req = inputs["cfg_req_i"]
        payload = cfg_payload(inputs)
        address = inputs["cfg_addr_i"]
        if cfg_req and (not CFG_FIRST <= address <= CFG_LAST or address & 3):
            broken.add("CFG_ENV_ADDR")

        # CFG_ENV_HOLD starts at acceptance and includes the acknowledgement cycle.
        if self.cfg_pending is not None and (not cfg_req or payload != self.cfg_pending):
            broken.add("CFG_ENV_HOLD")
        if outputs["cfg_ack_o"]:
            self.cfg_pending = None
        elif cfg_req and self.cfg_pending is None:
            self.cfg_pending = payload
        return broken
