"""Cycle model for the E1 address generator."""

from enum import IntEnum


MASK = (1 << 20) - 1


class Mode(IntEnum):
    """ct_agm_e in ct_agu section 2.1."""

    NONE = 0
    IDX_DJ = 1
    IDX_IMM = 2
    POST_M = 3
    POST_IMM = 4
    D2 = 5
    D3 = 6
    SP_OFF = 7
    SP_INC = 8


def no_write():
    return dict(p_we=0, sp_we=0, dc_we=0, dch_we=0,
                p_idx=None, m_idx=None, ptr=None, dc=None, dch=None)


def dimension_step(mode, op, wr):
    """AGU_STEP. Both tests compare unsigned counts, including out-of-range values."""
    wr.update(p_we=1, dc_we=1)
    if op["dc"] < op["dn"]:
        stride = op["dj"]
        wr["dc"] = op["dc"] + 1
    else:
        wr["dc"] = 0
        if mode == Mode.D2:
            stride = op["m"]
        elif op["dch"] < op["dnh"]:
            stride = op["djh"]
            wr.update(dch_we=1, dch=op["dch"] + 1)
        else:
            stride = op["m"]
            wr.update(dch_we=1, dch=0)
    wr["ptr"] = (op["p"] + stride) & MASK


class Model:
    def __init__(self, ports):
        self.defined = False
        self.e1 = None

    def comb(self, inputs):
        """AGU_COMB. Use the current operands even on the first reset cycle."""
        if not self.defined:
            return {}
        ctl = self.e1
        if ctl is None:  # PIPE_EMPTY
            return dict(addr_o=None, wr_o=no_write())

        # AGU_MODE. Addition modulo 2**20 handles either sign of a displacement.
        op = inputs["op_i"]
        mode = ctl["mode"]
        addr = None
        wr = no_write()
        if mode == Mode.IDX_DJ:
            addr = op["p"] + op["dj"]
        elif mode == Mode.IDX_IMM:
            addr = op["p"] + ctl["imm"]
        elif mode in (Mode.POST_M, Mode.POST_IMM):
            addr = op["p"]
            stride = op["m"] if mode == Mode.POST_M else ctl["imm"]
            wr.update(p_we=1, ptr=(addr + stride) & MASK)
        elif mode in (Mode.D2, Mode.D3):
            addr = op["p"]
            dimension_step(mode, op, wr)
        elif mode == Mode.SP_OFF:
            addr = op["sp"] + ctl["imm"]
        elif mode == Mode.SP_INC:
            wr.update(sp_we=1, ptr=(op["sp"] + ctl["imm"]) & MASK)

        # AGU_WR_IDX. The high counter also uses the original modifier index.
        if wr["p_we"]:
            wr["p_idx"] = ctl["p"]
        if wr["dc_we"]:
            wr["m_idx"] = ctl["m"]

        # AGU_SKIP. PIPE_WB gates the register file update, never the enables here.
        if inputs["skip_i"]:
            wr = no_write()
        return dict(addr_o=None if addr is None else addr & MASK, wr_o=wr)

    def step(self, inputs):
        if not inputs["rst_n"]:  # AGU_RST, PIPE_RST
            self.defined = True
            self.e1 = None
        elif inputs["pipe_i"]["step"]:  # PIPE_STEP, PIPE_CTL
            self.e1 = dict(inputs["ctl_i"]) if inputs["pipe_i"]["iss"] else None
