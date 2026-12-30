"""Directed scenarios specified as bus beats with manually selected owners."""

from dataclasses import dataclass, field

from ct_dm_arb_env import CONTROL
from ct_dm_arb_stimulus import Request, address, cfg_read, cfg_write

HALF = (1 << 128) - 1
WORD = (1 << 32) - 1


def rd(bank, row=5, *, wide=0, seq=1):
    return Request(address(bank, row), wide=wide, seq=seq)


def wr(bank, row, data, *, mask=15, wide=0, seq=1):
    return Request(address(bank, row), we=1, wide=wide, seq=seq, mask=mask, data=data)


def cfg_addr(bank, row=5, lane=0):
    return (address(bank, row) << 4) | (lane << 2)


def grants(*, cores=(), dmas=()):
    return ({("core_rsp_o", i, "gnt"): int(i in cores) for i in range(12)} |
            {("dma_rsp_o", i, "gnt"): int(i in dmas) for i in range(4)})


def accesses(*slots):
    """Expand manually assigned (bank, row[, mask, data]) macro operations."""
    expected = {"sram_ce_o": sum(1 << slot[0] for slot in slots)}
    for bank, row, *write in slots:
        expected["sram_addr_o", bank] = row
        expected["sram_we_o", bank] = int(bool(write))
        if write:
            mask, data = write
            expected["sram_wmask_o", bank] = mask
            for lane in range(4):
                if mask & (1 << lane):
                    expected["sram_wdata_o", bank, lane] = data >> (32 * lane) & WORD
    return expected


def ack(data=0, valid=1):
    return {"cfg_ack_o": valid, "cfg_rdata_o": data}


def clear(row):
    return accesses(*((bank, row, 15, 0) for bank in range(8)))


def updated(original, mask, data):
    bits = sum(WORD << (32 * lane) for lane in range(8) if mask & (1 << lane))
    return (original & ~bits) | (data & bits)


@dataclass
class Beat:
    req: dict = field(default_factory=dict)
    out: dict = field(default_factory=dict)
    cfg: tuple | None = None
    commits: dict = field(default_factory=dict)
    reset: bool = False
    cfg_pins: tuple | None = None
    inactive_bank: int | None = None
    clear_reset_requests: bool = False


def read_return(owner, tag, *banks):
    """Use the SRAM input on this beat for coverage of an externally driven read."""
    port = "core_rsp_o" if owner < 12 else "dma_rsp_o"
    channel = owner if owner < 12 else owner - 12
    expected = {(port, channel, "rvalid"): 1}
    if owner < 12:
        expected[port, channel, "rtag"] = tag
        for bank in banks:
            expected[port, channel, "rdata", bank & 1] = ("sram_rdata_i", bank)
    else:
        expected[port, channel, "rdata"] = ("sram_rdata_i", banks[0])
    return expected


def config_return(bank, lane):
    return ("previous_sram_word", bank, lane)


def value_at(record, path):
    port, *selectors = (path,) if isinstance(path, str) else path
    value = record["out"][port]
    if port == "sram_we_o" and selectors:
        return (value >> selectors[0]) & 1
    if port == "sram_wdata_o" and len(selectors) == 2:
        return (value[selectors[0]] >> (32 * selectors[1])) & WORD
    if port == "core_rsp_o" and len(selectors) == 3:
        return (value[selectors[0]][selectors[1]] >> (128 * selectors[2])) & HALF
    for selector in selectors:
        value = value[selector]
    return value


def input_value(record, path):
    port, bank, *lane = path
    data = record["in"]["sram_rdata_i"][bank]
    return (data >> (32 * lane[0])) & WORD if lane else data


def matches(cycles, beats, start):
    """Match the selected inputs and observed consequences of one waveform."""
    if start + len(beats) > len(cycles):
        return False
    previous_requests = {}
    held = None
    for index, beat in enumerate(beats):
        sample = cycles[start + index]
        inputs, outputs = sample["in"], sample["out"]
        if inputs["rst_n"] == beat.reset:
            return False
        if not beat.reset or beat.req or beat.clear_reset_requests:
            pins = inputs["core_req_i"] + inputs["dma_req_i"]
            if {i for i, req in enumerate(pins) if req["req"]} != beat.req.keys():
                return False
            for i, req in beat.req.items():
                pin = pins[i]
                if (pin["addr"], pin["we"], pin.get("wide", 0)) != (req.addr, req.we, req.wide):
                    return False
                if i < 12 and pin["tag"] != (req.seq << 2) | (i % 3):
                    return False
                if req.we:
                    shift = 4 * (req.addr & 1) if i < 12 and not req.wide else 0
                    mask = req.mask if req.wide else req.mask >> shift
                    if pin["wmask"] >> shift & (255 if req.wide else 15) != mask:
                        return False
                    if updated(0, req.mask, pin["wdata"]) != updated(0, req.mask, req.data):
                        return False
        if beat.inactive_bank is not None:
            for pin in inputs["core_req_i"] + inputs["dma_req_i"]:
                if not pin["req"] and pin["addr"] != address(beat.inactive_bank, 1):
                    return False
        for i, previous in previous_requests.items():
            if i >= 12 or (beat.reset and i not in beat.commits):
                continue
            commit, tag = beat.commits.get(i, (1, (previous.seq << 2) | (i % 3)))
            pin = inputs["core_req_i"][i]
            if pin["commit"] != commit or ((commit or i in beat.commits) and pin["ctag"] != tag):
                return False
        if beat.reset:
            held = None
        elif beat.cfg is not None:
            held = beat.cfg
        config = beat.cfg_pins if beat.cfg_pins is not None else held
        if config is not None:
            if any(want is not None and inputs[key] != want
                   for key, want in zip(("cfg_req_i", "cfg_we_i", "cfg_addr_i", "cfg_wdata_i"), config)):
                return False
        elif not beat.reset and inputs["cfg_req_i"]:
            return False
        if outputs["cfg_ack_o"]:
            held = None
        for path, want in beat.out.items():
            if isinstance(want, tuple):
                is_cfg = want[0] == "previous_sram_word"
                want = input_value(cycles[start + index - int(is_cfg)], want)
            if value_at(sample, path) != want:
                return False
        previous_requests = {} if beat.reset else beat.req
    return True


def drive_case(d, beats):
    """Resolve SRAM data from the external memory at the expected read access."""
    previous_capture = {}
    config_capture = {}
    written = {}
    for beat in beats:
        expected = {}
        for path, want in beat.out.items():
            if isinstance(want, tuple):
                if want[0] == "previous_sram_word":
                    _, bank, lane = want
                    want = (config_capture[bank] >> (32 * lane)) & WORD
                else:
                    want = previous_capture[want[1]]
            expected[path] = want
        readbacks = {}
        for bank in range(8):
            row = beat.out.get(("sram_addr_o", bank))
            if row is None:
                continue
            cell = bank, row
            before = written.get(cell, d.sram.rows[bank][row])
            if beat.out["sram_we_o", bank]:
                mask = beat.out.get(("sram_wmask_o", bank))
                if mask is None:
                    continue
                payload = sum(beat.out.get(("sram_wdata_o", bank, lane), 0) << (32 * lane)
                              for lane in range(4))
                written[cell] = updated(before, mask, payload)
            else:
                readbacks[bank] = before
        config_capture, previous_capture = previous_capture, readbacks

        def alter(values):
            if beat.cfg_pins is not None:
                for key, val in zip(("cfg_req_i", "cfg_we_i", "cfg_addr_i", "cfg_wdata_i"),
                                    beat.cfg_pins):
                    if val is not None:
                        values[key] = val
            if beat.reset and (beat.req or beat.commits or beat.clear_reset_requests):
                for i, pin in enumerate(values["core_req_i"] + values["dma_req_i"]):
                    pin["req"] = int(i in beat.req)
                    if i in beat.req:
                        req = beat.req[i]
                        pin.update(addr=req.addr, we=req.we)
                        if i < 12:
                            pin.update(wide=req.wide, tag=(req.seq << 2) | (i % 3))
                        if req.we:
                            pin.update(wmask=req.mask, wdata=req.data)
                    if i < 12 and i in beat.commits:
                        pin["commit"], pin["ctag"] = beat.commits[i]
            if not beat.reset:
                for i, (commit, tag) in beat.commits.items():
                    values["core_req_i"][i].update(commit=commit, ctag=tag)
            if beat.inactive_bank is not None:
                for pin in values["core_req_i"] + values["dma_req_i"]:
                    if not pin["req"]:
                        pin["addr"] = address(beat.inactive_bank, 1)

        yield from d.cycle(beat.req, expect=expected, cfg=beat.cfg, reset=beat.reset,
                           commits=beat.commits, alter=alter)


def initialize_reads(d, waveforms):
    """Give small read scenarios distinct nonzero contents using DMA writes."""
    cells = set()
    for beats in waveforms:
        for beat in beats:
            for bank in range(8):
                if beat.out.get(("sram_we_o", bank)) == 0:
                    cells.add((bank, beat.out["sram_addr_o", bank]))
        if len(cells) > 64:
            return
    if not cells:
        return
    yield from d.cycle(reset=True)
    previous = None
    for bank, row in sorted(cells):
        expected = accesses(previous) if previous else accesses()
        data = signature(bank, row)
        yield from d.cycle({12: wr(bank, row, data)}, expect=expected | grants(dmas=(0,)))
        previous = (bank, row, 15, data)
    yield from d.cycle(expect=accesses(previous))


def drive_waveforms(d, waveforms):
    yield from initialize_reads(d, waveforms)
    for beats in waveforms:
        yield from drive_case(d, beats)


def arbitration_cases(limit):
    b = Beat
    idle = accesses()
    yield "DMARB_PICK_4_RETRY_WIDE", [b(reset=True),
        b({0: wr(0, 50, 0x1234), 1: rd(0, 51, wide=1)}, grants()),
        b({1: rd(0, 51, wide=1), 12: rd(1, 52)},
          grants(cores=(0,)) | accesses((0, 50, 15, 0x1234))),
        b(out=grants(cores=(1,)) | accesses((0, 51), (1, 51))),
        b(out=read_return(1, 5, 0, 1))]
    for commit, winner, name in ((0, 0, "VOID_WITH_FILL"), (1, 4, "FIRST_AND_FILL_EXECUTE")):
        retire = accesses((0, 30), (1, 31)) if commit else accesses((1, 31))
        new_row = 33 if commit else 32
        yield "DMARB_PTR_2_" + name, [b(reset=True),
            b({3: rd(0, 30), 12: rd(1, 31)}, grants(dmas=(0,))),
            b({0: rd(0, 32), 4: rd(0, 33), 13: rd(0, 34)},
              grants(cores=(3,)) | retire, commits={3: (commit, 4)}),
            b(out=grants(cores=(winner,)) | accesses((0, new_row))),
            b(out=read_return(winner, 4 | (winner % 3), 0))]
    yield "DMARB_DMA_GNT_1_WRAP_BOUNDARY", [b(reset=True),
        b({14: rd(0, 10)}, grants(dmas=(2,))),
        b({0: rd(0, 11), 12: rd(0, 12), 15: rd(0, 13)},
          grants(dmas=(3,)) | accesses((0, 10))),
        b({0: rd(0, 11), 12: rd(0, 12)}, grants() | accesses((0, 13))),
        b(out=grants(cores=(0,)) | accesses((0, 11)))]
    for bank in (0, 1):
        addr = cfg_addr(bank, 40)
        blocking = {12: rd(bank, 30)}
        if bank == 0:
            blocking[15] = rd(0, 31)
        window = []
        for age in range(limit):
            ch = 3 if bank == 0 and age % 2 else 0
            window.append(b(blocking, grants(dmas=(ch,)) | ack(valid=0),
                            cfg=cfg_read(addr) if age == 0 else None))
        if bank == 0:
            window.extend([
                b({4: rd(1, 32)}, grants()),
                b({0: rd(1, 33), 5: rd(1, 34)},
                  grants(cores=(4,)) | accesses((0, 40), (1, 32))),
                b(out=grants(cores=(0,)) | accesses((1, 33))),
                b(out=ack(config_return(0, 0))),
            ])
            name = "DMARB_PTR_2_FORCED_FILL"
        else:
            local = blocking | {13: rd(0, 32), 14: rd(2, 33)}
            window.extend([
                b(local, grants(dmas=(1, 2)) | accesses((1, 30))),
                b(local, grants(dmas=(0, 1, 2)) | accesses((0, 32), (1, 40), (2, 33))),
                b(out=accesses((0, 32), (1, 30), (2, 33))),
                b(out=ack(config_return(1, 0))),
            ])
            name = "DMARB_DMA_GNT_1_CONFIG_SCOPE"
        yield name, [b(reset=True), *window]
    yield "DMARB_ONE_1_CANCEL_NO_FALLBACK", [b(reset=True),
        b({0: rd(0, 5, wide=1), 12: rd(0, 6), 13: rd(1, 7)}, grants()),
        b({12: rd(0, 6), 13: rd(1, 7)}, grants(cores=(0,), dmas=(0, 1)) | idle,
          commits={0: (0, 4)}),
        b(out=accesses((0, 6), (1, 7))),
        b(out=read_return(12, None, 0) | read_return(13, None, 1))]
    yield "DMARB_ONE_1_SEPARATE_PAIRS", [b(reset=True),
        b({0: rd(0, 9, wide=1), 3: rd(3, 10)}),
        b({12: rd(1, 11), 13: rd(3, 12), 14: rd(7, 13)},
          grants(cores=(0, 3), dmas=(0, 1, 2)) | accesses((0, 9), (1, 9), (3, 10))),
        b(out=accesses((1, 11), (3, 12), (7, 13)))]
    yield "DMARB_ONE_1_NARROW_WIDE_NARROW", [b(reset=True),
        b({0: rd(0, 9), 1: rd(1, 10)}),
        b({2: rd(0, 11, wide=1)}, grants(cores=(0, 1)) | accesses((0, 9), (1, 10))),
        b({12: rd(0, 12), 13: rd(1, 13)},
          grants(cores=(2,), dmas=(0, 1)) | accesses((0, 11), (1, 11))),
        b(out=accesses((0, 12), (1, 13)))]
    yield "DMARB_ONE_1_BANK_EDGE", [b(reset=True),
        b({0: rd(0, 0, wide=1), 1: rd(6, 511, wide=1), 12: rd(1), 15: rd(6)}, grants()),
        b(out=grants(cores=(0, 1)) | accesses((0, 0), (1, 0), (6, 511), (7, 511)))]
    yield "DMARB_ONE_1_POLARITY", [b(reset=True),
        b({0: rd(5, 4), 1: rd(4, 5), 2: rd(4, 6, wide=1), 12: rd(4, 7)}, grants()),
        b(out=grants(cores=(0, 1)) | accesses((4, 5), (5, 4)))]
    all_owners = {0: rd(0, 20, wide=1), 1: rd(0, 21), 2: rd(0, 22),
                  3: rd(2, 23), 4: rd(3, 24), 5: rd(2, 25), 6: rd(4, 26),
                  7: rd(5, 27), 8: rd(4, 28), 9: rd(6, 29, wide=1),
                  10: rd(6, 30), 11: rd(6, 31),
                  12: rd(0, 32), 13: rd(2, 33), 14: rd(4, 34), 15: rd(6, 35)}
    yield "DMARB_ONE_1_ALL_REQUEST", [b(reset=True),
        b(all_owners, grants(), cfg=cfg_write(cfg_addr(1), 0x12345678)),
        b(out=grants(cores=(0, 3, 4, 6, 7, 9)) |
          accesses((0, 20), (1, 20), (2, 23), (3, 24), (4, 26), (5, 27), (6, 29), (7, 29))),
        b(out=accesses((1, 5, 1, 0x12345678))),
        b(out=idle | ack(valid=0)),
        b(out=idle | ack())]


def read_cases(rows):
    b = Beat
    idle = accesses()
    r0 = ("core_rsp_o", 0, "rvalid")
    d0 = ("dma_rsp_o", 0, "rvalid")
    cfg = cfg_read(cfg_addr(7, 17, 3))
    yield "DMARB_RD_1_SIMULTANEOUS_READS", [b(reset=True), b(cfg=cfg),
        b({0: rd(1, 11), 3: rd(2, 12, wide=1), 12: rd(4, 13), 13: rd(5, 14)},
          accesses((7, 17)) | grants(dmas=(0, 1))),
        b({14: rd(6, 15)}, accesses((1, 11), (2, 12), (3, 12), (4, 13), (5, 14)) |
          grants(cores=(0, 3), dmas=(2,))),
        b(out=accesses((6, 15)) | ack(config_return(7, 3)) |
          read_return(0, 4, 1) | read_return(3, 4, 2, 3) |
          read_return(12, None, 4) | read_return(13, None, 5) |
          {("dma_rsp_o", 2, "rvalid"): 0}),
        b(out=read_return(14, None, 6))]
    yield "DMARB_RD_1_CANCELED_AMONG_READS", [b(reset=True),
        b({0: rd(1, 11)}),
        b({0: rd(0, 12, wide=1, seq=2), 12: rd(6, 13)}, accesses((1, 11))),
        b({0: rd(7, 14, seq=3)}, accesses((6, 13)) | read_return(0, 4, 1),
          commits={0: (1, 40)}),
        b(out=accesses((7, 14)) | read_return(12, None, 6) | {r0: 0}),
        b(out=read_return(0, 12, 7))]
    yield "DMARB_RD_1_WRITE_GAP_IDLE", [b(reset=True),
        b({2: rd(0, 10), 12: rd(1, 11)}, out={r0: 0, d0: 0}),
        b({2: wr(0, 10, 0xC2), 12: wr(1, 11, 0xD0)}, accesses((0, 10), (1, 11))),
        b(out=accesses((0, 10, 15, 0xC2), (1, 11, 15, 0xD0)) |
          read_return(2, 6, 0) | read_return(12, None, 1) | {("dma_rsp_o", 0, "wdone"): 1}),
        *[b(out=idle | {("core_rsp_o", 2, "rvalid"): 0, d0: 0}) for _ in range(3)]]
    drain = {0: rd(0, 3, wide=1), 12: rd(4, 4)}
    yield "DMARB_RD_1_ZERO_DRAIN_RETURN", [b(reset=True),
        b(drain, grants(dmas=(0,)), cfg=cfg_write(CONTROL, 1)),
        b(drain, accesses((0, 3), (1, 3), (4, 4)) | grants(cores=(0,)) | ack()),
        b(drain, clear(0) | read_return(0, 4, 0, 1) | read_return(12, None, 4)),
        b(drain, clear(1) | {r0: 0, d0: 0}),
        b(out=clear(2) | {r0: 0, d0: 0}), b(reset=True, out=idle)]
    yield "DMARB_RD_1_ISOLATED_PULSE", [b(reset=True),
        b({0: rd(4, 3, wide=1)}, out=idle | {r0: 0}),
        b(out=accesses((4, 3), (5, 3)) | {r0: 0}),
        b(out=idle | read_return(0, 4, 4, 5)),
        *[b(out=idle | {r0: 0}) for _ in range(4)]]
    yield "DMARB_RD_1_RESET_NEXT_STREAM", [b(reset=True),
        b({12: rd(0, 30)}, grants(dmas=(0,))),
        b({12: rd(7, 31)}, accesses((0, 30)) | grants(dmas=(0,))),
        b(out=idle | read_return(12, None, 0), reset=True),
        b({12: rd(3, 32)}, grants(dmas=(0,)) | {d0: 0}),
        b(out=accesses((3, 32)) | {d0: 0}),
        b(out=idle | read_return(12, None, 3))]
    yield "DMARB_RD_1_CFG_WORD_LANES", [b(reset=True),
        b({0: rd(0, 20)}, cfg=cfg_read(cfg_addr(1, 21, 3))),
        b({12: rd(1, 22)}, accesses((0, 20), (1, 21)) | grants(cores=(0,), dmas=(0,))),
        b(out=accesses((1, 22)) | read_return(0, 4, 0) | ack(valid=0)),
        b(out=read_return(12, None, 1) | ack(config_return(1, 3)))]
    yield "DMARB_RD_1_ROW_BOUNDARY", [b(reset=True),
        b({15: rd(7, rows - 1)}, grants(dmas=(3,))),
        b({0: rd(7, 0)}, accesses((7, rows - 1))),
        b(out=accesses((7, 0)) | read_return(15, None, 7) | grants(cores=(0,))),
        b(out=read_return(0, 4, 7))]
    x, y = 0x4444333322221111, 0x8888777766665555
    yield "DMARB_RD_2_WRITE_THEN_READ", [b(reset=True),
        b({2: wr(0, 5, (y << 128) | x, mask=0xA5, wide=1)}),
        b({12: rd(0), 13: rd(1)}, accesses((0, 5, 5, x), (1, 5, 10, y)) |
          grants(cores=(2,), dmas=(0, 1))),
        b(out=accesses((0, 5), (1, 5))),
        b(out=read_return(12, None, 0) | read_return(13, None, 1))]


def conflict_cases(rows, limit):
    b = Beat

    def conf(mask, **other):
        return {"conf_o": mask, **other}

    def contend(bank):
        return {12: rd(bank, 0), 13: rd(bank, 511)}

    yield "DMARB_CONF_1_WALK", [b(reset=True),
        *[b(contend(bank), conf((1 << bank) >> 1)) for bank in range(8)],
        b(out=conf(128)), b(out=conf(0))]
    yield "DMARB_CONF_1_RESET_EDGE", [b(reset=True),
        b(contend(7), conf(0)),
        b(contend(7), conf(128, sram_ce_o=0), reset=True),
        b(contend(7), conf(0, sram_ce_o=0), reset=True),
        b(contend(0), conf(0, sram_ce_o=0)), b(out=conf(1)), b(out=conf(0))]
    yield "DMARB_RST_1_RESET_DOES_NOT_ERASE_CONF", [b(reset=True),
        b(contend(1) | {14: rd(6, 2), 15: rd(6, 3)}, conf(0)),
        b(contend(2), conf(0x42, sram_ce_o=0), reset=True), b(out=conf(0))]
    yield "DMARB_CONF_2_TWO_NARROW", [b(reset=True),
        b({12: rd(1, 0)}, conf(0)),
        b({12: rd(1, 0), 0: rd(1, 1), 13: rd(0, 2)}, conf(0)),
        b({12: rd(1, 0), 0: rd(0, 1)}, conf(2)), b(out=conf(0))]
    yield "DMARB_CONF_2_CONTIGUOUS_THEN_GAP", [b(reset=True),
        b(contend(2), conf(0)), b(contend(2), conf(4)),
        b(contend(2) | {14: rd(3, 5), 15: rd(3, 6)}, conf(4)),
        b(out=conf(12)), b(out=conf(0))]
    yield "DMARB_CONF_2_PULSE_AND_REISSUE", [b(reset=True),
        b(contend(4), conf(0)), b(out=conf(16)), b(contend(4), conf(0)),
        b(out=conf(16)), b(out=conf(0))]
    wide = {0: rd(4, wide=1)}
    yield "DMARB_CONF_3_WIDE_NARROW", [b(reset=True),
        b(wide, conf(0)), b(wide | {12: rd(5)}, conf(0)),
        b(wide | {12: rd(5), 13: rd(4)}, conf(32)),
        b(out=conf(48)), b(out=conf(0))]
    yield "DMARB_CONF_3_CANCELED_WINNER", [b(reset=True),
        b({0: rd(0, wide=1), 12: rd(1)}, conf(0)),
        b(out=conf(2, sram_ce_o=0), commits={0: (0, 4)}),
        b(out=conf(0, sram_ce_o=0))]
    block = {12: rd(0, 6)}
    yield "DMARB_CONF_4_CFG_AND_ONE", [b(reset=True),
        b(block, conf(0), cfg=cfg_read(cfg_addr(0))),
        b(block, conf(1)), b(out=conf(1)),
        b(block, conf(0)), b(block, conf(0)),
        b(block, conf(0, cfg_ack_o=1)), b(out=conf(0))]
    yield "DMARB_CONF_4_FORCED_AND_UNRELATED", [b(reset=True),
        *[b(block, conf(int(age != 0)), cfg=cfg_read(cfg_addr(0)) if age == 0 else None)
          for age in range(limit)],
        b(block | {0: rd(0, 9, wide=1), 13: rd(1, 10), 14: rd(7, 11), 15: rd(7, 12)},
          conf(1) | grants(dmas=(1, 2))),
        b(out=conf(0x83) | accesses((0, 5), (1, 10), (7, 11))),
        b(out=conf(0)), b(out=ack(config_return(0, 0)))]
    quiet = {12: rd(0, 17)}
    yield "DMARB_CONF_4_CONTROL_AND_IDLE", [b(reset=True),
        b(quiet, conf(0), cfg=cfg_read(CONTROL, 0), inactive_bank=0),
        b(quiet, conf(0) | ack(), inactive_bank=0),
        *[b(quiet, conf(0) | ack(valid=0), cfg_pins=(0, 1, addr, 1), inactive_bank=0)
          for addr in (0, CONTROL, 0xFFFC, CONTROL)], b(out=conf(0))]
    yield "DMARB_CONF_2_ZERO_EDGE", [b(reset=True),
        b(contend(0), conf(0), cfg=cfg_write(CONTROL, 1)),
        b(contend(0), conf(1) | ack()),
        *[b(contend(0), conf(0) | clear(age - 2),
            cfg=cfg_read(cfg_addr(0, 7)) if age == 2 else None)
          for age in range(2, rows + 2)],
        b(contend(0), conf(1)), b(out=conf(1)), b(out=accesses((0, 7))), b(), b(out=ack(0))]


def config_cases():
    b = Beat
    idle = accesses()
    quiet = ack(valid=0)
    for bank in range(8):
        for lane in range(4):
            addr = cfg_addr(bank, 5, lane)
            yield "DMARB_CFG_1_WORDS", [b(reset=True), b(out=quiet, cfg=cfg_read(addr)),
                b(out=accesses((bank, 5)) | quiet), b(out=idle | quiet),
                b(out=idle | ack(config_return(bank, lane)))]
    for bank, row, lane in ((0, 0, 0), (4, 257, 1)):
        addr = cfg_addr(bank, row, lane)
        name = "DMARB_CFG_2_FIRST" if bank == 0 else "DMARB_CFG_3_READ"
        yield name, [b(reset=True), b(out=idle | quiet, cfg=cfg_read(addr)),
            b(out=accesses((bank, row)) | quiet), b(out=idle | quiet),
            b(out=idle | ack(config_return(bank, lane))),
            b(out=idle | quiet, cfg_pins=(0, 1, CONTROL, 1))]
    a, c = 0xD5A07891, 0x1FEDDEAD
    yield "DMARB_CFG_3_SAME_BANK_ORDER", [b(reset=True),
        b({12: wr(0, 5, a << 64, mask=4)}, grants(dmas=(0,)) | quiet,
          cfg=cfg_read(cfg_addr(0, 5, 2))),
        b(out=accesses((0, 5, 4, a << 64)) | quiet),
        b({12: wr(0, 5, c << 64, mask=4)}, accesses((0, 5)) | quiet),
        b(out=accesses((0, 5, 4, c << 64)) | quiet),
        b(out=idle | ack(a))]
    write_value = 0xF179AE28
    yield "DMARB_CFG_3_HELD_BLOCKED", [b(reset=True),
        *[b({12: rd(3, 10 + age), 13: wr(6, age, 0x100 + age, mask=1)},
            grants(dmas=(0, 1)) | quiet,
            cfg=cfg_write(cfg_addr(3, 257, 3), write_value) if age == 0 else None)
          for age in range(5)],
        b(out=accesses((3, 14), (6, 4, 1, 0x104)) | quiet),
        b(out=accesses((3, 257, 8, write_value << 96)) | quiet),
        b(out=idle | quiet), b(out=idle | ack()),
        b({12: rd(3, 257)}, grants(dmas=(0,))),
        b(out=accesses((3, 257))),
        b(out=read_return(12, None, 3))]
    for reset_age in (1, 2):
        for write in (False, True):
            addr = cfg_addr(2, 25, 1)
            initial = cfg_write(addr, a) if write else cfg_read(addr)
            execution = accesses((2, 25, 2, a << 32)) if write else accesses((2, 25))
            beats = [b(reset=True), b(out=quiet, cfg=initial)]
            if reset_age == 2:
                beats.append(b(out=execution | quiet))
            beats.append(b(out=idle | quiet, reset=True, cfg_pins=(0, 1, 0x1600C, c)))
            beats.extend([b(out=idle | quiet, cfg=cfg_read(addr)),
                b(out=accesses((2, 25)) | quiet), b(out=idle | quiet),
                b(out=idle | ack(config_return(2, 1)))])
            yield "DMARB_CFG_3_RESET_PENDING_STAGES", beats
    yield "DMARB_CFG_3_NEXT_WORD", [b(reset=True),
        b(out=quiet, cfg=cfg_read(cfg_addr(3))),
        b(out=accesses((3, 5)) | quiet), b(out=idle | quiet),
        b(out=idle | ack(config_return(3, 0))),
        b(out=quiet, cfg=cfg_read(cfg_addr(6, 511, 3))),
        b(out=accesses((6, 511)) | quiet), b(out=idle | quiet),
        b(out=idle | ack(config_return(6, 3)))]
    yield "DMARB_CFG_3_REREQUEST_DENIED", [b(reset=True),
        b({0: rd(0, 7)}, quiet, cfg=cfg_read(cfg_addr(0))),
        b(out=idle | quiet | grants(cores=(0,)), commits={0: (0, 4)}),
        b(out=accesses((0, 5)) | quiet), b(out=idle | quiet),
        b(out=idle | ack(config_return(0, 0)))]
    yield "DMARB_CFG_3_INACTIVE_CONFIG_FIELDS", [b(reset=True),
        *[b({12: rd(2, 7 + (i & 1))},
            quiet | {"conf_o": 0} | (accesses((2, 7 + ((i - 1) & 1))) if i else idle),
            cfg_pins=(0, 1, addr, 1)) for i, addr in enumerate((0, 0xFFFC, CONTROL))],
        b(out=accesses((2, 7)) | quiet | {"conf_o": 0}), b(out=idle | quiet)]
    yield "CFG_RDATA_1_SOURCE_ISOLATION", [b(reset=True),
        b(out=quiet, cfg=cfg_read(cfg_addr(1, 5, 3))),
        b({0: rd(0), 12: rd(6)}, accesses((1, 5)) | quiet),
        b(out=accesses((0, 5), (6, 5)) | quiet),
        b(out=idle | ack(config_return(1, 3)) | read_return(0, 4, 0) |
          read_return(12, None, 6))]
    yield "CFG_RDATA_1_CONTROL_AND_SRAM", [b(reset=True),
        b({0: rd(4, 7), 12: rd(2, 8)}, quiet),
        b(out=accesses((4, 7), (2, 8)) | quiet, cfg=cfg_read(CONTROL, 0)),
        b(out=idle | ack() | read_return(0, 4, 4) | read_return(12, None, 2))]
    yield "CFG_RDATA_3_NO_ACK_AFTER_ABORT", [b(reset=True),
        b(out=quiet, cfg=cfg_read(cfg_addr(0))),
        b(out=accesses((0, 5)) | quiet),
        b(out=idle | quiet, reset=True, cfg_pins=(0, 0, CONTROL, 0)),
        *[b(out=idle | quiet) for _ in range(4)]]
    yield "CFG_RDATA_2_WRITE_ACK", [b(reset=True),
        b(out=quiet, cfg=cfg_read(cfg_addr(5, 8, 2))),
        b(out=accesses((5, 8)) | quiet), b(out=quiet),
        b(out=ack(config_return(5, 2))),
        b(out=quiet, cfg=cfg_write(cfg_addr(2, 8, 1), a)),
        b({12: rd(7, 5)}, accesses((2, 8, 2, a << 32)) | quiet),
        b(out=accesses((7, 5)) | quiet),
        b(out=ack() | read_return(12, None, 7))]


def reset_cases():
    b = Beat
    idle = accesses()
    quiet = ack(valid=0)
    r0 = ("core_rsp_o", 0, "rvalid")
    d0 = ("dma_rsp_o", 0, "rvalid")
    yield "DMARB_RST_1_CORE_GRANTED_READ", [b(reset=True),
        b({0: rd(0, wide=1)}),
        b({0: rd(2, 8, seq=2)}, idle | grants(cores=(0,)) |
          {("core_rsp_o", 0, "gtag"): 4}, reset=True, commits={0: (1, 4)}),
        b({0: rd(7, 9, seq=3)}, idle | {r0: 0}),
        b(out=accesses((7, 9)) | grants(cores=(0,)) | {("core_rsp_o", 0, "gtag"): 12}),
        b(out=read_return(0, 12, 7))]
    yield "DMARB_RST_1_CORE_GRANTED_WRITE", [b(reset=True),
        b({2: wr(0, 5, 0x01234567)}),
        b(out=idle | grants(cores=(2,)), reset=True, commits={2: (1, 6)}),
        b({12: rd(0)}), b(out=accesses((0, 5))), b(out=read_return(12, None, 0))]
    write = {15: wr(7, 18, 0xD3)}
    wd = ("dma_rsp_o", 3, "wdone")
    yield "DMARB_RST_1_DMA_ACCEPTED_WRITE", [b(reset=True),
        b(write, grants(dmas=(3,))),
        b(write, idle | grants() | {wd: 1}, reset=True),
        b(out=idle | grants() | {wd: 0}, reset=True, clear_reset_requests=True),
        b({12: rd(7, 18)}, grants(dmas=(0,))),
        b(out=accesses((7, 18))), b(out=read_return(12, None, 7))]
    yield "DMARB_RST_1_EXECUTED_READ", [b(reset=True),
        b({0: rd(0, wide=1), 12: rd(4, 6)}, grants(dmas=(0,))),
        b({3: wr(6, 7, 0xC3), 13: rd(7, 8)},
          accesses((0, 5), (1, 5), (4, 6)) | grants(cores=(0,), dmas=(1,))),
        b(out=idle | grants(cores=(3,)) | read_return(0, 4, 0, 1) |
          read_return(12, None, 4) | {("dma_rsp_o", 1, "rvalid"): 0},
          reset=True, commits={3: (1, 4)}),
        b(out=idle | {r0: 0, d0: 0, ("dma_rsp_o", 1, "rvalid"): 0})]
    wd0 = ("dma_rsp_o", 0, "wdone")
    yield "DMARB_RST_1_CONSECUTIVE_RESETS", [b(reset=True),
        b({12: wr(0, 5, 0xD0), 0: rd(2)}, grants(dmas=(0,))),
        b(out=idle | grants(cores=(0,)) | {wd0: 1}, reset=True, commits={0: (1, 4)}),
        b({13: rd(6)}, idle | grants(dmas=(1,)) | {wd0: 0, r0: 0, d0: 0}),
        b(out=accesses((6, 5)) | {r0: 0, d0: 0}), b(out=read_return(13, None, 6))]
    yield "DMARB_RST_1_CFG_ACK_AND_CAPTURE", [b(reset=True),
        b({12: wr(0, 5, 0xD0)}, grants(dmas=(0,)) | quiet, cfg=cfg_write(CONTROL, 1)),
        b(out=idle | ack() | {wd0: 1}, reset=True, cfg_pins=(0, 0, CONTROL, 0)),
        b(out=idle | quiet | {wd0: 0}, cfg=cfg_read(CONTROL, 0)),
        b(out=idle | ack()), b(out=idle | quiet), b(out=idle | quiet)]


def order_cases(rows):
    b = Beat
    idle = accesses()
    a = 0xA5A5A5A5
    beta = 0x5781A411
    yield "DMARB_ORDER_1_WRITE_THEN_READ", [b(reset=True),
        b({11: rd(0, 7)}),
        b({12: wr(0, 5, a << 32, mask=2), 0: rd(0)},
          grants(cores=(11,), dmas=(0,)) | accesses((0, 7))),
        b({0: rd(0)}, grants() | accesses((0, 5, 2, a << 32))),
        b(out=grants(cores=(0,)) | accesses((0, 5))),
        b(out=read_return(0, 4, 0))]
    yield "DMARB_ORDER_1_READ_THEN_WRITE", [b(reset=True),
        b({0: rd(3)}),
        b({12: wr(3, 5, a, mask=1)}, grants(cores=(0,), dmas=(0,)) | accesses((3, 5))),
        b({13: rd(3)}, grants(dmas=(1,)) | accesses((3, 5, 1, a)) | read_return(0, 4, 3)),
        b(out=accesses((3, 5))), b(out=read_return(13, None, 3))]
    low = 0xABCD1998102011110000000000000876
    high = 0x1234567890ABCDEFFFFFFFFF33333333
    yield "DMARB_ORDER_1_OVERLAP_WRITES", [b(reset=True),
        b({2: wr(0, 5, (high << 128) | low, mask=0x65, wide=1)}),
        b({12: wr(0, 5, low ^ HALF, mask=3), 13: wr(1, 5, high ^ HALF, mask=8)},
          grants(cores=(2,), dmas=(0, 1)) | accesses((0, 5, 5, low), (1, 5, 6, high))),
        b({12: rd(0), 13: rd(1)},
          grants(dmas=(0, 1)) | accesses((0, 5, 3, low ^ HALF), (1, 5, 8, high ^ HALF))),
        b(out=accesses((0, 5), (1, 5))),
        b(out=read_return(12, None, 0) | read_return(13, None, 1))]
    yield "DMARB_ORDER_1_VOID_IN_MIDDLE", [b(reset=True),
        b({12: wr(0, 5, a, mask=1)}, grants(dmas=(0,))),
        b({2: wr(0, 5, beta, mask=1)}, accesses((0, 5, 1, a))),
        b({13: rd(0)}, grants(cores=(2,), dmas=(1,)) | idle, commits={2: (0, 6)}),
        b(out=accesses((0, 5))),
        b(out=read_return(13, None, 0))]
    yield "DMARB_ORDER_1_CFG_AND_DMA", [b(reset=True),
        b(cfg=cfg_write(cfg_addr(0, 5, 1), a)),
        b({12: rd(0)}, accesses((0, 5, 2, a << 32)) | grants(dmas=(0,))),
        b({13: wr(0, 5, low, mask=6)}, accesses((0, 5)) | grants(dmas=(1,))),
        b({14: rd(0)}, accesses((0, 5, 6, low)) | read_return(12, None, 0) | ack()),
        b(out=accesses((0, 5))),
        b(out=read_return(14, None, 0))]
    yield "DMARB_ORDER_1_OTHER_BANKS", [b(reset=True),
        b({12: wr(2, 5, a), 13: rd(3)}, grants(dmas=(0, 1))),
        b({12: rd(2), 13: wr(3, 5, beta)},
          grants(dmas=(0, 1)) | accesses((2, 5, 15, a), (3, 5))),
        b(out=accesses((2, 5), (3, 5, 15, beta)) | read_return(13, None, 3)),
        b(out=read_return(12, None, 2))]
    yield "DMARB_ORDER_1_RESET_BETWEEN_WRITES", [b(reset=True),
        b({12: wr(0, 5, a)}, grants(dmas=(0,))),
        b({2: wr(0, 5, beta)}, accesses((0, 5, 15, a))),
        b(out=idle | grants(cores=(2,)), reset=True, commits={2: (1, 6)}),
        b({13: rd(0)}, grants(dmas=(1,))),
        b(out=accesses((0, 5))),
        b(out=read_return(13, None, 0) | {("dma_rsp_o", 1, "rdata"): a})]
    yield "DMARB_ORDER_1_FINAL_WORD_NEXT_ROW", [b(reset=True),
        b({12: wr(7, rows - 1, a)}, grants(dmas=(0,))),
        b({13: wr(7, 0, beta)}, grants(dmas=(1,)) | accesses((7, rows - 1, 15, a))),
        b({0: rd(7, rows - 1)}, accesses((7, 0, 15, beta))),
        b({0: rd(7, 0, seq=2)}, accesses((7, rows - 1)) | grants(cores=(0,))),
        b(out=accesses((7, 0)) | read_return(0, 4, 7) | {("core_rsp_o", 0, "rdata", 1): a}),
        b(out=read_return(0, 8, 7) | {("core_rsp_o", 0, "rdata", 1): beta})]
    original = 0xD3E483120A3CE8917622B84991474D32
    changed = (a << 96) | (original & ((1 << 96) - 1))
    yield "DMARB_ORDER_1_ZERO_MASK_BETWEEN_WRITERS", [b(reset=True),
        b({12: wr(7, rows - 1, original)}, grants(dmas=(0,))),
        b(out=accesses((7, rows - 1, 15, original))),
        b({12: wr(7, rows - 1, a << 96, mask=8)}, grants(dmas=(0,)) | idle),
        b({15: wr(7, rows - 1, HALF, mask=0)}, grants(dmas=(3,)) |
          accesses((7, rows - 1, 8, a << 96)) | {("dma_rsp_o", 0, "wdone"): 1}),
        b({0: rd(7, rows - 1)}, accesses((7, rows - 1, 0, 0)) |
          {("dma_rsp_o", 3, "wdone"): 1}),
        b(out=accesses((7, rows - 1)) | grants(cores=(0,))),
        b(out=read_return(0, 4, 7) | {("core_rsp_o", 0, "rdata", 1): changed})]
    yield "DMARB_ORDER_1_NO_DUPLICATE_SLOT", [b(reset=True),
        b({2: wr(0, 5, a, mask=1)}),
        b({12: wr(0, 5, beta, mask=1)}, grants(cores=(2,), dmas=(0,)) |
          accesses((0, 5, 1, a))),
        b(out=accesses((0, 5, 1, beta))),
        b({13: rd(0)}, idle | grants(dmas=(1,))),
        b(out=accesses((0, 5))), b(out=read_return(13, None, 0))]
    contenders = {0: rd(0, rows - 1), 12: wr(0, rows - 1, a)}
    yield "DMARB_ORDER_1_ZERO_RELEASE_SLOT", [b(reset=True), b({0: rd(0, 7)}),
        b(out=accesses((0, 7)) | grants(cores=(0,)), cfg=cfg_write(CONTROL, 1)),
        b(out=idle | ack()),
        *[b(out=clear(row)) for row in range(rows - 1)],
        b(contenders, clear(rows - 1) | grants(dmas=(0,))),
        b(contenders, accesses((0, rows - 1, 15, a)) | grants()),
        b(out=accesses((0, rows - 1)) | grants(cores=(0,))),
        b(out=read_return(0, 4, 0) | {("core_rsp_o", 0, "rdata", 0): a})]


def zero_cases(rows):
    b = Beat
    idle = accesses()
    quiet = ack(valid=0)
    start = b(out=idle | quiet, cfg=cfg_write(CONTROL, 1))
    drain = b(out=idle | ack())
    sweep = [b(out=clear(row) | quiet) for row in range(rows)]

    def write_rows(selected_rows):
        beats = []
        for row in selected_rows:
            requests = {i: wr(i * 2, row, (signature(i * 2 + 1, row) << 128) |
                              signature(i * 2, row), mask=255, wide=1)
                        for i in range(4)}
            beats.append(b(requests))
        return [*beats, b()]

    def probe_rows(selected_rows, data_for_bank):
        beats = []
        prev = None
        returning = None
        for row, half in [(row, parity) for row in selected_rows for parity in (0, 1)] + [(None, 0)] * 2:
            banks = tuple(2 * channel + half for channel in range(4))
            requests = {12 + channel: rd(bank, row) for channel, bank in enumerate(banks)} if row is not None else {}
            outputs = grants(dmas=range(4) if requests else ())
            if prev is not None:
                prev_row, prev_banks = prev
                outputs |= accesses(*((bank, prev_row) for bank in prev_banks))
            else:
                outputs |= idle
            if returning is not None:
                returned_row, returned_banks = returning
                for channel, bank in enumerate(returned_banks):
                    outputs["dma_rsp_o", channel, "rvalid"] = 1
                    outputs["dma_rsp_o", channel, "rdata"] = data_for_bank(bank, returned_row)
            beats.append(b(requests, outputs | quiet))
            returning = prev
            prev = (row, banks) if row is not None else None
        return beats

    yield "DMARB_ZERO_1_ALL_ROWS", [b(reset=True), *write_rows(range(rows)),
        start, drain, *sweep, *probe_rows(range(rows), lambda bank, row: 0)]

    for name, stop_row in (("RESET_CUTS_PASS", 0), ("RESET_LAST", rows - 1)):
        old_rows = (0, rows - 1) if stop_row == 0 else (rows - 2, rows - 1)
        def saved(bank, row, stop_row=stop_row):
            return 0 if row < stop_row else signature(bank, row)
        yield "DMARB_ZERO_1_" + name, [b(reset=True), *write_rows(old_rows),
            start, drain, *sweep[:stop_row],
            b(out=idle | quiet, reset=True, cfg_pins=(0, 0, CONTROL, 0)),
            *probe_rows(old_rows, saved)]

    low, high, dma0, dma1 = 0x98765432 << 32, 0x10203040, 0xA0000001, 0xB0000008 << 96
    yield "DMARB_ZERO_1_PER_BANK_MASK", [b(reset=True), *write_rows([rows - 1]),
        start, drain, *sweep[:-1],
        b({2: wr(0, 0, (high << 128) | low, mask=0x12, wide=1),
           12: wr(4, 0, dma0, mask=1), 13: wr(5, 0, dma1, mask=8)},
          clear(rows - 1) | grants(dmas=(0, 1))),
        b(out=accesses((0, 0, 2, low), (1, 0, 1, high), (4, 0, 1, dma0), (5, 0, 8, dma1)) |
          grants(cores=(2,))),
        *probe_rows([rows - 1], lambda bank, row: 0)]

    requests = {12: rd(0)}
    uninterrupted = grants(dmas=(0,)) | accesses((0, 5))
    yield "DMARB_ZERO_1_NO_START_ON_READ", [b(reset=True),
        b(requests, grants(dmas=(0,)) | idle | quiet, cfg_pins=(0, 1, CONTROL, 1)),
        *[b(requests, uninterrupted | quiet, cfg_pins=(0, 1, CONTROL, 1)) for _ in range(4)],
        b(requests, uninterrupted | quiet, cfg=cfg_read(CONTROL, 1)),
        b(requests, uninterrupted | ack()),
        *[b(requests, uninterrupted | quiet) for _ in range(5)], b(out=accesses((0, 5)))]

    wide_data, dma_data = (high << 128) | low, 0xA5567698
    writes = {2: wr(0, 0, wide_data, wide=1, mask=0x12), 12: wr(7, rows - 1, dma_data)}
    for cancel in (False, True):
        name = "DMARB_ZERO_2_DRAIN_CANCELED_CORE" if cancel else "DMARB_ZERO_2_DRAIN_WRITES"
        retire = accesses((7, rows - 1, 15, dma_data)) if cancel else accesses(
            (0, 0, 2, low), (1, 0, 1, high), (7, rows - 1, 15, dma_data))
        yield name, [b(reset=True),
            b(writes, grants(dmas=(0,)) | quiet, cfg=cfg_write(CONTROL, 1)),
            b({12: writes[12]} if cancel else {}, retire | ack() | grants(cores=(2,)) |
              {("dma_rsp_o", 0, "wdone"): 1}, commits={2: (1, 30 if cancel else 6)}),
            *sweep, *probe_rows((0, rows - 1), lambda bank, row: 0)]

    no_pulses = grants() | {("core_rsp_o", i, "rvalid"): 0 for i in (0, 2)}
    no_pulses |= {("dma_rsp_o", i, key): 0 for i in range(2) for key in ("rvalid", "wdone")}
    transient = {0: rd(0, 35, wide=1), 2: rd(2, 36), 12: rd(4, 37), 13: wr(7, 38, dma_data)}
    for pulse in (1, rows // 2, rows):
        beats = [b(reset=True), start]
        for age in range(1, rows + 1):
            beats.append(b(transient if age == pulse else {},
                           (idle | ack() if age == 1 else clear(age - 2) | quiet) | no_pulses))
        beats.extend([
            b({3: rd(1, 39), 14: rd(5, 40)}, no_pulses | clear(rows - 1) | grants(dmas=(2,))),
            b(out=no_pulses | grants(cores=(3,)) | accesses((1, 39), (5, 40))),
            b(out=no_pulses | idle | read_return(3, 4, 1) | read_return(14, None, 5)),
        ])
        yield "DMARB_ZERO_3_TRANSIENT_REQUESTS", beats

    sources = {0: rd(0, 35), 2: wr(2, 36, wide_data, wide=1, mask=0x12),
               12: rd(4, 37), 13: wr(7, 38, dma_data)}
    retired = accesses((0, 35), (2, 36, 2, low), (3, 36, 1, high), (4, 37), (7, 38, 15, dma_data))
    old_reads = read_return(0, 4, 0) | read_return(12, None, 4)
    completed = grants(cores=(0, 2)) | {("dma_rsp_o", 1, "wdone"): 1}
    yield "DMARB_ZERO_3_CONTINUOUS_REQUESTS", [b(reset=True),
        b(sources, grants(dmas=(0, 1)), cfg=cfg_write(CONTROL, 1)),
        b(sources, retired | ack() | no_pulses | completed),
        b(sources, clear(0) | no_pulses | old_reads),
        *[b(sources, clear(row) | no_pulses) for row in range(1, rows - 1)],
        b(sources, clear(rows - 1) | no_pulses | grants(dmas=(0, 1))),
        b(sources, retired | completed | grants(cores=(0, 2), dmas=(0, 1))),
        b(sources, retired | completed | grants(cores=(0, 2), dmas=(0, 1)) | old_reads),
        b(out=retired | completed | old_reads), b(out=idle | old_reads)]

    address = cfg_addr(7, rows - 1, 3)
    for write in (False, True):
        name = "DMARB_ZERO_3_CFG_WRITE_WAIT" if write else "DMARB_ZERO_3_CFG_READ_WAIT"
        cmd = cfg_write(address, dma_data) if write else cfg_read(address)
        action = accesses((7, rows - 1, 8, dma_data << 96)) if write else accesses((7, rows - 1))
        for accepted in (2, rows // 2, rows, rows + 1, rows + 2):
            launch = max(rows + 1, accepted)
            beats = [b(reset=True), start, drain]
            for age in range(2, launch + 4):
                out = clear(age - 2) if age <= rows + 1 else idle
                if age == launch + 1:
                    out = action
                response = ack() if age == launch + 3 else quiet
                beats.append(b(out=out | response, cfg=cmd if age == accepted else None))
            if write:
                for lane in (3, 0, 1, 2):
                    beats.extend([b(out=idle | quiet, cfg=cfg_read(address - 12 + lane * 4)),
                        b(out=accesses((7, rows - 1)) | quiet),
                        b(out=idle | quiet), b(out=idle | ack(dma_data if lane == 3 else 0))])
            yield name, beats

    for rewrite in (2, rows // 2):
        resume = {12: rd(0)}
        yield "DMARB_ZERO_4_REWRITE_DURING", [b(reset=True),
            b(resume, grants(dmas=(0,)) | quiet, cfg=cfg_write(CONTROL, 1)),
            b(resume, accesses((0, 5)) | ack() | grants()),
            *[b(resume, clear(age - 2) | grants(dmas=(0,) if age == rows + 1 else ()) |
                ack(valid=int(age == rewrite + 1)),
                cfg=cfg_write(CONTROL, 1) if age == rewrite else None)
              for age in range(2, rows + 2)],
            b(resume, accesses((0, 5)) | quiet | grants(dmas=(0,)), cfg=cfg_read(CONTROL, 0)),
            b(out=accesses((0, 5)) | ack() | read_return(12, None, 0))]
    resume = {12: rd(0)}
    yield "DMARB_ZERO_4_REWRITE_AFTER", [b(reset=True), start, drain,
        *sweep[:-2], b(resume, clear(rows - 2) | grants()),
        b(resume, clear(rows - 1) | grants(dmas=(0,))),
        b(resume, accesses((0, 5)) | grants(dmas=(0,)) | quiet, cfg=cfg_write(CONTROL, 1)),
        b(resume, accesses((0, 5)) | grants() | ack()),
        *[b(resume, clear(row) | grants(dmas=(0,) if row == rows - 1 else ()) | quiet)
          for row in range(rows)],
        b(out=accesses((0, 5))), b(out=read_return(12, None, 0))]

    sync = {12: wr(0, 5, dma_data), 13: wr(1, 6, high)}
    ops = accesses((0, 5, 15, dma_data), (1, 6, 15, high))
    yield "DMARB_ONE_1_SINGLE_OWNER_STOP", [b(reset=True),
        b(sync, grants(dmas=(0, 1)) | quiet, cfg=cfg_write(CONTROL, 1)),
        b(sync, ops | grants() | ack()),
        *[b(sync, clear(row) | grants(dmas=(0, 1) if row == rows - 1 else ()))
          for row in range(rows)],
        b(sync, ops | grants(dmas=(0, 1))), b(out=ops),
        b(out=idle)]
    stopped = {12: rd(0, 40)}
    middle = rows // 2
    yield "DMARB_RST_2_PARTIAL_ZERO", [b(reset=True), *write_rows(range(rows)),
        b(stopped, grants(dmas=(0,)) | quiet, cfg=cfg_write(CONTROL, 1)),
        b(stopped, grants() | accesses((0, 40)) | ack()),
        *[b(stopped, grants() | clear(row) | quiet,
            cfg=cfg_read(cfg_addr(7, middle, 3)) if row == middle - 2 else None)
          for row in range(middle)],
        *[b(stopped, grants() | idle | quiet, reset=True, cfg_pins=(0, 0, CONTROL, 0))
          for _ in range(2)],
        b(stopped, idle | grants(dmas=(0,)) | quiet, cfg=cfg_read(CONTROL, 0)),
        b(out=accesses((0, 40)) | ack()),
        *probe_rows(range(rows), lambda bank, row: signature(bank, row) if row >= middle else 0)]
    yield "DMARB_RST_2_AFTER_LAST_WRITE", [b(reset=True), *write_rows([rows - 1]),
        start, drain, *sweep[:-1],
        b({12: wr(7, rows - 1, dma_data)}, clear(rows - 1) | grants(dmas=(0,))),
        b(out=idle | grants() | {("dma_rsp_o", 0, "wdone"): 1}, reset=True),
        *probe_rows([rows - 1], lambda bank, row: 0)]


def signature(bank, row):
    return sum((1 + ((row * 8 + bank) * 4 + lane)) << (32 * lane) for lane in range(4))


def status_cases(rows):
    b = Beat
    idle = accesses()
    quiet = ack(valid=0)
    start = b(out=quiet | idle, cfg=cfg_write(CONTROL, 1))
    drain = b(out=ack() | idle)
    sweep = [b(out=clear(row) | quiet) for row in range(rows)]
    yield "CFG_RDATA_1_CONTROL_TRANSITION", [b(reset=True), start, drain, *sweep[:-1],
        b(out=clear(rows - 1) | quiet, cfg=cfg_read(CONTROL, 0)),
        b(out=idle | ack(1)),
        b(out=idle | quiet, cfg=cfg_read(CONTROL, 0)),
        b(out=idle | ack(0)), b(out=idle | quiet)]
    yield "CFG_RDATA_1_HELD_PENDING", [b(reset=True), start, drain,
        b(out=clear(0) | quiet, cfg=cfg_read(CONTROL, 0)),
        b(out=clear(1) | ack(1)),
        b(out=clear(2) | quiet, cfg=cfg_read(cfg_addr(7, rows - 1, 3))),
        *sweep[3:], b(out=accesses((7, rows - 1)) | quiet),
        b(out=idle | quiet), b(out=idle | ack())]
    middle = rows // 2
    yield "CFG_RDATA_1_IDENTICAL_READ_PULSES", [b(reset=True), start, drain, *sweep[:middle - 2],
        *[b(out=clear(middle - 2 + i) | ack(int(i % 2), int(i % 2)),
            cfg=cfg_read(CONTROL, 0xDEADBEEF) if i in (0, 2) else None)
          for i in range(5)], b(reset=True, out=quiet | idle)]
    word = 0xA55A8001
    data = (0x12345678 << 96) | (word << 64) | 0xBDF955C0812734AB
    cfg = cfg_read(cfg_addr(5, 5, 2))
    yield "CFG_RDATA_1_NONZERO", [b(reset=True),
        b({12: wr(5, 5, data)}, grants(dmas=(0,)) | quiet),
        b(out=accesses((5, 5, 15, data)) | quiet, cfg=cfg),
        b(out=accesses((5, 5)) | quiet), b(out=idle | quiet),
        b(out=idle | ack(word)), b(out=idle | quiet)]
    read_even = {i: rd(i * 2, 13, wide=1) for i in range(4)}
    all_reads = accesses(*((bank, 13) for bank in range(8)))
    yield "CFG_RDATA_1_IDLE", [b(reset=True),
        b(out=quiet, cfg=cfg_read(cfg_addr(5, 5, 2))),
        b(out=accesses((5, 5)) | quiet),
        b(out=quiet),
        b(read_even, ack(config_return(5, 2))),
        *[b(read_even, all_reads | quiet, cfg_pins=(0, i & 1, addr, 0xAA + i))
          for i, addr in enumerate((CONTROL, 0xFFFC, 0, CONTROL))],
        b(out=all_reads | quiet), b(out=idle | quiet)]


def additional_cases(limit):
    b = Beat
    idle = accesses()
    quiet = ack(valid=0)
    yield "DMARB_PICK_2_WIDE", [b(reset=True),
        b({0: rd(4, wide=1), 12: rd(4, 6), 13: rd(5, 7)}, grants()),
        b({12: rd(4, 6), 13: rd(5, 7)}, grants(cores=(0,), dmas=(0, 1)) |
          accesses((4, 5), (5, 5))),
        b(out=accesses((4, 6), (5, 7)) | read_return(0, 4, 4, 5))]
    yield "DMARB_PICK_2_NARROW", [b(reset=True),
        b({0: rd(1), 12: rd(1, 6)}, grants()),
        b(out=grants(cores=(0,)) | accesses((1, 5))),
        b(out=read_return(0, 4, 1))]
    yield "DMARB_PICK_3_FILL", [b(reset=True),
        b({13: rd(0, 9)}, grants(dmas=(1,))),
        b({15: rd(0, 10), 1: rd(1, 11), 12: rd(1, 12), 0: rd(0, 13, wide=1)},
          grants(dmas=(3,)) | accesses((0, 9))),
        b(out=grants(cores=(1,)) | accesses((0, 10), (1, 11))),
        b(out=read_return(1, 5, 1))]
    yield "DMARB_PICK_3_NO_FILL", [b(reset=True),
        b({0: rd(0, 6), 1: rd(0, 7), 2: rd(0, 8, wide=1), 12: rd(3, 9)},
          grants(dmas=(0,)), inactive_bank=1),
        b(out=grants(cores=(0,)) | accesses((0, 6), (3, 9))),
        b(out=read_return(0, 4, 0) | read_return(12, None, 3))]
    yield "DMARB_PTR_1_NO_COMMIT", [b(reset=True), b({3: rd(0, 8)}),
        b({0: rd(0, 9), 4: rd(0, 10)},
          grants(cores=(3,)) | idle, commits={3: (0, 4)}),
        b(out=grants(cores=(0,)) | accesses((0, 9))),
        b(out=read_return(0, 4, 0))]
    value = 0x78112233
    high_pair = {12: wr(6, 6, value), 13: wr(7, 7, value + 1)}
    yield "DMARB_ONE_1_RESET_HIGHEST_PAIR", [b(reset=True),
        b(high_pair | {0: wr(6, 5, value ^ 0xFF, wide=1, mask=255)}, grants()),
        b(high_pair, grants(cores=(0,)) | idle, reset=True, commits={0: (1, 4)}),
        b(high_pair, grants(dmas=(0, 1)) | idle),
        b(out=accesses((6, 6, 15, value), (7, 7, 15, value + 1))),
        b({12: rd(6, 6), 13: rd(7, 7)}, grants(dmas=(0, 1))),
        b(out=accesses((6, 6), (7, 7))),
        b(out=read_return(12, None, 6) | read_return(13, None, 7))]
    busy_cores = {i: rd(2 + 2 * (i // 4), i, wide=int(i % 2 == 0)) for i in range(12)}
    busy_dma = {12: rd(0, 12), 13: rd(0, 13), 14: rd(1, 14), 15: rd(1, 15)}
    prior_core_slot = (limit - 1) % 4
    prior = tuple(4 * pair + prior_core_slot for pair in range(3))
    forced_core_slot = limit % 4
    force_cores = (max(1, forced_core_slot), 4 + forced_core_slot, 8 + forced_core_slot)
    forced_access = [(0, 25, 4, value << 64), (1, 14)]
    for owner in force_cores:
        first_half = 2 + 2 * (owner // 4)
        forced_access.append((first_half, owner))
        if owner % 2 == 0:
            forced_access.append((first_half + 1, owner))
    yield "DMARB_ONE_1_FORCE_SLOT", [b(reset=True),
        *[b(busy_cores | busy_dma, quiet,
            cfg=cfg_write(cfg_addr(0, 25, 2), value) if age == 0 else None)
          for age in range(limit)],
        b((busy_cores | busy_dma) | {0: rd(0, 24, wide=1)},
          grants(cores=prior, dmas=(2,)) | quiet),
        b(out=grants(cores=force_cores) | accesses(*forced_access)),
        b(out=quiet), b(out=ack())]
    all_quiet = (idle | quiet | grants() | {"conf_o": 0} |
                 {("core_rsp_o", i, "rvalid"): 0 for i in range(12)} |
                 {("dma_rsp_o", i, key): 0 for i in range(4) for key in ("rvalid", "wdone")})
    yield "DMARB_RST_1_IDLE_MULTI_CYCLE", [b(reset=True),
        b(out=all_quiet), b(out=all_quiet),
        *[b({1: rd(2 * i, i, wide=1), 12: rd(i, 42 + i)},
            all_quiet, reset=True, cfg_pins=(1, 1, CONTROL, 1)) for i in range(3)],
        b(out=all_quiet), b(out=all_quiet), b(out=all_quiet)]
    for owner in range(16):
        target = {owner: rd(6 if owner < 12 else 7, 43, wide=int(owner < 12), seq=8)}
        banks = (6, 7) if owner < 12 else (7,)
        yield "DMARB_RD_1_BANK_SELECT_NOW", [b(reset=True), b(target),
            b(out=accesses(*((bank, 43) for bank in banks))),
            b(out=read_return(owner, (8 << 2) | (owner % 3), *banks))]
        yield "DMARB_RD_1_BANK_SELECT_NOW", [b(reset=True), b(target),
            b(out=accesses(*((bank, 43) for bank in banks))),
            b(out=read_return(owner, (8 << 2) | (owner % 3), *banks)),
            b(out=idle)]
    high_row = 511
    right_data = 0xC18F3592
    yield "DMARB_CFG_2_LAST", [b(reset=True),
        b(out=quiet, cfg=cfg_write(0xFFFC, right_data)),
        b(out=accesses((7, high_row, 8, right_data << 96)) | quiet),
        b(out=idle | quiet), b(out=idle | ack()),
        b({12: rd(7, high_row), 13: rd(6, high_row - 1)}, quiet),
        b({12: rd(7, high_row - 1)}, accesses((7, high_row), (6, high_row - 1))),
        b(out=accesses((7, high_row - 1)) | read_return(12, None, 7)),
        b(out=read_return(12, None, 7))]
    for lane in range(4):
        left = 0x1122334455667788 << 64 | 0xABCD0123456789FF
        yield "DMARB_CFG_3_WRITE", [b(reset=True),
            b({12: wr(2, 5, left, mask=5)}, grants(dmas=(0,)) | quiet,
              cfg=cfg_write(cfg_addr(3, 5, lane), value + lane)),
            b(out=accesses((2, 5, 5, left), (3, 5, 1 << lane, (value + lane) << (32 * lane))) | quiet),
            b(out=idle | quiet), b(out=idle | ack()),
            b({12: rd(2), 13: rd(3)}, grants(dmas=(0, 1))),
            b(out=accesses((2, 5), (3, 5))),
            b(out=read_return(12, None, 2) | read_return(13, None, 3))]
