"""Stimulus and coverage of dma_s2mm_dp. The reference model judges every cycle.

One cycle is a dictionary with the values of all inputs. ports.idle(name=value, ...) gives
all other inputs 0, ports.noise(rng, name=value, ...) gives them random values. ports.names
has the values of the enumerators. A trace is a list of cycles or a generator, which gets the
actual outputs of each cycle from its yield. ports.now() gives the outputs after the last
clock edge, for inputs that depend on them in the same cycle.
"""

import random
from collections import deque
from dataclasses import dataclass, field

LANE_LENGTHS = tuple((lane, length) for lane in range(4) for length in range(1, 5 - lane))
LONG_WAIT = 8
RANDOM_CYCLES = 8000


POINTS = {
    "S2DP_VALID_1": "No request with we low, and a completed write with a partial mask",
    **{f"S2DP_ENV_SEG_1_L{lane}_N{length}": f"Lane {lane}, length {length}, accepted and filled"
       for lane, length in LANE_LENGTHS},
    "S2DP_ENV_MEM_1_IMMEDIATE": "Grant on the first request cycle, followed by completion",
    "S2DP_ENV_MEM_1_WAIT": "Grant and completion after at least eight denied request cycles",
    "S2DP_ENV_MEM_2_MIN": "Completion one cycle after grant",
    "S2DP_ENV_MEM_2_MAX": "Completion eight cycles after grant",
    "S2DP_ALLOC_1": "An offered segment is held off by full slot occupancy",
    "S2DP_ALLOC_2": "A full queue grants, then allocates and becomes full again",
    "S2DP_FILL_1": "Consecutive words cross a slot boundary",
    "S2DP_FILL_2": "The only unfilled slot fills, then allocation restores readiness",
    "S2DP_READY_1": "The only remaining word position is filled and ready drops",
    "S2DP_READY_2": "A slot fills as another is allocated and ready stays high",
    **{f"S2DP_REQ_1_L{lane}_N{length}": f"Lane {lane}, length {length}, written with its exact mask"
       for lane, length in LANE_LENGTHS},
    "S2DP_REQ_2": "A younger slot fills while the older request waits and holds",
    "S2DP_FREE_1": "Two grants on consecutive cycles, both complete",
    "S2DP_FREE_1_DEPTH8": "Eight accepted writes in flight, then the eighth completes",
    "S2DP_DONE_1": "At least three writes in flight across two BD records, all complete",
    "S2DP_FLUSH_1_WORD": "Flush during a stream handshake, then slots and count clear",
    "S2DP_FLUSH_1_GRANT": "Flush during a grant, whose write still completes",
    "S2DP_FLUSH_1_DONE": "Flush during a completion, then slots and count clear",
    "S2DP_FLUSH_1_ALLOC": "Flush during allocation, then the new slot is absent",
    "S2DP_FLUSH_1_ALL": "Flush during a handshake, grant, completion and allocation together",
    "S2DP_FLUSH_2": "Consecutive flush cycles both clear slots and count",
    "S2DP_IDLE_1_SLOTS": "Idle is low with slots only",
    "S2DP_IDLE_1_WRITES": "Idle is low with accepted writes only",
    "S2DP_COUNT_1": "First word of the next BD changes a preceding nonzero count to one",
    "S2DP_COUNT_1_LIMIT": "A full-length BD advances from 16382 to 16383",
    "S2DP_COUNT_2": "Hard reset clears a previously nonzero count",
    "S2DP_COUNT_2_RESET_DONE": "Completion on reset, with younger writes canceled",
    "S2DP_STALL_1_STARVE": "An available word position with no offered data raises starve",
    "S2DP_STALL_1_BLOCKED": "A word held off by six full slots raises blocked",
    "S2DP_STALL_2": "A word held off with no task does not raise blocked",
    "S2DP_ORDER_1": "A whole BD reaches ordered write completion under random backpressure",
    "S2DP_ORDER_2": "Two different words complete at the same word address",
    "S2DP_NO_PARTIAL_1": "The source pauses halfway through a segment before it is written",
    "S2DP_RATE_1_LEN1": "At least 64 consecutive words in single-word segments",
    "S2DP_RATE_1_LEN4": "At least 64 consecutive words in four-word segments",
    "HS_HOLD_1_ONE": "A held word handshakes after exactly one backpressure cycle",
    "HS_HOLD_1_MANY": "A held word handshakes after multiple backpressure cycles",
    "HS_HOLD_2": "The source holds under full-slot backpressure and transfers more words",
    "HS_HOLD_2_FLUSH": "The same held word survives flush and later handshakes",
    "HS_NO_WAIT_1": "Valid rises after at least eight ready-low cycles and the word transfers",
    "HS_ORDER_1": "Consecutive stream handshakes are observed at ordered writes",
    "HS_ORDER_2": "Independent valid and ready gaps between transfers under random timing",
}
EXCLUDED = {}


def packet(layout, record):
    """Group a sequence of (row, lane, length) tuples into one BD."""
    return [
        dict(valid=1, row=row, lane=lane, len=length, rec=record,
             first=int(index == 0), last=int(index == len(layout) - 1))
        for index, (row, lane, length) in enumerate(layout)
    ]


def random_packet(rng):
    """Generate a BD and split it at row and inner-dimension boundaries."""
    address = rng.choice([0, 1, 2, 3, 0x3ffc, 0x3fff]) if rng.random() < 0.12 else rng.getrandbits(14)
    words = rng.randint(1, 48)
    inner = rng.choice([0, 0, 2, 3, 4, 5, 8])
    stride = rng.choice([1, 1, 1, 1, 2, 3, 4, 8192, rng.randint(1, 8192)])
    outer_stride = rng.choice([1, 4, 8, 16, rng.randint(1, 8192)])
    layout = []
    index = 0
    while index < words:
        outer_index, inner_index = divmod(index, inner) if inner else (0, index)
        word_address = (address + inner_index * stride + outer_index * outer_stride) & 0x3fff
        row, lane = divmod(word_address, 4)
        length = 1
        if stride == 1:
            length = min(4 - lane, words - index, inner - inner_index if inner else words)
        layout.append((row, lane, length))
        index += length
    return packet(layout, rng.getrandbits(2))


class SegmentSource:
    """An AGEN-style source. A stalled segment holds until accepted or cleared."""

    def __init__(self):
        self.pending = deque()
        self.valid = False

    def load(self, segments):
        self.pending.extend(segments)

    def drive(self, offer, noise):
        self.valid = self.valid or bool(offer and self.pending)
        return self.pending[0] if self.valid else dict(noise, valid=0)

    def advance(self, ready, clear):
        if clear:
            self.pending.clear()
            self.valid = False
        elif self.valid and ready:
            self.pending.popleft()
            self.valid = False


class StreamSource:
    """Offer a whole AXIS word independently of ready and hold it as required."""

    def __init__(self):
        self.word = None

    def drive(self, offer, noise, reset):
        if reset:
            return noise
        if offer and self.word is None:
            self.word = dict(noise, tvalid=1)
        return self.word if self.word is not None else dict(noise, tvalid=0)

    def advance(self, ready, reset):
        if ready or reset:
            self.word = None


class Bank:
    """One grant and one ordered completion per cycle, with independent timing."""

    def __init__(self):
        self.due = deque()

    def response(self, cycle, request, grant, noise):
        return dict(noise, gnt=int(request and grant),
                    wdone=int(bool(self.due and self.due[0] == cycle)))

    def advance(self, cycle, accepted, delay, reset):
        if reset:
            self.due.clear()
            return
        if self.due and self.due[0] == cycle:
            self.due.popleft()
        if accepted:
            # At most one grant per cycle, so the previous deadline plus one
            # cannot put this write past its own eight-cycle deadline.
            due = cycle + delay
            if self.due:
                due = max(due, self.due[-1] + 1)
            self.due.append(due)


class Stimulus:
    """Drive the peer models and advance them using the actual handshakes."""

    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.segments = SegmentSource()
        self.stream = StreamSource()
        self.bank = Bank()
        self.cycle = 0

    def beat(self, *, choose_seg=False, choose_word=False, grant=False, delay=1,
             flush=False, reset=False):
        values = self.ports.noise(self.rng, rst_n=int(not reset), flush_i=int(flush))
        request = self.ports.now()["mem_req_o"]["req"] if self.cycle else 0
        values["mem_rsp_i"] = self.bank.response(self.cycle, request, grant, values["mem_rsp_i"])
        values["seg_i"] = self.segments.drive(choose_seg, values["seg_i"])
        self.ports.stream_offer = not reset and (choose_word or self.stream.word is not None)
        values["in_i"] = self.stream.drive(choose_word, values["in_i"], reset)
        result = yield values
        self.ports.stream_offer = None
        self.bank.advance(self.cycle, result["mem_req_o"]["req"] and values["mem_rsp_i"]["gnt"],
                          delay, reset)
        self.segments.advance(result["seg_ready_o"], reset or flush)
        self.stream.advance(result["in_ready_o"], reset)
        self.cycle += 1


class Phases:
    """Pick a new probability after each independently timed phase."""

    def __init__(self, probabilities):
        self.probabilities = probabilities
        self.until = 0
        self.probability = 0

    def choose(self, cycle, rng):
        if cycle == self.until:
            self.until += rng.randint(20, 100)
            self.probability = rng.choice(self.probabilities)
        return rng.random() < self.probability


def random_trace(ports, rng):
    """Mix independently changing source rates, bank stalls, resets and flushes."""
    source = Stimulus(ports, rng)
    segment_offer = Phases((0.05, 0.3, 0.8, 1.0, 1.0))
    word_offer = Phases((0.05, 0.4, 0.8, 1.0, 1.0))
    grant_offer = Phases((0.0, 0.15, 0.5, 1.0, 1.0))
    reset_left = 0
    flush_left = 0
    previous_flush = False

    for cycle in range(RANDOM_CYCLES):
        if not reset_left and (cycle == 0 or rng.random() < 0.004):
            reset_left = rng.randint(1, 3)
        if not flush_left and rng.random() < 0.012:
            flush_left = rng.choice([1, 1, 1, 2, 3, 5])
        reset = reset_left > 0
        flush = flush_left > 0
        if not source.segments.pending and not (reset or previous_flush) and rng.random() < 0.75:
            source.segments.load(random_packet(rng))

        yield from source.beat(
            choose_seg=segment_offer.choose(cycle, rng),
            choose_word=word_offer.choose(cycle, rng),
            grant=grant_offer.choose(cycle, rng) and cycle < RANDOM_CYCLES - 8,
            delay=rng.randint(1, 8), reset=reset, flush=flush,
        )
        reset_left -= int(reset)
        flush_left -= int(flush)
        previous_flush = flush


def sustained_burst(ports, seed, layout, wait_for_first_word=False):
    """Feed one BD at line rate and drain its final writes."""
    driver = Stimulus(ports, random.Random(seed))
    yield from driver.beat(reset=True)
    if wait_for_first_word:
        for _ in range(LONG_WAIT):
            yield from driver.beat()
        yield from driver.beat(choose_word=True)
    driver.segments.load(packet(layout, record=3))
    words = sum(length for _, _, length in layout)
    for index in range(words + 10):
        yield from driver.beat(choose_seg=True, choose_word=index <= words, grant=True)


def directed(ports):
    singles = [(row, row % 4, 1) for row in range(80)]
    max_bd = [(row, 0, 4) for row in range(4095)] + [(4095, 0, 3)]
    return [
        ("valid before ready and single-word line rate",
         sustained_burst(ports, 1, singles, wait_for_first_word=True)),
        ("full-row line rate and maximum BD count", sustained_burst(ports, 2, max_bd)),
    ]


@dataclass(eq=False)
class Descriptor:
    """Coverage tags for segments between observed first and last markers."""

    record: int
    complete: bool = True
    pressured: bool = False


@dataclass
class Transfer:
    segment: dict
    descriptor: Descriptor
    words: list = field(default_factory=list)
    points: set = field(default_factory=set)
    wait: int = 0
    grant_cycle: int = 0
    ordered: bool = True

    @property
    def length(self):
        return self.segment["len"]

    @property
    def remaining(self):
        return self.length - len(self.words)

    def matches(self, request):
        lane = self.segment["lane"]
        mask = ((1 << self.length) - 1) << lane
        return (
            request["req"] and request["we"] and self.remaining == 0
            and request["addr"] == self.segment["row"] and request["wmask"] == mask
            and all(request["wdata"] >> (32 * index) & 0xffffffff == word
                    for index, word in enumerate(self.words, lane))
        )


class StreamCoverage:
    def __init__(self):
        self.ready_low = 0
        self.held_word = None
        self.held_cycles = 0
        self.held_blocked = False
        self.held_flush = False
        self.no_wait = False
        self.resume = False
        self.previous_word = False
        self.transferred = False
        self.gaps = set()

    def observe(self, inputs, outputs, transfer, hit, random_timing):
        stream = inputs["in_i"]
        ready = outputs["in_ready_o"]
        valid = stream["tvalid"]
        if transfer is not None:
            if self.held_cycles and stream == self.held_word:
                hit("HS_HOLD_1_ONE" if self.held_cycles == 1 else "HS_HOLD_1_MANY")
                if self.no_wait:
                    hit("HS_NO_WAIT_1")
                if self.held_flush:
                    hit("HS_HOLD_2_FLUSH")
            if self.resume:
                transfer.points.add("HS_HOLD_2")
            self.resume = self.held_blocked and stream == self.held_word
            self.held_cycles = 0
            self.held_blocked = self.held_flush = self.no_wait = False
            if self.previous_word:
                transfer.points.add("HS_ORDER_1")
            if len(self.gaps) == 2 and random_timing:
                transfer.points.add("HS_ORDER_2")
                self.gaps.clear()
            self.transferred = True
        elif not ready and valid:
            if not self.held_cycles:
                self.held_word = stream
                self.no_wait = self.ready_low >= LONG_WAIT
            self.held_cycles += 1
            self.held_blocked |= bool(outputs["blocked_o"])
            self.held_flush |= bool(inputs["flush_i"])
            if self.transferred:
                self.gaps.add("ready")
        elif ready and self.transferred:
            self.gaps.add("valid")

        self.previous_word = transfer is not None
        self.ready_low = 0 if ready else self.ready_low + 1
        if inputs["flush_i"]:
            self.previous_word = self.transferred = False
            self.gaps.clear()


class Coverage:
    """Associate actual grants and completions with observed stream transfers."""

    def __init__(self, hit, random_timing):
        self.hit = hit
        self.random_timing = random_timing
        self.slots = deque()
        self.writes = deque()
        self.descriptor = None
        self.completed_addresses = {}
        self.stream = StreamCoverage()
        self.rate_length = 0
        self.rate_count = 0
        self.previous_grant = False
        self.previous_flush = False
        self.previous_fill = None
        self.closed_input = False
        self.freed_full_queue = False
        self.saw_invalid_request = False
        self.saw_invalid_record = False

    def allocate(self, segment):
        if segment["first"] or self.descriptor is None:
            self.descriptor = Descriptor(segment["rec"], complete=bool(segment["first"]))
        self.descriptor.complete &= self.descriptor.record == segment["rec"]
        self.slots.append(Transfer(segment, self.descriptor))
        if segment["last"]:
            self.descriptor = None

    def complete(self, cycle, outputs):
        write = self.writes.popleft()
        if not outputs["seg_done_o"] or outputs["seg_rec_o"] != write.segment["rec"]:
            return None
        age = cycle - write.grant_cycle
        if age == 1:
            self.hit("S2DP_ENV_MEM_2_MIN")
        if age == 8:
            self.hit("S2DP_ENV_MEM_2_MAX")

        if not write.ordered:
            write.descriptor.complete = False
            return write
        for name in sorted(write.points):
            self.hit(name)
        if self.saw_invalid_request and self.saw_invalid_record and write.length < 4:
            self.hit("S2DP_VALID_1")
        segment = write.segment
        self.hit(f"S2DP_REQ_1_L{segment['lane']}_N{write.length}")
        if segment["last"] and write.descriptor.complete and write.descriptor.pressured and self.random_timing:
            self.hit("S2DP_ORDER_1")

        for lane, word in enumerate(write.words, segment["lane"]):
            address = (segment["row"], lane)
            if address in self.completed_addresses and self.completed_addresses[address] != word:
                self.hit("S2DP_ORDER_2")
            self.completed_addresses[address] = word
        return write

    def accept(self, cycle, request):
        write = self.slots.popleft()
        write.ordered = write.matches(request)
        write.grant_cycle = cycle
        if write.wait == 0:
            write.points.add("S2DP_ENV_MEM_1_IMMEDIATE")
        if write.wait >= LONG_WAIT:
            write.points.add("S2DP_ENV_MEM_1_WAIT")
        if self.previous_grant:
            write.points.add("S2DP_FREE_1")
        self.writes.append(write)
        if len(self.writes) == 8:
            write.points.add("S2DP_FREE_1_DEPTH8")
        if (len(self.writes) >= 3 and len({item.descriptor for item in self.writes}) == 2
                and len({item.descriptor.record for item in self.writes}) == 2):
            write.points.add("S2DP_DONE_1")
        return write

    def fill(self, slot, stream, outputs, following, allocation):
        first_word = not slot.words
        finished = slot.remaining == 1
        only_space = sum(item.remaining for item in self.slots) == 1
        slot.words.append(stream["tdata"])
        if first_word:
            segment = slot.segment
            self.hit(f"S2DP_ENV_SEG_1_L{segment['lane']}_N{slot.length}")
            if segment["first"] and outputs["count_o"] > 1 and following["count_o"] == 1:
                self.hit("S2DP_COUNT_1")

        if (first_word and self.previous_fill is not None and self.previous_fill is not slot
                and following["count_o"]):
            slot.points.add("S2DP_FILL_1")
        if finished and allocation and following["in_ready_o"]:
            self.hit("S2DP_READY_2")
        if only_space and not allocation and not following["in_ready_o"]:
            self.hit("S2DP_READY_1")
        if outputs["count_o"] == 16382 and following["count_o"] == 16383 and slot.segment["last"] and finished:
            self.hit("S2DP_COUNT_1_LIMIT")
        self.closed_input = only_space and not allocation and not following["in_ready_o"]
        self.previous_fill = slot if finished else None

    def check_rate(self, slot, segment, request, grant, following):
        length = slot.length if slot is not None and segment["valid"] and (not request or grant) else 0
        if length != self.rate_length:
            self.rate_count = 0
            self.rate_length = length
        if length in (1, 4):
            self.rate_count += 1
            if self.rate_count >= 64 and following["count_o"]:
                self.hit(f"S2DP_RATE_1_LEN{length}")

    def check_flush(self, filling, write, completed, allocation, following):
        flushed = (following["seg_ready_o"] and not following["in_ready_o"]
                   and not following["mem_req_o"]["req"] and following["count_o"] == 0
                   and following["idle_o"] == int(not self.writes))
        if flushed:
            if filling is not None:
                self.hit("S2DP_FLUSH_1_WORD")
            if completed is not None:
                self.hit("S2DP_FLUSH_1_DONE")
            if allocation:
                self.hit("S2DP_FLUSH_1_ALLOC")
            if write is not None:
                write.points.add("S2DP_FLUSH_1_GRANT")
                if filling is not None and completed is not None and allocation:
                    write.points.add("S2DP_FLUSH_1_ALL")
            if self.previous_flush:
                self.hit("S2DP_FLUSH_2")
        self.slots.clear()
        self.descriptor = None
        self.previous_fill = None
        self.closed_input = self.freed_full_queue = False
        self.rate_length = self.rate_count = 0
        return flushed

    def observe(self, cycle, inputs, outputs, following, rows):
        segment, stream, response = (inputs[name] for name in ("seg_i", "in_i", "mem_rsp_i"))
        request = outputs["mem_req_o"]
        head = self.slots[0] if self.slots else None
        filling = next((item for item in self.slots if item.remaining), None)
        full = len(self.slots) == rows
        allocate = bool(segment["valid"] and outputs["seg_ready_o"])
        grant = bool(head is not None and request["req"] and response["gnt"])
        handshake = bool(filling is not None and stream["tvalid"] and outputs["in_ready_o"])
        done = self.complete(cycle, outputs) if response["wdone"] and self.writes else None

        if not inputs["rst_n"]:
            cleared = (following["idle_o"] and following["count_o"] == 0
                       and following["seg_ready_o"] and not following["in_ready_o"]
                       and not following["mem_req_o"]["req"])
            if cleared and outputs["count_o"]:
                self.hit("S2DP_COUNT_2")
            if cleared and done is not None and self.writes and not following["seg_done_o"]:
                self.hit("S2DP_COUNT_2_RESET_DONE")
            self.__init__(self.hit, self.random_timing)
            return

        self.saw_invalid_request |= not request["req"] and not request["we"]
        self.saw_invalid_record |= not outputs["seg_done_o"]
        if full and segment["valid"] and not outputs["seg_ready_o"]:
            self.hit("S2DP_ALLOC_1")
        # Sample idle against the pre-completion outstanding state.
        had_writes = bool(done is not None or self.writes)
        if not outputs["idle_o"]:
            if self.slots and not had_writes:
                self.hit("S2DP_IDLE_1_SLOTS")
            if had_writes and not self.slots:
                self.hit("S2DP_IDLE_1_WRITES")
        if filling is not None and outputs["in_ready_o"] and not stream["tvalid"] and outputs["starve_o"]:
            self.hit("S2DP_STALL_1_STARVE")
        if full and filling is None and stream["tvalid"] and not outputs["in_ready_o"] and outputs["blocked_o"]:
            self.hit("S2DP_STALL_1_BLOCKED")
        if outputs["idle_o"] and stream["tvalid"] and not outputs["in_ready_o"] and not outputs["blocked_o"]:
            self.hit("S2DP_STALL_2")

        self.stream.observe(inputs, outputs, filling if handshake else None, self.hit, self.random_timing)
        if head is not None and request["req"] and not grant:
            head.wait += 1
            head.descriptor.pressured = True
            if (handshake and filling is not head and filling.remaining == 1
                    and head.matches(following["mem_req_o"]) and not inputs["flush_i"]):
                self.hit("S2DP_REQ_2")
        if filling is not None and not handshake:
            if not stream["tvalid"] and filling is head and not request["req"] and outputs["in_ready_o"]:
                if filling.remaining * 2 == filling.length:
                    filling.points.add("S2DP_NO_PARTIAL_1")

        if not inputs["flush_i"]:
            if self.freed_full_queue and allocate and not grant and not following["seg_ready_o"]:
                self.hit("S2DP_ALLOC_2")
            if self.closed_input and allocate and not outputs["in_ready_o"] and following["in_ready_o"]:
                self.hit("S2DP_FILL_2")
            self.check_rate(filling if handshake else None, segment, request["req"], grant, following)

        self.closed_input = False
        if handshake and not inputs["flush_i"]:
            self.fill(filling, stream, outputs, following, allocate)
        else:
            self.previous_fill = None
        write = self.accept(cycle, request) if grant else None
        self.previous_grant = grant
        self.freed_full_queue = full and grant
        if allocate:
            self.allocate(segment)
        self.previous_flush = (
            self.check_flush(filling if handshake else None, write, done, allocate, following)
            if inputs["flush_i"] else False
        )


def sample(cycles, hit):
    """Measure situations using only inputs and the actual outputs on each cycle."""
    if not cycles:
        return
    # Each trace starts with a hard reset, which may begin at unknown power-on.
    cover = Coverage(hit, cycles[0]["label"].startswith("random seed="))
    initialized = False
    for current, following in zip(cycles, cycles[1:]):
        inputs = current["in"]
        if initialized:
            cover.observe(current["index"], inputs, current["out"], following["out"], rows=6)
        initialized |= not inputs["rst_n"]
