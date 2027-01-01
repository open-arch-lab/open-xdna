"""Input constraints for ct_mov, checked from the port history."""

from ct_mov_model import ADD, CNTR, CR, DC, DJ, DN, IMM, M, NOP, P, R, REG, S, SPC, SR, WORD, operand

# DEC_SREG and ISA 2.2.1. CORE_ID is a source only.
SOURCES = {
    R: range(32), P: range(8), M: range(8), DN: range(8), DJ: range(8),
    DC: range(8), S: range(4), SPC: (0, 2, 4, 6, 8, 10, 12), CR: range(12), SR: range(10),
}
DESTINATIONS = SOURCES | {SPC: (0, 2, 4, 8, 10, 12)}
MOVA_DESTINATIONS = {k: SOURCES[k] for k in (R, P, M, DN, DJ, DC)} | {SPC: (10,)}


def allowed(reg, choices):
    return reg["idx"] in choices.get(reg["cls"], ())


def decoded(mv, mova):
    """PIPE_ENV_CTL. Ignore every unused field as specified in DEC_IDLE and DEC_MOV."""
    if mova["valid"] and not allowed(mova["dst"], MOVA_DESTINATIONS):
        return False
    op = mv["op"]
    if op == NOP:
        return True
    dst = mv["dst"]
    if not allowed(dst, DESTINATIONS):
        return False
    if op == REG:
        return (allowed(mv["src"], SOURCES) and 0 <= mv["dly"] <= 6
                and (mv["dly"] == 0 or dst["cls"] == R))
    if op == IMM:
        return True  # movxm can supply all 32 bits.
    if op == ADD:
        imm = mv["imm"] & WORD
        return mv["src"]["cls"] == R and (imm <= 31 or imm >= 0xffffffe0)
    if op == CNTR:
        return dst["cls"] == R and dst["idx"] in range(16, 32, 2)
    return False


def extended(src, data):
    """MOV_SRC / RFS_EXT. Check only the E1 source actually read from the scalar file."""
    cls = src["cls"]
    if cls in (M, DJ):
        return data < 0x80000 or data >= 0xfff80000
    if cls in (P, DN, DC) or (cls == SPC and src["idx"] in (2, 4, 12)):
        return data < 1 << 20
    if cls == S:
        return data < 1 << 6
    return True


class Environment:
    def __init__(self, ports):
        self.seq = 0
        self.e1 = self.e2 = None
        self.held = None
        self.tier2 = ports.params.get("TIER2", 1)

    def vector_ok(self, low, high):
        """MOV_ENV_VX. An issued NOP is a real packet, unlike a bubble."""
        if not low["we"]:
            return not high["we"]
        if not self.tier2 or self.e2 is None:
            return False
        if self.e2["op"] == REG and self.e2["dly"] == 1:
            return False
        if low["stg"] != 2 or not allowed(low["dst"], DESTINATIONS):
            return False
        if not high["we"]:
            return True
        dst = low["dst"]
        return (high["stg"] == 2 and dst["cls"] == R and dst["idx"] % 2 == 0
                and high["dst"] == dict(cls=R, idx=dst["idx"] + 1))

    def check(self, inputs, outputs):
        broken = set()
        pipe = inputs["pipe_i"]
        if pipe["iss"]:
            # PIPE_ENV_STEP / PIPE_SEQ. There is no stall output on ct_mov.
            if not pipe["step"] or pipe["seq"] != self.seq:
                broken.add("PIPE_ENV_STEP")
            if not decoded(inputs["ctl_i"], inputs["mova_i"]):
                broken.add("PIPE_ENV_CTL")
        if not self.vector_ok(*inputs["vx_i"]):
            broken.add("MOV_ENV_VX")

        # PIPE_ENV_OPND / PIPE_OPND_HOLD includes the first advancing cycle.
        # Neither the live timer nor unused source inputs are held operands.
        value = None
        if self.e1 and self.e1["op"] in (REG, ADD):
            src = self.e1["src"]
            value = operand(inputs, src)
            if not extended(src, inputs["src_i"] & WORD):
                broken.add("PIPE_ENV_OPND")
            if inputs["rst_n"] and self.held is not None and value != self.held:
                broken.add("PIPE_ENV_OPND")

        # PIPE_ENV_QUIESCE has no antecedent here (pipeline 7-8). No quiesce_i,
        # idle_o or tile_rst_n, hence no minimum length for an ordinary reset.
        if not inputs["rst_n"]:
            self.seq = 0
            self.e1 = self.e2 = None
            self.held = None
        elif pipe["step"]:
            self.seq = (self.seq + pipe["iss"]) & 15
            self.e2 = self.e1
            self.e1 = inputs["ctl_i"] if pipe["iss"] else None
            self.held = None
        else:
            self.held = value
        return broken
