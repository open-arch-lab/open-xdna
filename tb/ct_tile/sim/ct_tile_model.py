"""Software scoreboard for compiled tile workloads. All observations are at the pins."""

import json
from collections import defaultdict, deque
from pathlib import Path

M = 0xffffffff
IMAGES = json.loads(Path(__file__).with_name("programs.json").read_text())
INPUT = dict(s=5, w=11, n=15, e=19)
OUTPUT = dict(s=5, w=9, n=13, e=19)
RANGES = (
    (0, 0xfffc), (0x11000, 0x110fc), (0x14000, 0x14ffc), (0x16010, 0x16010),
    (0x1d000, 0x1d1fc), (0x1d200, 0x1dffc), (0x1f000, 0x1f12c),
    (0x20000, 0x23ffc), (0x30000, 0x314fc), (0x31500, 0x315fc),
    (0x31600, 0x32ffc), (0x34000, 0x34ffc), (0x36060, 0x36060),
    (0x36070, 0x36070), (0x3f000, 0x3ff2c), (0x3ff30, 0x3ff30),
    (0x3ff34, 0x3fffc), (0x40000, 0x43ffc),
)
CTRL = 0x32000
STATUS = 0x32004
BUS = 0x32038
CASC = 0x36060
LOCK = 0x1f000
DONE = 1 << 20
STALL = 0x20d7fc


def image_words(image):
    for section, offset in (("program_memory", 0x20000), ("data_memory", -0x70000)):
        for start, words in image[section].items():
            for n, word in enumerate(words.split()):
                yield offset + int(start, 0) + n * 4, int(word, 16)


def parity(word):
    return word | ((1 ^ (word.bit_count() & 1)) << 31)


def vector(words):
    return sum(w << (32 * k) for k, w in enumerate(words))


def latency(addr):
    if addr < 0x10000:
        return 5
    if 0x20000 <= addr < 0x24000:
        return 4
    return 3 if any(lo <= addr <= hi for lo, hi in RANGES) else 2


def reg_mask(a):
    if a < 0x10000 or 0x20000 <= a < 0x24000:
        return M
    if a in (CTRL, CASC):
        return 3
    if a == BUS:
        return 1
    if LOCK <= a < LOCK + 256 and not a % 16:
        return 63
    if a in (0x1de00, 0x1de08):
        return 0x3ff1a
    if a in (0x1de10, 0x1de18):
        return 0xff12
    if 0x1d000 <= a < 0x1d200:
        return (0xfffffff, 0xffff0000, 0x3ffffff, 0x1fffffff,
                0x1ffffff, 0xfffdffef, 0, 0)[a // 4 % 8]
    if 0x3f000 <= a < 0x3f05c:
        return 0xc00000ff
    if 0x3f100 <= a < 0x3f164:
        return 0xc0000000
    if 0x3f200 <= a < 0x3f390:
        return 0x1f1f0137
    if a in (0x3ff00, 0x3ff04):
        return 0x3f3f3f3f
    for base in (0x14000, 0x34000):
        if a == base:
            return 0xff00
        if a - base in (240, 244):
            return M
    for base, size in ((0x31500, 16), (0x11000, 8)):
        if a == base or a == base + 4 and size == 16:
            return 0x7f7f7f7f
        if a == base + 8:
            return 0x7f7f if size == 8 else 0x7f7f7f7f
        if 0 <= a - base - 128 < size or 0 <= a - base - 32 < size:
            return M
    return 0


def vacant():
    return dict(req=0, we=None, wide=None, addr=None, tag=None, wmask=None,
                wdata=None, commit=0, ctag=None)


class Model:
    FOLLOWS = True

    def __init__(self, ports):
        self.ports = ports
        self.defined = False
        self.mem = {}
        self.reset()

    def reset(self):
        self.t = self.timer = 0
        self.reg = defaultdict(int, {CTRL: 2})
        self.out_id = 0
        self.route_ages = defaultdict(deque)
        self.moved = defaultdict(int)
        self.pending = None
        self.clear = {}
        self.program = None
        self.started = self.done = False
        self.phase = "reset"
        self.age = 0
        self.active = [None, None]
        self.prev_stall = 0
        self.casc_wait = [False, False]
        self.cascade = deque()
        self.outputs = defaultdict(deque)
        self.held = {}
        self.cp = []
        self.scheduled = {}
        self.cp_busy = False
        self.slaves = {}
        self.masters = {}
        self.slots = {}
        self.count = defaultdict(int)
        self.reads = {}
        self.requests = {}
        self.grants = set()
        self.lock_seen = set()
        self.tx_lock = None
        self.store = None
        self.release = False
        self.round_reset()

    def round_reset(self):
        self.data = []
        self.acc = 7
        self.remote = deque()
        self.replies = deque()
        self.owned = False
        self.blocks = self.cascades = 0
        self.bus_options = defaultdict(lambda: {0, 1})
        self.emitted = 0
        self.last_event = 0
        self.payload_blocks = 0
        self.events = [0] * 6
        self.bus_buffers = {}

    def identify(self):
        for name, image in IMAGES.items():
            if all(self.mem.get(a) == w for a, w in image_words(image) if a >= 0x20000):
                self.program = name.split(".")[0]
                return
        raise AssertionError("CORE_CONTROL enabled without a complete program image")

    def running(self, done):
        return self.phase == "run" and self.started and self.reg[CTRL] & 1 and not done

    def read(self, a, done):
        if a == STATUS:
            value = int(self.running(done)) | (int(self.phase != "run") << 1) | (done << 20)
            if self.started and not done:
                return value, M ^ STALL
            return value
        if a in (0x16010, 0x36070):
            return int(a in self.busy_at_start)
        if a == 0x340f8:
            return self.timer & M
        if 0x40000 <= a < 0x44000:
            address = LOCK + (a >> 10 & 15) * 16
            val = (a >> 2 & 127) - 128 * (a >> 8 & 1)
            old = self.reg[address]
            if a & 512 and val >= 0:
                return int(old == val)
            if a & 512 and old + val < 0:
                return 0
            self.reg[address] = (old + val) % 64
            return 1
        if a < 0x10000 or 0x20000 <= a < 0x24000:
            return self.mem.get(a)
        return self.reg[a]

    def write(self, a, w):
        if a in (0x16010, 0x36070):
            if w & 1 and a not in self.clear:
                self.clear[a] = self.t
            return
        if a < 0x10000 or 0x20000 <= a < 0x24000:
            self.mem[a] = w
            return
        if a == 0x3ff30:
            self.reg[a] = 1 if w == -1 else self.reg[a] & ~w
            return
        if a == 0x34000 and w >> 31:
            self.next_timer = 0
        if a == CTRL and w & 1 and not self.started:
            self.identify()
        if a in (0x1de04, 0x1de14):
            self.reg[a] = w & 15
            return
        self.reg[a] = w & reg_mask(a)
        if 0x3f000 <= a < 0x3f05c:
            self.masters[(a - 0x3f000) // 4] = self.reg[a]
        if 0x3f100 <= a < 0x3f164:
            self.slaves[(a - 0x3f100) // 4] = self.reg[a]
        if 0x3f200 <= a < 0x3f390:
            self.slots[(a - 0x3f200) // 4] = self.reg[a]

    def configuration(self, x, y, done):
        self.busy_at_start = set(self.clear)
        for a, start in list(self.clear.items()):
            line = self.t - start - (1 if a == 0x36070 else 2)
            if line >= 0:
                if a == 0x36070:
                    for j in range(4):
                        self.mem[0x20000 + 16 * line + 4 * j] = 0
                else:
                    for bank in range(4):
                        for j in range(8):
                            self.mem[bank * 16384 + line * 32 + j * 4] = 0
            if line == (1023 if a == 0x36070 else 511):
                del self.clear[a]
        if self.pending:
            a, w, we, start, lo, hi, data = self.pending
            if self.t == start + 1 and lo == 3:
                if we:
                    self.write(a, w)
                else:
                    data = self.read(a, done)
                    if a == STATUS:
                        self.status_running = self.running(done)
            if we and ((self.t == start + 1 and lo == 4) or (self.t == start + 2 and lo == 5)):
                self.write(a, w)
            if y["cfg_ack_o"]:
                self.pending = None
            else:
                self.pending = a, w, we, start, lo, hi, data
        elif x["cfg_req_i"]:
            a = x["cfg_addr_i"] & ~3
            we = x["cfg_we_i"]
            lo = latency(a)
            hi = lo
            if self.cp_busy:
                hi += 6
            if self.program == "t_bus" and self.reg[BUS] and self.started and not done:
                hi += 4
            if lo == 4 and self.started and not done:
                hi += 16
            if lo == 5 and self.started and not done and a < 0x4000:
                hi += 16
            data = self.mem.get(a) if not we and lo > 3 else 0
            self.pending = a, x["cfg_wdata_i"], we, self.t, lo, hi, data

    def control_packet(self, x):
        if len(self.cp) == 1:
            assert self.cp[0] == 0
            self.scheduled[self.t + 3] = 0x3ff30, -1
            self.cp = []
            return
        h, ctl, *words = self.cp
        self.cp = []
        op = ctl >> 22 & 3
        n = 1 + (ctl >> 20 & 3)
        a = ctl & 0xfffff
        assert h.bit_count() % 2 and ctl.bit_count() % 2
        assert not a % 4 and (a & 15) + n * 4 <= 16 and op != 3
        if op != 1:
            assert len(words) == n
            for j, w in enumerate(words):
                target = self.t + 5 + sum(latency(a + 4 * i) + 1 for i in range(j))
                self.scheduled[target + int(a < 0x10000)] = a + 4 * j, w
        if op:
            header = parity(x["col_i"] << 21 | x["row_i"] << 16 | (op == 2) << 5 | (ctl >> 24 & 31))
            delay = 3 + sum(latency(a + 4 * j) + 1 for j in range(n)) + 6
            self.outputs[3].append((header, int(op == 2), self.t + delay))
            if op == 1:
                for j in range(n):
                    self.outputs[3].append((self.read(a + 4 * j, 0), int(j + 1 == n), self.t + delay + j + 1))
            self.cp_busy = True

    def match(self, slave, master, sid):
        cfg = self.masters.get(master, 0)
        if not cfg >> 31 or not self.slaves.get(slave, 0) >> 31:
            return False
        if not cfg >> 30 & 1:
            return cfg & 31 == slave
        for k in range(4):
            slot = self.slots.get(4 * slave + k, 0)
            if slot & 256 and not ((sid ^ (slot >> 24)) & (slot >> 16) & 31):
                return slot & 7 == cfg & 7 and cfg >> (3 + (slot >> 4 & 3)) & 1
        return False

    def payload(self, x, words):
        # Preserve both arithmetic outcomes until all comparisons for this
        # block (including final memory readback) have selected a common one.
        block = self.payload_blocks
        self.payload_blocks += 1
        start = 0xa00 + (block % 2) * 256
        for j, word in enumerate(words):
            self.mem[start + 4 * j] = word
            if self.program == "t_bus":
                self.bus_buffers[start + 4 * j] = block
        base = 0x1d000 + 32 * (8 if self.program == "t_bus" else self.reg[0x1de14])
        packet = self.reg[base + 4]
        if packet >> 30 & 1:
            sid = packet >> 19 & 31
            self.out_id = sid
            header = parity(x["col_i"] << 21 | x["row_i"] << 16 | sid)
            self.outputs[1].append((header, 0, self.t + 5))
        for j, w in enumerate(words):
            self.outputs[1].append((w, int(j == 15), self.t + 4))

    def receive(self, x, slave, word):
        value = word["tdata"]
        if self.match(slave, 3, 0):
            self.cp.append(value)
            if word["tlast"]:
                self.control_packet(x)
            return
        for m in self.masters:
            if m >= 5 and self.match(slave, m, 0):
                self.route_ages[slave].append(self.t + 2)
                self.outputs[slave].append((value, word["tlast"], self.t + 4))
                return
        if self.slaves[slave] >> 30 & 1:
            if self.count[slave] % 17 == 0:
                assert self.match(slave, 1, value & 31) and self.masters[1] & 128
                assert value == parity(value & 31) and not word["tlast"]
                self.count[slave] += 1
                return
            self.count[slave] += 1
        else:
            assert self.match(slave, int(self.program != "t_strm"), 0)
        k = len(self.data)
        self.data.append(value)
        if self.program == "t_strm":
            self.acc = (self.acc * 3 + value) & M
            self.outputs[0].append((self.acc ^ k, int(k % 8 == 7), self.t + 7))
        elif k % 16 == 15:
            block = k // 16
            words = self.data[-16:]
            for j, word in enumerate(words):
                self.mem[0x800 + block % 2 * 256 + 4 * j] = word
            if self.program == "t_a":
                self.remote.extend((w + block) & M for w in words)
            elif self.program == "t_bus":
                # Both possible lock observations are computed before any output is seen.
                self.payload(x, [((w + block) & M, (w + block + 1000) & M) for w in words])
            else:
                assert self.program == "t_lock"
                result = []
                s = block
                for w in words:
                    s = (s + w) & M
                    result.append((w * 5 + (s >> 3)) & M)
                self.payload(x, result)

    def output_source(self, master):
        cfg = self.masters.get(master, 0)
        if not cfg >> 31:
            return None
        if cfg >> 30 & 1:
            return 1 if self.match(1, master, self.out_id) else None
        return cfg & 31

    def stream_check(self, x, y, result):
        for d in INPUT:
            ready = mask = 0
            for k, w in enumerate(x[f"ss_{d}_i"]):
                s = INPUT[d] + k
                enabled = self.slaves.get(s, 0) >> 31
                if s in self.route_ages:
                    mask |= 1 << k
                    ready |= int(len(self.route_ages[s]) < 5) << k
                elif not enabled or self.count["accepted", s] < 5:
                    mask |= 1 << k
                    ready |= enabled << k
            result[f"ss_{d}_ready_o"] = ready, mask
            expected = []
            for k, w in enumerate(y[f"ss_{d}_o"]):
                m = OUTPUT[d] + k
                s = self.output_source(m)
                queue = self.outputs.get(s)
                item = dict(tvalid=0, tlast=None, tdata=None)
                if queue:
                    value, last, earliest = queue[0]
                    if self.t >= earliest:
                        item["tvalid"] = 1 if m in self.held or s >= 5 else None
                        if w["tvalid"]:
                            item["tlast"] = last
                            if isinstance(value, tuple):
                                choices = self.bus_options[self.emitted // (17 if self.reg[0x1d104] >> 30 & 1 else 16)]
                                assert any(w["tdata"] == value[j] for j in choices), "t_bus data"
                            else:
                                item["tdata"] = value
                if m in self.held:
                    assert w == self.held[m], f"HS_HOLD on master {m}"
                expected.append(item)
            result[f"ss_{d}_o"] = expected

    def streams(self, x, y):
        # A direct external circuit takes two cycles on either side of the
        # crossing. A full output buffer cannot take a word on its pop cycle.
        for s, waiting in self.route_ages.items():
            if waiting and self.t >= waiting[0] and self.moved[s] < 5:
                waiting.popleft()
                self.moved[s] += 1
        for d in INPUT:
            for k, w in enumerate(x[f"ss_{d}_i"]):
                if w.get("tvalid") and y[f"ss_{d}_ready_o"] >> k & 1:
                    s = INPUT[d] + k
                    self.count["accepted", s] += 1
                    self.receive(x, s, w)
            for k, w in enumerate(y[f"ss_{d}_o"]):
                if not w["tvalid"]:
                    continue
                m = OUTPUT[d] + k
                if not (x[f"ss_{d}_ready_i"] >> k & 1):
                    self.held[m] = w
                    continue
                self.held.pop(m, None)
                s = self.output_source(m)
                value, last, _ = self.outputs[s].popleft()
                if isinstance(value, tuple):
                    block = self.emitted // (17 if self.reg[0x1d104] >> 30 & 1 else 16)
                    choices = self.bus_options[block]
                    choices.intersection_update(j for j in (0, 1) if value[j] == w["tdata"])
                    assert choices, "inconsistent lock observation within one buffer"
                if s >= 5:
                    self.moved[s] -= 1
                if s == 3 and last:
                    self.cp_busy = False
                if s in (0, 1):
                    self.emitted += 1

    def comb(self, x, y):
        if not self.defined:
            return {}
        done = y["core_done_o"]
        allowed = self.started and self.last_event and self.active[-1]
        expected_done = 1 if self.done else None if allowed else 0
        result = dict(timer_o=self.timer, irq_o=int(bool(done or self.reg[0x3ff30])),
                      core_enable_o=self.reg[CTRL] & 1, core_done_o=expected_done,
                      core_error_halt_o=0, core_stall_o=None if self.active[-1] else 0,
                      cfg_err_o=0, cfg_ack_o=0, cfg_rdata_o=0)
        activity = self.active[0]
        mask = 0xffff
        if activity:
            mask ^= {"t_strm": 0xc40, "t_lock": 0xc030, "t_bus": 0xc030,
                     "t_a": 0xd0b0, "t_b": 0xe830}[self.program]
        if not self.prev_stall:
            mask |= 0xf0
        event = 0 if activity is None else 0x100 if activity else 0x200
        if self.program == "t_strm" and self.prev_stall and activity:
            event |= 0x40
            mask |= 0x40
        if self.program == "t_b":
            event |= self.casc_wait[0] << 7
            if self.casc_wait[1]:
                result["core_stall_o"] = 1
        result["evt_core_o"] = event, mask
        if self.pending:
            a, w, we, start, lo, hi, data = self.pending
            age = self.t - start
            result["cfg_ack_o"] = 0 if age < lo else 1 if age >= hi else None
            if y["cfg_ack_o"] and not we:
                if a in self.bus_buffers and self.program == "t_bus":
                    choices = self.bus_options[self.bus_buffers[a]]
                    assert len(choices) == 1 and isinstance(data, tuple)
                    result["cfg_rdata_o"] = data[next(iter(choices))]
                else:
                    result["cfg_rdata_o"] = data
                if a == STATUS and isinstance(data, tuple) and self.status_running:
                    assert bool(y["cfg_rdata_o"] & STALL) == bool(self.status_stall), "CTRL_CFG_VAL"
        self.stream_check(x, y, result)
        for d in "swn":
            result[f"dm_{d}_req_o"] = [vacant() for _ in range(3)]
            result[f"lk_{d}_req_o"] = dict(req=0, id=None, op=None, val=None, tag=None)
        for d in "ens":
            result[f"dm_{d}_rsp_o"] = [dict(gnt=0, rvalid=0) for _ in range(3)]
            result[f"lk_{d}_gnt_o"] = 0
        for k, d in enumerate("nw"):
            # The peer waits for a complete new buffer before each vector.
            result[f"casc_{d}_ready_o"] = int(self.t > 0 and (self.reg[CASC] & 1) == k)
        for d in "se":
            result[f"casc_{d}_valid_o"] = 0
            result[f"casc_{d}_data_o"] = None
        self.neighbor_check(x, y, result)
        return result

    def step(self, x, y):
        if not x["rst_n"]:
            self.reset()
            self.defined = True
            return
        done = y["core_done_o"]
        if done and not self.done:
            want = {"t_a": 64, "t_strm": 64, "t_b": 0}.get(self.program, 128)
            assert len(self.data) == want, "early done"
            if self.program in ("t_a", "t_b"):
                assert self.cascades == 4 and self.blocks == 4, "unfinished exchange"
        self.done = bool(done)
        for j in range(6):
            self.events[j] += y["evt_core_o"] >> (10 + j) & 1
        if done:
            event_counts = {"t_strm": [64, 64, 0, 0], "t_a": [0, 0, 4, 0], "t_b": [0, 4, 0, 4]}
            assert self.events[:4] == event_counts.get(self.program, [0] * 4), f"CEVT_XEVT {self.events}"
            if self.program != "t_strm":
                blocks = 4 if self.program in ("t_a", "t_b") else 8
                assert min(self.events[4:]) >= blocks, f"missing acquire or release events {self.events}"
        running = self.running(done)
        if self.pending and self.pending[0] == STATUS and self.t - self.pending[3] == 2:
            self.status_stall = y["core_stall_o"]
        self.active = [self.active[1], bool(running)]
        blocked = any(y[f"casc_{d}_valid_o"] and not x[f"casc_{d}_ready_i"] for d in "se")
        self.casc_wait = [self.casc_wait[1], bool(running and blocked)]
        self.prev_stall = y["core_stall_o"]
        if self.phase == "run":
            if self.reg[CTRL] & 2:
                self.phase, self.age = "quiesce", -1
            elif self.reg[CTRL] & 1:
                self.started = True
        elif self.phase == "quiesce" and self.age >= 1:
            self.phase, self.age = "reset", -1
            self.started = self.done = False
            assert not any(self.outputs.values()), "soft restart before drain"
            self.round_reset()
        elif self.phase == "reset" and not self.reg[CTRL] & 2 and self.age >= 3:
            self.phase = "run"
        self.age += 1
        self.streams(x, y)
        self.neighbors(x, y)
        self.last_event = self.last_event or self.emitted or self.events[1]
        self.next_timer = (self.timer + 1) % (1 << 64)
        if self.t in self.scheduled:
            self.write(*self.scheduled.pop(self.t))
        self.configuration(x, y, done)
        self.timer = self.next_timer
        self.t += 1

    def neighbor_check(self, x, y, result):
        # Incoming requests use independent banks and locks.
        for d in "ens":
            result[f"lk_{d}_gnt_o"] = int(d in self.grants)
            for k in range(3):
                r = self.requests.get((d, k))
                read = self.reads.get((d, k))
                result[f"dm_{d}_rsp_o"][k] = dict(
                    gnt=int(bool(r)), gtag=r["tag"] if r else None, rvalid=int(bool(read)),
                    rtag=read[0] if read else None, rdata=read[1] if read else None)
        if self.program == "t_b":
            d = "se"[self.reg[CASC] >> 1]
            if self.cascade:
                result[f"casc_{d}_valid_o"] = 1 if self.release else None
                if y[f"casc_{d}_valid_o"]:
                    result[f"casc_{d}_data_o"] = self.cascade[0]
            return
        if self.program != "t_a":
            return
        req = y["lk_n_req_o"]
        if self.blocks < 4 and not self.release:
            if self.tx_lock or not self.owned or self.count["stores"] == 16:
                result["lk_n_req_o"] = dict(req=1 if self.tx_lock else None,
                                             op=int(not self.owned) if req["req"] else None,
                                             id=int(self.owned) if req["req"] else None,
                                             val=(1 if self.owned else 127) if req["req"] else None,
                                             tag=self.tx_lock["tag"] if self.tx_lock else None)
        st = y["dm_n_req_o"][2]
        grant = x["dm_n_rsp_i"][2]
        if self.store:
            result["dm_n_req_o"][2].update(commit=None, ctag=self.store["tag"] if st["commit"] else None)
        skip = int(bool(self.store and grant.get("gnt") and st["commit"]))
        j = self.count["stores"] + skip
        if self.owned and j < 16:
            exp = result["dm_n_req_o"][2]
            exp.update(req=None)
            if st["req"]:
                assert len(self.remote) > skip
                shift = (j % 8) * 32
                exp.update(we=1, wide=0, addr=0x80 + j // 4, wmask=1 << (j % 8),
                           wdata=(self.remote[skip] << shift, M << shift), tag=(2, 3))
                if self.store and not skip:
                    assert self.store["tag"] == st["tag"], "tag changed on retry"

    def incoming(self, x):
        self.reads = {}
        self.grants = set()
        for d in "ens":
            for k, new in enumerate(x[f"dm_{d}_req_i"]):
                old = self.requests.pop((d, k), None)
                if old and new.get("commit") and new["ctag"] == old["tag"]:
                    base = (old["addr"] & ~1) << 4
                    data = mask = 0
                    for j in range(8):
                        if not old["wide"] and j // 4 != old["addr"] & 1:
                            continue
                        a = base + 4 * j
                        if old["we"]:
                            if old["wmask"] >> j & 1:
                                self.mem[a] = old["wdata"] >> (32 * j) & M
                        elif a in self.mem:
                            data |= self.mem[a] << (32 * j)
                            mask |= M << (32 * j)
                    if not old["we"]:
                        self.reads[d, k] = old["tag"], (data, mask)
                if new.get("req"):
                    self.requests[d, k] = new
            r = x[f"lk_{d}_req_i"]
            if not r.get("req"):
                self.lock_seen.discard(d)
            elif d not in self.lock_seen:
                addr = LOCK + 16 * r["id"]
                v = (r["val"] + 64) % 128 - 64
                old = self.reg[addr]
                if r["op"] and (old != v if v >= 0 else old + v < 0):
                    continue
                if not r["op"] or v < 0:
                    self.reg[addr] = (old + v) % 64
                self.grants.add(d)
                self.lock_seen.add(d)
                if self.program == "t_b" and r["id"] == 1 and not r["op"]:
                    words = [(self.mem[0x800 + 4 * j] * 3 & M) ^ j for j in range(16)]
                    self.cascade.append(vector(words))
                    self.outputs[0].append((sum(words) & M, 1, self.t + 4))
                    self.blocks += 1

    def neighbors(self, x, y):
        self.incoming(x)
        if self.program == "t_b":
            d = "se"[self.reg[CASC] >> 1]
            valid = y[f"casc_{d}_valid_o"]
            self.release = valid and not x[f"casc_{d}_ready_i"]
            if valid and not self.release:
                self.cascade.popleft()
                self.cascades += 1
                self.reg[LOCK] = 1
                self.reg[LOCK + 16] = 0
        elif self.program == "t_a":
            self.release = False
            r = y["lk_n_req_o"]
            if r["req"]:
                if x["lk_n_gnt_i"]:
                    if self.owned:
                        self.blocks += 1
                        self.count["stores"] = 0
                    self.owned = not self.owned
                    self.release = True
                    self.tx_lock = None
                else:
                    self.tx_lock = r
            st = y["dm_n_req_o"][2]
            if self.store and x["dm_n_rsp_i"][2]["gnt"] and st["commit"]:
                j = self.count["stores"]
                self.replies.append((self.remote.popleft() * 3 & M) ^ j)
                self.count["stores"] += 1
            self.store = st if st["req"] else None
            d = "nw"[self.reg[CASC] & 1]
            if x[f"casc_{d}_valid_i"] and y[f"casc_{d}_ready_o"]:
                assert self.blocks > self.cascades and len(self.replies) >= 16
                words = [self.replies.popleft() for _ in range(16)]
                assert x[f"casc_{d}_data_i"] == vector(words), "neighbor cascade calculation"
                self.payload(x, words)
                self.cascades += 1
