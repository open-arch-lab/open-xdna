"""Program memory and the subset of the ISA used by the stimulus.

The templates come from ISA §3.3. Slot encodings come from ISA §4.3, §4.4,
§4.5 and §8.4. The decoder starts from bytes and rejects unknown encodings.
"""

from dataclasses import dataclass

ADDRESS_MASK = 0xfffff
PM_MASK = 0x3fff
NOP = 0x10000019
NOPS = (1, NOP, 0x15, 0x43, 0xbb, 0xb7, 0x780f, 0x3c0)
ERR = 0x8001  # I16_NOP with its reserved nop slot set.

# Individual instructions in I32 templates, using register zero where possible.
TRANSACTIONS = {
    0x19 | (0xa01 << 6): ("load", 0, 5),         # lda r0, [p0, #0]
    0x08000019 | (0xa00 << 6): ("store", 0, 5),  # st r0, [p0, #0]
    NOP | (0x404 << 7): ("acq", 1, 2),           # acq #0, r0
    NOP | (0x004 << 7): ("rel", 1, 2),           # rel #0, r0
    0x19 | (0x600 << 6): ("sget", 2, 5),         # mov r0, SS
    0x08000019 | (0x7800 << 6): ("sput", 2, 1),  # mov MS, r0
    0x19 | (2 << 6): ("cget", 3, 5),             # vmov x0, SCD
    0x08000019 | (0x1f002 << 6): ("cput", 3, 1), # vmov MCD, x0
    0x19 | (0xe00 << 6): (None, 4, 5),           # lda.tm r0, [p0]
}
VMOV = 0x18000019 | ((0x180 << 6 | 0x36) << 5)  # vmov x0, x0
LOAD_VECTOR = (0xa01 << 55) | ((0x180 << 6 | 0x36) << 8) | 0x8b  # I80_LDA_ALU_MV
TRANSACTIONS[LOAD_VECTOR] = ("load", 0, 5)


@dataclass(frozen=True)
class Packet:
    pc: int
    length: int
    bits: int


class Program:
    def __init__(self):
        self.data = bytearray(b"\x01\x00" * 8192)
        self.source = {}
        self.condition = {}
        self.occupied = set()

    def put(self, pc, bits, source=None, condition=None):
        length = packet_length(bits)
        offsets = [(pc + offset) & PM_MASK for offset in range(length)]
        assert not self.occupied.intersection(offsets), f"overlapping packets at {pc:#x}"
        self.occupied.update(offsets)
        for address, byte in zip(offsets, bits.to_bytes(length, "little")):
            self.data[address] = byte
        if source is not None:
            self.source[pc & PM_MASK] = source
        if condition is not None:
            self.condition[pc & PM_MASK] = condition
        return pc + length

    def read(self, pc):
        offset = pc & PM_MASK
        length = packet_length(self.data[offset])
        bits = int.from_bytes(bytes(self.data[(offset + i) & PM_MASK]
                                    for i in range(length)), "little")
        return Packet(pc, length, bits)


def packet_length(bits):
    if not bits & 1:
        return 16
    if bits & 7 == 5:
        return 6
    return {1: 2, 9: 4, 3: 8, 11: 10, 7: 12, 15: 14}[bits & 15]


def alu(slot):
    return slot << 7 | NOP


def move(index):
    # mov <special>, r0
    return 0x18000019 | (((index << 3 | 7) << 15 | 0x32) << 5)


def movx_lc(value):
    value &= 0x7ff
    return alu((value >> 6) << 15 | 1 << 9 | (value & 63) << 3 | 2)


def mova_lc(value):
    return 0x19 | (((value & 0x7ff) << 10 | 0x2b) << 6)


def movxm(index, value):
    slot = (value >> 12) << 22 | (index << 3 | 7) << 15 | (value & 0xfff) << 3 | 1
    return slot << 6 | 0x15


def branch(kind, target=0):
    if kind in ("p", "callp", "ret", "jnzd"):
        return alu({"p": 4, "callp": 20, "ret": 24, "jnzd": 12}[kind] << 1)
    opcode = {"j": 2, "call": 4, "z": 6, "nz": 6}[kind]
    return (((target << 17) | ((kind == "nz") << 16) | opcode) << 6) | 0x15


def branch_mova(target, value):
    # I80_LDA_LNG, with a parallel mova lc and direct j.
    return (mova_lc(value) >> 6) << 59 | (branch("j", target) >> 6) << 12 | 0xbb


def signed11(value):
    return (value - (0x800 if value & 0x400 else 0)) & 0xffffffff


def decode(bits):
    """Return branch, system and event controls plus the E1 write descriptors."""
    br = dict(kind=0, link=0, tsel=0, target=0)
    sys = dict(err=0, done=0, evt=0)
    iev = {}
    writes = []
    alu_slot = mv_slot = lng_slot = lda_slot = 0
    if bits in TRANSACTIONS:
        event, _, _ = TRANSACTIONS[bits]
        if event is not None:
            iev[event] = 1
        if bits == LOAD_VECTOR:
            iev["vec"] = 1
    elif bits == VMOV:
        iev["vec"] = 1
    elif bits in NOPS or bits in (0x38000019, 0x08000019, 0x18000719, 0x7809):
        pass
    elif bits == ERR:
        sys["err"] = 1
    elif bits & 0xf800007f == NOP:
        alu_slot = (bits >> 7) & 0xfffff
    elif bits & 0xf800001f == 0x18000019:
        mv_slot = (bits >> 5) & 0x3fffff
    elif bits & 0xf800003f == 0x19:
        lda_slot = (bits >> 6) & 0x1fffff
    elif bits & 63 == 0x15:
        lng_slot = bits >> 6
    elif packet_length(bits) == 10 and bits & 0xfff == 0xbb:
        lda_slot, lng_slot = bits >> 59, (bits >> 12) & ((1 << 42) - 1)
    else:
        raise ValueError(f"unsupported program encoding {bits:#x}")

    if alu_slot == 0x10:
        sys["done"] = 1
    elif alu_slot & 0x3ffff == 0x20:
        sys["evt"] = 1 << (alu_slot >> 18)
    elif alu_slot in (8, 40, 48, 24):
        br.update(kind=3 if alu_slot == 24 else 1, link=int(alu_slot == 40),
                  tsel=2 if alu_slot == 48 else 1)
        if alu_slot == 40:
            iev["call"] = 1
        if alu_slot == 48:
            iev["ret"] = 1
    elif alu_slot:
        assert alu_slot & 0x7e07 == 0x202, f"unsupported alu {alu_slot:#x}"
        writes.append((0, 10, signed11((alu_slot >> 15) << 6 | (alu_slot >> 3 & 63))))

    if lda_slot:
        assert lda_slot & 0x3ff == 0x2b, f"unsupported lda {lda_slot:#x}"
        writes.append((1, 10, signed11(lda_slot >> 10)))
    if mv_slot:
        assert mv_slot & 0x7fff == 0x32, f"unsupported mv {mv_slot:#x}"
        writes.append((2, mv_slot >> 18, None))
    if lng_slot & 7 == 1:
        writes.append((2, (lng_slot >> 18) & 15,
                       (lng_slot >> 22) << 12 | (lng_slot >> 3 & 0xfff)))
    elif lng_slot:
        opcode = lng_slot & 7
        assert opcode in (2, 4, 6), f"unsupported lng {lng_slot:#x}"
        br.update(kind=1 if opcode != 6 else 2 + (lng_slot >> 16 & 1),
                  link=int(opcode == 4), target=(lng_slot >> 17) & ADDRESS_MASK)
        if opcode == 4:
            iev["call"] = 1
    return br, sys, iev, writes


def refetch_program():
    program = Program()
    program.put(0, NOP)
    program.put(4, move(0), source=0x12345678)
    for pc in (8, 12, 16, 20, 24):
        program.put(pc, alu(0x20 | ((pc // 4 & 3) << 18)))
    return program


def random_program(rng):
    """Use coherent code across refetches, loops and repeated soft starts."""
    program = Program()
    for base in range(0, 0x1000, 0x100):
        pc = program.put(base, alu(0x20 | rng.randrange(4) << 18))
        mode = rng.randrange(11)
        if mode == 0:
            # The loop runs through the loop-end packet before proceeding.
            pc = program.put(pc, movxm(0, base + 0x90))
            pc = program.put(pc, movxm(8, base + 0x98))
            pc = program.put(pc, rng.choice((mova_lc, movx_lc))(rng.choice((0, 1, 2, 3, 7))))
            for loop_pc in range(base + 0x90, base + 0x9c, 4):
                program.put(loop_pc, alu(0x20 | rng.randrange(4) << 18))
        elif mode <= 4:
            target = base + 0x70 + 0x4000 * rng.randrange(64)
            kind = rng.choice(("j", "call", "z", "nz", "p", "callp", "ret", "jnzd"))
            op = branch(kind, target)
            if mode == 4:
                kind, op = "j", branch_mova(target, rng.randrange(4))
            pc = program.put(pc, op, source=target)
            write_slot = rng.randrange(6)
            for slot in range(1, 6):
                if slot == write_slot:
                    op = rng.choice((mova_lc, movx_lc))(rng.randrange(4))
                else:
                    op = rng.choice((*NOPS, alu(0x20 | rng.randrange(4) << 18)))
                pc = program.put(pc, op)
            program.put(target, alu(0x20 | rng.randrange(4) << 18))
            if mode == 3:
                # A second transfer immediately after five delay slots.
                program.put(target + 4, branch("j", base + 0xc0))
        elif mode in (5, 7, 8, 9):
            if mode == 7:
                # Refetch using the loop-end row, with the following package held in E1.
                pc = program.put(pc, movxm(0, base + 0x10))
                pc = program.put(pc, movxm(8, base + 0x14))
                pc = program.put(pc, mova_lc(2))
                program.put(pc, NOP)
                continue
            if mode in (8, 9):
                # The last two tail packets both write, and the fifth is an error.
                pc = program.put(pc, alu(0x10))
                for op in (NOP, alu(0x10), movx_lc(3), mova_lc(4), ERR):
                    pc = program.put(pc, op)
                continue
            pc = program.put(pc, alu(0x10))
            for _ in range(5):
                pc = program.put(pc, rng.choice((NOP, alu(0x20), alu(0x10))))
        elif mode == 6:
            program.put(pc, ERR)
        else:
            # Space synchronization, stream and memory operations apart.
            choices = [bits for bits in TRANSACTIONS if bits != LOAD_VECTOR] + [VMOV]
            rng.shuffle(choices)
            for bits in choices:
                pc = program.put(pc, bits) + 22
        # Unused space contains I16_NOPs.
    return program
