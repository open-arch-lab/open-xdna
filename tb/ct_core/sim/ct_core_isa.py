"""Bridge between the packet interpreter and ct_decode's typed operands."""

from functools import lru_cache

import ct_decode_cases as codec
import ct_decode_model as isa
from ct_decode_model import CR, DC, DJ, DN, M, P, R, S, SPC, SR, VF_CM, VF_Q, VF_X, TEMPLATES
from ports import Ports

PORTS = Ports("ct_decode")
DECODER = isa.Model(PORTS)
TIER2 = DECODER.tier2
ROWS = codec.INS
ONE = {slot: min(formats, key=lambda t: t.size).name for slot, formats in codec.FORMATS.items()}
AG_POST_M, AG_POST_IMM, AG_2D, AG_3D, AG_SP_INC = 3, 4, 5, 6, 8
ALU_ADD, ALU_SUB, ALU_ADC, ALU_SBC, ALU_MUL, ALU_ABS, ALU_DIVS, ALU_JNZD = 1, 2, 3, 4, 16, 25, 26, 29
BR_ALWAYS, BR_Z, BR_NZ = 1, 2, 3
LS_S8, LS_S16, LS_Q, LS_V128, LS_V256 = 2, 4, 6, 7, 8
MOV_REG, MOV_IMM, MOV_ADD, MOV_CNTR = range(1, 5)


def sreg(cls, idx):
    return cls << 5 | idx


def vsel(file, idx, mask):
    return file << 8 | idx << 4 | mask


def fields(word):
    return isa.template_for(word).split(word)


def encode(name, **args):
    row = ROWS[name]
    assert args.keys() <= row.fields.keys(), (name, args)
    raw = codec.encode(row, **args)
    assert isa.identify(row.slot, raw)[0] == row, (name, args)
    return row.slot, raw


def alu_add(dst, left, right):
    return encode("ADD", mRx=dst, mRx0=left, mRy=right)[1]


def lda_scalar(dst, ptr, offset):
    return encode("LDA_dms_lda_idx_imm", mLdaScl=dst << 2, ptr=ptr, imm=offset)[1]


def st_scalar(src, ptr, offset):
    return encode("ST_dms_sts_idx_imm", mSclSt=src << 2, ptr=ptr, imm=offset)[1]


def pack(name, data):
    return PORTS.pack(dict(type=name), data)[0]


def normalized(d):
    """Keep the scalar interpreter's compact fields, separate out gather control."""
    result = {k: PORTS.pack(PORTS.outputs[k], v)[0] for k, v in d.items()
              if k not in ("agu_o", "agrd_o", "ls_o", "t2_o", "vrd_o")}
    if d["sys_o"]["err"]:
        return result
    result["rd_o"] >>= 2
    result["agu_o"] = d.get("agu_o")
    result["typed"] = d
    result["ls_o"] = sum((pack("ct_ls_ctl_t", ls) >> 3) << (24 * n)
                         for n, ls in enumerate(d.get("ls_o", ())))
    return result


@lru_cache(maxsize=16384)
def decode(packet):
    return normalized(DECODER.comb({"pkt_i": packet}))


def slot_control(slot, raw):
    d = decode(codec.packet(**{slot: raw}))
    assert not d["sys_o"] & 32, (slot, raw)
    return d
