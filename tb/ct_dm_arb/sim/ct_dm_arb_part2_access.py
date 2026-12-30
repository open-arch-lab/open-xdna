"""Core and DMA grants, macro controls, and the DMA completion pipeline."""

import random

from ct_dm_arb_part2 import Case, CONTROL, FULL, address, cfg_write, cr, cw, pattern
from ct_dm_arb_part2 import point, raw_request as rq, read, result as rsp, write, ww


@point("DMARB_ENV_CORE_1_MATCH")
def env_match():
    c = Case()
    c.beat({0: read(0, seq=5)}, "all")
    c.beat()
    c.idle(2)
    return c


@point("DMARB_ENV_CORE_1_NO_COMMIT")
def env_no_commit():
    c = Case()
    c.beat({1: read(2, seq=5)}, "all")
    c.beat(commits={1: (0, 0)}, raw={rq(1, "ctag"): 0x35})
    c.idle(2)
    return c


@point("DMARB_ENV_CORE_1_MISMATCH")
def env_mismatch():
    c = Case()
    c.beat({0: read(0, seq=5)}, "all")
    c.beat(commits={0: (1, 0x34)})
    c.idle(2)
    return c


@point("DMARB_ENV_CORE_1_WITHDRAW")
def env_withdraw():
    c = Case()
    c.beat({0: read(0)}, "all")
    c.beat(commits={0: (0, 0)}, raw={rq(0, "wide"): 1, rq(0, "addr"): address(1, 7)})
    c.idle(2)
    return c


@point("DMARB_ENV_CORE_1_CHANGE")
def env_change():
    c = Case()
    for seq, (bank, wide) in enumerate(((0, 0), (2, 1), (7, 0)), 1):
        c.beat({0: read(bank, wide=wide, seq=seq)}, "all")
    c.idle(3)
    return c


@point("DMARB_ENV_SRAM_1_RANDOM")
def env_sram():
    c = Case()
    rng = random.Random(31)
    data = {(bank, row): rng.getrandbits(128) for row in (0, 511) for bank in range(8)}
    c.load(tuple(range(8)), 0, lambda bank, row: data[bank, row])
    c.load(tuple(range(8)), 511, lambda bank, row: data[bank, row])
    c.beat({3 * pair: read(pair * 2, 0, wide=1) for pair in range(4)}, "all")
    c.beat({3 * pair: cw(pair * 2, 5, wide=1) for pair in range(4)}, "all")
    c.beat({3 * pair: read(pair * 2, 511, wide=1) for pair in range(4)}, "all",
           expect={rsp(3 * (bank // 2), "rdata", bank % 2): data[bank, 0] for bank in range(8)},
           input_expect={("sram_rdata_i", bank): data[bank, 0] for bank in range(8)})
    c.beat(raw={("sram_rdata_i", bank): rng.getrandbits(128) for bank in range(8)})
    c.beat(expect={rsp(3 * (bank // 2), "rdata", bank % 2): data[bank, 511] for bank in range(8)},
           input_expect={("sram_rdata_i", bank): data[bank, 511] for bank in range(8)})
    return c


@point("DMARB_GNT_1_ALL_CHANNELS")
def all_channels():
    for owner in range(12):
        for seq in (0, 1, 2, 4, 8, 15):
            c = Case()
            c.beat({owner: read(owner % 8, seq=seq)}, "all")
            c.beat(raw={rq(owner, "tag"): ((seq ^ 15) << 2) | owner % 3,
                        rq(owner, "addr"): address((owner + 1) % 8, 8)})
            c.idle(2)
            yield c


@point("DMARB_GNT_1_COMMIT_INDEPENDENT")
def commit_independent():
    for commit, ctag in ((0, 0x14), (1, 0x34)):
        c = Case()
        c.beat({0: read(0, seq=5)}, "all")
        c.beat(commits={0: (commit, ctag)}, raw={rq(0, "ctag"): ctag})
        c.idle(2)
        yield c


@point("DMARB_GNT_1_TWO_STAGES")
def two_stages():
    c = Case()
    c.beat({0: read(0, seq=5)}, "all")
    c.beat({0: read(7, seq=9)}, "all")
    c.beat(raw={rq(0, "tag"): 0x30})
    c.idle(2)
    return c


@point("DMARB_GNT_1_PARALLEL")
def parallel_grants():
    c = Case()
    c.beat({0: read(0), 4: read(1, seq=2), 6: read(4, wide=1, seq=3),
            11: read(7, seq=4), 3: read(0, seq=5)}, (0, 4, 6, 11))
    c.idle(3)
    return c


@point("DMARB_GNT_1_STOPPED_INPUTS")
def stopped_inputs():
    c = Case()
    for t in range(515):
        traffic = {4: read(0, seq=t % 16)}
        if t == 512:
            traffic[7] = read(1)
        c.beat(traffic, (4,) if t == 0 or t >= 513 else (),
               cfg=cfg_write(CONTROL, 1) if t == 0 else None, ack=1,
               clear=t - 2 if 2 <= t <= 513 else None)
    c.idle(3)
    return c


@point("DMARB_GNT_1_RESET_IN_FLIGHT")
def grant_reset():
    c = Case()
    c.beat({11: read(7, seq=6)}, "all")
    raw = {rq(0, "req"): 1, rq(11, "req"): 1,
           rq(0, "wide"): 0, rq(11, "wide"): 0}
    c.beat(reset=True, raw=raw)
    c.beat({0: read(0)}, "all")
    c.idle(3)
    return c


@point("DMARB_GNT_1_CFG_BLOCKS")
def cfg_blocks():
    c = Case()
    c.load((0,), 7)
    for t in range(18):
        c.beat({0: read(0, seq=t % 16)}, (0,) if t != 16 else (),
               cfg=cr(0, 7) if t == 0 else None, ack=19, ack_data=pattern(0, 7) & 0xffffffff,
               cfg_win=t == 16)
    c.idle(4)
    return c


@point("DMARB_GNT_1_IDLE_NO_REPLAY")
def grant_idle():
    c = Case()
    c.beat({1: read(0)}, "all")
    c.beat()
    for n in range(4):
        raw = {}
        for i in range(12):
            raw.update({rq(i, "tag"): (n * 4) | i % 3, rq(i, "addr"): address((i + n) % 8, n),
                        rq(i, "wide"): n % 2})
        c.beat(raw=raw)
    return c


@point("DMARB_GNT_1_LAST_TO_FIRST")
def last_first():
    c = Case()
    c.beat({11: read(7)}, "all")
    c.beat({0: read(0)}, "all")
    c.idle(3)
    return c


@point("DMARB_GNT_1_LIVE_INPUTS")
def live_grant():
    c = Case()
    c.beat({0: read(0, seq=5)}, "all")
    expected = {rsp(0, "gnt"): 1, rsp(0, "gtag"): 0x14, rsp(0, "rvalid"): 0,
                rsp(1, "gnt"): 0}
    c.beat(probes=(
        ({rq(0, "tag"): 8, rq(0, "addr"): address(7, 8), rq(1, "req"): 0}, expected),
        ({rq(0, "tag"): 12, rq(0, "addr"): address(1, 1), rq(1, "req"): 1,
          rq(1, "wide"): 0, rq(1, "addr"): address(2, 5)}, expected),
    ))
    c.idle(2)
    return c


@point("DMARB_GNT_1_IDENTICAL_REPEAT")
def identical_grant():
    c = Case()
    for _ in range(2):
        c.beat({0: read(0, seq=5)}, "all")
    c.idle(4)
    return c


@point("DMARB_ACC_1_WIDE_READ")
def wide_read():
    c = Case()
    c.beat({0: read(6, 511, wide=1)}, "all")
    expected = {"sram_ce_o": 0xC0, ("sram_addr_o", 6): 511, ("sram_addr_o", 7): 511,
                ("sram_we_o", 6): 0, ("sram_we_o", 7): 0}
    dirty = {rq(0, "req"): 1, rq(0, "wide"): 0, rq(0, "we"): 1,
             rq(0, "addr"): address(1, 5), rq(0, "wmask"): 0x50, rq(0, "wdata"): 123 << 128}
    c.beat(raw=dirty | {rq(0, "req"): 0}, probes=(
        ({rq(0, "req"): 0}, expected),
        (dirty, expected),
        (dirty | {rq(0, "req"): 0}, expected),
    ))
    c.idle(2)
    return c


@point("DMARB_ACC_1_NARROW_READ")
def narrow_read():
    c = Case()
    c.beat({1: read(2, 0)}, "all", raw={rq(1, "wmask"): 0xA5, rq(1, "wdata"): 0x7654})
    c.idle(3)
    return c


def merged(old, new, mask):
    bits = sum(0xffffffff << (32 * word) for word in range(4) if mask & (1 << word))
    return (old & ~bits) | (new & bits)


@point("DMARB_ACC_1_WIDE_WRITE")
def wide_write():
    for mask in (0, *(1 << i for i in range(8)), 255):
        c = Case()
        c.load((2, 3), 511)
        data = (pattern(2, 511) | pattern(3, 511) << 128) ^ ((1 << 256) - 1)
        c.beat({2: cw(2, 511, wide=1, mask=mask, data=data)}, "all")
        c.beat({12: read(2, 511), 13: read(3, 511)}, "all")
        c.beat()
        c.beat(expect={rsp(12, "rdata"): merged(pattern(2, 511), data & FULL, mask & 15),
                       rsp(13, "rdata"): merged(pattern(3, 511), data >> 128, mask >> 4)})
        yield c


@point("DMARB_ACC_1_NARROW_WRITE")
def narrow_write():
    c = Case()
    c.beat({2: cw(7, 511)}, "all", raw={rq(2, "wmask"): 0xf0})
    c.beat({2: cw(6, 0)}, "all", raw={rq(2, "wmask"): 0x0f})
    c.beat({12: read(7, 511), 13: read(6, 0)}, "all")
    c.beat()
    c.beat(expect={rsp(12, "rdata"): pattern(7, 511), rsp(13, "rdata"): pattern(6, 0)})
    return c


@point("DMARB_ACC_1_DMA_MASK")
def dma_mask():
    for lane in range(4):
        c = Case()
        c.load((4, 5), 5)
        data4, data5 = pattern(4, 5) ^ FULL, pattern(5, 5) ^ FULL
        m4, m5 = 1 << lane, 1 << ((lane + 1) % 4)
        c.beat({12: write(4, mask=m4, data=data4), 13: write(5, mask=m5, data=data5)}, "all")
        raw = {rq(i, "addr"): address(7, 81) for i in (12, 13)}
        raw.update({rq(i, "we"): 0 for i in (12, 13)})
        raw.update({rq(0, "wmask"): 0xff, rq(0, "wdata"): pattern(0, 1)})
        c.beat(raw=raw)
        c.beat({12: read(4), 13: read(5)}, "all")
        c.beat()
        c.beat(expect={rsp(12, "rdata"): merged(pattern(4, 5), data4, m4),
                       rsp(13, "rdata"): merged(pattern(5, 5), data5, m5)})
        yield c


@point("DMARB_ACC_1_DMA_ZERO_MASK")
def zero_mask():
    c = Case()
    c.load((7,), 511)
    c.beat({15: write(7, 511, mask=0, data=0xffffffff)}, "all")
    c.beat({15: read(7, 511)}, "all")
    c.beat()
    c.beat(expect={rsp(15, "rdata"): pattern(7, 511)})
    return c


@point("DMARB_ACC_1_STOP_DRAIN")
def stop_drain():
    c = Case()
    c.load((7,), 5)
    c.beat({2: cw(0), 13: read(7)}, "all", cfg=cfg_write(CONTROL, 1), ack=1)
    for t in range(1, 514):
        traffic = {2: read(2, t), 13: write(4, t)} if t <= 3 else {}
        c.beat(traffic, clear=t - 2 if t >= 2 else None,
               expect={rsp(13, "rdata"): pattern(7, 5)} if t == 2 else None)
    c.dma_probe(0, 5, 0)
    return c


@point("DMARB_ACC_1_CONTROL_IDLE_PINS")
def macro_idle():
    c = Case()
    for n in range(4):
        c.beat(raw={"cfg_we_i": n & 1, "cfg_wdata_i": n + 1,
                    rq(0, "addr"): address(n, 5), rq(0, "wide"): 1, rq(0, "we"): 1,
                    rq(12, "addr"): address(7 - n, 6), rq(12, "we"): 1,
                    rq(0, "wmask"): 0xA5, rq(12, "wmask"): 0xA})
    return c


@point("DMARB_ACC_1_RESET_WIDE")
def reset_wide():
    c = Case()
    c.load((2, 3), 511)
    c.load((6,), 5)
    c.beat({12: read(6)}, "all")
    c.beat({2: cw(2, 511, wide=1, mask=0xA5, data=0x1234)}, "all")
    c.beat(reset=True, raw={rq(2, "commit"): 1, rq(2, "ctag"): 6},
           expect={rsp(12, "rdata"): pattern(6, 5)})
    c.dma_probe(2, 511, pattern(2, 511))
    c.dma_probe(3, 511, pattern(3, 511))
    return c


@point("DMARB_ACC_1_CFG_CONTENTION")
def cfg_contention():
    c = Case()
    c.beat({0: read(0), 13: write(6)}, "all", cfg=ww(1), ack=3, cfg_win=True)
    c.beat({2: cw(1, 6)}, "all")
    c.idle(3)
    c.beat(cfg=cr(1), ack=3, ack_data=0xABCD0123, cfg_win=True)
    c.idle(4)
    return c


def narrow_half(parity):
    for bank in range(parity, 8, 2):
        for lane in range(4):
            c = Case()
            c.load((bank,), 5)
            data, mask = pattern(bank, 5) ^ FULL, 1 << lane
            shift = (1 - parity) * 4
            c.beat({2: cw(bank, mask=mask, data=data)}, "all",
                   raw={rq(2, "wmask"): (mask << (4 * parity)) | ((15 ^ mask) << shift),
                        rq(2, "wdata"): (data << (128 * parity)) | (pattern(bank ^ 1, 5) << (128 * (1 - parity)))})
            c.dma_probe(bank, 5, merged(pattern(bank, 5), data, mask))
            yield c


point("DMARB_ACC_2_EVEN")(lambda: narrow_half(0))
point("DMARB_ACC_2_ODD")(lambda: narrow_half(1))


@point("DMARB_ACC_3_NO_COMMIT")
def cancel_write():
    c = Case()
    c.load((0, 1, 7), 5)
    c.beat({2: cw(0, wide=1, data=0xDEADBEEF), 12: write(7, data=0xAA55)}, "all")
    c.beat(commits={2: (0, 6)}, raw={rq(2, "ctag"): 6})
    for bank, value in ((0, pattern(0, 5)), (1, pattern(1, 5)), (7, 0xAA55)):
        c.dma_probe(bank, 5, value)
    return c


@point("DMARB_ACC_3_SUBCYCLE_COMMIT")
def live_commit():
    c = Case()
    c.beat({0: cw(0, seq=5), 12: write(1)}, "all")
    locked = {rsp(0, "gnt"): 1, rsp(0, "gtag"): 0x14, ("sram_addr_o", 1): 5,
              ("sram_wmask_o", 1): 15}
    c.beat(probes=(
        ({rq(0, "commit"): 0, rq(0, "ctag"): 0x14}, locked | {"sram_ce_o": 2}),
        ({rq(0, "commit"): 1, rq(0, "ctag"): 0x34}, locked | {"sram_ce_o": 2}),
        ({rq(0, "commit"): 1, rq(0, "ctag"): 0x14}, locked | {"sram_ce_o": 3,
         ("sram_addr_o", 0): 5, ("sram_wmask_o", 0): 15}),
    ))
    c.dma_probe(0, 5, pattern(0, 5))
    c.dma_probe(1, 5, pattern(1, 5))
    return c


@point("DMARB_ACC_4_TAG_COMPARE")
def tag_compare():
    for bit in range(6):
        c = Case()
        c.load((0,), 5)
        c.beat({2: cw(0, seq=5, data=0x123456)}, "all")
        c.beat(commits={2: (1, 0x16 ^ (1 << bit))})
        c.dma_probe(0, 5, pattern(0, 5))
        yield c


@point("DMARB_ACC_4_CANCEL_AND_REUSE")
def cancel_and_reuse():
    c = Case()
    c.load((4, 5), 5)
    c.beat({0: read(0, seq=5)}, "all")
    c.beat({0: read(4, wide=1, seq=9)}, "all", commits={0: (1, 0x24)})
    c.beat()
    c.beat(expect={rsp(0, "rdata", 0): pattern(4, 5), rsp(0, "rdata", 1): pattern(5, 5)})
    return c


@point("DMARB_WDONE_1_WRITE_STREAM")
def write_stream():
    for owner in range(12, 16):
        c = Case()
        for t, bank in enumerate((0, 3, 0, 7)):
            c.beat({owner: write(bank, t) if t < 3 else read(bank, t)}, "all")
        c.idle(3)
        yield c


@point("DMARB_WDONE_1_DENIED_WRITE")
def denied_write():
    c = Case()
    c.beat({2: cw(0, data=0xACE), 12: write(0, data=0xBEE)}, (2,))
    c.beat({12: write(0, data=0xBEE)}, "all")
    c.dma_probe(0, 5, 0xBEE)
    return c


@point("DMARB_WDONE_1_INDEPENDENT")
def independent_done():
    c = Case()
    c.beat({12: write(0), 14: read(2), 15: write(7)}, "all")
    c.beat({13: write(1)}, "all")
    c.idle(3)
    return c


@point("DMARB_WDONE_1_ZERO_BOUNDARIES")
def done_zero():
    c = Case()
    for t in range(514):
        c.beat({12: write(0)}, (12,) if t in (0, 513) else (),
               cfg=cfg_write(CONTROL, 1) if t == 0 else None, ack=1,
               clear=t - 2 if 2 <= t <= 513 else None)
    c.dma_probe(0, 5, pattern(0, 5))
    return c


@point("DMARB_WDONE_1_CFG_WRITES")
def done_cfg():
    c = Case()
    c.beat({12: read(0)}, "all", cfg=ww(1), ack=3, cfg_win=True)
    c.idle(2)
    c.beat({13: write(3)}, "all")
    c.idle(2)
    return c


@point("DMARB_WDONE_1_RESET_EDGE")
def done_reset():
    c = Case()
    c.beat({15: write(7)}, "all")
    c.beat(reset=True, raw={rq(15, "req"): 1, rq(15, "we"): 1})
    c.beat(reset=True)
    c.beat({15: write(7, 6)}, "all")
    c.dma_probe(7, 6, pattern(7, 6))
    return c


@point("DMARB_WDONE_1_READ_BEFORE_WRITE")
def read_before_write():
    c = Case()
    c.load((0,), 5)
    c.beat({12: read(0)}, "all")
    c.beat({12: write(0, data=0x1122)}, "all")
    c.beat({0: read(0), 12: read(0, 6)}, (0,),
           expect={rsp(12, "rdata"): pattern(0, 5)})
    c.beat()
    c.beat(expect={rsp(0, "rdata", 0): 0x1122})
    return c


@point("DMARB_WDONE_1_DMA_WRITE_WITHDRAWN")
def withdraw_write():
    c = Case()
    c.beat({13: write(0)}, "all")
    c.beat(raw={rq(13, "we"): 0, rq(13, "addr"): address(7, 5)})
    c.dma_probe(0, 5, pattern(0, 5))
    return c


@point("DMARB_WDONE_1_HIGH_BIT")
def done_high_bit():
    c = Case()
    for writers in ((15,), (12, 14)):
        c.beat({i: (write if i in writers else read)(2 * (i - 12)) for i in range(12, 16)}, "all")
    c.idle(3)
    return c


@point("DMARB_WDONE_1_QUIET_NO_WRITE")
def done_quiet():
    c = Case()
    noisy = {rq(i, "we"): 1 for i in range(12, 16)}
    noisy.update({rq(i, "wmask"): 15 for i in range(12, 16)})
    for _ in range(3):
        c.beat(raw=noisy)
    for n in range(2):
        c.beat({14: read(0, n)}, "all", raw=noisy | {rq(14, "we"): 0})
    c.idle(3)
    return c


@point("DMARB_WDONE_1_FIRST_RELEASE_WRITE")
def done_release():
    c = Case()
    c.beat(cfg=cfg_write(CONTROL, 1), ack=1)
    for t in range(1, 514):
        requests = {15: write(7, data=0xAA)} if t == 512 else {12: write(7, data=0xBB)} if t == 513 else {}
        c.beat(requests, (12,) if t == 513 else (), clear=t - 2 if t >= 2 else None)
    c.dma_probe(7, 5, 0xBB)
    return c


@point("DMARB_WDONE_1_RESET_ACK_READ")
def done_reset_ack_read():
    c = Case()
    c.load((0, 4, 7), 5)
    c.beat(cfg=cr(0, word=2), ack=3, ack_data=(pattern(0, 5) >> 64) & 0xffffffff,
           cfg_win=True)
    c.beat({0: read(4, seq=5)}, "all")
    c.beat({15: write(7, data=0x123456)}, "all")
    c.beat(reset=True, reset_cfg={"cfg_req_i": 0},
           expect={rsp(0, "rdata", 0): pattern(4, 5)})
    c.dma_probe(7, 5, pattern(7, 5))
    return c
