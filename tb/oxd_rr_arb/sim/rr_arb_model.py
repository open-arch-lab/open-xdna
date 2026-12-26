"""Pin-only cycle model for oxd_rr_arb."""


class RRArbModel:
    def __init__(self, n):
        self.n = n
        self.ptr = 0
        self.defined = False
        self.poison = False

    def _pick(self, req):
        for off in range(self.n):
            idx = (self.ptr + off) % self.n
            if req >> idx & 1:
                return idx
        return None

    def comb(self, inputs):
        if not self.defined:
            return {"any_o": None, "gnt_o": None, "idx_o": None}
        req = inputs["req_i"]
        any_o = int(bool(req))
        if self.poison:
            return {"any_o": any_o, "gnt_o": None, "idx_o": None}
        idx = self._pick(req)
        return {"any_o": any_o, "gnt_o": 0 if idx is None else 1 << idx,
                "idx_o": idx}

    def step(self, inputs):
        req = inputs["req_i"]
        if not inputs["rst_n"]:
            self.ptr = 0
            self.poison = False
            self.defined = True
            return
        if self.poison:
            return
        idx = self._pick(req)
        if inputs["adv_i"] and idx is None:
            self.poison = True
        elif inputs["adv_i"] and idx is not None:
            self.ptr = (idx + 1) % self.n
