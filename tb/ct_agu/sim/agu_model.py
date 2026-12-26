"""Cycle model for the E1 address generator."""

MASK20 = (1 << 20) - 1
NONE, IDX_DJ, IDX_IMM, POST_M, POST_IMM, D2, D3, SP_OFF, SP_INC = range(9)


def unpack_ctl(value):
    return {"mode": value >> 26 & 15, "p": value >> 23 & 7,
            "m": value >> 20 & 7, "imm": value & MASK20}


def unpack_op(value):
    names = ("p", "sp", "m", "dj", "dn", "dc", "djh", "dnh", "dch")
    return {name: value >> (20 * (8 - i)) & MASK20
            for i, name in enumerate(names)}


def signed20(value):
    return value - (1 << 20) if value & (1 << 19) else value


def pack_wr(fields):
    return ((fields["p_we"] << 69) | (fields["sp_we"] << 68) |
            (fields["dc_we"] << 67) | (fields["dch_we"] << 66) |
            (fields["p_idx"] << 63) | (fields["m_idx"] << 60) |
            (fields["ptr"] << 40) | (fields["dc"] << 20) | fields["dch"])


class AguModel:
    def __init__(self):
        self.e1 = None
        self.stall_active = False
        self.stall_op = None
        self.defined = False
        self.bad = False
        self.sequence = 0

    @staticmethod
    def _empty_wr():
        fields = {name: 0 for name in
                  ("p_we", "sp_we", "dc_we", "dch_we", "p_idx", "m_idx",
                   "ptr", "dc", "dch")}
        return pack_wr(fields), 0xF << 66

    def comb(self, values):
        if not self.defined or self.bad:
            return {"addr_o": None, "wr_o": None}
        ctl = self.e1
        op = unpack_op(values["op_i"])
        op_changed = self.stall_active and op != self.stall_op
        if ctl is None or ctl["mode"] == NONE:
            wr, mask = self._empty_wr()
            if op_changed:
                mask &= 0x7 << 67
            return {"addr_o": None, "wr_o": (wr, mask)}
        mode = ctl["mode"]
        fields = {name: 0 for name in
                  ("p_we", "sp_we", "dc_we", "dch_we", "p_idx", "m_idx",
                   "ptr", "dc", "dch")}
        address = None
        if mode == IDX_DJ:
            address = (op["p"] + op["dj"]) & MASK20
        elif mode == IDX_IMM:
            address = (op["p"] + signed20(ctl["imm"])) & MASK20
        elif mode == POST_M:
            address = op["p"]
            fields.update(p_we=1, p_idx=ctl["p"], ptr=(op["p"] + op["m"]) & MASK20)
        elif mode == POST_IMM:
            address = op["p"]
            fields.update(p_we=1, p_idx=ctl["p"],
                          ptr=(op["p"] + signed20(ctl["imm"])) & MASK20)
        elif mode == D2:
            address = op["p"]
            step = op["dj"] if op["dc"] < op["dn"] else op["m"]
            fields.update(p_we=1, dc_we=1, p_idx=ctl["p"], m_idx=ctl["m"],
                          ptr=(op["p"] + step) & MASK20,
                          dc=(op["dc"] + 1) & MASK20 if op["dc"] < op["dn"] else 0)
        elif mode == D3:
            address = op["p"]
            if op["dc"] < op["dn"]:
                step = op["dj"]
                fields.update(p_we=1, dc_we=1, p_idx=ctl["p"], m_idx=ctl["m"],
                              ptr=(op["p"] + step) & MASK20,
                              dc=(op["dc"] + 1) & MASK20)
            elif op["dch"] < op["dnh"]:
                fields.update(p_we=1, dc_we=1, dch_we=1, p_idx=ctl["p"],
                              m_idx=ctl["m"], ptr=(op["p"] + op["djh"]) & MASK20,
                              dc=0, dch=(op["dch"] + 1) & MASK20)
            else:
                fields.update(p_we=1, dc_we=1, dch_we=1, p_idx=ctl["p"],
                              m_idx=ctl["m"], ptr=(op["p"] + op["m"]) & MASK20,
                              dc=0, dch=0)
        elif mode == SP_OFF:
            address = (op["sp"] + signed20(ctl["imm"])) & MASK20
        elif mode == SP_INC:
            fields.update(sp_we=1, ptr=(op["sp"] + signed20(ctl["imm"])) & MASK20)
        else:
            wr, mask = self._empty_wr()
            if op_changed:
                mask &= 0x7 << 67
            return {"addr_o": None, "wr_o": (wr, mask)}
        wr = pack_wr(fields)
        mask = ((0xF << 66) | (0x7 << 63) | (0x7 << 60) |
                (MASK20 << 40) | (MASK20 << 20) | MASK20)
        if not fields["p_we"]:
            mask &= ~(0x7 << 63)
        if not (fields["p_we"] or fields["sp_we"]):
            mask &= ~(MASK20 << 40)
        if not (fields["dc_we"] or fields["dch_we"]):
            mask &= ~(0x7 << 60)
        if not fields["dc_we"]:
            mask &= ~(MASK20 << 20)
        if not fields["dch_we"]:
            mask &= ~MASK20
        if op_changed:
            address = None
            mask &= 0x7 << 67
        return {"addr_o": address, "wr_o": (wr, mask)}

    def _violation(self, values):
        pipe = values["pipe_i"]
        step, issue, seq = pipe >> 5 & 1, pipe >> 4 & 1, pipe & 15
        ctl = unpack_ctl(values["ctl_i"])
        if issue and not step:
            return True
        if issue and seq != self.sequence:
            return True
        if issue and ctl["mode"] > SP_INC:
            return True
        if issue and ctl["mode"] == D3 and ctl["m"] > 3:
            return True
        if self.e1 is not None and self.stall_active:
            if unpack_op(values["op_i"]) != self.stall_op:
                return True
        return False

    def step(self, values):
        if not values["rst_n"]:
            self.e1 = None
            self.stall_active = False
            self.stall_op = None
            self.defined = True
            self.bad = False
            self.sequence = 0
            return
        if not self.defined:
            return
        if self.bad:
            return
        violation = self._violation(values)
        pipe = values["pipe_i"]
        step, issue = pipe >> 5 & 1, pipe >> 4 & 1
        if violation:
            self.bad = True
            return
        if step:
            self.stall_active = False
        elif self.e1 is not None:
            self.stall_active = True
            self.stall_op = unpack_op(values["op_i"])
        if step:
            if issue:
                self.e1 = unpack_ctl(values["ctl_i"])
                self.sequence = (self.sequence + 1) & 15
            else:
                self.e1 = None
