"""Pin-only cycle model for oxd_starve."""


class StarveModel:
    def __init__(self, limit):
        self.limit = limit
        self.count = 0
        self.defined = False

    def comb(self, inputs):
        if not self.defined:
            return {"force_o": None}
        return {"force_o": int(self.count == self.limit)}

    def step(self, inputs):
        if not inputs["rst_n"]:
            self.count = 0
            self.defined = True
        elif not inputs["wait_i"] or inputs["served_i"]:
            self.count = 0
        elif self.count < self.limit:
            self.count += 1
