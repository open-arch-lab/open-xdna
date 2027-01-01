"""Cycle model of ct_dcmp. Positions count bytes, with no wrap in the model."""

from dataclasses import dataclass

import golden


def align4(value):
    return (value + 3) & ~3


def size_bytes(mode, mask):
    """Unrounded size. DCMP_DP adds this to the possibly unaligned dp."""
    count = mask.bit_count()
    if not mode:
        return 4 + count
    return 8 + (count if count <= 60 else count - 64)


@dataclass
class Record:
    start: int | None
    level: int | None
    mask: int | None = None
    length: int | None = None

    @property
    def complete(self):
        return self.length is not None and self.level >= self.length


@dataclass
class Instruction:
    op: str
    dst: int
    mode: int = 0       # 0 compressed, 1/2/3 sparse .4/.8/.16
    wide: int = 0
    signed: int = 0
    address: int = 0
    before: int = 0     # W(Y), even when the refill is skipped
    line: int | None = None
    record: Record | None = None

    @property
    def reading(self):
        return self.op in ("peek", "pop")

    @property
    def pending(self):
        return (self.reading or self.op == "reset") and self.record is None

    @property
    def mask_bytes(self):
        return 8 if self.mode else 4


def decode(word):
    """DCMP_DECODE. The environment checks the encoding of issued tier2 words."""
    if word & 3 == 3:
        return None     # vldb.4x
    if not word & 1 and (word & 0x80 or (word >> 7) & 15 == 4):
        op = "vldb.unpack" if word & 0x80 else "vunpack"
        return Instruction(op, word >> 3 & 15, wide=word >> 1 & 1, signed=word >> 2 & 1)
    mode = word >> 9 & 3
    op = ("fill", "pop", "reset", "peek")[word >> 11 & 3]
    return Instruction(op, word >> 2 & (7 if mode else 31), mode)


def groups(mode, mask):
    """ISA 5.5.2. Each selected element carries a byte enable, even for .16."""
    width = 2 if mode == 3 else 1
    for low in range(0, 64, 4 * width):
        yield [(mask >> (low + i * width)) & ((1 << width) - 1) for i in range(4)]


def read_bytes(lines, start, count):
    """Read across a line boundary. None means a byte has not arrived yet."""
    value = 0
    for i in range(count):
        pos = start + i
        line = lines.get(pos & ~31)
        if line is None:
            return None
        value |= ((line >> (8 * (pos % 32))) & 255) << (8 * i)
    return value


def expand(inst, lines):
    """DCMP_COMPR, DCMP_SPARSE. Consume payload bytes in increasing mask order."""
    rec = inst.record
    if not rec.complete or (inst.mode and rec.mask.bit_count() > 60):
        return None
    pos = rec.start + inst.mask_bytes
    result = bytearray(32)
    if not inst.mode:
        for i in range(32):
            if rec.mask >> i & 1:
                result[i] = read_bytes(lines, pos, 1)
                pos += 1
    else:
        width = 2 if inst.mode == 3 else 1
        for group, enables in enumerate(groups(inst.mode, rec.mask)):
            chosen = [i for i, enable in enumerate(enables) if enable]
            if len(chosen) > 2:
                continue    # No bytes consumed by an overflowing group
            slot = 2 * group + int(len(chosen) == 1 and chosen[0] >= 2)
            for i in chosen:
                for byte in range(width):
                    if enables[i] >> byte & 1:
                        result[slot * width + byte] = read_bytes(lines, pos, 1)
                        pos += 1
                slot += 1
    return int.from_bytes(result, "little")


class Pipeline:
    """Reconstruct DCMP_ORDER and DCMP_POS from port history, also used by coverage."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.e = [None] * 8
        self.write = self.read = 0
        self.lines = {}
        self.held = False
        # Section 7. The new read position can be known before recovery leaves E5.
        self.unknown = False
        self.recovery = None

    def arrivals(self, inputs):
        """DCMP_ARRIVE. E6 only contributes from its second cycle onwards."""
        lines = self.lines.copy()
        for stage, port in ((7, "raw_b_i"), (6, "raw_b6_i")):
            inst = self.e[stage]
            if inst and inst.line is not None and (stage == 7 or self.held):
                lines[inst.line] = inputs[port]
        return lines

    def inspect(self, inst, lines):
        """None means wait for a complete mask. A short mask needs no wait."""
        if inst.op == "reset":
            return Record(inst.before + (inst.address & 0x1c), None)
        if self.read is None:
            return Record(None, None)
        level = inst.before - self.read
        if level < inst.mask_bytes:
            return Record(self.read, level)
        mask = read_bytes(lines, self.read, inst.mask_bytes)
        if mask is None:
            return None
        return Record(self.read, level, mask, align4(size_bytes(inst.mode, mask)))

    def pending(self, op):
        return any(inst and inst.op == op and inst.pending for inst in self.e[2:6])

    def skip(self):
        """DCMP_SKIP uses the positions at the start of the cycle."""
        first = self.e[1]
        if not first or first.op not in ("fill", "peek", "pop") or self.pending("reset"):
            return 0
        return None if self.read is None else int(self.write - self.read > 288)

    def process(self, step):
        """DCMP_ORDER. Older work continues even while the pipeline is held."""
        for stage in range(5, 0, -1):
            inst = self.e[stage]
            if not inst or not inst.pending:
                continue
            if stage == 1 and not step:
                break
            rec = self.inspect(inst, self.lines)
            if rec is None:
                break
            inst.record = rec
            # DCMP_POS. Peek leaves the position alone.
            if inst.op == "reset":
                self.read = rec.start
                if self.unknown:
                    self.recovery = inst
            elif inst.op == "pop":
                if rec.length is None:
                    self.read = self.recovery = None
                    self.unknown = True
                else:
                    self.read += rec.length
            return stage
        return None

    def advance(self, inputs, skip):
        """Take one edge and return the stage that processed an instruction."""
        if not inputs["rst_n"]:
            self.clear()
            return None
        pipe, slot = inputs["pipe_i"], inputs["t2_i"]
        self.lines = self.arrivals(inputs)
        first = self.e[1]
        if first:
            first.address = inputs["addr_i"]
            first.before = self.write
        processed = self.process(pipe["step"])
        self.held = not pipe["step"]
        if pipe["step"]:
            # DCMP_REFILL. Only an instruction leaving E1 can reserve a line.
            if first and (first.op == "reset" or
                          (first.op in ("fill", "peek", "pop") and skip == 0)):
                first.line = self.write
                self.lines[self.write] = None
                self.write += 32
                # Keep old versions while older instructions can still read them.
                self.lines.pop(self.write - 736, None)
            # PIPE_STEP, PIPE_CTL, PIPE_EMPTY
            issued = decode(slot["ldb"]) if pipe["iss"] and slot["ldb_v"] else None
            if self.recovery is not None and self.e[5] is self.recovery:
                self.unknown = False
                self.recovery = None
            self.e = [None, issued] + self.e[1:7]
        return processed


class Model(Pipeline):
    def __init__(self, ports):
        super().__init__()
        self.enabled = ports.params["TIER2"]
        self.defined = False

    def flags_and_stall(self, lines, skip):
        """DCMP_STALL_MASK, DCMP_STALL_ROOM and DCMP_UF at E5."""
        inst = self.e[5]
        reading = bool(inst and inst.reading)
        rec = (inst.record or self.inspect(inst, lines)) if reading else None
        if self.unknown:
            first = self.e[1]
            stall = None if reading or (first and first.op in ("fill", "peek", "pop")) else 0
        else:
            stall = int((reading and rec is None) or (skip == 1 and self.pending("pop")))
        # Section 7 masks compr_uf on a stall even when E5 has no read.
        # If stall itself is unspecified, zero cannot be assumed either.
        if stall != 0:
            return stall, None
        if not reading:
            return stall, 0
        if rec is None or rec.level is None:
            return stall, None
        return stall, int(rec.level <= 64 if inst.mode else not rec.complete)

    def scalar(self, inputs):
        """DCMP_DP, DCMP_OF. Writes and flags stay visible during holds."""
        inst = self.e[6]
        overflow = 0
        write = dict(we=0)
        if inst and inst.reading and inst.mode:
            rec = inst.record
            overflow = None
            if rec.complete:
                overflow = int(any(sum(bool(x) for x in group) > 2
                                   for group in groups(inst.mode, rec.mask)))
        if inst and inst.op in ("reset", "pop"):
            data = None
            if inst.op == "reset":
                data = inst.address
            elif inst.record.mask is not None:
                data = align4(inputs["dp_i"] + size_bytes(inst.mode, inst.record.mask)) & 0xfffff
            write = dict(we=1, dst=dict(cls=7, idx=2), stg=6, data=data)
        return write, overflow

    def vector(self, inputs, lines):
        """DCMP_UNPACK, DCMP_COMPR, DCMP_SPARSE and DCMP_WR at E7."""
        inst = self.e[7]
        qwrite = dict(we=0)
        if inst and inst.op in ("vldb.unpack", "vunpack"):
            source = inputs["raw_b_i"] if inst.op == "vldb.unpack" else inputs["ru_i"]
            data = golden.unpack(inst.wide, inst.signed or inputs["unpack_sign_i"], source)
            sel = dict(file=0, idx=inst.dst, mask=3)
        elif inst and inst.reading:
            data = expand(inst, lines)
            high = inst.dst & 1
            if inst.mode:
                high ^= 1   # qwh is even, qwl is odd
                qwrite = dict(we=1, idx=inst.dst >> 1, hi=high, data=inst.record.mask)
            sel = dict(file=0, idx=inst.dst >> 1, mask=1 << high)
        else:
            return dict(we=0), qwrite
        return dict(we=1, byp=0, stg=7, sel=sel, data=data), qwrite

    def comb(self, inputs):
        if not self.defined:
            return {}
        # DCMP_OFF leaves the pipeline permanently empty. Unspecified flag fields
        # pack as zero, and the port layout masks fields qualified by we.
        lines = self.arrivals(inputs)
        skip = self.skip()
        stall, underflow = self.flags_and_stall(lines, skip)
        scalar, overflow = self.scalar(inputs)
        vector, qwrite = self.vector(inputs, lines)
        return dict(skip_o=skip, stall_o=stall, dp_wr_o=scalar, vwr_b_o=vector,
                    qwr_o=qwrite, flag_o=dict(compr_uf=underflow, sparse_of=overflow))

    def step(self, inputs):
        # DCMP_RST, PIPE_RST. Even a later reset cycle has pre-edge outputs.
        if not inputs["rst_n"]:
            self.defined = True
            self.clear()
        elif self.enabled and self.defined:
            self.advance(inputs, self.skip())
