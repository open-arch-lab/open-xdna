"""Stimulus and coverage of dma_chan_ctrl. The reference model judges every cycle.

One cycle is a dictionary with the values of all inputs. ports.idle(name=value, ...) gives
all other inputs 0, ports.noise(rng, name=value, ...) gives them random values. ports.names
has the values of the enumerators. A trace is a list of cycles or a generator, which gets the
actual outputs of each cycle from its yield. ports.now() gives the outputs after the last
clock edge, for inputs that depend on them in the same cycle.
"""

from collections import deque
from dataclasses import dataclass, field
import random


# What has to happen, named after the test points of the spec, with a suffix of your own where
# one of them stands for several situations: {"NAME_1_HELD": "what the ports show"}
POINTS = {
    "CHCT_ENV_STATIC_1_S2MM": "S2MM BD completes",
    "CHCT_ENV_STATIC_1_MM2S": "MM2S BD completes",
    "CHCT_ENV_BD_1_IMMEDIATE": "First request receives its return next cycle",
    "CHCT_ENV_BD_1_WAIT": "At least two denied cycles before grant and return",
    "CHCT_ENV_SEG_1_ONE": "One accepted segment from first through last",
    "CHCT_ENV_SEG_1_TWO": "Two accepted segments from first through last",
    "CHCT_ENV_SEG_1_MANY": "At least three accepted segments from first through last",
    "CHCT_ENV_SEG_2": "Held segment accepted after at least eight stalled cycles",
    "CHCT_ENV_DONE_1_VARIED": "Different accept-to-completion delays in one trace",
    "CHCT_ENV_DONE_1_OVERLAP": "Segment accepted while an older segment completes",
    "CHCT_ENV_STRM_1_EARLY": "Stream completes before release acknowledgment",
    "CHCT_ENV_STRM_1_LATE": "Stream completes after release acknowledgment",
    "CHCT_ENV_LOCK_1_IMMEDIATE": "Lock acknowledges on the second request cycle",
    "CHCT_ENV_LOCK_1_WAIT": "Acquire request held for at least eight cycles before acknowledgment",
    "CHCT_ENV_TOK_1_IMMEDIATE": "Token consumed on the first pending cycle",
    "CHCT_ENV_TOK_1_WAIT": "Token consumed after at least eight cycles of backpressure",
    "CHCT_ENV_RST_1_IDLE": "Datapath idle at request, and flush finishes immediately after its drain check",
    "CHCT_ENV_RST_1_WAIT": "Flush stays asserted for at least eight cycles waiting for datapath",
    "CHCT_TAKE_1_FRONT": "Only front state prevents a task pop",
    "CHCT_TAKE_1_EMPTY": "Only the empty queue prevents a task pop",
    "CHCT_TAKE_1_TOKEN": "Only token wait prevents a task pop",
    "CHCT_TAKE_1_RESET": "Only the ongoing soft reset prevents a task pop",
    "CHCT_MODE_1_COMP": "Compression bit alone causes STOP",
    "CHCT_MODE_1_OOO": "Out-of-order bit alone causes STOP",
    "CHCT_MODE_1_FOT0": "FOT bit zero alone causes STOP",
    "CHCT_MODE_1_FOT1": "FOT bit one alone causes STOP",
    "CHCT_BDREQ_1": "Pop and grant on the same cycle, followed by a BD return",
    "CHCT_BDREQ_2": "A successor has no BD request while both records remain live",
    "CHCT_FRONT_1_RESET": "Reset takes priority and front becomes IDLE",
    "CHCT_FRONT_1_MODE": "Invalid task goes from IDLE to STOP",
    "CHCT_FRONT_1_IMMEDIATE": "IDLE grant proceeds to CALC",
    "CHCT_FRONT_1_WAIT": "IDLE pop without grant presents its BD in LOAD",
    "CHCT_FRONT_1_LOAD": "LOAD grant proceeds to CALC",
    "CHCT_FRONT_1_BAD": "Bad CALC return proceeds to STOP",
    "CHCT_FRONT_1_ACQ": "CALC with acquire proceeds to ACQ",
    "CHCT_FRONT_1_RUN": "CALC without acquire proceeds to RUN",
    "CHCT_FRONT_1_ACK": "Acquire acknowledgment proceeds to RUN",
    "CHCT_FRONT_1_NEXT": "Last segment with successor proceeds to LOAD",
    "CHCT_FRONT_1_LAST": "Last segment without successor permits the next task",
    "CHCT_NEXT_1_ONE": "A terminating task consists of one BD",
    "CHCT_NEXT_1_TWO": "A terminating chain consists of two linked BDs",
    "CHCT_NEXT_1_RING": "A chain revisits a BD before any repeat",
    "CHCT_NEXT_2_ZERO": "Zero repeats execute once",
    "CHCT_NEXT_2_ONE": "One repeat executes twice",
    "CHCT_NEXT_2_MAX": "Maximum repeat count executes 256 iterations",
    "CHCT_NEXT_3": "Chain is followed before repeating from the start BD",
    "CHCT_LOAD_1_VALID": "Valid return drives load",
    "CHCT_LOAD_1_BAD": "Invalid return suppresses load and stops",
    "CHCT_RUN_1_IDLE": "RUN low in observable IDLE",
    "CHCT_RUN_1_LOAD": "RUN low while an outstanding BD request is denied",
    "CHCT_RUN_1_CALC": "RUN low while a BD is being loaded",
    "CHCT_RUN_1_ACQ": "RUN low on a waiting acquire request",
    "CHCT_RUN_1_RUN": "RUN high when the address generator transfers a segment",
    "CHCT_RUN_1_STOP": "RUN low after an error",
    "CHCT_TW_1": "Queued task is popped on the cycle after token handshake",
    "CHCT_ALLOC_1_FULL": "Two loaded BDs overlap with both records occupied",
    "CHCT_ALLOC_1_REUSE": "A full record ring accepts a grant on the first cycle after freeing",
    "CHCT_FILL_1_MIDDLE": "A completed middle BD produces a BD event without a task event",
    "CHCT_FILL_1_FINAL": "A completed final BD produces both completion events",
    "CHCT_PEND_1_SAME": "Same-record acceptance and completion followed by BD completion",
    "CHCT_PEND_1_DIFFERENT": "Different-record acceptance and completion followed by both BD completions",
    "CHCT_STRM_1": "A BD finishes its stream while the next BD accepts a segment, before the older BD event",
    "CHCT_REL_1_ZERO": "A zero-release BD completes without a release request",
    "CHCT_REL_1_POSITIVE": "Positive release acknowledges before the BD completion",
    "CHCT_REL_1_NEGATIVE": "Negative release acknowledges before the BD completion",
    "CHCT_REL_3": "After both releases and the lock gap, four quiet cycles while the oldest MM2S BD still waits for its last word",
    "CHCT_REL_2": "Adjacent BDs both complete without lock release",
    "CHCT_ACQ_1_RELEASE": "A younger acquire waits for older nonzero release",
    "CHCT_ACQ_1_SKIP": "A younger acquire waits for an older BD that skips release",
    "CHCT_ACQ_2": "A younger acquire follows an intervening lock-free BD",
    "CHCT_LKREQ_1": "Release acknowledgment, one quiet cycle, then acquire request",
    "CHCT_LKACK_1": "Lock acknowledgment followed by withdrawal for one cycle",
    "CHCT_LKACK_2": "Late acknowledgment after flush sees no active request and no RUN",
    "CHCT_DONE_1": "Two overlapping records complete in allocation order",
    "CHCT_DONE_2_STREAM_FIRST": "Last word precedes release acknowledgment and BD completes after both",
    "CHCT_DONE_2_RELEASE_FIRST": "Release acknowledgment precedes last word and BD completes after both",
    "CHCT_TOKSET_1_TOKEN": "Task event has a preceding token set",
    "CHCT_TOKSET_1_NO_TOKEN": "Task event has no preceding token set when task omitted token",
    "CHCT_EVT_1": "Start, BD and task events all asserted on one cycle",
    "CHCT_STOP_1_EMPTY": "STOP immediately closes with no older live BD",
    "CHCT_STOP_1_DRAIN": "STOP closes after one older live BD completes",
    "CHCT_FLUSH_1_REQUEST": "Flush asserts on reset request",
    "CHCT_FLUSH_1_HELD": "Flush remains asserted on the following cycle",
    "CHCT_RST_1_IDLE": "Soft reset resets an idle front",
    "CHCT_RST_1_LOAD": "Soft reset resets the LOAD state",
    "CHCT_RST_1_CALC": "Soft reset resets the CALC state",
    "CHCT_RST_1_ACQ": "Soft reset resets the ACQ state",
    "CHCT_RST_1_RUN": "Soft reset interrupts a running BD",
    "CHCT_RST_1_STOP": "Soft reset exits STOP",
    "CHCT_RST_2_GRANT": "Soft reset and grant coincide and the return is ignored",
    "CHCT_RST_2_ACK": "Soft reset and a live lock acknowledgment coincide",
    "CHCT_RST_2_DONE": "Soft reset and BD completion coincide and the event survives",
    "CHCT_ERR_3_MODE": "Soft reset and a pop with unsupported mode coincide, with bd_inv unchanged on the next cycle",
    "CHCT_ERR_3_BD": "Soft reset and a bad BD return coincide, with bd_inv unchanged on the next cycle",
    "CHCT_RST_END_1_LOCK": "Lock pending is the last drain condition",
    "CHCT_RST_END_1_DATAPATH": "Datapath idle is the last drain condition",
    "CHCT_RST_END_1_TOKEN": "Token pending is the last drain condition",
    "CHCT_RST_END_2": "A second request while flushing extends the flush",
    "CHCT_ERR_1_MODE": "Unsupported mode sets sticky error",
    "CHCT_ERR_1_BD": "Bad descriptor sets sticky error",
    "CHCT_ERR_2": "Error clears when reset completes",
    "CHCT_ST_1_STATUS0": "Idle status",
    "CHCT_ST_1_STATUS1": "Non-data busy status",
    "CHCT_ST_1_STATUS2": "Data movement status",
    "CHCT_ST_1_STATUS3": "Error stop status",
    "CHCT_ST_1_ACQ": "Acquire wait bit",
    "CHCT_ST_1_REL": "Release wait bit",
    "CHCT_ST_1_TOKEN": "Pending token and waiting task status",
    "CHCT_ST_1_INVALID": "Sticky invalid status",
    "CHCT_ST_1_BUSY": "Busy and idle observed",
    "CHCT_ST_1_CUR_BD": "Nonzero BD number updates after a grant",
    "CHCT_LOCK_ORDER_1": "An observed chain respects release-before-acquire order",
    "CHCT_SAFE_REL_1": "Releases follow storage completion at different segment latencies",
    "CHCT_NO_EARLY_1": "Unsatisfiable acquire accepts no segments during a long wait and is withdrawn by reset",
    "CHCT_ONCE_1": "A chain loads once per BD and each requested lock is acknowledged once",
    "CHCT_TOK_ORDER_1_S2MM": "S2MM token follows final data and release",
    "CHCT_TOK_ORDER_1_MM2S": "MM2S token follows final stream and release",
    "CHCT_PEND_1_LAST_SAME": "Last accept coincides with older completion of the same record",
    "CHCT_RST_2_TOKEN": "Flush coincides with token generation and waits for it",
    "CHCT_RST_2_HELD": "Flush cancels a segment held by backpressure",
    "CHCT_ALLOC_1_LAP": "Both record indices reused in one task",
    "CHCT_ENV_SEG_2_RESUME": "A segment is accepted after exactly one stalled cycle",
}

# Test points that make no sense for this module: {"NAME_2": "reason"}
EXCLUDED = {}


def signed_lock(value):
    return (value + 64) % 128 - 64


class AddressSource:
    """AGEN_LOAD, AGEN_CLR and AGEN_STEP at the channel's segment port."""

    def __init__(self):
        self.bd = None
        self.rec = 0
        self.sent = 0

    def offer(self, run, noise):
        if not run or self.bd is None:
            return noise | {"valid": 0}
        # AGEN_ADDR. Walk the current dimension from the next unsent word.
        bd = self.bd
        inner, middle, outer = self.sent, 0, 0
        if bd["w0"]:
            inner = self.sent % bd["w0"]
            middle = self.sent // bd["w0"]
            if bd["w1"]:
                outer = middle // bd["w1"]
                middle %= bd["w1"]
        address = (bd["addr"] + inner * (1 + bd["s0"]) + middle * (1 + bd["s1"])
                   + outer * (1 + bd["s2"])) % 16384
        row, lane = divmod(address, 4)
        # AGEN_LEN. Grow the segment only within this row and inner loop.
        length = 1
        while (not bd["s0"] and lane + length < 4 and self.sent + length < bd["len"]
               and (not bd["w0"] or inner + length < bd["w0"])):
            length += 1
        return dict(valid=1, row=row, lane=lane, len=length, rec=self.rec,
                    first=int(self.sent == 0), last=int(self.sent + length == bd["len"]))

    def advance(self, i, o):
        if not i["rst_n"] or o["flush_o"]:
            self.bd = None
        elif o["load_o"]:
            self.bd, self.rec, self.sent = i["bd_i"], o["load_rec_o"], 0
        elif i["seg_i"]["valid"] and i["seg_ready_i"]:
            self.sent += i["seg_i"]["len"]
            if i["seg_i"]["last"]:
                self.bd = None


@dataclass(eq=False)
class Row:
    segment: dict
    words: int = 0
    requested: bool = False
    returned: bool = False


class Datapath:
    """Six row slots, ordered memory responses and a one-word MM2S output register."""

    def __init__(self):
        self.rows = deque()
        self.memory = deque()
        self.packet = {}
        self.header_sent = False
        self.open_packet = False
        self.word = None
        self.flushed = False

    def signals(self, cycle, mm2s, stream_ready):
        response = self.memory[0][1] if self.memory and self.memory[0][0] == cycle else None
        completed = response is not None and (not mm2s or response in self.rows)
        last_word = self.word[0] if mm2s and stream_ready and self.word else None
        return dict(seg_ready_i=int(len(self.rows) < 6), seg_done_i=int(completed),
                    seg_rec_i=response.segment["rec"] if completed else None,
                    strm_done_i=int(last_word is not None), strm_rec_i=last_word,
                    dp_idle_i=int(not (self.rows or self.memory or self.word or self.open_packet)))

    def advance(self, i, o, cycle, stream_ready, memory_ready, latency):
        mm2s = i["mm2s_i"]
        if not i["rst_n"]:
            self.__init__()
            return
        request = None
        if self.rows:
            if mm2s:  # M2DP_REQ
                request = next((row for row in self.rows if not row.requested), None)
            elif self.rows[0].words == self.rows[0].segment["len"]:  # S2DP_REQ
                request = self.rows[0]

        if mm2s:
            self.send_word(o, stream_ready)
        elif stream_ready and not self.flushed:
            # S2DP_FILL and S2DP_READY
            slot = next((row for row in self.rows if row.words < row.segment["len"]), None)
            if slot is not None:
                slot.words += 1
        self.flushed = bool(o["flush_o"])

        if self.memory and self.memory[0][0] == cycle:
            _, slot = self.memory.popleft()
            slot.returned = True
        if request is not None and memory_ready:
            due = cycle + latency
            if self.memory:
                due = max(due, self.memory[-1][0] + 1)
            self.memory.append((due, request))
            if mm2s:
                request.requested = True
            else:
                self.rows.popleft()
        if o["load_o"] and mm2s:
            bd = i["bd_i"]
            self.packet[o["load_rec_o"]] = (bd["pkt"], bd["no_tlast"])
        if i["seg_i"]["valid"] and i["seg_ready_i"]:
            self.rows.append(Row(i["seg_i"]))
        if o["flush_o"]:
            # S2DP_FLUSH preserves accepted writes. M2DP_FLUSH discards read
            # responses for detached rows and holds the registered output word.
            self.rows.clear()
            self.header_sent = False

    def send_word(self, o, ready):
        # M2DP_OUT, M2DP_OPEN and M2DP_DONE. Word = (done record, header, TLAST).
        occupied = self.word is not None
        if occupied:
            if not ready:
                return
            _, header, tlast = self.word
            if header:
                self.open_packet = True
            if tlast:
                self.open_packet = False
        self.word = None
        if not o["flush_o"] and self.rows and self.rows[0].returned:
            row = self.rows[0]
            seg = row.segment
            header, suppress_last = self.packet[seg["rec"]]
            if seg["first"] and header and not self.header_sent:
                self.header_sent = True
                self.word = (None, True, False)
                return
            row.words += 1
            final_word = row.words == seg["len"]
            last = final_word and seg["last"]
            self.word = (seg["rec"] if last else None, False, last and not suppress_last)
            if final_word:
                self.rows.popleft()
                self.header_sent = False
        elif not occupied and self.open_packet and (o["flush_o"] or o["close_o"]):
            self.word = (None, False, True)


class LockPort:
    """One requester with contention and independent updates to the lock values."""

    def __init__(self):
        self.values = [0] * 16
        self.pending = False
        self.ack = False
        self.executed = False
        self.waited = 0

    def advance(self, request, rst_n, wins, update):
        if not rst_n:
            self.__init__()
            return
        self.ack = False
        self.pending = bool(request["req"])
        if not self.pending:
            self.executed = False
            self.waited = 0
            return
        if self.executed:
            return

        # LOCK_OP_RESULT, LOCK_ONCE and LOCK_GNT. Competing activity can
        # change the value for the next cycle, or win arbitration this cycle.
        index = request["id"]
        value = signed_lock(request["val"])
        level = self.values[index]
        release = request["op"] == 0
        eligible = release or (level >= -value if value < 0 else level == value)
        if eligible and (wins or (release and self.waited >= 6)):
            self.ack = self.executed = True
            if release or value < 0:
                self.values[index] = (level + value) % 64
        elif update and not release:
            self.values[index] = max(-value, value) % 64
        self.waited += 1


@dataclass
class Rates:
    arrival: float = 1.0
    bd: float = 1.0
    memory: float = 1.0
    stream: float = 1.0
    lock: float = 1.0
    lock_update: float = 1.0
    token: float = 1.0
    memory_delay: int = 1
    mode_error: float = 0.0


class Peers:
    """Drive the channel from queue, BD store, address, memory, lock and token peers."""

    def __init__(self, ports, rng, mm2s=0):
        self.ports, self.rng, self.mm2s = ports, rng, mm2s
        self.capacity = ports.params["DMA_INFLIGHT"]
        self.agen, self.dp, self.lock = AddressSource(), Datapath(), LockPort()
        self.rates = Rates()
        self.table = {}
        self.queue = deque()
        self.response = None
        self.token_pending = False
        self.task = None
        self.token_wait = False
        self.flushing = False
        self.in_flight = 0
        self.bd_wait = 0
        self.cycle = 0
        self.started = False
        self.previous_soft = False
        self.last = None

    def bd(self, **fields):
        return self.ports.zero(self.ports.inputs["bd_i"]) | {"len": 1} | fields

    def random_bd(self):
        bd = self.ports.random(self.ports.inputs["bd_i"], self.rng)
        bd.update(bad=int(self.rng.random() < 0.035), chain=int(self.rng.random() < 0.38),
                  acq=int(self.rng.random() < 0.40))
        if self.rng.random() < 0.985:
            bd["len"] = self.rng.choice((1, 1, 2, 2, 3, 4, 6, 9, 18))
        if not bd["len"]:
            bd["bad"] = 1
        for name, probability in (("s0", 0.66), ("w0", 0.6), ("w1", 0.55), ("rel_val", 0.45)):
            if self.rng.random() < probability:
                bd[name] = 0
        return bd

    def enqueue(self, bd=0, rep=0, token=0):
        self.queue.append(dict(bd=bd, rep=rep, token=token))

    def offer_task(self):
        if len(self.queue) < 4 and self.rng.random() < self.rates.arrival:
            repetitions = self.rng.choices((0, 1, 2, self.rng.randrange(256)), (70, 17, 10, 3))[0]
            self.enqueue(self.rng.randrange(16), repetitions, self.rng.randrange(2))

    def control(self, noise):
        ctl = dict(cid=noise["cid"], comp=0, ooo=0, fot=0)
        if self.rng.random() < self.rates.mode_error:
            ctl.update(comp=noise["comp"])
            if not self.mm2s:
                ctl.update(ooo=noise["ooo"], fot=noise["fot"])
        return ctl

    def bd_request(self, now, i):
        if self.task is not None:
            # In an active task a LOAD request is independent of new inputs.
            # Read it from the pins after the clock edge, before the next drive.
            return now["bd_id_o"] if now["bd_req_o"] else None
        ctl = i["ctl_i"]
        if (now["st_o"]["status"] != 3 and not self.flushing and not self.token_wait
                and i["tq_valid_i"] and not (ctl["comp"] or ctl["ooo"] or ctl["fot"])
                and self.in_flight - now["evt_bd_o"] < self.capacity):
            # CHCT_BDREQ permits a request from the newly driven queue head
            # in the same cycle. There is no input-to-clock round trip.
            return i["tq_task_i"]["bd"]
        return None

    def beat(self, *, rst_n=1, soft=0, ctl=None, send_tasks=False, clear_queue=False):
        rng, rates = self.rng, self.rates
        now = self.ports.now() if self.started else None
        stream_ready = rng.random() < rates.stream
        memory_ready = rng.random() < rates.memory
        token_done = self.token_pending and rng.random() < rates.token
        if clear_queue:
            self.queue.clear()
        if send_tasks:
            self.offer_task()
        i = self.ports.noise(rng, rst_n=rst_n, mm2s_i=self.mm2s, rst_req_i=soft,
                             tq_valid_i=int(bool(self.queue)), bd_gnt_i=0,
                             bd_valid_i=int(self.response is not None), lk_gnt_i=int(self.lock.ack),
                             lk_pend_i=int(self.lock.pending), tok_pend_i=int(self.token_pending),
                             tok_done_i=int(token_done))
        i["ctl_i"] = self.control(i["ctl_i"])
        if ctl is not None:
            i["ctl_i"].update(ctl)
        if self.queue:
            i["tq_task_i"] = self.queue[0].copy()
        if self.response is not None:
            i["bd_i"] = self.response.copy()
        i["seg_i"] = self.agen.offer(now and now["run_o"], i["seg_i"])
        for name, value in self.dp.signals(self.cycle, self.mm2s, stream_ready).items():
            if value is not None:
                i[name] = value

        requested = self.bd_request(now, i) if rst_n and now else None
        if requested is not None and (self.bd_wait >= 4 or rng.random() < rates.bd):
            i["bd_gnt_i"] = 1
        self.bd_wait = self.bd_wait + 1 if requested is not None and not i["bd_gnt_i"] else 0

        o = yield i
        self.last = (i, o)
        self.previous_soft = bool(soft)
        if self.started:
            self.agen.advance(i, o)
            latency = rng.randint(1, rates.memory_delay)
            self.dp.advance(i, o, self.cycle, stream_ready, memory_ready, latency)
            self.lock.advance(o["lk_req_o"], rst_n, rng.random() < rates.lock,
                              rng.random() < rates.lock_update)
        if not rst_n:
            self.queue.clear()
            self.response, self.task = None, None
            self.flushing = self.token_pending = self.token_wait = False
            self.in_flight = self.bd_wait = 0
        else:
            self.advance_channel_peers(i, o)
        self.cycle += 1
        self.started = True
        return o

    def advance_channel_peers(self, i, o):
        self.in_flight += i["bd_gnt_i"]
        if not self.flushing:
            self.in_flight -= o["evt_bd_o"]
        if o["tq_pop_o"]:
            task = self.queue.popleft()
            ctl = i["ctl_i"]
            if not (ctl.get("comp") or ctl.get("ooo") or ctl.get("fot")):
                self.task = task
        if i["bd_valid_i"] and i["bd_i"]["bad"]:
            self.task = None
            self.in_flight -= 1
        segment = i["seg_i"]
        if segment["valid"] and segment["last"] and i["seg_ready_i"] and self.task:
            bd = self.task["descriptor"]
            if not bd["chain"]:
                if self.task["rep"]:
                    self.task["rep"] -= 1
                else:
                    self.token_wait = bool(self.task["token"])
                    self.task = None
        if o["load_o"] and self.task is not None:
            self.task["descriptor"] = i["bd_i"]
        if i["tok_done_i"]:
            self.token_wait = False
        self.token_pending = bool(o["tok_set_o"] or (self.token_pending and not i["tok_done_i"]))
        self.response = None
        if i["bd_gnt_i"]:
            index = o["bd_id_o"]
            if index not in self.table:
                self.table[index] = self.random_bd()
            self.response = self.table[index]
        if i["rst_req_i"]:
            self.task = None
            self.token_wait = False
            self.in_flight = 0
        self.flushing = bool(i["rst_req_i"] or (
            self.flushing and not (i["dp_idle_i"] and not i["lk_pend_i"] and not i["tok_pend_i"])
        ))

    def beats(self, count, **kwargs):
        for _ in range(count):
            yield from self.beat(**kwargs)


def random_trace(ports, rng):
    """Independently vary the load and service pressures while all peers run."""
    peers = Peers(ports, rng, rng.randrange(2))
    yield from peers.beat(rst_n=0)
    change_at = {}
    for cycle in range(14000):
        for name, values in (
            ("arrival", (0.012, 0.18, 0.95)),
            ("bd", (0.28, 0.7, 1.0)),
            ("memory", (0.08, 0.5, 1.0)),
            ("stream", (0.025, 0.45, 1.0)),
            ("lock", (0.06, 0.65, 1.0)),
            ("lock_update", (0.045, 0.4, 1.0)),
            ("token", (0.045, 0.35, 1.0)),
            ("memory_delay", (1, 3, 8)),
            ("mode_error", (0, 0, 0.16)),
        ):
            if cycle == change_at.get(name, 0):
                setattr(peers.rates, name, rng.choice(values))
                change_at[name] = cycle + rng.randint(27, 145)

        hard = rng.random() < 0.003
        soft = not hard and not peers.previous_soft and rng.random() < 0.013
        yield from peers.beat(rst_n=int(not hard), soft=int(soft), send_tasks=True,
                              clear_queue=bool(soft and rng.randrange(3) == 0))
        if hard:
            peers.mm2s ^= 1
            peers.table.clear()
    yield from peers.beat(rst_n=0)


@dataclass(eq=False)
class ObservedBD:
    number: int
    task: dict
    granted: int
    rec: int | None = None
    bd: dict | None = None
    loaded: int = -1
    received: int = 0
    last_seen: bool = False
    final: bool = False
    stream_done: int = -1
    release_ack: int = -1
    acquire_ack: int = -1
    waiting_on: tuple = ()
    last_done: int = -1
    old_completions: tuple = ()
    acquire_acks: int = 0
    release_acks: int = 0
    pending: deque = field(default_factory=deque)
    delays: set = field(default_factory=set)
    requests: set = field(default_factory=set)


class Observations:
    """Correlate pin transactions using allocation order and observed record tags."""

    def __init__(self, hit):
        self.hit = hit
        self.front = "IDLE"
        self.live = []
        self.task = None
        self.current = None
        self.last_done = None
        self.stopped_with_work = False
        self.token_wait = False
        self.flushing = False
        self.flush_idle_at_request = False
        self.flush_dp_wait = 0
        self.drain_history = set()
        self.repeated_reset = self.reset_token = self.token_during_flush = False
        self.freed_full_at = -2
        self.bd_first_request = None
        self.lock_wait = 0
        self.token_stall = 0
        self.seg_stall = 0
        self.delays = set()
        self.release_delays = set()
        self.released_wait = 0
        self.busy_seen = set()
        self.previous = None

    def by_rec(self, rec):
        return next((bd for bd in self.live if bd.rec == rec), None)

    def observe_released_wait(self, i, o, t):
        # Nonzero releases give an observable witness for each record.
        # Exclude the mandatory quiet cycle immediately after a lock acknowledgment.
        if (i["mm2s_i"] and not o["flush_o"] and len(self.live) == 2
                and all(bd.release_acks == 1 and bd.release_ack < t - 1 for bd in self.live)
                and self.live[0].stream_done < 0
                and not (i["strm_done_i"] and i["strm_rec_i"] == self.live[0].rec)
                and not o["lk_req_o"]["req"]):
            self.released_wait += 1
            if self.released_wait == 4:
                self.hit("CHCT_REL_3")
        else:
            self.released_wait = 0

    def handshakes(self, i, o, n, t):
        hit = self.hit
        segment = i["seg_i"]
        accept = segment["valid"] and i["seg_ready_i"]
        incoming = self.by_rec(segment["rec"]) if accept else None
        completing = self.by_rec(i["seg_rec_i"]) if i["seg_done_i"] else None
        streaming = self.by_rec(i["strm_rec_i"]) if i["strm_done_i"] else None
        if completing and completing.pending:
            delay = t - completing.pending.popleft()
            completing.delays.add(delay)
            self.delays.add(delay)
            completing.last_done = t
            if len(self.delays) > 1:
                hit("CHCT_ENV_DONE_1_VARIED")
        if streaming:
            streaming.stream_done = t
            if incoming and incoming.loaded > streaming.loaded and streaming.task is incoming.task:
                streaming.requests.add("stream_and_next")

        if segment["valid"] and not i["seg_ready_i"]:
            self.seg_stall += 1
        if incoming:
            if self.seg_stall == 1:
                hit("CHCT_ENV_SEG_2_RESUME")
            if self.seg_stall >= 8:
                hit("CHCT_ENV_SEG_2")
            self.seg_stall = 0
            incoming.pending.append(t)
            incoming.received += 1
            if segment["last"]:
                incoming.last_seen = True
                count = ("ONE", "TWO")[incoming.received - 1] if incoming.received <= 2 else "MANY"
                hit(f"CHCT_ENV_SEG_1_{count}")
            if completing:
                hit("CHCT_ENV_DONE_1_OVERLAP")
                if incoming is completing:
                    incoming.requests.add("same")
                    if segment["last"]:
                        incoming.requests.add("same_last")
                else:
                    incoming.old_completions += (completing,)

        req = o["lk_req_o"]
        if req["req"]:
            record = self.by_rec(req["tag"])
            if (req["op"] == 0 and record and self.lock_wait == 0
                    and all(r.last_seen and not r.pending and r.last_done < t
                            for r in self.live[:self.live.index(record) + 1])):
                record.requests.add("safe_release")
            if (record and req["op"] == 1 and signed_lock(req["val"]) == -64
                    and self.lock_wait >= 8 and not o["run_o"] and not record.received
                    and i["rst_req_i"] and n and not n["lk_req_o"]["req"] and not n["run_o"]):
                hit("CHCT_NO_EARLY_1")
            if i["lk_gnt_i"] and record:
                if self.lock_wait == 1:
                    hit("CHCT_ENV_LOCK_1_IMMEDIATE")
                if n and not n["lk_req_o"]["req"]:
                    hit("CHCT_LKACK_1")
                if req["op"] == 0:
                    record.release_acks += 1
                    record.release_ack = t
                    if "safe_release" in record.requests:
                        self.release_delays.update(record.delays)
                        if len(self.release_delays) > 1:
                            hit("CHCT_SAFE_REL_1")
                else:
                    record.acquire_acks += 1
                    record.acquire_ack = t
                    if n and n["run_o"]:
                        hit("CHCT_FRONT_1_ACK")
                        if self.lock_wait >= 8:
                            hit("CHCT_ENV_LOCK_1_WAIT")
            if req["op"] == 1 and self.lock_wait == 0 and record:
                self.acquire_order(record, t)
            if record:
                record.requests.add("acq" if req["op"] else "rel")
            self.lock_wait += 1
        else:
            self.lock_wait = 0
            if (self.flushing and i["lk_gnt_i"] and not o["run_o"]
                    and n and not n["run_o"] and not n["lk_req_o"]["req"]):
                hit("CHCT_LKACK_2")

        if i["tok_done_i"]:
            if self.token_stall == 0:
                hit("CHCT_ENV_TOK_1_IMMEDIATE")
            if self.token_stall >= 8:
                hit("CHCT_ENV_TOK_1_WAIT")
            self.token_stall = 0
        elif i["tok_pend_i"]:
            self.token_stall += 1
        return incoming

    def acquire_order(self, record, t):
        for older in record.waiting_on:
            if 0 <= older.release_ack < t:
                if record.loaded < older.release_ack:
                    self.hit("CHCT_ACQ_1_RELEASE")
                if older.release_ack == t - 2 and self.previous and not self.previous[1]["lk_req_o"]["req"]:
                    self.hit("CHCT_LKREQ_1")
                if older.task is record.task and older.bd["chain"]:
                    self.hit("CHCT_LOCK_ORDER_1")
            if (older.bd and not older.bd["rel_val"] and older.last_seen
                    and not older.pending and older.last_done < t - 1):
                if record.loaded <= older.last_done:
                    self.hit("CHCT_ACQ_1_SKIP")
                history = record.task["history"]
                if len(history) >= 3 and older is history[-2] and not older.bd["acq"]:
                    before = history[-3]
                    if before.bd["acq"] or before.bd["rel_val"]:
                        self.hit("CHCT_ACQ_2")

    def completion(self, i, o, n, t):
        if not (i["rst_n"] and n and n["evt_bd_o"] and self.live):
            return
        bd = self.live[0]
        if not bd.last_seen or bd.pending or (i["mm2s_i"] and bd.stream_done < 0):
            return
        release = signed_lock(bd.bd["rel_val"])
        if release and bd.release_ack < 0:
            return
        hit = self.hit
        direction = "MM2S" if i["mm2s_i"] else "S2MM"
        hit(f"CHCT_ENV_STATIC_1_{direction}")
        if len(self.live) == 2 and self.live[1].granted < t:
            self.live[1].requests.add("overlap")
        if "overlap" in bd.requests:
            hit("CHCT_DONE_1")
        if "same" in bd.requests:
            hit("CHCT_PEND_1_SAME")
        if "same_last" in bd.requests:
            hit("CHCT_PEND_1_LAST_SAME")
        if any(older is self.last_done or "completed" in older.requests for older in bd.old_completions):
            hit("CHCT_PEND_1_DIFFERENT")
        if "stream_and_next" in bd.requests:
            hit("CHCT_STRM_1")
        if i["mm2s_i"] and release:
            if bd.stream_done < bd.release_ack:
                hit("CHCT_ENV_STRM_1_EARLY")
                hit("CHCT_DONE_2_STREAM_FIRST")
            if bd.stream_done > bd.release_ack:
                hit("CHCT_ENV_STRM_1_LATE")
                hit("CHCT_DONE_2_RELEASE_FIRST")
        if release:
            hit("CHCT_REL_1_POSITIVE" if release > 0 else "CHCT_REL_1_NEGATIVE")
        elif "rel" not in bd.requests:
            hit("CHCT_REL_1_ZERO")
            if self.last_done and self.last_done.bd["rel_val"] == 0 and "rel" not in self.last_done.requests:
                hit("CHCT_REL_2")
        if not bd.final and not n["evt_task_o"]:
            hit("CHCT_FILL_1_MIDDLE")
        if bd.final and n["evt_task_o"]:
            hit("CHCT_FILL_1_FINAL")
            self.task_completion(bd, o, direction)
        if i["rst_req_i"]:
            hit("CHCT_RST_2_DONE")
        if self.stopped_with_work and n["close_o"]:
            hit("CHCT_STOP_1_DRAIN")
        bd.requests.add("completed")
        self.last_done = self.live.pop(0)
        return self.last_done

    def task_completion(self, bd, o, direction):
        task = bd.task
        history = task["history"]
        iterations = task["initial_rep"] + 1
        if task["token"] and o["tok_set_o"] and o["tok_cid_o"] == task["cid"]:
            self.hit("CHCT_TOKSET_1_TOKEN")
            if all(r.last_seen and not r.pending and (not r.bd["rel_val"] or r.release_ack >= 0)
                   and (direction == "S2MM" or r.stream_done >= 0) for r in history):
                self.hit(f"CHCT_TOK_ORDER_1_{direction}")
        elif not task["token"] and not o["tok_set_o"]:
            self.hit("CHCT_TOKSET_1_NO_TOKEN")
        if len(history) == iterations and all(not r.bd["chain"] and r.number == task["bd"] for r in history):
            suffix = {1: "ZERO", 2: "ONE", 256: "MAX"}.get(iterations)
            if suffix:
                self.hit(f"CHCT_NEXT_2_{suffix}")
        if iterations == 1:
            if len(history) == 1:
                self.hit("CHCT_NEXT_1_ONE")
            if len(history) == 2 and history[0].bd["chain"] and history[0].bd["next"] == bd.number:
                self.hit("CHCT_NEXT_1_TWO")
        if (iterations > 1 and len(history) >= 4 and history[0].bd["chain"]
                and [r.number for r in history[:4]] == [
                    task["bd"], history[0].bd["next"], task["bd"], history[0].bd["next"]]
                and not history[1].bd["chain"]):
            self.hit("CHCT_NEXT_3")
        if (len(history) > 1 and history[0].bd["chain"]
                and any(r.bd["acq"] for r in history) and any(r.bd["rel_val"] for r in history)
                and all(r.acquire_acks == bool(r.bd["acq"]) and r.release_acks == bool(r.bd["rel_val"])
                        for r in history)):
            self.hit("CHCT_ONCE_1")
        if len(history) >= 4 and len({r.rec for r in history[:4]}) == 2 and (
            [r.rec for r in history[:2]] == [r.rec for r in history[2:4]]
        ):
            self.hit("CHCT_ALLOC_1_LAP")

    def front_and_allocation(self, i, o, n, t, incoming):
        hit = self.hit
        ctl = i["ctl_i"]
        mode_mask = ctl.get("comp", 0) | (ctl.get("ooo", 0) << 1) | (ctl.get("fot", 0) << 2)
        invalid_mode = o["tq_pop_o"] and mode_mask
        bad_return = self.front == "CALC" and i["bd_valid_i"] and i["bd_i"]["bad"]
        next_front = self.front

        if o["tq_pop_o"] and not invalid_mode:
            self.task = dict(i["tq_task_i"], history=[], cid=ctl["cid"],
                             initial_rep=i["tq_task_i"]["rep"], remaining=i["tq_task_i"]["rep"])
            next_front = "CALC" if i["bd_gnt_i"] else "LOAD"
            if not i["bd_gnt_i"] and n and n["bd_req_o"] and n["bd_id_o"] == self.task["bd"]:
                hit("CHCT_FRONT_1_WAIT")

        if o["bd_req_o"] and self.bd_first_request is None:
            self.bd_first_request = t
        if i["bd_gnt_i"] and self.task:
            next_front = "CALC"
            self.current = ObservedBD(o["bd_id_o"], self.task, t)
            self.live.append(self.current)
            if n and o["bd_id_o"] and n["st_o"]["cur_bd"] == o["bd_id_o"]:
                hit("CHCT_ST_1_CUR_BD")
            if len(self.live) == 2 and o["evt_bd_o"] and self.freed_full_at == t - 1:
                hit("CHCT_ALLOC_1_REUSE")

        if self.front == "CALC" and i["bd_valid_i"] and self.current:
            bd = self.current
            if bd.granted == t - 1:
                if self.bd_first_request == bd.granted:
                    hit("CHCT_ENV_BD_1_IMMEDIATE")
                if self.bd_first_request is not None and bd.granted - self.bd_first_request >= 2:
                    hit("CHCT_ENV_BD_1_WAIT")
                if self.previous and self.previous[1]["tq_pop_o"]:
                    hit("CHCT_BDREQ_1")
                    hit("CHCT_FRONT_1_IMMEDIATE")
                else:
                    hit("CHCT_FRONT_1_LOAD")
            self.bd_first_request = None
            if o["load_o"] and not bad_return:
                data = i["bd_i"]
                bd.bd, bd.rec, bd.loaded = data, o["load_rec_o"], t
                older = tuple(r for r in self.live if r is not bd and r.bd)
                bd.waiting_on = older
                history = bd.task["history"]
                if (history and history[-1].bd["chain"] and history[-1].bd["next"] == bd.number
                        and bd.number in {r.number for r in history}
                        and all(r.bd["chain"] for r in history)):
                    hit("CHCT_NEXT_1_RING")
                history.append(bd)
                bd.final = not data["chain"] and bd.task["remaining"] == 0
                if len(self.live) == 2 and len(older) == 1 and older[0].rec != bd.rec:
                    hit("CHCT_ALLOC_1_FULL")
                hit("CHCT_LOAD_1_VALID")
                if not o["run_o"]:
                    hit("CHCT_RUN_1_CALC")
                next_front = "ACQ" if data["acq"] else "RUN"
                if n and data["acq"] and n["lk_req_o"]["req"] and n["lk_req_o"]["op"] == 1:
                    hit("CHCT_FRONT_1_ACQ")
                if n and not data["acq"] and n["run_o"]:
                    hit("CHCT_FRONT_1_RUN")

        if i["rst_req_i"]:
            if (n and o["flush_o"] and n["flush_o"] and n["st_o"]["status"] != 3
                    and n["st_o"]["bd_inv"] == o["st_o"]["bd_inv"]):
                if invalid_mode and not o["bd_req_o"] and n["evt_start_o"]:
                    hit("CHCT_ERR_3_MODE")
                if bad_return and not o["load_o"] and not n["load_o"]:
                    hit("CHCT_ERR_3_BD")
        elif invalid_mode or bad_return:
            next_front = "STOP"
            if bad_return:
                self.live.remove(self.current)
                self.current = None
            if n and n["st_o"]["status"] == 3 and n["st_o"]["bd_inv"]:
                if invalid_mode and not o["bd_req_o"]:
                    isolated = {1: "COMP", 2: "OOO", 4: "FOT0", 8: "FOT1"}.get(mode_mask)
                    if isolated:
                        hit(f"CHCT_MODE_1_{isolated}")
                    hit("CHCT_FRONT_1_MODE")
                    hit("CHCT_ERR_1_MODE")
                elif bad_return and not o["load_o"]:
                    hit("CHCT_FRONT_1_BAD")
                    hit("CHCT_LOAD_1_BAD")
                    hit("CHCT_ERR_1_BD")
                self.stopped_with_work = len(self.live) == 1 and not n["close_o"]
                if not self.live and n["close_o"]:
                    hit("CHCT_STOP_1_EMPTY")
        if self.front == "ACQ" and n and n["run_o"]:
            next_front = "RUN"
        if incoming and i["seg_i"]["last"]:
            if incoming.final:
                next_front = "IDLE"
                self.token_wait = bool(incoming.task["token"])
                if n and n["tq_pop_o"] and not n["run_o"]:
                    hit("CHCT_FRONT_1_LAST")
                self.task = None
            else:
                next_front = "LOAD"
                task = incoming.task
                successor = incoming.bd["next"] if incoming.bd["chain"] else task["bd"]
                if not incoming.bd["chain"]:
                    task["remaining"] -= 1
                if n and not n["run_o"] and n["bd_req_o"] and n["bd_id_o"] == successor:
                    hit("CHCT_FRONT_1_NEXT")
        return next_front

    def reset_observations(self, i, o, n):
        hit = self.hit
        if i["rst_req_i"] and o["flush_o"]:
            hit("CHCT_FLUSH_1_REQUEST")
            if n and n["flush_o"] and not n["run_o"] and not n["load_o"] and n["st_o"]["status"] != 3:
                hit("CHCT_FLUSH_1_HELD")
                hit(f"CHCT_RST_1_{self.front}")
                hit("CHCT_FRONT_1_RESET")
                if i["bd_gnt_i"]:
                    hit("CHCT_RST_2_GRANT")
                if i["lk_gnt_i"] and o["lk_req_o"]["req"]:
                    hit("CHCT_RST_2_ACK")
                if i["seg_i"]["valid"] and not i["seg_ready_i"]:
                    hit("CHCT_RST_2_HELD")
            if not self.flushing:
                self.flush_idle_at_request = bool(i["dp_idle_i"] and not i["lk_pend_i"] and not o["tok_set_o"]
                                                  and not i["tok_pend_i"] and not o["lk_req_o"]["req"])
            self.repeated_reset |= self.flushing
            self.reset_token |= bool(o["tok_set_o"])
        if self.flushing and o["flush_o"]:
            blockers = {name for name, blocked in (
                ("LOCK", i["lk_pend_i"]), ("DATAPATH", not i["dp_idle_i"]), ("TOKEN", i["tok_pend_i"])
            ) if blocked}
            self.flush_dp_wait += int("DATAPATH" in blockers)
            if n and not n["flush_o"] and not i["rst_req_i"] and not blockers:
                if self.flush_idle_at_request and not self.flush_dp_wait:
                    hit("CHCT_ENV_RST_1_IDLE")
                if self.flush_dp_wait >= 8:
                    hit("CHCT_ENV_RST_1_WAIT")
                if len(self.drain_history) == 1:
                    hit(f"CHCT_RST_END_1_{next(iter(self.drain_history))}")
                if self.repeated_reset:
                    hit("CHCT_RST_END_2")
                if self.reset_token and self.token_during_flush:
                    hit("CHCT_RST_2_TOKEN")
                if o["st_o"]["bd_inv"] and not n["st_o"]["bd_inv"]:
                    hit("CHCT_ERR_2")
                self.flush_dp_wait = 0
                self.repeated_reset = self.reset_token = self.token_during_flush = False
            self.token_during_flush |= bool(i["tok_pend_i"] and i["tok_done_i"])
            self.drain_history = blockers

    def status_and_take(self, i, o, n):
        hit = self.hit
        status = o["st_o"]
        hit(f"CHCT_ST_1_STATUS{status['status']}")
        for field, suffix in (("lk_acq", "ACQ"), ("lk_rel", "REL"), ("tok", "TOKEN"), ("bd_inv", "INVALID")):
            if status[field]:
                hit(f"CHCT_ST_1_{suffix}")
        self.busy_seen.add(status["busy"])
        if len(self.busy_seen) == 2:
            hit("CHCT_ST_1_BUSY")
        if o["evt_start_o"] and o["evt_bd_o"] and o["evt_task_o"]:
            hit("CHCT_EVT_1")
        if self.token_wait and i["tok_done_i"] and i["tq_valid_i"] and n and n["tq_pop_o"]:
            hit("CHCT_TW_1")

        if not o["tq_pop_o"]:
            blockers = [name for name, blocked in (
                ("FRONT", self.front != "IDLE"), ("EMPTY", not i["tq_valid_i"]),
                ("TOKEN", self.token_wait), ("RESET", self.flushing),
            ) if blocked]
            if len(blockers) == 1:
                hit(f"CHCT_TAKE_1_{blockers[0]}")
        if not o["run_o"]:
            if self.front == "IDLE" and (o["tq_pop_o"] or status["status"] == 0):
                hit("CHCT_RUN_1_IDLE")
            if self.front == "LOAD" and o["bd_req_o"] and not i["bd_gnt_i"]:
                hit("CHCT_RUN_1_LOAD")
            if self.front == "ACQ" and o["lk_req_o"]["req"] and o["lk_req_o"]["op"] == 1:
                hit("CHCT_RUN_1_ACQ")
            if status["status"] == 3:
                hit("CHCT_RUN_1_STOP")
        elif i["seg_i"]["valid"] and i["seg_ready_i"]:
            hit("CHCT_RUN_1_RUN")
        if self.front == "LOAD" and len(self.live) == 2 and not o["bd_req_o"] and not o["load_o"]:
            hit("CHCT_BDREQ_2")

    def observe(self, i, o, n, t):
        self.status_and_take(i, o, n)
        self.reset_observations(i, o, n)
        if not i["rst_n"]:
            if n and not n["run_o"] and not n["load_o"] and not n["flush_o"] and n["st_o"]["status"] != 3:
                self.hit("CHCT_FRONT_1_RESET")
            return
        self.observe_released_wait(i, o, t)
        incoming = self.handshakes(i, o, n, t)
        count = len(self.live)
        next_front = self.front_and_allocation(i, o, n, t, incoming)
        retired = self.completion(i, o, n, t)
        if count == 2 and retired:
            self.freed_full_at = t

        if i["tok_done_i"]:
            self.token_wait = False
        if i["rst_req_i"]:
            self.front = "IDLE"
            self.task = self.current = None
            self.live.clear()
            self.last_done = None
            self.token_wait = False
            self.stopped_with_work = False
            self.bd_first_request = None
            self.seg_stall = 0
        else:
            self.front = next_front
        self.flushing = bool(i["rst_req_i"] or (
            self.flushing and not (i["dp_idle_i"] and not i["lk_pend_i"] and not i["tok_pend_i"])
        ))
        self.previous = i, o


def sample(cycles, hit):
    """Sample responses and correlate them with the input transaction that caused them."""
    seen = False
    evidence = Observations(hit)
    for t, cycle in enumerate(cycles):
        i, o = cycle["in"], cycle["out"]
        n = cycles[t + 1]["out"] if t + 1 < len(cycles) else None
        if seen:
            evidence.observe(i, o, n, t)
        if not i["rst_n"]:
            seen = True
            evidence = Observations(hit)


def repeat_limit(peers):
    peers.table[13] = peers.bd()
    peers.enqueue(bd=13, rep=255)
    for _ in range(1600):
        o = yield from peers.beat()
        if o["evt_task_o"]:
            return


def event_collision(peers):
    peers.table.update({1: peers.bd(), 2: peers.bd()})
    peers.enqueue(bd=1)
    for _ in range(16):
        yield from peers.beat()
        i, _ = peers.last
        if i["seg_done_i"]:
            break
    yield from peers.beat()
    peers.enqueue(bd=2)
    yield from peers.beats(12)


def reset_with_token(peers):
    peers.table[0] = peers.bd()
    peers.enqueue(token=1)
    peers.rates.token = 0
    for _ in range(16):
        if peers.ports.now()["tok_set_o"]:
            break
        yield from peers.beat()
    yield from peers.beat(soft=1)
    yield from peers.beats(10)
    peers.rates.token = 1
    yield from peers.beats(4)


def reset_with_unsatisfied_acquire(peers):
    peers.table[0] = peers.bd(acq=1, acq_id=7, acq_val=64)
    peers.enqueue()
    yield from peers.beats(14)
    yield from peers.beat(soft=1)
    yield from peers.beats(4)


def reset_with_error_sources(peers):
    peers.enqueue()
    yield from peers.beat(soft=1, ctl={"comp": 1})
    yield from peers.beats(3)

    peers.table[0] = peers.bd(bad=1)
    peers.enqueue()
    yield from peers.beat()
    yield from peers.beat(soft=1)
    yield from peers.beats(3)


def isolated_modes(peers):
    for mode in (dict(comp=1), dict(ooo=1), dict(fot=1), dict(fot=2)):
        peers.enqueue(bd=3)
        yield from peers.beat(ctl=mode)
        yield from peers.beat()
        yield from peers.beat(soft=1)
        yield from peers.beats(3)


def directed(ports):
    def scenario(seed, stimulus):
        peers = Peers(ports, random.Random(seed))
        yield from peers.beat(rst_n=0)
        yield from stimulus(peers)
        yield from peers.beat(rst_n=0)

    return [
        ("maximum repeats", scenario(101, repeat_limit)),
        ("coincident registered events", scenario(102, event_collision)),
        ("isolated unsupported modes", scenario(103, isolated_modes)),
        ("reset with token generation", scenario(104, reset_with_token)),
        ("unsatisfiable acquire until reset", scenario(105, reset_with_unsatisfied_acquire)),
        ("reset coincident with error sources", scenario(106, reset_with_error_sources)),
    ]
