"""Stimulus and port coverage for the single E1 slot of ct_agu."""

import random
from dataclasses import dataclass

from ct_agu_env import OFFSETS, signed
from ct_agu_model import MASK, Mode


DIMENSIONS = (Mode.D2, Mode.D3)
WRITERS = (Mode.POST_M, Mode.POST_IMM, *DIMENSIONS, Mode.SP_INC)
REGISTERS = ("p", "m", "dj", "dn", "dc")


def word(rng):
    """Full-width data, with extra weight at carry and comparison boundaries."""
    if rng.random() < 0.5:
        return rng.getrandbits(20)
    return rng.choice((0, 1, 2, 3, 4, 31, 32, 0x7ffff, 0x80000, MASK - 1, MASK))


def control(rng, mode=None, **fields):
    if mode is None:
        mode = rng.choice((*Mode, Mode.D2, Mode.D3, Mode.D3))
    imm = rng.getrandbits(20)
    if mode in OFFSETS:
        offsets = rng.choice(OFFSETS[mode])
        if rng.random() < 0.5:
            imm = rng.choice(offsets)
        else:
            imm = rng.choice([offsets[0], offsets[-1]] + [v for v in (0, -32, 32) if v in offsets])
    ctl = dict(mode=mode, p=rng.randrange(8), m=rng.randrange(4 if mode == Mode.D3 else 8), imm=imm)
    ctl.update(fields)
    ctl["imm"] &= MASK
    return ctl


class Registers:
    """E1 register reads and writeback for one AGU plus an independent scalar writer."""

    def __init__(self):
        self.reg = {name: [0] * 8 for name in REGISTERS}
        self.reg["sp"] = [0]

    def read(self, ctl):
        k = ctl["m"]
        high = (k + 4) % 8
        reg = self.reg
        return dict(p=reg["p"][ctl["p"]], sp=reg["sp"][0], m=reg["m"][k],
                    dj=reg["dj"][k], dn=reg["dn"][k], dc=reg["dc"][k],
                    djh=reg["dj"][high], dnh=reg["dn"][high], dch=reg["dc"][high])

    def commit(self, wr, load):
        """PIPE_WB, RFS_AGU_WR. Consume only enabled fields of the actual output."""
        if load is not None:
            name, index, value = load
            self.reg[name][index] = value & MASK
        if wr["p_we"]:
            self.reg["p"][wr["p_idx"]] = wr["ptr"]
        if wr["sp_we"]:
            self.reg["sp"][0] = wr["ptr"]
        if wr["dc_we"]:
            self.reg["dc"][wr["m_idx"]] = wr["dc"]
        if wr["dch_we"]:
            self.reg["dc"][(wr["m_idx"] + 4) % 8] = wr["dch"]

    def background(self, rng, ctl, wr):
        """Vary one source for the next read without colliding with AGU writes."""
        name = rng.choice((*REGISTERS, "sp", "dn", "dc"))
        index = ctl["m"]
        if name == "sp":
            if wr["sp_we"]:
                return None
            index = 0
        elif name == "p":
            index = ctl["p"]
            if wr["p_we"] and wr["p_idx"] == index:
                return None
        elif name != "m" and ctl["mode"] == Mode.D3 and rng.random() < 0.45:
            index += 4
        if name == "dc":
            if wr["dc_we"] and wr["m_idx"] == index:
                return None
            if wr["dch_we"] and (wr["m_idx"] + 4) % 8 == index:
                return None
        value = word(rng)
        if name in ("dc", "dn") and rng.random() < 0.5:
            other = self.reg["dn" if name == "dc" else "dc"][index]
            value = other + rng.choice((-1, 0, 1))
        return name, index, value


class Driver:
    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.rf = Registers()
        self.e1 = None
        self.seq = 0

    def cycle(self, ctl=None, *, step=1, reset=False, skip=None, load=None, background=False):
        """An absent D packet inserts a bubble on advance. A hold keeps the E1 read addresses."""
        iss = int(ctl is not None and step)
        pipe = dict(step=step, iss=iss, seq=self.seq)
        if not iss:
            # PIPE_CTL allows even reserved mode encodings.
            ctl = self.ports.unpack(self.ports.inputs["ctl_i"], self.rng.getrandbits(30))
        if self.e1 is None:
            op = self.ports.random(self.ports.inputs["op_i"], self.rng)
            op["sp"] = self.rf.reg["sp"][0]
            if skip is None:
                skip = self.rng.randrange(2)
        else:
            op = self.rf.read(self.e1)
            if skip is None:
                skip = 0
        out = yield dict(rst_n=int(not reset), pipe_i=pipe, ctl_i=ctl, op_i=op, skip_i=skip)
        if reset:
            self.rf = Registers()
            self.e1 = None
            self.seq = 0
        elif step:
            wr = out["wr_o"]
            if background and self.e1 is not None and iss:
                load = self.rf.background(self.rng, ctl, wr)
            self.rf.commit(wr, load)
            self.e1 = ctl if iss else None
            self.seq = (self.seq + iss) & 15


def rates(rng, levels):
    """Each probability has its own independent change times."""
    while True:
        level = rng.choice(levels)
        for _ in range(rng.randint(20, 90)):
            yield level


def random_trace(ports, rng):
    driver = Driver(ports, rng)
    advance = rates(rng, (0.25, 0.65, 0.9, 1.0))
    issue = rates(rng, (0.05, 0.65, 0.95, 1.0, 1.0))
    cancel = rates(rng, (0.0, 0.12, 0.35, 0.8))
    reset_left = 1
    skip = 0
    for cycle in range(12000):
        if not reset_left and rng.random() < 0.013:
            reset_left = rng.choice((1, 1, 1, 2, 4, 5, 8))
        step = int(rng.random() < next(advance))
        ready = rng.random() < next(issue)
        ctl = None
        if cycle and step and ready:
            if driver.e1 is not None and rng.random() < 0.22:
                ctl = driver.e1
            else:
                ctl = control(rng)
        yield from driver.cycle(ctl, step=step, reset=bool(reset_left),
                                skip=skip if driver.e1 is not None else None,
                                background=rng.random() < 0.85)
        reset_left = max(0, reset_left - 1)
        # skip_i can change while E1 is held. Frequently hold it for the entire packet.
        probability = next(cancel)
        if step or rng.random() < 0.35:
            skip = int(rng.random() < probability)
    yield from driver.cycle(skip=skip)
    yield from driver.cycle()


POINTS = {
    **{f"AGU_MODE_1_{mode.name}": f"Execute {mode.name} without cancellation" for mode in Mode},
    **{f"AGU_MODE_2_{field}_{sign}": f"Use a {sign.lower()} {field} in the sum"
       for field in ("IMM", "M", "DJ") for sign in ("POS", "NEG", "ZERO")},
    "AGU_MODE_3_ADDR": "An indexed address wraps exactly to zero",
    "AGU_MODE_3_PTR": "An updated pointer wraps exactly to zero",
    "AGU_MODE_3_BORROW": "A negative offset takes a zero base to the top of the address space",
    "AGU_STEP_1_D2_INNER": "2D increments dc",
    "AGU_STEP_1_D2_END": "2D clears dc",
    "AGU_STEP_1_D3_INNER": "3D increments dc without writing dch",
    "AGU_STEP_1_D3_OUTER": "3D clears dc and increments dch",
    "AGU_STEP_1_D3_END": "3D clears both counts",
    "AGU_STEP_2": "Step with dn zero",
    "AGU_STEP_3_EQ": "Step with dc equal to dn",
    "AGU_STEP_3_GT": "Step with dc greater than dn",
    "AGU_STEP_3_HIGH_GT": "Finish 3D with the outer count above its limit",
    "AGU_STEP_3_HIGH_IGNORED": "An excessive outer count cannot end an unfinished inner row",
    "AGU_STEP_3_INNER_MSB": "Increment dc across bit 19 with dn exactly 0x80000",
    "AGU_STEP_3_OUTER_MSB": "Increment dch across bit 19 with dnh exactly 0x80000",
    "AGU_STEP_3_INNER_MAX": "Increment dc to its 20-bit maximum",
    "AGU_STEP_3_OUTER_MAX": "Increment dch to its 20-bit maximum",
    "AGU_STEP_3_BOTH_MAX": "Both 3D counts and limits are all ones at the same time",
    "AGU_STEP_4_D2": "Complete a nontrivial 2D block and read the next base",
    "AGU_STEP_4_D3": "Complete a nontrivial 3D block and read the next base",
    **{f"AGU_SKIP_1_{mode.name}_{skip}": f"{mode.name} leaves E1 with skip={skip}"
       for mode in WRITERS for skip in (0, 1)},
    "AGU_SKIP_2": "Hold skip high on a writer through a multi-cycle stall and release",
    "AGU_SKIP_2_RISE": "A held pointer write disappears on a rising skip without changing the address",
    "AGU_SKIP_2_FALL": "A held pointer write returns on a falling skip without changing the address",
    **{f"AGU_SKIP_2_{mode.name}": f"Changing skip leaves a held {mode.name} address unchanged"
       for mode in (Mode.IDX_DJ, Mode.IDX_IMM, Mode.SP_OFF)},
    "AGU_SKIP_1_RETRY": "Cancel a 3D row boundary, then repeat it and write both counters",
    **{f"AGU_WR_IDX_1_{bank}{idx}": f"Write {bank} index {idx}"
       for bank in ("P", "M") for idx in range(8)},
    **{f"AGU_WR_IDX_2_M{idx}": f"Write both 3D counters using m={idx}" for idx in range(4)},
    "AGU_WR_IDX_3": "An unfinished 3D row writes dc but leaves dch alone",
    "AGU_RST_1": "Reset a stepping E1 writer and observe no enables on the next cycle",
    "AGU_RST_1_ISS": "Reset overrides a new issue while E1 is stepping",
    "PIPE_STEP_2": "Consecutive advances with active E1 operations",
    "PIPE_STEP_3": "Active, empty, active, empty, active in E1",
    "PIPE_SEQ_1": "Observe issued numbers 15 and 0 in order",
    "PIPE_SEQ_2": "One or more bubbles between successive sequence numbers",
    "PIPE_SEQ_3": "First packet issued after reset has number zero",
    "PIPE_CTL_1_HOLD": "Vary unissued D controls during an E1 hold",
    "PIPE_CTL_1_DRAIN": "Drain with varying unissued controls including a writing mode",
    "PIPE_EMPTY_1": "At least eleven consecutive empty packets reach E1 without writes",
    "PIPE_EMPTY_2": "One bubble between two writers of the same mode",
    "PIPE_RBW_2": "Back-to-back pointer write and read at the same index",
    "PIPE_RBW_2_HIGH": "A 2D step reads the high counter just written by a 3D step",
    "PIPE_RBW_2_SP": "A stack-relative address uses the new sp on the next cycle",
    "PIPE_OPND_HOLD_1": "E1 operands stay fixed through multiple stalls and release",
    "PIPE_RST_1": "Reset with all eleven stages occupied and observe an empty E1",
    "PIPE_RST_2": "Reset a stalled E1 writer and observe an empty E1",
    "PIPE_ENV_STEP_1": "Interrupt advances with a non-advancing cycle",
    "PIPE_ENV_STEP_2": "Keep a stalled E1 packet in place until release",
    **{f"PIPE_ENV_CTL_1_{mode.name}": f"Issue a legal {mode.name} control and observe E1"
       for mode in Mode},
    "PIPE_ENV_QUIESCE_1_FOUR": "Four reset cycles followed by release",
    "PIPE_ENV_QUIESCE_1_MORE": "More than four reset cycles followed by release",
}

for duration in ("ONE", "MANY"):
    POINTS[f"PIPE_STEP_1_{duration}"] = f"Stall a full pipeline for {duration} cycle(s) then advance"
    POINTS[f"PIPE_WB_1_{duration}"] = f"Read old p for {duration} stalled cycle(s), then see the write"
    POINTS[f"PIPE_ENV_OPND_1_{duration}"] = f"Hold operands for {duration} cycle(s), change after release"


EXCLUDED = {
    "PIPE_ISS_1": "No D packet valid input. iss=0 alone cannot establish an empty D stage.",
    "PIPE_ISS_2": "Neither D readiness nor a stall cause is visible at this slot.",
    "PIPE_RBW_1": "One slot, only E1 reads and writes. No other slot or later reader is visible.",
    "PIPE_YOUNGEST_1": "One E1 write port. The register file arbitrates concurrent writers.",
    **{f"PIPE_ONCE_{i}": "There is no external transaction or completion handshake." for i in (1, 2, 3)},
    "PIPE_NO_SPEC_1": "Only the LSU can start a memory transaction.",
    **{f"PIPE_STALL_{i}": "No stall output." for i in (1, 2)},
    **{f"PIPE_IDLE_{i}": "No idle output or pending external transaction." for i in (1, 2)},
    **{f"PIPE_QUIESCE_{i}": "No quiesce input or external transaction to finish." for i in (1, 2, 3)},
}


def preload(driver, ctl, **values):
    """Load one register per idle AGU packet, issuing ctl with the last write."""
    idle = control(driver.rng, Mode.NONE)
    yield from driver.cycle(idle)
    for n, (field, value) in enumerate(values.items(), 1):
        if field == "p":
            bank, index = field, ctl["p"]
        elif field.endswith("h"):
            bank, index = field[:-1], (ctl["m"] + 4) % 8
        else:
            bank, index = field, ctl["m"]
        yield from driver.cycle(ctl if n == len(values) else idle, load=(bank, index, value))


def block_trace(ports, mode):
    """Cross all row boundaries, then use the new base immediately."""
    driver = Driver(ports, random.Random(11))
    yield from driver.cycle(reset=True)
    ctl = control(driver.rng, mode, p=5, m=7 if mode == Mode.D2 else 3)
    fields = dict(p=0x70003, dj=4, dn=2, dc=0, m=-68)
    if mode == Mode.D3:
        fields.update(djh=24, dnh=2, dch=0)
    yield from preload(driver, ctl, **fields)
    for n in range((fields["dn"] + 1) * (fields.get("dnh", 0) + 1)):
        if n == fields["dn"]:
            if mode == Mode.D3:
                yield from driver.cycle(step=0)
            yield from driver.cycle(step=0)
        yield from driver.cycle(ctl)
    yield from driver.cycle()


def limit_trace(ports, limit):
    """Put each counter one increment away from the same boundary."""
    driver = Driver(ports, random.Random(12))
    yield from driver.cycle(reset=True)
    ctl = control(driver.rng, Mode.D3, p=7, m=2)
    yield from preload(driver, ctl, p=0x7fffc, m=52, dj=4, djh=-20,
                       dn=limit, dc=limit - 1, dnh=limit, dch=limit - 1)
    yield from driver.cycle(ctl)
    yield from driver.cycle(ctl, skip=1)
    yield from driver.cycle(control(driver.rng, Mode.D2, p=7, m=6))
    yield from driver.cycle()
    if limit == MASK:
        yield from preload(driver, ctl, dn=limit, dc=limit, dnh=limit, dch=limit)
        yield from driver.cycle()


def wrap_trace(ports):
    driver = Driver(ports, random.Random(13))
    yield from driver.cycle(reset=True)
    ctl = control(driver.rng, Mode.IDX_IMM, p=0, imm=1)
    yield from preload(driver, ctl, p=MASK)
    yield from driver.cycle(control(driver.rng, Mode.POST_IMM, p=0, imm=1))
    yield from driver.cycle(control(driver.rng, Mode.IDX_IMM, p=0, imm=-1))
    yield from driver.cycle()


def reset_trace(ports):
    """Reset with step low, then with a new writer issuing. Keep cancellation off on release."""
    driver = Driver(ports, random.Random(14))
    yield from driver.cycle(reset=True)
    ctl = control(driver.rng, Mode.D3, p=3, m=1)
    yield from preload(driver, ctl, p=0x70000, m=4)
    for _ in range(10):
        yield from driver.cycle(ctl)
    yield from driver.cycle(step=0)
    yield from driver.cycle(step=0, reset=True)
    yield from driver.cycle(ctl, skip=0)
    yield from driver.cycle(control(driver.rng, Mode.SP_INC, imm=32), reset=True)
    yield from driver.cycle(ctl, skip=0)
    yield from driver.cycle()


def directed(ports):
    return [
        ("2D block", block_trace(ports, Mode.D2)),
        ("3D block", block_trace(ports, Mode.D3)),
        ("unsigned crossover", limit_trace(ports, 0x80000)),
        ("maximum counters", limit_trace(ports, MASK)),
        ("address and pointer wrap", wrap_trace(ports)),
        ("reset during hold and issue", reset_trace(ports)),
    ]


def writing(wr):
    return any(wr[name] for name in ("p_we", "sp_we", "dc_we", "dch_we"))


@dataclass
class Visit:
    """One E1 residence, from the cycle after an advance through release or reset."""

    source: dict
    beats: list

    @property
    def mode(self):
        if self.source["pipe_i"]["iss"]:
            return Mode(self.source["ctl_i"]["mode"])
        return None

    @property
    def op(self):
        return self.beats[-1]["in"]["op_i"]

    @property
    def wr(self):
        return self.beats[-1]["out"]["wr_o"]

    @property
    def addr(self):
        return self.beats[-1]["out"]["addr_o"]

    @property
    def skip(self):
        return self.beats[-1]["in"]["skip_i"]

    @property
    def stalls(self):
        return len(self.beats) - 1

    @property
    def active(self):
        return self.mode not in (None, Mode.NONE) and (self.mode != Mode.SP_INC or self.wr["sp_we"])

    @property
    def empty(self):
        return self.mode is None and all(not writing(b["out"]["wr_o"]) for b in self.beats)


def complete_block(history, current):
    """Recognize a whole counter traversal, including feedback into the next block."""
    op = current.op
    three = current.mode == Mode.D3
    if op["dc"] or not op["dn"] or (three and (op["dch"] or not op["dnh"])):
        return False
    width = op["dn"] + 1
    length = width * (op["dnh"] + 1 if three else 1)
    if len(history) < length:
        return False
    fixed = ("m", "dj", "dn") + (("djh", "dnh") if three else ())
    strides = (op["dj"], op["m"]) + ((op["djh"],) if three else ())
    if 0 in strides or len(set(strides)) != len(strides):
        return False
    block = history[-length:] + [current]
    for i, visit in enumerate(block):
        wr = visit.wr
        if visit.mode != current.mode or not wr["p_we"] or not wr["dc_we"]:
            return False
        if wr["p_idx"] != current.wr["p_idx"] or wr["m_idx"] != current.wr["m_idx"]:
            return False
        if any(visit.op[field] != op[field] for field in fixed):
            return False
        if visit.addr != visit.op["p"] or visit.op["dc"] != i % width:
            return False
        if three and visit.op["dch"] != (i % length) // width:
            return False
        if i:
            prev = block[i - 1]
            if visit.addr != prev.wr["ptr"] or visit.op["dc"] != prev.wr["dc"]:
                return False
            if three:
                high = prev.wr["dch"] if prev.wr["dch_we"] else prev.op["dch"]
                if visit.op["dch"] != high:
                    return False
    return True


def sample_step(history, visit, hit):
    mode, op, wr = visit.mode, visit.op, visit.wr
    inner = op["dc"] < op["dn"]
    if not op["dn"]:
        hit("AGU_STEP_2")
    if not inner:
        hit("AGU_STEP_3_EQ" if op["dc"] == op["dn"] else "AGU_STEP_3_GT")
    if inner:
        if not wr["dch_we"]:
            hit(f"AGU_STEP_1_{mode.name}_INNER")
            if mode == Mode.D3:
                hit("AGU_WR_IDX_3")
                if op["dch"] > op["dnh"]:
                    hit("AGU_STEP_3_HIGH_IGNORED")
        if op["dc"] == 0x7ffff and op["dn"] == wr["dc"] == 0x80000:
            hit("AGU_STEP_3_INNER_MSB")
        if op["dc"] == MASK - 1 and op["dn"] == wr["dc"] == MASK:
            hit("AGU_STEP_3_INNER_MAX")
    elif mode == Mode.D2 and not wr["dch_we"]:
        hit("AGU_STEP_1_D2_END")
    elif mode == Mode.D3 and wr["dch_we"]:
        if wr["m_idx"] == visit.source["ctl_i"]["m"]:
            hit(f"AGU_WR_IDX_2_M{wr['m_idx']}")
        if op["dch"] < op["dnh"]:
            hit("AGU_STEP_1_D3_OUTER")
            if op["dch"] == 0x7ffff and op["dnh"] == wr["dch"] == 0x80000:
                hit("AGU_STEP_3_OUTER_MSB")
            if op["dch"] == MASK - 1 and op["dnh"] == wr["dch"] == MASK:
                hit("AGU_STEP_3_OUTER_MAX")
        else:
            hit("AGU_STEP_1_D3_END")
            if op["dch"] > op["dnh"]:
                hit("AGU_STEP_3_HIGH_GT")
            if op["dc"] == op["dn"] == op["dch"] == op["dnh"] == MASK:
                hit("AGU_STEP_3_BOTH_MAX")

    if complete_block(history, visit):
        hit(f"AGU_STEP_4_{mode.name}")


def sample_operation(history, visit, hit):
    """The scoreboard has compared the release cycle. Ignore all disabled fields."""
    mode, op, wr = visit.mode, visit.op, visit.wr
    ctl = visit.source["ctl_i"]
    hit(f"PIPE_ENV_CTL_1_{mode.name}")
    if writing(wr) != (mode in WRITERS and not visit.skip):
        return
    if mode in WRITERS:
        # For cancellation of 3D, use a case that would also write dch.
        if mode != Mode.D3 or op["dc"] >= op["dn"]:
            hit(f"AGU_SKIP_1_{mode.name}_{visit.skip}")
    if visit.skip:
        return

    hit(f"AGU_MODE_1_{mode.name}")
    if wr["p_we"] and wr["p_idx"] == ctl["p"]:
        hit(f"AGU_WR_IDX_1_P{wr['p_idx']}")
    if wr["dc_we"] and wr["m_idx"] == ctl["m"]:
        hit(f"AGU_WR_IDX_1_M{wr['m_idx']}")
    if mode in DIMENSIONS and wr["p_we"] and wr["dc_we"]:
        sample_step(history, visit, hit)

    # Use modes with a single unambiguous source for each displacement.
    if mode in OFFSETS:
        field, delta = "IMM", signed(ctl["imm"])
    elif mode == Mode.POST_M:
        field, delta = "M", signed(op["m"])
    elif mode == Mode.IDX_DJ:
        field, delta = "DJ", signed(op["dj"])
    else:
        return
    sign = "POS" if delta > 0 else "NEG" if delta < 0 else "ZERO"
    hit(f"AGU_MODE_2_{field}_{sign}")
    base = op["sp"] if mode in (Mode.SP_INC, Mode.SP_OFF) else op["p"]
    result = wr["ptr"] if writing(wr) else visit.addr
    if base + delta == MASK + 1 and result == 0:
        hit("AGU_MODE_3_PTR" if writing(wr) else "AGU_MODE_3_ADDR")
    if not base and delta == -1 and result == MASK:
        hit("AGU_MODE_3_BORROW")


def full(history, visit):
    """Include the present E1 and the ten older packets, counting only advances."""
    return visit.mode is not None and len(history) >= 10 and all(v.mode is not None for v in history[-10:])


def sample_hold(history, visit, hit):
    if not visit.active or not visit.stalls:
        return
    if not all(b["in"]["op_i"] == visit.op for b in visit.beats):
        return
    duration = "ONE" if visit.stalls == 1 else "MANY"
    hit("PIPE_ENV_STEP_1")
    if full(history, visit) and writing(visit.wr):
        hit(f"PIPE_STEP_1_{duration}")
    if visit.stalls > 1:
        hit("PIPE_OPND_HOLD_1")
        if all(b["out"]["wr_o"]["p_we"] and b["out"]["addr_o"] == visit.addr for b in visit.beats):
            hit("PIPE_ENV_STEP_2")
        if visit.mode in WRITERS and all(b["in"]["skip_i"] and not writing(b["out"]["wr_o"])
                                         for b in visit.beats):
            hit("AGU_SKIP_2")
    if visit.mode == Mode.SP_INC:
        return
    for a, b in zip(visit.beats, visit.beats[1:]):
        if a["out"]["addr_o"] != b["out"]["addr_o"]:
            continue
        aw, bw = a["out"]["wr_o"], b["out"]["wr_o"]
        if a["in"]["skip_i"] != b["in"]["skip_i"]:
            if visit.mode not in WRITERS and b["out"]["addr_o"] and not writing(aw) and not writing(bw):
                hit(f"AGU_SKIP_2_{visit.mode.name}")
            if b["in"]["skip_i"] and aw["p_we"] and not writing(bw):
                hit("AGU_SKIP_2_RISE")
            if a["in"]["skip_i"] and not writing(aw) and bw["p_we"]:
                hit("AGU_SKIP_2_FALL")
        elif (not b["in"]["pipe_i"]["iss"] and a["in"]["ctl_i"] != b["in"]["ctl_i"]
              and aw["p_we"] and bw["p_we"] and aw["ptr"] == bw["ptr"]):
            hit("PIPE_CTL_1_HOLD")


def sample_pair(prev, visit, hit):
    """Read the destination on the next physical cycle after an E1 advance."""
    if not prev.active or not visit.active:
        return
    if not visit.stalls and not prev.stalls:
        hit("PIPE_STEP_2")
    held = prev.stalls and all(b["in"]["op_i"] == prev.op for b in prev.beats)
    duration = "ONE" if prev.stalls == 1 else "MANY"
    if held and prev.op != visit.beats[0]["in"]["op_i"]:
        hit(f"PIPE_ENV_OPND_1_{duration}")
    ctl, wr = visit.source["ctl_i"], prev.wr
    if (prev.mode == visit.mode == Mode.D3 and prev.skip and not writing(wr)
            and prev.source["ctl_i"] == ctl and prev.op == visit.op and prev.addr == visit.addr
            and visit.wr["dc_we"] and visit.wr["dch_we"]):
        hit("AGU_SKIP_1_RETRY")
    if (wr["sp_we"] and visit.mode == Mode.SP_OFF and not visit.stalls
            and visit.op["sp"] == wr["ptr"] != prev.op["sp"]):
        hit("PIPE_RBW_2_SP")
    if (prev.mode == Mode.D3 and wr["dch_we"] and visit.mode == Mode.D2 and not visit.stalls
            and ctl["m"] == wr["m_idx"] + 4 and visit.op["dc"] == wr["dch"] != prev.op["dch"]
            and visit.wr["dc_we"]):
        hit("PIPE_RBW_2_HIGH")
    if (wr["p_we"] and ctl["p"] == wr["p_idx"] and visit.wr["p_we"] and not visit.stalls
            and visit.addr == visit.op["p"] == wr["ptr"] != prev.op["p"]):
        if not prev.stalls:
            hit("PIPE_RBW_2")
        if held and all(b["out"]["wr_o"]["p_we"] and b["out"]["wr_o"]["ptr"] == wr["ptr"]
                        and b["out"]["addr_o"] == prev.op["p"] for b in prev.beats):
            hit(f"PIPE_WB_1_{duration}")


def sample_reset(history, visit, after, hit):
    """Check the last E1 result on reset and the empty slot after that edge."""
    if after["in"]["skip_i"] or writing(after["out"]["wr_o"]) or not writing(visit.wr):
        return
    if full(history, visit):
        hit("PIPE_RST_1")
    if visit.stalls and not visit.beats[-1]["in"]["pipe_i"]["step"]:
        hit("PIPE_RST_2")
    if visit.mode in DIMENSIONS and visit.wr["dc_we"]:
        hit("AGU_RST_1")
        last = visit.beats[-1]["in"]
        if last["pipe_i"]["iss"] and last["ctl_i"]["mode"] in WRITERS:
            hit("AGU_RST_1_ISS")


def sample(cycles, hit):
    """Group the raw cycles by the D packet (or bubble) actually admitted to E1."""
    history = []
    source = last_seq = None
    beats = []
    resets = bubbles = 0
    for index, cycle in enumerate(cycles):
        inputs = cycle["in"]
        beats.append(cycle)
        if not inputs["rst_n"]:
            if source is not None and index + 1 < len(cycles):
                sample_reset(history, Visit(source, beats), cycles[index + 1], hit)
            history.clear()
            source = last_seq = None
            beats = []
            bubbles = 0
            resets += 1
            continue
        if resets >= 4 and not writing(cycle["out"]["wr_o"]):
            hit("PIPE_ENV_QUIESCE_1_FOUR" if resets == 4 else "PIPE_ENV_QUIESCE_1_MORE")
        resets = 0
        if not inputs["pipe_i"]["step"]:
            continue
        if source is not None:
            visit = Visit(source, beats)
            if visit.empty:
                bubbles += 1
                if bubbles >= 11:
                    hit("PIPE_EMPTY_1")
                    words = [v.source["ctl_i"] for v in history[-10:]] + [source["ctl_i"]]
                    if any(c["mode"] in WRITERS for c in words) and any(c != words[0] for c in words):
                        hit("PIPE_CTL_1_DRAIN")
            elif visit.mode is not None:
                sample_operation(history, visit, hit)
                sample_hold(history, visit, hit)
                seq = source["pipe_i"]["seq"]
                if last_seq is None and seq == 0:
                    hit("PIPE_SEQ_3")
                if last_seq == 15 and seq == 0:
                    hit("PIPE_SEQ_1")
                if last_seq is not None and bubbles and seq == (last_seq + 1) % 16:
                    hit("PIPE_SEQ_2")
                if (bubbles == 1 and len(history) >= 2 and history[-2].mode == visit.mode
                        and writing(history[-2].wr) and writing(visit.wr)):
                    hit("PIPE_EMPTY_2")
                if (len(history) >= 4 and visit.active and history[-1].empty and history[-2].active
                        and history[-3].empty and history[-4].active):
                    hit("PIPE_STEP_3")
                last_seq = seq
                bubbles = 0
                if history:
                    sample_pair(history[-1], visit, hit)
            history.append(visit)
        source = inputs
        beats = []
