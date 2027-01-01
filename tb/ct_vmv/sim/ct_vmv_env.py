"""Check the environment at the pins, before attributing a failure to ct_vmv."""

from ct_vmv_model import decode, mask


def operands(ins, inputs):
    """PIPE_OPND_HOLD on the E1 operands of section 4.1, excluding idle buses.

    CR and r29 have fixed read addresses. Other operands require a reader.
    Ignore padding above an operand and fields intended for other units.
    """
    sop, vec = inputs["sop_i"], inputs["op_i"]
    values = {"cr": inputs["cr_i"], "r29": sop["r29"]}
    if ins is None:
        return values
    fields = ins.fields
    if "src_w" in fields:
        values["a"] = vec["mva"] & mask(256)
    if "a" in fields or "src_bm" in fields:
        values["a"] = vec["mva"] & mask(512)
    if "b" in fields:
        values["b"] = vec["mvb"]
    if "s" in fields:
        values["s"] = sop["s1"]
    if ins.scalar_source() is not None:
        pair = "l" in fields or ("sel" in fields and ins.form.size == 0)
        values["vp"] = sop["vp"] & mask(64 if pair else 32)
    return values


class Environment:
    def __init__(self, ports):
        self.enabled = ports.params["TIER2"]
        self.seq = 0
        self.e1 = None
        self.held = None

    def check(self, inputs, outputs):
        broken = set()
        pipe, slot = inputs["pipe_i"], inputs["t2_i"]
        if not self.enabled and slot["mv_v"]:
            broken.add("VMV_ENV_OFF")

        # PIPE_ENV_STEP, PIPE_ISS, PIPE_SEQ. No stall or quiesce input
        # constrains step here. PIPE_ENV_QUIESCE has no applicable signals.
        issued = None
        if pipe["iss"]:
            if not pipe["step"] or pipe["seq"] != self.seq:
                broken.add("PIPE_ENV_STEP")
            # PIPE_ENV_CTL, DEC_T2: only mv belongs to this unit.
            if slot["mv_v"]:
                issued = decode(slot["mv"])
                if issued is None:
                    broken.add("PIPE_ENV_CTL")

        if not inputs["rst_n"]:
            self.seq = 0
            self.e1 = self.held = None
            return broken

        # PIPE_ENV_OPND. Two reads of the same register agree, including
        # the implicit r29 index and the upper word of l6.
        current = operands(self.e1, inputs)
        if self.held is not None and self.held != current:
            broken.add("PIPE_ENV_OPND")
        if self.e1:
            fields = self.e1.fields
            if "a" in fields and fields["a"] == fields.get("b") and current["a"] != current["b"]:
                broken.add("PIPE_ENV_OPND")
            if self.e1.scalar_source() == 29 and current["vp"] != current["r29"]:
                broken.add("PIPE_ENV_OPND")
            if fields.get("l") == 6 and current["vp"] >> 32 != current["r29"]:
                broken.add("PIPE_ENV_OPND")

        if pipe["step"]:
            self.seq = (self.seq + pipe["iss"]) & 15
            self.e1 = issued
            self.held = None
        else:
            self.held = current
        return broken
