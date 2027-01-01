"""Packet stimulus, register feedback and pin-level coverage for ct_mov."""

import random
from dataclasses import dataclass

from ct_mov_env import DESTINATIONS, MOVA_DESTINATIONS, SOURCES
from ct_mov_model import (ADD, CNTR, CR, CR_FIELDS, DJ, IMM, M, NOP, R, REG,
                          S, SPC, SR, SR_FIELDS, WORD, ZOL_FIELDS, operand)


def reg(cls, idx):
    return dict(cls=cls, idx=idx)


def r(idx):
    return reg(R, idx)


def choose_reg(rng, choices):
    cls = rng.choice(tuple(choices))
    return reg(cls, rng.choice(choices[cls]))


def word(rng):
    if rng.random() < 0.25:
        return rng.choice((0, 1, WORD, WORD - 1, 0x7fffffff, 0x80000000, 0x80000, 0xfffff))
    return rng.getrandbits(32)


def immediate(rng, width):
    half = 1 << (width - 1)
    if rng.random() < 0.35:
        return rng.choice((-half, half - 1, -1, 0, 1))
    return rng.randrange(-half, half)


@dataclass
class Packet:
    """Only used fields travel with the packet. None in the pipe means a bubble."""
    mv: dict
    mova: dict = None
    vector: tuple = ()


def move(src, dst, delay=0):
    return Packet(dict(op=REG, src=src, dst=dst, dly=delay))


def load(dst, imm):
    return Packet(dict(op=IMM, dst=dst, imm=imm & WORD))


def counter(idx):
    return Packet(dict(op=CNTR, dst=r(idx)))


def vector(dst, low, high=None):
    lanes = [(dst, low)]
    if high is not None:
        lanes.append((r(dst["idx"] + 1), high))
    return Packet(dict(op=NOP), vector=tuple(lanes))


def mova(dst, imm):
    return dict(valid=1, dst=dst, imm=imm & 0x7ff)


def scalar_value(src, data):
    """RFS_EXT after truncation to the destination width."""
    if src["cls"] == R:
        return data
    if src["cls"] == S:
        return data & 63
    value = data & 0xfffff
    if src["cls"] in (M, DJ) and value & 0x80000:
        value |= 0xfff00000
    return value


class Registers:
    """Visible register inputs, with actual DUT writes taking effect on the next step."""

    def __init__(self, ports, rng):
        self.ports, self.rng = ports, rng
        self.scalar = {}
        self.current = {name: ports.random(ports.inputs[name], rng)
                        for name in ("cr_i", "sr_i", "zol_i", "core_id_i")}
        self.widths = {f["name"]: f["width"] for kind in ("ct_cr_t", "ct_sr_t", "ct_zol_t")
                       for f in ports.types[kind]["fields"]}

    def read(self, src):
        key = src["cls"], src["idx"]
        if key not in self.scalar:
            self.scalar[key] = scalar_value(src, word(self.rng))
        return self.scalar[key]

    def write(self, dst, value):
        cls, idx = dst["cls"], dst["idx"]
        if cls == CR:
            name, field = "cr_i", CR_FIELDS[idx]
        elif cls == SR:
            if idx == 7:
                self.current["sr_i"].update(ss0_last=value & 1, ss0_ok=value >> 1 & 1)
                return
            name, field = "sr_i", SR_FIELDS[idx]
        elif cls == SPC and idx in ZOL_FIELDS:
            name, field = "zol_i", ZOL_FIELDS[idx]
        else:
            self.scalar[cls, idx] = scalar_value(dst, value)
            return
        self.current[name][field] = value & ((1 << self.widths[field]) - 1)

    def commit(self, outputs):
        # RFS_CROSS. Apply older writes first so the youngest one survives.
        writes = [outputs[name] for name in ("wr_o", "wrh_o", "mova_o")]
        for lane in sorted((w for w in writes if w["we"]), key=lambda w: -w["stg"]):
            self.write(lane["dst"], lane["data"])


class Driver:
    """Drive D, E1 and E2 from one packet stream. Receive the pin values at each yield."""

    def __init__(self, ports, rng):
        self.ports, self.rng = ports, rng
        self.regs = Registers(ports, rng)
        self.seq = 0
        self.e1 = self.e2 = None
        self.timer = rng.getrandbits(64)

    def noise(self, name):
        # Invalid controls can even contain reserved enum encodings.
        item = self.ports.inputs[name]
        return self.ports.unpack(item, self.rng.getrandbits(self.ports.width(item)))

    def beat(self, packet=None, *, step=True, reset=False):
        issue = step and packet is not None
        pipe = dict(step=int(step), iss=int(issue),
                    seq=self.seq if issue else self.rng.getrandbits(4))
        ctl, aux = self.noise("ctl_i"), self.noise("mova_i")
        if issue:
            ctl.update(packet.mv)
            aux.update(packet.mova or dict(valid=0))

        vx = self.noise("vx_i")
        for lane in vx:
            lane["we"] = 0
        if self.e2:
            for lane, (dst, data) in zip(vx, self.e2.vector):
                lane.update(we=1, dst=dst, data=data, stg=2)

        src = self.rng.getrandbits(32)
        if self.e1 and self.e1.mv["op"] in (REG, ADD):
            address = self.e1.mv["src"]
            if address["cls"] < SPC or (address["cls"] == SPC and address["idx"] in (2, 4, 12)):
                src = self.regs.read(address)

        # Snapshot the live fields before any write can change the record.
        fields = {k: v.copy() if isinstance(v, dict) else v for k, v in self.regs.current.items()}
        outputs = yield dict(rst_n=int(not reset), pipe_i=pipe, ctl_i=ctl, mova_i=aux,
                             src_i=src, cntr_i=self.timer, vx_i=vx, **fields)
        self.timer = (self.timer + 1) & ((1 << 64) - 1)
        if reset:
            self.e1 = self.e2 = None
            self.seq = 0
            self.regs = Registers(self.ports, self.rng)
        elif step:
            self.regs.commit(outputs)
            self.e2, self.e1 = self.e1, packet
            self.seq = (self.seq + int(issue)) & 15

    def drain(self, cycles=7):
        for _ in range(cycles):
            yield from self.beat()


def random_packet(driver, reg_rate, vector_rate, mova_rate):
    rng = driver.rng
    previous = driver.e1.mv.get("dst") if driver.e1 else None
    if rng.random() < vector_rate:
        if rng.getrandbits(1):
            packet = vector(r(2 * rng.randrange(16)), word(rng), word(rng))
        else:
            packet = vector(choose_reg(rng, DESTINATIONS), word(rng))
    elif rng.random() < reg_rate:
        delay = rng.choice((0, 0, 0, 1, 2, 3, 4, 5, 6))
        dst = r(rng.randrange(32)) if delay else choose_reg(rng, DESTINATIONS)
        if previous and rng.random() < 0.22:
            src = previous
        elif rng.random() < 0.42:
            src = choose_reg(rng, {k: SOURCES[k] for k in (CR, SR, SPC)})
        else:
            src = choose_reg(rng, SOURCES)
        packet = move(src, dst, delay)
    else:
        op = rng.choice((NOP, IMM, IMM, ADD, ADD, CNTR, CNTR))
        dst = choose_reg(rng, DESTINATIONS)
        if op == IMM:
            packet = load(dst, immediate(rng, rng.choice((10, 32))))
        elif op == ADD:
            src = r(rng.randrange(32))
            if previous and previous["cls"] == R and rng.getrandbits(1):
                src = previous
            packet = Packet(dict(op=ADD, src=src, dst=dst, imm=immediate(rng, 6) & WORD))
        elif op == CNTR:
            packet = counter(rng.randrange(16, 32, 2))
        else:
            packet = Packet(dict(op=NOP))

    if rng.random() < mova_rate:
        dst = choose_reg(rng, MOVA_DESTINATIONS)
        src = packet.mv.get("src")
        if src and src["cls"] < S and rng.random() < 0.3:
            dst = src
        packet.mova = mova(dst, immediate(rng, 11))
    return packet


def random_trace(ports, rng):
    """Independent traffic, advance and operation mixes. A reset can interrupt any packet."""
    driver = Driver(ports, rng)
    yield from driver.beat(reset=True)
    resetting = 0
    for t in range(12000):
        if t % 83 == 0:
            step_rate = rng.choice((0.32, 0.62, 0.85, 0.96, 1.0))
        if t % 109 == 0:
            issue_rate = rng.choice((0.03, 0.45, 0.85, 1.0, 1.0))
        if t % 67 == 0:
            reg_rate = rng.choice((0.25, 0.55, 0.85, 1.0))
        if t % 73 == 0:
            vector_rate = rng.choice((0, 0.1, 0.25, 0.45))
        if t % 97 == 0:
            mova_rate = rng.choice((0.15, 0.5, 0.9))

        if not resetting and rng.random() < 0.012:
            resetting = rng.choice((1, 1, 2, 4, 5, 8))
        step = rng.random() < step_rate
        packet = None
        if step and rng.random() < issue_rate:
            packet = random_packet(driver, reg_rate, vector_rate, mova_rate)
        yield from driver.beat(packet, step=step, reset=bool(resetting))
        if resetting:
            resetting -= 1
            if not resetting and rng.random() < 0.4:
                driver.timer = rng.getrandbits(32) << 32 | (WORD - rng.randrange(64))
    yield from driver.drain(12)


CLASSES = ("R", "P", "M", "DN", "DJ", "DC", "S", "SPC", "CR", "SR")
OPS = ("NOP", "REG", "IMM", "ADD", "CNTR")
SPECIAL = {0: "LS", 6: "CORE_ID", 8: "LE", 10: "LC"}
RF_SPECIAL = {2: "DP", 4: "LR", 12: "SP"}
LIMITS = {
    IMM: {0xfffffe00: "I10_MIN", 511: "I10_MAX", 0x80000000: "I32_MIN", 0x7fffffff: "I32_MAX",
          0: "ZERO", WORD: "ONES"},
    ADD: {0xffffffe0: "I6_MIN", 31: "I6_MAX"},
}

POINTS = {
    "MOV_ENV_VX_1_NONE": "A real E2 packet with no vector write and idle shared ports",
    "MOV_ENV_VX_1_ONE": "A single E2 vector result wins the shared port",
    "MOV_ENV_VX_1_PAIR": "Both E2 vector results reach the shared ports together",
    "MOV_SRC_1_RF": "A nonzero general register reaches the output",
    "MOV_SRC_2": "Read the result of a write on the immediately preceding clock",
    "MOV_VAL_2": "Adding a positive immediate carries out of bit 31",
    "MOV_STAGE_2": "Read a changed source again before the delayed write of its old value",
    "MOV_PAIR_1_R16": "Timer write to r17:r16",
    "MOV_PAIR_1_R30": "Timer write to r31:r30",
    "MOV_CNTR_1": "Both halves follow the timer over several stalls and the release",
    "MOV_CNTR_2": "Observe the low word wrap and the high word increment on the ports",
    "MOV_PORT_2": "All seven scalar stages compete and E1 wins",
    "MOV_PORT_3_WIN": "The vector write at E2 wins against an older write",
    "MOV_PORT_3_LOSE": "E1 defeats the E2 vector write",
    "MOV_CONFLICT_1": "Competing writes held with conflict low, then reported on advance",
    "MOV_CONFLICT_2": "One shared-port writer advances without conflict",
    "MOV_MOVA_2": "mova and a scalar mv operation in the same packet both write at E1",
    "PIPE_STEP_2": "Eleven or more consecutive advances with visible results",
    "PIPE_STEP_3": "Alternating real packets and bubbles with alternating writes",
    "PIPE_SEQ_1": "Issued sequence wraps from 15 to 0 and the new packet writes",
    "PIPE_SEQ_2": "Issued sequence advances by one across bubbles and the new packet writes",
    "PIPE_SEQ_3": "The first post-reset issue has sequence zero and writes",
    "PIPE_CTL_1_STALL": "Changing unissued controls leave a held write unchanged",
    "PIPE_CTL_1_DRAIN": "Changing unissued controls on draining steps leave E1 empty",
    "PIPE_EMPTY_1": "At least eleven successive bubbles drain a live pipe to idle",
    "PIPE_EMPTY_2": "An empty cycle separates two E1 writes of the same operation",
    "PIPE_RBW_1": "Same packet E1 move reads the old value while mova replaces it",
    "PIPE_RBW_2": "An adjacent packet reads the previous packet's E1 result",
    "PIPE_YOUNGEST_1_TWO": "Two stages write the same register, youngest wins",
    "PIPE_YOUNGEST_1_THREE": "Three stages write the same register, youngest wins",
    "PIPE_YOUNGEST_1_VECTOR": "Vector and scalar stages contend for the same register",
    "PIPE_OPND_HOLD_1": "E1 reads the same source through several stalled clocks and release",
    "PIPE_RST_1": "Reset with all eleven stages occupied, followed by idle outputs",
    "PIPE_RST_2": "Reset during a sustained stall on an active write, then idle outputs",
    "PIPE_ENV_STEP_1": "An isolated non-advance between steps holds a live result",
    "PIPE_ENV_STEP_2": "No advance through a multi-cycle hold until the live result retires",
    "PIPE_ENV_CTL_1_MOVA": "Issued valid mova reaches E1",
    "PIPE_ENV_CTL_1_NO_MOVA": "Issued idle mova has no write",
    "PIPE_ENV_QUIESCE_1_FOUR": "Exactly four reset cycles followed by idle outputs",
    "PIPE_ENV_QUIESCE_1_LONG": "More than four reset cycles followed by idle outputs",
}

for cls, name in enumerate(CLASSES):
    POINTS[f"MOV_ENV_VX_2_{name}"] = f"Single winning vector result to {name}"
    if cls in MOVA_DESTINATIONS:
        POINTS[f"MOV_MOVA_1_{name}"] = f"mova writes {name} at E1"
for bank, fields in (("CR", CR_FIELDS), ("SR", SR_FIELDS)):
    for field in fields:
        POINTS[f"MOV_SRC_1_{bank}_{field.upper()}"] = f"Read {bank}.{field} and observe the write"
for name in SPECIAL.values():
    POINTS[f"MOV_SRC_1_{name}"] = f"Read {name} and observe the write"
for op, name in enumerate(OPS):
    POINTS[f"PIPE_ENV_CTL_1_{name}"] = f"Observe the effect of issued {name}"
    if op != NOP:
        POINTS[f"MOV_VAL_1_{name}"] = f"Observe the result of {name}"
for limits in LIMITS.values():
    for name in limits.values():
        POINTS[f"MOV_VAL_3_{name}"] = f"Observe the result with immediate {name}"
for stage in range(1, 8):
    POINTS[f"MOV_STAGE_1_D{stage - 1}"] = f"Register move wins at E{stage}"
    POINTS[f"MOV_RST_1_E{stage}"] = f"Reset mov.d6 at E{stage}, drain past its former deadline"
    for older in range(stage + 1, 8):
        POINTS[f"MOV_PORT_1_E{stage}_E{older}"] = f"Only E{stage} and E{older} scalar moves compete"
for duration in ("ONE", "MULTI"):
    POINTS[f"PIPE_STEP_1_{duration}"] = f"Full eleven-stage pipeline holds a write, stall {duration}"
    POINTS[f"PIPE_WB_1_{duration}"] = f"Read old throughout a stalled write, then new, stall {duration}"
    POINTS[f"PIPE_ENV_OPND_1_{duration}"] = f"Held operand then different next operand, stall {duration}"

# Additional boundary and interaction cases.
POINTS.update({
    "MOV_SRC_1_SS0_LAST": "Read srSS0 with only last asserted",
    "MOV_SRC_1_SS0_OK": "Read srSS0 with only ok asserted",
    "MOV_SRC_2_CR": "A CR field changes between issue and E1 after a write to that field",
    "MOV_SRC_2_SR": "An SR field changes between issue and E1 after a write to that field",
    "MOV_SRC_2_ZOL": "A loop register changes between issue and E1 after a write to that field",
    "MOV_VAL_2_EXACT": "The untruncated sum is exactly 2**32",
    "MOV_VAL_2_NEAR": "The untruncated positive increment stops just below 2**32",
    "MOV_STAGE_1_D6_HELD": "Hold a winning mov.d6 for multiple clocks at E7",
    "MOV_STAGE_1_UNUSED": "An unused delay of 7 does not delay an immediate E1 write",
    "MOV_STAGE_2_DIRECT": "A delayed direct input changes before writeback, leaving the E1 value intact",
    "MOV_MOVA_1_MIN": "mova sign-extends -1024",
    "MOV_MOVA_1_MAX": "mova writes +1023",
    "MOV_MOVA_2_PAIR": "mova and a timer pair write all three ports",
    "MOV_PORT_3_PAIR_WIN": "A vector pair wins against a delayed move",
    "MOV_PORT_3_PAIR_DROP": "A single E1 write suppresses both halves of a vector pair",
    "MOV_PORT_3_PAIR_REPLACE": "A timer pair supersedes a vector pair",
    "MOV_PORT_3_PAIR_HOLD": "Both vector halves survive a multi-cycle stall",
    "MOV_PORT_2_STALL": "Seven scalar requests survive a multi-cycle stall before arbitration",
    "MOV_CONFLICT_1_REPEAT": "Conflicts on consecutive clocks, with different winning stages",
    "MOV_CONFLICT_2_AFTER": "A conflict is followed immediately by a new uncontested write",
    "MOV_RST_1_REUSE": "Issue on reset release and write E1 on the next clock",
    "MOV_RST_1_BUSY": "Reset during a stalled conflict with three active write ports",
})
for name in (*CLASSES[1:7], *RF_SPECIAL.values()):
    POINTS[f"MOV_SRC_1_RF_{name}"] = f"Forward a nonzero {name} value from the scalar file"

EXCLUDED = {
    "PIPE_ISS_1": "D packet presence is private to fetch/control. Only iss is visible here.",
    "PIPE_ISS_2": "No D valid or issue eligibility input. A stall with iss=0 cannot expose either.",
    **{f"PIPE_{rule}_{i}": "No external transaction, handshake, idle_o or quiesce_i (pipeline 4, 6-7)."
       for rule, count in (("ONCE", 3), ("NO_SPEC", 1), ("IDLE", 2), ("QUIESCE", 3))
       for i in range(1, count + 1)},
    **{f"PIPE_STALL_{i}": "ct_mov has no stall output (pipeline 5, 10)." for i in (1, 2)},
}


def reset_in_flight(d):
    """Cancel one isolated d6 at each possible age, including its writeback cycle."""
    yield from d.beat(reset=True)
    for stage in range(1, 8):
        yield from d.beat(move(r(2), r(15), 6))
        yield from d.drain(stage - 1)
        yield from d.beat(step=False)
        yield from d.beat(step=False, reset=True)
        yield from d.drain()


def contention(d):
    yield from d.beat(reset=True)
    # Seven distinct destinations isolate port priority from register aliasing.
    for delay in reversed(range(7)):
        yield from d.beat(move(r(delay), r(delay + 8), delay))
    yield from d.beat(step=False)
    yield from d.beat(step=False)
    yield from d.beat(load(r(30), 0xdeadbeef))
    yield from d.drain()
    # A younger single write beats a vector pair and an older scalar write.
    yield from d.beat(move(r(3), r(16), 2))
    yield from d.beat(vector(r(16), 0xb001, 0xb002))
    yield from d.beat(load(r(16), 0xa003))
    yield from d.beat(step=False)
    yield from d.beat(move(r(16), r(4)))
    yield from d.drain()
    # Reverse the vector's role with a pair at E2 and a single write at E3.
    yield from d.beat(move(r(4), r(16), 2))
    yield from d.beat(vector(r(16), 0xc004, 0xc005))
    yield from d.beat()
    yield from d.beat(move(r(17), r(5)))
    yield from d.drain()


def read_during_write(d):
    yield from d.beat(reset=True)
    for length in (1, 4):
        yield from d.beat(load(r(3), 0x12345678))
        reader = move(r(3), r(4))
        reader.mova = mova(r(3), -length)
        yield from d.beat(reader)
        for _ in range(length):
            yield from d.beat(step=False)
        yield from d.beat(move(r(3), r(5)))
        yield from d.drain(1)
    # Re-read the overwritten source before the original move reaches E7.
    yield from d.beat(move(r(3), r(6), 6))
    yield from d.beat(load(r(3), 0x87654321))
    yield from d.beat(move(r(3), r(7)))
    yield from d.drain(4)
    yield from d.beat(step=False)
    yield from d.beat(step=False)
    yield from d.drain()


def rollover(d):
    yield from d.beat(reset=True)
    d.timer = 0x12345678fffffffc
    yield from d.beat(vector(r(16), 0x1111, 0x2222))
    read = counter(30)
    read.mova = mova(reg(SPC, 10), -1024)
    yield from d.beat(read)
    yield from d.beat(step=False)
    yield from d.beat(step=False)
    yield from d.beat(counter(16))
    yield from d.beat(move(r(31), r(2)))
    yield from d.drain()
    # Reset the same combination while all three ports are still active.
    yield from d.beat(vector(r(16), 0x3333, 0x4444))
    yield from d.beat(read)
    yield from d.beat(step=False)
    yield from d.beat(step=False, reset=True)
    yield from d.drain()


def boundaries(d):
    yield from d.beat(reset=True)
    yield from d.beat(load(r(0), WORD - 31))
    for addend in (30, 31, 1):
        yield from d.beat()
        yield from d.beat(Packet(dict(op=ADD, src=r(0), dst=r(1), imm=addend)))
    yield from d.beat()
    yield from d.beat(load(r(0), WORD))
    yield from d.beat(Packet(dict(op=ADD, src=r(0), dst=r(1), imm=1)))
    yield from d.drain()

    # Change each directly connected register at both ends of the E1 sampling window.
    for src, data in ((reg(CR, 2), 0x15), (reg(SR, 7), 2), (reg(SPC, 8), 0xabcde)):
        yield from d.beat(load(src, 0))
        yield from d.beat(load(src, data))
        yield from d.beat(move(src, r(14)))
        yield from d.beat(move(src, r(15), 3))
        yield from d.beat(load(src, 0))
        yield from d.drain()


def directed(ports):
    return [(trace.__name__, trace(Driver(ports, random.Random(index))))
            for index, trace in enumerate((reset_in_flight, contention, read_during_write,
                                           rollover, boundaries))]


def writes(outputs):
    return [outputs[n] for n in ("wr_o", "wrh_o", "mova_o") if outputs[n]["we"]]


def quiet(outputs):
    return not writes(outputs) and not outputs["conflict_o"]


def matches(lane, dst, stage):
    return lane["we"] and lane["stg"] == stage and lane["dst"] == dst


def held(lane, stalls, name):
    return lane["we"] and all(c["out"][name] == lane for c in stalls)


class Frame:
    """An advancing cycle with its preceding holds. Index history in advances, not clocks."""

    def __init__(self, history, stalls, cycle):
        self.stalls = stalls
        self.i, self.o = cycle["in"], cycle["out"]
        self.issue = self.i["pipe_i"]["iss"]
        self.low, self.high, self.aux = self.o["wr_o"], self.o["wrh_o"], self.o["mova_o"]
        self.e1 = history[-1].i if history and history[-1].issue else None
        self.mv = self.e1["ctl_i"] if self.e1 else None
        self.op = self.mv["op"] if self.mv else None
        self.source = operand(self.i, self.mv["src"]) if self.op in (REG, ADD) else None
        self.vector, self.pair = (v["we"] for v in self.i["vx_i"])
        self.contenders = {}
        for stage, frame in enumerate(reversed(history[-7:]), 1):
            if not frame.issue:
                continue
            ctl = frame.i["ctl_i"]
            if stage == 2 and self.vector:
                self.contenders[2] = self.i["vx_i"][0]["dst"]
            elif ctl["op"] != NOP and stage == (ctl["dly"] + 1 if ctl["op"] == REG else 1):
                self.contenders[stage] = ctl["dst"]

    def e1_write(self):
        return self.low["we"] and self.low["stg"] == 1 and self.op not in (NOP, None)

    def observed(self):
        return self.e1_write() or self.aux["we"]

    def held_read(self):
        return (self.source is not None and self.stalls
                and all(operand(c["in"], self.mv["src"]) == self.source for c in self.stalls))


def sample_source(hit, reader, value):
    if reader.source != value or not value:
        return
    src = reader.mv["src"]
    cls, idx = src["cls"], src["idx"]
    if cls == CR:
        hit("MOV_SRC_1_CR_" + CR_FIELDS[idx].upper())
    elif cls == SR:
        hit("MOV_SRC_1_SR_" + SR_FIELDS[idx].upper())
        if idx == 7 and value in (1, 2):
            hit("MOV_SRC_1_SS0_LAST" if value == 1 else "MOV_SRC_1_SS0_OK")
    elif cls == SPC and idx in SPECIAL:
        hit("MOV_SRC_1_" + SPECIAL[idx])
    elif cls == SPC:
        hit("MOV_SRC_1_RF_" + RF_SPECIAL[idx])
    elif cls == R:
        hit("MOV_SRC_1_RF")
    else:
        hit("MOV_SRC_1_RF_" + CLASSES[cls])


def sample_move(hit, history, now, stage):
    # Follow the winning result back to the clock when its producer read E1.
    reader = now if stage == 1 else history[1 - stage]
    op, mv = reader.op, reader.mv
    if op == CNTR and not matches(now.high, r(mv["dst"]["idx"] + 1), 1):
        return
    hit("MOV_VAL_1_" + OPS[op])
    hit("PIPE_ENV_CTL_1_" + OPS[op])
    if op == REG:
        hit(f"MOV_STAGE_1_D{stage - 1}")
        sample_source(hit, reader, now.low["data"])
        if stage == 7 and len(now.stalls) >= 2 and held(now.low, now.stalls, "wr_o"):
            hit("MOV_STAGE_1_D6_HELD")
        src = mv["src"]
        if stage >= 3 and (src["cls"] in (CR, SR) or (src["cls"] == SPC and src["idx"] in ZOL_FIELDS)):
            if operand(history[-1].i, src) != reader.source and now.low["data"] == reader.source:
                hit("MOV_STAGE_2_DIRECT")
        if stage >= 3 and src["cls"] == R and now.low["data"] == reader.source:
            changed = None
            for frame in history[1 - stage:]:
                if (changed is not None and frame.op == REG and frame.mv["src"] == src
                        and frame.source == changed and changed != reader.source):
                    hit("MOV_STAGE_2")
                    break
                for lane in writes(frame.o):
                    if lane["dst"] == src:
                        changed = lane["data"]
    if op in (IMM, ADD):
        if op == IMM and mv["dly"] == 7:
            hit("MOV_STAGE_1_UNUSED")
        if mv["imm"] in LIMITS[op]:
            hit("MOV_VAL_3_" + LIMITS[op][mv["imm"]])
        if op == ADD and 0 < mv["imm"] <= 31:
            total = reader.source + mv["imm"]
            if total > WORD:
                hit("MOV_VAL_2")
            if total == WORD + 1:
                hit("MOV_VAL_2_EXACT")
            if total == WORD:
                hit("MOV_VAL_2_NEAR")
    if op == CNTR:
        index = mv["dst"]["idx"]
        if index in (16, 30):
            hit(f"MOV_PAIR_1_R{index}")
        samples = [(c["in"], c["out"]) for c in now.stalls] + [(now.i, now.o)]
        values = []
        for inputs, outputs in samples:
            low, high = outputs["wr_o"], outputs["wrh_o"]
            if not matches(low, r(index), 1) or not matches(high, r(index + 1), 1):
                return
            timer = high["data"] << 32 | low["data"]
            if inputs["cntr_i"] != timer:
                return
            values.append(timer)
        if len(set(values)) >= 3:
            hit("MOV_CNTR_1")
        if any(a & WORD == WORD and b == a + 1 for a, b in zip(values, values[1:])):
            hit("MOV_CNTR_2")


def sample_slots(hit, history, now):
    if now.e1:
        aux = now.e1["mova_i"]
        if aux["valid"] and matches(now.aux, aux["dst"], 1):
            hit("PIPE_ENV_CTL_1_MOVA")
            hit("MOV_MOVA_1_" + CLASSES[aux["dst"]["cls"]])
            if aux["imm"] in (1023, 1024):
                hit("MOV_MOVA_1_MAX" if aux["imm"] == 1023 else "MOV_MOVA_1_MIN")
            if now.e1_write() and now.op in (REG, ADD, CNTR):
                hit("MOV_MOVA_2")
                if now.op == CNTR and now.high["we"]:
                    hit("MOV_MOVA_2_PAIR")
        elif not aux["valid"] and not now.aux["we"]:
            hit("PIPE_ENV_CTL_1_NO_MOVA")
        if now.op == NOP and not now.low["we"] and not now.high["we"]:
            hit("PIPE_ENV_CTL_1_NOP")

    if not now.contenders:
        if len(history) >= 2 and history[-2].issue and not now.vector and not now.low["we"] and not now.high["we"]:
            hit("MOV_ENV_VX_1_NONE")
        return
    stage = min(now.contenders)
    if not matches(now.low, now.contenders[stage], stage):
        return
    count = len(now.contenders)
    conflict = now.o["conflict_o"]
    if count == 1 and not conflict:
        hit("MOV_CONFLICT_2")
        if history[-1].o["conflict_o"] and not now.stalls:
            hit("MOV_CONFLICT_2_AFTER")
    if now.vector and stage == 2:
        low, high = now.i["vx_i"]
        if now.low == low and (now.high == high if now.pair else not now.high["we"]):
            if now.pair:
                hit("MOV_ENV_VX_1_PAIR")
                if (len(now.stalls) >= 2 and held(low, now.stalls, "wr_o")
                        and held(high, now.stalls, "wrh_o")):
                    hit("MOV_PORT_3_PAIR_HOLD")
            else:
                hit("MOV_ENV_VX_1_ONE")
                hit("MOV_ENV_VX_2_" + CLASSES[low["dst"]["cls"]])
            if conflict and count > 1:
                hit("MOV_PORT_3_WIN")
                if now.pair:
                    hit("MOV_PORT_3_PAIR_WIN")
    else:
        sample_move(hit, history, now, stage)
    if count < 2 or not conflict:
        return
    if now.vector and stage == 1:
        hit("MOV_PORT_3_LOSE")
        if now.pair and not now.high["we"]:
            hit("MOV_PORT_3_PAIR_DROP")
        if now.pair and now.op == CNTR and now.high["we"]:
            hit("MOV_PORT_3_PAIR_REPLACE")
    if not now.vector and (stage != 1 or now.op == REG):
        if count == 2:
            hit(f"MOV_PORT_1_E{stage}_E{max(now.contenders)}")
        if count == 7:
            hit("MOV_PORT_2")
    if all(dst == now.low["dst"] for dst in now.contenders.values()):
        if count in (2, 3):
            hit("PIPE_YOUNGEST_1_TWO" if count == 2 else "PIPE_YOUNGEST_1_THREE")
        if now.vector:
            hit("PIPE_YOUNGEST_1_VECTOR")
    if now.stalls and held(now.low, now.stalls, "wr_o") and all(
            not c["out"]["conflict_o"] and c["in"]["vx_i"][0]["we"] == now.vector for c in now.stalls):
        hit("MOV_CONFLICT_1")
        if count == 7 and not now.vector and now.op == REG and len(now.stalls) >= 2:
            hit("MOV_PORT_2_STALL")
    previous = history[-1]
    if not now.stalls and previous.o["conflict_o"] and previous.low["stg"] != stage:
        hit("MOV_CONFLICT_1_REPEAT")


def duration(stalls):
    return "ONE" if len(stalls) == 1 else "MULTI"


def sample_reads(hit, history, now):
    if not now.e1_write() or now.op != REG or now.source != now.low["data"]:
        return
    src = now.mv["src"]
    prev = history[-1]
    if prev.held_read() and prev.source != now.source and prev.e1_write():
        hit("PIPE_ENV_OPND_1_" + duration(prev.stalls))
    if not now.stalls and src["cls"] in (CR, SR, SPC) and operand(prev.i, src) != now.source:
        if any(w["dst"] == src and w["data"] == now.source for w in writes(prev.o)):
            if src["cls"] in (CR, SR):
                hit("MOV_SRC_2_" + CLASSES[src["cls"]])
            elif src["idx"] in ZOL_FIELDS:
                hit("MOV_SRC_2_ZOL")
    if src["cls"] != R:
        return
    for lane in writes(prev.o):
        if lane["dst"] == src and lane["data"] == now.source:
            if not now.stalls:
                hit("MOV_SRC_2")
            if lane["stg"] == 1 and prev.e1:
                hit("PIPE_RBW_2")

    # See the old register before and during a simultaneous read and mova write.
    # The next read must see the new register, including after a stalled write.
    if (len(history) >= 2 and prev.op == REG and prev.mv["src"] == src and prev.e1_write()
            and matches(prev.aux, src, 1) and prev.low["data"] == prev.source
            and prev.source != now.source and now.source == prev.aux["data"]
            and any(w["dst"] == src and w["data"] == prev.source for w in writes(history[-2].o))):
        hit("PIPE_RBW_1")
        if (prev.held_read() and held(prev.aux, prev.stalls, "mova_o")
                and held(prev.low, prev.stalls, "wr_o")):
            hit("PIPE_WB_1_" + duration(prev.stalls))


def full(history):
    return len(history) >= 11 and all(f.issue for f in history[-11:])


def noisy_controls(a, b):
    return (not a["pipe_i"]["iss"] and not b["pipe_i"]["iss"]
            and a["ctl_i"] != b["ctl_i"] and a["mova_i"] != b["mova_i"]
            and (a["ctl_i"]["op"] or a["mova_i"]["valid"]))


def sample_pipe(hit, history, now):
    if not history:
        return
    prev = history[-1]
    if now.held_read() and len(now.stalls) >= 2 and now.e1_write() and held(now.low, now.stalls, "wr_o"):
        hit("PIPE_OPND_HOLD_1")
    if now.stalls and held(now.low, now.stalls, "wr_o"):
        if full(history):
            hit("PIPE_STEP_1_" + duration(now.stalls))
        if len(now.stalls) == 1:
            hit("PIPE_ENV_STEP_1")
        else:
            hit("PIPE_ENV_STEP_2")
            if noisy_controls(now.stalls[0]["in"], now.stalls[1]["in"]):
                hit("PIPE_CTL_1_STALL")
    if len(history) >= 10 and now.observed() and not now.stalls and all(
            not f.stalls and f.observed() for f in history[-10:]):
        hit("PIPE_STEP_2")
    if (len(history) >= 4 and now.e1_write() and history[-2].e1_write()
            and history[-4].e1_write() and all(f.e1 is None and quiet(f.o) for f in history[-3::2])):
        hit("PIPE_STEP_3")
    if (len(history) >= 2 and now.e1_write() and now.op == history[-2].op
            and history[-2].e1_write() and prev.e1 is None and quiet(prev.o)):
        hit("PIPE_EMPTY_2")
    if (len(history) >= 2 and noisy_controls(history[-2].i, prev.i)
            and quiet(prev.o) and quiet(now.o)):
        hit("PIPE_CTL_1_DRAIN")
    if (len(history) >= 12 and history[-12].issue and all(not f.issue for f in history[-11:])
            and quiet(now.o)):
        hit("PIPE_EMPTY_1")

    if now.e1 and now.observed():
        seq = now.e1["pipe_i"]["seq"]
        for offset, frame in enumerate(reversed(history[:-1]), 1):
            if frame.issue:
                last = frame.i["pipe_i"]["seq"]
                if last == 15 and seq == 0:
                    hit("PIPE_SEQ_1")
                if offset > 1 and seq == (last + 1) % 16:
                    hit("PIPE_SEQ_2")
                break
        else:
            if seq == 0:
                hit("PIPE_SEQ_3")
                if len(history) == 1 and not prev.stalls and not now.stalls:
                    hit("MOV_RST_1_REUSE")


def sample_reset(hit, history, stalls, cycles, index):
    if index + 1 == len(cycles) or not quiet(cycles[index + 1]["out"]):
        return
    if full(history) and writes(cycles[index]["out"]):
        hit("PIPE_RST_1")
    if (stalls and not cycles[index]["in"]["pipe_i"]["step"]
            and writes(stalls[-1]["out"]) and writes(cycles[index]["out"])):
        hit("PIPE_RST_2")
        if len(writes(cycles[index]["out"])) == 3 and cycles[index]["in"]["vx_i"][0]["we"]:
            hit("MOV_RST_1_BUSY")

    # Check the whole former d6 lifetime in isolation. A second reset or a
    # competing write could otherwise hide a move that escaped the first reset.
    advances = 0
    for pos in range(index + 1, len(cycles)):
        cycle = cycles[pos]
        if not cycle["in"]["rst_n"] or not quiet(cycle["out"]):
            return
        advances += cycle["in"]["pipe_i"]["step"]
        if advances == 7:
            for stage, frame in enumerate(reversed(history[-7:]), 1):
                ctl = frame.i["ctl_i"]
                if frame.issue and ctl["op"] == REG and ctl["dly"] == 6:
                    hit(f"MOV_RST_1_E{stage}")
            break


def sample(cycles, hit):
    """Reconstruct packet age solely from reset, step and issue at the pins."""
    history, stalls = [], []
    resets = 0
    for index, cycle in enumerate(cycles):
        inputs = cycle["in"]
        if not inputs["rst_n"]:
            if not resets:
                sample_reset(hit, history, stalls, cycles, index)
            history, stalls = [], []
            resets += 1
            continue
        if resets >= 4 and quiet(cycle["out"]):
            hit("PIPE_ENV_QUIESCE_1_FOUR" if resets == 4 else "PIPE_ENV_QUIESCE_1_LONG")
        resets = 0
        if not inputs["pipe_i"]["step"]:
            stalls.append(cycle)
            continue
        now = Frame(history, stalls, cycle)
        sample_slots(hit, history, now)
        sample_reads(hit, history, now)
        sample_pipe(hit, history, now)
        history.append(now)
        stalls = []
