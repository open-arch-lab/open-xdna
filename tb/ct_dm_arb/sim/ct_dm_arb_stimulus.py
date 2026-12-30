"""Drive transactions with a generator, one clock cycle per yield.

In directed(ports), create Driver(ports, random.Random(seed)) and return
(label, trace) pairs. Each trace is a generator taking the Driver. Start it
with "yield from d.cycle(reset=True)" and drain pending operations at the end.
For example, "yield from d.cycle({12: Request(address(0, 5))},
expect={('dma_rsp_o', 0, 'gnt'): 1})" sends DMA 0 to physical bank 0, row 5.
The request dictionary uses owners 0..11 for cores and 12..15 for DMA.
Request.addr is in 16-byte units. The default commit matches the preceding
core request even if its current req is low. Override it per owner with
commits={owner: (commit, ctag)}.

Use cfg_read or cfg_write with a byte address only on the first request
cycle. The Driver holds the payload through the actual ACK. cfg_access
also accepts a hand-derived latency and readback. The SRAM follows actual
macro accesses, preserves contents over reset, and shares its contents
between Drivers attached to the same test.

Attach spec-derived outputs with expect={output_path: value}. A path is
a port name, or a tuple such as ('core_rsp_o', 2, 'rtag'),
('sram_we_o', 3) for a single bit, or ('core_rsp_o', 0, 'rdata', 1)
for the upper 128-bit half. An enabled write word can be selected with
('sram_wdata_o', bank, word). Only include defined bits. Put expectations
on the cycles where the specific error would show, including later probes.
cycle() returns actual unpacked outputs when resumed. Derive expect values
from the spec and stimulus, independently of those outputs and the model.
"""

import random
from dataclasses import dataclass

from ct_dm_arb_env import CFG_PINS, CONTROL, WORD_MASK


@dataclass(frozen=True)
class Request:
    addr: int
    we: int = 0
    wide: int = 0
    seq: int = 0
    mask: int | None = None
    data: int | None = None


def address(bank, row):
    return ((bank // 2) << 10) | (row << 1) | (bank % 2)


def cfg_read(addr, data=None):
    return (1, 0, addr, data)


def cfg_write(addr, data):
    return (1, 1, addr, data)


class Sram:
    """SRAM_WR and SRAM_RD on the actual macro ports, with no reset input."""

    def __init__(self, rows, rng):
        self.rows = [[rng.getrandbits(128) for _ in range(rows)] for _ in range(8)]
        self.read_data = {}

    def drive(self, rng):
        data = [rng.getrandbits(128) for _ in range(8)]
        for bank, value in self.read_data.items():
            data[bank] = value
        return data

    def observe(self, outputs):
        self.read_data = {}
        for bank, rows in enumerate(self.rows):
            bit = 1 << bank
            if not outputs["sram_ce_o"] & bit:
                continue
            row = outputs["sram_addr_o"][bank]
            if not outputs["sram_we_o"] & bit:
                self.read_data[bank] = rows[row]
                continue
            enable = outputs["sram_wmask_o"][bank]
            mask = sum(WORD_MASK << (32 * word) for word in range(4) if enable & (1 << word))
            rows[row] = (rows[row] & ~mask) | (outputs["sram_wdata_o"][bank] & mask)


class Driver:
    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.sram = getattr(ports, "sram", None)
        if self.sram is None:
            self.sram = Sram(ports.params["DM_ROWS"], rng)
        self.previous = None
        self.cfg = None

    def cycle(self, requests=None, *, commits=None, cfg=None, reset=False, reset_cfg=None,
              expect=None, alter=None):
        requests = requests or {}
        commits = commits or {}
        values = self.ports.noise(self.rng, rst_n=int(not reset))
        values["sram_rdata_i"] = self.sram.drive(self.rng)
        core, dma = values["core_req_i"], values["dma_req_i"]
        if not reset:
            for req in core + dma:
                req["req"] = 0
            for index, command in requests.items():
                req = core[index] if index < 12 else dma[index - 12]
                req.update(req=1, addr=command.addr, we=command.we)
                if index < 12:
                    req.update(wide=command.wide, tag=(command.seq << 2) | (index % 3))
                if command.we:
                    if index < 12 and not command.wide:
                        half = command.addr & 1
                        mask_bits = 15 << (4 * half)
                        data_bits = ((1 << 128) - 1) << (128 * half)
                    else:
                        mask_bits = 255 if index < 12 else 15
                        data_bits = (1 << (256 if index < 12 else 128)) - 1
                    if command.mask is not None:
                        req["wmask"] = (req["wmask"] & ~mask_bits) | (command.mask & mask_bits)
                    if command.data is not None:
                        req["wdata"] = (req["wdata"] & ~data_bits) | (command.data & data_bits)
        for index, req in enumerate(core):
            previous = (self.previous or {}).get(index)
            if req["req"] and req["wide"]:
                req["addr"] &= ~1
            if previous is not None:
                if not reset:
                    commit, tag = commits.get(index, (1, (previous.seq << 2) | (index % 3)))
                    req["commit"] = commit
                    if commit:
                        req["ctag"] = tag
            else:
                req["commit"] = 0
        if reset:
            if reset_cfg is not None:
                values.update(reset_cfg)
        else:
            if cfg is not None:
                assert self.cfg is None, "new configuration transaction while the sender is busy"
                self.cfg = cfg if cfg[3] is not None else (*cfg[:3], values["cfg_wdata_i"])
            if self.cfg is None:
                values["cfg_req_i"] = 0
            else:
                values.update(zip(CFG_PINS, self.cfg))
        if alter is not None:
            alter(values)
        outputs = yield values, (expect or {})
        if getattr(self.ports, "sram", None) is None:
            self.sram.observe(outputs)
        if reset or outputs["cfg_ack_o"]:
            self.cfg = None
        self.previous = None if reset else {i: req for i, req in requests.items() if i < 12}
        return outputs

    def idle(self, cycles=1):
        for _ in range(cycles):
            yield from self.cycle()

    def cfg_access(self, cfg, latency, readback=None, requests=None):
        """Keep driving through the observed ACK, with a hand-derived latency check."""
        for age in range(latency + 1):
            expect = {"cfg_ack_o": int(age == latency),
                      "cfg_rdata_o": readback if age == latency and readback is not None else 0}
            if age == latency and cfg[1] == 0 and readback is None:
                del expect["cfg_rdata_o"]
            yield from self.cycle(requests, cfg=cfg if age == 0 else None, expect=expect)


def requesters(d):
    """Each channel runs at full rate with a gap and a later request."""
    for i in range(16):
        yield from d.cycle(reset=True)
        previous = None
        for beat in range(6):
            active = beat in (0, 1, 2, 4)
            bank = (i + beat) % 8
            data = 0x12340000 | (i << 8) | beat
            shift = 128 * (bank & 1) if i < 12 else 0
            req = Request(address(bank, beat), we=int(beat % 2 == 0), seq=beat,
                          mask=15 << (shift // 32), data=data << shift)
            expected = {"sram_ce_o": 0}
            if previous is not None:
                previous_bank = (i + beat - 1) % 8
                expected.update({"sram_ce_o": 1 << previous_bank,
                                 ("sram_addr_o", previous_bank): beat - 1,
                                 ("sram_we_o", previous_bank): previous.we})
                if previous.we:
                    expected[("sram_wmask_o", previous_bank)] = 15
                    expected[("sram_wdata_o", previous_bank)] = 0x12340000 | (i << 8) | (beat - 1)
            if i < 12:
                expected.update({("core_rsp_o", k, "gnt"): int(k == i and previous is not None)
                                 for k in range(12)})
                if previous is not None:
                    expected[("core_rsp_o", i, "gtag")] = ((beat - 1) << 2) | (i % 3)
            else:
                expected.update({("dma_rsp_o", k, "gnt"): int(k == i - 12 and active)
                                 for k in range(4)})
                expected[("dma_rsp_o", i - 12, "wdone")] = previous.we if previous else 0
            yield from d.cycle({i: req} if active else {}, expect=expected)
            previous = req if active else None
    yield from d.cycle(reset=True)
    for i in range(4):
        req = Request(address(i, 19), we=1, mask=5, data=0x1234567890ABCDEF)
        before = d.sram.rows[i][19]
        bits = WORD_MASK | (WORD_MASK << 64)
        after = (before & ~bits) | (req.data & bits)
        for beat in range(3):
            yield from d.cycle({12 + i: req}, expect={("dma_rsp_o", i, "gnt"): 1,
                                                      ("dma_rsp_o", i, "wdone"): int(beat != 0)})
        yield from d.cycle({12 + i: Request(req.addr)},
                           expect={("dma_rsp_o", i, "wdone"): 1, ("sram_addr_o", i): 19,
                                   "sram_ce_o": 1 << i, ("sram_we_o", i): 1,
                                   ("sram_wmask_o", i): 5,
                                   ("sram_wdata_o", i, 0): req.data & WORD_MASK,
                                   ("sram_wdata_o", i, 2): req.data >> 64})
        yield from d.cycle(expect={"sram_ce_o": 1 << i, ("sram_we_o", i): 0})
        yield from d.cycle(expect={("dma_rsp_o", i, "rvalid"): 1,
                                   ("dma_rsp_o", i, "rdata"): after})
    yield from d.idle()


def inactive_payload(d):
    yield from d.cycle(reset=True)
    bank, row = 2, 31
    addr = address(bank, row)
    data = 0x123456789ABCDEF0
    yield from d.cycle({0: Request(addr, we=1, seq=5, mask=15, data=data)}, expect={"sram_ce_o": 0})

    def odd_wide_payload(values):
        for req in values["core_req_i"][:2]:
            req["wide"] = 1
            req["addr"] = (req["addr"] & 0x3FF) | (addr & 0xC00) | 1

    # Core 0 still commits its previous write. Core 1's inactive payload is
    # earlier than DMA 0 in the current round-robin scan of this logical bank.
    yield from d.cycle({12: Request(addr)}, alter=odd_wide_payload,
                       expect={("core_rsp_o", 0, "gtag"): 20, ("dma_rsp_o", 0, "gnt"): 1,
                               "conf_o": 0, "sram_ce_o": 1 << bank,
                               ("sram_we_o", bank): 1, ("sram_wdata_o", bank): data})
    yield from d.cycle(expect={("core_rsp_o", 0, "gnt"): 0, ("core_rsp_o", 1, "gnt"): 0,
                               "conf_o": 0, "sram_ce_o": 1 << bank,
                               ("sram_we_o", bank): 0, ("sram_addr_o", bank): row})
    yield from d.cycle(expect={("dma_rsp_o", 0, "rvalid"): 1, ("dma_rsp_o", 0, "rdata"): data,
                               "sram_ce_o": 0})


def arbitration(d):
    yield from d.cycle(reset=True)
    even = Request(address(0, 5), we=1, seq=3, mask=0x1F, data=0x11223344)
    odd = Request(address(1, 6), seq=4)
    wide = Request(address(0, 7), wide=1, seq=5)
    yield from d.cycle({2: even, 3: wide, 12: odd},
                       expect={("dma_rsp_o", 0, "gnt"): 1, "sram_ce_o": 0})
    yield from d.cycle({2: even, 3: wide, 12: odd},
                       expect={("core_rsp_o", 2, "gtag"): 14, ("core_rsp_o", 3, "gnt"): 0,
                               ("dma_rsp_o", 0, "gnt"): 0, "conf_o": 3, "sram_ce_o": 3,
                               ("sram_we_o", 0): 1, ("sram_addr_o", 0): 5,
                               ("sram_addr_o", 1): 6, ("sram_wmask_o", 0): 15})
    yield from d.cycle(expect={("core_rsp_o", 3, "gtag"): 20, ("core_rsp_o", 2, "gnt"): 0,
                               ("dma_rsp_o", 0, "rvalid"): 1, "sram_ce_o": 3})
    yield from d.cycle(expect={("core_rsp_o", 3, "rvalid"): 1, ("core_rsp_o", 3, "rtag"): 20,
                               ("dma_rsp_o", 0, "rvalid"): 0, "sram_ce_o": 0})

    for commit, tag, winner in ((0, 0, 0), (1, 63, 0), (1, 12, 1)):
        yield from d.cycle(reset=True)
        yield from d.cycle({0: even, 12: odd})
        yield from d.cycle({0: even, 1: even}, commits={0: (commit, tag)},
                           expect={"sram_ce_o": 3 if winner else 2})
        yield from d.cycle(expect={("core_rsp_o", winner, "gnt"): 1,
                                   ("core_rsp_o", 1 - winner, "gnt"): 0, "sram_ce_o": 1})
        yield from d.cycle(expect={"sram_ce_o": 0})

    yield from d.cycle(reset=True)
    dma_even = Request(even.addr, we=1, mask=15, data=even.data)
    yield from d.cycle({14: dma_even})
    yield from d.cycle({15: dma_even}, expect={"sram_ce_o": 1})
    yield from d.cycle({0: even, 15: dma_even}, expect={("dma_rsp_o", 3, "gnt"): 0})
    yield from d.cycle(expect={("core_rsp_o", 0, "gnt"): 1})
    yield from d.idle()
    yield from d.cycle({0: even, 1: even})
    yield from d.cycle(expect={("core_rsp_o", 1, "gnt"): 1, ("core_rsp_o", 0, "gnt"): 0})
    yield from d.idle(2)
    yield from d.cycle(reset=True)
    yield from d.cycle({3: wide})
    yield from d.idle(3)
    yield from d.cycle({0: even, 4: even})
    yield from d.cycle(expect={("core_rsp_o", 4, "gnt"): 1, ("core_rsp_o", 0, "gnt"): 0})
    yield from d.idle(2)
    yield from d.cycle({12: Request(address(0, 17))}, cfg=cfg_write(16, 0x1707),
                       expect={("dma_rsp_o", 0, "gnt"): 1})
    yield from d.cycle(expect={"sram_ce_o": 3, ("sram_we_o", 0): 0, ("sram_we_o", 1): 1})
    yield from d.cycle(expect={"cfg_ack_o": 0})
    yield from d.cycle(expect={"cfg_ack_o": 1})
    yield from d.cfg_access(cfg_read(16), 3, 0x1707)


def conflicts(d):
    yield from d.cycle(reset=True)
    for bank in range(8):
        narrow = Request(address(bank, 9))
        wide = Request(address(bank & ~1, 10), wide=1)
        # Two narrow requests, then a wide/narrow pair. The configuration access
        # later contends with only the narrow request before taking an idle slot.
        yield from d.cycle({0: narrow, 1: narrow})
        yield from d.cycle({0: wide, 1: narrow}, expect={"conf_o": 1 << bank})
        yield from d.cycle(expect={"conf_o": 1 << bank})
        yield from d.cycle({12: narrow}, cfg=cfg_read(narrow.addr << 4), expect={"conf_o": 0})
        yield from d.cycle(expect={"conf_o": 1 << bank})
        yield from d.cycle(expect={"sram_ce_o": 1 << bank})
        yield from d.cycle(expect={"cfg_ack_o": 0})
        yield from d.cycle(expect={"cfg_ack_o": 1})


def forced(d):
    limit = d.ports.params["STARVE_LIMIT"]
    wide = Request(address(0, 11), wide=1)
    odd = Request(address(1, 12))
    for narrow_on_force in (False, True):
        yield from d.cycle(reset=True)
        busy = {0: wide, 1: Request(address(2, 13)), 2: Request(address(4, 14)),
                3: Request(address(6, 15))}
        for t in range(limit):
            expect = {"cfg_ack_o": 0, ("dma_rsp_o", 0, "gnt"): 0}
            if t:
                expect["sram_ce_o"] = 0x57
            yield from d.cycle(busy, cfg=cfg_write(0, 0x10203040) if t == 0 else None, expect=expect)
        yield from d.cycle(busy | ({12: odd} if narrow_on_force else {}),
                           expect={"sram_ce_o": 0x57, "cfg_ack_o": 0,
                                   ("dma_rsp_o", 0, "gnt"): int(narrow_on_force)})
        yield from d.cycle({0: wide, 12: odd},
                           expect={("core_rsp_o", 0, "gnt"): 0, ("dma_rsp_o", 0, "gnt"): 1,
                                   "sram_ce_o": 0x55 | (2 if narrow_on_force else 0),
                                   ("sram_we_o", 0): 1, ("sram_addr_o", 0): 0,
                                   ("sram_wmask_o", 0): 1, "cfg_ack_o": 0})
        yield from d.cycle(expect={"sram_ce_o": 2, "cfg_ack_o": 0})
        yield from d.cycle(expect={"cfg_ack_o": 1, "cfg_rdata_o": 0})
        yield from d.cfg_access(cfg_read(0), 3, 0x10203040)
        yield from d.idle(2)

    yield from d.cycle(reset=True)
    all_requests = {i: Request(address(0, 16), wide=int(i == 0)) for i in range(16)}
    for t in range(2 * limit + 5):
        yield from d.cycle(all_requests, cfg=cfg_read(0) if t == 0 else None,
                           expect={"cfg_ack_o": int(t == limit + 3)})
    yield from d.idle(2)
    # A wide request waits behind competing narrow traffic on both physical banks.
    yield from d.cycle(reset=True)
    contenders = {0: Request(address(0, 17)), 1: Request(address(1, 18)), 2: wide}
    for t in range(8):
        yield from d.cycle(contenders, expect={("core_rsp_o", 2, "gnt"): int(t in (3, 6))})
    yield from d.idle(2)

    yield from d.cycle(reset=True)
    blocked = {0: wide}
    for t in range(limit - 1):
        yield from d.cycle(blocked, cfg=cfg_read(0) if t == 0 else None, expect={"cfg_ack_o": 0})
    yield from d.cycle(reset=True, expect={"cfg_ack_o": 0, "sram_ce_o": 0})
    for t in range(limit + 4):
        yield from d.cycle(blocked, cfg=cfg_read(0) if t == 0 else None,
                           expect={"cfg_ack_o": int(t == limit + 3),
                                   ("core_rsp_o", 0, "gnt"): int(t not in (0, limit + 1))})
    yield from d.idle(2)


def read_write(d):
    yield from d.cycle(reset=True)
    even_data = 0xFEDCBA98765432100123456789ABCDEF
    odd_data = 0x112233445566778899AABBCCDDEEFF00
    wide_data = even_data | (odd_data << 128)
    row = 23
    yield from d.cycle({0: Request(address(6, row), we=1, wide=1, mask=255, data=wide_data)})
    yield from d.cycle({12: Request(address(7, row))},
                       expect={"sram_ce_o": 0xC0, ("sram_we_o", 6): 1, ("sram_we_o", 7): 1,
                               ("sram_wmask_o", 6): 15, ("sram_wmask_o", 7): 15,
                               ("sram_wdata_o", 6): even_data, ("sram_wdata_o", 7): odd_data})
    yield from d.cycle({1: Request(address(6, row), wide=1, seq=15)},
                       expect={"sram_ce_o": 0x80, ("sram_we_o", 7): 0})
    yield from d.cycle({1: Request(address(7, row), seq=2)},
                       expect={("dma_rsp_o", 0, "rvalid"): 1, ("dma_rsp_o", 0, "rdata"): odd_data})
    yield from d.cycle({1: Request(address(6, row), seq=3)},
                       expect={("core_rsp_o", 1, "rvalid"): 1, ("core_rsp_o", 1, "rtag"): 61,
                               ("core_rsp_o", 1, "rdata"): wide_data})
    yield from d.cycle(expect={("core_rsp_o", 1, "rtag"): 9,
                               ("core_rsp_o", 1, "rdata", 1): odd_data})
    yield from d.cycle(expect={("core_rsp_o", 1, "rtag"): 13,
                               ("core_rsp_o", 1, "rdata", 0): even_data})
    yield from d.cycle(expect={("core_rsp_o", 1, "rvalid"): 0})

    addr = address(7, row)
    for mask in range(16):
        data = d.rng.getrandbits(256)
        yield from d.cycle({2: Request(addr, we=1, mask=(mask << 4) | (15 - mask), data=data)})
        yield from d.cycle({13: Request(addr)}, expect={("sram_wmask_o", 7): mask})
        for word in range(4):
            if mask & (1 << word):
                word_mask = WORD_MASK << (32 * word)
                odd_data = (odd_data & ~word_mask) | ((data >> 128) & word_mask)
        yield from d.idle()
        yield from d.cycle(expect={("dma_rsp_o", 1, "rdata"): odd_data})

    changed = Request(address(6, row), we=1, wide=1, mask=0xA5, data=0)
    yield from d.cycle({0: changed})
    yield from d.cycle({1: Request(changed.addr, wide=1)},
                       expect={"sram_ce_o": 0xC0,
                               ("sram_wmask_o", 6): 5, ("sram_wmask_o", 7): 10,
                               ("sram_wdata_o", 6, 0): 0, ("sram_wdata_o", 6, 2): 0,
                               ("sram_wdata_o", 7, 1): 0, ("sram_wdata_o", 7, 3): 0})
    yield from d.idle()
    even_retained = even_data & (WORD_MASK << 32 | WORD_MASK << 96)
    odd_retained = odd_data & (WORD_MASK | WORD_MASK << 64)
    yield from d.cycle(expect={("core_rsp_o", 1, "rdata"): even_retained | (odd_retained << 128)})


def configuration(d):
    yield from d.cycle(reset=True)
    for addr in (0, 4, 8, 12, 0xFFFC):
        data = 0xBEEF0000 + addr
        bank = 2 * (addr >> 14) + ((addr >> 4) & 1)
        row, word = (addr >> 5) & 511, (addr >> 2) & 3
        for request in (cfg_write(addr, data), cfg_read(addr, d.rng.getrandbits(32))):
            write = request[1]
            yield from d.cycle(cfg=request, expect={"cfg_ack_o": 0, "sram_ce_o": 0})
            access = {"sram_ce_o": 1 << bank, ("sram_addr_o", bank): row,
                      ("sram_we_o", bank): write, "cfg_ack_o": 0}
            if write:
                access[("sram_wmask_o", bank)] = 1 << word
                access[("sram_wdata_o", bank, word)] = data
            yield from d.cycle(expect=access)
            yield from d.cycle(expect={"cfg_ack_o": 0, "sram_ce_o": 0})
            yield from d.cycle(expect={"cfg_ack_o": 1, "sram_ce_o": 0,
                                       "cfg_rdata_o": 0 if write else data})
    same_read = cfg_read(0, 0xB102)
    yield from d.cfg_access(same_read, 3, 0xBEEF0000)
    yield from d.cfg_access(same_read, 3, 0xBEEF0000)
    yield from d.cfg_access(cfg_write(0, 0xBEEF0000), 3)
    yield from d.cfg_access(cfg_write(0, 0xBEEF0000), 3)
    yield from d.cycle(reset=True, reset_cfg=dict(zip(CFG_PINS, cfg_write(0, 0xBEEF0000))))
    yield from d.idle(3)
    yield from d.cycle(cfg=cfg_read(CONTROL), expect={"cfg_ack_o": 0, "sram_ce_o": 0})
    yield from d.cycle(expect={"cfg_ack_o": 1, "cfg_rdata_o": 0, "sram_ce_o": 0})
    yield from d.cfg_access(cfg_write(CONTROL, 0xFFFFFFFE), 1)
    yield from d.cfg_access(cfg_read(CONTROL, 0xA5A5A5A5), 1, 0)
    yield from d.cfg_access(cfg_read(0), 3, 0xBEEF0000)
    yield from d.idle(3)
    yield from d.cycle(cfg=cfg_read(0))
    yield from d.idle(2)
    yield from d.cycle(reset=True, reset_cfg={"cfg_req_i": 0},
                       expect={"cfg_ack_o": 1, "cfg_rdata_o": 0xBEEF0000})
    yield from d.idle(3)
    for phase in (0, 1):
        yield from d.cycle(cfg=cfg_write(0, 0xBAD), expect={"cfg_ack_o": 0})
        yield from d.idle(phase)
        yield from d.cycle(reset=True, expect={"cfg_ack_o": 0, "sram_ce_o": 0})
        yield from d.cfg_access(cfg_read(0), 3, 0xBAD if phase else 0xBEEF0000)
    yield from d.cycle(cfg=cfg_write(CONTROL, 0), expect={"cfg_ack_o": 0})
    yield from d.cycle(reset=True, reset_cfg={"cfg_req_i": 0},
                       expect={"cfg_ack_o": 1, "cfg_rdata_o": 0})
    yield from d.idle(2)


def resets(d):
    yield from d.cycle(reset=True)
    row = 30
    read = Request(address(0, row), seq=7)
    write = Request(read.addr, we=1, mask=15, data=0x12345678)
    yield from d.cycle({12: write})
    yield from d.cycle({1: read}, expect={"sram_ce_o": 1, ("dma_rsp_o", 0, "wdone"): 1})
    cancelled = Request(read.addr, we=1, mask=15, data=0xDEAD)
    yield from d.cycle({2: cancelled, 12: Request(address(1, row), we=1, mask=15, data=0xDEAD)},
                       expect={"sram_ce_o": 1, ("core_rsp_o", 1, "gnt"): 1})
    yield from d.cycle(reset=True, expect={("core_rsp_o", 1, "rvalid"): 1,
                                          ("core_rsp_o", 1, "rdata", 0): 0x12345678,
                                          ("core_rsp_o", 2, "gtag"): 2,
                                          ("dma_rsp_o", 0, "wdone"): 1, "sram_ce_o": 0})
    yield from d.cycle({0: read, 2: read}, expect={("core_rsp_o", 2, "gnt"): 0,
                                                  ("dma_rsp_o", 0, "wdone"): 0,
                                                  ("core_rsp_o", 1, "rvalid"): 0})
    yield from d.cycle({0: read, 2: read}, expect={("core_rsp_o", 0, "gnt"): 1})
    yield from d.cycle(expect={("core_rsp_o", 2, "gnt"): 1,
                               ("core_rsp_o", 0, "rdata", 0): 0x12345678})
    yield from d.idle(2)
    yield from d.cycle({12: read})
    yield from d.cycle(reset=True, expect={"sram_ce_o": 0})
    yield from d.cycle(expect={("dma_rsp_o", 0, "rvalid"): 0})
    yield from d.cycle({12: read})
    yield from d.cycle(expect={"sram_ce_o": 1})
    yield from d.cycle(reset=True, expect={("dma_rsp_o", 0, "rdata"): 0x12345678})
    yield from d.cycle(expect={("dma_rsp_o", 0, "rvalid"): 0})


def narrow_addresses(d):
    """Sweep both address halves on both requester interfaces, including both row endpoints."""
    yield from d.cycle(reset=True)
    rows = d.ports.params["DM_ROWS"]
    for parity in (0, 1):
        for row in range(rows + 1):
            requests = {}
            if row < rows:
                for i in range(4):
                    requests[i] = Request(address(2 * i + parity, row), we=1, mask=row % 256)
                    requests[12 + i] = Request(address(2 * i + 1 - parity, row), we=1, mask=row % 16)
            expected = {"sram_ce_o": 255 if row else 0}
            if row:
                expected |= {("sram_addr_o", bank): row - 1 for bank in range(8)}
            yield from d.cycle(requests, expect=expected)
    yield from d.idle(2)


def zeroisation(d):
    rows = d.ports.params["DM_ROWS"]
    yield from d.cycle(reset=True)
    dword = 0xA55AA55A
    full = dword * sum(1 << (32 * word) for word in range(8))
    for row in range(rows):
        yield from d.cycle({i: Request(address(2 * i, row), we=1, wide=1, mask=255, data=full)
                            for i in range(4)})
    yield from d.cfg_access(cfg_read(CONTROL), 1, 0)
    busy = {i: Request(address(2 * i, 3), wide=1) for i in range(4)}
    write = Request(address(1, rows - 1), we=1, mask=15, data=full & ((1 << 128) - 1))
    yield from d.cycle({12: write}, expect={("dma_rsp_o", 0, "gnt"): 1})
    core_write = Request(write.addr, we=1, mask=0xF0, data=full)
    yield from d.cycle({2: core_write}, cfg=cfg_write(CONTROL, 0xFFFFFFFF),
                       expect={("dma_rsp_o", 0, "wdone"): 1, "sram_ce_o": 2})
    for t in range(1, rows + 2):
        regs = {2: cfg_read(CONTROL), 4: cfg_write(CONTROL, 0), 6: cfg_write(CONTROL, 1),
                rows: cfg_read(CONTROL)}
        expected = {"sram_ce_o": 2 if t == 1 else 255,
                    "cfg_ack_o": int(t in (1, 3, 5, 7, rows + 1)),
                    "cfg_rdata_o": int(t in (3, rows + 1)),
                    ("core_rsp_o", 0, "gnt"): 0,
                    ("core_rsp_o", 2, "gnt"): int(t == 1),
                    ("dma_rsp_o", 0, "gnt"): int(t == rows + 1)}
        if t >= 2:
            for bank in range(8):
                expected[("sram_addr_o", bank)] = t - 2
                expected[("sram_wmask_o", bank)] = 15
                expected[("sram_wdata_o", bank)] = 0
        # The last clear beat arbitrates from position 3 after core 2's write.
        # Keeping position 13 from DMA 0's write would grant the wide core 0.
        yield from d.cycle(busy | {12: Request(address(0, 3))}, cfg=regs.get(t), expect=expected)
    yield from d.cfg_access(cfg_read(CONTROL), 1, 0)

    for t in range(rows + 2):
        reqs = {i: Request(address(2 * i, t), wide=1) for i in range(4)} if t < rows else {}
        seen = {("core_rsp_o", i, "rdata"): 0 for i in range(4)} if t >= 2 else {}
        yield from d.cycle(reqs, expect=seen)

    # Reset aborts clearing at its midpoint, so a written row on either side survives
    # with a different value. A waiting data-memory access must also be discarded.
    middle = rows // 2
    for row in (middle - 1, middle, rows - 1):
        yield from d.cycle({12: Request(address(0, row), we=1, mask=15, data=full & ((1 << 128) - 1))})
    yield from d.cfg_access(cfg_write(CONTROL, 1), 1)
    yield from d.cycle(cfg=cfg_read((address(0, middle) << 4)))
    yield from d.idle(middle - 1)
    yield from d.cycle(reset=True, expect={"sram_ce_o": 0, "cfg_ack_o": 0})
    yield from d.cfg_access(cfg_read(CONTROL), 1, 0)
    yield from d.cfg_access(cfg_read(address(0, middle - 1) << 4), 3, 0)
    yield from d.cfg_access(cfg_read(address(0, middle) << 4), 3, dword)
    yield from d.cfg_access(cfg_read(address(0, rows - 1) << 4), 3, dword)

    yield from d.cfg_access(cfg_write(CONTROL, 1), 1)
    yield from d.cycle(cfg=cfg_read(address(0, rows - 1) << 4), expect={"cfg_ack_o": 0})
    yield from d.idle(rows)
    for age in range(1, 4):
        yield from d.cycle(expect={"cfg_ack_o": int(age == 2), "cfg_rdata_o": 0})


def wait_through_clear(d):
    rows, limit = (d.ports.params[name] for name in ("DM_ROWS", "STARVE_LIMIT"))
    yield from d.cycle(reset=True)
    yield from d.cfg_access(cfg_write(CONTROL, 1), 1)
    blocked = {0: Request(address(0, 11), wide=1)}
    resumed = rows + 1
    forced_at = resumed + limit
    for t in range(2, forced_at + 4):
        expected = {"cfg_ack_o": int(t == forced_at + 3),
                    ("core_rsp_o", 0, "gnt"): int(t > resumed and t != forced_at + 1)}
        if t == resumed:
            expected["sram_ce_o"] = 255
        elif t == forced_at + 1:
            expected.update(sram_ce_o=1)
            expected[("sram_addr_o", 0)] = rows - 1
        yield from d.cycle(blocked, cfg=cfg_read(address(0, rows - 1) << 4) if t == 2 else None,
                           expect=expected)
    yield from d.idle(2)


def last_clear_row_config(d):
    rows = d.ports.params["DM_ROWS"]

    def quiet_inputs(values):
        quiet = d.ports.idle(rst_n=values["rst_n"])
        if values["rst_n"] and values["cfg_req_i"]:
            quiet.update((name, values[name]) for name in CFG_PINS)
        quiet["dma_req_i"][0]["req"] = values["dma_req_i"][0]["req"]
        # Preserve the macro's scheduled response. Every read here follows a clear.
        for bank, data in d.sram.read_data.items():
            quiet["sram_rdata_i"][bank] = data
        values.update(quiet)

    clear = cfg_write(CONTROL, 1)
    idle = {"cfg_ack_o": 0, "cfg_rdata_o": 0, "sram_ce_o": 0}
    for final_cfg in (cfg_read(CONTROL, 0), clear):
        yield from d.cycle(reset=True, alter=quiet_inputs)
        yield from d.cycle(cfg=clear, expect=idle, alter=quiet_inputs)
        yield from d.cycle(expect=idle | {"cfg_ack_o": 1}, alter=quiet_inputs)

        for row in range(rows):
            expected = {"cfg_ack_o": 0, "cfg_rdata_o": 0, "sram_ce_o": 255, "sram_we_o": 255}
            for bank in range(8):
                expected[("sram_addr_o", bank)] = row
                expected[("sram_wmask_o", bank)] = 15
                expected[("sram_wdata_o", bank)] = 0
            yield from d.cycle(cfg=final_cfg if row == rows - 1 else None,
                               expect=expected, alter=quiet_inputs)

        write = final_cfg[1]
        yield from d.cycle(expect=idle | {"cfg_ack_o": 1, "cfg_rdata_o": 1 - write},
                           alter=quiet_inputs)
        if write:
            # An erroneously repeated clear stops this DMA grant in the next cycle.
            yield from d.cycle({12: Request(0)}, expect=idle | {("dma_rsp_o", 0, "gnt"): 1},
                               alter=quiet_inputs)
            yield from d.cycle(expect=idle | {"sram_ce_o": 1, ("sram_we_o", 0): 0,
                                              ("sram_addr_o", 0): 0}, alter=quiet_inputs)
            yield from d.cycle(expect=idle | {("dma_rsp_o", 0, "rvalid"): 1,
                                              ("dma_rsp_o", 0, "rdata"): 0}, alter=quiet_inputs)
        yield from d.cycle(expect=idle, alter=quiet_inputs)


def directed():
    return (requesters, arbitration, conflicts, forced, read_write, configuration, resets,
            inactive_payload, narrow_addresses, zeroisation, wait_through_clear, last_clear_row_config)


def random_trace(d, cycles=6000):
    rng = d.rng
    yield from d.cycle(reset=True)
    previous = {}
    traffic = 0.0
    commit_rate = 0.0
    churn = 0.0
    hot = 0
    rows = d.ports.params["DM_ROWS"]
    for t in range(cycles):
        if t % 151 == 0:
            traffic = rng.choice((0.14, 0.48, 0.85, 0.99))
            hot = rng.randrange(4)
        if t % 233 == 0:
            commit_rate = rng.choice((0.28, 0.69, 0.94, 1.0))
        if t % 109 == 0:
            churn = rng.choice((0.24, 0.64, 1.0))
        if rng.random() < 0.003:
            yield from d.cycle(reset=True)
            previous = {}
            continue
        new = {}
        for i in range(16):
            if i in previous and rng.random() >= churn:
                new[i] = previous[i]
            elif rng.random() < traffic:
                bank = 2 * hot + rng.randrange(2) if rng.random() < 0.81 else rng.randrange(8)
                row = rng.randrange(12) if rng.random() < 0.75 else rng.randrange(rows)
                wide = int(i < 12 and rng.random() < 0.40)
                new[i] = Request(address(bank & ~1 if wide else bank, row),
                                 rng.randrange(2), wide, rng.randrange(16),
                                 rng.getrandbits(8 if i < 12 else 4),
                                 rng.getrandbits(256 if i < 12 else 128))
        commits = {}
        for i, req in (d.previous or {}).items():
            tag = (req.seq << 2) | (i % 3)
            if rng.random() < 0.11:
                tag ^= rng.randrange(1, 64)
            commits[i] = int(rng.random() < commit_rate), tag
        cfg = None
        if d.cfg is None and rng.random() < 0.36:
            target = CONTROL if rng.random() < 0.16 else (
                (address(hot * 2 + rng.randrange(2), rng.randrange(rows)) << 4)
                | (rng.randrange(4) << 2)
            )
            cfg = (1, rng.randrange(2), target, rng.getrandbits(32))
        yield from d.cycle(new, cfg=cfg, commits=commits)
        previous = new
    for _ in range(d.ports.params["DM_ROWS"] + d.ports.params["STARVE_LIMIT"] + 4):
        if d.cfg is None:
            break
        yield from d.cycle()
    yield from d.idle(4)


def reset(ports, rng):
    """Compatibility for a plain reset beat in a trace that does not use Driver."""
    values = ports.noise(rng, rst_n=0)
    for req in values["core_req_i"]:
        req["commit"] = 0
        if req["req"] and req["wide"]:
            req["addr"] &= ~1
    if getattr(ports, "sram", None) is not None:
        values["sram_rdata_i"] = ports.sram.drive(rng)
    return [values]


def broken_core(d, field):
    yield from d.cycle(reset=True)
    yield from d.cycle({12: Request(address(4, 21), we=1)}, cfg=cfg_read(CONTROL))

    def alter(values):
        core = values["core_req_i"][1]
        if field == "wide":
            core["addr"] |= 1
        else:
            core["commit"] = 1

    reqs = {1: Request(address(2, 21), wide=1)} if field == "wide" else {}
    yield from d.cycle(reqs, alter=alter, expect={"cfg_ack_o": 1, ("dma_rsp_o", 0, "wdone"): 1})
    yield from d.idle()
    yield from d.cycle(reset=True)
    yield from d.cfg_access(cfg_read(CONTROL), 1, 0)


def broken_sram(d):
    yield from d.cycle(reset=True)
    even, odd = address(0, 22), address(1, 23)
    yield from d.cycle({12: Request(even, we=1, mask=1, data=0x12345678),
                        13: Request(odd, we=1, mask=15, data=0x87654321)})
    yield from d.cycle({12: Request(even), 1: Request(odd, seq=9)})
    yield from d.cycle(cfg=cfg_read(CONTROL), expect={"sram_ce_o": 3})

    def wrong_word(values):
        values["sram_rdata_i"][0] ^= 1

    yield from d.cycle({14: Request(even)}, alter=wrong_word,
                       expect={("dma_rsp_o", 0, "rvalid"): 1, ("core_rsp_o", 1, "rvalid"): 1,
                               ("core_rsp_o", 1, "rtag"): 37, ("dma_rsp_o", 2, "gnt"): 1,
                               "cfg_ack_o": 1, "cfg_rdata_o": 0})
    yield from d.idle()
    yield from d.cycle(reset=True)
    yield from d.cfg_access(cfg_read(CONTROL), 1, 0)


def broken_hold(d, field):
    yield from d.cycle(reset=True)
    yield from d.cycle(cfg=cfg_write(12, 0xCEFE))

    def alter(values):
        values[field] ^= 4 if field == "cfg_addr_i" else 1

    yield from d.cycle(alter=alter, expect={"cfg_ack_o": 0, "sram_ce_o": 1,
                                          ("sram_wmask_o", 0): 8})
    yield from d.idle()
    yield from d.cycle(reset=True)
    yield from d.cfg_access(cfg_read(CONTROL), 1, 0)


def broken_address(d, addr):
    yield from d.cycle(reset=True)
    yield from d.cycle({13: Request(address(7, 2), we=1)})
    yield from d.cycle(cfg=cfg_read(addr),
                       expect={"sram_ce_o": 128, ("dma_rsp_o", 1, "wdone"): 1, "cfg_ack_o": 0})
    yield from d.cycle(reset=True)
    yield from d.cfg_access(cfg_read(CONTROL), 1, 0)


def violations(d):
    """Each trace has exactly one deliberately broken assumption at the given beat."""
    for field in ("wide", "commit"):
        yield "DMARB_ENV_CORE", field, 2, broken_core(d, field)
    yield "DMARB_ENV_SRAM", "selected word", 4, broken_sram(d)
    for field in CFG_PINS:
        yield "CFG_ENV_HOLD", field, 2, broken_hold(d, field)
    yield "CFG_ENV_ADDR", "unaligned", 2, broken_address(d, 2)
    yield "CFG_ENV_ADDR", "unmapped", 2, broken_address(d, 0x10000)
