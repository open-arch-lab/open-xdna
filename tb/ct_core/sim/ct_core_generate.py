"""Encoders for scheduled scalar and interface programs."""

from ct_core_env import ProgramRules
from ct_core_program import dec, decode, packet_write_targets
from ct_core_isa import ONE as SINGLE, encode


TEMPLATES = {t.name: t for t in dec.TEMPLATES}
ENCODINGS = {name: row for name, row in dec.ROWS.items() if row.tier == 1}
VECTOR_ROWS = {name: row for name, row in dec.ROWS.items() if row.tier == 2}


class Image:
    def __init__(self, check_writes=False):
        self.check_writes = check_writes
        self.image = bytearray()
        self.packets = 0
        self.cascade_reads = 0
        self.cascade_writes = 0

    @property
    def pc(self):
        return len(self.image)

    def packet(self, *ops, template=None):
        fields = dict(ops)
        assert len(fields) == len(ops)
        if template is None:
            if len(fields) <= 1:
                template = SINGLE[next(iter(fields), "nop")]
            else:
                template = next(t.name for t in dec.TEMPLATES if set(fields) <= set(t.offsets))
        t = TEMPLATES[template]
        packet = dec.codec.pack(t, fields)
        decoded = decode(packet)
        if decoded["sys_o"] & 32:
            raise ValueError(f"illegal packet {packet:#x} for {t.name}")
        if self.check_writes:
            ProgramRules.check_packet_writes(self.pc, packet_write_targets(fields))
        self.image.extend(packet.to_bytes(t.size, "little"))
        self.packets += 1
        self.cascade_reads += bool(decoded["scd_o"])
        self.cascade_writes += bool(decoded["mcd_o"])

    def op(self, name, **operands):
        self.packet(encode(name, **operands))

    def nops(self, count):
        for _ in range(count):
            self.packet()

    def immediate(self, dest, value):
        self.op("MOVXM_lng_cg", mMvSclDstCg=dest, i=value & 0xffffffff)

    def save(self, source, pointer, offset=0):
        self.packet(("st", dec.st_scalar(source, pointer, offset)))

    def load(self, target, pointer, offset=0):
        self.packet(("lda", dec.lda_scalar(target, pointer, offset)))

    def finish(self):
        self.op("DONE")
        self.nops(4)
        return self.words()

    def words(self):
        return {i: int.from_bytes(self.image[i:i + 4], "little") for i in range(0, self.pc, 4)}


def scalar_program(rng, count, directions, dump_all=False):
    image = Image(check_writes=True)
    for r in range(1, 8):
        image.immediate(r << 2, rng.getrandbits(32))
    for direction in range(4):
        image.immediate(direction << 4 | 3, (4 + direction) << 16)
    for index in range(count):
        dest, left, right = (rng.randrange(1, 8) for _ in range(3))
        direction = rng.choice(directions)
        offset = rng.randrange(4)
        kind = rng.randrange(5)
        if kind == 0:
            image.load(dest, direction, offset)
        elif kind == 1:
            image.save(left, direction, offset)
        elif kind == 2:
            image.packet(("alu", dec.alu_add(dest, left, right)),
                         ("st", dec.st_scalar(left, direction, offset)))
        elif kind == 3:
            image.immediate(dest << 2, rng.getrandbits(32))
        else:
            image.packet(("alu", dec.alu_add(dest, left, right)))
        if index % 8 == 7:
            image.save(index % 7 + 1, 3, 8)
    image.nops(7)
    if dump_all:
        init_vectors(image)
        image.immediate(5 << 4 | 3, 0x72000)
        snapshot(image)
    else:
        for r in range(32):
            image.save(r, 3, r)
    return image.finish()


FLOW = ("J_jump_imm", "JZ", "JNZ", "J_jump_ind", "JNZD", "JL", "JL_IND", "RET", "DONE")
FULL = "I128_LDB_LDA_ST_ALU_MV_VEC"
ERROR_WORD = dec.codec.single("VEXTRACT_D32") if not dec.TIER2 else dec.codec.packet(mv=26 << 10)


def replace(image, address, callback):
    block = Image()
    callback(block)
    image.image[address:address + block.pc] = block.image


def align(image):
    image.nops((-image.pc % 16) // 2)


def full_nops(image, count):
    for _ in range(count):
        image.packet(template=FULL)


def branches(image, slot=None):
    image.immediate(19 << 2, 0)
    image.immediate(20 << 2, 3)
    for name in FLOW[:5]:
        indirect = name in ("J_jump_ind", "JNZD")
        pointer = image.pc
        if indirect:
            image.immediate(7 << 4 | 3, 0)
        here = image.pc
        operands = {"mPm": 7} if indirect else {"cpmaddr": 0}
        if name in ("JNZ", "JZ", "JNZD"):
            operands["mRx0" if name == "JNZD" else "mRx"] = 19 if name == "JZ" else 20
        if name == "JNZD":
            operands["mRx"] = 20
        image.op(name, **operands)
        if slot is not None:
            slot()
        image.nops(4 if slot is not None else 5)
        image.op("EVENT", val=3)
        align(image)
        target = image.pc
        image.op("EVENT", val=1)
        if indirect:
            replace(image, pointer, lambda b: b.immediate(7 << 4 | 3, target))
        else:
            replace(image, here, lambda b: b.op(name, **(operands | {"cpmaddr": target})))


def hardware_loop(image, single=False, follows_slots=False, aligned=False, body=None, count=3):
    setup = image.pc
    image.immediate((0 << 3) | 7, 0)
    image.immediate((8 << 3) | 7, 0)
    image.op("MOVX_alu_cg", dst=1, i=count)
    full_nops(image, 8)
    if aligned:
        align(image)
    elif image.pc % 16 == 0:
        image.nops(1)
    start = image.pc
    if follows_slots:
        branch = image.pc
        image.op("J_jump_imm", cpmaddr=0)
        for slot in range(5):
            image.packet(("st", dec.st_scalar(1, 5, slot)),
                         template="I128_LDB_LDA_ST_ALU_MV_VEC" if slot < 4 else "I80_LDA_ST_ALU")
        assert image.pc % 16 == 0
        replace(image, branch, lambda b: b.op("J_jump_imm", cpmaddr=image.pc))
    elif not single:
        image.op("EVENT", val=0)
        if body is not None:
            body()
        if aligned:
            align(image)
    end = image.pc
    image.packet(encode("EVENT", val=1), template=FULL if aligned else None)
    # A taken transfer can follow the loop's last packet only after the final iteration.
    branch = image.pc
    image.op("J_jump_imm", cpmaddr=0)
    image.nops(5)
    align(image)
    target = image.pc
    image.op("EVENT", val=2)
    replace(image, branch, lambda b: b.op("J_jump_imm", cpmaddr=target))
    replace(image, setup, lambda b: b.immediate((0 << 3) | 7, start))
    replace(image, setup + 6, lambda b: b.immediate((8 << 3) | 7, end))


def calls(image):
    # The return of each call skips the subroutine using a separate direct jump.
    for name in ("JL", "JL_IND"):
        indirect = name == "JL_IND"
        pointer = image.pc
        if indirect:
            image.immediate(7 << 4 | 3, 0)
        align(image)
        call = image.pc
        image.op(name, **({"mPm": 7} if indirect else {"cpmaddr": 0}))
        image.nops(4)
        image.packet(template="I32_ALU" if indirect else "I16_NOP")
        assert image.pc % 16 == 0
        jump = image.pc
        image.op("J_jump_imm", cpmaddr=0)
        image.nops(5)
        align(image)
        target = image.pc
        image.op("EVENT", val=0)
        image.op("RET")
        image.nops(5)
        align(image)
        resume = image.pc
        image.op("EVENT", val=2)
        replace(image, jump, lambda b: b.op("J_jump_imm", cpmaddr=resume))
        if indirect:
            replace(image, pointer, lambda b: b.immediate(7 << 4 | 3, target))
        else:
            replace(image, call, lambda b: b.op("JL", cpmaddr=target))


def init_vectors(image, pointer=6):
    image.immediate(pointer << 4 | 3, 0x71000)
    for d in range(24):
        image.op("VLDA_dmw_lda_w_ag_idx_imm", ptr=pointer, imm=d, dst=d)
    for d in range(36):
        image.op("VLDA_dmw_lda_am_ag_idx_imm", ptr=pointer, imm=d, dst=d)
    for d in range(4):
        image.op("LDA_dmv_lda_q_ag_idx_imm", ptr=pointer, imm=d, dst=d)
    image.nops(7)


DUMP_MID = 0x72000
DUMP_FINAL = 0x73000


def snapshot(image, address=DUMP_MID):
    # Pointer 5 is reserved as the dump base by the caller.
    for r in range(32):
        image.save(r, 5, r)
    image.op("MOV_mv_scl", mMvSclDst=30 << 2, mMvSclSrc=5 << 4 | 3)
    image.immediate(5 << 4 | 3, address + 0x80)
    registers = ([p << 4 | 3 for p in range(8)] +
                 [family << 5 | reg << 2 | 2 for family in range(4) for reg in range(8)] +
                 [s << 5 | 11 for s in range(4)] +
                 [special << 3 | 7 for special in (0, 2, 4, 6, 8, 10, 12)] +
                 [i << 3 | 1 for i in range(12)] + [i << 3 | 5 for i in range(10)])
    for index, register in enumerate(registers):
        if index in (32, 64):
            image.immediate(5 << 4 | 3, address + 0x80 + index * 4)
        src = 30 if register == (5 << 4 | 3) else 29
        if src == 29:
            image.op("MOV_mv_scl", mMvSclDst=29 << 2, mMvSclSrc=register)
        image.save(src, 5, index % 32)
    for quarter in range(2):
        image.immediate(5 << 4 | 3, address + (0x200 if quarter == 0 else 0xa00))
        if quarter == 0:
            for d in range(24):
                image.op("VST_dmw_sts_w_ag_idx_imm", ptr=5, imm=d, src=d)
            image.immediate(5 << 4 | 3, address + 0x600)
            for d in range(4):
                image.op("ST_dmv_sts_q_ag_idx_imm", ptr=5, imm=d, src=d)
        else:
            for d in range(36):
                image.op("VST_dmw_sts_am_ag_idx_imm", ptr=5, imm=d - 16 & 63, src=d)


def catalog(rng):
    image = Image()
    for p in range(8):
        image.immediate(p << 4 | 3, (4 + p % 4) << 16 | 0x100)
    image.immediate(12 << 3 | 7, 0x74800)
    for i in range(1, 16):
        image.immediate(i << 2, rng.getrandbits(32))
    image.immediate(26 << 2, 1)
    image.immediate(28 << 2, 1)
    init_vectors(image)
    for i, t in enumerate(dec.TEMPLATES):
        image.packet(template=t.name)
        image.op("EVENT", val=i % 4)
    branches(image)
    calls(image)
    hardware_loop(image, single=True, aligned=True)
    hardware_loop(image, follows_slots=True, aligned=True)
    names = [name for name in ENCODINGS if name not in FLOW]
    for index, name in enumerate(names):
        row = ENCODINGS[name]
        operands = {}
        if "id" in row.fields and "_mLockId_" in name:
            operands["id"] = 48
        image.op(name, **operands)
        image.op("EVENT", val=index % 4)
        image.nops(9)
    image.immediate(5 << 4 | 3, 0x72000)
    snapshot(image)
    return image.finish()


def interfaces(rng):
    image = Image()
    image.immediate(3, 0x70000)
    image.immediate(0x13, 0x70040)
    image.immediate(1 << 2, rng.getrandbits(32))
    image.immediate(2 << 2, 48)
    image.op("ACQ_mLockId_reg", mRx=2, mRy=0)
    image.nops(3)
    image.load(3, 0, 1)
    image.nops(7)
    image.save(3, 0, 3)
    image.nops(3)
    image.op("REL_mLockId_reg", mRx=2, mRy=0)
    image.nops(8)
    image.op("ST_TM", ptr=1, mSclSt=4)
    image.op("LDA_TM", ptr=1, dst=4)
    image.op("MOV_mv_ss2scl", mRa=5)
    image.nops(7)
    image.op("MOV_TLAST_mv_scl2ms", src=5 << 2)
    image.op("VMOV_mv_scd", dst=0)
    image.nops(7)
    image.op("VMOV_mv_mcd", src=0)
    image.save(4, 0, 9)
    image.nops(1)
    image.save(5, 0, 10)
    return image.finish()


def nested_loop(image, body=None, count=3):
    image.immediate(22 << 2, 1)
    pointer = image.pc
    image.immediate(7 << 4 | 3, 0)
    align(image)
    outer = image.pc
    hardware_loop(image, follows_slots=body is None, aligned=True, body=body, count=count)
    image.op("JNZD", mRx0=22, mRx=22, mPm=7)
    image.nops(5)
    replace(image, pointer, lambda b: b.immediate(7 << 4 | 3, outer))


def loop_and_call():
    image = Image()
    image.immediate(5 << 4 | 3, 0x72000)
    nested_loop(image)
    calls(image)
    return image.finish()


def isolated(reason):
    image = Image()
    image.immediate(3, 0x70000)
    if reason in ("none", "late_idle"):
        for index in range(24):
            image.op("EVENT", val=index % 4)
    elif reason == "mem":
        image.load(3, 0)
    elif reason == "lock":
        image.op("ACQ_mLockId_imm", id=48, mRy=0)
    elif reason == "lockq":
        for _ in range(20):
            image.op("REL_mLockId_imm", id=48, mRy=0)
    elif reason == "ss":
        image.op("MOV_mv_ss2scl", mRa=3)
    elif reason == "ms":
        image.op("MOV_TLAST_mv_scl2ms", src=3 << 2)
    elif reason == "cget":
        image.op("VMOV_mv_scd", dst=0)
    elif reason == "cput":
        image.op("VMOV_mv_mcd", src=0)
    elif reason == "bus":
        image.op("LDA_TM", ptr=0, dst=3)
    image.nops(7)
    if reason == "late_idle":
        image.op("DONE")
        image.nops(3)
        image.op("REL_mLockId_imm", id=48, mRy=0)
        return image.words()
    return image.finish()


LOCK_MEMORY_CASES = {
    "acq_load": range(6),
    "acq_store": range(6),
    "rel_word": range(11),
    "rel_vector": range(11),
    "rel_subword": range(11),
}


if dec.TIER2:
    LOCK_MEMORY_CASES["rel_srs"] = range(11)


def lock_memory(kind, distance):
    image = Image()
    image.immediate(3, 0x70080)
    image.immediate(1 << 2, 0x12345678)
    store = ("st", dec.st_scalar(1, 0, 0))
    lock = encode("ACQ_mLockId_imm" if kind.startswith("acq") else "REL_mLockId_imm", id=49, mRy=0)
    if kind == "acq_load":
        store = ("lda", dec.lda_scalar(2, 0, 0))
    elif kind == "rel_vector":
        image.op("VLDA_dmw_lda_w_ag_idx_imm", ptr=0, dst=0, imm=1)
        image.nops(7)
        store = encode("VST_dmw_sts_w_ag_idx_imm", ptr=0, src=0, imm=0)
    elif kind == "rel_srs":
        image.op("VLDA_dmw_lda_am_ag_idx_imm", ptr=0, dst=0, imm=1)
        image.op("VLDA_dmw_lda_am_ag_idx_imm", ptr=0, dst=1, imm=2)
        image.nops(7)
        store = encode("VST_SRS_S32_S64_ag_idx_imm", ptr=0, src=0, imm=0)
    elif kind == "rel_subword":
        store = encode("ST_S8_ag_idx", ptr=0, dj=0, mRv=1)
    if distance == 0:
        image.packet(lock, store)
    else:
        first, second = (lock, store) if kind.startswith("acq") else (store, lock)
        image.packet(first)
        image.nops(distance - 1)
        image.packet(second)
    image.nops(8)
    if kind == "acq_load":
        image.save(2, 0, 4)
    return image.finish()


def nonblocking():
    image = Image()
    image.immediate(3, 0x70000)
    image.immediate(1 << 2, 0xb005a521)
    image.immediate(28 << 2, 1)
    image.op("MOV_NB_mv_scl2ms_doTlast_reg", src=1 << 2)
    image.nops(3)
    image.op("MOV_mv_scl", mMvSclDst=2 << 2, mMvSclSrc=5 << 3 | 5)
    image.op("MOV_NB_mv_ss2scl", mRa=3)
    image.nops(8)
    image.op("MOV_mv_scl", mMvSclDst=4 << 2, mMvSclSrc=7 << 3 | 5)
    image.save(2, 0, 0)
    image.save(3, 0, 1)
    image.save(4, 0, 2)
    return image.finish()


def unavailable():
    image = Image()
    for ptr, address in enumerate((0, 0x50000, 0x60000, 0x70000, 0x80000)):
        image.immediate(ptr << 4 | 3, address)
        image.load(ptr, ptr)
    for lock in (0, 16, 32):
        image.op("ACQ_mLockId_imm", id=lock, mRy=0)
        image.nops(7)
    for r in range(5):
        image.save(r, 3, 8 + r)
    return image.finish()


def timer_program():
    image = Image()
    image.immediate(3, 0x70000)
    image.packet(encode("MOV_CNTR", dst=1), encode("EVENT", val=2))
    image.save(18, 0, 0)
    image.save(19, 0, 1)
    return image.finish()


def packet_writebacks(kind):
    image = Image(check_writes=True)
    left, right = 0x44332211, 0x10203040
    later = 0x6271a303
    image.immediate(3, 0x70000)
    image.immediate(1 << 2, left)
    image.immediate(2 << 2, right)
    if kind == "adjacent":
        second, result = 9, 0x15d
        move = encode("MOV_mv_cg", dst=second << 2, i=result)
    elif kind == "staged":
        second, result = 8, later
        image.immediate(10 << 2, later)
        move = encode("MOV_D1", dst=second, src=10 << 2)
    else:
        raise ValueError(f"unknown packet writeback case {kind}")
    image.op("EVENT", val=0)
    target = image.pc
    image.packet(("alu", dec.alu_add(8, 1, 2)), move)
    # In the staged case the consecutive stores read before and after E2 writes r8.
    image.save(8, 0)
    image.save(second, 0, 1)
    image.op("EVENT", val=1)
    return image.finish(), target, (left + right, result)


def random_add(rng, companions=(), destination=None):
    dest, left, right = (rng.randrange(1, 8) for _ in range(3))
    if destination is not None:
        dest = destination
    elif companions:
        occupied = {register for _, stage, register in packet_write_targets(dict(companions)) if stage == 1}
        if f"r{dest}" in occupied:
            dest = next(reg for reg in range(1, 8) if f"r{reg}" not in occupied)
    return "alu", dec.alu_add(dest, left, right)


def random_setup(image, rng):
    for r in range(32):
        image.immediate(r << 2, rng.getrandbits(32) if 1 <= r < 16 else 0)
    for r in range(8):
        image.immediate(r << 4 | 3, ((4 + r % 4) << 16) | 0x100)
        for family, value in enumerate((32, 0, 4 * (r % 4), 0)):
            image.immediate(family << 5 | r << 2 | 2, value)
    for s in range(4):
        image.immediate(s << 5 | 11, rng.randrange(32))
    for k in range(12):
        image.immediate(k << 3 | 1, int(k in (4, 7)))
    for p in range(4):
        image.immediate(p << 4 | 3, ((4 + p) << 16) | 0x100)
    image.immediate(5 << 4 | 3, 0x72000)
    image.immediate(12 << 3 | 7, 0x74800)
    for j in range(4):
        image.immediate(2 << 5 | j << 2 | 2, 4 * j)
        image.immediate(j << 2 | 2, 32)
    image.immediate(26 << 2, 1)
    image.immediate(28 << 2, 1)
    init_vectors(image)


def random_row(image, rng, name):
    row = ENCODINGS[name]
    fields = row.fields
    operands = {}
    if "ptr" in fields:
        operands["ptr"] = rng.randrange(4)
    if "id" in fields and "_mLockId_" in name:
        operands["id"] = rng.randrange(64)
    if "_mLockId_reg" in name:
        image.immediate(25 << 2, rng.randrange(64))
        operands["mRx"] = 25
    if "_mLockId_" in name:
        operands["mRy"] = 24
    elif row.slot == "alu" and "mRx0" in fields:
        for field in ("mRx0", "mRx", "mRy"):
            if field in fields:
                operands[field] = rng.randrange(1, 8)
    if name == "EVENT":
        operands["val"] = rng.randrange(4)
    if name == "MOVX_alu_cg":
        operands.update(dst=2 * rng.randrange(1, 8), i=rng.randrange(128))
    if name == "MOVA_lda_cg":
        operands.update(mLdaCg=rng.randrange(8, 12) << 2, c11s=rng.randrange(1024))
    if name in ("MOV_mv_cg", "MOVXM_lng_cg"):
        field = "dst" if name == "MOV_mv_cg" else "mMvSclDstCg"
        operands.update({field: rng.randrange(1, 8) << 2, "i": rng.randrange(512)})
    if name == "MOV_mv_scl":
        operands.update(mMvSclDst=(7 << 2) | 2,
                        mMvSclSrc=rng.randrange(1, 8) << 2)
    if name.startswith("MOV_D"):
        operands.update(dst=rng.randrange(1, 8), src=rng.randrange(1, 8) << 2)
    if name.startswith("VMOV_mv_") and name not in ("VMOV_mv_mcd", "VMOV_mv_scd"):
        destinations, sources = {
            "VMOV_mv_w": ((0, 1, 4, 5, 8, 9, 12, 13), range(1, 58, 8)),
            "VMOV_mv_x": ((0, 4, 8, 12, 16, 20, 24, 28), range(0, 128, 16)),
            "VMOV_mv_cm": (range(9), range(9)),
        }[name]
        operands.update(dst=rng.choice(destinations), src=rng.choice(sources))
    if row.slot == "st" and "mSclSt" in fields:
        operands["mSclSt"] = rng.randrange(1, 8) << 2
    if row.slot == "lda" and "mRa" in fields:
        operands["mRa"] = rng.randrange(1, 8)
    if name == "LDA_TM":
        operands["dst"] = rng.randrange(1, 8)

    bundle = [encode(name, **operands)]
    if name == "MOV_CNTR":
        bundle.append(encode("EVENT", val=rng.randrange(4)))
    elif row.slot not in ("alu", "lng", "nop"):
        bundle.append(random_add(rng, bundle))
    if row.slot in ("lda", "ldb") and name not in ("VMOV_LO", "VMOV_HI"):
        if name.startswith("VLDA_") and "_am" in name:
            bundle.append(encode("VMOV_mv_w", dst=23, src=8 * rng.randrange(8) + 1))
        elif (name.startswith(("VLDA_", "VLDB_")) and "_w" in name
              or name.startswith("VLDB_")):
            bundle.append(encode("VMOV_mv_cm", dst=8, src=rng.randrange(8)))
    if row.slot == "vec":
        bundle.append(encode("VMOV_mv_x", dst=11, src=16 * rng.randrange(8)))
    image.packet(*bundle)


def mixed_round(image, rng, direction):
    """Schedule side effects with no dependency on a response from another peer."""
    offset = rng.randrange(4)
    target = rng.randrange(1, 8)
    lock = direction * 16 + rng.randrange(1, 16)
    image.immediate(direction << 4 | 3, ((4 + direction) << 16) | 0x100)
    credit = rng.randrange(1, 9)
    image.immediate(22 << 2, -credit)
    image.immediate(23 << 2, credit)
    image.op("ACQ_mLockId_imm", id=lock, mRy=22)
    image.nops(rng.choice((3, 4)))
    # Keep both defined aliases: ADD and load in one packet, and a
    # younger ADD writing on the older load's E7 writeback cycle.
    image.packet(("lda", dec.lda_scalar(target, direction, offset)), random_add(rng, destination=target))
    for distance in range(1, 8):
        if distance in (5, 6, 7):
            destination = target if distance == 6 and direction & 1 else distance + 3
            image.packet(("alu", dec.alu_add(destination, target, rng.randrange(1, 8))))
        else:
            image.packet(random_add(rng))
    image.save(target, direction, offset)
    image.nops(rng.randrange(4, 7))
    image.op("REL_mLockId_imm", id=lock, mRy=23)
    image.nops(7)
    image.packet(encode("VLDA_dmw_lda_w_ag_idx_imm", ptr=direction, dst=22, imm=1),
                 encode("VMOV_mv_cm", dst=8, src=rng.randrange(8)),
                 encode("PADDS_st_ptr_inc_idx_imm", ptr=4, post=rng.randrange(2)), random_add(rng))
    image.op("LDA_TM", ptr=direction, dst=14)
    image.op("MOV_mv_ss2scl", mRa=13)
    image.packet(encode("VMOV_mv_scd", dst=0), random_add(rng))
    image.nops(7)
    image.op("ST_TM", ptr=direction, mSclSt=14 << 2)
    image.op("VMOV_mv_mcd", src=0)
    image.op("MOV_TLAST_mv_scl2ms", src=13 << 2)
    image.save(13, direction, offset)
    for distance in (5, 6, 7):
        image.save(distance + 3, direction, distance)
    image.op("VST_dmw_sts_w_ag_idx_imm", ptr=direction, src=22, imm=1)
    image.nops(7)


def mixed_program(rng, timing_only=False):
    image = Image(check_writes=True)
    random_setup(image, rng)
    directions = list(range(4))
    rng.shuffle(directions)
    if timing_only:
        for direction in directions:
            mixed_round(image, rng, direction)
        image.finish()
        return image

    templates = list(TEMPLATES.values())
    rng.shuffle(templates)
    for t in templates:
        image.packet(template=t.name)
    slots = iter([lambda: image.packet(random_add(rng)), lambda: image.save(1, 0, 3),
                  lambda: image.load(13, 0, 3), lambda: image.immediate(14 << 2, rng.getrandbits(32)),
                  lambda: image.op("VMOV_mv_w", dst=1, src=1)])
    branches(image, lambda: next(slots)())
    calls(image)
    hardware_loop(image, single=True, aligned=True, count=rng.randrange(2, 5))
    names = [name for name in ENCODINGS if name not in FLOW]
    rng.shuffle(names)
    for index, name in enumerate(names):
        if index in (len(names) // 4, len(names) * 3 // 4):
            for direction in directions:
                mixed_round(image, rng, direction)
        if index == len(names) // 2:
            nested_loop(image, lambda: image.packet(random_add(rng)), count=rng.randrange(2, 5))
            image.immediate(5 << 4 | 3, DUMP_MID)
            snapshot(image, DUMP_MID)
        random_row(image, rng, name)
        # Delayed writes, shared read ports, subword RMW and lock/stream windows.
        # Scalar ALU fillers start after the only tier-one E2 ALU write.
        image.nops(1)
        fillers = rng.randrange(1, 3)
        for _ in range(fillers):
            image.packet(random_add(rng))
        long_window = name.startswith(("ACQ", "REL", "ST_S", "ST_2D_S", "ST_3D_S",
                                       "VMOV_mv_scd", "VMOV_mv_mcd", "VMOV_LO", "VMOV_HI")) or "2ms" in name or "ss2" in name
        if long_window:
            gap = 11 if name.startswith(("ST_S", "ST_2D_S", "ST_3D_S")) else 7
        else:
            gap = 7 if name.startswith(("LDA", "VLDA", "MOV_D")) else 4
        image.nops(gap - fillers - 2)
    image.immediate(5 << 4 | 3, DUMP_FINAL)
    snapshot(image, DUMP_FINAL)
    image.finish()
    assert image.packets >= 2000 and image.pc <= 0x4000
    return image
