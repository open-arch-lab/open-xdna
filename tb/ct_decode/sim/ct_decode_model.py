"""Combinational ct_decode reference, including the ISA encoding tables.

The tables at the end keep packet layout, instruction recognition and operand
types separate from control generation. All register indices here are physical
indices within the file indicated by the selector.
"""

from ct_decode_env import packet_bytes


WIDTH = dict(alu=20, lda=21, ldb=16, lng=42, mv=22, nop=1, st=21, vec=26)
CHANNEL = dict(lda=0, ldb=1, st=2)
T2_SLOTS = ("lda", "ldb", "st", "mv", "vec")
EVENTS = "call ret vec load store sget sput cget cput acq rel".split()
R, P, M, DN, DJ, DC, S, SPC, CR, SR = range(10)
VF_X, VF_Q, VF_CM = range(3)


def sreg(cls, idx):
    return dict(cls=cls, idx=idx)


def scalar(kind, code):
    """DEC_SREG. A class tag is local to the operand type (ISA 2.2.1)."""
    if kind == "OP_mAluCg":
        if code & 1:
            return sreg(SPC, 10) if code == 1 else None
        return sreg(R, code >> 1)

    if code & 3 == 0:
        return sreg(R, code >> 2)
    if code & 3 == 2:
        return sreg((M, DN, DJ, DC)[code >> 5], (code >> 2) & 7)

    if not kind.startswith("OP_mMv"):
        if code & 15 == 13:
            return sreg(P, code >> 4)
        if kind in ("OP_mLdaScl", "OP_mSclSt") and code == 5:
            return sreg(SPC, 4)  # lr
        if kind == "OP_mLdaCg" and code == 21:
            return sreg(SPC, 10)  # lc
        return None

    if code & 15 == 3:
        return sreg(P, code >> 4)
    if code & 31 == 11:
        return sreg(S, code >> 5)
    index, tag = divmod(code, 8)
    if tag == 1 and index < 12:
        return sreg(CR, index)
    if tag == 5 and index < 10:
        return sreg(SR, index)
    if tag == 7 and (index in (0, 2, 4, 8, 10, 12)
                     or (index == 6 and kind == "OP_mMvSclSrc")):
        return sreg(SPC, index)  # CORE_ID is read only
    return None


def vsel(file, idx, mask):
    return dict(file=file, idx=idx, mask=mask)


# DEC_VSEL. Standard view encodings and the alternate w permutation.
def w(code):
    return vsel(VF_X, code >> 1, 1 << (code & 1)) if code < 24 else None


def alternate_w(code):
    index = 2 * (code & 7) + ((code >> 3) & 1)
    return w(2 * index + (code >> 4))


def x(code):
    return vsel(VF_X, code, 3) if code < 12 else None


def q(code):
    return vsel(VF_Q, code, 1)


def am(code):
    return vsel(VF_CM, code >> 2, 1 << (code & 3)) if code < 36 else None


def bm(code):
    return vsel(VF_CM, code >> 1, 12 if code & 1 else 3) if code < 18 else None


def cm(code):
    return vsel(VF_CM, code, 15) if code < 9 else None


def dest256(code):
    if code & 1:
        return am(code >> 1)
    if code & 3 == 0:
        return alternate_w(code >> 2)
    return q(code >> 5) if code & 31 == 2 else None


def source256(code):
    # The w and q tags occupy otherwise unused am indices (ISA 6.1.2).
    if code >> 5 == 12:
        return alternate_w(code & 31)
    if code >> 6 == 7 and code & 15 == 0:
        return q((code >> 4) & 3)
    return am(code >> 3) if code & 7 == 1 else None


def dest512(code):
    if code & 1:
        return bm(code >> 1)
    return x(code >> 2) if code & 3 == 0 else None


def source512(code):
    if code >> 4 == 24:
        return x(code & 15)
    return bm(code >> 4) if code & 15 == 0 else None


def shuffle_dest(code):
    if code & 1:
        return bm((code & 14) | (code >> 4))
    return x(code >> 1)


SCALAR_TYPES = {
    "OP_mMvSclDst", "OP_mMvSclDstCg", "OP_mMvSclSrc", "OP_mLdaScl",
    "OP_mSclSt", "OP_mSclMS", "OP_mLdaCg", "OP_mAluCg",
}
VECTOR_TYPES = {
    "OP_mMvAMWQDst": dest256, "OP_mMvAMWQSrc": source256,
    "OP_mMvBMXDst": dest512, "OP_mMvBMXSrc": source512,
    "OP_mScdDst": dest512, "OP_mMcdSrc": dest512, "OP_mShflDst": shuffle_dest,
    "OP_mWm_1": alternate_w, "eYs": lambda code: vsel(VF_X, 4 + 2 * code, 15),
    **dict.fromkeys(("mWa", "mWs", "mWb", "mWm"), w),
    **dict.fromkeys(("mXa", "mXm", "mXn", "mXs", "mXv", "mXw"), x),
    **dict.fromkeys(("mAMm", "mAMs"), am),
    **dict.fromkeys(("mBMa", "mBMm", "mBMs"), bm),
    **dict.fromkeys(("mCMm", "mCMs", "mCMa", "eCM"), cm),
    "mQQa": q,
}
SP_OFFSET = {"imm12x4": 4, "imm12x16_neg": 16, "imm12x32_neg": 32}


def signed(code, width):
    sign = 1 << (width - 1)
    return (code ^ sign) - sign


def operand(kind, code):
    if kind in SCALAR_TYPES:
        return scalar(kind, code)
    if kind in VECTOR_TYPES:
        return VECTOR_TYPES[kind](code)
    if kind == "mCRm":
        return code if code < 12 else None
    if kind in SP_OFFSET:
        return (code - 4096) * SP_OFFSET[kind]
    if kind.startswith("simm"):
        return signed(code, int(kind[4:]))
    if kind.startswith("imm") and "x" in kind:
        width, scale = kind[3:].split("x")
        return signed(code, int(width)) * int(scale)
    return code


class Template:
    """DEC_SLOT. Each slot is contiguous. Only constant bits enter the mask."""

    def __init__(self, row):
        self.name, *layout = row.split()
        self.offsets = {}
        self.value = self.mask = offset = 0
        for token in reversed(layout):
            if token in WIDTH:
                self.offsets[token] = offset
                offset += WIDTH[token]
            else:
                self.value |= int(token, 2) << offset
                self.mask |= ((1 << len(token)) - 1) << offset
                offset += len(token)
        self.size = offset // 8
        assert self.name.startswith(f"I{offset}_")

    def split(self, packet):
        return {slot: (packet >> offset) & ((1 << WIDTH[slot]) - 1)
                for slot, offset in self.offsets.items()}


class Field:
    """An operand can be split across several disjoint slices."""

    def __init__(self, kind):
        self.kind = kind
        self.width = 0
        self.slices = []

    def append(self, offset, width):
        self.slices.append((offset, (1 << width) - 1, self.width))
        self.width += width

    def extract(self, word):
        return sum(((word >> offset) & mask) << low for offset, mask, low in self.slices)


class Instruction:
    def __init__(self, slot, tier, row):
        self.slot = slot
        self.tier = tier
        self.name, self.mnemonic, *layout = row.split()
        self.nop = self.mnemonic.startswith("nop")
        self.fields = {}
        self.mask = self.value = self.ignored = offset = 0
        for token in reversed(layout):
            if ":" in token:
                key, kind, width = token.split(":")
                width = int(width)
                self.fields.setdefault(key, Field(kind)).append(offset, width)
                offset += width
            else:
                for bit in reversed(token):
                    if bit == "x":
                        self.ignored |= 1 << offset
                    else:
                        self.mask |= 1 << offset
                        self.value |= int(bit) << offset
                    offset += 1
        assert offset == WIDTH[slot], self.name

    def decode(self, word):
        values = {}
        for key, field in self.fields.items():
            value = operand(field.kind, field.extract(word))
            if value is None:
                return None
            values[key] = value
        return values


def template_for(packet):
    size = packet_bytes(packet)
    if packet >> (size * 8):
        return None
    for template in BY_LENGTH[size]:
        if packet & template.mask == template.value:
            return template
    return None


def identify(slot, word):
    """DEC_RESERVED. A fixed-bit match with an invalid register can still
    match a different instruction, e.g. vldb.unpack versus paddb.
    """
    for ins in BY_SLOT[slot]:
        if word & ins.mask == ins.value:
            values = ins.decode(word)
            if values is not None:
                return ins, values
    return None, None


def idle():
    """DEC_IDLE. Explicit None also masks nested, unused address fields."""
    return dict(
        rd_o=dict.fromkeys("a b mv st bp cm sb vc vp s1 s1s s7".split()),
        agrd_o=[dict(p=None, m=None) for _ in CHANNEL],
        agu_o=[dict(mode=0, p=None, m=None, imm=None) for _ in CHANNEL],
        alu_o=dict(op=0, dst=None, use_imm=None, imm=None),
        mov_o=dict(op=0, dst=None, src=None, dly=None, imm=None),
        mova_o=dict(valid=0, dst=None, imm=None),
        br_o=dict(kind=0, link=0, tsel=None, target=None),
        sys_o=dict(err=0, done=0, evt=0),
        iev_o=dict.fromkeys(EVENTS, 0),
        lk_o=dict(valid=0, rel=None, cond=None, id_reg=None, id=None),
        ss_o=dict(valid=0, nb=None, dst=None),
        ms_o=dict(valid=0, kind=None, nb=None, last=None, ptype=None, op=None, nw=None),
        tm_o=dict(ld=0, st=0, dst=None),
        ls_o=[dict(op=0, st=None, sdst=None, vdst=None, g4=None) for _ in CHANNEL],
        scd_o=dict(valid=0, zlo=None, zhi=None, dst=None),
        mcd_o=0,
        vmov_o=dict(valid=0, byp_src=None, byp_dst=None, src=None, dst=None),
        vrd_o=dict(rs=None, rs_en=0, r4=None, r4_en=0, ru=None, ru_en=0, rq=None,
                   mva=None, mvb=None, mva_byp=None, mvb_byp=None,
                   vca=None, vcb=None, vcq=None, ac1=None, ac2=None),
        t2_o={slot + "_v": 0 for slot in T2_SLOTS} | dict.fromkeys(T2_SLOTS),
    )


BINARY = dict(ADD=1, SUB=2, ADC=3, SBC=4, AND=5, OR=6, XOR=7, EQ=8, NE=9,
              GE=10, LT=11, GEU=12, LTU=13, LSHL=14, ASHL=15, MUL_mul_r_rr=16,
              SELEQZ=27, SELNEZ=28)
UNARY = dict(CLB=17, CLZ=18, EXTENDs8=19, EXTENDs16=20, EXTENDu8=21,
             EXTENDu16=22, EQZ=23, NEZ=24, ABS=25)


def alu_slot(out, ins, f):
    """DEC_ALU, DEC_RD, DEC_BR, DEC_LOCK, DEC_SYS and DEC_IEV."""
    name = ins.name
    alu, rd, events = out["alu_o"], out["rd_o"], out["iev_o"]
    if name in BINARY:
        alu.update(op=BINARY[name], dst=sreg(R, f["mRx"]), use_imm=0)
        rd.update(a=f["mRx0"], b=f["mRy"])
    elif name in UNARY:
        alu.update(op=UNARY[name], dst=sreg(R, f["mRx"]))
        rd["a"] = f["mRx0"]
    elif name == "ADD_add_r_ri":
        alu.update(op=1, dst=sreg(R, f["mRx"]), use_imm=1, imm=f["c7s"] & 0x7ff)
        rd["a"] = f["mRx0"]
    elif name == "DIVS":
        alu.update(op=26, dst=sreg(R, f["d0"]), use_imm=0)
        rd.update(a=f["s0"], b=f["s1"])
    elif name == "MOVX_alu_cg":
        alu.update(op=30, dst=f["dst"], use_imm=1, imm=f["i"] & 0x7ff)
    elif name == "MOVX_mvx_scl":
        alu.update(op=31, dst=sreg(CR, f["mCRm"]))
        rd["a"] = f["mRx"]
    elif name in ("J_jump_ind", "JL_IND"):
        events["call"] = int(name == "JL_IND")
        out["br_o"].update(kind=1, link=events["call"], tsel=1)
        rd["bp"] = f["mPm"]
    elif name == "JNZD":
        alu.update(op=29, dst=sreg(R, f["mRx"]))
        rd.update(a=f["mRx0"], bp=f["mPm"])
        out["br_o"].update(kind=3, tsel=1)
    elif name == "RET":
        out["br_o"].update(kind=1, tsel=2)
        events["ret"] = 1
    elif name.startswith(("ACQ", "REL")):
        release = name.startswith("REL")
        out["lk_o"].update(valid=1, rel=int(release), cond=int("COND" in name),
                           id_reg=int("mRx" in f), id=f.get("id"))
        rd.update(a=f.get("mRx"), b=f["mRy"])
        events["rel" if release else "acq"] = 1
    elif name == "DONE":
        out["sys_o"]["done"] = 1
    elif name == "EVENT":
        out["sys_o"]["evt"] = 1 << f["val"]
    else:
        raise KeyError(name)


def bypass(selector):
    return int(selector["file"] == VF_X and selector["mask"] in (1, 3))


def mv_slot(out, ins, f):
    """DEC_MOV, DEC_VMOV, DEC_RD and DEC_IEV."""
    name, mov = ins.name, out["mov_o"]
    if name == "MOV_mv_scl":
        mov.update(op=1, dst=f["mMvSclDst"], src=f["mMvSclSrc"], dly=0)
    elif name.startswith("MOV_D"):
        mov.update(op=1, dst=sreg(R, f["dst"]), src=f["src"], dly=int(name[-1]))
    elif name == "MOV_mv_cg":
        mov.update(op=2, dst=f["dst"], imm=f["i"] & 0xffffffff)
    elif name == "ADD_NC":
        mov.update(op=3, dst=f["dst"], src=sreg(R, f["s0"]), imm=f["imm"] & 0xffffffff)
    elif name == "MOV_CNTR":
        mov.update(op=4, dst=sreg(R, 16 + 2 * f["dst"]))
    elif name.startswith("VMOV"):
        out["vmov_o"].update(valid=1, src=f["src"], dst=f["dst"],
                             byp_src=bypass(f["src"]), byp_dst=bypass(f["dst"]))
        out["iev_o"]["vec"] = 1
    else:
        raise KeyError(name)
    out["rd_o"]["mv"] = mov["src"]


def long_slot(out, ins, f):
    """DEC_MOV, DEC_BR, DEC_RD and DEC_IEV. lng replaces both alu and mv."""
    if ins.mnemonic == "movxm":
        out["mov_o"].update(op=2, dst=f["mMvSclDstCg"], imm=f["i"] & 0xffffffff)
        return
    link = int(ins.mnemonic == "jl")
    kind = {"j": 1, "jl": 1, "jz": 2, "jnz": 3}[ins.mnemonic]
    out["br_o"].update(kind=kind, link=link, tsel=0, target=f["cpmaddr"])
    out["iev_o"]["call"] = link
    out["rd_o"]["a"] = f.get("mRx")


def address(out, ins, f):
    """DEC_AGU. 'post' is an immediate following the closing bracket."""
    channel = CHANNEL[ins.slot]
    ctl, read = out["agu_o"][channel], out["agrd_o"][channel]
    if "ptr" not in f:
        mode = 8 if ins.mnemonic.startswith("padd") else 7
        ctl.update(mode=mode, imm=f["imm"] & 0xfffff)
        return
    ctl["p"] = read["p"] = f["ptr"]
    if "dj" in f:
        ctl.update(mode=1, m=f["dj"])
    elif "mod" in f:
        mode = {"eM": 3, "eD": 5, "eDS": 6}[ins.fields["mod"].kind]
        ctl.update(mode=mode, m=f["mod"])
    elif "post" in f:
        ctl.update(mode=4, imm=f["post"] & 0xfffff)
    else:
        ctl.update(mode=2, imm=f.get("imm", 0) & 0xfffff)
    read["m"] = ctl["m"]


def stream_write(out, word, f):
    """DEC_STREAM, DEC_RD and DEC_IEV. Both 10 and 11 select r28."""
    dst = word >> 18
    ms, rd = out["ms_o"], out["rd_o"]
    ms.update(valid=1, nb=dst >> 2, last=dst & 3)
    out["iev_o"]["sput"] = 1
    if "src" in f:
        ms["kind"] = 0
        rd["st"] = f["src"]
    else:
        rd["st"] = sreg(R, f["id"])
        if "pcktType" in f:
            ms.update(kind=1, ptype=f["pcktType"])
        else:
            ms.update(kind=2, op=f["op"], nw=f["nw"])
            rd["cm"] = f["addr"]


def memory_slot(out, ins, word, f):
    """Tier 1 DEC_MOVA, DEC_STREAM, DEC_SCD, DEC_LS, DEC_RD, DEC_VRD and DEC_IEV."""
    mnemonic = ins.mnemonic
    events, rd, vr = out["iev_o"], out["rd_o"], out["vrd_o"]
    if mnemonic == "mova":
        out["mova_o"].update(valid=1, dst=f["mLdaCg"], imm=f["c11s"] & 0x7ff)
        return
    if mnemonic.startswith("mov"):
        if ins.slot == "lda":
            out["ss_o"].update(valid=1, nb=int(".nb" in mnemonic), dst=f["mRa"])
            events["sget"] = 1
        else:
            stream_write(out, word, f)
        return
    if mnemonic.startswith("vmov"):
        if ins.slot == "lda":
            out["scd_o"].update(valid=1, zlo=int(mnemonic == "vmov.hi"),
                                zhi=int(mnemonic == "vmov.lo"), dst=f["dst"])
            events["cget"] = 1
        else:
            out["mcd_o"] = 1
            vr.update(rs=f["src"], rs_en=1)
            events["cput"] = 1
        return

    address(out, ins, f)
    if mnemonic.startswith("padd"):
        return
    if mnemonic == "lda.tm":
        out["tm_o"].update(ld=1, dst=f["dst"])
        return
    if mnemonic == "st.tm":
        out["tm_o"]["st"] = 1
        rd["st"] = f["mSclSt"]
        return

    ls = out["ls_o"][CHANNEL[ins.slot]]
    store = mnemonic.startswith(("st", "vst"))
    ls["st"] = int(store)
    events["store" if store else "load"] = 1
    if "mRv" in f or "mRa" in f:
        ls["op"] = {"s8": 2, "u8": 3, "s16": 4, "u16": 5}[mnemonic.split(".")[-1]]
        if store:
            rd["sb"] = f["mRv"]
        else:
            ls["sdst"] = sreg(R, f["mRa"])
    elif "mLdaScl" in f:
        ls.update(op=1, sdst=f["mLdaScl"])
    elif "mSclSt" in f:
        ls["op"] = 1
        rd["st"] = f["mSclSt"]
    elif ins.fields["src" if store else "dst"].kind == "mQQa":
        ls["op"] = 6
        if store:
            vr["rq"] = f["src"]["idx"]
        else:
            ls["vdst"] = f["dst"]
    else:
        ls["op"] = 7 if ".128" in mnemonic else 8
        if store:
            vr.update(rs=f["src"], rs_en=1)
        else:
            ls["vdst"] = f["dst"]


# DEC_RD. A 64-bit scalar source names the lower register of its pair.
VP_INDEX = {
    "eR": lambda n: n, "eL": lambda n: 16 + 2 * n,
    "eRS8": lambda n: 16 + n, "OP_mRS4m": lambda n: 16 + n,
}
VEC_READ = dict(s1="vca", xs1="vca", ys1="vca", s2="vcb",
                acc1="ac1", csrc="ac1", acc2="ac2")


def vector_reads(out, ins, f):
    """DEC_VRD, DEC_RD, DEC_VBYP and DEC_IEV, with VMV_DECODE source routing."""
    rd, vr = out["rd_o"], out["vrd_o"]
    out["iev_o"]["vec"] = 1
    if ins.slot == "vec":
        rd["vc"] = f.get("c")
        for source, port in VEC_READ.items():
            if source in f:
                vr[port] = f[source]
        if "qxs2" in f:
            vr.update(vcb=x(f["qxs2"]), vcq=f["qxs2"])
        return

    for key, value in f.items():
        if key in ("dst", "d", "cmp"):
            continue
        kind = ins.fields[key].kind
        if kind in VP_INDEX:
            rd["vp"] = VP_INDEX[kind](value)
        elif kind in ("mSs", "mSm"):
            rd["s1"] = value
        elif kind in VECTOR_TYPES:
            port = "mvb" if kind == "mXn" else "mva"
            enable = not ins.mnemonic.startswith(("vups", "vsrsm"))
            if ins.mnemonic == "vconv.fp32.bf16":
                enable = value["mask"] == 1
            vr[port] = value
            vr[port + "_byp"] = int(enable)


def tier2(out, ins, word, f):
    """DEC_T2 forwards the unmodified word, including all don't-care bits.
    DEC_LS, DEC_RD, DEC_VRD, DEC_AGU and DEC_IEV still apply in the memory slots.
    """
    slot, mnemonic = ins.slot, ins.mnemonic
    out["t2_o"].update({slot + "_v": 1, slot: word})
    if slot in ("vec", "mv"):
        vector_reads(out, ins, f)
        return
    ls = out["ls_o"][CHANNEL[slot]]
    rd, vr, events = out["rd_o"], out["vrd_o"], out["iev_o"]
    if slot == "lda":
        address(out, ins, f)
        ls.update(op=11, st=0)
        events["load"] = 1
        rd["s7"] = f.get("shft")
    elif slot == "st":
        vr.update(rs=f["src"], rs_en=1)
        rd["s1s"] = f.get("shft")
        if mnemonic.startswith("vst"):
            address(out, ins, f)
            ls.update(op=10 if ".srs" in mnemonic else 9, st=1)
            events["store"] = 1
    elif mnemonic.startswith("vunpack"):
        vr.update(ru=f["src"], ru_en=1)
    else:
        events["load"] = 1
        ls.update(op=11, st=0)
        family = mnemonic.split(".")[1]
        if family.startswith("4x"):
            size = {"4x16": 0, "4x32": 1, "4x64": 2}[family]
            ls.update(op=12, vdst=f["dst"], g4=dict(hi=int(mnemonic.endswith(".hi")), sz=size))
            vr.update(r4=f["src"], r4_en=1)
        elif family in ("compr", "sparse"):
            out["agu_o"][1].update(mode=4, p=f["ptr"], imm=32)
            out["agrd_o"][1]["p"] = f["ptr"]
        else:
            address(out, ins, f)


class Model:
    def __init__(self, ports):
        self.tier2 = ports.params["TIER2"]

    def error(self):
        # DEC_ERR_ALL, DEC_TIER2 and section 7. All other fields are undefined.
        out = dict(sys_o=dict(err=1, done=None, evt=None))
        if not self.tier2:
            out["t2_o"] = {slot + "_v": 0 for slot in T2_SLOTS} | dict.fromkeys(T2_SLOTS)
        return out

    def comb(self, inputs):
        packet = inputs["pkt_i"]
        template = template_for(packet)
        if template is None:  # DEC_NO_TEMPLATE
            return self.error()
        out = idle()
        for slot, word in template.split(packet).items():
            ins, fields = identify(slot, word)
            if ins is None or (ins.tier == 2 and not self.tier2):
                return self.error()  # DEC_RESERVED, DEC_TIER2
            if ins.nop:
                continue
            if ins.tier == 2:
                tier2(out, ins, word, fields)
            elif slot == "alu":  # DEC_TIER1
                alu_slot(out, ins, fields)
            elif slot == "mv":
                mv_slot(out, ins, fields)
            elif slot == "lng":
                long_slot(out, ins, fields)
            else:
                memory_slot(out, ins, word, fields)
        return out

    def step(self, inputs):
        """Sections 5 and 6. No clock, reset or state."""


# ISA 3.3 and chapters 4-8. Layouts are listed MSB first, distilled from
# the LLVM-AIE tables plus PADDS_sp_imm (DEC_TIER1, DEC_RESERVED, DEC_AGU).
# Repeated fields have their high slice first. Tokens are binary literals,
# x (ignored) or name:type:width.
# The low bit of a register TLAST selector is free per ISA 8.3.2. DEC_STREAM
# still forwards it. The 'post' field is the post-increment form of 'imm'.
TEMPLATE_ROWS = """
    I16_NOP                     nop 000000000000001
    I32_ALU                     00010 alu 0011001
    I32_LDA                     00000 lda 011001
    I32_LDB                     00111 ldb 00000011001
    I32_MV                      00011 mv 11001
    I32_ST                      00001 st 011001
    I32_VEC                     vec 001001
    I48_LDA_ALU                 lda alu 0011101
    I48_LDA_LDB                 lda ldb 00001111101
    I48_LDA_MV                  lda mv 01101
    I48_LDA_ST                  lda st 110101
    I48_LDB_ALU                 00010 ldb alu 0000101
    I48_LDB_MV                  00000 ldb mv 00101
    I48_LDB_ST                  00001 ldb st 000101
    I48_LNG                     lng 010101
    I48_ST_ALU                  st alu 0111101
    I64_ALU_MV                  0000000000 alu mv 100001000011
    I64_ALU_VEC                 0000000000 alu 01 vec 100011
    I64_LDA_LDB_ALU             lda ldb alu 0010011
    I64_LDA_LDB_ST              lda ldb st 110011
    I64_LDA_VEC                 lda 00000000100 vec 100011
    I64_LDB_VEC                 00000 ldb 00000000000 vec 100011
    I64_MV_VEC                  00000 mv 00110 vec 100011
    I64_NOP_LNG                 nop 000000000 lng 000001000011
    I64_ST_LDB_ALU              st ldb alu 1010011
    I64_ST_MV                   st 000000000 mv 000000000011
    I64_ST_VEC                  st 00000000010 vec 100011
    I80_ALU_MV_VEC              00000 alu mv 1 vec 011011
    I80_LDA_ALU_MV              lda 00000 alu mv 100010111011
    I80_LDA_ALU_VEC             lda 00000 alu 00 vec 101011
    I80_LDA_LDB_MV              lda ldb 000000000 mv 111010111011
    I80_LDA_LDB_VEC             lda ldb 00000011101 vec 001011
    I80_LDA_LNG                 lda 00000 lng 000010111011
    I80_LDA_MV_VEC              lda mv 00010 vec 001011
    I80_LDA_ST_ALU              lda st 00000000000 alu 1111011
    I80_LDA_ST_MV               lda st 0000 mv 001010111011
    I80_LDA_ST_VEC              lda st 001001 vec 001011
    I80_LDB_ALU_MV              00000 ldb 00000 alu mv 100000111011
    I80_LDB_ALU_VEC             00000 ldb 00000 alu 10 vec 101011
    I80_LDB_LNG                 00000 ldb 00000 lng 000000111011
    I80_LDB_MV_VEC              00000 ldb mv 00110 vec 001011
    I80_LNG_VEC                 00000 lng 0 vec 011011
    I80_ST_ALU_MV               st 00000 alu mv 100100111011
    I80_ST_ALU_VEC              st 00000 alu 01 vec 101011
    I80_ST_LDB_MV               st ldb 000000000 mv 011010111011
    I80_ST_LDB_VEC              st ldb 00000000001 vec 001011
    I80_ST_LNG                  st 00000 lng 000100111011
    I80_ST_MV_VEC               st mv 00100 vec 001011
    I96_LDA_ALU_MV_VEC          lda alu mv 1 vec 000111
    I96_LDA_LDB_ALU_MV          lda ldb 00000 alu mv 100010110111
    I96_LDA_LDB_ALU_ST          lda ldb 00000 alu st 0000100110111
    I96_LDA_LDB_ALU_VEC         lda ldb 00000 alu 11 vec 100111
    I96_LDA_LDB_LNG             lda ldb 00000 lng 000010110111
    I96_LDA_LDB_MV_VEC          lda ldb mv 00010 vec 100111
    I96_LDA_LDB_ST_MV           lda ldb st 0000 mv 000011110111
    I96_LDA_LDB_ST_VEC          lda ldb st 001110 vec 100111
    I96_LDA_LNG_VEC             lda lng 0 vec 000111
    I96_LDA_ST_ALU_MV           lda st alu mv 100001110111
    I96_LDA_ST_ALU_VEC          lda st alu 00 vec 100111
    I96_LDA_ST_LNG              lda st lng 000001110111
    I96_LDB_ALU_MV_VEC          ldb 0 alu mv 11010 vec 100111
    I96_LDB_LNG_VEC             ldb 0 lng 01010 vec 100111
    I96_ST_ALU_MV_VEC           st alu mv 1 vec 010111
    I96_ST_LDB_ALU_MV           st ldb 00000 alu mv 100000110111
    I96_ST_LDB_ALU_VEC          st ldb 00000 alu 01 vec 100111
    I96_ST_LDB_LNG              st ldb 00000 lng 000000110111
    I96_ST_LDB_MV_VEC           st ldb mv 00110 vec 100111
    I96_ST_LNG_VEC              st lng 0 vec 010111
    I112_LDA_LDB_ALU_MV_ST      lda ldb alu mv 1 st 00001111111
    I112_LDA_LDB_ALU_MV_VEC     lda ldb alu mv 1 vec 001111
    I112_LDA_LDB_ALU_ST_VEC     lda ldb alu 00 st vec 101111
    I112_LDA_LDB_LNG_ST         lda ldb lng 0 st 00001111111
    I112_LDA_LDB_LNG_VEC        lda ldb lng 0 vec 001111
    I112_LDA_ST_MV_VEC          lda st 0000000000000001 mv vec 101111
    I112_ST_LDB_ALU_MV_VEC      st ldb alu mv 1 vec 011111
    I112_ST_LDB_LNG_VEC         st ldb lng 0 vec 011111
    I128_LDB_LDA_ST_ALU_MV_VEC  ldb lda st alu mv 1 vec 0
    I128_LDB_LDA_ST_LNG_VEC     ldb lda st lng 0 vec 0
"""

SLOT_ROWS = {
    ("nop", 1): """
        NOP nop 0
    """,
    ("alu", 1): """
        ABS                  abs        mRx0:eR:5 mRx:eR:5 1000111000
        ACQ_COND_mLockId_imm acq.cond   id:imm6:6 0011 mRy:eR:5 00100
        ACQ_COND_mLockId_reg acq.cond   mRx:eR:5 x 1011 mRy:eR:5 00100
        ACQ_mLockId_imm      acq        id:imm6:6 0001 mRy:eR:5 00100
        ACQ_mLockId_reg      acq        mRx:eR:5 x 1001 mRy:eR:5 00100
        ADC                  adc        mRx0:eR:5 mRx:eR:5 mRy:eR:5 00101
        ADD                  add        mRx0:eR:5 mRx:eR:5 mRy:eR:5 00001
        ADD_add_r_ri         add        mRx0:eR:5 mRx:eR:5 c7s:simm7:7 110
        AND                  and        mRx0:eR:5 mRx:eR:5 mRy:eR:5 01001
        ASHL                 ashl       mRx0:eR:5 mRx:eR:5 mRy:eR:5 11101
        CLB                  clb        mRx0:eR:5 mRx:eR:5 0000111000
        CLZ                  clz        mRx0:eR:5 mRx:eR:5 0001111000
        DIVS                 divs       s0:eR:5 d0:eR:5 s1:eR:5 10100
        DONE                 done       00000000000000010000
        EQ                   eq         mRx0:eR:5 mRx:eR:5 mRy:eR:5 01111
        EQZ                  eqz        mRx0:eR:5 mRx:eR:5 0110111000
        EVENT                event      val:t02u:2 000000000000100000
        EXTENDs16            extend.s16 mRx0:eR:5 mRx:eR:5 0011111000
        EXTENDs8             extend.s8  mRx0:eR:5 mRx:eR:5 0010111000
        EXTENDu16            extend.u16 mRx0:eR:5 mRx:eR:5 0101111000
        EXTENDu8             extend.u8  mRx0:eR:5 mRx:eR:5 0100111000
        GE                   ge         mRx0:eR:5 mRx:eR:5 mRy:eR:5 10011
        GEU                  geu        mRx0:eR:5 mRx:eR:5 mRy:eR:5 10111
        JL_IND               jl         0000000000 mPm:eP:3 0101000
        JNZD                 jnzd       mRx0:eR:5 mRx:eR:5 mPm:eP:3 0011000
        J_jump_ind           j          0000000000 mPm:eP:3 0001000
        LSHL                 lshl       mRx0:eR:5 mRx:eR:5 mRy:eR:5 11011
        LT                   lt         mRx0:eR:5 mRx:eR:5 mRy:eR:5 10101
        LTU                  ltu        mRx0:eR:5 mRx:eR:5 mRy:eR:5 11001
        MOVX_alu_cg          movx       i:simm11:5 dst:OP_mAluCg:6 i:simm11:6 010
        MOVX_mvx_scl         movx       mRx:eR:5 mCRm:mCRm:4 00001000000
        MUL_mul_r_rr         mul        mRx0:eR:5 mRx:eR:5 mRy:eR:5 11111
        NE                   ne         mRx0:eR:5 mRx:eR:5 mRy:eR:5 10001
        NEZ                  nez        mRx0:eR:5 mRx:eR:5 0111111000
        NOPX                 nopx       00000000000000000000
        OR                   or         mRx0:eR:5 mRx:eR:5 mRy:eR:5 01011
        REL_COND_mLockId_imm rel.cond   id:imm6:6 0010 mRy:eR:5 00100
        REL_COND_mLockId_reg rel.cond   mRx:eR:5 x 1010 mRy:eR:5 00100
        REL_mLockId_imm      rel        id:imm6:6 0000 mRy:eR:5 00100
        REL_mLockId_reg      rel        mRx:eR:5 x 1000 mRy:eR:5 00100
        RET                  ret        00000000000000110000
        SBC                  sbc        mRx0:eR:5 mRx:eR:5 mRy:eR:5 00111
        SELEQZ               sel.eqz    mRx0:eR:5 mRx:eR:5 mRy:eR:5 01100
        SELNEZ               sel.nez    mRx0:eR:5 mRx:eR:5 mRy:eR:5 11100
        SUB                  sub        mRx0:eR:5 mRx:eR:5 mRy:eR:5 00011
        XOR                  xor        mRx0:eR:5 mRx:eR:5 mRy:eR:5 01101
    """,
    ("lng", 1): """
        JL           jl    00000 cpmaddr:imm20:20 00000000000000100
        JNZ          jnz   mRx:eR:5 cpmaddr:addr20:20 10000000000000110
        JZ           jz    mRx:eR:5 cpmaddr:addr20:20 00000000000000110
        J_jump_imm   j     00000 cpmaddr:addr20:20 00000000000000010
        MOVXM_lng_cg movxm i:simm32:20 mMvSclDstCg:OP_mMvSclDstCg:7 i:simm32:12 001
        NOPXM        nopxm 000000000000000000000000000000000000000000
    """,
    ("mv", 1): """
        ADD_NC     add.nc dst:OP_mMvSclDst:7 s0:eR:5 imm:simm6:4 11 imm:simm6:2 11
        MOV_CNTR   mov    0000 dst:eL:3 000000100110010
        MOV_D1     mov.d1 dst:eR:5 00 src:OP_mMvSclSrc:7 01110010
        MOV_D2     mov.d2 dst:eR:5 00 src:OP_mMvSclSrc:7 11110010
        MOV_D3     mov.d3 dst:eR:5 01 src:OP_mMvSclSrc:7 01110010
        MOV_D4     mov.d4 dst:eR:5 01 src:OP_mMvSclSrc:7 11110010
        MOV_D5     mov.d5 dst:eR:5 10 src:OP_mMvSclSrc:7 01110010
        MOV_D6     mov.d6 dst:eR:5 10 src:OP_mMvSclSrc:7 11110010
        MOV_mv_cg  mov    dst:OP_mMvSclDstCg:7 i:simm10:9 11 i:simm10:1 100
        MOV_mv_scl mov    mMvSclDst:OP_mMvSclDst:7 mMvSclSrc:OP_mMvSclSrc:7 10110010
        NOPM       nopm   0000000000000000111000
        VMOV_mv_cm vmov   dst:mCMm:4 001 src:mCMm:4 00000110110
        VMOV_mv_w  vmov   dst:OP_mMvAMWQDst:7 src:OP_mMvAMWQSrc:9 111010
        VMOV_mv_x  vmov   dst:OP_mMvBMXDst:6 0 src:OP_mMvBMXSrc:9 110110
    """,
    ("mv", 2): """
        VABS_GTZ_D16               vabs_gtz.d16    d:mXm:4 cmp:eRS8:3 001100000 s1:mXn:4 01
        VABS_GTZ_D32               vabs_gtz.d32    d:mXm:4 cmp:eRS8:3 001100000 s1:mXn:4 10
        VABS_GTZ_D8                vabs_gtz.d8     d:mXm:4 cmp:eL:3 001100000 s1:mXn:4 00
        VABS_GTZ_S16               vabs_gtz.s16    d:mXm:4 cmp:eRS8:3 001110000 s1:mXn:4 01
        VABS_GTZ_S32               vabs_gtz.s32    d:mXm:4 cmp:eRS8:3 001110000 s1:mXn:4 10
        VABS_GTZ_S8                vabs_gtz.s8     d:mXm:4 cmp:eL:3 001110000 s1:mXn:4 00
        VADDSUB_16                 vaddsub.16      d:mXm:4 sel:eRS8:3 00101 s1:mXm:4 s2:mXn:4 01
        VADDSUB_32                 vaddsub.32      d:mXm:4 sel:eRS8:3 00101 s1:mXm:4 s2:mXn:4 10
        VADDSUB_8                  vaddsub.8       d:mXm:4 sel:eL:3 00101 s1:mXm:4 s2:mXn:4 00
        VADD_16                    vadd.16         d:mXm:4 00000000 s1:mXm:4 s2:mXn:4 01
        VADD_32                    vadd.32         d:mXm:4 00000000 s1:mXm:4 s2:mXn:4 10
        VADD_8                     vadd.8          d:mXm:4 00000000 s1:mXm:4 s2:mXn:4 00
        VBAND                      vband           d:mXm:4 00010011 s1:mXm:4 s2:mXn:4 10
        VBCSTSHFL_16               vbcstshfl.16    dst:OP_mShflDst:4 010 s0:eR:5 dst:OP_mShflDst:1 100111101
        VBCSTSHFL_32               vbcstshfl.32    dst:OP_mShflDst:4 100 s0:eR:5 dst:OP_mShflDst:1 100111101
        VBCSTSHFL_64               vbcstshfl.64    dst:OP_mShflDst:4 110 s0:eL:3 xx dst:OP_mShflDst:1 100111101
        VBCSTSHFL_8                vbcstshfl.8     dst:OP_mShflDst:4 000 s0:eR:5 dst:OP_mShflDst:1 100111101
        VBCST_16                   vbcst.16        dst:mXm:4 010 s0:eR:5 0000111101
        VBCST_32                   vbcst.32        dst:mXm:4 100 s0:eR:5 0000111101
        VBCST_64                   vbcst.64        dst:mXm:4 110 s0:eL:3 xx 0000111101
        VBCST_8                    vbcst.8         dst:mXm:4 000 s0:eR:5 0000111101
        VBNEG_LTZ_S16              vbneg_ltz.s16   d:mXm:4 cmp:eRS8:3 011100000 s1:mXn:4 01
        VBNEG_LTZ_S32              vbneg_ltz.s32   d:mXm:4 cmp:eRS8:3 011100000 s1:mXn:4 10
        VBNEG_LTZ_S8               vbneg_ltz.s8    d:mXm:4 cmp:eL:3 011100000 s1:mXn:4 00
        VBOR                       vbor            d:mXm:4 00010111 s1:mXm:4 s2:mXn:4 10
        VCONV_FP32_BF16            vconv.fp32.bf16 dst:mBMm:5 000000 src:OP_mWm_1:5 111110
        VEQZ_16                    veqz.16         0000 cmp:eRS8:3 011110000 s2:mXn:4 01
        VEQZ_32                    veqz.32         0000 cmp:eRS8:3 011110000 s2:mXn:4 10
        VEQZ_8                     veqz.8          0000 cmp:eL:3 011110000 s2:mXn:4 00
        VEXTBCST_16_mExtractIdxImm vextbcst.16     dst:mXm:4 011 idx:imm5:5 src:mXm:4 111001
        VEXTBCST_16_mRm            vextbcst.16     dst:mXm:4 010 idx:eR:5 src:mXm:4 111001
        VEXTBCST_32_mExtractIdxImm vextbcst.32     dst:mXm:4 101 idx:imm5:5 src:mXm:4 111001
        VEXTBCST_32_mRm            vextbcst.32     dst:mXm:4 100 idx:eR:5 src:mXm:4 111001
        VEXTBCST_64_mExtractIdxImm vextbcst.64     dst:mXm:4 111 idx:imm5:5 src:mXm:4 111001
        VEXTBCST_64_mRm            vextbcst.64     dst:mXm:4 110 idx:eR:5 src:mXm:4 111001
        VEXTBCST_8_mExtractIdxImm  vextbcst.8      dst:mXm:4 001 idx:imm5:5 src:mXm:4 111001
        VEXTBCST_8_mRm             vextbcst.8      dst:mXm:4 000 idx:eR:5 src:mXm:4 111001
        VEXTRACT_D16               vextract.d16    dst:OP_mMvSclDst:7 010 idx:OP_mRS4m:2 s1:mXm:4 110101
        VEXTRACT_D32               vextract.d32    dst:OP_mMvSclDst:7 100 idx:OP_mRS4m:2 s1:mXm:4 110101
        VEXTRACT_D64               vextract.d64    dst:eL:3 xxxx 110 idx:OP_mRS4m:2 s1:mXm:4 110101
        VEXTRACT_D8                vextract.d8     dst:OP_mMvSclDst:7 000 idx:OP_mRS4m:2 s1:mXm:4 110101
        VEXTRACT_S16               vextract.s16    dst:OP_mMvSclDst:7 011 idx:OP_mRS4m:2 s1:mXm:4 110101
        VEXTRACT_S32               vextract.s32    dst:OP_mMvSclDst:7 101 idx:OP_mRS4m:2 s1:mXm:4 110101
        VEXTRACT_S64               vextract.s64    dst:eL:3 xxxx 111 idx:OP_mRS4m:2 s1:mXm:4 110101
        VEXTRACT_S8                vextract.s8     dst:OP_mMvSclDst:7 001 idx:OP_mRS4m:2 s1:mXm:4 110101
        VGE_BF16                   vge.bf16        0000 cmp:eRS8:3 11110 s1:mXm:4 s2:mXn:4 01
        VGE_D16                    vge.d16         0000 cmp:eRS8:3 11100 s1:mXm:4 s2:mXn:4 01
        VGE_D32                    vge.d32         0000 cmp:eRS8:3 11100 s1:mXm:4 s2:mXn:4 10
        VGE_D8                     vge.d8          0000 cmp:eL:3 11100 s1:mXm:4 s2:mXn:4 00
        VGE_S16                    vge.s16         0000 cmp:eRS8:3 11101 s1:mXm:4 s2:mXn:4 01
        VGE_S32                    vge.s32         0000 cmp:eRS8:3 11101 s1:mXm:4 s2:mXn:4 10
        VGE_S8                     vge.s8          0000 cmp:eL:3 11101 s1:mXm:4 s2:mXn:4 00
        VINSERT_16                 vinsert.16      dst:mXm:4 010 s0:eR:5 s1:mXm:4 110001
        VINSERT_32                 vinsert.32      dst:mXm:4 100 s0:eR:5 s1:mXm:4 110001
        VINSERT_64                 vinsert.64      dst:mXm:4 110 s0:eL:3 xx s1:mXm:4 110001
        VINSERT_8                  vinsert.8       dst:mXm:4 000 s0:eR:5 s1:mXm:4 110001
        VLT_BF16                   vlt.bf16        0000 cmp:eRS8:3 11010 s1:mXm:4 s2:mXn:4 01
        VLT_D16                    vlt.d16         0000 cmp:eRS8:3 11000 s1:mXm:4 s2:mXn:4 01
        VLT_D32                    vlt.d32         0000 cmp:eRS8:3 11000 s1:mXm:4 s2:mXn:4 10
        VLT_D8                     vlt.d8          0000 cmp:eL:3 11000 s1:mXm:4 s2:mXn:4 00
        VLT_S16                    vlt.s16         0000 cmp:eRS8:3 11001 s1:mXm:4 s2:mXn:4 01
        VLT_S32                    vlt.s32         0000 cmp:eRS8:3 11001 s1:mXm:4 s2:mXn:4 10
        VLT_S8                     vlt.s8          0000 cmp:eL:3 11001 s1:mXm:4 s2:mXn:4 00
        VMAXDIFF_LT_D16            vmaxdiff_lt.d16 d:mXm:4 cmp:eRS8:3 01000 s1:mXm:4 s2:mXn:4 01
        VMAXDIFF_LT_D32            vmaxdiff_lt.d32 d:mXm:4 cmp:eRS8:3 01000 s1:mXm:4 s2:mXn:4 10
        VMAXDIFF_LT_D8             vmaxdiff_lt.d8  d:mXm:4 cmp:eL:3 01000 s1:mXm:4 s2:mXn:4 00
        VMAXDIFF_LT_S16            vmaxdiff_lt.s16 d:mXm:4 cmp:eRS8:3 01001 s1:mXm:4 s2:mXn:4 01
        VMAXDIFF_LT_S32            vmaxdiff_lt.s32 d:mXm:4 cmp:eRS8:3 01001 s1:mXm:4 s2:mXn:4 10
        VMAXDIFF_LT_S8             vmaxdiff_lt.s8  d:mXm:4 cmp:eL:3 01001 s1:mXm:4 s2:mXn:4 00
        VMAX_LT_BF16               vmax_lt.bf16    d:mXm:4 cmp:eRS8:3 10110 s1:mXm:4 s2:mXn:4 01
        VMAX_LT_D16                vmax_lt.d16     d:mXm:4 cmp:eRS8:3 10100 s1:mXm:4 s2:mXn:4 01
        VMAX_LT_D32                vmax_lt.d32     d:mXm:4 cmp:eRS8:3 10100 s1:mXm:4 s2:mXn:4 10
        VMAX_LT_D8                 vmax_lt.d8      d:mXm:4 cmp:eL:3 10100 s1:mXm:4 s2:mXn:4 00
        VMAX_LT_S16                vmax_lt.s16     d:mXm:4 cmp:eRS8:3 10101 s1:mXm:4 s2:mXn:4 01
        VMAX_LT_S32                vmax_lt.s32     d:mXm:4 cmp:eRS8:3 10101 s1:mXm:4 s2:mXn:4 10
        VMAX_LT_S8                 vmax_lt.s8      d:mXm:4 cmp:eL:3 10101 s1:mXm:4 s2:mXn:4 00
        VMIN_GE_BF16               vmin_ge.bf16    d:mXm:4 cmp:eRS8:3 10010 s1:mXm:4 s2:mXn:4 01
        VMIN_GE_D16                vmin_ge.d16     d:mXm:4 cmp:eRS8:3 10000 s1:mXm:4 s2:mXn:4 01
        VMIN_GE_D32                vmin_ge.d32     d:mXm:4 cmp:eRS8:3 10000 s1:mXm:4 s2:mXn:4 10
        VMIN_GE_D8                 vmin_ge.d8      d:mXm:4 cmp:eL:3 10000 s1:mXm:4 s2:mXn:4 00
        VMIN_GE_S16                vmin_ge.s16     d:mXm:4 cmp:eRS8:3 10001 s1:mXm:4 s2:mXn:4 01
        VMIN_GE_S32                vmin_ge.s32     d:mXm:4 cmp:eRS8:3 10001 s1:mXm:4 s2:mXn:4 10
        VMIN_GE_S8                 vmin_ge.s8      d:mXm:4 cmp:eL:3 10001 s1:mXm:4 s2:mXn:4 00
        VNEG_GTZ16                 vneg_gtz16      d:mXm:4 cmp:eRS8:3 110110000 s1:mXn:4 01
        VNEG_GTZ32                 vneg_gtz32      d:mXm:4 cmp:eRS8:3 110110000 s1:mXn:4 10
        VNEG_GTZ8                  vneg_gtz8       d:mXm:4 cmp:eL:3 110110000 s1:mXn:4 00
        VPUSH_HI_16                vpush.hi.16     d:mXm:4 011 s2:eR:5 s1:mXm:4 111101
        VPUSH_HI_32                vpush.hi.32     d:mXm:4 101 s2:eR:5 s1:mXm:4 111101
        VPUSH_HI_64                vpush.hi.64     d:mXm:4 111 s2:eL:3 xx s1:mXm:4 111101
        VPUSH_HI_8                 vpush.hi.8      d:mXm:4 001 s2:eR:5 s1:mXm:4 111101
        VPUSH_LO_16                vpush.lo.16     d:mXm:4 01 x s1:eR:5 11 xx s2:mXn:4 11
        VPUSH_LO_32                vpush.lo.32     d:mXm:4 10 x s1:eR:5 11 xx s2:mXn:4 11
        VPUSH_LO_64                vpush.lo.64     d:mXm:4 11 x s1:eL:3 xx 11 xx s2:mXn:4 11
        VPUSH_LO_8                 vpush.lo.8      d:mXm:4 00 x s1:eR:5 11 xx s2:mXn:4 11
        VSEL_16                    vsel.16         d:mXm:4 sel:eRS8:3 00100 s1:mXm:4 s2:mXn:4 01
        VSEL_32                    vsel.32         d:mXm:4 sel:eRS8:3 00100 s1:mXm:4 s2:mXn:4 10
        VSEL_8                     vsel.8          d:mXm:4 sel:eL:3 00100 s1:mXm:4 s2:mXn:4 00
        VSHIFT                     vshift          d:mXm:4 010 shift:eR:5 s1:mXm:4 s2:mXn:4 11
        VSHIFT_ALIGN               vshift.align    d:mXm:4 pre:mSs:2 1 shift:eR:5 s1:mXm:4 s2:mXn:4 11
        VSHUFFLE                   vshuffle        dst:OP_mShflDst:5 00 mod:eR:5 s1:mXm:4 s2:mXn:4 11
        VSRSM_D16_S32              vsrsm.d16.s32   dst:mWm:5 shft:mSm:2 src:mBMm:5 0000111010
        VSRSM_D32_S64              vsrsm.d32.s64   dst:mWm:5 shft:mSm:2 src:mBMm:5 1000111010
        VSRSM_S16_S32              vsrsm.s16.s32   dst:mWm:5 shft:mSm:2 src:mBMm:5 0100111010
        VSRSM_S32_S64              vsrsm.s32.s64   dst:mWm:5 shft:mSm:2 src:mBMm:5 1100111010
        VSUB_16                    vsub.16         d:mXm:4 00000010 s1:mXm:4 s2:mXn:4 01
        VSUB_32                    vsub.32         d:mXm:4 00000010 s1:mXm:4 s2:mXn:4 10
        VSUB_8                     vsub.8          d:mXm:4 00000010 s1:mXm:4 s2:mXn:4 00
        VSUB_GE_D16                vsub_ge.d16     d:mXm:4 cmp:eRS8:3 01100 s1:mXm:4 s2:mXn:4 01
        VSUB_GE_D32                vsub_ge.d32     d:mXm:4 cmp:eRS8:3 01100 s1:mXm:4 s2:mXn:4 10
        VSUB_GE_D8                 vsub_ge.d8      d:mXm:4 cmp:eL:3 01100 s1:mXm:4 s2:mXn:4 00
        VSUB_GE_S16                vsub_ge.s16     d:mXm:4 cmp:eRS8:3 01101 s1:mXm:4 s2:mXn:4 01
        VSUB_GE_S32                vsub_ge.s32     d:mXm:4 cmp:eRS8:3 01101 s1:mXm:4 s2:mXn:4 10
        VSUB_GE_S8                 vsub_ge.s8      d:mXm:4 cmp:eL:3 01101 s1:mXm:4 s2:mXn:4 00
        VSUB_LT_D16                vsub_lt.d16     d:mXm:4 cmp:eRS8:3 01010 s1:mXm:4 s2:mXn:4 01
        VSUB_LT_D32                vsub_lt.d32     d:mXm:4 cmp:eRS8:3 01010 s1:mXm:4 s2:mXn:4 10
        VSUB_LT_D8                 vsub_lt.d8      d:mXm:4 cmp:eL:3 01010 s1:mXm:4 s2:mXn:4 00
        VSUB_LT_S16                vsub_lt.s16     d:mXm:4 cmp:eRS8:3 01011 s1:mXm:4 s2:mXn:4 01
        VSUB_LT_S32                vsub_lt.s32     d:mXm:4 cmp:eRS8:3 01011 s1:mXm:4 s2:mXn:4 10
        VSUB_LT_S8                 vsub_lt.s8      d:mXm:4 cmp:eL:3 01011 s1:mXm:4 s2:mXn:4 00
        VUPS_S32_D16_mv_ups_w2b    vups.s32.d16    dst:mBMs:5 shft:mSs:2 0001 src:OP_mWm_1:5 111110
        VUPS_S32_D16_mv_ups_x2c    vups.s32.d16    dst:mCMs:4 0 shft:mSs:2 00100 src:mXa:4 111110
        VUPS_S32_D8_mv_ups_w2c     vups.s32.d8     dst:mCMs:4 0 shft:mSs:2 0011 src:OP_mWm_1:5 111110
        VUPS_S32_S16_mv_ups_w2b    vups.s32.s16    dst:mBMs:5 shft:mSs:2 0101 src:OP_mWm_1:5 111110
        VUPS_S32_S16_mv_ups_x2c    vups.s32.s16    dst:mCMs:4 0 shft:mSs:2 01100 src:mXa:4 111110
        VUPS_S32_S8_mv_ups_w2c     vups.s32.s8     dst:mCMs:4 0 shft:mSs:2 0111 src:OP_mWm_1:5 111110
        VUPS_S64_D16_mv_ups_w2c    vups.s64.d16    dst:mCMs:4 0 shft:mSs:2 1011 src:OP_mWm_1:5 111110
        VUPS_S64_D32_mv_ups_w2b    vups.s64.d32    dst:mBMs:5 shft:mSs:2 1001 src:OP_mWm_1:5 111110
        VUPS_S64_D32_mv_ups_x2c    vups.s64.d32    dst:mCMs:4 0 shft:mSs:2 10100 src:mXa:4 111110
        VUPS_S64_S16_mv_ups_w2c    vups.s64.s16    dst:mCMs:4 0 shft:mSs:2 1111 src:OP_mWm_1:5 111110
        VUPS_S64_S32_mv_ups_w2b    vups.s64.s32    dst:mBMs:5 shft:mSs:2 1101 src:OP_mWm_1:5 111110
        VUPS_S64_S32_mv_ups_x2c    vups.s64.s32    dst:mCMs:4 0 shft:mSs:2 11100 src:mXa:4 111110
    """,
    ("lda", 1): """
        LDA_2D_S16_dmhb_lda             lda.2d.s16 ptr:eP:3 mod:eD:3 1101000 mRa:eR:5 111
        LDA_2D_S8_dmhb_lda              lda.2d.s8  ptr:eP:3 mod:eD:3 1100000 mRa:eR:5 111
        LDA_2D_U16_dmhb_lda             lda.2d.u16 ptr:eP:3 mod:eD:3 1101100 mRa:eR:5 111
        LDA_2D_U8_dmhb_lda              lda.2d.u8  ptr:eP:3 mod:eD:3 1100100 mRa:eR:5 111
        LDA_2D_dms_lda                  lda.2d     ptr:eP:3 mod:eD:3 1100010 mLdaScl:OP_mLdaScl:7 1
        LDA_2D_dmv_lda_q                lda.2d     ptr:eP:3 mod:eD:3 1100010 dst:mQQa:2 000011
        LDA_3D_S16_dmhb_lda             lda.3d.s16 ptr:eP:3 0 mod:eDS:2 0001000 mRa:eR:5 111
        LDA_3D_S8_dmhb_lda              lda.3d.s8  ptr:eP:3 0 mod:eDS:2 0000000 mRa:eR:5 111
        LDA_3D_U16_dmhb_lda             lda.3d.u16 ptr:eP:3 0 mod:eDS:2 0001100 mRa:eR:5 111
        LDA_3D_U8_dmhb_lda              lda.3d.u8  ptr:eP:3 0 mod:eDS:2 0000100 mRa:eR:5 111
        LDA_3D_dms_lda                  lda.3d     ptr:eP:3 0 mod:eDS:2 0000010 mLdaScl:OP_mLdaScl:7 1
        LDA_3D_dmv_lda_q                lda.3d     ptr:eP:3 0 mod:eDS:2 0000010 dst:mQQa:2 000011
        LDA_S16_ag_idx                  lda.s16    ptr:eP:3 dj:eDJ:3 1001000 mRa:eR:5 111
        LDA_S16_ag_idx_imm              lda.s16    ptr:eP:3 imm:simm3:3 0111000 mRa:eR:5 111
        LDA_S16_ag_pstm_nrm             lda.s16    ptr:eP:3 mod:eM:3 0101000 mRa:eR:5 111
        LDA_S16_ag_pstm_nrm_imm         lda.s16    ptr:eP:3 post:simm4:4 011000 mRa:eR:5 111
        LDA_S8_ag_idx                   lda.s8     ptr:eP:3 dj:eDJ:3 1000000 mRa:eR:5 111
        LDA_S8_ag_idx_imm               lda.s8     ptr:eP:3 imm:simm3:3 0110000 mRa:eR:5 111
        LDA_S8_ag_pstm_nrm              lda.s8     ptr:eP:3 mod:eM:3 0100000 mRa:eR:5 111
        LDA_S8_ag_pstm_nrm_imm          lda.s8     ptr:eP:3 post:simm4:4 010000 mRa:eR:5 111
        LDA_TM                          lda.tm     ptr:eP:3 0000001110 dst:eR:5 000
        LDA_U16_ag_idx                  lda.u16    ptr:eP:3 dj:eDJ:3 1001100 mRa:eR:5 111
        LDA_U16_ag_idx_imm              lda.u16    ptr:eP:3 imm:simm3:3 0111100 mRa:eR:5 111
        LDA_U16_ag_pstm_nrm             lda.u16    ptr:eP:3 mod:eM:3 0101100 mRa:eR:5 111
        LDA_U16_ag_pstm_nrm_imm         lda.u16    ptr:eP:3 post:simm4:4 011100 mRa:eR:5 111
        LDA_U8_ag_idx                   lda.u8     ptr:eP:3 dj:eDJ:3 1000100 mRa:eR:5 111
        LDA_U8_ag_idx_imm               lda.u8     ptr:eP:3 imm:simm3:3 0110100 mRa:eR:5 111
        LDA_U8_ag_pstm_nrm              lda.u8     ptr:eP:3 mod:eM:3 0100100 mRa:eR:5 111
        LDA_U8_ag_pstm_nrm_imm          lda.u8     ptr:eP:3 post:simm4:4 010100 mRa:eR:5 111
        LDA_dms_lda_idx                 lda        ptr:eP:3 dj:eDJ:3 1000010 mLdaScl:OP_mLdaScl:7 1
        LDA_dms_lda_idx_imm             lda        ptr:eP:3 imm:imm6x4:6 1010 mLdaScl:OP_mLdaScl:7 1
        LDA_dms_lda_pstm_nrm            lda        ptr:eP:3 mod:eM:3 0100010 mLdaScl:OP_mLdaScl:7 1
        LDA_dms_lda_pstm_nrm_imm        lda        ptr:eP:3 post:imm7x4:7 110 mLdaScl:OP_mLdaScl:7 1
        LDA_dms_spill                   lda        imm:imm12x4:12 1 mLdaScl:OP_mLdaScl:7 1
        LDA_dmv_lda_q_ag_idx            lda        ptr:eP:3 dj:eDJ:3 1000010 dst:mQQa:2 000011
        LDA_dmv_lda_q_ag_idx_imm        lda        ptr:eP:3 imm:imm6x16:6 1010 dst:mQQa:2 000011
        LDA_dmv_lda_q_ag_pstm_nrm       lda        ptr:eP:3 mod:eM:3 0100010 dst:mQQa:2 000011
        LDA_dmv_lda_q_ag_pstm_nrm_imm   lda        ptr:eP:3 post:imm7x16:7 110 dst:mQQa:2 000011
        LDA_dmv_lda_q_ag_spill          lda        imm:imm12x16_neg:12 1 dst:mQQa:2 000011
        MOVA_lda_cg                     mova       c11s:simm11:11 00 mLdaCg:OP_mLdaCg:7 1
        MOV_NB_mv_ss2scl                mov.nb     1000000000110 mRa:eR:5 000
        MOV_mv_ss2scl                   mov        0000000000110 mRa:eR:5 000
        NOPA                            nopa       000000000000000000000
        PADDA_2D                        padda.2d   ptr:eP:3 mod:eD:3 110 xxxx 11 xx 0110
        PADDA_3D                        padda.3d   ptr:eP:3 0 mod:eDS:2 000 xxxx 11 xx 0110
        PADDA_lda_ptr_inc_idx           padda      ptr:eP:3 mod:eM:3 010 xxxx 11 xx 0110
        PADDA_lda_ptr_inc_idx_imm       padda      ptr:eP:3 post:imm10x4:10 11 xx 1110
        PADDA_sp_imm                    padda      imm:imm13x32:13 11 xx 1010
        ST_2D_S16                       st.2d.s16  ptr:eP:3 mod:eD:3 1101100 mRv:eR:5 000
        ST_2D_S8                        st.2d.s8   ptr:eP:3 mod:eD:3 1100100 mRv:eR:5 000
        ST_3D_S16                       st.3d.s16  ptr:eP:3 0 mod:eDS:2 0001100 mRv:eR:5 000
        ST_3D_S8                        st.3d.s8   ptr:eP:3 0 mod:eDS:2 0000100 mRv:eR:5 000
        ST_S16_ag_idx                   st.s16     ptr:eP:3 dj:eDJ:3 1001100 mRv:eR:5 000
        ST_S16_ag_idx_imm               st.s16     ptr:eP:3 imm:simm3:3 0111100 mRv:eR:5 000
        ST_S16_ag_pstm_nrm              st.s16     ptr:eP:3 mod:eM:3 0101100 mRv:eR:5 000
        ST_S16_ag_pstm_nrm_imm          st.s16     ptr:eP:3 post:simm4:4 011100 mRv:eR:5 000
        ST_S8_ag_idx                    st.s8      ptr:eP:3 dj:eDJ:3 1000100 mRv:eR:5 000
        ST_S8_ag_idx_imm                st.s8      ptr:eP:3 imm:simm3:3 0110100 mRv:eR:5 000
        ST_S8_ag_pstm_nrm               st.s8      ptr:eP:3 mod:eM:3 0100100 mRv:eR:5 000
        ST_S8_ag_pstm_nrm_imm           st.s8      ptr:eP:3 post:simm4:4 010100 mRv:eR:5 000
        VLDA_128                        vlda.128   ptr:eP:3 1000000000 dst:mWa:5 111
        VLDA_2D_dmw_lda_am              vlda.2d    ptr:eP:3 mod:eD:3 1100010 dst:mAMm:6 10
        VLDA_2D_dmw_lda_w               vlda.2d    ptr:eP:3 mod:eD:3 1100010 dst:mWa:5 111
        VLDA_3D_dmw_lda_am              vlda.3d    ptr:eP:3 0 mod:eDS:2 0000010 dst:mAMm:6 10
        VLDA_3D_dmw_lda_w               vlda.3d    ptr:eP:3 0 mod:eDS:2 0000010 dst:mWa:5 111
        VLDA_dmw_lda_am_ag_idx          vlda       ptr:eP:3 dj:eDJ:3 1000010 dst:mAMm:6 10
        VLDA_dmw_lda_am_ag_idx_imm      vlda       ptr:eP:3 imm:imm6x32:6 1010 dst:mAMm:6 10
        VLDA_dmw_lda_am_ag_pstm_nrm     vlda       ptr:eP:3 mod:eM:3 0100010 dst:mAMm:6 10
        VLDA_dmw_lda_am_ag_pstm_nrm_imm vlda       ptr:eP:3 post:imm7x32:7 110 dst:mAMm:6 10
        VLDA_dmw_lda_am_ag_spill        vlda       imm:imm12x32_neg:12 1 dst:mAMm:6 10
        VLDA_dmw_lda_w_ag_idx           vlda       ptr:eP:3 dj:eDJ:3 1000010 dst:mWa:5 111
        VLDA_dmw_lda_w_ag_idx_imm       vlda       ptr:eP:3 imm:imm6x32:6 1010 dst:mWa:5 111
        VLDA_dmw_lda_w_ag_pstm_nrm      vlda       ptr:eP:3 mod:eM:3 0100010 dst:mWa:5 111
        VLDA_dmw_lda_w_ag_pstm_nrm_imm  vlda       ptr:eP:3 post:imm7x32:7 110 dst:mWa:5 111
        VLDA_dmw_lda_w_ag_spill         vlda       imm:imm12x32_neg:12 1 dst:mWa:5 111
        VMOV_HI                         vmov.hi    0000001110000 dst:mCMs:4 1100
        VMOV_LO                         vmov.lo    0000001110000 dst:mCMs:4 0100
        VMOV_mv_scd                     vmov       0000000000000 dst:OP_mScdDst:6 10
    """,
    ("lda", 2): """
        VLDA_2D_CONV_FP32_BF16           vlda.2d.conv.fp32.bf16 ptr:eP:3 mod:eD:3 1100010 dst:mBMs:5 000
        VLDA_2D_UPS_S32_D16              vlda.2d.ups.s32.d16    ptr:eP:3 mod:eD:3 110 shft:mSs:2 00 dst:mBMs:5 100
        VLDA_2D_UPS_S32_D8               vlda.2d.ups.s32.d8     ptr:eP:3 mod:eD:3 110 shft:mSs:2 01 dst:mCMs:4 0000
        VLDA_2D_UPS_S32_S16              vlda.2d.ups.s32.s16    ptr:eP:3 mod:eD:3 110 shft:mSs:2 01 dst:mBMs:5 100
        VLDA_2D_UPS_S32_S8               vlda.2d.ups.s32.s8     ptr:eP:3 mod:eD:3 110 shft:mSs:2 01 dst:mCMs:4 1000
        VLDA_2D_UPS_S64_D16              vlda.2d.ups.s64.d16    ptr:eP:3 mod:eD:3 110 shft:mSs:2 11 dst:mCMs:4 0000
        VLDA_2D_UPS_S64_D32              vlda.2d.ups.s64.d32    ptr:eP:3 mod:eD:3 110 shft:mSs:2 10 dst:mBMs:5 100
        VLDA_2D_UPS_S64_S16              vlda.2d.ups.s64.s16    ptr:eP:3 mod:eD:3 110 shft:mSs:2 11 dst:mCMs:4 1000
        VLDA_2D_UPS_S64_S32              vlda.2d.ups.s64.s32    ptr:eP:3 mod:eD:3 110 shft:mSs:2 11 dst:mBMs:5 100
        VLDA_3D_CONV_FP32_BF16           vlda.3d.conv.fp32.bf16 ptr:eP:3 0 mod:eDS:2 0000010 dst:mBMs:5 000
        VLDA_3D_UPS_S32_D16              vlda.3d.ups.s32.d16    ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 00 dst:mBMs:5 100
        VLDA_3D_UPS_S32_D8               vlda.3d.ups.s32.d8     ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 01 dst:mCMs:4 0000
        VLDA_3D_UPS_S32_S16              vlda.3d.ups.s32.s16    ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 01 dst:mBMs:5 100
        VLDA_3D_UPS_S32_S8               vlda.3d.ups.s32.s8     ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 01 dst:mCMs:4 1000
        VLDA_3D_UPS_S64_D16              vlda.3d.ups.s64.d16    ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 11 dst:mCMs:4 0000
        VLDA_3D_UPS_S64_D32              vlda.3d.ups.s64.d32    ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 10 dst:mBMs:5 100
        VLDA_3D_UPS_S64_S16              vlda.3d.ups.s64.s16    ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 11 dst:mCMs:4 1000
        VLDA_3D_UPS_S64_S32              vlda.3d.ups.s64.s32    ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 11 dst:mBMs:5 100
        VLDA_CONV_FP32_BF16_ag_idx       vlda.conv.fp32.bf16    ptr:eP:3 dj:eDJ:3 1000010 dst:mBMs:5 000
        VLDA_CONV_FP32_BF16_ag_idx_imm   vlda.conv.fp32.bf16    ptr:eP:3 imm:imm3x32:3 0110010 dst:mBMs:5 000
        VLDA_CONV_FP32_BF16_pstm_nrm     vlda.conv.fp32.bf16    ptr:eP:3 mod:eM:3 0100010 dst:mBMs:5 000
        VLDA_CONV_FP32_BF16_pstm_nrm_imm vlda.conv.fp32.bf16    ptr:eP:3 post:imm4x32:4 010010 dst:mBMs:5 000
        VLDA_UPS_S32_D16_ag_idx          vlda.ups.s32.d16       ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 00 dst:mBMs:5 100
        VLDA_UPS_S32_D16_ag_idx_imm      vlda.ups.s32.d16       ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 00 dst:mBMs:5 100
        VLDA_UPS_S32_D16_ag_pstm_nrm     vlda.ups.s32.d16       ptr:eP:3 mod:eM:3 010 shft:mSs:2 00 dst:mBMs:5 100
        VLDA_UPS_S32_D16_ag_pstm_nrm_imm vlda.ups.s32.d16       ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 00 dst:mBMs:5 100
        VLDA_UPS_S32_D8_ag_idx           vlda.ups.s32.d8        ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 01 dst:mCMs:4 0000
        VLDA_UPS_S32_D8_ag_idx_imm       vlda.ups.s32.d8        ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 01 dst:mCMs:4 0000
        VLDA_UPS_S32_D8_ag_pstm_nrm      vlda.ups.s32.d8        ptr:eP:3 mod:eM:3 010 shft:mSs:2 01 dst:mCMs:4 0000
        VLDA_UPS_S32_D8_ag_pstm_nrm_imm  vlda.ups.s32.d8        ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 01 dst:mCMs:4 0000
        VLDA_UPS_S32_S16_ag_idx          vlda.ups.s32.s16       ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 01 dst:mBMs:5 100
        VLDA_UPS_S32_S16_ag_idx_imm      vlda.ups.s32.s16       ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 01 dst:mBMs:5 100
        VLDA_UPS_S32_S16_ag_pstm_nrm     vlda.ups.s32.s16       ptr:eP:3 mod:eM:3 010 shft:mSs:2 01 dst:mBMs:5 100
        VLDA_UPS_S32_S16_ag_pstm_nrm_imm vlda.ups.s32.s16       ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 01 dst:mBMs:5 100
        VLDA_UPS_S32_S8_ag_idx           vlda.ups.s32.s8        ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 01 dst:mCMs:4 1000
        VLDA_UPS_S32_S8_ag_idx_imm       vlda.ups.s32.s8        ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 01 dst:mCMs:4 1000
        VLDA_UPS_S32_S8_ag_pstm_nrm      vlda.ups.s32.s8        ptr:eP:3 mod:eM:3 010 shft:mSs:2 01 dst:mCMs:4 1000
        VLDA_UPS_S32_S8_ag_pstm_nrm_imm  vlda.ups.s32.s8        ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 01 dst:mCMs:4 1000
        VLDA_UPS_S64_D16_ag_idx          vlda.ups.s64.d16       ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 11 dst:mCMs:4 0000
        VLDA_UPS_S64_D16_ag_idx_imm      vlda.ups.s64.d16       ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 11 dst:mCMs:4 0000
        VLDA_UPS_S64_D16_ag_pstm_nrm     vlda.ups.s64.d16       ptr:eP:3 mod:eM:3 010 shft:mSs:2 11 dst:mCMs:4 0000
        VLDA_UPS_S64_D16_ag_pstm_nrm_imm vlda.ups.s64.d16       ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 11 dst:mCMs:4 0000
        VLDA_UPS_S64_D32_ag_idx          vlda.ups.s64.d32       ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 10 dst:mBMs:5 100
        VLDA_UPS_S64_D32_ag_idx_imm      vlda.ups.s64.d32       ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 10 dst:mBMs:5 100
        VLDA_UPS_S64_D32_ag_pstm_nrm     vlda.ups.s64.d32       ptr:eP:3 mod:eM:3 010 shft:mSs:2 10 dst:mBMs:5 100
        VLDA_UPS_S64_D32_ag_pstm_nrm_imm vlda.ups.s64.d32       ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 10 dst:mBMs:5 100
        VLDA_UPS_S64_S16_ag_idx          vlda.ups.s64.s16       ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 11 dst:mCMs:4 1000
        VLDA_UPS_S64_S16_ag_idx_imm      vlda.ups.s64.s16       ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 11 dst:mCMs:4 1000
        VLDA_UPS_S64_S16_ag_pstm_nrm     vlda.ups.s64.s16       ptr:eP:3 mod:eM:3 010 shft:mSs:2 11 dst:mCMs:4 1000
        VLDA_UPS_S64_S16_ag_pstm_nrm_imm vlda.ups.s64.s16       ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 11 dst:mCMs:4 1000
        VLDA_UPS_S64_S32_ag_idx          vlda.ups.s64.s32       ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 11 dst:mBMs:5 100
        VLDA_UPS_S64_S32_ag_idx_imm      vlda.ups.s64.s32       ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 11 dst:mBMs:5 100
        VLDA_UPS_S64_S32_ag_pstm_nrm     vlda.ups.s64.s32       ptr:eP:3 mod:eM:3 010 shft:mSs:2 11 dst:mBMs:5 100
        VLDA_UPS_S64_S32_ag_pstm_nrm_imm vlda.ups.s64.s32       ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 11 dst:mBMs:5 100
    """,
    ("ldb", 1): """
        NOPB                          nopb        0000000000000000
        PADDB_2D                      paddb.2d    ptr:eP:3 mod:eD:3 10011 xxx 01
        PADDB_3D                      paddb.3d    ptr:eP:3 0 mod:eDS:2 11011 xxx 01
        PADDB_ldb_ptr_inc_nospill_nrm paddb       ptr:eP:3 mod:eM:3 01011 xxx 01
        PADDB_ldb_ptr_inc_nrm_imm     paddb       ptr:eP:3 post:imm9x4:6 11 post:imm9x4:3 10
        PADDB_sp_imm                  paddb       imm:imm12x32:9 11 imm:imm12x32:3 00
        VLDB_128_ag_idx               vldb.128    ptr:eP:3 dj:eDJ:3 000 dst:mWa:5 11
        VLDB_128_ag_pstm_nrm          vldb.128    ptr:eP:3 mod:eM:3 010 dst:mWa:5 11
        VLDB_2D                       vldb.2d     ptr:eP:3 mod:eD:3 110 dst:mWa:5 01
        VLDB_2D_128                   vldb.2d.128 ptr:eP:3 mod:eD:3 100 dst:mWa:5 11
        VLDB_3D                       vldb.3d     ptr:eP:3 0 mod:eDS:2 000 dst:mWa:5 01
        VLDB_3D_128                   vldb.3d.128 ptr:eP:3 0 mod:eDS:2 110 dst:mWa:5 11
        VLDB_dmw_ldb_ag_idx           vldb        ptr:eP:3 dj:eDJ:3 100 dst:mWa:5 01
        VLDB_dmw_ldb_ag_idx_imm       vldb        ptr:eP:3 imm:imm3x32:3 011 dst:mWa:5 01
        VLDB_dmw_ldb_ag_pstm_nrm      vldb        ptr:eP:3 mod:eM:3 010 dst:mWa:5 01
        VLDB_dmw_ldb_ag_pstm_nrm_imm  vldb        ptr:eP:3 post:imm4x32:4 01 dst:mWa:5 01
    """,
    ("ldb", 2): """
        VLDB_2D_UNPACK_D16_D8          vldb.2d.unpack.d16.d8 ptr:eP:3 mod:eD:3 101 dst:mXs:4 010
        VLDB_2D_UNPACK_D8_D4           vldb.2d.unpack.d8.d4  ptr:eP:3 mod:eD:3 101 dst:mXs:4 000
        VLDB_2D_UNPACK_S16_S8          vldb.2d.unpack.s16.s8 ptr:eP:3 mod:eD:3 101 dst:mXs:4 110
        VLDB_2D_UNPACK_S8_S4           vldb.2d.unpack.s8.s4  ptr:eP:3 mod:eD:3 101 dst:mXs:4 100
        VLDB_3D_UNPACK_D16_D8          vldb.3d.unpack.d16.d8 ptr:eP:3 0 mod:eDS:2 111 dst:mXs:4 010
        VLDB_3D_UNPACK_D8_D4           vldb.3d.unpack.d8.d4  ptr:eP:3 0 mod:eDS:2 111 dst:mXs:4 000
        VLDB_3D_UNPACK_S16_S8          vldb.3d.unpack.s16.s8 ptr:eP:3 0 mod:eDS:2 111 dst:mXs:4 110
        VLDB_3D_UNPACK_S8_S4           vldb.3d.unpack.s8.s4  ptr:eP:3 0 mod:eDS:2 111 dst:mXs:4 100
        VLDB_4x16_HI                   vldb.4x16.hi          src:mWb:5 1001 dst:mWs:5 11
        VLDB_4x16_LO                   vldb.4x16.lo          src:mWb:5 0001 dst:mWs:5 11
        VLDB_4x32_HI                   vldb.4x32.hi          src:mWb:5 1011 dst:mWs:5 11
        VLDB_4x32_LO                   vldb.4x32.lo          src:mWb:5 0011 dst:mWs:5 11
        VLDB_4x64_HI                   vldb.4x64.hi          src:mWb:5 1101 dst:mWs:5 11
        VLDB_4x64_LO                   vldb.4x64.lo          src:mWb:5 0101 dst:mWs:5 11
        VLDB_COMPR_FILL                vldb.compr.fill       ptr:eP:3 0000100000000
        VLDB_COMPR_PEEK                vldb.compr.peek       ptr:eP:3 110010 dst:mWb:5 00
        VLDB_COMPR_POP                 vldb.compr.pop        ptr:eP:3 010010 dst:mWb:5 00
        VLDB_COMPR_RESET               vldb.compr.reset      ptr:eP:3 1000100000000
        VLDB_SPARSE_FILL_16            vldb.sparse.fill.16   ptr:eP:3 0011100000000
        VLDB_SPARSE_FILL_4             vldb.sparse.fill.4    ptr:eP:3 0001100000000
        VLDB_SPARSE_FILL_8             vldb.sparse.fill.8    ptr:eP:3 0010100000000
        VLDB_SPARSE_PEEK_16            vldb.sparse.peek.16   ptr:eP:3 11111000 dst:OP_mQXHLb:3 00
        VLDB_SPARSE_PEEK_4             vldb.sparse.peek.4    ptr:eP:3 11011000 dst:OP_mQXHLb:3 00
        VLDB_SPARSE_PEEK_8             vldb.sparse.peek.8    ptr:eP:3 11101000 dst:OP_mQXHLb:3 00
        VLDB_SPARSE_POP_16             vldb.sparse.pop.16    ptr:eP:3 01111000 dst:OP_mQXHLb:3 00
        VLDB_SPARSE_POP_4              vldb.sparse.pop.4     ptr:eP:3 01011000 dst:OP_mQXHLb:3 00
        VLDB_SPARSE_POP_8              vldb.sparse.pop.8     ptr:eP:3 01101000 dst:OP_mQXHLb:3 00
        VLDB_SPARSE_RESET_16           vldb.sparse.reset.16  ptr:eP:3 1011100000000
        VLDB_SPARSE_RESET_4            vldb.sparse.reset.4   ptr:eP:3 1001100000000
        VLDB_SPARSE_RESET_8            vldb.sparse.reset.8   ptr:eP:3 1010100000000
        VLDB_UNPACK_D16_D8_ag_idx      vldb.unpack.d16.d8    ptr:eP:3 dj:eDJ:3 001 dst:mXs:4 010
        VLDB_UNPACK_D16_D8_ag_pstm_nrm vldb.unpack.d16.d8    ptr:eP:3 mod:eM:3 011 dst:mXs:4 010
        VLDB_UNPACK_D8_D4_ag_idx       vldb.unpack.d8.d4     ptr:eP:3 dj:eDJ:3 001 dst:mXs:4 000
        VLDB_UNPACK_D8_D4_pstm_nrm     vldb.unpack.d8.d4     ptr:eP:3 mod:eM:3 011 dst:mXs:4 000
        VLDB_UNPACK_S16_S8_ag_idx      vldb.unpack.s16.s8    ptr:eP:3 dj:eDJ:3 001 dst:mXs:4 110
        VLDB_UNPACK_S16_S8_ag_pstm_nrm vldb.unpack.s16.s8    ptr:eP:3 mod:eM:3 011 dst:mXs:4 110
        VLDB_UNPACK_S8_S4_ag_idx       vldb.unpack.s8.s4     ptr:eP:3 dj:eDJ:3 001 dst:mXs:4 100
        VLDB_UNPACK_S8_S4_ag_pstm_nrm  vldb.unpack.s8.s4     ptr:eP:3 mod:eM:3 011 dst:mXs:4 100
        VUNPACK_D16_D8                 vunpack.d16.d8        src:mWs:5 0100 dst:mXm:4 010
        VUNPACK_D8_D4                  vunpack.d8.d4         src:mWs:5 0100 dst:mXm:4 000
        VUNPACK_S16_S8                 vunpack.s16.s8        src:mWs:5 0100 dst:mXm:4 110
        VUNPACK_S8_S4                  vunpack.s8.s4         src:mWs:5 0100 dst:mXm:4 100
    """,
    ("st", 1): """
        MOV_NB_TLAST_mv_cph2ms         mov.cph.nb.tlast 101 addr:eM:3 op:imm2:2 nw:imm2:2 100 id:eR:5 000
        MOV_NB_TLAST_mv_ph2ms          mov.ph.nb.tlast  101000 pcktType:imm3:3 0100 id:eR:5 100
        MOV_NB_TLAST_mv_scl2ms         mov.nb.tlast     1010001111000 src:OP_mSclMS:7 0
        MOV_NB_mv_cph2ms               mov.cph.nb       100 addr:eM:3 op:imm2:2 nw:imm2:2 100 id:eR:5 000
        MOV_NB_mv_cph2ms_doTlast_reg   mov.cph.nb       11x addr:eM:3 op:imm2:2 nw:imm2:2 100 id:eR:5 000
        MOV_NB_mv_ph2ms                mov.ph.nb        100000 pcktType:imm3:3 0100 id:eR:5 100
        MOV_NB_mv_ph2ms_doTlast_reg    mov.ph.nb        11x000 pcktType:imm3:3 0100 id:eR:5 100
        MOV_NB_mv_scl2ms               mov.nb           1000001111000 src:OP_mSclMS:7 0
        MOV_NB_mv_scl2ms_doTlast_reg   mov.nb           11x0001111000 src:OP_mSclMS:7 0
        MOV_TLAST_mv_cph2ms            mov.cph.tlast    001 addr:eM:3 op:imm2:2 nw:imm2:2 100 id:eR:5 000
        MOV_TLAST_mv_ph2ms             mov.ph.tlast     001000 pcktType:imm3:3 0100 id:eR:5 100
        MOV_TLAST_mv_scl2ms            mov.tlast        0010001111000 src:OP_mSclMS:7 0
        MOV_mv_cph2ms                  mov.cph          000 addr:eM:3 op:imm2:2 nw:imm2:2 100 id:eR:5 000
        MOV_mv_cph2ms_doTlast_reg      mov.cph          01x addr:eM:3 op:imm2:2 nw:imm2:2 100 id:eR:5 000
        MOV_mv_ph2ms                   mov.ph           000000 pcktType:imm3:3 0100 id:eR:5 100
        MOV_mv_ph2ms_doTlast_reg       mov.ph           01x000 pcktType:imm3:3 0100 id:eR:5 100
        MOV_mv_scl2ms                  mov              0000001111000 src:OP_mSclMS:7 0
        MOV_mv_scl2ms_doTlast_reg      mov              01x0001111000 src:OP_mSclMS:7 0
        NOPS                           nops             000000000000000000000
        PADDS_2D                       padds.2d         ptr:eP:3 mod:eD:3 110 xxxx 11 xx 0101
        PADDS_3D                       padds.3d         ptr:eP:3 0 mod:eDS:2 000 xxxx 11 xx 0101
        PADDS_sp_imm                   padds            imm:imm13x32:13 11 xx 1001
        PADDS_st_ptr_inc_idx           padds            ptr:eP:3 mod:eM:3 010 xxxx 11 xx 0101
        PADDS_st_ptr_inc_idx_imm       padds            ptr:eP:3 post:imm10x4:10 11 xx 1101
        ST_2D_dms_sts                  st.2d            ptr:eP:3 mod:eD:3 1100010 mSclSt:OP_mSclSt:7 0
        ST_2D_dmv_sts_q                st.2d            ptr:eP:3 mod:eD:3 1100010 src:mQQa:2 101010
        ST_3D_dms_sts                  st.3d            ptr:eP:3 0 mod:eDS:2 0000010 mSclSt:OP_mSclSt:7 0
        ST_3D_dmv_sts_q                st.3d            ptr:eP:3 0 mod:eDS:2 0000010 src:mQQa:2 101010
        ST_TM                          st.tm            ptr:eP:3 1001111000 mSclSt:OP_mSclSt:7 0
        ST_dms_spill                   st               imm:imm12x4:12 1 mSclSt:OP_mSclSt:7 0
        ST_dms_sts_idx                 st               ptr:eP:3 dj:eDJ:3 1000010 mSclSt:OP_mSclSt:7 0
        ST_dms_sts_idx_imm             st               ptr:eP:3 imm:imm6x4:6 1010 mSclSt:OP_mSclSt:7 0
        ST_dms_sts_pstm_nrm            st               ptr:eP:3 mod:eM:3 0100010 mSclSt:OP_mSclSt:7 0
        ST_dms_sts_pstm_nrm_imm        st               ptr:eP:3 post:imm7x4:7 110 mSclSt:OP_mSclSt:7 0
        ST_dmv_sts_q_ag_idx            st               ptr:eP:3 dj:eDJ:3 1000010 src:mQQa:2 101010
        ST_dmv_sts_q_ag_idx_imm        st               ptr:eP:3 imm:imm6x16:6 1010 src:mQQa:2 101010
        ST_dmv_sts_q_ag_pstm_nrm       st               ptr:eP:3 mod:eM:3 0100010 src:mQQa:2 101010
        ST_dmv_sts_q_ag_pstm_nrm_imm   st               ptr:eP:3 post:imm7x16:7 110 src:mQQa:2 101010
        ST_dmv_sts_q_ag_spill          st               imm:imm12x16_neg:12 1 src:mQQa:2 101010
        VMOV_mv_mcd                    vmov             0000111110000 src:OP_mMcdSrc:6 10
        VST_128_ag_idx                 vst.128          ptr:eP:3 dj:eDJ:3 1000010 src:mWs:5 011
        VST_128_ag_idx_imm             vst.128          ptr:eP:3 imm:imm6x32:6 1010 src:mWs:5 011
        VST_128_ag_pstm_nrm            vst.128          ptr:eP:3 mod:eM:3 0100010 src:mWs:5 011
        VST_128_ag_pstm_nrm_imm        vst.128          ptr:eP:3 post:imm7x32:7 110 src:mWs:5 011
        VST_128_ag_spill               vst.128          imm:imm12x32_neg:12 1 src:mWs:5 011
        VST_2D_128                     vst.2d.128       ptr:eP:3 mod:eD:3 1100010 src:mWs:5 011
        VST_2D_dmw_sts_am              vst.2d           ptr:eP:3 mod:eD:3 1100010 src:mAMs:6 01
        VST_2D_dmw_sts_w               vst.2d           ptr:eP:3 mod:eD:3 1100010 src:mWs:5 111
        VST_3D_128                     vst.3d.128       ptr:eP:3 0 mod:eDS:2 0000010 src:mWs:5 011
        VST_3D_dmw_sts_am              vst.3d           ptr:eP:3 0 mod:eDS:2 0000010 src:mAMs:6 01
        VST_3D_dmw_sts_w               vst.3d           ptr:eP:3 0 mod:eDS:2 0000010 src:mWs:5 111
        VST_dmw_sts_am_ag_idx          vst              ptr:eP:3 dj:eDJ:3 1000010 src:mAMs:6 01
        VST_dmw_sts_am_ag_idx_imm      vst              ptr:eP:3 imm:imm6x32:6 1010 src:mAMs:6 01
        VST_dmw_sts_am_ag_pstm_nrm     vst              ptr:eP:3 mod:eM:3 0100010 src:mAMs:6 01
        VST_dmw_sts_am_ag_pstm_nrm_imm vst              ptr:eP:3 post:imm7x32:7 110 src:mAMs:6 01
        VST_dmw_sts_am_ag_spill        vst              imm:imm12x32_neg:12 1 src:mAMs:6 01
        VST_dmw_sts_w_ag_idx           vst              ptr:eP:3 dj:eDJ:3 1000010 src:mWs:5 111
        VST_dmw_sts_w_ag_idx_imm       vst              ptr:eP:3 imm:imm6x32:6 1010 src:mWs:5 111
        VST_dmw_sts_w_ag_pstm_nrm      vst              ptr:eP:3 mod:eM:3 0100010 src:mWs:5 111
        VST_dmw_sts_w_ag_pstm_nrm_imm  vst              ptr:eP:3 post:imm7x32:7 110 src:mWs:5 111
        VST_dmw_sts_w_ag_spill         vst              imm:imm12x32_neg:12 1 src:mWs:5 111
    """,
    ("st", 2): """
        VCONV_BF16_FP32                    vconv.bf16.fp32       dst:mWa:5 00000000 src:mBMs:5 111
        VFLOOR_S32_BF16_mFl2FxSrc_AM       vfloor.s32.bf16       dst:mXa:4 10000 shft:mSs:2 00 src:mAMs:6 01
        VFLOOR_S32_BF16_mFl2FxSrc_W        vfloor.s32.bf16       dst:mXa:4 00000 shft:mSs:2 00 src:mWs:5 x 01
        VPACK_D4_D8                        vpack.d4.d8           dst:mWa:5 11110000 src:mXs:4 1010
        VPACK_D8_D16                       vpack.d8.d16          dst:mWa:5 11110100 src:mXs:4 1010
        VPACK_S4_S8                        vpack.s4.s8           dst:mWa:5 11111000 src:mXs:4 1010
        VPACK_S8_S16                       vpack.s8.s16          dst:mWa:5 11111100 src:mXs:4 1010
        VSRS_D16_S32_mv_w_srs              vsrs.d16.s32          dst:mWa:5 0111 shft:mSs:2 00 src:mBMs:5 110
        VSRS_D16_S32_mv_x_srs              vsrs.d16.s32          dst:mXa:4 01111 shft:mSs:2 00 src:mCMs:4 0010
        VSRS_D16_S64_mv_w_srs              vsrs.d16.s64          dst:mWa:5 0111 shft:mSs:2 10 src:mCMs:4 0010
        VSRS_D32_S64_mv_w_srs              vsrs.d32.s64          dst:mWa:5 0111 shft:mSs:2 10 src:mBMs:5 110
        VSRS_D32_S64_mv_x_srs              vsrs.d32.s64          dst:mXa:4 01111 shft:mSs:2 10 src:mCMs:4 0010
        VSRS_D8_S32_mv_w_srs               vsrs.d8.s32           dst:mWa:5 0111 shft:mSs:2 00 src:mCMs:4 0010
        VSRS_S16_S32_mv_w_srs              vsrs.s16.s32          dst:mWa:5 0111 shft:mSs:2 01 src:mBMs:5 110
        VSRS_S16_S32_mv_x_srs              vsrs.s16.s32          dst:mXa:4 01111 shft:mSs:2 01 src:mCMs:4 0010
        VSRS_S16_S64_mv_w_srs              vsrs.s16.s64          dst:mWa:5 0111 shft:mSs:2 11 src:mCMs:4 0010
        VSRS_S32_S64_mv_w_srs              vsrs.s32.s64          dst:mWa:5 0111 shft:mSs:2 11 src:mBMs:5 110
        VSRS_S32_S64_mv_x_srs              vsrs.s32.s64          dst:mXa:4 01111 shft:mSs:2 11 src:mCMs:4 0010
        VSRS_S8_S32_mv_w_srs               vsrs.s8.s32           dst:mWa:5 0111 shft:mSs:2 01 src:mCMs:4 0010
        VST_2D_PACK_D4_D8                  vst.2d.pack.d4.d8     ptr:eP:3 mod:eD:3 1100000 src:mXs:4 1010
        VST_2D_PACK_D8_D16                 vst.2d.pack.d8.d16    ptr:eP:3 mod:eD:3 1100100 src:mXs:4 1010
        VST_2D_PACK_S4_S8                  vst.2d.pack.s4.s8     ptr:eP:3 mod:eD:3 1101000 src:mXs:4 1010
        VST_2D_PACK_S8_S16                 vst.2d.pack.s8.s16    ptr:eP:3 mod:eD:3 1101100 src:mXs:4 1010
        VST_2D_SRS_D16_S32                 vst.2d.srs.d16.s32    ptr:eP:3 mod:eD:3 110 shft:mSs:2 00 src:mBMs:5 110
        VST_2D_SRS_D16_S64                 vst.2d.srs.d16.s64    ptr:eP:3 mod:eD:3 110 shft:mSs:2 10 src:mCMs:4 0010
        VST_2D_SRS_D32_S64                 vst.2d.srs.d32.s64    ptr:eP:3 mod:eD:3 110 shft:mSs:2 10 src:mBMs:5 110
        VST_2D_SRS_D8_S32                  vst.2d.srs.d8.s32     ptr:eP:3 mod:eD:3 110 shft:mSs:2 00 src:mCMs:4 0010
        VST_2D_SRS_S16_S32                 vst.2d.srs.s16.s32    ptr:eP:3 mod:eD:3 110 shft:mSs:2 01 src:mBMs:5 110
        VST_2D_SRS_S16_S64                 vst.2d.srs.s16.s64    ptr:eP:3 mod:eD:3 110 shft:mSs:2 11 src:mCMs:4 0010
        VST_2D_SRS_S32_S64                 vst.2d.srs.s32.s64    ptr:eP:3 mod:eD:3 110 shft:mSs:2 11 src:mBMs:5 110
        VST_2D_SRS_S8_S32                  vst.2d.srs.s8.s32     ptr:eP:3 mod:eD:3 110 shft:mSs:2 01 src:mCMs:4 0010
        VST_3D_PACK_D4_D8                  vst.3d.pack.d4.d8     ptr:eP:3 0 mod:eDS:2 0000000 src:mXs:4 1010
        VST_3D_PACK_D8_D16                 vst.3d.pack.d8.d16    ptr:eP:3 0 mod:eDS:2 0000100 src:mXs:4 1010
        VST_3D_PACK_S4_S8                  vst.3d.pack.s4.s8     ptr:eP:3 0 mod:eDS:2 0001000 src:mXs:4 1010
        VST_3D_PACK_S8_S16                 vst.3d.pack.s8.s16    ptr:eP:3 0 mod:eDS:2 0001100 src:mXs:4 1010
        VST_3D_SRS_D16_S32                 vst.3d.srs.d16.s32    ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 00 src:mBMs:5 110
        VST_3D_SRS_D16_S64                 vst.3d.srs.d16.s64    ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 10 src:mCMs:4 0010
        VST_3D_SRS_D32_S64                 vst.3d.srs.d32.s64    ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 10 src:mBMs:5 110
        VST_3D_SRS_D8_S32                  vst.3d.srs.d8.s32     ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 00 src:mCMs:4 0010
        VST_3D_SRS_S16_S32                 vst.3d.srs.s16.s32    ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 01 src:mBMs:5 110
        VST_3D_SRS_S16_S64                 vst.3d.srs.s16.s64    ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 11 src:mCMs:4 0010
        VST_3D_SRS_S32_S64                 vst.3d.srs.s32.s64    ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 11 src:mBMs:5 110
        VST_3D_SRS_S8_S32                  vst.3d.srs.s8.s32     ptr:eP:3 0 mod:eDS:2 000 shft:mSs:2 01 src:mCMs:4 0010
        VST_CONV_2D_BF16_FP32              vst.2d.conv.bf16.fp32 ptr:eP:3 mod:eD:3 1100100 src:mBMs:5 111
        VST_CONV_3D_BF16_FP32              vst.3d.conv.bf16.fp32 ptr:eP:3 0 mod:eDS:2 0000100 src:mBMs:5 111
        VST_CONV_BF16_FP32_ag_idx          vst.conv.bf16.fp32    ptr:eP:3 dj:eDJ:3 1000100 src:mBMs:5 111
        VST_CONV_BF16_FP32_ag_idx_imm      vst.conv.bf16.fp32    ptr:eP:3 imm:imm3x32:3 0110100 src:mBMs:5 111
        VST_CONV_BF16_FP32_ag_pstm_nrm     vst.conv.bf16.fp32    ptr:eP:3 mod:eM:3 0100100 src:mBMs:5 111
        VST_CONV_BF16_FP32_ag_pstm_nrm_imm vst.conv.bf16.fp32    ptr:eP:3 post:imm4x32:4 010100 src:mBMs:5 111
        VST_PACK_D4_D8_ag_idx              vst.pack.d4.d8        ptr:eP:3 dj:eDJ:3 1000000 src:mXs:4 1010
        VST_PACK_D4_D8_ag_idx_imm          vst.pack.d4.d8        ptr:eP:3 imm:imm3x32:3 0110000 src:mXs:4 1010
        VST_PACK_D4_D8_ag_pstm_nrm         vst.pack.d4.d8        ptr:eP:3 mod:eM:3 0100000 src:mXs:4 1010
        VST_PACK_D4_D8_ag_pstm_nrm_imm     vst.pack.d4.d8        ptr:eP:3 post:imm4x32:4 010000 src:mXs:4 1010
        VST_PACK_D8_D16_ag_idx             vst.pack.d8.d16       ptr:eP:3 dj:eDJ:3 1000100 src:mXs:4 1010
        VST_PACK_D8_D16_ag_idx_imm         vst.pack.d8.d16       ptr:eP:3 imm:imm3x32:3 0110100 src:mXs:4 1010
        VST_PACK_D8_D16_ag_pstm_nrm        vst.pack.d8.d16       ptr:eP:3 mod:eM:3 0100100 src:mXs:4 1010
        VST_PACK_D8_D16_ag_pstm_nrm_imm    vst.pack.d8.d16       ptr:eP:3 post:imm4x32:4 010100 src:mXs:4 1010
        VST_PACK_S4_S8_ag_idx              vst.pack.s4.s8        ptr:eP:3 dj:eDJ:3 1001000 src:mXs:4 1010
        VST_PACK_S4_S8_ag_idx_imm          vst.pack.s4.s8        ptr:eP:3 imm:imm3x32:3 0111000 src:mXs:4 1010
        VST_PACK_S4_S8_ag_pstm_nrm         vst.pack.s4.s8        ptr:eP:3 mod:eM:3 0101000 src:mXs:4 1010
        VST_PACK_S4_S8_ag_pstm_nrm_imm     vst.pack.s4.s8        ptr:eP:3 post:imm4x32:4 011000 src:mXs:4 1010
        VST_PACK_S8_S16_ag_idx             vst.pack.s8.s16       ptr:eP:3 dj:eDJ:3 1001100 src:mXs:4 1010
        VST_PACK_S8_S16_ag_idx_imm         vst.pack.s8.s16       ptr:eP:3 imm:imm3x32:3 0111100 src:mXs:4 1010
        VST_PACK_S8_S16_ag_pstm_nrm        vst.pack.s8.s16       ptr:eP:3 mod:eM:3 0101100 src:mXs:4 1010
        VST_PACK_S8_S16_ag_pstm_nrm_imm    vst.pack.s8.s16       ptr:eP:3 post:imm4x32:4 011100 src:mXs:4 1010
        VST_SRS_D16_S32_ag_idx             vst.srs.d16.s32       ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 00 src:mBMs:5 110
        VST_SRS_D16_S32_ag_idx_imm         vst.srs.d16.s32       ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 00 src:mBMs:5 110
        VST_SRS_D16_S32_ag_pstm_nrm        vst.srs.d16.s32       ptr:eP:3 mod:eM:3 010 shft:mSs:2 00 src:mBMs:5 110
        VST_SRS_D16_S32_ag_pstm_nrm_imm    vst.srs.d16.s32       ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 00 src:mBMs:5 110
        VST_SRS_D16_S64_ag_idx             vst.srs.d16.s64       ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 10 src:mCMs:4 0010
        VST_SRS_D16_S64_ag_idx_imm         vst.srs.d16.s64       ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 10 src:mCMs:4 0010
        VST_SRS_D16_S64_ag_pstm_nrm        vst.srs.d16.s64       ptr:eP:3 mod:eM:3 010 shft:mSs:2 10 src:mCMs:4 0010
        VST_SRS_D16_S64_ag_pstm_nrm_imm    vst.srs.d16.s64       ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 10 src:mCMs:4 0010
        VST_SRS_D32_S64_ag_idx             vst.srs.d32.s64       ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 10 src:mBMs:5 110
        VST_SRS_D32_S64_ag_idx_imm         vst.srs.d32.s64       ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 10 src:mBMs:5 110
        VST_SRS_D32_S64_ag_pstm_nrm        vst.srs.d32.s64       ptr:eP:3 mod:eM:3 010 shft:mSs:2 10 src:mBMs:5 110
        VST_SRS_D32_S64_ag_pstm_nrm_imm    vst.srs.d32.s64       ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 10 src:mBMs:5 110
        VST_SRS_D8_S32_ag_idx              vst.srs.d8.s32        ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 00 src:mCMs:4 0010
        VST_SRS_D8_S32_ag_idx_imm          vst.srs.d8.s32        ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 00 src:mCMs:4 0010
        VST_SRS_D8_S32_ag_pstm_nrm         vst.srs.d8.s32        ptr:eP:3 mod:eM:3 010 shft:mSs:2 00 src:mCMs:4 0010
        VST_SRS_D8_S32_ag_pstm_nrm_imm     vst.srs.d8.s32        ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 00 src:mCMs:4 0010
        VST_SRS_S16_S32_ag_idx             vst.srs.s16.s32       ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 01 src:mBMs:5 110
        VST_SRS_S16_S32_ag_idx_imm         vst.srs.s16.s32       ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 01 src:mBMs:5 110
        VST_SRS_S16_S32_ag_pstm_nrm        vst.srs.s16.s32       ptr:eP:3 mod:eM:3 010 shft:mSs:2 01 src:mBMs:5 110
        VST_SRS_S16_S32_ag_pstm_nrm_imm    vst.srs.s16.s32       ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 01 src:mBMs:5 110
        VST_SRS_S16_S64_ag_idx             vst.srs.s16.s64       ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 11 src:mCMs:4 0010
        VST_SRS_S16_S64_ag_idx_imm         vst.srs.s16.s64       ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 11 src:mCMs:4 0010
        VST_SRS_S16_S64_ag_pstm_nrm        vst.srs.s16.s64       ptr:eP:3 mod:eM:3 010 shft:mSs:2 11 src:mCMs:4 0010
        VST_SRS_S16_S64_ag_pstm_nrm_imm    vst.srs.s16.s64       ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 11 src:mCMs:4 0010
        VST_SRS_S32_S64_ag_idx             vst.srs.s32.s64       ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 11 src:mBMs:5 110
        VST_SRS_S32_S64_ag_idx_imm         vst.srs.s32.s64       ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 11 src:mBMs:5 110
        VST_SRS_S32_S64_ag_pstm_nrm        vst.srs.s32.s64       ptr:eP:3 mod:eM:3 010 shft:mSs:2 11 src:mBMs:5 110
        VST_SRS_S32_S64_ag_pstm_nrm_imm    vst.srs.s32.s64       ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 11 src:mBMs:5 110
        VST_SRS_S8_S32_ag_idx              vst.srs.s8.s32        ptr:eP:3 dj:eDJ:3 100 shft:mSs:2 01 src:mCMs:4 0010
        VST_SRS_S8_S32_ag_idx_imm          vst.srs.s8.s32        ptr:eP:3 imm:imm3x32:3 011 shft:mSs:2 01 src:mCMs:4 0010
        VST_SRS_S8_S32_ag_pstm_nrm         vst.srs.s8.s32        ptr:eP:3 mod:eM:3 010 shft:mSs:2 01 src:mCMs:4 0010
        VST_SRS_S8_S32_ag_pstm_nrm_imm     vst.srs.s8.s32        ptr:eP:3 post:imm4x32:4 01 shft:mSs:2 01 src:mCMs:4 0010
    """,
    ("vec", 1): """
        NOPV nopv 00000000000000000111100000
    """,
    ("vec", 2): """
        VADD                                 vadd      c:eR:5 acc1:eCM:4 01110 acc2:eCM:4 dst:eCM:4 0000
        VADDMAC_F_vmac_bm_core_dense         vaddmac.f c:eR:5 acc1:mBMa:5 s1:mXv:4 s2:mXw:4 acc2:mBMa:5 011
        VADDMAC_F_vmac_bm_core_sparse_narrow vaddmac.f c:eR:5 acc1:mBMa:5 xs1:mXv:4 11 qxs2:mQQXw:2 acc2:mBMa:5 011
        VADDMAC_F_vmac_bm_core_sparse_wide   vaddmac.f c:eR:5 acc1:mBMa:5 11 ys1:eYs:2 11 qxs2:mQQXw:2 acc2:mBMa:5 011
        VADDMAC_vmac_bm_core_dense           vaddmac   c:eR:5 acc1:eCM:4 1 s1:mXv:4 s2:mXw:4 acc2:eCM:4 0000
        VADDMAC_vmac_cm_core_sparse_narrow   vaddmac   c:eR:5 acc1:eCM:4 1 xs1:mXv:4 11 qxs2:mQQXw:2 acc2:eCM:4 0000
        VADDMAC_vmac_cm_core_sparse_wide     vaddmac   c:eR:5 acc1:eCM:4 111 ys1:eYs:2 11 qxs2:mQQXw:2 acc2:eCM:4 0000
        VADDMSC_F_vmac_bm_core_dense         vaddmsc.f c:eR:5 acc1:mBMa:5 s1:mXv:4 s2:mXw:4 acc2:mBMa:5 111
        VADDMSC_F_vmac_bm_core_sparse_narrow vaddmsc.f c:eR:5 acc1:mBMa:5 xs1:mXv:4 11 qxs2:mQQXw:2 acc2:mBMa:5 111
        VADDMSC_F_vmac_bm_core_sparse_wide   vaddmsc.f c:eR:5 acc1:mBMa:5 11 ys1:eYs:2 11 qxs2:mQQXw:2 acc2:mBMa:5 111
        VADDMSC_vmac_bm_core_dense           vaddmsc   c:eR:5 acc1:eCM:4 1 s1:mXv:4 s2:mXw:4 acc2:eCM:4 0100
        VADDMSC_vmac_cm_core_sparse_narrow   vaddmsc   c:eR:5 acc1:eCM:4 1 xs1:mXv:4 11 qxs2:mQQXw:2 acc2:eCM:4 0100
        VADDMSC_vmac_cm_core_sparse_wide     vaddmsc   c:eR:5 acc1:eCM:4 111 ys1:eYs:2 11 qxs2:mQQXw:2 acc2:eCM:4 0100
        VADD_F                               vadd.f    c:eR:5 acc1:mBMa:5 000 acc2:mBMa:5 dst:mBMa:5 010
        VCLR_vclr                            vclr      000000000011110000 dst:eCM:4 1000
        VCLR_vclr_BF                         vclr      000001111111110000 dst:mBMa:5 001
        VMAC_F_vmac_bm_core_dense            vmac.f    c:eR:5 acc1:mBMa:5 s1:mXv:4 s2:mXw:4 dst:mBMa:5 001
        VMAC_F_vmac_bm_core_sparse_narrow    vmac.f    c:eR:5 acc1:mBMa:5 xs1:mXv:4 11 qxs2:mQQXw:2 dst:mBMa:5 001
        VMAC_F_vmac_bm_core_sparse_wide      vmac.f    c:eR:5 acc1:mBMa:5 11 ys1:eYs:2 11 qxs2:mQQXw:2 dst:mBMa:5 001
        VMAC_vmac_cm_core_dense              vmac      c:eR:5 acc1:eCM:4 0 s1:mXv:4 s2:mXw:4 dst:eCM:4 0000
        VMAC_vmac_cm_core_sparse_narrow      vmac      c:eR:5 acc1:eCM:4 0 xs1:mXv:4 11 qxs2:mQQXw:2 dst:eCM:4 0000
        VMAC_vmac_cm_core_sparse_wide        vmac      c:eR:5 acc1:eCM:4 011 ys1:eYs:2 11 qxs2:mQQXw:2 dst:eCM:4 0000
        VMOV_D                               vmov.d    00000 csrc:mCMa:4 011110000 cdst:mCMa:4 0000
        VMSC_F_vmac_bm_core_dense            vmsc.f    c:eR:5 acc1:mBMa:5 s1:mXv:4 s2:mXw:4 dst:mBMa:5 101
        VMSC_F_vmac_bm_core_sparse_narrow    vmsc.f    c:eR:5 acc1:mBMa:5 xs1:mXv:4 11 qxs2:mQQXw:2 dst:mBMa:5 101
        VMSC_F_vmac_bm_core_sparse_wide      vmsc.f    c:eR:5 acc1:mBMa:5 11 ys1:eYs:2 11 qxs2:mQQXw:2 dst:mBMa:5 101
        VMSC_vmac_cm_core_dense              vmsc      c:eR:5 acc1:eCM:4 0 s1:mXv:4 s2:mXw:4 dst:eCM:4 1000
        VMSC_vmac_cm_core_sparse_narrow      vmsc      c:eR:5 acc1:eCM:4 0 xs1:mXv:4 11 qxs2:mQQXw:2 dst:eCM:4 1000
        VMSC_vmac_cm_core_sparse_wide        vmsc      c:eR:5 acc1:eCM:4 011 ys1:eYs:2 11 qxs2:mQQXw:2 dst:eCM:4 1000
        VMUL_F_vmac_bm_core_dense            vmul.f    c:eR:5 11111 s1:mXv:4 s2:mXw:4 dst:mBMa:5 001
        VMUL_F_vmac_bm_core_sparse_narrow    vmul.f    c:eR:5 11111 xs1:mXv:4 11 qxs2:mQQXw:2 dst:mBMa:5 001
        VMUL_F_vmac_bm_core_sparse_wide      vmul.f    c:eR:5 1111111 ys1:eYs:2 11 qxs2:mQQXw:2 dst:mBMa:5 001
        VMUL_vmac_cm_core_dense              vmul      c:eR:5 11110 s1:mXv:4 s2:mXw:4 dst:eCM:4 0000
        VMUL_vmac_cm_core_sparse_narrow      vmul      c:eR:5 11110 xs1:mXv:4 11 qxs2:mQQXw:2 dst:eCM:4 0000
        VMUL_vmac_cm_core_sparse_wide        vmul      c:eR:5 1111011 ys1:eYs:2 11 qxs2:mQQXw:2 dst:eCM:4 0000
        VNEG                                 vneg      c:eR:5 acc1:mCMa:4 111110000 dst:mCMa:4 0100
        VNEGADD                              vnegadd   c:eR:5 acc1:eCM:4 01110 acc2:eCM:4 dst:eCM:4 1100
        VNEGADD_F                            vnegadd.f c:eR:5 acc1:mBMa:5 100 acc2:mBMa:5 dst:mBMa:5 110
        VNEGMAC_vmac_cm_core_dense           vnegmac   c:eR:5 acc1:eCM:4 0 s1:mXv:4 s2:mXw:4 dst:eCM:4 1100
        VNEGMAC_vmac_cm_core_sparse_narrow   vnegmac   c:eR:5 acc1:eCM:4 0 xs1:mXv:4 11 qxs2:mQQXw:2 dst:eCM:4 1100
        VNEGMAC_vmac_cm_core_sparse_wide     vnegmac   c:eR:5 acc1:eCM:4 011 ys1:eYs:2 11 qxs2:mQQXw:2 dst:eCM:4 1100
        VNEGMSC_vmac_cm_core_dense           vnegmsc   c:eR:5 acc1:eCM:4 0 s1:mXv:4 s2:mXw:4 dst:eCM:4 0100
        VNEGMSC_vmac_cm_core_sparse_narrow   vnegmsc   c:eR:5 acc1:eCM:4 0 xs1:mXv:4 11 qxs2:mQQXw:2 dst:eCM:4 0100
        VNEGMSC_vmac_cm_core_sparse_wide     vnegmsc   c:eR:5 acc1:eCM:4 011 ys1:eYs:2 11 qxs2:mQQXw:2 dst:eCM:4 0100
        VNEGMUL_F_vmac_bm_core_dense         vnegmul.f c:eR:5 11111 s1:mXv:4 s2:mXw:4 dst:mBMa:5 101
        VNEGMUL_F_vmac_bm_core_sparse_narrow vnegmul.f c:eR:5 11111 xs1:mXv:4 11 qxs2:mQQXw:2 dst:mBMa:5 101
        VNEGMUL_F_vmac_bm_core_sparse_wide   vnegmul.f c:eR:5 1111111 ys1:eYs:2 11 qxs2:mQQXw:2 dst:mBMa:5 101
        VNEGMUL_vmac_cm_core_dense           vnegmul   c:eR:5 11110 s1:mXv:4 s2:mXw:4 dst:eCM:4 1000
        VNEGMUL_vmac_cm_core_sparse_narrow   vnegmul   c:eR:5 11110 xs1:mXv:4 11 qxs2:mQQXw:2 dst:eCM:4 1000
        VNEGMUL_vmac_cm_core_sparse_wide     vnegmul   c:eR:5 1111011 ys1:eYs:2 11 qxs2:mQQXw:2 dst:eCM:4 1000
        VNEGSUB                              vnegsub   c:eR:5 acc1:eCM:4 01110 acc2:eCM:4 dst:eCM:4 0100
        VNEGSUB_F                            vnegsub.f c:eR:5 acc1:mBMa:5 100 acc2:mBMa:5 dst:mBMa:5 010
        VNEG_F                               vneg.f    c:eR:5 acc1:mBMa:5 11110000 dst:mBMa:5 001
        VSUB                                 vsub      c:eR:5 acc1:eCM:4 01110 acc2:eCM:4 dst:eCM:4 1000
        VSUBMAC_vmac_bm_core_dense           vsubmac   c:eR:5 acc1:eCM:4 1 s1:mXv:4 s2:mXw:4 acc2:eCM:4 1000
        VSUBMAC_vmac_cm_core_sparse_narrow   vsubmac   c:eR:5 acc1:eCM:4 1 xs1:mXv:4 11 qxs2:mQQXw:2 acc2:eCM:4 1000
        VSUBMAC_vmac_cm_core_sparse_wide     vsubmac   c:eR:5 acc1:eCM:4 111 ys1:eYs:2 11 qxs2:mQQXw:2 acc2:eCM:4 1000
        VSUBMSC_vmac_bm_core_dense           vsubmsc   c:eR:5 acc1:eCM:4 1 s1:mXv:4 s2:mXw:4 acc2:eCM:4 1100
        VSUBMSC_vmac_cm_core_sparse_narrow   vsubmsc   c:eR:5 acc1:eCM:4 1 xs1:mXv:4 11 qxs2:mQQXw:2 acc2:eCM:4 1100
        VSUBMSC_vmac_cm_core_sparse_wide     vsubmsc   c:eR:5 acc1:eCM:4 111 ys1:eYs:2 11 qxs2:mQQXw:2 acc2:eCM:4 1100
        VSUB_F                               vsub.f    c:eR:5 acc1:mBMa:5 000 acc2:mBMa:5 dst:mBMa:5 110
    """,
}


TEMPLATES = [Template(row) for row in TEMPLATE_ROWS.splitlines() if row.strip()]
BY_LENGTH = {size: [t for t in TEMPLATES if t.size == size] for size in range(2, 17, 2)}
INSTRUCTIONS = [Instruction(slot, tier, row) for (slot, tier), rows in SLOT_ROWS.items()
                for row in rows.splitlines() if row.strip()]
BY_SLOT = {slot: [ins for ins in INSTRUCTIONS if ins.slot == slot] for slot in WIDTH}
