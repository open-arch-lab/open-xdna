"""Pin-level DMA software, responders, and stimulus."""

from collections import deque
import random

from dma_engine_model import BD_BASE, COUNT, STATUS, WORD, addresses, axis, bit, ctrl, signed7

EXCLUDED = {}
BD_HOLES = [BD_BASE + 32 * n + 24 for n in range(16)]
CFG_HOLES = [0x1D200, 0x1DE20, 0x1DF08, 0x1DF28]
FAST, RANDOM, SLOW = range(3)


def memory_word(address):
    return ((address ^ 0x531A) * 0x9E3779B1 ^ 0xA7F31D42) & WORD


class Memory:
    """Each requester has ordered completions and independent arbitration delay."""

    def __init__(self, rng):
        self.rng = rng
        self.reset()

    def reset(self):
        self.due = [deque() for _ in range(4)]
        self.words = {}
        self.wait = [None] * 4
        self.tickets = [(None, None)] * 4

    def drive(self, requests, tick, speeds, enabled):
        result = []
        for c, req in enumerate(requests):
            queue = self.due[c]
            rsp = {}
            enqueued = completed = None
            if queue and queue[0][0] == tick:
                _, completed, old = queue.popleft()
                row = old["addr"] << 2
                if c < 2:
                    for lane in range(4):
                        if bit(old["wmask"], lane):
                            self.words[row + lane] = (old["wdata"] >> (32 * lane)) & WORD
                    rsp["wdone"] = 1
                else:
                    rsp["rvalid"] = 1
                    rsp["rdata"] = sum(self.words.get(row + i, memory_word(row + i)) << (32 * i)
                                        for i in range(4))
            if req["req"] and enabled[c]:
                speed = speeds[c]
                if self.wait[c] is None:
                    self.wait[c] = tick + (0, self.rng.randrange(7), 25)[speed]
                if tick >= self.wait[c] and (not queue or queue[-1][0] < tick + 8):
                    rsp["gnt"] = 1
                    delay = (1 + (c >= 2), self.rng.randint(1, 8), 8)[speed]
                    due = max(tick + delay, queue[-1][0] + 1 if queue else 0)
                    enqueued = tick
                    queue.append((due, enqueued, req.copy()))
                    self.wait[c] = None
            else:
                self.wait[c] = None
            self.tickets[c] = enqueued, completed
            result.append(rsp)
        return result


class Locks:
    """LOCK_OP_RESULT and LOCK_ONCE, including response after withdrawal."""

    def __init__(self, rng):
        self.rng = rng
        self.reset()

    def reset(self):
        self.values = [0] * 16
        self.executed = self.gnt = self.pend = 0
        self.wait = [None] * 4

    def drive(self, reqs, tick, speeds, enabled):
        result = self.gnt, self.pend
        self.gnt = 0
        self.pend = sum(req["req"] << c for c, req in enumerate(reqs))
        self.executed &= self.pend
        used = set()
        for c, req in enumerate(reqs):
            if not req["req"]:
                self.wait[c] = None
                continue
            if bit(self.executed, c):
                continue
            number, value = req["id"], signed7(req["val"])
            if self.wait[c] is None:
                delay = (0, self.rng.randrange(6) if req["op"] else 0,
                         32 if req["op"] else 0)[speeds[c]]
                self.wait[c] = tick + delay
            available = self.values[number]
            if number in used or tick < self.wait[c] or req["op"] and not enabled[c]:
                continue
            if req["op"] and (available != value if value >= 0 else available < -value):
                continue
            used.add(number)
            if not req["op"] or value < 0:
                self.values[number] = (available + value) & 63
            self.gnt |= 1 << c
            self.executed |= 1 << c
        return result


class Streams:
    """Choose offers before observing handshake; hold the complete stalled word."""

    def __init__(self, rng):
        self.rng = rng
        self.reset()

    def reset(self):
        self.words = [deque(), deque()]
        self.held = [None, None]

    def drive(self, tick, speeds, enabled):
        words = []
        for c, queue in enumerate(self.words):
            if self.held[c] is None and queue and enabled[c] and ready(self.rng, tick, speeds[c]):
                self.held[c] = queue[0]
            words.append(self.held[c] or {})
        return words

    def take(self, bits):
        for c, word in enumerate(self.held):
            if word is not None and bit(bits, c):
                self.words[c].popleft()
                self.held[c] = None


def ready(rng, tick, speed):
    if speed == FAST:
        return True
    if speed == RANDOM:
        return rng.randrange(4) != 0
    return tick % 43 >= 30


class Pins:
    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.memory = Memory(rng)
        self.locks = Locks(rng)
        self.stream = Streams(rng)
        self.mem_speed = [FAST] * 4
        self.lock_speed = [FAST] * 4
        self.stream_speed = [FAST] * 4
        self.token_speed = [FAST] * 4
        self.mem_on = [True] * 4
        self.lock_on = [True] * 4
        self.stream_on = [True] * 4
        self.token_on = [True] * 4
        self.xyz = getattr(ports, "dma_coordinates", (0, 0))
        self.tick = 0
        self.done = [0] * 4
        self.token_count = [0] * 4
        self.mix_interval = 0
        self.previous = getattr(ports, "dma_pins", None)
        ports.dma_pins = self

    def cycle(self, **cfg):
        rst = cfg.get("rst_n", 1)
        if self.mix_interval and self.tick % self.mix_interval == 0:
            for speeds in (self.mem_speed, self.lock_speed, self.stream_speed, self.token_speed):
                speeds[:] = [self.rng.choice((FAST, FAST, RANDOM, RANDOM, SLOW)) for _ in range(4)]
        if self.tick:
            now = self.ports.now()
            responses = self.memory.drive(now["mem_req_o"], self.tick, self.mem_speed, self.mem_on)
            gnt, pend = self.locks.drive(now["lk_req_o"], self.tick, self.lock_speed, self.lock_on)
            self.ports.dma_mem_tickets = self.memory.tickets.copy()
        elif self.previous is not None:
            previous = self.previous
            now = self.ports.now()
            responses = previous.memory.drive(now["mem_req_o"], previous.tick, previous.mem_speed, previous.mem_on)
            gnt, pend = previous.locks.drive(now["lk_req_o"], previous.tick, previous.lock_speed, previous.lock_on)
            self.ports.dma_mem_tickets = previous.memory.tickets.copy()
            self.previous = None
        else:
            responses, gnt, pend = [{}, {}, {}, {}], 0, 0
            self.ports.dma_mem_tickets = None
        if self.mix_interval:
            for c, response in enumerate(responses):
                ignored = "rvalid" if c < 2 else "wdone"
                response[ignored] = int((self.tick + c) % 7 == 0)
                if c < 2 or not response.get("rvalid"):
                    response["rdata"] = memory_word(self.tick + c) << 37
        col, row = self.xyz
        self.ports.dma_coordinates = self.xyz
        words = self.stream.drive(self.tick, self.stream_speed, self.stream_on)
        self.ports.dma_offers = self.stream.held.copy()
        mready = sum((self.stream_on[c] and ready(self.rng, self.tick, self.stream_speed[c])) << (c - 2)
                     for c in (2, 3))
        tready = sum((self.token_on[c] and ready(self.rng, self.tick, self.token_speed[c])) << c
                     for c in range(4))
        out = yield self.ports.idle(col_i=col, row_i=row, s2mm_i=[dict(tvalid=0, tlast=0, tdata=0) | w for w in words],
                                   mm2s_ready_i=mready,
                                   tok_ready_i=tready, mem_rsp_i=[dict(gnt=0, wdone=0, rvalid=0, rdata=0) | r
                                                                  for r in responses], lk_gnt_i=gnt,
                                   lk_pend_i=pend, **cfg)
        if rst:
            self.stream.take(out["s2mm_ready_o"])
            for c, event in enumerate(out["evt_o"]):
                self.done[c] += event["task_done"]
                self.token_count[c] += out["tok_o"][c]["tvalid"] and bit(tready, c)
        else:
            self.memory.reset()
            self.locks.reset()
            self.stream.reset()
        self.tick += 1
        self.last = out
        return out

    def idle(self, cycles):
        for _ in range(cycles):
            yield from self.cycle()

    def cfg(self, address, data=None):
        port = 1 if address >= 0x1D200 else 0
        for _ in range(6):
            out = yield from self.cycle(cfg_req_i=1 << port, cfg_addr_i=address,
                                        cfg_we_i=int(data is not None), cfg_wdata_i=data or 0)
            if bit(out["cfg_ack_o"], port):
                return out["cfg_rdata_o"][port]
        raise AssertionError(f"CFG_ACK: no response for {address:#x}")

    def bd(self, number, words):
        for index, word in enumerate(words):
            yield from self.cfg(BD_BASE + 32 * number + 4 * index, word)

    def start(self, channel, number, repeat=0, token=True):
        yield from self.cfg(ctrl(channel) + 4, (int(token) << 31) | (repeat << 16) | number)

    def await_tasks(self, done, tokens, limit=1400):
        for _ in range(limit):
            if self.done == done and self.token_count == tokens:
                return
            yield from self.cycle()
        raise AssertionError(f"DMAE_SEQ: expected completions {done}/{tokens}, "
                             f"got {self.done}/{self.token_count}")

    def quiet(self, channels=range(4)):
        for c in channels:
            status = yield from self.cfg(STATUS[c])
            assert status & ((7 << 20) | (1 << 19) | 3) == 0, f"ch{c} not idle: {status:#x}"
            if c < 2:
                yield from self.cfg(COUNT[c])

    def send(self, channel, count):
        words = [axis(self.rng.getrandbits(32), k == count - 1) for k in range(count)]
        self.stream.words[channel].extend(words)
        return [word["tdata"] for word in words]


def descriptor(base, length, *, steps=(1, 1, 1), wraps=(0, 0), iterate=(0, 0, 1),
               header=None, last=True, chain=None, acquire=None, release=None, valid=True):
    s0, s1, s2 = (step - 1 for step in steps)
    cur, wrap, stride = iterate
    flags = (int(not last) << 31) | (int(valid) << 25)
    if chain is not None:
        flags |= (chain << 27) | (1 << 26)
    if acquire is not None:
        number, value = acquire
        flags |= (1 << 12) | ((value & 127) << 5) | number
    if release is not None:
        number, value = release
        flags |= ((value & 127) << 18) | (number << 13)
    packet = 0
    if header is not None:
        packet = (1 << 30) | (header[0] << 24) | (header[1] << 19) | (header[2] << 16)
    return ((base << 14) | length, packet, (s1 << 13) | s0, (wraps[1] << 21) | (wraps[0] << 13) | s2,
            (cur << 19) | (wrap << 13) | (stride - 1), flags)


def smoke(ports, rng):
    pins = Pins(ports, rng)
    yield from pins.cycle(rst_n=0)
    pins.xyz = rng.randrange(1, 128), rng.randrange(1, 32)
    yield from pins.cfg(ctrl(0), 0x2B00)
    yield from pins.bd(0, descriptor(10, 1))
    pins.send(0, 1)
    yield from pins.start(0, 0)
    yield from pins.idle(24)
    yield from pins.cfg(0x1DF18)
    return pins


def typical(ports, rng, speed):
    pins = Pins(ports, rng)
    yield from pins.cycle(rst_n=0)
    pins.xyz = rng.randrange(128), rng.randrange(32)
    pins.mem_speed = pins.lock_speed = pins.stream_speed = pins.token_speed = [speed] * 4
    for c in range(4):
        yield from pins.cfg(ctrl(c), (0x24 + 13 * c) << 8)
        yield from pins.bd(2 * c, descriptor(0x100 + 0x200 * c, 9, steps=(2, 13, 31),
                                            wraps=(3, 2), iterate=(1, 2, 24), chain=2 * c + 1,
                                            header=(c + 17, c + 3, 5) if c >= 2 else None,
                                            last=False, acquire=(c, 0), release=(c, 1)))
        yield from pins.bd(2 * c + 1, descriptor(0x180 + 0x200 * c, 7, steps=(1, 11, 29),
                                                wraps=(5, 0), acquire=(c, -1)))
        if c < 2:
            pins.send(c, 32)
    for c in range(4):
        yield from pins.start(c, 2 * c, repeat=1)
    yield from pins.await_tasks([1] * 4, [1] * 4)
    yield from pins.quiet()
    for c in range(4):
        yield from pins.cfg(0x1D010 + 64 * c)
    return pins


def ordinary_wave(pins, wave, interrupt=False):
    rng = pins.rng
    target_done, target_token = pins.done.copy(), pins.token_count.copy()
    order = list(range(4))
    rng.shuffle(order)
    plans = []
    budget = 600
    for c in order:
        count = rng.choices((1, 2), (2, 3))[0]
        lengths = [rng.randint(1, 20) for _ in range(count)]
        if wave % 11 == 0 and c == order[0]:
            lengths[0] = rng.randint(65, 103)
        number = 4 * c + rng.randrange(3)
        base = 0x100 + c * 0x700
        repeat = rng.randrange(3)
        tasks = rng.choice((1, 2, 3))
        token_first = bool(rng.getrandbits(1)) if tasks > 1 else True
        yield from pins.cfg(ctrl(c), rng.randrange(256) << 8)
        for k, length in enumerate(lengths):
            offset = rng.randrange(0x80)
            # The wrap/stride combinations exercise overlapping as well as distinct segments.
            steps = tuple(rng.choice((1, 1, 1, 2, 4, 7, 13)) for _ in range(3))
            wraps = rng.choice((0, 0, 1, 2, 3, 5)), rng.choice((0, 1, 2, 4))
            wrap = rng.randrange(4)
            lock = 2 * c + k
            acq = (lock, rng.choice((0, 3, -1, -3))) if rng.randrange(3) else None
            if acq:
                pins.locks.values[lock] = 0 if acq[1] < 0 else acq[1]
                if acq[1] < 0:
                    pins.locks.values[lock] = min(63, -acq[1] * (tasks * (repeat + 1) + 1))
            rel = None
            if rng.choice((True, False)):
                # Keep independent locks for arbitrary signed releases and acquisitions.
                rel = 8 + lock, rng.choice((-64, -3, -1, 1, 2, 63))
            header = None
            if c >= 2 and rng.randrange(2):
                header = (rng.randrange(64), rng.randrange(32), rng.randrange(8))
            last = bool(rng.getrandbits(1)) if k + 1 < count else True
            if c >= 2 and k and not last:
                header = None
            words = descriptor(base + offset, length, steps=steps, wraps=wraps,
                               iterate=(rng.randrange(4), wrap, rng.randrange(1, 33)),
                               header=header, last=last, chain=number + k + 1 if k + 1 < count else None,
                               acquire=acq, release=rel)
            yield from pins.bd(number + k, words)
        if c < 2:
            pins.send(c, sum(lengths) * (repeat + 1) * tasks)
        plans.append((c, number, repeat, tasks, token_first))
        budget = max(budget, 600 + 56 * sum(lengths) * (repeat + 1) * tasks)

    for c, number, repeat, tasks, token_first in plans:
        for k in range(tasks):
            token = token_first ^ bool(k & 1)
            target_done[c] += 1
            target_token[c] += token
            yield from pins.start(c, number, repeat, token)
    if interrupt:
        yield from pins.idle(rng.randrange(2, 133))
        yield from pins.cycle(rst_n=0)
        pins.xyz = rng.randrange(128), rng.randrange(32)
    else:
        yield from pins.await_tasks(target_done, target_token, limit=budget)
        yield from pins.quiet()


def random_trace(ports, rng):
    yield from soft_reset(ports, rng.choice(("moving", "lock", "memory", "token")), rng)
    pins = Pins(ports, rng)
    yield from pins.cycle(rst_n=0)
    pins.xyz = rng.randrange(128), rng.randrange(32)
    pins.mix_interval = 229
    wave = 0
    while pins.tick < 5000 or wave < 3:
        yield from ordinary_wave(pins, wave, pins.tick < 4200 and (wave % 5 == 1 or rng.randrange(9) == 0))
        wave += 1


TIMING_CASES = {
    "lock_wide_long": (True, 4, 12, (8, 0)),
    "lock_wide_eight": (True, 4, 8, (8, 2)),
    "lock_wide_four": (True, 4, 4, (8, 5)),
    "lock_narrow": (True, 1, 12, (8, 8)),
    "wide": (False, 4, 12, (0, 0)),
    "narrow": (False, 1, 8, (2, 2)),
}


def stream_valid(out, c):
    return bit(out["s2mm_ready_o"], c) if c < 2 else out["mm2s_o"][c - 2]["tvalid"]


def timing(ports, c, name):
    pins = Pins(ports, random.Random(c + 71))
    yield from pins.cycle(rst_n=0)
    pins.xyz = 27, 11
    first = name in ("first_lock", "first_plain")
    if first:
        lock, width, length, gap = name == "first_lock", 4, 4, None
    else:
        lock, width, length, gaps = TIMING_CASES[name]
        gap = gaps[c >= 2]
    kwargs = dict(steps=(1 if width == 4 else 2, 1, 1),
                  acquire=(c, -1) if lock else None, release=(c, 1) if lock else None)
    pins.locks.values[c] = int(lock)
    yield from pins.bd(0, descriptor(0x100, length, chain=None if first else 1, **kwargs))
    if not first:
        yield from pins.bd(1, descriptor(0x200, length, **kwargs))
    total = length * (1 if first else 2)
    if c < 2:
        pins.send(c, total)
    yield from pins.start(c, 0)
    enqueue = pins.tick - 1
    words = []
    while len(words) < total and pins.tick - enqueue < total + 90:
        out = yield from pins.cycle()
        if stream_valid(out, c):
            words.append(pins.tick - 1)
    assert len(words) == total, f"DMAE_TIMING ch{c} {name}: only {len(words)} of {total} words"
    if first:
        expect = (4 if c < 2 else 8) + (2 if lock else 0)
        assert words[0] - enqueue == expect, (f"DMAE_TIMING ch{c} {name}: first word at "
                                               f"{words[0] - enqueue}, expected {expect}")
    else:
        got = words[length] - words[length - 1] - 1
        assert got == gap, f"DMAE_TIMING ch{c} {name}: BD gap {got}, expected {gap}"
    done = [int(i == c) for i in range(4)]
    yield from pins.await_tasks(done, done)
    yield from pins.quiet([c])


def wait_until(pins, condition, label, limit=160):
    for _ in range(limit):
        out = yield from pins.cycle()
        if condition(out):
            return out
    raise AssertionError(f"{label}: condition did not occur")


def invalid_case(ports, mode):
    pins = Pins(ports, random.Random(22))
    yield from pins.cycle(rst_n=0)
    if mode in ("invalid", "zero", "open_packet"):
        c = 2 if mode == "open_packet" else 0
        if mode == "open_packet":
            yield from pins.bd(0, descriptor(0x2D0, 3, header=(27, 3, 5), last=False, chain=1))
            yield from pins.bd(1, descriptor(0, 1, valid=False))
        else:
            yield from pins.bd(0, descriptor(0x50, 0 if mode == "zero" else 4, valid=mode == "zero"))
    else:
        c, control = mode
        yield from pins.cfg(ctrl(c), control)
        yield from pins.bd(0, descriptor(0x380, 4))
    yield from pins.start(c, 0)
    yield from wait_until(pins, lambda o: bit(o["err_o"], c), f"ch{c} abort")
    yield from pins.idle(27)
    value = yield from pins.cfg(STATUS[c])
    assert (value & 0x803) == 0x803, f"expected BD error on ch{c}: {value:#x}"
    yield from pins.start(c, 0)
    yield from pins.idle(15)
    value = yield from pins.cfg(STATUS[c])
    assert (value & 0x780803) == 0x180803, f"expected one task retained after abort: {value:#x}"


def soft_reset(ports, reason, rng=None):
    pins = Pins(ports, rng or random.Random(41))
    yield from pins.cycle(rst_n=0)
    pins.xyz = 17, 23
    c = 0 if reason in ("moving", "write") else 2
    yield from pins.bd(0, descriptor(0x520, 20 if reason != "token" else 1,
                                     header=(4, 22, 3) if c == 2 else None,
                                     acquire=(3, 0) if reason == "lock" else None))
    if c == 0:
        pins.send(c, 20)
    if reason == "lock":
        pins.lock_on[c] = False
    if reason == "token":
        pins.token_on[c] = False
    if reason in ("memory", "write"):
        pins.mem_speed[c] = SLOW
    if reason == "packet":
        pins.stream_on[c] = False
    yield from pins.start(c, 0)
    if reason == "moving":
        yield from wait_until(pins, lambda o: bit(o["s2mm_ready_o"], c), reason)
        yield from pins.idle(pins.rng.randint(1, 4))
    elif reason == "lock":
        yield from wait_until(pins, lambda o: o["lk_req_o"][c]["req"], reason)
        # The lock executes in the soft-reset request cycle and responds one cycle later.
    elif reason in ("memory", "write"):
        yield from wait_until(pins, lambda o: o["mem_req_o"][c]["req"], reason)
        while not pins.memory.due[c]:
            yield from pins.cycle()
    elif reason == "packet":
        yield from wait_until(pins, lambda o: o["mm2s_o"][0]["tvalid"], reason)
    else:
        yield from wait_until(pins, lambda o: o["tok_o"][c]["tvalid"], reason)
    ctrl_pins = dict(cfg_req_i=2, cfg_addr_i=ctrl(c), cfg_we_i=1, cfg_wdata_i=2)
    if reason == "lock":
        yield from pins.cycle(**ctrl_pins)
        pins.lock_on[c] = True
        out = yield from pins.cycle(**ctrl_pins)
        assert out["cfg_ack_o"] == 2
    else:
        yield from pins.cfg(ctrl(c), 2)
    yield from pins.idle(pins.rng.randint(2, 11))
    pins.token_on[c] = True
    pins.stream_on[c] = True
    pins.mem_speed[c] = FAST
    if c < 2:
        # A pending source offer belongs to the interface, even across a channel reset.
        held = pins.stream.held[c]
        pins.stream.words[c].clear()
        if held is not None:
            pins.stream.words[c].append(held)
    for _ in range(25):
        status = yield from pins.cfg(STATUS[c])
        if status & 0x80003 == 0:
            break
    else:
        raise AssertionError(f"CHCT_RST_END ch{c}: status {status:#x}")
    for n in range(6):
        yield from pins.cfg(BD_BASE + 4 * n)
    yield from pins.cfg(ctrl(c), 0xCF00)
    yield from pins.bd(0, descriptor(0x540, 5))
    if c < 2:
        pins.send(c, 5 - len(pins.stream.words[c]))
    done, tokens = pins.done.copy(), pins.token_count.copy()
    done[c] += 1
    tokens[c] += 1
    yield from pins.start(c, 0)
    yield from pins.await_tasks(done, tokens)
    yield from pins.quiet([c])


def stall_condition(out, c, reason):
    if reason == "memory":
        return bool(out["mem_req_o"][c]["req"])
    if reason == "lock":
        return bool(out["lk_req_o"][c]["req"])
    if reason == "output":
        return bool(out["mm2s_o"][c - 2]["tvalid"])
    if reason == "input":
        return bool(bit(out["s2mm_ready_o"], c))
    if reason == "token":
        return bool(out["tok_o"][c]["tvalid"])
    return bool(bit(out["err_o"], c))


BLOCKED_CHANNEL = dict(memory=2, lock=0, output=3, input=1, token=2, error=3)


def independent(ports, reason):
    pins = Pins(ports, random.Random(11))
    c = BLOCKED_CHANNEL[reason]
    yield from pins.cycle(rst_n=0)
    for i in range(4):
        bd = descriptor(0xB00 + 0x40 * i, 5, valid=i != c or reason != "error",
                        acquire=(7, 0) if i == c and reason == "lock" else None)
        yield from pins.bd(i, bd)
        if i < 2:
            pins.send(i, 5)
    if reason == "memory":
        pins.mem_on[c] = False
    if reason == "lock":
        pins.lock_on[c] = False
    if reason in ("input", "output"):
        pins.stream_on[c] = False
    if reason == "token":
        pins.token_on[c] = False
    yield from pins.start(c, c)
    yield from wait_until(pins, lambda o: stall_condition(o, c, reason), reason)
    if reason == "token":
        yield from pins.start(c, c)
    for i in range(4):
        if i != c:
            yield from pins.start(i, i)
    yield from pins.await_tasks([int(i != c or reason == "token") for i in range(4)],
                                [int(i != c) for i in range(4)])
    assert stall_condition(pins.last, c, reason), f"DMAE_INDEP: ch{c} ceased to be blocked by {reason}"
    yield from pins.quiet([i for i in range(4) if i != c])
    if reason == "error":
        return
    pins.mem_on[c] = pins.lock_on[c] = pins.stream_on[c] = pins.token_on[c] = True
    counts = [2 if i == c and reason == "token" else 1 for i in range(4)]
    yield from pins.await_tasks(counts, counts)
    yield from pins.quiet()


def pingpong(ports):
    pins = Pins(ports, random.Random(89))
    yield from pins.cycle(rst_n=0)
    bases = [0x400, 0x480]
    for n, addr in enumerate(bases):
        yield from pins.bd(n, descriptor(addr, 8, acquire=(0, -1), release=(1, 1)))
    for turn in range(40):
        n = turn % 2
        expect = pins.send(0, 8)
        assert pins.locks.values[:2] == [0, 0]
        yield from pins.start(0, n)
        yield from wait_until(pins, lambda out: out["lk_req_o"][0]["req"], "ping-pong acquire")
        pins.locks.values[0] += 1
        yield from pins.await_tasks([turn + 1, 0, 0, 0], [turn + 1, 0, 0, 0])
        assert pins.locks.values[:2] == [0, 1], "core cannot reacquire the DMA buffer"
        pins.locks.values[1] -= 1
        got = [pins.memory.words.get(bases[n] + i) for i in range(8)]
        assert got == expect, f"DMAE_COPY: core read of ping-pong BD{n} returned {got}"
        if turn == 0:
            bases[0] = 0x4C0
            yield from pins.bd(0, descriptor(bases[0], 8, acquire=(0, -1), release=(1, 1)))
    yield from pins.quiet([0])


def overflow(ports):
    pins = Pins(ports, random.Random(27))
    yield from pins.cycle(rst_n=0)
    yield from pins.bd(0, descriptor(0x650, 1, acquire=(0, 0)))
    pins.lock_on[0] = False
    pins.send(0, 5)
    yield from pins.start(0, 0)
    yield from wait_until(pins, lambda o: o["lk_req_o"][0]["req"], "queue fill")
    for n in range(5):
        yield from pins.start(0, 0, token=n % 2 == 0)
    status = yield from pins.cfg(STATUS[0])
    assert (status >> 18) & 31 == 19, f"expected full queue and overflow: {status:#x}"
    yield from pins.cfg(STATUS[0], 1 << 18)
    pins.lock_on[0] = True
    yield from pins.await_tasks([5, 0, 0, 0], [3, 0, 0, 0])
    yield from pins.quiet([0])


def configuration(ports, name):
    pins = Pins(ports, random.Random(6))
    yield from pins.cycle(rst_n=0)
    if name == "registers":
        for address in BD_HOLES + CFG_HOLES:
            yield from pins.cfg(address, WORD)
            yield from pins.cfg(address)
        for address in (BD_BASE, 0x1D1FC, 0x1D200, 0x1DFFC):
            yield from pins.cfg(address)
        yield from pins.cfg(BD_BASE, WORD)
        yield from pins.cfg(BD_BASE)
        yield from pins.cfg(BD_BASE)
        yield from pins.idle(5)
        yield from pins.cfg(ctrl(2), WORD)
        yield from pins.cfg(ctrl(2))
    elif name in ("wait", "abort_read"):
        yield from pins.bd(0, descriptor(0x310, 4))
        pins.send(0, 4)
        yield from pins.start(0, 0)
        access = dict(cfg_req_i=1, cfg_addr_i=BD_BASE, cfg_we_i=0)
        out = yield from pins.cycle(**access)
        assert out["cfg_ack_o"] == 0
        if name == "abort_read":
            out = yield from pins.cycle(rst_n=0)
            assert out["cfg_ack_o"] == 0, "CFG_ACK: the losing read should have been aborted"
            yield from pins.idle(6)
        else:
            out = yield from pins.cycle(**access)
            assert out["cfg_ack_o"] == 0, "BDST_ARB: expected one cycle of BD load contention"
            out = yield from pins.cycle(**access)
            assert out["cfg_ack_o"] == 1, "BDST_READ: expected the deferred read's ack"
            yield from pins.await_tasks([1, 0, 0, 0], [1, 0, 0, 0])
    elif name == "ack_in_reset":
        yield from pins.cfg(ctrl(0), 0x6B00)
        yield from pins.cycle(cfg_req_i=2, cfg_addr_i=ctrl(0))
        out = yield from pins.cycle(rst_n=0)
        assert out["cfg_ack_o"] == 2 and out["cfg_rdata_o"][1] == 0x6B00
        yield from pins.idle(4)
    else:
        access = dict(cfg_req_i=2, cfg_addr_i=ctrl(0), cfg_we_i=1, cfg_wdata_i=0x9A00)
        yield from pins.cycle(**access)
        yield from pins.cycle(**access)
        yield from pins.cycle(rst_n=0, **access)
        yield from pins.idle(5)


def handshakes(ports, c, blocked):
    pins = Pins(ports, random.Random(63))
    yield from pins.cycle(rst_n=0)
    yield from pins.bd(0, descriptor(0x700, 24))
    if c < 2 and blocked > 1:
        pins.send(c, 24)
        yield from pins.idle(blocked - 4)
    if c >= 2:
        pins.stream_on[c] = False
    pins.token_on[c] = False
    yield from pins.start(c, 0)
    if c < 2 and blocked == 1:
        yield from pins.idle(2)
        pins.send(c, 24)
    if c >= 2:
        yield from wait_until(pins, lambda out: out["mm2s_o"][c - 2]["tvalid"], "stream hold")
        yield from pins.idle(blocked - 1)
        pins.stream_on[c] = True
    yield from wait_until(pins, lambda out: out["tok_o"][c]["tvalid"], "token hold")
    if blocked > 1:
        if c < 2:
            pins.send(c, 24)
        yield from pins.start(c, 0)
    yield from pins.idle(blocked - 1)
    pins.token_on[c] = True
    done = [(1 + (blocked > 1)) if i == c else 0 for i in range(4)]
    yield from pins.await_tasks(done, done)
    yield from pins.quiet([c])


def address_edges(ports):
    pins = Pins(ports, random.Random(49))
    yield from pins.cycle(rst_n=0)
    for c in (0, 2):
        yield from pins.bd(c, descriptor(0x3FFB, 13, steps=(8192, 5, 8192),
                                        wraps=(2, 2), iterate=(63, 2, 8192), chain=c + 1))
        yield from pins.bd(c + 1, descriptor(0x3FFE, 9, wraps=(5, 2), iterate=(63, 0, 8192)))
        if c < 2:
            pins.send(c, 44)
        yield from pins.start(c, c, repeat=1)
    yield from pins.await_tasks([1, 0, 1, 0], [1, 0, 1, 0])
    yield from pins.quiet((0, 2))
    for c in range(4):
        yield from pins.cfg(BD_BASE + 32 * c + 16)


def change_control(ports):
    pins = Pins(ports, random.Random(97))
    yield from pins.cycle(rst_n=0)
    yield from pins.bd(0, descriptor(0x100, 2, acquire=(0, 0)))
    yield from pins.cfg(ctrl(2), 0x3C00)
    yield from pins.start(2, 0)
    # The control write is accepted in the task take cycle.
    yield from pins.cfg(ctrl(2), 0xA600)
    yield from pins.await_tasks([0, 0, 1, 0], [0, 0, 1, 0])
    yield from pins.start(2, 0)
    yield from pins.await_tasks([0, 0, 2, 0], [0, 0, 2, 0])
    yield from pins.quiet((2,))


def shared_bd(ports):
    pins = Pins(ports, random.Random(97))
    yield from pins.cycle(rst_n=0)
    yield from pins.bd(0, descriptor(0x624, 11, iterate=(0, 3, 24)))
    pins.stream_on[2] = False
    yield from pins.start(2, 0)
    yield from wait_until(pins, lambda out: out["mm2s_o"][0]["tvalid"], "first shared BD load")
    yield from pins.start(3, 0)
    yield from wait_until(pins, lambda out: out["mm2s_o"][1]["tvalid"], "second shared BD load")
    pins.stream_on[2] = True
    yield from pins.await_tasks([0, 0, 1, 1], [0, 0, 1, 1])
    yield from pins.cfg(BD_BASE + 16)
    yield from pins.quiet((2, 3))


def cyclic_chain(ports):
    pins = Pins(ports, random.Random(55))
    yield from pins.cycle(rst_n=0)
    yield from pins.bd(15, descriptor(0x280, 4, iterate=(0, 2, 8), chain=0))
    yield from pins.bd(0, descriptor(0x300, 6, iterate=(2, 3, 12), chain=15))
    pins.send(0, 150)
    yield from pins.start(0, 15)
    completed = 0
    for _ in range(600):
        out = yield from pins.cycle()
        completed += out["evt_o"][0]["bd_done"]
        assert not out["evt_o"][0]["task_done"] and not out["tok_o"][0]["tvalid"]
        if completed == 22:
            break
    assert completed == 22, "CHCT_NEXT: cyclic chain stopped early"
    yield from pins.cycle(rst_n=0)
    yield from pins.cfg(BD_BASE + 32 * 15)
    yield from pins.cfg(BD_BASE)
    yield from pins.quiet((0,))


def round_trip(ports):
    pins = Pins(ports, random.Random(52))
    yield from pins.cycle(rst_n=0)
    program = descriptor(0x727, 19, steps=(1, 11, 23), wraps=(4, 2))
    expected = pins.send(0, 19)
    yield from pins.bd(0, program)
    yield from pins.start(0, 0)
    yield from pins.await_tasks([1, 0, 0, 0], [1, 0, 0, 0])
    yield from pins.start(2, 0)
    observed = []
    for _ in range(180):
        out = yield from pins.cycle()
        if out["mm2s_o"][0]["tvalid"]:
            observed.append(out["mm2s_o"][0]["tdata"])
        if pins.token_count[2]:
            break
    assert observed == expected, f"DMAE_COPY: expected round-trip data {expected}, got {observed}"
    yield from pins.quiet((0, 2))


def directed(ports):
    return (
        [("single write", smoke(ports, random.Random(1)))]
        + [(f"four channels speed {speed}", typical(ports, random.Random(2 + speed), speed))
           for speed in (FAST, RANDOM, SLOW)]
        + [(f"timing {c} {name}", timing(ports, c, name))
           for c in range(4) for name in ("first_lock", "first_plain", *TIMING_CASES)]
        + [(f"independence {reason}", independent(ports, reason)) for reason in BLOCKED_CHANNEL]
        + [(f"soft reset {reason}", soft_reset(ports, reason))
           for reason in ("moving", "lock", "memory", "token", "write", "packet")]
        + [(f"invalid {mode}", invalid_case(ports, mode))
           for mode in ("invalid", "zero", "open_packet", (0, 0x10000), (1, 8), (0, 16), (2, 16))]
        + [(f"configuration {name}", configuration(ports, name))
           for name in ("registers", "wait", "abort_read", "ack_in_reset", "reset_after_ack")]
        + [(f"handshakes {c} {cycles}", handshakes(ports, c, cycles))
           for c in range(4) for cycles in (1, 16)]
        + [("ping pong", pingpong(ports)), ("queue overflow", overflow(ports)),
           ("address edges", address_edges(ports)), ("sample controller ID", change_control(ports)),
           ("shared BD", shared_bd(ports)), ("cyclic chain", cyclic_chain(ports)),
           ("round-trip data", round_trip(ports))]
    )


FLOWS = ("s2mm0", "s2mm1", "mm2s0", "mm2s1", "token0", "token1", "token2", "token3")
CFG_EDGES = (BD_BASE, 0x1D1FC, 0x1D200, 0x1DFFC)
POINTS = {
    "DMAE_ENV_STATIC_1_COORDS": "Both coordinates change after reset and appear in a token",
    "DMAE_ENV_BD_1_REWRITE": "A token is taken, its BD is rewritten, and the same BD runs again",
    "DMAE_COPY_1_RANDOM": "Random program moves data and completes a BD in each direction",
    "DMAE_COPY_2_PINGPONG": "Forty completed transfers alternate between the two BDs",
    "DMAE_COPY_3_OVERLAP": "All four tasks are active together and finish",
    "DMAE_SEQ_1_CHAIN_REPEAT_ITERATION": "A repeated chain completes with an iteration-dependent address",
    "DMAE_SEQ_2_TOKEN_FIRST": "Three completed tasks with token, without token, with token",
    "DMAE_SEQ_2_TOKEN_SECOND": "Three completed tasks without token, with token, without token",
    "DMAE_LOCK_1_PINGPONG": "DMA acquires and releases the buffer on each core handoff",
    "CFG_ENV_HOLD_1_WAIT": "The request pins are held in a non-ack waiting cycle",
    "CFG_ENV_HOLD_1_ACK": "The request pins still identify the same access on ack",
    "CFG_ENV_HOLD_2_WITHDRAW": "The request is withdrawn at reset while ack is still asserted",
    "CFG_ACK_1_SINGLE": "An access is acknowledged one cycle after acceptance",
    "CFG_ACK_2_DEFERRED": "A competing BD read waits more than one cycle for ack",
    "CFG_ACK_3_ABORT": "Reset interrupts a contending BD read and no stale ack follows",
    "CFG_ONCE_1_IDENTICAL": "The same access starts on the cycle immediately after ack",
    "CFG_ONCE_1_DIFFERENT": "A different access starts on the cycle immediately after ack",
    "CFG_ONCE_2_RESET": "The cycle after ack retains the request pins and asserts reset",
    "CFG_ONCE_3_IDLE": "Three idle cycles after ack have no request or acknowledgment",
    "CFG_RDATA_1_NONZERO": "A read returns nonzero data",
    "CFG_RDATA_2_WRITE": "A write acknowledges with zero read data",
    "CFG_RDATA_3_RESET": "Nonzero read data is returned on the first reset cycle",
    "CFG_RAZ_WI_2_BD": "All ones written to a BD word read back with reserved bits zero",
    "CFG_RAZ_WI_2_CTRL": "All ones written to MM2S control read back with reserved bits zero",
}
for channel in range(4):
    for name in ("first_lock", "first_plain", *TIMING_CASES):
        POINTS[f"DMAE_TIMING_1_{channel}_{name.upper()}"] = f"Channel {channel}, timing row {name}"
    for name in ("IMMEDIATE", "CONTENDED"):
        POINTS[f"DMAE_ENV_MEM_1_{channel}_{name}"] = f"Channel {channel}, {name.lower()} memory grant"
    for name in ("NEXT_CYCLE", "LONG"):
        POINTS[f"DMAE_ENV_LOCK_1_{channel}_{name}"] = f"Channel {channel}, {name.lower()} acquire grant"
for reason in BLOCKED_CHANNEL:
    POINTS[f"DMAE_INDEP_1_{reason.upper()}"] = f"Three channels finish while one remains blocked by {reason}"
for flow in FLOWS:
    POINTS[f"HS_HOLD_1_{flow}_ONE"] = f"{flow} holds one blocked cycle through handshake"
    POINTS[f"HS_HOLD_1_{flow}_MULTI"] = f"{flow} holds several blocked cycles through handshake"
    POINTS[f"HS_NO_WAIT_1_{flow}"] = f"{flow} asserts valid after ready was low for at least eight cycles"
for flow in FLOWS[4:]:
    POINTS[f"HS_HOLD_2_{flow}"] = f"{flow} holds valid under backpressure while another task waits"
for flow in FLOWS[:4]:
    POINTS[f"HS_HOLD_2_{flow}"] = f"{flow} delivers the held word and another consecutive word after backpressure"
    POINTS[f"HS_ORDER_1_{flow}"] = f"{flow} handshakes on consecutive cycles"
    POINTS[f"HS_ORDER_2_{flow}_VALID"] = f"{flow} interrupts valid between random handshakes with ready high"
    POINTS[f"HS_ORDER_2_{flow}_READY"] = f"{flow} interrupts ready between random handshakes with valid high"
for addr in CFG_EDGES:
    POINTS[f"CFG_ENV_ADDR_1_{addr:X}"] = f"An acknowledged access at address boundary {addr:#x}"
for addr in BD_HOLES + CFG_HOLES:
    POINTS[f"CFG_RAZ_WI_1_{addr:X}"] = f"Write and zero readback in the hole at {addr:#x}"


def cfg_pins(cycle):
    return tuple(cycle["in"][p] for p in ("cfg_req_i", "cfg_we_i", "cfg_addr_i", "cfg_wdata_i"))


def cfg_samples(cycles, hit):
    pending, accesses, writes = None, [], {}
    for t, cycle in enumerate(cycles):
        req, write, addr, data = cfg_pins(cycle)
        rst, ack = cycle["in"]["rst_n"], cycle["out"]["cfg_ack_o"]
        if ack and pending is not None:
            start, pins = pending
            port, writing, address, value = pins
            result = cycle["out"]["cfg_rdata_o"][port - 1]
            accesses.append((start, t, pins, result))
            if rst and pins == cfg_pins(cycle):
                hit("CFG_ENV_HOLD_1_ACK")
            if not rst and not req:
                hit("CFG_ENV_HOLD_2_WITHDRAW")
            if t == start + 1:
                hit("CFG_ACK_1_SINGLE")
            else:
                hit("CFG_ACK_2_DEFERRED")
            if address in CFG_EDGES:
                hit(f"CFG_ENV_ADDR_1_{address:X}")
            if writing:
                if result == 0:
                    hit("CFG_RDATA_2_WRITE")
                writes[address] = value
            elif result:
                hit("CFG_RDATA_1_NONZERO")
                if not rst:
                    hit("CFG_RDATA_3_RESET")
            if not writing and writes.get(address) == WORD:
                if not result and address in BD_HOLES + CFG_HOLES:
                    hit(f"CFG_RAZ_WI_1_{address:X}")
                if address == BD_BASE and result == 0x0FFFFFFF:
                    hit("CFG_RAZ_WI_2_BD")
                if address == ctrl(2) and result == 0xFF12:
                    hit("CFG_RAZ_WI_2_CTRL")
            later = cycles[t + 1:t + 4]
            if later and not later[0]["in"]["rst_n"] and cfg_pins(later[0]) == pins:
                hit("CFG_ONCE_2_RESET")
            if len(later) == 3 and all(not a["in"]["cfg_req_i"] and not a["out"]["cfg_ack_o"] for a in later):
                hit("CFG_ONCE_3_IDLE")
            pending = None
        elif not rst:
            if pending is not None and len(cycles[t + 1:t + 6]) == 5:
                if all(not a["in"]["cfg_req_i"] and not a["out"]["cfg_ack_o"] for a in cycles[t + 1:t + 6]):
                    hit("CFG_ACK_3_ABORT")
            pending = None
            writes.clear()
        elif pending is not None:
            if cfg_pins(cycle) == pending[1]:
                hit("CFG_ENV_HOLD_1_WAIT")
        elif req:
            if accesses and t == accesses[-1][1] + 1:
                hit("CFG_ONCE_1_IDENTICAL" if accesses[-1][2] == cfg_pins(cycle) else "CFG_ONCE_1_DIFFERENT")
            pending = t, (req, write, addr, data)
    return accesses


def flow_values(cycle, f):
    i, o = cycle["in"], cycle["out"]
    if f < 2:
        return i["s2mm_i"][f], bit(o["s2mm_ready_o"], f)
    if f < 4:
        return o["mm2s_o"][f - 2], bit(i["mm2s_ready_i"], f - 2)
    return o["tok_o"][f - 4], bit(i["tok_ready_i"], f - 4)


def flow_samples(cycles, hit, is_random):
    for f, flow in enumerate(FLOWS):
        held = preceding = 0
        previous_word = None
        previous_transfer = None
        saw_valid_gap = saw_ready_gap = post_hold = False
        for t, cycle in enumerate(cycles):
            if not cycle["in"]["rst_n"]:
                held = preceding = 0
                previous_word = previous_transfer = None
                saw_valid_gap = saw_ready_gap = post_hold = False
                continue
            word, ready = flow_values(cycle, f)
            valid = word["tvalid"]
            if valid and not ready and preceding >= 8 and (previous_word is None or not previous_word["tvalid"]):
                hit(f"HS_NO_WAIT_1_{flow}")
            preceding = 0 if ready else preceding + 1
            if valid and not ready:
                held += 1
                saw_ready_gap = True
                if f >= 4 and cycle["out"]["evt_o"][f - 4]["tok_stall"]:
                    hit(f"HS_HOLD_2_{flow}")
            if not valid and ready:
                saw_valid_gap = True
            if valid and ready:
                if held and word == previous_word:
                    hit(f"HS_HOLD_1_{flow}_" + ("ONE" if held == 1 else "MULTI"))
                if previous_transfer == t - 1 and f < 4:
                    hit(f"HS_ORDER_1_{flow}")
                    if post_hold:
                        hit(f"HS_HOLD_2_{flow}")
                if is_random and previous_transfer is not None and f < 4:
                    if saw_valid_gap:
                        hit(f"HS_ORDER_2_{flow}_VALID")
                    if saw_ready_gap:
                        hit(f"HS_ORDER_2_{flow}_READY")
                previous_transfer = t
                post_hold = bool(held)
                held = 0
                saw_valid_gap = saw_ready_gap = False
            if f < 4 and cycle["out"]["evt_o"][f]["bd_done"]:
                previous_transfer = None
            previous_word = word


def resource_samples(cycles, hit, is_random):
    immediate = [True] * 4
    granted = [0] * 4
    wait_mem = [0] * 4
    wait_lock = [0] * 4
    for cycle in cycles:
        i, o = cycle["in"], cycle["out"]
        if not i["rst_n"]:
            wait_mem = [0] * 4
            wait_lock = [0] * 4
            continue
        for c in range(4):
            req, rsp = o["mem_req_o"][c], i["mem_rsp_i"][c]
            if req["req"] and not rsp["gnt"]:
                wait_mem[c] += 1
                immediate[c] = False
            if rsp["gnt"]:
                granted[c] += 1
                if wait_mem[c] >= 2 and is_random:
                    hit(f"DMAE_ENV_MEM_1_{c}_CONTENDED")
                wait_mem[c] = 0
            lk = o["lk_req_o"][c]
            if lk["req"] and lk["op"]:
                if bit(i["lk_gnt_i"], c):
                    if wait_lock[c] == 1:
                        hit(f"DMAE_ENV_LOCK_1_{c}_NEXT_CYCLE")
                    if wait_lock[c] >= 16:
                        hit(f"DMAE_ENV_LOCK_1_{c}_LONG")
                else:
                    wait_lock[c] += 1
            else:
                wait_lock[c] = 0
    for c in range(4):
        if granted[c] and immediate[c]:
            hit(f"DMAE_ENV_MEM_1_{c}_IMMEDIATE")


def timing_sample(cycles, accesses, hit, c, name):
    queue_writes = [end for _, end, (_, we, addr, _), _ in accesses if we and addr == ctrl(c) + 4]
    if len(queue_writes) != 1:
        return
    enqueue = queue_writes[0]
    words = []
    outstanding = deque()
    for t, cycle in enumerate(cycles[enqueue + 1:], enqueue + 1):
        i, o = cycle["in"], cycle["out"]
        word, ready = flow_values(cycle, c)
        if word["tvalid"] and ready:
            words.append(t)
        rsp, req = i["mem_rsp_i"][c], o["mem_req_o"][c]
        if rsp["wdone" if c < 2 else "rvalid"]:
            if not outstanding or t - outstanding.popleft() != (1 if c < 2 else 2):
                return
        if req["req"]:
            if not rsp["gnt"]:
                return
            outstanding.append(t)
        if o["lk_req_o"][c]["req"] and not bit(i["lk_gnt_i"], c):
            if t + 1 >= len(cycles) or not bit(cycles[t + 1]["in"]["lk_gnt_i"], c):
                return
    if outstanding:
        return
    if name in ("first_lock", "first_plain"):
        match = len(words) == 4 and words[0] - enqueue == (4 if c < 2 else 8) + 2 * (name == "first_lock")
    else:
        _, _, length, gap = TIMING_CASES[name]
        match = len(words) == 2 * length and words[length] - words[length - 1] - 1 == gap[c >= 2]
    if match:
        hit(f"DMAE_TIMING_1_{c}_{name.upper()}")


def independence_sample(cycles, reason, hit):
    c = BLOCKED_CHANNEL[reason]
    started, finished = set(), set()
    for cycle in cycles:
        i, o = cycle["in"], cycle["out"]
        stalled = stall_condition(o, c, reason)
        if reason == "memory":
            stalled &= not i["mem_rsp_i"][c]["gnt"]
        elif reason == "lock":
            stalled &= not bit(i["lk_gnt_i"], c)
        elif reason == "output":
            stalled &= not bit(i["mm2s_ready_i"], c - 2)
        elif reason == "input":
            stalled &= not i["s2mm_i"][c]["tvalid"]
        elif reason == "token":
            stalled &= not bit(i["tok_ready_i"], c)
        if not stalled:
            started.clear()
            finished.clear()
            continue
        for j in range(4):
            if j != c and o["evt_o"][j]["start_task"]:
                started.add(j)
            if j in started and o["evt_o"][j]["task_done"]:
                finished.add(j)
        if len(finished) == 3:
            hit(f"DMAE_INDEP_1_{reason.upper()}")
            return


def task_samples(cycles, accesses, hit, is_random):
    active, overlap, finished = [0] * 4, False, set()
    random_copy, positions = set(), set()
    for t, cycle in enumerate(cycles):
        i, o = cycle["in"], cycle["out"]
        if not i["rst_n"]:
            active, overlap, finished = [0] * 4, False, set()
            if t + 1 < len(cycles):
                after = cycles[t + 1]["in"]
                if i["col_i"] != after["col_i"] and i["row_i"] != after["row_i"]:
                    positions.add((after["col_i"], after["row_i"]))
            continue
        for c, event in enumerate(o["evt_o"]):
            active[c] += event["start_task"]
            if event["task_done"]:
                active[c] -= 1
                if overlap:
                    finished.add(c)
            if event["bd_done"]:
                random_copy.add(c >= 2)
            token = o["tok_o"][c]
            if token["tvalid"] and bit(i["tok_ready_i"], c):
                coord = (token["tdata"] >> 21) & 127, (token["tdata"] >> 16) & 31
                if coord in positions:
                    hit("DMAE_ENV_STATIC_1_COORDS")
        overlap |= all(x > 0 for x in active)
    if len(finished) == 4:
        hit("DMAE_COPY_3_OVERLAP")
    if is_random and len(random_copy) == 2:
        hit("DMAE_COPY_1_RANDOM")

    for c in range(4):
        # Partition the software writes at reset boundaries. Only a fully executed
        # sequence counts, so a queued but cancelled task cannot make a hit.
        for start, end in reset_spans(cycles):
            enqueued = [(t, data) for _, t, (_, we, addr, data), _ in accesses
                        if start <= t < end and we and addr == ctrl(c) + 4]
            complete = [t for t in range(start, end) if cycles[t]["out"]["evt_o"][c]["task_done"]]
            if not enqueued or len(enqueued) != len(complete):
                continue
            tokens = [bit(data, 31) for _, data in enqueued]
            sent = [t for t in range(start, end) if cycles[t]["out"]["tok_o"][c]["tvalid"]
                    and bit(cycles[t]["in"]["tok_ready_i"], c)]
            if is_random and sum(tokens) == len(sent):
                for k in range(len(tokens) - 2):
                    if tokens[k:k + 3] in ([1, 0, 1], [0, 1, 0]):
                        hit("DMAE_SEQ_2_TOKEN_FIRST" if tokens[k] else "DMAE_SEQ_2_TOKEN_SECOND")
            if len(enqueued) != 1:
                continue
            (enq, data), done = enqueued[0], complete[0]
            number, rep = data & 15, (data >> 16) & 255
            regs = {addr: value for _, ack, (_, we, addr, value), _ in accesses
                    if start <= ack < enq and we and BD_BASE <= addr < BD_BASE + 512}
            root = BD_BASE + 32 * number
            root_words = [regs.get(root + 4 * n, 0) for n in range(6)]
            w0, _, steps, wraps, iteration, flags = root_words
            cur, wrap = (iteration >> 19) & 63, (iteration >> 13) & 63
            if not rep or not bit(flags, 26) or not wrap:
                continue
            second = BD_BASE + 32 * ((flags >> 27) & 15)
            w1, _, s1, w1wraps, _, next_flags = [regs.get(second + 4 * n, 0) for n in range(6)]
            if bit(next_flags, 26):
                continue
            step = 1 + (iteration & 8191)
            base = (w0 >> 14) + cur * step
            base_after = (w0 >> 14) + (0 if cur == wrap else (cur + 1) & 63) * step
            root_segments = addresses(base, w0 & 0x3FFF, (steps & 8191) + 1, (steps >> 13) + 1,
                                      (wraps & 8191) + 1, (wraps >> 13) & 255, wraps >> 21)
            next_segments = addresses(w1 >> 14, w1 & 0x3FFF, (s1 & 8191) + 1, (s1 >> 13) + 1,
                                      (w1wraps & 8191) + 1, (w1wraps >> 13) & 255, w1wraps >> 21)
            window = cycles[enq + 1:done + 1]
            bd_done = sum(a["out"]["evt_o"][c]["bd_done"] for a in window)
            rows = [a["out"]["mem_req_o"][c]["addr"] for a in window if a["in"]["mem_rsp_i"][c]["gnt"]]
            boundary = len(root_segments) + len(next_segments)
            wanted = (base & 0x3FFF) >> 2, (base_after & 0x3FFF) >> 2
            if (bd_done == 2 * (rep + 1) and len(rows) > boundary and wanted[0] != wanted[1]
                    and (rows[0], rows[boundary]) == wanted):
                hit("DMAE_SEQ_1_CHAIN_REPEAT_ITERATION")


def reset_spans(cycles):
    begin = 0
    for t, cycle in enumerate(cycles):
        if not cycle["in"]["rst_n"]:
            yield begin, t
            begin = t + 1
    yield begin, len(cycles)


def pingpong_samples(cycles, accesses, hit):
    tasks = [(t, data & 15) for _, t, (_, we, addr, data), _ in accesses if we and addr == ctrl(0) + 4]
    done = [t for t, a in enumerate(cycles) if a["out"]["evt_o"][0]["task_done"]]
    if len(done) < 40 or len(tasks) != len(done) or [n for _, n in tasks] != [0, 1] * 20:
        return
    hit("DMAE_COPY_2_PINGPONG")
    pair_count = 0
    for (start, _), end in zip(tasks, done):
        ops = [(a["out"]["lk_req_o"][0]["op"], a["out"]["lk_req_o"][0]["id"],
                signed7(a["out"]["lk_req_o"][0]["val"])) for a in cycles[start:end]
               if bit(a["in"]["lk_gnt_i"], 0) and a["out"]["lk_req_o"][0]["req"]]
        if ops == [(1, 0, -1), (0, 1, 1)]:
            pair_count += 1
    if pair_count == 40:
        hit("DMAE_LOCK_1_PINGPONG")
    took = [t for t, a in enumerate(cycles) if a["out"]["tok_o"][0]["tvalid"] and bit(a["in"]["tok_ready_i"], 0)]
    if took and any(took[0] < ack < tasks[2][0] and we and addr == BD_BASE
                    for _, ack, (_, we, addr, _), _ in accesses):
        hit("DMAE_ENV_BD_1_REWRITE")


def sample(cycles, hit):
    label = cycles[0]["label"]
    is_random = label.startswith("random seed=")
    accesses = cfg_samples(cycles, hit)
    flow_samples(cycles, hit, is_random)
    resource_samples(cycles, hit, is_random)
    task_samples(cycles, accesses, hit, is_random)
    keys = label.split()
    if keys[0] == "timing":
        timing_sample(cycles, accesses, hit, int(keys[1]), keys[2])
    if keys[0] == "independence":
        independence_sample(cycles, keys[1], hit)
    if label == "ping pong":
        pingpong_samples(cycles, accesses, hit)
