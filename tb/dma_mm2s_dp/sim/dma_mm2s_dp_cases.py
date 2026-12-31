"""Stimulus and coverage of dma_mm2s_dp. The reference model judges every cycle.

One cycle is a dictionary with the values of all inputs. ports.idle(name=value, ...) gives
all other inputs 0, ports.noise(rng, name=value, ...) gives them random values. ports.names
has the values of the enumerators. A trace is a list of cycles or a generator, which gets the
actual outputs of each cycle from its yield. ports.now() gives the outputs after the last
clock edge, for inputs that depend on them in the same cycle.
"""

import random
from collections import deque
from dataclasses import dataclass

LANE_LENGTHS = tuple((lane, length) for lane in range(4) for length in range(1, 5 - lane))
HEADER_FIELDS = {"COL": (21, 7), "ROW": (16, 5), "TYPE": (12, 3),
                 "OOO": (5, 6), "ID": (0, 5)}
LONG_WAIT = 8
SLOTS = 6

POINTS = {
    "M2DP_VALID_1": "Zero write fields on every defined beat",
    **{f"M2DP_ENV_SEG_1_L{lane}_N{length}": "Legal geometry accepted at the segment port"
       for lane, length in LANE_LENGTHS},
    "M2DP_ENV_MEM_1_IMMEDIATE": "Grant on the first request beat",
    "M2DP_ENV_MEM_1_WAIT": "Grant after at least eight ungranted request beats",
    **{f"M2DP_ENV_MEM_2_D{delay}": "Read returned at the indicated delay"
       for delay in (1, 2, 8)},
    "M2DP_ENV_CLOSE_1_OPEN": "Close an open packet with a zero TLAST and reach idle",
    "M2DP_ENV_CLOSE_1_CLOSED": "Close with no packet and remain idle without an output word",
    "M2DP_ENV_STATIC_1": "Headers at two or more distinct columns and rows",
    "M2DP_INFO_1": "Overlapping BDs with different settings both complete",
    **{f"M2DP_HDR_1_{name}": "Every bit in this field is observed both set and clear"
       for name in HEADER_FIELDS},
    "M2DP_HDR_1_RESERVED": "Reserved header bits observed zero",
    "M2DP_HDR_2_P0": "Header has parity bit zero and odd parity",
    "M2DP_HDR_2_P1": "Header has parity bit one and odd parity",
    "M2DP_ALLOC_1": "All six slots occupied and a segment is blocked",
    "M2DP_ALLOC_2": "Full queue releases a slot and accepts a segment on the next beat",
    "M2DP_ALLOC_2_WITHDRAW": "Previously rejected offer is withdrawn when the slot opens",
    "M2DP_ALLOC_2_REPLACE": "Different legal segment is accepted after rejection and reaches stream",
    "M2DP_REQ_1_CONSECUTIVE": "Ordered grants on successive cycles",
    "M2DP_REQ_1_GAPPED": "A grant is followed by a stalled request and a later grant",
    "M2DP_DATA_1_ALLOC": "Live read returns on the beat of a new allocation",
    "M2DP_DATA_1_TAKE": "Live read returns on the beat a data word enters the output",
    "M2DP_DATA_2": "A discarded read returns with no segment completion",
    "M2DP_OUT_1_RESET": "Synchronous reset clears the output",
    "M2DP_OUT_1_HOLD": "Blocked output word remains visible",
    "M2DP_OUT_1_HEADER": "First row becomes a visible header",
    "M2DP_OUT_1_DATA": "Readable row supplies a visible data word",
    "M2DP_OUT_1_DUMMY": "An empty open stream presents a zero TLAST under close or flush",
    "M2DP_OUT_1_EMPTY": "Unblocked output goes invalid without a word to load",
    "M2DP_OUT_2_HEADER": "Held header transfers and is followed by its first data word",
    "M2DP_OUT_2_DATA": "First data word following a header is held before transfer",
    **{f"M2DP_WORD_1_L{lane}_N{length}": "All selected words of this geometry transfer"
       for lane, length in LANE_LENGTHS},
    "M2DP_WORD_2_TLAST": "A BD final data word transfers with TLAST",
    "M2DP_WORD_2_NO_TLAST": "A BD final data word transfers with TLAST suppressed",
    **{f"M2DP_OPEN_1_BD{count}": "Complete headed packet with the indicated number of BDs"
       for count in (1, 2, 3)},
    "M2DP_OPEN_2": "A headerless BD transfers completely while the packet is initially closed",
    "M2DP_DONE_1": "Final word waits before generating completion",
    "M2DP_DONE_2": "A one-data-word BD completes",
    "M2DP_ZERO_1": "Invalid output holds zero data and TLAST on every defined beat",
    "M2DP_FLUSH_1_HANDSHAKE": "Flush and a stream handshake coincide",
    "M2DP_FLUSH_1_GRANT": "Flush accepts a read that later returns discarded",
    "M2DP_FLUSH_1_RETURN": "Flush coincides with a live segment completion",
    "M2DP_FLUSH_1_ALLOC": "Flush discards a simultaneous segment allocation",
    "M2DP_FLUSH_1_LOAD": "Flush coincides with a BD load",
    **{f"M2DP_FLUSH_2_{kind}": "Flush leaves the blocked word at the output"
       for kind in ("HEADER", "DATA", "FINAL")},
    "M2DP_IDLE_1_SLOTS": "Idle rises after the last occupied slots are discarded",
    "M2DP_IDLE_1_LOST": "Idle rises after the last discarded read returns",
    "M2DP_IDLE_1_OUTPUT": "Idle rises after the only remaining output word is accepted",
    "M2DP_IDLE_1_OUTPUT_EOP": "Idle rises when the only remaining word also closes a packet",
    "M2DP_STALL_1_BLOCKED": "Registered word is present and sink is stalled",
    "M2DP_STALL_1_STARVE": "Output could load while its oldest slot waits for data",
    "M2DP_ORDER_1": "Complete BD transfers across memory contention and sink backpressure",
    "M2DP_HDR_LATE_1": "First read returns in eight beats before its header appears",
    **{f"M2DP_CLOSED_1_{kind}": "Flush at this packet position followed by closure and idle"
       for kind in ("BEFORE_REQUEST", "WAIT_READ", "READABLE", "HEADER", "FIRST_DATA",
                    "MIDDLE_DATA", "FINAL_DATA", "BETWEEN_BD", "ALREADY_CLOSED", "HEADERLESS")},
    "M2DP_RATE_1_N1": "At least 65 consecutive data beats from single-word segments",
    "M2DP_RATE_1_N4": "At least 65 consecutive data beats from four-word segments",
    "HS_HOLD_1_OUT_ONE": "One blocked beat before the stream transfer",
    "HS_HOLD_1_OUT_MANY": "Multiple blocked beats before the stream transfer",
    "HS_HOLD_2_OUT": "At least one segment is accepted while the stream word is held",
    "HS_NO_WAIT_1_OUT": "Stream valid rises after at least eight beats with ready low",
    "HS_ORDER_1_OUT": "Consecutive stream handshakes",
    "HS_ORDER_2_OUT_VALID": "Stream transfers resume after a valid gap",
    "HS_ORDER_2_OUT_READY": "Stream transfers resume after a ready gap",
    # Additional boundary and collision cases.
    "M2DP_DATA_2_RESUME": "Discarded return followed by a live return on the next beat",
    "M2DP_DATA_1_BOTH": "Live return, new allocation and output load all on the same beat",
    "M2DP_FLUSH_1_ALL": "Flush coincides with grant, live return, segment and handshake",
    "M2DP_FLUSH_1_REUSE": "A discarded record is loaded on the first idle beat after flush",
    "M2DP_DONE_1_REUSE": "New load of the same record on the beat after final handshake",
    "M2DP_OUT_1_RESET_RETURN": "Reset is sampled on a beat with a live read return",
}

EXCLUDED = {}


def bd_segments(bd, rec):
    """Expand AGEN_ADDR and AGEN_LEN into one source-side BD transaction."""
    segments = deque()
    word = 0
    while word < bd["len"]:
        inner, outer = (word, 0) if not bd["w0"] else (word % bd["w0"], word // bd["w0"])
        middle, upper = (outer, 0) if not bd["w1"] else (outer % bd["w1"], outer // bd["w1"])
        address = (bd["addr"] + inner * (1 + bd["s0"]) + middle * (1 + bd["s1"])
                   + upper * (1 + bd["s2"])) & 0x3fff
        lane = address & 3
        limit = min(4 - lane, bd["len"] - word)
        if bd["w0"]:
            limit = min(limit, bd["w0"] - inner)
        length = 1 if bd["s0"] else limit
        segments.append(dict(valid=1, row=address >> 2, lane=lane, len=length,
                             rec=rec, first=int(word == 0), last=int(word + length == bd["len"])))
        word += length
    return segments


class Driver:
    """The address source, channel records and ordered memory responder."""

    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.coords = (0, 0)
        self.segments = deque()
        self.unaccepted_segment = None
        self.busy = set()
        self.discarded = set()
        self.returns = deque()
        self.cycle = 0
        self.reset_seen = False

    def random_coords(self):
        return self.rng.randrange(128), self.rng.randrange(32)

    def beat(self, *, reset=False, flush=False, close=False, load=None, offer=True,
             revise_offer=False, ready=True, grant=True, delay=2):
        # The grant depends only on the registered request. Each accepted
        # request has its own data and due beat, even across a flush.
        request = self.ports.now()["mem_req_o"] if self.reset_seen else {"req": 0}
        response = self.ports.random(self.ports.inputs["mem_rsp_i"], self.rng)
        response.update(gnt=int(request["req"] and grant), wdone=0, rvalid=0)
        if self.returns and self.returns[0][0] == self.cycle:
            _, data = self.returns.popleft()
            response.update(rvalid=1, rdata=data)

        seg = self.ports.random(self.ports.inputs["seg_i"], self.rng) | {"valid": 0}
        if self.segments and not reset and offer:
            seg = self.segments[0]
            # M2DP_ENV_SEG permits changing an unaccepted segment. A shorter
            # prefix is another legal segment covering the same next word.
            if revise_offer and seg == self.unaccepted_segment and seg["len"] > 1:
                seg = seg | {"len": 1, "last": 0}

        # Unused BD/record/segment bits carry noise.
        fields = {} if load is None else {"load_rec_i": load[0], "bd_i": load[1]}
        col, row = self.coords
        outputs = yield self.ports.noise(
            self.rng, rst_n=int(not reset), col_i=col, row_i=row,
            flush_i=int(flush), close_i=int(close), load_i=int(load is not None),
            seg_i=seg, out_ready_i=int(ready), mem_rsp_i=response, **fields
        )

        if reset:
            self.reset_seen = True
            self.segments.clear()
            self.returns.clear()
            self.busy.clear()
            self.discarded.clear()
            self.unaccepted_segment = None
        else:
            if response["gnt"]:
                due = self.cycle + delay
                if self.returns:
                    due = max(due, self.returns[-1][0] + 1)
                self.returns.append((due, self.rng.getrandbits(128)))
            if outputs["strm_done_o"]:
                self.busy.discard(outputs["strm_rec_o"])
            if not flush and outputs["idle_o"]:
                self.discarded.clear()
            self.unaccepted_segment = seg if seg["valid"] and not outputs["seg_ready_o"] else None
            if seg["valid"] and outputs["seg_ready_o"]:
                original = self.segments.popleft()
                if seg["len"] < original["len"]:
                    self.segments.appendleft(original | {
                        "lane": original["lane"] + seg["len"],
                        "len": original["len"] - seg["len"],
                        "first": 0,
                    })
            if load is not None:
                rec, bd = load
                self.busy.add(rec)
                self.segments.extend(bd_segments(bd, rec))
            if flush:
                self.segments.clear()
                self.unaccepted_segment = None
                self.discarded.update(self.busy)
                self.busy.clear()
        self.cycle += 1
        return outputs


def random_bd(ports, rng):
    bd = ports.random(ports.inputs["bd_i"], rng)
    length = rng.choice((1, 1, 2, 3, 4, 8, 16, rng.randrange(1, 48), bd["len"] or 1))
    return bd | {
        "bad": 0, "len": length,
        "s0": rng.choice((0, 0, 0, 1, bd["s0"])),
        "w0": rng.choice((0, 0, 1, 2, 3, 4, bd["w0"])),
        "w1": rng.choice((0, 0, 1, 2, 3, bd["w1"])),
    }


def random_trace(ports, rng):
    """Mix independent source, memory and sink phases for 8000 active beats."""
    driver = Driver(ports, rng)
    yield from driver.beat(reset=True)
    driver.coords = driver.random_coords()
    flushing = closing = False
    draining = False
    pending_packet = 0
    next_rec = 0
    for t in range(8000):
        if t % 97 == 0:
            offer_chance = rng.choice((0.2, 0.65, 1.0))
            load_chance = rng.choice((0.25, 0.7, 1.0))
        if t % 113 == 0:
            ready_chance = rng.choice((0.1, 0.5, 0.85, 1.0))
        if t % 127 == 0:
            grant_chance = rng.choice((0.12, 0.55, 1.0))

        if rng.random() < 0.003:
            yield from driver.beat(reset=True, grant=rng.random() < grant_chance,
                                   ready=rng.random() < ready_chance)
            driver.coords = driver.random_coords()
            flushing = closing = draining = False
            pending_packet = 0
            continue

        current = ports.now()
        flush = flushing or rng.random() < 0.012
        if not flush and pending_packet == 0 and rng.random() < 0.019:
            draining = True
        # Every allocated slot has gone by the time its BD completes.
        if draining and not driver.busy and not driver.segments:
            closing = True
        close = closing and not flush
        load = None
        next_free = next_rec not in driver.busy | driver.discarded
        if (not flushing and not draining and not driver.segments and next_free
                and rng.random() < load_chance):
            bd = random_bd(ports, rng)
            if pending_packet:
                pending_packet -= 1
                bd.update(pkt=0, no_tlast=int(bool(pending_packet)))
            elif bd["pkt"]:
                pending_packet = rng.choice((0, 0, 1, 2))
                bd["no_tlast"] = int(bool(pending_packet) or rng.random() < 0.16)
            load = next_rec, bd
            next_rec = (next_rec + 1) % 4

        offer = rng.random() < offer_chance
        revise_offer = driver.unaccepted_segment is not None and rng.random() < 0.7
        yield from driver.beat(
            flush=flush, close=close, load=load, offer=offer, revise_offer=revise_offer,
            ready=rng.random() < ready_chance, grant=rng.random() < grant_chance,
            delay=rng.randrange(1, 9)
        )
        if flush:
            flushing = not current["idle_o"] or load is not None
            closing = draining = False
            pending_packet = 0
        elif closing and current["idle_o"]:
            closing = draining = False

    # End the run at a real reset boundary, including any response due on it.
    yield from driver.beat(reset=True)
    yield from driver.beat(offer=False)


@dataclass(eq=False)
class Transfer:
    info: dict
    header: int
    returned_words: int = 0
    contended: bool = False
    blocked: bool = False
    saw_header: bool = False
    began_closed: bool = False
    rate_input: bool = True
    reuse_points: tuple = ()


@dataclass(eq=False)
class ObservedSlot:
    seg: dict
    bd: Transfer
    requested: int | None = None
    granted: int | None = None
    returned: int | None = None
    data: int = 0
    cursor: int = 0
    sent: int = 0
    header_loaded: bool = False
    seen_header_stall: bool = False
    flushed_grant: bool = False
    simultaneous_read: tuple = ()
    replaced_offer: bool = False

    @property
    def geometry(self):
        return self.seg["lane"], self.seg["len"]


@dataclass
class Word:
    kind: str
    data: int
    last: int
    slot: ObservedSlot | None = None
    offset: int = 0
    final: bool = False

    def matches(self, axis):
        return axis == {"tvalid": 1, "tdata": self.data, "tlast": self.last}


@dataclass
class Handshakes:
    """Qualify stream waits and interruptions by a transfer."""
    previous_transfer: bool = False
    seen_transfer: bool = False
    waiting: int = 0
    ready_low: int = 0
    valid_previous: bool = False
    valid_gap: bool = False
    ready_gap: bool = False
    started_blocked: bool = False

    def sample(self, hit, valid, ready):
        transfer = valid and ready
        if valid and not self.valid_previous and not ready and self.ready_low >= LONG_WAIT:
            self.started_blocked = True
        self.ready_low = 0 if ready else self.ready_low + 1
        self.valid_previous = valid
        self.waiting = self.waiting + 1 if valid and not ready else self.waiting
        self.valid_gap |= bool(self.seen_transfer and not valid and ready)
        self.ready_gap |= bool(self.seen_transfer and valid and not ready)
        if transfer:
            if self.waiting:
                hit("HS_HOLD_1_OUT_ONE" if self.waiting == 1 else "HS_HOLD_1_OUT_MANY")
            if self.started_blocked:
                hit("HS_NO_WAIT_1_OUT")
            if self.previous_transfer:
                hit("HS_ORDER_1_OUT")
            if self.valid_gap:
                hit("HS_ORDER_2_OUT_VALID")
            if self.ready_gap:
                hit("HS_ORDER_2_OUT_READY")
            self.waiting = 0
            self.started_blocked = self.valid_gap = self.ready_gap = False
            self.seen_transfer = True
        self.previous_transfer = bool(transfer)


class Observations:
    """Track provenance from segment acceptance, memory returns and stream transfers."""

    def __init__(self, hit):
        self.hit = hit
        self.header_ones = dict.fromkeys(HEADER_FIELDS, 0)
        self.header_zeros = dict.fromkeys(HEADER_FIELDS, 0)
        self.overlaps = set()
        self.reset()

    def reset(self):
        self.loads = {}
        self.overlaps.clear()
        self.slots = deque()
        self.reads = deque()
        self.lost = 0
        self.word = None
        self.open = False
        self.packet_bds = []
        self.packet_data = 0
        self.flush_positions = None
        self.flushed_records = set()
        self.unaccepted_segment = None
        self.out_hs = Handshakes()
        self.last_grant = None
        self.last_done = (None, None)
        self.gap_after_grant = False
        self.last_lost_return = None
        self.released_full = False
        self.previous_flush = False
        self.previous_header = None
        self.closed_packet = False
        self.rate = (None, 0, 0)
        self.rate_source = None

    def load(self, inputs, reuse_points):
        bd = inputs["bd_i"]
        header = (inputs["col_i"] << 21 | inputs["row_i"] << 16
                  | bd["pkt_type"] << 12 | bd["ooo_id"] << 5 | bd["pkt_id"])
        header |= (1 ^ (header.bit_count() & 1)) << 31
        new = Transfer(bd, header, reuse_points=reuse_points)
        for old in self.loads.values():
            if (old.info["pkt"], old.info["no_tlast"]) != (bd["pkt"], bd["no_tlast"]):
                self.overlaps.add(frozenset((old, new)))
        self.loads[inputs["load_rec_i"]] = new

    def observe_header(self, word):
        self.hit(f"M2DP_HDR_2_P{word.data >> 31}")
        self.hit("M2DP_HDR_1_RESERVED")
        for name, (offset, width) in HEADER_FIELDS.items():
            mask = (1 << width) - 1
            self.header_ones[name] |= (word.data >> offset) & mask
            self.header_zeros[name] |= (~word.data >> offset) & mask
            if self.header_ones[name] == self.header_zeros[name] == mask:
                self.hit(f"M2DP_HDR_1_{name}")
        if all(self.header_ones[key] & self.header_zeros[key] for key in ("COL", "ROW")):
            self.hit("M2DP_ENV_STATIC_1")

    def observe_transfer(self, t, word, outputs):
        hit = self.hit
        slot = word.slot
        if word.kind == "header":
            self.observe_header(word)
            slot.bd.saw_header = True
            self.open = True
            self.closed_packet = False
            self.packet_data = 0
            self.packet_bds = []
            return

        if word.kind == "data":
            bd = slot.bd
            if bd.returned_words == 0:
                bd.began_closed = not self.open
            bd.returned_words += 1
            self.packet_data += int(self.open)
            slot.sent += 1
            if slot.sent == slot.seg["len"]:
                hit(f"M2DP_WORD_1_L{slot.seg['lane']}_N{slot.seg['len']}")
                if slot.replaced_offer:
                    hit("M2DP_ALLOC_2_REPLACE")
            if self.previous_header is slot and slot.seen_header_stall:
                hit("M2DP_OUT_2_HEADER")
            if self.previous_header is slot and self.out_hs.waiting:
                hit("M2DP_OUT_2_DATA")
            if word.final and outputs["strm_done_o"] and outputs["strm_rec_o"] == slot.seg["rec"]:
                hit(f"M2DP_WORD_2_{'TLAST' if word.last else 'NO_TLAST'}")
                if self.out_hs.waiting:
                    hit("M2DP_DONE_1")
                if bd.returned_words == bd.info["len"]:
                    self.complete_bd(bd)
                    if self.open:
                        self.packet_bds.append(bd)
                    if bd.saw_header or self.open:
                        if word.last and 1 <= len(self.packet_bds) <= 3:
                            hit(f"M2DP_OPEN_1_BD{len(self.packet_bds)}")
                self.last_done = t, slot.seg["rec"]
                self.loads.pop(slot.seg["rec"], None)

            length = slot.seg["len"]
            if (length in (1, 4) and slot.requested == slot.granted
                    and slot.returned == slot.granted + 2
                    and bd.rate_input and not bd.info["pkt"]):
                old_bd, old_len, count = self.rate
                count = count + 1 if (old_bd, old_len) == (bd, length) else 1
                self.rate = bd, length, count
                if count >= 65:
                    hit(f"M2DP_RATE_1_N{length}")
            else:
                self.rate = None, 0, 0
        if word.last:
            self.closed_packet |= self.open
            self.open = False

    def complete_bd(self, bd):
        for point in bd.reuse_points:
            self.hit(point)
        if not bd.info["pkt"] and bd.began_closed:
            self.hit("M2DP_OPEN_2")
        if bd.returned_words == 1:
            self.hit("M2DP_DONE_2")
        if bd.contended and bd.blocked:
            self.hit("M2DP_ORDER_1")
        for pair in tuple(self.overlaps):
            if bd in pair and all(item.returned_words == item.info["len"] for item in pair):
                self.hit("M2DP_INFO_1")
                self.overlaps.remove(pair)

    def observe_memory(self, t, inputs, outputs):
        hit = self.hit
        rsp = inputs["mem_rsp_i"]
        request = outputs["mem_req_o"]
        returned = None
        granted = None
        if rsp["rvalid"] and self.reads:
            slot = self.reads.popleft()
            if slot.flushed_grant or slot not in self.slots:
                self.lost -= 1
                if not outputs["seg_done_o"]:
                    hit("M2DP_DATA_2")
                    self.last_lost_return = t
                    if slot.flushed_grant:
                        hit("M2DP_FLUSH_1_GRANT")
            elif outputs["seg_done_o"] and outputs["seg_rec_o"] == slot.seg["rec"]:
                slot.returned = t
                slot.data = rsp["rdata"]
                returned = slot
                if self.last_lost_return == t - 1:
                    hit("M2DP_DATA_2_RESUME")
            delay = t - slot.granted
            if delay in (1, 2, 8):
                hit(f"M2DP_ENV_MEM_2_D{delay}")
        if request["req"]:
            slot = next((entry for entry in self.slots if entry.granted is None), None)
            if slot is not None and request["addr"] == slot.seg["row"]:
                if slot.requested is None:
                    slot.requested = t
                    for point in slot.simultaneous_read:
                        hit(point)
                if rsp["gnt"]:
                    slot.granted = t
                    slot.flushed_grant = bool(inputs["flush_i"])
                    self.reads.append(slot)
                    granted = slot
                    wait = t - slot.requested
                    if wait == 0:
                        hit("M2DP_ENV_MEM_1_IMMEDIATE")
                    if wait >= LONG_WAIT:
                        hit("M2DP_ENV_MEM_1_WAIT")
                    if self.last_grant == t - 1:
                        hit("M2DP_REQ_1_CONSECUTIVE")
                    if self.gap_after_grant:
                        hit("M2DP_REQ_1_GAPPED")
                    self.gap_after_grant = False
                    self.last_grant = t
                else:
                    slot.bd.contended = True
                    self.gap_after_grant |= self.last_grant is not None
        return returned, granted

    def next_word(self, head, old_word, inputs, axis, after):
        hit = self.hit
        if not inputs["rst_n"]:
            if axis["tvalid"] and not after["tvalid"]:
                hit("M2DP_OUT_1_RESET")
            return None
        if axis["tvalid"] and not inputs["out_ready_i"]:
            if after == axis:
                hit("M2DP_OUT_1_HOLD")
                return old_word
            return None
        if head is not None and not inputs["flush_i"] and not inputs["close_i"]:
            if head.seg["first"] and head.bd.info["pkt"] and not head.header_loaded:
                word = Word("header", head.bd.header, 0, head)
                head.header_loaded = True
                if word.matches(after):
                    hit("M2DP_OUT_1_HEADER")
                    if head.returned - head.granted == 8:
                        hit("M2DP_HDR_LATE_1")
                    return word
                return None
            lane = head.seg["lane"] + head.cursor
            data = (head.data >> (32 * lane)) & 0xffffffff
            offset = head.cursor
            head.cursor += 1
            end = head.cursor == head.seg["len"]
            final = end and bool(head.seg["last"])
            word = Word("data", data, int(final and not head.bd.info["no_tlast"]), head, offset, final)
            if end:
                self.slots.popleft()
            if word.matches(after):
                hit("M2DP_OUT_1_DATA")
                return word
            return None
        if (inputs["flush_i"] or inputs["close_i"]) and not axis["tvalid"] and self.open:
            word = Word("dummy", 0, 1)
            if word.matches(after):
                hit("M2DP_OUT_1_DUMMY")
                return word
            return None
        if not after["tvalid"]:
            hit("M2DP_OUT_1_EMPTY")
        return None

    def packet_position(self, word, head, alloc, outputs):
        if word is not None:
            if word.kind == "header":
                return "HEADER"
            if word.kind == "data":
                if not self.open and not word.slot.bd.info["pkt"]:
                    return "HEADERLESS"
                if self.open:
                    if word.final:
                        return "FINAL_DATA"
                    return "MIDDLE_DATA" if self.packet_data else "FIRST_DATA"
        if self.open and not outputs["out_o"]["tvalid"] and self.packet_bds:
            return "BETWEEN_BD"
        if self.closed_packet and outputs["idle_o"]:
            return "ALREADY_CLOSED"
        if not self.open and not outputs["out_o"]["tvalid"]:
            slot = head if head is not None else (self.slots[0] if self.slots else alloc)
            if slot is not None and slot.seg["first"] and slot.bd.info["pkt"]:
                if slot.granted is None:
                    return "BEFORE_REQUEST"
                if slot.returned is None:
                    return "WAIT_READ"
                return "READABLE"
        return None

    def observe_beat(self, cycle, next_cycle):
        t = cycle["index"]
        inputs, outputs = cycle["in"], cycle["out"]
        after = next_cycle["out"]
        hit = self.hit
        axis = outputs["out_o"]
        word = self.word if self.word is not None and self.word.matches(axis) else None
        flush, close, ready = (inputs[name] for name in ("flush_i", "close_i", "out_ready_i"))
        reset = not inputs["rst_n"]
        seg = inputs["seg_i"]
        transfer = axis["tvalid"] and ready

        if not any(outputs["mem_req_o"][name] for name in ("we", "wmask", "wdata")):
            hit("M2DP_VALID_1")
        if not axis["tvalid"] and not axis["tlast"] and not axis["tdata"]:
            hit("M2DP_ZERO_1")

        occupied = len(self.slots)
        lost = self.lost
        was_open = self.open
        head = self.slots[0] if occupied else None
        readable = head if head is not None and head.returned is not None else None
        bd = self.loads.get(seg["rec"])
        alloc = (ObservedSlot(seg, bd) if seg["valid"] and outputs["seg_ready_o"]
                 and bd is not None else None)
        next_word = self.next_word(readable, word, inputs, axis, after["out_o"])
        took_word = next_word is not None and next_word.kind == "data" and next_word is not word
        released = len(self.slots) < occupied
        position = self.packet_position(word, head, alloc, outputs) if flush else None
        # Observe reads from the pre-edge slot set, including a head released on this beat.
        returned, granted = self.observe_memory(t, inputs, outputs)
        if reset:
            if returned is not None and not after["seg_done_o"] and after["idle_o"]:
                hit("M2DP_OUT_1_RESET_RETURN")
            self.reset()
            return

        if self.unaccepted_segment is not None and outputs["seg_ready_o"] and not flush:
            if not seg["valid"] and after["seg_ready_o"]:
                hit("M2DP_ALLOC_2_WITHDRAW")
            if alloc is not None:
                alloc.replaced_offer = seg != self.unaccepted_segment
        self.unaccepted_segment = seg if seg["valid"] and not outputs["seg_ready_o"] else None

        if self.rate_source is not None and outputs["seg_ready_o"] and not seg["valid"]:
            self.rate_source.rate_input = False
        if alloc is not None:
            self.slots.append(alloc)
            lane, length = alloc.geometry
            hit(f"M2DP_ENV_SEG_1_L{lane}_N{length}")
            if seg["first"]:
                self.rate_source = bd
            if seg["last"]:
                self.rate_source = None
            if self.released_full and not after["seg_ready_o"] and not flush:
                hit("M2DP_ALLOC_2")
        self.released_full = occupied == SLOTS and released and after["seg_ready_o"]
        if occupied == SLOTS and not outputs["seg_ready_o"] and seg["valid"]:
            hit("M2DP_ALLOC_1")

        if axis["tvalid"] and not ready:
            if outputs["blocked_o"]:
                hit("M2DP_STALL_1_BLOCKED")
            if alloc is not None and next_word is word and word is not None:
                hit("HS_HOLD_2_OUT")
            if word is not None and word.slot is not None:
                word.slot.bd.blocked = True
                if word.kind == "header":
                    word.slot.seen_header_stall = True
        if head is not None and readable is None and (not axis["tvalid"] or ready) and outputs["starve_o"]:
            hit("M2DP_STALL_1_STARVE")
        if returned is not None:
            if alloc is not None and not flush:
                alloc.simultaneous_read = ("M2DP_DATA_1_ALLOC",)
            if took_word:
                hit("M2DP_DATA_1_TAKE")
                if alloc is not None:
                    alloc.simultaneous_read += ("M2DP_DATA_1_BOTH",)

        if transfer and word is not None:
            self.observe_transfer(t, word, outputs)
            self.previous_header = word.slot if word.kind == "header" else None
        if not transfer or word is None or word.kind != "data":
            self.rate = None, 0, 0
        self.out_hs.sample(hit, axis["tvalid"], ready)
        self.word = next_word

        if close and not flush:
            if was_open and word is not None and word.kind == "dummy" and transfer and after["idle_o"]:
                hit("M2DP_ENV_CLOSE_1_OPEN")
            if self.closed_packet and outputs["idle_o"] and after["idle_o"] and not axis["tvalid"]:
                hit("M2DP_ENV_CLOSE_1_CLOSED")

        if inputs["load_i"]:
            rec = inputs["load_rec_i"]
            reuse_points = []
            if self.last_done == (t - 1, rec):
                reuse_points.append("M2DP_DONE_1_REUSE")
            if self.previous_flush and not flush and outputs["idle_o"] and rec in self.flushed_records:
                reuse_points.append("M2DP_FLUSH_1_REUSE")
            self.load(inputs, tuple(reuse_points))
        if not flush and outputs["idle_o"]:
            self.flushed_records.clear()
        if not outputs["idle_o"] and after["idle_o"]:
            if occupied and not lost and not axis["tvalid"] and not was_open:
                hit("M2DP_IDLE_1_SLOTS")
            if lost and not occupied and not axis["tvalid"] and not was_open:
                hit("M2DP_IDLE_1_LOST")
            if transfer and not occupied and not lost and not after["out_o"]["tvalid"]:
                if not was_open:
                    hit("M2DP_IDLE_1_OUTPUT")
                elif axis["tlast"]:
                    hit("M2DP_IDLE_1_OUTPUT_EOP")

        if flush:
            self.observe_flush(position, word, next_word, transfer, granted, returned,
                               alloc, inputs, outputs, after)
        else:
            self.flush_positions = None
        self.previous_flush = bool(flush)

    def observe_flush(self, position, word, next_word, transfer, granted, returned,
                      alloc, inputs, outputs, after):
        hit = self.hit
        if not self.previous_flush:
            needs_close = self.open or position == "HEADER"
            self.flush_positions = (position, needs_close)
        if transfer and outputs["out_o"]["tlast"] and self.flush_positions is not None:
            pending_position, _ = self.flush_positions
            self.flush_positions = (pending_position, False)
        if after["seg_ready_o"] and not after["mem_req_o"]["req"]:
            if transfer:
                hit("M2DP_FLUSH_1_HANDSHAKE")
            if returned is not None:
                hit("M2DP_FLUSH_1_RETURN")
            if alloc is not None:
                hit("M2DP_FLUSH_1_ALLOC")
            if inputs["load_i"]:
                hit("M2DP_FLUSH_1_LOAD")
            if transfer and granted is not None and returned is not None and alloc is not None:
                hit("M2DP_FLUSH_1_ALL")
        if word is not None and not transfer and next_word is word:
            if word.kind == "header":
                hit("M2DP_FLUSH_2_HEADER")
            if word.kind == "data":
                hit("M2DP_FLUSH_2_FINAL" if word.final else "M2DP_FLUSH_2_DATA")
        if self.flush_positions is not None and after["idle_o"]:
            pending_position, needs_close = self.flush_positions
            if pending_position is not None and not needs_close:
                hit(f"M2DP_CLOSED_1_{pending_position}")
            self.flush_positions = None

        self.flushed_records.update(self.loads)
        self.loads.clear()
        self.overlaps.clear()
        self.lost = len(self.reads)
        self.slots.clear()
        self.unaccepted_segment = None


def sample(cycles, hit):
    """Count only events with their pin effects visible in the trace."""
    observations = Observations(hit)
    defined = False
    for cycle, next_cycle in zip(cycles, cycles[1:]):
        if defined:
            observations.observe_beat(cycle, next_cycle)
        elif not cycle["in"]["rst_n"]:
            defined = True


def plain_bd(ports, length, *, stride=0, pkt=0, no_tlast=0):
    return ports.zero(ports.inputs["bd_i"]) | {
        "addr": 0x23c, "len": length, "s0": stride, "pkt": pkt, "no_tlast": no_tlast,
        "pkt_type": 3, "ooo_id": 39, "pkt_id": 23,
    }


def repeat_beats(driver, count, **signals):
    for _ in range(count):
        yield from driver.beat(**signals)


def close_open_packet(ports):
    driver = Driver(ports, random.Random(101))
    yield from driver.beat(reset=True)
    yield from driver.beat(load=(0, plain_bd(ports, 4, pkt=1, no_tlast=1)))
    yield from repeat_beats(driver, 10)
    yield from repeat_beats(driver, 5, close=True)


def flush_at_packet_position(ports, active_beats):
    driver = Driver(ports, random.Random(102))
    yield from driver.beat(reset=True)
    yield from driver.beat(load=(0, plain_bd(ports, 4, pkt=1)))
    yield from repeat_beats(driver, active_beats)
    yield from driver.beat(flush=True, ready=False)
    yield from repeat_beats(driver, 5, flush=True)


def full_rate(ports, words_per_segment):
    driver = Driver(ports, random.Random(200 + words_per_segment))
    yield from driver.beat(reset=True)
    bd = plain_bd(ports, 68, stride=int(words_per_segment == 1))
    yield from driver.beat(load=(0, bd))
    yield from repeat_beats(driver, 75)


def restart_while_return_pending(ports):
    driver = Driver(ports, random.Random(104))
    yield from driver.beat(reset=True)
    yield from driver.beat(load=(0, plain_bd(ports, 1)))
    yield from driver.beat()
    yield from driver.beat(flush=True, delay=8)
    # A different record can proceed while the abandoned return is in flight.
    yield from driver.beat(load=(1, plain_bd(ports, 1)))
    yield from driver.beat()
    yield from driver.beat(delay=6)
    yield from repeat_beats(driver, 12)


def flush_collisions_and_reuse(ports):
    driver = Driver(ports, random.Random(105))
    yield from driver.beat(reset=True)
    bd = plain_bd(ports, 12, stride=1)
    yield from driver.beat(load=(0, bd))
    yield from driver.beat()
    yield from driver.beat(delay=1)
    yield from driver.beat(delay=3)
    yield from driver.beat(delay=3)
    yield from driver.beat(grant=False, ready=False)
    yield from driver.beat(flush=True)
    # Wait for outstanding returns, then load on the first non-flush beat.
    for _ in range(12):
        if ports.now()["idle_o"]:
            break
        yield from driver.beat(flush=True)
    yield from driver.beat(load=(0, plain_bd(ports, 2)))
    yield from repeat_beats(driver, 12)


def directed(ports):
    return [
        ("close open packet", close_open_packet(ports)),
        ("flush with first row readable", flush_at_packet_position(ports, 4)),
        ("flush with header held", flush_at_packet_position(ports, 5)),
        ("flush with first data held", flush_at_packet_position(ports, 6)),
        ("flush with final data held", flush_at_packet_position(ports, 9)),
        ("one word per segment at rate", full_rate(ports, 1)),
        ("four words per segment at rate", full_rate(ports, 4)),
        ("restart before discarded response", restart_while_return_pending(ports)),
        ("flush collisions and reuse", flush_collisions_and_reuse(ports)),
    ]
