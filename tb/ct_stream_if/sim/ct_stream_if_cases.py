"""Packet stimulus and pin-level coverage of ct_stream_if."""

from collections import deque
from dataclasses import dataclass, field
import random


KINDS = ("WORD", "PH", "CPH")
MODES = ("BLK", "NB")
STREAMS = ("SS", "MS")

POINTS = {
    **{f"STRM_VALID_1_{kind}_{mode}": f"{mode} {kind} handshakes with a valid payload"
       for kind in KINDS for mode in MODES},
    "STRM_ENV_READY_1_HIGH": "Eight consecutive ready cycles include an MS transfer",
    "STRM_ENV_READY_1_MIXED": "Multiple ready transitions in both directions during MS traffic",
    "STRM_ENV_READY_1_LOW": "Eight consecutive not-ready cycles include a blocked MS write",
    "STRM_ENV_RST_1": "Core-only reset followed by reset outputs",
    "STRM_ENV_RST_2": "Tile and core reset together followed by reset outputs",
    "STRM_RD_ORDER_1": "Six consecutive issued reads each reach E8",
    "STRM_RD_ORDER_1_FULL": "Oldest of six unexecuted reads handshakes and reaches E8",
    "STRM_RD_ORDER_1_REFILL": "Full read queue takes a younger word on the edge that registers another read",
    "STRM_RD_ORDER_2": "Three consecutive reads alternate modes and reach E8",
    "STRM_RD_BLK_1": "Blocking read completes with a word offered before registration",
    "STRM_RD_BLK_1_REGISTER": "Word first offered in the blocking read registration cycle is taken in E2",
    **{f"STRM_RD_BLK_2_E{stage}": f"Blocking read first receives a valid word in E{stage}"
       for stage in range(2, 8)},
    "STRM_RD_BLK_3": "Blocking read takes a new word during a stall unrelated to SS",
    "STRM_RD_NB_1_OK": "First E7 cycle consumes a word and reports success in E8",
    "STRM_RD_NB_1_MISS": "First E7 cycle sees no valid word and reports failure in E8",
    "STRM_RD_NB_2": "First E7 cycle fails, a word arrives while still stopped in E7 and is not taken",
    "STRM_RD_NB_2_HELD_SUCCESS": "After an E7 success another word waits while writeback stays on the first word",
    "STRM_RD_NB_3": "Adjacent NB and blocking reads both reach E8",
    "STRM_RD_READY_1": "SS word is offered with no stream read in E1 through E8 and ready stays low",
    "STRM_HIST_1_CLEARED": "NB miss before any word is taken since tile reset",
    "STRM_HIST_1_RECEIVED": "NB miss uses data and TLAST from the last handshake",
    "STRM_HIST_1_SOFT": "NB miss uses history from before core-only reset",
    "STRM_HIST_1_RECLEARED": "Tile reset after receiving a word clears history for the next NB miss",
    "STRM_RD_WB_1": "Every r0 through r31 appears as a valid E7 writeback destination",
    "STRM_RD_WB_2": "E7 read has valid writeback data held across multiple stall beats",
    "STRM_RD_STALL_1_BEFORE": "Read hands off before E7 and does not stall on E7 entry",
    "STRM_RD_STALL_1_AT": "Word first arrives at E7 entry and stall clears on the following beat",
    "STRM_RD_STALL_1_AFTER": "Word first arrives after E7 entry and stall clears on the following beat",
    **{f"STRM_SS0_1_{result}": f"SS0 reports {result.lower()}" for result in ("OK", "MISS")},
    **{f"STRM_SS0_2_LAST{last}": f"SS0 reports TLAST={last}" for last in (0, 1)},
    "STRM_SS0_3": "Adjacent reads report SS0 on consecutive cycles",
    **{f"STRM_WORD_1_{kind}": f"{kind} payload is visible on a handshake" for kind in KINDS},
    **{f"STRM_WORD_2_{kind}_{par}": f"{kind} handshakes with odd parity and parity bit {par}"
       for kind in KINDS[1:] for par in (0, 1)},
    "STRM_WORD_3": "Every row and column bit is seen clear and set in transferred data headers",
    **{f"STRM_LAST_1_MODE{last}_R28_{r28}": f"TLAST mode {last} with r28[0]={r28} is transferred"
       for last in range(4) for r28 in (0, 1)},
    "STRM_WR_BLK_1": "Blocking write handshakes on E1 entry",
    "STRM_WR_BLK_1_SIMULTANEOUS": "A blocking write and a stream read handshake on the same beat",
    "STRM_WR_BLK_2": "Blocking write handshakes after multiple wait cycles",
    "STRM_WR_BLK_3": "Accepted blocking write stays in E1 another stopped cycle with valid low",
    "STRM_WR_STALL_1": "MS and SS both stall in one cycle",
    "STRM_WR_NB_1_DROP": "Advancing NB write with ready low reports failure in E3",
    "STRM_WR_NB_1_SEND": "Advancing NB write with ready high sends and reports success in E3",
    "STRM_WR_NB_2": "MS ready changes during two stalled E1 cycles with NB valid suppressed",
    "STRM_MS0_1_OK": "MS0 reports a success",
    "STRM_MS0_1_MISS": "MS0 reports a failure",
    "STRM_MS0_2": "Adjacent NB writes report MS0 on consecutive cycles",
    "STRM_WR_IDLE_1": "Bubble in E1 has no MS valid",
    "STRM_WR_IDLE_2": "Issued packet without a write has no MS valid in E1",
    "STRM_QUIESCE_1_SS": "Quiesce suppresses read ready the beat after starting on a waiting read",
    "STRM_QUIESCE_1_MS": "Quiesce begins with a blocked write that handshakes before idle",
    "STRM_QUIESCE_1_LATE_WORD": "A word offered after quiesce is held until restart",
    "STRM_IDLE_1": "Drain moves from busy to idle with no intervening issue",
    "STRM_IDLE_2": "Quiesce makes idle visible with an unfinished read still in flight",
    "STRM_RST_1": "Reset drops a word taken by a read that has not written back",
    "STRM_RST_2": "Tile reset drops a blocked write",
    "PIPE_STEP_1_ONE": "Exactly one hold with all eleven stages occupied, then advancement",
    "PIPE_STEP_1_MANY": "Multiple holds with all eleven stages occupied, then advancement",
    "PIPE_STEP_2": "Consecutive advances move issued stream operations to their output stages",
    "PIPE_STEP_3": "Two stream packets interleaved with two bubbles reach writeback",
    "PIPE_ISS_2": "Stall holds the same D stream controls until issue and a visible side effect",
    "PIPE_SEQ_1": "Consecutive issued packets with sequence 15 and 0 reach output stages",
    "PIPE_SEQ_2": "Sequence increments across a bubble and both packets reach output stages",
    "PIPE_SEQ_3": "First issued stream operation after core-only reset carries sequence zero",
    "PIPE_CTL_1_HELD": "Active D controls change without issue over a stop and do not produce a transaction",
    "PIPE_CTL_1_DRAIN": "Advancing without issue and active D controls inserts an observable bubble",
    "PIPE_EMPTY_1": "Twelve consecutive bubbles drain all stages and the outputs are inactive",
    "PIPE_EMPTY_2": "Two issued reads separated by a bubble reach E7 with no writeback between",
    "PIPE_OPND_HOLD_1": "A multibeat E1 hold preserves the operands of a blocked write",
    "PIPE_ONCE_1_SS": "Blocking read completes, then stays in E7 at least two stopped beats with stable data",
    "PIPE_ONCE_1_MS": "Blocking write completes, then stays in E1 at least two stopped beats with no extra valid",
    "PIPE_ONCE_2_SS": "Read takes a word on a pipeline advance and the result reaches E8",
    "PIPE_ONCE_2_MS": "Blocking write handshakes on an advance",
    "PIPE_ONCE_3_SS": "After an isolated read completes during an E7 hold, a new word waits without a second read",
    "PIPE_ONCE_3_MS": "MS ready goes low and then high again while an accepted blocking write stays in E1",
    "PIPE_NO_SPEC_1": "Active D controls remain unissued for eight empty, quiet cycles",
    "PIPE_STALL_1_SS": "Only the read stall is asserted",
    "PIPE_STALL_1_MS": "Only the write stall is asserted",
    "PIPE_STALL_2_SS": "The first cycle with the read stall released advances",
    "PIPE_STALL_2_MS": "The first cycle with the write stall released advances",
    **{f"PIPE_IDLE_1_{kind}": f"{kind} is pending, completes and the interface becomes idle"
       for kind in ("SS_BLK", "SS_NB_OK", "SS_NB_MISS", "MS_BLK", "MS_NB_OK", "MS_NB_MISS")},
    "PIPE_IDLE_2": "An occupied pipeline advances bubbles until completely drained and idle",
    "PIPE_RST_1": "All eleven stages occupied on reset, with visible active stream outputs cleared",
    "PIPE_RST_2": "Reset while a stream stall is asserted visibly clears the stall",
    "PIPE_QUIESCE_1_SS_BLK": "Quiesce and core-only reset exercise a blocking read at each stage E1 to E8",
    "PIPE_QUIESCE_1_SS_NB": "Quiesce and core-only reset exercise a nonblocking read at each stage E1 to E8",
    "PIPE_QUIESCE_1_MS_BLK": "Quiesce and core-only reset exercise an E1 blocking write before and after its send",
    "PIPE_QUIESCE_1_MS_NB": "Quiesce and core-only reset exercise a nonblocking write at E1 to E3",
    "PIPE_QUIESCE_2": "An E1 blocked write waits at least eight quiesce cycles before acceptance",
    "PIPE_QUIESCE_3": "A new stream operation completes following core-only reset",
    "PIPE_ENV_STEP_1": "A hold with no module stall is followed by advancement",
    "PIPE_ENV_STEP_2": "Module stall blocks advance until the stall releases",
    "PIPE_ENV_CTL_1": "Both read modes and all write kinds and modes have been issued",
    "PIPE_ENV_OPND_1_ONE": "A blocked write holds its operands for one hold and changes operands after advancement",
    "PIPE_ENV_OPND_1_MANY": "A blocked write holds its operands for more than one hold and changes operands after advancement",
    "PIPE_ENV_QUIESCE_1_FOUR": "Quiesce is held across exactly four reset cycles",
    "PIPE_ENV_QUIESCE_1_LONG": "Quiesce is held across more than four reset cycles",
    **{f"HS_HOLD_1_{port}_{length}": f"{port} holds the word through {length.lower()} stall to handshake"
       for port in STREAMS for length in ("ONE", "MANY")},
    **{f"HS_HOLD_2_{port}": f"{port} starts offering a word during continuing backpressure and keeps it stable"
       for port in STREAMS},
    **{f"HS_NO_WAIT_1_{port}": f"{port} drives valid during long backpressure" for port in STREAMS},
    **{f"HS_ORDER_1_{port}": f"{port} handshakes on consecutive cycles" for port in STREAMS},
    **{f"HS_ORDER_2_{port}_{signal}": f"{port} handshakes resume after a {signal.lower()} gap"
       for port in STREAMS for signal in ("VALID", "READY")},
}
EXCLUDED = {
    "PIPE_ISS_1": "The ifetch D packet valid is not a port; an absent packet and a packet with no stream slots are indistinguishable.",
    "PIPE_WB_1": "The register file that accepts writeback and returns old operands is outside the module.",
    "PIPE_RBW_1": "There is no register-file read or commit interface on this module.",
    "PIPE_RBW_2": "There is no register-file read or commit interface on this module.",
    "PIPE_YOUNGEST_1": "Same-register writes from other units and their arbitration are outside the module.",
}


@dataclass
class Packet:
    ss: dict
    ms: dict
    operands: dict


def packet(ports, rng, read=None, write=None):
    ss = ports.random(ports.inputs["ss_ctl_i"], rng)
    ms = ports.random(ports.inputs["ms_ctl_i"], rng)
    ss.update(read if read is not None else {"valid": 0})
    ms.update(write if write is not None else {"valid": 0})
    operands = {name: ports.random(ports.inputs[name], rng)
                for name in ("st_i", "cm_i", "r28_i")}
    return Packet(ss, ms, operands)


class Pipeline:
    """Decode, issue and E1 operand delivery for one VLIW packet at a time."""

    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.sequence = 0
        self.e1 = None
        self.write_sent = False
        self.empty_operands = packet(ports, rng).operands

    def cycle(self, pending, ss, ms_ready, core_id, *, advance=True,
              core_reset=False, tile_reset=False, quiesce=False):
        # The registered stall output is current after the preceding edge.
        # Write stall uses the new switch ready and the E1 handshake history.
        before = self.ports.now() if advance and not (core_reset or quiesce) else None
        blocked_write = (self.e1 and self.e1.ms["valid"] and not self.e1.ms["nb"]
                         and not self.write_sent and not ms_ready)
        step = bool(before and not before["stall_ss_o"] and not blocked_write)
        issue = step and pending is not None

        ss_ctl = pending.ss if pending else self.ports.random(self.ports.inputs["ss_ctl_i"], self.rng)
        if pending:
            ms_ctl = pending.ms
        else:
            ms_ctl = self.ports.random(self.ports.inputs["ms_ctl_i"], self.rng)
            ms_ctl["kind"] = self.rng.randrange(4)
        operands = self.e1.operands if self.e1 else self.empty_operands
        values = self.ports.idle(
            rst_n=int(not core_reset), tile_rst_n=int(not tile_reset), quiesce_i=int(quiesce),
            pipe_i={"step": int(step), "iss": int(issue),
                    "seq": self.sequence if issue else self.rng.randrange(16)},
            ss_ctl_i=ss_ctl, ms_ctl_i=ms_ctl, ss_i=ss, ms_ready_i=int(ms_ready),
            core_id_i=core_id, **operands,
        )
        outputs = yield values
        if core_reset or step:
            self.e1 = pending if issue else None
            self.write_sent = False
            self.empty_operands = packet(self.ports, self.rng).operands
        elif self.e1 and outputs["ms_o"]["tvalid"] and ms_ready:
            self.write_sent = True
        if core_reset:
            self.sequence = 0
        elif issue:
            self.sequence = (self.sequence + 1) & 0xf
        return outputs, issue, step


class Switch:
    """Local switch ports in circuit mode, with upstream arrivals and downstream pops."""

    def __init__(self, rng):
        self.rng = rng
        self.to_core = deque()
        self.from_core = deque()
        self.source_ready = False
        self.ready = False
        self.clock = 0

    def pins(self):
        # The local master buffer is depth 3, latency 1 (SMP_BUF).
        # Its head can only change on an edge, including during core reset.
        if self.to_core:
            ss = self.to_core[0]
        else:
            ss = {"tvalid": 0, "tdata": self.rng.getrandbits(32), "tlast": self.rng.randrange(2)}
        return ss, self.ready

    def tick(self, outputs, ss, ready, tile_reset, arrive, drain):
        if tile_reset:
            self.to_core.clear()
            self.from_core.clear()
            self.source_ready = False
            self.ready = False
        else:
            if ss["tvalid"] and outputs["ss_ready_o"]:
                self.to_core.popleft()
            if arrive and self.source_ready:
                self.to_core.append({"tvalid": 1, "tdata": self.rng.getrandbits(32),
                                     "tlast": self.rng.randrange(2)})
            self.source_ready = len(self.to_core) < 3

            # The core writes the slave buffer, depth 5, latency 2 (SSP_BUF).
            # FIFO_READY depends only on the previous edge's new occupancy.
            if drain and self.from_core and self.clock - self.from_core[0][0] >= 2:
                self.from_core.popleft()
            if ready and outputs["ms_o"]["tvalid"]:
                self.from_core.append((self.clock, outputs["ms_o"]))
            self.ready = len(self.from_core) < 5
        self.clock += 1


class Bursts:
    """Draw independent runs of event probabilities."""

    def __init__(self, rng, rates):
        self.rng = rng
        self.rates = rates
        self.left = 0
        self.rate = 0.0

    def next(self):
        if not self.left:
            self.left = self.rng.randrange(18, 86)
            self.rate = self.rng.choice(self.rates)
        self.left -= 1
        return self.rng.random() < self.rate


def random_trace(ports, rng):
    """Mix independent bursts of issue, switch traffic and backpressure."""
    pipe = Pipeline(ports, rng)
    switch = Switch(rng)
    pending = None
    core_id = rng.getrandbits(32)
    quiesce = False
    reset_left = 2
    tile_reset = True
    reset_finished = False
    previous_idle = False

    issue = Bursts(rng, (0.25, 0.75, 1.0))
    read = Bursts(rng, (0.12, 0.55, 0.94))
    write = Bursts(rng, (0.12, 0.55, 0.94))
    source = Bursts(rng, (0.0, 0.08, 0.5, 1.0))
    drain = Bursts(rng, (0.0, 0.08, 0.5, 1.0))
    nb_read = Bursts(rng, (0.15, 0.5, 0.85))
    nb_write = Bursts(rng, (0.15, 0.5, 0.85))
    advance = Bursts(rng, (0.6, 0.9, 1.0))
    for _ in range(7200):
        if not reset_left:
            if rng.random() < 0.004:
                tile_reset = True
                reset_left = rng.randrange(4, 8) if quiesce else rng.randrange(1, 5)
            elif reset_finished:
                quiesce = False
                reset_finished = False
            elif quiesce and previous_idle:
                tile_reset = False
                reset_left = rng.randrange(4, 8)
            elif not quiesce and rng.random() < 0.009:
                quiesce = True

        offer_packet = issue.next()
        read_valid, write_valid = read.next(), write.next()
        read_nb, write_nb = nb_read.next(), nb_write.next()
        if not reset_left and not quiesce:
            # D may be withdrawn before issue. The E1 packet stays together.
            if pending is not None and rng.random() < 0.12:
                pending = None
            if pending is None and offer_packet:
                pending = packet(
                    ports, rng,
                    {"valid": int(read_valid), "nb": int(read_nb)},
                    {"valid": int(write_valid), "nb": int(write_nb)},
                )

        ss, ready = switch.pins()
        arrive, pop = source.next(), drain.next()
        outputs, issued, _ = yield from pipe.cycle(
            pending, ss, ready, core_id, advance=advance.next(),
            core_reset=bool(reset_left), tile_reset=bool(reset_left and tile_reset),
            quiesce=quiesce,
        )
        switch.tick(outputs, ss, ready, bool(reset_left and tile_reset), arrive, pop)
        previous_idle = bool(outputs["idle_o"])
        if reset_left:
            pending = None
            if tile_reset:
                core_id = rng.getrandbits(32)
            reset_left -= 1
            reset_finished = not reset_left
        elif issued:
            pending = None


class Directed:
    """Schedule unusual peer events while holding any pending SS word."""

    def __init__(self, ports):
        self.rng = random.Random(34)
        self.ports = ports
        self.pipe = Pipeline(ports, self.rng)
        self.ss = None
        self.core_id = self.rng.getrandbits(32)

    def cycle(self, pending=None, *, offer=False, ready=True, advance=True,
              reset=False, tile=False, quiesce=False):
        if offer or self.ss is None:
            word = {"tvalid": int(offer), "tlast": self.rng.randrange(2),
                    "tdata": self.rng.getrandbits(32)}
            if self.ss is None or not self.ss["tvalid"]:
                self.ss = word
        outputs, _, _ = yield from self.pipe.cycle(
            pending, self.ss, ready, self.core_id, advance=advance,
            core_reset=reset or tile, tile_reset=tile, quiesce=quiesce,
        )
        if tile or (self.ss["tvalid"] and outputs["ss_ready_o"]):
            self.ss = None
        if self.ss is not None and not self.ss["tvalid"]:
            self.ss = None
        return outputs

    def read(self, nb=False):
        return packet(self.ports, self.rng, read={"valid": 1, "nb": int(nb)})

    def write(self, nb=False, **fields):
        return packet(self.ports, self.rng, write={"valid": 1, "nb": int(nb)} | fields)

    def run(self, count, **pins):
        for _ in range(count):
            yield from self.cycle(**pins)


def directed(ports):
    return [
        ("read arrival and queue limits", read_boundaries(Directed(ports))),
        ("packed pipeline and isolated holds", pipeline_boundaries(Directed(ports))),
        ("soft reset by stage", quiesce_boundaries(Directed(ports))),
    ]


def read_boundaries(tb):
    for stage in range(2, 8):
        yield from tb.cycle(tile=True)
        yield from tb.cycle(tb.read())
        yield from tb.run(stage - 1)
        # The packet is now in the requested stage. E7 arrival must release
        # read stall on the next beat, even when the incoming valid drops.
        yield from tb.cycle(offer=True, advance=(stage != 3))
        yield from tb.run(8)

    yield from tb.cycle(tile=True)
    yield from tb.cycle(tb.read())
    yield from tb.cycle(offer=True)
    yield from tb.run(8)

    yield from tb.cycle(tile=True)
    for _ in range(7):
        yield from tb.cycle(tb.read())
    yield from tb.cycle(offer=True)
    yield from tb.cycle(offer=True)
    yield from tb.run(14, offer=True)

    # The earlier word is cleared by tile reset. An empty read then misses.
    yield from tb.cycle(tile=True)
    yield from tb.cycle(tb.read(nb=True))
    yield from tb.run(10)


def pipeline_boundaries(tb):
    yield from tb.cycle(tile=True)
    for _ in range(12):
        yield from tb.cycle(tb.read(nb=True), offer=True)
    yield from tb.cycle(offer=True, advance=False)
    yield from tb.cycle(offer=True)
    yield from tb.run(3, offer=True, advance=False)
    yield from tb.cycle(offer=True)
    yield from tb.cycle(offer=True, tile=True)
    yield from tb.run(2)

    # Exercise write replay protection when ready rises, drops, and rises again
    # before E1 is allowed to leave. Build an exact single-hold write first.
    yield from tb.cycle(tb.write(kind=2, last=3))
    yield from tb.cycle(ready=False)
    yield from tb.cycle(tb.write(kind=2, last=3))
    yield from tb.run(3, ready=False)
    yield from tb.cycle(advance=False)
    yield from tb.cycle(ready=False, advance=False)
    yield from tb.cycle(advance=False)
    yield from tb.run(14)

    for nb in (False, True):
        # Let another word arrive after the completed read while E7 is held.
        yield from tb.cycle(tile=True)
        yield from tb.cycle(tb.read(nb))
        yield from tb.run(6)
        yield from tb.cycle(offer=True, advance=False)
        yield from tb.run(3, offer=True, advance=False)
        yield from tb.run(14)

    # An active decode bus can change for a long time without issue.
    yield from tb.cycle(tile=True)
    for _ in range(9):
        yield from tb.cycle(tb.write(), advance=False)
    yield from tb.cycle(tb.read(nb=True))
    yield from tb.cycle()
    yield from tb.cycle(tb.read(nb=True))
    yield from tb.cycle()
    yield from tb.run(13)


def quiesce_boundaries(tb):
    for nb in (False, True):
        for stage in range(1, 9):
            yield from tb.cycle(tile=True)
            yield from tb.cycle(tb.read(nb))
            for _ in range(stage - 1):
                yield from tb.cycle(offer=(stage == 8))
            yield from tb.cycle(quiesce=True)
            # Offer the word after ready is suppressed. The switch does not
            # reset with the core, so keep it pending into the next run.
            yield from tb.run(2, quiesce=True, offer=True)
            yield from tb.run(4, quiesce=True, reset=True)
            yield from tb.cycle(tb.read(nb=True))
            yield from tb.run(10)

    for age in (1, 2, 3):
        yield from tb.cycle(tile=True)
        yield from tb.cycle(tb.write(nb=True))
        yield from tb.run(age - 1)
        yield from tb.run(2, quiesce=True)
        yield from tb.run(5, quiesce=True, reset=True)
        yield from tb.run(2)

    for sent in (False, True):
        yield from tb.cycle(tile=True)
        yield from tb.cycle(tb.write())
        yield from tb.cycle(advance=False, ready=sent)
        yield from tb.run(9, quiesce=True, ready=False)
        yield from tb.run(3, quiesce=True)
        yield from tb.run(4, quiesce=True, reset=True)
        yield from tb.run(2)


@dataclass
class ObservedPacket:
    """Issue and observation history for a packet tracked from the pins."""

    ss: dict
    ms: dict
    stage_since: int
    issue_number: int
    advance_number: int
    seq: int
    issued: bool
    tags: set = field(default_factory=set)
    related: list = field(default_factory=list)
    read_at: int | None = None
    read_stage: int = 0
    read_ok: bool = False
    arrival_at_read: bool = False
    stall_at_read: bool = False
    taken_data: int | None = None
    wb_hold: int = 0
    wb_data: int | None = None
    sent_at: int | None = None
    ms_ready_at_advance: int | None = None
    write_wait: int = 0
    write_holds: int = 0
    ready_fell: bool = False
    visible: bool = False


def quiet(outputs):
    return bool(outputs["idle_o"] and not (
        outputs["ss_ready_o"] or outputs["ms_o"]["tvalid"] or outputs["wr_o"]["we"]
        or outputs["ss0_o"]["we"] or outputs["ms0_o"]["we"]
        or outputs["stall_ss_o"] or outputs["stall_ms_o"]
    ))


def payload(word):
    return word["tdata"], word["tlast"]


class Handshakes:
    def __init__(self):
        self.wait = 0
        self.low = 0
        self.previous_word = None
        self.previous_take = False
        self.started_under_pressure = False
        self.seen_transfer = False
        self.gaps = set()

    def observe(self, port, word, ready, hit):
        valid = word["tvalid"]
        take = valid and ready
        if valid and not ready:
            if not self.wait:
                self.previous_word = payload(word)
                self.started_under_pressure = self.low >= 2
            if self.previous_word == payload(word):
                self.wait += 1
            else:
                self.wait = 0
        elif self.wait:
            if take and self.previous_word == payload(word):
                length = "ONE" if self.wait == 1 else "MANY"
                hit(f"HS_HOLD_1_{port}_{length}")
                if self.started_under_pressure:
                    hit(f"HS_HOLD_2_{port}")
            self.wait = 0
        self.low = self.low + 1 if not ready else 0
        if self.wait >= 8:
            hit(f"HS_NO_WAIT_1_{port}")
        if take:
            if self.previous_take:
                hit(f"HS_ORDER_1_{port}")
            for signal in self.gaps:
                hit(f"HS_ORDER_2_{port}_{signal}")
            self.gaps.clear()
            self.seen_transfer = True
        elif self.seen_transfer:
            if not valid and ready:
                self.gaps.add("VALID")
            if valid and not ready:
                self.gaps.add("READY")
        self.previous_take = take


class Sampler:
    def __init__(self, hit):
        self.hit = hit
        self.stages = [None] * 11
        self.advance_number = 0
        self.issue_number = 0
        self.previous = None
        self.last_issued = None
        self.hold_count = 0
        self.stall_run = 0
        self.advance_count = 0
        self.bubbles = 0
        self.draining = False
        self.d_hold = 0
        self.held_decode = None
        self.last_reads = deque(maxlen=6)
        self.read_bubbles = deque(maxlen=2)
        self.last_ms0 = None
        self.destinations = set()
        self.controls = set()
        self.coordinates = set()
        self.links = {port: Handshakes() for port in STREAMS}
        self.ms_high = self.ms_low = 0
        self.ready_edges = set()
        self.ms_traffic = False
        self.history = None
        self.cleared_history = False
        self.soft_history = False
        self.ss_since = 0
        self.just_reset = set()
        self.soft_restart = False
        self.quiesce_pending = set()
        self.quiesce_seen = set()
        self.quiesce_start = None
        self.quiesce_write = None
        self.quiesce_write_sent = False
        self.quiesce_wait_ss = False
        self.quiesce_word = None
        self.quiesce_resets = 0
        self.completed = []
        self.last_completed = []
        self.operand_change = None
        self.full_take_at = None

    def observe(self, cycle):
        self.t = cycle["index"]
        self.i = cycle["in"]
        self.o = cycle["out"]
        self.pipe = self.i["pipe_i"]
        self.ss = self.i["ss_i"]
        self.ms = self.o["ms_o"]
        self.ready = self.i["ms_ready_i"]
        self.e1, _, self.e3, _, _, _, self.e7, self.e8, *_ = self.stages
        self.take = self.ss["tvalid"] and self.o["ss_ready_o"]
        self.send = self.ms["tvalid"] and self.ready

        if self.just_reset and quiet(self.o):
            for name in self.just_reset:
                self.hit(name)
            self.just_reset.clear()
        if self.previous is None:
            self._reset()
        else:
            pi, po = self.previous
            prev_take = pi["ss_i"]["tvalid"] and po["ss_ready_o"]
            if prev_take or not pi["ss_i"]["tvalid"] or not pi["tile_rst_n"]:
                self.ss_since = self.t
            if self.i["tile_rst_n"]:
                self.links["SS"].observe("SS", self.ss, self.o["ss_ready_o"], self.hit)
            if self.i["rst_n"]:
                self.links["MS"].observe("MS", self.ms, self.ready, self.hit)

            self._quiesce(pi)
            if self.i["rst_n"]:
                self._read()
                self._write()
                self._pipeline(pi, po)
            else:
                self._reset()

        if self.i["tile_rst_n"] and self.take and self.previous is not None:
            self.history = payload(self.ss)
            self.soft_history = False
        self.previous = (self.i, self.o)

    def _reset(self):
        tile = not self.i["tile_rst_n"]
        self.just_reset.add("STRM_ENV_RST_2" if tile else "STRM_ENV_RST_1")
        if any(p and p.ss["valid"] and p.read_at is not None for p in self.stages[1:7]):
            self.just_reset.add("STRM_RST_1")
        if self.o["stall_ss_o"] or self.o["stall_ms_o"]:
            if self.previous is not None:
                self.just_reset.add("PIPE_RST_2")
        if self.e1 and self.e1.ms["valid"] and self.o["stall_ms_o"] and tile:
            self.just_reset.add("STRM_RST_2")
        if all(p and p.issued for p in self.stages) and not quiet(self.o):
            self.just_reset.add("PIPE_RST_1")

        if tile:
            if self.previous is None or self.previous[0]["tile_rst_n"]:
                self.cleared_history = self.history not in (None, (0, 0))
            self.history = None
            self.soft_history = False
            self.soft_restart = False
            self.links["SS"] = Handshakes()
            self.quiesce_word = None
        elif self.previous is not None and self.previous[0]["rst_n"]:
            self.soft_history = self.history is not None
            self.soft_restart = True
            self.quiesce_seen.update(self.quiesce_pending)
            for name, stages in (
                ("SS_BLK", set(range(1, 9))), ("SS_NB", set(range(1, 9))),
                ("MS_NB", {1, 2, 3}), ("MS_BLK", {False, True}),
            ):
                if all((name, stage) in self.quiesce_seen for stage in stages):
                    self.just_reset.add(f"PIPE_QUIESCE_1_{name}")

        self.stages = [None] * 11
        self.last_reads.clear()
        self.read_bubbles.clear()
        self.last_ms0 = self.last_issued = None
        self.links["MS"] = Handshakes()
        self.hold_count = self.stall_run = self.advance_count = self.bubbles = self.d_hold = 0
        self.draining = False
        self.full_take_at = None
        self.held_decode = None
        self.completed = []
        self.last_completed = []
        self.operand_change = None
        self.ms_high = self.ms_low = 0
        self.ready_edges.clear()
        self.ms_traffic = False

    def _quiesce(self, pi):
        q = self.i["quiesce_i"]
        if q and not pi["quiesce_i"] and self.i["rst_n"]:
            self.quiesce_start = self.t
            self.quiesce_resets = 0
            self.quiesce_pending = {
                (f"SS_{MODES[p.ss['nb']]}", stage)
                for stage, p in enumerate(self.stages[:8], 1) if p and p.ss["valid"]
            }
            self.quiesce_pending.update(
                ("MS_NB", stage) for stage, p in enumerate(self.stages[:3], 1)
                if p and p.ms["valid"] and p.ms["nb"]
            )
            if self.e1 and self.e1.ms["valid"] and not self.e1.ms["nb"]:
                self.quiesce_pending.add(("MS_BLK", self.e1.sent_at is not None))
            self.quiesce_write = self.e1 if self.o["stall_ms_o"] else None
            self.quiesce_write_sent = False
            self.quiesce_wait_ss = bool(self.o["ss_ready_o"] and not self.ss["tvalid"])

        if self.quiesce_start is not None and q:
            if not self.i["rst_n"]:
                self.quiesce_resets += 1
            elif self.t > self.quiesce_start:
                if self.quiesce_wait_ss and not self.o["ss_ready_o"]:
                    self.hit("STRM_QUIESCE_1_SS")
                    if self.ss["tvalid"] and self.ss_since > self.quiesce_start:
                        self.quiesce_word = payload(self.ss)
                if self.quiesce_write and self.send:
                    self.quiesce_write_sent = self.t
                if self.o["idle_o"] and not self.o["ss_ready_o"]:
                    if self.quiesce_write_sent:
                        self.hit("STRM_QUIESCE_1_MS")
                        if self.quiesce_write_sent - self.quiesce_start >= 8:
                            self.hit("PIPE_QUIESCE_2")
                    if any(p and p.ss["valid"] and p.read_at is None for p in self.stages[:7]):
                        self.hit("STRM_IDLE_2")
        elif not q and self.quiesce_start is not None:
            if self.quiesce_resets >= 4:
                length = "FOUR" if self.quiesce_resets == 4 else "LONG"
                self.hit(f"PIPE_ENV_QUIESCE_1_{length}")
            self.quiesce_start = None
            self.quiesce_wait_ss = False
            self.quiesce_write = None

    def _visible(self, packet):
        if not packet.visible:
            packet.visible = True
            if self.soft_restart:
                self.hit("PIPE_QUIESCE_3")
                self.soft_restart = False
        for other, tag in packet.related:
            if other.visible:
                self.hit(tag)
        for tag in packet.tags:
            self.hit(tag)
        packet.tags.clear()

    def _read(self):
        live = [(stage, p) for stage, p in enumerate(self.stages[1:7], 2)
                if p and p.ss["valid"] and p.read_at is None]
        if not any(p and p.ss["valid"] for p in self.stages[:8]):
            if self.ss["tvalid"] and not self.o["ss_ready_o"]:
                self.hit("STRM_RD_READY_1")

        if live and self.o["ss_ready_o"]:
            stage, p = live[-1]
            if self.take or p.ss["nb"]:
                self._take_read(p, stage, len(live))

        p = self.e7
        wr = self.o["wr_o"]
        wb = p and p.ss["valid"] and wr["we"] and not self.o["stall_ss_o"]
        if wb:
            self.destinations.add(wr["dst"]["idx"])
            if len(self.destinations) == 32:
                self.hit("STRM_RD_WB_1")
            if not self.pipe["step"] and (not p.wb_hold or p.wb_data == wr["data"]):
                p.wb_hold += 1
                p.wb_data = wr["data"]
            if p.wb_hold >= 2 and p.wb_data == wr["data"]:
                p.tags.add("STRM_RD_WB_2")
            if not p.ss["nb"] and p.read_stage < 7 and self.t == p.stage_since:
                p.tags.add("STRM_RD_STALL_1_BEFORE")
            if (p.read_at == self.t - 1 and p.read_stage == 7 and not p.ss["nb"]
                    and p.arrival_at_read and p.stall_at_read):
                timing = "AT" if p.read_at == p.stage_since else "AFTER"
                p.tags.add(f"STRM_RD_STALL_1_{timing}")
            if (p.ss["nb"] and not p.read_ok and p.read_at == p.stage_since < self.t
                    and self.ss["tvalid"] and self.ss_since == self.t
                    and not self.o["ss_ready_o"] and not self.pipe["step"]
                    and wr["data"] == p.taken_data):
                p.tags.add("STRM_RD_NB_2")
            if (p.ss["nb"] and p.read_ok and p.read_at == p.stage_since < self.t
                    and self.ss["tvalid"] and self.ss_since == self.t
                    and not self.o["ss_ready_o"] and not self.pipe["step"]
                    and wr["data"] == p.taken_data != self.ss["tdata"]):
                p.tags.add("STRM_RD_NB_2_HELD_SUCCESS")
            if (not p.ss["nb"] and p.read_at is not None and self.t - p.read_at >= 2
                    and p.wb_hold >= 2 and not self.pipe["step"] and p.wb_data == wr["data"]):
                p.tags.add("PIPE_ONCE_1_SS")
                if not live and self.ss["tvalid"] and not self.o["ss_ready_o"]:
                    p.tags.add("PIPE_ONCE_3_SS")

        p = self.e8
        ss0 = self.o["ss0_o"]
        if not (p and p.ss["valid"] and ss0["we"]):
            return
        if self.t == p.stage_since:
            self.hit(f"STRM_SS0_1_{'OK' if ss0['ok'] else 'MISS'}")
            self.hit(f"STRM_SS0_2_LAST{ss0['last']}")
            if self.last_reads:
                last, beat = self.last_reads[-1]
                if p.issue_number == last.issue_number + 1:
                    if self.t == beat + 1:
                        self.hit("STRM_SS0_3")
                    if (last.ss["nb"] and not p.ss["nb"]
                            and p.advance_number == last.advance_number + 1):
                        self.hit("STRM_RD_NB_3")
                if (last.advance_number + 2 == p.advance_number
                        and last.advance_number + 1 in self.read_bubbles):
                    self.hit("PIPE_EMPTY_2")
            self.last_reads.append((p, self.t))
            if len(self.last_reads) >= 3:
                a, b, c = (item[0] for item in list(self.last_reads)[-3:])
                if (a.advance_number + 2 == b.advance_number == c.advance_number - 2
                        and a.issue_number + 1 == b.issue_number == c.issue_number - 1
                        and list(self.read_bubbles) == [a.advance_number + 1, b.advance_number + 1]):
                    self.hit("PIPE_STEP_3")
            for length, name, alternating in (
                (6, "STRM_RD_ORDER_1", False), (3, "STRM_RD_ORDER_2", True),
            ):
                suffix = list(self.last_reads)[-length:]
                if len(suffix) == length and all(
                    a.advance_number + 1 == b.advance_number
                    and (not alternating or a.ss["nb"] != b.ss["nb"])
                    for (a, _), (b, _) in zip(suffix, suffix[1:])
                ):
                    self.hit(name)
        self._visible(p)

    def _take_read(self, p, stage, waiting):
        p.read_at = self.t
        p.read_stage = stage
        p.read_ok = bool(self.take)
        p.arrival_at_read = self.ss_since == self.t
        p.stall_at_read = bool(self.o["stall_ss_o"])
        p.taken_data = self.o["wr_o"]["data"] if p.ss["nb"] else self.ss["tdata"]
        if self.pipe["step"] and self.take:
            p.tags.add("PIPE_ONCE_2_SS")
        if self.take and self.quiesce_word == payload(self.ss) and self.soft_restart:
            p.tags.add("STRM_QUIESCE_1_LATE_WORD")
            self.quiesce_word = None
        if p.ss["nb"]:
            if stage == 7 and self.t == p.stage_since:
                p.tags.add(f"STRM_RD_NB_1_{'OK' if self.take else 'MISS'}")
                if not self.take:
                    if self.history is None:
                        p.tags.add("STRM_HIST_1_CLEARED")
                        if self.cleared_history:
                            p.tags.add("STRM_HIST_1_RECLEARED")
                    elif self.soft_history:
                        p.tags.add("STRM_HIST_1_SOFT")
                    else:
                        p.tags.add("STRM_HIST_1_RECEIVED")
            self.completed.append((p, f"SS_NB_{'OK' if self.take else 'MISS'}"))
        else:
            self.completed.append((p, "SS_BLK"))
            if waiting == 6:
                p.tags.add("STRM_RD_ORDER_1_FULL")
                self.full_take_at = self.t
            elif (self.full_take_at == self.t - 1 and self.pipe["step"]
                  and self.e1 and self.e1.ss["valid"]):
                p.tags.add("STRM_RD_ORDER_1_REFILL")
            if stage == 2 and self.ss_since <= p.stage_since - 1:
                earlier = self.ss_since < p.stage_since - 1
                p.tags.add("STRM_RD_BLK_1" if earlier else "STRM_RD_BLK_1_REGISTER")
            if p.arrival_at_read:
                p.tags.add(f"STRM_RD_BLK_2_E{stage}")
                if not self.pipe["step"] and not self.o["stall_ss_o"] and not self.i["quiesce_i"]:
                    p.tags.add("STRM_RD_BLK_3")

    def _write(self):
        p = self.e1
        if p and p.ms["valid"]:
            is_nb = p.ms["nb"]
            if self.send:
                kind = KINDS[p.ms["kind"]]
                mode = MODES[is_nb]
                self.hit(f"STRM_VALID_1_{kind}_{mode}")
                self.hit(f"STRM_WORD_1_{kind}")
                data = self.ms["tdata"]
                if kind in KINDS[1:] and data.bit_count() % 2:
                    self.hit(f"STRM_WORD_2_{kind}_{data >> 31}")
                if kind == "PH":
                    core_coords = ((self.i["core_id_i"] >> 16) & 0x7f) << 5 | (self.i["core_id_i"] & 0x1f)
                    if core_coords == (data >> 16) & 0xfff:
                        self.coordinates.add(core_coords)
                        if all({(coord >> bit) & 1 for coord in self.coordinates} == {0, 1}
                               for bit in range(12)):
                            self.hit("STRM_WORD_3")
                last, r28 = p.ms["last"], self.i["r28_i"]
                if self.ms["tlast"] == (r28 if last >= 2 else last):
                    self.hit(f"STRM_LAST_1_MODE{last}_R28_{r28}")
                p.sent_at = self.t
                if not is_nb:
                    if self.take:
                        self.hit("STRM_WR_BLK_1_SIMULTANEOUS")
                    if self.t == p.stage_since:
                        self.hit("STRM_WR_BLK_1")
                    if p.write_wait >= 2:
                        self.hit("STRM_WR_BLK_2")
                    if self.pipe["step"]:
                        self.hit("PIPE_ONCE_2_MS")
                    self.completed.append((p, "MS_BLK"))
                    self._visible(p)

            if is_nb:
                if self.pipe["step"]:
                    p.ms_ready_at_advance = self.ready
                    self.completed.append((p, f"MS_NB_{'OK' if self.send else 'MISS'}"))
                elif (self.t > p.stage_since and not self.previous[0]["pipe_i"]["step"]
                      and not self.ms["tvalid"] and not self.previous[1]["ms_o"]["tvalid"]
                      and self.ready != self.previous[0]["ms_ready_i"]):
                    p.tags.add("STRM_WR_NB_2")
            elif self.o["stall_ms_o"]:
                p.write_wait += 1
                if self.o["stall_ss_o"]:
                    self.hit("STRM_WR_STALL_1")
            elif p.sent_at is not None and p.sent_at < self.t and not self.ms["tvalid"]:
                if not self.pipe["step"] and not self.i["quiesce_i"]:
                    self.hit("STRM_WR_BLK_3")
                    p.write_holds += 1
                    if p.write_holds >= 2:
                        self.hit("PIPE_ONCE_1_MS")
                if not self.ready:
                    p.ready_fell = True
                elif p.ready_fell:
                    self.hit("PIPE_ONCE_3_MS")
        elif not self.ms["tvalid"]:
            self.hit("STRM_WR_IDLE_2" if p and p.issued else "STRM_WR_IDLE_1")
        elif p and not p.issued:
            p.tags.discard("PIPE_CTL_1_DRAIN")

        p = self.e3
        ms0 = self.o["ms0_o"]
        if p and p.ms["valid"] and p.ms["nb"] and ms0["we"] and self.t == p.stage_since:
            if p.ms_ready_at_advance == ms0["val"]:
                self.hit(f"STRM_WR_NB_1_{'SEND' if ms0['val'] else 'DROP'}")
            self.hit(f"STRM_MS0_1_{'OK' if ms0['val'] else 'MISS'}")
            if self.last_ms0 == (p.issue_number - 1, self.t - 1):
                self.hit("STRM_MS0_2")
            self.last_ms0 = (p.issue_number, self.t)
            self._visible(p)

    def _pipeline(self, pi, po):
        issue = self.pipe["iss"]
        step = self.pipe["step"]
        stall_ss = self.o["stall_ss_o"]
        stall_ms = self.o["stall_ms_o"]
        full_pipeline = all(p and p.issued for p in self.stages)
        stalled = stall_ss or stall_ms
        operands = tuple(self.i[name] for name in ("st_i", "cm_i", "r28_i"))
        if self.operand_change:
            length, old = self.operand_change
            if operands != old:
                self.hit(f"PIPE_ENV_OPND_1_{length}")
            self.operand_change = None
        if stall_ss != stall_ms:
            self.hit(f"PIPE_STALL_1_{'SS' if stall_ss else 'MS'}")
        if step and not stalled and pi["rst_n"]:
            if po["stall_ss_o"]:
                self.hit("PIPE_STALL_2_SS")
            if po["stall_ms_o"]:
                self.hit("PIPE_STALL_2_MS")
            if self.stall_run >= 2:
                self.hit("PIPE_ENV_STEP_2")
            elif not (po["stall_ss_o"] or po["stall_ms_o"] or pi["pipe_i"]["step"] or pi["quiesce_i"]):
                self.hit("PIPE_ENV_STEP_1")
        self.stall_run = self.stall_run + 1 if stalled and not step else 0

        if self.o["idle_o"] and not po["idle_o"] and not self.i["quiesce_i"]:
            if pi["pipe_i"]["step"] and not pi["pipe_i"]["iss"] and not issue:
                self.hit("STRM_IDLE_1")
            for p, kind in self.last_completed:
                name = f"PIPE_IDLE_1_{kind}"
                if p.visible:
                    self.hit(name)
                else:
                    p.tags.add(name)
        self.last_completed, self.completed = self.completed, []

        self.ms_high = self.ms_high + 1 if self.ready else 0
        self.ms_low = self.ms_low + 1 if not self.ready else 0
        self.ms_traffic |= bool(self.send)
        if self.ms_high >= 8 and self.send:
            self.hit("STRM_ENV_READY_1_HIGH")
        if self.ms_low >= 8 and stall_ms:
            self.hit("STRM_ENV_READY_1_LOW")
        if pi["ms_ready_i"] != self.ready:
            self.ready_edges.add((self.t, self.ready))
            self.ready_edges = {(t, r) for t, r in self.ready_edges if self.t - t < 24}
            if (sum(r for _, r in self.ready_edges) >= 2
                    and sum(not r for _, r in self.ready_edges) >= 2 and self.ms_traffic):
                self.hit("STRM_ENV_READY_1_MIXED")

        if not issue and not step:
            self.hold_count += 1
            self.advance_count = 0
            if self.i["ss_ctl_i"]["valid"] or self.i["ms_ctl_i"]["valid"]:
                if not any(p and p.issued for p in self.stages) and quiet(self.o):
                    previous_active = self.d_hold > 0
                    self.d_hold += 1
                    if previous_active and (self.i["ss_ctl_i"] != pi["ss_ctl_i"]
                                            or self.i["ms_ctl_i"] != pi["ms_ctl_i"]):
                        self.hit("PIPE_CTL_1_HELD")
                    if self.d_hold >= 8:
                        self.hit("PIPE_NO_SPEC_1")
                if stalled:
                    self.held_decode = (self.i["ss_ctl_i"], self.i["ms_ctl_i"])
        if not step:
            return

        if full_pipeline and self.hold_count:
            # E7 and E8 have observable payload alongside occupancy inferred
            # from issue and step for the other stages.
            if self.o["wr_o"]["we"] and self.o["ss0_o"]["we"]:
                length = "ONE" if self.hold_count == 1 else "MANY"
                self.hit(f"PIPE_STEP_1_{length}")
        self.advance_count += 1
        if self.advance_count >= 2 and (self.o["wr_o"]["we"] or self.o["ms0_o"]["we"] or self.send):
            self.hit("PIPE_STEP_2")

        new = ObservedPacket(
            self.i["ss_ctl_i"] if issue else {"valid": 0},
            self.i["ms_ctl_i"] if issue else {"valid": 0},
            self.t + 1, self.issue_number, self.advance_number, self.pipe["seq"], bool(issue),
        )
        if issue:
            self._issued(new)
        elif any(p and p.issued for p in self.stages):
            if self.i["ss_ctl_i"]["valid"] or self.i["ms_ctl_i"]["valid"]:
                new.tags.add("PIPE_CTL_1_DRAIN")
        if self.e7 and not self.e7.issued and not self.o["wr_o"]["we"]:
            self.read_bubbles.append(self.e7.advance_number)
            for tag in self.e7.tags:
                self.hit(tag)
        if not issue:
            self.bubbles += 1
            self.draining |= any(p and p.issued for p in self.stages)
            if self.bubbles >= 12 and quiet(self.o):
                self.hit("PIPE_EMPTY_1")
                if self.draining:
                    self.hit("PIPE_IDLE_2")
        else:
            self.bubbles = 0
            self.draining = False

        if (self.e1 and self.e1.ms["valid"] and self.e1.sent_at is not None
                and self.e1.write_wait and self.hold_count):
            length = "ONE" if self.hold_count == 1 else "MANY"
            self.operand_change = (length, operands)
            if self.hold_count >= 2:
                self.hit("PIPE_OPND_HOLD_1")

        self.stages = [new] + self.stages[:10]
        for p in self.stages:
            if p:
                p.stage_since = self.t + 1
        self.held_decode = None
        self.hold_count = self.d_hold = 0
        self.advance_number += 1

    def _issued(self, new):
        self.issue_number += 1
        if new.ss["valid"]:
            self.controls.add(("SS", new.ss["nb"]))
        if new.ms["valid"]:
            self.controls.add(("MS", new.ms["kind"], new.ms["nb"]))
        if len(self.controls) == 8:
            self.hit("PIPE_ENV_CTL_1")
        if self.held_decode == (new.ss, new.ms):
            new.tags.add("PIPE_ISS_2")
        if self.last_issued is not None:
            old = self.last_issued
            gap = new.advance_number - old.advance_number
            pair_tags = []
            if old.seq == 15 and new.seq == 0:
                pair_tags.append("PIPE_SEQ_1")
            if gap > 1 and new.seq == (old.seq + 1) & 0xf:
                pair_tags.append("PIPE_SEQ_2")
            for tag in pair_tags:
                old.related.append((new, tag))
                new.related.append((old, tag))
        elif self.soft_restart and new.seq == 0:
            new.tags.add("PIPE_SEQ_3")
        self.last_issued = new


def sample(cycles, hit):
    """Infer stage occupancy from issue/step and confirm events at the output pins."""
    observer = Sampler(hit)
    for cycle in cycles:
        observer.observe(cycle)
