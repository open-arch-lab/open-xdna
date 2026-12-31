"""Check the arbiter's input assumptions against the observed handshake."""


class Environment:
    def __init__(self, ports):
        self.defined = False
        self.pending_words = {}

    def check(self, inputs, outputs):
        broken = set()
        if self.defined:
            grants = outputs["gnt_o"]
            # SARB_ENV_REQ applies even on a later synchronous reset cycle.
            if inputs["req_i"] & grants:
                broken.add("SARB_ENV_REQ")

            # SARB_ENV_HOLD: an unconsumed word can be hidden. It must return
            # with the same payload while the grant lasts, unless reset.
            held = {}
            if inputs["rst_n"]:
                for slave, head in enumerate(inputs["head_i"]):
                    if not grants & (1 << slave):
                        continue
                    pending = self.pending_words.get(slave)
                    if head["tvalid"]:
                        payload = (head["tlast"], head["tdata"])
                        if pending is not None and payload != pending:
                            broken.add("SARB_ENV_HOLD")
                        if outputs["adv_o"]:
                            pending = None
                        elif pending is None:
                            pending = payload
                    if pending is not None:
                        held[slave] = pending
            self.pending_words = held
        if not inputs["rst_n"]:
            self.defined = True
        return broken
