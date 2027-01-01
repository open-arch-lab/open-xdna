"""Observable pipeline assumptions for a single AGU slot."""

from ct_agu_model import MASK, Mode


def signed(value):
    """Interpret a 20-bit port value as two's complement."""
    return ((value + (1 << 19)) & MASK) - (1 << 19)


def scaled(width, scale):
    half = 1 << (width - 1)
    return range(-half * scale, half * scale, scale)


# DEC_AGU, ISA 5.1.1 and 5.2. Take the union over slots and access widths.
# The long pointer and stack increments include the shorter forms.
OFFSETS = {
    Mode.IDX_IMM: (scaled(3, 1), scaled(6, 4), scaled(6, 16), scaled(6, 32)),
    Mode.POST_IMM: (scaled(4, 1), scaled(10, 4)),
    Mode.SP_OFF: tuple(range(-4096 * scale, 0, scale) for scale in (4, 16, 32)),
    Mode.SP_INC: (scaled(13, 32),),
}


def decodable(ctl):
    """PIPE_ENV_CTL. DEC_IDLE and DEC_AGU leave unused fields unconstrained."""
    mode = ctl["mode"]
    if mode == Mode.D3:
        return ctl["m"] < 4
    if mode in OFFSETS:
        return any(signed(ctl["imm"]) in offsets for offsets in OFFSETS[mode])
    return mode in (Mode.NONE, Mode.IDX_DJ, Mode.POST_M, Mode.D2)


class Environment:
    def __init__(self, ports):
        self.seq = 0
        self.occupied = False
        self.held = None

    def check(self, inputs, outputs):
        broken = set()
        pipe = inputs["pipe_i"]
        if pipe["iss"]:
            # PIPE_ENV_STEP, PIPE_ISS, PIPE_SEQ. Only issued packets have a number.
            if not pipe["step"] or pipe["seq"] != self.seq:
                broken.add("PIPE_ENV_STEP")
            if not decodable(inputs["ctl_i"]):
                broken.add("PIPE_ENV_CTL")

        # PIPE_ENV_QUIESCE has no antecedent here. There is no quiesce_i,
        # tile_rst_n, idle_o or stall output. A single reset cycle is legal.
        if not inputs["rst_n"]:
            self.seq = 0
            self.occupied = False
            self.held = None
            return broken

        # PIPE_ENV_OPND, PIPE_OPND_HOLD. Include the release cycle. An empty
        # E1 reads nothing. skip_i is a cancellation signal, not a register.
        # Other register writers are not visible on this interface.
        if self.held is not None and inputs["op_i"] != self.held:
            broken.add("PIPE_ENV_OPND")
        if pipe["step"]:
            self.occupied = bool(pipe["iss"])
            self.seq = (self.seq + pipe["iss"]) & 15
            self.held = None
        elif self.occupied:
            self.held = dict(inputs["op_i"])
        return broken
