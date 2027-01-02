"""Packet construction and pin-level functional coverage for ct_decode."""

from functools import lru_cache
from itertools import product

from ports import Ports
from ct_decode_env import packet_bytes
import ct_decode_model as isa


TIER2 = Ports("ct_decode").params["TIER2"]
INS = {ins.name: ins for ins in isa.INSTRUCTIONS}
SP_STEPS = {ins.slot: ins for ins in isa.INSTRUCTIONS if ins.name.endswith("_sp_imm")}
AM_SPILL = INS["VST_dmw_sts_am_ag_spill"]
NOP = {slot: next(i.value for i in rows if i.nop) for slot, rows in isa.BY_SLOT.items()}
FORMATS = {slot: [t for t in isa.TEMPLATES if slot in t.offsets] for slot in isa.WIDTH}
ACTIVE = {slot: [i for i in rows if not i.nop and (i.tier == 1 or TIER2)]
          for slot, rows in isa.BY_SLOT.items()}


@lru_cache(None)
def codes(kind, width):
    """All legal codes for a small field. Keep large immediates as ranges."""
    domain = range(1 << width)
    if kind in isa.SCALAR_TYPES or kind in isa.VECTOR_TYPES or kind == "mCRm":
        return tuple(code for code in domain if isa.operand(kind, code) is not None)
    return domain


def limits(field):
    """First/last legal register code or arithmetic endpoints before scaling."""
    kind = field.kind
    if kind.startswith("simm") or (kind.startswith("imm") and "x" in kind
                                    and kind not in isa.SP_OFFSET):
        sign = 1 << (field.width - 1)
        return sign, sign - 1
    domain = codes(kind, field.width)
    return domain[0], domain[-1]


def encode(ins, **values):
    word = ins.value
    for key, field in ins.fields.items():
        code = values.get(key, codes(field.kind, field.width)[0])
        for offset, mask, low in field.slices:
            word |= ((code >> low) & mask) << offset
    return word


def pack(template, words):
    return template.value | sum(words.get(slot, NOP[slot]) << offset
                                for slot, offset in template.offsets.items())


def packet(**words):
    """Shortest template carrying the requested slots. Fill the rest with NOPs."""
    template = min((t for t in isa.TEMPLATES if words.keys() <= t.offsets.keys()),
                   key=lambda t: t.size)
    return pack(template, words)


def single(name, **fields):
    ins = INS[name]
    return packet(**{ins.slot: encode(ins, **fields)})


def random_word(rng, ins, legal=True):
    fields = {}
    for key, field in ins.fields.items():
        if not legal:
            fields[key] = rng.getrandbits(field.width)
        elif rng.random() < 0.3:
            fields[key] = rng.choice(limits(field))
        else:
            fields[key] = rng.choice(codes(field.kind, field.width))
    return encode(ins, **fields) | (rng.getrandbits(isa.WIDTH[ins.slot]) & ins.ignored)


def companions(rng, template, empty_rate):
    words = {}
    for slot in template.offsets:
        if not ACTIVE[slot] or rng.random() < empty_rate:
            words[slot] = NOP[slot]
        else:
            words[slot] = random_word(rng, rng.choice(ACTIVE[slot]))
    return words


def stack_packets(rng):
    """DEC_AGU, DEC_RESERVED. Keep the other slots legal in both tier configurations."""
    for _ in range(64):
        for slot, ins in SP_STEPS.items():
            template = rng.choice(FORMATS[slot])
            words = companions(rng, template, 0.2)
            words[slot] = random_word(rng, ins)
            yield pack(template, words)

        # Change only the am source in a vst spill. Codes 50, 54, 58 and 62
        # give padds [sp] with all four combinations of its ignored bits.
        template = rng.choice(FORMATS["st"])
        words = companions(rng, template, 0.2)
        offset = rng.getrandbits(12)
        alias = rng.randrange(50, 64, 4)
        reserved = rng.choice((rng.randrange(36, 48), alias - 2))
        for src in (rng.randrange(36), reserved, alias):
            words["st"] = encode(AM_SPILL, imm=offset, src=src)
            yield pack(template, words)


def random_packets(rng):
    # Stratify the rare encodings. Operands, neighboring slots, packet order
    # and (for the instruction sweep) the choice of template change every seed.
    templates = list(isa.TEMPLATES)
    rng.shuffle(templates)
    for template in templates:
        yield pack(template, companions(rng, template, 0))

    instructions = list(isa.INSTRUCTIONS)
    rng.shuffle(instructions)
    for ins in instructions:
        template = rng.choice(FORMATS[ins.slot])
        words = companions(rng, template, rng.random())
        words[ins.slot] = random_word(rng, ins)
        yield pack(template, words)

    # Give each slot some full-width noise in an otherwise legal packet.
    for _ in range(64):
        for slot, formats in FORMATS.items():
            template = rng.choice(formats)
            words = companions(rng, template, 0.2)
            words[slot] = rng.getrandbits(isa.WIDTH[slot])
            yield pack(template, words)

    yield from stack_packets(rng)

    # Vary occupancy and the rate of malformed encodings independently.
    previous = 1
    for cycle in range(5000):
        if cycle % 101 == 0:
            empty_rate = rng.choice((0.0, 0.12, 0.35, 0.85))
        if cycle % 67 == 0:
            disturb_rate = rng.choice((0.1, 0.35, 0.65, 0.9))
        template = rng.choice(templates)
        words = companions(rng, template, empty_rate)
        value = pack(template, words)
        if rng.random() < disturb_rate:
            mode = rng.choices(("one", "all", "fixed", "noise", "repeat"), (45, 15, 23, 12, 5))[0]
            if mode == "fixed":
                fixed = [bit for bit in range(8 * template.size) if template.mask >> bit & 1]
                value ^= 1 << rng.choice(fixed)
            elif mode == "noise":
                value = rng.getrandbits(128)
            elif mode == "repeat":
                value = previous
            else:
                slots = words if mode == "all" else [rng.choice(list(words))]
                for slot in slots:
                    action = rng.randrange(4)
                    if action == 0:
                        words[slot] = rng.getrandbits(isa.WIDTH[slot])
                    elif action == 1:
                        words[slot] = random_word(rng, rng.choice(isa.BY_SLOT[slot]), legal=False)
                    else:
                        base = words[slot] if action == 2 else NOP[slot]
                        words[slot] = base ^ (1 << rng.randrange(isa.WIDTH[slot]))
                value = pack(template, words)
        # A changed prefix may shorten the packet (DEC_ENV_LEN).
        previous = value & ((1 << (8 * packet_bytes(value))) - 1)
        yield previous


def random_trace(ports, rng):
    # No registered outputs or feedback. Every cycle presents one D packet.
    for value in random_packets(rng):
        yield {"pkt_i": value}


# Coverage is per parameter build. Disabled tier 2 instructions are still
# exercised one at a time, with err and the five valid bits observable.
POINTS = {}
EXCLUDED = {}
if TIER2:
    EXCLUDED["DEC_TIER2_3"] = "Section 4.3 requires TIER2=0 for this point."
else:
    for point in ("DEC_VRD_2", "DEC_VBYP_1", "DEC_VBYP_2"):
        EXCLUDED[point] = "Sections 4.3 and 7 leave vrd_o undefined on disabled tier 2 instructions."
    EXCLUDED["DEC_T2_1"] = "DEC_TIER2 forces all five valid bits low when TIER2=0."


def bins(prefix, cases, description):
    for suffix in cases:
        POINTS[f"{prefix}_{suffix}"] = f"{description} ({suffix})"


ENDS = ("MIN", "MAX")
MOVES = ("MOV_mv_scl", "MOV_D", "MOV_mv_cg", "MOVXM_lng_cg", "ADD_NC", "MOV_CNTR")
BRANCHES = ("J_jump_imm", "JL", "JZ", "JNZ", "J_jump_ind", "JL_IND", "JNZD", "RET")
MOVA_CLASSES = {0: "R", 1: "P", 2: "M", 3: "DN", 4: "DJ", 5: "DC", 7: "LC"}
SCALAR_FORMS = {
    "MOVX_alu_cg": "dst", "MOVA_lda_cg": "mLdaCg", "LDA_dms_lda_idx": "mLdaScl",
    "ST_dms_sts_idx": "mSclSt", "MOV_mv_scl2ms": "src", "MOV_mv_scl": "mMvSclDst",
    "MOV_D1": "src", "MOV_mv_cg": "dst",
}
SCALAR_FIELDS = {INS[name].fields[key].kind: INS[name].fields[key]
                 for name, key in SCALAR_FORMS.items()}
IMM_OUTPUT = {
    "ADD_add_r_ri": ("DEC_ALU_2", "c7s"), "MOVX_alu_cg": ("DEC_ALU_2", "i"),
    "MOV_mv_cg": ("DEC_MOV_3", "i"), "MOVXM_lng_cg": ("DEC_MOV_3", "i"),
    "ADD_NC": ("DEC_MOV_3", "imm"), "MOVA_lda_cg": ("DEC_MOVA_2", "c11s"),
}


def registers(ins):
    return {k: f for k, f in ins.fields.items()
            if not f.kind.startswith(("simm", "imm", "addr", "t02u"))}


def uses_memory(ins):
    return (ins.slot in isa.CHANNEL and ins.mnemonic.startswith(("lda", "st", "vlda", "vldb", "vst"))
            and not ins.mnemonic.endswith(".tm"))


def address_group(ins):
    """ISA 5.1.1 distinguishes the three AGU fields even for equal modes."""
    if not uses_memory(ins):
        return None
    op = ins.mnemonic
    if ins.slot == "ldb":
        if ".128" in op or ".unpack" in op:
            return "ag_no_imm"
        return "ag_nospill" if ins.tier == 1 else None
    if op == "vlda.128":
        return None
    if "mRa" in ins.fields or "mRv" in ins.fields or ins.tier == 2:
        return "ag_nospill"
    return "ag_all"


def address_immediate(ins):
    if ins.slot in isa.CHANNEL:
        for key in ("imm", "post"):
            if key in ins.fields:
                field = ins.fields[key]
                return ("DEC_AGU_3" if field.kind in isa.SP_OFFSET else "DEC_AGU_2"), key
    return None


def read_sources(ins):
    """Map the operand names in section 4.4 to the read ports they use.
    Keep the source instruction in the point name, including addressing forms.
    """
    scalar, vector = [], []
    fields, name = ins.fields, ins.name
    if ins.slot == "alu":
        if {"mRx0", "s0"} & fields.keys() or name == "MOVX_mvx_scl" or name.endswith("_reg"):
            scalar.append("a")
        if {"mRy", "s1"} & fields.keys():
            scalar.append("b")
        if "mPm" in fields:
            scalar.append("bp")
    elif ins.slot == "lng" and "mRx" in fields:
        scalar.append("a")
    elif ins.slot == "mv" and ins.tier == 1:
        if name == "MOV_mv_scl" or name.startswith("MOV_D") or name == "ADD_NC":
            scalar.append("mv")
    elif ins.slot == "mv":
        for key, field in fields.items():
            if key in ("dst", "d", "cmp"):
                continue
            if field.kind in isa.VP_INDEX:
                scalar.append("vp")
            elif key in ("shft", "pre"):
                scalar.append("s1")
            elif field.kind in isa.VECTOR_TYPES:
                vector.append("mvb" if field.kind == "mXn" else "mva")
    elif ins.slot == "vec":
        if "c" in fields:
            scalar.append("vc")
        vector.extend(port for key, port in isa.VEC_READ.items() if key in fields)
        if "qxs2" in fields:
            vector.extend(("vcb", "vcq"))
    elif ins.slot == "lda":
        if "mRv" in fields:
            scalar.append("sb")
        if "shft" in fields:
            scalar.append("s7")
    elif ins.slot == "st":
        if "mSclSt" in fields or "2ms" in name:
            scalar.append("st")
        if "addr" in fields:
            scalar.append("cm")
        if "shft" in fields:
            scalar.append("s1s")
        if "src" in fields and fields["src"].kind in isa.VECTOR_TYPES:
            vector.append("rq" if fields["src"].kind == "mQQa" else "rs")
    elif ins.slot == "ldb" and "src" in fields:
        vector.append("ru" if name.startswith("VUNPACK") else "r4")
    return scalar, vector


READS = {ins: read_sources(ins) for ins in isa.INSTRUCTIONS}
REGISTERS = {ins: registers(ins) for ins in isa.INSTRUCTIONS}
IMMEDIATES = {ins: IMM_OUTPUT.get(ins.name) or address_immediate(ins) for ins in isa.INSTRUCTIONS}

# ISA 2.3 and 2.4. Name both halves and all four quarters separately.
W_NAMES = ("wl", "wh")
AM_NAMES = ("amll", "amlh", "amhl", "amhh")
BM_NAMES = ("bml", "bmh")
COUNTS = {"wl": 12, "wh": 12, "x": 12, "q": 4, "cm": 9,
          **dict.fromkeys(AM_NAMES + BM_NAMES, 9)}
if TIER2:
    COUNTS.update(y=4, qx=4, qwl=4, qwh=4)
VIEWS = {"rs": W_NAMES + AM_NAMES + BM_NAMES + ("x",), "rq": ("q",)}
if TIER2:
    VIEWS["rs"] += ("cm",)
    VIEWS.update(r4=W_NAMES, ru=W_NAMES, mva=W_NAMES + BM_NAMES + ("x",), mvb=("x",),
                 vca=("x", "y"), vcb=("x",), vcq=("q",),
                 ac1=BM_NAMES + ("cm",), ac2=BM_NAMES + ("cm",))


def names(views):
    for view in views:
        for index in range(COUNTS[view]):
            yield f"{view}{index + (2 if view == 'y' else 0)}"


def view_of(sel):
    mask, idx = sel["mask"], sel["idx"]
    if sel["file"] == isa.VF_X:
        return {1: "wl", 2: "wh", 3: "x", 15: "y"}[mask], idx // 2 if mask == 15 else idx
    if sel["file"] == isa.VF_Q:
        return "q", idx
    return {1: "amll", 2: "amlh", 4: "amhl", 8: "amhh", 3: "bml", 12: "bmh", 15: "cm"}[mask], idx


def idle_units(out):
    for index in range(3):
        if out["agu_o"][index]["mode"] == 0:
            yield f"agu{index}"
        if out["ls_o"][index]["op"] == 0:
            yield f"ls{index}"
    for unit in ("alu", "mov"):
        if out[unit + "_o"]["op"] == 0:
            yield unit
    for unit in ("mova", "lk", "ss", "ms", "scd", "vmov"):
        if not out[unit + "_o"]["valid"]:
            yield unit
    if not (out["br_o"]["kind"] or out["br_o"]["link"]):
        yield "br"
    for unit in ("sys", "iev"):
        if not any(out[unit + "_o"].values()):
            yield unit
    if not (out["tm_o"]["ld"] or out["tm_o"]["st"]):
        yield "tm"
    if not out["mcd_o"]:
        yield "mcd"
    if not any(out["vrd_o"][key + "_en"] for key in ("rs", "r4", "ru")):
        yield "vrd"
    if not any(out["t2_o"][slot + "_v"] for slot in isa.T2_SLOTS):
        yield "t2"


def instruction_points(ins):
    prefix = f"DEC_TIER{ins.tier}"
    bins(prefix + "_1", [ins.name], "Recognized encoding with the configured tier policy")
    if REGISTERS[ins]:
        bins(f"{prefix}_2_{ins.name}", ENDS, "All register fields at their legal endpoint together")
    if ins.tier == 2 and not TIER2:
        return
    if IMMEDIATES[ins]:
        rule, key = IMMEDIATES[ins]
        bins(f"{rule}_{ins.name}", ENDS, f"{ins.fields[key].kind} immediate endpoint")
    if uses_memory(ins):
        bins("DEC_LS_1", [ins.name], "Active memory channel and direction for instruction")
    scalar, vector = READS[ins]
    bins(f"DEC_RD_1_{ins.name}", scalar, "Scalar source read by this instruction")
    bins(f"DEC_VRD_1_{ins.name}", vector, "Vector source read by this instruction")
    if ins.tier == 2 and ins.slot == "mv":
        bins("DEC_VBYP_1", [ins.name], "Forwarded mv with all used bypass flags compared")


def define_points():
    bins("DEC_ENV_LEN_1", range(2, 17, 2), "Packet length in bytes")
    for template in isa.TEMPLATES:
        bins("DEC_SLOT_1", [template.name], "All slots except optional vec and nop active")
        bins(f"DEC_SLOT_2_{template.name}", template.offsets, "Slot exercised in this template")
    POINTS["DEC_SLOT_3"] = "Non-NOP vec with enabled forwarding or disabled-tier error"
    bins("DEC_NO_TEMPLATE_1", range(2, 16, 2), "Unmatched packet with err")
    POINTS["DEC_NO_TEMPLATE_2"] = "I16_NOP with exactly one padding bit set and err"
    bins("DEC_IDLE_1", idle_units(isa.idle()), "Unused unit at its idle controls")
    POINTS["DEC_IDLE_2"] = "All present slots hold their exact NOP and all controls are idle"
    for ins in isa.INSTRUCTIONS:
        instruction_points(ins)
    if not TIER2:
        POINTS["DEC_TIER2_3"] = "Disabled instruction rejected with all five valid bits low"
    bins("DEC_RESERVED_1", isa.WIDTH, "Diverse full-width codes, including accepted and reserved words")
    bins("DEC_RESERVED_2", isa.WIDTH, "Zero slot with all other slots legal")
    bins("DEC_RESERVED_3", ("x12", "cm9", "cr12"), "Nonexistent register rejected in isolation")
    POINTS["DEC_RESERVED_4"] = "Adjacent vldb.unpack x11 and paddb with just the destination changed to 12"
    POINTS["DEC_RESERVED_5_PADDS"] = "vst spill with an invalid am source decoded as padds [sp]"
    POINTS["DEC_RESERVED_5_ERR"] = "vst spill with an invalid am source and no matching instruction"
    bins("DEC_ERR_ALL_1", isa.WIDTH, "Only this slot is reserved, with active legal companions")
    for kind, field in SCALAR_FIELDS.items():
        bins("DEC_SREG_1_" + kind, range(1 << field.width), "Raw scalar code, including holes and aliases")
    for group, modes in (("ag_all", range(1, 8)), ("ag_nospill", range(1, 7)),
                         ("ag_no_imm", (1, 3, 5, 6))):
        bins("DEC_AGU_1_" + group, modes, "Address field and observed AGU mode")
    bins("DEC_AGU_4", isa.CHANNEL, "Stack pointer increment on this AGU without a memory access")
    bins("DEC_ALU_1", range(32), "Observed ALU operation")
    bins("DEC_MOV_1", MOVES, "Scalar move form")
    bins("DEC_MOV_2", range(1, 7), "Register delay")
    bins("DEC_MOVA_1", MOVA_CLASSES.values(), "mova destination class")
    bins("DEC_BR_1", BRANCHES, "Branch form")
    bins("DEC_VSEL_1", names(COUNTS), "Register view in an active selector or sparse slot")
    for port, views in VIEWS.items():
        bins("DEC_VRD_1_" + port, names(views), "Register observed at active vector read port")
    if TIER2:
        bins("DEC_VRD_2", ("acc", "x"), "Simultaneous 4x and st reads on r4 and rs")
        bins("DEC_VBYP_2", W_NAMES, "vconv.fp32.bf16 source half and bypass decision")
        bins("DEC_T2_1", (*isa.T2_SLOTS, "all"), "Exactly these tier 2 slots forwarded")
    bins("DEC_T2_2", ("tier1", "nop"), "No tier 2 valid asserted")
    for group in (("wl", "wh", "am", "q"), ("x", "bm"), ("cm",)):
        bins("DEC_VMOV_1", (a + "_" + b for a, b in product(group, repeat=2)), "vmov source to destination")
    bins("DEC_LOCK_1", (0, 63), "Immediate lock ID")
    bins("DEC_LOCK_2", (0, 1), "Register lock ID, ignored bit value")
    for kind in range(3):
        bins(f"DEC_STREAM_1_{kind}", range(8), "Stream write kind with raw dst and returned nb/last")
    bins("DEC_SCD_1", ("VMOV_mv_scd", "VMOV_LO", "VMOV_HI"), "Cascade read form")
    POINTS["DEC_SYS_1"] = "done asserted"
    bins("DEC_SYS_2", range(4), "One-hot event index")
    bins("DEC_IEV_1", isa.EVENTS, "Only this instruction class asserted")
    POINTS["DEC_IEV_2"] = "Multiple instruction classes in one packet"


def cross_points():
    """Additional cases beyond the individual table entries in section 8."""
    POINTS.update(
        DEC_SREG_1_CORE_ID="CORE_ID accepted as source, then rejected as destination",
        DEC_ERR_ALL_1_TWO="Two reserved words in a full-size packet",
        DEC_ERR_ALL_1_RECOVER="A one-bit error between two identical good full-size packets",
        DEC_IDLE_2_AFTER_FULL="Shortest NOP immediately after a full-size active packet",
        DEC_RD_1_TM="Simultaneous lda.tm and st.tm using distinct pointers",
        DEC_AGU_1_TRIPLE="Three different pointers and dimensions, with one 3D modifier at 3",
        DEC_AGU_4_TRIPLE="Three simultaneous stack pointer increments with distinct byte offsets",
        DEC_LS_1_DUAL_STORE="Subword store on A and word store on S",
        DEC_IEV_2_FIVE="Five instruction classes asserted at once",
        DEC_BR_1_JNZD="jnzd with distinct source and destination plus indirect branch",
        DEC_MOV_3_SPLIT="Adjacent movxm values on opposite sides of the low twelve-bit split",
        DEC_LOCK_2_TOGGLE="Adjacent register locks differing only in the ignored bit",
        DEC_RESERVED_3_UPS="vups x source with its forbidden high bit set",
        DEC_RESERVED_5_BOUNDARY="vst spill with am code 35 followed by rejection of code 36",
        DEC_RESERVED_5_TOGGLE="Both ignored bits change between adjacent padds [sp] with the same increment",
    )
    for op in ("VLT_BF16", "VGE_BF16"):
        bins(f"DEC_RESERVED_3_{op}", (0, 2), "Reserved bf16 comparison size")
    if TIER2:
        POINTS.update(
            DEC_SLOT_2_SWITCH="Change only bit 27 from alu and mv to lng in adjacent 16-byte packets",
            DEC_VRD_2_W="vldb.4x and a w store competing for the same read port",
            DEC_VBYP_2_SWITCH="Change only the w half, toggling bypass on adjacent vconv instructions",
            DEC_RD_1_THREE_SHIFTS="Three distinct s register reads for lda, st and mv",
            DEC_T2_1_IGNORED="Forward both ignored bits on a 64-bit broadcast without changing vp",
            DEC_IEV_1_COMPR_RESET="Compressed reset is a load, even without a destination",
            DEC_IEV_1_SPARSE_RESET="Sparse reset is a load, even without a destination",
        )
    else:
        POINTS["DEC_TIER2_3_ALL"] = "Five disabled tier 2 slots and all valid bits low"


define_points()
cross_points()


def sample_encoding(ins, word, hit):
    prefix = f"DEC_TIER{ins.tier}"
    hit(f"{prefix}_1_{ins.name}")
    registers = REGISTERS[ins]
    if registers:
        for end, label in enumerate(ENDS):
            if all(f.extract(word) == limits(f)[end] for f in registers.values()):
                hit(f"{prefix}_2_{ins.name}_{label}")


def sample_vector(ins, out, hit):
    vr = out["vrd_o"]

    def selector(sel):
        view, idx = view_of(sel)
        hit(f"DEC_VSEL_1_{view}{idx}")
        return view

    for port in READS[ins][1]:
        if port in ("rs", "r4", "ru") and not vr[port + "_en"]:
            continue
        sel = isa.q(vr[port]) if port in ("rq", "vcq") else vr[port]
        view, idx = view_of(sel)
        hit(f"DEC_VRD_1_{ins.name}_{port}")
        hit(f"DEC_VRD_1_{port}_{view}{idx}")
        selector(sel)

    if ins.slot in ("lda", "ldb"):
        ls = out["ls_o"][isa.CHANNEL[ins.slot]]
        if ls["op"] in (6, 7, 8, 12) and not ls["st"]:
            selector(ls["vdst"])
    if ins.slot == "lda" and out["scd_o"]["valid"]:
        selector(out["scd_o"]["dst"])
        hit("DEC_SCD_1_" + ins.name)
    if ins.slot == "mv" and out["vmov_o"]["valid"]:
        move = out["vmov_o"]
        src, dst = selector(move["src"]), selector(move["dst"])
        hit(f"DEC_VMOV_1_{src[:2]}_{dst[:2]}")
    if ins.tier != 2:
        return
    if ins.slot == "mv":
        hit("DEC_VBYP_1_" + ins.name)
        if ins.name == "VCONV_FP32_BF16":
            half, _ = view_of(vr["mva"])
            if vr["mva_byp"] == (half == "wl"):
                hit("DEC_VBYP_2_" + half)
    if "qxs2" in ins.fields and vr["vcb"]["idx"] == vr["vcq"]:
        hit(f"DEC_VSEL_1_qx{vr['vcq']}")
    if "dst" in ins.fields and ins.fields["dst"].kind == "OP_mQXHLb":
        # This destination is visible only in the raw tier 2 output.
        code = ins.fields["dst"].extract(out["t2_o"]["ldb"])
        half = "qwl" if code & 1 else "qwh"
        hit(f"DEC_VSEL_1_{half}{code >> 1}")


def invalid_am_spill(word):
    return (word & AM_SPILL.mask == AM_SPILL.value
            and isa.am(AM_SPILL.fields["src"].extract(word)) is None)


def sp_increment(out, slot):
    channel = isa.CHANNEL[slot]
    return (out["agu_o"][channel]["mode"] == 8 and not out["ls_o"][channel]["op"]
            and (slot != "st" or not out["vrd_o"]["rs_en"]))


def sample_active(ins, word, out, hit):
    """Called only on successful packets, after comparison of all defined pins."""
    if ins.nop:
        return
    name = ins.name
    if ins is SP_STEPS.get(ins.slot) and sp_increment(out, ins.slot):
        hit("DEC_AGU_4_" + ins.slot)
        if ins.slot == "st" and invalid_am_spill(word):
            hit("DEC_RESERVED_5_PADDS")
    for port in READS[ins][0]:
        hit(f"DEC_RD_1_{name}_{port}")
    if IMMEDIATES[ins]:
        rule, key = IMMEDIATES[ins]
        field = ins.fields[key]
        for end, code in zip(ENDS, limits(field)):
            if field.extract(word) == code:
                hit(f"{rule}_{name}_{end}")

    if uses_memory(ins):
        channel = isa.CHANNEL[ins.slot]
        if out["ls_o"][channel]["op"]:
            hit(f"DEC_LS_1_{name}")
        group = address_group(ins)
        if group:
            hit(f"DEC_AGU_1_{group}_{out['agu_o'][channel]['mode']}")
    if name in BRANCHES and out["br_o"]["kind"]:
        hit("DEC_BR_1_" + name)
    if ins.slot in ("mv", "lng") and out["mov_o"]["op"]:
        if name.startswith("MOV_D"):
            hit("DEC_MOV_1_MOV_D")
            hit(f"DEC_MOV_2_{out['mov_o']['dly']}")
        else:
            hit("DEC_MOV_1_" + name)
    if name == "MOVA_lda_cg" and out["mova_o"]["valid"]:
        hit("DEC_MOVA_1_" + MOVA_CLASSES[out["mova_o"]["dst"]["cls"]])
    if ins.slot == "alu" and out["lk_o"]["valid"]:
        lock = out["lk_o"]
        if lock["id_reg"]:
            hit(f"DEC_LOCK_2_{(word >> 14) & 1}")
        elif lock["id"] in (0, 63):
            hit(f"DEC_LOCK_1_{lock['id']}")
    if ins.slot == "st" and out["ms_o"]["valid"]:
        ms = out["ms_o"]
        dst = (ms["nb"] << 2) | ms["last"]
        if dst == word >> 18:
            hit(f"DEC_STREAM_1_{ms['kind']}_{dst}")
    sample_vector(ins, out, hit)


def sample_controls(out, instructions, hit):
    units = set(idle_units(out))
    for unit in units:
        hit("DEC_IDLE_1_" + unit)
    if "t2" in units:
        if all(i.nop for i in instructions.values()):
            hit("DEC_T2_2_nop")
            if units == IDLE_UNITS:
                hit("DEC_IDLE_2")
        else:
            hit("DEC_T2_2_tier1")
    else:
        active = [slot for slot in isa.T2_SLOTS if out["t2_o"][slot + "_v"]]
        if len(active) == 1:
            hit("DEC_T2_1_" + active[0])
        if len(active) == 5:
            hit("DEC_T2_1_all")

    hit(f"DEC_ALU_1_{out['alu_o']['op']}")
    if out["sys_o"]["done"]:
        hit("DEC_SYS_1")
    evt = out["sys_o"]["evt"]
    if evt in (1, 2, 4, 8):
        hit(f"DEC_SYS_2_{evt.bit_length() - 1}")
    events = [key for key, value in out["iev_o"].items() if value]
    if len(events) == 1:
        hit("DEC_IEV_1_" + events[0])
    if len(events) > 1:
        hit("DEC_IEV_2")
    if len(events) == 5:
        hit("DEC_IEV_2_FIVE")
    if events == ["load"] and "ldb" in instructions:
        name = instructions["ldb"].name
        if name == "VLDB_COMPR_RESET":
            hit("DEC_IEV_1_COMPR_RESET")
        if name.startswith("VLDB_SPARSE_RESET"):
            hit("DEC_IEV_1_SPARSE_RESET")
    vr = out["vrd_o"]
    if vr["r4_en"] and vr["rs_en"]:
        if vr["rs"]["file"] == isa.VF_CM:
            hit("DEC_VRD_2_acc")
        if view_of(vr["rs"])[0] == "x":
            hit("DEC_VRD_2_x")
        if view_of(vr["rs"])[0] in W_NAMES and out["ls_o"][2]["op"] in (7, 8):
            hit("DEC_VRD_2_W")

    agu = out["agu_o"]
    if (out["tm_o"]["ld"] and out["tm_o"]["st"] and agu[0]["p"] != agu[2]["p"]):
        hit("DEC_RD_1_TM")
    if (all(a["mode"] == 6 for a in agu) and len({a["p"] for a in agu}) == 3
            and len({a["m"] for a in agu}) == 3 and max(a["m"] for a in agu) == 3):
        hit("DEC_AGU_1_TRIPLE")
    if (all(instructions.get(s) is SP_STEPS[s] and sp_increment(out, s) for s in isa.CHANNEL)
            and len({a["imm"] for a in agu}) == 3):
        hit("DEC_AGU_4_TRIPLE")
    a, _, s = out["ls_o"]
    if a["op"] in (2, 4) and a["st"] and s["op"] == 1 and s["st"]:
        hit("DEC_LS_1_DUAL_STORE")
    rd = out["rd_o"]
    if (out["alu_o"]["op"] == 29 and out["br_o"]["kind"] == 3
            and out["br_o"]["tsel"] == 1 and rd["a"] != out["alu_o"]["dst"]["idx"]):
        hit("DEC_BR_1_JNZD")
    if (all(slot in instructions and port in READS[instructions[slot]][0]
            for slot, port in (("lda", "s7"), ("st", "s1s"), ("mv", "s1")))
            and len({rd["s7"], rd["s1s"], rd["s1"]}) == 3):
        hit("DEC_RD_1_THREE_SHIFTS")


IDLE_UNITS = set(idle_units(isa.idle()))
INVALID_REGISTERS = {
    ("mv", encode(INS["VADD_8"], s1=12)): "x12",
    ("vec", encode(INS["VADD"], acc1=9)): "cm9",
    ("alu", encode(INS["MOVX_mvx_scl"], mCRm=12)): "cr12",
}
RESERVED_MV = {
    (INS[op].value & ~3) | size: f"DEC_RESERVED_3_{op}_{size}"
    for op in ("VLT_BF16", "VGE_BF16") for size in (0, 2)
}
RESERVED_MV[INS["VUPS_S32_D16_mv_ups_x2c"].value | (1 << 10)] = "DEC_RESERVED_3_UPS"
OVERLAP = [single("VLDB_UNPACK_D16_D8_ag_idx", dst=code) for code in (11, 12)]
AM_BOUNDARY = tuple(single(AM_SPILL.name, src=code) for code in (35, 36))
PADDS_TOGGLE = tuple(packet(st=0x1c9 | bits) for bits in (0, SP_STEPS["st"].ignored))
CORE_ID = 6 << 3 | 7
CORE_READ = single("MOV_mv_scl", mMvSclSrc=CORE_ID)
CORE_WRITE = single("MOV_mv_scl", mMvSclSrc=CORE_ID, mMvSclDst=CORE_ID)


def transitions(before, last, cycle, hit):
    if last is None:
        return
    old, pkt = last["in"]["pkt_i"], cycle["in"]["pkt_i"]
    prev, out = last["out"], cycle["out"]
    if prev["sys_o"]["err"]:
        if (before and not before["out"]["sys_o"]["err"] and not out["sys_o"]["err"]
                and packet_bytes(pkt) == 16 and pkt == before["in"]["pkt_i"]
                and (old ^ pkt).bit_count() == 1):
            hit("DEC_ERR_ALL_1_RECOVER")
        return
    if out["sys_o"]["err"]:
        if (old, pkt) == (CORE_READ, CORE_WRITE):
            hit("DEC_SREG_1_CORE_ID")
        if ((old, pkt) == AM_BOUNDARY and prev["ls_o"][2]["op"] == 8
                and prev["ls_o"][2]["st"] and prev["vrd_o"]["rs_en"]):
            hit("DEC_RESERVED_5_BOUNDARY")
        return
    if ((old, pkt) == PADDS_TOGGLE and sp_increment(prev, "st") and sp_increment(out, "st")
            and prev["agu_o"][2]["imm"] == out["agu_o"][2]["imm"]):
        hit("DEC_RESERVED_5_TOGGLE")
    if (packet_bytes(old) == 16 and pkt == 1 and prev["alu_o"]["op"]
            and prev["mov_o"]["op"] and all(ls["op"] for ls in prev["ls_o"])
            and set(idle_units(out)) == IDLE_UNITS):
        hit("DEC_IDLE_2_AFTER_FULL")
    if (packet_bytes(old) == 16 and old ^ pkt == 1 << 27 and prev["alu_o"]["op"]
            and prev["t2_o"]["mv_v"] and out["mov_o"]["op"] == 2):
        hit("DEC_SLOT_2_SWITCH")
    if (packet_bytes(old) == packet_bytes(pkt) == 6 and old & 63 == pkt & 63 == 0b010101
            and prev["mov_o"]["op"] == out["mov_o"]["op"] == 2
            and prev["mov_o"]["imm"] == 4095 and out["mov_o"]["imm"] == 4096):
        hit("DEC_MOV_3_SPLIT")
    if (prev["lk_o"]["valid"] and out["lk_o"]["valid"] and out["lk_o"]["id_reg"]
            and packet_bytes(pkt) == 4 and old ^ pkt == 1 << (14 + 7)):
        hit("DEC_LOCK_2_TOGGLE")
    if not (prev["t2_o"]["mv_v"] and out["t2_o"]["mv_v"]):
        return
    a, b = prev["t2_o"]["mv"], out["t2_o"]["mv"]
    if (isa.identify("mv", a)[0].name == "VCONV_FP32_BF16" and a ^ b == 1 << 10
            and prev["vrd_o"]["mva_byp"] and not out["vrd_o"]["mva_byp"]):
        hit("DEC_VBYP_2_SWITCH")
    if (isa.identify("mv", a)[0].name == "VBCST_64" and a ^ b == 3 << 10
            and prev["rd_o"]["vp"] == out["rd_o"]["vp"]):
        hit("DEC_T2_1_IGNORED")


def sample_scalar_codes(slot, word, hit):
    # Match the fixed bits before interpreting register classes. For holes
    # the observable result can be an error or an entirely different opcode.
    for name, key in SCALAR_FORMS.items():
        form = INS[name]
        if slot == form.slot and word & form.mask == form.value:
            field = form.fields[key]
            hit(f"DEC_SREG_1_{field.kind}_{field.extract(word)}")


def sample(cycles, hit):
    """Classify the driven word, then use only pins defined on this cycle."""
    varied = {slot: set() for slot in isa.WIDTH}
    reserved, recognized = set(), set()
    previous = before = None
    for cycle in cycles:
        pkt = cycle["in"]["pkt_i"]
        out = cycle["out"]
        error = out["sys_o"]["err"]
        transitions(before, previous, cycle, hit)
        before, previous = previous, cycle
        size = packet_bytes(pkt)
        hit(f"DEC_ENV_LEN_1_{size}")
        template = isa.template_for(pkt)
        if template is None:
            if error:
                hit(f"DEC_NO_TEMPLATE_1_{size}")
                if size == 2 and 0 < pkt >> 4 < 2048 and (pkt >> 4).bit_count() == 1:
                    hit("DEC_NO_TEMPLATE_2")
            continue

        words = template.split(pkt)
        decoded = {slot: isa.identify(slot, word)[0] for slot, word in words.items()}
        illegal = {s for s, i in decoded.items() if i is None or (i.tier == 2 and not TIER2)}
        if bool(error) != bool(illegal):
            continue
        if not TIER2 and any(out["t2_o"][s + "_v"] for s in isa.T2_SLOTS):
            continue
        if not error:
            t2 = out["t2_o"]
            if any(t2[s + "_v"] != (s in decoded and decoded[s].tier == 2)
                   or (t2[s + "_v"] and t2[s] != words[s]) for s in isa.T2_SLOTS):
                continue
            sample_controls(out, decoded, hit)
            if all(s in ("vec", "nop") or not i.nop for s, i in decoded.items()):
                hit("DEC_SLOT_1_" + template.name)
        elif size == 16 and sum(ins is None for ins in decoded.values()) == 2:
            hit("DEC_ERR_ALL_1_TWO")
        elif not TIER2 and all(s in decoded and decoded[s] and decoded[s].tier == 2
                              for s in isa.T2_SLOTS):
            hit("DEC_TIER2_3_ALL")
        if before and before["in"]["pkt_i"] == OVERLAP[0] and pkt == OVERLAP[1] and not error:
            hit("DEC_RESERVED_4")
        for slot, word in words.items():
            if illegal - {slot}:
                continue
            ins = decoded[slot]
            varied[slot].add(word)
            sample_scalar_codes(slot, word, hit)
            if word == 0:
                hit("DEC_RESERVED_2_" + slot)
            if ins is None:
                reserved.add(slot)
                if slot == "st" and invalid_am_spill(word):
                    hit("DEC_RESERVED_5_ERR")
                if any(s != slot and not other.nop for s, other in decoded.items()):
                    hit("DEC_ERR_ALL_1_" + slot)
                if (slot, word) in INVALID_REGISTERS:
                    hit("DEC_RESERVED_3_" + INVALID_REGISTERS[slot, word])
                if slot == "mv" and word in RESERVED_MV:
                    hit(RESERVED_MV[word])
                continue
            recognized.add(slot)
            sample_encoding(ins, word, hit)
            if slot == "vec" and not ins.nop:
                hit("DEC_SLOT_3")
            if error:
                hit("DEC_TIER2_3")
                continue
            if not ins.nop or slot == "nop" or (slot == "vec" and not TIER2):
                hit(f"DEC_SLOT_2_{template.name}_{slot}")
            sample_active(ins, word, out, hit)

    for slot, words in varied.items():
        # Demand both bit polarities across the full word, including bits
        # normally fixed by opcodes. The nop slot has only two possible words.
        first, variation = next(iter(words), 0), 0
        for word in words:
            variation |= word ^ first
        if (slot in reserved & recognized and len(words) >= (2 if slot == "nop" else 32)
                and variation == (1 << isa.WIDTH[slot]) - 1):
            hit("DEC_RESERVED_1_" + slot)


def endpoints():
    # Simultaneous extrema become exponentially rare with operand count.
    for ins in isa.INSTRUCTIONS:
        if not REGISTERS[ins] and IMMEDIATES[ins] is None:
            continue
        for end in (0, 1):
            values = {key: limits(field)[end] for key, field in ins.fields.items()}
            word = encode(ins, **values) | (ins.ignored if end else 0)
            yield packet(**{ins.slot: word})


def scalar_sweep():
    for name, key in SCALAR_FORMS.items():
        for code in range(1 << INS[name].fields[key].width):
            yield single(name, **{key: code})


def vector_sweep():
    # One representative per read port and register class. Co-vary the
    # companion reads so that swapping two read addresses stays observable.
    for name in ("VST_dmw_sts_w_ag_idx", "VST_dmw_sts_am_ag_idx", "VMOV_mv_mcd",
                 "ST_dmv_sts_q_ag_idx"):
        field = INS[name].fields["src"]
        for code in codes(field.kind, field.width):
            yield single(name, src=code)
    for name in ("VMOV_mv_w", "VMOV_mv_x", "VMOV_mv_cm"):
        by_operand = {}
        for key, field in INS[name].fields.items():
            choices = {}
            for code in codes(field.kind, field.width):
                view, _ = view_of(isa.operand(field.kind, code))
                choices[view] = code
            by_operand[key] = choices.values()
        for src, dst in product(by_operand["src"], by_operand["dst"]):
            yield single(name, src=src, dst=dst)
    if not TIER2:
        return
    for name in ("VLDB_4x32_HI", "VUNPACK_D16_D8", "VCONV_FP32_BF16",
                 "VSRSM_D16_S32", "VSRS_D16_S32_mv_x_srs"):
        field = INS[name].fields["src"]
        for code in codes(field.kind, field.width):
            yield single(name, src=code)
    for index in range(12):
        fields = dict(s1=index, s2=(index + 5) % 12)
        yield single("VADD_8", **fields)
        yield single("VMAC_vmac_cm_core_dense", **fields)
    for name, count in (("VADD", 9), ("VADD_F", 18)):
        for index in range(count):
            yield single(name, acc1=index, acc2=(index + 1) % count)
    for index in range(4):
        yield single("VMAC_vmac_cm_core_sparse_wide", ys1=index, qxs2=3-index)
    for code in range(8):
        yield single("VLDB_SPARSE_PEEK_16", dst=code)


def word(name, **fields):
    return encode(INS[name], **fields)


def full(**changes):
    slots = dict(lda=word("LDA_3D_dms_lda", ptr=6, mod=3, mLdaScl=44),
                 ldb=word("VLDB_3D", ptr=4, mod=2, dst=23),
                 st=word("ST_3D_dms_sts", ptr=2, mod=1, mSclSt=12),
                 alu=word("ADD", mRx=3, mRx0=11, mRy=9),
                 mv=word("MOV_D6", dst=31, src=12),
                 vec=word("VADD", acc1=8, acc2=7) if TIER2 else NOP["vec"])
    if "lng" in changes:
        del slots["alu"], slots["mv"]
    return packet(**(slots | changes))


def format_edges():
    # Set one normally zero constant, without changing the length prefix.
    for size in range(2, 16, 2):
        bad = (pack(t, {}) | (1 << bit) for t in isa.BY_LENGTH[size]
               for bit in range(4, 8 * size) if (t.mask & ~t.value) >> bit & 1)
        yield next(value for value in bad if isa.template_for(value) is None)
    for bit in range(4, 15):
        yield 1 | (1 << bit)
    for slot, width in isa.WIDTH.items():
        yield packet(**{slot: 0})
        # All ones is a real ALU operation. Use a reserved ending there.
        bad = 0xffffa if slot == "alu" else (1 << width) - 1
        if slot == "nop":
            yield packet(nop=bad, lng=word("JL", cpmaddr=123))
        else:
            yield full(**{slot: bad})
    for slot, value in INVALID_REGISTERS:
        yield packet(**{slot: value})
    yield from OVERLAP
    yield from AM_BOUNDARY
    yield from PADDS_TOGGLE


def streams():
    for dst in range(8):
        for name, fields in (("MOV_mv_scl2ms", dict(src=124)),
                             ("MOV_mv_ph2ms", dict(id=7, pcktType=5)),
                             ("MOV_mv_cph2ms", dict(id=31, addr=6, op=1, nw=2))):
            yield packet(st=(dst << 18) | word(name, **fields))


def interactions():
    for index in range(4):
        yield single("EVENT", val=index)
    yield CORE_READ
    yield CORE_WRITE
    for value in RESERVED_MV:
        yield packet(mv=value)
    for value in (4095, 4096):
        yield single("MOVXM_lng_cg", i=value, mMvSclDstCg=124)
    for bit in (0, 1):
        lock = word("ACQ_COND_mLockId_reg", mRx=31, mRy=17)
        yield packet(alu=lock | bit << 14)
    yield single("JNZD", mRx=1, mRx0=30, mPm=7)
    yield packet(lda=word("LDA_TM", dst=19, ptr=7), st=word("ST_TM", mSclSt=12, ptr=3))
    # No step accesses memory, so ret is the only instruction class event.
    yield packet(lda=word("PADDA_sp_imm", imm=0x801), ldb=word("PADDB_sp_imm", imm=-9),
                 st=word("PADDS_sp_imm", imm=0x1001), alu=word("RET"))
    yield packet(lda=word("ST_S8_ag_idx", mRv=23), st=word("ST_dms_sts_idx", mSclSt=12))
    yield full(lda=word("MOV_mv_ss2scl", mRa=19), alu=word("ACQ_mLockId_imm", id=63),
               mv=word("VMOV_mv_x", dst=44, src=389))
    yield full(lda=0x1fffff, st=0x1fffff)
    for code in (4, 12, 4):
        yield full(alu=word("MOVX_mvx_scl", mCRm=code, mRx=31))
    yield full()
    yield 1

    # All five tier 2 words are also presented with the feature disabled.
    yield full(lda=word("VLDA_UPS_S32_D16_ag_idx", shft=1, dst=7),
               ldb=word("VLDB_4x64_LO", src=15, dst=18),
               st=word("VST_SRS_D16_S32_ag_idx", shft=2, src=13),
               mv=word("VSHIFT_ALIGN", pre=3, shift=16, s1=11, s2=5),
               vec=word("VADD_F", acc1=4, acc2=17))
    if not TIER2:
        return
    value = full(mv=word("VADD_16", s1=1, s2=4))
    yield value
    yield value ^ (1 << 27)
    for name, src in (("VST_dmw_sts_am_ag_idx", 35), ("VPACK_D4_D8", 11),
                      ("VST_dmw_sts_w_ag_idx", 17)):
        yield packet(ldb=word("VLDB_4x16_HI", src=3, dst=7), st=word(name, src=src))
    for half in (0, 1):
        yield single("VCONV_FP32_BF16", src=(half << 4) | 11, dst=17)
    for ignored in (0, 3, 1, 2):
        yield packet(mv=word("VBCST_64", s0=7, dst=3) | (ignored << 10))


def directed(ports):
    return [(label, [{"pkt_i": pkt} for pkt in packets()])
            for label, packets in (("endpoints", endpoints), ("scalar", scalar_sweep),
                                   ("vector", vector_sweep), ("formats", format_edges),
                                   ("streams", streams), ("interactions", interactions))]
