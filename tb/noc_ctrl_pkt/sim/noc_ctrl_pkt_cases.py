"""Packet sources, access responder and pin-level coverage for noc_ctrl_pkt."""

import random
from collections import deque

from noc_ctrl_pkt_env import STATUS, check_offers


def header(value, bad=False):
    value &= 0x7fffffff
    return value | ((value.bit_count() % 2) ^ 1 ^ bad) << 31


def control(op, count, address, rid, reserved=0, bad=False):
    return header(reserved << 29 | rid << 24 | op << 22 | (count - 1) << 20 | address, bad)


def random_packet(rng, corrupt):
    """Build the entire packet before offering the route header."""
    op = rng.randrange(3)
    count = rng.randint(1, 4)
    address = rng.choice((0, 0xffff, rng.getrandbits(16), rng.getrandbits(16))) << 4
    address |= rng.randrange(5 - count) << 2
    size = 0 if op == 1 else count
    fault = None
    if corrupt:
        fault = rng.choice(("route", "control", "reserved", "unaligned", "cross",
                            "length", "length", "short", "raw", "combined"))
        if fault == "raw":
            return [rng.getrandbits(32) for _ in range(rng.randint(1, 10))]
        if fault == "reserved":
            op = 3
        if fault == "unaligned":
            address |= rng.randint(1, 3)
        if fault == "cross":
            count = rng.randint(2, 4)
            address = (address & ~15) | rng.randrange(5 - count, 4) << 2
        if fault == "length":
            size = rng.choice([n for n in range(8) if n != size])
        if fault == "combined":
            address, op, size = rng.getrandbits(20), rng.randrange(4), rng.randrange(9)

    route = header(rng.getrandbits(31), fault == "route")
    if fault == "short" or (fault == "route" and rng.getrandbits(1)):
        return [route]
    ctl = control(op, count, address, rng.getrandbits(5), rng.getrandbits(2), fault == "control")
    return [route, ctl] + [rng.getrandbits(32) for _ in range(size)]


def token_packet(rng, location, channel):
    # Mix DMA completion words (DTOK_WORD) with general packets allowed by §3.
    if rng.random() < 0.4:
        col, row = location
        return [header(col << 21 | row << 16 | channel << 8 | rng.getrandbits(8))]
    return [rng.getrandbits(32) for _ in range(rng.choice((1, 1, 2, 2, 3, 4, 8)))]


class Rate:
    """Independent bursts of high, low and intermediate activity."""
    def __init__(self, *levels):
        self.levels = levels
        self.left = 0

    def draw(self, rng):
        if not self.left:
            self.left = rng.randint(25, 139)
            self.probability = rng.choice(self.levels)
        self.left -= 1
        return rng.random() < self.probability


class Stream:
    """Queue (data, last) pairs. Pauses are allowed only before offering a word."""
    def __init__(self):
        self.words = deque()
        self.valid = False

    def append(self, packet):
        for index, value in enumerate(packet):
            self.words.append((value, int(index == len(packet) - 1)))

    def offer(self, enable, noise):
        if enable and self.words:
            self.valid = True
        if not self.valid:
            return noise | {"tvalid": 0}
        data, last = self.words[0]
        return dict(tvalid=1, tdata=data, tlast=last)

    def advance(self, ready):
        if self.valid and ready:
            self.words.popleft()
            self.valid = False


class Access:
    """Schedule one return per observed request, never on its acceptance cycle."""
    def __init__(self):
        self.delay = None

    def drive(self, inputs):
        inputs["acc_ack_i"] = int(self.delay == 0)
        if self.delay == 0:
            inputs["acc_err_i"], inputs["acc_rdata_i"] = self.reply

    def advance(self, inputs, outputs, schedule):
        if not inputs["rst_n"] or inputs["acc_ack_i"]:
            self.delay = None
        elif self.delay is not None:
            self.delay -= 1
        elif outputs["acc_req_o"]:
            latency, error, data = schedule()
            self.delay = latency - 1
            self.reply = error, data


def drive_streams(inputs, streams, enabled):
    words = [inputs["in_i"], *inputs["tok_i"]]
    # Capture availability before driving the pins. No ready value enters this decision.
    available = [s.valid or (go and bool(s.words)) for s, go in zip(streams, enabled)]
    offers = [s.offer(go, w) for s, go, w in zip(streams, enabled, words, strict=True)]
    inputs["in_i"], inputs["tok_i"] = offers[0], offers[1:]
    check_offers(inputs, available)


def advance_streams(streams, outputs):
    streams[0].advance(outputs["in_ready_o"])
    for channel, source in enumerate(streams[1:]):
        source.advance(outputs["tok_ready_o"] >> channel & 1)


def configure(inputs, transaction):
    inputs["cfg_req_i"] = int(transaction is not None)
    if transaction is not None:
        inputs["cfg_addr_i"] = STATUS
        inputs["cfg_we_i"], inputs["cfg_wdata_i"] = transaction


def random_trace(ports, rng):
    """Change the traffic probabilities on independent schedules."""
    count = ports.params["NUM_TOK"]
    offer = [Rate(0.22, 0.66, 0.96, 1)] + [Rate(0, 0.015, 0.1, 0.45, 1) for _ in range(count)]
    drain = Rate(0.09, 0.47, 0.83, 1, 1)
    config_rate = Rate(0.02, 0.32, 0.7, 1)
    malformed = Rate(0.08, 0.28, 0.6, 0.9)
    slow = Rate(0, 0.01, 0.06, 0.22)
    errors = Rate(0, 0.04, 0.16, 0.45)

    def schedule():
        latency = rng.randint(20, 65) if slow.draw(rng) else rng.choice((1, 1, 1, 2, 3, 5))
        return latency, int(errors.draw(rng)), rng.getrandbits(32)

    access = Access()
    location = (0, 0)
    config = previous = None
    reset_left = 1
    cycles = 14000
    for tick in range(cycles):
        if not reset_left and rng.random() < 0.008:
            reset_left = rng.choice((1, 1, 1, 2, 3))
        reset = bool(reset_left) or tick == cycles - 1
        inputs = ports.noise(rng, rst_n=int(not reset), col_i=location[0], row_i=location[1],
                             out_ready_i=int(drain.draw(rng)))
        access.drive(inputs)
        if reset:
            if config is not None:
                configure(inputs, config if rng.getrandbits(1) else None)
        else:
            enabled = [rate.draw(rng) for rate in offer]
            if enabled[0] and not streams[0].words:
                streams[0].append(random_packet(rng, malformed.draw(rng)))
            for channel, source in enumerate(streams[1:]):
                if enabled[channel + 1] and not source.words:
                    source.append(token_packet(rng, location, channel))
            drive_streams(inputs, streams, enabled)
            if config is None and config_rate.draw(rng):
                if previous is not None and rng.random() < 0.16:
                    config = previous
                else:
                    data = rng.choice((0, 15, 0xffffffff, 1 << rng.randrange(4), rng.getrandbits(32)))
                    config = rng.getrandbits(1), data if rng.getrandbits(1) else rng.getrandbits(32)
            configure(inputs, config)

        # Only previous handshakes affect the senders. No current ready is sampled.
        outputs = yield inputs
        access.advance(inputs, outputs, schedule)
        if reset:
            reset_left = max(0, reset_left - 1)
            streams = [Stream() for _ in offer]
            location = rng.getrandbits(7), rng.getrandbits(5)
            config = previous = None
        else:
            advance_streams(streams, outputs)
            if outputs["cfg_ack_o"]:
                previous, config = config, None


EXCLUDED = {
    "CFG_ACK_2": "CPKT_REG always acknowledges the cycle after acceptance. No extra wait is possible.",
    "CFG_RAZ_WI_1": "Section 2.4 gives a one-word address range, entirely occupied by STATUS.",
}

POINTS = {
    "CPKT_ENV_ACC_1_ONE": "Access acknowledged one cycle after its first request",
    "CPKT_ENV_ACC_1_LONG": "Access acknowledged after tens of request cycles",
    "CPKT_READY_2": "Input inhibited directly after reset, enabled one cycle later",
    "CPKT_RECV_3": "Input bubble between transfers of one completed packet",
    "CPKT_ILLEGAL_1_OP": "Reserved opcode alone",
    "CPKT_ILLEGAL_1_ALIGN": "Unaligned address alone",
    "CPKT_ILLEGAL_1_CROSS": "16-byte boundary violation alone",
    "CPKT_END_1_REPLY": "Malformed packet ends without an access and sends an error response",
    "CPKT_END_1_SILENT": "Malformed packet ends without an access or a response",
    "CPKT_CLEAR_1": "First possible header after a failed packet leads to a successful response",
    "CPKT_RESP_1_FAIL": "Failure header alone",
    "CPKT_RESP_1_READ": "Successful read with data",
    "CPKT_RESP_1_WRITE": "Successful write with header alone",
    "CPKT_HDR_1_ZERO": "Transferred response header has parity bit zero",
    "CPKT_HDR_1_ONE": "Transferred response header has parity bit one",
    "CPKT_HDR_2": "Two response headers differ in column, row and response ID",
    "CPKT_RESP_DONE_1": "Next route held during response and accepted immediately after TLAST",
    "CPKT_ARB_1": "Response and all tokens request together at arbitration and a winner transfers",
    "CPKT_ARB_2": "Two full rotations through all five sources under sustained token contention",
    "CPKT_OUT_2": "Output stalled then accepted",
    "CPKT_LOCK_1_SINGLE": "Single-word packet releases the output",
    "CPKT_LOCK_1_MULTI": "Multiword packet releases the output",
    "CPKT_LOCK_2": "Token valid drops mid-packet with ready high, then the same source finishes",
    "CPKT_REG_1_READ": "Status read completes",
    "CPKT_REG_1_WRITE": "Status write completes",
    "CPKT_FREE_1": "Access bus free during a stalled response",
    "CPKT_RST_2": "Reset interrupts a token after a non-final transfer and releases the output",
    "CFG_ENV_HOLD_1_WAIT": "Request kept from acceptance through the one-cycle wait",
    "CFG_ENV_HOLD_1_ACK": "All request fields still held on ACK",
    "CFG_ENV_HOLD_2": "Request withdrawn on the first reset cycle with ACK",
    "CFG_ENV_ADDR_1": "First and last aligned addresses are the same status word",
    "CFG_ACK_1": "ACK one cycle after acceptance",
    "CFG_ACK_3": "Reset with a request outstanding, on its mandatory ACK cycle",
    "CFG_ONCE_1_SAME": "Identical request begins immediately after ACK and completes",
    "CFG_ONCE_1_NEW": "Different request begins immediately after ACK and completes",
    "CFG_ONCE_2": "Request held across ACK and reset on the following cycle",
    "CFG_ONCE_3": "Several idle cycles after ACK",
    "CFG_RDATA_1": "Read returns nonzero status",
    "CFG_RDATA_2": "Write returns zero data",
    "CFG_RDATA_3": "Nonzero read result arrives on the first reset cycle",
    "CFG_RAZ_WI_2": "Write all ones to nonzero status then read back zero including reserved bits",
    # Interactions and boundaries beyond the individual rows.
    "CPKT_RECV_1_PARITY_FIRST": "Bad control parity masks a reserved opcode on a final control word",
    "CPKT_ILLEGAL_1_LENGTH": "Illegal aligned write crossing a boundary also lacks its payload",
    "CPKT_ACC_2_TOP": "Four successful accesses reach byte offset 0xffffc",
    "CPKT_ACC_NEXT_1_CHAIN": "Four accesses with minimum latency and no gaps between requests",
    "CPKT_RESP_1_FAST": "Response header visible two cycles after final ACK",
    "CPKT_RESP_DONE_1_STALL": "Response TLAST stalled with next header waiting, then immediate reuse",
    "CPKT_FREE_1_CFG": "Status read accepted and answered during response backpressure",
    "CPKT_LOCK_2_CONTEND": "Other tokens request during a bubble in the winning token packet",
    "CPKT_REG_1_SNAPSHOT": "Read accepted with a new error returns old status, next read sees the error",
    "CPKT_ERR_2_DIFFERENT": "One status bit cleared while a different bit rises, confirmed by readback",
    "CPKT_RST_1_ACK": "Reset coincides with an outstanding access acknowledgement",
    "CPKT_RST_1_PAYLOAD": "Reset interrupts read response after header transfer",
    "CPKT_ERR_2_ACC": "Access error coincides with W1C of SLVERR and reads back set",
    "CFG_ONCE_1_ACK_SET": "New error on a W1C acknowledgement survives through readback",
}

ROWS = {
    "BAD_ROUTE_LAST": "Route parity error with TLAST",
    "BAD_ROUTE_MORE": "Route parity error without TLAST",
    "ROUTE_LAST": "Good parity but TLAST on route",
    "ROUTE": "Good non-final route",
    "BAD_CTL_LAST": "Control parity error with TLAST",
    "BAD_CTL_MORE": "Control parity error without TLAST",
    "ILLEGAL_LAST": "Illegal control with TLAST",
    "ILLEGAL_MORE": "Illegal control without TLAST",
    "READ": "Read with TLAST",
    "READ_MORE": "Read without TLAST",
    "WRITE_LAST": "Write with TLAST on control",
    "WRITE": "Write entering data phase",
    "DATA_LAST": "Nth data word with TLAST",
    "DATA_MORE": "Nth data word without TLAST",
    "DATA_EARLY": "TLAST before Nth data word",
    "DATA": "Non-final data before Nth word",
    "DROP_LAST": "Final dropped word",
    "DROP": "Non-final dropped word",
}
POINTS.update({f"CPKT_RECV_1_{row}": text for row, text in ROWS.items()})
for row in ("ROUTE_LAST", "READ_MORE", "WRITE_LAST", "DATA_MORE", "DATA_EARLY"):
    POINTS[f"CPKT_NO_PARTIAL_1_{row}"] = f"{ROWS[row]}, no access through return to HDR"
for stage in ("HDR", "CTL", "DATA", "DROP", "ACC", "RESP"):
    POINTS[f"CPKT_READY_1_{stage}"] = f"Observe input ready behavior in {stage}"
    POINTS[f"CPKT_RST_1_{stage}"] = f"Reset during {stage}, fresh packet executes after release"
for size in range(1, 5):
    POINTS[f"CPKT_RECV_2_{size}"] = f"Receive a complete {size}-word write"
    POINTS[f"CPKT_CLEAR_2_{size}"] = f"First address and data of a {size}-word write"
    POINTS[f"CPKT_ACC_2_{size}"] = f"Complete {size} successive accesses"
    POINTS[f"CPKT_RESP_2_{size}"] = f"Receive all {size} read data words on output"
    for offset in range(4):
        POINTS[f"CPKT_ILLEGAL_2_{offset}_{size-1}"] = f"Word offset {offset} and nw {size-1} in isolation"
for op in range(3):
    POINTS[f"CPKT_ACC_1_OP{op}"] = f"Successful access sequence for opcode {op}"
    POINTS[f"CPKT_ACC_NEXT_2_OP{op}"] = f"Access failure for opcode {op}"
    if op:
        POINTS[f"CPKT_RESP_3_OP{op}"] = f"Error response for opcode {op}"
    for position in ("FIRST", "MIDDLE", "LAST"):
        POINTS[f"CPKT_ACC_NEXT_1_{position}_OP{op}"] = f"{position} access fails in multiword opcode {op}"
for bit in range(4):
    POINTS[f"CPKT_ERR_1_SET{bit}"] = f"Bit {bit} rises and reads back set"
    POINTS[f"CPKT_ERR_1_CLEAR{bit}"] = f"Bit {bit} falls on W1C and reads back clear"
    POINTS[f"CPKT_ERR_2_BIT{bit}"] = f"Set wins over simultaneous W1C of bit {bit} on readback"
    POINTS[f"CPKT_EVT_1_BIT{bit}"] = f"Event for status bit {bit}"
for bit in (0, 3):
    POINTS[f"CPKT_EVT_2_BIT{bit}"] = f"Two adjacent route errors of kind {bit}, consecutive event cycles"
for source in range(5):
    POINTS[f"CPKT_OUT_1_SRC{source}"] = f"Complete output packet from source {source}"

STREAMS = ("IN", "TOK0", "TOK1", "TOK2", "TOK3", "OUT")
for name in STREAMS:
    POINTS[f"HS_HOLD_1_{name}_ONE"] = f"{name} holds one cycle before transfer"
    POINTS[f"HS_HOLD_1_{name}_MULTI"] = f"{name} holds several cycles before transfer"
    POINTS[f"HS_HOLD_2_{name}"] = f"{name} keeps sending after a stalled transfer"
    POINTS[f"HS_NO_WAIT_1_{name}"] = f"{name} raises valid during prolonged backpressure"
    POINTS[f"HS_ORDER_1_{name}"] = f"Adjacent transfers on {name}"
    POINTS[f"HS_ORDER_2_{name}_VALID"] = f"Valid bubble with ready between {name} transfers"
    POINTS[f"HS_ORDER_2_{name}_READY"] = f"Ready bubble with valid between {name} transfers"


class Beat:
    """Only observed pins and annotations derived from completed transfers."""
    def __init__(self, cycle):
        self.i, self.o = cycle["in"], cycle["out"]
        self.reset = not self.i["rst_n"]
        self.word = self.i["in_i"]
        self.out = self.o["out_o"]
        self.take = self.word["tvalid"] and self.o["in_ready_o"]
        self.send = self.out["tvalid"] and self.i["out_ready_i"]
        self.accept = not self.reset and self.i["cfg_req_i"] and not self.o["cfg_ack_o"]
        self.cfg = self.i["cfg_we_i"], self.i["cfg_addr_i"], self.i["cfg_wdata_i"]
        self.error = None
        self.stage = None
        self.response = False
        self.output_start = None

    def streams(self):
        yield self.word, self.o["in_ready_o"]
        for channel, word in enumerate(self.i["tok_i"]):
            yield word, self.o["tok_ready_o"] >> channel & 1
        yield self.out, self.i["out_ready_i"]


def sample_streams(run, hit):
    """Count only holds that end in transfer and interruptions bounded by transfers."""
    for name, stream in zip(STREAMS, zip(*(b.streams() for b in run))):
        previous = None
        blocked = stalled = 0
        rose = False
        for t, (word, ready) in enumerate(stream):
            valid = word["tvalid"]
            if valid and ready:
                if stalled and all(w == word for w, _ in stream[t-stalled:t]):
                    if blocked == 1:
                        hit(f"HS_HOLD_1_{name}_ONE")
                    elif stalled > 1:
                        hit(f"HS_HOLD_1_{name}_MULTI")
                    if t + 1 < len(stream):
                        following = stream[t+1][0]
                        if following["tvalid"] and following != word:
                            hit(f"HS_HOLD_2_{name}")
                    if rose and blocked >= 8:
                        hit(f"HS_NO_WAIT_1_{name}")
                if previous is not None:
                    if previous + 1 == t:
                        hit(f"HS_ORDER_1_{name}")
                    gap = stream[previous+1:t]
                    if any(not w["tvalid"] and r for w, r in gap):
                        hit(f"HS_ORDER_2_{name}_VALID")
                    if any(w["tvalid"] and not r for w, r in gap):
                        hit(f"HS_ORDER_2_{name}_READY")
                previous = t
            if not ready and valid and blocked and not stream[t-1][0]["tvalid"]:
                rose = True
            blocked = 0 if ready else blocked + 1
            stalled = stalled + 1 if valid and not ready else 0
            if ready or not valid:
                rose = False


class Packet:
    """Classify accepted words by position. Keep unfinished packets out of coverage."""
    def __init__(self):
        self.times = []
        self.rows = []
        self.closed = False
        self.fault = None
        self.op = None
        self.illegal = ()

    def phase(self, beat):
        if self.closed:
            if beat.o["in_ready_o"]:
                return "HDR"
            return "ACC" if beat.o["acc_req_o"] else "RESP"
        if self.fault is not None:
            return "DROP"
        return ("HDR", "CTL", "DATA")[min(len(self.times), 2)]

    def receive(self, t, beat):
        word, last = beat.word["tdata"], beat.word["tlast"]
        index = len(self.times)
        self.times.append(t)
        self.closed = bool(last)
        if self.fault is not None:
            row = "DROP_LAST" if last else "DROP"
        elif index < 2 and word.bit_count() % 2 == 0:
            row = ("BAD_ROUTE" if index == 0 else "BAD_CTL") + ("_LAST" if last else "_MORE")
            beat.error = index
        elif index == 0:
            row = "ROUTE_LAST" if last else "ROUTE"
        elif index == 1:
            self.op = word >> 22 & 3
            self.size = (word >> 20 & 3) + 1
            self.addr = word & 0xfffff
            self.offset = word >> 2 & 3
            self.illegal = self.op == 3, bool(word & 3), self.offset + self.size > 4
            if any(self.illegal):
                row = "ILLEGAL_LAST" if last else "ILLEGAL_MORE"
                beat.error = 2
            elif self.op == 1:
                row = "READ" if last else "READ_MORE"
            else:
                row = "WRITE_LAST" if last else "WRITE"
        elif index - 1 == self.size:
            row = "DATA_LAST" if last else "DATA_MORE"
        else:
            row = "DATA_EARLY" if last else "DATA"
        if row in ("ROUTE_LAST", "READ_MORE", "WRITE_LAST", "DATA_EARLY", "DATA_MORE"):
            beat.error = 3
        if beat.error is not None:
            self.fault = row
        self.rows.append(row)


def sample_access(run, packet, first, stop, hit):
    """Measure latency per word. Consecutive requests can share one high req level."""
    starts, acks = [], []
    for t in range(first, stop):
        beat = run[t]
        if not beat.o["acc_req_o"]:
            continue
        if t == first or run[t-1].i["acc_ack_i"]:
            starts.append(t)
        if beat.i["acc_ack_i"]:
            acks.append(t)
            latency = t - starts[-1]
            if latency == 1:
                hit("CPKT_ENV_ACC_1_ONE")
            if 20 <= latency < 100:
                hit("CPKT_ENV_ACC_1_LONG")
    if not acks:
        return False
    hit("CPKT_READY_1_ACC")
    op, size = packet.op, packet.size
    if op != 1 and starts[0] == first:
        request = run[first].o
        if (request["acc_we_o"] and request["acc_addr_o"] == packet.addr
                and request["acc_wdata_o"] == run[packet.times[2]].word["tdata"]):
            hit(f"CPKT_CLEAR_2_{size}")
    if run[acks[-1]].i["acc_err_i"]:
        hit(f"CPKT_ACC_NEXT_2_OP{op}")
        if size > 1:
            position = "FIRST" if len(acks) == 1 else "LAST" if len(acks) == size else "MIDDLE"
            hit(f"CPKT_ACC_NEXT_1_{position}_OP{op}")
        return False
    if len(acks) == size and starts == [first] + [t + 1 for t in acks[:-1]]:
        hit(f"CPKT_ACC_1_OP{op}")
        hit(f"CPKT_ACC_2_{size}")
        if size == 4 and run[acks[-1]].o["acc_addr_o"] == 0xffffc:
            hit("CPKT_ACC_2_TOP")
        if size == 4 and all(a + 1 == b for a, b in zip(starts, acks)):
            hit("CPKT_ACC_NEXT_1_CHAIN")
        return True
    return False


def sample_response(run, packet, stop, locations, hit):
    """A response has no token ready bit on any of its transfers."""
    start = run[stop-1].output_start
    if start is None or not run[stop-1].response:
        return False
    response = run[start:stop]
    transfers = [b.out for b in response if b.send]
    head = transfers[0]["tdata"]
    op = packet.op
    hit("CPKT_READY_1_RESP")
    hit("CPKT_HDR_1_ONE" if head >> 31 else "CPKT_HDR_1_ZERO")
    location = head >> 21 & 127, head >> 16 & 31, head & 31
    if any(all(x != y for x, y in zip(old, location)) for old in locations):
        hit("CPKT_HDR_2")
    locations.add(location)
    if start >= 2 and run[start-2].i["acc_ack_i"]:
        hit("CPKT_RESP_1_FAST")
    route = run[stop].word
    if (run[stop].take and not route["tlast"] and route["tdata"].bit_count() % 2
            and any(b.word == route for b in response)):
        hit("CPKT_RESP_DONE_1")
        if any(b.out["tvalid"] and b.out["tlast"] and not b.send and b.word["tvalid"] for b in response):
            hit("CPKT_RESP_DONE_1_STALL")
    if all(not b.o["acc_req_o"] for b in response):
        for index, b in enumerate(response):
            if b.out["tvalid"] and not b.i["out_ready_i"]:
                hit("CPKT_FREE_1")
                if b.accept and not b.cfg[0] and index + 1 < len(response):
                    following = response[index+1]
                    if following.o["cfg_ack_o"] and not following.i["out_ready_i"]:
                        hit("CPKT_FREE_1_CFG")
    if (head >> 12 & 7) == 7 and len(transfers) == 1:
        hit("CPKT_RESP_1_FAIL")
        hit(f"CPKT_RESP_3_OP{op}")
        return False
    if op == 1 and len(transfers) == packet.size + 1:
        hit("CPKT_RESP_1_READ")
        hit(f"CPKT_RESP_2_{packet.size}")
        return True
    if op == 2 and len(transfers) == 1:
        hit("CPKT_RESP_1_WRITE")
        return True
    return False


def finish_packet(run, packet, stop, locations, hit):
    """stop is the first cycle ready for another header, after all side effects."""
    first = packet.times[-1] + 1
    body = run[packet.times[0]:stop]
    if packet.fault and any(b.o["acc_req_o"] for b in body):
        return False
    success = False
    if not packet.fault:
        success = sample_access(run, packet, first, stop, hit)
        if packet.op != 1:
            hit(f"CPKT_RECV_2_{packet.size}")
    if packet.op in (1, 2):
        reply_ok = sample_response(run, packet, stop, locations, hit)
        success = success and reply_ok
    if packet.fault:
        if packet.op in (1, 2) and run[stop-1].response:
            hit("CPKT_END_1_REPLY")
        elif stop == first and packet.rows[-1] in ("DROP_LAST", "ILLEGAL_LAST", "WRITE_LAST", "DATA_EARLY"):
            hit("CPKT_END_1_SILENT")
        if run[packet.times[packet.rows.index(packet.fault)]].error == 3:
            hit(f"CPKT_NO_PARTIAL_1_{packet.fault}")
    for t, row in zip(packet.times, packet.rows):
        hit(f"CPKT_RECV_1_{row}")
        hit(f"CPKT_READY_1_{run[t].stage}")
    if any(b > a + 1 for a, b in zip(packet.times, packet.times[1:])):
        hit("CPKT_RECV_3")
    if packet.fault == "BAD_CTL_LAST" and (run[packet.times[1]].word["tdata"] >> 22 & 3) == 3:
        hit("CPKT_RECV_1_PARITY_FIRST")
    if packet.illegal:
        reserved, unaligned, crossing = packet.illegal
        if not reserved and not unaligned:
            hit(f"CPKT_ILLEGAL_2_{packet.offset}_{packet.size-1}")
        if sum(packet.illegal) == 1:
            cause = ("OP", "ALIGN", "CROSS")[packet.illegal.index(True)]
            hit(f"CPKT_ILLEGAL_1_{cause}")
            if crossing and packet.op != 1 and packet.fault == "ILLEGAL_LAST":
                hit("CPKT_ILLEGAL_1_LENGTH")
    return success


def sample_receiver(run, reset, locations, hit):
    packet = Packet()
    previous_failure = None
    first_success = None
    for t, beat in enumerate(run):
        if packet.closed and beat.o["in_ready_o"]:
            ok = finish_packet(run, packet, t, locations, hit)
            if first_success is None:
                first_success = ok
            if ok and packet.op in (1, 2) and packet.times[0] == previous_failure:
                hit("CPKT_CLEAR_1")
            previous_failure = t if not ok and packet.op in (1, 2) else None
            packet = Packet()
        beat.stage = packet.phase(beat)
        if beat.take:
            packet.receive(t, beat)
        if beat.i["acc_ack_i"] and beat.i["acc_err_i"]:
            beat.error = 2
    if reset:
        reset.stage = packet.phase(reset)
    return first_success


def sample_output(run, hit):
    """Identify each owner on transfers, even for identical data from two sources."""
    grants = []
    start = None
    sends = []
    for t, beat in enumerate(run):
        if beat.out["tvalid"] and start is None:
            start = t
        if not beat.send:
            continue
        sends.append(t)
        if not beat.out["tlast"]:
            continue
        # A token handshake exposes its channel through the one-hot ready mask.
        source = beat.o["tok_ready_o"].bit_length()
        if all(run[k].o["tok_ready_o"].bit_length() == source for k in sends):
            hit(f"CPKT_OUT_1_SRC{source}")
            grants.append((start - 1, source, t))
            beat.output_start = start
            for b in run[start:t+1]:
                b.response = source == 0
                if b.out["tvalid"] and not b.send:
                    hit("CPKT_OUT_2")
                if (source and not b.i["tok_i"][source-1]["tvalid"] and not b.out["tvalid"]
                        and b.o["tok_ready_o"] == 1 << (source - 1)):
                    hit("CPKT_LOCK_2")
                    if any(w["tvalid"] for w in b.i["tok_i"]):
                        hit("CPKT_LOCK_2_CONTEND")
            if t + 1 < len(run) and not run[t+1].out["tvalid"] and not run[t+1].o["tok_ready_o"]:
                hit("CPKT_LOCK_1_SINGLE" if len(sends) == 1 else "CPKT_LOCK_1_MULTI")
        sends = []
        start = None
    return grants, sends


def sample_arb(run, grants, hit):
    rotation = []
    for t, source, last in grants:
        if t < 0 or not all(w["tvalid"] for w in run[t].i["tok_i"]):
            rotation.clear()
            continue
        if run[t].stage == "RESP":
            hit("CPKT_ARB_1")
        if rotation and t != rotation[-1][1] + 1:
            rotation.clear()
        rotation.append((source, last))
        if [s for s, _ in rotation[-10:]] == list(range(5)) * 2:
            hit("CPKT_ARB_2")


def sample_config(beats, hit):
    """Pair each acceptance with its own result, including ACK during reset."""
    for t, beat in enumerate(beats[:-1]):
        if not beat.accept:
            continue
        ack = beats[t+1]
        if not ack.o["cfg_ack_o"]:
            continue
        write, addr, data = beat.cfg
        result = ack.o["cfg_rdata_o"]
        hit("CFG_ACK_1")
        if addr == STATUS:
            hit("CFG_ENV_ADDR_1")
        if write:
            hit("CPKT_REG_1_WRITE")
            if result == 0:
                hit("CFG_RDATA_2")
        else:
            hit("CPKT_REG_1_READ")
            if result:
                hit("CFG_RDATA_1")
                if ack.reset:
                    hit("CFG_RDATA_3")
        if ack.reset:
            hit("CFG_ACK_3")
            if not ack.i["cfg_req_i"]:
                hit("CFG_ENV_HOLD_2")
            continue
        if not ack.i["cfg_req_i"] or beat.cfg != ack.cfg:
            continue
        hit("CFG_ENV_HOLD_1_WAIT")
        hit("CFG_ENV_HOLD_1_ACK")
        if t + 2 >= len(beats):
            continue
        following = beats[t+2]
        if following.reset and following.i["cfg_req_i"] and following.cfg == beat.cfg:
            hit("CFG_ONCE_2")
        if t + 5 <= len(beats) and all(not b.reset and not b.i["cfg_req_i"] and not b.o["cfg_ack_o"]
                                      for b in beats[t+2:t+5]):
            hit("CFG_ONCE_3")
        if following.accept and t + 3 < len(beats) and beats[t+3].o["cfg_ack_o"]:
            hit("CFG_ONCE_1_SAME" if following.cfg == beat.cfg else "CFG_ONCE_1_NEW")
            if (write and data == 0xffffffff and beat.o["err_o"] and not following.cfg[0]
                    and beats[t+3].o["cfg_rdata_o"] == 0):
                hit("CFG_RAZ_WI_2")


def sample_errors(run, reset, hit):
    """Use actual readbacks as witnesses. A write alone does not prove a clear."""
    previous = None
    # Each bit keeps its last change since the previous read. A later action
    # on the same bit supersedes the evidence for the earlier one.
    observed = 0
    actions = {}
    snapshot = different = access_error = ack_set = 0
    for t, beat in enumerate(run):
        following = run[t+1] if t + 1 < len(run) else reset
        if following is None:
            break
        bit = beat.error
        if bit is not None:
            event = "par_evt_o" if bit < 2 else "err_evt_o"
            if following.o[event]:
                hit(f"CPKT_EVT_1_BIT{bit}")
                if (bit in (0, 3) and bit == previous and beat.o[event]
                        and run[t-1].stage == beat.stage == "HDR"):
                    hit(f"CPKT_EVT_2_BIT{bit}")
        previous = bit

        if beat.accept and not beat.cfg[0] and following.o["cfg_ack_o"]:
            value = following.o["cfg_rdata_o"]
            for index, action in actions.items():
                before = observed >> index & 1
                after = value >> index & 1
                if action == "set" and not before and after:
                    hit(f"CPKT_ERR_1_SET{index}")
                if action == "clear" and before and not after:
                    hit(f"CPKT_ERR_1_CLEAR{index}")
                if action == "both" and after:
                    hit(f"CPKT_ERR_2_BIT{index}")
            if snapshot & value:
                hit("CPKT_REG_1_SNAPSHOT")
            if different and (observed ^ value) & different == different:
                hit("CPKT_ERR_2_DIFFERENT")
            if access_error & value:
                hit("CPKT_ERR_2_ACC")
            if ack_set & value:
                hit("CFG_ONCE_1_ACK_SET")
            observed = value
            actions.clear()
            snapshot = different = access_error = ack_set = 0

        clear = beat.cfg[2] & 15 if beat.accept and beat.cfg[0] else 0
        raised = 0 if bit is None else 1 << bit
        if clear or raised:
            snapshot &= ~(clear | raised)
            access_error &= ~(clear | raised)
            ack_set &= ~(clear | raised)
            if beat.i["acc_ack_i"] and raised & clear:
                access_error = raised
            if (t and beat.o["cfg_ack_o"] and run[t-1].accept and run[t-1].cfg[0]
                    and run[t-1].cfg[2] & raised and run[t-1].error != bit):
                ack_set = raised
            if different & (clear | raised):
                different = 0
            if beat.accept and not beat.cfg[0]:
                snapshot = raised & ~observed
            if (clear & observed and raised and not (raised & (clear | observed))
                    and not any((clear | raised) >> index & 1 for index in actions)):
                different = (clear & observed) | raised
            for index in range(4):
                if clear >> index & 1:
                    actions[index] = "both" if bit == index else "clear"
                elif bit == index:
                    actions[index] = "set"


def sample(cycles, hit):
    """Split at reset edges. A first reset cycle still carries the previous outputs."""
    beats = [Beat(cycle) for cycle in cycles]
    sample_config(beats, hit)
    locations = set()
    pending_resets = set()
    run = []
    for reset in [*beats, None]:
        if reset is not None and not reset.reset:
            run.append(reset)
            continue
        if not run:
            continue
        sample_streams(run, hit)
        grants, unfinished = sample_output(run, hit)
        fresh = sample_receiver(run, reset, locations, hit)
        sample_arb(run, grants, hit)
        sample_errors(run, reset, hit)

        first = run[0].o
        if (len(run) >= 2 and not first["in_ready_o"] and run[1].o["in_ready_o"]
                and not first["out_o"]["tvalid"] and not first["tok_ready_o"]
                and not first["acc_req_o"] and not first["err_o"]):
            hit("CPKT_READY_2")
            if fresh:
                for point in pending_resets:
                    hit(point)
        pending_resets.clear()
        if reset and len(run) >= 2:
            pending_resets.add(f"CPKT_RST_1_{reset.stage}")
            if reset.stage == "ACC" and reset.i["acc_ack_i"]:
                pending_resets.add("CPKT_RST_1_ACK")
            if unfinished:
                if run[unfinished[-1]].o["tok_ready_o"]:
                    pending_resets.add("CPKT_RST_2")
                else:
                    pending_resets.add("CPKT_RST_1_PAYLOAD")
        run = []


class Sequence:
    """Directed packets use the same handshake and access drivers as random traffic."""
    def __init__(self, ports):
        self.ports = ports
        self.rng = random.Random(45)
        self.streams = [Stream() for _ in range(ports.params["NUM_TOK"] + 1)]
        self.access = Access()
        self.replies = deque()
        self.cfg = None
        self.location = 0, 0

    def send(self, *packets):
        for packet in packets:
            self.streams[0].append(packet)

    def schedule(self):
        latency, error = self.replies.popleft() if self.replies else (1, 0)
        return latency, error, self.rng.getrandbits(32)

    def cycles(self, count=1, *, ready=1, cfg=None, reset=False, pause=None):
        """Start an optional config request, holding it until the observed acknowledgement."""
        if cfg is not None:
            assert self.cfg is None
            self.cfg = cfg
        for _ in range(count):
            inputs = self.ports.noise(self.rng, rst_n=int(not reset), out_ready_i=ready,
                                      col_i=self.location[0], row_i=self.location[1])
            self.access.drive(inputs)
            if reset:
                configure(inputs, cfg)
            else:
                configure(inputs, self.cfg)
                drive_streams(inputs, self.streams, [k != pause for k in range(len(self.streams))])
            outputs = yield inputs
            self.access.advance(inputs, outputs, self.schedule)
            if reset:
                self.cfg = None
                self.replies.clear()
                self.streams = [Stream() for _ in self.streams]
                self.location = 127 - self.location[0], 31 - self.location[1]
            else:
                advance_streams(self.streams, outputs)
                if outputs["cfg_ack_o"]:
                    self.cfg = None


ROUTE = header(7)
READ_STATUS = (0, 0x12345678)


def read_packet(size=1):
    return [ROUTE, control(1, size, 0xffff0, 31 - size)]


def resets(seq):
    """Interrupt each receiver phase and a token. Prove recovery with a fresh read."""
    yield from seq.cycles(reset=True)
    yield from seq.cycles(3)
    write = [ROUTE, control(2, 4, 0, 0), 1, 2, 3, 4]
    for packet, cycles in (
        ([], 0),                                  # HDR
        (write, 1),                               # CTL
        (write, 4),                               # DATA, two data slots stored
        ([header(9, bad=True), 2, 3, 4], 2),      # DROP
        (read_packet(4), 3),                      # ACC, on the first ACK
        (read_packet(4), 12),                     # RESP, between header and data
    ):
        if packet:
            seq.send(packet)
            yield from seq.cycles(cycles)
        yield from seq.cycles(reset=True)
        seq.send(read_packet())
        yield from seq.cycles(10)

    seq.replies.append((35, 0))
    seq.send(read_packet())
    yield from seq.cycles(11)
    yield from seq.cycles(reset=True)
    seq.send(read_packet())
    yield from seq.cycles(10)
    seq.streams[4].append([0x11, 0x22, 0x33])
    yield from seq.cycles(2)
    yield from seq.cycles(reset=True)
    seq.send(read_packet())
    yield from seq.cycles(10)


def status_races(seq):
    yield from seq.cycles(reset=True)
    yield from seq.cycles()
    parity = [header(0, bad=True)]
    short = [ROUTE]
    # Snapshot and read back before any repeat can hide the original pulse.
    seq.send(parity)
    yield from seq.cycles(2, cfg=READ_STATUS)
    yield from seq.cycles(2, cfg=READ_STATUS)
    seq.send(parity, parity)
    yield from seq.cycles(2)
    yield from seq.cycles(2, cfg=READ_STATUS)
    seq.send(parity)
    yield from seq.cycles(2, cfg=(1, 1))
    yield from seq.cycles(2, cfg=READ_STATUS)

    # Clear route parity and set TLAST in one update.
    seq.send(short)
    yield from seq.cycles(2, cfg=(1, 1))
    yield from seq.cycles(2, cfg=READ_STATUS)
    seq.send(short)
    yield from seq.cycles(2, cfg=(1, 8))
    yield from seq.cycles(2, cfg=READ_STATUS)
    seq.send(short, short)
    yield from seq.cycles(2)

    for bit, bad in ((1, control(3, 1, 0, 0, bad=True)), (2, control(3, 1, 0, 0))):
        seq.send([ROUTE, bad])
        yield from seq.cycles(2)
        yield from seq.cycles(2, cfg=READ_STATUS)
        seq.send([ROUTE, bad])
        yield from seq.cycles()
        yield from seq.cycles(2, cfg=(1, 1 << bit))
        yield from seq.cycles(2, cfg=READ_STATUS)

    # A W1C request is still high on its ACK, but must not clear a new event.
    yield from seq.cycles(cfg=(1, 1))
    seq.send(parity)
    yield from seq.cycles()
    yield from seq.cycles(2, cfg=READ_STATUS)
    # Align a write with the error return of a read access.
    seq.replies.append((1, 1))
    seq.send(read_packet())
    yield from seq.cycles(3)
    yield from seq.cycles(2, cfg=(1, 4))
    yield from seq.cycles(2, cfg=READ_STATUS)
    yield from seq.cycles(2, cfg=(1, 0xffffffff))
    yield from seq.cycles(2, cfg=READ_STATUS)
    yield from seq.cycles(2, cfg=READ_STATUS)
    yield from seq.cycles(reset=True, cfg=READ_STATUS)
    seq.send(parity)
    yield from seq.cycles(2)
    yield from seq.cycles(cfg=READ_STATUS)
    yield from seq.cycles(reset=True)
    yield from seq.cycles(2)


def boundaries(seq):
    yield from seq.cycles(reset=True)
    # Cover the sparse upper triangle of offset + nw, with a competing length error.
    for size in range(2, 5):
        for offset in range(5 - size, 4):
            seq.send([ROUTE, control(2, size, 4 * offset, 31)])
    # Control-only write, one word short, one too many, read with trailing junk.
    seq.send([ROUTE, control(2, 1, 0, 0)],
             [ROUTE, control(0, 4, 0, 1), 1, 2, 3],
             [ROUTE, control(2, 1, 0, 2), 1, 2],
             [ROUTE, control(1, 1, 0, 3), 1, 2, 3])
    for size in range(1, 5):
        seq.send(read_packet(size))
    yield from seq.cycles(112)


def access_errors(seq):
    yield from seq.cycles(reset=True)
    # A long first word followed immediately by three minimum-latency accesses.
    seq.send([ROUTE, control(2, 4, 0xffff0, 31), 0, 0xffffffff, 0x55555555, 0xaaaaaaaa])
    seq.replies.extend([(40, 0), (1, 0), (1, 0), (1, 0)])
    for op in range(3):
        for failing in (0, 2, 3):
            payload = [] if op == 1 else [0xf0, 0xf4, 0xf8, 0xfc]
            seq.send([ROUTE, control(op, 4, 0xffff0, 31), *payload], read_packet(2))
            seq.replies.extend([(1, 0)] * failing + [(1, 1), (1, 0), (1, 0)])
    yield from seq.cycles(290)


def rotations(seq):
    yield from seq.cycles(reset=True)
    seq.send(read_packet(), read_packet(2), read_packet(3))
    yield from seq.cycles(5)
    # All four token heads arrive on the response arbitration cycle.
    for source, stream in enumerate(seq.streams[1:], start=1):
        for packet in range(4):
            stream.append([source << 16 | packet, 0x80000000 | packet])
    yield from seq.cycles()
    yield from seq.cycles(4, ready=0, cfg=READ_STATUS)
    yield from seq.cycles()  # response header
    yield from seq.cycles(4, ready=0)
    yield from seq.cycles(4)  # response tail, arbitration, two token words
    yield from seq.cycles(2)  # next arbitration and first word
    yield from seq.cycles(3, pause=2)
    yield from seq.cycles(60)


def directed(ports):
    def trace(scenario):
        seq = Sequence(ports)
        yield from scenario(seq)
        # The next trace can select its own static coordinates after this edge.
        yield from seq.cycles(reset=True)

    return [(scenario.__name__, trace(scenario))
            for scenario in (resets, status_races, boundaries, access_errors, rotations)]
