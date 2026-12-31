"""Environment rules of dma_token for the stimulus, written from the spec."""


STATIC_INPUTS = ("col_i", "row_i", "mm2s_i", "ch_i")


class Environment:
    def __init__(self, ports):
        self.seen_reset = False
        self.previous_was_reset = False
        self.previous_static = None

    def check(self, inputs, outputs):
        """Return the names of the rules that the inputs of this cycle break.

        Called once per cycle, in order. outputs are the actual outputs of this cycle.
        """
        broken = set()
        if inputs["set_i"] and outputs["pend_o"]:
            broken.add("DTOK_ENV_SET")

        static = tuple(inputs[name] for name in STATIC_INPUTS)
        if self.seen_reset and not self.previous_was_reset and static != self.previous_static:
            broken.add("DTOK_ENV_STATIC")
        self.previous_static = static
        self.previous_was_reset = not inputs["rst_n"]
        self.seen_reset |= self.previous_was_reset
        return broken
