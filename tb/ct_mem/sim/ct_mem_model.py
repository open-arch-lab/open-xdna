"""Software-visible memory and DMA transaction scoreboard."""

from bisect import bisect_left
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
import sys

TB = Path(__file__).resolve().parents[2]
sys.path.extend(str(TB / name / "sim") for name in ("ct_lock", "dma_engine"))
from lock_model import Cfg, Model as Locks, Op
from dma_engine_model import BD_BASE, BD_MASKS, COUNT, STATUS, Task, addresses, axis, ctrl, odd_parity, signed7

from ct_mem_env import bit, cfg_fields


MEMORY_CONTROL = 0x16010
MASK32 = (1 << 32) - 1
CONTROL = {ctrl(c): c for c in range(4)}
QUEUE = {ctrl(c) + 4: c for c in range(4)}


def dcr_mask(channel):
    return 0xFF12 if channel >= 2 else 0x3FF1A


@dataclass
class Transfer:
    bd: int
    rows: list
    words: list
    acquire: Op | None
    release: Op | None
    header: int | None
    last: bool
    final: bool
    payload: list = field(default_factory=list)
    sent: int = 0
    acquired: bool = False
    release_seen: int | None = None
    first_read: int | None = None
    last_at: int | None = None


def expand(bds, number, repeats, coordinates, channel):
    """Expand descriptors in the order defined by CHCT_NEXT and BDST_ITER."""
    start = number
    seen = set()
    while True:
        key = number, repeats
        assert key not in seen, "cyclic descriptor chains have no finite completion"
        seen.add(key)
        base_len, pkt, steps, wraps, iteration, flags, _, _ = bds[number]
        current, wrap = (iteration >> 19) & 63, (iteration >> 13) & 63
        base = (base_len >> 14) + (current * ((iteration & 8191) + 1) if wrap else 0)
        length = base_len & 16383
        if not bit(flags, 25) or not length:
            return
        current = (current + 1) & 63 if wrap and current != wrap else 0
        bds[number][4] = (iteration & 0x7FFFF) | (current << 19)
        rows = addresses(base, length, (steps & 8191) + 1, (steps >> 13) + 1,
                         (wraps & 8191) + 1, (wraps >> 13) & 255, wraps >> 21)
        words = [4 * row + lane + i for row, lane, size in rows for i in range(size)]
        acquire = Op(flags & 15, signed7(flags >> 5), 1) if bit(flags, 12) else None
        increment = signed7(flags >> 18)
        release = Op((flags >> 13) & 15, increment) if increment else None
        header = None
        if channel >= 2 and bit(pkt, 30):
            header = odd_parity(coordinates | (((pkt >> 16) & 7) << 12)
                                | (((pkt >> 24) & 63) << 5) | ((pkt >> 19) & 31))
        chain = bit(flags, 26)
        final = not chain and not repeats
        yield Transfer(number, rows, words, acquire, release, header, not bit(flags, 31), final)
        if final:
            return
        number = (flags >> 27) & 15 if chain else start
        repeats -= not chain


class Model:
    FOLLOWS = True

    def __init__(self, ports):
        self.ports = ports
        self.defined = False
        self.memory = {}
        self.versions = {}
        self.tick = 0

    def reset(self):
        self.defined = True
        self.locks = Locks()
        self.locks.reset()
        self.bds = [[0] * 8 for _ in range(16)]
        self.control = [0] * 4
        self.count = [0] * 2
        self.cur_bd = [0] * 4
        self.config = [None] * 4
        self.cfg_wait = None
        self.cfg_age = 0
        self.cfg_probe = None
        self.zero_start = None
        self.prev_req = [{} for _ in range(12)]
        self.reads = [{} for _ in range(12)]
        self.conf = self.conf_possible = 0
        self.grants = [0] * 12
        self.ptr = [0] * 4
        self.winners = [None] * 4
        self.lock_history = [tuple(self.locks.locks)] * 2
        self.lock_requests = {}
        self.held = [None] * 2
        self.held_payload = [None] * 2
        self.stream_stall = [0] * 4
        self.token_stall = [0] * 4
        self.channels = [deque() for _ in range(4)]
        self.starts = [deque() for _ in range(4)]
        self.tokens = [None] * 4
        self.token_words = [deque() for _ in range(4)]
        self.errors = [None] * 4

    def stopped(self):
        return self.zero_start is not None and 1 <= self.tick - self.zero_start <= 512

    def zero_busy(self):
        return self.zero_start is not None and 1 <= self.tick - self.zero_start <= 513

    def comb(self, inputs, actual):
        if not self.defined:
            return {}
        ack = 0
        cfg_data = [0] * 4
        for port, pending in enumerate(self.config):
            if pending is None:
                continue
            due, data = pending
            if self.tick == due:
                ack |= 1 << port
                cfg_data[port] = data
        ack |= self.locks.y.ack << 1
        cfg_data[1] = self.locks.y.data
        dm = []
        for lane, request in enumerate(self.prev_req):
            granted = actual["dm_rsp_o"][lane]["gnt"]
            dm.append(dict(gnt=self.grants[lane], gtag=request.get("tag", 0) if granted else None) | self.reads[lane])
        ready_possible = sum((self.receive(c) is not None) << c for c in range(2))
        ready = None if ready_possible else 0
        tx = [self.expected_stream(c, actual["mm2s_o"][c - 2]) for c in (2, 3)]
        tokens = [axis(word, 1) if word is not None else {} for word in self.tokens]
        for c, pending in enumerate(self.channels):
            if (actual["dma_evt_o"][c]["task_done"] and pending and pending[0].final
                    and self.token_words[c]):
                word = self.token_words[c][0]
                tokens[c] = axis(word, 1) if word is not None else {}
        evt = []
        for c, event in enumerate(actual["dma_evt_o"]):
            bd = self.channels[c][0] if self.channels[c] else None
            done = 0
            if bd is not None and self.transferred(c, bd):
                if c < 2 and bd.release_seen is not None:
                    done = int(self.tick == bd.release_seen + 1)
                else:
                    done = None if self.tick >= bd.last_at + (2 if c >= 2 else 5 + bool(bd.release)) else 0
            evt.append(dict(start_task=None if self.starts[c] else 0, bd_done=done,
                            task_done=int(bool(event["bd_done"] and bd and bd.final)),
                            strm_stall=self.stream_stall[c], lock_stall=None if bd else 0,
                            mem_stall=None if bd or self.stream_stall[c] else 0,
                            error=int(self.tick == self.errors[c]), tok_stall=self.token_stall[c]))
        lock_gnt = self.locks.y.gnt & 15
        for c in range(2):
            handoff = self.handoff(c)
            if handoff and bit(actual["lk_gnt_o"], handoff[0]):
                lock_gnt |= 1 << handoff[0]
        return dict(dm_rsp_o=dm, lk_gnt_o=lock_gnt, lk_err_o=self.locks.y.err,
                    cfg_ack_o=ack, cfg_rdata_o=cfg_data,
                    conf_o=self.conf if self.conf == self.conf_possible else None,
                    s2mm_ready_o=ready, mm2s_o=tx, tok_o=tokens, dma_evt_o=evt,
                    dma_err_o=sum((due is not None and self.tick >= due) << c
                                  for c, due in enumerate(self.errors)))

    def receive(self, c):
        return next((bd for bd in self.channels[c] if len(bd.payload) < len(bd.words)), None)

    def send(self, c):
        return next((bd for bd in self.channels[c]
                     if bd.sent < len(bd.words) + (bd.header is not None)), None)

    def transferred(self, c, bd):
        return len(bd.payload) == len(bd.words) if c < 2 else bd.sent == len(bd.words) + (bd.header is not None)

    def store(self, address, value):
        if self.memory.get(address) != value:
            self.versions.setdefault(address, []).append((self.tick, value))
            self.memory[address] = value

    def read_candidates(self, bd):
        index = bd.sent - (bd.header is not None)
        address = bd.words[index]
        history = self.versions.get(address, ())
        # RD registers the SRAM result, M2DP_DATA moves it to a slot,
        # and M2DP_OUT loads the output register. A write at the read edge
        # is not visible to that read.
        end = bisect_left(history, (self.tick - 3,))
        earliest = bd.first_read if bd.first_read is not None else self.tick - 3
        begin = bisect_left(history, (earliest,))
        assert end, f"MEM_UNINITIALIZED: MM2S word at {address * 4:#06x}"
        return {value for _, value in history[max(0, begin - 1):end]}

    def expected_stream(self, c, actual):
        if self.held[c - 2] is not None:
            return self.held[c - 2]
        bd = self.send(c)
        if bd is None:
            return {}
        if not actual["tvalid"]:
            return dict(tvalid=None, tlast=None, tdata=None)
        if bd.header is not None and bd.sent == 0:
            return axis(bd.header)
        options = self.read_candidates(bd)
        index = bd.sent - (bd.header is not None)
        return axis(next(iter(options)) if len(options) == 1 else None,
                    bd.last and index == len(bd.words) - 1)

    def configuration(self, inputs, actual):
        req = inputs["cfg_req_i"]
        we, address, word = cfg_fields(inputs)
        accepted = req & ~actual["cfg_ack_o"]
        for port, pending in enumerate(self.config):
            if pending and pending[0] == self.tick:
                self.config[port] = None
                if port == 0:
                    self.cfg_wait = None
        if bit(accepted, 0) and self.cfg_wait is None:
            if address == MEMORY_CONTROL:
                self.config[0] = self.tick + 1, int(not we and self.zero_busy())
                if we and word & 1 and not self.zero_busy():
                    self.zero_start = self.tick
            else:
                self.cfg_wait = (we, address // 4, word)
                self.cfg_age = 0
        if bit(accepted, 2):
            number, index = divmod((address - BD_BASE) // 4, 8)
            data = 0 if we else self.bds[number][index]
            self.config[2] = self.tick + 1, data
            if we:
                self.bds[number][index] = word & BD_MASKS[index]
        if bit(accepted, 3):
            address = 0x1D000 | (address & 4095)
            data = 0
            if address in CONTROL:
                c = CONTROL[address]
                if we:
                    self.control[c] = word & dcr_mask(c)
                else:
                    data = self.control[c]
            elif address in QUEUE and we:
                c = QUEUE[address]
                if not bit(self.control[c], 1):
                    self.push = self.tick + 1, c, Task.decode(word)
            elif not we and address in COUNT:
                data = self.count[COUNT.index(address)]
            elif not we and address in STATUS:
                c = STATUS.index(address)
                invalid = self.errors[c] is not None and self.tick >= self.errors[c] - 1
                data = (self.cur_bd[c] << 24) | (0x803 if invalid else 0)
            self.config[3] = self.tick + 1, data
        lock_cfg = Cfg(address, word, bool(we)) if bit(req, 1) else None
        ops = {c: Op(x["id"], signed7(x["val"]), x["op"], x["tag"])
               for c, x in enumerate(inputs["lk_req_i"]) if x["req"]}
        self.lock_history = [self.lock_history[-1], tuple(self.locks.locks)]
        self.lock_requests = ops
        self.locks.step(False, ops, lock_cfg)

    def arbitrate(self, inputs, actual):
        """Check visible grants and conflicts using the banks DMA could request."""
        valid = inputs["dm_req_i"]
        dma_banks = []
        for queue in self.channels:
            dma_banks.append({((row >> 10) * 2 + (row & 1))
                              for bd in queue
                              if (bd.acquired or bd.acquire is None or
                                  bd.acquire.eligible(self.locks.locks[bd.acquire.n]))
                              for row, _, _ in bd.rows})
        cfg_bank = None
        if self.cfg_wait and self.config[0] is None:
            index = self.cfg_wait[1]
            cfg_bank = 2 * (index >> 12) + ((index >> 2) & 1)
        new, winners = [0] * 12, [None] * 4
        self.conf = self.conf_possible = 0
        for bank, prior in enumerate(self.winners):
            if prior is not None:
                req = valid[prior]
                if req["commit"] and req["ctag"] == self.prev_req[prior]["tag"]:
                    self.ptr[bank] = prior + 1
        if not self.stopped():
            for bank in range(4):
                requests = {i: (3 if req["wide"] else 1 << (req["addr"] & 1))
                            for i, req in enumerate(valid) if req["req"] and req["addr"] >> 10 == bank}
                dma = [sum((2 * bank + h in banks) << h for h in range(2)) for banks in dma_banks]
                cfg_here = cfg_bank is not None and cfg_bank // 2 == bank
                cfg_mask = (1 << (cfg_bank & 1)) if cfg_here else 0
                for half in range(2):
                    flag = 1 << half
                    count = sum(bool(mask & flag) for mask in requests.values()) + bool(cfg_mask & flag)
                    self.conf |= (count >= 2) << (2 * bank + half)
                    self.conf_possible |= (count + sum(bool(mask & flag) for mask in dma) >= 2) << (2 * bank + half)
                potential = 0
                for mask in dma:
                    potential |= mask
                forced = cfg_here and self.cfg_age == 16
                occupied = cfg_mask if forced else 0
                exact = self.ptr[bank] is not None or len(requests) <= 1
                order = sorted(requests, key=lambda i: (i - (self.ptr[bank] or 0)) % 16)
                if exact and not any(mask & potential for mask in requests.values()):
                    for i in order:
                        mask = requests[i]
                        if mask & occupied or (occupied and mask == 3):
                            continue
                        if not occupied:
                            winners[bank] = i
                        occupied |= mask
                        new[i] = 1
                elif not potential and not forced and requests and len(requests) == 2 and set(requests.values()) == {1, 2}:
                    for i in requests:
                        new[i] = 1
                    occupied = 3
                else:
                    for i in requests:
                        new[i] = None
                        occupied |= requests[i]
                if potential:
                    self.ptr[bank] = None
                if cfg_here:
                    if forced or not ((occupied | potential) & cfg_mask):
                        self.config[0] = self.tick + 3, 0
                        self.cfg_access = self.tick + 1, self.cfg_wait
                    else:
                        if not potential & cfg_mask and any(new[i] is None for i in requests):
                            self.cfg_probe = (cfg_mask, requests)
                        self.cfg_age += 1
        self.winners = winners
        self.grants = new

    def resolve_cfg(self, actual):
        if self.cfg_probe is None:
            return
        mask, requests = self.cfg_probe
        if not any(bank & mask and actual["dm_rsp_o"][lane]["gnt"] for lane, bank in requests.items()):
            self.config[0] = self.tick + 2, 0
            self.cfg_access = self.tick, self.cfg_wait
        self.cfg_probe = None

    def handoff(self, c):
        """A core grant can expose a hidden S2MM release before BD_DONE."""
        if not self.channels[c]:
            return None
        bd = self.channels[c][0]
        op = bd.release
        if (op is None or bd.release_seen is not None or not self.transferred(c, bd)
                or self.tick < bd.last_at + 5):
            return None
        value = (self.locks.locks[op.n] + op.v) % 64
        candidates = [(i, p) for i, p in self.lock_requests.items()
                      if p.n == op.n and p.eligible(value) and not p.eligible(self.locks.locks[op.n])
                      and not bit(self.locks.done, i)]
        return min(candidates, key=lambda pair: (pair[0] - c - 5) % 9, default=None)

    def apply_lock(self, lane, op):
        value = self.locks.locks[op.n]
        assert op.eligible(value), f"MEM_LOCKED lane {lane}: acquire of lock {op.n} at value {value}"
        if not op.op:
            wraps, value = divmod(value + op.v, 64)
            self.locks.ovf |= (wraps > 0) << op.n
            self.locks.unf |= (wraps < 0) << op.n
        elif op.v < 0:
            value += op.v
        self.locks.locks[op.n] = value
        self.locks.first[op.n] = (lane + 1) % 9

    def acquire(self, c, bd):
        if bd.acquired:
            return
        bd.acquired = True
        if bd.acquire:
            op = bd.acquire
            assert op.eligible(self.lock_history[0][op.n]), (
                f"CHCT_NO_EARLY DMA{c}: access before acquire of lock {op.n}")
            self.apply_lock(c + 4, op)

    def memory_edge(self, inputs, actual):
        reads = [{} for _ in range(12)]
        for lane, (past, current, response) in enumerate(zip(self.prev_req, inputs["dm_req_i"], actual["dm_rsp_o"])):
            if not (response["gnt"] and current["commit"] and current["ctag"] == past["tag"]):
                continue
            base = (past["addr"] & ~1) * 4
            lanes = range(8) if past["wide"] else range((past["addr"] & 1) * 4, (past["addr"] & 1) * 4 + 4)
            if past["we"]:
                for word in lanes:
                    if bit(past["wmask"], word):
                        self.store(base + word, (past["wdata"] >> (word * 32)) & MASK32)
            else:
                data = [self.memory.get(base + word) for word in lanes]
                assert all(word is not None for word in data), (
                    f"MEM_UNINITIALIZED: core lane {lane}, line {base * 4:#06x}")
                value = sum(word << (32 * k) for k, word in zip(lanes, data))
                reads[lane] = dict(rvalid=1, rtag=past["tag"], rdata=value)
                if not past["wide"]:
                    mask = ((1 << 128) - 1) << (128 * (past["addr"] & 1))
                    # The shared driver does not accept a mask inside a scalar field.
                    self.partial[lane] = mask, value
                    reads[lane]["rdata"] = None
        self.reads = reads

    def load_task(self, c, task, coordinates):
        if self.control[c] & 0x30018:
            self.errors[c] = self.tick + 1
            return
        transfers = list(expand(self.bds, task.bd, task.repeat, coordinates, c))
        if not transfers:
            # The isolated invalid-BD test sees the load result on START_TASK.
            self.cur_bd[c] = task.bd
            self.errors[c] = self.tick + 2
            return
        for bd in transfers:
            if bd.acquire is None:
                bd.first_read = self.tick + 3
        self.channels[c].extend(transfers)
        cid = (self.control[c] >> 8) & 255
        word = odd_parity(coordinates | ((c & 1) << 9) | ((c >= 2) << 8) | cid)
        self.token_words[c].append(word if task.token else None)

    def dma_edge(self, inputs, actual):
        if self.push and self.push[0] == self.tick:
            _, c, task = self.push
            self.starts[c].append((self.tick + 2, task))
            self.push = None
        coordinates = (inputs["col_i"] << 21) | (inputs["row_i"] << 16)
        stalls = []
        for c, event in enumerate(actual["dma_evt_o"]):
            if self.starts[c]:
                due, task = self.starts[c][0]
                if event["start_task"]:
                    assert self.tick >= due, "CHCT_TAKE: task started before enqueue"
                    self.starts[c].popleft()
                    self.load_task(c, task, coordinates)
            if c < 2:
                word, ready = inputs["s2mm_i"][c], bit(actual["s2mm_ready_o"], c)
                if ready:
                    bd = self.receive(c)
                    assert bd is not None, "S2DP_READY: ready without a descriptor"
                    self.acquire(c, bd)
                    if word["tvalid"]:
                        self.count[c] = len(bd.payload) + 1
                        bd.payload.append(word["tdata"])
                        bd.last_at = self.tick
                stalls.append(int(ready and not word["tvalid"]))
            else:
                got = actual["mm2s_o"][c - 2]
                ready = bit(inputs["mm2s_ready_i"], c - 2)
                bd = self.send(c)
                held = self.held[c - 2]
                expect = self.expected_stream(c, got)
                if held is not None:
                    assert got["tdata"] == self.held_payload[c - 2], "HS_HOLD: changed MM2S data"
                elif got["tvalid"] and expect["tdata"] is None:
                    assert got["tdata"] in self.read_candidates(bd), "DMAE_COPY: no matching memory version"
                self.held[c - 2] = expect if got["tvalid"] and not ready else None
                self.held_payload[c - 2] = got["tdata"] if got["tvalid"] and not ready else None
                if bd is not None and bd.acquire is not None and bd.first_read is None:
                    op = bd.acquire
                    if op.eligible(self.locks.locks[op.n]):
                        bd.first_read = self.tick
                if got["tvalid"]:
                    assert bd is not None, "DMAE_COPY: stream word without a descriptor"
                    self.acquire(c, bd)
                    if ready:
                        bd.sent += 1
                        bd.last_at = self.tick
                stalls.append(int(got["tvalid"] and not ready))
            handoff = self.handoff(c) if c < 2 else None
            if handoff and bit(actual["lk_gnt_o"], handoff[0]):
                bd = self.channels[c][0]
                bd.release_seen = self.tick
                self.apply_lock(c + 4, bd.release)
                lane, op = handoff
                self.apply_lock(lane, op)
                self.locks.done |= 1 << lane
            if event["bd_done"]:
                bd = self.channels[c].popleft()
                self.cur_bd[c] = bd.bd
                if bd.release and bd.release_seen is None:
                    self.apply_lock(c + 4, bd.release)
                if c < 2:
                    for index, word in zip(bd.words, bd.payload):
                        self.store(index, word)
                if bd.final:
                    self.tokens[c] = self.token_words[c].popleft()
            queued = self.starts[c] and self.starts[c][0][0] <= self.tick + 1
            self.token_stall[c] = int(self.tokens[c] is not None and bool(queued))
            if self.tokens[c] is not None and bit(inputs["tok_ready_i"], c):
                self.tokens[c] = None
        self.stream_stall = stalls

    def step(self, inputs, actual):
        if self.defined:
            conf = actual["conf_o"]
            assert conf & self.conf == self.conf and conf & ~self.conf_possible == 0, (
                f"DMARB_CONF: {conf:#x} outside [{self.conf:#x}, {self.conf_possible:#x}]")
            for lane, (mask, want) in self.partial.items():
                got = actual["dm_rsp_o"][lane]["rdata"] & mask
                assert got == want, f"DMARB_RD lane {lane}: expected {want:#x}, got {got:#x}"
        self.partial = {}
        if not inputs["rst_n"]:
            self.reset()
            self.cfg_access = self.push = None
        elif self.defined:
            self.memory_edge(inputs, actual)
            self.resolve_cfg(actual)
            if self.cfg_access and self.cfg_access[0] == self.tick:
                _, (we, index, value) = self.cfg_access
                if we:
                    self.store(index, value)
                else:
                    due, _ = self.config[0]
                    assert index in self.memory, f"MEM_UNINITIALIZED: config read at {index * 4:#06x}"
                    self.config[0] = due, self.memory[index]
                self.cfg_access = None
            if self.zero_busy() and self.tick - self.zero_start >= 2:
                row = self.tick - self.zero_start - 2
                for b in range(4):
                    start = b * 4096 + 8 * row
                    for word in range(start, start + 8):
                        self.store(word, 0)
            self.dma_edge(inputs, actual)
            self.configuration(inputs, actual)
            self.arbitrate(inputs, actual)
            self.prev_req = inputs["dm_req_i"]
        self.tick += 1
