"""ct_decode independent packet/template reference model.

The packet table below is copied from ISA manual section 3.3.  Slot decoding is
kept separate from output packing so an invalid template only defines err.
"""
from dataclasses import dataclass
from functools import lru_cache
from isa_encoding import PACKET_ENCODINGS, SLOT_ENCODINGS, OPERAND_FIELDS, slot_matches

# ct_pkg enum values
R, P, M, DN, DJ, DC, S, SPC, CR, SR = range(10)
AG_NONE, AG_IDX_DJ, AG_IDX_IMM, AG_POST_M, AG_POST_IMM, AG_2D, AG_3D, AG_SP_OFF, AG_SP_INC = range(9)
ALU_NOP, ALU_ADD, ALU_SUB, ALU_ADC, ALU_SBC, ALU_AND, ALU_OR, ALU_XOR, ALU_EQ, ALU_NE, ALU_GE, ALU_LT, ALU_GEU, ALU_LTU, ALU_LSHL, ALU_ASHL, ALU_MUL, ALU_CLB, ALU_CLZ, ALU_EXTS8, ALU_EXTS16, ALU_EXTU8, ALU_EXTU16, ALU_EQZ, ALU_NEZ, ALU_ABS, ALU_DIVS, ALU_SELEQZ, ALU_SELNEZ, ALU_JNZD, ALU_MOVI, ALU_MOVA = range(32)
MOV_NOP, MOV_REG, MOV_IMM, MOV_ADD, MOV_CNTR = range(5)
BR_NONE, BR_ALWAYS, BR_Z, BR_NZ = range(4)
BRT_IMM, BRT_P, BRT_LR = range(3)
LS_NONE, LS_W, LS_S8, LS_U8, LS_S16, LS_U16, LS_Q, LS_V128, LS_V256 = range(9)
VF_X, VF_Q, VF_CM = range(3)

SLOT_W = {"ldb": 16, "lda": 21, "st": 21, "alu": 20, "mv": 22, "vec": 26, "lng": 42, "nop": 1}


@dataclass(frozen=True)
class CatalogTemplate:
    """Packet template generated directly from packet_encodings."""
    name: str
    width: int
    mask: int
    value: int
    packet_slots: tuple

    @property
    def slots(self):
        return tuple(ps.slot for ps in self.packet_slots)

    def build(self, fields):
        pkt = self.value
        for ps in self.packet_slots:
            bitmask = ((1 << ps.width) - 1) << ps.lsb
            pkt = (pkt & ~bitmask) | ((int(fields.get(ps.slot, 0)) & ((1 << ps.width) - 1)) << ps.lsb)
        return pkt & ((1 << self.width) - 1)

    def match(self, pkt):
        pkt = int(pkt) & ((1 << self.width) - 1)
        if (pkt & self.mask) != self.value:
            return None
        return {ps.slot: (pkt >> ps.lsb) & ((1 << ps.width) - 1) for ps in self.packet_slots}

def _catalog_template(p):
    mask = int(p.mask[0]) | (int(p.mask[1]) << 64)
    value = int(p.value[0]) | (int(p.value[1]) << 64)
    return CatalogTemplate(p.name, p.bytes * 8, mask, value, p.slots)

TEMPLATES = tuple(_catalog_template(p) for p in PACKET_ENCODINGS)
assert len(TEMPLATES) == 78

# Packing helpers for ct_pkg packed structs.
def sreg(cls=R, idx=0): return (int(cls) << 5) | (int(idx) & 31)
def vsel(file=VF_X, idx=0, mask=0): return (int(file) << 8) | ((int(idx) & 15) << 4) | (int(mask) & 15)
def _sx(x, bits):
    x &= (1 << bits) - 1
    return x - (1 << bits) if x & (1 << (bits - 1)) else x

def reg7(x, allow_core=True):
    x &= 0x7f
    tag = x & 3
    if tag == 0: return sreg(R, x >> 2)
    if tag == 2:
        cls = [M, DN, DJ, DC][(x >> 5) & 3]
        return sreg(cls, (x >> 2) & 7)
    if (x & 0xf) == 3: return sreg(P, x >> 4)
    if (x & 0x1f) == 0xb: return sreg(S, x >> 5)
    if (x & 7) == 1 and (x >> 3) <= 11: return sreg(CR, x >> 3)
    if (x & 7) == 5 and (x >> 3) <= 9: return sreg(SR, x >> 3)
    if (x & 7) == 7:
        enc = x >> 3
        if enc in (0,2,4,6,8,10,12) and (allow_core or enc != 6): return sreg(SPC, enc)
    return None


def reg7_mem(x):
    """Decode the OP_mLdaScl/mSclSt seven-bit field from §2.2.1."""
    x &= 0x7f
    if (x & 3) == 0:
        return sreg(R, x >> 2)
    if (x & 3) == 2:
        return sreg((M, DN, DJ, DC)[(x >> 5) & 3], (x >> 2) & 7)
    if (x & 0xf) == 0xd:
        return sreg(P, x >> 4)
    if x == 0x05:
        return sreg(SPC, 4)
    return None


def reg7_mova(x):
    """Decode the mLdaCg destination field used only by MOVA."""
    x &= 0x7f
    if (x & 3) == 0:
        return sreg(R, x >> 2)
    if (x & 3) == 2:
        return sreg((M, DN, DJ, DC)[(x >> 5) & 3], (x >> 2) & 7)
    if (x & 0xf) == 0xd:
        return sreg(P, x >> 4)
    if x == 0x15:
        return sreg(SPC, 10)
    return None

def reg6(x):
    x &= 0x3f
    if x == 1: return sreg(SPC, 10)  # lc
    if not (x & 1) and x >> 1 < 32: return sreg(R, x >> 1)
    return None

def pack_agu(mode=AG_NONE, p=0, m=0, imm=0):
    return (int(mode) << 26) | ((int(p)&7) << 23) | ((int(m)&7) << 20) | (int(imm) & ((1<<20)-1))
def pack_agrd(p=0,m=0): return ((int(p)&7)<<3)|(int(m)&7)

def _catalog_operands(row, raw):
    """Extract one catalog row's named operands from OPERAND_FIELDS.

    A name can occur in multiple fragments, as with the split immediate
    fields in PADDB.  ``operand_lsb`` puts each fragment back into the
    architectural operand before the decoder selects its addressing mode.
    """
    values = {}
    begin = int(row.operand_begin)
    end = begin + int(row.operand_count)
    for field in OPERAND_FIELDS[begin:end]:
        width = int(field.width)
        if width <= 0:
            continue
        piece = (int(raw) >> int(field.lsb)) & ((1 << width) - 1)
        values[field.name] = values.get(field.name, 0) | (piece << int(field.operand_lsb))
    return values


def _signed_scaled(value, width, scale):
    return _sx(int(value), int(width)) * int(scale)


def _ldb_legal(row, key, value):
    """§§2.3, 5.2, 5.4, 5.5, 6.4. The row mask fixes the high 3D bit."""
    name = row.name
    if "UNPACK" in name and key == "dst":
        return value < 12
    if "SPARSE" in name:
        return True  # All three bits select valid qwl/qwh views.
    # Ordinary and compressed w operands, including both ends of VLDB.4X.
    return key not in ("src", "dst") or value < 24


# §5.2 and §§5.1.1, 5.4.1. Each tuple gives mode, signed width and byte scale.
_LDB_MODES = {
    "PADDB_sp_imm": (AG_SP_INC, 12, 32),
    "PADDB_ldb_ptr_inc_nospill_nrm": (AG_POST_M, 0, 0),
    "PADDB_ldb_ptr_inc_nrm_imm": (AG_POST_IMM, 9, 4),
    "PADDB_2D": (AG_2D, 0, 0),
    "PADDB_3D": (AG_3D, 0, 0),
    "VLDB_dmw_ldb_ag_idx": (AG_IDX_DJ, 0, 0),
    "VLDB_dmw_ldb_ag_idx_imm": (AG_IDX_IMM, 3, 32),
    "VLDB_dmw_ldb_ag_pstm_nrm": (AG_POST_M, 0, 0),
    "VLDB_dmw_ldb_ag_pstm_nrm_imm": (AG_POST_IMM, 4, 32),
    "VLDB_2D": (AG_2D, 0, 0),
    "VLDB_3D": (AG_3D, 0, 0),
    "VLDB_128_ag_idx": (AG_IDX_DJ, 0, 0),
    "VLDB_128_ag_pstm_nrm": (AG_POST_M, 0, 0),
    "VLDB_2D_128": (AG_2D, 0, 0),
    "VLDB_3D_128": (AG_3D, 0, 0),
}


def idle_outputs():
    out = {"rd_o":0, "alu_o":0, "mov_o":0, "mova_o":0, "br_o":0, "sys_o":0,
           "iev_o":0, "lk_o":0, "ss_o":0, "ms_o":0, "tm_o":0, "scd_o":0,
           "mcd_o":0, "vmov_o":0, "vrd_o":0, "t2_o":0}
    out["agrd_o"] = [0,0,0]; out["agu_o"] = [0,0,0]; out["ls_o"] = [0,0,0]
    return out

def _set_rd(out, **kw):
    old = int(out.get("rd_o", 0))
    fields = {"a": (old >> 48) & 31, "b": (old >> 43) & 31,
              "mv": (old >> 34) & 0x1ff, "st": (old >> 25) & 0x1ff,
              "bp": (old >> 22) & 7, "cm": (old >> 19) & 7,
              "sb": (old >> 14) & 31, "vc": (old >> 9) & 31,
              "vp": (old >> 4) & 31, "s1": (old >> 2) & 3,
              "s7": old & 3}
    fields.update(kw)
    out["rd_o"] = ((fields["a"]&31)<<48)|((fields["b"]&31)<<43)|((fields["mv"]&0x1ff)<<34)|((fields["st"]&0x1ff)<<25)|((fields["bp"]&7)<<22)|((fields["cm"]&7)<<19)|((fields["sb"]&31)<<14)|((fields["vc"]&31)<<9)|((fields["vp"]&31)<<4)|((fields["s1"]&3)<<2)|(fields["s7"]&3)

def _set_ls(out, channel, op, st=0, sdst=0, vdst=0):
    out["ls_o"][channel] = ((int(op)&15)<<20)|(int(st&1)<<19)|((int(sdst)&0x1ff)<<10)|((int(vdst)&0x3ff)<<0)

def _vsel_from_w5(enc):
    enc = int(enc) & 0x1f
    idx = enc >> 1
    return vsel(VF_X, idx, 1 << (enc & 1)) if idx <= 11 else None

def _vmov_w(enc):
    """Decode the `{wh,odd,idx3}` layout at either end of VMOV."""
    enc = int(enc) & 0x1f
    idx = ((enc & 7) << 1) | ((enc >> 3) & 1)
    return vsel(VF_X, idx, 1 << ((enc >> 4) & 1)) if idx <= 11 else None


def _vsel_from_am6(enc):
    enc = int(enc) & 0x3f
    idx, half = enc >> 2, enc & 3
    return vsel(VF_CM, idx, 1 << half) if idx <= 8 else None

def _vsel_bmx(x):
    """Decode the six-bit X/BM selector used by SCD and MCD."""
    x &= 0x3f
    if (x & 0x3) == 0:
        idx = x >> 2
        return vsel(VF_X, idx, 3) if idx <= 11 else None
    if x & 1:
        enc = x >> 1
        idx = enc >> 1
        mask = 0xC if (enc & 1) else 3
        return vsel(VF_CM, idx, mask) if idx <= 8 else None
    return None

def _vmov_operand(name, key, enc):
    """ISA §6.1.2. The w layout here differs from load/store operands."""
    if name == "VMOV_mv_cm":
        return vsel(VF_CM, enc, 15) if enc < 9 else None
    if name == "VMOV_mv_x":
        if key == "dst":
            return _vsel_bmx(enc)
        if enc >> 4 == 0b11000:
            return vsel(VF_X, enc & 15, 3) if (enc & 15) < 12 else None
        if enc & 15 == 0 and enc >> 4 < 18:
            return vsel(VF_CM, enc >> 5, 12 if enc & 16 else 3)
    elif key == "dst":
        if enc & 1:
            return _vsel_from_am6(enc >> 1)
        if enc & 31 == 2:
            return vsel(VF_Q, enc >> 5, 1)
        if enc & 3 == 0:
            return _vmov_w(enc >> 2)
    else:
        if enc >> 5 == 0b1100:
            return _vmov_w(enc & 31)
        if enc >> 6 == 7 and enc & 15 == 0:
            return vsel(VF_Q, (enc >> 4) & 3, 1)
        if enc & 7 == 1:
            return _vsel_from_am6(enc >> 3)
    return None


def _set_vmov(out, dst, src, byp_src=False, byp_dst=False):
    if dst is None or src is None:
        return False
    out["vmov_o"] = (1 << 22) | (int(bool(byp_src)) << 21) | (int(bool(byp_dst)) << 20) | ((int(src) & 0x3ff) << 10) | (int(dst) & 0x3ff)
    return True

def _set_vrd_rs(out, selector):
    if selector is not None:
        out["vrd_o"] |= (int(selector) & 0x3ff) << 78
    out["vrd_o"] |= 1 << 77

def _unique_row(slot, raw, rows):
    if len(rows) > 1:
        raise AssertionError(f"overlapping {slot} {raw:#x}: {[r.name for r in rows]}")
    return rows[0] if rows else None


_ALU_NAMES = {
    "ABS":"abs", "ADC":"adc", "ADD":"add", "ADD_add_r_ri":"add.imm",
    "AND":"and", "ASHL":"ashl", "CLB":"clb", "CLZ":"clz", "DIVS":"divs",
    "EQ":"eq", "EQZ":"eqz", "EXTENDs16":"extend.s16", "EXTENDs8":"extend.s8",
    "EXTENDu16":"extend.u16", "EXTENDu8":"extend.u8", "GE":"ge", "GEU":"geu",
    "JL_IND":"jl $p", "JNZD":"jnzd", "J_jump_ind":"j $p", "LSHL":"lshl",
    "LT":"lt", "LTU":"ltu", "MUL_mul_r_rr":"mul", "NE":"ne", "NEZ":"nez",
    "OR":"or", "REL_COND_mLockId_imm":"rel.cond", "REL_COND_mLockId_reg":"rel.cond",
    "REL_mLockId_imm":"rel", "REL_mLockId_reg":"rel", "RET":"ret", "SBC":"sbc",
    "SELEQZ":"sel.eqz", "SELNEZ":"sel.nez", "SUB":"sub", "XOR":"xor",
    "ACQ_COND_mLockId_imm":"acq.cond", "ACQ_COND_mLockId_reg":"acq.cond",
    "ACQ_mLockId_imm":"acq", "ACQ_mLockId_reg":"acq", "MOVX_alu_cg":"movx.imm",
    "MOVX_mvx_scl":"movx.cr", "DONE":"done", "NOPX":"nopx",
}


@lru_cache(None)
def _catalog_canonical(row):
    if row is None:
        return None
    n, slot = row.name, row.slot
    if slot == "nop":
        return "nop" if n == "NOP" else None
    if slot == "alu":
        if n == "EVENT":
            return "event #%d" % 0
        return _ALU_NAMES.get(n)
    if slot == "lng":
        return {"JL":"jl.imm", "JNZ":"jnz", "JZ":"jz", "J_jump_imm":"j.imm",
                "MOVXM_lng_cg":"movxm", "NOPXM":"nopxm"}.get(n)
    if slot == "mv":
        return {"ADD_NC":"add.nc", "MOV_CNTR":"mov.cntr", "MOV_D1":"mov.d1",
                "MOV_D2":"mov.d2", "MOV_D3":"mov.d3", "MOV_D4":"mov.d4",
                "MOV_D5":"mov.d5", "MOV_D6":"mov.d6", "MOV_mv_cg":"mov.imm",
                "MOV_mv_scl":"mov.reg", "NOPM":"nopm", "VMOV_mv_w":"vmov.256",
                "VMOV_mv_x":"vmov.512", "VMOV_mv_cm":"vmov.1024"}.get(n)
    if slot == "vec":
        return "nopv" if n == "NOPV" else None
    if slot == "ldb":
        if n == "NOPB": return "nopb"
        if n.startswith("PADDB"): return "paddb"
        if n.startswith("VLDB_") and (n in ("VLDB_128_ag_idx", "VLDB_128_ag_pstm_nrm", "VLDB_2D", "VLDB_2D_128", "VLDB_3D", "VLDB_3D_128") or n.startswith("VLDB_dmw_ldb_")):
            return "vldb.128" if "128" in n else "vldb"
        return None
    if slot == "lda":
        if n == "NOPA": return "nopa"
        if n == "MOVA_lda_cg": return "mova"
        if n.startswith("PADDA"): return "padda"
        if n == "LDA_TM": return "lda.tm"
        if n.startswith("ST_S8_") or n in ("ST_2D_S8", "ST_3D_S8"): return "st.s8"
        if n.startswith("ST_S16_") or n in ("ST_2D_S16", "ST_3D_S16"): return "st.s16"
        if n.startswith("LDA_S8_") or n.startswith("LDA_2D_S8") or n.startswith("LDA_3D_S8"): return "lda.s8"
        if n.startswith("LDA_U8_") or n.startswith("LDA_2D_U8") or n.startswith("LDA_3D_U8"): return "lda.u8"
        if n.startswith("LDA_S16_") or n.startswith("LDA_2D_S16") or n.startswith("LDA_3D_S16"): return "lda.s16"
        if n.startswith("LDA_U16_") or n.startswith("LDA_2D_U16") or n.startswith("LDA_3D_U16"): return "lda.u16"
        if n.startswith("LDA_dmv_") or n in ("LDA_2D_dmv_lda_q", "LDA_3D_dmv_lda_q"): return "lda.q"
        if n.startswith("LDA_dms_") or n in ("LDA_2D_dms_lda", "LDA_3D_dms_lda"): return "lda.w"
        if n == "VLDA_128": return "vlda.128"
        if n.startswith("VLDA_dmw_lda_am") or n in ("VLDA_2D_dmw_lda_am", "VLDA_3D_dmw_lda_am"): return "vlda.am"
        if n.startswith("VLDA_dmw_lda_w") or n in ("VLDA_2D_dmw_lda_w", "VLDA_3D_dmw_lda_w"): return "vlda.w"
        if n in ("VMOV_mv_scd",): return "vmov.scd"
        if n == "VMOV_LO": return "vmov.lo.scd"
        if n == "VMOV_HI": return "vmov.hi.scd"
        if n.startswith("MOV_NB_mv_ss2scl"): return "mov.nb.ss"
        if n.startswith("MOV_mv_ss2scl"): return "mov.ss"
        return None
    if slot == "st":
        if n == "NOPS": return "nops"
        if n.startswith("PADDS"): return "padds"
        if n == "ST_TM": return "st.tm"
        if n.startswith("ST_dmv_") or n in ("ST_2D_dmv_sts_q", "ST_3D_dmv_sts_q"): return "st.q"
        if n.startswith("ST_dms_") or n in ("ST_2D_dms_sts", "ST_3D_dms_sts"): return "st.w"
        if n.startswith("VST_128_") or n in ("VST_2D_128", "VST_3D_128"): return "vst.128"
        if n.startswith("VST_dmw_sts_am") or n in ("VST_2D_dmw_sts_am", "VST_3D_dmw_sts_am"): return "vst.am"
        if n.startswith("VST_dmw_sts_w") or n in ("VST_2D_dmw_sts_w", "VST_3D_dmw_sts_w"): return "vst.w"
        if n == "VMOV_mv_mcd": return "vmov.mcd"
        if n.startswith("MOV_NB_TLAST_"): return "mov.nb.ms"
        if n.startswith("MOV_NB_"): return "mov.nb.ms"
        if n.startswith("MOV_TLAST_"): return "mov.tlast.ms"
        if n.startswith("MOV_mv_ph2ms"): return "mov.ph.ms"
        if n.startswith("MOV_mv_cph2ms"): return "mov.cph.ms"
        if n.startswith("MOV_mv_scl2ms"): return "mov.ms"
        return None
    return None


def classify_instruction(slot, raw):
    """Classify a raw slot through the generated slot_encodings catalog."""
    row = _catalog_row(slot, int(raw))
    name = _catalog_canonical(row)
    if name == "event #0" and row is not None and row.name == "EVENT":
        return "event #%d" % _catalog_operands(row, raw)["val"]
    return name


@lru_cache(None)
def field_widths(row):
    widths = {}
    for field in OPERAND_FIELDS[row.operand_begin:row.operand_begin + row.operand_count]:
        widths[field.name] = max(widths.get(field.name, 0), field.width + field.operand_lsb)
    return widths


def _operand_ok(row, key, value, width):
    """Check each field before assigning a slot to a catalog row.

    The mask fixes the addressing family and the high bit of a 3D modifier.
    ptr/dj/mod, five-bit r, two-bit q and three-bit register pairs have
    no holes. All immediate and don't-care patterns are permitted.
    """
    n, slot = row.name, row.slot
    if key == "mod" and "_3D" in n:
        return value < 4
    if key in ("ptr", "dj", "mod", "imm", "i", "ms_dst"):
        return True
    # §§2.2.1, 2.5.1, 4.3 and 8.3. No CORE_ID write or lr on MS.
    if key in ("mLdaScl", "mSclSt"):
        return reg7_mem(value) is not None
    if key == "mLdaCg":
        return reg7_mova(value) is not None
    if key in ("mMvSclDstCg", "mMvSclDst") or (key == "dst" and width == 7 and
            (n in ("MOV_mv_cg", "ADD_NC") or n.startswith("VEXTRACT"))):
        return reg7(value, allow_core=False) is not None
    if key == "mMvSclSrc" or (n.startswith("MOV_D") and key == "src"):
        return reg7(value) is not None
    if key == "mCRm":
        return value < 12
    if n == "MOVX_alu_cg" and key == "dst":
        return reg6(value) is not None
    if "scl2ms" in n and key == "src":
        return value != 5 and reg7_mem(value) is not None
    # §§2.3–4, 5.4, 6.1 and 8.2.
    if slot == "ldb":
        return _ldb_legal(row, key, value)
    if n in ("VMOV_mv_scd", "VMOV_mv_mcd"):
        return _vsel_bmx(value) is not None
    if n in ("VMOV_HI", "VMOV_LO"):
        return value < 9
    if slot == "mv" and n.startswith("VMOV_mv_"):
        return _vmov_operand(n, key, value) is not None
    if slot in ("lda", "st") and key in ("dst", "src"):
        if "dmw_" in n or "128" in n:
            return value < (36 if width == 6 else 24)
        # §§5.6, 6.4. Conversion fields are cm/bm, pack reads x.
        if "PACK" in n or "FLOOR" in n:
            return value < {4: 12, 5: 24, 6: 36}[width]
        if "UPS" in n or ("CONV" in n and slot == "lda") or (key == "src" and
                ("CONV" in n or "SRS" in n)):
            return value < (18 if width == 5 else 9)
        if "SRS" in n or "CONV" in n:
            return value < (24 if width == 5 else 12)
    # §§6.2–4 and 7.2. Scalar shift, index and comparison registers
    # use all values. Vector sources and results have holes.
    if slot == "mv":
        if n.startswith(("VBCSTSHFL", "VSHUFFLE")) and key == "dst":
            return bool(value & 1) or value < 24
        if ((n.startswith(("VUPS", "VCONV")) and key == "dst") or
                (n.startswith("VSRSM") and key == "src")):
            return value < (18 if width == 5 else 9)
        if key in ("d", "dst", "s1", "s2", "src") and width == 4:
            return value < 12
        if n.startswith(("VUPS", "VCONV", "VSRSM")) and key in ("src", "dst"):
            return value < 24
    if slot == "vec":
        if key in ("acc1", "acc2", "dst", "csrc", "cdst"):
            return value < (18 if width == 5 else 9)
        if key in ("s1", "s2", "xs1"):
            return value < 12
    return True


def row_legal(row, raw):
    if raw & row.mask != row.value or (not raw and row.slot in ("mv", "vec")):
        return False
    fields = _catalog_operands(row, raw)
    widths = field_widths(row)
    return all(_operand_ok(row, k, v, widths[k]) for k, v in fields.items())


def _catalog_row(slot, raw):
    rows = [r for r in slot_matches(slot, raw) if row_legal(r, raw)]
    return _unique_row(slot, raw, rows)


def is_tier2_encoding(slot, raw):
    row = _catalog_row(slot, raw)
    return row is not None and _catalog_canonical(row) is None


# §§4.1–2 and DEC_ALU. These are control-word values, not slot opcodes.
_ALU_OP = {
    "ADD": ALU_ADD, "SUB": ALU_SUB, "ADC": ALU_ADC, "SBC": ALU_SBC,
    "AND": ALU_AND, "OR": ALU_OR, "XOR": ALU_XOR, "EQ": ALU_EQ, "NE": ALU_NE,
    "GE": ALU_GE, "LT": ALU_LT, "GEU": ALU_GEU, "LTU": ALU_LTU,
    "LSHL": ALU_LSHL, "ASHL": ALU_ASHL, "MUL_mul_r_rr": ALU_MUL,
    "CLB": ALU_CLB, "CLZ": ALU_CLZ, "EXTENDs8": ALU_EXTS8, "EXTENDs16": ALU_EXTS16,
    "EXTENDu8": ALU_EXTU8, "EXTENDu16": ALU_EXTU16, "EQZ": ALU_EQZ,
    "NEZ": ALU_NEZ, "ABS": ALU_ABS, "DIVS": ALU_DIVS, "SELEQZ": ALU_SELEQZ,
    "SELNEZ": ALU_SELNEZ, "ADD_add_r_ri": ALU_ADD, "MOVX_alu_cg": ALU_MOVI,
    "MOVX_mvx_scl": ALU_MOVA, "JNZD": ALU_JNZD,
}


def _scalar_control(n, f, out):
    # §§8.1, 8.4. Register locks ignore bit 14 and have no immediate id.
    if n in ("DONE", "EVENT"):
        out["sys_o"] = 16 if n == "DONE" else 1 << f["val"]
        return
    if "_mLockId_" in n:
        rel = n.startswith("REL")
        reg = "mRx" in f
        out["lk_o"] = (512 | (rel << 8) | (("_COND_" in n) << 7) |
                       (reg << 6) | f.get("id", 0))
        _set_rd(out, b=f["mRy"])
        if reg:
            _set_rd(out, a=f["mRx"])
        out["iev_o"] |= 1 if rel else 2
        return
    # §4.4. JNZD consumes both the indirect target and an ALU operand.
    if n in ("J_jump_imm", "JL", "JZ", "JNZ", "J_jump_ind", "JL_IND", "JNZD", "RET"):
        kind = {"JZ": BR_Z, "JNZ": BR_NZ, "JNZD": BR_NZ}.get(n, BR_ALWAYS)
        link = n in ("JL", "JL_IND")
        tsel = BRT_IMM if "cpmaddr" in f else BRT_LR if n == "RET" else BRT_P
        out["br_o"] = kind << 23 | link << 22 | tsel << 20 | f.get("cpmaddr", 0)
        out["iev_o"] |= link << 10 | (n == "RET") << 9
        if "mPm" in f:
            _set_rd(out, bp=f["mPm"])
        if n in ("JZ", "JNZ"):
            _set_rd(out, a=f["mRx"])
        if n != "JNZD":
            return
    op = _ALU_OP[n]
    imm = 0
    if n == "MOVX_alu_cg":
        dst = reg6(f["dst"])
        imm = f["i"]
    elif n == "MOVX_mvx_scl":
        dst = sreg(CR, f["mCRm"])
        _set_rd(out, a=f["mRx"])
    elif n == "DIVS":
        dst = sreg(R, f["d0"])
        _set_rd(out, a=f["s0"], b=f["s1"])
    else:
        dst = sreg(R, f["mRx"])
        _set_rd(out, a=f["mRx0"])
        if "mRy" in f:
            _set_rd(out, b=f["mRy"])
        if "c7s" in f:
            imm = _sx(f["c7s"], 7)
    use = n in ("ADD_add_r_ri", "MOVX_alu_cg")
    out["alu_o"] = op << 21 | dst << 12 | use << 11 | (imm & 0x7ff)


def _move(n, f, out):
    if n.startswith("VMOV"):
        src = _vmov_operand(n, "src", f["src"])
        dst = _vmov_operand(n, "dst", f["dst"])

        def bypass(s):
            return s >> 8 == VF_X and s & 15 in (1, 3)

        _set_vmov(out, dst, src, bypass(src), bypass(dst))
        out["iev_o"] |= 1 << 8
        return
    # §§2.1.1, 4.3.1–2. mov.dk encodes k-1, DEC_MOV outputs k.
    imm = delay = src = 0
    if n == "MOV_CNTR":
        op, dst = MOV_CNTR, sreg(R, 16 + 2 * f["dst"])
    elif n == "MOVXM_lng_cg":
        op, dst, imm = MOV_IMM, reg7(f["mMvSclDstCg"], False), f["i"]
    elif n == "MOV_mv_cg":
        op, dst, imm = MOV_IMM, reg7(f["dst"], False), _sx(f["i"], 10)
    elif n == "ADD_NC":
        op, dst = MOV_ADD, reg7(f["dst"], False)
        src, imm = sreg(R, f["s0"]), _sx(f["imm"], 6)
    elif n == "MOV_mv_scl":
        op, dst, src = MOV_REG, reg7(f["mMvSclDst"], False), reg7(f["mMvSclSrc"])
    else:
        assert n.startswith("MOV_D")
        op, dst, src, delay = MOV_REG, sreg(R, f["dst"]), reg7(f["src"]), int(n[-1])
    if op in (MOV_REG, MOV_ADD):
        _set_rd(out, mv=src)
    out["mov_o"] = op << 53 | dst << 44 | src << 35 | delay << 32 | (imm & 0xffffffff)


def address(row, f):
    """§§5.1.1–5.4.1. The matched row determines mode and scale."""
    n = row.name
    if row.slot == "ldb":
        mode, bits, scale = _LDB_MODES[n]
    else:
        if n in ("LDA_TM", "ST_TM", "VLDA_128"):
            return AG_IDX_IMM, f["ptr"], 0, 0
        if n == "PADDA_sp_imm":
            mode, scale = AG_SP_INC, 32
        elif "_2D" in n:
            mode, scale = AG_2D, 0
        elif "_3D" in n:
            mode, scale = AG_3D, 0
        elif n.startswith(("PADDA", "PADDS")):
            mode, scale = (AG_POST_IMM, 4) if n.endswith("_imm") else (AG_POST_M, 0)
        else:
            if n.endswith("_spill"):
                mode = AG_SP_OFF
            elif n.endswith("_idx_imm"):
                mode = AG_IDX_IMM
            elif n.endswith("_pstm_nrm_imm"):
                mode = AG_POST_IMM
            elif n.endswith("_idx"):
                mode = AG_IDX_DJ
            elif n.endswith("_pstm_nrm"):
                mode = AG_POST_M
            else:
                raise AssertionError(f"missing addressing mode for {n}")
            scale = 32 if n.startswith("V") else 16 if "_dmv_" in n else 4 if "_dms_" in n else 1
        bits = field_widths(row).get("imm", 0)
    if mode == AG_SP_OFF:
        # The SP-relative interval is entirely negative, including field 0.
        offset = (f["imm"] - 4096) * scale
    else:
        offset = _signed_scaled(f["imm"], bits, scale) if bits else 0
    return mode, f.get("ptr", 0), f.get("dj", f.get("mod", 0)), offset


def _memory(row, name, f, out):
    n = row.name
    ch = {"lda": 0, "ldb": 1, "st": 2}[row.slot]
    mode, ptr, mod, imm = address(row, f)
    out["agu_o"][ch] = pack_agu(mode, ptr, mod, imm)
    out["agrd_o"][ch] = pack_agrd(ptr, mod)
    if n.startswith("PADD"):
        return
    if n == "LDA_TM":
        out["tm_o"] |= 64 | f["dst"]
        return
    if n == "ST_TM":
        out["tm_o"] |= 32
        _set_rd(out, st=reg7_mem(f["mSclSt"]))
        return
    store = n.startswith(("ST_", "VST_"))
    out["iev_o"] |= 64 if store else 128
    sdst = vdst = 0
    if name in ("lda.w", "st.w"):
        op = LS_W
        if store:
            _set_rd(out, st=reg7_mem(f["mSclSt"]))
        else:
            sdst = reg7_mem(f["mLdaScl"])
    elif name in ("lda.q", "st.q"):
        op = LS_Q
        if store:
            out["vrd_o"] |= f["src"] << 64
        else:
            vdst = vsel(VF_Q, f["dst"], 1)
    elif n.startswith("V"):
        op = LS_V128 if "128" in n else LS_V256
        operand = f["src" if store else "dst"]
        sel = _vsel_from_am6(operand) if name.endswith(".am") else _vsel_from_w5(operand)
        if store:
            _set_vrd_rs(out, sel)
        else:
            vdst = sel
    else:
        op = {"s8": LS_S8, "u8": LS_U8, "s16": LS_S16, "u16": LS_U16}[name.split(".")[1]]
        if store:
            _set_rd(out, sb=f["mRv"])
        else:
            sdst = sreg(R, f["mRa"])
    _set_ls(out, ch, op, int(store), sdst, vdst)


def decode_slot(slot, raw, out):
    row = _catalog_row(slot, raw)
    if row is None:
        return False
    name = _catalog_canonical(row)
    if name is None:
        out.setdefault("_tier2_slots", {})[slot] = raw
        return True
    n = row.name
    f = _catalog_operands(row, raw)
    if n.startswith("NOP"):
        return True
    if slot == "mv" or n == "MOVXM_lng_cg":
        _move(n, f, out)
    elif slot in ("alu", "lng"):
        _scalar_control(n, f, out)
    elif n == "MOVA_lda_cg":
        out["mova_o"] = 1 << 20 | reg7_mova(f["mLdaCg"]) << 11 | f["c11s"]
    # §§8.2–3. Only actual stream operations set cascade and stream events.
    elif n == "VMOV_mv_mcd":
        _set_vrd_rs(out, _vsel_bmx(f["src"]))
        out["mcd_o"] = 1
        out["iev_o"] |= 4
    elif n in ("VMOV_mv_scd", "VMOV_HI", "VMOV_LO"):
        sel = _vsel_bmx(f["dst"]) if n == "VMOV_mv_scd" else vsel(VF_CM, f["dst"], 15)
        out["scd_o"] = 4096 | (n == "VMOV_HI") << 11 | (n == "VMOV_LO") << 10 | sel
        out["iev_o"] |= 8
    elif "ss2scl" in n:
        out["ss_o"] = 64 | ("_NB_" in n) << 5 | f["mRa"]
        out["iev_o"] |= 32
    elif "ms_dst" in f:
        ctrl = 4096 | f["ms_dst"] << 7
        if "addr" in f:
            ctrl |= 2 << 10 | f["op"] << 2 | f["nw"]
            _set_rd(out, cm=f["addr"], st=sreg(R, f["id"]))
        elif "pcktType" in f:
            ctrl |= 1 << 10 | f["pcktType"] << 4
            _set_rd(out, st=sreg(R, f["id"]))
        else:
            _set_rd(out, st=reg7_mem(f["src"]))
        out["ms_o"] = ctrl
        out["iev_o"] |= 16
    else:
        _memory(row, name, f, out)
    return True


class DecodeModel:
    def __init__(self, tier2=0): self.tier2 = int(tier2)
    def step(self, values):
        # Pure combinational block: no state advances between samples.
        return None
    def comb(self, values):
        pkt = int(values.get("pkt_i",0)) & ((1<<128)-1)
        out = idle_outputs()
        match = None; fields = None
        for t in TEMPLATES:
            f = t.match(pkt)
            if f is not None:
                match, fields = t, f; break
        if match is None:
            out["sys_o"] = 1 << 5
            return {"sys_o": out["sys_o"]}
        good = True
        for slot in match.slots:
            if slot == "lng":
                good &= decode_slot("lng", fields[slot], out)
            elif slot in fields:
                good &= decode_slot(slot, fields[slot], out)
        if not good:
            out = idle_outputs(); out["sys_o"] = 1 << 5
            return {"sys_o": out["sys_o"]}
        tier2_slots = out.pop("_tier2_slots", {})
        if tier2_slots:
            if not self.tier2:
                out = idle_outputs(); out["sys_o"] = 1 << 5
                return {"sys_o": out["sys_o"]}
            t2 = 0
            positions = {"lda": (110,85,21), "ldb": (109,69,16), "st": (108,48,21), "mv": (107,26,22), "vec": (106,0,26)}
            for slot, raw in tier2_slots.items():
                vb, shift, width = positions[slot]
                t2 |= 1 << vb
                t2 |= (int(raw) & ((1 << width)-1)) << shift
            out["t2_o"] = t2
        return self.pack(out)
    @staticmethod
    def pack(out):
        # Arrays are packed [N-1:0], element 0 is the least significant field.
        result = dict(out)
        result["agrd_o"] = sum((int(v)&0x3f) << (6*i) for i,v in enumerate(out["agrd_o"]))
        result["agu_o"] = sum((int(v)&((1<<30)-1)) << (30*i) for i,v in enumerate(out["agu_o"]))
        result["ls_o"] = sum((int(v)&((1<<24)-1)) << (24*i) for i,v in enumerate(out["ls_o"]))
        return result

# Encoders used by directed/random stimulus. They intentionally use different
# construction paths from decode_slot to keep the model check independent.
def alu_add(dst=1,a=2,b=3): return ((a&31)<<15)|((dst&31)<<10)|((b&31)<<5)|1
# A legal rr add is enough as a non-empty representative for every ALU slot.
def lda_scalar(dst=1,ptr=0,imm=1): return (((ptr&7)<<10)|((imm&0x3f)<<4)|0xA)<<8 | ((dst&31)<<3)|1
def st_scalar(src=2,ptr=0,imm=1): return (((ptr&7)<<10)|((imm&0x3f)<<4)|0xA)<<8 | ((src&31)<<3)
def ldb_vec(dst=0,ptr=0): return (((ptr&7)<<6)|0x3)<<7 | ((dst&31)<<2)|1
def mv_imm(dst=1,imm=1):
    u=imm & 0x3ff
    return (((dst&31)<<2)<<15)|((u>>1)<<6)|3<<4|((u&1)<<3)|4
def vec_nop(): return 0x1e0
def lng_movxm(dst=1,imm=1):
    u=imm & 0xffffffff
    return ((u>>12)<<22)|(((dst&31)<<2)<<15)|(u&0xfff)<<3|1

def representative(slot, variant=0):
    return {"ldb": ldb_vec(variant&11,variant&7), "lda": lda_scalar((variant+1)&31,variant&7),
            "st": st_scalar((variant+2)&31,variant&7), "alu": alu_add((variant+3)&31,(variant+4)&31,(variant+5)&31),
            "mv": mv_imm((variant+6)&31,variant+1), "vec": vec_nop(), "lng": lng_movxm((variant+7)&31,variant+3), "nop":0}.get(slot,0)

def make_packet(template, fields=None):
    fields = {} if fields is None else dict(fields)
    for i,slot in enumerate(template.slots):
        fields.setdefault(slot, representative(slot,i))
    return template.build(fields)
