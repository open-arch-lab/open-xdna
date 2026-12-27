"""Directed and constrained-random pin traces for ct_csr."""

import random

from csr_model import CR_WIDTHS, SR_WIDTHS, STICKY


MASK32 = (1 << 32) - 1


def pack_pipe(step, issue, seq):
    return (int(step) << 5) | (int(issue) << 4) | (seq & 15)


def pack_wr(we=False, cls=0, index=0, data=0, stage=0):
    return (int(we) << 45) | ((cls & 15) << 41) | ((index & 31) << 36) \
        | ((data & MASK32) << 4) | (stage & 15)


def pack_flags(values):
    return sum((value & ((1 << 19) - 1)) << (19 * k)
               for k, value in enumerate(values))


class Builder:
    def __init__(self, seed=0):
        self.rng = random.Random(seed)
        self.seq = 0
        self.beats = []

    def random_wr(self, legal=True, port=1):
        we = self.rng.randrange(2)
        cls = self.rng.randrange(16)
        index = self.rng.randrange(32)
        if we and legal:
            cls = self.rng.randrange(9) if port == 0 else cls
            stage = 1 if port == 0 else self.rng.randrange(1, 8)
        else:
            stage = self.rng.randrange(16)
        return pack_wr(we, cls, index, self.rng.getrandbits(32), stage)

    def idle_wr(self, port=1):
        return pack_wr(False, self.rng.randrange(16), self.rng.randrange(32),
                       self.rng.getrandbits(32),
                       self.rng.randrange(16))

    def add(self, rst_n=1, step=True, issue=False, seq=None, wr0=None,
            wr1=None, carry=None, ms0=None, ss0=None, flags=None):
        if rst_n:
            if issue:
                current = self.seq if seq is None else seq & 15
                self.seq = (current + 1) & 15
            else:
                current = self.rng.randrange(16) if seq is None else seq & 15
            pipe = pack_pipe(step, issue, current)
            wr0 = self.idle_wr(0) if wr0 is None else wr0
            wr1 = self.idle_wr(1) if wr1 is None else wr1
            carry = self.rng.randrange(4) if carry is None else carry
            ms0 = self.rng.randrange(4) if ms0 is None else ms0
            ss0 = self.rng.randrange(8) if ss0 is None else ss0
            flags = (self.rng.getrandbits(19) | self.rng.getrandbits(19) << 19 |
                     self.rng.getrandbits(19) << 38) if flags is None else flags
        else:
            pipe = self.rng.getrandbits(6)
            wr0 = self.rng.getrandbits(46) if wr0 is None else wr0
            wr1 = self.rng.getrandbits(46) if wr1 is None else wr1
            carry = self.rng.getrandbits(2) if carry is None else carry
            ms0 = self.rng.getrandbits(2) if ms0 is None else ms0
            ss0 = self.rng.getrandbits(3) if ss0 is None else ss0
            flags = self.rng.getrandbits(57) if flags is None else flags
            self.seq = 0
        self.beats.append({"rst_n": int(rst_n), "pipe_i": pipe,
                           "wr_i": (wr0 & ((1 << 46) - 1)) |
                           ((wr1 & ((1 << 46) - 1)) << 46),
                           "carry_i": carry, "ms0_i": ms0, "ss0_i": ss0,
                           "flag_i": flags, "label": "directed"})

    def reset(self, **kwargs):
        self.add(rst_n=0, **kwargs)

    def write(self, kind, index, data, port=1, stage=None, step=True,
              issue=False):
        cls = 8 if kind == "cr" else 9
        stage = (1 if port == 0 else 2) if stage is None else stage
        value = pack_wr(True, cls, index, data, stage)
        self.add(step=step, issue=issue, wr0=value if port == 0 else None,
                 wr1=value if port == 1 else None, flags=0,
                 carry=0, ms0=0, ss0=0)


def _data(width, value, salt):
    value &= (1 << width) - 1
    return value | (1 << (31 - (salt & 3)))


def _write_cases(t):
    for port in (0, 1):
        kinds = ("cr",) if port == 0 else ("cr", "sr")
        for kind in kinds:
            widths = CR_WIDTHS if kind == "cr" else SR_WIDTHS
            for index, width in enumerate(widths):
                values = (0, (1 << width) - 1, 1 if width > 1 else 1)
                for salt, value in enumerate(values):
                    t.reset()
                    opposite = (1 << width) - 1 if value == 0 else 0
                    t.write(kind, index, _data(width, opposite, index + salt + 8),
                            port)
                    t.write(kind, index, _data(width, value, index + salt), port)
                if width > 1:
                    for bit in range(width):
                        t.reset()
                        opposite = ((1 << width) - 1) ^ (1 << bit)
                        t.write(kind, index, _data(width, opposite, bit + 12), port)
                        t.write(kind, index, _data(width, 1 << bit, bit + 20), port)
                    for value in (0xAAAAAAAA, 0x55555555):
                        t.reset()
                        t.write(kind, index, value, port)
                        t.write(kind, index, value ^ MASK32, port)

    for cls, index in ((0, 0), (1, 1), (7, 2)):
        t.add(wr0=pack_wr(True, cls, index, 0xA5A5A5A5, 1),
              wr1=pack_wr(False), flags=0, carry=0, ms0=0, ss0=0)
    for cls in range(10, 16):
        t.add(wr1=pack_wr(True, cls, 0, 0xA5A5A5A5, 2),
              flags=0, carry=0, ms0=0, ss0=0)
    for cls, index, port in ((8, 12, 0), (8, 16, 0), (9, 10, 1),
                             (9, 16, 1)):
        value = pack_wr(True, cls, index, 0xFFFFFFFF, 1 if port == 0 else 2)
        t.add(wr0=value if port == 0 else pack_wr(False),
              wr1=value if port == 1 else pack_wr(False), flags=0, carry=0,
              ms0=0, ss0=0)


def _conflicts(t):
    for stage in range(2, 8):
        t.reset()
        t.add(wr0=pack_wr(True, 8, 0, 1, 1),
              wr1=pack_wr(True, 8, 0, 0xFFFFFFFE, stage),
              flags=0, carry=0, ms0=0, ss0=0)
    t.reset()
    t.add(wr0=pack_wr(True, 8, 0, 1, 1),
          wr1=pack_wr(True, 8, 1, 3, 2), flags=0, carry=0, ms0=0, ss0=0)
    t.reset()
    t.add(wr0=pack_wr(True, 8, 2, 1, 1),
          wr1=pack_wr(True, 8, 3, 5, 1), flags=0, carry=0, ms0=0, ss0=0)
    t.add(wr0=pack_wr(True, 8, 4, 6, 1),
          wr1=pack_wr(True, 8, 4, 7, 1), flags=0, carry=0, ms0=0, ss0=0)
    t.write("cr", 4, 0x12345678, 0)


def _updates(t):
    t.reset()
    t.add(carry=3, ms0=0, ss0=0, flags=0)
    t.add(carry=2, ms0=0, ss0=0, flags=0)
    t.add(carry=0, ms0=3, ss0=0, flags=0)
    t.add(carry=0, ms0=2, ss0=0, flags=0)
    t.add(carry=0, ms0=0, ss0=7, flags=0)
    for value in (1, 0, 2, 3):
        t.add(carry=0, ms0=0, ss0=4 | value, flags=0)
    t.reset()
    t.add(carry=3, ms0=3, ss0=6, flags=0)
    for index in (0, 5, 7):
        for stage in range(1, 8):
            t.reset()
            value = 0 if index in (0, 7) else 1
            updates = {0: 2 | 1, 5: 2, 7: 4 | 3}
            if index == 5 and stage > 3:
                t.add(ms0=3, flags=0)
            if index == 7:
                t.add(ss0=7, flags=0)
            t.add(wr1=pack_wr(True, 9, index, value, stage),
                  flags=0, carry=updates[index] if index == 0 else 0,
                  ms0=updates[index] if index == 5 else 0,
                  ss0=updates[index] if index == 7 else 0)


def _sticky(t):
    for bit in range(19):
        for source in range(3):
            t.reset()
            t.add(flags=1 << (19 * source + bit), carry=0, ms0=0, ss0=0)
    t.reset()
    t.add(flags=(1 << 0) | (1 << 19 + 1) | (1 << 38 + 2),
          carry=0, ms0=0, ss0=0)

    for index in STICKY:
        width = SR_WIDTHS[index]
        t.reset()
        t.add(flags=1 << (STICKY[index]), carry=0, ms0=0, ss0=0)
        t.add(wr1=pack_wr(True, 9, index, 0, 2), flags=1 << STICKY[index],
              carry=0, ms0=0, ss0=0)
        if width > 1:
            t.reset()
            t.add(flags=(1 << STICKY[index]) | (1 << (STICKY[index] + 1)),
                  carry=0, ms0=0, ss0=0)
            t.add(wr1=pack_wr(True, 9, index, 1, 2),
                  flags=1 << (STICKY[index] + 1),
                  carry=0, ms0=0, ss0=0)

    # A write hides the flags of its own register only.
    for written in STICKY:
        for source, flagged in enumerate(index for index in STICKY if index != written):
            t.reset()
            t.add(wr1=pack_wr(True, 9, written, source, 1 + source),
                  flags=1 << (19 * (source % 3) + STICKY[flagged]),
                  carry=0, ms0=0, ss0=0)

    t.reset()
    for _ in range(102):
        t.add(flags=0, carry=0, ms0=0, ss0=0)
    for index in STICKY:
        t.add(wr1=pack_wr(True, 9, index, 0, 2), flags=0,
              carry=0, ms0=0, ss0=0)
        t.add(wr1=pack_wr(True, 9, index, 1, 2), flags=0,
              carry=0, ms0=0, ss0=0)


def _stall_and_reset(t):
    t.reset()


def _idle_fields(t):
    for value in range(16):
        t.add(wr0=pack_wr(False, value, value, 0xA5000000 | value, value),
              wr1=pack_wr(False, value, value, 0x5A000000 | value, 15 - value),
              flags=0, carry=0, ms0=0, ss0=0)
    write = pack_wr(True, 8, 1, 0x11111111, 1)
    t.add(step=False, flags=0, carry=0, ms0=0, ss0=0, wr0=write)
    t.add(step=True, flags=0, carry=0, ms0=0, ss0=0, wr0=write)
    t.reset()
    write = pack_wr(True, 8, 2, 0x22222222, 1)
    for _ in range(3):
        t.add(step=False, flags=0, carry=0, ms0=0, ss0=0, wr0=write)
    t.add(step=True, flags=0, carry=0, ms0=0, ss0=0, wr0=write)
    t.reset()
    update = 3
    t.add(step=False, flags=0, carry=update, ms0=0, ss0=0)
    t.add(step=True, flags=0, carry=update, ms0=0, ss0=0)
    t.reset()
    update = 3
    for _ in range(3):
        t.add(step=False, flags=0, carry=0, ms0=update, ss0=0)
    t.add(step=True, flags=0, carry=0, ms0=update, ss0=0)
    t.reset()
    flag = 1 << 2
    for _ in range(3):
        t.add(step=False, flags=flag, carry=0, ms0=0, ss0=0)
    t.add(step=True, flags=flag, carry=0, ms0=0, ss0=0)
    t.reset()
    t.add(step=False, flags=flag, carry=0, ms0=0, ss0=0)
    t.add(step=True, flags=flag, carry=0, ms0=0, ss0=0)
    t.reset()
    t.add(step=False, flags=flag, carry=0, ms0=0, ss0=0)
    t.add(step=True, flags=0, carry=0, ms0=0, ss0=0)
    t.reset()
    write = pack_wr(True, 8, 3, 0x33333333, 1)
    t.add(step=False, flags=0, carry=0, ms0=0, ss0=0, wr0=write)
    t.add(step=True, flags=0, carry=0, ms0=0, ss0=0)
    t.reset()
    t.add(step=False, flags=0, carry=3, ms0=0, ss0=0)
    t.add(step=True, flags=0, carry=0, ms0=0, ss0=0)
    t.reset(wr1=pack_wr(True, 8, 0, 1, 2), carry=3, ms0=2, ss0=7,
             flags=(1 << 19) - 1)
    t.beats[-1]["pipe_i"] = pack_pipe(True, False, 0)
    t.reset()
    for index in range(12):
        t.write("cr", index, 0 if index in (4, 7) else 1, port=0)
    for index in range(10):
        t.write("sr", index, 1, port=1)
    t.reset()
    t.write("cr", 0, 1, port=0)
    t.add(step=False, flags=0, carry=0, ms0=0, ss0=0)
    t.reset()


def directed():
    t = Builder(0xC5A)
    t.reset()
    _write_cases(t)
    _conflicts(t)
    _updates(t)
    _sticky(t)
    _stall_and_reset(t)
    _idle_fields(t)
    return t.beats


def _legal_random(rng, seq):
    step = rng.random() > (0.30 if rng.random() < 0.2 else 0.14)
    issue = step and rng.random() < 0.58
    pipe = pack_pipe(step, issue, seq if issue else rng.randrange(16))
    wr = []
    for port in range(2):
        we = rng.random() < 0.68
        if we:
            cls = 8 if port == 0 else rng.choice((8, 9))
            if rng.random() < 0.10:
                index = rng.randrange(12, 32) if cls == 8 else rng.randrange(10, 32)
            else:
                index = rng.randrange(12 if cls == 8 else 10)
            widths = CR_WIDTHS if cls == 8 else SR_WIDTHS
            width = widths[index] if index < len(widths) else 1
            selector = rng.random()
            if selector < 0.15:
                data = 0x80000000
            elif selector < 0.30:
                data = MASK32
            else:
                data = rng.getrandbits(32)
            stage = 1 if port == 0 else rng.randrange(1, 8)
            if rng.random() < 0.10:
                cls = rng.choice((0, 1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15))
                index = rng.randrange(12)
                data = rng.getrandbits(32) | (1 << rng.randrange(28, 32))
        else:
            cls = rng.randrange(16)
            index = rng.randrange(32)
            data = rng.getrandbits(32)
            stage = rng.randrange(16)
        wr.append(pack_wr(we, cls, index, data, stage))
    if (wr[0] >> 45 & 1) and (wr[1] >> 45 & 1) and rng.random() < 0.35:
        cls = wr[0] >> 41 & 15
        index = wr[0] >> 36 & 31
        if cls == 8 and index < len(CR_WIDTHS):
            width = CR_WIDTHS[index]
            data = ((wr[0] >> 4) & MASK32) ^ (1 << min(width - 1, 31))
            wr[1] = pack_wr(True, 8, index, data, rng.randrange(2, 8))
    if (wr[1] >> 45 & 1) and (wr[1] >> 41 & 15) == 9 and \
            (wr[1] >> 36 & 31) in STICKY:
        index = wr[1] >> 36 & 31
        width = SR_WIDTHS[index]
        selector = rng.random()
        if selector < 0.15:
            data = 0x80000000
        elif selector < 0.30:
            data = MASK32
        else:
            data = rng.getrandbits(32)
        wr[1] = pack_wr(True, 9, index, data,
                        wr[1] & 15)
    flags = rng.getrandbits(57)
    if (wr[1] >> 45 & 1) and (wr[1] >> 41 & 15) == 9 and \
            (wr[1] >> 36 & 31) in STICKY:
        index = wr[1] >> 36 & 31
        flags = 1 << STICKY[index]
        if index in (2, 3, 4):
            flags |= 1 << (STICKY[index] + 1)
        # Few flags for the other registers, so that most of their bits are still 0.
        flags |= rng.getrandbits(57) & rng.getrandbits(57) & rng.getrandbits(57)
    return {"rst_n": 1, "pipe_i": pipe, "wr_i": wr[0] | wr[1] << 46,
            "carry_i": rng.randrange(4), "ms0_i": rng.randrange(4),
            "ss0_i": rng.randrange(8), "flag_i": flags,
            "label": "random"}


def random_trace(seed, cycles=5200):
    rng = random.Random(seed)
    prefix = Builder(seed ^ 0x5EED)
    prefix.reset()
    for kind, widths in (("cr", CR_WIDTHS), ("sr", SR_WIDTHS)):
        ports = (0, 1) if kind == "cr" else (1,)
        for port in ports:
            for index, width in enumerate(widths):
                value = (1 << width) - 1
                cls = 8 if kind == "cr" else 9
                write = pack_wr(True, cls, index, value | 0x80000000,
                                1 if port == 0 else 2)
                prefix.add(wr0=write if port == 0 else None,
                           wr1=write if port == 1 else None,
                           flags=0, carry=0, ms0=0, ss0=0)
                if width > 1:
                    write = pack_wr(True, cls, index, 0x80000001,
                                    1 if port == 0 else 2)
                    prefix.add(wr0=write if port == 0 else None,
                               wr1=write if port == 1 else None,
                               flags=0, carry=0, ms0=0, ss0=0)
                value = 0
                write = pack_wr(True, cls, index, value | 0x80000000,
                                1 if port == 0 else 2)
                prefix.add(wr0=write if port == 0 else None,
                           wr1=write if port == 1 else None,
                           flags=0, carry=0, ms0=0, ss0=0)
    for index in STICKY:
        prefix.add(flags=1 << STICKY[index], carry=0, ms0=0, ss0=0)
        prefix.add(wr1=pack_wr(True, 9, index, 0x80000000, 2),
                   flags=1 << STICKY[index], carry=0, ms0=0, ss0=0)
        if SR_WIDTHS[index] > 1:
            prefix.add(wr1=pack_wr(True, 9, index, 0x80000001, 2),
                       flags=1 << (STICKY[index] + 1), carry=0, ms0=0, ss0=0)
    for index, level, update in ((0, 1, 3), (5, 3, 2), (7, 8, 7)):
        for stage in range(1, 8):
            prefix.reset()
            if index == 5 and stage > 3:
                prefix.add(ms0=3, flags=0)
            if index == 7:
                prefix.add(ss0=7, flags=0)
            write_value = 1 if index == 5 else 0
            prefix.add(wr1=pack_wr(True, 9, index, write_value, stage),
                       carry=update if index == 0 else 0,
                       ms0=update if index == 5 else 0,
                       ss0=update if index == 7 else 0, flags=0)
    trace = [dict(beat, label="random") for beat in prefix.beats]
    seq = prefix.seq
    trace.append({"rst_n": 0, "pipe_i": rng.getrandbits(6),
                  "wr_i": rng.getrandbits(92), "carry_i": rng.getrandbits(2),
                  "ms0_i": rng.getrandbits(2), "ss0_i": rng.getrandbits(3),
                  "flag_i": rng.getrandbits(57), "label": "random"})
    seq = 0
    for _ in range(cycles - 1):
        if rng.random() < 0.01:
            trace.append({"rst_n": 0, "pipe_i": rng.getrandbits(6),
                          "wr_i": rng.getrandbits(92),
                          "carry_i": rng.getrandbits(2),
                          "ms0_i": rng.getrandbits(2),
                          "ss0_i": rng.getrandbits(3),
                          "flag_i": rng.getrandbits(57), "label": "random"})
            seq = 0
            continue
        item = _legal_random(rng, seq)
        if item["pipe_i"] >> 4 & 1:
            seq = (seq + 1) & 15
        trace.append(item)
    return trace


def illegal():
    groups = []
    for kind in range(5):
        t = Builder(0xE00 + kind)
        t.reset()
        t.add(step=True, issue=True, flags=0, carry=0, ms0=0, ss0=0)
        if kind == 0:
            t.add(step=False, issue=True, seq=t.seq, flags=0)
        elif kind == 1:
            t.add(step=True, issue=True, seq=7, flags=0)
        elif kind == 2:
            t.add(wr0=pack_wr(True, 8, 0, 1, 2), flags=0)
        elif kind == 3:
            t.add(wr0=pack_wr(True, 9, 0, 1, 1), flags=0)
        else:
            t.add(wr1=pack_wr(True, 8, 0, 1, 8), flags=0)
        for _ in range(7):
            t.add(step=True, issue=False, flags=0, carry=0, ms0=0, ss0=0)
        t.reset()
        for index in range(3):
            t.write("cr", index, (1 << 31) | index + 1, port=0)
        groups.append(t.beats)
    return groups
