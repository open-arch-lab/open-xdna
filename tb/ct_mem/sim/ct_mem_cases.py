"""Pin drivers and ct_mem integration scenarios."""

from collections import deque
import random

from ct_mem_env import CFG_RANGES, bit, cfg_fields
from ct_mem_model import BD_BASE, CONTROL, COUNT, QUEUE, STATUS, ctrl, expand
from dma_engine_cases import FAST, RANDOM, SLOW, descriptor, ready
from lock_model import HOLES as LOCK_HOLES, OVF, UNF

DATA_STREAMS = ("S2MM0", "S2MM1", "MM2S0", "MM2S1")
STREAMS = DATA_STREAMS + tuple(f"TOK{c}" for c in range(4))

POINTS = {
    "MEM_ENV_CORE_1": "A request from each core on the same cycle",
    **{f"MEM_ENV_STATIC_1_{c}": f"Neighbour {c} absent while all other cores get grants"
       for c in (1, 2, 3)},
    "MEM_LOCKED_1": "Completed S2MM buffer read by a core after acquiring the release lock",
    "MEM_LOCKED_2": "MM2S sends a buffer written by the core before releasing its acquire lock",
    "MEM_LOCKED_3": "One core writes a word and releases, another acquires and reads the word",
    "MEM_LOCKED_4": "A checked DMA handoff spans more than one physical bank",
    "MEM_LOCKED_5": "Random requests cause a conflict during a checked locked transfer",
    "MEM_SHARE_1": "At least 16 consecutive cycles transferring with four cores and four DMA channels on distinct banks",
    **{f"HS_HOLD_1_{name}_{duration}": f"{name} holds a beat for {duration} stalled cycles"
       for name in STREAMS for duration in ("ONE", "MANY")},
    **{f"HS_HOLD_2_{name}": f"{name} keeps offering a beat under backpressure and resumes"
       for name in STREAMS},
    **{f"HS_NO_WAIT_1_{name}": f"{name} asserts valid after at least eight cycles with ready low"
       for name in STREAMS},
    **{f"HS_ORDER_1_{name}": f"{name} transfers on consecutive cycles" for name in DATA_STREAMS},
    **{f"HS_ORDER_2_{name}_{signal}": f"{name} transfers around a random {signal} interruption"
       for name in STREAMS for signal in ("VALID", "READY")},
    "CFG_ENV_HOLD_1_WAIT": "A multi-cycle request keeps all fields while waiting",
    "CFG_ENV_HOLD_1_ACK": "All request fields are held through its acknowledgement",
    "CFG_ENV_HOLD_2": "Acknowledge a prior request on first reset cycle with request removed",
    **{f"CFG_ENV_ADDR_1_{address:05X}": f"An accepted configuration access at {address:#x}"
       for ranges in CFG_RANGES for pair in ranges for address in pair},
    "CFG_ACK_1": "An access with fixed one-cycle latency is acknowledged at t+1",
    "CFG_ACK_2": "An access waits at least one cycle for its acknowledgement",
    "CFG_ACK_3": "Reset aborts a configuration access while waiting",
    "CFG_ONCE_1_NEXT": "A distinct request is accepted immediately after acknowledgement",
    "CFG_ONCE_1_IDENTICAL": "An identical request is accepted immediately after acknowledgement",
    "CFG_ONCE_2": "Reset follows an acknowledgement while request is held",
    "CFG_ONCE_3": "An acknowledgement is followed by at least three idle configuration cycles",
    "CFG_RDATA_1": "A read returns a nonzero value",
    "CFG_RDATA_2": "A write is acknowledged and all data output is zero",
    "CFG_RDATA_3": "A read on the first reset cycle returns its pending data",
}
EXCLUDED = {}


class Source:
    def __init__(self):
        self.queue = deque()
        self.held = None

    def drive(self, offer):
        if offer and self.held is None and self.queue:
            self.held = self.queue.popleft()
        return self.held or dict(tvalid=0, tdata=0, tlast=0)

    def advance(self, ready):
        if ready:
            self.held = None

    def add(self, words):
        self.queue.extend(dict(tvalid=1, tdata=word, tlast=int(i == len(words) - 1))
                          for i, word in enumerate(words))


class Pins:
    def __init__(self, ports, rng):
        self.ports, self.rng = ports, rng
        self.sources = [Source(), Source()]
        self.done = [0] * 4
        self.tokens = [0] * 4
        self.col = getattr(ports, "ct_mem_col", 0)
        self.row = getattr(ports, "ct_mem_row", 0)
        self.present = getattr(ports, "ct_mem_present", 15)
        self.tick = 0
        self.source_speed = [FAST] * 2
        self.sink_speed = [FAST] * 2
        self.token_speed = [FAST] * 4
        self.sink_pause = [False] * 2
        self.token_pause = [False] * 4
        self.background = set()
        self.background_requests = {}
        self.shared = False
        self.rate_due = None

    def cycle(self, **fields):
        self.ports.ct_mem_col, self.ports.ct_mem_row = self.col, self.row
        self.ports.ct_mem_present = self.present
        stream = [source.drive(ready(self.rng, self.tick + 11 * c, self.source_speed[c]))
                  for c, source in enumerate(self.sources)]
        sink = sum((not self.sink_pause[c] and ready(self.rng, self.tick + 13 * c, speed)) << c
                   for c, speed in enumerate(self.sink_speed))
        token = sum((not self.token_pause[c] and ready(self.rng, self.tick + 17 * c, speed)) << c
                    for c, speed in enumerate(self.token_speed))
        pins = self.ports.idle(col_i=self.col, row_i=self.row, s2mm_i=stream,
                               mm2s_ready_i=sink, tok_ready_i=token) | fields
        self.background_pins(pins)
        self.ports.ct_mem_offers = tuple(self.sources[c].held for c in range(2))
        out = yield pins
        if self.rate_due is not None:
            self.check_rate(pins, out)
        self.tick += 1
        if pins["rst_n"]:
            for c, source in enumerate(self.sources):
                source.advance(bit(out["s2mm_ready_o"], c))
            for c in range(4):
                self.done[c] += out["dma_evt_o"][c]["task_done"]
                self.tokens[c] += out["tok_o"][c]["tvalid"] and bit(pins["tok_ready_i"], c)
        else:
            self.sources = [Source(), Source()]
            self.done = [0] * 4
            self.tokens = [0] * 4
            self.background_requests.clear()
        return out

    def background_pins(self, pins):
        if not pins["rst_n"]:
            return
        requests = pins["dm_req_i"]
        responses = self.ports.now()["dm_rsp_o"] if self.background_requests else ()
        for lane, old in self.background_requests.items():
            response = responses[lane]
            if response["gnt"]:
                mode = 0 if self.shared else self.rng.randrange(14)
                requests[lane].update(commit=int(mode != 1),
                                      ctag=old["tag"] ^ (4 if mode == 2 else 0))
        self.background_requests = {}
        for core in sorted(self.background):
            if not bit(self.present, core):
                continue
            lanes = (3 * core,) if self.shared else range(3 * core, 3 * core + 3)
            for lane in lanes:
                if not self.shared and self.rng.randrange(5) == 0:
                    continue
                row = ((core * 0x400) + 0x30 if self.shared else
                       0x8C0 + 2 * (8 * core + self.rng.randrange(8)) + self.rng.randrange(2))
                wide = not self.shared and self.rng.randrange(4) == 0
                if wide:
                    row &= ~1
                write = self.rng.randrange(2)
                request = requests[lane]
                request.update(req=1, addr=row, wide=int(wide), we=write,
                               tag=((self.tick & 15) << 2) | lane % 3,
                               wmask=self.rng.randrange(1, 256), wdata=self.rng.getrandbits(256))
                self.background_requests[lane] = request

    def check_rate(self, pins, out):
        address = pins["cfg_addr_i"]
        if out["cfg_ack_o"] & 8 and pins["cfg_we_i"] and address in QUEUE:
            channel = QUEUE[address]
            self.rate_due[channel] = self.tick + (4 if channel < 2 else 8)
        for c, first in self.rate_due.items():
            stream = bit(out["s2mm_ready_o"], c) if c < 2 else out["mm2s_o"][c - 2]["tvalid"]
            assert bool(stream) == (first <= self.tick < first + 32), (
                f"MEM_SHARE DMA{c}: cycle {self.tick}, expected continuous stream starting at {first}")

    def idle(self, count):
        for _ in range(count):
            yield from self.cycle()

    def cfg(self, address, data=None, **fields):
        port = next(p for p, ranges in enumerate(CFG_RANGES) if any(a <= address <= b for a, b in ranges))
        for _ in range(550):
            out = yield from self.cycle(cfg_req_i=1 << port, cfg_addr_i=address,
                                        cfg_we_i=int(data is not None), cfg_wdata_i=data or 0, **fields)
            if bit(out["cfg_ack_o"], port):
                return out["cfg_rdata_o"][port]
        raise AssertionError(f"CFG_ACK: no response for {address:#x}")

    def bd(self, number, words):
        for i, word in enumerate(words):
            yield from self.cfg(BD_BASE + 32 * number + 4 * i, word)

    def start(self, c, bd, repeat=0, token=True):
        yield from self.cfg(ctrl(c) + 4, (int(token) << 31) | (repeat << 16) | bd)

    def wait(self, predicate, reason, limit=1000):
        for _ in range(limit):
            if predicate():
                return
            yield from self.cycle()
        raise AssertionError(reason)


    def lock(self, core, number, value, op, limit=300):
        requests = [dict(req=0, id=0, op=0, val=0, tag=0) for _ in range(4)]
        requests[core].update(req=1, id=number, op=op, val=value & 127, tag=self.tick & 15)
        for _ in range(limit):
            out = yield from self.cycle(lk_req_i=requests)
            if bit(out["lk_gnt_o"], core):
                yield from self.cycle()
                return
        raise AssertionError(f"MEM_LOCKED: core {core} did not acquire/release lock {number}")

    def core(self, lane, word, data=None, wide=False, cancel=False):
        half = word & 7
        tag = ((self.tick & 15) << 2) | (lane % 3)
        request = dict(req=1, we=int(data is not None), addr=(word // 4) & (~1 if wide else 4095),
                       wide=int(wide), tag=tag, wmask=(1 << half) if data is not None else 0,
                       wdata=(data or 0) << (32 * half), commit=0, ctag=0)
        for _ in range(600):
            drive = self.ports.idle()["dm_req_i"]
            drive[lane] = request
            yield from self.cycle(dm_req_i=drive)
            if self.ports.now()["dm_rsp_o"][lane]["gnt"]:
                break
        else:
            raise AssertionError(f"DMARB_GNT: no grant on lane {lane}")
        drive = self.ports.idle()["dm_req_i"]
        drive[lane].update(commit=int(not cancel), ctag=tag)
        yield from self.cycle(dm_req_i=drive)
        if data is None and not cancel:
            response = (yield from self.cycle())["dm_rsp_o"][lane]
            assert response["rvalid"] and response["rtag"] == tag, "DMARB_RD: missing core read"
            return (response["rdata"] >> (32 * half)) & 0xFFFFFFFF


def smoke(pins):
    yield from pins.cycle(rst_n=0)
    pins.col, pins.row = 25, 3
    yield from pins.cfg(ctrl(0), 0x2B00)
    yield from pins.bd(0, descriptor(10, 1))
    pins.sources[0].add([0xB476A25E])
    yield from pins.start(0, 0)
    yield from pins.wait(lambda: pins.tokens[0] == 1, "smoke S2MM did not complete")
    yield from pins.cfg(40)
    yield from pins.cfg(0x1DF18)
    yield from pins.idle(8)


def typical(ports, rng, speed, core=0, channel=0, cross=False, length=9, step=1,
            background=False, waves=4, absent=None):
    pins = Pins(ports, rng)
    yield from pins.cycle(rst_n=0)
    pins.col, pins.row = pins.rng.randrange(128), pins.rng.randrange(32)
    pins.present = 15 if absent is None else 15 ^ (1 << absent)
    pins.source_speed = [speed, speed]
    pins.sink_speed = [speed, speed]
    pins.token_speed = [speed, speed, speed, speed]
    yield from pins.cfg(0x16010, 1)
    yield from pins.idle(513)
    if background:
        pins.background = set(range(4)) - {core}
        pins.source_speed[channel] = speed
        pins.sink_speed[channel] = rng.choice((FAST, RANDOM, SLOW))
        pins.token_speed = [rng.choice((FAST, RANDOM, SLOW)) for _ in range(4)]
    yield from pins.cfg(ctrl(channel), 0x3700)
    yield from pins.cfg(ctrl(channel + 2), 0xA400)
    for slot in range(2):
        source = (4092 if cross else 0x180) + 128 * slot
        dest = (8190 if cross else 0x3180) + 128 * slot
        inbound, outbound = slot, slot + 2
        yield from pins.cfg(0x1F000 + 16 * inbound, 1)
        yield from pins.cfg(0x1F000 + 16 * outbound, 1)
        yield from pins.bd(slot, descriptor(source, length, steps=(step, 1, 1),
                                           acquire=(inbound, -1), release=(inbound, 2)))
        yield from pins.bd(slot + 2, descriptor(dest, length, steps=(step, 1, 1),
                                               acquire=(outbound, -2), release=(outbound, 1)))
    def receive(slot):
        pins.sources[channel].add([pins.rng.getrandbits(32) for _ in range(length)])
        yield from pins.start(channel, slot)

    yield from receive(0)
    for n in range(waves):
        slot = n & 1
        source = (4092 if cross else 0x180) + 128 * slot
        dest = (8190 if cross else 0x3180) + 128 * slot
        yield from pins.start(channel + 2, slot + 2)
        yield from pins.lock(core, slot, -2, 1)
        yield from pins.lock(core, slot + 2, -1, 1)
        if n + 1 < waves:
            yield from receive(slot ^ 1)
        for i in range(length):
            data = yield from pins.core(3 * core + (i & 1), source + i * step)
            yield from pins.core(3 * core + 2, dest + i * step, data ^ 0xA53C26D9)
            if background and rng.randrange(4) == 0:
                address = (0xD040 if cross else 0x5040) + 4 * rng.randrange(8)
                yield from pins.cfg(address, rng.getrandbits(32))
                yield from pins.cfg(address)
        yield from pins.lock(core, slot, 1, 0)
        yield from pins.lock(core, slot + 2, 2, 0)
        yield from pins.wait(lambda: pins.tokens[channel] >= n + 1 and pins.tokens[channel + 2] == n + 1,
                             "MEM_LOCKED: ping-pong tasks did not complete")
        # The next S2MM task owns the other lock, so both values are stable.
        yield from pins.cfg(0x1F000 + 16 * slot)
        yield from pins.cfg(0x1F000 + 16 * (slot + 2))
    if background:
        yield from pins.cfg(0x16010, 1)
        yield from pins.cfg(0x16010)
        yield from pins.idle(512)
        yield from pins.cfg(0x8030)
        pins.background.clear()
    yield from pins.idle(8)
    return pins.tick


def config_holes():
    lock = [address for address in LOCK_HOLES if address - 4 not in LOCK_HOLES]
    return lock + [BD_BASE + 32 * bd + 24 for bd in range(16)] + [0x1D200, 0x1DE20, 0x1DF08, 0x1DF24, 0x1DF28]


def reserved_registers():
    return ([0x16010, 0x1F000, OVF, UNF] + [BD_BASE + 4 * i for i in range(6)]
            + list(CONTROL) + list(QUEUE) + list(STATUS) + list(COUNT))


def configuration(ports):
    pins = Pins(ports, random.Random(31))
    yield from pins.cycle(rst_n=0)
    for lo, hi in CFG_RANGES[0]:
        for address in sorted({lo, hi}):
            yield from pins.cfg(address, 0x026AD467 if address != 0x16010 else 0)
            yield from pins.cfg(address)
    for ranges in CFG_RANGES[1:]:
        for lo, hi in ranges:
            for address in sorted({lo, hi}):
                yield from pins.cfg(address, 0)
                yield from pins.cfg(address)
    for address in config_holes():
        yield from pins.cfg(address, 0xFFFFFFFF)
        yield from pins.cfg(address)
    for address in reserved_registers():
        yield from pins.cfg(address, 0xFFFFFFFF)
        yield from pins.cfg(address)
    yield from pins.cfg(0x1F000, 0)
    yield from pins.cfg(0x40004)
    yield from pins.cfg(0x40004)
    yield from pins.cfg(0x1F000)
    yield from pins.idle(4)

    # The read is acknowledged on the first reset beat, with its request withdrawn.
    yield from pins.cycle(cfg_req_i=2, cfg_addr_i=0x1F000)
    yield from pins.cycle(rst_n=0)
    yield from pins.idle(2)

    held = dict(cfg_req_i=2, cfg_addr_i=0x1F000, cfg_we_i=1, cfg_wdata_i=7)
    yield from pins.cfg(0x1F000, 7)
    yield from pins.cycle(rst_n=0, **held)
    yield from pins.idle(4)
    yield from pins.cfg(0x1F000)

    read = dict(cfg_req_i=1, cfg_addr_i=0)
    yield from pins.cycle(**read)
    yield from pins.cycle(rst_n=0)
    yield from pins.idle(6)


def bank_word(bank):
    return (bank // 2) * 4096 + 0x100 + (bank & 1) * 4


def full_rate(ports):
    pins = Pins(ports, random.Random(35))
    yield from pins.cycle(rst_n=0)
    pins.present = 15
    yield from pins.cfg(0x16010, 1)
    yield from pins.idle(513)
    for c in range(4):
        base = bank_word(2 * c + 1)
        yield from pins.bd(c, descriptor(base, 32, steps=(1, 8, 1), wraps=(4, 0)))
        if c >= 2:
            for word in range(32):
                yield from pins.cfg(4 * (base + word // 4 * 8 + word % 4),
                                    pins.rng.getrandbits(32))
    pins.shared = True
    pins.background = set(range(4))
    pins.rate_due = {}
    for c in range(4):
        if c < 2:
            pins.sources[c].add([pins.rng.getrandbits(32) for _ in range(32)])
        yield from pins.start(c, c)
    streak = 0
    best = 0
    for _ in range(55):
        current = pins.ports.now()
        out = yield from pins.cycle()
        assert current["conf_o"] == 0 and all(current["dm_rsp_o"][3 * c]["gnt"] for c in range(4)), (
            "MEM_SHARE: an unshared physical bank stalled its core")
        if out["s2mm_ready_o"] == 3 and all(word["tvalid"] for word in out["mm2s_o"]):
            streak += 1
            best = max(streak, best)
        else:
            streak = 0
    assert best >= 16, f"MEM_SHARE: only {best} uninterrupted cycles with all four streams"
    assert pins.done == pins.tokens == [1] * 4, "MEM_SHARE: not all four tasks completed"
    pins.background.clear()
    pins.rate_due = None
    yield from pins.idle(3)
    for c in (0, 1):
        base = bank_word(2 * c + 1)
        for word in range(32):
            yield from pins.cfg(4 * (base + word // 4 * 8 + word % 4))


def core_handoff(ports, missing):
    pins = Pins(ports, random.Random(missing + 39))
    yield from pins.cycle(rst_n=0)
    pins.present = 15 ^ (1 << missing)
    pins.col, pins.row = missing + 16, missing + 5
    peers = [c for c in range(4) if c != missing]
    a, b = peers[:2]
    word = 0x88
    for i in range(4):
        yield from pins.cfg(4 * (word + i), 0)
    for _ in range(3):
        yield from pins.lock(a, 15, 0, 1)
        yield from pins.core(3 * a + 2, word, pins.rng.getrandbits(32))
        yield from pins.lock(a, 15, 1, 0)
        yield from pins.lock(b, 15, -1, 1)
        yield from pins.core(3 * b + 1, word)
    pins.shared = True
    pins.background = set(peers)
    yield from pins.cfg(0x16010, 1)
    yield from pins.idle(525)
    pins.background.clear()
    yield from pins.idle(4)


def interrupt(ports, rng, channel):
    pins = Pins(ports, rng)
    yield from pins.cycle(rst_n=0)
    pins.present = 15
    pins.col, pins.row = rng.randrange(128), rng.randrange(32)
    addr = 0x520
    words = [rng.getrandbits(32) for _ in range(8)]
    for i, word in enumerate(words):
        yield from pins.cfg(4 * (addr + i), word)
    yield from pins.bd(0, descriptor(addr, 8, header=(17, 11, 6)))
    pins.sink_pause[channel] = True
    yield from pins.start(channel + 2, 0)
    yield from pins.wait(lambda: pins.ports.now()["mm2s_o"][channel]["tvalid"],
                         "HS_NO_WAIT: no output offered with ready held low")
    yield from pins.idle(rng.randint(12, 47))
    yield from pins.cycle(rst_n=0)
    yield from pins.cfg(BD_BASE + 20)
    for i in range(len(words)):
        yield from pins.cfg(4 * (addr + i))
    pins.sink_pause[channel] = False
    yield from pins.bd(0, descriptor(addr, 8, header=(29, 17, 4)))
    yield from pins.start(channel + 2, 0)
    yield from pins.wait(lambda: pins.tokens[channel + 2] == 1, "DMA did not restart after reset")

    # Leave a partially filled S2MM row. It must never reach memory.
    yield from pins.bd(1, descriptor(addr, 4))
    pins.sources[channel].add([rng.getrandbits(32)])
    yield from pins.start(channel, 1, token=False)
    yield from pins.wait(lambda: not pins.sources[channel].queue and pins.sources[channel].held is None,
                         "S2MM did not accept the first word of a partial row")
    yield from pins.idle(rng.randint(4, 19))
    yield from pins.cycle(rst_n=0)
    for i in range(4):
        yield from pins.cfg(4 * (addr + i))
    yield from pins.cfg(BD_BASE + 32 + 20)
    yield from pins.bd(1, descriptor(addr, 4))
    pins.sources[channel].add([rng.getrandbits(32) for _ in range(4)])
    yield from pins.start(channel, 1)
    yield from pins.wait(lambda: pins.tokens[channel] == 1, "S2MM did not restart after reset")
    for i in range(4):
        yield from pins.cfg(4 * (addr + i))
    yield from pins.idle(5)


def descriptor_chain(ports):
    pins = Pins(ports, random.Random(832))
    yield from pins.cycle(rst_n=0)
    pins.present = 15
    pins.source_speed = [RANDOM, SLOW]
    pins.sink_speed = [SLOW, RANDOM]
    address = 0x103
    for i in range(32):
        yield from pins.cfg(4 * (address + i), 0x172A0348 ^ (i * 17))
    for c in range(4):
        yield from pins.cfg(ctrl(c), (0x21 + c * 17) << 8)
        base = address + 8 * c
        yield from pins.bd(2 * c, descriptor(base, 3, chain=2 * c + 1,
                                            iterate=(0, 1, 2), last=False,
                                            header=(9 + c, 17 + c, c) if c >= 2 else None))
        yield from pins.bd(2 * c + 1, descriptor(base + 4, 4))
        if c < 2:
            pins.sources[c].add([pins.rng.getrandbits(32) for _ in range(14)])
        else:
            pins.token_pause[c] = True
        yield from pins.start(c, 2 * c, repeat=1)
    yield from pins.wait(lambda: pins.done == [1] * 4, "CHCT_NEXT: chain/repeat did not finish")
    yield from pins.idle(24)
    pins.token_pause = [False] * 4
    yield from pins.wait(lambda: pins.tokens == [1] * 4, "DTOK_WORD: missing chained-task token")
    for c in range(4):
        yield from pins.cfg(BD_BASE + 64 * c + 16)
    for i in range(16):
        yield from pins.cfg(4 * (address + i))
    yield from pins.idle(5)


def backpressure(ports):
    rng = random.Random(856)
    pins = Pins(ports, rng)
    yield from pins.cycle(rst_n=0)
    pins.present = 15
    for c in range(2):
        base = 0xB00 + 16 * c
        yield from pins.bd(c, descriptor(base, 8))
        for n, wait in enumerate((0, 1, rng.randint(14, 28)), 1):
            pins.token_pause[c] = bool(wait)
            yield from pins.start(c, c)
            # DMAE_TIMING: no contention and no acquire, so first ready is
            # four beats after the queue pulse on the configuration ack beat.
            yield from pins.idle(2)
            pins.sources[c].add([rng.getrandbits(32) for _ in range(8)])
            yield from pins.wait(lambda: pins.done[c] == n, "S2MM lost a task")
            if wait:
                yield from pins.idle(wait - 1)
                pins.token_pause[c] = False
            yield from pins.wait(lambda: pins.tokens[c] == n, "S2MM lost a token")
        if c == 0:
            pins.token_pause[2] = True
            yield from pins.start(2, 0)
            yield from pins.wait(lambda: pins.ports.now()["mm2s_o"][0]["tvalid"],
                                 "MM2S failed to assert valid")
            pins.sink_pause[0] = True
            yield from pins.cycle()
            pins.sink_pause[0] = False
            yield from pins.wait(lambda: pins.done[2] == 1, "MM2S lost a task after backpressure")
            pins.token_pause[2] = False
            yield from pins.wait(lambda: pins.tokens[2] == 1, "MM2S lost the token")
    yield from pins.idle(5)


def read_before_write(ports):
    pins = Pins(ports, random.Random(44))
    yield from pins.cycle(rst_n=0)
    address = 0x20C
    yield from pins.cfg(address * 4, 0x5E938742)
    yield from pins.bd(0, descriptor(address, 1))
    pins.sink_pause[0] = True
    yield from pins.start(2, 0)
    yield from pins.idle(5)
    yield from pins.core(2, address, 0x18C09E3A)
    yield from pins.idle(4)
    pins.sink_pause[0] = False
    yield from pins.wait(lambda: pins.tokens[2] == 1, "MM2S stalled during concurrent write")
    yield from pins.cfg(address * 4)
    yield from pins.idle(4)


def errors(ports):
    pins = Pins(ports, random.Random(46))
    for c in range(4):
        yield from pins.cycle(rst_n=0)
        pins.present = 15
        yield from pins.cfg(0x1F000, 63)
        yield from pins.lock(0, 0, 1, 0)
        yield from pins.cfg(OVF)
        yield from pins.cfg(OVF, 1)
        yield from pins.lock(0, 0, -1, 0)
        yield from pins.cfg(UNF)
        yield from pins.cfg(UNF, 1)
        if c & 1:
            yield from pins.cfg(ctrl(c), 1 << 4)
        yield from pins.start(c, c, token=False)
        yield from pins.idle(10)
        yield from pins.cfg(STATUS[c])
    yield from pins.cycle(rst_n=0)
    yield from pins.idle(3)


def random_trace(ports, rng):
    cycles = 0
    for core in rng.sample(range(4), 4):
        cycles += yield from typical(ports, rng, rng.choice((FAST, RANDOM, SLOW)), core=core,
                                     channel=rng.randrange(2), cross=bool(rng.randrange(2)),
                                     length=rng.randint(1, 32), step=rng.randint(1, 3),
                                     background=True, waves=2)
    pins = Pins(ports, rng)
    pins.background = set(range(4))
    yield from pins.idle(max(8, 5000 - cycles))
    pins.background.clear()
    yield from pins.idle(4)
    yield from interrupt(ports, rng, rng.randrange(2))


def directed(ports):
    return [("one word S2MM", smoke(Pins(ports, random.Random(1))))] + [
        (f"locked pipeline speed {speed}",
         typical(ports, random.Random(12 + speed), speed, core=speed,
                 channel=speed & 1, cross=True, length=(1, 13, 17)[speed], step=1 + (speed & 1)))
        for speed in (FAST, RANDOM, SLOW)] + [
        ("configuration boundaries and reset", configuration(ports)),
        ("eight physical banks", full_rate(ports)),
        ("BD chain repeat and packet", descriptor_chain(ports)),
        ("stream backpressure", backpressure(ports)),
        ("MM2S read before concurrent core write", read_before_write(ports)),
        ("lock and DMA errors", errors(ports)),
    ] + [(f"neighbour {c} absent", core_handoff(ports, c)) for c in (1, 2, 3)]


POINTS.update({f"CFG_RAZ_WI_1_{address:05X}_{operation}":
               f"{operation} of unimplemented offset {address:#x}"
               for address in config_holes() for operation in ("READ", "WRITE")})
POINTS.update({f"CFG_RAZ_WI_2_{address:05X}": f"Write ones then read {address:#x}"
               for address in reserved_registers()})


def cfg_samples(cycles, hit):
    pending = [None] * 4
    completed = {}
    all_ones = set()
    for t, cycle in enumerate(cycles):
        i, o = cycle["in"], cycle["out"]
        active = i["rst_n"]
        first_reset = not active and t and cycles[t - 1]["in"]["rst_n"]
        fields = cfg_fields(i)
        req = i["cfg_req_i"]
        for p, ranges in enumerate(CFG_RANGES):
            ack = bit(o["cfg_ack_o"], p)
            if ack and pending[p] is not None:
                u, old = pending[p]
                we, address, value = old
                data = o["cfg_rdata_o"][p]
                completed[t] = p, old
                if address in {a for pair in ranges for a in pair}:
                    hit(f"CFG_ENV_ADDR_1_{address:05X}")
                if we and o["cfg_rdata_o"] == [0] * 4:
                    hit("CFG_RDATA_2")
                if not we and data:
                    hit("CFG_RDATA_1")
                if active and bit(req, p) and fields == old:
                    hit("CFG_ENV_HOLD_1_ACK")
                    if t > u + 1 and all(bit(cycles[k]["in"]["cfg_req_i"], p)
                                         and not bit(cycles[k]["out"]["cfg_ack_o"], p)
                                         and cfg_fields(cycles[k]["in"]) == old for k in range(u + 1, t)):
                        hit("CFG_ENV_HOLD_1_WAIT")
                if t > u + 1:
                    hit("CFG_ACK_2")
                fixed = ((p == 0 and address == 0x16010) or
                         (p == 1 and address < 0x40000) or (p == 2 and we) or p == 3)
                if t == u + 1 and fixed:
                    hit("CFG_ACK_1")
                if first_reset and not bit(req, p):
                    hit("CFG_ENV_HOLD_2")
                    if not we:
                        hit("CFG_RDATA_3")
                if address in config_holes() and (we or data == 0):
                    hit(f"CFG_RAZ_WI_1_{address:05X}_{'WRITE' if we else 'READ'}")
                if address in reserved_registers():
                    if we:
                        all_ones.discard(address)
                        if value == 0xFFFFFFFF:
                            all_ones.add(address)
                    elif address in all_ones:
                        hit(f"CFG_RAZ_WI_2_{address:05X}")
                pending[p] = None
            elif first_reset and pending[p] is not None:
                if not o["cfg_ack_o"] and all(not row["out"]["cfg_ack_o"] for row in cycles[t + 1:t + 4]):
                    hit("CFG_ACK_3")
                pending[p] = None
            elif active and bit(req, p) and not ack and pending[p] is None:
                pending[p] = t, fields
                if t - 1 in completed:
                    hit("CFG_ONCE_1_IDENTICAL" if completed[t - 1] == (p, fields)
                        else "CFG_ONCE_1_NEXT")
        if first_reset and t - 1 in completed:
            p, old = completed[t - 1]
            if bit(req, p) and old == fields:
                hit("CFG_ONCE_2")
        if t in completed and len(cycles) > t + 3:
            if all(not row["in"]["cfg_req_i"] and not row["out"]["cfg_ack_o"]
                   and row["in"]["rst_n"] for row in cycles[t + 1:t + 4]):
                hit("CFG_ONCE_3")


def stream_values(cycle):
    i, o = cycle["in"], cycle["out"]
    return list(zip(i["s2mm_i"] + o["mm2s_o"] + o["tok_o"],
                    [bit(o["s2mm_ready_o"], c) for c in range(2)]
                    + [bit(i["mm2s_ready_i"], c) for c in range(2)]
                    + [bit(i["tok_ready_i"], c) for c in range(4)]))


def stream_samples(cycles, hit):
    ports = [[] for _ in STREAMS]
    for row in cycles:
        for series, (word, ready_pin) in zip(ports, stream_values(row)):
            series.append((row["in"]["rst_n"], word, ready_pin))
    randomized = cycles[0]["label"].startswith("random") or cycles[0]["label"] in (
        "locked pipeline speed 1", "BD chain repeat and packet", "stream backpressure")
    for name, series in zip(STREAMS, ports):
        last = None
        held = blocked = 0
        valid_gap = ready_gap = False
        for t, (active, word, can_take) in enumerate(series):
            valid = word["tvalid"]
            if not active:
                last = None
                held = blocked = 0
                valid_gap = ready_gap = False
                continue
            if not can_take:
                if valid and blocked >= 8 and (t == 0 or not series[t - 1][1]["tvalid"]):
                    hit(f"HS_NO_WAIT_1_{name}")
                blocked += 1
            else:
                blocked = 0
            if valid and not can_take:
                held += 1
                ready_gap |= last is not None
            elif valid and can_take:
                if held and all(old == word for _, old, _ in series[t - held:t]):
                    hit(f"HS_HOLD_1_{name}_{'ONE' if held == 1 else 'MANY'}")
                    hit(f"HS_HOLD_2_{name}")
                if name in DATA_STREAMS and last == t - 1:
                    hit(f"HS_ORDER_1_{name}")
                if randomized and last is not None:
                    if valid_gap:
                        hit(f"HS_ORDER_2_{name}_VALID")
                    if ready_gap:
                        hit(f"HS_ORDER_2_{name}_READY")
                held = 0
                last = t
                valid_gap = ready_gap = False
            else:
                held = 0
                valid_gap |= last is not None and bool(can_take)


def core_observations(cycles):
    """Decode requests at the sampling edge, and use their tagged read returns."""
    reads, writes, locks = [[] for _ in range(4)], [[] for _ in range(4)], [[] for _ in range(4)]
    for t in range(1, len(cycles) - 1):
        prev, now, following = cycles[t - 1:t + 2]
        if not prev["in"]["rst_n"] or not now["in"]["rst_n"]:
            continue
        for c, req in enumerate(prev["in"]["lk_req_i"]):
            if req["req"] and bit(now["out"]["lk_gnt_o"], c):
                locks[c].append((t, req["id"], req["op"], req["val"]))
        for lane, old in enumerate(prev["in"]["dm_req_i"]):
            rsp = now["out"]["dm_rsp_o"][lane]
            cur = now["in"]["dm_req_i"][lane]
            if not (old["req"] and rsp["gnt"] and rsp["gtag"] == old["tag"]
                    and cur["commit"] and cur["ctag"] == old["tag"]):
                continue
            result = following["out"]["dm_rsp_o"][lane]
            if not old["we"] and not (result["rvalid"] and result["rtag"] == old["tag"]):
                continue
            first = 0 if old["wide"] else (old["addr"] & 1) * 4
            for j in range(first, first + (8 if old["wide"] else 4)):
                address = (old["addr"] & ~1) * 4 + j
                if old["we"] and bit(old["wmask"], j):
                    writes[lane // 3].append((t, address, (old["wdata"] >> (32 * j)) & 0xFFFFFFFF))
                elif not old["we"]:
                    reads[lane // 3].append((t, address, (result["rdata"] >> (32 * j)) & 0xFFFFFFFF))
    return reads, writes, locks


def dma_observations(cycles):
    """Locate transferred words using accepted BD programming and stream handshakes."""
    bds = [[0] * 8 for _ in range(16)]
    control = [0] * 4
    active = [deque() for _ in range(4)]
    finished = []
    banks = []
    for t, row in enumerate(cycles):
        i, o = row["in"], row["out"]
        address, data = i["cfg_addr_i"], i["cfg_wdata_i"]
        if not i["rst_n"]:
            bds = [[0] * 8 for _ in range(16)]
            control = [0] * 4
            active = [deque() for _ in range(4)]
        if i["rst_n"] and i["cfg_we_i"]:
            if o["cfg_ack_o"] & 4 and i["cfg_req_i"] & 4:
                n, index = divmod((address - BD_BASE) // 4, 8)
                bds[n][index] = data
            if o["cfg_ack_o"] & 8 and i["cfg_req_i"] & 8:
                if address in CONTROL:
                    control[CONTROL[address]] = data
                if address in QUEUE:
                    c = QUEUE[address]
                    if not control[c] & 0x3001A:
                        for bd in expand(bds, data & 15, (data >> 16) & 255, 0, c):
                            active[c].append((t, bd, []))
        current = [set() for _ in range(4)]
        for c, (word, can_take) in enumerate(stream_values(row)[:4]):
            if not active[c]:
                continue
            start, bd, received = active[c][0]
            if bd.words:
                current[c] = {2 * (w >> 12) + ((w >> 2) & 1) for w in bd.words}
            if word["tvalid"] and can_take:
                received.append((t, word["tdata"]))
            if o["dma_evt_o"][c]["bd_done"]:
                active[c].popleft()
                if c >= 2 and bd.header is not None:
                    received = received[1:]
                finished.append((c, start, t, bd, received))
        banks.append(current)
    return finished, banks


def memory_samples(cycles, hit):
    reads, writes, locks = core_observations(cycles)
    dma, dma_banks = dma_observations(cycles)
    count = 0
    for t, row in enumerate(cycles[:-1]):
        i, o = row["in"], row["out"]
        requests = [[r for r in i["dm_req_i"][3 * c:3 * c + 3] if r["req"]] for c in range(4)]
        if i["rst_n"] and all(requests):
            hit("MEM_ENV_CORE_1")
        banks = [2 * (r["addr"] >> 10) + (r["addr"] & 1) for group in requests for r in group if not r["wide"]]
        dma_set = dma_banks[t]
        unique = (len(banks) == 4 and all(len(group) == 1 for group in requests + dma_set)
                  and len(set(banks + [next(iter(group)) for group in dma_set])) == 8)
        fast = (unique and not o["conf_o"] and not cycles[t + 1]["out"]["conf_o"]
                and all(any(r["gnt"] for r in cycles[t + 1]["out"]["dm_rsp_o"][3 * c:3 * c + 3])
                        for c in range(4))
                and all(word["tvalid"] and can_take for word, can_take in stream_values(row)[:4]))
        count = count + 1 if fast else 0
        if count == 16:
            hit("MEM_SHARE_1")

    for c, start, end, bd, values in dma:
        if len(values) != len(bd.words):
            continue
        first_word, last_word = values[0][0], values[-1][0]
        keys = set(zip(bd.words, (data for _, data in values)))
        linked = False
        if c < 2 and bd.release:
            for core in range(4):
                for at, number, op, value in locks[core]:
                    if number != bd.release.n or op != 1 or value < 64 or at <= last_word:
                        continue
                    release = next((t for t, n, op, _ in locks[core] if t > at and n == number and op == 0),
                                   len(cycles))
                    actual = {(address, data) for t, address, data in reads[core] if at < t < release}
                    if keys <= actual:
                        hit("MEM_LOCKED_1")
                        linked = True
                        break
        if c >= 2 and bd.acquire:
            for core in range(4):
                for at, number, op, value in locks[core]:
                    if number != bd.acquire.n or op != 0 or value in (0, 1) or not start < at < first_word:
                        continue
                    acquire = max((t for t, n, op, _ in locks[core] if n == number and op == 1 and t < at),
                                  default=at)
                    actual = {(address, data) for t, address, data in writes[core] if acquire < t < at}
                    if keys <= actual:
                        hit("MEM_LOCKED_2")
                        linked = True
                        break
        if linked:
            if len({2 * (word >> 12) + ((word >> 2) & 1) for word in bd.words}) > 1:
                hit("MEM_LOCKED_4")
            if cycles[0]["label"].startswith("random") and any(
                    cycles[t + 1]["out"]["conf_o"] for t, _ in values if t + 1 < len(cycles)):
                hit("MEM_LOCKED_5")

    for writer in range(4):
        for reader in range(4):
            if writer == reader:
                continue
            for rev, number, op, _ in locks[writer]:
                if op:
                    continue
                written = {(addr, value) for t, addr, value in writes[writer] if t < rev}
                for acq, lock, op, val in locks[reader]:
                    if acq > rev and lock == number and op == 1 and val >= 64:
                        if written & {(addr, value) for t, addr, value in reads[reader] if t > acq}:
                            hit("MEM_LOCKED_3")

    label = cycles[0]["label"]
    if label.startswith("neighbour ") and label.endswith(" absent"):
        absent = int(label.split()[1])
        if all(not row["in"]["lk_req_i"][absent]["req"]
               and not any(req["req"] or req["commit"]
                           for req in row["in"]["dm_req_i"][3 * absent:3 * absent + 3])
               for row in cycles):
            if any(all(any(r["gnt"] for r in row["out"]["dm_rsp_o"][3 * c:3 * c + 3])
                       for c in range(4) if c != absent) for row in cycles):
                hit(f"MEM_ENV_STATIC_1_{absent}")


def sample(cycles, hit):
    found = set()
    cfg_samples(cycles, found.add)
    stream_samples(cycles, found.add)
    memory_samples(cycles, found.add)
    for name in sorted(found):
        hit(name)
    if cycles[0]["label"].startswith("random"):
        print(f"Random coverage {len(found)}/{len(POINTS)}")
