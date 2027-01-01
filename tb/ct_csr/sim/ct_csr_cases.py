"""Packet stimulus and pin-level coverage for ct_csr."""

from collections import defaultdict
from dataclasses import dataclass
import random

from ct_csr_model import CARRY, CONTROL, CR, MS0, SR, SS0, STATUS, STICKY

WORD = (1 << 32) - 1
REGISTERS = {(bank, index): field for bank, fields in ((CR, CONTROL), (SR, STATUS))
             for index, field in enumerate(fields)}
UPDATES = {CARRY: ("carry_i", 1), MS0: ("ms0_i", 3), SS0: ("ss0_i", 8)}


def read(outputs, bank, index):
    if (bank, index) == (SR, SS0):
        status = outputs["sr_o"]
        return status["ss0_ok"] << 1 | status["ss0_last"]
    name, _ = REGISTERS[bank, index]
    return outputs["cr_o" if bank == CR else "sr_o"][name]


def write(bank, index, data, stage=1):
    return dict(we=1, dst=dict(cls=bank, idx=index), data=data, stg=stage)


@dataclass
class Packet:
    """Actions of a single issue, including delayed results."""
    alu: dict | None = None
    move: dict | None = None
    carry: int | None = None
    ms0: int | None = None
    ss0: int | None = None
    flags: tuple = (0, 0, 0, 0)


class Pipeline:
    """Hold valid writebacks with their packet, resampling only invalid fields."""

    # Choose distinct producer delays to mix flags of different packets.
    FLAG_STAGES = (3, 7, 4, 6)

    def __init__(self, ports, rng):
        self.rng = rng
        self.flag = ports.layout(ports.element(ports.inputs["flag_i"]))
        self.stages = [None] * 12
        self.seq = 0

    def pending_moves(self):
        """Map remaining advances to the move using that writeback slot."""
        return {pkt.move["stg"] - age: pkt.move for age, pkt in enumerate(self.stages)
                if pkt and pkt.move and pkt.move["stg"] >= age}

    def inactive_write(self):
        bits = self.rng.getrandbits
        return dict(we=0, dst=dict(cls=bits(4), idx=bits(5)), data=bits(32), stg=bits(4))

    def cycle(self, issue=None, *, step=1, reset=False):
        bits = self.rng.getrandbits
        stages = self.stages
        alu = stages[1] and stages[1].alu
        move = self.pending_moves().get(0)
        values = {
            "rst_n": int(not reset),
            "pipe_i": dict(step=step, iss=int(issue is not None),
                           seq=self.seq if issue is not None else bits(4)),
            "wr_i": [alu or self.inactive_write(), move or self.inactive_write()],
            "flag_i": [self.flag.unpack(stages[stage].flags[lane] if stages[stage] else 0)
                       for lane, stage in enumerate(self.FLAG_STAGES)],
        }
        for index, (port, stage) in UPDATES.items():
            data = stages[stage] and getattr(stages[stage], STATUS[index][0])
            enable = int(data is not None)
            if index == SS0:
                data = data if enable else bits(2)
                values[port] = dict(we=enable, ok=data >> 1, last=data & 1)
            else:
                values[port] = dict(we=enable, val=data if enable else bits(1))

        if reset:
            self.stages = [None] * 12
            self.seq = 0
        elif step:
            self.stages = [None, issue] + stages[1:11]
            self.seq = (self.seq + int(issue is not None)) & 15
        return values


def random_data(rng, outputs, bank, index):
    """Mix extremes, full-width data and changes to recently observed fields."""
    roll = rng.randrange(8)
    if roll < 2:
        return (0, WORD)[roll]
    data = rng.getrandbits(32)
    if roll == 2 and (bank, index) in REGISTERS:
        mask = (1 << REGISTERS[bank, index][1]) - 1
        return (data & ~mask) | (~read(outputs, bank, index) & mask)
    return data


def scalar_destination(rng):
    bank = rng.randrange(8)
    indices = (range(32), range(8), range(8), range(8), range(8), range(8),
               range(4), range(0, 13, 2))
    return bank, rng.choice(indices[bank])


def random_packet(pipe, outputs, activity, flag_rate):
    rng = pipe.rng
    pending = pipe.pending_moves()
    packet = Packet()
    # Reserve a free slot now. An older move due next advance is a useful
    # target for an E1 ALU write from this packet.
    if rng.random() < activity:
        if 1 in pending and pending[1]["dst"]["cls"] == CR and rng.random() < .6:
            dst = CR, pending[1]["dst"]["idx"]
        elif rng.random() < .8:
            dst = CR, rng.randrange(len(CONTROL))
        else:
            dst = scalar_destination(rng)
        packet.alu = write(*dst, random_data(rng, outputs, *dst))

    if rng.random() < activity:
        stage = rng.choice([s for s in range(1, 8) if s not in pending])
        kind = rng.random()
        if kind < .35:
            dst = CR, rng.randrange(len(CONTROL))
        elif kind < .6:
            dst = SR, rng.choice(tuple(UPDATES))
        elif kind < .88:
            dst = SR, rng.randrange(len(STATUS))
        else:
            dst = scalar_destination(rng)
        if stage == 1 and packet.alu and packet.alu["dst"] == dict(cls=dst[0], idx=dst[1]):
            dst = SR, rng.randrange(len(STATUS))
        packet.move = write(*dst, random_data(rng, outputs, *dst), stage)

    for index, (_, stage) in UPDATES.items():
        # Do not compare an undefined same-stage software/update tie.
        if packet.move and packet.move["stg"] == stage and packet.move["dst"] == dict(cls=SR, idx=index):
            continue
        if rng.random() < activity:
            name, width = STATUS[index]
            setattr(packet, name, rng.getrandbits(width))

    def flags():
        if rng.random() >= flag_rate:
            return 0
        if rng.random() < .6:
            return 1 << rng.randrange(pipe.flag.width)
        return rng.getrandbits(pipe.flag.width)

    packet.flags = tuple(flags() for _ in range(4))
    return packet


def random_trace(ports, rng):
    pipe = Pipeline(ports, rng)
    yield pipe.cycle(reset=True)
    outputs = yield pipe.cycle(reset=True)
    reset_left = 0
    for cycle in range(12000):
        # Independent phase lengths let dense issues meet light and heavy
        # write traffic, long holds and uninterrupted drains.
        if cycle % 83 == 0:
            advance = rng.choice((.24, .65, .9, 1.0))
        if cycle % 127 == 0:
            issue = rng.choice((0, .35, .7, .95, 1.0, 1.0))
        if cycle % 97 == 0:
            activity = rng.choice((.22, .5, .8, 1.0))
        if cycle % 113 == 0:
            flag_rate = rng.choice((0, .04, .2, .5, 1.0))
        if not reset_left and rng.random() < .012:
            reset_left = rng.choice((1, 1, 2, 4, 5, 7))
        step = int(rng.random() < advance)
        packet = None
        if step and rng.random() < issue:
            packet = random_packet(pipe, outputs, activity, flag_rate)
        outputs = yield pipe.cycle(packet, step=step, reset=bool(reset_left))
        reset_left = max(reset_left - 1, 0)
    yield pipe.cycle()


POINTS = {
    "CSR_ENV_STG_1": "Observe effective ALU E1, move E1..E7 and update E1/E3/E8 writebacks.",
    "CSR_WR_1_ZERO": "All 22 registers change on a 32-bit all-zero software write.",
    "CSR_WR_1_ONES": "All 22 registers change on a 32-bit all-one software write.",
    "CSR_WR_1_RANDOM": "All 22 registers change on a mixed random word.",
    "CSR_WR_2": "Every destination discards nonzero high bits on a mixed word.",
    "CSR_WR_1_RESERVED": "Read back crSat=2 and all six reserved crRnd encodings.",
    "CSR_WR_1_IGNORED": "Each other scalar class writes alone without changing either bank.",
    "CSR_CONFLICT_1_SAME": "E1 beats a different value to the same CR at every E2..E7.",
    "CSR_CONFLICT_1_DIFFERENT": "Both CRs change together for each E1 versus E2..E7 pair.",
    "CSR_CONFLICT_1_BANKS": "Two E1 writes change CR and SR with the same index.",
    "CSR_UPD_1_CARRY": "Only the carry update fires and changes srCarry.",
    "CSR_UPD_1_MS0": "Only the MS0 update fires and changes srMS0.",
    "CSR_UPD_1_SS0": "Only the SS0 update fires and changes srSS0.",
    "CSR_UPD_1_ALL": "All three updates change their targets on one edge.",
    "CSR_UPD_2_ZERO": "Each update clears its entire target.",
    "CSR_UPD_2_ONE": "Each update sets all bits of its target.",
    "CSR_UPD_2_LAST": "SS0 changes to last=1 and ok=0.",
    "CSR_UPD_2_OK": "SS0 changes to last=0 and ok=1.",
    "CSR_UPD_CONFLICT_1": "Carry changes on E1 update against an opposing E2 write.",
    "CSR_UPD_CONFLICT_2_LOWER": "Opposing E2 software write beats the E3 MS0 update.",
    "CSR_UPD_CONFLICT_2_HIGHER": "E3 MS0 update beats an opposing E4 software write.",
    "CSR_UPD_CONFLICT_3": "E7 software write beats a different E8 SS0 update.",
    "CSR_STICKY_1": "Each of the 19 bits rises from each of the four sources in isolation.",
    "CSR_STICKY_2": "Four sources contribute distinct new bits on the same edge.",
    "CSR_STICKY_3": "Software clears a set bit despite a simultaneous set request.",
    "CSR_STICKY_4": "One sticky register changes by software as another gains a flag.",
    "CSR_STICKY_5": "All flags stay low throughout the trace as software sets and clears sticky bits.",
    "CSR_STICKY_3_RETRY": "A suppressed flag rises again immediately after a clearing write.",
    "CSR_STEP_1": "Hold a pending write for multiple cycles and see it take effect on release.",
    "CSR_STEP_1_REUSE": "After a held write commits, another write changes that register immediately.",
    "CSR_STEP_1_UPDATES": "Hold both an update and a flag, then observe both changes on release.",
    "CSR_OUT_1": "Both complete banks are sampled every defined cycle.",
    "CSR_RST_1": "All 22 registers differ from reset immediately before the reset edge.",
    "PIPE_STEP_1_ONE": "Hold eleven real packets exactly one cycle before advancing.",
    "PIPE_STEP_1_MANY": "Hold eleven real packets multiple cycles before advancing.",
    "PIPE_STEP_2": "At least eleven consecutive advances with visible writebacks.",
    "PIPE_STEP_3": "Alternate real packets and bubbles on six consecutive advances.",
    "PIPE_SEQ_1": "Successive issues wrap from 15 to 0.",
    "PIPE_SEQ_2": "Across a bubble the next issue increments the previous sequence by one.",
    "PIPE_SEQ_3": "The first issue after reset carries zero.",
    "PIPE_EMPTY_1": "Drain with at least eleven bubbles and see an empty backend stay idle.",
    "PIPE_EMPTY_2": "Effective E1 ALU writes bracket a bubble.",
    "PIPE_WB_1_ONE": "See the old value through one stalled writeback and the releasing cycle.",
    "PIPE_WB_1_MANY": "See the old value through multiple stalls and the releasing cycle.",
    "PIPE_YOUNGEST_1_TWO": "Different units contend at different stages and the younger write wins.",
    "PIPE_RST_1": "Reset with all eleven stages occupied and observe both reset banks.",
    "PIPE_RST_2": "Reset interrupts a held pending write and restores both banks.",
    "PIPE_ENV_STEP_1": "Insert a non-advance between advances without an issue or state change.",
    "PIPE_ENV_STEP_2": "Hold a busy backend continuously until release.",
    "PIPE_ENV_QUIESCE_1_FOUR": "Release reset after exactly four cycles with the banks reset.",
    "PIPE_ENV_QUIESCE_1_LONG": "Release reset after more than four cycles with the banks reset.",
}

EXCLUDED = {
    "PIPE_ISS_1": "D packet validity is not an input. No issue does not imply no D packet.",
    "PIPE_ISS_2": "Neither a stall output nor D issue readiness is visible here.",
    "PIPE_CTL_1": "No D control word or read address enters ct_csr.",
    "PIPE_RBW_1": "ct_mov and the consuming slots select reads, not ct_csr.",
    "PIPE_RBW_2": "The next packet's read selection is invisible on these broadcast ports.",
    "PIPE_OPND_HOLD_1": "There is no operand read stage in ct_csr.",
    "PIPE_ENV_CTL_1": "No decoder control word enters ct_csr.",
    "PIPE_ENV_OPND_1": "Writeback data and flags are results, not read operands.",
    **{point: "No external transaction, stall, idle or quiesce port (pipeline sections 7 and 10)."
       for point in ("PIPE_ONCE_1", "PIPE_ONCE_2", "PIPE_ONCE_3", "PIPE_NO_SPEC_1",
                     "PIPE_STALL_1", "PIPE_STALL_2", "PIPE_IDLE_1", "PIPE_IDLE_2",
                     "PIPE_QUIESCE_1", "PIPE_QUIESCE_2", "PIPE_QUIESCE_3")},
}


def software_only(ports):
    """Keep flags low, including across clear, refill and synchronous reset."""
    pipe = Pipeline(ports, random.Random(1))
    yield pipe.cycle(reset=True)
    for bank in range(8):
        yield pipe.cycle(Packet(alu=write(bank, 0, WORD)))
        yield pipe.cycle(Packet(move=write(bank, 0, WORD)))
    yield pipe.cycle(Packet(alu=write(CR, 0, WORD), move=write(SR, 0, WORD)))

    # Change even the two control bits that reset high. The mixed pass
    # exercises every truncation width before the all-zero/all-one passes.
    for bank, index in REGISTERS:
        yield pipe.cycle(Packet(move=write(bank, index, 0)))
    for bank, index in REGISTERS:
        word = pipe.rng.randrange(1, WORD) | 1
        yield pipe.cycle(Packet(move=write(bank, index, word)))
    for word in (0, WORD):
        for bank, index in REGISTERS:
            yield pipe.cycle(Packet(move=write(bank, index, word)))
    for index in (4, 7):
        yield pipe.cycle(Packet(alu=write(CR, index, 0)))
    yield pipe.cycle(Packet(alu=write(CR, 1, 0), move=write(SR, 7, 0)))
    yield pipe.cycle(reset=True)
    yield pipe.cycle()


def flag_sweep(ports):
    """Isolate every source bit, then align four fresh bits of one field."""
    pipe = Pipeline(ports, random.Random(2))
    yield pipe.cycle(reset=True)
    for lane, stage in enumerate(pipe.FLAG_STAGES):
        for index, (name, width) in enumerate(STATUS):
            if name not in STICKY:
                continue
            for bit in range(width):
                flags = [0] * 4
                flags[lane] = pipe.flag.pack({name: 1 << bit})[0]
                yield pipe.cycle(Packet(flags=tuple(flags)))
                for _ in range(stage - 1):
                    yield pipe.cycle()
                yield pipe.cycle(Packet(move=write(SR, index, 0)))
                yield pipe.cycle()

    for delay in range(max(pipe.FLAG_STAGES), 0, -1):
        flags = tuple(pipe.flag.pack({"fp": 1 << lane})[0] if delay == stage else 0
                      for lane, stage in enumerate(pipe.FLAG_STAGES))
        yield pipe.cycle(Packet(flags=flags))
    yield pipe.cycle()
    yield pipe.cycle()


def adjacent_conflicts(ports):
    """Put opposing values one stage apart on both sides of the E3 boundary."""
    pipe = Pipeline(ports, random.Random(3))
    yield pipe.cycle(reset=True)
    yield pipe.cycle(Packet(move=write(SR, CARRY, 0, 2)))
    yield pipe.cycle(Packet(carry=1))
    yield pipe.cycle(Packet(ms0=0))
    yield pipe.cycle(Packet(move=write(SR, MS0, WORD, 2)))
    yield pipe.cycle()
    yield pipe.cycle(Packet(move=write(SR, MS0, WORD, 4)))
    yield pipe.cycle(Packet(ms0=0))
    yield pipe.cycle()
    yield pipe.cycle()
    yield pipe.cycle(step=0)
    yield pipe.cycle()
    yield pipe.cycle()


def directed(ports):
    return [("software only", software_only(ports)), ("flag sources", flag_sweep(ports)),
            ("adjacent conflicts", adjacent_conflicts(ports))]


def target(writeback):
    if writeback["we"]:
        return writeback["dst"]["cls"], writeback["dst"]["idx"]
    return None


def update_values(inputs):
    result = {}
    for index, (port, _) in UPDATES.items():
        update = inputs[port]
        if update["we"]:
            result[index] = update["ok"] << 1 | update["last"] if index == SS0 else update["val"]
    return result


def sample_writes(inputs, old, new, updates, seen, hit):
    """Count changes attributable to a specific write, including truncation."""
    alu, move = inputs["wr_i"]
    first, second = target(alu), target(move)
    changed = set()
    for lane, port in enumerate(inputs["wr_i"]):
        dst = target(port)
        if dst not in REGISTERS or (lane and dst == first):
            continue
        bank, index = dst
        if bank == SR and index in updates and UPDATES[index][1] <= port["stg"]:
            continue
        name, width = REGISTERS[dst]
        data = port["data"]
        low = data & ((1 << width) - 1)
        if read(old, *dst) == low or read(new, *dst) != low:
            continue
        changed.add(dst)
        seen["stages"].add((lane, port["stg"]))
        if data == 0:
            seen["ZERO"].add(dst)
        elif data == WORD:
            seen["ONES"].add(dst)
        else:
            seen["RANDOM"].add(dst)
            if data >> width:
                seen["high"].add(dst)
        if name in ("rnd", "sat"):
            seen[name].add(low)

    if first and second and first[0] == CR and second[0] == CR and move["stg"] > 1:
        if first == second and first in changed:
            mask = (1 << REGISTERS[first][1]) - 1
            if (alu["data"] ^ move["data"]) & mask:
                seen["same"].add(move["stg"])
                hit("PIPE_YOUNGEST_1_TWO")
        elif first != second and first in changed and second in changed:
            seen["different"].add(move["stg"])
    if first in changed and second in changed and first[0] != second[0]:
        if first[1] == second[1] and move["stg"] == 1:
            hit("CSR_CONFLICT_1_BANKS")
    if bool(first) != bool(second) and not updates and not any_flags(inputs) and old == new:
        bank, index = first or second
        if bank < CR and index < len(STATUS):
            seen["ignored"].add(bank)
    return changed


def sample_updates(inputs, old, new, updates, seen, hit):
    move = inputs["wr_i"][1]
    changed = set()
    for index, value in updates.items():
        before, after = read(old, SR, index), read(new, SR, index)
        if before == after:
            continue
        name, width = STATUS[index]
        if target(move) == (SR, index):
            # Demand distinguishable values and observe the winning result.
            stage = move["stg"]
            data = move["data"] & ((1 << width) - 1)
            if data != value:
                if index == CARRY and stage == 2 and after == value:
                    hit("CSR_UPD_CONFLICT_1")
                if index == MS0 and stage == 2 and after == data:
                    hit("CSR_UPD_CONFLICT_2_LOWER")
                if index == MS0 and stage == 4 and after == value:
                    hit("CSR_UPD_CONFLICT_2_HIGHER")
                if index == SS0 and stage == 7 and after == data:
                    hit("CSR_UPD_CONFLICT_3")
            continue
        if after != value:
            continue
        changed.add(index)
        seen["updates"].add(index)
        if len(updates) == 1:
            hit("CSR_UPD_1_" + name.upper())
        if value == 0:
            seen["clear"].add(index)
        elif value == (1 << width) - 1:
            seen["set"].add(index)
        elif index == SS0:
            hit("CSR_UPD_2_LAST" if value == 1 else "CSR_UPD_2_OK")
    if len(changed) == 3:
        hit("CSR_UPD_1_ALL")
    return changed


def any_flags(inputs):
    return any(any(source.values()) for source in inputs["flag_i"])


def sample_flags(inputs, old, new, writes, seen, hit):
    """Credit only new bits with an identifiable source, never pre-set bits."""
    sources = inputs["flag_i"]
    move = inputs["wr_i"][1]
    dst = target(move)
    written = REGISTERS[dst][0] if dst in writes and dst[0] == SR else None
    contributors = set()
    cleared = set()
    rising = set()
    single = sum(bits.bit_count() for source in sources for bits in source.values()) == 1
    for name, width in STICKY.items():
        before, after = old[name], new[name]
        flags = [source[name] for source in sources]
        if written == name:
            if after & ~before:
                seen["quiet_up"].add(name)
            if before & ~after:
                seen["quiet_down"].add(name)
            if move["data"] == 0 and after == 0:
                for value in flags:
                    for bit in range(width):
                        if value & before & (1 << bit):
                            cleared.add((name, bit))
                if cleared:
                    hit("CSR_STICKY_3")
            continue
        for bit in range(width):
            mask = 1 << bit
            if not (after & ~before & mask):
                continue
            lanes = [lane for lane, value in enumerate(flags) if value & mask]
            if lanes:
                rising.add((name, bit))
            if len(lanes) == 1:
                contributors.add(lanes[0])
                if single:
                    seen["sticky"].add((lanes[0], name, bit))
    if len(contributors) == 4:
        hit("CSR_STICKY_2")
    if written in STICKY and rising:
        hit("CSR_STICKY_4")
    return cleared, rising


def finish_groups(seen, quiet, hit):
    """Quantifiers in the test table apply to one trace, across all its resets."""
    if len(seen["stages"]) == 8 and len(seen["updates"]) == 3:
        hit("CSR_ENV_STG_1")
    for kind in ("ZERO", "ONES", "RANDOM"):
        if seen[kind] == REGISTERS.keys():
            hit("CSR_WR_1_" + kind)
    if seen["high"] == REGISTERS.keys():
        hit("CSR_WR_2")
    if 2 in seen["sat"] and {4, 5, 6, 7, 14, 15} <= seen["rnd"]:
        hit("CSR_WR_1_RESERVED")
    if len(seen["ignored"]) == 8:
        hit("CSR_WR_1_IGNORED")
    if seen["same"] == set(range(2, 8)):
        hit("CSR_CONFLICT_1_SAME")
    if seen["different"] == set(range(2, 8)):
        hit("CSR_CONFLICT_1_DIFFERENT")
    if len(seen["clear"]) == 3:
        hit("CSR_UPD_2_ZERO")
    if len(seen["set"]) == 3:
        hit("CSR_UPD_2_ONE")
    if len(seen["sticky"]) == 4 * sum(STICKY.values()):
        hit("CSR_STICKY_1")
    if quiet and seen["quiet_up"] & seen["quiet_down"]:
        hit("CSR_STICKY_5")


def active_inputs(inputs):
    """Drop only payloads qualified by an inactive enable."""
    writes = [port if port["we"] else None for port in inputs["wr_i"]]
    return writes, update_values(inputs), inputs["flag_i"]


def at_reset(outputs):
    return (all(value == int(name in ("mcd_en", "scd_en")) for name, value in outputs["cr_o"].items())
            and not any(outputs["sr_o"].values()))


def sample(cycles, hit):
    """Inspect adjacent port snapshots. Never credit an unobserved last edge."""
    seen = defaultdict(set)
    quiet = not any(any_flags(c["in"]) for c in cycles)
    full = (1 << 11) - 1
    occupied = stalls = resets = advances = bubbles = 0
    held = last_seq = None
    last_alu = []
    just_released = suppressed = set()
    saw_reset = False

    for current, following in zip(cycles, cycles[1:]):
        inputs = current["in"]
        old, new = current["out"], following["out"]
        pipe = inputs["pipe_i"]
        active = active_inputs(inputs)
        if not inputs["rst_n"]:
            if at_reset(new):
                if occupied == full and not at_reset(old):
                    hit("PIPE_RST_1")
                if stalls and not pipe["step"] and active == held and any(held[0]) and not at_reset(old):
                    hit("PIPE_RST_2")
                if saw_reset and all(read(old, *dst) != read(new, *dst) for dst in REGISTERS):
                    hit("CSR_RST_1")
            saw_reset = True
            resets += 1
            occupied = stalls = advances = bubbles = 0
            held = last_seq = None
            last_alu.clear()
            just_released = suppressed = set()
            continue

        if resets and at_reset(old):
            if resets == 4:
                hit("PIPE_ENV_QUIESCE_1_FOUR")
            if resets > 4:
                hit("PIPE_ENV_QUIESCE_1_LONG")
        resets = 0
        if not pipe["step"]:
            if not stalls:
                held = active
            if active != held or pipe["iss"] or new != old:
                held = None
            stalls += 1
            just_released = suppressed = set()
            continue

        writes = sample_writes(inputs, old, new, active[1], seen, hit)
        updates = sample_updates(inputs, old, new, active[1], seen, hit)
        cleared, rising = sample_flags(inputs, old["sr_o"], new["sr_o"], writes, seen, hit)
        if rising & suppressed:
            hit("CSR_STICKY_3_RETRY")
        suppressed = cleared
        if just_released & writes:
            hit("CSR_STEP_1_REUSE")
        just_released = set()

        if stalls:
            if active == held:
                length = "ONE" if stalls == 1 else "MANY"
                if advances:
                    hit("PIPE_ENV_STEP_1")
                if writes:
                    hit("PIPE_WB_1_" + length)
                    just_released = writes
                    if occupied == full:
                        hit("PIPE_STEP_1_" + length)
                    if stalls > 1:
                        hit("CSR_STEP_1")
                        hit("PIPE_ENV_STEP_2")
                if updates and rising:
                    hit("CSR_STEP_1_UPDATES")
            stalls = advances = 0
        advances += 1
        if advances >= 11 and writes:
            hit("PIPE_STEP_2")

        if pipe["iss"]:
            seq = pipe["seq"]
            if last_seq == 15 and seq == 0:
                hit("PIPE_SEQ_1")
            if last_seq is not None and bubbles and seq == (last_seq + 1) % 16:
                hit("PIPE_SEQ_2")
            if saw_reset and last_seq is None and seq == 0:
                hit("PIPE_SEQ_3")
            last_seq = seq
            bubbles = 0
        else:
            bubbles += 1
            if last_seq is not None and bubbles > 11 and not occupied and new == old:
                if not any(active[0]) and not active[1] and not any_flags(inputs):
                    hit("PIPE_EMPTY_1")

        alu = target(inputs["wr_i"][0])
        last_alu.append(alu in writes and alu[0] == CR)
        last_alu = last_alu[-3:]
        if occupied & 7 == 0b101 and last_alu == [True, False, True]:
            hit("PIPE_EMPTY_2")
        occupied = (occupied << 1 | pipe["iss"]) & full
        if advances >= 6 and occupied & 63 in (0b101010, 0b010101):
            hit("PIPE_STEP_3")

    finish_groups(seen, quiet, hit)
    if len(cycles) > 1 and not cycles[0]["in"]["rst_n"]:
        if all(len(c["out"]["cr_o"]) == 12 and len(c["out"]["sr_o"]) == 11
               and all(v is not None for bank in c["out"].values() for v in bank.values())
               for c in cycles[1:]):
            hit("CSR_OUT_1")
