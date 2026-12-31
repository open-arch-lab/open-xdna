"""One cycle of registered port events for each selector of ss_evt."""


def port_events(inputs, selection):
    """Sample the word and the matching ready bit on the same side of the switch."""
    if selection["mst"]:
        words, ready = inputs["m_word_i"], inputs["m_ready_i"]
    else:
        words, ready = inputs["s_word_i"], inputs["s_ready_i"]

    index = selection["idx"]
    if index >= len(words):
        # SEVT_NONE: even idle is clear for a port that does not exist.
        return dict(idle=0, running=0, stalled=0, tlast=0)

    # SEVT_OUT: a packet end counts only when the word transfers.
    word = words[index]
    valid = word["tvalid"]
    accepted = (ready >> index) & 1
    running = valid & accepted
    return dict(
        idle=int(not valid),
        running=running,
        stalled=valid & (1 - accepted),
        tlast=running & word["tlast"],
    )


class Model:
    def __init__(self, ports):
        self.events = None    # Undefined through the first reset cycle.

    def comb(self, inputs):
        """SEVT_OUT: only the previous edge can affect the current outputs."""
        return {"evt_o": self.events}

    def step(self, inputs):
        """Synchronous reset overrides all eight selections at this edge."""
        if not inputs["rst_n"]:
            self.events = [dict(idle=0, running=0, stalled=0, tlast=0) for _ in inputs["sel_i"]]
        elif self.events is not None:
            self.events = [port_events(inputs, selection) for selection in inputs["sel_i"]]
