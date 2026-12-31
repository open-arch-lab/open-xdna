"""Pin-level stimulus checks for dma_agen."""


class Environment:
    def __init__(self, ports):
        self.active = False
        self.waiting = False

    def check(self, inputs, outputs):
        """Check the inputs against state reconstructed from earlier pins."""
        broken = set()
        reset = not inputs["rst_n"]
        clear = inputs["clr_i"]
        load = inputs["load_i"]
        segment = outputs["seg_o"]

        # AGEN_ENV_LOAD uses activity at the start of the cycle.
        if load and (self.active or inputs["bd_i"]["bad"] or not inputs["bd_i"]["len"]):
            broken.add("AGEN_ENV_LOAD")

        # AGEN_ENV_RUN: check the hold across cycles without reset or clear.
        if self.waiting and not reset and not clear and not inputs["run_i"]:
            broken.add("AGEN_ENV_RUN")

        if reset or clear:
            self.active = False
        elif load:
            self.active = True
        elif segment["valid"] and inputs["seg_ready_i"] and segment["last"]:
            self.active = False
        self.waiting = not (reset or clear) and segment["valid"] and not inputs["seg_ready_i"]
        return broken
