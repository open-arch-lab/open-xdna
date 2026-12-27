"""Directed, legal random, and deliberately illegal ct_alu traces."""

import random

MASK = 0xFFFFFFFF
TOP = 1 << 31
OPS = ("nop", "add", "sub", "adc", "sbc", "and", "or", "xor", "eq",
       "ne", "ge", "lt", "geu", "ltu", "lshl", "ashl", "mul", "clb",
       "clz", "exts8", "exts16", "extu8", "extu16", "eqz", "nez", "abs",
       "divs", "seleqz", "selnez", "jnzd", "movi", "mova")
OP = {name: index for index, name in enumerate(OPS)}
# Without a second operand. The decoder does not define use_imm for them.
ONE_OPERAND = ("nop", "clb", "clz", "exts8", "exts16", "extu8", "extu16", "eqz",
               "nez", "abs", "jnzd", "mova")


def pack_pipe(step, issue, seq):
    return (int(step) << 5) | (int(issue) << 4) | (seq & 15)


def pack_ctl(op, cls=0, idx=0, use=False, imm=0):
    return (OP[op] << 21) | ((cls & 15) << 17) | ((idx & 31) << 12) \
        | (int(use) << 11) | (imm & 0x7FF)


def _signed(value):
    return value & MASK


class Builder:
    def __init__(self, seed=0):
        self.rng = random.Random(seed)
        self.seq = 0
        self.beats = []

    def random_ctl(self, legal=False):
        op = self.rng.randrange(len(OPS))
        cls = self.rng.randrange(10 if legal else 16)
        idx = self.rng.randrange(32)
        if legal and OPS[op] == "divs":
            cls = 0
            idx = self.rng.randrange(31)
        use = (OPS[op] == "movi" or
               (OPS[op] in ("add",) + ONE_OPERAND and self.rng.randrange(2))) if legal \
            else self.rng.randrange(2)
        imm = self.rng.randrange(2048)
        return pack_ctl(OPS[op], cls, idx, use, imm)

    def random_operands(self, distinct=True):
        values = []
        for _ in range(4):
            value = self.rng.getrandbits(32)
            if distinct:
                while value in values:
                    value = self.rng.getrandbits(32)
            values.append(value)
        return tuple(values) + (self.rng.getrandbits(1),)

    def add(self, rst_n=1, step=True, issue=False, ctl=None, operands=None,
            seq=None):
        if rst_n == 0:
            pipe = pack_pipe(self.rng.getrandbits(1), self.rng.getrandbits(1),
                             self.rng.getrandbits(4))
            ctl = self.random_ctl()
            operands = self.random_operands(False)
        else:
            if issue:
                seq = self.seq if seq is None else seq
                self.seq = (self.seq + 1) & 15
            else:
                seq = self.rng.getrandbits(4) if seq is None else seq
            pipe = pack_pipe(step, issue, seq)
            ctl = self.random_ctl() if ctl is None else ctl
            operands = self.random_operands() if operands is None else operands
        self.beats.append({"rst_n": int(rst_n), "pipe_i": pipe, "ctl_i": ctl,
                           "a_i": operands[0], "b_i": operands[1],
                           "r27_i": operands[2], "r31_i": operands[3],
                           "carry_i": operands[4]})
        if rst_n == 0:
            self.seq = 0

    def reset(self):
        self.add(rst_n=0)

    def package(self, ctl, operands, stalls=0):
        self.add(step=True, issue=True, ctl=ctl, operands=operands)
        for _ in range(stalls):
            self.add(step=False, issue=False, ctl=self.random_ctl(), operands=operands)
        self.add(step=True, issue=False, ctl=self.random_ctl(), operands=operands)

    def chain(self, items):
        if not items:
            return
        self.add(step=True, issue=True, ctl=items[0][0], operands=items[0][1])
        previous = items[0][1]
        for ctl, operands in items[1:]:
            self.add(step=True, issue=True, ctl=ctl, operands=previous)
            previous = operands
        self.add(step=True, issue=False, ctl=self.random_ctl(), operands=previous)


def _kind_values():
    return {"zero": 0, "one": 1, "minus1": MASK, "max": TOP - 1,
            "min": TOP, "other": 0x13579BDF}


def _operands(builder, a, b, salt):
    values = [a & MASK, b & MASK]
    while len(values) < 4:
        value = (0x2468ACE1 + salt * 0x10203 + len(values) * 0x314159) & MASK
        while value in values:
            value = (value + 1) & MASK
        values.append(value)
    return tuple(values) + (salt & 1,)


def _all_results(t):
    kinds = _kind_values()
    for name in ("add", "sub", "adc", "sbc", "and", "or", "xor", "eq", "ne",
                 "ge", "lt", "geu", "ltu", "mul"):
        for ia, ka in enumerate(kinds):
            for ib, kb in enumerate(kinds):
                t.package(pack_ctl(name, 0, (ia + ib) & 31),
                          _operands(t, kinds[ka], kinds[kb], ia * 7 + ib),
                          stalls=1 if (ia + ib) % 9 == 0 else 0)
    for name in ("clb", "clz", "exts8", "exts16", "extu8", "extu16", "eqz",
                 "nez", "abs", "jnzd", "mova"):
        for index, kind in enumerate(kinds):
            for use in (False, True):
                t.package(pack_ctl(name, 0, index, use, 0x155 + index),
                          _operands(t, kinds[kind], kinds["other"], index + 100))


def _extensions_and_shifts(t):
    for width in (8, 16):
        for sign in (0, 1):
            low = (1 << (width - 1)) - 1 if sign == 0 else 1 << (width - 1)
            value = low | ((1 if sign == 0 else 0) << width)
            for name in (f"exts{width}", f"extu{width}"):
                t.package(pack_ctl(name), _operands(t, value, 0x10203040, width + sign))
    shifts = (0, 1, MASK, 31, MASK - 30, 32, MASK - 31, 33, MASK - 32,
              TOP - 1, TOP)
    for name in ("lshl", "ashl"):
        for shift in shifts:
            for sign in (0, 1):
                value = 0x40000001 | (TOP if sign else 0)
                t.package(pack_ctl(name), _operands(t, value, shift, shift + sign + 200))
    for name in ("add", "movi"):
        for index, imm in enumerate((-1024, 1023, 0, -1)):
            t.package(pack_ctl(name, 0, index, True, imm),
                      _operands(t, 0x12345670 + index, 0x76543210 + index, index + 300))


def _destinations(t):
    for cls, idx in ((0, 3), (7, 10), (8, 2)):
        t.package(pack_ctl("add", cls, idx), _operands(t, 7, 9, cls + idx + 400))
    for name in ("seleqz", "selnez"):
        for index, r27 in enumerate((0, 1, TOP, 0x2468ACE0)):
            t.package(pack_ctl(name), (0x11223344, 0x55667788, r27, 0x99AABBCC,
                                       index & 1))


def _divs(t):
    for divisor in (0, 1, MASK, 0x12345679):
        items = []
        quotient = 0xA5A5A5A5
        remainder = 0
        for index in range(32):
            operands = (remainder, divisor, 0x10203040, quotient, index & 1)
            items.append((pack_ctl("divs", 0, 4), operands))
            shifted = ((remainder << 1) | (quotient >> 31)) & MASK
            enough = shifted >= divisor
            remainder = shifted - divisor if enough else shifted
            quotient = ((quotient << 1) | int(enough)) & MASK
        t.chain(items)
    for values in ((0x90000000, 0x10000000, 0x22222222),
                   (1, 0x90000000, 0x22222222),
                   (0x80000000, 0x40000000, 0x33333333),
                   (0x80000000, 0x80000000, 0x44444444)):
        t.package(pack_ctl("divs", 0, 31),
                  (values[0], values[1], 0x33333333, values[2], 0))
    t.package(pack_ctl("divs", 0, 4), (TOP, MASK, 0x44444444, 0, 0))
    t.package(pack_ctl("divs", 0, 4), (TOP, 0, 0x55555555, 0, 0))
    t.package(pack_ctl("divs", 0, 31), (0x80000001, 0x10000000,
                                         0x66666666, 0x80000000, 0))
    t.package(pack_ctl("divs", 0, 31),
              (0xB5B0B7AB, 0x609C581D, 0x22222222, 0x5311BC59, 0))
    t.package(pack_ctl("divs", 0, 31),
              (0x9329DC0C, 0x2ADC3184, 0x33333333, 0x02D6B894, 0))
    t.chain([(pack_ctl("divs", 0, 4),
              _operands(t, 0x12345678, 7, 1800)),
             (pack_ctl("add", 7, 10),
              _operands(t, 0x89ABCDEF, 11, 1801))])


def _stall_package(t, control, operands, stalls):
    t.add(step=True, issue=True, ctl=control, operands=operands)
    for _ in range(stalls):
        t.add(step=False, issue=False, ctl=t.random_ctl(), operands=operands)
    t.add(step=True, issue=False, ctl=t.random_ctl(), operands=operands)


def _stall_every_operation(t):
    for index, name in enumerate(OPS):
        use = name == "movi"
        cls = 0
        if name == "divs":
            cls = 0
        control = pack_ctl(name, cls, index & 31, use, index - 16)
        operands = _operands(t, index * 17, index * 19 + 3, 600 + index)
        _stall_package(t, control, operands, 1)
        _stall_package(t, control, operands, 3)


def _continuous_operation_pairs(t):
    for index, name in enumerate(OPS):
        next_name = OPS[(index + 1) % len(OPS)]
        first_use = name == "movi"
        next_use = next_name == "movi"
        first_cls = 0 if name == "divs" else index % 9
        second_cls = 0 if next_name == "divs" else (index + 1) % 9
        first = pack_ctl(name, first_cls, index & 31, first_use, index - 10)
        second = pack_ctl(next_name, second_cls, (index + 1) & 31,
                          next_use, index + 11)
        first_operands = _operands(t, index + 31, index + 47, 700 + index)
        second_operands = _operands(t, index + 53, index + 71, 800 + index)
        t.add(step=True, issue=True, ctl=first, operands=first_operands)
        t.add(step=True, issue=True, ctl=second, operands=first_operands)
        t.add(step=True, issue=False, ctl=t.random_ctl(), operands=second_operands)


def _carry_and_mul_cases(t):
    signs = ((0x12345678, 0x23456789), (0x92345678, 0x23456789),
             (0x12345678, 0xA3456789), (0x92345678, 0xA3456789))
    for index, (a, b) in enumerate(signs):
        _stall_package(t, pack_ctl("mul", index % 3, index),
                       _operands(t, a, b, 900 + index), 1)
    for name in ("add", "sub", "adc", "sbc", "abs", "jnzd"):
        for carry in (0, 1):
            _stall_package(t, pack_ctl(name), (MASK, 1, 0x22222222,
                                               0x33333333, carry), 1)
    for name in ("adc", "sbc"):
        t.chain([(pack_ctl(name), (MASK if name == "adc" else 0,
                                   1 if name == "adc" else MASK, 3, 4, 0)),
                 (pack_ctl(name), (5, 6, 7, 8, 1))])
        t.chain([(pack_ctl(name), (0, 0, 3, 4, 0)),
                 (pack_ctl(name), (5, 6, 7, 8, 0))])


def _multiplications(t, count=3000):
    """Products with several ones in both operands.

    The formal environment does not prove them, so a carry that is lost only for rare
    operands must show up here in every run and not depend on the seed.
    """
    corner_bytes = (0x00, 0x01, 0x7F, 0x80, 0xFE, 0xFF)

    def operand(index):
        if index % 2:
            return t.rng.getrandbits(32)
        value = 0
        for _ in range(4):
            byte = (t.rng.choice(corner_bytes) if t.rng.randrange(4)
                    else t.rng.getrandbits(8))
            value = value << 8 | byte
        return value

    def cross_pair():
        """Operands whose two cross products have chosen low halves.

        Odd low halves have an inverse modulo 2 ** 16, which gives the high halves.
        """
        a_low, b_low = (t.rng.getrandbits(16) | 1 for _ in range(2))
        cross = [t.rng.choice(corner_bytes) << 8 | t.rng.choice(corner_bytes)
                 for _ in range(2)]
        a_high = cross[0] * pow(b_low, -1, 1 << 16) & 0xFFFF
        b_high = cross[1] * pow(a_low, -1, 1 << 16) & 0xFFFF
        return a_high << 16 | a_low, b_high << 16 | b_low

    items = []
    for index in range(count):
        pair = (cross_pair() if index % 3 == 0 else
                (operand(index), operand(index)))
        items.append((pack_ctl("mul", 0, index & 31), pair + t.random_operands()[2:]))
    t.chain(items)


def _pipeline_cases(t):
    e2_operands = _operands(t, 101, 103, 1000)
    e1_operands = _operands(t, 107, 109, 1001)
    for e1_name, e1_cls, e1_idx in (("mul", 8, 2), ("add", 7, 10)):
        t.add(step=True, issue=True, ctl=pack_ctl("mul", 0, 1),
              operands=e2_operands)
        t.add(step=True, issue=True, ctl=pack_ctl(e1_name, e1_cls, e1_idx),
              operands=e2_operands)
        for _ in range(5):
            t.add(step=False, issue=False, ctl=t.random_ctl(), operands=e1_operands)
        t.add(step=True, issue=False, ctl=t.random_ctl(), operands=e1_operands)
    t.add(step=True, issue=True, ctl=pack_ctl("mul", 0, 12), operands=e2_operands)
    t.add(step=True, issue=True, ctl=pack_ctl("add", 0, 13), operands=e2_operands)
    t.add(step=False, issue=False, ctl=t.random_ctl(), operands=e1_operands)
    t.add(step=True, issue=False, ctl=t.random_ctl(), operands=e1_operands)
    t.add(step=False, issue=False, ctl=pack_ctl("add"), operands=e1_operands)
    t.add(step=True, issue=True, ctl=pack_ctl("add", 0, 14), operands=e1_operands)
    t.add(step=True, issue=False, ctl=t.random_ctl(), operands=e1_operands)
    for _ in range(11):
        t.add(step=True, issue=False, ctl=t.random_ctl(),
              operands=t.random_operands(False))
    t.add(step=True, issue=True, ctl=pack_ctl("add", 0, 15),
          operands=e1_operands)
    for cls, idx, salt in ((0, 3, 1010), (7, 10, 1011), (8, 2, 1012)):
        _stall_package(t, pack_ctl("mul", cls, idx),
                       _operands(t, 29 + salt, 31 + salt, salt), 1)
    t.add(step=True, issue=True, ctl=pack_ctl("mul", 0, 4),
          operands=_operands(t, 17, 19, 1020))
    t.add(rst_n=0)
    t.add(step=True, issue=True, ctl=pack_ctl("mul", 0, 5),
          operands=_operands(t, 23, 29, 1021))
    t.add(step=True, issue=True, ctl=pack_ctl("add", 0, 6),
          operands=_operands(t, 31, 37, 1022))
    t.add(rst_n=0)
    t.add(step=True, issue=True, ctl=pack_ctl("mul", 0, 7), operands=e2_operands)
    t.add(step=True, issue=True, ctl=pack_ctl("add", 0, 8), operands=e2_operands)
    t.add(step=False, issue=False, ctl=t.random_ctl(), operands=e1_operands)
    t.add(rst_n=0)


def _mul_carry_and_pipeline(t):
    _carry_and_mul_cases(t)
    _multiplications(t)
    _pipeline_cases(t)
    _stall_every_operation(t)
    _continuous_operation_pairs(t)


def directed():
    t = Builder(0xA1A)
    t.reset()
    _all_results(t)
    _extensions_and_shifts(t)
    _destinations(t)
    _divs(t)
    _mul_carry_and_pipeline(t)
    t.add(rst_n=0)
    t.beats[-1]["pipe_i"] = pack_pipe(True, True, 0)
    t.beats[-1]["ctl_i"] = pack_ctl("add")
    return t.beats


def random_trace(seed, cycles=5000):
    rng = random.Random(seed)
    t = Builder(seed ^ 0xA1A)
    t.reset()
    pending_ctl = None
    pending_operands = None
    stall_remaining = 0
    stalled_reset_seen = False
    alternate_remaining = 0
    stall_hold = None
    one_stall_mul_count = 0

    def choose_control(previous_ctl=None):
        nonlocal one_stall_mul_count
        weighted = OPS + ("mul", "mul", "adc", "adc", "sbc", "sbc",
                          "divs", "divs", "add", "sub")
        previous_name = (OPS[unpack_ctl_local(previous_ctl)["op"]]
                         if previous_ctl is not None else None)
        if one_stall_mul_count < 6 and previous_name == "mul":
            name = "add"
        elif one_stall_mul_count < 6 and previous_name is not None:
            name = "mul"
        else:
            name = rng.choice(weighted)
        cls = rng.randrange(10)
        idx = rng.randrange(32)
        if name == "divs":
            cls = 0
            idx = 31 if rng.random() < 0.15 else rng.randrange(31)
        if name == "nop":
            cls = rng.randrange(16)
        use = name == "movi" or (name == "add" and rng.random() < 0.35) or (
            name in ONE_OPERAND and rng.random() < 0.5)
        imm = rng.randrange(-1024, 1024)
        return pack_ctl(name, cls, idx, use, imm)

    def choose_operands(control, previous):
        decoded = unpack_ctl_local(control)
        name = OPS[decoded["op"]]
        if previous is not None and name in ("adc", "sbc"):
            old_ctl, old_ops = previous
            old_name = OPS[unpack_ctl_local(old_ctl)["op"]]
            if old_name == name:
                old_rhs = (unpack_ctl_local(old_ctl)["imm"] & MASK
                           if unpack_ctl_local(old_ctl)["use"] else old_ops[1])
                if name == "adc":
                    carry = (old_ops[0] + old_rhs + old_ops[4]) >> 32
                else:
                    carry = int(old_ops[0] < old_rhs + old_ops[4])
                values = list(t.random_operands())
                values[4] = carry
                return tuple(values)
        if previous is not None and name == "divs" and rng.random() < 0.65:
            old_ctl, old_ops = previous
            old_decoded = unpack_ctl_local(old_ctl)
            old_name = OPS[old_decoded["op"]]
            if old_name == "divs" and not old_decoded["use"]:
                rem, quotient, _ = div_step_local(old_ops[0], old_ops[3], old_ops[1])
                return (rem, old_ops[1], rng.getrandbits(32), quotient,
                        rng.getrandbits(1))
        if name == "jnzd" and rng.random() < 0.35:
            return _operands(t, 0, rng.getrandbits(32), rng.randrange(1 << 20))
        if rng.random() < 0.30:
            values = rng.sample((0, 1, MASK, TOP - 1, TOP), 2)
            return _operands(t, values[0], values[1], rng.randrange(1 << 20))
        return t.random_operands()

    def unpack_ctl_local(value):
        imm = value & 0x7FF
        return {"op": value >> 21 & 31, "cls": value >> 17 & 15,
                "idx": value >> 12 & 31, "use": value >> 11 & 1,
                "imm": imm - 2048 if imm & 0x400 else imm}

    def div_step_local(rem, quotient, divisor):
        shifted = ((rem << 1) | (quotient >> 31)) & MASK
        enough = shifted >= divisor
        return (shifted - divisor if enough else shifted,
                ((quotient << 1) | int(enough)) & MASK, enough)

    def choose_stalls(block, previous_ctl=None):
        nonlocal one_stall_mul_count
        if (previous_ctl is not None and one_stall_mul_count < 6 and
                OPS[unpack_ctl_local(previous_ctl)["op"]] == "mul"):
            one_stall_mul_count += 1
            return 1
        if block == 0:
            return 0
        if block == 1:
            return 6
        if (previous_ctl is not None and
                OPS[unpack_ctl_local(previous_ctl)["op"]] == "mul"):
            return 3
        return 1 if rng.random() < 0.25 else 0

    for index in range(cycles):
        block = index // 500
        reset = rng.random() < 0.02
        if (pending_ctl is not None and stall_remaining and
                (rng.random() < 0.04 or (index > 1000 and not stalled_reset_seen))):
            reset = True
        if reset:
            stalled_reset_seen = stalled_reset_seen or bool(stall_remaining)
            t.reset()
            pending_ctl = None
            pending_operands = None
            stall_remaining = 0
            alternate_remaining = 0
            stall_hold = None
            continue
        if pending_ctl is not None and stall_remaining:
            t.add(step=False, issue=False, ctl=t.random_ctl(), operands=pending_operands)
            stall_hold = pending_operands
            stall_remaining -= 1
            continue
        if pending_ctl is not None and rng.random() < 0.92:
            current_operands = stall_hold if stall_hold is not None else pending_operands
            stall_hold = None
            previous_ctl = pending_ctl
            next_ctl = choose_control(pending_ctl)
            next_operands = choose_operands(next_ctl, (pending_ctl, pending_operands))
            t.add(step=True, issue=True, ctl=next_ctl, operands=current_operands)
            pending_ctl = next_ctl
            pending_operands = next_operands
            stall_remaining = choose_stalls(block, previous_ctl)
            continue
        if pending_ctl is not None:
            t.add(step=True, issue=False, ctl=t.random_ctl(), operands=pending_operands)
            pending_ctl = None
            pending_operands = None
            stall_hold = None
        else:
            if alternate_remaining:
                issue = alternate_remaining % 2 == 1
                t.add(step=True, issue=issue, ctl=t.random_ctl(legal=True),
                      operands=t.random_operands(False))
                alternate_remaining -= 1
                continue
            if rng.random() < 0.08:
                t.add(step=True, issue=False, ctl=t.random_ctl(legal=True),
                      operands=t.random_operands(False))
                alternate_remaining = 5
                continue
            if rng.random() < 0.20:
                t.add(step=rng.randrange(2), issue=False, ctl=t.random_ctl(),
                      operands=t.random_operands())
            else:
                pending_ctl = choose_control()
                pending_operands = choose_operands(pending_ctl, None)
                t.add(step=True, issue=True, ctl=pending_ctl,
                      operands=pending_operands)
                stall_remaining = choose_stalls(block, None)
    if pending_ctl is not None:
        t.add(step=True, issue=False, ctl=t.random_ctl(), operands=pending_operands)
    active = False
    stalled = False
    held = None
    for beat in t.beats:
        if not beat["rst_n"]:
            active = False
            stalled = False
            held = None
            continue
        if active and stalled:
            for name, value in zip(("a_i", "b_i", "r27_i", "r31_i", "carry_i"), held):
                beat[name] = value
        step = bool(beat["pipe_i"] >> 5 & 1)
        issue = bool(beat["pipe_i"] >> 4 & 1)
        if not step and active:
            if not stalled:
                held = tuple(beat[name] for name in
                             ("a_i", "b_i", "r27_i", "r31_i", "carry_i"))
            stalled = True
        elif step:
            stalled = False
            active = issue
    return t.beats


def illegal():
    result = []
    cases = [("issue", None), ("sequence", None)]
    cases += [("operand", field) for field in range(5)]
    cases += [("movi_use", None), ("other_use", None), ("divs_dst", None)]
    for index, (kind, field) in enumerate(cases):
        t = Builder(0xD40 + index)
        t.reset()
        ctl = pack_ctl("add")
        operands = _operands(t, 7, 9, 900 + index)
        t.package(ctl, operands)
        post_operands = t.random_operands(False)
        if kind == "issue":
            t.add(step=False, issue=True, ctl=ctl, operands=operands)
        elif kind == "sequence":
            t.add(step=True, issue=True, ctl=ctl, operands=operands, seq=7)
        elif kind == "operand":
            t.add(step=True, issue=True, ctl=ctl, operands=operands)
            t.add(step=False, issue=False, ctl=t.random_ctl(), operands=operands)
            changed = list(operands)
            changed[field] ^= 1
            post_operands = tuple(changed)
            t.add(step=False, issue=False, ctl=t.random_ctl(), operands=post_operands)
        elif kind == "movi_use":
            t.add(step=True, issue=True,
                  ctl=pack_ctl("movi", 0, 1, False, 0), operands=operands)
        elif kind == "other_use":
            t.add(step=True, issue=True,
                  ctl=pack_ctl("sub", 0, 1, True, 0), operands=operands)
        else:
            t.add(step=True, issue=True, ctl=pack_ctl("divs", 1, 1),
                  operands=operands)
        for _ in range(7):
            t.add(step=True, issue=False, ctl=t.random_ctl(),
                  operands=post_operands)
        t.reset()
        for _ in range(4):
            t.package(pack_ctl("add"), t.random_operands())
        result.append(t.beats)
    return result
