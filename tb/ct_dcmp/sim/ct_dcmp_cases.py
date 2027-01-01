"""Constrained random traffic, directed streams and port coverage for ct_dcmp."""

import random
from dataclasses import dataclass, field

from params import parameter_value

from ct_dcmp_env import OPERANDS, memory_control, valid_ldb, valid_mv, valid_vec
from ct_dcmp_model import Pipeline, decode, groups, size_bytes


ENABLED = parameter_value("TIER2", 1)
OPS = ("fill", "pop", "reset", "peek")
MASK20 = (1 << 20) - 1


@dataclass
class Packet:
    """None for the word means a real packet with no tier2 ldb."""
    word: int | None
    data: int = 0
    address: int | None = None
    refill: bool = False


def stream(op, mode=0, dst=0, data=0, address=None, ptr=0):
    word = ptr << 13 | OPS.index(op) << 11 | mode << 9 | 0x100 | dst << 2
    return Packet(word, data, address)


def line_data(rng, density):
    """Independent bytes and masks ranging from empty to all ones."""
    if density is None:
        density = rng.choice((0, 0.06, 0.25, 0.5, 0.5, 0.75, 0.94, 1))
    if density in (0, 1):
        return density * ((1 << 256) - 1)
    if density == 0.5:
        return rng.getrandbits(256)
    return sum((rng.random() < density) << bit for bit in range(256))


def other_slots(slot, rng, gather):
    """Random parallel instructions in the 128-bit format (DEC_T2)."""
    for name, width, valid in (("lda", 21, lambda w: memory_control(w, False)),
                               ("st", 21, lambda w: memory_control(w, True)),
                               ("mv", 22, valid_mv), ("vec", 26, valid_vec)):
        if not ENABLED or (gather and name == "lda"):
            slot[name + "_v"] = 0
        if slot[name + "_v"]:
            while not valid(slot[name]):
                slot[name] = rng.getrandbits(width)


class Driver:
    """Issue packets, reserve loads in E1 and return the selected data with the packet."""

    def __init__(self, ports, rng):
        self.ports, self.rng = ports, rng
        self.history = Pipeline()
        self.clear()

    def clear(self):
        rng = self.rng
        self.seq = 0
        self.dry_stalls = 0
        self.e = [None] * 8
        self.pointers = [rng.getrandbits(20) for _ in range(8)]
        self.words = [rng.getrandbits(256) for _ in range(24)]
        self.dp = rng.getrandbits(20)
        self.operands = None

    def read_operands(self):
        rng = self.rng
        values = dict(dp_i=self.dp, ru_i=rng.getrandbits(256),
                      unpack_sign_i=rng.getrandbits(1), addr_i=rng.getrandbits(20))
        first, last = self.e[1], self.e[7]
        if first and first.word is not None:
            addr = first.address
            values["addr_i"] = self.pointers[first.word >> 13] if addr is None else addr
        if last and last.word is not None and last.word >> 7 & 15 == 4 and not last.word & 1:
            values["ru_i"] = self.words[last.word >> 11]
        return values

    def commit(self, inputs, outputs, packet, software):
        """PIPE_WB, PIPE_RBW. A skipped load consumes neither a line nor a pointer step."""
        first = self.e[1]
        if first and first.word is not None:
            inst = decode(first.word)
            if inst and inst.op in OPS and not outputs["skip_o"]:
                first.refill = True
                self.pointers[first.word >> 13] = (inputs["addr_i"] + 32) & MASK20
        write = outputs["dp_wr_o"]
        if write["we"]:
            self.dp = write["data"]
        elif software and self.rng.random() < 0.28:
            self.dp = self.rng.getrandbits(20)
        vector = outputs["vwr_b_o"]
        if vector["we"]:
            sel = vector["sel"]
            data = vector["data"]
            for half in range(2):
                if sel["mask"] >> half & 1:
                    self.words[2 * sel["idx"] + half] = data & ((1 << 256) - 1)
                    data >>= 256
        self.seq = (self.seq + inputs["pipe_i"]["iss"]) % 16
        self.e = [None, packet] + self.e[1:7]
        self.operands = None

    def stalled(self):
        """Sample the register-only stall before choosing step, including in §7."""
        stall = self.ports.now()["stall_o"]
        if self.history.unknown and hasattr(self.ports, "dry_stall"):
            # An unspecified pin gets new random noise at each DryBench read.
            # Use the pre-issue sample for PIPE_ENV_STEP and bound dry waits.
            if self.dry_stalls == 4:
                stall = 0
            self.ports.dry_stall = stall
            self.dry_stalls = self.dry_stalls + 1 if stall else 0
        else:
            self.dry_stalls = 0
        return stall

    def tick(self, packet=None, hold=False, reset=False, software=False):
        rng = self.rng
        step = int(not (reset or hold or self.stalled()))
        issued = int(step and packet is not None)
        pipe = dict(iss=issued, step=step, seq=self.seq if issued else rng.randrange(16))
        values = self.ports.noise(rng, rst_n=int(not reset), pipe_i=pipe)
        slot = values["t2_i"]
        if issued:
            word = packet.word
            slot["ldb_v"] = int(word is not None)
            if word is not None:
                slot["ldb"] = word
            other_slots(slot, rng, word is not None and word & 3 == 3)
        elif packet and packet.word is not None and rng.random() < 0.4:
            slot.update(ldb_v=1, ldb=packet.word)
        if not ENABLED:
            slot["ldb_v"] = 0
        if self.operands is None:
            self.operands = self.read_operands()
        if not reset:
            values.update(self.operands)

        early, last = self.e[6:8]
        if early and early.refill and self.history.held:
            values["raw_b6_i"] = early.data
        if last and last.word is not None:
            inst = decode(last.word)
            if last.refill or (inst and inst.op == "vldb.unpack"):
                values["raw_b_i"] = last.data
        outputs = yield values
        self.history.advance(values, outputs["skip_o"])
        if reset:
            self.clear()
        elif step:
            self.commit(values, outputs, packet, software)
        return step

    def issue(self, packet=None, pauses=0):
        for _ in range(pauses):
            yield from self.tick(packet, hold=True)
        while not (yield from self.tick(packet)):
            pass

    def drain(self, count=8):
        for _ in range(count):
            yield from self.issue()


def random_packet(rng, fill, pop, density):
    if not ENABLED or rng.random() < 0.06:
        return Packet(None)
    if rng.random() < 0.22:
        src, dst = rng.randrange(24), rng.randrange(24)
        kind = rng.randrange(5)
        if not kind:
            return Packet(src << 11 | rng.randrange(2) << 10 | rng.randrange(3) << 8 | 0x83 | dst << 2)
        if kind <= 2:
            prefix = (src << 11) | 0x200
        else:
            ag = rng.randrange(256)
            while ag & 0x13 == 0x13:
                ag = rng.randrange(256)
            prefix = ag << 8 | 128
        return Packet(prefix | dst << 2 | rng.randrange(2) << 1, rng.getrandbits(256))
    mode = rng.choice((0, 0, 0, 1, 2, 3))
    op = rng.choices(OPS, weights=(fill, pop, 0.65, 2))[0]
    dst = rng.randrange(8 if mode else 24) if op in ("pop", "peek") else 0
    address = rng.getrandbits(20) if op == "reset" and rng.random() < 0.7 else None
    return stream(op, mode, dst, line_data(rng, density), address, rng.randrange(8))


def random_trace(ports, rng):
    driver = Driver(ports, rng)
    yield from driver.tick(reset=True)
    reset_left = 0
    # Independent epochs for additions, consumption, issue rate, external stalls
    # and mask density. Keep long bursts as well as isolated instructions.
    for cycle in range(8000):
        if cycle % 71 == 0:
            fill = rng.choice((0.25, 1, 3, 12))
        if cycle % 97 == 0:
            pop = rng.choice((0.5, 2, 6, 14))
        if cycle % 113 == 0:
            issue = rng.choice((0.25, 0.8, 1, 1, 1))
        if cycle % 83 == 0:
            stop = rng.choice((0, 0, 0.08, 0.2, 0.55))
        if cycle % 103 == 0:
            density = rng.choice((None, None, 0, 0.08, 0.5, 0.94))
        if not reset_left and rng.random() < 0.009:
            reset_left = rng.choice((1, 1, 2, 4, 5, 7))

        if reset_left:
            yield from driver.tick(reset=True)
            reset_left -= 1
            continue
        if driver.history.unknown and driver.history.read is None and not any(
                inst and inst.op == "reset" for inst in driver.history.e[1:6]):
            if rng.random() < 0.15:
                for _ in range(rng.randint(1, 4)):
                    yield from driver.tick(hold=True)
                yield from driver.tick(reset=True)
            else:
                yield from recover(driver, rng)
            continue
        packet = random_packet(rng, fill, pop, density) if rng.random() < issue else None
        hold = not driver.history.unknown and rng.random() < stop
        yield from driver.tick(packet, hold=hold, software=True)
    if ENABLED:
        # Ensure a continuous burst from the failing pop even when the random
        # mix only encountered short masks behind other in-flight instructions.
        yield from driver.drain()
        yield from lose_position(driver, rng)
    yield from driver.tick(reset=True)
    yield from driver.tick()


def recover(driver, rng=None):
    """Keep issuing while R is unknown. Only the stream reset reestablishes it."""
    ops = ["peek", "pop", "fill", "pop", "peek", "fill"]
    if rng is not None:
        ops.extend(rng.choices(("peek", "pop", "fill"), k=rng.randrange(9)))
        rng.shuffle(ops)
    for index, op in enumerate(ops):
        mode = rng.randrange(4) if rng is not None else (index + 1) % 4
        dst = 0 if op == "fill" else driver.rng.randrange(8 if mode else 24)
        yield from driver.issue(stream(op, mode, dst, driver.rng.getrandbits(256)))

    # The first recovered pop consumes a nonzero record entirely in the new row.
    addr = rng.getrandbits(20) & ~16 if rng is not None else 0x7000b
    line = 0x735100000081 << (8 * (addr & 0x1c))
    yield from driver.issue(stream("reset", address=addr, data=line))
    yield from driver.issue(stream("pop", dst=23, data=driver.rng.getrandbits(256)))
    yield from driver.drain()


def lose_position(driver, rng=None):
    """Only four bytes remain for the eight-byte mask of the sparse pop."""
    addr = rng.getrandbits(20) | 28 if rng is not None else 0x4c01f
    yield from driver.issue(stream("reset", address=addr, data=driver.rng.getrandbits(256)))
    mode = rng.randint(1, 3) if rng is not None else 3
    yield from driver.issue(stream("pop", mode, dst=6, data=driver.rng.getrandbits(256)))
    yield from recover(driver, rng)


def controls(driver):
    """All legal bit patterns of the slot, including all address encodings."""
    words = [w for w in range(1 << 16) if valid_ldb(w)]
    driver.rng.shuffle(words)
    # Every aligned mask in this stream has a short, complete record.
    short = int.from_bytes(bytes(range(1, 9)) * 4, "little")
    yield from driver.issue(Packet(None))
    yield from driver.issue(stream("fill", data=short))
    for word in words:
        inst = decode(word)
        data = short if inst and inst.op in OPS else driver.rng.getrandbits(256)
        yield from driver.issue(Packet(word, data, 0 if inst and inst.op == "reset" else None))


def records(driver):
    """Control mask alignment, length, wrap, and the bytes read after a pop."""
    rng = driver.rng
    for offset in range(32):
        address = rng.getrandbits(15) << 5 | offset
        yield from driver.issue(stream("reset", address=address, data=rng.getrandbits(256)))
        yield from driver.issue(stream("fill", data=rng.getrandbits(256)))
        yield from driver.issue(stream("pop", dst=offset % 24))
    for mode in (0, 2):
        counts = range(0, 33, 4) if mode == 0 else [*range(0, 61, 4), 61, 62, 63, 64]
        for count in counts:
            # Put the next nonzero mask exactly at the aligned end of this record.
            mask = (1 << count) - 1
            size = 8 if mode else 4
            data = bytearray(rng.randbytes(96))
            data[:size] = mask.to_bytes(size, "little")
            end = (size_bytes(mode, mask) + 3) & ~3
            data[end:end + 4] = b"\x01\x00\x00\x80"
            for pos in (0, 32, 64):
                addr = 0xfffe1 if pos == 0 else None
                yield from driver.issue(stream("fill" if pos else "reset", address=addr,
                                               data=int.from_bytes(data[pos:pos + 32], "little")))
            yield from driver.issue(stream("pop", mode))
            yield from driver.issue(stream("pop", dst=23))

    # Two short rows at the 320-byte boundary. Observe the new row in both
    # kinds of results, including a mask whose halves come from different loads.
    yield from driver.drain()
    yield from driver.tick(reset=True)
    for _ in range(9):
        yield from driver.issue(stream("fill"))
    yield from driver.issue(stream("reset", address=28, data=0x01028041 << 224))
    yield from driver.issue(stream("fill", data=rng.getrandbits(256)))
    yield from driver.issue(stream("fill", data=rng.getrandbits(256)))
    yield from driver.issue(stream("peek", 3, 7))
    yield from driver.issue(stream("pop", dst=22))


def sparse_patterns(driver):
    """Rotate all 16 position patterns through each group at each element width."""
    rng = driver.rng
    for mode in (1, 2, 3):
        width = 2 if mode == 3 else 1
        for phase in range(16):
            mask = 0
            for g in range(16 // width):
                select = (g + phase) % 16
                for i in range(4):
                    if select >> i & 1:
                        enable = 1 if width == 1 else 1 + (i + g + phase) % 3
                        mask |= enable << ((4 * g + i) * width)
            data = rng.getrandbits(192) << 64 | mask
            yield from driver.issue(stream("reset", mode, data=data, address=0))
            yield from driver.issue(stream("fill", mode, data=rng.getrandbits(256)))
            yield from driver.issue(stream("pop", mode, phase % 8))
    for mask in (0x9999999999999999, 0x0909090909090909, 0x0909090909090919):
        yield from driver.issue(stream("reset", 3, data=rng.getrandbits(192) << 64 | mask, address=0))
        yield from driver.issue(stream("fill", data=rng.getrandbits(256)))
        yield from driver.issue(stream("pop", 3))


def room(driver):
    """An E5 backlog and short records make the room stall last exactly 1..4 clocks."""
    for count in range(1, 5):
        yield from driver.tick(reset=True)
        # At the tenth refill five reads have completed. Each pop freed 4 B.
        offset = max(0, 3 - count) * 4
        yield from driver.issue(stream("reset", address=offset))
        for op in (["peek"] if count == 4 else []) + ["pop"] * 12:
            yield from driver.issue(stream(op))
        yield from driver.drain()

    # Stall for pending pops with fill in E5. DCMP_UF is masked on this clock.
    yield from driver.tick(reset=True)
    for op in ["reset"] + ["peek"] * 4 + ["pop", "fill"] + ["pop"] * 4:
        yield from driver.issue(stream(op, address=0))
    yield from driver.drain()

    yield from driver.tick(reset=True)
    yield from driver.issue(stream("reset", address=0))
    for op in ["peek"] * 4 + ["pop"] * 4 + ["reset"] + ["fill"] * 4 + ["pop"]:
        yield from driver.issue(stream(op, address=0, data=0x45 if op == "reset" else 0))
    yield from driver.drain()

    # A full buffer, then seven 4-byte pops leave exactly 292 B.
    yield from driver.tick(reset=True)
    for op in ["fill"] * 11 + ["pop"] * 7 + ["fill", "reset", "peek"]:
        yield from driver.issue(stream(op, address=0, data=0x12340003 if op == "reset" else 0))


def underflow(driver):
    """A sparse mask with 60 set bits needs 68 B, but only 8 B remain."""
    for op in ("peek", "pop"):
        yield from driver.issue(stream("reset", 3, data=((1 << 60) - 1) << 192, address=24))
        yield from driver.issue(stream("pop", 3, 6))
        yield from driver.issue(stream(op, 0, 12))
        # The second read processes in E5. With pop, the next reset recovers
        # the position while the illegal-to-use data is still in flight.
        yield from driver.drain(2)
        yield from driver.issue(stream("reset", address=0, data=0x12340003))
        yield from driver.drain(6)
        yield from driver.issue(stream("pop"))
        yield from driver.drain()

    # Incomplete payload with a defined q half and a defined dp increment.
    yield from driver.issue(stream("reset", 2, address=0, data=(1 << 60) - 1))
    yield from driver.issue(stream("fill", 2))
    yield from driver.issue(stream("pop", 2, 5))

    # Exactly 68 B available before the peek.
    yield from driver.issue(stream("reset", address=28, data=0x03210102 << 224))
    yield from driver.issue(stream("fill", data=driver.rng.getrandbits(256)))
    yield from driver.issue(stream("fill", data=driver.rng.getrandbits(256)))
    yield from driver.issue(stream("peek", 1, 7))


def spacing(driver):
    """Repeat identical lines and instructions at issue distances 1 through 10."""
    rng = driver.rng
    for distance in range(1, 11):
        yield from driver.tick(reset=True)
        sequence = [stream("reset", address=0x70000, data=0x3723ab00000000000002811122334400000081),
                    stream("fill", data=0x549712), stream("peek", dst=3),
                    stream("pop", dst=5), stream("pop", 2, 7)]
        for index, packet in enumerate(sequence):
            if index:
                for _ in range(distance - 1):
                    yield from driver.issue(Packet(None), rng.randrange(3))
            yield from driver.issue(packet, rng.randint(1, 3) if index == 2 else rng.randrange(3))
        yield from driver.drain()


def restart(driver):
    """Flush full stages, then expose the first row after reset immediately."""
    for op in ["fill"] * 7 + ["reset", "pop"] + ["pop"] * 4:
        yield from driver.issue(stream(op, address=0))
    yield from driver.tick(reset=True)
    yield from driver.issue(stream("fill", data=0x876543210000001e))
    yield from driver.issue(Packet(None))
    yield from driver.issue(stream("peek"))
    yield from driver.drain(3)
    yield from driver.issue(pauses=2)    # E6 return held by an unrelated stall
    yield from driver.drain()

    # A pending reset suppresses skip even in the unknown-position window.
    yield from driver.issue(stream("reset", address=24, data=((1 << 60) - 1) << 192))
    yield from driver.issue(stream("pop", 3))
    yield from driver.issue(stream("pop"))
    yield from driver.issue(stream("reset", address=16))
    yield from driver.drain(3)
    yield from driver.issue(stream("fill"))
    for _ in range(5):
        yield from driver.tick(hold=True)
    yield from driver.tick(reset=True)


def directed(ports):
    def trace(build):
        driver = Driver(ports, random.Random(673))
        yield from driver.tick(reset=True)
        yield from build(driver)
        yield from driver.drain()

    if ENABLED:
        for build in (controls, records, sparse_patterns, room, underflow, lose_position, spacing, restart):
            yield build.__name__, trace(build)


# A point for "every" value is awarded only once the whole set has been seen.
COMMON = {
    "DCMP_ENV_RAW_1_E6": "Unconstrained early return changes on adjacent clocks",
    "DCMP_ENV_RAW_1_E7": "Unconstrained final return changes on adjacent clocks",
    "PIPE_STEP_1_ONE": "All stages occupied, one hold then advance",
    "PIPE_STEP_1_MANY": "All stages occupied, multiple holds then advance",
    "PIPE_STEP_2": "At least seven consecutive advances",
    "PIPE_STEP_3": "Alternating issued packets and empty slots",
    "PIPE_ISS_1": "No D packet issued on an advance, empty through E7",
    "PIPE_SEQ_1": "Two issued packets straddle the 15 to 0 sequence wrap",
    "PIPE_SEQ_2": "A bubble does not consume a sequence number",
    "PIPE_SEQ_3": "First issue after reset uses sequence zero",
    "PIPE_CTL_1_HELD": "Unissued D control changes during a hold",
    "PIPE_CTL_1_DRAIN": "Unissued D control changes while draining",
    "PIPE_EMPTY_1": "At least eleven consecutive bubbles drain the pipeline",
    "PIPE_EMPTY_2": "One bubble between two packets of the same kind",
    "PIPE_RST_1": "Reset with all stages occupied, then idle outputs",
    "PIPE_ENV_STEP_1": "External hold with stall low",
    "PIPE_ENV_CTL_1": "Every legal ldb control including the idle control reaches E7",
    "PIPE_ENV_OPND_1_ONE": "Operands stable for one hold, replaced after advance",
    "PIPE_ENV_OPND_1_MANY": "Operands stable for multiple holds, replaced after advance",
    "PIPE_ENV_QUIESCE_1_FOUR": "Exactly four reset clocks then release",
    "PIPE_ENV_QUIESCE_1_MORE": "More than four reset clocks then release",
}

ACTIVE = {
    "DCMP_DECODE_1": "All stream operations, unpack mnemonics and gather variants retire",
    "DCMP_DECODE_2_MIN": "Lowest destination of each register class",
    "DCMP_DECODE_2_MAX": "Highest destination of each register class",
    "DCMP_DECODE_3_GATHER": "Issued vldb.4x has no E6 or E7 write",
    "DCMP_DECODE_3_IDLE": "Issued ldb_v=0 with changing nonzero slot bits",
    "DCMP_DECODE_3_BUBBLE": "Unissued valid-looking tier2 slot becomes a bubble",
    "DCMP_UNPACK_2_CLEAR": "An expanded lane has a clear input sign bit",
    "DCMP_UNPACK_2_SET": "An expanded lane has a set input sign bit",
    "DCMP_UNPACK_3": "Dynamic sign changes from E6 to E7 with a negative lane",
    "DCMP_REFILL_3": "Bytes refilled after ring wrap appear in a complete record",
    "DCMP_SKIP_3": "Reset leaves E1 above 288 bytes, still refills and writes dp",
    "DCMP_ARRIVE_2": "Complete sparse mask read from two lines",
    "DCMP_ORDER_1": "Four adjacent pending pops wait for and consume the same line",
    "DCMP_ORDER_3": "Stream instruction held in E1 for multiple clocks, then retired",
    "DCMP_POS_1": "All 32 reset offsets followed by complete reads",
    "DCMP_POS_2": "Every compressed and sparse length followed by a read at the new position",
    "DCMP_POS_3": "Complete peek and pop on the same record",
    "DCMP_POS_4": "Adjacent complete compressed and sparse reads",
    "DCMP_STALL_MASK_2": "Other hold brings a needed line to E6 before E5 can stall",
    "DCMP_STALL_ROOM_2_HIGH": "Still above 288 after the last pending pop, skip on release",
    "DCMP_STALL_ROOM_2_LOW": "At most 288 after processing, refill on release",
    "DCMP_UF_1_EXACT": "Compressed record exactly fits",
    "DCMP_UF_1_SHORT": "Compressed record short by four bytes",
    "DCMP_UF_2_64": "Sparse read with 64 bytes available",
    "DCMP_UF_2_68": "Sparse read with 68 bytes available",
    "DCMP_UF_3": "Incomplete mask with defined E5 underflow",
    "DCMP_UF_4": "Negative level with defined E5 underflow",
    "DCMP_OF_2": "Exactly one overflowing group in a complete sparse record",
    "DCMP_OF_3": "All 32 two-bit selectors are one-hot in a .16 record",
    "DCMP_DP_1": "Pop with an unaligned dp operand",
    "DCMP_DP_2": "Consecutive pops with defined dp feedback",
    "DCMP_DP_3": "Another writer changes dp between two pops",
    "DCMP_DP_4": "Pop wraps a 20-bit dp",
    "DCMP_COMPR_1_ZERO": "Complete record with zero mask",
    "DCMP_COMPR_1_ONES": "Complete record with all bits selected",
    "DCMP_COMPR_1_MIXED": "Complete record with a nonuniform mask",
    "DCMP_COMPR_2_LINE": "Compressed payload crosses a 32-byte boundary",
    "DCMP_COMPR_2_RING": "Compressed payload crosses the end of the ring",
    "DCMP_SPARSE_3": "All eight q half destinations written with complete data",
    "DCMP_WR_1_RESET": "Reset without vector writes",
    "DCMP_WR_1_FILL": "Fill without vector writes",
    "DCMP_WR_2_PEEK": "Peek without dp write",
    "DCMP_WR_2_FILL": "Fill without dp write",
    "DCMP_SEQ_1": "Same complete stream at distances 1..10 with external holds",
    "DCMP_LEVEL_1_NEG": "Read at level -28",
    "DCMP_LEVEL_1_FULL": "Read or fill at level 320",
    "DCMP_LIVE_1": "Four consecutive local stall clocks then release",
    "DCMP_LIVE_2": "Unknown position through recovery reset and a new complete read",
    "DCMP_RST_1": "Reset interrupts stream operations in all seven stages",
    "DCMP_RST_2": "Reset interrupts a local stall",
    "DCMP_RST_3": "First issue after reset is fill, its bytes are subsequently used",
    "PIPE_ISS_2": "Valid D instruction blocked by stall, same word issued on release",
    "PIPE_WB_1_ONE": "Old dp read during a single hold of a pop, updated after advance",
    "PIPE_WB_1_MANY": "Old dp read during multiple holds of a pop, updated after advance",
    "PIPE_RBW_2": "Next pop reads the preceding pop's committed dp",
    "PIPE_STALL_1": "Local stall asserted without advancement",
    "PIPE_STALL_2": "Immediate advance when stall falls",
    "PIPE_RST_2": "Local stall interrupted by reset",
    "PIPE_ENV_STEP_2": "No advance throughout a local stall, then release",
    # Additional simultaneous events and boundary cases.
    "DCMP_UF_2_SHORT": "Sparse length 68 with level 64 still writes its mask and dp",
    "DCMP_LIVE_2_HELD": "Lost position, E1 held behind a recovering reset for five clocks",
    "DCMP_LIVE_2_STREAM": "Short-mask pop, adjacent peek/pop/fill while lost, reset and valid pop",
    "DCMP_STALL_ROOM_1_E5_FILL": "Room stall while E5 holds a fill, with compr_uf unspecified",
    "DCMP_DP_2_TRIPLE": "E5 underflow, E6 dp write and E7 vector write coincide",
    "DCMP_ARRIVE_2_RING": "The two halves of a sparse mask straddle byte 320",
    "DCMP_ORDER_2_HELD": "An older pop processes on an externally held clock",
    "DCMP_UF_3_RECOVER": "First complete pop after recovery writes data and dp",
    "DCMP_STALL_ROOM_1_REUSE": "Issue another stream instruction on the room release clock",
    "DCMP_SPARSE_2_PARTIAL": "Low-only and high-only bytes in a non-overflowing .16 group",
    "DCMP_ENV_RAW_1_FORWARD": "E6 refill remains stable through repeated holds and E7",
    "DCMP_UNPACK_3_ALIAS": "Vunpack reads a half of its own destination",
}


def variants(prefix, suffixes, description):
    for suffix in suffixes:
        ACTIVE[f"{prefix}_{suffix}"] = description.format(suffix)


variants("DCMP_UNPACK_1", [f"{src}_{width}_{sgn}_{cr}" for src in ("LD", "RU")
                          for width in (4, 8) for sgn in range(2) for cr in range(2)],
         "Unpack source, lane width, sgn and E7 sign control = {}")
variants("DCMP_REFILL_1", ("RESET", "FILL", "PEEK", "POP"), "Read a line supplied by {}")
variants("DCMP_REFILL_2", (288, 320), "Refill decision at final level {}")
variants("DCMP_SKIP_1", (288, 292), "E1 room check at {} bytes, no pending work")
variants("DCMP_SKIP_2", range(2, 6), "Pending reset in E{} overrides an otherwise full buffer")
variants("DCMP_ARRIVE_1", ("E6", "E7", "OLDER"), "Last mask byte obtained from {}")
variants("DCMP_ORDER_2", range(1, 6), "Process a complete read in E{}")
variants("DCMP_STALL_MASK_1", ("PEEK", "POP"), "Immediate {} waits for E6 refill")
variants("DCMP_STALL_ROOM_1", range(1, 5), "Wait for space for exactly {} clocks")
variants("DCMP_OF_1", (4, 8, 16), "Observed overflow on a complete .{} record")
variants("DCMP_SPARSE_1", (4, 8, 16), "Complete .{} result with payload and mask")
variants("DCMP_SPARSE_2", range(5), "Every placement of {} selected elements in every group and mode")
variants("DCMP_POS_2_COUNT", range(60, 65), "Sparse popcount {} and next record after pop")
variants("PIPE_OPND_HOLD_1", ("ADDR", "DP", "RU", "SIGN"), "Multiple holds of a used {} operand")

OFF = {
    "DCMP_ENV_OFF_1": "Tier2 disabled, ldb_v low, other inputs vary",
    "DCMP_OFF_1": "All defined outputs inactive on every clock after first reset",
}
POINTS = COMMON | (ACTIVE if ENABLED else OFF)
EXCLUDED = {
    "PIPE_RBW_1": "Only the ldb slot executes here, no second slot reads its destination.",
    "PIPE_YOUNGEST_1": "E6 writes dp, E7 writes vectors. No common destination or arbitration.",
    **{name: "No external transactions or idle/quiesce pins (pipeline sections 4, 6, 7)."
       for name in ("PIPE_ONCE_1", "PIPE_ONCE_2", "PIPE_ONCE_3", "PIPE_NO_SPEC_1",
                    "PIPE_IDLE_1", "PIPE_IDLE_2", "PIPE_QUIESCE_1", "PIPE_QUIESCE_2",
                    "PIPE_QUIESCE_3")},
}
if ENABLED:
    EXCLUDED.update({name: "Only applicable with TIER2=0." for name in OFF})
else:
    for name in ACTIVE:
        parts = name.split("_")
        point = "_".join(parts[:next(i for i, part in enumerate(parts) if part.isdigit()) + 1])
        if not any(n == point or n.startswith(point + "_") for n in COMMON):
            EXCLUDED[point] = "DCMP_ENV_OFF excludes active ldb instructions and DCMP_OFF forbids stalls."


def quiet(outputs):
    return (not outputs["stall_o"] and not outputs["skip_o"] and not any(outputs["flag_o"].values())
            and not any(outputs[n]["we"] for n in ("vwr_b_o", "qwr_o", "dp_wr_o")))


def pipe_coverage(cycles, hit):
    """Check observable issue/hold sequences. A reset flushes the whole window."""
    occupied = [False] * 7
    prev = None
    last_seq = None
    advances = bubbles = holds = stalls = resets = alternating = 0
    last_issue = None
    changed = None
    pending_reset = set()
    inactive = True
    off_inputs = set()
    for c in cycles:
        i, o = c["in"], c["out"]
        pipe, slot = i["pipe_i"], i["t2_i"]
        step, issued = pipe["step"], pipe["iss"]
        if prev:
            if quiet(o):
                for point in pending_reset:
                    hit(point)
            pending_reset.clear()
            inactive &= quiet(o)
        if not i["rst_n"]:
            if all(occupied):
                pending_reset.add("PIPE_RST_1")
            if ENABLED and prev and (o["stall_o"] or stalls):
                pending_reset.update(("PIPE_RST_2", "DCMP_RST_2"))
            resets += 1
            occupied = [False] * 7
            advances = bubbles = holds = stalls = alternating = 0
            last_seq = last_issue = changed = None
            prev = c
            continue
        if resets >= 4:
            hit("PIPE_ENV_QUIESCE_1_FOUR" if resets == 4 else "PIPE_ENV_QUIESCE_1_MORE")
        resets = 0
        if not ENABLED and not slot["ldb_v"]:
            off_inputs.add((i["addr_i"], i["raw_b_i"], slot["ldb"]))
        if changed:
            length, old = changed
            if all(i[n] != old[n] for n in OPERANDS):
                hit("PIPE_ENV_OPND_1_ONE" if length == 1 else "PIPE_ENV_OPND_1_MANY")
            changed = None
        if prev and prev["in"]["rst_n"]:
            before = prev["in"]
            if not issued and slot != before["t2_i"] and slot["ldb_v"] == ENABLED:
                if not step:
                    hit("PIPE_CTL_1_HELD")
                elif any(occupied):
                    hit("PIPE_CTL_1_DRAIN")
            if stalls and step and issued and slot["ldb_v"] and before["t2_i"]["ldb_v"]:
                if slot["ldb"] == before["t2_i"]["ldb"]:
                    hit("PIPE_ISS_2")
        prev = c
        if o["stall_o"] and not step:
            stalls += 1
            hit("PIPE_STALL_1")
        elif stalls:
            if not o["stall_o"]:
                hit("PIPE_ENV_STEP_2")
                if step:
                    hit("PIPE_STALL_2")
                if stalls == 4:
                    hit("DCMP_LIVE_1")
            stalls = 0
        if not step:
            if not o["stall_o"]:
                hit("PIPE_ENV_STEP_1")
            advances = 0
            holds += 1
            continue
        if holds:
            if all(occupied):
                hit("PIPE_STEP_1_ONE" if holds == 1 else "PIPE_STEP_1_MANY")
            # PIPE_ENV_OPND has checked every pair up to and including this edge.
            changed = holds, i
        holds = 0
        advances += 1
        if advances >= 7:
            hit("PIPE_STEP_2")
        alternating = alternating + 1 if issued != last_issue else 1
        if alternating >= 5:
            hit("PIPE_STEP_3")
        last_issue = issued
        if issued:
            if pipe["seq"] == 0 and last_seq is None:
                hit("PIPE_SEQ_3")
            if pipe["seq"] == 0 and last_seq == 15:
                hit("PIPE_SEQ_1")
            if bubbles and last_seq is not None and pipe["seq"] == (last_seq + 1) % 16:
                hit("PIPE_SEQ_2")
            last_seq = pipe["seq"]
        bubbles = 0 if issued else bubbles + 1
        if bubbles >= 11 and quiet(o):
            hit("PIPE_EMPTY_1")
        occupied = [issued] + occupied[:-1]
    if not ENABLED:
        if inactive and len(off_inputs) >= 2:
            hit("DCMP_OFF_1")
        if len(off_inputs) >= 32:
            hit("DCMP_ENV_OFF_1")


@dataclass
class Flight:
    """Port observations carried to E7. Discarded on an intervening core reset."""
    issued: bool
    word: int | None
    index: int
    idle_bits: int
    points: set = field(default_factory=set)
    stage: int | None = None
    arrival: str | None = None
    waiting: int | None = None
    dp: int | None = None
    write: int | None = None
    sign: int | None = None
    uf: int | None = None
    overflow: int | None = None
    recovered: bool = False
    lost_at_e1: bool = False


class Coverage:
    """Replay only input and output samples. No stimulus labels or driver state."""

    def __init__(self, hit):
        self.hit = hit
        self.words = set()
        self.destinations = set()
        self.offsets = set()
        self.lengths = set()
        self.patterns = set()
        self.qdest = set()
        self.sequences = {}
        self.state = Pipeline()
        self.last_idle = None
        self.reset_full = False
        self.clear()

    def clear(self):
        self.flights = [None] * 8
        self.prior = []
        self.index = self.held = self.room = self.local = 0
        self.unknown_holds = 0
        self.chain = []
        self.free = {}
        self.lines = {}
        self.position = 0
        self.last_read = self.last_pop = self.reset_addr = None
        self.recovered = False
        self.lost_ops = None
        self.recovered_burst = False
        self.pending_dp = None
        self.external = 0
        self.sequence = []

    def raw(self, inputs):
        e = self.state.e
        early = self.state.held and e[6] and e[6].line is not None
        final = e[7] and (e[7].line is not None or e[7].op == "vldb.unpack")
        for name, valid, stage in (("raw_b6_i", early, 6), ("raw_b_i", final, 7)):
            if valid:
                self.free.pop(name, None)
            else:
                if name in self.free and inputs[name] != self.free[name]:
                    self.hit(f"DCMP_ENV_RAW_1_E{stage}")
                self.free[name] = inputs[name]

    def observe(self, inputs, outputs):
        """Sample simultaneous events before the edge, then identify the serviced stage."""
        state, f = self.state, self.flights
        e = state.e
        if self.reset_full and quiet(outputs):
            self.hit("DCMP_RST_1")
        self.reset_full = False
        if not inputs["rst_n"]:
            self.reset_full = all(x and x.op in OPS for x in e[1:])
            state.clear()
            self.clear()
            return

        pipe = inputs["pipe_i"]
        step, stall, skip = pipe["step"], outputs["stall_o"], outputs["skip_o"]
        self.raw(inputs)
        if self.pending_dp:
            value, held = self.pending_dp
            if inputs["dp_i"] == value:
                self.hit("PIPE_WB_1_ONE" if held == 1 else "PIPE_WB_1_MANY")
            self.pending_dp = None
        if not step and not stall:
            self.external += 1
        first = e[1]
        if (state.unknown and not step and not skip and first and first.op in ("fill", "peek", "pop")
                and any(x and x.op == "reset" for x in e[2:6])):
            self.unknown_holds += 1
            if self.unknown_holds >= 5:
                self.hit("DCMP_LIVE_2_HELD")
        else:
            self.unknown_holds = 0
        if first and first.op in OPS:
            notes = f[1].points
            if step and state.unknown and state.read is None:
                f[1].lost_at_e1 = True
            level = state.write - state.read if state.read is not None else None
            if level is not None and level > 288 and not skip:
                if first.op == "reset" and step:
                    notes.add("DCMP_SKIP_3")
                elif first.op != "reset":
                    for k in range(2, 6):
                        if e[k] and e[k].op == "reset" and e[k].pending:
                            notes.add(f"DCMP_SKIP_2_{k}")
            if first.op != "reset" and not state.unknown:
                if step and level in (288, 292) and not any(y and y.pending for y in e[2:6]):
                    notes.add(f"DCMP_SKIP_1_{level}")
                if stall and skip and state.pending("pop"):
                    self.room += 1
                    if e[5] and e[5].op == "fill":
                        notes.add("DCMP_STALL_ROOM_1_E5_FILL")
                elif self.room and not stall:
                    notes.add(f"DCMP_STALL_ROOM_1_{self.room}")
                    notes.add("DCMP_STALL_ROOM_2_HIGH" if skip else "DCMP_STALL_ROOM_2_LOW")
                    slot = inputs["t2_i"]
                    if step and pipe["iss"] and slot["ldb_v"]:
                        issued = decode(slot["ldb"])
                        if issued and issued.op in OPS:
                            notes.add("DCMP_STALL_ROOM_1_REUSE")
                    self.room = 0
            if self.held >= 2 and step:
                notes.add("DCMP_ORDER_3")
                if first.op == "reset":
                    notes.add("PIPE_OPND_HOLD_1_ADDR")

        if e[5] and e[5].reading and not state.unknown:
            if stall and e[5].pending and state.inspect(e[5], state.arrivals(inputs)) is None:
                if e[6] and e[6].line is not None and not state.held:
                    f[5].waiting = e[6].line
                    if all(x and x.op == "pop" and x.pending for x in e[2:6]):
                        for k in range(2, 6):
                            f[k].waiting = e[6].line
            if not stall and step:
                f[5].uf = outputs["flag_o"]["compr_uf"]

        if e[6]:
            if self.held >= 2 and e[6].line is not None:
                f[6].points.add("DCMP_ENV_RAW_1_FORWARD")
            if step:
                f[6].sign = inputs["unpack_sign_i"]
                f[6].dp = inputs["dp_i"]
                f[6].overflow = outputs["flag_o"]["sparse_of"]
                write = outputs["dp_wr_o"]
                if write["we"]:
                    f[6].write = write["data"]
                    if e[6].op == "pop" and e[6].record.mask is not None:
                        if self.held >= 2:
                            f[6].points.add("PIPE_OPND_HOLD_1_DP")
                        if self.held and write["data"] != inputs["dp_i"]:
                            self.pending_dp = write["data"], self.held
                        if outputs["flag_o"]["compr_uf"] and outputs["vwr_b_o"]["we"] and f[5].uf:
                            f[6].points.add("DCMP_DP_2_TRIPLE")
                elif e[6].op in ("fill", "peek"):
                    f[6].points.add("DCMP_WR_2_" + e[6].op.upper())

        was_unknown = state.unknown
        stage = state.advance(inputs, skip)
        if stage:
            inst, obs = e[stage], f[stage]
            obs.stage = stage
            if inst.reading and inst.record.mask is not None:
                last = (inst.record.start + inst.mask_bytes - 1) & ~31
                obs.arrival = "OLDER"
                for k in (6, 7):
                    if e[k] and e[k].line == last:
                        obs.arrival = f"E{k}"
                if obs.arrival == "E6" and not self.local and stage < 5:
                    obs.points.add("DCMP_STALL_MASK_2")
                if not step and not stall and inst.op == "pop":
                    obs.points.add("DCMP_ORDER_2_HELD")
        if was_unknown and not state.unknown:
            f[5].recovered = True
        self.local = self.local + 1 if stall else 0
        if not step:
            self.held += 1
            return
        if f[7]:
            self.retire(e[7], f[7], inputs, outputs)
        self.held = 0
        slot = inputs["t2_i"]
        word = slot["ldb"] if pipe["iss"] and slot["ldb_v"] else None
        issued = Flight(pipe["iss"], word, self.index, slot["ldb"])
        if not pipe["iss"] and slot["ldb_v"] and valid_ldb(slot["ldb"]):
            issued.points.add("DCMP_DECODE_3_BUBBLE")
        self.index += 1
        self.flights = [None, issued] + f[1:7]

    def retire(self, inst, obs, inputs, outputs):
        """Only a packet observed through its last write stage earns these points."""
        if not inst or inst.op not in OPS:
            self.lost_ops = None
        for point in obs.points:
            self.hit(point)
        kind = inst.op if inst else "idle"
        if not obs.issued:
            self.sequence = []
            if not outputs["vwr_b_o"]["we"] and not outputs["qwr_o"]["we"]:
                self.hit("PIPE_ISS_1")
            kind = None
        elif obs.word is None:
            if ENABLED and obs.idle_bits and self.last_idle not in (None, obs.idle_bits):
                self.hit("DCMP_DECODE_3_IDLE")
            self.last_idle = obs.idle_bits
            self.words.add(None)
        else:
            self.words.add(obs.word)
            if not inst:
                self.hit("DCMP_DECODE_3_GATHER")
            elif inst.op not in OPS:
                self.unpack(inst, obs, inputs)
            else:
                self.stream(inst, obs, inputs, outputs)
        if kind and (not ENABLED or kind != "idle") and self.prior == [kind, None]:
            self.hit("PIPE_EMPTY_2")
        self.prior = self.prior[-1:] + [kind]

    def unpack(self, inst, obs, inputs):
        load = inst.op == "vldb.unpack"
        src = "LD" if load else "RU"
        bits = inputs["raw_b_i" if load else "ru_i"]
        sign = inputs["unpack_sign_i"]
        width = 8 if inst.wide else 4
        signs = {bits >> k & 1 for k in range(width - 1, 256, width)}
        self.destinations.add((src, inst.dst))
        if 0 in signs:
            self.hit("DCMP_UNPACK_2_CLEAR")
        if 1 in signs:
            self.hit("DCMP_UNPACK_2_SET")
            self.hit(f"DCMP_UNPACK_1_{src}_{width}_{inst.signed}_{sign}")
            if not inst.signed and obs.sign != sign:
                self.hit("DCMP_UNPACK_3")
        if not load and obs.word >> 12 == inst.dst:
            self.hit("DCMP_UNPACK_3_ALIAS")
        if self.held >= 2:
            if not load:
                self.hit("PIPE_OPND_HOLD_1_RU")
            if not inst.signed:
                self.hit("PIPE_OPND_HOLD_1_SIGN")

    def stream(self, inst, obs, inputs, outputs):
        """Track L(Y) in order at retirement, separately from the E1 W-R test."""
        rec = inst.record
        if inst.line is not None:
            self.lines[inst.line] = (inst.op, obs.index)
        if inst.op == "reset":
            self.position = rec.start
            self.last_read = self.last_pop = None
            self.reset_addr = inst.address
            self.recovered = obs.recovered
            self.recovered_burst = (obs.recovered and obs.write == inst.address and
                                    self.lost_ops == {"peek", "pop", "fill"})
            self.lost_ops = None
            self.sequence = []
        elif self.position is not None:
            level = inst.before - self.position
            if level in (288, 320) and (inst.line is None) == (level > 288):
                self.hit(f"DCMP_REFILL_2_{level}")
                if level == 320:
                    self.hit("DCMP_LEVEL_1_FULL")
        # At retirement all defined writes of the intervening operations have
        # been checked. A bubble or another instruction breaks the burst.
        if inst.op == "pop" and rec.level is not None and rec.mask is None:
            self.lost_ops = set()
        elif self.lost_ops is not None:
            if obs.lost_at_e1:
                self.lost_ops.add(inst.op)
            else:
                self.lost_ops = None
        if inst.reading:
            self.read(inst, obs, outputs)
            if inst.op == "pop":
                self.position = rec.start + rec.length if rec.length is not None else None
        elif not outputs["vwr_b_o"]["we"] and not outputs["qwr_o"]["we"]:
            self.hit("DCMP_WR_1_" + inst.op.upper())
        self.spacing(inst, obs, inputs)

    def spacing(self, inst, obs, inputs):
        """Match equal input sequences in a single trace, allowing different issue gaps."""
        if inst.reading and (not inst.record.complete or (inst.mode and inst.record.mask.bit_count() > 60)):
            self.sequence = []
            return
        if inst.op != "reset" and not self.sequence:
            return
        line = inputs["raw_b_i"] if inst.line is not None else None
        item = (obs.word, inst.address, line, obs.dp if inst.op == "pop" else None)
        self.sequence.append((obs.index, item))
        if len(self.sequence) != 5:
            return
        indices, signature = zip(*self.sequence)
        gaps = {b - a for a, b in zip(indices, indices[1:])}
        if len(gaps) == 1 and self.external:
            distances = self.sequences.setdefault(signature, set())
            distances.update(gaps)
            if distances.issuperset(range(1, 11)):
                self.hit("DCMP_SEQ_1")
        self.sequence = []

    def read(self, inst, obs, outputs):
        rec = inst.record
        if rec.level is None:
            return
        if obs.uf is not None:
            if rec.mask is None and obs.uf:
                self.hit("DCMP_UF_3")
            if rec.level < 0 and obs.uf:
                self.hit("DCMP_UF_4")
                if rec.level == -28:
                    self.hit("DCMP_LEVEL_1_NEG")
            if inst.mode and rec.level in (64, 68):
                self.hit(f"DCMP_UF_2_{rec.level}")
                if (rec.level == 64 and rec.length == 68 and obs.uf and obs.write is not None
                        and outputs["qwr_o"]["we"]):
                    self.hit("DCMP_UF_2_SHORT")
            if not inst.mode and rec.mask is not None:
                if rec.level == rec.length:
                    self.hit("DCMP_UF_1_EXACT")
                if rec.level == rec.length - 4:
                    self.hit("DCMP_UF_1_SHORT")
        if rec.mask is None:
            return
        if inst.op == "pop" and obs.write is not None:
            if obs.dp & 3:
                self.hit("DCMP_DP_1")
            if obs.write < obs.dp:
                self.hit("DCMP_DP_4")
            if self.last_pop:
                index, data = self.last_pop
                if index + 1 == obs.index and obs.dp == data:
                    self.hit("DCMP_DP_2")
                    self.hit("PIPE_RBW_2")
                if index + 1 < obs.index and obs.dp != data:
                    self.hit("DCMP_DP_3")
            self.last_pop = obs.index, obs.write
        if not rec.complete:
            self.last_read = None
            return
        self.hit(f"DCMP_ORDER_2_{obs.stage}")
        self.hit("DCMP_ARRIVE_1_" + obs.arrival)
        line = rec.start & ~31
        end = rec.start + rec.length - 1
        if obs.waiting is not None and obs.waiting == (rec.start + inst.mask_bytes - 1) & ~31:
            if obs.arrival == "E6" and self.lines[obs.waiting][1] == obs.index - 1:
                self.hit("DCMP_STALL_MASK_1_" + inst.op.upper())
        if inst.op == "pop" and obs.waiting == line and not inst.mode:
            chain = self.chain if self.last_read and self.last_read[0] + 1 == obs.index else []
            self.chain = (chain + [line])[-4:]
            if self.chain == [line] * 4:
                self.hit("DCMP_ORDER_1")
        else:
            self.chain = []
        if self.last_read:
            index, prior = self.last_read
            if prior.op == "pop" and rec.start == prior.record.start + prior.record.length:
                self.lengths.add((bool(prior.mode), prior.record.length))
                count = prior.record.mask.bit_count()
                if prior.mode and count >= 60:
                    self.hit(f"DCMP_POS_2_COUNT_{count}")
            if index + 1 == obs.index:
                if bool(inst.mode) != bool(prior.mode):
                    self.hit("DCMP_POS_4")
                if (prior.op == "peek" and inst.op == "pop" and prior.mode == inst.mode
                        and rec.start == prior.record.start):
                    self.hit("DCMP_POS_3")
        self.last_read = obs.index, inst
        if self.reset_addr is not None:
            self.offsets.add(self.reset_addr & 31)
            self.reset_addr = None
        if self.recovered:
            self.hit("DCMP_LIVE_2")
            if inst.op == "pop" and obs.write is not None:
                self.hit("DCMP_UF_3_RECOVER")
                if self.recovered_burst and outputs["vwr_b_o"]["we"] and not inst.mode:
                    self.hit("DCMP_LIVE_2_STREAM")
            self.recovered = False

        if inst.mode:
            self.sparse(inst, obs, outputs)
            if rec.mask.bit_count() > 60:
                return
        else:
            self.destinations.add(("W", inst.dst))
            kind = "ZERO" if rec.mask == 0 else "ONES" if rec.mask == 0xffffffff else "MIXED"
            self.hit("DCMP_COMPR_1_" + kind)
            if end // 32 != rec.start // 32:
                self.hit("DCMP_COMPR_2_LINE")
            if end // 320 != rec.start // 320:
                self.hit("DCMP_COMPR_2_RING")
        # A line containing only padding or unused payload is not observable.
        for base in range(line, rec.start + inst.mask_bytes, 32):
            op, index = self.lines[base]
            self.hit("DCMP_REFILL_1_" + op.upper())
            if base >= 320:
                self.hit("DCMP_REFILL_3")
            if op == "fill" and index == 0:
                self.hit("DCMP_RST_3")

    def sparse(self, inst, obs, outputs):
        rec = inst.record
        width = 1 << (inst.mode + 1)
        if rec.start % 32 == 28:
            self.hit("DCMP_ARRIVE_2")
            if rec.start % 320 == 316:
                self.hit("DCMP_ARRIVE_2_RING")
        if obs.overflow:
            self.hit(f"DCMP_OF_1_{width}")
        if rec.mask.bit_count() > 60:
            return
        sels = list(groups(inst.mode, rec.mask))
        if obs.overflow and sum(sum(bool(x) for x in g) > 2 for g in sels) == 1:
            self.hit("DCMP_OF_2")
        if width == 16:
            if all(x in (1, 2) for g in sels for x in g):
                self.hit("DCMP_OF_3")
            if any(sorted(g) == [0, 0, 1, 2] for g in sels):
                self.hit("DCMP_SPARSE_2_PARTIAL")
        for n, g in enumerate(sels):
            select = sum(bool(x) << i for i, x in enumerate(g))
            self.patterns.add((inst.mode, n, select))
        if outputs["vwr_b_o"]["data"] and outputs["qwr_o"]["we"]:
            self.hit(f"DCMP_SPARSE_1_{width}")
            self.destinations.add(("Q", inst.dst))
            self.qdest.add(inst.dst)

    def finish(self):
        if not ENABLED:
            if None in self.words:
                self.hit("PIPE_ENV_CTL_1")
            return
        legal = {w for w in range(65536) if valid_ldb(w)}
        if self.words >= legal:
            self.hit("DCMP_DECODE_1")
            if None in self.words:
                self.hit("PIPE_ENV_CTL_1")
        for size, values in (("MIN", (0, 0, 0, 0)), ("MAX", (11, 11, 23, 7))):
            if self.destinations.issuperset(zip(("LD", "RU", "W", "Q"), values)):
                self.hit("DCMP_DECODE_2_" + size)
        if len(self.offsets) == 32:
            self.hit("DCMP_POS_1")
        if len(self.lengths) == 9 + 16:
            self.hit("DCMP_POS_2")
        if len(self.qdest) == 8:
            self.hit("DCMP_SPARSE_3")
        for count in range(5):
            if all((mode, g, pattern) in self.patterns for mode in (1, 2, 3)
                   for g in range(8 if mode == 3 else 16)
                   for pattern in range(16) if pattern.bit_count() == count):
                self.hit(f"DCMP_SPARSE_2_{count}")


def sample(cycles, hit):
    pipe_coverage(cycles, hit)
    coverage = Coverage(hit)
    for cycle in cycles:
        coverage.observe(cycle["in"], cycle["out"])
    coverage.finish()
