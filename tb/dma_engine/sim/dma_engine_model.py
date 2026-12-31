"""Transaction scoreboard for the DMA engine's public interfaces."""

from collections import deque
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[2] / "dma_bd_store" / "sim"))
from dma_bd_store_model import Model as BDRegisters, decode_address


BD_BASE = 0x1D000
CTRL_BASE = 0x1DE00
STATUS = (0x1DF00, 0x1DF04, 0x1DF10, 0x1DF14)
COUNT = (0x1DF18, 0x1DF1C)
WORD = 0xFFFFFFFF
BD_MASKS = (*BDRegisters.WORD_MASKS[:4], 0x01FFFFFF, BDRegisters.WORD_MASKS[5], 0, 0)


def ctrl(channel):
    return CTRL_BASE + 8 * channel


def bit(value, index):
    return (value >> index) & 1


def signed7(value):
    value &= 127
    return value - 128 if value >= 64 else value


def odd_parity(value):
    return value | ((1 ^ (value.bit_count() & 1)) << 31)


def axis(data, last=0):
    return dict(tvalid=1, tlast=int(last), tdata=data)


def require(condition, rule, channel, detail):
    assert condition, f"{rule} ch{channel}: {detail}"


@dataclass(frozen=True)
class Task:
    bd: int
    repeat: int
    token: bool

    @classmethod
    def decode(cls, word):
        return cls(word & 15, (word >> 16) & 255, bool(bit(word, 31)))


@dataclass
class Transfer:
    number: int
    tag: int
    segments: list
    header: int | None
    last: bool
    acquire: tuple | None
    release: tuple | None
    token: int | None = None
    end_task: bool = False
    length: int = 0
    source_count: int = 0
    iteration_before: int = 0
    observed: bool = False
    acquired_at: int = -1
    ready_to_release: int = -1
    released_at: int = -1
    stream_done_at: int = -1
    accepted: int = 0
    returned: int = 0
    received: int = 0
    sent: int = 0
    words: deque = field(default_factory=deque)
    stream: deque = field(default_factory=deque)


def addresses(base, length, s0, s1, s2, w0, w1):
    """AGEN_ADDR and AGEN_LEN, in word addresses."""
    def address(k):
        i1, i0 = divmod(k, w0) if w0 else (0, k)
        i2, i1 = divmod(i1, w1) if w1 else (0, i1)
        return (base + i0 * s0 + i1 * s1 + i2 * s2) & 0x3FFF

    segments = []
    k = 0
    while k < length:
        start = address(k)
        size = 1 if s0 != 1 else min(4 - (start & 3), length - k, w0 - k % w0 if w0 else length)
        segments.append((start >> 2, start & 3, size))
        k += size
    return segments


class Channel:
    def __init__(self):
        self.tasks = deque()
        self.bds = deque()
        self.mem = deque()
        self.rx = deque()
        self.tx = deque()
        self.locks = deque()
        self.inflight = deque()
        self.release_order = deque()
        self.release_slot_at = 0
        self.last_bd_event = -1
        self.lock_gap = -1
        self.held = None
        self.close_due = None
        self.resetting = False
        self.clear_bad_at = None
        self.overflow_event = False
        self.iteration_log = []
        self.continuation = None
        self.token_barrier = False
        self.next_start = 0
        self.tokens = deque()
        self.sampled_control = 0
        self.control = self.tag = self.count = 0
        self.cur_bd = 0
        self.overflow = self.bad = self.open_packet = False
        self.abort_due = None
        self.last_progress = 0

    def add(self, transfer, direction):
        self.bds.append(transfer)
        self.release_order.append(transfer)
        self.iteration_log.append(transfer)
        self.mem.append(transfer)
        (self.tx if direction else self.rx).append(transfer)
        for op in (transfer.acquire, transfer.release):
            if op is not None:
                self.locks.append((transfer, op))


class Model:
    FOLLOWS = True

    def __init__(self, ports):
        self.ports = ports
        self.defined = False
        self.tick = 0

    def reset(self):
        self.defined = self.just_reset = True
        self.bd = [[0] * 8 for _ in range(16)]
        self.ch = [Channel() for _ in range(4)]
        self.cfg = [None, None]
        self.push = self.soft = None
        self.prev = None
        self.stalls = [(0, 0, 0)] * 4

    def plan(self, c, task, inputs):
        ch = self.ch[c]
        require(not ch.bad and ch.abort_due is None and not ch.resetting, "CHCT_STOP", c,
                "task started while stopped or flushing")
        if ch.sampled_control & 0x30018:
            ch.abort_due = (self.tick + 1, None)
            return
        number, remaining = task.bd, task.repeat
        visits = {}
        coord = (inputs["col_i"] << 21) | (inputs["row_i"] << 16)
        while True:
            key = number, remaining
            if visits.get(key, 0) == 4:
                # A cyclic chain has no terminal task. Fill more obligations when
                # the channel retires a record, keeping the stream bounded in memory.
                ch.continuation = (number, remaining, inputs.copy())
                return
            visits[key] = visits.get(key, 0) + 1
            w0, packet, steps, wraps, iteration, flags, _, _ = self.bd[number]
            cur, wrap = (iteration >> 19) & 63, (iteration >> 13) & 63
            base = (w0 >> 14) + (cur * ((iteration & 8191) + 1) if wrap else 0)
            next_cur = (cur + 1) & 63 if wrap and cur != wrap else 0
            self.bd[number][4] = (iteration & 0x7FFFF) | (next_cur << 19)
            length = w0 & 0x3FFF
            if not bit(flags, 25) or not length:
                ch.abort_due = (self.tick + 2, number)
                return
            segments = addresses(base, length, (steps & 8191) + 1, (steps >> 13) + 1,
                                 (wraps & 8191) + 1, (wraps >> 13) & 255, wraps >> 21)
            header = None
            if c >= 2 and bit(packet, 30):
                header = odd_parity(coord | (((packet >> 16) & 7) << 12)
                                    | (((packet >> 24) & 63) << 5) | ((packet >> 19) & 31))
            acquire = (1, flags & 15, (flags >> 5) & 127) if bit(flags, 12) else None
            release = (0, (flags >> 13) & 15, (flags >> 18) & 127) if flags & (127 << 18) else None
            chain = bit(flags, 26)
            last = not chain and not remaining
            transfer = Transfer(number, ch.tag, segments, header, not bit(flags, 31),
                                acquire, release, end_task=last, length=length,
                                source_count=length + (header is not None), iteration_before=iteration)
            if last and task.token:
                transfer.token = odd_parity(coord | ((c & 1) << 9) | ((c >= 2) << 8)
                                            | ((ch.sampled_control >> 8) & 255))
            if header is not None:
                transfer.stream.append((axis(header), True, 1, None))
            ch.tag ^= 1
            ch.add(transfer, c >= 2)
            if last:
                return
            if chain:
                number = (flags >> 27) & 15
            else:
                number, remaining = task.bd, remaining - 1

    def comb(self, inputs, actual):
        if not self.defined:
            return {}
        expect = {"cfg_ack_o": 0, "cfg_rdata_o": [0, 0]}
        ack = [0, 0]
        for i, pending in enumerate(self.cfg):
            if pending is None:
                continue
            due, latest, data = pending
            if due == latest or self.tick == latest:
                ack[i] = 1
            elif self.tick >= due:
                ack[i] = None
            if bit(actual["cfg_ack_o"], i):
                expect["cfg_rdata_o"][i] = None if isinstance(data, tuple) else data
        expect["cfg_ack_o"] = None if None in ack else ack[0] | (ack[1] << 1)
        expect["err_o"] = sum((ch.overflow or self.bad_at(c, ch, actual)) << c
                              for c, ch in enumerate(self.ch))
        if self.just_reset:
            expect.update(s2mm_ready_o=0, mm2s_o=[{} for _ in range(2)],
                          mem_req_o=[dict(req=0, we=None, addr=None, wmask=None, wdata=None)
                                     for _ in range(4)],
                          lk_req_o=[dict(req=0, id=None, op=None, val=None, tag=None) for _ in range(4)],
                          tok_o=[{} for _ in range(4)], evt_o=[{} for _ in range(4)])
        else:
            heads = [self.stream_head(ch) for ch in self.ch[2:]]
            expect["mm2s_o"] = [head[0] if head else {} for head in heads]
            expect["mem_req_o"] = []
            for c, ch in enumerate(self.ch):
                active = actual["mem_req_o"][c]["req"]
                mem = dict(req=None, we=active if c < 2 else 0, addr=None,
                           wmask=None if c < 2 else 0, wdata=None if c < 2 else 0)
                if c < 2:
                    mem["req"] = int(bool(ch.mem and len(ch.mem[0].words) >=
                                           ch.mem[0].segments[ch.mem[0].accepted][2]))
                elif not ch.mem:
                    mem["req"] = 0
                expect["mem_req_o"].append(mem)
        return expect

    def bad_at(self, c, ch, outputs):
        if ch.clear_bad_at == self.tick:
            return False
        if ch.abort_due is not None:
            earliest, number = ch.abort_due
            if number is None and self.tick == earliest:
                return True
            if self.tick >= earliest and not ch.overflow_event and outputs["evt_o"][c]["error"]:
                return True
        return ch.bad

    def stream_head(self, ch):
        if ch.held is not None:
            return ch.held
        if ch.close_due is not None and self.tick >= ch.close_due:
            return axis(0, 1), False, None
        if not ch.resetting and ch.tx and ch.tx[0].stream:
            word, header, segment, due = ch.tx[0].stream[0]
            if due is not None and self.tick >= due:
                return word, header, ch.tx[0]
        return None

    def mark_loaded(self, ch, transfer):
        if not transfer.observed:
            transfer.observed = True
            ch.cur_bd = transfer.number

    def release(self, ch):
        if ch.release_order and self.tick >= ch.release_slot_at:
            bd = ch.release_order[0]
            if bd.ready_to_release >= 0 and bd.ready_to_release <= self.tick and bd.release is None:
                bd.released_at = self.tick + 1
                ch.release_order.popleft()
                ch.release_slot_at = self.tick + 1

    def drain_reset(self, c, ch, inputs):
        if (not bit(inputs["lk_pend_i"], c) and not ch.inflight and ch.held is None
                and ch.close_due is None and not ch.open_packet and not ch.tokens):
            ch.resetting = False
            ch.clear_bad_at = self.tick + 2

    def flush(self, c, ch):
        # A loaded descriptor has already advanced its iteration. Undo only the
        # unobserved tail of the preview, on descriptors exercised by these traces.
        for transfer in reversed(ch.iteration_log):
            if not transfer.observed:
                self.bd[transfer.number][4] = transfer.iteration_before
        ch.iteration_log.clear()
        ch.continuation = None
        ch.tasks.clear()
        ch.token_barrier = bool(ch.tokens)
        ch.bds.clear()
        ch.mem.clear()
        ch.rx.clear()
        ch.tx.clear()
        ch.locks.clear()
        ch.release_order.clear()
        ch.tag = ch.count = 0
        ch.lock_gap = -1
        ch.last_bd_event = -1
        ch.abort_due = None
        ch.resetting = True
        ch.last_progress = self.tick

    def memory(self, c, ch, inputs, outputs):
        req, rsp = outputs["mem_req_o"][c], inputs["mem_rsp_i"][c]
        if c >= 2:
            require((req["we"], req["wmask"], req["wdata"]) == (0, 0, 0), "M2DP_REQ", c,
                    f"read port asserted a write field: {req}")
        if rsp["wdone" if c < 2 else "rvalid"]:
            require(ch.inflight, "DMAE_COPY", c, "unmatched memory completion")
            transfer, index = ch.inflight.popleft()
            transfer.returned += 1
            if transfer.returned == len(transfer.segments):
                transfer.ready_to_release = self.tick + 1
            if c >= 2 and not ch.resetting:
                if index == 0 and transfer.header is not None:
                    word, header, segment, _ = transfer.stream.popleft()
                    transfer.stream.append((word, header, segment, self.tick + 2))
                _, lane, size = transfer.segments[index]
                for k in range(size):
                    last = transfer.last and index == len(transfer.segments) - 1 and k == size - 1
                    data = (rsp["rdata"] >> (32 * (lane + k))) & WORD
                    transfer.stream.append((axis(data, last), False, index + 1, self.tick + 2))
        if not req["req"]:
            return
        require(ch.mem, "DMAE_COPY", c, f"unexpected memory request {req}")
        transfer = ch.mem[0]
        row, lane, size = transfer.segments[transfer.accepted]
        self.mark_loaded(ch, transfer)
        require(transfer.acquire is None or 0 <= transfer.acquired_at < self.tick,
                "DMAE_LOCK", c, "access before acquire response")
        require(req["we"] == (c < 2) and req["addr"] == row, "DMAE_COPY", c,
                f"BD{transfer.number} segment {transfer.accepted}: expected row {row:#x}, got {req}")
        if c < 2:
            mask = ((1 << size) - 1) << lane
            require(req["wmask"] == mask and len(transfer.words) >= size, "S2DP_REQ", c,
                    f"expected mask {mask:#x} and {size} previously received words, got {req}")
            for k, word in enumerate(islice(transfer.words, size)):
                require((req["wdata"] >> (32 * (lane + k))) & WORD == word, "DMAE_COPY", c,
                        f"BD{transfer.number} row {row:#x} lane {lane+k}: expected {word:#x}, got {req}")
        if rsp["gnt"]:
            if c < 2:
                for _ in range(size):
                    transfer.words.popleft()
            ch.inflight.append((transfer, transfer.accepted))
            transfer.accepted += 1
            ch.last_progress = self.tick
            if transfer.accepted == len(transfer.segments):
                ch.mem.popleft()

    def streams(self, c, ch, inputs, outputs):
        if c < 2:
            ready, word = bit(outputs["s2mm_ready_o"], c), inputs["s2mm_i"][c]
            if ready:
                require(ch.rx, "S2DP_READY", c, "ready with no BD awaiting words")
                transfer = ch.rx[0]
                self.mark_loaded(ch, transfer)
                require(transfer.acquire is None or 0 <= transfer.acquired_at < self.tick,
                        "DMAE_LOCK", c, "ready before acquire")
                if word["tvalid"]:
                    ch.count = 1 if transfer.received == 0 else (ch.count + 1) & 0x3FFF
                    transfer.received += 1
                    transfer.words.append(word["tdata"])
                    ch.last_progress = self.tick
                    if transfer.received == transfer.length:
                        ch.rx.popleft()
            return
        word, ready = outputs["mm2s_o"][c - 2], bit(inputs["mm2s_ready_i"], c - 2)
        head = self.stream_head(ch)
        if head is None:
            if self.soft == c and ch.open_packet:
                ch.close_due = self.tick + 1
            return
        _, header, transfer = head
        if ready:
            ch.held = None
            ch.open_packet = (ch.open_packet or header) and not word["tlast"]
            ch.last_progress = self.tick
            if transfer is not None and not ch.resetting:
                transfer.stream.popleft()
                transfer.sent += 1
                if transfer.sent == transfer.source_count:
                    transfer.stream_done_at = self.tick + 1
                    ch.tx.popleft()
            elif transfer is None:
                ch.close_due = None
            if (self.soft == c or ch.resetting) and ch.open_packet:
                ch.close_due = self.tick + 2
        elif self.soft == c:
            ch.held = head

    def locks(self, c, ch, inputs, outputs):
        lock = outputs["lk_req_o"][c]
        if not lock["req"]:
            if ch.release_order and not ch.resetting:
                oldest = ch.release_order[0]
                due = (oldest.release is not None and 0 <= oldest.ready_to_release <= self.tick
                       and self.tick >= ch.release_slot_at and self.tick != ch.lock_gap)
                require(not due, "CHCT_REL", c, f"missing release for BD{oldest.number}")
            if self.prev is not None and not ch.resetting:
                old_i, old_o = self.prev
                require(not old_o["lk_req_o"][c]["req"] or bit(old_i["lk_gnt_i"], c),
                        "CHCT_LKREQ", c, "withdrew a lock request before response")
            return
        require(ch.locks and self.tick != ch.lock_gap, "CHCT_ONCE", c, f"unexpected lock request {lock}")
        transfer, (op, number, value) = ch.locks[0]
        require((lock["op"], lock["id"], lock["val"], lock["tag"]) == (op, number, value, transfer.tag),
                "CHCT_LKREQ", c, f"expected {(op, number, value, transfer.tag)}, got {lock}")
        self.mark_loaded(ch, transfer)
        require(ch.release_order and ch.release_order[0] is transfer, "CHCT_LOCK_ORDER", c,
                "lock operation bypassed an earlier BD")
        if not op:
            require(0 <= transfer.ready_to_release <= self.tick, "DMAE_LOCK", c,
                    "release before memory completed")
        if bit(inputs["lk_gnt_i"], c):
            if op:
                transfer.acquired_at = self.tick
            else:
                transfer.released_at = self.tick + 1
                ch.release_order.popleft()
                ch.release_slot_at = self.tick + 1
            ch.lock_gap = self.tick + 1
            ch.locks.popleft()
            ch.last_progress = self.tick

    def finish(self, c, ch, inputs, outputs):
        event = outputs["evt_o"][c]
        transfer = ch.bds[0] if ch.bds else None
        due = (transfer is not None and transfer.released_at >= 0
               and (c < 2 or transfer.stream_done_at >= 0)
               and self.tick == max(transfer.released_at, transfer.stream_done_at, ch.last_bd_event) + 1)
        require(bool(event["bd_done"]) == due, "CHCT_DONE CHCT_EVT", c,
                f"bd_done expected {due} for BD{transfer.number if transfer else '-'}, got {event}")
        require(bool(event["task_done"]) == bool(due and transfer.end_task),
                "CHCT_EVT", c, f"task_done out of sequence: {event}")
        if due:
            ch.bds.popleft()
            ch.iteration_log.remove(transfer)
            if transfer.token is not None:
                ch.tokens.append(transfer.token)
            ch.last_progress = ch.last_bd_event = self.tick
            if ch.continuation and len(ch.bds) < 2:
                number, remaining, positions = ch.continuation
                ch.continuation = None
                self.plan(c, Task(number, remaining, False), positions)
        token = outputs["tok_o"][c]
        if ch.tokens:
            require(token == axis(ch.tokens[0], 1), "DTOK_WORD", c,
                    f"expected {ch.tokens[0]:#x}, got {token}")
            if bit(inputs["tok_ready_i"], c):
                ch.tokens.popleft()
                ch.token_barrier = False
                ch.next_start = self.tick + 2
                ch.last_progress = self.tick
        else:
            require(token == dict(tvalid=0, tlast=0, tdata=0), "CHCT_TOKSET", c, f"unwanted token {token}")
        if c >= 2 and ch.bad and not ch.bds and ch.open_packet and ch.close_due is None and not ch.resetting:
            ch.close_due = self.tick + 1

    def config(self, inputs, outputs, counts, statuses):
        address, data = inputs["cfg_addr_i"], inputs["cfg_wdata_i"]
        req, ack = inputs["cfg_req_i"], outputs["cfg_ack_o"]
        write = inputs["cfg_we_i"]
        self.push = self.soft = None
        for port in range(2):
            previous = self.cfg[port]
            if bit(ack, port):
                require(previous is not None, "CFG_ACK", port, "unsolicited ack")
                self.cfg[port] = None
                continue
            if previous is not None or not bit(req, port):
                continue
            value, latency = 0, 1
            if port == 0:
                bd, index = decode_address(address)
                if write:
                    self.bd[bd][index] = data & BD_MASKS[index]
                else:
                    value = self.bd[bd][index]
                    latency = 5 if any(ch.tasks or ch.bds or ch.abort_due for ch in self.ch) else 1
            elif CTRL_BASE <= address < CTRL_BASE + 32:
                c = (address - CTRL_BASE) // 8
                ch = self.ch[c]
                if address == ctrl(c):
                    if write:
                        if data & 2 and not ch.control & 2:
                            self.soft = c
                            ch.overflow = False
                        ch.control = data & (0x3FF1A if c < 2 else 0xFF12)
                    else:
                        value = ch.control
                elif write and not ch.control & 2:
                    self.push = c, Task.decode(data)
            elif address in STATUS:
                c = STATUS.index(address)
                ch = self.ch[c]
                if write and bit(data, 18):
                    ch.overflow = False
                if not write:
                    value = statuses[c]
            elif address in COUNT and not write:
                value = counts[COUNT.index(address)]
            self.cfg[port] = self.tick + 1, self.tick + latency, value

    def status(self, c, ch, inputs, outputs):
        lk = outputs["lk_req_o"][c]
        stream = (outputs["s2mm_ready_o"] >> c & 1 and not inputs["s2mm_i"][c]["tvalid"]
                  if c < 2 else outputs["mm2s_o"][c - 2]["tvalid"] and not bit(inputs["mm2s_ready_i"], c - 2))
        token = outputs["tok_o"][c]["tvalid"] and bool(ch.tasks)
        mode_error = ch.abort_due is not None and ch.abort_due == (self.tick + 1, None)
        invalid = mode_error or ch.bad and ch.clear_bad_at != self.tick + 1
        value = (len(ch.tasks) << 20) | (int(ch.overflow) << 18) | (int(invalid) << 11)
        value |= (int(token) << 5) | (int(stream) << 4)
        if lk["req"]:
            value |= 4 if lk["op"] else 8
        mask = WORD & ~((15 << 24) | (1 << 19) | 3)
        if not (ch.bds or ch.abort_due or ch.resetting or ch.tokens or outputs["tok_o"][c]["tvalid"]):
            busy = bool(ch.tasks or ch.held or ch.close_due is not None)
            value |= (int(busy) << 19) | (ch.cur_bd << 24) | (3 if ch.bad else 0)
            mask = WORD
        return value, mask

    def memory_stall(self, c, ch, inputs, outputs):
        if c < 2:
            if not inputs["s2mm_i"][c]["tvalid"] or bit(outputs["s2mm_ready_o"], c):
                return False
            full = 0
            for bd in ch.mem:
                collected = len(bd.words)
                for _, _, size in islice(bd.segments, bd.accepted, None):
                    if collected < size:
                        return full == 6
                    collected -= size
                    full += 1
            return full == 6
        if ch.resetting:
            return False
        ready = bit(inputs["mm2s_ready_i"], c - 2)
        valid = outputs["mm2s_o"][c - 2]["tvalid"]
        if valid and not ready:
            return False
        if not ch.inflight and not outputs["mem_req_o"][c]["req"]:
            return False
        skip = valid
        for bd in ch.tx:
            for _, _, _, due in bd.stream:
                if skip:
                    skip = False
                else:
                    return due is None or due > self.tick + 1
        return True

    def step(self, inputs, outputs):
        if not self.defined:
            if not inputs["rst_n"]:
                self.reset()
            self.tick += 1
            return
        for port, pending in enumerate(self.cfg):
            ack = bit(outputs["cfg_ack_o"], port)
            if ack:
                require(pending is not None and pending[0] <= self.tick <= pending[1],
                        "CFG_ACK", port, "ack outside its acceptance window")
                if isinstance(pending[2], tuple):
                    value, mask = pending[2]
                    observed = outputs["cfg_rdata_o"][port]
                    require(observed & mask == value & mask, "DCFG_STAT", port,
                            f"expected {value:#010x} / mask {mask:#010x}, got {observed:#010x}")
        if not inputs["rst_n"]:
            self.reset()
            self.tick += 1
            return

        counts = [ch.count for ch in self.ch]
        statuses, new_stalls = [], []
        for c, ch in enumerate(self.ch):
            event = outputs["evt_o"][c]
            if ch.clear_bad_at == self.tick:
                ch.bad = False
                ch.clear_bad_at = None
            bad_now = self.bad_at(c, ch, outputs)
            require(bool(event["error"]) == bool(ch.overflow_event or (bad_now and not ch.bad)),
                    "DCFG_EVT_ERR", c, f"unexpected error event: {event}")
            if bad_now and not ch.bad:
                _, number = ch.abort_due
                if number is not None:
                    ch.cur_bd = number
                ch.bad, ch.abort_due = True, None
                ch.last_progress = self.tick
            ch.overflow_event = False

            if event["start_task"]:
                require(ch.tasks and not ch.token_barrier and self.tick >= ch.next_start,
                        "CHCT_TAKE", c, "start_task without an eligible queued task")
                task, enqueued = ch.tasks.popleft()
                require(self.tick >= enqueued + 2, "CHCT_TAKE", c, "start_task before FIFO latency")
                self.plan(c, task, inputs)
                ch.token_barrier = task.token and ch.abort_due is None
                ch.last_progress = self.tick
            new_stalls.append((outputs["lk_req_o"][c]["req"], self.memory_stall(c, ch, inputs, outputs),
                               outputs["tok_o"][c]["tvalid"] and bool(ch.tasks)))
            ch.sampled_control = ch.control
            statuses.append(self.status(c, ch, inputs, outputs))
            if self.push is not None and self.push[0] == c:
                if len(ch.tasks) == 4:
                    ch.overflow_event = not ch.overflow
                    ch.overflow = True
                else:
                    ch.tasks.append((self.push[1], self.tick))
                    ch.last_progress = self.tick

            if ch.resetting and self.soft != c:
                self.drain_reset(c, ch, inputs)
            self.finish(c, ch, inputs, outputs)
            self.locks(c, ch, inputs, outputs)
            self.memory(c, ch, inputs, outputs)
            self.streams(c, ch, inputs, outputs)
            self.release(ch)
            if self.soft == c:
                self.flush(c, ch)
            if (ch.tasks and not ch.bad) or ch.bds or ch.tokens or ch.abort_due:
                require(self.tick - ch.last_progress < 768, "DMAE_SEQ", c, "no progress for 768 cycles")

            if self.prev is not None:
                old_i, old_o = self.prev
                old_stream = (bit(old_o["s2mm_ready_o"], c) and not old_i["s2mm_i"][c]["tvalid"] if c < 2
                              else old_o["mm2s_o"][c - 2]["tvalid"] and not bit(old_i["mm2s_ready_i"], c - 2))
                observed = event["lock_stall"], event["mem_stall"], event["tok_stall"]
                require(observed == self.stalls[c] and event["strm_stall"] == old_stream,
                        "DCFG_EVT", c, f"expected {self.stalls[c]} and stream {old_stream}, got {event}")
        self.config(inputs, outputs, counts, statuses)
        self.prev = inputs, outputs
        self.stalls = new_stalls
        self.just_reset = False
        self.tick += 1
