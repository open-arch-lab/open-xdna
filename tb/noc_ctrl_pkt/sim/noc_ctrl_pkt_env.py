"""Cycle checks for the sources and the two sides of the register interface."""

STATUS = 0x3ff30


def check_offers(inputs, available):
    """HS_NO_WAIT at the source. A pin trace alone cannot distinguish a bubble
    from waiting for ready. Compare with offers scheduled without seeing ready.
    """
    words = [inputs["in_i"], *inputs["tok_i"]]
    if inputs["rst_n"] and [w["tvalid"] for w in words] != available:
        raise AssertionError("HS_NO_WAIT: stream valid differs from the scheduled offer")


class Environment:
    def __init__(self, ports):
        self.location = None
        self.held = {}
        self.config = None
        self.access_pending = False

    def check(self, inputs, outputs):
        broken = set()
        reset = not inputs["rst_n"]

        # Static inputs may change only after a reset edge, including on entry
        # to a new reset sequence if the preceding cycle was itself in reset.
        location = inputs["col_i"], inputs["row_i"]
        if self.location is not None and location != self.location:
            broken.add("STATIC_INPUT")
        self.location = None if reset else location

        # CPKT_ENV_ACC, CFG_ACK. Check the first reset cycle before cancelling
        # the outstanding request. No finite response deadline is specified.
        if inputs["acc_ack_i"] and not self.access_pending:
            broken.add("CPKT_ENV_ACC")
        self.access_pending = (not reset and not inputs["acc_ack_i"]
                               and (self.access_pending or outputs["acc_req_o"]))

        if reset:
            self.held.clear()
            self.config = None
            return broken

        # HS_HOLD applies independently to all five senders, including TLAST.
        for channel, word in enumerate([inputs["in_i"], *inputs["tok_i"]]):
            ready = (outputs["in_ready_o"] if channel == 0
                     else outputs["tok_ready_o"] >> (channel - 1) & 1)
            if channel in self.held and word != self.held[channel]:
                broken.add("HS_HOLD")
            if word["tvalid"] and not ready:
                self.held[channel] = dict(word)
            else:
                self.held.pop(channel, None)

        # CFG_ENV_ADDR restricts the master's address range, even though the
        # local decoder needs only 12 bits. Hold read write-data too, through ACK.
        request = inputs["cfg_req_i"]
        fields = inputs["cfg_we_i"], inputs["cfg_addr_i"], inputs["cfg_wdata_i"]
        if request and inputs["cfg_addr_i"] != STATUS:
            broken.add("CFG_ENV_ADDR")
        if self.config is not None and (not request or self.config != fields):
            broken.add("CFG_ENV_HOLD")
        if outputs["cfg_ack_o"]:
            self.config = None
        elif request and self.config is None:
            self.config = fields
        return broken
