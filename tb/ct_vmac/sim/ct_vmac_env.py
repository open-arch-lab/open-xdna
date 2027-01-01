"""Check the controller and register reads at the ct_vmac boundary."""

from ct_vmac_model import LOW512, decode


class Environment:
    def __init__(self, ports):
        self.enabled = ports.params["TIER2"]
        self.seq = 0
        self.e = [None] * 4
        self.held = None

    def check_hold(self, inputs, broken):
        """PIPE_OPND_HOLD includes the release cycle. Idle read ports are free."""
        old, new = self.held, inputs
        before, after = old["op_i"], new["op_i"]
        e1, e3 = self.e[1], self.e[3]

        def operand(field, half=False):
            changed = before[field] ^ after[field]
            if half and changed >> 512:
                broken.add("VMAC_ENV_HIGH")
            if changed & (LOW512 if half else -1):
                broken.add("PIPE_ENV_OPND")

        if e1 and e1.name not in ("vmov.d", "vclr", "vclr.bm") and old["conf_i"] != new["conf_i"]:
            broken.add("PIPE_ENV_OPND")
        if e1 and e1.form:
            operand("vca", e1.form != "wide")
            operand("vcb")
            if e1.form != "dense":
                operand("vcq")
        if e3 and e3.acc1 is not None:
            operand("ac1", e3.bm)
        if e3 and e3.acc2 is not None:
            operand("ac2", e3.bm)
        if old["cr_i"]["fp_mask"] != new["cr_i"]["fp_mask"]:
            broken.add("PIPE_ENV_OPND")

    def check(self, inputs, outputs):
        broken = set()
        pipe, slot = inputs["pipe_i"], inputs["t2_i"]
        if not self.enabled and slot["vec_v"]:
            broken.add("VMAC_ENV_OFF")

        # PIPE_ENV_STEP, PIPE_ENV_CTL. Only the vec control word is consumed.
        ins = None
        if pipe["iss"]:
            if not pipe["step"] or pipe["seq"] != self.seq:
                broken.add("PIPE_ENV_STEP")
            if slot["vec_v"]:
                ins = decode(slot["vec"])
                if ins is None:
                    broken.add("PIPE_ENV_CTL")

        # PIPE_ENV_QUIESCE has no antecedent here. There is no quiesce_i,
        # tile_rst_n, idle_o or stall output, and tile reset can last one cycle.
        if not inputs["rst_n"]:
            self.seq = 0
            self.e = [None] * 4
            self.held = None
            return broken
        if self.held is not None:
            self.check_hold(inputs, broken)
        self.held = None if pipe["step"] else inputs
        if pipe["step"]:
            self.seq = (self.seq + pipe["iss"]) & 15
            self.e = [None, ins, self.e[1], self.e[2]]
        return broken
