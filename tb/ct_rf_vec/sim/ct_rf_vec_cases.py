"""Packet stimulus and pin-level coverage for ct_rf_vec."""

import random
from collections import defaultdict
from itertools import combinations
from typing import NamedTuple

from ct_rf_vec_env import MV_FIELDS, WRITE_PORTS, ReadAddresses, mv_sources
from ct_rf_vec_model import X, Q, CM, slices


# DEC_VRD, DEC_VSEL, VMV_DECODE and ISA 6.1.2, 7.2.1.
def sel(file, idx, mask):
    return dict(file=file, idx=idx, mask=mask)


def address(s):
    return s["file"], s["idx"], s["mask"]


def bank(file, count, *masks):
    return [sel(file, i, m) for i in range(count) for m in masks]


WL = bank(X, 12, 1)
WH = bank(X, 12, 2)
W = WL + WH
VEC = bank(X, 12, 3)
Y = [sel(X, i, 15) for i in (4, 6, 8, 10)]
MASK = bank(Q, 4, 1)
AM = bank(CM, 9, 1, 2, 4, 8)
BM = bank(CM, 9, 3, 12)
ACC = bank(CM, 9, 15)
VIEWS = dict(WL=WL, WH=WH, X=VEC, Q=MASK, AM=AM, BM=BM, CM=ACC)
MOVE_CLASSES = (("WL", "WH", "AM", "Q"), ("X", "BM"), ("CM",))
MOVE_PAIRS = [(a, b) for group in MOVE_CLASSES for a in group for b in group]
STORES = W + VEC + AM + BM + ACC
READS = dict(rs=STORES, r4=W, ru=W, rq=MASK, mva=W + VEC + BM, mvb=VEC,
             vca=VEC + Y, vcb=VEC, vcq=MASK, ac1=BM + ACC, ac2=BM + ACC)
READ_STAGE = dict(rs=1, r4=1, ru=7, rq=2, mva=1, mvb=1, vca=1, vcb=1, vcq=1, ac1=3, ac2=3)


def move(src, dst):
    def bypass(s):
        return int(s["file"] == X and s["mask"] in (1, 3))

    return dict(valid=1, src=src, dst=dst, byp_src=bypass(src), byp_dst=bypass(dst))


class Packet(NamedTuple):
    rd: dict
    vm: dict
    writes: dict


def writer(rng, stage, dst, bypass=0):
    return dict(we=1, stg=stage, sel=dst, byp=bypass, data=rng.getrandbits(1024))


def half_write(rng, idx, hi):
    return dict(we=1, idx=idx, hi=hi, data=rng.getrandbits(64))


class Pipeline:
    """Launch whole packets. Each occupied stage carries its own future results."""

    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.clear()

    def clear(self):
        self.seq = 0
        self.stages = [None] * 12

    def packet(self, vm=None, writes=None, *, mv_idle=False, **reads):
        rd = self.ports.random(self.ports.inputs["rd_i"], self.rng)
        for name in ("rs", "r4", "ru"):
            rd[name + "_en"] = int(name in reads)
        if vm is None:
            vm = self.ports.random(self.ports.inputs["vmov_i"], self.rng)
            vm["valid"] = 0
        # Keep the chosen sources separate from noise until the packet is
        # complete. The default mv operation is a two-source vector ALU op.
        if not vm["valid"] and not mv_idle and MV_FIELDS.isdisjoint(reads):
            reads.update(mva=self.rng.choice(VEC), mvb=self.rng.choice(VEC),
                         mva_byp=1, mvb_byp=1)
        if "vca" not in reads:
            rd.update(vca=self.rng.choice(VEC), vcb=self.rng.choice(VEC))
        if "ac1" not in reads:
            rd.update(ac1=self.rng.choice(ACC), ac2=self.rng.choice(ACC))
        return Packet(ReadAddresses(rd, reads), vm, writes or {})

    def cycle(self, packet=None, *, step=True, reset=False):
        """Arbitrate physical port reuse by stage, as in VMV_YOUNG."""
        issue = bool(step and packet)
        pipe = dict(step=int(step), iss=int(issue), seq=self.seq)
        values = self.ports.noise(self.rng, rst_n=int(not reset), pipe_i=pipe)
        if packet:
            values.update(rd_i=packet.rd, vmov_i=packet.vm)
        for w in values["wr_i"]:
            w["we"] = 0
        values["qwr_i"]["we"] = 0
        for stage in range(9, 1, -1):
            producer = self.stages[stage]
            if producer:
                for port, w in producer.writes.items():
                    if w.get("stg", 7) == stage:
                        if port == "half":
                            values["qwr_i"] = w
                        else:
                            values["wr_i"][port] = w
        if reset:
            self.clear()
        elif step:
            self.seq = (self.seq + issue) % 16
            self.stages = [None, packet] + self.stages[1:11]
        return values


class Traffic:
    """Random instructions with shared hot addresses and independent slot densities."""

    def __init__(self, rng):
        self.rng = rng
        self.hot = [0, 0, 0]
        self.rates = {}
        self.expiry = {}

    def rate(self, name, levels, t):
        if t >= self.expiry.get(name, 0):
            self.rates[name] = self.rng.choice(levels)
            self.expiry[name] = t + self.rng.randint(21, 113)
        return self.rates[name]

    def choose(self, choices):
        if self.rng.random() < 0.56:
            hot = [s for s in choices if s["idx"] == self.hot[s["file"]]]
            if hot:
                return self.rng.choice(hot)
        return self.rng.choice(choices)

    def packet(self, pipe, t):
        r = self.rng
        if r.random() < 0.065:
            self.hot = [r.randrange(12), r.randrange(4), r.randrange(9)]
        # RFV_ENV_WR constrains physical slices, unlike the named DEC_VSEL
        # views on D. Occasionally drive a port directly over its full range.
        if r.random() < 0.09:
            j = r.choice(tuple(WRITE_PORTS))
            files, stages = WRITE_PORTS[j]
            file, stage = r.choice(files), r.choice(stages)
            if file == Q:
                dst = self.choose(MASK)
            elif file == CM:
                dst = sel(CM, r.randrange(9), r.randint(1, 15))
            else:
                mask = r.randint(1, 15)
                idx = r.choice(Y)["idx"] if mask > 3 else r.randrange(12)
                dst = sel(X, idx, mask)
            byp = r.getrandbits(1) if j == 5 and stage == 2 else 0
            return pipe.packet(writes={j: writer(r, stage, dst, byp)})
        rd, writes, reserved = {}, {}, {}

        def busy(slot):
            return r.random() < self.rate(slot, (0.12, 0.48, 0.88, 1), t)

        def add(port, stage, dst, bypass=0):
            # Keep same-stage ties out of random traffic (section 7).
            used = reserved.setdefault(stage, set())
            if used.isdisjoint(slices(dst)):
                writes[port] = writer(r, stage, dst, bypass)
                used.update(slices(dst))

        # The previous mv slot can be consumed on the very next advance.
        prev = pipe.stages[1]
        recent = None
        if prev and prev.vm["valid"]:
            recent = prev.vm["dst"]
        elif (prev and 5 in prev.writes and prev.writes[5]["stg"] == 2
              and address(prev.writes[5]["sel"]) in VIEW):
            recent = prev.writes[5]["sel"]

        vm = None
        mv_idle = False
        if r.random() < self.rate("vmov", (0.14, 0.40, 0.78), t):
            a, b = r.choice(MOVE_PAIRS + [("X", "X"), ("WL", "WL")] * 4)
            src = self.choose(VIEWS[a])
            if recent and r.random() < 0.6:
                src = recent
                if recent["file"] == X and r.random() < 0.4:
                    src = sel(X, recent["idx"], r.choice((1, 2, 3)))
                group = {1: MOVE_CLASSES[0], 2: MOVE_CLASSES[1], 4: MOVE_CLASSES[2]}
                b = r.choice(group[src["mask"].bit_count()])
            vm = move(src, self.choose(VIEWS[b]))
            reserved[2] = set(slices(vm["dst"]))
        else:
            kind = r.choice(("alu", "alu", "alu", "ups", "conv", "srs", "nop", "eqz"))
            if kind == "nop":
                mv_idle = True
            elif kind == "eqz":
                # VMV_DECODE: veqz has only the mvb vector source.
                rd.update(mvb=self.choose(VEC), mvb_byp=1)
            elif kind == "alu":
                rd.update(mva=self.choose(VEC), mvb=self.choose(VEC), mva_byp=1, mvb_byp=1)
                if recent and recent["file"] == X and r.random() < 0.8:
                    rd[r.choice(("mva", "mvb"))] = VEC[recent["idx"]]
                if busy("mv"):
                    if r.random() < 0.82:
                        add(5, 2, self.choose(VEC), 1)
                    else:
                        add(7, 2, self.choose(BM[:16]))
            elif kind == "srs":
                rd.update(mva=self.choose(BM), mva_byp=0)
                add(5, 4, self.choose(W))
            elif kind == "conv":
                src = self.choose(W)
                rd.update(mva=src, mva_byp=int(src["mask"] == 1))
                add(7, 2, self.choose(BM))
            else:
                src = self.choose(W + VEC)
                rd.update(mva=src, mva_byp=0)
                add(7, 3, self.choose(ACC if src["mask"] == 3 else ACC + BM))

        # Integer and floating addmac forms, including both sparse widths.
        sparse = r.random() < 0.48
        acc = r.choice((BM, ACC))
        rd.update(vca=self.choose(VEC + Y if sparse else VEC),
                  vcb=self.choose(VEC[:4] if sparse else VEC),
                  ac1=self.choose(acc), ac2=self.choose(acc))
        if sparse:
            rd["vcq"] = rd["vcb"]["idx"]
        if busy("vec"):
            add(6, 5 if acc is ACC else 6, rd["ac1"])

        # The st slot selects one store source or a conversion with a result.
        if busy("st"):
            if r.random() < 0.5:
                rd["rs"] = self.choose(BM + ACC)
                add(2, 4, self.choose(W if rd["rs"] in BM else W + VEC))
            else:
                rd["rs"] = self.choose(AM + BM + W + VEC)
                add(2, 2, self.choose(W if rd["rs"] in BM + VEC else VEC))
        elif r.random() < 0.55:
            rd["rs"] = self.choose(STORES)
        else:
            rd["rq"] = self.choose(MASK)["idx"]

        ldb = r.choice(("ru", "ru", "r4", "sparse", "sparse", "load", "unpack"))
        if ldb == "r4" and rd.get("rs", {}).get("file") == X and r.random() < 0.9:
            ldb = "ru"
        if ldb in ("r4", "ru"):
            rd[ldb] = self.choose(W)
        if ldb == "sparse" and busy("qh"):
            dst = self.choose(MASK)
            hi = r.getrandbits(1)
            writes["half"] = half_write(r, dst["idx"], hi)
            reserved[7] = set(slices(dst))
            add(4, 7, sel(X, dst["idx"], 1 << hi))
        elif busy("ldb"):
            if ldb in ("load", "r4"):
                add(3, 7, self.choose(W))
            else:
                add(4, 7, self.choose(VEC))

        if busy("lda"):
            port = r.choice((0, 0, 0, 1, 8) if ldb != "r4" else (1,))
            if port == 0:
                add(0, 7, self.choose(r.choice((MASK, W, AM))))
            elif port == 1:
                add(1, 7, self.choose(VEC + BM))
            else:
                stage = r.choice((7, 9))
                add(8, stage, self.choose(BM if stage == 7 else BM + ACC))
        return pipe.packet(vm, writes, mv_idle=mv_idle, **rd)


def random_trace(ports, rng):
    """No RFV output is an upstream ready, request or stall signal."""
    pipe = Pipeline(ports, rng)
    traffic = Traffic(rng)
    yield pipe.cycle(reset=True)
    # Seed all slices via ordinary E7 writes in a random order.
    fill = VEC + MASK + ACC
    rng.shuffle(fill)
    for dst in fill:
        yield pipe.cycle(pipe.packet(writes={0: writer(rng, 7, dst)}))
    for _ in range(7):
        yield pipe.cycle()
    waiting = None
    reset_left = 0
    for t in range(8000):
        if not reset_left and rng.random() < traffic.rate("reset", (0.002, 0.01, 0.035), t):
            reset_left = rng.choice((1, 1, 1, 2, 4, 6))
        step = rng.random() < traffic.rate("step", (0.31, 0.72, 0.95, 1), t)
        offer = rng.random() < traffic.rate("issue", (0.055, 0.54, 0.94, 1), t)
        if waiting is None and offer:
            waiting = traffic.packet(pipe, t)
        yield pipe.cycle(waiting, step=step, reset=bool(reset_left))
        if step or reset_left or rng.random() < 0.4:
            waiting = None
        reset_left = max(0, reset_left - 1)



EXCLUDED = {
    **{f"PIPE_ONCE_{k}": "No external side effects or handshakes (pipeline sections 4, 10)."
       for k in (1, 2, 3)},
    "PIPE_NO_SPEC_1": "The RF never initiates an external transaction.",
    "PIPE_STALL_1": "No stall output.",
    "PIPE_STALL_2": "No local stall condition or stall output.",
    "PIPE_IDLE_1": "No external transaction or idle_o.",
    "PIPE_IDLE_2": "No idle_o at the end of drain.",
    **{f"PIPE_QUIESCE_{k}": "No quiesce_i or external transaction (pipeline sections 7, 10)."
       for k in (1, 2, 3)},
    "PIPE_ENV_OPND_1": "Operands are outputs here. Their stability is covered by PIPE_OPND_HOLD.",
    "PIPE_ISS_1": "D packet valid is not a port. No issue does not imply an empty D stage.",
    "PIPE_ISS_2": "No D valid or stall cause input. A held offer is exercised under PIPE_ENV_STEP.",
}


FILES = ("X", "Q", "CM")
PRODUCERS = ("VMOV", "P5")
CONSUMERS = ("VMOV", "MVA", "MVB")
LENGTHS = ("ONE", "MANY")
READ_KEYS = {field: {address(s) for s in choices} for field, choices in READS.items()}
VIEW = {address(s): name for name, choices in VIEWS.items() for s in choices}


def port_name(j, file, stage):
    return f"RFV_ENV_WR_1_P{j}_{FILES[file]}_E{stage}"


def slice_name(key):
    return f"RFV_WR_1_{FILES[key[0]]}_{key[1]}"


POINTS = {
    **{port_name(j, f, k): f"Read back a port {j} {FILES[f]} write at E{k}"
       for j, (files, stages) in WRITE_PORTS.items() for f in files for k in stages},
    "RFV_ENV_WR_1_HALF_Q_E7": "Read back the E7 half-q port",
    **{f"RFV_ENV_BYP_1_{n}": f"Hold an external forwarded write through release ({n})"
       for n in LENGTHS},
    **{f"RFV_RD_1_{f.upper()}": f"Observe every legal register and view on {f}"
       for f in READS},
    **{f"RFV_RD_PACK_1_{f.upper()}": f"Observe every file and mask on {f}"
       for f in READS},
    **{f"RFV_RD_2_{f.upper()}": f"Read {f} one cycle after a write to its source"
       for f in ("rq", "ac1", "ac2", "ru")},
    "RFV_RD_SHARE_1_RS": "ru takes the first slice of a simultaneous x store",
    "RFV_RD_SHARE_1_R4": "ru takes a simultaneous r4 address",
    "RFV_RD_SHARE_2": "Accumulator store and ru both read without conflict",
    "RFV_RD_SHARE_3": "One packet reads an accumulator store and r4 together",
    "RFV_RD_IDLE_1": "Disabled rs, r4 and ru with live independent operands",
    **{slice_name(key): "Read back an individual slice write"
       for dst in W + AM + MASK for key in slices(dst)},
    **{f"RFV_WR_2_{n}": f"Read back all {n} slices written together" for n in (1, 2, 4)},
    **{f"RFV_GROUP_1_{g}_{how}": f"Observe both {g} destinations after whole write arbitration ({how})"
       for g in ("XA", "XM", "CM") for how in ("SAME", "PART", "DIFFERENT")},
    "RFV_GROUP_2": "Read back both vector M and accumulator M writes",
    "RFV_CROSS_1": "Store conversion and ldb write the same single w",
    "RFV_CROSS_2": "vmov and a load contend for one half of an x",
    "RFV_CROSS_3": "vmov and a load target the same q",
    **{f"RFV_QH_1_Q{i}_{h}": f"Observe q{i} after writing just its {h} half"
       for i in range(4) for h in ("LO", "HI")},
    "RFV_QH_2_VMOV_SAME": "Half write and vmov target the same q",
    "RFV_QH_2_VMOV_DIFFERENT": "Half write and vmov target different q registers",
    "RFV_QH_2_LOAD_DIFFERENT": "Half write and E7 load target different q registers",
    "RFV_QH_3": "Half write stalled for multiple cycles before commit",
    "RFV_WB_CONFLICT_1": "Write conflict suppressed during stall and visible on release",
    "RFV_WB_CONFLICT_2": "Disjoint writes without any drops",
    "RFV_WB_CONFLICT_3": "Only the half write loses to vmov",
    **{f"RFV_VMOV_1_{a}_{b}": f"Observe moves from every {a} and to every {b}"
       for a, b in MOVE_PAIRS},
    **{f"RFV_BYP_1_{v}": f"Read back the second of two consecutive moves through {v}"
       for v in ("X", "WL", "WH", "CM", "Q")},
    **{f"RFV_BYP_2_{a}_{b}": f"Observe data forwarded from {a} to {b}"
       for a in PRODUCERS for b in CONSUMERS},
    "RFV_BYP_3": "Forward just one of two read slices",
    "RFV_BYP_4": "Forward the same operand through a stall and its release",
    "RFV_BYP_5_FULL": "A forwarded write displaces a whole competing write",
    "RFV_BYP_5_PART": "A forwarded write displaces only part of a competing write",
    **{f"RFV_RST_1_{f}": f"See the same {f} contents on both sides of reset"
       for f in FILES},
    "RFV_RST_2": "Reset E1 vmov and reread the preserved destination after its write slot",
    **{f"PIPE_STEP_1_{n}": f"All eleven stages occupied throughout stall ({n})"
       for n in LENGTHS},
    "PIPE_STEP_2": "Eleven consecutive advances",
    "PIPE_STEP_3": "Alternating real packets and bubbles on successive advances",
    "PIPE_SEQ_1": "Issued sequence wraps from 15 to 0",
    "PIPE_SEQ_2": "Issued sequence continues across a bubble",
    "PIPE_SEQ_3": "First issue after reset starts at 0",
    "PIPE_CTL_1_HOLD": "Changing unissued D controls during a stall",
    "PIPE_CTL_1_DRAIN": "Changing unissued D controls while advancing bubbles",
    "PIPE_EMPTY_1": "Eleven or more consecutive bubbles drain the pipeline",
    "PIPE_EMPTY_2": "A bubble between two vmov instructions",
    **{f"PIPE_WB_1_{n}": f"Observe old destination through stall ({n}) then read back new data"
       for n in LENGTHS},
    **{f"PIPE_RBW_1_{when}": f"Another slot reads a vmov destination ({when})"
       for when in ("EARLIER", "SAME", "LATER")},
    "PIPE_RBW_2": "Adjacent packets, later reader observes the committed write",
    **{f"PIPE_YOUNGEST_1_{n}": f"{n} stages and units contend for the same slice"
       for n in (2, 3)},
    **{f"PIPE_OPND_HOLD_1_E{k}": f"Stable E{k} operand over multiple stalls and release"
       for k in (1, 2, 3, 7)},
    "PIPE_RST_1": "Reset with all stages occupied, then observe empty pipeline",
    "PIPE_RST_2": "Reset during a stall, then observe empty pipeline",
    "PIPE_ENV_STEP_1": "Non-advance between advancing cycles",
    "PIPE_ENV_STEP_2": "Held D offer through multiple non-advances and issue on release",
    "PIPE_ENV_CTL_1_RD": "Observe all read address forms and both mva bypass settings",
    "PIPE_ENV_CTL_1_VMOV": "All transfer classes, both bypass flags, and idle control",
    "PIPE_ENV_QUIESCE_1_FOUR": "Exactly four reset cycles followed by release",
    "PIPE_ENV_QUIESCE_1_MORE": "More than four reset cycles followed by release",

    # Additional interleavings and boundary cases.
    "RFV_RST_2_E2": "Reset with vmov ready to commit and observe the unchanged destination",
    "RFV_RST_2_BYP": "Reset a stalled external bypass write and reread its destination",
    "RFV_QH_3_BACK_TO_BACK": "Consecutive opposite halves of the same q, then read both",
    "RFV_GROUP_1_THEN_CROSS": "Discard by group before an overlapping cross-group write",
    "RFV_BYP_3_OLD": "Bypassed and ordinary readers see different versions together",
    "RFV_BYP_4_OFF": "An explicitly non-bypassing mva reads old data next to a bypass writer",
    "RFV_BYP_2_P5_OFF": "E2 port 5 bypass disabled with an accepting reader",
    "RFV_RD_SHARE_1_HELD": "Read conflict persists across a multi-cycle stall",
    "RFV_RD_SHARE_1_BOTH": "Independent read and write conflicts in the same cycle",
    "RFV_RD_SHARE_3_ALL": "r4 steals ru in the presence of an accumulator store",
    "RFV_RD_IDLE_1_DOUBLE": "Both E1 x clients present with independent vec operands still visible",
    "RFV_RD_IDLE_1_VMOV_HELD": "Live vec operands through an E1 vmov stall and release",
    "RFV_RD_IDLE_1_MV_NONE": "Live vec operands with no mv vector sources and no vmov",
    "RFV_RD_IDLE_1_MVA": "Only mva is consumed by the mv slot",
    "RFV_RD_IDLE_1_MVB": "Only mvb is consumed by the mv slot",
    "RFV_WR_2_Y": "Read all four slices of a y write via the wide sparse operand",
    "RFV_WR_2_GAPS": "Observe all cm slices after a non-contiguous write to am slices",
    "PIPE_EMPTY_1_REUSE": "Issue immediately after eleven bubble advances",
    "PIPE_SEQ_1_STALL": "Issue sequence 0 after stalling at the wrap",
}


class Access(NamedTuple):
    port: int | str
    stage: int
    dst: dict
    byp: bool

    @property
    def keys(self):
        return set(slices(self.dst))

    @property
    def group(self):
        if self.dst["file"] == Q:
            return None
        if self.dst["file"] == CM:
            return "CV" if self.port == 6 else "CM"
        if self.port in (0, 1, 2):
            return "XA"
        return "XB" if self.port in (3, 4) else "XM"


def active_writes(i, vm):
    result = [Access(j, w["stg"], w["sel"], w["byp"])
              for j, w in enumerate(i["wr_i"]) if w["we"]]
    if vm:
        result.append(Access("vm", 2, vm["dst"], vm["byp_dst"]))
    if i["qwr_i"]["we"]:
        result.append(Access("half", 7, MASK[i["qwr_i"]["idx"]], False))
    return result


def consumers(stages):
    """Use issued addresses and the slot usage that has no pin-level enable."""
    for name, stage in READ_STAGE.items():
        packet = stages[stage]
        if not packet:
            continue
        rd = packet["rd_i"]
        if name in ("rs", "r4", "ru") and not rd[name + "_en"]:
            continue
        if name == "rq" and rd["rs_en"]:
            continue
        if name == "vcq" and not getattr(rd, "sparse", False):
            continue
        if name in MV_FIELDS and name not in mv_sources(packet):
            continue
        src = MASK[rd[name]] if name in ("rq", "vcq") else rd[name]
        if address(src) in READ_KEYS[name]:
            yield name, src


def valid_move(packet):
    if packet and packet["vmov_i"]["valid"]:
        return packet["vmov_i"]
    return None


class Observations:
    """Credit a write only after its effect reaches a live read port.

    Keep physical addresses, never predicted data. An intervening overwrite
    cancels unobserved slices. A forwarded read is not a storage readback.
    """

    def __init__(self, hit):
        self.hit = hit
        self.known = set()
        self.pending = []
        self.seen = defaultdict(set)
        self.moves = defaultdict(set)
        self.mva_flags = set()
        self.idle = False
        self.snapshot = {}
        self.reset_checks = []

    def watch(self, tag, keys):
        if keys and keys <= self.known:
            self.pending.append((tag, set(keys)))

    def confirm(self, tag):
        if isinstance(tag, str):
            self.hit(tag)
            return
        # A move sweep requires every register in each source and destination class.
        src, dst = tag
        a, b = VIEW[src], VIEW[dst]
        seen = self.moves[a, b]
        seen.add((src, dst))

    def observe(self, visible, age):
        self.snapshot.update(visible)
        left = []
        for tag, keys in self.pending:
            keys.difference_update(visible)
            if keys:
                left.append((tag, keys))
            else:
                self.confirm(tag)
        self.pending = left
        for tag, expected, delay in self.reset_checks:
            if age >= delay:
                for key, value in visible.items():
                    if expected.get(key) == value:
                        del expected[key]
                if not expected:
                    self.hit(tag)
        self.reset_checks = [check for check in self.reset_checks if check[1]]

    def reset_probe(self, tag, keys, delay):
        if keys and keys <= self.snapshot.keys():
            self.reset_checks.append((tag, {k: self.snapshot[k] for k in keys}, delay))

    def overwrite(self, keys):
        self.pending = [(tag, need) for tag, need in self.pending if need.isdisjoint(keys)]
        self.reset_checks = [c for c in self.reset_checks if keys.isdisjoint(c[1])]
        for key in keys:
            self.snapshot.pop(key, None)

    def finish(self):
        for field, wanted in READ_KEYS.items():
            seen = self.seen[field]
            if seen >= wanted:
                self.hit(f"RFV_RD_1_{field.upper()}")
            if {(f, m) for f, _, m in seen} >= {(f, m) for f, _, m in wanted}:
                self.hit(f"RFV_RD_PACK_1_{field.upper()}")
        if self.mva_flags == {0, 1} and all(self.seen[f] >= v for f, v in READ_KEYS.items()):
            self.hit("PIPE_ENV_CTL_1_RD")
        for (a, b), seen in self.moves.items():
            if (len({s for s, _ in seen}) == len(VIEWS[a])
                    and len({d for _, d in seen}) == len(VIEWS[b])):
                self.hit(f"RFV_VMOV_1_{a}_{b}")
        if self.idle and set(MOVE_PAIRS) <= self.moves.keys():
            self.hit("PIPE_ENV_CTL_1_VMOV")


def pipeline_points(cycles, hit):
    """Check sequences of accepted packets, including bubbles and resets."""
    prev = None
    stages = [None] * 12
    steps = bubbles = stalls = resets = 0
    last_seq = None
    recent = []
    for index, c in enumerate(cycles):
        i, o = c["in"], c["out"]
        p = i["pipe_i"]
        if not i["rst_n"]:
            if not resets:
                full, held = all(stages[1:]), stalls > 0
            stages = [None] * 12
            resets += 1
            steps = bubbles = stalls = 0
            last_seq, prev, recent = None, None, []
            continue
        if resets:
            if not o["rd_conflict_o"] and not o["wb_conflict_o"]:
                if full:
                    hit("PIPE_RST_1")
                if held:
                    hit("PIPE_RST_2")
                if resets >= 4:
                    hit("PIPE_ENV_QUIESCE_1_FOUR" if resets == 4 else "PIPE_ENV_QUIESCE_1_MORE")
            resets = 0
        if (index + 1 < len(cycles) and prev and not prev["pipe_i"]["iss"] and not p["iss"]
                and prev["pipe_i"]["step"] == p["step"]
                and i["rd_i"] != prev["rd_i"] and i["vmov_i"] != prev["vmov_i"]
                and i["vmov_i"]["valid"]):
            hit("PIPE_CTL_1_DRAIN" if p["step"] else "PIPE_CTL_1_HOLD")
        prev = i
        if not p["step"]:
            if not stalls:
                offer = i
                preceded = steps > 0
            elif offer and (offer["rd_i"] != i["rd_i"] or offer["vmov_i"] != i["vmov_i"]):
                offer = None
            stalls += 1
            steps = 0
            continue
        if stalls:
            if preceded:
                hit("PIPE_ENV_STEP_1")
            if all(stages[1:]):
                hit("PIPE_STEP_1_ONE" if stalls == 1 else "PIPE_STEP_1_MANY")
            if (stalls > 1 and offer and p["iss"] and valid_move(i)
                    and offer["rd_i"] == i["rd_i"] and offer["vmov_i"] == i["vmov_i"]):
                hit("PIPE_ENV_STEP_2")
        steps += 1
        if steps >= 11:
            hit("PIPE_STEP_2")
        recent = (recent + [p["iss"]])[-6:]
        if recent in ([0, 1] * 3, [1, 0] * 3):
            hit("PIPE_STEP_3")
        if p["iss"]:
            if last_seq is None and p["seq"] == 0:
                hit("PIPE_SEQ_3")
            if last_seq == 15 and p["seq"] == 0:
                hit("PIPE_SEQ_1")
                if stalls:
                    hit("PIPE_SEQ_1_STALL")
            if last_seq is not None and bubbles and p["seq"] == (last_seq + 1) % 16:
                hit("PIPE_SEQ_2")
            if bubbles == 11 and not stalls:
                hit("PIPE_EMPTY_1_REUSE")
            if bubbles == 1 and valid_move(stages[2]) and valid_move(i):
                hit("PIPE_EMPTY_2")
            last_seq = p["seq"]
            bubbles = 0
        else:
            bubbles += 1
            if bubbles >= 11 and index + 1 < len(cycles):
                hit("PIPE_EMPTY_1")
        stages = [None, i if p["iss"] else None] + stages[1:11]
        stalls = 0


def read_ports(obs, stages, o, byp, previous):
    """Collect actual values, omitting unused, redirected and unknown fields."""
    rd = stages[1]["rd_i"] if stages[1] else {}
    active = dict(consumers(stages))
    store_x = "rs" in active and active["rs"]["file"] == X
    double = store_x and "r4" in active
    first = "rs" if store_x else "r4" if "r4" in active else None
    visible, fields, forwarded = {}, {}, {}
    for name, src in active.items():
        if (double and name in ("rs", "ru", "r4")) or (name == "ru" and first):
            continue
        keys = slices(src)
        takes = byp if rd.get(name + "_byp") else set()
        if not set(keys) <= obs.known | takes:
            continue
        value = o["r4_o"] if name == "r4" else o["op_o"][name]
        fields[name] = value
        obs.seen[name].add(address(src))
        if name == "mva":
            obs.mva_flags.add(rd["mva_byp"])
        if READ_STAGE[name] > 1 and previous.intersection(keys):
            obs.hit(f"RFV_RD_2_{name.upper()}")
        for n, key in enumerate(keys):
            lane = (value >> (256 * n)) & ((1 << 256) - 1)
            if key in takes:
                forwarded.setdefault(name, {})[key] = lane
            else:
                visible[key] = lane

    if double:
        if "vcb" in fields and "vca" in fields:
            obs.hit("RFV_RD_IDLE_1_DOUBLE")
    elif first in fields and "ru" in active and o["rd_conflict_o"]:
        low = fields[first] & ((1 << 256) - 1)
        if (set(slices(active["ru"])) <= obs.known and slices(active[first])[0] != slices(active["ru"])[0]
                and o["op_o"]["ru"] == low):
            obs.hit("RFV_RD_SHARE_1_" + first.upper())
            if first == "r4" and "rs" in fields:
                obs.hit("RFV_RD_SHARE_3_ALL")
            if o["wb_conflict_o"]:
                obs.hit("RFV_RD_SHARE_1_BOTH")
    elif "rs" in fields and "ru" in fields and not o["rd_conflict_o"]:
        obs.hit("RFV_RD_SHARE_2")
    if "rs" in fields and "r4" in fields:
        obs.hit("RFV_RD_SHARE_3")
    if (stages[1] and stages[7] and not ({"rs", "ru", "r4"} & active.keys())
            and "vca" in fields and "vcb" in fields and not o["rd_conflict_o"]):
        obs.hit("RFV_RD_IDLE_1")
    if "vca" in fields and "vcb" in fields and not valid_move(stages[1]):
        used = mv_sources(stages[1])
        if not used:
            obs.hit("RFV_RD_IDLE_1_MV_NONE")
        elif len(used) == 1 and used <= fields.keys():
            obs.hit("RFV_RD_IDLE_1_" + next(iter(used)).upper())
    return active, fields, visible, forwarded


def conflicts(obs, writes, wb, forwarding):
    """Classify isolated collisions. Observe the losing addresses as well."""
    keys = set().union(*(w.keys for w in writes))
    if wb and len(writes) in (2, 3):
        if (len({w.stage for w in writes}) == len(writes)
                and len({w.group for w in writes}) == len(writes)
                and set.intersection(*(w.keys for w in writes))):
            obs.watch(f"PIPE_YOUNGEST_1_{len(writes)}", keys)
        if len(writes) == 3:
            for a, b in combinations(writes, 2):
                if a.group == b.group and a.group and a.stage != b.stage:
                    win, lost = sorted((a, b), key=lambda w: w.stage)
                    third = next(w for w in writes if w not in (a, b))
                    if (third.group != a.group and lost.stage < third.stage
                            and lost.keys & third.keys and not win.keys & third.keys):
                        obs.watch("RFV_GROUP_1_THEN_CROSS", keys)
    if len(writes) != 2:
        return
    a, b = writes
    common = a.keys & b.keys
    ports = {a.port, b.port}
    if ports == {"half", "vm"} and a.dst["file"] == Q:
        if common and wb:
            obs.watch("RFV_QH_2_VMOV_SAME", keys)
            obs.watch("RFV_WB_CONFLICT_3", keys)
        elif not common and not wb:
            obs.watch("RFV_QH_2_VMOV_DIFFERENT", keys)
    if ports == {"half", 0} and a.dst["file"] == Q and not common and not wb:
        obs.watch("RFV_QH_2_LOAD_DIFFERENT", keys)
    if not wb:
        if not common:
            obs.watch("RFV_WB_CONFLICT_2", keys)
            if {a.group, b.group} == {"XM", "CM"}:
                obs.watch("RFV_GROUP_2", keys)
        return
    if a.stage == b.stage:
        return
    if a.group == b.group and a.group in ("XA", "XM", "CM"):
        how = "SAME" if a.keys == b.keys else "PART" if common else "DIFFERENT"
        obs.watch(f"RFV_GROUP_1_{a.group}_{how}", keys)
    if ports == {2, 3} and common and len(keys) == 1:
        obs.watch("RFV_CROSS_1", keys)
    if "vm" in ports and ports & {0, 3} and common:
        if a.dst in W and b.dst in W:
            obs.watch("RFV_CROSS_2", keys)
        if a.dst["file"] == Q:
            obs.watch("RFV_CROSS_3", keys)
    if forwarding and common and a.group != b.group and (a.byp or b.byp):
        other = b if a.byp else a
        kind = "PART" if other.keys - common else "FULL"
        obs.watch(f"RFV_BYP_5_{kind}", keys)


def committed(writes):
    """Find which addresses can start or invalidate a readback observation."""
    kept = [w for w in writes if not w.group or not any(
        v.group == w.group and v.stage < w.stage for v in writes)]
    return {w.port: w.keys - set().union(*(v.keys for v in kept if v.stage < w.stage))
            for w in kept}


class Sampler:
    def __init__(self, hit):
        self.obs = Observations(hit)
        self.hit = hit
        self.reset()

    def reset(self):
        self.stages = [None] * 12
        self.age = 0
        self.previous = set()
        self.wide_x = []
        self.last_half = None
        self.last_move = set()
        self.move_tags = []
        self.move_known = False
        self.stalled = []

    def held(self, active, fields, i, o, writes, forwarded):
        """Require the same request and real operand on every held cycle."""
        if not self.stalled:
            return
        length = "ONE" if len(self.stalled) == 1 else "MANY"
        stable = {name for name, value in fields.items()
                  if all(f.get(name) == value for f, _, _ in self.stalled)}
        if valid_move(self.stages[1]) and {"vca", "vcb"} <= stable:
            self.hit("RFV_RD_IDLE_1_VMOV_HELD")
        for name in stable:
            if length == "MANY":
                self.hit(f"PIPE_OPND_HOLD_1_E{READ_STAGE[name]}")
            if name in forwarded:
                self.hit("RFV_BYP_4")
        if (length == "MANY" and o["rd_conflict_o"] and "ru" in active
                and ("rs" in stable or "r4" in stable)
                and all(out["rd_conflict_o"] and out["op_o"]["ru"] == o["op_o"]["ru"]
                        for _, _, out in self.stalled)):
            self.hit("RFV_RD_SHARE_1_HELD")
        if any(not all(old["wr_i"][j] == w for _, old, _ in self.stalled)
               for j, w in enumerate(i["wr_i"]) if w["we"]):
            return
        if i["qwr_i"]["we"] and not all(old["qwr_i"] == i["qwr_i"] for _, old, _ in self.stalled):
            return
        if any(w.port == 5 and w.byp for w in writes):
            self.hit("RFV_ENV_BYP_1_" + length)
        if o["wb_conflict_o"] and all(not out["wb_conflict_o"] for _, _, out in self.stalled):
            self.hit("RFV_WB_CONFLICT_1")
        if len(writes) == 1:
            dest = writes[0].keys
            if any(dest <= set(slices(active[name])) for name in stable - forwarded.keys()):
                self.obs.watch("PIPE_WB_1_" + length, dest)

    def bypass(self, vm1, vm2, producer, active, fields, visible, forwarded):
        """vmov has no direct read output. Carry its evidence into E2."""
        tags = []
        if vm1 and vm2 and vm2["dst"] == vm1["src"]:
            kind = VIEW[address(vm1["src"])]
            if (kind in ("X", "WL", "WH", "CM", "Q")
                    and VIEW[address(vm2["src"])] == VIEW[address(vm1["dst"])] == kind
                    and vm2["src"] != vm2["dst"] and vm1["src"] != vm1["dst"]):
                tags.append("RFV_BYP_1_" + kind)
        if not producer:
            return tags
        source = "VMOV" if vm2 else "P5"
        keys = producer.keys
        if vm1 and vm1["byp_src"] and keys.intersection(slices(vm1["src"])):
            tags.append(f"RFV_BYP_2_{source}_VMOV")
        for name, data in forwarded.items():
            self.hit(f"RFV_BYP_2_{source}_{name.upper()}")
            if len(data) == 1 and len(slices(active[name])) == 2:
                self.hit("RFV_BYP_3")
            if any(k in visible and v != visible[k] for k, v in data.items()):
                self.hit("RFV_BYP_3_OLD")
        if ("mva" in fields and not self.stages[1]["rd_i"]["mva_byp"]
                and keys.intersection(slices(active["mva"]))):
            self.hit("RFV_BYP_4_OFF")
        return tags

    def commit(self, i, o, writes, vm2, active, fields, forwarded):
        obs = self.obs
        kept = committed(writes)
        changed = set().union(*kept.values())
        obs.overwrite(changed)
        self.wide_x = []
        half = i["qwr_i"]
        for w in writes:
            keys = kept.get(w.port, set())
            if not keys:
                continue
            if w.port == "vm" and not self.move_known:
                obs.known.difference_update(keys)
                continue
            if w.port != "half":
                obs.known.update(keys)
            if keys != w.keys:
                continue
            if w.port == "vm":
                for tag in self.move_tags:
                    obs.watch(tag, keys)
                obs.watch((address(vm2["src"]), address(vm2["dst"])), keys)
                if "rq" in fields and active["rq"] == vm2["dst"]:
                    obs.watch("PIPE_RBW_1_SAME", keys)
            elif w.port == "half":
                if not o["wb_conflict_o"]:
                    obs.watch("RFV_ENV_WR_1_HALF_Q_E7", keys)
                    part = "HI" if half["hi"] else "LO"
                    obs.watch(f"RFV_QH_1_Q{half['idx']}_{part}", keys)
                    if len(self.stalled) > 1 and all(
                            old["qwr_i"] == half for _, old, _ in self.stalled):
                        obs.watch("RFV_QH_3", keys)
                    if self.last_half == (half["idx"], 1 - half["hi"]):
                        obs.watch("RFV_QH_3_BACK_TO_BACK", keys)
                continue
            else:
                obs.watch(port_name(w.port, w.dst["file"], w.stage), keys)
                if w.dst in Y:
                    self.wide_x.append(w.dst)
                if w.port == 5 and w.stage == 2 and not w.byp:
                    rd = self.stages[1]["rd_i"] if self.stages[1] else {}
                    if any(name in fields and rd[name + "_byp"] and keys & set(slices(active[name]))
                           for name in ("mva", "mvb")):
                        obs.watch("RFV_BYP_2_P5_OFF", keys)
                if w.dst["file"] == CM and w.dst["mask"] in (5, 9, 10):
                    obs.watch("RFV_WR_2_GAPS", set(slices(ACC[w.dst["idx"]])))
            if len(keys) == 1:
                obs.watch(slice_name(next(iter(keys))), keys)
            if len(keys) in (1, 2, 4):
                obs.watch(f"RFV_WR_2_{len(keys)}", keys)

        conflicts(obs, writes, o["wb_conflict_o"], forwarded)
        self.held(active, fields, i, o, writes, forwarded)
        self.last_half = (half["idx"], half["hi"]) if half["we"] and not o["wb_conflict_o"] else None
        self.last_move = kept.get("vm", set()) if self.move_known else set()
        self.previous = changed

    def cycle(self, c):
        i, o = c["in"], c["out"]
        p = i["pipe_i"]
        obs = self.obs
        vm1, vm2 = map(valid_move, self.stages[1:3])
        writes = active_writes(i, vm2)
        producer = next((w for w in writes if w.byp and (w.port == 5 or self.move_known)), None)
        byp = producer.keys if producer else set()
        active, fields, visible, forwarded = read_ports(obs, self.stages, o, byp, self.previous)
        obs.observe(visible, self.age)
        if not i["rst_n"]:
            for file, name in enumerate(FILES):
                for key in visible:
                    if key[0] == file:
                        obs.reset_probe("RFV_RST_1_" + name, {key}, 1)
            if vm1:
                obs.reset_probe("RFV_RST_2", set(slices(vm1["dst"])), 2)
            if vm2:
                obs.reset_probe("RFV_RST_2_E2", set(slices(vm2["dst"])), 1)
            if self.stalled and producer and producer.port == 5:
                obs.reset_probe("RFV_RST_2_BYP", byp, 1)
            self.reset()
            return
        if not p["step"]:
            self.stalled.append((fields, i, o))
            self.previous = set()
            self.wide_x = []
            return
        if p["iss"] and not valid_move(i):
            obs.idle = True
        tags = self.bypass(vm1, vm2, producer, active, fields, visible, forwarded)
        move_known = False
        if vm1:
            src = set(slices(vm1["src"]))
            move_known = src <= (obs.known | (byp if vm1["byp_src"] else set()))
            if any(name in fields and set(slices(vm1["dst"])) <= set(slices(active[name]))
                   for name in ("rs", "vca", "vcb", "vcq")):
                tags.append("PIPE_RBW_1_EARLIER")
        for name in ("ac1", "ac2"):
            if name in fields and self.last_move.intersection(slices(active[name])):
                self.hit("PIPE_RBW_1_LATER")
        if "rq" in fields and self.last_move.intersection(slices(active["rq"])):
            self.hit("PIPE_RBW_2")
        if "vca" in fields and active["vca"] in self.wide_x:
            self.hit("RFV_WR_2_Y")
        self.commit(i, o, writes, vm2, active, fields, forwarded)
        self.move_tags, self.move_known = tags, move_known
        self.age += 1
        self.stalled.clear()
        self.stages = [None, i if p["iss"] else None] + self.stages[1:11]


def sample(cycles, hit):
    pipeline_points(cycles, hit)
    sampler = Sampler(hit)
    for cycle in cycles:
        sampler.cycle(cycle)
    sampler.obs.finish()



class Directed(Pipeline):
    """Use the same packet and stage machinery for precisely timed collisions."""

    def __init__(self, ports, seed):
        super().__init__(ports, random.Random(seed))
        self.trace = [self.cycle(reset=True)]
        for dst in VEC + MASK + ACC:
            self.issue(writes={0: writer(self.rng, 7, dst)})
        self.advance(7)

    def issue(self, **kwargs):
        self.trace.append(self.cycle(self.packet(**kwargs)))

    def advance(self, count=1):
        for _ in range(count):
            self.trace.append(self.cycle())

    def readback(self, *targets):
        """Read the whole parent to expose collateral damage to other lanes."""
        for dst in targets:
            f, idx, mask = address(dst)
            if f == Q:
                self.issue(vca=VEC[6], vcb=VEC[idx], vcq=idx)
            elif f == CM:
                self.issue(rs=ACC[idx])
            elif mask == 15:
                self.issue(vca=dst, vcb=VEC[0], vcq=0)
            else:
                self.issue(rs=VEC[idx])
        self.advance()

    def align(self, *requests, vm=None, half=None, reader=None, stalls=0):
        """Schedule each producer backwards from a single writeback edge."""
        due = defaultdict(dict)
        targets = []
        for port, stage, dst in requests:
            due[stage][port] = writer(self.rng, stage, dst, int(port == 5 and stage == 2))
            targets.append(dst)
        if half:
            due[7]["half"] = half
            targets.append(MASK[half["idx"]])
        if vm:
            targets.append(vm["dst"])
        for k in range(max([2, *due]), 1, -1):
            if due[k] or k == 2 and vm:
                self.issue(vm=vm if k == 2 else None, writes=due[k])
            else:
                self.advance()
        if reader:
            self.issue(**reader)
        else:
            self.advance()
        for _ in range(stalls):
            self.trace.append(self.cycle(step=False))
        self.advance()
        self.readback(*targets)


def transfers(ports):
    """Sweep both operand indices for each ISA 6.1.2 transfer class."""
    d = Directed(ports, 70)
    for view in (VEC, WL, WH, ACC, MASK):
        d.issue(vm=move(view[1], view[2]))
        d.issue(vm=move(view[2], view[3]))
        d.advance(2)
        d.readback(view[2], view[3])
    for a, b in MOVE_PAIRS:
        sources, destinations = VIEWS[a], VIEWS[b]
        for n in range(max(len(sources), len(destinations))):
            src = sources[n % len(sources)]
            dst = destinations[(n - 1) % len(destinations)]
            d.issue(vm=move(src, dst))
            d.advance(2)
            d.readback(dst)
    return d.trace


def collisions(ports):
    d = Directed(ports, 71)
    for dst in (WL[8], VEC[8], WL[9]):
        d.align((2, 4, dst), (0, 7, WL[8]))
        src = VEC[6] if dst in VEC else WL[6]
        d.align((5, 4, WL[8]), vm=move(src, dst))
    for dst in (BM[1], ACC[0], BM[3]):
        d.align((7, 3, dst), (8, 9, BM[1]))
    # Force a group loser to overlap an older cross-group write.
    d.align((5, 4, WH[10]), (3, 7, WH[10]), vm=move(WL[2], WL[11]))
    d.align((2, 4, WH[10]), (3, 7, WH[10]), vm=move(WH[1], WH[10]))
    d.align((2, 2, WL[2]), (3, 7, WL[2]))
    d.align((0, 7, MASK[2]), vm=move(WH[0], MASK[2]))
    # Observe the forwarded low half alongside the pre-write full x.
    for port, dst in ((0, WL[5]), (1, VEC[5])):
        d.align((port, 7, dst), vm=move(WH[7], WL[5]), stalls=2,
                reader=dict(mva=VEC[5], mvb=VEC[5], mva_byp=1, mvb_byp=1, rs=VEC[5]))
    # Section 7 leaves same-q E7 load and half write ties undefined.
    d.align((0, 7, MASK[0]), half=half_write(d.rng, 1, 0))
    for idx in (0, 1):
        d.align(vm=move(WL[0], MASK[0]), half=half_write(d.rng, idx, 1), stalls=3)
    return d.trace


def boundaries(ports):
    d = Directed(ports, 72)
    # The highest legal y spans x10 and x11.
    d.issue(writes={0: writer(d.rng, 7, Y[-1])})
    d.advance(6)
    d.issue(vca=Y[-1], vcb=VEC[2], vcq=2)
    d.advance(11)
    d.issue(writes={5: writer(d.rng, 2, VEC[11], 1)})
    d.issue(rs=VEC[11], mva=VEC[11], mvb=VEC[11], mva_byp=1, mvb_byp=1)
    for _ in range(2):
        d.trace.append(d.cycle(step=False))
    d.trace.append(d.cycle(reset=True, step=False))
    d.readback(VEC[11])
    d.issue(writes={5: writer(d.rng, 2, VEC[11])})
    d.issue(mva=VEC[11], mvb=VEC[11], mva_byp=1, mvb_byp=1)
    d.advance()
    d.readback(VEC[11])
    for mask in (5, 10):
        d.align((8, 9, sel(CM, 8, mask)))
    return d.trace


def directed(ports):
    return [(case.__name__, case(ports)) for case in (transfers, collisions, boundaries)]
