"""Configuration ownership, countdown, and clear boundary traces."""

from ct_dm_arb_part2 import Case, CONTROL, WORD, address, cfg_read, cfg_write
from ct_dm_arb_part2 import cr, pattern, point, raw_request as rq, read, result as rsp, write, ww

CONTROL_READ = cfg_read(CONTROL, 0)
ZERO = cfg_write(CONTROL, 1)
NO_ZERO = cfg_write(CONTROL, 0)


def config_pins(cfg):
    return dict(zip(("cfg_req_i", "cfg_we_i", "cfg_addr_i", "cfg_wdata_i"), cfg))


def control(c, cfg=CONTROL_READ, data=0, traffic=None):
    c.beat(traffic, "all", cfg=cfg, ack=1, ack_data=data)
    c.beat(traffic, "all")


def data_word(bank, row, word):
    return (pattern(bank, row) >> (32 * word)) & WORD


def cfg_data(c, cfg, data=0):
    c.beat(cfg=cfg, ack=3, ack_data=data, cfg_win=True)
    c.idle(3)


def sweep(c, last=515, commands=None, traffic=None, wins=None, cfg_wins=()):
    commands = commands or {}
    for t in range(last + 1):
        cfg, latency, data = commands.get(t, (None, None, 0))
        if t == 0:
            cfg, latency, data = ZERO, 1, 0
        c.beat(traffic(t) if traffic is not None else None, wins(t) if wins is not None else (),
               cfg=cfg, ack=latency, ack_data=data, cfg_win=t in cfg_wins,
               clear=t - 2 if 2 <= t <= 513 else None)


def force_timeline(configs, requests, awards, length, *, loads=(), reset_beats=(), grants=(), voids=None):
    c = Case()
    for bank, row in loads:
        c.load((bank,), row)
    for t in range(length):
        cfg, ack, data = configs.get(t, (None, None, 0))
        c.beat(requests(t), awards(t), cfg=cfg, ack=ack, ack_data=data, cfg_win=t in grants,
               reset=t in reset_beats, reset_cfg=config_pins((0, 0, 0, 0)) if t in reset_beats else None,
               commits=(voids or {}).get(t))
    c.idle(3)
    return c


@point("DMARB_FORCE_1_THRESHOLD")
def threshold():
    return force_timeline({0: (cr(0, 6), 19, data_word(0, 6, 0))},
                          lambda t: {12: read(0)} if t <= 20 else {},
                          lambda t: (12,) if t <= 20 and t != 16 else (),
                          22, loads=((0, 6),), grants=(16,))


@point("DMARB_FORCE_1_NATURAL_LATE")
def natural_late():
    c = force_timeline({0: (ww(0, 6, 3), 18, 0)},
                       lambda t: {12: read(0)} if t != 15 else {},
                       lambda t: (12,) if t != 15 else (), 21, grants=(15,))
    cfg_data(c, cr(0, 6, 3), 0xABCD0123)
    return c


@point("DMARB_FORCE_1_WAIT_DURING_ZERO")
def wait_zero():
    for accepted in (2, 256, 512, 513):
        c = Case()
        sweep(c, last=535, commands={accepted: (cr(0, 6), 532 - accepted, 0)},
              traffic=lambda t: {12: read(0)} if t else {},
              wins=lambda t: (12,) if t >= 513 and t != 529 else (), cfg_wins=(529,))
        c.idle(3)
        yield c


@point("DMARB_FORCE_1_FORCE_CLEARS")
def force_twice():
    return force_timeline({0: (cr(0, 6), 19, data_word(0, 6, 0)),
                           20: (cr(0, 6, 1), 19, data_word(0, 6, 1))},
                          lambda _: {12: read(0)}, lambda t: () if t in (16, 36) else (12,),
                          41, loads=((0, 6),), grants=(16, 36))


@point("DMARB_FORCE_1_ABORT_COUNT")
def abort_count():
    return force_timeline({0: (cr(0, 7), None, 0), 17: (cr(0, 6), 19, data_word(0, 6, 0))},
                          lambda t: {12: read(0)} if t != 16 else {},
                          lambda t: () if t in (16, 33) else (12,), 39,
                          loads=((0, 6),), reset_beats=(16,), grants=(33,))


@point("DMARB_FORCE_1_IDLE_BETWEEN")
def idle_between():
    c = Case()
    c.load((0,), 6)
    for t in range(50):
        cfg = cr(0, 6) if t in (0, 29) else None
        c.beat({12: read(0)} if t != 5 else {}, (12,) if t not in (5, 45) else (),
               cfg=cfg, ack=8 if t == 0 else 19, ack_data=data_word(0, 6, 0),
               cfg_win=t in (5, 45),
               raw={"cfg_addr_i": cr(0, 6)[2]} if 9 <= t <= 28 else None)
    c.idle(3)
    return c


@point("DMARB_FORCE_1_COUNTER_BANK_HANDOFF")
def force_handoff():
    c = force_timeline(
        {0: (cr(0, 6), 19, data_word(0, 6, 0)), 20: (ww(7, 9, 1), 19, 0)},
        lambda t: {12: read(0)} | ({15: read(7)} if t >= 20 else {}),
        lambda t: (12, 15) if t >= 20 and t != 36 else (12,) if t != 16 else (),
        42, loads=((0, 6),), grants=(16, 36))
    cfg_data(c, cr(7, 9, 1), 0xABCD0123)
    return c


@point("DMARB_FORCE_1_AFTER_NATURAL_WIN")
def force_after_natural():
    return force_timeline({0: (cr(0, 6), 18, data_word(0, 6, 0)),
                           19: (cr(0, 6, 1), 19, data_word(0, 6, 1))},
                          lambda t: {12: read(0)} if t != 15 else {},
                          lambda t: (12,) if t not in (15, 35) else (),
                          40, loads=((0, 6),), grants=(15, 35))


@point("DMARB_FORCE_2_NARROW")
def force_narrow():
    return force_timeline({0: (cr(1, 6), 19, data_word(1, 6, 0))},
                          lambda t: {12: read(1)} if t < 16 else
                          {12: read(1), 0: read(0, wide=1), 2: read(0), 13: read(0, 7)} if t == 16 else {},
                          lambda t: (12,) if t < 16 else (13,) if t == 16 else (),
                          20, loads=((1, 6),), grants=(16,))


@point("DMARB_FORCE_2_WIDE_ONLY")
def force_wide():
    return force_timeline({0: (cr(0, 6), 19, data_word(0, 6, 0))},
                          lambda t: {12: read(0)} if t < 16 else
                          {0: read(0, wide=1, seq=t % 16)} if t < 18 else {},
                          lambda t: (12,) if t < 16 else (0,) if t == 17 else (),
                          20, loads=((0, 6),), grants=(16,))


@point("DMARB_FORCE_2_CANCELLED_BLOCKER")
def force_void():
    return force_timeline({0: (cr(0, 6), 19, data_word(0, 6, 0))},
                          lambda t: {0: read(0)} if t < 16 else
                          {0: read(0), 12: read(1)} if t == 16 else {},
                          lambda t: (0,) if t < 16 else (12,) if t == 16 else (),
                          20, loads=((0, 6),), grants=(16,),
                          voids={t: {0: (0, 0)} for t in range(1, 18)})


@point("DMARB_FORCE_3_PARALLEL")
def force_parallel():
    return force_timeline({0: (cr(4, 6), 19, data_word(4, 6, 0))},
                          lambda t: {14: read(4)} if t < 16 else
                          {14: read(4), 0: read(0, wide=1), 3: read(2), 4: read(3), 15: read(7)}
                          if t == 16 else {},
                          lambda t: (14,) if t < 16 else (0, 3, 4, 15) if t == 16 else (),
                          20, loads=((4, 6),), grants=(16,))


@point("DMARB_CFG_REG_1_BEFORE")
def reg_before():
    c = Case()
    control(c, traffic={12: read(4)})
    c.beat({12: read(4)}, "all")
    c.idle(3)
    return c


@point("DMARB_CFG_REG_1_DURING")
def reg_during():
    for t in (2, 256):
        c = Case()
        sweep(c, commands={t: (CONTROL_READ, 1, 1)})
        yield c


@point("DMARB_CFG_REG_1_AFTER")
def reg_after():
    c = Case()
    sweep(c, commands={514: (CONTROL_READ, 1, 0)},
          traffic=lambda _: {12: read(0)}, wins=lambda t: (12,) if t == 0 or t >= 513 else ())
    c.idle(3)
    return c


@point("DMARB_CFG_REG_1_CROSS_REGION")
def cross_region():
    c = Case()
    c.load((1, 6), 5)
    cfg_data(c, cr(1, word=2), data_word(1, 5, 2))
    control(c)
    cfg_data(c, cr(6, word=3), data_word(6, 5, 3))
    c.idle(2)
    return c


@point("DMARB_CFG_REG_1_LAST_NO_RESTART")
def last_no_restart():
    c = Case()
    sweep(c, last=519, commands={513: (ZERO, 1, 0), 515: (CONTROL_READ, 1, 0)},
          traffic=lambda _: {12: read(0)}, wins=lambda t: (12,) if t == 0 or t >= 513 else ())
    c.idle(3)
    return c


@point("DMARB_CFG_REG_2_WRITE_ZERO_IDLE")
def write_zero_idle():
    c = Case()
    c.beat({12: write(0, mask=1, data=0x2314)}, "all", cfg=NO_ZERO, ack=1)
    for t in range(1, 5):
        c.beat({12: read(0, 6)}, "all", cfg=CONTROL_READ if t == 2 else None, ack=1)
    c.beat(cfg=cr(0), ack=3, ack_data=0x2314, cfg_win=True)
    c.idle(4)
    return c


@point("DMARB_CFG_REG_2_WRITE_ZERO_BUSY")
def write_zero_busy():
    for t in (2, 256, 512, 513):
        c = Case()
        sweep(c, last=518, commands={t: (NO_ZERO, 1, 0), t + 2: (CONTROL_READ, 1, int(t + 2 <= 513))},
              traffic=lambda _: {12: read(0)}, wins=lambda beat: (12,) if beat == 0 or beat >= 513 else ())
        c.idle(3)
        yield c


@point("DMARB_CFG_REG_2_RESET_START")
def reg_reset_start():
    c = Case()
    for _ in range(2):
        c.beat(reset=True, reset_cfg=config_pins(ZERO))
    c.beat({12: read(0)}, "all")
    control(c, traffic={12: read(0)})
    c.idle(3)
    return c


@point("DMARB_CFG_REG_2_CONTROL_ISOLATION")
def reg_isolation():
    c = Case()
    c.beat({0: read(0, wide=1), 14: read(7)}, "all", cfg=NO_ZERO, ack=1)
    c.beat(expect={"conf_o": 0})
    c.idle(2)
    return c


@point("DMARB_CFG_REG_2_ADDRESS_ALIAS")
def address_alias():
    c = Case()
    for t in range(6):
        c.beat({12: read(0)}, "all", cfg=cfg_write(0x06010, 1) if t == 0 else
               CONTROL_READ if t == 4 else None, ack=3 if t == 0 else 1, cfg_win=t == 0)
    cfg_data(c, cr(3, 256), 1)
    c.idle(2)
    return c


def blocked_config(block, *, cfg=None, bank=0, drop=None, post=2, blocker=12):
    c = Case()
    c.load((bank,), 6)
    cfg = cfg if cfg is not None else cr(bank, 6)
    grant = block if drop is None else drop
    for t in range(grant + 4 + post):
        active = t < block
        c.beat({blocker: read(bank)} if active else {}, (blocker,) if active and t != grant else (),
               cfg=cfg if t == 0 else None, ack=grant + 3,
               ack_data=0 if cfg[1] else data_word(bank, 6, 0), cfg_win=t == grant)
    return c


point("CFG_ENV_HOLD_1_WAIT")(lambda: blocked_config(4))


@point("CFG_ENV_HOLD_1_ACK")
def hold_ack():
    c = Case()
    control(c)
    c.beat(raw=config_pins((0, 1, 0x0120, 0xA5A5)))
    c.idle()
    return c


@point("CFG_ENV_HOLD_2_RESET_ACK")
def hold_reset_ack():
    c = Case()
    c.beat(cfg=CONTROL_READ, ack=1)
    c.beat(reset=True, reset_cfg=config_pins((0, 1, 0x0120, 0xA5A5)))
    c.idle(2)
    return c


@point("CFG_ACK_1_IDLE_DISTURBANCE")
def ack_idle():
    c = Case()
    for t in range(8):
        c.beat({0: read(4, t), 12: write(0, t)}, "all",
               raw={"cfg_addr_i": CONTROL if t % 2 else cr(7)[2], "cfg_we_i": t % 2})
    c.idle(3)
    return c


@point("CFG_ACK_1_WRITES_AND_READS")
def ack_regions():
    c = Case()
    control(c)
    control(c, NO_ZERO)
    cfg_data(c, ww(0))
    cfg_data(c, cr(0), 0xABCD0123)
    c.idle()
    return c


point("CFG_ACK_2_DELAYED")(lambda: blocked_config(5))
point("CFG_ACK_2_FORCE_EXACT")(lambda: blocked_config(17, bank=7, drop=16, blocker=15))


@point("CFG_ACK_2_NEXT_IMMEDIATE")
def ack_next():
    c = blocked_config(3, post=0)
    control(c)
    c.idle(2)
    return c


@point("CFG_ACK_2_ACK_WITH_DATA_RETURN")
def ack_parallel():
    c = Case()
    c.load((0, 2, 6), 5)
    c.beat(cfg=cr(0), ack=3, ack_data=data_word(0, 5, 0), cfg_win=True)
    c.beat({12: read(2), 0: read(6)}, "all")
    c.beat()
    c.beat(expect={rsp(12, "rdata"): pattern(2, 5), rsp(0, "rdata", 0): pattern(6, 5)})
    c.idle(2)
    return c


@point("CFG_ACK_2_EDGE_ONCE")
def ack_edge():
    c = blocked_config(2, post=0)
    for _ in range(9):
        c.beat({12: read(0)}, "all")
    c.idle(3)
    return c


@point("CFG_ACK_2_QUIET_UNTIL_OWN_DATA")
def ack_own():
    c = Case()
    c.load((0,), 6)
    for t in range(11):
        traffic = {12: read(0)} if t < 6 else {}
        if 1 <= t <= 4:
            traffic.update({0: read(4), 13: write(6)})
        c.beat(traffic, "all", cfg=cr(0, 6) if t == 0 else None, ack=9,
               ack_data=data_word(0, 6, 0), cfg_win=t == 6)
    return c


def abort_while_blocked(write_cfg, keep, restart=False):
    c = Case()
    command = ww(0, 6) if write_cfg else cr(0, 6)
    for t in range(2 if restart else 5):
        c.beat({12: read(0)}, "all", cfg=command if t == 0 else None)
    c.beat(reset=True, reset_cfg=config_pins(command if keep else (0, 0, 0, 0)),
           raw={rq(12, "req"): 0})
    if restart:
        cfg_data(c, command)
        cfg_data(c, cr(0, 6), 0xABCD0123)
    else:
        c.idle(20)
    return c


point("CFG_ACK_3_RESET_WHILE_WAITING")(lambda: abort_while_blocked(False, False))
point("CFG_ACK_3_RESET_ON_GRANT_CYCLE")(lambda: abort_while_blocked(True, True))
point("CFG_ONCE_2_ABORT_THEN_IDENTICAL")(lambda: abort_while_blocked(True, False, restart=True))


def pair_of_writes(identical):
    c = Case()
    first = ww(1, word=2 if identical else 0)
    second = first if identical else ww(1, word=1, data=0x2233)
    cfg_data(c, first)
    cfg_data(c, second)
    c.idle(2)
    cfg_data(c, cr(1, word=2 if identical else 1), second[3])
    return c


point("CFG_ONCE_1_NEXT_CHANGED")(lambda: pair_of_writes(False))
point("CFG_ONCE_1_NEXT_IDENTICAL")(lambda: pair_of_writes(True))
point("CFG_ONCE_1_WAIT_AND_ACK_HELD")(lambda: blocked_config(5, cfg=ww(0, 6, 2)))


@point("CFG_ONCE_1_CONTROL_HANDOFF")
def control_handoff():
    c = Case()
    control(c, NO_ZERO)
    sweep(c, commands={514: (CONTROL_READ, 1, 0)})
    return c


@point("CFG_ONCE_1_PENDING_NOT_REPLACED")
def pending_owner():
    c = Case()
    for t in range(9):
        traffic = {12: read(3)} if t < 4 else {}
        if t < 4:
            traffic.update({13: write(2, t), 15: write(7, t + 8)})
        c.beat(traffic, "all", cfg=ww(3, 6, 3) if t == 0 else None, ack=7, cfg_win=t == 4)
    cfg_data(c, cr(3, 6, 3), 0xABCD0123)
    return c


@point("CFG_ONCE_1_REGISTER_DONT_REPEAT")
def dont_repeat():
    c = Case()
    sweep(c, last=517, commands={513: (ZERO, 1, 0)},
          traffic=lambda t: {12: write(0, data=0x113355)} if t == 515 else {},
          wins=lambda t: (12,) if t == 515 else ())
    c.dma_probe(0, 5, 0x113355)
    return c


@point("CFG_ONCE_1_ADJACENT_ACCEPTANCE")
def adjacent_acceptance():
    c = Case()
    control(c, NO_ZERO)
    cfg_data(c, ww(0, 6))
    c.idle(2)
    cfg_data(c, cr(0, 6), 0xABCD0123)
    return c


@point("CFG_ONCE_2_RESET_AFTER_ACK")
def reset_after_ack():
    c = Case()
    command = ww(2)
    cfg_data(c, command)
    c.beat(reset=True, reset_cfg=config_pins(command))
    c.idle(8)
    cfg_data(c, cr(2), 0xABCD0123)
    return c


@point("CFG_ONCE_3_IDLE_AFTER_ACK")
def idle_after_ack():
    c = Case()
    cfg_data(c, ww(3))
    for t in range(20):
        c.beat(raw={"cfg_addr_i": CONTROL if t % 2 else cr(7, t)[2],
                    "cfg_we_i": t % 2, "cfg_wdata_i": t | 1})
    cfg_data(c, cr(3), 0xABCD0123)
    return c


@point("CFG_RAZ_WI_2_HIGH_BITS")
def reserved_high_bits():
    c = Case()
    traffic = {12: read(0)}
    control(c, cfg_write(CONTROL, 0xFFFFFFFE), traffic=traffic)
    control(c, traffic=traffic)
    c.beat(traffic, "all", cfg=cfg_write(CONTROL, 0xFFFFFFFF), ack=1)
    c.beat(traffic)
    c.beat(traffic, cfg=CONTROL_READ, ack=1, ack_data=1, clear=0)
    c.beat(traffic, clear=1)
    c.beat(reset=True)
    c.idle(2)
    return c


@point("CFG_RAZ_WI_2_DURING_AND_AFTER")
def reserved_busy():
    c = Case()
    sweep(c, commands={256: (cfg_write(CONTROL, 0xFFFFFFFF), 1, 0),
                       258: (CONTROL_READ, 1, 1), 514: (CONTROL_READ, 1, 0)})
    return c


@point("CFG_RAZ_WI_2_RESET_NEXT_ACCESS")
def reserved_reset():
    c = Case()
    c.beat(cfg=cfg_write(CONTROL, 0xFFFFFFFF), ack=1)
    c.beat(reset=True, reset_cfg=config_pins((0, 0, 0, 0)))
    control(c)
    c.idle(4)
    return c


@point("CFG_RAZ_WI_2_BACK_TO_BACK_FIELD")
def reserved_pair():
    c = Case()
    control(c, cfg_write(CONTROL, 0xFFFFFFFE))
    control(c)
    sweep(c, commands={2: (CONTROL_READ, 1, 1), 514: (CONTROL_READ, 1, 0)})
    return c


@point("CFG_RAZ_WI_2_DATA_MEMORY_FULL_WORD")
def reserved_scope():
    c = Case()
    cfg_data(c, ww(3, word=1, data=0xFFFFFFFE))
    cfg_data(c, cr(3, word=1), 0xFFFFFFFE)
    control(c)
    c.idle(2)
    return c
