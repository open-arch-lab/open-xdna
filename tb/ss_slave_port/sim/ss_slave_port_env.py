"""Cycle checks on the upstream source, arbiter and join inputs."""


class Environment:
    def __init__(self, ports):
        self.ports = ports
        self.held = None
        self.grant = 0
        self.request = None
        self.release = False
        self.defined = False

    def check(self, inputs, outputs):
        broken = set()
        reset = not inputs["rst_n"]
        word = inputs["in_i"]
        grant = inputs["gnt_i"]
        taken = grant & inputs["arb_adv_i"]
        head = outputs["head_o"]
        cfg = inputs["cfg_i"]

        # HS_NO_WAIT is a dependency, not a bound on the duration of an idle
        # source. The source announces availability before looking at the sink.
        if getattr(self.ports, "source_pending", False) and not word["tvalid"]:
            broken.add("HS_NO_WAIT")
        payload = (word.get("tlast", 0), word.get("tdata", 0)) if word.get("tvalid") else None
        if self.held is not None and not reset and payload != self.held:
            broken.add("HS_HOLD")

        rising = grant & ~self.grant
        if grant.bit_count() > 1 or (self.request is not None and rising & ~self.request):
            broken.add("SSP_ENV_GNT")
        if self.defined and taken and not head["tvalid"]:
            broken.add("SSP_ENV_ADV")
        if self.grant and not reset:
            if (self.release and grant) or (not self.release and self.grant & ~grant):
                broken.add("SSP_ENV_REL")
        if inputs["circ_adv_i"] and (not cfg["en"] or cfg["pkt"]
                                     or (self.defined and not head["tvalid"])):
            broken.add("SSP_ENV_CIRC")

        # Reset cancels obligations across the edge. No old request can
        # generate a grant in the first cycle following that edge.
        if reset:
            self.defined = True
            self.request = self.grant = 0
            self.release = False
            self.held = None
        elif self.defined:
            self.request = outputs["req_o"]
            self.grant = grant
            self.release = bool(taken and head["tlast"])
            self.held = None if outputs["in_ready_o"] else payload
        return broken
