"""Input contracts at the ct_dcmp pins, including CT pipeline section 8."""

from dataclasses import dataclass

from ct_dcmp_model import decode


OPERANDS = ("addr_i", "dp_i", "ru_i", "unpack_sign_i")


def valid_ldb(word):
    """ISA 5.1, 5.5 and 6.4. Check fixed bits as well as register ranges."""
    dst = word >> 2 & 31
    if word & 3 == 3:   # vldb.4x
        return bool(word & 128) and (word >> 8 & 3) < 3 and word >> 11 < 24 and dst < 24
    if word & 1:
        return False
    if word & 128:      # vldb.unpack, 3D has only four modifier pairs
        return dst < 24 and (word >> 8 & 0x13) != 0x13
    if word >> 7 & 15 == 4:      # vunpack
        return dst < 24 and word >> 11 < 24
    if word & 0x183 != 0x100:    # stream operations
        return False
    return dst == 0 or (word & 0x800 and dst < (8 if word & 0x600 else 24))


def memory_control(word, store):
    """DEC_TIER2, ISA 5.6 / 6.4. Other valid slots still have to be issuable."""
    ag, reg = word >> 12, word >> 3 & 31
    address = (ag & 7) in (2, 3, 4, 6) or (ag & 3) == 1 or (ag & 39) == 0
    if not store:
        return address and ((word & 7 == 4 and reg < 18) or
                            (word & 0x107 == 0x100 and reg >> 1 < 9) or
                            (word & 0xf07 == 0x200 and reg < 18))
    cm = word & 15 == 2 and reg >> 1 < 9
    bm = word & 7 == 6 and reg < 18
    pack = word & 0x30f == 10 and reg >> 1 < 12
    if address and (cm or bm or pack or (word & 0xf07 == 0x407 and reg < 18)):
        return True
    if word >> 16 < 24:
        if ag & 15 == 7 and (cm or bm):
            return True
        if ag & 15 == 15 and pack:
            return True
        if ag & 15 == 0 and word & 0xf07 == 7 and reg < 18:
            return True
        if ag & 31 == 15 and cm:
            return True
        if ag & 15 == 0 and word & 0x303 == 1:
            return (word >> 2 & 63) < 36 if ag & 16 else reg < 24
    return False


def scalar_destination(reg):
    """ISA 2.2.1, mMvSclDst."""
    tag, idx = reg & 7, reg >> 3
    return (not reg & 1 or reg & 15 == 3 or reg & 31 == 11 or
            (tag == 1 and idx < 12) or (tag == 5 and idx < 10) or
            (tag == 7 and idx in (0, 2, 4, 8, 10, 12)))


def valid_mv(word):
    """DEC_TIER2, ISA 6.2 to 6.4."""
    dst, mid, op = word >> 18, word >> 15 & 7, word >> 10 & 31
    a, b, size = word >> 6 & 15, word >> 2 & 15, word & 3
    if size == 3:
        if a >= 12:      # vpush.lo
            return dst < 12 and b < 12
        return b < 12 and (mid == 4 or (dst < 12 and mid != 6))
    if b < 12:           # arithmetic, select and compare
        if max(dst, a) >= 12 or op in (1, 3, 31):
            return False
        if op in (0, 2, 19, 23) and mid:
            return False
        if op in (6, 7, 14, 15, 27) and a:
            return False
        if op in (15, 24, 25, 26, 28, 29, 30) and dst:
            return False
        if op in (18, 22, 26, 30):
            return size == 1
        return op not in (19, 23) or size == 2
    if size == 1:
        if b == 13:
            return a < 12 and (word >> 13 & 3 == 3 or scalar_destination(word >> 15))
        if b == 15 and not mid & 1:     # broadcast, with or without shuffle
            return (a in (0, 4) and dst < 12) or a == 12
        return max(a, dst) < 12 and (b != 12 or not mid & 1)
    if size == 2 and b == 14:           # vsrsm
        return word >> 17 < 24 and op < 18 and not a & 3
    if size == 2 and b == 15:           # vups and vconv
        sel, src = word >> 11 & 3, word >> 6 & 31
        if sel < 2:
            return word >> 17 < 18 and src < 24 and (sel or not (word >> 11 & 63))
        return word >> 17 in range(0, 18, 2) and (a < 12 if sel == 2 else src < 24)
    return False


def valid_vec(word):
    """DEC_TIER2, ISA 6.1 and 7.2 to 7.3."""
    acc, core, dst = word >> 16 & 31, word >> 8 & 255, word >> 3 & 31
    product = core >> 4 < 12 or core & 15 >= 12
    if word & 1:
        if core == 0xf0 and word & 7 == 1:
            return dst < 18 and (acc < 18 or word >> 16 == 31)
        return product and dst < 18 and (acc < 18 or (acc == 31 and not word & 2))
    if word & 2:
        return acc < 18 and dst < 18 and core & 127 < 18
    if dst >> 1 >= 9:
        return False
    if product:
        return acc >> 1 < 9 or (acc == 30 and not word & 4)
    if 0xe0 <= core <= 0xe8:
        return acc in range(0, 18, 2)
    if core == 0xf0:
        return ((word >> 21 == 0 and acc in range(0, 18, 2) and word & 15 == 0) or
                (acc in range(1, 18, 2) and word & 15 == 4) or
                (word >> 16 == 0 and word & 15 == 8))
    return False


def valid_control(slot, enabled):
    # The 128-bit packet format can carry any subset of these slots.
    checks = {"ldb": valid_ldb, "lda": lambda w: memory_control(w, False),
              "st": lambda w: memory_control(w, True), "mv": valid_mv, "vec": valid_vec}
    return all(not slot[name + "_v"] or (enabled and check(slot[name]))
               for name, check in checks.items())


@dataclass
class Load:
    unpack: bool
    refill: bool = False
    value: int | None = None


class Environment:
    def __init__(self, ports, *, rtl=False):
        self.ports = ports
        self.rtl = rtl
        if not rtl:
            # DryBench can draw different noise at ports.now() and at the edge.
            # Keep the registered stall sample that was visible before issue.
            ports.dry_stall = None
        self.started = False
        self.stalls = 0
        self.enabled = ports.params["TIER2"]
        self.seq = 0
        self.previous = None
        self.loads = [None] * 8

    def check(self, inputs, outputs):
        """Check the first reset cycle before discarding outstanding loads."""
        broken = set()
        pipe, slot = inputs["pipe_i"], inputs["t2_i"]
        step, issued = pipe["step"], pipe["iss"]
        stall = outputs["stall_o"]
        if self.rtl:
            # DCMP_LIVE is an output obligation even when the position is lost.
            # Count the first reset clock too, then clear on its trailing edge.
            self.stalls = self.stalls + 1 if self.started and stall else 0
            if self.stalls >= 5:
                raise AssertionError("DCMP_LIVE: stall_o high for five consecutive clocks")
            if not inputs["rst_n"]:
                self.started = True
                self.stalls = 0
        elif self.ports.dry_stall is not None:
            stall = self.ports.dry_stall
            self.ports.dry_stall = None
        if not self.enabled and slot["ldb_v"]:
            broken.add("DCMP_ENV_OFF")
        if (step and stall) or (issued and (not step or pipe["seq"] != self.seq)):
            broken.add("PIPE_ENV_STEP")
        if issued and not valid_control(slot, self.enabled):
            broken.add("PIPE_ENV_CTL")

        held = self.previous and not self.previous["pipe_i"]["step"]
        if held and inputs["rst_n"] and any(inputs[n] != self.previous[n] for n in OPERANDS):
            broken.add("PIPE_ENV_OPND")

        # DCMP_ENV_RAW. Remember the first valid sample for each individual load.
        # Only a refill, never an unpack, has an early return.
        for stage, port in ((6, "raw_b6_i"), (7, "raw_b_i")):
            load = self.loads[stage]
            if load and (stage == 7 or (held and load.refill)):
                if load.value is not None and load.value != inputs[port]:
                    broken.add("DCMP_ENV_RAW")
                load.value = inputs[port]

        # No quiesce_i, idle_o or tile_rst_n, so PIPE_ENV_QUIESCE places no
        # restriction on the duration or start of a core reset here.
        if not inputs["rst_n"]:
            self.previous = None
            self.loads = [None] * 8
            self.seq = 0
        else:
            self.previous = inputs.copy()
            if step:
                first = self.loads[1]
                if first and not first.unpack:
                    first.refill = not outputs["skip_o"]
                    if not first.refill:
                        self.loads[1] = None
                inst = decode(slot["ldb"]) if issued and slot["ldb_v"] else None
                load = Load(inst.op == "vldb.unpack") if inst and inst.op != "vunpack" else None
                self.loads = [None, load] + self.loads[1:7]
                self.seq = (self.seq + issued) % 16
        return broken
