"""Cycle model of ct_mov. All stages are numbered as in the spec."""

WORD = (1 << 32) - 1
NOP, REG, IMM, ADD, CNTR = range(5)  # ct_mov_op_e
R, P, M, DN, DJ, DC, S, SPC, CR, SR = range(10)  # ct_rc_e

# ISA 2.5.1 register numbers, independent of the packed field order.
CR_FIELDS = ("vadd_sign", "f2f_mask", "f2i_mask", "fp_mask", "mcd_en", "pack_sign",
             "rnd", "scd_en", "srs_sign", "sat", "ups_sign", "unpack_sign")
SR_FIELDS = ("carry", "compr_uf", "f2f", "f2i", "fp", "ms0", "srs_of", "ss0",
             "sparse_of", "ups_of")
ZOL_FIELDS = {0: "ls", 8: "le", 10: "lc"}


def operand(inputs, src):
    """MOV_SRC. Only the selected field is an E1 operand."""
    cls, idx = src["cls"], src["idx"]
    if cls == CR:
        return inputs["cr_i"][CR_FIELDS[idx]] if idx < len(CR_FIELDS) else None
    if cls == SR:
        sr = inputs["sr_i"]
        if idx == 7:
            return sr["ss0_ok"] << 1 | sr["ss0_last"]
        return sr[SR_FIELDS[idx]] if idx < len(SR_FIELDS) else None
    if cls == SPC:
        if idx == 6:
            return inputs["core_id_i"]
        if idx in ZOL_FIELDS:
            return inputs["zol_i"][ZOL_FIELDS[idx]]
    return inputs["src_i"]


def write(dst, data, stage):
    return dict(we=1, dst=dst, data=None if data is None else data & WORD, stg=stage)


def idle():
    return dict(we=0, dst=None, data=None, stg=None)


class Model:
    def __init__(self, ports):
        self.defined = False
        self.mv = self.mova = None
        self.delayed = [None] * 6  # E2 through E7, each carrying its target stage

    def requests(self, inputs):
        """MOV_VAL, MOV_STAGE. Yield complete writes in MOV_PORT priority order."""
        mv = self.mv
        if mv and mv["op"] != NOP:
            op, dst = mv["op"], mv["dst"]
            if op == CNTR:
                # MOV_CNTR, MOV_PAIR. Both halves track the live timer even on a stall.
                timer = inputs["cntr_i"]
                high = dict(cls=R, idx=dst["idx"] + 1)
                yield write(dst, timer, 1), write(high, timer >> 32, 1)
            elif op == IMM:
                yield write(dst, mv["imm"], 1), idle()
            elif op == ADD or not mv["dly"]:
                data = operand(inputs, mv["src"])
                if op == ADD and data is not None:
                    data += mv["imm"]
                yield write(dst, data, 1), idle()

        low, high = inputs["vx_i"]
        if low["we"]:
            yield low, high if high["we"] else idle()
        for stage, pending in enumerate(self.delayed, 2):
            if pending and pending["stg"] == stage:
                yield pending, idle()

    def comb(self, inputs):
        if not self.defined:
            return {}
        # MOV_MOVA. The packed 11-bit immediate may arrive as an unsigned integer.
        mova = idle()
        if self.mova:
            signed = ((self.mova["imm"] & 0x7ff) ^ 0x400) - 0x400
            mova = write(self.mova["dst"], signed, 1)

        # MOV_PORT, MOV_CONFLICT. Only conflict reporting is gated by step.
        requests = list(self.requests(inputs))
        low, high = requests[0] if requests else (idle(), idle())
        conflict = inputs["pipe_i"]["step"] and len(requests) > 1
        return dict(mova_o=mova, wr_o=low, wrh_o=high, conflict_o=int(conflict))

    def step(self, inputs):
        """MOV_RST, PIPE_RST, PIPE_STEP, PIPE_CTL, PIPE_EMPTY."""
        if not inputs["rst_n"]:
            self.defined = True
            self.mv = self.mova = None
            self.delayed = [None] * 6
            return
        pipe = inputs["pipe_i"]
        if not pipe["step"]:
            return

        # MOV_STAGE. Capture a delayed move exactly as it leaves E1.
        pending = None
        if self.mv and self.mv["op"] == REG and self.mv["dly"]:
            pending = write(self.mv["dst"], operand(inputs, self.mv["src"]), self.mv["dly"] + 1)
        self.delayed = [pending] + self.delayed[:-1]
        self.mv = inputs["ctl_i"] if pipe["iss"] else None
        self.mova = inputs["mova_i"] if pipe["iss"] and inputs["mova_i"]["valid"] else None
