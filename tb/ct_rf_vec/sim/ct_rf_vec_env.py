"""Check the input contract independently of the result scoreboard."""

from ct_rf_vec_model import X, Q, CM


MV_FIELDS = frozenset(("mva", "mvb"))


class ReadAddresses(dict):
    """Keep slot usage with rd_i without adding any fields to the packed port."""

    def __init__(self, noise, reads):
        super().__init__(noise | reads)
        self.mv_sources = MV_FIELDS.intersection(reads)
        self.sparse = "vcq" in reads


def mv_sources(packet):
    """DEC_VRD. vmov has its own source. Bypass flags never enable a read."""
    if packet["vmov_i"]["valid"]:
        return frozenset()
    # Bare pin traces lack the slot opcode. Retain the reference comparisons
    # unless the generator has identified the actual readers.
    return getattr(packet["rd_i"], "mv_sources", MV_FIELDS)


# RFV_ENV_WR, table 2.2. The keys are physical write port numbers.
WRITE_PORTS = {
    0: ((X, Q, CM), (7,)),
    1: ((X, CM), (7,)),
    2: ((X,), (2, 4)),
    3: ((X,), (7,)),
    4: ((X,), (7,)),
    5: ((X,), (2, 4)),
    6: ((CM,), (5, 6)),
    7: ((CM,), (2, 3)),
    8: ((CM,), (7, 9)),
}


def existing(sel):
    """A write mask may address slices individually. Check the last x too."""
    file, idx, mask = sel["file"], sel["idx"], sel["mask"]
    if file == X:
        return idx < 12 and (not mask & 12 or (idx % 2 == 0 and idx + 1 < 12))
    if file == Q:
        return idx < 4 and mask == 1
    return file == CM and idx < 9


def move_width(sel):
    """DEC_VSEL and ISA 6.1.2. Count a q as one transfer slot."""
    masks = {X: (1, 2, 3), Q: (1,), CM: (1, 2, 4, 8, 3, 12, 15)}
    if existing(sel) and sel["mask"] in masks[sel["file"]]:
        return sel["mask"].bit_count()
    return 0


def valid_mv_reads(rd):
    """VMV_DECODE and DEC_VBYP for the sources used by this instruction."""
    users = getattr(rd, "mv_sources", frozenset())
    if "mvb" in users:
        b = rd["mvb"]
        if not (b["file"] == X and b["idx"] < 12 and b["mask"] == 3 and rd["mvb_byp"]):
            return False
    if "mva" not in users:
        return True
    a = rd["mva"]
    if not existing(a):
        return False
    if "mvb" in users:
        return a["file"] == X and a["mask"] == 3 and rd["mva_byp"]
    if a["file"] == CM:  # vsrsm
        return a["mask"] in (3, 12) and not rd["mva_byp"]
    # vups accepts w or x without bypass. vconv can forward wl.
    # A single x can also feed, for example, vextract with bypass.
    return (a["file"] == X and a["mask"] in (1, 2, 3)
            and not (a["mask"] == 2 and rd["mva_byp"]))


def decodable(rd, move):
    """PIPE_ENV_CTL. Check exactly the fields with an observable consumer.

    DEC_IDLE leaves unenabled addresses and their bypass flags arbitrary.
    """
    if rd["r4_en"] and rd["ru_en"]:  # Two different ldb instructions
        return False
    for name in ("r4", "ru"):
        sel = rd[name]
        if rd[name + "_en"] and not (
                sel["file"] == X and sel["idx"] < 12 and sel["mask"] in (1, 2)):
            return False
    # DEC_VRD explicitly permits decoding r4 and an x store together.
    if rd["rs_en"] and (rd["rs"]["file"] == Q or not move_width(rd["rs"])):
        return False
    if move["valid"]:
        width = move_width(move["src"])
        if not width or width != move_width(move["dst"]):
            return False
        for end in ("src", "dst"):
            sel = move[end]
            accepts = sel["file"] == X and sel["mask"] in (1, 3)
            if move["byp_" + end] != accepts:  # DEC_VMOV
                return False
    elif not valid_mv_reads(rd):
        return False
    return True


class Environment:
    """PIPE_ENV_OPND and PIPE_ENV_QUIESCE have no input ports here."""

    def __init__(self, ports):
        self.tier2 = ports.params.get("TIER2", 1)
        self.clear()

    def clear(self):
        self.seq = 0
        self.occupied = [False] * 12
        self.moves = [False] * 3
        self.held = None

    def check(self, inputs, outputs):
        broken = set()
        pipe = inputs["pipe_i"]
        move = inputs["vmov_i"]
        writes = inputs["wr_i"]
        half = inputs["qwr_i"]

        # PIPE_ENV_STEP, PIPE_ISS, PIPE_SEQ. No local stall or quiesce input.
        if pipe["iss"]:
            if not pipe["step"] or pipe["seq"] != self.seq:
                broken.add("PIPE_ENV_STEP")
            if not decodable(inputs["rd_i"], move):
                broken.add("PIPE_ENV_CTL")

        # RFV_ENV_WR. A stage containing a bubble cannot produce a write.
        for j, w in enumerate(writes):
            if not w["we"]:
                continue
            files, stages = WRITE_PORTS[j]
            if (w["stg"] not in stages or not self.occupied[w["stg"]]
                    or w["sel"]["file"] not in files or not existing(w["sel"])):
                broken.add("RFV_ENV_WR")
            if w["byp"] and (j != 5 or w["stg"] != 2 or self.moves[2]):
                broken.add("RFV_ENV_BYP")
        if half["we"] and not self.occupied[7]:
            broken.add("RFV_ENV_WR")
        if not self.tier2 and (any(half.values()) or any(
                any(v for k, v in writes[j].items() if k != "sel") or any(writes[j]["sel"].values())
                for j in (2, 4, 5, 6, 7, 8))):
            broken.add("RFV_ENV_WR")

        # RFV_ENV_BYP includes the release cycle, except for reset.
        if not inputs["rst_n"]:
            self.clear()
            return broken
        if self.held is not None and writes[5] != self.held:
            broken.add("RFV_ENV_BYP")
        self.held = None
        if pipe["step"]:
            issued = pipe["iss"]
            self.occupied = [False, issued] + self.occupied[1:11]
            self.moves = [False, issued and move["valid"], self.moves[1]]
            self.seq = (self.seq + issued) % 16
        elif writes[5]["we"] and writes[5]["byp"]:
            self.held = writes[5]
        return broken
