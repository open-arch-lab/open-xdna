"""Throughput, round-robin rotation, and bounded configuration latency."""

from ct_dm_arb_part2 import Case, address, cr, cw, pattern, point
from ct_dm_arb_part2 import raw_request as rq, read, result as rsp, write, ww
from ct_dm_arb_part2_config import CONTROL_READ, NO_ZERO, cfg_data, data_word
from ct_dm_arb_part2_config import force_timeline, sweep


@point("DMARB_FULL_RATE_1_EACH_CORE")
def each_core():
    for owner in range(12):
        c = Case()
        for t in range(4):
            bank = t * 2 + int(t % 2 == 0)
            request = read(bank, t, seq=t) if t % 2 == 0 else cw(bank, t, wide=1, seq=t)
            c.beat({owner: request}, "all")
        c.idle(3)
        yield c


@point("DMARB_FULL_RATE_1_EACH_DMA")
def each_dma():
    for owner in range(12, 16):
        c = Case()
        for t in range(4):
            maker = write if t in (0, 3) else read
            c.beat({owner: maker(owner - 12, t)}, "all")
        c.idle(3)
        yield c


@point("DMARB_FULL_RATE_1_CANCEL_NO_BUBBLE")
def cancel_no_bubble():
    c = Case()
    c.load((0,), 6)
    c.beat({0: read(0)}, "all")
    c.beat({0: read(0, 6, seq=2)}, "all", commits={0: (0, 0)})
    c.beat()
    c.beat(expect={rsp(0, "rdata", 0): pattern(0, 6)})
    c.idle()
    return c


@point("DMARB_FULL_RATE_1_OTHER_LOGICAL_BANKS")
def separate_pairs():
    c = Case()
    for t in range(3):
        c.beat({0: read(0, t, wide=1, seq=t), 3: read(3, t, seq=t),
                12: read(4, t), 13: read(7, t)}, "all")
    c.idle(3)
    return c


@point("DMARB_FULL_RATE_1_RESTART")
def restart():
    c = Case()
    sweep(c, last=516, traffic=lambda t: {0: read(0, seq=t % 16)},
          wins=lambda t: (0,) if t == 0 or t >= 513 else ())
    c.beat(reset=True)
    for t in range(3):
        c.beat({0: read(0, t, seq=t)}, "all")
    c.idle(3)
    return c


@point("DMARB_FULL_RATE_1_LOOKAHEAD")
def lookahead():
    c = Case()
    c.load((0,), 5)
    c.beat({12: read(0)}, "all")
    c.beat({12: write(0, data=0xACE5)}, "all")
    c.beat({12: read(0)}, "all", expect={rsp(12, "rdata"): pattern(0, 5)})
    c.beat({12: read(0)}, "all")
    c.beat(expect={rsp(12, "rdata"): 0xACE5})
    c.beat(expect={rsp(12, "rdata"): 0xACE5})
    c.idle()
    return c


@point("DMARB_FULL_RATE_1_CONTROL_TRAFFIC")
def control_traffic():
    c = Case()
    c.load((1,), 5)
    for t in range(8):
        cfg = {0: CONTROL_READ, 2: NO_ZERO, 4: cr(1)}.get(t)
        traffic = {12: read(0)} if t < 6 else {}
        c.beat(traffic, "all", cfg=cfg, ack=3 if t == 4 else 1,
               cfg_win=t == 4, ack_data=data_word(1, 5, 0) if t == 4 else 0)
    c.idle(2)
    return c


@point("DMARB_FULL_RATE_1_WIDE_WRAP")
def wide_wrap():
    c = Case()
    c.load((6, 7), 511)
    c.load((0, 1), 0)
    targets = ((6, 511), (0, 0), (6, 511))
    for t in range(5):
        traffic = {11: read(*targets[t], wide=1, seq=t)} if t < 3 else {}
        expected = {}
        if t >= 2:
            bank, row = targets[t - 2]
            expected = {rsp(11, "rdata", i): pattern(bank + i, row) for i in range(2)}
        c.beat(traffic, "all", expect=expected)
    c.idle()
    return c


@point("DMARB_FULL_RATE_1_RESET_DMA")
def reset_dma():
    c = Case()
    for t in range(2):
        raw = {rq(i, "req"): int(i == 15) for i in range(16)}
        raw.update({rq(15, "addr"): address(7, t), rq(15, "we"): 0})
        c.beat(reset=True, raw=raw)
    for t in range(3):
        c.beat({15: read(7, t + 2)}, "all")
    c.idle(3)
    return c


@point("DMARB_FULL_RATE_1_IDENTICAL_STREAM")
def identical_stream():
    c = Case()
    for _ in range(5):
        c.beat({13: write(7, 511)}, "all")
    c.dma_probe(7, 511, pattern(7, 511))
    return c


@point("DMARB_FULL_RATE_1_ALL_BANKS")
def all_banks():
    c = Case()
    for t, bank in enumerate((*range(8), 6, 4, 2, 0)):
        c.beat({4: read(bank, t, wide=int(t >= 8), seq=t)}, "all")
    c.idle(3)
    return c


def contenders(bank=0, row=5):
    return {i: read(bank, row, seq=i // 3) for i in range(16)}


@point("DMARB_FAIR_1_ALL_CONTEND")
def fair_all():
    c = Case()
    for t in range(33):
        c.beat(contenders(), (t % 16,))
    c.idle(3)
    return c


@point("DMARB_FAIR_1_VOID_RETRY")
def fair_retry():
    for void in ((0, 0), (1, 0x04)):
        c = Case()
        for t, winner in enumerate((0, *range(16), 0)):
            c.beat(contenders(), (winner,), commits={0: void} if t == 1 else None)
        c.idle(3)
        yield c


@point("DMARB_FAIR_1_FREEZE_RESUME")
def fair_freeze():
    c = Case()
    for t in range(3):
        c.beat(contenders(), (t,))
    sweep(c, last=526, traffic=lambda _: contenders(),
          wins=lambda z: (3,) if z == 0 else ((z - 513 + 4) % 16,) if z >= 513 else ())
    c.idle(3)
    return c


@point("DMARB_FAIR_1_DYNAMIC_CONTENDERS")
def fair_dynamic():
    c = Case()
    for rival, winner in zip((0, 4, 13, 0), (0, 4, 13, 14)):
        c.beat({14: read(0), rival: read(0)}, (winner,))
    c.idle(3)
    return c


@point("DMARB_FAIR_1_RESET_ROTATION")
def fair_reset():
    c = Case()
    for t in range(5):
        c.beat(contenders(), (t,))
    c.beat(reset=True, raw={rq(i, "req"): 1 for i in range(16)} |
           {rq(i, "wide"): 0 for i in range(12)})
    for t in range(4):
        c.beat(contenders(), (t,))
    c.idle(3)
    return c


@point("DMARB_FAIR_1_WRAP_WITH_LATE_ARRIVAL")
def fair_wrap():
    c = Case()
    c.beat({14: read(0)}, "all")
    traffic = {0: read(0), 15: read(0)}
    for t, winner in enumerate((15, 0, 1)):
        c.beat(traffic | ({1: read(0)} if t else {}), (winner,))
    c.idle(3)
    return c


@point("DMARB_FAIR_2_WIDE_COMPETES_WITH_TWO")
def fair_wide():
    c = Case()
    traffic = {0: read(0), 1: read(0, wide=1), 12: read(1)}
    for winners in ((0, 12), (1,), (0, 12)) * 2:
        c.beat(traffic, winners)
    c.idle(3)
    return c


@point("DMARB_FAIR_2_FORCE_NO_TURN")
def fair_force():
    c = Case()
    c.load((0,), 6)
    for t in range(16):
        c.beat({12: read(0)}, "all", cfg=cr(0, 6) if t == 0 else None, ack=19,
               ack_data=data_word(0, 6, 0))
    traffic = {0: read(0, wide=1), 3: read(0, wide=1), 13: read(1)}
    for t, winners in enumerate(((13,), (13,), (0,), (3,)), 16):
        c.beat(traffic, winners, cfg_win=t == 16)
    c.idle(3)
    return c


@point("DMARB_FAIR_2_INDEPENDENT_PAIR_ROTATION")
def fair_independent():
    c = Case()
    traffic = {0: read(0), 3: read(0), 12: read(0), 1: read(2), 4: read(2), 14: read(2)}
    for pair in ((0, 1), (3, 4), (12, 14), (0, 1), (3, 4), (12, 14), (0, 1)):
        c.beat(traffic, pair)
    c.idle(3)
    return c


@point("DMARB_FAIR_2_CANCELED_FILLER")
def fair_cancel_filler():
    c = Case()
    traffic = {0: read(0), 1: read(0, wide=1), 2: read(1)}
    c.beat(traffic, (0, 2))
    c.beat(traffic, (1,), commits={2: (0, 0)})
    c.idle(3)
    return c


@point("DMARB_FAIR_2_FILLER_KEEPS_TURN")
def fair_filler_reuse():
    c = Case()
    traffic = {0: read(0), 1: read(0, wide=1), 3: read(1), 12: read(0)}
    for winners in ((0, 3), (1,), (3, 12), (12, 3), (0, 3), (1,)):
        c.beat(traffic, winners)
    c.idle(3)
    return c


def all_bound(*, next_cfg=False, write_cfg=False):
    c = Case()
    for bank, row in ((0, 511), (7, 511)):
        c.load((bank,), row)
    cfg = ww(0, 511, 3) if write_cfg else cr(0, 511, 3)
    for t in range(20 if next_cfg else 21):
        winners = (t % 16,) if t < 16 else ((t - 17) % 16,) if t > 16 else ()
        c.beat(contenders(), winners, cfg=cfg if t == 0 else None, ack=19, cfg_win=t == 16,
               ack_data=0 if write_cfg else data_word(0, 511, 3))
    if next_cfg:
        cfg_data(c, cr(7, 511), data_word(7, 511, 0))
    if write_cfg:
        c.dma_probe(0, 511, (pattern(0, 511) & ((1 << 96) - 1)) | (0xABCD0123 << 96))
    c.idle(3)
    return c


point("DMARB_CFG_BOUND_1_ALL_CONTEND")(all_bound)
point("DMARB_CFG_BOUND_1_AFTER_BOUND_NEXT")(lambda: all_bound(next_cfg=True))
point("DMARB_CFG_BOUND_1_WRITES_TOO")(lambda: all_bound(write_cfg=True))


@point("DMARB_CFG_BOUND_1_COUNT_ONLY_BEFORE_GRANT")
def bound_stop():
    c = Case()
    sweep(c, last=535, commands={2: (cr(0, 6), 530, 0)},
          traffic=lambda t: contenders() if t >= 513 else {},
          wins=lambda t: ((t - 513) % 16,) if 513 <= t < 529 else
          ((t - 530) % 16,) if t >= 530 else (), cfg_wins=(529,))
    c.idle(3)
    return c


@point("DMARB_CFG_BOUND_1_EARLY_HOLE")
def bound_hole():
    for hole in (1, 15):
        c = Case()
        c.load((0,), 6)
        for t in range(hole + 5):
            if t == hole:
                traffic, winners = contenders(2), (0,)
            else:
                traffic = contenders()
                winners = ((t if t < hole else t - 1) % 16,)
            c.beat(traffic, winners, cfg=cr(0, 6) if t == 0 else None, ack=hole + 3,
                   ack_data=data_word(0, 6, 0), cfg_win=t == hole)
        c.idle(3)
        yield c


@point("DMARB_CFG_BOUND_1_FORCED_WITH_EXECUTION")
def bound_overlap():
    c = Case()
    word = 0xBEE5F005
    for t in range(21):
        d0 = write(0, data=word << 64 if t == 15 else 0x7788)
        traffic = {12: d0}
        if t == 16:
            traffic[13] = read(1)
        c.beat(traffic, (13,) if t == 16 else (12,), cfg=cr(0, 5, 2) if t == 0 else None,
               ack=19, ack_data=word, cfg_win=t == 16)
    c.idle(3)
    return c


@point("DMARB_CFG_BOUND_1_NOT_EXTENDED_BY_PEERS")
def bound_peers():
    c = Case()
    c.load((7,), 6)
    for t in range(20):
        traffic = {15: read(7)}
        for b in range(3):
            if t and (t + b) % 4:
                traffic[3 * b] = read(b * 2, t, wide=(t + b) % 2)
        chosen = tuple(owner for owner in traffic if t != 16 or owner != 15)
        c.beat(traffic, chosen, cfg=cr(7, 6) if t == 0 else None,
               ack=19, ack_data=data_word(7, 6, 0), cfg_win=t == 16)
    c.idle(3)
    return c


@point("DMARB_CFG_BOUND_1_IDLE_MINIMUM")
def bound_idle():
    c = Case()
    c.load((5,), 5)
    for t in range(20):
        c.beat(raw={"cfg_addr_i": address(t % 8, t) << 4})
    cfg_data(c, cr(5), data_word(5, 5, 0))
    c.idle(2)
    return c


@point("DMARB_CFG_BOUND_1_RESET_REBASE")
def bound_reset():
    return force_timeline(
        {0: (cr(0, 6), None, 0), 9: (cr(7, 6), 19, data_word(7, 6, 0))},
        lambda t: {12: read(0)} if t < 8 else {15: read(7)} if t > 8 else {},
        lambda t: (12,) if t < 8 else (15,) if t not in (8, 25) else (),
        32, loads=((7, 6),), reset_beats=(8,), grants=(25,))


@point("DMARB_CFG_BOUND_1_CORE_VOID")
def bound_void():
    return force_timeline({0: (cr(0, 6), 19, data_word(0, 6, 0))},
                          lambda t: {0: read(0, seq=t % 16)} if t <= 16 else {},
                          lambda t: (0,) if t < 16 else (), 21,
                          loads=((0, 6),), grants=(16,), voids={8: {0: (0, 0)}})


@point("DMARB_CFG_BOUND_1_BANK_WALK")
def bound_bank_walk():
    for bank in range(8):
        word = bank % 4
        yield force_timeline(
            {0: (cr(bank, 6, word), 19, data_word(bank, 6, word))},
            lambda t: {12: read(bank)} if t <= 17 else {},
            lambda t: (12,) if t <= 17 and t != 16 else (),
            20, loads=((bank, 6),), grants=(16,))
