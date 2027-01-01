"""Assumptions on the issued control word and live operands, checked at each edge."""

from ct_vcvt_model import SRS, WIDTH, decode


def valid_ldb(word):
    """DEC_TIER2, ISA 5.5.1 and 6.4.1."""
    src, dst = word >> 11, (word >> 2) & 31
    if word & 0x83 == 0x83:    # 4x
        return src < 24 and dst < 24 and (word >> 8) & 3 != 3
    if word & 0x81 == 0x80:    # unpack with ag_no_imm
        return dst >> 1 < 12 and word & 0x1300 != 0x1300
    if word & 0x781 == 0x200:    # register unpack
        return src < 24 and dst >> 1 < 12
    if word & 0x183 == 0x100:    # compressed or sparse
        if not word & 0x800:    # reset or fill
            return dst == 0
        return dst < (8 if word & 0x600 else 24)
    return False


def scalar_destination(code):
    """ISA 2.2.1, scalar destinations of vextract."""
    return (not code & 1 or code & 15 == 3 or code & 31 == 11 or
            (code & 7 == 1 and code >> 3 < 12) or (code & 7 == 5 and code >> 3 < 10) or
            code in (0x07, 0x17, 0x27, 0x47, 0x57, 0x67))


def valid_mv(word):
    """DEC_TIER2, ISA 6.2 through 6.4. Check fixed bits and register ranges only."""
    d, mid, op = word >> 18, (word >> 15) & 7, (word >> 10) & 31
    a, b, size = (word >> 6) & 15, (word >> 2) & 15, word & 3
    if size == 3:
        if a >= 12:    # push.lo
            return d < 12 and b < 12
        if mid & 3 == 0:    # shuffle
            return (d < 12 or mid == 4) and b < 12
        return (mid == 2 or mid & 1) and d < 12 and b < 12    # shift
    if size == 1 and b >= 12:
        if b == 13:    # extract
            return a < 12 and ((word >> 13) & 3 == 3 or scalar_destination(word >> 15))
        if b == 15 and not mid & 1:    # broadcast or broadcast/shuffle
            return a in (0, 4, 12) and (d < 12 or a == 12)
        return a < 12 and d < 12 and (b != 12 or not mid & 1)
    if size == 2 and b == 14:    # vsrsm
        return word >> 17 < 24 and op < 18 and a & 3 == 0
    if size == 2 and b == 15:    # vconv or vups
        mode, src, dst = (word >> 11) & 3, (word >> 6) & 31, word >> 17
        if mode == 0:
            return (word >> 11) & 63 == 0 and dst < 18 and (src & 7) < 6
        if mode == 2:
            return dst < 18 and not dst & 1 and a < 12
        return dst < 18 and (mode == 1 or not dst & 1) and (src & 7) < 6
    # Arithmetic, comparisons and selects
    if max(a, b, d) >= 12 or op in (1, 3, 31):
        return False
    if (op in (0, 2, 19, 23) and mid) or (op in (6, 7, 14, 15, 27) and a):
        return False
    if op in (15, 24, 25, 26, 28, 29, 30) and d:
        return False
    if op in (18, 22, 26, 30):
        return size == 1
    return size == 2 if op in (19, 23) else True


def valid_vec(word):
    """DEC_TIER2, ISA 6.1.1, 7.2.2 and 7.3.2."""
    first, second = (word >> 16) & 31, (word >> 3) & 31
    a, b = (word >> 12) & 15, (word >> 8) & 15
    if second >= 18:
        return False
    if word & 3 == 2:    # floating-point accumulator addition
        return first < 18 and word & 0x6000 == 0 and (word >> 8) & 31 < 18
    if a < 12 or b >= 12:    # dense, narrow and wide sparse products
        if word & 1:
            return first < 18 or (first == 31 and not word & 2)
        return first < 18 or (first == 30 and not word & 4)
    if a == 14:    # integer accumulator addition
        return word & 1 == 0 and first < 18 and not first & 1 and b < 9
    if a != 15 or b:
        return False
    if word & 1:    # floating-point negation and clear
        return word & 7 == 1 and (first < 18 or word >> 16 == 31)
    # vmov.d, integer negation and clear
    return ((word & 15 == 0 and word >> 21 == 0 and first < 18 and not first & 1) or
            (word & 15 == 4 and first < 18 and first & 1) or
            (word & 15 == 8 and word >> 16 == 0))


OTHER_SLOTS = {"ldb": valid_ldb, "mv": valid_mv, "vec": valid_vec}


class Environment:
    def __init__(self, ports):
        self.enabled = ports.params["TIER2"]
        self.reset()

    def reset(self):
        self.seq = 0
        self.st = None
        self.s1 = None
        self.loads = [None] * 7
        self.held = None

    def check(self, inputs, outputs):
        broken = set()
        pipe, t2 = inputs["pipe_i"], inputs["t2_i"]
        if not self.enabled and (t2["st_v"] or t2["lda_v"]):
            broken.add("VCVT_ENV_OFF")

        # PIPE_ENV_STEP includes PIPE_ISS and PIPE_SEQ. There is no stall output
        # or quiesce_i, so PIPE_ENV_QUIESCE imposes no reset duration here.
        if pipe["iss"]:
            if not pipe["step"] or pipe["seq"] != self.seq:
                broken.add("PIPE_ENV_STEP")
            # PIPE_ENV_CTL. A full ISA 3.3 bundle can contain all five slots.
            # No constraint on bits of an absent slot, or on a non-issue cycle.
            for slot in ("st", "lda", *OTHER_SLOTS):
                if t2[slot + "_v"]:
                    valid = OTHER_SLOTS[slot](t2[slot]) if slot in OTHER_SLOTS else decode(t2, slot)
                    if not self.enabled or not valid:
                        broken.add("PIPE_ENV_CTL")

        load = self.loads[-1]
        # VCVT_ENV_RAW. No address or memory image is visible at this interface.
        # The whole little-endian word belongs to this E7 access through release.
        if self.held and load and inputs["raw_a_i"] != self.held["raw_a_i"]:
            broken.add("VCVT_ENV_RAW")
        if not inputs["rst_n"]:
            self.reset()
            return broken

        # PIPE_ENV_OPND, PIPE_OPND_HOLD. Only actual readers constrain rs and
        # the shift ports. A simultaneous read of the same s register agrees.
        s7 = load[1] if load else None
        if self.s1 is not None and self.s1 == s7 and inputs["s1_i"] != inputs["s7_i"]:
            broken.add("PIPE_ENV_OPND")
        if self.held:
            if (inputs["cr_i"] != self.held["cr_i"] or
                    (self.s1 is not None and inputs["s1_i"] != self.held["s1_i"]) or
                    (s7 is not None and inputs["s7_i"] != self.held["s7_i"])):
                broken.add("PIPE_ENV_OPND")
            if self.st:
                diff = inputs["op_i"]["rs"] ^ self.held["op_i"]["rs"]
                width = WIDTH[self.st.src]
                if diff & ((1 << width) - 1):
                    broken.add("PIPE_ENV_OPND")
                if diff >> width:
                    broken.add("VCVT_ENV_RS")

        if pipe["step"]:
            self.held = None
            self.st = decode(t2, "st") if pipe["iss"] else None
            self.s1 = None
            if self.st and self.st.op in (*SRS, "vfloor"):
                self.s1 = (t2["st"] >> 10) & 3
            lda = decode(t2, "lda") if pipe["iss"] else None
            shift = (t2["lda"] >> 10) & 3 if lda and lda.op == "vlda.ups" else None
            self.loads = [(lda, shift) if lda else None] + self.loads[:-1]
            self.seq = (self.seq + pipe["iss"]) & 15
        else:
            self.held = inputs
        return broken
