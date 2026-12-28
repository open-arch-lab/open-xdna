"""Pin-level functional coverage for ct_decode §8, TIER2=0.

The registry is constructed before any inputs arrive. A witness is an index
into the archived combinational samples and includes the observed packet.
Only scored directed inputs and deliberate length violations enter the registry.
"""
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from itertools import product
import gzip
import json

from cover import Coverage
from dec_model import (
    SLOT_W, TEMPLATES, _catalog_canonical, _catalog_operands, _catalog_row,
    _operand_ok, field_widths,
)
from dec_sweep import ROWS
from isa_encoding import slot_matches

RESULT = "ct_decode_coverage.json"
PINS = "ct_decode_pins.jsonl.gz"
WIDTHS = tuple(range(16, 129, 16))
CHANNEL = {"lda": 0, "ldb": 1, "st": 2}
NOP = {slot: 0 for slot in SLOT_W}
NOP.update(mv=0x38, vec=0x1e0)
# Fixed full-width pseudorandom witnesses from the directed probes. Only
# the bits seen at the input and a successful comparison can credit these.
PROBES = {
    "ldb": 0x9437, "lda": 0x1f5bda, "st": 0x1209b6, "alu": 0x4c487,
    "mv": 0x2ecee9, "vec": 0x25d35f6, "lng": 0x3fff9b26c22, "nop": 1,
}
IDLE = {
    "alu": ("alu_o", 31 << 21), "mov": ("mov_o", 7 << 53),
    "br": ("br_o", 15 << 22), "mova": ("mova_o", 1 << 20),
    "lock": ("lk_o", 512), "ss": ("ss_o", 64), "ms": ("ms_o", 4096),
    "scd": ("scd_o", 4096), "vmov": ("vmov_o", 1 << 22),
    "sys": ("sys_o", 63), "iev": ("iev_o", 2047), "tm": ("tm_o", 96),
    "mcd": ("mcd_o", 1), "vrd": ("vrd_o", (1 << 77) | (1 << 66)),
    "tier2": ("t2_o", 31 << 106),
    **{f"agu{i}": ("agu_o", 15 << (30*i + 26)) for i in range(3)},
    **{f"ls{i}": ("ls_o", 15 << (24*i + 20)) for i in range(3)},
}
# §4.4. Names below are architectural sources, independent of packet labels.
READS = {
    "a": ("alu", "movx.cr", "jnzd", "divs", "jz", "jnz", "lock.reg"),
    "b": ("alu", "divs", "lock"),
    "mv": ("mov.reg", "mov.dk", "add.nc"),
    "st": ("st.w", "st.tm", "word", "ph", "cph"),
    "bp": ("j $p", "jl $p", "jnzd"), "cm": ("cph",), "sb": ("st.s8", "st.s16"),
}
READ_BITS = {"a": (48, 5), "b": (43, 5), "mv": (34, 9), "st": (25, 9),
             "bp": (22, 3), "cm": (19, 3), "sb": (14, 5)}
MODES = ("none", "idx_dj", "idx_imm", "post_m", "post_imm", "2d", "3d", "sp_off", "sp_inc")
FAMILIES = {
    "all": (1, 2, 3, 4, 5, 6, 7), "nospill": (1, 2, 3, 4, 5, 6),
    "noimm": (1, 3, 5, 6), "padda": (3, 4, 5, 6, 8),
    "paddb": (3, 4, 5, 6, 8), "padds": (3, 4, 5, 6),
}
POINTER_ONLY = ("lda.tm", "st.tm", "vlda.128")
LS = {"lda.w": 1, "lda.s8": 2, "lda.u8": 3, "lda.s16": 4, "lda.u16": 5,
      "st.s8": 2, "st.s16": 4, "lda.q": 6, "vlda.w": 8, "vlda.am": 8,
      "vlda.128": 7, "vldb": 8, "vldb.128": 7, "st.w": 1, "st.q": 6,
      "vst.w": 8, "vst.am": 8, "vst.128": 7}
BRANCH = {"j.imm": (1, 0, 0), "jl.imm": (1, 1, 0), "jz": (2, 0, 0), "jnz": (3, 0, 0),
          "j $p": (1, 0, 1), "jl $p": (1, 1, 1), "jnzd": (3, 0, 1), "ret": (1, 0, 2)}
MOVES = {"mov.reg": 1, "mov.dk": 1, "mov.imm": 2, "movxm": 2, "add.nc": 3, "mov.cntr": 4}
MOVA = {0: "r", 1: "p", 2: "m", 3: "dn", 4: "dj", 5: "dc", 7: "lc"}
IMM = {"add.imm": ("DEC_ALU", 7), "movx.imm": ("DEC_ALU", 11),
       "mov.imm": ("DEC_MOV", 10), "movxm": ("DEC_MOV", 32),
       "add.nc": ("DEC_MOV", 6), "mova": ("DEC_MOVA", 11)}
VIEWS = {(0, 1): ("wl", 12), (0, 2): ("wh", 12), (0, 3): ("x", 12),
         (1, 1): ("q", 4), (2, 3): ("bml", 9), (2, 12): ("bmh", 9), (2, 15): ("cm", 9),
         (2, 1): ("amll", 9), (2, 2): ("amlh", 9), (2, 4): ("amhl", 9), (2, 8): ("amhh", 9)}
CROSSES = (("wl", "wh", "am", "q"), ("x", "bm"), ("cm",))
LOCKS = ("rel", "acq", "rel.cond", "acq.cond")
MS = ("word", "ph", "cph")
IEV = ("rel", "acq", "cput", "cget", "sput", "sget", "store", "load", "vec", "ret", "call")
# §2.2.1 distinguishes the operand classes even at a common field width.
SREG = {"mMvSclSrc": "mv.src", "mMvSclDst": "mv.dst", "mMvSclDstCg": "lng.dst",
        "mLdaCg": "mova", "mLdaScl": "lda", "mSclSt": "st"}
NONREG = {"ms_dst", "imm", "i", "cpmaddr", "c11s", "c7s", "op", "nw", "pcktType", "val"}


def length(pkt):
    # ISA §3.2. Do not use template matching to decide packet length.
    if pkt & 1 == 0:
        return 128
    if pkt & 7 == 5:
        return 48
    return {1: 16, 9: 32, 3: 64, 11: 80, 7: 96, 15: 112}[pkt & 15]


def signed(bits, width):
    sign = 1 << (width - 1)
    return (bits & (sign - 1)) - (bits & sign)


def view(sel):
    family, count = VIEWS[(sel >> 8, sel & 15)]
    idx = (sel >> 4) & 15
    if idx >= count:
        raise AssertionError(f"DEC_VSEL invalid {family}{idx}")
    return family, idx


def family(sel):
    name, _ = view(sel)
    return name[:2] if name.startswith(("am", "bm")) else name


@lru_cache(None)
def registers(row):
    result = {}
    for key, width in field_widths(row).items():
        if key in NONREG or (key == "id" and width == 6):
            continue
        valid = frozenset(v for v in range(1 << width) if _operand_ok(row, key, v, width))
        result[key] = (width, valid, min(valid), max(valid))
    return result


def sreg_role(row, key):
    if row.name == "MOVX_alu_cg" and key == "dst":
        return "movx"
    if "scl2ms" in row.name and key == "src":
        return "ms"
    return SREG.get(key)


def addr_family(name):
    if name.startswith("padd"):
        return name
    if name == "vldb.128":
        return "noimm"
    if name == "vldb" or name.endswith((".s8", ".s16", ".u8", ".u16")):
        return "nospill"
    return "all"


@lru_cache(None)
def limits(row):
    # §5.1.1 and §5.2. SP offsets occupy the negative interval. Pointer
    # increments, including SP increments, use signed two's complement.
    name = _catalog_canonical(row)
    width = field_widths(row)["imm"]
    if name.startswith("padd"):
        scale = 32 if row.name.endswith("_sp_imm") else 4
    elif name.endswith(".w") and not name.startswith("v"):
        scale = 4
    elif name.endswith(".q"):
        scale = 16
    else:
        scale = 32 if name.startswith("v") else 1
    if row.name.endswith("_spill"):
        return scale, {"min": (0, -4096 * scale), "max": (4095, -scale)}
    sign = 1 << (width - 1)
    return scale, {"min": (sign, -sign * scale), "max": (sign - 1, (sign - 1) * scale)}


def required():
    for w in WIDTHS:
        yield f"DEC_ENV_LEN/clean/{w}"
        if w < 128:
            yield f"DEC_ENV_LEN/above/{w}"
            yield f"DEC_NO_TEMPLATE/length/{w}"
    yield "DEC_NO_TEMPLATE/fill/one_bit"
    for t in TEMPLATES:
        yield f"DEC_SLOT/nonempty/{t.name}"
        for slot in t.slots:
            yield f"DEC_SLOT/decoded/{t.name}.{slot}"
        if "vec" in t.slots:
            yield f"DEC_SLOT/vec_nonempty/{t.name}"
    for name in IDLE:
        yield f"DEC_IDLE/unit/{name}"
    yield "DEC_IDLE/nop/full"
    for row in ROWS:
        if not _catalog_canonical(row):
            yield f"DEC_TIER2/format/{row.slot}.{row.name}"
            continue
        yield f"DEC_TIER1/encoding/{row.slot}.{row.name}"
        for key, (width, valid, _, _) in registers(row).items():
            field = f"{row.slot}.{row.name}.{key}"
            for edge in ("min", "max"):
                yield f"DEC_TIER1/{edge}/{field}"
            for v in range(1 << width):
                rule = "DEC_TIER1/register" if v in valid else "DEC_RESERVED/invalid"
                yield f"{rule}/{field}.{v}"
        if row.slot in CHANNEL and "imm" in field_widths(row):
            scale, edges = limits(row)
            for edge in edges:
                group = "spill" if row.name.endswith("_spill") else "step"
                yield f"DEC_AGU/{group}/{row.name}.x{scale}.{edge}"
    for slot in SLOT_W:
        yield f"DEC_RESERVED/probe/{slot}"
        yield f"DEC_RESERVED/unassigned/{slot}"
        yield f"DEC_ERR_ALL/reserved/{slot}"
        if slot in ("lda", "ldb", "st", "mv", "vec"):
            yield f"DEC_ERR_ALL/tier2/{slot}"
    for variant in ("unpack_x11", "paddb_x12"):
        yield f"DEC_RESERVED/alias/{variant}"
    for role in (*SREG.values(), "ms", "movx"):
        for code in range(64 if role == "movx" else 128):
            yield f"DEC_SREG/{role}/{code}"
    for field, sources in READS.items():
        for src in sources:
            yield f"DEC_RD/{field}/{src}"
    for fam, modes in FAMILIES.items():
        for mode in modes:
            yield f"DEC_AGU/{fam}/{MODES[mode]}"
    for name in POINTER_ONLY:
        yield f"DEC_AGU/pointer/{name}"
    for op in range(1, 32):
        yield f"DEC_ALU/op/{op}"
    for name, (rule, _) in IMM.items():
        for edge in ("min", "max"):
            yield f"{rule}/imm/{name}.{edge}"
    for name in MOVES:
        yield f"DEC_MOV/form/{name}"
    for delay in range(1, 7):
        yield f"DEC_MOV/delay/{delay}"
    for name in MOVA.values():
        yield f"DEC_MOVA/dst/{name}"
    for name in BRANCH:
        yield f"DEC_BR/form/{name}"
    for name in LS:
        yield f"DEC_LS/form/{name}"
    for kind, count in VIEWS.values():
        for idx in range(count):
            yield f"DEC_VSEL/{kind}/{idx}"
    for name in ("vst", "vst.128", "vmov.mcd", "st.q"):
        yield f"DEC_VRD/source/{name}"
    for group in CROSSES:
        for src, dst in product(group, repeat=2):
            yield f"DEC_VMOV/{src}/{dst}"
    for name in LOCKS:
        for variant in ("imm0", "imm63", "reg0", "reg1"):
            yield f"DEC_LOCK/{name}/{variant}"
    for kind in MS:
        for dst in range(8):
            yield f"DEC_STREAM/{kind}/{dst}"
    for form in ("vmov.scd", "vmov.lo.scd", "vmov.hi.scd"):
        yield f"DEC_SCD/read/{form}"
    yield "DEC_SYS/done/set"
    for i in range(4):
        yield f"DEC_SYS/event/{i}"
    for name in IEV:
        yield f"DEC_IEV/single/{name}"
    yield "DEC_IEV/multiple/same_packet"


def register_hits(slot, raw, owner):
    # Test fixed-bit candidates separately: an out-of-domain selector can
    # legitimately change the owner. Require all other operands to be legal.
    for row in slot_matches(slot, raw):
        if not _catalog_canonical(row):
            continue
        fields = _catalog_operands(row, raw)
        regs = registers(row)
        bad = [key for key, (_, domain, _, _) in regs.items() if fields[key] not in domain]
        if len(bad) > 1:
            continue
        for key, (_, _, first, last) in regs.items():
            if bad and key != bad[0]:
                continue
            value = fields[key]
            field = f"{slot}.{row.name}.{key}"
            if bad and row != owner:
                yield f"DEC_RESERVED/invalid/{field}.{value}"
            elif row == owner and not bad:
                yield f"DEC_TIER1/register/{field}.{value}"
                if value == first:
                    yield f"DEC_TIER1/min/{field}"
                if value == last:
                    yield f"DEC_TIER1/max/{field}"
            else:
                raise AssertionError(f"DEC_TIER1 unexpected owner {field}={value}")
            role = sreg_role(row, key)
            if role:
                yield f"DEC_SREG/{role}/{value}"


def read_sources(name, row, fields):
    if row.slot == "alu":
        if "mLockId" in row.name:
            yield "b", "lock"
            if "mRx" in fields:
                yield "a", "lock.reg"
        elif name == "divs":
            yield "a", "divs"
            yield "b", "divs"
        elif name in ("movx.cr", "jnzd"):
            yield "a", name
        else:
            if "mRx0" in fields:
                yield "a", "alu"
            if "mRy" in fields:
                yield "b", "alu"
        if "mPm" in fields:
            yield "bp", name
    elif name in ("jz", "jnz"):
        yield "a", name
    elif name in ("mov.reg", "mov.dk", "add.nc"):
        yield "mv", name
    elif name in ("st.s8", "st.s16"):
        yield "sb", name
    elif name in ("st.w", "st.tm"):
        yield "st", name
    elif "ms_dst" in fields:
        if "addr" in fields:
            yield "cm", "cph"
            yield "st", "cph"
        else:
            yield "st", "ph" if "pcktType" in fields else "word"


def memory_hits(row, name, fields, out):
    ch = CHANNEL[row.slot]
    ag = (out["agu_o"] >> (30 * ch)) & 0x3fffffff
    ls = (out["ls_o"] >> (24 * ch)) & 0xffffff
    mode, offset = ag >> 26, signed(ag, 20)
    if name in POINTER_ONLY:
        if mode == 2 and offset == 0:
            yield f"DEC_AGU/pointer/{name}"
    elif name in LS or name.startswith("padd"):
        fam = addr_family(name)
        if mode in FAMILIES[fam]:
            yield f"DEC_AGU/{fam}/{MODES[mode]}"
        if "imm" in fields:
            scale, edges = limits(row)
            group = "spill" if row.name.endswith("_spill") else "step"
            for edge, pair in edges.items():
                if (fields["imm"], offset) == pair:
                    yield f"DEC_AGU/{group}/{row.name}.x{scale}.{edge}"
    if name in LS:
        store = name.startswith(("st.", "vst."))
        if ls >> 19 == (LS[name] << 1) | store:
            yield f"DEC_LS/form/{name}"
            if LS[name] >= 6 and not store:
                kind, idx = view(ls & 1023)
                yield f"DEC_VSEL/{kind}/{idx}"
    if name == "st.q" and (out["vrd_o"] >> 64) & 3 == fields["src"]:
        yield "DEC_VRD/source/st.q"
    if name in ("vst.w", "vst.am", "vst.128", "vmov.mcd") and out["vrd_o"] & (1 << 77):
        form = "vst" if name in ("vst.w", "vst.am") else name
        yield f"DEC_VRD/source/{form}"
        kind, idx = view(out["vrd_o"] >> 78)
        yield f"DEC_VSEL/{kind}/{idx}"
    if name.startswith("vmov.") and name.endswith("scd") and out["scd_o"] & 4096:
        yield f"DEC_SCD/read/{name}"
        kind, idx = view(out["scd_o"] & 1023)
        yield f"DEC_VSEL/{kind}/{idx}"
    if "ms_dst" in fields and out["ms_o"] & 4096:
        kind, dst = (out["ms_o"] >> 10) & 3, (out["ms_o"] >> 7) & 7
        if dst == fields["ms_dst"]:
            yield f"DEC_STREAM/{MS[kind]}/{dst}"


def instruction_hits(row, raw, out, masks):
    name = _catalog_canonical(row)
    fields = _catalog_operands(row, raw)
    if row.name.startswith("MOV_D"):
        name = "mov.dk"
    yield f"DEC_TIER1/encoding/{row.slot}.{row.name}"
    for key, origin in read_sources(name, row, fields):
        shift, width = READ_BITS[key]
        mask = ((1 << width) - 1) << shift
        # A nonzero address distinguishes a missing read from the default.
        if masks["rd_o"] & mask == mask and out["rd_o"] & mask:
            yield f"DEC_RD/{key}/{origin}"
    if name in BRANCH:
        br = out["br_o"]
        if (br >> 23, (br >> 22) & 1, (br >> 20) & 3) == BRANCH[name]:
            yield f"DEC_BR/form/{name}"
    if name in IMM:
        rule, width = IMM[name]
        bits = out[{"DEC_ALU": "alu_o", "DEC_MOV": "mov_o", "DEC_MOVA": "mova_o"}[rule]]
        value = signed(bits, 32 if rule == "DEC_MOV" else 11)
        if value == -(1 << (width - 1)):
            yield f"{rule}/imm/{name}.min"
        if value == (1 << (width - 1)) - 1:
            yield f"{rule}/imm/{name}.max"
    if name in MOVES and out["mov_o"] >> 53 == MOVES[name]:
        yield f"DEC_MOV/form/{name}"
        if name == "mov.dk":
            yield f"DEC_MOV/delay/{(out['mov_o'] >> 32) & 7}"
    if name == "mova" and out["mova_o"] >> 20:
        cls = (out["mova_o"] >> 16) & 15
        yield f"DEC_MOVA/dst/{MOVA[cls]}"
    if row.slot in CHANNEL:
        yield from memory_hits(row, name, fields, out)
    elif row.slot == "mv" and out["vmov_o"] >> 22:
        src, dst = (out["vmov_o"] >> 10) & 1023, out["vmov_o"] & 1023
        yield f"DEC_VMOV/{family(src)}/{family(dst)}"
        for sel in (src, dst):
            kind, idx = view(sel)
            yield f"DEC_VSEL/{kind}/{idx}"
    elif row.slot == "alu":
        op = out["alu_o"] >> 21
        if op:
            yield f"DEC_ALU/op/{op}"
        if name in LOCKS and out["lk_o"] & 512:
            if out["lk_o"] & 64:
                yield f"DEC_LOCK/{name}/reg{(raw >> 14) & 1}"
            elif out["lk_o"] & 63 in (0, 63):
                yield f"DEC_LOCK/{name}/imm{out['lk_o'] & 63}"
        if name == "done" and out["sys_o"] & 16:
            yield "DEC_SYS/done/set"
        if row.name == "EVENT" and out["sys_o"] == 1 << fields["val"]:
            yield f"DEC_SYS/event/{fields['val']}"


def decoded_slot(slot, row, out, masks):
    """Require a scored output for this particular slot in this template."""
    name = _catalog_canonical(row)
    if slot in CHANNEL:
        ch = CHANNEL[slot]
        if name in LS:
            return (out["ls_o"] >> (24 * ch + 20)) & 15 == LS[name]
        if name.startswith("padd"):
            return (out["agu_o"] >> (30 * ch + 26)) & 15 != 0
        if name.endswith(".tm"):
            return bool(out["tm_o"] & (64 if slot == "lda" else 32))
        if name == "mova":
            return bool(out["mova_o"] >> 20)
        if "2ms" in row.name:
            return bool(out["ms_o"] >> 12)
        if "ss2scl" in row.name:
            return bool(out["ss_o"] >> 6)
        return bool(out["scd_o"] >> 12) if slot == "lda" else bool(out["mcd_o"])
    if name in BRANCH:
        return bool(out["br_o"] >> 23)
    if slot == "alu":
        if name in LOCKS:
            return bool(out["lk_o"] >> 9)
        if row.name in ("EVENT", "DONE"):
            return bool(out["sys_o"] & 31)
        return bool(out["alu_o"] >> 21)
    if slot in ("mv", "lng"):
        if name.startswith("vmov"):
            return bool(out["vmov_o"] >> 22)
        return bool(out["mov_o"] >> 53)
    if slot == "vec":
        # At TIER2=0, only NOPV can appear in a valid packet.
        return name == "nopv" and masks["t2_o"] & (1 << 106) and not out["t2_o"] & (1 << 106)
    return slot == "nop" and name == "nop" and not out["sys_o"] & 32


def packet_hits(pkt, out, masks):
    width = length(pkt)
    if pkt >> width:
        # Never use a length violation to fill a normal packet bin.
        yield f"DEC_ENV_LEN/above/{width}"
        return
    yield f"DEC_ENV_LEN/clean/{width}"
    err = bool(out["sys_o"] & 32)
    for t in TEMPLATES:
        fields = t.match(pkt)
        if fields is not None:
            break
    else:
        if err:
            yield f"DEC_NO_TEMPLATE/length/{width}"
            # §3.3.1 I16_NOP: only a single fill bit in [14:4] is set.
            if width == 16 and not pkt & 0x8000 and (pkt >> 4).bit_count() == 1:
                yield "DEC_NO_TEMPLATE/fill/one_bit"
        return

    rows = {slot: _catalog_row(slot, raw) for slot, raw in fields.items()}
    errors = {slot for slot, row in rows.items() if not _catalog_canonical(row)}
    if err != bool(errors):
        raise AssertionError(f"DEC_ERR_ALL classification disagreement {pkt:#x}")
    active = {s for s, raw in fields.items() if raw != NOP[s]}
    ordinary = set(fields) - {"vec", "nop"}
    for slot, raw in fields.items():
        if errors - {slot}:
            continue
        row = rows[slot]
        if len(fields) == 1 and raw == PROBES[slot]:
            yield f"DEC_RESERVED/probe/{slot}"
        yield from register_hits(slot, raw, row)
        if slot == "ldb" and raw == 0xd8 and row and row.name == "VLDB_UNPACK_D8_D4_ag_idx":
            yield "DEC_RESERVED/alias/unpack_x11"
        if slot == "ldb" and raw == 0xe0 and row and row.name == "PADDB_sp_imm":
            yield "DEC_RESERVED/alias/paddb_x12"
        if err:
            if row is None:
                yield f"DEC_RESERVED/unassigned/{slot}"
            else:
                yield f"DEC_TIER2/format/{slot}.{row.name}"
                if slot == "vec" and ordinary <= active:
                    yield f"DEC_SLOT/vec_nonempty/{t.name}"
            # Exactly one failing slot and at least one legal peer. All
            # ordinary peers must actually be doing work.
            if len(fields) > 1 and (ordinary - {slot}) <= active:
                reason = "reserved" if row is None else "tier2"
                yield f"DEC_ERR_ALL/{reason}/{slot}"
        else:
            yield from instruction_hits(row, raw, out, masks)
    if err:
        return
    if ordinary <= active:
        yield f"DEC_SLOT/nonempty/{t.name}"
        for slot, row in rows.items():
            if decoded_slot(slot, row, out, masks):
                yield f"DEC_SLOT/decoded/{t.name}.{slot}"
    for name, (port, mask) in IDLE.items():
        if masks[port] & mask == mask and out[port] & mask == 0:
            yield f"DEC_IDLE/unit/{name}"
    if width == 128 and len(fields) == 6 and not active:
        yield "DEC_IDLE/nop/full"
    event = out["iev_o"]
    if event.bit_count() == 1:
        yield f"DEC_IEV/single/{IEV[event.bit_length() - 1]}"
    if event.bit_count() >= 2:
        yield "DEC_IEV/multiple/same_packet"


def compared_hits(pkt, expected, actual):
    """Check defined bits before deriving any bins, including offline replay."""
    masks, values = {}, {}
    for port, (reference, mask) in expected.items():
        masks[port] = mask
        values[port] = actual[port] & mask
        if values[port] != reference & mask:
            raise AssertionError(f"scoreboard DEC_SLOT {port} at pkt_i={pkt:#x}")
    if "agu_o" in expected:
        for ch in range(3):
            if ((actual["agu_o"] >> (30*ch + 20)) ^ (actual["agrd_o"] >> (6*ch))) & 63:
                raise AssertionError(f"scoreboard DEC_AGU ch={ch} at pkt_i={pkt:#x}")
    return set(packet_hits(pkt, values, masks))


class DecodeCoverage:
    def __init__(self):
        self.bins = Coverage(sorted(required()))
        self.first = {}

    def observe(self, index, pkt, points):
        for point in points:
            self.bins.hit(point)
            self.first.setdefault(point, [index, hex(pkt)])

    def missing(self):
        return {p for p, n in self.bins.counts.items() if not n}


def write_results(seed, phases):
    """Archive sampled pins, not input plans. Only measured runs call this."""
    measured = DecodeCoverage()
    stats = {}
    index = 0
    with gzip.open(PINS, "wt", encoding="utf-8", compresslevel=3) as archive:
        for phase, records in phases.items():
            digest = sha256()
            comparisons = Counter()
            errors = 0
            for record in records:
                pkt = record["pkt_i"]
                expected, actual = record["expected"], record["actual"]
                digest.update(pkt.to_bytes(16, "little"))
                errors += bool(actual["sys_o"] & 32)
                for port, (_, mask) in expected.items():
                    if mask:
                        comparisons[port] += 1
                if phase == "random":
                    continue
                if bool(pkt >> length(pkt)) != (phase == "violation"):
                    raise AssertionError(f"DEC_ENV_LEN unexpected packet {pkt:#x}")
                points = compared_hits(pkt, expected, actual)
                measured.observe(index, pkt, points)
                # Retain full AGU and AGRD values for equality checks. Other
                # undefined payload bits are omitted even on a rejected packet.
                observed = {p: actual[p] if p in ("agrd_o", "agu_o") else actual[p] & m
                            for p, (_, m) in expected.items()}
                archive.write(json.dumps([index, hex(pkt), observed], separators=(",", ":")) + "\n")
                index += 1
            stats[phase] = {"packets": len(records), "error_packets": errors,
                            "pkt_sha256": digest.hexdigest(), "compared_ports": dict(comparisons)}
    report = measured.bins.finish(RESULT, {"seed": seed, "tier2": 0, "stimulus": stats,
                                          "witness": measured.first, "archive": PINS})
    print(f"ct_decode functional coverage {len(report['witness'])}/{len(report['coverage'])}")
