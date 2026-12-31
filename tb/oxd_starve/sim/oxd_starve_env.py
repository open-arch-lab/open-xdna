"""Environment rules of oxd_starve for the stimulus, written from the spec."""


class Environment:
    DEFINED_AFTER = ("STARVE_ENV_SERVED",)      # rules after which the spec still defines every output

    def __init__(self, ports):
        self.ports = ports

    def check(self, inputs, outputs):
        """Return the names of the rules that the inputs of this cycle break."""
        broken = set()
        if inputs["rst_n"] and inputs["served_i"] and not inputs["wait_i"]:
            broken.add("STARVE_ENV_SERVED")
        return broken
