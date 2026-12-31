"""Port stimulus and functional coverage for ct_evt."""

import random
from typing import NamedTuple

from ct_evt_env import CFG_FIELDS, CFG_WINDOWS
from ct_evt_model import CORE_SOURCES, IRQ_SOURCES, MEMORY_SOURCES, XEVT, input_bit
from perf_stimulus import control_word, control_word_high

TIMER_CONTROL = 0x000
EVENT_GENERATE = 0x008
TIMER_COMPARE_LO = 0x0F0
TIMER_LOW = 0x0F8
EVENT_STATUS = 0x200
PERF_COMPARE = 0x80
PERF_COUNTER = 0x20
EVENT_LANES = (0, 2)
SOURCE_MAPS = {0: CORE_SOURCES, 2: MEMORY_SOURCES}
M32 = (1 << 32) - 1

LANES = ("CORE_EVT", "CORE_PERF", "MEM_EVT", "MEM_PERF")
COUNTERS = {0: 4, 2: 2}
EVT_OFFSETS = (0, 8, 0xF0, 0xF4, 0xF8, 0xFC, *range(0x200, 0x218, 4))


def perf_offsets(count):
    return (0, *((4,) if count == 4 else ()), 8, *range(0x20, 0x20 + 4 * count, 4),
            *range(0x80, 0x80 + 4 * count, 4))


REGISTERS = (EVT_OFFSETS, perf_offsets(4), EVT_OFFSETS, perf_offsets(2))
RESERVED = ({0: 0xFF00, 8: 0}, {0: 0x7F7F7F7F, 4: 0x7F7F7F7F, 8: 0x7F7F7F7F},
            {0: 0xFF00, 8: 0}, {0: 0x7F7F7F7F, 8: 0x00007F7F})


def gaps(lane):
    size = CFG_WINDOWS[lane][1]
    return tuple(left + 4 for left, right in zip(REGISTERS[lane], (*REGISTERS[lane][1:], size))
                 if right > left + 4)


GAPS = tuple(gaps(lane) for lane in range(4))
UNIMPLEMENTED_MEMORY_COUNTERS = (0x04, 0x28, 0x2C, 0x88, 0x8C)
CFG_PROBES = (*GAPS[:3], tuple(sorted(set(GAPS[3]) | set(UNIMPLEMENTED_MEMORY_COUNTERS))))

# Each child responds on the cycle immediately after acceptance.
EXCLUDED = {
    "CFG_ACK_2": "oxd_evt EVT_REG / oxd_perf PERF_REG fix the latency at one cycle.",
    "CFG_ACK_3": "There is no intervening unacknowledged cycle to abort; reset on the response is covered.",
}


def listed_events(lane):
    return {1, 4, *SOURCE_MAPS[lane], *range(5, 5 + COUNTERS[lane]), *range(124, 128)}


def coverage_points():
    points = {"CEVT_IRQ_2_ZERO": "All interrupt inputs and irq_o are low.",
              "CEVT_IRQ_2_CLEARED": "The last interrupt source falls and irq_o falls in that cycle.",
              "CEVT_TIMER_1_EQUAL": "After reset, both timer samples agree at zero and after counting."}
    points.update({f"CEVT_IRQ_1_{i}": f"Only {path} drives irq_o."
                   for i, path in enumerate(IRQ_SOURCES)})
    points.update({f"CEVT_XEVT_{i}": f"Only output bit {i} follows its input on the next cycle."
                   for i in range(len(XEVT))})
    for lane in EVENT_LANES:
        side = LANES[lane]
        points.update({
            f"CEVT_MAP_1_{side}_{number}": f"EVENT_STATUS isolates event {number}."
            for number in sorted(listed_events(lane))
        })
        if lane == 2:
            points.update({f"CEVT_MAP_1_{side}_102_CH{ch}": f"Channel {ch} alone sets event 102."
                           for ch in range(4)})
        points.update({
            f"CEVT_MAP_2_{side}_{word}": f"All unassigned bits in status word {word} read zero."
            for word in range(4)
        })
        for cause in ("WRITE", "EVENT"):
            points[f"CEVT_TIMER_2_{side}_{cause}"] = f"{cause} clears only the {side} timer."
    for lane, side in enumerate(LANES):
        for point, desc in (
            ("CFG_ENV_HOLD_1_ACCEPT", "Request starts with ack low and is held until ack."),
            ("CFG_ENV_HOLD_1_ACK", "Request and all three shared fields are unchanged on ack."),
            ("CFG_ENV_HOLD_2_WITHDRAW", "First reset cycle has ack with the request withdrawn."),
            ("CFG_ENV_ADDR_1_FIRST", "First aligned address is accepted and acknowledged."),
            ("CFG_ENV_ADDR_1_LAST", "Last aligned address is accepted and acknowledged."),
            ("CFG_ACK_1_FIXED", "An accepted request gets precisely one cycle of ack."),
            ("CFG_ONCE_1_DIFFERENT", "Different access is accepted immediately after ack."),
            ("CFG_ONCE_1_IDENTICAL", "Identical access is accepted immediately after ack."),
            ("CFG_ONCE_2_RESET", "Reset immediately after ack with the request still high."),
            ("CFG_ONCE_3_IDLE", "At least two cycles without request or ack after an ack."),
            ("CFG_RDATA_1_NONZERO", "Read acknowledged with a nonzero value."),
            ("CFG_RDATA_2_WRITE", "Write acknowledged with zero read data."),
            ("CFG_RDATA_3_RESET", "Nonzero read response on the first reset cycle."),
        ):
            points[f"{point}_{side}"] = desc
        for offset in CFG_PROBES[lane]:
            for kind in ("READ", "WRITE"):
                points[f"CFG_RAZ_WI_1_{side}_{offset:03X}_{kind}"] = f"{kind} in hole {offset:#x}."
        for offset in RESERVED[lane]:
            points[f"CFG_RAZ_WI_2_{side}_{offset:03X}"] = f"All-ones write and masked read at {offset:#x}."
    return points


POINTS = coverage_points()


def pulse(ports, path):
    beat = ports.idle()
    *fields, bit = path
    target = beat
    for field in fields[:-1]:
        target = target[field]
    target[fields[-1]] |= 1 << bit
    return beat


class Trace:
    def __init__(self, ports):
        self.ports = ports
        self.cycles = [ports.idle(rst_n=0)]

    def gap(self, count=1):
        self.cycles.extend(self.ports.idle() for _ in range(count))

    def emit(self, path):
        self.cycles.append(pulse(self.ports, path))

    def access(self, lane, offset, data=None, expected=None, reset_ack=False):
        beat = self.ports.idle(cfg_req_i=1 << lane, cfg_we_i=int(data is not None),
                               cfg_addr_i=CFG_WINDOWS[lane][0] + offset,
                               cfg_wdata_i=0 if data is None else data)
        ack = dict(beat, rst_n=0, cfg_req_i=0) if reset_ack else beat
        self.cycles.extend((beat, ack if expected is None else
                            (ack, {("cfg_rdata_o", lane): expected})))

    def read_status(self, lane, bitmap, first_word=0):
        for word in (*range(first_word, 4), *range(first_word)):
            self.access(lane, EVENT_STATUS + 4 * word, expected=(bitmap >> (32 * word)) & M32)


def count_event(ports, lane, counter, event, delays):
    trace = Trace(ports)
    trace.access(lane + 1, PERF_COMPARE + 4 * counter, data=len(delays))
    selected = [0, 0, 0, 0]
    selected[counter] = event
    if counter < 2:
        trace.access(lane + 1, 0, data=control_word(2, selected, selected))
    else:
        trace.access(lane + 1, 4, data=control_word_high(selected, selected))
    trace.access(lane, TIMER_CONTROL, data=(5 + counter) << 8)
    for delay in delays:
        trace.gap(delay)
        trace.emit(SOURCE_MAPS[lane][event][0])

    # The last source at t updates the count at t+2 and clears the timer at t+4.
    trace.access(lane + 1, PERF_COUNTER + 4 * counter, expected=len(delays) - 1)
    trace.gap()
    trace.access(lane, TIMER_LOW, expected=0)
    trace.access(lane + 1, PERF_COUNTER + 4 * counter, expected=len(delays))
    trace.access(lane, EVENT_STATUS + 4 * (event // 32), data=1 << (event % 32))
    trace.read_status(lane, 2 | (1 << (5 + counter)))
    trace.read_status(2 - lane, 2)
    return trace.cycles


def event_probe(ports, lane, event, path=None):
    trace = Trace(ports)
    if path is not None:
        trace.emit(path)
        trace.gap()
    elif event != 1:
        trace.access(lane, EVENT_GENERATE, data=event)
    else:
        trace.gap()
    trace.read_status(lane, 2 | (1 << event), first_word=event // 32)
    trace.read_status(2 - lane, 2)
    return trace.cycles


def all_sources(ports):
    trace = Trace(ports)
    excluded = ("rst_n", "cfg_req_i", *CFG_FIELDS)
    trace.cycles.append(ports.idle(**{
        name: ports.unpack(port, (1 << ports.width(port)) - 1)
        for name, port in ports.inputs.items() if name not in excluded
    }))
    trace.gap()
    for lane, sources in SOURCE_MAPS.items():
        trace.read_status(lane, 2 | sum(1 << event for event in sources))
    return trace.cycles


def timer_probe(ports, lane, event_clear):
    trace = Trace(ports)
    trace.access(2, TIMER_LOW, expected=0)
    trace.access(2, TIMER_LOW, expected=2)
    if event_clear:
        trace.access(lane, TIMER_CONTROL, data=4 << 8)
        trace.access(lane, TIMER_COMPARE_LO, data=10)
        trace.gap(2)
        trace.access(lane, TIMER_LOW, expected=10)
        # Compare at t=11, event at t=12, clear at t=13.
        trace.access(2, TIMER_LOW, expected=0 if lane == 2 else 12)
        trace.access(0, TIMER_LOW, expected=2 if lane == 0 else 14)
    else:
        trace.access(lane, TIMER_CONTROL, data=1 << 31)
        # Clear at t=6, where the writing lane still has its ack.
        trace.access(2, TIMER_LOW, expected=1 if lane == 2 else 6)
        trace.access(0, TIMER_LOW, expected=3 if lane == 0 else 8)
    for bank in EVENT_LANES:
        trace.read_status(bank, 2 | (16 if event_clear and bank == lane else 0))
    return trace.cycles


def config_reset(ports, lane):
    trace = Trace(ports)
    if lane in EVENT_LANES:
        trace.gap()
        offset, value = EVENT_STATUS, 2
    else:
        offset, value = PERF_COMPARE, 7
        trace.access(lane, offset, data=value)
    trace.access(lane, offset, expected=value, reset_ack=True)
    trace.gap()
    trace.access(lane, offset)
    trace.cycles.append(dict(trace.cycles[-1], rst_n=0))
    trace.gap(2)
    trace.access(lane, offset, expected=2 if lane in EVENT_LANES else 0)
    return trace.cycles


def config_registers(ports, lane):
    trace = Trace(ports)
    trace.access(lane, 0)
    trace.access(lane, CFG_WINDOWS[lane][1] - 4, expected=0)
    for offset in CFG_PROBES[lane]:
        if lane in EVENT_LANES:
            trace.emit(next(iter(SOURCE_MAPS[lane].values()))[0])
            trace.gap()
        trace.access(lane, offset, data=M32)
        trace.access(lane, offset, expected=0)
        for register in REGISTERS[lane]:
            trace.access(lane, register)
    for offset, mask in RESERVED[lane].items():
        trace.access(lane, offset, data=M32)
        trace.access(lane, offset, expected=mask)
    return trace.cycles


def directed(ports):
    rng = random.Random(31)
    traces = [
        (f"{side} {pace} event count", count_event(ports, lane, 0, event, delays))
        for pace, delays in (("immediate", (0, 0)),
                             ("short delay", (rng.randint(1, 7), rng.randint(1, 7))),
                             ("long delay", (32, 48)))
        for side, lane, event in (("core", 0, 33), ("memory", 2, 19))
    ]
    for lane, sources in SOURCE_MAPS.items():
        for number, paths in sources.items():
            traces.extend((f"event {lane}:{number} {path}", event_probe(ports, lane, number, path))
                          for path in paths)
        for event in (1, *range(124, 128)):
            traces.append((f"generated event {lane}:{event}", event_probe(ports, lane, event)))
        for counter in range(1, COUNTERS[lane]):
            event = 33 if lane == 0 else 19
            traces.append((f"counter {lane}:{counter}", count_event(ports, lane, counter, event, (0, 1))))
        for event_clear in (False, True):
            traces.append((f"timer {lane} event_clear={event_clear}", timer_probe(ports, lane, event_clear)))
    traces.append(("all event sources", all_sources(ports)))
    for lane, side in enumerate(LANES):
        traces.append((f"{side} configuration reset", config_reset(ports, lane)))
        traces.append((f"{side} configuration registers", config_registers(ports, lane)))
    return traces


def selectors(lane):
    count = 4 if lane == 0 else 2
    return (0, 1, 4, *range(5, 5 + count), *SOURCE_MAPS[lane], *range(124, 128))


def random_access(rng, lane, reads_only=False):
    base, size = CFG_WINDOWS[lane]
    write = int(not reads_only and rng.random() < 0.55)
    if lane in EVENT_LANES:
        offsets = EVT_OFFSETS
        events = selectors(lane)
    else:
        offsets = perf_offsets(4)
        events = selectors(lane - 1)
    offset = rng.choice(offsets) if rng.random() < 0.85 else rng.randrange(0, size, 4)
    data = rng.getrandbits(32)
    if write and rng.random() < 0.8:
        if lane in EVENT_LANES:
            if offset == TIMER_CONTROL:
                data = rng.choice(events) << 8 | (rng.getrandbits(1) << 31)
            elif offset == EVENT_GENERATE:
                data = rng.randrange(124, 128)
            elif offset == TIMER_COMPARE_LO:
                data = rng.randrange(1, 256)
            elif offset == TIMER_COMPARE_LO + 4:
                data = 0
        elif offset in (0, 4, 8):
            choices = [rng.choice(events) for _ in range(4)]
            if offset != 8 and rng.random() < 0.5:
                choices[1] = choices[0]
                choices[3] = choices[2]
            data = sum(value << (8 * i) for i, value in enumerate(choices))
        elif offset in offsets:
            data = rng.choice((0, M32, rng.randrange(1, 16)))
    return dict(cfg_req_i=1 << lane, cfg_we_i=write, cfg_addr_i=base + offset, cfg_wdata_i=data)


def random_trace(ports, rng):
    """Mix independent bit traffic with four fixed-latency configuration lanes."""
    event_ports = [(name, port, ports.width(port)) for name, port in ports.inputs.items()
                   if name not in ("rst_n", "cfg_req_i", *CFG_FIELDS)]
    held = previous = None
    pause = 0
    for index in range(5000):
        sparse = (index // 160) % 2 == 0
        beat = {}
        for name, port, width in event_ports:
            value = rng.getrandbits(width)
            if sparse:
                for _ in range(5):
                    value &= rng.getrandbits(width)
            beat[name] = ports.unpack(port, value)
        if index == 0 or rng.random() < 0.006:
            if held is not None and rng.random() < 0.5:
                beat.update(held)
            else:
                beat.update(cfg_req_i=rng.getrandbits(4), cfg_we_i=rng.getrandbits(1),
                            cfg_addr_i=rng.getrandbits(20), cfg_wdata_i=rng.getrandbits(32))
            held = previous = None
            pause = 0
            beat["rst_n"] = 0
        elif held is not None:
            beat.update(held)
            held = None
        elif pause:
            pause -= 1
        elif index < 4999 and rng.random() < 0.65:
            if previous is None or rng.random() >= 0.08:
                previous = random_access(rng, rng.randrange(4), reads_only=index < 160)
            held = previous
            beat.update(held)
        else:
            pause = rng.choice((0, 1, 2, 8, 32)) if rng.random() < 0.22 else 0
        yield ports.idle(**beat)


class Access(NamedTuple):
    at: int
    lane: int
    offset: int
    write: int
    data: int
    rdata: int


def observed_accesses(cycles):
    accesses = {}
    for index in range(2, len(cycles)):
        before, after = cycles[index - 1:index + 1]
        req = before["in"]["cfg_req_i"]
        if (before["in"]["rst_n"] and req in (1, 2, 4, 8) and
                not before["out"]["cfg_ack_o"] & req and after["out"]["cfg_ack_o"] == req):
            lane = req.bit_length() - 1
            item = before["in"]
            offset = item["cfg_addr_i"] - CFG_WINDOWS[lane][0]
            accesses[index] = Access(index, lane, offset, item["cfg_we_i"],
                                     item["cfg_wdata_i"], after["out"]["cfg_rdata_o"][lane])
    return accesses


def sample_config(cycles, accesses, hit):
    for at, lane, offset, write, data, rdata in accesses.values():
        side = LANES[lane]
        req = 1 << lane
        before, after = (cycles[index]["in"] for index in (at - 1, at))
        next_two = cycles[at + 1:at + 3]
        if len(next_two) and not next_two[0]["out"]["cfg_ack_o"] & req:
            hit(f"CFG_ACK_1_FIXED_{side}")
        if after["rst_n"] and all(before[key] == after[key] for key in ("cfg_req_i", *CFG_FIELDS)):
            hit(f"CFG_ENV_HOLD_1_ACCEPT_{side}")
            hit(f"CFG_ENV_HOLD_1_ACK_{side}")
        if not after["rst_n"] and not after["cfg_req_i"] & req:
            hit(f"CFG_ENV_HOLD_2_WITHDRAW_{side}")
        if offset == 0:
            hit(f"CFG_ENV_ADDR_1_FIRST_{side}")
        if offset == CFG_WINDOWS[lane][1] - 4:
            hit(f"CFG_ENV_ADDR_1_LAST_{side}")

        earlier = accesses.get(at - 2)
        if earlier and earlier.lane == lane and cycles[at - 2]["in"]["rst_n"]:
            kind = "IDENTICAL" if (offset, write, data) == earlier[2:5] else "DIFFERENT"
            hit(f"CFG_ONCE_1_{kind}_{side}")
        if after["rst_n"] and after["cfg_req_i"] & req and next_two:
            following = next_two[0]
            if (not following["in"]["rst_n"] and following["in"]["cfg_req_i"] & req and
                    not following["out"]["cfg_ack_o"]):
                hit(f"CFG_ONCE_2_RESET_{side}")
        if len(next_two) == 2 and all(c["in"]["rst_n"] and not c["in"]["cfg_req_i"]
                                     and not c["out"]["cfg_ack_o"] for c in next_two):
            hit(f"CFG_ONCE_3_IDLE_{side}")

        if not write and rdata:
            hit(f"CFG_RDATA_1_NONZERO_{side}")
            if not after["rst_n"]:
                hit(f"CFG_RDATA_3_RESET_{side}")
        if write and not rdata:
            hit(f"CFG_RDATA_2_WRITE_{side}")
        if offset in CFG_PROBES[lane] and not rdata:
            if write and data == M32:
                hit(f"CFG_RAZ_WI_1_{side}_{offset:03X}_WRITE")
            if not write:
                hit(f"CFG_RAZ_WI_1_{side}_{offset:03X}_READ")
        if (not write and offset in RESERVED[lane] and rdata == RESERVED[lane][offset] and
                earlier and earlier[1:5] == (lane, offset, 1, M32) and
                cycles[at - 2]["in"]["rst_n"]):
            hit(f"CFG_RAZ_WI_2_{side}_{offset:03X}")


def observed_status(accesses):
    words = {lane: {} for lane in EVENT_LANES}
    for access in accesses.values():
        if access.lane in words and not access.write and EVENT_STATUS <= access.offset < EVENT_STATUS + 16:
            word = (access.offset - EVENT_STATUS) // 4
            words[access.lane][word] = access.rdata
    return {lane: sum(data << (32 * word) for word, data in bank.items())
            for lane, bank in words.items() if len(bank) == 4}


def sample_timers(cycles, accesses, status, hit):
    def timer_read(at, lane):
        access = accesses.get(at)
        return access if access and access[1:4] == (lane, TIMER_LOW, 0) else None

    reads = (timer_read(2, 2), timer_read(4, 2))
    if (cycles[0]["in"]["rst_n"] or not all(reads) or
            [read.rdata for read in reads] != [0, 2] or
            [cycles[read.at - 1]["out"]["timer_o"] for read in reads] != [0, 2]):
        return
    hit("CEVT_TIMER_1_EQUAL")
    for at, lane, offset, write, data, _ in accesses.values():
        if not write or lane not in EVENT_LANES or offset != TIMER_CONTROL:
            continue
        if data == 1 << 31:
            memory = timer_read(at + 2, 2)
            pair = (1, at) if lane == 0 else (at, 1)
            cause = "WRITE"
        elif data == 4 << 8:
            target = timer_read(at + 6, lane)
            compare = accesses.get(at + 2)
            if (not target or not compare or compare[1:4] != (lane, TIMER_COMPARE_LO, 1)
                    or not compare.data or target.rdata != compare.data or status.get(lane) != 18):
                continue
            memory = timer_read(at + 8, 2)
            pair = (0, at + 6) if lane == 0 else (at + 6, 0)
            cause = "EVENT"
        else:
            continue
        if memory and (cycles[memory.at - 1]["out"]["timer_o"], memory.rdata) == pair:
            hit(f"CEVT_TIMER_2_{LANES[lane]}_{cause}")
            if cause == "EVENT" and status.get(2 - lane) == 2:
                hit(f"CEVT_MAP_1_{LANES[lane]}_4")


def sample_event_map(cycles, accesses, status, hit):
    if not status or any(not cycle["in"]["rst_n"] for cycle in cycles[1:]):
        return
    for lane, sources in SOURCE_MAPS.items():
        side = LANES[lane]
        bitmap = status.get(lane, 0)
        dense = 2 | sum(1 << event for event in sources)
        if bitmap == dense and any(all(input_bit(cycle["in"], path)
                                       for paths in sources.values() for path in paths)
                                   for cycle in cycles[1:]):
            for word in range(4):
                hit(f"CEVT_MAP_2_{side}_{word}")
        if status.get(2 - lane) != 2 or not (bitmap & 2):
            continue
        if bitmap == 2:
            hit(f"CEVT_MAP_1_{side}_1")
            continue
        active = bitmap & ~2
        if active.bit_count() != 1:
            continue
        number = active.bit_length() - 1
        key = f"CEVT_MAP_1_{side}_{number}"
        if number in sources:
            pulses = [(event, bit) for cycle in cycles[1:] for event, paths in sources.items()
                      for bit, path in enumerate(paths) if input_bit(cycle["in"], path)]
            if len(pulses) == 1 and pulses[0][0] == number:
                hit(key)
                if lane == 2 and number == 102:
                    hit(f"{key}_CH{pulses[0][1]}")
        elif 124 <= number <= 127:
            if any(a[1:4] == (lane, EVENT_GENERATE, 1) and (a.data & 255) == number
                   for a in accesses.values()):
                hit(key)
        elif 5 <= number < 5 + COUNTERS[lane]:
            compare = PERF_COMPARE + 4 * (number - 5)
            count = PERF_COUNTER + 4 * (number - 5)
            compared = {a.data for a in accesses.values() if a[1:4] == (lane + 1, compare, 1)}
            counted = {a.rdata for a in accesses.values() if a[1:4] == (lane + 1, count, 0)}
            if (compared & counted) - {0}:
                hit(key)


def sample(cycles, hit):
    previous_irq = False
    for before, cycle in zip(cycles, cycles[1:]):
        inputs, outputs = cycle["in"], cycle["out"]
        asserted = [i for i, path in enumerate(IRQ_SOURCES) if input_bit(inputs, path)]
        if len(asserted) == 1 and outputs["irq_o"]:
            hit(f"CEVT_IRQ_1_{asserted[0]}")
        if not asserted and not outputs["irq_o"]:
            hit("CEVT_IRQ_2_ZERO")
            if previous_irq:
                hit("CEVT_IRQ_2_CLEARED")
        previous_irq = bool(asserted and outputs["irq_o"])
        xevt = outputs["evt_core_o"]
        if xevt.bit_count() == 1 and before["in"]["rst_n"]:
            bit = xevt.bit_length() - 1
            sources = [i for i, event in enumerate(XEVT) if input_bit(before["in"], CORE_SOURCES[event][0])]
            if sources == [bit]:
                hit(f"CEVT_XEVT_{bit}")
    accesses = observed_accesses(cycles)
    status = observed_status(accesses)
    sample_config(cycles, accesses, hit)
    sample_timers(cycles, accesses, status, hit)
    sample_event_map(cycles, accesses, status, hit)
