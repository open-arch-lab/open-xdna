"""Directed and constrained random performance-counter traffic."""
import random

from cfg_port import access, idle


ALL_EVENTS = (1 << 128) - 2
BASES = (0x31500, 0x11000, 0x00000, 0xFFF00)


def beat(rst_n=1, evt=0, req=0, we=0, addr=0, data=0, rng=None):
    """Create one idle or event beat, with random fields when they are idle."""
    item = idle(rng, rst_n)
    item["evt_i"] = int(evt) & ((1 << 128) - 1)
    if req:
        item.update({
            "cfg_req_i": 1,
            "cfg_we_i": int(we),
            "cfg_addr_i": int(addr),
            "cfg_wdata_i": int(data) & 0xFFFFFFFF,
        })
    return item


def add_access(seq, addr, data=0, write=True, idle_cycles=0, base=0,
               reset_at=None, evt=0, rng=None):
    """Append a held configuration access and its optional idle beats."""
    items = access(base + addr, data, write, idle_cycles, rng=rng,
                   reset_at=reset_at)
    for item in items:
        item["evt_i"] = int(evt) & ((1 << 128) - 1)
    seq.extend(items)


def add_access_once(seq, addr, data=0, write=True, idle_cycles=0, base=0,
                    reset_at=None, evt=0, rng=None):
    """Append an access with an event pulse only on its accepted beat."""
    items = access(base + addr, data, write, idle_cycles, rng=rng,
                   reset_at=reset_at)
    for index, item in enumerate(items):
        item["evt_i"] = (int(evt) & ((1 << 128) - 1)) if index == 0 else 0
    seq.extend(items)


def readback(seq, n, base=0):
    """Read a counter, wait three beats, then read it again."""
    addr = 0x20 + 4 * n
    add_access(seq, addr, write=False, base=base)
    for _ in range(3):
        seq.append(beat())
    add_access(seq, addr, write=False, base=base)


def control_word(num_cnt, start, stop):
    value = start[0] | (stop[0] << 8)
    if num_cnt > 1:
        value |= (start[1] << 16) | (stop[1] << 24)
    return value


def control_word_high(start, stop):
    return start[2] | (stop[2] << 8) | (start[3] << 16) | (stop[3] << 24)


def configure(seq, num_cnt, start, stop, clear, base=0):
    add_access(seq, 0, control_word(num_cnt, start, stop), base=base)
    if num_cnt > 2:
        add_access(seq, 4, control_word_high(start, stop), base=base)
    clear_word = 0
    for n in range(num_cnt):
        clear_word |= clear[n] << (8 * n)
    add_access(seq, 8, clear_word, base=base)


def readback_all(seq, num_cnt, base=0):
    for n in range(num_cnt):
        readback(seq, n, base)


def _all_except(number):
    return ALL_EVENTS ^ (1 << number)


def _reset_with_withdrawal(seq):
    seq.append(beat(req=1, we=1, addr=0, data=0))
    seq.append(beat(rst_n=0, req=0))


def directed(num_cnt=4):
    """Produce deterministic traffic for every table and event condition."""
    seq = [beat(rst_n=0), beat(rst_n=0)]
    never = 127
    start = [4] * num_cnt
    stop = [5] * num_cnt
    clear = [never] * num_cnt
    configure(seq, num_cnt, start, stop, clear)
    for n in range(num_cnt):
        add_access(seq, 0x80 + 4 * n, 0)
        add_access(seq, 0x20 + 4 * n, 0xFFFFFFFF)
        readback(seq, n)

    seq.append(beat(evt=1 << 4))
    readback_all(seq, num_cnt)
    seq.append(beat(evt=(1 << 4) | (1 << 5)))
    readback_all(seq, num_cnt)
    seq.append(beat(evt=1 << 4))
    add_access(seq, 8, sum(never << (8 * n) for n in range(num_cnt)))
    readback_all(seq, num_cnt)

    # Exercise zero selectors without driving the forbidden event-zero input.
    zero_start = [0] * num_cnt
    zero_stop = [5] * num_cnt
    configure(seq, num_cnt, zero_start, zero_stop, clear)
    for _ in range(2):
        seq.append(beat())
    zero_start = [4] * num_cnt
    zero_stop = [0] * num_cnt
    configure(seq, num_cnt, zero_start, zero_stop, clear)
    seq.append(beat(evt=1 << 4))
    seq.append(beat())
    zero_clear = [0] * num_cnt
    configure(seq, num_cnt, zero_start, zero_stop, zero_clear)
    seq.append(beat(evt=1 << 4))
    seq.append(beat())

    # Produce a nonzero compare match and an identical access on the next beat.
    same_nonzero = [6] * num_cnt
    configure(seq, num_cnt, same_nonzero, same_nonzero, clear)
    add_access(seq, 0x80, 5)
    add_access(seq, 0x20, 4)
    seq.append(beat(evt=1 << 6))
    readback(seq, 0)
    add_access(seq, 0x20, 4)
    add_access(seq, 0x20, 4)

    # Read response on the first reset beat with a nonzero value.
    add_access(seq, 0x20, 9)
    add_access(seq, 0x20, write=False, reset_at=1)
    readback_all(seq, num_cnt)

    # Isolate readback for control-write and simultaneous event conditions.
    configure(seq, num_cnt, start, stop, clear)
    seq.append(beat(evt=(1 << 4) | (1 << 5)))
    readback_all(seq, num_cnt)
    seq.append(beat(evt=1 << 4))
    if num_cnt > 2:
        add_access_once(seq, 4, control_word_high(start, stop))
        readback_all(seq, num_cnt)
        add_access_once(seq, 4, control_word_high(start, stop), evt=1 << 4)
        readback_all(seq, num_cnt)
        seq.append(beat(evt=1 << 4))
        add_access_once(seq, 0, control_word(num_cnt, start, stop))
        readback_all(seq, num_cnt)
    add_access_once(seq, 0, control_word(num_cnt, start, stop), evt=1 << 4)
    readback_all(seq, num_cnt)

    # Isolate count-write plus clear and increment, and count-write plus clear.
    for n in range(num_cnt):
        configure(seq, num_cnt, start, stop, [6] * num_cnt)
        seq.append(beat(evt=1 << 4))
        add_access_once(seq, 0x20 + 4 * n, 5, evt=1 << 6)
        readback(seq, n)
        seq.append(beat(evt=1 << 5))
        add_access_once(seq, 0x20 + 4 * n, 6, evt=1 << 6)
        readback(seq, n)

    same = [6] * num_cnt
    configure(seq, num_cnt, same, same, clear)
    for _ in range(3):
        seq.append(beat(evt=1 << 6))
    readback_all(seq, num_cnt)
    seq.append(beat())
    readback_all(seq, num_cnt)
    for n in range(num_cnt):
        add_access(seq, 0x20 + 4 * n, 7, reset_at=0)
        readback(seq, n)

    clear_same = [6] * num_cnt
    configure(seq, num_cnt, same, same, clear_same)
    for n in range(num_cnt):
        add_access(seq, 0x80 + 4 * n, 0)
        add_access_once(seq, 0x20 + 4 * n, 0xFFFFFFFF, evt=1 << 6)
        readback(seq, n)
    seq.append(beat(evt=1 << 6))
    readback_all(seq, num_cnt)
    add_access(seq, 0x20, 9)
    readback(seq, 0)
    add_access(seq, 8, sum(6 << (8 * n) for n in range(num_cnt)))
    seq.append(beat(evt=1 << 6))
    readback_all(seq, num_cnt)

    configure(seq, num_cnt, start, stop, clear)
    for length in (1, 2, 100):
        seq.append(beat(evt=1 << 4))
        for _ in range(length - 1):
            seq.append(beat())
        seq.append(beat(evt=1 << 5))
        readback_all(seq, num_cnt)

    for event in range(1, 128):
        other = event % 127 + 1
        configure(seq, num_cnt, [event] * num_cnt, [event] * num_cnt,
                  [0] * num_cnt)
        seq.append(beat(evt=1 << event))
        seq.append(beat())
        readback_all(seq, num_cnt)
        seq.append(beat(evt=_all_except(event)))
        seq.append(beat())
        readback_all(seq, num_cnt)

        configure(seq, num_cnt, [other] * num_cnt, [event] * num_cnt,
                  [0] * num_cnt)
        seq.append(beat(evt=1 << other))
        seq.append(beat(evt=_all_except(event)))
        seq.append(beat())
        readback_all(seq, num_cnt)
        configure(seq, num_cnt, [other] * num_cnt, [event] * num_cnt,
                  [0] * num_cnt)
        seq.append(beat(evt=1 << other))
        seq.append(beat(evt=1 << event))
        readback_all(seq, num_cnt)

        configure(seq, num_cnt, [4] * num_cnt, [5] * num_cnt,
                  [event] * num_cnt)
        seq.append(beat(evt=1 << 4))
        seq.append(beat(evt=1 << event))
        readback_all(seq, num_cnt)
        add_access(seq, 0x20, 1)
        seq.append(beat(evt=_all_except(event)))
        seq.append(beat())
        readback_all(seq, num_cnt)

    # Check old and new compare values on the same incrementing beat.
    cmp_start = [6] * num_cnt
    cmp_stop = [7] * num_cnt
    for n in range(num_cnt):
        configure(seq, num_cnt, cmp_start, cmp_stop, clear)
        add_access(seq, 0x80 + 4 * n, 10)
        add_access(seq, 0x20 + 4 * n, 9)
        seq.append(beat(evt=1 << 6))
        add_access_once(seq, 0x80 + 4 * n, 20, evt=1 << 6)
        readback(seq, n)

        configure(seq, num_cnt, cmp_start, cmp_stop, clear)
        add_access(seq, 0x80 + 4 * n, 20)
        add_access(seq, 0x20 + 4 * n, 9)
        seq.append(beat(evt=1 << 6))
        add_access_once(seq, 0x80 + 4 * n, 10, evt=1 << 6)
        readback(seq, n)

        configure(seq, num_cnt, cmp_start, cmp_stop, clear)
        add_access(seq, 0x80 + 4 * n, 10)
        add_access(seq, 0x20 + 4 * n, 9)
        seq.append(beat(evt=1 << 6))
        seq.append(beat(evt=1 << 6))
        readback(seq, n)

    # Check old and newly selected clear events on a CONTROL2 write.
    old_clear = [8] * num_cnt
    new_clear = [9] * num_cnt
    for n in range(num_cnt):
        configure(seq, num_cnt, cmp_start, cmp_stop, old_clear)
        add_access(seq, 0x20 + 4 * n, 5)
        add_access_once(seq, 8, sum(9 << (8 * i) for i in range(num_cnt)), evt=1 << 8)
        readback(seq, n)
        configure(seq, num_cnt, cmp_start, cmp_stop, old_clear)
        add_access(seq, 0x20 + 4 * n, 5)
        add_access_once(seq, 8, sum(9 << (8 * i) for i in range(num_cnt)), evt=1 << 9)
        readback(seq, n)

    # A selection write with the old same event active still increments that beat.
    configure(seq, num_cnt, same, same, clear)
    seq.append(beat(evt=1 << 6))
    add_access_once(seq, 0, control_word(num_cnt, same, same), evt=1 << 6)
    readback_all(seq, num_cnt)
    if num_cnt > 2:
        add_access_once(seq, 4, control_word_high(same, same), evt=1 << 6)
        readback_all(seq, num_cnt)

    configure(seq, num_cnt, same, same, clear)
    for n in range(num_cnt):
        for bit in range(32):
            add_access(seq, 0x20 + 4 * n, 0)
            add_access(seq, 0x80 + 4 * n, (1 ^ (1 << bit)) & 0xFFFFFFFF)
            seq.append(beat(evt=1 << 6))
            readback(seq, n)

    # Reset all implemented registers after making them nonzero, then read them back.
    reset_regs = [0, 8]
    if num_cnt > 2:
        reset_regs.append(4)
    for n in range(num_cnt):
        reset_regs.extend((0x20 + 4 * n, 0x80 + 4 * n))
    for offset in reset_regs:
        add_access(seq, offset, 9)
    seq.append(beat(rst_n=0))
    for offset in reset_regs:
        add_access(seq, offset, write=False)

    configure(seq, num_cnt, start, stop, clear)
    for n in range(num_cnt):
        add_access(seq, 0x20 + 4 * n, 9)
        add_access(seq, 0x80 + 4 * n, 9)
    seq.append(beat(evt=1 << 4))
    add_access_once(seq, 0x20, 11, reset_at=1)
    readback_all(seq, num_cnt)
    _reset_with_withdrawal(seq)
    readback_all(seq, num_cnt)

    regs = [0, 4, 8]
    for n in range(4):
        regs.extend((0x20 + 4 * n, 0x80 + 4 * n))
    missing = [0x0C, 0x1C, 0x30, 0x7C, 0x90, 0xFC]
    for base in BASES:
        seq.append(beat(rst_n=0))
        for addr in regs + missing:
            add_access(seq, addr, 0xFFFFFFFF, base=base)
        for addr in regs + missing:
            add_access(seq, addr, write=False, base=base)

    implemented = [0, 8]
    if num_cnt > 2:
        implemented.append(4)
    implemented.extend(0x20 + 4 * n for n in range(num_cnt))
    implemented.extend(0x80 + 4 * n for n in range(num_cnt))
    seq.append(beat(rst_n=0))

    def explicit_idle(offset, write, data):
        item = beat()
        item.update({"cfg_we_i": int(write), "cfg_addr_i": offset,
                     "cfg_wdata_i": data & 0xFFFFFFFF})
        seq.append(item)

    for offset in implemented:
        value = 0x100 + offset
        add_access(seq, offset, value)
        explicit_idle(offset, True, value ^ 1)
        add_access(seq, offset, write=False)
        explicit_idle(offset, False, 0)
        add_access(seq, offset, write=False)

    for offset in implemented:
        seq.append(beat(rst_n=0, req=1, we=1, addr=offset, data=7))
        add_access(seq, offset, write=False)
    return seq


def illegal(rule=None, rng=None):
    """Exercise one environment assumption violation, then reset."""
    rng = rng if rng is not None else random.Random(0)
    if rule in (None, "PERF_ENV_EVT0"):
        out = [beat(evt=1, rng=rng)]
        out.extend(beat(rng=rng) for _ in range(5))
        out.append(beat(rst_n=0, rng=rng))
        if rule is not None:
            return out
    else:
        out = []
    if rule in (None, "CFG_ENV_ADDR"):
        items = access(2, 0, True, rng=rng)
        for item in items:
            item["evt_i"] = 0
        out.extend(items)
        out.extend(beat(rng=rng) for _ in range(5))
        out.append(beat(rst_n=0, rng=rng))
        if rule is not None:
            return out
    if rule in (None, "CFG_ENV_HOLD"):
        out.append(beat(req=1, we=1, addr=0, data=0, rng=rng))
        out.append(beat(req=1, we=1, addr=4, data=1, rng=rng))
        out.extend(beat(rng=rng) for _ in range(5))
        out.append(beat(rst_n=0, rng=rng))
    return out


def random_trace(seed, num_cnt=4, cycles=8000):
    rng = random.Random(seed)
    trace = [beat(rst_n=0, evt=rng.getrandbits(128), rng=rng)]
    active = None
    group = []
    rates = {}
    next_group = 0
    base = 0
    access_probability = 0.2
    offsets = [0, 4, 8]
    offsets.extend(0x20 + 4 * n for n in range(num_cnt))
    offsets.extend(0x80 + 4 * n for n in range(num_cnt))
    offsets.extend((0x0C, 0x1C, 0x30, 0x7C, 0x90, 0xFC))

    def choose_group():
        nonlocal group, rates, next_group, base, access_probability
        size = rng.randrange(6, 11)
        group = rng.sample(range(1, 128), size)
        if rng.random() < 0.3:
            group[0] = 0
        if not any(number >= 7 for number in group):
            group[-1] = rng.randrange(7, 128)
        rates = {number: rng.choice((0.01, 0.05, 0.3, 0.7))
                 for number in group if number}
        access_probability = rng.choice((0.04, 0.10, 0.20, 0.35))
        next_group = len(trace) + rng.randrange(300, 601)

    def event_mask(boost=False):
        value = rng.getrandbits(128)
        value &= ~1
        for number in group:
            if number == 0:
                continue
            value &= ~(1 << number)
            probability = rates.get(number, 0)
            if boost:
                probability = max(probability, 0.5)
            if probability > rng.random():
                value |= 1 << number
        return value

    def random_offset(write):
        if not write:
            return rng.choice(offsets)
        weighted = [0, 8, 0x20, 0x80, 0x0C, 0x1C, 0x30, 0x7C, 0x90, 0xFC]
        weighted.extend(0x20 + 4 * n for n in range(num_cnt))
        weighted.extend(0x80 + 4 * n for n in range(num_cnt))
        if rng.random() < 0.12:
            return rng.choice((0, 4))
        return rng.choice(weighted)

    def selector_word(high=False):
        chosen = [number for number in group if number]
        if not chosen:
            chosen = [1]
        start = rng.choice(chosen)
        if rng.random() < 1 / 3:
            stop = start
        else:
            alternatives = [number for number in chosen if number != start]
            stop = rng.choice(alternatives or chosen)
        other_start = rng.choice(chosen)
        if rng.random() < 1 / 3:
            other_stop = other_start
        else:
            alternatives = [number for number in chosen if number != other_start]
            other_stop = rng.choice(alternatives or chosen)
        if high:
            return (start | (stop << 8) | (other_start << 16) |
                    (other_stop << 24))
        return control_word(num_cnt, [start] + [other_start] * (num_cnt - 1),
                            [stop] + [other_stop] * (num_cnt - 1))

    def clear_word():
        chosen = [number for number in group if number]
        if not chosen:
            chosen = [1]
        return sum(rng.choice(chosen) << (8 * n) for n in range(num_cnt))

    def random_data(offset):
        if offset == 0:
            return selector_word()
        if offset == 4 and num_cnt > 2:
            return selector_word(high=True)
        if offset == 8:
            return clear_word()
        if offset >= 0x80 and offset <= 0x8c:
            choice = rng.randrange(10)
        elif offset >= 0x20 and offset <= 0x2c:
            choice = rng.randrange(10)
        else:
            choice = rng.randrange(4)
        if choice < 6:
            return rng.randrange(0, 64)
        if choice == 6:
            return 0
        if choice == 7:
            return 0xFFFFFFFF
        return rng.getrandbits(32)

    def reset_item():
        if rng.random() < 0.5:
            write = rng.random() < 0.55
            offset = random_offset(write)
            return beat(rst_n=0, evt=event_mask(), req=1, we=write,
                        addr=base + offset, data=random_data(offset), rng=rng)
        return beat(rst_n=0, evt=event_mask(), rng=rng)

    choose_group()
    base = rng.randrange(1 << 12) << 8
    while len(trace) < cycles:
        if len(trace) >= next_group:
            choose_group()
        reset_now = rng.random() < 0.005
        if reset_now:
            base = rng.randrange(1 << 12) << 8
            trace.append(reset_item())
            active = None
            continue
        if active is not None:
            event = event_mask()
            trace.append(beat(evt=event, req=1, we=active[0],
                              addr=active[1], data=active[2], rng=rng))
            active = None
            continue
        write = rng.random() < 0.55
        req = rng.random() < access_probability
        event = event_mask(req and rng.random() < 0.5)
        if not req:
            trace.append(beat(evt=event, rng=rng))
            continue
        offset = random_offset(write)
        data = random_data(offset)
        item = beat(evt=event, req=1, we=write, addr=base + offset,
                    data=data, rng=rng)
        trace.append(item)
        active = (int(write), base + offset, data)
    trace = trace[:cycles]
    trace[-1] = reset_item()
    return trace
