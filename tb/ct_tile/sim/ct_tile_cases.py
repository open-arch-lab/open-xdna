"""External software, sources, sinks and neighboring tile transactions."""

import random
import sys
from collections import deque
from pathlib import Path

from ct_tile_model import BUS, CASC, CTRL, DONE, IMAGES, INPUT, LOCK, M, OUTPUT, STATUS, image_words, vector

sys.path.append(str(Path(__file__).resolve().parents[2] / "dma_engine" / "sim"))
from dma_engine_cases import descriptor
from dma_engine_model import odd_parity

SPEEDS = ("now", "random", "long")
OPTIONS = ("O1", "O2", "Os")


def gap(rng, speed):
    if speed == "now":
        return 0
    if speed == "random":
        return rng.choice((0, 0, 1, 2, 5))
    return rng.randrange(24, 55) if rng.randrange(8) == 0 else 0


class Source:
    def __init__(self, rng, speed):
        self.rng, self.speed = rng, speed
        self.words = deque()
        self.next = 0

    def offer(self, cycle):
        if self.words and cycle >= self.next:
            return self.words[0]

    def take(self, cycle):
        self.words.popleft()
        self.next = cycle + 1 + gap(self.rng, self.speed)


class Sink:
    def __init__(self, rng, speed):
        self.rng, self.speed = rng, speed
        self.next = 0
        self.count = 0
        self.block = False

    def ready(self, cycle):
        if self.block or cycle < self.next:
            return False
        self.next = cycle + 1 + gap(self.rng, self.speed)
        return True


class Board:
    def __init__(self, ports, rng, speed, strap=7, east=True):
        self.ports, self.rng, self.speed = ports, rng, speed
        self.static = dict(nbr_i=strap, col_i=rng.randrange(128), row_i=rng.randrange(32))
        self.east = east
        self.t = 0
        self.sources = {}
        self.sinks = {}
        self.peer = None
        self.y = {}
        self.base = ports.idle()

    def source(self, pin, speed=None):
        self.sources[pin] = src = Source(self.rng, speed or self.speed)
        return src

    def sink(self, pin, speed=None):
        self.sinks[pin] = sink = Sink(self.rng, speed or self.speed)
        return sink

    def reset(self, length=4, **fields):
        p = self.ports
        previous = getattr(p, "static", self.static)
        yield self.base | previous | dict(rst_n=0) | fields
        p.static, p.east = self.static, self.east
        self.sources.clear()
        self.sinks.clear()
        self.peer = None
        self.y = {}
        for _ in range(length - 1):
            yield self.base | self.static | dict(rst_n=0)
        self.t = 0

    def tick(self, **fields):
        x = self.base | self.static | fields
        offers = {}
        for pin, src in self.sources.items():
            word = src.offer(self.t)
            if word is None:
                continue
            offers[pin] = word
            d, k = pin
            if k < 0:
                x[f"casc_{d}_valid_i"] = 1
                x[f"casc_{d}_data_i"] = word
            else:
                name = f"ss_{d}_i"
                x[name] = x[name].copy()
                x[name][k] = dict(tvalid=1, tdata=word[0], tlast=word[1])
        self.ports.offers = offers
        for (d, k), sink in self.sinks.items():
            if sink.ready(self.t):
                if k < 0:
                    x[f"casc_{d}_ready_i"] = 1
                else:
                    x[f"ss_{d}_ready_i"] |= 1 << k
        if self.peer:
            self.peer.drive(x)
        y = self.y = yield x
        for d, k in offers:
            ready = y[f"casc_{d}_ready_o"] if k < 0 else y[f"ss_{d}_ready_o"] >> k & 1
            if ready:
                self.sources[d, k].take(self.t)
        for (d, k), sink in self.sinks.items():
            if k < 0:
                sink.count += x[f"casc_{d}_ready_i"] and y[f"casc_{d}_valid_o"]
            else:
                sink.count += (x[f"ss_{d}_ready_i"] >> k & 1) and y[f"ss_{d}_o"][k]["tvalid"]
        if self.peer:
            self.peer.observe(x, y)
        self.t += 1
        return y

    def delay(self, n):
        for _ in range(n):
            yield from self.tick()

    def until(self, condition, why, limit=12000):
        for _ in range(limit):
            if condition():
                return
            yield from self.tick()
        raise AssertionError(f"{why} timeout at {self.t}, transfers {[s.count for s in self.sinks.values()]}")

    def cfg(self, a, w=None):
        for _ in range(1100):
            y = yield from self.tick(cfg_req_i=1, cfg_addr_i=a, cfg_we_i=int(w is not None), cfg_wdata_i=w or 0)
            if y["cfg_ack_o"]:
                return y["cfg_rdata_o"]
        raise AssertionError(f"lost cfg {a:#x}")

    def route(self, src, dst, sid=None, drop=False):
        if sid is None:
            value = 0x80000000 | src
        else:
            arb, sel = (2, 1) if drop else (4, 0)
            slot = self.rng.randrange(4)
            yield from self.cfg(0x3f200 + 16 * src + 4 * slot, sid << 24 | 0x1f0100 | sel << 4 | arb)
            value = 0xc0000000 | int(drop) << 7 | 8 << sel | arb
        yield from self.cfg(0x3f000 + 4 * dst, value)
        yield from self.cfg(0x3f100 + 4 * src, 0x80000000 | int(sid is not None) << 30)

    def load(self, name):
        end = 0
        for a, w in image_words(IMAGES[name]):
            yield from self.cfg(a, w)
            end = max(end, a)
        for a in range(end + 4, (end & ~15) + 48, 4):
            yield from self.cfg(a, 0)

    def dma(self, program, sid):
        ids = self.rng.sample([i for i in range(16) if i not in (8, 9)], 4)
        if program == "t_bus":
            ids[2:] = [8, 9]
        for j, bd in enumerate(ids):
            send = j >= 2
            chain = None if send and program == "t_bus" else ids[j ^ 1]
            header = (0, sid, 0) if send and sid is not None else None
            words = descriptor(0x200 + 64 * j, 16, header=header, chain=chain,
                               acquire=(3 if send else 0, -1), release=(2 if send else 1, 1))
            for index, word in enumerate(words):
                yield from self.cfg(0x1d000 + 32 * bd + 4 * index, word)
        for j, v in enumerate((2, 0, 2, 0)):
            yield from self.cfg(LOCK + 16 * j, v)
        if program != "t_bus":
            yield from self.cfg(0x1de14, ids[2])
        yield from self.cfg(0x1de04, ids[0])


def run(p, rng, program, option, speed, packets=(False, False), rounds=1, mixed=False, stop=None):
    b = Board(p, rng, speed)
    yield from b.reset(rng.randint(4, 10) if mixed else 4)
    yield from b.load(program + "." + option)
    # O1 and Os have identical bytes. Check a different image word for
    # each build so sampling can also verify the selected variant.
    yield from b.cfg(0x20000 + 4 * OPTIONS.index(option))
    pin, pout = ("s", rng.randrange(6)), ("s", rng.randrange(4))
    if mixed:
        di, do = rng.choices("swne", k=2)
        pin = di, rng.randrange(6 if di == "s" else 4)
        pout = do, rng.randrange(6 if do == "n" else 4)
        yield from install_control(b, pin, pout)
    src = b.source(pin)
    sink = b.sink(pout)
    si, so = [rng.randrange(32) if flag else None for flag in packets]
    dma = program not in ("t_strm", "t_b")
    if program != "t_b":
        yield from b.route(INPUT[pin[0]] + pin[1], int(dma), si, si is not None)
    yield from b.route(int(dma), OUTPUT[pout[0]] + pout[1], so)
    if dma:
        yield from b.dma(program, so)
    if program == "t_a":
        west = rng.randrange(2) if mixed else option == "Os"
        yield from b.cfg(CASC, int(west))
        b.peer = North(b, "w" if west else "n")
    if program == "t_b":
        yield from b.cfg(LOCK, 1)
        yield from b.cfg(LOCK + 16, 0)
        east = rng.randrange(2) if mixed else option == "Os"
        yield from b.cfg(CASC, 2 * int(east))
        casc = b.sink(("e" if east else "s", -1))
    for r in range(rounds):
        if r:
            if program == "t_bus":
                yield from b.cfg(BUS, 0)
            yield from b.cfg(CTRL, 2)
            yield from b.delay(8)
            assert (yield from b.cfg(STATUS)) == 2
        yield from b.cfg(CTRL, 0)
        yield from b.cfg(CTRL, 1)
        n = {"t_a": 64, "t_b": 4, "t_strm": 64}.get(program, 128)
        if not r and stop in ("LOCK", "READ"):
            yield from stopped(b, stop)
        if not r and stop == "WRITE":
            sink.block = True
        if not r and stop == "CASCADE":
            b.peer.defer = True
        if program == "t_b":
            if mixed:
                yield from pause(b)
                yield from background(b)
            yield from south(b, sink)
        for j in range(0 if program == "t_b" else n):
            if si is not None and j % 16 == 0:
                src.words.append((odd_parity(si), 0))
            src.words.append((rng.getrandbits(32), int(j % 16 == 15)))
        if not r and stop == "WRITE":
            yield from stopped(b, stop)
            sink.block = False
        if not r and stop == "CASCADE":
            yield from stopped(b, stop)
            b.peer.src.next = b.t
            b.peer.defer = False
        if program == "t_bus":
            for _ in range(500):
                if (yield from b.cfg(STATUS)) & 1 << 21:
                    break
            else:
                raise AssertionError("no pbus stall")
            yield from stopped(b, "BUS")
            if mixed:
                yield from pause(b)
            yield from b.cfg(BUS, 1)
        if mixed and program != "t_b":
            if program != "t_bus":
                yield from pause(b)
            yield from background(b)
        total = (n + (n // 16 if so is not None else 0)) * (r + 1)
        yield from b.until(lambda: b.y["core_done_o"] and sink.count == total, program)
        assert not src.words
        if program == "t_b":
            assert casc.count == 4
        if program == "t_a":
            assert b.peer.blocks == 4 and not b.peer.src.words
        yield from b.delay(10)
        if dma:
            for base in (0x800, 0x900, 0xa00, 0xb00):
                for j in range(16):
                    yield from b.cfg(base + 4 * j)
        assert (yield from b.cfg(STATUS)) == DONE
    yield from b.delay(8)


def directed(p):
    yield "addresses", addresses(p)
    yield "reset_edges", reset_edges(p)
    for i in range(8):
        yield f"bridge_{i}", bridge(p, random.Random(i), i, i != 7, "now" if i % 2 else "random")
    yield "same", same(p)
    yield "visitors", visitors(p, random.Random(3))
    yield "restart", restart(p, random.Random(42))
    for name, reason in (("t_lock", "LOCK"), ("t_strm", "READ"), ("t_strm", "WRITE"), ("t_a", "CASCADE")):
        yield "free_" + reason, run(p, random.Random(70), name, "O1", "now", stop=reason)
    for j, name in enumerate(("t_strm", "t_lock", "t_bus", "t_a", "t_b")):
        for k, opt in enumerate(OPTIONS):
            flags = (j in (1, 2, 3) and k != 1, j in (1, 2, 3) and k != 2)
            yield f"{name}_{opt}", run(p, random.Random(120 + 3 * j + k), name, opt, SPEEDS[k], flags, 2 if not k and j < 3 else 1)


def random_trace(p, rng):
    strap = rng.randrange(8)
    yield from bridge(p, rng, strap, strap != 7, "random")
    yield from restart(p, rng)
    yield from visitors(p, rng)
    yield from traffic(p, rng)


class North:
    """Grant a previous store, commit it, and return the transformed block on release."""

    def __init__(self, board, direction):
        self.board = board
        self.src = board.source((direction, -1))
        self.delay = self.lock_delay = 0
        self.previous = None
        self.gnt = self.lk = 0
        self.memory = {}
        self.blocks = 0

    def drive(self, x):
        if self.previous:
            x["dm_n_rsp_i"] = [{}, {}, dict(gnt=self.gnt, gtag=self.previous["tag"])]
        x["lk_n_gnt_i"] = self.lk

    def observe(self, x, y):
        b = self.board
        r = y["dm_n_req_o"][2]
        if self.gnt and r["commit"]:
            old = self.previous
            for j in range(8):
                if old["wmask"] >> j & 1:
                    self.memory[(old["addr"] & ~1) * 16 + 4 * j] = old["wdata"] >> (32 * j) & M
        self.previous = r if r["req"] else None
        self.gnt = 0
        if self.previous:
            if self.delay <= 0:
                self.delay = gap(b.rng, b.speed) + 1
            self.delay -= 1
            self.gnt = int(self.delay == 0)
        lock = y["lk_n_req_o"]
        self.lk = 0
        if x["lk_n_gnt_i"]:
            if not lock["op"]:
                assert len(self.memory) == 16
                response = [(self.memory[0x800 + 4 * j] * 3 & M) ^ j for j in range(16)]
                self.memory.clear()
                self.src.words.append(vector(response))
                self.src.next = 100000 if getattr(self, "defer", False) else b.t + 1 + gap(b.rng, b.speed)
                self.blocks += 1
        elif lock["req"]:
            if not self.lock_delay:
                self.lock_delay = 1 + min(gap(b.rng, b.speed), 8)
            self.lock_delay -= 1
            self.lk = int(self.lock_delay == 0)


def lock_request(b, d, number, op, value):
    r = dict(req=1, id=number, op=op, val=value & 127, tag=b.rng.randrange(16))
    for _ in range(400):
        y = yield from b.tick(**{f"lk_{d}_req_i": r})
        if y[f"lk_{d}_gnt_o"]:
            yield from b.tick()
            return
    raise AssertionError(f"no lock grant from {d}")


def memory_request(b, d, a, data=None, wide=1, channel=None):
    k = (2 if data is not None else b.rng.randrange(2)) if channel is None else channel
    tag = 4 * b.rng.randrange(16) + k
    req = dict(req=1, we=int(data is not None), addr=a >> 4, wide=wide, tag=tag,
               wmask=255 if wide else 15 << ((a >> 4 & 1) * 4), wdata=data or 0)
    for _ in range(40):
        v = [{}, {}, {}]
        v[k] = req
        yield from b.tick(**{f"dm_{d}_req_i": v})
        c = [{}, {}, {}]
        c[k] = dict(commit=1, ctag=tag)
        y = yield from b.tick(**{f"dm_{d}_req_i": c})
        if y[f"dm_{d}_rsp_o"][k]["gnt"]:
            if data is None:
                yield from b.tick()
            return
    raise AssertionError("no memory grant")


def south(b, sink):
    for j in range(4):
        yield from b.delay(gap(b.rng, b.speed))
        yield from lock_request(b, "s", 0, 1, -1)
        for addr in (0x800, 0x820):
            yield from b.delay(gap(b.rng, b.speed))
            yield from memory_request(b, "s", addr, b.rng.getrandbits(256))
        yield from lock_request(b, "s", 1, 0, 1)
        yield from b.until(lambda: sink.count == j + 1, "south checksum")


def install_control(b, exclude_in=None, exclude_out=None):
    available = [d for k, d in enumerate("swne") if (b.static["nbr_i"] | b.east << 3) >> k & 1]

    def choose(suffix, avoid):
        return b.rng.choice([(d, k) for d in available for k in range(suffix[d]) if (d, k) != avoid])

    d, k = choose(dict(s=6, w=4, n=4, e=4), exclude_in)
    b.control = b.source((d, k), "random")
    yield from b.route(INPUT[d] + k, 3)
    d, k = choose(dict(s=4, w=4, n=6, e=4), exclude_out)
    b.response = b.sink((d, k), "random")
    yield from b.route(3, OUTPUT[d] + k)


def cp(b, a, w=None, size=1, posted=False):
    writing = w is not None
    op = 0 if posted else 2 if writing else 1
    rid = b.rng.randrange(32)
    ctl = odd_parity(rid << 24 | op << 22 | (size - 1) << 20 | a)
    b.control.words.append((odd_parity(b.rng.randrange(32)), 0))
    b.control.words.append((ctl, int(not writing)))
    if writing:
        values = [w] if isinstance(w, int) else w
        b.control.words.extend((v, int(k == size - 1)) for k, v in enumerate(values))
    count = b.response.count + 1 + (0 if writing else size)
    if posted:
        yield from b.until(lambda: not b.control.words, "posted control write", 300)
        yield from b.delay(40)
    else:
        yield from b.until(lambda: b.response.count == count, "control response", 300)
        assert not b.control.words


def background(b):
    for addr in (b.rng.choice((0x340f0, 0x140f0, 0x31580, 0x11080, 0x1f090, 0x3ff00)),
                 b.rng.randrange(0x4000, 0xfff0, 4)):
        yield from b.delay(b.rng.randrange(1, 10))
        yield from b.cfg(addr, b.rng.getrandbits(32))
        yield from cp(b, addr)
        yield from cp(b, addr, b.rng.getrandbits(32))
        yield from b.cfg(addr)


def pause(b):
    yield from b.delay(b.rng.randrange(14, 64))
    yield from b.cfg(CTRL, 0)
    yield from b.delay(b.rng.randrange(4, 36))
    yield from b.cfg(CTRL)
    yield from b.cfg(CTRL, 1)


def traffic(p, rng):
    order = ["t_strm", "t_lock", "t_bus", "t_a", "t_b"]
    rng.shuffle(order)
    for name in order[:3]:
        flags = tuple(bool(rng.getrandbits(1)) for _ in range(2)) if name in ("t_lock", "t_bus", "t_a") else (False, False)
        rounds = rng.choice((1, 2)) if name in ("t_strm", "t_lock", "t_bus") else 1
        yield from run(p, rng, name, rng.choice(OPTIONS), rng.choice(SPEEDS), flags, rounds, mixed=True)


STOPS = {"LOCK": 9, "READ": 10, "WRITE": 12, "CASCADE": 14, "BUS": 21}


def stopped(b, reason):
    mask = 1 << STOPS[reason]
    for _ in range(400):
        if (yield from b.cfg(STATUS)) & mask:
            break
    else:
        raise AssertionError(f"missing {reason} stall")
    for a in (0x340f0, 0xc100):
        yield from b.cfg(a, 0xbabe2301 + a)
        assert (yield from b.cfg(a)) == 0xbabe2301 + a
    assert (yield from b.cfg(STATUS)) & mask
    if reason == "WRITE":
        assert any(w["tvalid"] for w in b.y["ss_s_o"])


def restart(p, rng):
    b = Board(p, rng, "random")
    yield from b.reset()
    yield from b.load("t_strm.O1")
    yield from b.cfg(0x20000)
    yield from b.cfg(0xc004, 0xcd89)
    for iteration in range(2):
        if iteration:
            yield from b.reset(rng.randint(5, 9))
            yield from b.cfg(0xc004)
            yield from b.cfg(0x20000)
        src = b.source(("s", 0))
        sink = b.sink(("e", 0))
        yield from b.route(5, 0)
        yield from b.route(0, 19)
        yield from b.cfg(CTRL, 0)
        yield from b.cfg(CTRL, 1)
        src.words.extend((rng.getrandbits(32), int(i == 63)) for i in range(64))
        if not iteration:
            target = rng.randint(4, 42)
            yield from b.until(lambda: sink.count >= target, "interrupted program")
            yield from b.delay(rng.randrange(8))
            assert not b.y["core_done_o"]
            continue
        yield from pause(b)
        yield from b.until(lambda: b.y["core_done_o"] and sink.count == 64, "restart")
        assert (yield from b.cfg(STATUS)) == DONE
        yield from b.delay(6)


def visitors(p, rng):
    b = Board(p, rng, "random")
    yield from b.reset()
    for k in (2, 0, 1):
        req, commit = {}, {}
        for i, d in enumerate("ens"):
            a = 0x2000 + 0x4000 * i
            tag = rng.randrange(16) * 4 + k
            v, c = [{}, {}, {}], [{}, {}, {}]
            v[k] = dict(req=1, we=int(k == 2), wide=1, addr=a >> 4, tag=tag,
                        wmask=255, wdata=rng.getrandbits(256))
            c[k] = dict(commit=1, ctag=tag)
            req[f"dm_{d}_req_i"], commit[f"dm_{d}_req_i"] = v, c
            if k:
                lock = dict(req=1, op=int(k == 1), val=127 if k == 1 else 1, id=8 + i, tag=i)
                req[f"lk_{d}_req_i"] = commit[f"lk_{d}_req_i"] = lock
        yield from b.tick(**req)
        yield from b.tick(**commit)
        yield from b.tick()
        yield from b.delay(gap(rng, "random"))
    for i, d in enumerate("ens"):
        yield from b.cfg(LOCK + 16 * (8 + i))
        a = 0x2000 + 0x4000 * i
        yield from b.cfg(a)
        yield from b.cfg(a + 16, rng.getrandbits(32))
        yield from memory_request(b, d, a + 16, wide=0)
        yield from lock_request(b, d, 8 + i, 0, i + 2)
        yield from b.cfg(LOCK + 16 * (8 + i))


TARGETS = (0xcabc, 0x1f020, 0x1d000, 0x1de08, 0x23fc0, BUS, CASC, 0x340f0, 0x31580,
           0x140f0, 0x11080, 0x3ff00, 0x3ff30)


def same(p):
    b = Board(p, random.Random(200), "now")
    yield from b.reset()
    yield from install_control(b)
    yield from error_status(b)
    for a in TARGETS:
        for data in (M, 0):
            yield from b.cfg(a, data)
            yield from cp(b, a)
            yield from cp(b, a, M ^ data)
            yield from b.cfg(a)
    for n in range(1, 5):
        words = [b.rng.getrandbits(32) for _ in range(n)]
        yield from cp(b, 0xc200, words, n, True)
        yield from cp(b, 0xc200, size=n)
        yield from cp(b, 0xc200, list(reversed(words)), n)
        yield from cp(b, 0xc200, size=n)
    yield from b.delay(12)


def holes():
    # One word in each contiguous unimplemented interval, including target-local gaps.
    from ct_tile_model import RANGES
    result = {hi + 4 for (_, hi), (lo, _) in zip(RANGES, RANGES[1:]) if hi + 4 < lo}
    result.add(0x44000)
    for base in (0x14000, 0x34000):
        result.update(base + j for j in (4, 12, 256, 0x218))
    for base in (0x11000, 0x31500):
        end = 8 if base == 0x11000 else 16
        result.update(base + j for j in (12, 32 + end, 128 + end))
    result.add(0x11004)
    for k in range(16):
        result.update((LOCK + 16 * k + 4, 0x1d018 + 32 * k))
    result.update((0x1f100, 0x1f124, 0x1f12c, 0x1d200, 0x1de20, 0x1df08, 0x1df28,
                   0x30000, 0x31104, 0x31124, 0x31134, 0x31144, 0x31154, 0x31164,
                   0x31174, 0x31184, 0x31600, 0x32008, 0x3203c, 0x3f05c, 0x3f164,
                   0x3f390, 0x3ff08, 0x3ff34))
    return sorted(result)


def addresses(p):
    from ct_tile_model import RANGES
    b = Board(p, random.Random(503), "now")
    yield from b.reset()
    for a in (0x36070, 0x16010):
        yield from b.cfg(a, 1)
        yield from b.cfg(a)
    for a in (0x16010, 0x36070):
        for _ in range(270):
            if not (yield from b.cfg(a)):
                break
        else:
            raise AssertionError("clear timeout")
    for a in (0x6600, 0x23100):
        assert (yield from b.cfg(a)) == 0
    for lo, hi in RANGES:
        for a in sorted({lo, hi}):
            yield from b.cfg(a)
    for a in holes():
        yield from b.cfg(a, M)
        yield from b.cfg(a)
    for a in (0x1f050, BUS, 0x3ff04, 0x11000):
        yield from b.cfg(a, M)
        yield from b.cfg(a)
    for offset in range(4):
        yield from b.cfg(0xc040 + offset, 0xa500 + offset)
        yield from b.cfg(0xc040)
    yield from b.cfg(0x34000, 1 << 31)
    yield from b.cfg(0x340f8)
    yield from b.cfg(0x340fc)
    for _ in range(2):
        yield from b.cfg(0x40004)
    assert (yield from b.cfg(LOCK)) == 2
    yield from b.delay(8)


def reset_edges(p):
    b = Board(p, random.Random(504), "now")
    yield from b.reset()
    for kind in ("wait", "ack", "after"):
        yield from b.cfg(LOCK + 0x80, 23)
        request = dict(cfg_req_i=1, cfg_addr_i=LOCK + 0x80)
        for _ in range({"wait": 2, "ack": 3, "after": 4}[kind]):
            yield from b.tick(**request)
        yield from b.reset(5, **(request if kind == "after" else {}))
        yield from b.cfg(LOCK + 0x80)
    yield from b.delay(4)


def bridge(p, rng, strap, east, style):
    # Connect two physical ports through a circuit.
    b = Board(p, rng, style, strap, east)
    yield from b.reset(4 if strap % 2 else 6)
    available = [d for k, d in enumerate("swne") if (strap | int(east) << 3) >> k & 1]
    di, do = available[0], available[-1]
    src = b.source((di, 0))
    sink = b.sink((do, 1))
    yield from b.route(INPUT[di], OUTPUT[do] + 1)
    if style == "now":
        sink.block = True
        yield from b.delay(20)
    src.words.extend((rng.getrandbits(32), int(i % 8 == 7)) for i in range(48))
    if style == "now":
        yield from b.delay(23)
        sink.block = False
        yield from b.delay(3)
        sink.block = True
        yield from b.tick()
        sink.block = False
    yield from b.until(lambda: sink.count == 48, "bridge")
    assert not src.words
    yield from b.delay(10)


def error_status(b):
    # Bad parity, with TLAST on the first word, sets status bit zero.
    b.control.words.append((0, 1))
    yield from b.until(lambda: not b.control.words, "bad header")
    yield from b.delay(8)
    assert b.y["irq_o"]
    assert (yield from b.cfg(0x3ff30)) == 1
    yield from cp(b, 0x3ff30)
    yield from cp(b, 0x3ff30, 1)
    assert not b.y["irq_o"]
    yield from b.cfg(0x3ff30)
    b.control.words.append((0, 1))
    yield from b.until(lambda: not b.control.words, "second bad header")
    yield from b.delay(8)
    yield from b.cfg(0x3ff30, 1)
    yield from cp(b, 0x3ff30)


# Synthesis-only names are absent from scripts/testpoints.py. Only the
# simulation entry for skewed reset is consumed by run_model.
ARRAY_CHECKS = {
    "TILE_ENV_RST_2": "The array integration script drives staggered resets of two real tiles.",
    "TILE_ENV_DM_1": "The real neighbor variant requires the two-tile integration script.",
    "TILE_RUN_1": "The two real tiles are also exercised by the array integration script.",
    "TILE_LOOP_FREE": "TILE_LOOP_FREE uses array synthesis on the 2 by 2 netlist.",
    "TILE_COMB": "TILE_COMB uses array timing analysis for the dependency list.",
}


EXCLUDED = {"TILE_ENV_RST_2": " ".join(ARRAY_CHECKS.values())}


def make_points():
    from ct_tile_model import RANGES
    points = {
        "TILE_ENV_RST_1_FOUR": "Four low cycles followed by a completed exchange",
        "TILE_ENV_RST_1_LONG": "More than four low cycles followed by a completed exchange",
        "TILE_ENV_DM_1_DELAY": "A denied north store retried, committed and checked through cascade",
        "TILE_RUN_1_SINGLE": "A single tile produces a complete checked stream",
        "TILE_RUN_1_SHARED": "Both locks and 64 committed writes checked at the north boundary",
        "TILE_RUN_1_CASCADE_IN": "Four checked input vectors and corresponding DMA data",
        "TILE_RUN_1_CASCADE_OUT": "Four output vectors and their stream checksums",
        "TILE_RUN_1_STREAM": "Neighbor stream traffic forwarded word for word",
        "TILE_RUN_2_RESTART": "Partial run interrupted by tile reset, retained image completes",
        "TILE_RUN_2_PAUSE": "Disable during execution, read back, resume and finish",
        "TILE_CFG_SAME_1_BUS_READ": "Processor waits for bus enable and produces eight consistent lock-dependent blocks",
        "TILE_CFG_SAME_1_BUS_WRITE": "Eight MM2S blocks without software queue writes",
        "TILE_CFG_SAME_1_CPKT_ERROR": "Parity fault, readback, clear and interrupt deassertion",
        "HS_HOLD_1_ONE": "One blocked cycle followed by transfer of the same word",
        "HS_HOLD_1_MANY": "Several blocked cycles followed by the same word",
        "HS_HOLD_2": "New input accepted while its output was blocked",
        "HS_NO_WAIT_1": "First valid during an extended low ready interval",
        "HS_ORDER_1": "Consecutive handshakes on one checked path",
        "HS_ORDER_2_VALID": "Interrupted source offers while the transfer was in progress",
        "HS_ORDER_2_READY": "Interrupted sink readiness within a checked transfer",
        "CFG_ENV_HOLD_1_WAIT": "Request stable across waiting cycles",
        "CFG_ENV_HOLD_1_ACK": "All request fields still stable at ack",
        "CFG_ENV_HOLD_2": "Request withdrawn on first reset cycle with ack",
        "CFG_ACK_1_TARGET": "Single-cycle register target, three cycles at tile boundary",
        "CFG_ACK_2": "Data memory with five cycles to ack",
        "CFG_ACK_3": "Pending access aborted without a stale ack",
        "CFG_ONCE_1_NEW": "Different transaction immediately after ack",
        "CFG_ONCE_1_SAME": "Two consecutive identical releases, final lock value two",
        "CFG_ONCE_2": "Request still asserted when reset follows ack",
        "CFG_ONCE_3": "Several idle cycles after completion",
        "CFG_RDATA_1": "Nonzero read result",
        "CFG_RDATA_2": "Write ack with zero result",
        "CFG_RDATA_3": "Nonzero read ack at reset entry",
        "CFG_RAZ_WI_2": "All ones written, reserved bits read zero",
    }
    for i in range(8):
        points[f"TILE_ENV_STATIC_1_{i}"] = f"Topology {i} with live traffic"
    for d in "swne":
        points[f"TILE_ENV_EDGE_1_{d}"] = f"Traffic with {d} absent"
    for d in "ens":
        for op in ("ACQ", "REL", "READ", "WRITE"):
            points[f"TILE_ENV_DM_1_{d}_{op}"] = f"Checked {op} by {d} neighbor"
    for op in ("DM", "LOCK"):
        points[f"TILE_ENV_DM_1_ALL_{op}"] = f"All three neighbors complete simultaneous {op} requests"
    for name in ("t_strm", "t_lock", "t_bus", "t_a", "t_b"):
        for option in OPTIONS:
            points[f"TILE_RUN_2_{name}_{option}"] = f"Complete {name}.{option} including drain"
        if name not in ("t_a", "t_b"):
            points[f"TILE_RUN_2_{name}_SOFT"] = f"Two checked {name} runs separated by core reset"
    for kind in ("IN", "OUT"):
        for route in ("PACKET", "CIRCUIT"):
            points[f"TILE_RUN_1_{kind}_{route}"] = f"Complete DMA transfer using {route} on {kind}"
    for a in TARGETS:
        points[f"TILE_CFG_SAME_1_{a:x}"] = f"Both directions of cross-read at {a:#x}"
    for op in ("POST", "READ", "WRITE"):
        for n in range(1, 5):
            points[f"TILE_CFG_SAME_1_{op}_{n}"] = f"Checked {op} packet, {n} words"
    for reason in STOPS:
        points[f"TILE_CFG_FREE_1_{reason}"] = f"Register and DM read and write during {reason}"
    for lo, hi in RANGES:
        for edge, addr in (("FIRST", lo), ("LAST", hi)):
            points[f"CFG_ENV_ADDR_1_{lo:x}_{edge}"] = f"Read boundary {addr:#x}"
    for a in holes():
        points[f"CFG_RAZ_WI_1_{a:x}"] = f"Write and read unimplemented word at {a:#x}"
    return points


POINTS = make_points()


def sample(cycles, hit):
    # All cycles here have passed the scoreboard, including data, tags and TLAST.
    from ct_tile_env import cfg_fields
    from ct_tile_model import RANGES
    hits = set()
    add = hits.add
    probes = set(holes())
    reads = set()
    written = {}
    log = {}
    state = {}
    low = 0
    previous = None
    start = None
    interrupted = False
    image = {}
    option = None
    running = False
    name = None
    finished = None
    soft = None
    traffic_done = False
    for t, cycle in enumerate(cycles):
        x, y = cycle["in"], cycle["out"]
        if not x["rst_n"]:
            if low == 0:
                interrupted = running and not y["core_done_o"] and 0 < out_count < 64
                if start is not None:
                    if y["cfg_ack_o"] and not x["cfg_req_i"]:
                        add("CFG_ENV_HOLD_2")
                        if y["cfg_rdata_o"] == 23:
                            add("CFG_RDATA_3")
                    elif not y["cfg_ack_o"] and t + 1 < len(cycles) and not cycles[t + 1]["out"]["cfg_ack_o"]:
                        add("CFG_ACK_3")
                if previous and previous[0] == t - 1 and cfg_fields(x) == previous[1] and x["cfg_req_i"]:
                    add("CFG_ONCE_2")
            low += 1
            running = False
            finished = soft = previous = start = None
            continue
        if low:
            length = low
            low = 0
            state = {}
            log = {}
            written = {}
            option = None
            name = None
            cp_in = cp_out = main_out = None
            rx, tx = [], []
            ctrl = None
            deferred = None
            stall = None
            stalled_ops = set()
            traffic_done = False
            counts = [0, 0]
            flags = set()
            last_in = last_out = -1
            bubbles = False
            blocked = quiet = 0
            east = False
            remote = retry = acquired = released = 0
            nr = {}
            locks = {}
            visitors_done = set()
            issued_mm = False
            result_reads = set()
            out_count = 0
            in_count = 0
            paused = resumed = False
        if x["cfg_req_i"] and start is None:
            start = t
        if y["cfg_ack_o"] and start is not None:
            fields = cfg_fields(x)
            _, we, addr, w = fields
            a = addr & ~3
            value = y["cfg_rdata_o"]
            age = t - start
            if age >= 2 and all(cfg_fields(c["in"]) == fields for c in cycles[start:t]):
                add("CFG_ENV_HOLD_1_WAIT")
                add("CFG_ENV_HOLD_1_ACK")
            if age == 3 and a == BUS:
                add("CFG_ACK_1_TARGET")
            if age == 5 and a < 0x10000:
                add("CFG_ACK_2")
            if previous and start == previous[0] + 1 and fields != previous[1]:
                add("CFG_ONCE_1_NEW")
            if t + 3 < len(cycles) and all(c["in"]["rst_n"] and not c["in"]["cfg_req_i"]
                                           and not c["out"]["cfg_ack_o"] for c in cycles[t + 1:t + 4]):
                add("CFG_ONCE_3")
            if a == 0x40004 and not we and value == 1 and previous == (start - 1, fields):
                state["double"] = True
            if a == LOCK and not we and state.get("double") and value == 2:
                add("CFG_ONCE_1_SAME")
            previous = t, fields
            start = None
            if we:
                if not value:
                    add("CFG_RDATA_2")
                written[a] = w
                if a in TARGETS:
                    log.setdefault(a, []).append("W")
                if 0x20000 <= a < 0x24000:
                    image[a] = w
                if 0x3f000 <= a < 0x3f05c:
                    m = (a - 0x3f000) // 4
                    state[m] = w
                    if m == 3:
                        cp_in = w & 31
                    elif m >= 5 and w & 31 == 3 and not w >> 30 & 1:
                        cp_out = m
                    elif m >= 5:
                        main_out = m
                if a == 0x1de14:
                    issued_mm = True
                if a == CTRL and w == 2:
                    soft = finished
                    running = False
                if a == CTRL and w == 0 and running:
                    paused = True
                if a == CTRL and w == 1 and running and paused and state.get("paused_read"):
                    resumed = True
                if a == CTRL and w == 1 and not running:
                    matches = [key for key, im in IMAGES.items() if key.endswith("." + str(option))
                               and all(image.get(b) == v for b, v in image_words(im) if b >= 0x20000)]
                    assert len(matches) == 1, "coverage could not identify loaded program"
                    name = matches[0].split(".")[0]
                    running = True
                    out_count = in_count = 0
                    result_reads.clear()
                    counts = [0, 0]
                    paused = resumed = False
                    state["paused_read"] = False
                    stall = None
            else:
                if value:
                    add("CFG_RDATA_1")
                if a in TARGETS:
                    log.setdefault(a, []).append("R")
                    if "WrwR" in "".join(log[a]):
                        add(f"TILE_CFG_SAME_1_{a:x}")
                if a in probes and written.get(a) == M and value == 0:
                    add(f"CFG_RAZ_WI_1_{a:x}")
                if a == 0x1f050 and written.get(a) == M and value == 63:
                    add("CFG_RAZ_WI_2")
                if a == addr:
                    reads.add(a)
                if 0x20000 <= a < 0x2000c and a in image and image[a] == value:
                    option = OPTIONS[(a - 0x20000) // 4]
                if a == CTRL and not value and not y["core_enable_o"] and paused:
                    state["paused_read"] = True
                if a == 0x3ff30 and value == 1 and y["irq_o"]:
                    state["error"] = True
                if a == 0x3ff30 and state.get("error") and value == 0 and not y["irq_o"]:
                    add("TILE_CFG_SAME_1_CPKT_ERROR")
                if running and y["core_done_o"] and (a & ~0x33c) == 0x800:
                    result_reads.add(a)
                if a == STATUS and running:
                    for reason, bit in STOPS.items():
                        if value & (1 << bit) and y["core_stall_o"]:
                            if stall == reason and len(stalled_ops) == 4:
                                add("TILE_CFG_FREE_1_" + reason)
                                if reason == "BUS":
                                    state["bus_wait"] = True
                            stall, stalled_ops = reason, set()
                    if value == DONE and y["core_done_o"] and y["irq_o"]:
                        n = dict(t_a=64, t_b=4, t_strm=64).get(name, 128)
                        out_packet = state[main_out] >> 30 & 1
                        in_packet = state.get(1, 0) >> 30 & 1
                        assert out_count == n + out_packet * (n // 16)
                        assert in_count == (0 if name == "t_b" else n + in_packet * (n // 16))
                        if name == "t_a":
                            assert remote == 64 and acquired == released == counts[0] == 4
                            add("TILE_RUN_1_SHARED")
                            add("TILE_RUN_1_CASCADE_IN")
                            if retry:
                                add("TILE_ENV_DM_1_DELAY")
                        if name == "t_b":
                            assert counts[1] == 4
                            add("TILE_RUN_1_CASCADE_OUT")
                        if name == "t_bus" and not issued_mm and state.get("bus_wait") and written.get(BUS) == 1:
                            add("TILE_CFG_SAME_1_BUS_READ")
                            add("TILE_CFG_SAME_1_BUS_WRITE")
                        if name in ("t_lock", "t_bus", "t_a"):
                            assert len(result_reads) == 64, "missing final DMA buffer readback"
                            add("TILE_RUN_1_IN_" + ("PACKET" if in_packet else "CIRCUIT"))
                            add("TILE_RUN_1_OUT_" + ("PACKET" if out_packet else "CIRCUIT"))
                        if name == "t_strm":
                            add("TILE_RUN_1_SINGLE")
                            if interrupted:
                                add("TILE_RUN_2_RESTART")
                        add(f"TILE_RUN_2_{name}_{option}")
                        if soft == name:
                            add(f"TILE_RUN_2_{name}_SOFT")
                        if resumed:
                            add("TILE_RUN_2_PAUSE")
                        finished = name
                        running = False
            if stall and a in (0xc100, 0x340f0) and y["core_stall_o"]:
                stalled_ops.add((a, we))
        if stall and not y["core_stall_o"]:
            stall = None
        if y["lk_n_req_o"]["req"] and x["lk_n_gnt_i"]:
            if y["lk_n_req_o"]["op"]:
                acquired += 1
            else:
                released += 1
        st = y["dm_n_req_o"][2]
        if st["commit"]:
            if x["dm_n_rsp_i"][2].get("gnt"):
                remote += 1
            else:
                retry += 1
        for d in "nw":
            counts[0] += x[f"casc_{d}_valid_i"] and y[f"casc_{d}_ready_o"]
        for d in "se":
            counts[1] += x[f"casc_{d}_ready_i"] and y[f"casc_{d}_valid_o"]
        for d in "ens":
            if y[f"lk_{d}_gnt_o"]:
                op = cycles[t - 1]["in"][f"lk_{d}_req_i"]
                if op.get("req"):
                    locks[d, op["op"]] = True
            for k, rsp in enumerate(y[f"dm_{d}_rsp_o"]):
                if rsp["gnt"] and x[f"dm_{d}_req_i"][k].get("commit"):
                    old = cycles[t - 1]["in"][f"dm_{d}_req_i"][k]
                    if old["we"]:
                        nr[d, old["addr"]] = old["wdata"]
                if rsp["rvalid"]:
                    old = cycles[t - 2]["in"][f"dm_{d}_req_i"][k]
                    if old.get("wide") and nr.get((d, old["addr"])) == rsp["rdata"]:
                        visitors_done.add(d)
                        for op in ("READ", "WRITE"):
                            add(f"TILE_ENV_DM_1_{d}_{op}")
                if len(visitors_done) == 3 and state.get("simultaneous"):
                    add("TILE_ENV_DM_1_ALL_DM")
            if d in visitors_done and (d, 1) in locks and (d, 0) in locks:
                add(f"TILE_ENV_DM_1_{d}_ACQ")
                add(f"TILE_ENV_DM_1_{d}_REL")
        if all(y[f"dm_{d}_rsp_o"][2]["gnt"] and x[f"dm_{d}_req_i"][2].get("commit") for d in "ens"):
            state["simultaneous"] = True
        if all(y[f"lk_{d}_gnt_o"] for d in "ens"):
            state["locks"] = True
        if len(visitors_done) == 3 and state.get("locks") and len(locks) == 6:
            add("TILE_ENV_DM_1_ALL_LOCK")
        if main_out is None and cp_in is None:
            continue
        accepted = False
        for d in INPUT:
            for k, word in enumerate(x[f"ss_{d}_i"]):
                if not word.get("tvalid") or not (y[f"ss_{d}_ready_o"] >> k & 1):
                    continue
                if INPUT[d] + k == cp_in:
                    rx.append(word["tdata"])
                    if word["tlast"]:
                        if len(rx) >= 2:
                            ctl = rx[1]
                            ctrl = ctl & 0xfffff, ctl >> 22 & 3, 1 + (ctl >> 20 & 3)
                            if ctrl[1] == 0:
                                deferred, ctrl = ctrl, None
                        rx = []
                else:
                    if last_in >= 0 and bubbles:
                        flags.add("HS_ORDER_2_VALID")
                    last_in = t
                    bubbles = False
                    in_count += 1
                    accepted = True
                    east |= d == "e"
            for k, word in enumerate(y[f"ss_{d}_o"]):
                m = OUTPUT[d] + k
                ready = x[f"ss_{d}_ready_i"] >> k & 1
                if m == cp_out and word["tvalid"] and ready:
                    tx.append(word["tdata"])
                    if word["tlast"]:
                        a, op, n = ctrl
                        assert len(tx) == (1 if op == 2 else n + 1)
                        if a in TARGETS:
                            log.setdefault(a, []).append("w" if op == 2 else "r")
                        if a == 0xc200:
                            add(f"TILE_CFG_SAME_1_{'WRITE' if op == 2 else 'READ'}_{n}")
                            if deferred == (a, 0, n) and op == 1:
                                add(f"TILE_CFG_SAME_1_POST_{n}")
                                deferred = None
                        tx, ctrl = [], None
                if m != main_out:
                    continue
                if not ready:
                    quiet += 1
                else:
                    quiet = 0
                if not word["tvalid"]:
                    continue
                if not ready:
                    if not blocked and quiet > 16:
                        flags.add("HS_NO_WAIT_1")
                    if accepted:
                        flags.add("HS_HOLD_2")
                    blocked += 1
                    continue
                if blocked:
                    flags.add("HS_HOLD_1_ONE" if blocked == 1 else "HS_HOLD_1_MANY")
                    if last_out >= 0:
                        flags.add("HS_ORDER_2_READY")
                if t == last_out + 1:
                    flags.add("HS_ORDER_1")
                blocked = 0
                last_out = t
                east |= d == "e"
                out_count += 1
                if name is None and in_count == out_count == 48 and word["tlast"]:
                    traffic_done = True
        if last_in >= 0 and not any(w.get("tvalid") for d in INPUT for w in x[f"ss_{d}_i"]):
            bubbles = True
        if traffic_done:
            tag = x["nbr_i"]
            add(f"TILE_ENV_STATIC_1_{tag}")
            for i, d in enumerate("swne"):
                if (d == "e" and tag == 7 and not east) or (d != "e" and not tag >> i & 1):
                    add(f"TILE_ENV_EDGE_1_{d}")
            add("TILE_RUN_1_STREAM")
            add("TILE_ENV_RST_1_FOUR" if length == 4 else "TILE_ENV_RST_1_LONG")
            if tag % 2 == 0 or not cycle["label"].startswith("bridge_"):
                hits.update(flags)
            else:
                hits.update(f for f in flags if not f.startswith("HS_ORDER_2"))
            traffic_done = False
    for lo, hi in RANGES:
        for edge, addr in (("FIRST", lo), ("LAST", hi)):
            if addr in reads:
                add(f"CFG_ENV_ADDR_1_{lo:x}_{edge}")
    for point in hits:
        hit(point)
