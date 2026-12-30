"""Directed traces and pin-history coverage for the second part of the plan."""

import random
from collections import defaultdict
from copy import deepcopy
from functools import cache
from importlib import import_module

from ct_dm_arb_env import CFG_PINS, CONTROL
from ct_dm_arb_stimulus import Driver, Request, address, cfg_read, cfg_write

FULL = (1 << 128) - 1
WORD = (1 << 32) - 1


def read(bank, row=5, *, wide=0, seq=1):
    return Request(address(bank, row), wide=wide, seq=seq)


def pattern(bank, row):
    return sum((0x81000000 | bank << 20 | row << 4 | word) << (32 * word)
               for word in range(4))


def write(bank, row=5, *, wide=0, seq=1, mask=None, data=None):
    if wide:
        data = (pattern(bank, row) | pattern(bank + 1, row) << 128) if data is None else data
        mask = 255 if mask is None else mask
    else:
        data = pattern(bank, row) if data is None else data
        mask = 15 if mask is None else mask
    return Request(address(bank, row), 1, wide, seq, mask, data)


def cw(bank, row=5, *, wide=0, seq=1, mask=None, data=None):
    """Place a narrow core write in the addressed half."""
    cmd = write(bank, row, wide=wide, seq=seq, mask=mask, data=data)
    shift = 0 if wide else bank % 2
    return Request(cmd.addr, 1, wide, seq, cmd.mask << (4 * shift), cmd.data << (128 * shift))


def cr(bank, row=5, word=0):
    return cfg_read((address(bank, row) << 4) | (word << 2), 0)


def ww(bank, row=5, word=0, data=0xABCD0123):
    return cfg_write((address(bank, row) << 4) | (word << 2), data)


def result(owner, field, *sub):
    return ("core_rsp_o" if owner < 12 else "dma_rsp_o",
            owner if owner < 12 else owner - 12, field, *sub)


def tag(owner, request):
    return request.seq * 4 + owner % 3


def bank_of(request):
    return 2 * (request.addr >> 10) + (request.addr & 1)


def row_of(request):
    return (request.addr >> 1) & 511


def raw_request(owner, field):
    return ("core_req_i" if owner < 12 else "dma_req_i",
            owner if owner < 12 else owner - 12, field)


def change(values, fields):
    for path, value in fields.items():
        if isinstance(path, str):
            values[path] = value
        elif len(path) == 2:
            port, i = path
            values[port][i] = value
        else:
            port, i, field = path
            values[port][i][field] = value


def pin(values, path):
    if isinstance(path, str):
        return values[path]
    name, index, *field = path
    value = values[name]
    value = (value >> index) & 1 if isinstance(value, int) else value[index]
    if not field:
        return value
    if name == "sram_wdata_o":
        return (value >> (32 * field[0])) & WORD
    value = value[field[0]]
    if len(field) == 2:
        return (value >> (128 * field[1])) & FULL
    return value


class Case:
    """A sequence of explicit grants and checkpoints, without an arbiter model.

    The case supplies which request wins each critical cycle. This helper only
    expands those hand-assigned grants into their fixed interface offsets and
    records the pin conditions associated with the sequence.
    """

    def __init__(self):
        self.steps = []
        self.last_requests = {}
        self.awarded = {}
        self.reads = {}
        self.cfg = None
        self.cfg_end = None
        self.queued_cfg = None
        self.beat(reset=True)

    def beat(self, requests=None, chosen=(), *, cfg=None, ack=None, cfg_win=False,
             ack_data=0, clear=None, reset=False, reset_cfg=None, raw=None, commits=None,
             expect=None, probes=(), input_expect=None):
        requests = requests or {}
        raw = raw or {}
        commits = commits or {}
        index = len(self.steps)
        inputs = {"rst_n": int(not reset)}
        outputs = {}
        if reset:
            reset_cfg = {"cfg_req_i": 0} | (reset_cfg or {})
            inputs.update(reset_cfg)
            for owner in range(16):
                raw.setdefault(raw_request(owner, "req"), 0)
                if owner < 12:
                    raw.setdefault(raw_request(owner, "commit"), 0)
        else:
            for owner in range(16):
                req = requests.get(owner)
                inputs[raw_request(owner, "req")] = int(req is not None)
                if req is not None:
                    for field in ("addr", "we"):
                        inputs[raw_request(owner, field)] = getattr(req, field)
                    if owner < 12:
                        inputs[raw_request(owner, "wide")] = req.wide
                        inputs[raw_request(owner, "tag")] = tag(owner, req)
                    if req.we:
                        half = req.addr & 1 if owner < 12 and not req.wide else 0
                        lanes = 8 if req.wide else 4
                        write_mask = ((1 << lanes) - 1) << (4 * half)
                        if req.mask is not None:
                            inputs[raw_request(owner, "wmask")] = (req.mask & write_mask, write_mask)
                        if req.data is not None:
                            data_mask = ((1 << (32 * lanes)) - 1) << (128 * half)
                            inputs[raw_request(owner, "wdata")] = (req.data & data_mask, data_mask)
                if owner < 12:
                    prior = self.last_requests.get(owner)
                    commit, ctag = commits.get(owner, (1, tag(owner, prior)) if prior else (0, 0))
                    inputs[raw_request(owner, "commit")] = commit
                    if commit:
                        inputs[raw_request(owner, "ctag")] = ctag
            if cfg is not None:
                assert self.cfg is None
                self.cfg = cfg
                self.cfg_end = None if ack is None else (index + ack, ack_data)
            inputs.update(zip(CFG_PINS, self.cfg) if self.cfg else {"cfg_req_i": 0})
        inputs.update(raw)
        inputs.update(input_expect or {})

        winners = {owner: requests[owner] for owner in (requests if chosen == "all" else chosen)}
        for owner in range(16):
            outputs[result(owner, "gnt")] = int(owner in (self.awarded if owner < 12 else winners))
            if owner < 12 and owner in self.awarded:
                outputs[result(owner, "gtag")] = tag(owner, self.awarded[owner])
            outputs[result(owner, "rvalid")] = int(owner in self.reads)
            if owner < 12 and owner in self.reads:
                outputs[result(owner, "rtag")] = tag(owner, self.reads[owner])
            if owner >= 12:
                outputs[result(owner, "wdone")] = int(owner in self.awarded and self.awarded[owner].we)
        outputs["cfg_ack_o"] = int(self.cfg_end is not None and self.cfg_end[0] == index)
        outputs["cfg_rdata_o"] = self.cfg_end[1] if outputs["cfg_ack_o"] else 0

        macros = {}
        next_reads = {}
        if not reset:
            for owner, req in self.awarded.items():
                if owner < 12 and (inputs[raw_request(owner, "commit")] != 1 or
                                   inputs.get(raw_request(owner, "ctag")) != tag(owner, req)):
                    continue
                bank = bank_of(req)
                for k in range(bank, bank + 1 + req.wide):
                    shift = k % 2 if owner < 12 else 0
                    mask = None if req.mask is None else (req.mask >> (4 * shift)) & 15
                    data = None if req.data is None else (req.data >> (128 * shift)) & FULL
                    assert k not in macros
                    macros[k] = row_of(req), req.we, mask, data
                if not req.we:
                    next_reads[owner] = req
            if self.queued_cfg is not None:
                _, we, addr, data = self.queued_cfg
                bank, word = 2 * (addr >> 14) + ((addr >> 4) & 1), (addr >> 2) & 3
                assert bank not in macros
                macros[bank] = ((addr >> 5) & 511, we, 1 << word, data << (32 * word))
            if clear is not None:
                assert not macros
                macros = dict.fromkeys(range(8), (clear, 1, 15, 0))
        outputs["sram_ce_o"] = sum(1 << bank for bank in macros)
        for bank, (row, we, mask, data) in macros.items():
            outputs["sram_addr_o", bank] = row
            outputs["sram_we_o", bank] = we
            if we and mask is not None:
                outputs["sram_wmask_o", bank] = mask
                if data is not None:
                    for word in range(4):
                        if mask & (1 << word):
                            outputs["sram_wdata_o", bank, word] = (data >> (32 * word)) & WORD
        outputs.update(expect or {})
        kwargs = dict(cfg=cfg, reset=reset, reset_cfg=reset_cfg, commits=commits)
        self.steps.append((requests, kwargs, raw, inputs, outputs, probes))
        self.last_requests = requests if not reset else {}
        self.awarded = winners
        self.reads = next_reads
        self.queued_cfg = self.cfg if cfg_win else None
        if reset or outputs["cfg_ack_o"]:
            self.cfg = None
            self.cfg_end = None

    def idle(self, count=1):
        for _ in range(count):
            self.beat()

    def load(self, banks, row, data=pattern):
        """Write specific SRAM contents before the case's timed window."""
        for first in range(0, len(banks), 4):
            self.beat({12 + i: write(bank, row, data=data(bank, row))
                       for i, bank in enumerate(banks[first:first + 4])}, "all")
        self.idle(2)
        self.beat(reset=True)

    def dma_probe(self, bank, row, data, owner=12):
        self.beat({owner: read(bank, row)}, "all")
        self.beat()
        self.beat(expect={result(owner, "rdata"): data})

    def run(self, driver):
        for index, (requests, kwargs, raw, _, outputs, probes) in enumerate(self.steps):
            # The initial reset may still expose responses from the previous case.
            wanted = {} if index == 0 else outputs

            def alter(values):
                change(values, raw)

            actual = yield from drive_step(driver, requests, kwargs, alter, wanted, probes)
            for path, value in wanted.items():
                got = pin(actual, path)
                assert got == value, f"part 2 hand check cycle {index} {path}: {got:#x} != {value:#x}"


def drive_step(driver, requests, kwargs, alter, wanted, probes):
    trace = driver.cycle(requests, **kwargs, alter=alter, expect=wanted)
    if not probes:
        return (yield from trace)
    import cocotb

    values, expect = next(trace)
    task = cocotb.start_soon(settle_probes(driver.ports, values, probes))
    actual = yield values, expect
    samples = task.result()
    PROBE_SAMPLES[id(values["core_req_i"])] = samples
    try:
        trace.send(actual)
    except StopIteration:
        return actual
    raise AssertionError("Driver.cycle yielded more than one clock cycle")


PROBE_SAMPLES = {}


async def settle_probes(ports, values, probes):
    import cocotb
    from cocotb.triggers import Timer

    dut = cocotb.top
    samples = []
    await Timer(100, unit="ps")
    for changes, expected in probes:
        assert int(dut.clk.value) == 0
        variant = deepcopy(values)
        change(variant, changes)
        ports.drive(dut, variant)
        await Timer(150, unit="ps")
        actual_inputs = {name: ports.unpack(item, int(getattr(dut, name).value))
                         for name, item in ports.inputs.items()}
        actual = {name: ports.unpack(item, int(getattr(dut, name).value))
                  for name, item in ports.outputs.items()}
        for path, value in expected.items():
            assert pin(actual, path) == value, f"subcycle hand check {path}: {pin(actual, path)} != {value}"
        samples.append((actual_inputs, actual))
    ports.drive(dut, values)
    return samples


CASES = {}


def point(name):
    def register(builder):
        CASES[name] = builder
        return builder
    return register


@cache
def cases():
    for suffix in ("access", "config", "rotation"):
        import_module(f"ct_dm_arb_part2_{suffix}")
    planned = {}
    for name, builder in CASES.items():
        built = builder()
        planned[name] = [built] if isinstance(built, Case) else list(built)
    return planned


def directed(ports):
    driver = Driver(ports, random.Random(2))
    return [(name, run_cases(items, driver)) for name, items in cases().items()]


def run_cases(items, driver):
    for item in items:
        yield from item.run(driver)


def sample(cycles, hit):
    """Match complete pin windows, including commits, stalls and later probes."""
    for length, points in by_length().items():
        if length != len(cycles):
            continue
        for name, steps in points:
            if all(
                matches_inputs(cycle["in"], inputs)
                and (first or all(pin(cycle["out"], path) == value for path, value in outputs.items()))
                and matches_probes(cycle, probes)
                for cycle, (first, inputs, outputs, probes) in zip(cycles, steps)
            ):
                hit(name)


def matches_inputs(inputs, expected):
    for path, value in expected.items():
        actual = pin(inputs, path)
        if isinstance(value, tuple):
            value, mask = value
            actual &= mask
        if actual != value:
            return False
    return True


def matches_probes(cycle, probes):
    if not probes:
        return True
    samples = PROBE_SAMPLES.get(id(cycle["in"]["core_req_i"]), ())
    return len(samples) == len(probes) and all(
        all(pin(inputs, path) == value for path, value in changes.items())
        and all(pin(outputs, path) == value for path, value in expected.items())
        for (inputs, outputs), (changes, expected) in zip(samples, probes)
    )


@cache
def by_length():
    indexed = defaultdict(list)
    for name, items in cases().items():
        steps = [(i == 0, inputs, outputs, probes) for item in items
                 for i, (_, _, _, inputs, outputs, probes) in enumerate(item.steps)]
        indexed[len(steps)].append((name, steps))
    return indexed



def violations(driver):
    """Negative hold cases for the runner's environment-counter checks."""
    for field in CFG_PINS:
        yield "CFG_ENV_HOLD", f"blocked {field}", 2, break_hold(driver, field, False)
    yield "CFG_ENV_HOLD", "ACK cycle", 2, break_hold(driver, "cfg_wdata_i", True)


def break_hold(driver, field, at_ack):
    yield from driver.cycle(reset=True)
    blocker = {} if at_ack else {12: read(0)}
    cfg = cfg_read(CONTROL, 0) if at_ack else cr(0, 6)
    yield from driver.cycle(blocker, cfg=cfg, expect={"cfg_ack_o": 0})

    def change_one(values):
        values[field] ^= 4 if field == "cfg_addr_i" else 1

    yield from driver.cycle(blocker, alter=change_one, expect={"cfg_ack_o": int(at_ack)})
    yield from driver.cycle(reset=True)
    yield from driver.cfg_access(cfg_read(CONTROL, 0), 1, 0)


def random_trace(ports, rng):
    """Cross force, grant/return overlap, reset and clear with legal traffic."""
    driver = Driver(ports, rng)
    yield from driver.cycle(reset=True)
    rows = ports.params["DM_ROWS"]
    for _ in range(8):
        target = rng.randrange(8)
        row = rng.choice((0, 5, 511))
        start = rng.randrange(0, 31)
        cut = rng.choice((None, None, start + rng.randrange(2, 18),
                          start + rows + rng.randrange(0, 3)))
        blocker = rng.randrange(12, 16)
        zero = rng.choice((True, True, True, False))
        release = start + rows + 1 if zero else start
        cfg_times = {start, release + rng.randrange(0, 5), release + rng.randrange(18, 24)}
        requests = {}
        for t in range(570):
            if t == cut:
                yield from driver.cycle(reset=True)
                requests = {}
                continue
            cfg = None
            if driver.cfg is None:
                if t == start and zero:
                    cfg = cfg_write(CONTROL, rng.getrandbits(32) | 1)
                elif (t in cfg_times or (t == start + 2 and zero) or
                      t in (release - 1, release + 1) and zero):
                    if t != release and rng.randrange(3) == 0:
                        cfg = (cfg_read(CONTROL) if rng.randrange(2) else
                               cfg_write(CONTROL, rng.getrandbits(32) & ~1))
                    else:
                        cfg = (cr(target, row, rng.randrange(4)) if rng.randrange(2) else
                               ww(target, row, rng.randrange(4), rng.getrandbits(32)))
                elif t != start - 1 and rng.random() < 0.05:
                    cfg = cfg_read(CONTROL)
            traffic = {}
            for i in range(16):
                if i in requests and rng.random() < 0.20:
                    traffic[i] = requests[i]
                elif rng.random() < 0.5:
                    bank = rng.choice((target, target ^ 1, rng.randrange(8)))
                    wide = i < 12 and rng.random() < 0.31
                    traffic[i] = Request(address(bank & ~int(wide), rng.choice((0, row, 511))),
                                         rng.randrange(2), int(wide), rng.randrange(16),
                                         rng.getrandbits(8 if i < 12 else 4),
                                         rng.getrandbits(256 if i < 12 else 128))
            if start <= t <= release + 43:
                for i, command in traffic.copy().items():
                    if bank_of(command) == target or (command.wide and bank_of(command) == (target ^ 1)):
                        del traffic[i]
                traffic[blocker] = read(target, row ^ 1) if t % 2 else write(target, row ^ 1)
            commits = {}
            for i, prior in driver.previous.items() if driver.previous else ():
                if rng.random() < 0.34:
                    bit = 1 << rng.randrange(6)
                    commits[i] = (rng.randrange(2), tag(i, prior) ^ bit)
            yield from driver.cycle(traffic, cfg=cfg, commits=commits)
            requests = traffic
    for _ in range(rows + 23):
        if driver.cfg is None:
            break
        yield from driver.cycle()
    yield from driver.idle(3)
