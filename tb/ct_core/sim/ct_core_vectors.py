"""Tier-two images with controlled RAW distances and observable writebacks."""

import random

import ct_core_isa as dec
import ct_vmac_model as mac
from ct_core_generate import (DUMP_FINAL, DUMP_MID, Image, VECTOR_ROWS, align, encode, full_nops,
                              init_vectors, replace, snapshot)
from ct_core_program import packet_write_targets

GATHER_BASE = 0x75000
STREAM_BASE = 0x76000
PAIR_ST = "VST_SRS_D16_S64_ag_idx_imm"
PAIR_REG = "VSRS_D16_S64_mv_w_srs"
FP_NARROW = {r.name for r in VECTOR_ROWS.values()
             if r.mnemonic.endswith(".f") and r.name.endswith("_narrow")}


def scalar_init(image, rng):
    for r in range(32):
        image.immediate(r << 2, rng.getrandbits(32))
    for p in range(8):
        image.immediate(p << 4 | 3, ((4 + p % 4) << 16) | 0x400)
        for family, val in enumerate((32, 2, 64, 0)):
            image.immediate(family << 5 | p << 2 | 2, val)
    for s in range(4):
        image.immediate(s << 5 | 11, rng.choice((0, 1, 7, 15, 31, 48, 63)))
    for k, value in enumerate((rng.randrange(2), 31, 31, 31, 1, rng.randrange(2),
                               rng.choice((0, 1, 2, 3, 8, 9, 10, 11, 12, 13)), 1,
                               rng.randrange(2), rng.choice((0, 1, 3)), 1, 1)):
        image.immediate(k << 3 | 1, value)
    image.immediate(12 << 3 | 7, 0x74800)
    image.immediate(5 << 4 | 3, DUMP_MID)
    image.immediate(29 << 2, rng.randrange(48))
    init_vectors(image)


def initial_data(rng):
    data = {0x71000 + 4 * i: rng.getrandbits(32) for i in range(36 * 8)}
    # Two opposite fp32 accumulators and BF16 input pairs with exceptional lanes.
    fp = (0x7f800000, 0xff800000, 0x7fc00023, 1, 0x80000003, 0x3f800000, 0x40000000, 0xc0000000)
    for k in range(16):
        data[0x71000 + 4 * k] = fp[k % 8]
        data[0x71040 + 4 * k] = fp[k % 8] ^ 0x80000000
    for k in range(16):
        data[0x71080 + 4 * k] = rng.choice((0x7f80ff80, 0x7fc07f81, 0x00018001, 0xbf803f80))
    for k in range(8):
        # Low addresses share the same pair of banks. High addresses spread out.
        bank = 0 if k < 4 else (k - 4) << 14
        data[GATHER_BASE + 4 * k] = 0x70000 + bank + 0x800 + rng.randrange(32)
    for j in range(4):
        for k in range(96):
            data[STREAM_BASE + j * 512 + 4 * k] = rng.getrandbits(32)
    # The first PEEK immediately follows RESET and must wait for its mask.
    # Fit the record in that one refill (DCMP_POS, DCMP_STALL_MASK, §7).
    for mode in range(4):
        base = STREAM_BASE + 512 * mode
        header_bytes = 8 if mode else 4
        count = rng.randint(8, 32 - header_bytes)
        header = sum(1 << bit for bit in rng.sample(range(8 * header_bytes), count))
        for offset in range(0, header_bytes, 4):
            data[base + offset] = header >> (8 * offset) & 0xffffffff
    return data


def loaded_addresses(image):
    image.immediate(7 << 4 | 3, GATHER_BASE)
    image.op("VLDA_dmw_lda_w_ag_idx_imm", ptr=7, dst=22, imm=0)
    image.nops(7)


def pair(image, store, high, size=32):
    op = encode(PAIR_ST, ptr=3, src=0) if store else encode(PAIR_REG, src=0, dst=6)
    image.packet(encode(f"VLDB_4x{size}_{'HI' if high else 'LO'}", src=22, dst=4), op)
    image.nops(6)
    image.op("VST_dmw_sts_w_ag_idx_imm", ptr=3, imm=2, src=4)
    if not store:
        image.op("VST_dmw_sts_w_ag_idx_imm", ptr=3, imm=3, src=6)


def stream_block(image, mode):
    name = "VLDB_SPARSE_" if mode else "VLDB_COMPR_"
    suffix = f"_{(0, 4, 8, 16)[mode]}" if mode else ""
    image.immediate(7 << 4 | 3, STREAM_BASE + 512 * mode)
    for op in ("RESET", "PEEK", "FILL", "FILL", "POP", "POP", "PEEK", "POP"):
        args = {"dst": (1 if op == "PEEK" else 0)} if op in ("PEEK", "POP") else {}
        image.op(name + op + suffix, ptr=7, **args)
    for _ in range(12):
        image.op(name + "FILL" + suffix, ptr=7)
    image.op(name + "POP" + suffix, ptr=7, dst=1)
    image.nops(7)
    for index in range(2):
        image.op("VST_dmw_sts_w_ag_idx_imm", ptr=3, imm=index, src=index)
    if mode:
        image.op("ST_dmv_sts_q_ag_idx_imm", ptr=3, imm=4, src=0)
    image.op("MOV_mv_scl", mMvSclDst=12 << 2, mMvSclSrc=2 << 3 | 7)
    image.save(12, 3, 26)
    image.op("MOV_mv_scl", mMvSclDst=12 << 2, mMvSclSrc=7 << 4 | 3)
    image.save(12, 3, 27)


def loop_registers(image, rng):
    image.immediate(16 << 2, 0)
    image.immediate(8 << 2, 0)
    count = rng.randrange(2, 7)
    start = image.pc
    for r in range(3):
        image.immediate((9 + r) << 2, 0)
        image.op("VBCST_32", s0=9 + r, dst=r)
    for r, target in enumerate((0, 8, 10)):
        image.op("VEXTRACT_S32", s1=r, idx=0, dst=(target << 3) | 7)
    # E1 MOVX overrides E2 VEXTRACT on LC. Both values are nonzero.
    image.op("MOVX_alu_cg", dst=1, i=count)
    full_nops(image, 8)
    align(image)
    first = image.pc
    image.packet(encode("ADD_add_r_ri", mRx=8, mRx0=8, c7s=1), template="I128_LDB_LDA_ST_ALU_MV_VEC")
    last = image.pc
    image.op("EVENT", val=3)
    image.save(8, 3, 10)
    for r, value in enumerate((first, last, count + 2)):
        replace(image, start + r * 10, lambda block: block.immediate((9 + r) << 2, value))


def configuration(ins, rng):
    # Legal (amode, bmode, variant) combinations from ISA 7.1.2.
    if ins.floating:
        choice = (2, 3, 2 if ins.form in ("wide", "narrow") else rng.randrange(2))
    elif ins.form == "wide":
        choice = (0, 0, 1)
    elif ins.form == "narrow":
        choice = rng.choice(sorted(mac.NARROW))
    else:
        modes = [(a, b, v) for a, b, n in ((0, 0, 2), (0, 1, 6), (0, 2, 2), (0, 3, 2),
                                             (1, 0, 2), (1, 2, 3), (1, 3, 6))
                 for v in range(n) if mac.form_for((a, b, v)) == "dense"]
        choice = rng.choice(modes)
    a, b, v = choice
    return (a << 1 | b << 3 | v << 5 | rng.randrange(64) << 8 | rng.randrange(256) << 16)


def operands(row, rng):
    args = {}
    for key, field in row.fields.items():
        if key == "c":
            value = 28
        elif key == "ptr":
            value = rng.randrange(4)
        elif field.kind == "OP_mMvSclDst":
            value = rng.randrange(1, 5) << 2
        elif field.kind == "OP_mShflDst":
            value = rng.randrange(6)
        elif field.kind == "eR":
            value = rng.randrange(1, 5)
        elif field.kind.startswith("imm"):
            value = rng.randrange(1 << field.width)
        else:
            value = rng.randrange(min(3, 1 << field.width))
        args[key] = value
    return args


def observe(image, slot, raw):
    """Export the result through a separate, fixed save pointer."""
    targets = list(packet_write_targets({slot: raw}))
    for _, _, reg in targets:
        if reg.startswith("r"):
            image.save(int(reg[1:]), 5, 0)
        elif reg.startswith(("x", "cm")):
            name, part = reg[:-1].split("[")
            cm = name.startswith("cm")
            src = int(name[2:] if cm else name[1:]) * (4 if cm else 2) + int(part)
            image.op("VST_dmw_sts_am_ag_idx_imm" if cm else "VST_dmw_sts_w_ag_idx_imm",
                     ptr=5, imm=1, src=src)


def vector_program(rng, directed=False):
    image = Image(check_writes=True)
    scalar_init(image, rng)
    loop_registers(image, rng)
    if not directed:
        dense_dependencies(image, rng)
    loaded_addresses(image)
    for k in range(2):
        pair(image, bool(k), k)
    for mode in range(4):
        stream_block(image, mode)
        if mode and not directed:
            image.immediate(28 << 2, 0x20)
            image.op("VMAC_vmac_cm_core_sparse_wide", dst=0, acc1=0, c=28, qxs2=0, ys1=0)
            image.nops(4)
            image.op("VST_dmw_sts_am_ag_idx_imm", ptr=3, src=0, imm=4)
    rows = [row for row in VECTOR_ROWS.values() if not row.mnemonic.startswith(
        ("vldb.sparse", "vldb.compr", "vldb.4x"))]
    rng.shuffle(rows)
    image.immediate(5 << 4 | 3, 0x74000)
    for i, row in enumerate(rows):
        if i == len(rows) // 2:
            image.nops(9)
            image.immediate(5 << 4 | 3, DUMP_MID)
            snapshot(image, DUMP_MID)
            image.immediate(5 << 4 | 3, 0x74000)
        args = operands(row, rng)
        if "ptr" in args:
            image.immediate(args["ptr"] << 4 | 3, ((args["ptr"] + 4) << 16) | 0x400)
        op = encode(row.name, **args)
        if row.slot == "vec" and "c" in args:
            image.immediate(28 << 2, configuration(mac.decode(op[1]), rng))
        image.packet(op)
        if directed:
            image.op("EVENT", val=i % 4)
            image.nops(8 if row.slot == "lda" else 6)
            observe(image, *op)
        else:
            # Preserve delayed read/write reservations. Ordinary E2 moves
            # can follow one another, including RAW on the move bypass.
            if row.slot == "lda":
                gap = 8
            elif row.slot == "ldb":
                gap = 6 if row.mnemonic.startswith("vunpack") else 0
            elif row.slot == "vec":
                gap = 2 if mac.decode(op[1]).acc2 is not None else 1
            elif row.slot == "st":
                gap = 2 if "srs" in row.mnemonic else 0
            else:
                targets = list(packet_write_targets(dict([op])))
                gap = max((stage - 2 if reg.startswith(("x", "cm")) else 1
                           for _, stage, reg in targets), default=0)
            image.nops(gap)
        if row.name in FP_NARROW:
            # No FP shape accepts the narrow form. Retire it, then reinitialize
            # the undefined accumulator and flags before their next use.
            image.nops(6)
            image.op("VCLR_vclr_BF", dst=mac.decode(op[1]).dst)
            image.immediate(4 << 3 | 5, 0)
            image.nops(6)
    image.nops(9)
    image.immediate(3 << 4 | 3, 0x70400)
    loaded_addresses(image)
    for size in (16, 32, 64):
        for high in (False, True):
            pair(image, bool(rng.randrange(2)), high, size)
    image.immediate(5 << 4 | 3, DUMP_FINAL)
    snapshot(image, DUMP_FINAL)
    image.finish()
    assert image.pc <= 0x4000, image.pc
    return image


def isolated_vector(reason):
    image = Image(check_writes=True)
    image.immediate(3 << 4 | 3, 0x70000)
    if reason.startswith("4x"):
        loaded_addresses(image)
        if reason == "4x":
            image.op("VLDB_4x32_LO", src=22, dst=4)
            image.nops(6)
            image.op("VST_dmw_sts_w_ag_idx_imm", ptr=3, imm=2, src=4)
        else:
            # Initialize all four quarters before the joint E1 read.
            for q in range(4):
                image.op("VLDA_dmw_lda_am_ag_idx_imm", ptr=7, dst=q, imm=q)
            image.nops(7)
            pair(image, reason.endswith("vst"), True)
    else:
        sparse = reason == "sparse"
        image.immediate(7 << 4 | 3, STREAM_BASE)
        image.op("VLDB_SPARSE_RESET_8" if sparse else "VLDB_COMPR_RESET", ptr=7)
        image.op("VLDB_SPARSE_POP_8" if sparse else "VLDB_COMPR_POP", ptr=7, dst=int(sparse))
        image.nops(6)
        image.op("VST_dmw_sts_w_ag_idx_imm", ptr=3, imm=0, src=0)
        image.op("MOV_mv_scl", mMvSclDst=2 << 2, mMvSclSrc=1 << 3 | 5)
        image.save(2, 3, 8)
    return image.finish()


def dense_dependencies(image, rng):
    image.immediate(5 << 4 | 3, 0x74000)
    # Opposite, nonzero fp32 lanes plus infinities, NaNs and subnormals.
    image.immediate(28 << 2, 4)
    image.op("VADD_F", dst=2, acc1=0, acc2=1, c=28)
    image.nops(5)
    for q in (4, 5):
        image.op("VST_dmw_sts_am_ag_idx_imm", ptr=5, src=q, imm=q)
    for fp in (False, True):
        name = "VMAC_F_vmac_bm_core_dense" if fp else "VMAC_vmac_cm_core_dense"
        image.immediate(28 << 2, 0x1c if fp else 0x300)
        distances = [1, 2, 3, 4, 5]
        rng.shuffle(distances)
        for gap in distances + [6]:
            image.op(name, dst=0, acc1=0, c=28, s1=2, s2=rng.randrange(3))
            image.nops(gap - 1)
        for quarter in range(4):
            image.op("VST_dmw_sts_am_ag_idx_imm", ptr=5, src=quarter, imm=quarter)
    for distance in (1, 2, 3, 5, 6, 7):
        image.op("VLDA_dmw_lda_w_ag_idx_imm", ptr=6, dst=0, imm=rng.randrange(8))
        image.nops(distance - 1)
        image.op("VADD_32", d=1, s1=0, s2=1)
        image.op("VADD_32", d=1, s1=1, s2=0)
        image.op("VLT_S8", cmp=0, s1=1, s2=0)
        image.op("VSEL_8", d=2, s1=1, s2=0, sel=0)
        image.op("VSEL_8", d=2, s1=2, s2=0, sel=0)
        image.nops(2)
        image.op("VST_dmw_sts_w_ag_idx_imm", ptr=5, imm=5, src=4)
        image.save(16, 5, 1)
        image.save(17, 5, 2)
