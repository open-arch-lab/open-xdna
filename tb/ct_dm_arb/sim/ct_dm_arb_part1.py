"""Directed stimulus and port-derived coverage for plan part 1."""

import random
from functools import lru_cache

from ct_dm_arb_coverage import Sampler
from ct_dm_arb_env import CONTROL
from ct_dm_arb_part1_cases import (
    additional_cases,
    arbitration_cases,
    config_cases,
    conflict_cases,
    drive_waveforms,
    matches,
    rd,
    order_cases,
    read_cases,
    reset_cases,
    status_cases,
    signature,
    zero_cases,
)
from ct_dm_arb_stimulus import (
    Driver,
    Request,
    address,
    cfg_read,
    cfg_write,
    directed as baseline_traces,
)
from ct_dm_arb_part1_subcycle import (
    config_address_monitor,
    live_config_ack,
    live_dma_priority,
    live_reset_ce,
    sample_subcycles,
)
from ports import Ports
import testplan


def last_busy_write_probe(d):
    """Busy write on row 511 followed by an observable post-clear DMA write."""
    rows = d.ports.params["DM_ROWS"]
    zero = cfg_write(CONTROL, 1)
    value = 0x91E2A73C
    write = Request(address(0, 37), we=1, mask=15, data=value)
    read = Request(address(0, 37))
    yield from d.cycle(reset=True)
    yield from d.cycle(cfg=zero, expect={"cfg_ack_o": 0, "sram_ce_o": 0})
    yield from d.cycle(expect={"cfg_ack_o": 1, "cfg_rdata_o": 0, "sram_ce_o": 0})
    for row in range(rows):
        expected = {"cfg_ack_o": 0, "cfg_rdata_o": 0, "sram_ce_o": 255, "sram_we_o": 255}
        for bank in range(8):
            expected[("sram_addr_o", bank)] = row
            expected[("sram_wmask_o", bank)] = 15
            expected[("sram_wdata_o", bank)] = 0
        if row == rows - 1:
            expected[("dma_rsp_o", 0, "gnt")] = 1
            yield from d.cycle({12: write}, cfg=zero, expect=expected)
        else:
            yield from d.cycle(expect=expected)
    for beat in range(5):
        expected = {("dma_rsp_o", 0, "gnt"): 1,
                    ("dma_rsp_o", 0, "wdone"): 1,
                    "sram_ce_o": 1, ("sram_we_o", 0): 1,
                    ("sram_addr_o", 0): 37, ("sram_wmask_o", 0): 15,
                    ("sram_wdata_o", 0): value}
        if beat == 0:
            expected |= {"cfg_ack_o": 1, "cfg_rdata_o": 0}
        yield from d.cycle({12: write}, expect=expected)
    yield from d.cycle({13: read}, expect={("dma_rsp_o", 0, "wdone"): 1,
                                           ("dma_rsp_o", 1, "gnt"): 1,
                                           "sram_ce_o": 1, ("sram_we_o", 0): 1,
                                           ("sram_wdata_o", 0): value})
    yield from d.cycle(expect={"sram_ce_o": 1, ("sram_we_o", 0): 0,
                               ("sram_addr_o", 0): 37})
    yield from d.cycle(expect={("dma_rsp_o", 1, "rvalid"): 1,
                               ("dma_rsp_o", 1, "rdata"): value,
                               "sram_ce_o": 0})


def dma_gnt_modes(d):
    for channel in range(4):
        owner = 12 + channel
        yield from d.cycle(reset=True)
        yield from d.cycle({owner: Request(address(0, 5))},
                           expect={("dma_rsp_o", channel, "gnt"): 1})
        yield from d.cycle({owner: Request(address(3, 6), we=1, mask=15, data=0xA0000000 + channel)},
                           expect={("dma_rsp_o", channel, "gnt"): 1,
                                   "sram_ce_o": 1, ("sram_we_o", 0): 0})
        yield from d.cycle({owner: Request(address(7, 7))},
                           expect={("dma_rsp_o", channel, "gnt"): 1,
                                   ("dma_rsp_o", channel, "wdone"): 1,
                                   "sram_ce_o": 8, ("sram_we_o", 3): 1,
                                   ("sram_addr_o", 3): 6})
        yield from d.cycle(expect={("dma_rsp_o", channel, "gnt"): 0,
                                   "sram_ce_o": 128, ("sram_we_o", 7): 0,
                                   ("sram_addr_o", 7): 7})
        yield from d.cycle(expect={("dma_rsp_o", channel, "rvalid"): 1,
                                   "sram_ce_o": 0})

    for channel in range(4):
        owner = 12 + channel
        request = Request(address(0, 8))
        yield from d.cycle(reset=True)

        def same_payload(values):
            values["dma_req_i"][channel].update(addr=request.addr, we=0, wmask=13,
                                                wdata=0xAA570001)

        for beat in range(4):
            active = beat % 2 == 0
            expected = {("dma_rsp_o", channel, "gnt"): int(active),
                        "sram_ce_o": int(not active)}
            if not active:
                expected |= {("sram_addr_o", 0): 8, ("sram_we_o", 0): 0}
            if beat == 2:
                expected |= {("dma_rsp_o", channel, "rvalid"): 1,
                             ("dma_rsp_o", channel, "rdata"): d.sram.rows[0][8]}
            yield from d.cycle({owner: request} if active else {}, alter=same_payload,
                               expect=expected)
        yield from d.cycle(expect={("dma_rsp_o", channel, "rvalid"): 1,
                                   ("dma_rsp_o", channel, "rdata"): d.sram.rows[0][8]})


def dma_channel_walk(d):
    yield from d.cycle(reset=True)
    sequence = ((3, 0), (0, 2), (2, 4), (1, 6))
    for beat, (channel, bank) in enumerate(sequence):
        expected = {("dma_rsp_o", channel, "gnt"): 1}
        if beat == 2:
            expected[("dma_rsp_o", 3, "rvalid")] = 1
            expected[("dma_rsp_o", 3, "rdata")] = d.sram.rows[0][23]
        elif beat == 3:
            expected[("dma_rsp_o", 0, "rvalid")] = 1
            expected[("dma_rsp_o", 0, "rdata")] = d.sram.rows[2][20]
        yield from d.cycle({12 + channel: Request(address(bank, channel + 20))},
                           expect=expected)
    yield from d.cycle(expect={("dma_rsp_o", 2, "rvalid"): 1,
                               ("dma_rsp_o", 2, "rdata"): d.sram.rows[4][22]})
    yield from d.cycle(expect={("dma_rsp_o", 1, "rvalid"): 1,
                               ("dma_rsp_o", 1, "rdata"): d.sram.rows[6][21]})


def dma_reset_gate(d):
    def reset_request(values):
        values["dma_req_i"][2].update(req=1, we=0, addr=address(3, 14), wmask=0xF,
                                        wdata=0x123456789ABCDEF)

    yield from d.cycle(reset=True, alter=reset_request,
                       expect={("dma_rsp_o", 2, "gnt"): 0, "sram_ce_o": 0})
    yield from d.cycle(reset=True, alter=reset_request,
                       expect={("dma_rsp_o", 2, "gnt"): 0, "sram_ce_o": 0})
    yield from d.cycle({14: Request(address(3, 14))},
                       expect={("dma_rsp_o", 2, "gnt"): 1, "sram_ce_o": 0})
    yield from d.cycle(expect={("dma_rsp_o", 2, "gnt"): 0, "sram_ce_o": 8,
                               ("sram_addr_o", 3): 14})


def dma_idle_fields(d):
    yield from d.cycle(reset=True)
    for value in (0x1, 0x8, 0xF):
        def inactive(values, payload=value):
            for i, req in enumerate(values["dma_req_i"]):
                req.update(req=0, we=int(payload != 1),
                           addr=4095 if payload == 15 else address(i, payload),
                           wmask=payload, wdata=(1 << 128) - 1 if payload == 15 else payload)
            values.update(cfg_req_i=0, cfg_we_i=int(payload == 15), cfg_addr_i=payload * 4)
        expected = {"sram_ce_o": 0}
        for channel in range(4):
            expected[("dma_rsp_o", channel, "gnt")] = 0
            expected[("dma_rsp_o", channel, "wdone")] = 0
            expected[("dma_rsp_o", channel, "rvalid")] = 0
        yield from d.cycle(alter=inactive,
                           expect=expected)
    yield from d.cycle(expect={"sram_ce_o": 0})


def picker_edges(d):
    yield from d.cycle(reset=True)
    idle_expected = {"sram_ce_o": 0}
    idle_expected.update({("core_rsp_o", i, "gnt"): 0 for i in range(12)})
    idle_expected.update({("dma_rsp_o", i, "gnt"): 0 for i in range(4)})

    def noisy_idle(values):
        for i, req in enumerate(values["core_req_i"]):
            req.update(req=0, we=i & 1, wide=1, addr=address(i % 8, i) | 1,
                       wmask=0xFF, wdata=(1 << 256) - 1, tag=i)
        for i, req in enumerate(values["dma_req_i"]):
            req.update(req=0, we=i & 1, addr=address(i + 4, i), wmask=0xF,
                       wdata=(1 << 128) - 1)

    yield from d.cycle(alter=noisy_idle, expect=idle_expected)
    yield from d.cycle(alter=noisy_idle, expect=idle_expected)
    yield from d.cycle({14: Request(address(7, 31))},
                       expect={("dma_rsp_o", 2, "gnt"): 1, "sram_ce_o": 0})
    yield from d.cycle(expect={"sram_ce_o": 128, ("sram_addr_o", 7): 31})

    yield from d.cycle(reset=True)
    yield from d.cycle({8: Request(address(6, 8), seq=2)})
    yield from d.cycle(expect={("core_rsp_o", 8, "gnt"): 1,
                               ("core_rsp_o", 8, "gtag"): 10,
                               "sram_ce_o": 64, ("sram_addr_o", 6): 8})

    def reset_contenders(values):
        values["core_req_i"][0].update(req=1, addr=address(6, 10), tag=12)
        values["core_req_i"][11].update(req=1, addr=address(6, 11), tag=15)
        values["dma_req_i"][0].update(req=1, addr=address(7, 12))

    reset_gated = {"sram_ce_o": 0, ("dma_rsp_o", 0, "gnt"): 0}
    yield from d.cycle(reset=True, alter=reset_contenders, expect=reset_gated)
    yield from d.cycle({0: Request(address(6, 10), seq=3),
                        11: Request(address(6, 11), seq=3),
                        12: Request(address(7, 12))},
                       expect={("dma_rsp_o", 0, "gnt"): 1, "sram_ce_o": 0})
    yield from d.cycle({0: Request(address(6, 10), seq=3),
                        11: Request(address(6, 11), seq=3),
                        12: Request(address(7, 12))},
                       commits={0: (1, 12), 11: (0, 15)},
                       expect={("core_rsp_o", 0, "gnt"): 1,
                               ("core_rsp_o", 0, "gtag"): 12,
                               "sram_ce_o": 192,
                               ("sram_addr_o", 6): 10, ("sram_addr_o", 7): 12})

    yield from d.cycle(reset=True)
    yield from d.cycle({0: Request(address(0, 40), wide=1, seq=1),
                        12: Request(address(1, 41))})
    def changed_loser(values):
        values["dma_req_i"][0]["addr"] = address(1, 43)

    yield from d.cycle({13: Request(address(1, 42), seq=2)}, alter=changed_loser,
                       expect={("core_rsp_o", 0, "gnt"): 1,
                               ("core_rsp_o", 0, "gtag"): 4,
                               "sram_ce_o": 3,
                               ("dma_rsp_o", 1, "gnt"): 1})
    yield from d.cycle(expect={"sram_ce_o": 2, ("sram_addr_o", 1): 42})

    yield from d.cycle(reset=True)
    yield from d.cycle({0: Request(address(0, 50), seq=1),
                        1: Request(address(0, 51), wide=1, seq=2)},
                       expect={"sram_ce_o": 0})
    yield from d.cycle(commits={0: (1, 4)}, expect={("core_rsp_o", 0, "gnt"): 1,
                                                    ("core_rsp_o", 1, "gnt"): 0,
                                                    "sram_ce_o": 1})
    yield from d.cycle({12: Request(address(0, 52))},
                       expect={("core_rsp_o", 0, "gnt"): 0,
                               ("core_rsp_o", 1, "gnt"): 0,
                               ("dma_rsp_o", 0, "gnt"): 1})
    yield from d.cycle(expect={"sram_ce_o": 1, ("sram_addr_o", 0): 52})


def pointer_edges(d):
    yield from d.cycle(reset=True)
    yield from d.cycle({3: Request(address(0, 4), seq=1)})
    yield from d.cycle({0: Request(address(0, 5), seq=2),
                        4: Request(address(0, 6), seq=2),
                        8: Request(address(0, 7), seq=2)},
                       expect={("core_rsp_o", 3, "gnt"): 1,
                               ("core_rsp_o", 3, "gtag"): 4,
                               "sram_ce_o": 1, ("sram_addr_o", 0): 4})
    yield from d.cycle(expect={("core_rsp_o", 4, "gnt"): 1,
                               ("core_rsp_o", 4, "gtag"): 9,
                               "sram_ce_o": 1, ("sram_addr_o", 0): 6})

    yield from d.cycle(reset=True)
    yield from d.cycle({3: Request(address(0, 7), wide=1, seq=5)})
    yield from d.cycle({0: Request(address(1, 8), seq=2),
                        4: Request(address(1, 9), seq=2)},
                       commits={3: (1, 0x34)},
                       expect={("core_rsp_o", 3, "gnt"): 1,
                               ("core_rsp_o", 3, "gtag"): 0x14, "sram_ce_o": 0})
    yield from d.cycle(expect={("core_rsp_o", 0, "gnt"): 1,
                               ("core_rsp_o", 0, "gtag"): 8,
                               "sram_ce_o": 2, ("sram_addr_o", 1): 8})


def config_free_half(d):
    for cfg_bank, core_bank in ((1, 0), (0, 1)):
        yield from d.cycle(reset=True)
        cfg_addr = address(cfg_bank, 5) << 4
        cfg_word = d.sram.rows[cfg_bank][5] & 0xFFFFFFFF
        yield from d.cycle({0: Request(address(core_bank, 6), seq=1),
                            9: Request(address(6, 7), seq=2)},
                           cfg=cfg_read(cfg_addr),
                           expect={"sram_ce_o": 0})
        yield from d.cycle(expect={("core_rsp_o", 0, "gnt"): 1,
                                   ("core_rsp_o", 9, "gnt"): 1,
                                   "sram_ce_o": (1 << core_bank) | (1 << cfg_bank) | 64,
                                   ("sram_addr_o", core_bank): 6,
                                   ("sram_addr_o", cfg_bank): 5,
                                   ("sram_addr_o", 6): 7})
        yield from d.cycle(expect={"sram_ce_o": 0})
        yield from d.cycle(expect={"cfg_ack_o": 1, "cfg_rdata_o": cfg_word})


def dma_parallel_and_withdraw(d):
    yield from d.cycle(reset=True)
    first = {12: Request(address(0, 10)), 13: Request(address(0, 11)),
             14: Request(address(1, 12)), 15: Request(address(7, 13))}
    yield from d.cycle(first, expect={("dma_rsp_o", 0, "gnt"): 1,
                                      ("dma_rsp_o", 1, "gnt"): 0,
                                      ("dma_rsp_o", 2, "gnt"): 1,
                                      ("dma_rsp_o", 3, "gnt"): 1})
    yield from d.cycle(first, expect={("dma_rsp_o", 0, "gnt"): 0,
                                      ("dma_rsp_o", 1, "gnt"): 1,
                                      ("dma_rsp_o", 2, "gnt"): 1,
                                      ("dma_rsp_o", 3, "gnt"): 1})
    yield from d.cycle(expect={"sram_ce_o": 131})

    yield from d.cycle(reset=True)
    yield from d.cycle({0: Request(address(0, 20), seq=1),
                        13: Request(address(0, 21))},
                       expect={("dma_rsp_o", 1, "gnt"): 0})
    yield from d.cycle(expect={("core_rsp_o", 0, "gnt"): 1,
                               ("core_rsp_o", 0, "gtag"): 4,
                               "sram_ce_o": 1})
    yield from d.cycle({13: Request(address(6, 22))},
                       expect={("dma_rsp_o", 1, "gnt"): 1,
                               "sram_ce_o": 0})
    yield from d.cycle(expect={"sram_ce_o": 64, ("sram_addr_o", 6): 22})


def dma_zero_resume(d):
    rows = d.ports.params["DM_ROWS"]
    yield from d.cycle(reset=True)
    yield from d.cycle({12: Request(address(0, 9))}, cfg=cfg_write(CONTROL, 1),
                       expect={("dma_rsp_o", 0, "gnt"): 1,
                               "cfg_ack_o": 0, "sram_ce_o": 0})
    for age in range(1, rows + 3):
        request = {12: Request(address(0, 9))}
        if age == rows:
            request[13] = Request(address(1, 14))
        if age == rows + 1:
            expected = {"sram_ce_o": 255, "sram_we_o": 255,
                        ("dma_rsp_o", 0, "gnt"): 1,
                        ("dma_rsp_o", 1, "gnt"): 0}
            for bank in range(8):
                expected[("sram_addr_o", bank)] = rows - 1
                expected[("sram_wmask_o", bank)] = 15
                expected[("sram_wdata_o", bank)] = 0
        elif age <= rows:
            expected = {("dma_rsp_o", 0, "gnt"): 0,
                        ("dma_rsp_o", 1, "gnt"): 0}
            if age == 1:
                expected.update({"cfg_ack_o": 1, "cfg_rdata_o": 0,
                                 "sram_ce_o": 1, ("sram_addr_o", 0): 9,
                                 ("sram_we_o", 0): 0})
            else:
                expected["sram_ce_o"] = 255
                expected["sram_we_o"] = 255
                for bank in range(8):
                    expected[("sram_addr_o", bank)] = age - 2
                    expected[("sram_wmask_o", bank)] = 15
                    expected[("sram_wdata_o", bank)] = 0
                expected["cfg_ack_o"] = 0
        else:
            expected = {("dma_rsp_o", 0, "gnt"): 1, "sram_ce_o": 1,
                        ("sram_addr_o", 0): 9, ("sram_we_o", 0): 0}
        yield from d.cycle(request, expect=expected)


def config_filled_and_zero_resume(d):
    yield from d.cycle(reset=True)
    cfg_addr = address(1, 7) << 4
    cfg_word = d.sram.rows[1][7] & 0xFFFFFFFF
    yield from d.cycle({0: Request(address(0, 5), seq=1),
                        12: Request(address(1, 6))},
                       cfg=cfg_read(cfg_addr),
                       expect={("dma_rsp_o", 0, "gnt"): 1})
    yield from d.cycle({0: Request(address(0, 8), seq=2)},
                       expect={("core_rsp_o", 0, "gnt"): 1,
                               "sram_ce_o": 3,
                               ("sram_addr_o", 0): 5, ("sram_addr_o", 1): 6})
    yield from d.cycle(expect={("core_rsp_o", 0, "gnt"): 1,
                               "sram_ce_o": 3,
                               ("sram_addr_o", 0): 8, ("sram_addr_o", 1): 7})
    yield from d.cycle(expect={"sram_ce_o": 0})
    yield from d.cycle(expect={"cfg_ack_o": 1, "cfg_rdata_o": cfg_word})

    rows = d.ports.params["DM_ROWS"]
    yield from d.cycle(reset=True)
    yield from d.cycle(cfg=cfg_write(CONTROL, 1),
                       expect={"cfg_ack_o": 0, "sram_ce_o": 0})
    for age in range(1, rows + 5):
        if age == rows:
            yield from d.cycle(cfg=cfg_read(address(3, 5) << 4),
                               requests={12: Request(address(3, 5))},
                               expect={"cfg_ack_o": 0, "sram_ce_o": 255,
                                       ("dma_rsp_o", 0, "gnt"): 0})
        elif age == rows + 1:
            yield from d.cycle({0: Request(address(2, 30), seq=3),
                                13: Request(address(6, 31))},
                               expect={"cfg_ack_o": 0, "sram_ce_o": 255,
                                       ("dma_rsp_o", 1, "gnt"): 1})
        elif age == rows + 2:
            expected = {"cfg_ack_o": 0, "sram_ce_o": 76,
                        ("core_rsp_o", 0, "gnt"): 1,
                        ("core_rsp_o", 0, "gtag"): 12,
                        ("dma_rsp_o", 1, "wdone"): 0,
                        ("sram_addr_o", 2): 30, ("sram_addr_o", 3): 5,
                        ("sram_addr_o", 6): 31}
            yield from d.cycle(expect=expected)
        elif age == rows + 3:
            yield from d.cycle(expect={"cfg_ack_o": 0, "sram_ce_o": 0})
        elif age == rows + 4:
            yield from d.cycle(expect={"cfg_ack_o": 1, "cfg_rdata_o": 0,
                                       "sram_ce_o": 0})
        elif age >= 2:
            expected = {"cfg_ack_o": 0, "sram_ce_o": 255, "sram_we_o": 255}
            for bank in range(8):
                expected[("sram_addr_o", bank)] = age - 2
                expected[("sram_wmask_o", bank)] = 15
                expected[("sram_wdata_o", bank)] = 0
            yield from d.cycle(expect=expected)
        else:
            yield from d.cycle(expect={"cfg_ack_o": 1, "cfg_rdata_o": 0,
                                       "sram_ce_o": 0})


def pointer_history(d):
    yield from d.cycle(reset=True)
    yield from d.cycle({12: Request(address(2, 14))},
                       expect={("dma_rsp_o", 0, "gnt"): 1})
    yield from d.cycle(expect={"sram_ce_o": 4, ("sram_addr_o", 2): 14})
    yield from d.cycle({15: Request(address(0, 20))},
                       expect={("dma_rsp_o", 3, "gnt"): 1, "sram_ce_o": 0})
    yield from d.cycle({13: Request(address(0, 21))},
                       expect={("dma_rsp_o", 1, "gnt"): 1,
                               "sram_ce_o": 1, ("sram_addr_o", 0): 20})
    yield from d.cycle(expect={"sram_ce_o": 1, ("sram_addr_o", 0): 21})
    yield from d.cycle({0: Request(address(2, 22), seq=1),
                        13: Request(address(2, 23))},
                       expect={("dma_rsp_o", 1, "gnt"): 1})
    yield from d.cycle(expect={"sram_ce_o": 4, ("sram_addr_o", 2): 23})

    yield from d.cycle(reset=True)
    yield from d.cycle({7: Request(address(4, 30), seq=1)})

    def matching_commit(values):
        values["core_req_i"][7].update(commit=1, ctag=5)

    yield from d.cycle(reset=True,
                       alter=matching_commit,
                       expect={("core_rsp_o", 7, "gnt"): 1,
                               ("core_rsp_o", 7, "gtag"): 5,
                               "sram_ce_o": 0})
    yield from d.cycle({0: Request(address(4, 31), seq=2),
                        8: Request(address(4, 32), seq=2)},
                       expect={"sram_ce_o": 0})
    yield from d.cycle(expect={("core_rsp_o", 0, "gnt"): 1,
                               ("core_rsp_o", 0, "gtag"): 8,
                               "sram_ce_o": 16, ("sram_addr_o", 4): 31})

    yield from d.cycle(reset=True)
    yield from d.cycle({3: Request(address(0, 33), seq=1)})
    yield from d.cycle({3: Request(address(2, 34), seq=2),
                        0: Request(address(0, 35), seq=2),
                        4: Request(address(0, 36), seq=2),
                        1: Request(address(2, 37), seq=2),
                        8: Request(address(2, 38), seq=2)},
                       expect={("core_rsp_o", 3, "gnt"): 1,
                               "sram_ce_o": 1, ("sram_addr_o", 0): 33})
    yield from d.cycle(expect={("core_rsp_o", 4, "gnt"): 1,
                               ("core_rsp_o", 1, "gnt"): 1,
                               "sram_ce_o": 5,
                               ("sram_addr_o", 0): 36,
                               ("sram_addr_o", 2): 37})

    yield from d.cycle(reset=True)
    yield from d.cycle({5: Request(address(0, 39), seq=1)})
    yield from d.cycle({14: Request(address(1, 40))},
                       expect={("core_rsp_o", 5, "gnt"): 1,
                               "sram_ce_o": 1, ("sram_addr_o", 0): 39,
                               ("dma_rsp_o", 2, "gnt"): 1})
    yield from d.cycle({6: Request(address(0, 41), seq=2),
                        15: Request(address(0, 42))},
                       expect={("dma_rsp_o", 2, "wdone"): 0,
                               ("dma_rsp_o", 3, "gnt"): 1,
                               "sram_ce_o": 2, ("sram_addr_o", 1): 40})
    yield from d.cycle(expect={("dma_rsp_o", 3, "gnt"): 0,
                               ("core_rsp_o", 6, "gnt"): 0,
                               "sram_ce_o": 1, ("sram_addr_o", 0): 42})
    yield from d.cycle(reset=True)
    yield from d.cycle({4: Request(address(0, 43), seq=1)})
    yield from d.cycle(expect={("core_rsp_o", 4, "gnt"): 1,
                               "sram_ce_o": 1, ("sram_addr_o", 0): 43})
    yield from d.cycle()
    yield from d.cycle({5: Request(address(0, 44), seq=2),
                        6: Request(address(0, 45), seq=2),
                        12: Request(address(0, 46))},
                       expect={"sram_ce_o": 0})
    yield from d.cycle(expect={("core_rsp_o", 5, "gnt"): 1,
                               "sram_ce_o": 1, ("sram_addr_o", 0): 44})

    yield from d.cycle(reset=True)
    yield from d.cycle({15: Request(address(6, 47))},
                       expect={("dma_rsp_o", 3, "gnt"): 1})
    yield from d.cycle({0: Request(address(6, 48), seq=1),
                        15: Request(address(6, 49))},
                       expect={("dma_rsp_o", 3, "gnt"): 0,
                               "sram_ce_o": 64, ("sram_addr_o", 6): 47})
    yield from d.cycle(expect={("core_rsp_o", 0, "gnt"): 1,
                               ("core_rsp_o", 0, "gtag"): 4,
                               "sram_ce_o": 64, ("sram_addr_o", 6): 48})


def read_streams(d):
    yield from d.cycle(reset=True)
    for row in (0, 511):
        for half in (0, 1):
            requests = {12 + i: Request(address(2 * i + half, row), we=1, mask=15,
                                        data=signature(2 * i + half, row))
                        for i in range(4)}
            yield from d.cycle(requests)
    yield from d.idle()
    yield from d.cycle(reset=True)
    core_requests = [Request(address(bank, 0 if bank % 2 == 0 else 511), seq=bank + 1)
                     for bank in range(8)]
    core_requests.append(Request(address(4, 0), wide=1, seq=9))
    for index, request in enumerate(core_requests):
        expected = {}
        if index:
            previous = core_requests[index - 1]
            previous_bank = previous.addr & 1 | ((previous.addr >> 10) << 1)
            banks = (4, 5) if previous.wide else (previous_bank,)
            expected["sram_ce_o"] = sum(1 << bank for bank in banks)
            for bank in banks:
                expected[("sram_addr_o", bank)] = (previous.addr >> 1) & 511
                expected[("sram_we_o", bank)] = 0
            expected[("core_rsp_o", 0, "gnt")] = 1
            expected[("core_rsp_o", 0, "gtag")] = (previous.seq << 2)
        if index >= 2:
            returned = core_requests[index - 2]
            bank = returned.addr & 1 | ((returned.addr >> 10) << 1)
            row = (returned.addr >> 1) & 511
            tag = returned.seq << 2
            expected[("core_rsp_o", 0, "rvalid")] = 1
            expected[("core_rsp_o", 0, "rtag")] = tag
            if returned.wide:
                expected[("core_rsp_o", 0, "rdata", 0)] = d.sram.rows[4][row]
                expected[("core_rsp_o", 0, "rdata", 1)] = d.sram.rows[5][row]
            else:
                expected[("core_rsp_o", 0, "rdata", bank & 1)] = d.sram.rows[bank][row]
        yield from d.cycle({0: request}, expect=expected)
    for index in range(2):
        expected = {}
        if index == 0:
            previous = core_requests[-1]
            expected["sram_ce_o"] = 48
            expected[("sram_addr_o", 4)] = 0
            expected[("sram_addr_o", 5)] = 0
            expected[("core_rsp_o", 0, "gnt")] = 1
            expected[("core_rsp_o", 0, "gtag")] = previous.seq << 2
            returned = core_requests[-2]
            bank = returned.addr & 1 | ((returned.addr >> 10) << 1)
            expected[("core_rsp_o", 0, "rvalid")] = 1
            expected[("core_rsp_o", 0, "rtag")] = returned.seq << 2
            expected[("core_rsp_o", 0, "rdata", bank & 1)] = d.sram.rows[bank][
                (returned.addr >> 1) & 511]
        else:
            request = core_requests[-1]
            expected["sram_ce_o"] = 0
            expected[("core_rsp_o", 0, "rvalid")] = 1
            expected[("core_rsp_o", 0, "rtag")] = request.seq << 2
            expected[("core_rsp_o", 0, "rdata", 0)] = d.sram.rows[4][0]
            expected[("core_rsp_o", 0, "rdata", 1)] = d.sram.rows[5][0]
        yield from d.cycle(expect=expected)

    yield from d.cycle(reset=True)
    dma_requests = [Request(address(bank, 511 if i % 2 == 0 else 0))
                    for i, bank in enumerate(range(7, -1, -1))]
    for index, request in enumerate(dma_requests):
        expected = {("dma_rsp_o", 3, "gnt"): 1}
        if index:
            previous = dma_requests[index - 1]
            bank = previous.addr & 1 | ((previous.addr >> 10) << 1)
            expected["sram_ce_o"] = 1 << bank
            expected[("sram_addr_o", bank)] = (previous.addr >> 1) & 511
            expected[("sram_we_o", bank)] = 0
        if index >= 2:
            returned = dma_requests[index - 2]
            bank = returned.addr & 1 | ((returned.addr >> 10) << 1)
            expected[("dma_rsp_o", 3, "rvalid")] = 1
            expected[("dma_rsp_o", 3, "rdata")] = d.sram.rows[bank][
                (returned.addr >> 1) & 511]
        yield from d.cycle({15: request}, expect=expected)
    for index in range(2):
        expected = {}
        if index == 0:
            previous = dma_requests[-1]
            bank = previous.addr & 1 | ((previous.addr >> 10) << 1)
            expected["sram_ce_o"] = 1 << bank
            expected[("sram_addr_o", bank)] = (previous.addr >> 1) & 511
            expected[("dma_rsp_o", 3, "rvalid")] = 1
            returned = dma_requests[-2]
            read_bank = returned.addr & 1 | ((returned.addr >> 10) << 1)
            expected[("dma_rsp_o", 3, "rdata")] = d.sram.rows[read_bank][
                (returned.addr >> 1) & 511]
        else:
            expected["sram_ce_o"] = 0
            expected[("dma_rsp_o", 3, "rvalid")] = 1
            returned = dma_requests[-1]
            bank = returned.addr & 1 | ((returned.addr >> 10) << 1)
            expected[("dma_rsp_o", 3, "rdata")] = d.sram.rows[bank][
                (returned.addr >> 1) & 511]
        yield from d.cycle(expect=expected)

    yield from d.cycle(expect={("dma_rsp_o", 3, "rvalid"): 0, "sram_ce_o": 0})


def pointer_config_and_clear(d):
    yield from d.cycle(reset=True)
    yield from d.cycle({4: Request(address(0, 60), seq=1)},
                       cfg=cfg_write(address(0, 5) << 4, 0x89ABCDEF),
                       expect={"cfg_ack_o": 0, "sram_ce_o": 0})
    yield from d.cycle(expect={("core_rsp_o", 4, "gnt"): 1,
                               "sram_ce_o": 1, ("sram_addr_o", 0): 60})
    yield from d.cycle({0: Request(address(0, 44), seq=2),
                        5: Request(address(0, 45), seq=2)},
                       expect={"sram_ce_o": 1, ("sram_addr_o", 0): 5,
                               ("sram_we_o", 0): 1, ("sram_wmask_o", 0): 1,
                               ("sram_wdata_o", 0, 0): 0x89ABCDEF})
    yield from d.cycle(expect={("core_rsp_o", 5, "gnt"): 1,
                               ("core_rsp_o", 5, "gtag"): 10,
                               "sram_ce_o": 1, ("sram_addr_o", 0): 45})
    yield from d.cycle(expect={"cfg_ack_o": 1, "cfg_rdata_o": 0})

    rows = d.ports.params["DM_ROWS"]
    yield from d.cycle(reset=True)
    yield from d.cycle({4: Request(address(0, 10), seq=1)},
                       cfg=cfg_write(CONTROL, 1),
                       expect={("core_rsp_o", 4, "gnt"): 0,
                               ("dma_rsp_o", 0, "gnt"): 0,
                               "cfg_ack_o": 0, "sram_ce_o": 0})
    for age in range(1, rows + 3):
        if age == 1:
            requests = {0: Request(address(0, 11), seq=2),
                        5: Request(address(0, 12), seq=2),
                        12: Request(address(1, 13))}
            expected = {("core_rsp_o", 4, "gnt"): 1,
                        "sram_ce_o": 1, ("sram_addr_o", 0): 10,
                        "cfg_ack_o": 1, "cfg_rdata_o": 0,
                        ("core_rsp_o", 0, "gnt"): 0,
                        ("core_rsp_o", 5, "gnt"): 0}
        elif age <= rows:
            requests = {0: Request(address(0, 11), seq=2),
                        5: Request(address(0, 12), seq=2),
                        12 + (age & 1): Request(address(1, (13 + age) % rows))}
            expected = {"sram_ce_o": 255, "sram_we_o": 255,
                        ("core_rsp_o", 0, "gnt"): 0,
                        ("core_rsp_o", 5, "gnt"): 0}
            for bank in range(8):
                expected[("sram_addr_o", bank)] = age - 2
                expected[("sram_wmask_o", bank)] = 15
                expected[("sram_wdata_o", bank)] = 0
        elif age == rows + 1:
            requests = {0: Request(address(0, 11), seq=2),
                        5: Request(address(0, 12), seq=2)}
            expected = {"sram_ce_o": 255, "sram_we_o": 255}
            for bank in range(8):
                expected[("sram_addr_o", bank)] = rows - 1
                expected[("sram_wmask_o", bank)] = 15
                expected[("sram_wdata_o", bank)] = 0
        else:
            requests = {}
            expected = {"sram_ce_o": 1, ("sram_addr_o", 0): 12,
                        ("core_rsp_o", 5, "gnt"): 1,
                        ("core_rsp_o", 5, "gtag"): 10}
        yield from d.cycle(requests, expect=expected)


def rotated_first(d):
    for bank in range(4):
        for winner in range(16):
            prime = (winner - 1) % 16
            yield from d.cycle(reset=True)
            yield from d.cycle({prime: Request(address(2 * bank, 11), seq=3)},
                               expect={("dma_rsp_o", prime - 12, "gnt"): 1}
                               if prime >= 12 else {})
            all_requests = {i: Request(address(2 * bank, 20 + i), seq=7) for i in range(16)}
            selected = {("dma_rsp_o", channel, "gnt"): int(winner == channel + 12)
                        for channel in range(4)}
            prime_access = {"sram_ce_o": 1 << (2 * bank),
                            ("sram_addr_o", 2 * bank): 11} | selected
            if prime < 12:
                prime_access[("core_rsp_o", prime, "gnt")] = 1
                prime_access[("core_rsp_o", prime, "gtag")] = (3 << 2) | (prime % 3)
            yield from d.cycle(all_requests, expect=prime_access)
            expected = {"sram_ce_o": 1 << (2 * bank), ("sram_addr_o", 2 * bank): 20 + winner}
            expected.update({("dma_rsp_o", channel, "gnt"): 0 for channel in range(4)})
            expected.update({("core_rsp_o", channel, "gnt"): int(winner == channel)
                             for channel in range(12)})
            if winner < 12:
                expected[("core_rsp_o", winner, "gtag")] = (7 << 2) | (winner % 3)
            yield from d.cycle(expect=expected)
            if winner < 12:
                yield from d.cycle(expect={("core_rsp_o", winner, "rvalid"): 1,
                                           ("core_rsp_o", winner, "rtag"): (7 << 2) | (winner % 3),
                                           ("core_rsp_o", winner, "rdata", 0): d.sram.rows[2 * bank][20 + winner]})
            else:
                yield from d.cycle(expect={("dma_rsp_o", winner - 12, "rvalid"): 1,
                                           ("dma_rsp_o", winner - 12, "rdata"): d.sram.rows[2 * bank][20 + winner]})


def directed(ports):
    d = Driver(ports, random.Random(1))
    traces = [(trace.__name__, trace(d)) for trace in baseline_traces()]
    traces.append(("last_busy_write_probe", last_busy_write_probe(d)))
    traces.extend((name, trace(d)) for name, trace in (
        ("rotated_first", rotated_first),
        ("dma_gnt_modes", dma_gnt_modes),
        ("dma_channel_walk", dma_channel_walk),
        ("dma_reset_gate", dma_reset_gate),
        ("dma_idle_fields", dma_idle_fields),
        ("picker_edges", picker_edges),
        ("pointer_edges", pointer_edges),
        ("config_free_half", config_free_half),
        ("dma_parallel_and_withdraw", dma_parallel_and_withdraw),
        ("dma_zero_resume", dma_zero_resume),
        ("config_filled_and_zero_resume", config_filled_and_zero_resume),
        ("pointer_history", pointer_history),
        ("read_streams", read_streams),
        ("pointer_config_and_clear", pointer_config_and_clear),
        ("live_dma_priority", live_dma_priority),
        ("live_reset_ce", live_reset_ce),
        ("live_config_ack", live_config_ack),
        ("config_address_monitor", config_address_monitor),
    ))
    for name, waveforms in waveform_cases(ports.params["DM_ROWS"], ports.params["STARVE_LIMIT"]).items():
        traces.append((name, drive_waveforms(d, waveforms)))
    return traces


@lru_cache(maxsize=None)
def waveform_cases(rows, limit):
    cases = {}
    for family in (arbitration_cases(limit), read_cases(rows), conflict_cases(rows, limit),
                   config_cases(), reset_cases(), order_cases(rows), zero_cases(rows),
                   status_cases(rows), additional_cases(limit)):
        for name, beats in family:
            cases.setdefault(name, []).append(beats)
    return cases


def sample(cycles, hit):
    """Recognize conditions from actual inputs and outputs, never trace labels."""
    points, baseline = _plan_points()

    def existing(name):
        if name in points:
            hit(name)

    params = Ports("ct_dm_arb").params
    sample_baseline(cycles, hit, baseline, params)
    sample_subcycles(cycles, existing)
    resets = [index for index, cycle in enumerate(cycles) if not cycle["in"]["rst_n"]]
    for name, waveforms in waveform_cases(params["DM_ROWS"], params["STARVE_LIMIT"]).items():
        if name not in points:
            continue
        remaining = set(resets)
        for beats in sorted(waveforms, key=len, reverse=True):
            found = next((start for start in sorted(remaining)
                          if matches(cycles, beats, start)), None)
            if found is None:
                break
            remaining.remove(found)
        else:
            hit(name)

    rows = params["DM_ROWS"]
    def owner_request(cycle, owner):
        requests = cycle["in"]["core_req_i"] + cycle["in"]["dma_req_i"]
        return requests[owner]

    def request_matches(cycle, owner, bank, row, wide=0):
        req = owner_request(cycle, owner)
        return (req["req"] and req.get("wide", 0) == wide and
                req["addr"] == address(bank, row))

    if "DMARB_PICK_1_IDLE_TO_ACTIVE" in points:
        for index in range(2, len(cycles) - 1):
            idle = cycles[index - 2:index]
            current, following = cycles[index:index + 2]
            if (all(c["in"]["rst_n"] and
                    not any(req["req"] for req in c["in"]["core_req_i"] +
                            c["in"]["dma_req_i"]) for c in idle) and
                    all(any(req["wide"] and req["we"] for req in c["in"]["core_req_i"])
                        for c in idle) and
                    request_matches(current, 14, 7, 31) and
                    sum(req["req"] for req in current["in"]["core_req_i"] +
                        current["in"]["dma_req_i"]) == 1 and
                    current["out"]["dma_rsp_o"][2]["gnt"] and
                    current["out"]["sram_ce_o"] == 0 and
                    following["out"]["sram_ce_o"] == 128 and
                    following["out"]["sram_addr_o"][7] == 31):
                hit("DMARB_PICK_1_IDLE_TO_ACTIVE")
                break

    if "DMARB_PICK_1_AFTER_RESET" in points:
        for index in range(1, len(cycles) - 3):
            prime_req, primed, reset_beat, release, core_due = cycles[index - 1:index + 4]
            if (request_matches(prime_req, 8, 6, 8) and
                    primed["out"]["core_rsp_o"][8]["gnt"] and
                    primed["out"]["sram_ce_o"] == 64 and
                    not reset_beat["in"]["rst_n"] and
                    all(owner_request(reset_beat, owner)["req"] for owner in (0, 11, 12)) and
                    reset_beat["out"]["sram_ce_o"] == 0 and
                    not reset_beat["out"]["dma_rsp_o"][0]["gnt"] and
                    release["in"]["rst_n"] and
                    all(owner_request(release, owner)["req"] for owner in (0, 11, 12)) and
                    release["out"]["dma_rsp_o"][0]["gnt"] and
                    core_due["out"]["core_rsp_o"][0]["gnt"] and
                    core_due["out"]["core_rsp_o"][0]["gtag"] ==
                    owner_request(release, 0)["tag"]):
                hit("DMARB_PICK_1_AFTER_RESET")
                break

    if "DMARB_PICK_3_WITHDRAW_LOSER" in points:
        for index in range(len(cycles) - 2):
            first, second, third = cycles[index:index + 3]
            if (request_matches(first, 0, 0, 40, wide=1) and
                    request_matches(first, 12, 1, 41) and
                    request_matches(second, 13, 1, 42) and
                    not owner_request(second, 12)["req"] and
                    owner_request(second, 12)["addr"] == address(1, 43) and
                    first["out"]["dma_rsp_o"][0]["gnt"] == 0 and
                    second["out"]["sram_ce_o"] == 3 and
                    second["out"]["dma_rsp_o"][1]["gnt"] and
                    third["out"]["sram_ce_o"] == 2 and
                    third["out"]["sram_addr_o"][1] == 42):
                hit("DMARB_PICK_3_WITHDRAW_LOSER")
                break

    if "DMARB_PICK_4_NO_REPLAY_WINNER" in points:
        for index in range(len(cycles) - 3):
            first, second, third, fourth = cycles[index:index + 4]
            if (request_matches(first, 0, 0, 50) and
                    request_matches(first, 1, 0, 51, wide=1) and
                    not any(req["req"] for req in second["in"]["core_req_i"] +
                            second["in"]["dma_req_i"]) and
                    second["out"]["core_rsp_o"][0]["gnt"] and
                    request_matches(third, 12, 0, 52) and
                    third["out"]["dma_rsp_o"][0]["gnt"] and
                    not any(rsp["gnt"] for rsp in third["out"]["core_rsp_o"]) and
                    fourth["out"]["sram_ce_o"] == 1 and
                    fourth["out"]["sram_addr_o"][0] == 52):
                hit("DMARB_PICK_4_NO_REPLAY_WINNER")
                break

    if "DMARB_PTR_1_EXECUTES" in points:
        for index in range(len(cycles) - 2):
            first, second, third = cycles[index:index + 3]
            if (request_matches(first, 3, 0, 4) and
                    request_matches(second, 0, 0, 5) and
                    request_matches(second, 4, 0, 6) and
                    request_matches(second, 8, 0, 7) and
                    second["out"]["sram_ce_o"] == 1 and
                    second["out"]["sram_addr_o"][0] == 4 and
                    third["out"]["core_rsp_o"][4]["gnt"] and
                    third["out"]["sram_ce_o"] == 1 and
                    third["out"]["sram_addr_o"][0] == 6):
                hit("DMARB_PTR_1_EXECUTES")
                break

    if "DMARB_PTR_1_BAD_TAG" in points:
        for index in range(len(cycles) - 2):
            first, second, third = cycles[index:index + 3]
            if (request_matches(first, 3, 0, 7, wide=1) and
                    request_matches(second, 0, 1, 8) and
                    request_matches(second, 4, 1, 9) and
                    second["in"]["core_req_i"][3]["commit"] and
                    second["in"]["core_req_i"][3]["ctag"] !=
                    first["in"]["core_req_i"][3]["tag"] and
                    second["out"]["sram_ce_o"] == 0 and
                    third["out"]["core_rsp_o"][0]["gnt"] and
                    third["out"]["sram_ce_o"] == 2 and
                    third["out"]["sram_addr_o"][1] == 8):
                hit("DMARB_PTR_1_BAD_TAG")
                break

    if "DMARB_PTR_1_EMPTY" in points:
        for index in range(len(cycles) - 6):
            prime, executed, d3, d1, quiet, resume, d1_access = cycles[index:index + 7]
            if (request_matches(prime, 12, 2, 14) and
                    executed["out"]["sram_ce_o"] == 4 and
                    executed["out"]["sram_addr_o"][2] == 14 and
                    request_matches(d3, 15, 0, 20) and
                    d3["out"]["dma_rsp_o"][3]["gnt"] and
                    request_matches(d1, 13, 0, 21) and
                    d1["out"]["dma_rsp_o"][1]["gnt"] and
                    all(not any(req["req"] and req["addr"] >> 10 == 1
                                for req in c["in"]["core_req_i"] + c["in"]["dma_req_i"])
                        for c in (d3, d1, quiet)) and
                    request_matches(resume, 0, 2, 22) and
                    request_matches(resume, 13, 2, 23) and
                    resume["out"]["dma_rsp_o"][1]["gnt"] and
                    d1_access["out"]["sram_ce_o"] == 4 and
                    d1_access["out"]["sram_addr_o"][2] == 23):
                hit("DMARB_PTR_1_EMPTY")
                break

    if "DMARB_PTR_1_RESET_EXECUTION" in points:
        for index in range(len(cycles) - 3):
            request, reset, release, following = cycles[index:index + 4]
            if (request_matches(request, 7, 4, 30) and
                    not reset["in"]["rst_n"] and
                    reset["in"]["core_req_i"][7]["commit"] and
                    reset["in"]["core_req_i"][7]["ctag"] == owner_request(request, 7)["tag"] and
                    reset["out"]["core_rsp_o"][7]["gnt"] and
                    reset["out"]["sram_ce_o"] == 0 and
                    request_matches(release, 0, 4, 31) and
                    request_matches(release, 8, 4, 32) and
                    following["out"]["core_rsp_o"][0]["gnt"] and
                    following["out"]["sram_ce_o"] == 16 and
                    following["out"]["sram_addr_o"][4] == 31):
                hit("DMARB_PTR_1_RESET_EXECUTION")
                break

    if "DMARB_PTR_1_ADDRESS_CHANGES" in points:
        for index in range(len(cycles) - 2):
            first, second, third = cycles[index:index + 3]
            if (request_matches(first, 3, 0, 33) and
                    request_matches(second, 3, 2, 34) and
                    request_matches(second, 0, 0, 35) and
                    request_matches(second, 4, 0, 36) and
                    request_matches(second, 1, 2, 37) and
                    request_matches(second, 8, 2, 38) and
                    second["out"]["sram_ce_o"] == 1 and
                    third["out"]["core_rsp_o"][4]["gnt"] and
                    third["out"]["core_rsp_o"][1]["gnt"] and
                    third["out"]["sram_ce_o"] == 5):
                hit("DMARB_PTR_1_ADDRESS_CHANGES")
                break

    if "DMARB_PTR_1_CONSECUTIVE_WINS" in points:
        for index in range(len(cycles) - 3):
            first, d2_beat, contest, executed = cycles[index:index + 4]
            if (request_matches(first, 5, 0, 39) and
                    request_matches(d2_beat, 14, 1, 40) and
                    d2_beat["out"]["core_rsp_o"][5]["gnt"] and
                    request_matches(contest, 6, 0, 41) and
                    request_matches(contest, 15, 0, 42) and
                    contest["out"]["dma_rsp_o"][3]["gnt"] and
                    not contest["out"]["core_rsp_o"][6]["gnt"] and
                    executed["out"]["sram_ce_o"] == 1 and
                    executed["out"]["sram_addr_o"][0] == 42):
                hit("DMARB_PTR_1_CONSECUTIVE_WINS")
                break

    if "DMARB_PTR_1_SINGLE_UPDATE" in points:
        for index in range(len(cycles) - 4):
            first, execute, empty, contest, selected = cycles[index:index + 5]
            if (request_matches(first, 4, 0, 43) and
                    execute["out"]["core_rsp_o"][4]["gnt"] and
                    execute["out"]["sram_ce_o"] == 1 and
                    execute["out"]["sram_addr_o"][0] == 43 and
                    all(not any(req["req"] for req in c["in"]["core_req_i"] +
                                c["in"]["dma_req_i"]) for c in (execute, empty)) and
                    request_matches(contest, 5, 0, 44) and
                    request_matches(contest, 6, 0, 45) and
                    request_matches(contest, 12, 0, 46) and
                    selected["out"]["core_rsp_o"][5]["gnt"] and
                    selected["out"]["sram_ce_o"] == 1 and
                    selected["out"]["sram_addr_o"][0] == 44):
                hit("DMARB_PTR_1_SINGLE_UPDATE")
                break

    if "DMARB_PTR_1_CFG_ONLY" in points:
        for index in range(len(cycles) - 4):
            accept, config_grant, execute_cfg, selected, ack = cycles[index:index + 5]
            if (accept["in"]["cfg_req_i"] and accept["in"]["cfg_we_i"] and
                    accept["in"]["cfg_addr_i"] == address(0, 5) << 4 and
                    request_matches(accept, 4, 0, 60) and
                    config_grant["out"]["core_rsp_o"][4]["gnt"] and
                    config_grant["out"]["sram_ce_o"] == 1 and
                    config_grant["out"]["sram_addr_o"][0] == 60 and
                    request_matches(execute_cfg, 0, 0, 44) and
                    request_matches(execute_cfg, 5, 0, 45) and
                    execute_cfg["out"]["sram_ce_o"] == 1 and
                    execute_cfg["out"]["sram_addr_o"][0] == 5 and
                    execute_cfg["out"]["sram_we_o"] & 1 and
                    selected["out"]["core_rsp_o"][5]["gnt"] and
                    selected["out"]["sram_addr_o"][0] == 45 and
                    ack["out"]["cfg_ack_o"]):
                hit("DMARB_PTR_1_CFG_ONLY")
                break

    if "DMARB_PTR_1_STOP_BOUNDARIES" in points:
        for index, cycle in enumerate(cycles):
            if not (cycle["in"]["rst_n"] and cycle["in"]["cfg_req_i"] and
                    cycle["in"]["cfg_we_i"] and cycle["in"]["cfg_addr_i"] == CONTROL and
                    cycle["in"]["cfg_wdata_i"] & 1 and
                    request_matches(cycle, 4, 0, 10)):
                continue
            last_clear = index + rows + 1
            if last_clear + 1 >= len(cycles):
                continue
            before = cycles[index + 1]
            last = cycles[last_clear]
            resumed = cycles[last_clear + 1]
            if (before["out"]["core_rsp_o"][4]["gnt"] and
                    before["out"]["sram_ce_o"] == 1 and
                    before["out"]["sram_addr_o"][0] == 10 and
                    all(request_matches(cycles[t], 0, 0, 11) and
                        request_matches(cycles[t], 5, 0, 12) and
                        not cycles[t]["out"]["core_rsp_o"][0]["gnt"] and
                        not cycles[t]["out"]["core_rsp_o"][5]["gnt"]
                        for t in range(index + 2, last_clear)) and
                    request_matches(last, 0, 0, 11) and
                    request_matches(last, 5, 0, 12) and
                    last["out"]["sram_ce_o"] == 255 and
                    last["out"]["sram_addr_o"] == [rows - 1] * 8 and
                    resumed["out"]["core_rsp_o"][5]["gnt"] and
                    resumed["out"]["sram_ce_o"] == 1 and
                    resumed["out"]["sram_addr_o"][0] == 12):
                hit("DMARB_PTR_1_STOP_BOUNDARIES")
                break

    if "DMARB_PTR_3_WRAP" in points:
        for index in range(len(cycles) - 2):
            first, contest, selected = cycles[index:index + 3]
            if (request_matches(first, 15, 6, 47) and
                    request_matches(contest, 0, 6, 48) and
                    request_matches(contest, 15, 6, 49) and
                    not contest["out"]["dma_rsp_o"][3]["gnt"] and
                    contest["out"]["sram_ce_o"] == 64 and
                    contest["out"]["sram_addr_o"][6] == 47 and
                    selected["out"]["core_rsp_o"][0]["gnt"] and
                    selected["out"]["sram_ce_o"] == 64 and
                    selected["out"]["sram_addr_o"][6] == 48):
                hit("DMARB_PTR_3_WRAP")
                break

    if "DMARB_RD_1_CORE_BANK_STREAM" in points:
        for start in range(len(cycles) - 10):
            candidate = cycles[start:start + 11]
            banks = list(range(8))
            requests = [(bank, 0 if bank % 2 == 0 else 511, 0, (i + 1) << 2)
                        for i, bank in enumerate(banks)]
            requests.append((4, 0, 1, 36))
            if not all(request_matches(candidate[i], 0, bank, row, wide) and
                       owner_request(candidate[i], 0)["tag"] == tag
                       for i, (bank, row, wide, tag) in enumerate(requests)):
                continue
            accesses = all(
                candidate[i + 1]["out"]["sram_ce_o"] ==
                (48 if wide else 1 << bank) and
                candidate[i + 1]["out"]["sram_addr_o"][bank] == row
                for i, (bank, row, wide, _) in enumerate(requests)
            )
            returns = True
            for i, (bank, row, wide, tag) in enumerate(requests):
                output = candidate[i + 2]["out"]["core_rsp_o"][0]
                sram_input = candidate[i + 2]["in"]["sram_rdata_i"]
                returns &= output["rvalid"] and output["rtag"] == tag
                if wide:
                    returns &= output["rdata"] & ((1 << 128) - 1) == sram_input[4]
                    returns &= output["rdata"] >> 128 == sram_input[5]
                else:
                    half = (output["rdata"] >> (128 * (bank & 1))) & ((1 << 128) - 1)
                    returns &= half == sram_input[bank]
            if not accesses or not returns:
                continue
            hit("DMARB_RD_1_CORE_BANK_STREAM")
            break

    if "DMARB_RD_1_DMA_BANK_STREAM" in points:
        for start in range(len(cycles) - 10):
            candidate = cycles[start:start + 10]
            requests = [(bank, 511 if index % 2 == 0 else 0)
                        for index, bank in enumerate(range(7, -1, -1))]
            if not all(request_matches(candidate[i], 15, bank, row) and
                       candidate[i]["out"]["dma_rsp_o"][3]["gnt"]
                       for i, (bank, row) in enumerate(requests)):
                continue
            accesses = all(
                candidate[index + 1]["out"]["sram_ce_o"] == 1 << bank and
                candidate[index + 1]["out"]["sram_addr_o"][bank] == row
                for index, (bank, row) in enumerate(requests)
            )
            returns = all(
                candidate[index + 2]["out"]["dma_rsp_o"][3]["rvalid"] and
                candidate[index + 2]["out"]["dma_rsp_o"][3]["rdata"] ==
                candidate[index + 2]["in"]["sram_rdata_i"][bank]
                for index, (bank, _) in enumerate(requests)
            )
            if (accesses and returns and not cycles[start + 10]["out"]["dma_rsp_o"][3]["rvalid"] and
                    not owner_request(cycles[start + 8], 15)["req"]):
                hit("DMARB_RD_1_DMA_BANK_STREAM")
                break

    if "DMARB_PICK_5_FREE_HALF" in points:
        parities = set()
        for index in range(len(cycles) - 3):
            accept, execute, gap, ack = cycles[index:index + 4]
            cfg_bank = (accept["in"]["cfg_addr_i"] >> 4 & 1)
            core_bank = cfg_bank ^ 1
            if (accept["in"]["cfg_req_i"] and not accept["in"]["cfg_we_i"] and
                    accept["in"]["cfg_addr_i"] >> 4 == address(cfg_bank, 5) and
                    request_matches(accept, 0, core_bank, 6) and
                    request_matches(accept, 9, 6, 7) and
                    execute["out"]["sram_ce_o"] == ((1 << cfg_bank) |
                                                     (1 << core_bank) | 64) and
                    execute["out"]["sram_addr_o"][cfg_bank] == 5 and
                    execute["out"]["sram_addr_o"][core_bank] == 6 and
                    execute["out"]["sram_addr_o"][6] == 7 and
                    ack["out"]["cfg_ack_o"]):
                parities.add(cfg_bank)
        if parities == {0, 1}:
            hit("DMARB_PICK_5_FREE_HALF")

    if "DMARB_PICK_5_FILLED_HALF" in points:
        for index in range(len(cycles) - 4):
            accept, next_beat, execute_cfg, gap, ack = cycles[index:index + 5]
            if (accept["in"]["cfg_req_i"] and not accept["in"]["cfg_we_i"] and
                    accept["in"]["cfg_addr_i"] == address(1, 7) << 4 and
                    request_matches(accept, 0, 0, 5) and
                    request_matches(accept, 12, 1, 6) and
                    accept["out"]["dma_rsp_o"][0]["gnt"] and
                    request_matches(next_beat, 0, 0, 8) and
                    not owner_request(next_beat, 12)["req"] and
                    next_beat["out"]["sram_ce_o"] == 3 and
                    next_beat["out"]["sram_addr_o"][0] == 5 and
                    next_beat["out"]["sram_addr_o"][1] == 6 and
                    execute_cfg["out"]["sram_ce_o"] == 3 and
                    execute_cfg["out"]["sram_addr_o"][0] == 8 and
                    execute_cfg["out"]["sram_addr_o"][1] == 7 and
                    execute_cfg["out"]["core_rsp_o"][0]["gnt"] and
                    ack["out"]["cfg_ack_o"]):
                hit("DMARB_PICK_5_FILLED_HALF")
                break

    if "DMARB_PICK_5_ZERO_RESUME" in points:
        for index, cycle in enumerate(cycles):
            if not (cycle["in"]["rst_n"] and cycle["in"]["cfg_req_i"] and
                    cycle["in"]["cfg_we_i"] and cycle["in"]["cfg_addr_i"] == CONTROL and
                    cycle["in"]["cfg_wdata_i"] & 1):
                continue
            read_at = index + rows
            if read_at + 4 >= len(cycles):
                continue
            last_busy_read, release, access, quiet, ack = cycles[read_at:read_at + 5]
            if (last_busy_read["in"]["cfg_addr_i"] == address(3, 5) << 4 and
                    last_busy_read["in"]["cfg_req_i"] and
                    request_matches(last_busy_read, 12, 3, 5) and
                    not last_busy_read["out"]["dma_rsp_o"][0]["gnt"] and
                    request_matches(release, 0, 2, 30) and
                    request_matches(release, 13, 6, 31) and
                    release["out"]["dma_rsp_o"][1]["gnt"] and
                    release["out"]["sram_ce_o"] == 255 and
                    access["out"]["sram_ce_o"] == 76 and
                    access["out"]["sram_addr_o"][2] == 30 and
                    access["out"]["sram_addr_o"][3] == 5 and
                    access["out"]["sram_addr_o"][6] == 31 and
                    access["out"]["core_rsp_o"][0]["gnt"] and
                    quiet["out"]["cfg_ack_o"] == 0 and
                    ack["out"]["cfg_ack_o"]):
                hit("DMARB_PICK_5_ZERO_RESUME")
                break

    if "DMARB_DMA_GNT_1_CONFLICT_AND_PARALLEL" in points:
        for index in range(len(cycles) - 2):
            first, second, execution = cycles[index:index + 3]
            first_requests = first["in"]["dma_req_i"]
            second_requests = second["in"]["dma_req_i"]
            if (all(first_requests[c]["req"] for c in range(4)) and
                    all(second_requests[c]["req"] for c in range(4)) and
                    [r["addr"] for r in first_requests] ==
                    [address(0, 10), address(0, 11), address(1, 12), address(7, 13)] and
                    [rsp["gnt"] for rsp in first["out"]["dma_rsp_o"]] == [1, 0, 1, 1] and
                    [rsp["gnt"] for rsp in second["out"]["dma_rsp_o"]] == [0, 1, 1, 1] and
                    execution["out"]["sram_ce_o"] == 131):
                hit("DMARB_DMA_GNT_1_CONFLICT_AND_PARALLEL")
                break

    if "DMARB_DMA_GNT_1_WITHDRAW_LOSER" in points:
        for index in range(len(cycles) - 3):
            first, gap, retry, execution = cycles[index:index + 4]
            if (request_matches(first, 0, 0, 20) and
                    request_matches(first, 13, 0, 21) and
                    first["out"]["dma_rsp_o"][1]["gnt"] == 0 and
                    not any(req["req"] for req in gap["in"]["core_req_i"] +
                            gap["in"]["dma_req_i"]) and
                    gap["out"]["core_rsp_o"][0]["gnt"] and
                    request_matches(retry, 13, 6, 22) and
                    retry["out"]["dma_rsp_o"][1]["gnt"] and
                    execution["out"]["sram_ce_o"] == 64 and
                    execution["out"]["sram_addr_o"][6] == 22):
                hit("DMARB_DMA_GNT_1_WITHDRAW_LOSER")
                break

    if "DMARB_DMA_GNT_1_ZERO_RELEASE" in points:
        for index, cycle in enumerate(cycles):
            if not (cycle["in"]["rst_n"] and cycle["in"]["cfg_req_i"] and
                    cycle["in"]["cfg_we_i"] and cycle["in"]["cfg_addr_i"] == CONTROL and
                    cycle["in"]["cfg_wdata_i"] & 1):
                continue
            stop_end = index + rows + 2
            if stop_end >= len(cycles):
                continue
            interval = cycles[index:stop_end + 1]
            if (all(item["in"]["dma_req_i"][0]["req"] for item in interval) and
                    all(not item["out"]["dma_rsp_o"][0]["gnt"]
                        for item in interval[1:rows + 1]) and
                    not interval[rows]["out"]["dma_rsp_o"][1]["gnt"] and
                    interval[rows + 1]["out"]["sram_ce_o"] == 255 and
                    interval[rows + 1]["out"]["sram_addr_o"] == [rows - 1] * 8 and
                    interval[rows + 1]["out"]["dma_rsp_o"][0]["gnt"] and
                    interval[rows + 2]["out"]["dma_rsp_o"][0]["gnt"] and
                    interval[rows + 2]["out"]["sram_ce_o"] == 1):
                hit("DMARB_DMA_GNT_1_ZERO_RELEASE")
                break

    if "DMARB_PICK_1_ROTATED_FIRST" in points:
        rotated = set()
        for index in range(1, len(cycles) - 1):
            cycle, following = cycles[index], cycles[index + 1]
            requesters = [i for i, req in enumerate(cycle["in"]["core_req_i"] +
                                                      cycle["in"]["dma_req_i"])
                          if req["req"]]
            if len(requesters) != 16:
                continue
            requests = cycle["in"]["core_req_i"] + cycle["in"]["dma_req_i"]
            if any(req["wide"] for req in requests[:12]):
                continue
            banks = {2 * (req["addr"] >> 10) + (req["addr"] & 1) for req in requests}
            if len(banks) != 1 or next(iter(banks)) & 1:
                continue
            bank = next(iter(banks)) // 2
            previous = cycles[index - 1]
            previous_owners = [i for i, req in enumerate(previous["in"]["core_req_i"] +
                                                          previous["in"]["dma_req_i"])
                               if req["req"]]
            previous_requests = previous["in"]["core_req_i"] + previous["in"]["dma_req_i"]
            if len(previous_owners) != 1:
                continue
            prime = previous_requests[previous_owners[0]]
            if ((prime["addr"] >> 10) != bank or
                    cycle["out"]["sram_ce_o"] != 1 << (2 * bank)):
                continue
            dma_winners = [i + 12 for i, rsp in enumerate(cycle["out"]["dma_rsp_o"])
                           if rsp["gnt"]]
            core_winners = [i for i, rsp in enumerate(following["out"]["core_rsp_o"])
                            if rsp["gnt"]]
            winners = dma_winners + core_winners
            if len(winners) != 1:
                continue
            winner = winners[0]
            row = requests[winner]["addr"] >> 1 & 511
            if (winner != (previous_owners[0] + 1) % 16 or
                    following["out"]["sram_ce_o"] != 1 << (2 * bank) or
                    following["out"]["sram_addr_o"][2 * bank] != row):
                continue
            rotated.add((bank, winner))
        if len(rotated) == 64:
            hit("DMARB_PICK_1_ROTATED_FIRST")

    if "DMARB_DMA_GNT_1_CONTIGUOUS" in points:
        for channel in range(4):
            match = False
            for start in range(len(cycles) - 3):
                inputs = [cycles[start + offset]["in"]["dma_req_i"][channel]
                          for offset in range(3)]
                grants = [cycles[start + offset]["out"]["dma_rsp_o"][channel]["gnt"]
                          for offset in range(4)]
                if (all(req["req"] for req in inputs) and
                        [req["addr"] for req in inputs] ==
                        [address(0, 5), address(3, 6), address(7, 7)] and
                        [req["we"] for req in inputs] == [0, 1, 0] and
                        grants == [1, 1, 1, 0]):
                    match = True
                    break
            if not match:
                break
        else:
            hit("DMARB_DMA_GNT_1_CONTIGUOUS")

    if "DMARB_DMA_GNT_1_GAPS" in points:
        for channel in range(4):
            match = False
            for start in range(len(cycles) - 3):
                reqs = [cycles[start + offset]["in"]["dma_req_i"][channel]["req"]
                        for offset in range(4)]
                grants = [cycles[start + offset]["out"]["dma_rsp_o"][channel]["gnt"]
                          for offset in range(4)]
                payloads = [tuple(req[key] for key in ("addr", "we", "wmask", "wdata"))
                            for req in (cycles[start + i]["in"]["dma_req_i"][channel]
                                        for i in range(4))]
                if (reqs == [1, 0, 1, 0] and grants == [1, 0, 1, 0] and
                        len(set(payloads)) == 1 and cycles[start + 1]["out"]["sram_ce_o"] == 1
                        and cycles[start + 3]["out"]["sram_ce_o"] == 1):
                    match = True
                    break
            if not match:
                break
        else:
            hit("DMARB_DMA_GNT_1_GAPS")

    if "DMARB_DMA_GNT_1_CHANNEL_WALK" in points:
        for start in range(len(cycles) - 3):
            active = []
            for offset in range(4):
                cycle = cycles[start + offset]
                selected = [channel for channel, req in enumerate(cycle["in"]["dma_req_i"])
                            if req["req"]]
                grants = [channel for channel, rsp in enumerate(cycle["out"]["dma_rsp_o"])
                          if rsp["gnt"]]
                if selected != [[3], [0], [2], [1]][offset] or grants != selected:
                    break
                active.extend(selected)
            else:
                if active == [3, 0, 2, 1]:
                    hit("DMARB_DMA_GNT_1_CHANNEL_WALK")
                    break

    if "DMARB_DMA_GNT_1_RESET_GATE" in points:
        for start in range(len(cycles) - 2):
            a, b, release = cycles[start:start + 3]
            if (not a["in"]["rst_n"] and not b["in"]["rst_n"] and
                    a["in"]["dma_req_i"][2]["req"] and b["in"]["dma_req_i"][2]["req"] and
                    not a["out"]["dma_rsp_o"][2]["gnt"] and
                    not b["out"]["dma_rsp_o"][2]["gnt"] and
                    release["in"]["rst_n"] and release["out"]["dma_rsp_o"][2]["gnt"]):
                hit("DMARB_DMA_GNT_1_RESET_GATE")
                break

    if "DMARB_DMA_GNT_1_IDLE_FIELDS" in points:
        for start in range(len(cycles) - 3):
            window = cycles[start:start + 3]
            if not all(c["in"]["rst_n"] and not c["in"]["cfg_req_i"] and
                       not any(req["req"] for req in c["in"]["core_req_i"] +
                               c["in"]["dma_req_i"]) and
                       not any(rsp["gnt"] for rsp in c["out"]["dma_rsp_o"]) and
                       not c["out"]["sram_ce_o"] for c in window):
                continue
            config_changes = len({c["in"]["cfg_we_i"] for c in window}) == 2 and len({
                c["in"]["cfg_addr_i"] for c in window}) == 3
            dma_changes = all(
                len({c["in"]["dma_req_i"][i]["we"] for c in window}) == 2 and
                len({c["in"]["dma_req_i"][i]["addr"] for c in window}) == 3 and
                len({c["in"]["dma_req_i"][i]["wmask"] for c in window}) == 3 and
                len({c["in"]["dma_req_i"][i]["wdata"] for c in window}) == 3 and
                (window[-1]["in"]["dma_req_i"][i]["addr"],
                 window[-1]["in"]["dma_req_i"][i]["wmask"],
                 window[-1]["in"]["dma_req_i"][i]["wdata"]) == (4095, 15, (1 << 128) - 1)
                for i in range(4)
            )
            if config_changes and dma_changes and not cycles[start + 3]["out"]["sram_ce_o"]:
                hit("DMARB_DMA_GNT_1_IDLE_FIELDS")
                break

    for index, cycle in enumerate(cycles):
        inputs, outputs = cycle["in"], cycle["out"]
        if (inputs["rst_n"] and inputs["cfg_req_i"] and inputs["cfg_we_i"] and
                inputs["cfg_addr_i"] == CONTROL and inputs["cfg_wdata_i"] & 1 and
                outputs["sram_ce_o"] == 255 and outputs["sram_we_o"] == 255 and
                outputs["sram_addr_o"] == [rows - 1] * 8 and
                inputs["dma_req_i"][0]["req"] and outputs["dma_rsp_o"][0]["gnt"] and
                index + 8 < len(cycles)):
            active = all(cycles[index + offset]["in"]["dma_req_i"][0]["req"] and
                         cycles[index + offset]["out"]["dma_rsp_o"][0]["gnt"]
                         for offset in range(1, 6))
            ack = cycles[index + 1]["out"]
            probe_grant = cycles[index + 6]
            write = probe_grant["out"]
            read = cycles[index + 7]["out"]
            returned = cycles[index + 8]["out"]
            if (active and ack["cfg_ack_o"] and ack["cfg_rdata_o"] == 0 and
                    ack["dma_rsp_o"][0]["wdone"] and ack["sram_ce_o"] & 1 and
                    ack["sram_we_o"] & 1 and probe_grant["in"]["dma_req_i"][1]["req"] and
                    probe_grant["out"]["dma_rsp_o"][1]["gnt"] and write["sram_ce_o"] & 1 and
                    write["sram_we_o"] & 1 and read["sram_ce_o"] & 1 and
                    not read["sram_we_o"] & 1 and returned["dma_rsp_o"][1]["rvalid"]):
                if "DMARB_ZERO_4_REWRITE_LAST" in points:
                    hit("DMARB_ZERO_4_REWRITE_LAST")

        if (inputs["rst_n"] and inputs["cfg_req_i"] and not inputs["cfg_we_i"] and
                inputs["cfg_addr_i"] == CONTROL and outputs["sram_ce_o"] == 255 and
                outputs["sram_addr_o"] == [rows - 1] * 8 and index + 3 < len(cycles)):
            first_ack = cycles[index + 1]["out"]
            second_start = cycles[index + 2]
            second_ack = cycles[index + 3]["out"]
            if (first_ack["cfg_ack_o"] and first_ack["cfg_rdata_o"] == 1 and
                    second_start["in"]["cfg_req_i"] and
                    second_start["in"]["cfg_addr_i"] == CONTROL and
                    not second_start["out"]["cfg_ack_o"] and
                    not second_start["out"]["cfg_rdata_o"] and
                    second_ack["cfg_ack_o"] and second_ack["cfg_rdata_o"] == 0):
                if "CFG_RDATA_1_CONTROL_TRANSITION" in points:
                    hit("CFG_RDATA_1_CONTROL_TRANSITION")


@lru_cache(maxsize=1)
def _plan_points():
    points = testplan.load("ct_dm_arb")["points"]
    return tuple({name for name, point in points.items() if point.get("part") == part}
                 for part in (1, 0))


def sample_baseline(cycles, hit, baseline, params):
    """Retain the original sampler's more granular part 0 observations."""
    def planned(name):
        if name in baseline:
            hit(name)

    Sampler(cycles, planned, params["DM_ROWS"], params["STARVE_LIMIT"]).sample()


def random_trace(ports, rng):
    """Interleave read streams, contested writes and pending configuration."""
    d = Driver(ports, rng)
    rows = ports.params["DM_ROWS"]
    yield from d.cycle(reset=True)
    campaigns = []
    dma_left = 0
    config_age = 0
    cfg_target = 0
    for _ in range(6000):
        if rng.random() < 0.0015:
            yield from d.cycle(reset=True)
            campaigns.clear()
            dma_left = config_age = 0
            continue
        if len(campaigns) < 4 and rng.random() < 0.28:
            campaigns.append((rng.randrange(12), rng.randrange(8), rng.randrange(9),
                              rng.randrange(2), rng.randrange(2)))
        requests = {}
        next_campaigns = []
        for owner, bank, length, wide, write in campaigns:
            row = rng.choice((0, 5, 5, rows - 1))
            requests[owner] = Request(address(bank & ~1 if wide else bank, row), we=write,
                                      wide=wide, seq=rng.randrange(16))
            if length:
                if rng.random() < 0.27:
                    bank = (bank + 1) % 8
                next_campaigns.append((owner, bank, length - 1, wide, write ^ rng.randrange(2)))
        campaigns = next_campaigns

        if dma_left == 0 and rng.random() < 0.26:
            dma_left = rng.randrange(1, 24)
            hot_bank = rng.randrange(8)
            dma_channels = rng.sample(range(12, 16), rng.randrange(1, 5))
        if dma_left:
            dma_left -= 1
            for owner in dma_channels:
                bank = hot_bank if rng.random() < 0.75 else rng.randrange(8)
                requests[owner] = Request(address(bank, rng.choice((0, 5, rows - 1))),
                                          we=rng.randrange(2))
        cfg = None
        if d.cfg is None:
            config_age = 0
            roll = rng.random()
            if roll < 0.07:
                cfg = cfg_read(CONTROL, 0)
            elif roll < 0.11:
                cfg = cfg_write(CONTROL, rng.choice((0, 1, 1)))
            elif roll < 0.28:
                cfg_target = rng.randrange(8)
                addr = (address(cfg_target, rng.choice((0, 5, rows - 1))) << 4) | (rng.randrange(4) << 2)
                cfg = cfg_read(addr, 0) if rng.randrange(2) else cfg_write(addr, rng.getrandbits(32))
                if rng.random() < 0.7:
                    requests[12] = rd(cfg_target, rows - 1)
        elif d.cfg[2] != CONTROL:
            config_age += 1
            if rng.random() < 0.84 or config_age < ports.params["STARVE_LIMIT"]:
                requests[12] = rd(cfg_target, rng.choice((1, 5, rows - 1)))
                if rng.random() < 0.6:
                    requests[13] = rd(cfg_target ^ 1, rows - 1)
        commits = {}
        for owner, previous in (d.previous or {}).items():
            tag = (previous.seq << 2) | (owner % 3)
            if rng.random() < 0.13:
                tag ^= 1 << rng.randrange(6)
            commits[owner] = (int(rng.random() < 0.79), tag)
        yield from d.cycle(requests, commits=commits, cfg=cfg)
    yield from d.idle(rows + ports.params["STARVE_LIMIT"] + 5)
