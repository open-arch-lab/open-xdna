"""Cycle reference model for the scalar ALU."""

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


def legal_ctl(control):
    """Whether the decoder can give this control word (PIPE_ENV_CTL)."""
    op = OPS[control["op"]]
    if op == "nop":
        return True
    if op == "movi" and not control["use"]:
        return False
    if control["use"] and op not in ("movi", "add") + ONE_OPERAND:
        return False
    return control["cls"] == 0 if op == "divs" else control["cls"] <= 9


def unpack_ctl(value):
    imm = value & 0x7FF
    return {"op": value >> 21 & 31, "cls": value >> 17 & 15,
            "idx": value >> 12 & 31, "use": value >> 11 & 1,
            "imm": imm - 2048 if imm & 0x400 else imm}


def signed32(value):
    return value - (1 << 32) if value & TOP else value


def unsigned(value):
    return value & MASK


def pack_swr(we, dst=0, data=0, stg=0):
    return (int(we) << 45) | ((dst & 0x1FF) << 36) | ((data & MASK) << 4) | (stg & 15)


def pack_bitu(we, value=0):
    return (int(we) << 1) | int(value)


def leading_count(value, ones):
    value &= MASK
    target = 1 if ones else 0
    count = 0
    for bit in range(31, -1, -1):
        if ((value >> bit) & 1) != target:
            break
        count += 1
    return count


def div_step(rem, quotient, divisor):
    shifted = ((rem << 1) | (quotient >> 31)) & MASK
    enough = shifted >= divisor
    return (shifted - divisor if enough else shifted,
            ((quotient << 1) | int(enough)) & MASK, enough)


def alu_result(control, values):
    op = control["op"]
    a, b, r27, r31, carry = values
    imm = unsigned(control["imm"])
    rhs = imm if control["use"] else b
    name = OPS[op]
    if name == "add":
        total = a + rhs
        return total & MASK, (total >> 32) & 1
    if name == "sub":
        return (a - rhs) & MASK, int(a < rhs)
    if name == "adc":
        total = a + rhs + carry
        return total & MASK, (total >> 32) & 1
    if name == "sbc":
        return (a - rhs - carry) & MASK, int(a < rhs + carry)
    if name == "and":
        return a & rhs, None
    if name == "or":
        return a | rhs, None
    if name == "xor":
        return a ^ rhs, None
    if name == "eq":
        return int(a == rhs), None
    if name == "ne":
        return int(a != rhs), None
    if name == "ge":
        return int(signed32(a) >= signed32(rhs)), None
    if name == "lt":
        return int(signed32(a) < signed32(rhs)), None
    if name == "geu":
        return int(a >= rhs), None
    if name == "ltu":
        return int(a < rhs), None
    if name in ("lshl", "ashl"):
        signed_rhs = signed32(rhs)
        if signed_rhs >= 0:
            return (a << (rhs & 31)) & MASK, None
        amount = ((-signed_rhs) & MASK) & 31
        if name == "lshl":
            return a >> amount, None
        return (signed32(a) >> amount) & MASK, None
    if name == "clb":
        return leading_count(a, bool(a & TOP)), None
    if name == "clz":
        return leading_count(a, False), None
    if name == "exts8":
        value = a & 0xFF
        return value | (0xFFFFFF00 if value & 0x80 else 0), None
    if name == "exts16":
        value = a & 0xFFFF
        return value | (0xFFFF0000 if value & 0x8000 else 0), None
    if name == "extu8":
        return a & 0xFF, None
    if name == "extu16":
        return a & 0xFFFF, None
    if name == "eqz":
        return int(a == 0), None
    if name == "nez":
        return int(a != 0), None
    if name == "abs":
        return ((-signed32(a)) if signed32(a) < 0 else signed32(a)) & MASK, int(bool(a & TOP))
    if name == "divs":
        rem, quotient, _ = div_step(a, r31, rhs)
        return rem, quotient
    if name == "seleqz":
        return (a if r27 == 0 else rhs) & MASK, None
    if name == "selnez":
        return (a if r27 != 0 else rhs) & MASK, None
    if name == "jnzd":
        return (a - 1) & MASK, int(a != 0)
    if name == "movi":
        return rhs, None
    if name == "mova":
        return a, None
    return 0, None


class AluModel:
    def __init__(self):
        self.defined = False
        self.bad = False
        self.e1 = None
        self.e2 = None
        self.sequence = 0
        self.stall_active = False
        self.stall_values = None

    def _undefined(self):
        return {"wr_o": None, "wr31_o": None, "mul_o": None, "carry_o": None}

    @staticmethod
    def _swr(value, data_defined=True):
        full = (1 << 46) - 1
        we_mask = 1 << 45
        data_mask = MASK << 4
        if not value & we_mask:
            return value, we_mask
        if not data_defined:
            return value, full ^ data_mask
        return value, full

    @staticmethod
    def _bit(value, value_defined=True):
        if not value & 2:
            return value, 2
        return value, 3 if value_defined else 2

    def comb(self, values):
        if not self.defined or self.bad:
            return self._undefined()
        operands = tuple(values[name] & MASK for name in
                         ("a_i", "b_i", "r27_i", "r31_i")) + (values["carry_i"] & 1,)
        changed = self.stall_active and operands != self.stall_values
        wr = pack_swr(0)
        wr31 = pack_swr(0)
        carry = pack_bitu(0)
        if self.e1 is not None:
            control = self.e1[0]
            name = OPS[control["op"]]
            dst = (control["cls"] << 5) | control["idx"]
            if name not in ("nop", "mul"):
                result, carry_value = alu_result(control, operands)
                wr = pack_swr(1, dst, result, 1)
                if name == "divs":
                    rem, quotient, _ = div_step(operands[0], operands[3],
                                                unsigned(control["imm"])
                                                if control["use"] else operands[1])
                    result = rem | quotient if dst == 31 else rem
                    wr = pack_swr(1, dst, result, 1)
                    wr31 = pack_swr(1, 31, result if dst == 31 else quotient, 1)
                    carry_value = None
                if carry_value is not None:
                    carry = pack_bitu(1, carry_value)
        if self.e2 is not None:
            control, old_operands = self.e2
            result = (signed32(old_operands[0]) * signed32(old_operands[1])) & MASK
            dst = (control["cls"] << 5) | control["idx"]
            mul = pack_swr(1, dst, result, 2)
        else:
            mul = pack_swr(0)
        if changed:
            return {"wr_o": self._swr(wr, False),
                    "wr31_o": self._swr(wr31, False),
                    "mul_o": self._swr(mul),
                    "carry_o": self._bit(carry, False)}
        return {"wr_o": self._swr(wr), "wr31_o": self._swr(wr31),
                "mul_o": self._swr(mul), "carry_o": self._bit(carry)}

    def _violation(self, values):
        pipe = values["pipe_i"]
        step, issue, seq = pipe >> 5 & 1, pipe >> 4 & 1, pipe & 15
        control = unpack_ctl(values["ctl_i"])
        if issue and not step:
            return True
        if issue and seq != self.sequence:
            return True
        if issue and not legal_ctl(control):
            return True
        operands = tuple(values[name] & MASK for name in
                         ("a_i", "b_i", "r27_i", "r31_i")) + (values["carry_i"] & 1,)
        return self.stall_active and operands != self.stall_values

    def step(self, values):
        if not values["rst_n"]:
            self.defined = True
            self.bad = False
            self.e1 = None
            self.e2 = None
            self.sequence = 0
            self.stall_active = False
            self.stall_values = None
            return
        if not self.defined or self.bad:
            return
        if self._violation(values):
            self.bad = True
            return
        pipe = values["pipe_i"]
        step, issue = pipe >> 5 & 1, pipe >> 4 & 1
        operands = tuple(values[name] & MASK for name in
                         ("a_i", "b_i", "r27_i", "r31_i")) + (values["carry_i"] & 1,)
        if step:
            self.stall_active = False
            self.e2 = ((self.e1[0], operands) if self.e1 is not None and
                       OPS[self.e1[0]["op"]] == "mul" else None)
            if issue:
                self.e1 = (unpack_ctl(values["ctl_i"]),)
                self.sequence = (self.sequence + 1) & 15
            else:
                self.e1 = None
        elif self.e1 is not None:
            if not self.stall_active:
                self.stall_values = operands
            self.stall_active = True
