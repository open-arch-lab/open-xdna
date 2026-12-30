"""Reference model of oxd_starve, written from the spec."""


class Model:
    def __init__(self, ports):
        self.ports = ports
        self.params = ports.params
        self.limit = ports.params["LIMIT"]
        self.count = 0
        self.defined = False    # no output is defined before the first reset

    def comb(self, inputs):
        """Return the expected outputs of this cycle. Leave out the undefined ones."""
        if not self.defined:
            return {}
        return {"force_o": int(self.count == self.limit)}

    def step(self, inputs):
        """Take the clock edge at the end of this cycle."""
        if not any(inputs[name] for name in self.ports.resets):
            self.defined = True
            self.count = 0
        elif not inputs["wait_i"] or inputs["served_i"]:
            self.count = 0
        elif self.count < self.limit:
            self.count += 1
