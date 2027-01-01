"""Packet sources and pin-level functional coverage for ct_rf_scalar."""

import random
from collections import defaultdict
from itertools import groupby
from dataclasses import dataclass, field

from ct_rf_scalar_env import AGU_ENABLES, STAGES
from ct_rf_scalar_model import (
    CR, DC, DJ, DN, DP, FIXED, GROUP, LOCAL, LR, M, MASK, P, R, S, SP, SPC, SR, register,
)


LS, CORE_ID, LE, LC = (SPC, 0), (SPC, 6), (SPC, 8), (SPC, 10)
EXTERNAL = [LS, CORE_ID, LE, LC] + [(CR, n) for n in range(12)] + [(SR, n) for n in range(10)]
ADDRESSES = LOCAL + EXTERNAL
WORD = (1 << 32) - 1
PTR = (1 << 20) - 1


def address(reg):
    return dict(cls=reg[0], idx=reg[1])


def agu_targets(write):
    """Enabled writes in ct_agwr_t order, including the wrapped high counter."""
    if write["p_we"]:
        yield (P, write["p_idx"]), write["ptr"]
    if write["sp_we"]:
        yield SP, write["ptr"]
    if write["dc_we"]:
        yield (DC, write["m_idx"]), write["dc"]
    if write["dch_we"]:
        yield (DC, (write["m_idx"] + 4) % 8), write["dch"]


@dataclass
class Packet:
    rd: dict
    agrd: list
    writes: dict = field(default_factory=dict)
    agus: dict = field(default_factory=dict)
    add: bool = False
    mul: bool = False
    post: list = field(default_factory=list)

    def write(self, port, dst, data, stage=None):
        self.writes[port] = dict(we=1, dst=address(dst), data=data, stg=stage or STAGES[port][0])

    def compute_e1(self, outputs):
        # ALU_RESULT (ADD), AGU_MODE (POST_M) and AGU_STEP (2D).
        if self.add:
            op = outputs["op_o"]
            self.writes[0]["data"] = (op["a"] + op["b"]) & WORD
        for lane in self.post:
            op = outputs["agop_o"][lane]
            write = self.agus[lane]
            increment = op["m"]
            if write["dc_we"]:
                if op["dc"] < op["dn"]:
                    increment = op["dj"]
                    write["dc"] = op["dc"] + 1
                else:
                    write["dc"] = 0
            write["ptr"] = (op["p"] + increment) & PTR


class Pipeline:
    """D issues one set of addresses and schedules all future writes together."""

    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.clear()

    def clear(self):
        self.stages = [None] * 11
        self.seq = 0

    def noise(self, name):
        port = self.ports.inputs[name]
        return self.ports.unpack(port, self.rng.getrandbits(self.ports.width(port)))

    def reserve(self, packet):
        # The two variable-latency ports cannot carry two results on one beat.
        # While D waits, the set of in-flight packets does not change.
        for port in (7, 8):
            if port not in packet.writes:
                continue
            due = packet.writes[port]["stg"]
            for stage, older in enumerate(self.stages, 1):
                if older and port in older.writes and older.writes[port]["stg"] == stage + due:
                    del packet.writes[port]
                    break

    def cycle(self, packet=None, step=True, reset=False):
        """Sample current stages, then advance the packet queue for the next call."""
        issue = step and packet is not None
        pipe = dict(step=int(step), iss=int(issue), seq=self.seq if issue else self.rng.randrange(16))
        scalar = self.noise("wr_i")
        agu = self.noise("agwr_i")
        for w in scalar:
            w["we"] = 0
        for a in agu:
            a.update(dict.fromkeys(AGU_ENABLES, 0))
        for stage, producer in enumerate(self.stages, 1):
            if producer is None:
                continue
            for j, w in producer.writes.items():
                if stage == w["stg"]:
                    scalar[j] = w.copy()
            if stage == 1:
                for lane, w in producer.agus.items():
                    agu[lane].update(w)

        values = dict(rst_n=int(not reset), pipe_i=pipe, wr_i=scalar, agwr_i=agu,
                      rd_i=packet.rd if packet else self.noise("rd_i"),
                      agrd_i=packet.agrd if packet else self.noise("agrd_i"))
        if reset:
            self.clear()
        elif step:
            self.seq = (self.seq + issue) % 16
            self.stages = [packet] + self.stages[:-1]
        return values


def data_word(rng, width=32):
    top = 1 << (width - 1)
    if rng.random() < 0.25:
        return rng.choice((0, 1, top - 1, top, 2 * top - 1, 1 << rng.randrange(width)))
    return rng.getrandbits(width)


def random_register(rng):
    cls = rng.randrange(10)
    if cls == SPC:
        return cls, 2 * rng.randrange(7)
    return cls, rng.randrange((32, 8, 8, 8, 8, 8, 4, 0, 12, 10)[cls])


class Source:
    """Independent bursts of locality and write pressure."""

    def __init__(self, rng):
        self.rng = rng

    def locality(self):
        rng = self.rng
        self.hot = [(R, rng.randrange(32)), (P, rng.randrange(8)), (S, rng.randrange(4)),
                    (DC, rng.randrange(8)), rng.choice((LR, DP, SP, (R, 31))), random_register(rng)]
        self.bias = rng.choice((0.1, 0.5, 0.85))

    def index(self, cls, count):
        choices = [idx for c, idx in self.hot if c == cls]
        if choices and self.rng.random() < self.bias:
            return self.rng.choice(choices)
        return self.rng.randrange(count)

    def reg(self):
        if self.rng.random() < self.bias:
            return self.rng.choice(self.hot)
        return random_register(self.rng)

    def packet(self, pressure):
        rng = self.rng
        rd = {key: self.index(R, 32) for key in ("a", "b", "sb", "vc", "vp")}
        rd.update({key: self.index(S, 4) for key in ("s1", "s1s", "s7")})
        rd.update(bp=self.index(P, 8), cm=self.index(M, 8), mv=address(self.reg()), st=address(self.reg()))
        agrd = [dict(p=self.index(P, 8), m=self.index(DC, 8)) for _ in range(3)]
        packet = Packet(rd, agrd)

        # Reserve each (stage, register) at most once within a packet (RFS §7).
        used = set()
        for lane, addr in enumerate(agrd):
            if rng.random() >= pressure:
                continue
            p, k = addr["p"], addr["m"]
            targets = ((P, p), SP, (DC, k), (DC, (k + 4) % 8))
            write = {}
            for key, dst in zip(AGU_ENABLES, targets):
                write[key] = int(rng.getrandbits(1) and (1, dst) not in used)
                if write[key]:
                    used.add((1, dst))
            if write["p_we"]:
                write["p_idx"] = p
            if write["p_we"] or write["sp_we"]:
                write["ptr"] = data_word(rng, 20)
            if write["dc_we"] or write["dch_we"]:
                write["m_idx"] = k
            for key in ("dc", "dch"):
                if write[key + "_we"]:
                    write[key] = data_word(rng, 20)
            if write["p_we"] and not write["sp_we"] and not write["dch_we"] and rng.random() < 0.7:
                packet.post.append(lane)
            packet.agus[lane] = write

        for j, allowed in enumerate(STAGES):
            if rng.random() >= pressure:
                continue
            stage = rng.choice(allowed)
            if j == 9:
                dst = LR
            elif j == 10:
                dst = DP
            elif j == 1 and rng.random() < 0.5:
                dst = (R, 31)
            elif j < 7 and rng.random() < 0.4:
                dst = (R, self.index(R, 32))
            else:
                dst = self.reg()
            if (stage, dst) in used:
                continue
            used.add((stage, dst))
            packet.write(j, dst, data_word(rng), stage)
            if dst[0] == R and rng.random() < 0.3:
                if j == 0:
                    packet.add = True
                elif j == 2:
                    packet.mul = True
        return packet


def random_trace(ports, rng):
    """Exercise independent changes of step, issue, write density and locality."""
    pipe = Pipeline(ports, rng)
    source = Source(rng)
    reset_left = 2
    pending = None
    for t in range(7200):
        if t % 83 == 0:
            advance = rng.choice((0.25, 0.65, 0.93, 1, 1))
        if t % 71 == 0:
            offer = rng.choice((0, 0.35, 0.8, 0.95, 1, 1))
        if t % 53 == 0:
            pressure = rng.choice((0.08, 0.3, 0.55, 0.9))
        if t % 37 == 0:
            source.locality()
        if not reset_left and rng.random() < 0.008:
            reset_left = rng.choice((1, 1, 2, 4, 5, 7))
        reset = reset_left > 0
        reset_left -= int(reset)
        step = rng.random() < advance
        if pending is None and rng.random() < offer:
            pending = source.packet(pressure)
            pipe.reserve(pending)

        e1 = pipe.stages[0]
        if e1 and (e1.add or e1.post):
            e1.compute_e1(ports.now())
        # Vary unissued control bits independently, or present a waiting packet.
        present = pending if step or rng.random() < 0.4 else None
        # The first reset edge also terminates any preceding directed trace.
        # Its pre-edge sequence is not known to this new source.
        outputs = yield pipe.cycle(present if t else None, step, reset)
        if e1 and e1.mul and step and not reset:
            # ALU_MUL takes E1 inputs and presents its product in E2.
            op = outputs["op_o"]
            e1.writes[2]["data"] = (op["a"] * op["b"]) & WORD
        if reset or step or rng.random() < 0.12:
            pending = None


def scan_packet(i):
    """Different offsets distinguish addresses with the same field width."""
    rd = dict(a=i % 32, b=(i + 3) % 32, sb=(i + 7) % 32, vc=(i + 13) % 32, vp=(i + 19) % 32,
              mv=address(ADDRESSES[i % len(ADDRESSES)]), st=address(ADDRESSES[(i + 29) % len(ADDRESSES)]),
              bp=i % 8, cm=(i + 3) % 8, s1=i % 4, s1s=(i + 1) % 4, s7=(i + 2) % 4)
    agrd = [dict(p=(i + 2 * j) % 8, m=(i + j + 1) % 8) for j in range(3)]
    return Packet(rd, agrd)


def scan_and_reset(ports):
    pipe = Pipeline(ports, random.Random(11))
    for _ in range(4):
        yield pipe.cycle(reset=True)
    for i, dst in enumerate(LOCAL):
        packet = scan_packet(i)
        width = MASK[dst].bit_length()
        value = (i % 31 + 1) if dst[0] == S else i + 1
        if i % 2 or dst in (LR, SP):
            value |= 1 << (width - 1)
        packet.write(7, dst, value | (WORD ^ MASK[dst]))
        yield pipe.cycle(packet)
    for i in range(len(ADDRESSES) + 8):
        yield pipe.cycle(scan_packet(i))
    for _ in range(2):
        yield pipe.cycle(step=False)
    for _ in range(6):
        yield pipe.cycle(step=False, reset=True)
    for i in range(len(LOCAL) + 1):
        yield pipe.cycle(scan_packet(i))
    yield pipe.cycle()


def port_sweep(ports):
    """Read each target on both sides of its write. Probe an R alias for external destinations."""
    pipe = Pipeline(ports, random.Random(23))
    yield pipe.cycle(reset=True)
    targets = [(R, 31), (P, 7), (M, 7), (DN, 7), (DJ, 7), (DC, 7), (S, 3),
               SP, LR, DP, LS, LC, LE, CORE_ID, (CR, 11), (SR, 9)]
    for j in range(9):
        stage = STAGES[j][-1]
        packets = [scan_packet(i) for i in range(len(targets) + stage + 1)]
        for i, dst in enumerate(targets):
            data = 0xa5c00001 + (i << 8) + j
            packets[i].write(j, dst, data, stage)
            packets[i + stage - 1].rd.update(mv=address(dst), a=dst[1])
            packets[i + stage].rd.update(st=address(dst), b=dst[1])
        for packet in packets:
            yield pipe.cycle(packet)
    yield pipe.cycle()


def collisions(ports):
    """Schedule writers backwards from one common writeback edge."""
    pipe = Pipeline(ports, random.Random(31))
    yield pipe.cycle(reset=True)
    dj, r0, r1, r2, r3 = (DJ, 4), (R, 0), (R, 1), (R, 2), (R, 3)
    bouts = [
        [(3, 1, dj), (4, 7, dj)],
        [(0, 1, LC), (2, 2, r0)],
        [(0, 1, (CR, 7)), (2, 2, r1)],
        [(7, 1, DP), (10, 6, DP)],
        [(7, 5, DP), (10, 6, DP)],
        [(7, 7, DP), (10, 6, DP)],
        [(4, 7, r1), (5, 7, r2), (6, 7, r3)],
        [(3, 1, r0), (4, 7, r1), (5, 7, r2), (6, 7, r3)],
        [(7, 1, (R, 30)), (8, 1, (R, 31))],
        [(7, 7, (CR, 0)), (8, 2, LC)],
        [(7, 7, r1), (8, 2, r0), (0, 1, r0)],
        [(0, 1, r1), (2, 2, r0), (4, 7, r0)],
        [(0, 1, LR), (7, 2, LR), (9, 4, LR), (4, 7, LR)],
    ]
    for i, requests in enumerate(bouts):
        packets = [scan_packet(n) for n in range(9)]
        for j, stage, dst in requests:
            packets[7 - stage].write(j, dst, 0x80001000 + i * 16 + j, stage)
        for packet in packets[6:]:
            packet.rd.update(a=0, b=1, vc=2, st=address(r3), mv=address(dj))
        packets[7].rd["vp"] = 30
        packets[8].rd["vp"] = 31
        for packet in packets:
            yield pipe.cycle(packet)
    yield pipe.cycle()


def read_boundaries(ports):
    """Exercise E2, E6 and E7 updates around a pair of E7 reads."""
    pipe = Pipeline(ports, random.Random(47))
    yield pipe.cycle(reset=True)
    packets = [scan_packet(i) for i in range(10)]
    for packet in packets:
        packet.rd.update(a=11, sb=11, s1=3, s7=3)
    packets[0].write(2, (R, 11), 0x80000001)
    packets[0].write(7, (S, 3), 0x3f, 6)
    packets[0].write(4, (R, 11), 0x7fffffff)
    packets[0].write(5, (S, 3), 0x20)
    for i, packet in enumerate(packets):
        if i in (6, 7):
            for _ in range(2):
                yield pipe.cycle(step=False)
        yield pipe.cycle(packet)
    # A reset interrupts a held X conflict. The combinational result still
    # reflects step during reset, while the writes must never take effect.
    mul, add = scan_packet(0), scan_packet(1)
    mul.write(2, (R, 26), 123)
    add.write(0, (R, 27), 456)
    yield pipe.cycle(mul)
    yield pipe.cycle(add)
    yield pipe.cycle(step=False)
    yield pipe.cycle(reset=True)
    # Carry alternating live packets and holes all the way through E7.
    for i in range(12):
        if i % 2:
            yield pipe.cycle()
        else:
            packet = scan_packet(i)
            packet.write(0, (R, 26), 0x100 + i)
            yield pipe.cycle(packet)


def directed(ports):
    return [("scan and reset", scan_and_reset(ports)),
            ("port sweep", port_sweep(ports)),
            ("collisions", collisions(ports)),
            ("read boundaries", read_boundaries(ports))]


NO_EXTERNAL = "PIPE §4 and §10: no external operation, handshake or pending transaction."
NO_STALL = "PIPE §5 and §10: the register file has no stall output."
NO_QUIESCE = "PIPE §7 and §10: no quiesce_i, idle_o or external transaction."
EXCLUDED = {
    "PIPE_ONCE_1": NO_EXTERNAL,
    "PIPE_ONCE_2": NO_EXTERNAL,
    "PIPE_ONCE_3": NO_EXTERNAL,
    "PIPE_NO_SPEC_1": NO_EXTERNAL,
    "PIPE_STALL_1": NO_STALL,
    "PIPE_STALL_2": NO_STALL,
    "PIPE_IDLE_1": NO_EXTERNAL,
    "PIPE_IDLE_2": NO_EXTERNAL,
    "PIPE_QUIESCE_1": NO_QUIESCE,
    "PIPE_QUIESCE_2": NO_QUIESCE,
    "PIPE_QUIESCE_3": NO_QUIESCE,
}


NARROW = {P: "P", M: "M", DJ: "DJ", DN: "DN", DC: "DC", S: "S", LR: "LR", SP: "SP", DP: "DP"}
OTHERS = {CR: "CR", SR: "SR", LS: "LS", LE: "LE", LC: "LC", CORE_ID: "CORE_ID"}
CATEGORIES = {R, *NARROW, *OTHERS}
CROSS_PAIRS = ("XA", "XM", "XL", "XD", "AM", "AL", "AD", "ML", "MD", "XG", "AG", "MG")
READ_CLASSES = dict(a=R, b=R, bp=P, cm=M, sb=R, vc=R, vp=R, s1=S, s1s=S, s7=S)
READ_RANGE = {key: set(range({R: 32, P: 8, M: 8, S: 4}[cls])) for key, cls in READ_CLASSES.items()}
READ_RANGE.update(mv=set(ADDRESSES), st=set(ADDRESSES))
READ_RANGE.update({f"ag{i}_{key}": set(range(8)) for i in range(3) for key in ("p", "m")})

POINTS = {
    **{f"RFS_ENV_WR_1_W{j}_E{s}": f"Port {j} writes from E{s} on an advancing cycle"
       for j, stages in enumerate(STAGES) for s in stages},
    **{f"RFS_RD_E1_1_{key.upper()}": f"Read every {key} selection at its operand stage"
       for key in READ_RANGE},
    **{f"RFS_RD_E7_1_{key}": f"{key} sees a change made in E2 through E6" for key in ("SB", "S7")},
    **{f"RFS_RD_E7_2_{key}": f"{key} sees the old value during an E7 overwrite" for key in ("SB", "S7")},
    **{f"RFS_FIXED_1_{key.upper()}": f"{key} changes immediately after writeback" for key in (*FIXED, "sp")},
    **{f"RFS_EXT_1_{kind}_{bit}": f"Read nonzero {kind} with top bit {bit} on both mv and st"
       for kind in NARROW.values() for bit in range(2)},
    **{f"RFS_RD_OTHER_1_{kind}": f"Both mv and st read zero for {kind}" for kind in OTHERS.values()},
    **{f"RFS_RD_AGU_1_K{k}": f"All three AGUs read k={k} and its high counters" for k in range(8)},
    "RFS_RD_AGU_2": "All three read the same p and modifier set together",
    "RFS_RD_PAIR_1_EVEN": "Even vp with two different nonzero words",
    "RFS_RD_PAIR_1_ODD": "Odd vp duplicates a nonzero word",
    **{f"RFS_WR_1_W{j}": f"Write every permitted destination class on port {j}" for j in range(11)},
    "RFS_WR_2": "Observe truncation of nonzero upper bits for both 20-bit and 6-bit writes",
    **{f"RFS_GROUP_1_{g}_{kind}": f"{g} group drops an older write to a {kind.lower()} register"
       for g in "XAM" for kind in ("SAME", "DIFFERENT")},
    "RFS_GROUP_2_ONE": "A retains both writes with one non-R destination",
    "RFS_GROUP_2_BOTH": "A retains both writes with two non-R destinations",
    "RFS_GROUP_3_CR": "movx to CR leaves mul intact",
    "RFS_GROUP_3_LC": "movx to LC leaves mul intact",
    "RFS_GROUP_4": "External M winner suppresses an older local write",
    "RFS_GROUP_5": "Both divs results survive a collision with mul",
    **{f"RFS_CROSS_1_{pair}": f"Observe youngest of {pair} writing one register (G denotes AGU)"
       for pair in CROSS_PAIRS},
    "RFS_CROSS_2": "Port 9 writes lr and port 10 writes dp together",
    "RFS_CROSS_3": "mova defeats load to the same dj",
    "RFS_CROSS_4": "AGU defeats load to the same p",
    "RFS_CROSS_5_E1": "Port 7 at E1 defeats port 10 for dp",
    "RFS_CROSS_5_E7": "Port 10 defeats port 7 at E7 for dp",
    "RFS_CROSS_6": "A group loser cannot suppress an older write from another group",
    **{f"RFS_AGU_WR_1_{mask:04b}": f"Observe AGU mask {mask:04b} on each lane (p,sp,dc,dch)"
       for mask in range(16)},
    "RFS_AGU_WR_2": "All three AGUs write distinct registers together",
    "RFS_CONFLICT_1": "Stall suppresses conflict until release",
    "RFS_CONFLICT_2": "Exactly one active write port, no conflict",
    "RFS_RST_1": "Read all registers nonzero before reset and all zero afterwards",
    "PIPE_STEP_2": "Consecutive advances with live packets",
    "PIPE_STEP_3": "Alternating packets and bubbles pass through E7",
    "PIPE_ISS_1": "No D packet, an advancing cycle injects a bubble",
    "PIPE_ISS_2": "Stalled D addresses are accepted upon release",
    "PIPE_SEQ_1": "Issued sequence wraps from 15 to 0",
    "PIPE_SEQ_2": "A bubble between issues consumes no sequence number",
    "PIPE_SEQ_3": "First issue after reset has sequence zero",
    "PIPE_CTL_1": "Unissued addresses change during a drain",
    "PIPE_EMPTY_1": "At least eleven bubbles empty the pipeline",
    "PIPE_EMPTY_2": "A bubble separates two packets with the same E1 write port",
    "PIPE_RBW_1_SAME": "E1 reads a different slot's destination before writeback",
    "PIPE_RBW_1_EARLY": "E1 reads a different slot's destination before a later writeback",
    "PIPE_RBW_1_LATE": "E7 sees an earlier write by another slot of its packet",
    "PIPE_RBW_2": "Next packet reads the preceding E1 write",
    "PIPE_YOUNGEST_1_TWO": "Two units at different stages write one register",
    "PIPE_YOUNGEST_1_THREE": "Three units at different stages write one register",
    "PIPE_OPND_HOLD_1_E1": "E1 operands stable across multiple stalls through release",
    "PIPE_OPND_HOLD_1_E7": "E7 operands stable across multiple stalls through release",
    "PIPE_RST_1": "Reset interrupts eleven occupied stages",
    "PIPE_RST_2": "Reset interrupts a stalled pipeline",
    "PIPE_ENV_STEP_1": "A non-advancing cycle interrupts progress",
    "PIPE_ENV_STEP_2": "No advance throughout a sustained stall",
    "PIPE_ENV_CTL_1": "All issued read fields span their register ranges",
    "PIPE_ENV_QUIESCE_1_FOUR": "Exactly four reset cycles then resume",
    "PIPE_ENV_QUIESCE_1_LONG": "More than four reset cycles then resume",
    "RFS_GROUP_1_A_PEERS": "All three same-stage A writes to R survive",
    "RFS_GROUP_1_A_DROP": "One E1 write to R suppresses three A writes to distinct R registers",
    "RFS_GROUP_4_EXTERNAL": "Two external M destinations alone cause a conflict",
    "RFS_CROSS_5_E5": "Port 7 wins dp one stage ahead of port 10",
    "RFS_CROSS_6_NO_RETRY": "A losing M write stays suppressed when the M winner loses across groups",
    "RFS_RD_PAIR_1_TOP": "Write r30 and r31 together, then read vp=30 and vp=31 back to back",
    "RFS_RD_E7_1_E2": "Read an update at the first intervening stage",
    "RFS_RD_E7_1_E6": "Read an update held in E6 until release",
    "RFS_RD_E7_2_BOTH": "Both E7 reads overlap visible overwrites",
    "RFS_FIXED_1_EMPTY": "A fixed output changes while both read stages are empty",
    "RFS_AGU_WR_1_WRAP": "Write both counters with k at least four and observe the wrap",
    "RFS_CONFLICT_1_RESET": "An advancing reset interrupts a held conflict and clears both targets",
    "RFS_CONFLICT_1_REPEAT": "A stalled conflict commits and another conflict immediately follows",
    "PIPE_YOUNGEST_1_FOUR": "Four different groups and stages contend for the same destination",
    "PIPE_WB_1_REUSE": "Held write commits and its destination changes again at the next edge",
    "PIPE_SEQ_1_STALL": "Sequence wraps on release from a stall",
    **{f"{key}_{duration}": f"{desc} for {duration.lower()} stalled cycle(s)"
       for key, desc in (("PIPE_STEP_1", "All eleven stages occupied"),
                         ("PIPE_WB_1", "Read old value until held write commits"),
                         ("PIPE_ENV_OPND_1", "Hold operands then replace after advance"))
       for duration in ("ONE", "MULTI")},
}


def category(reg):
    return reg if reg[0] == SPC else reg[0]


@dataclass(frozen=True)
class Write:
    port: int
    stage: int
    dst: tuple
    data: int

    @property
    def group(self):
        return GROUP[self.port] if self.port < 11 else "G"

    @property
    def value(self):
        return self.data & MASK.get(self.dst, WORD)


def writes(inputs):
    for j, w in enumerate(inputs["wr_i"]):
        if w["we"]:
            yield Write(j, w["stg"], register(w["dst"]), w["data"])
    for lane, agu in enumerate(inputs["agwr_i"]):
        for dst, data in agu_targets(agu):
            yield Write(11 + lane, 1, dst, data)


class Frame:
    """Attach the issuing cycle to each live read and decode observed operand values."""

    def __init__(self, cycle, advances):
        self.inputs = cycle["in"]
        self.pipe = self.inputs["pipe_i"]
        self.rd = self.inputs["rd_i"]
        self.agrd = self.inputs["agrd_i"]
        self.issue = self.pipe["iss"]
        self.step = self.pipe["step"]
        self.op = cycle["out"]["op_o"]
        self.ag = cycle["out"]["agop_o"]
        self.conflict = cycle["out"]["wb_conflict_o"]
        self.writes = list(writes(self.inputs))
        self.ports = {w.port: w for w in self.writes if w.port < 11}
        self.pos = len(advances)
        self.e1 = advances[-1] if advances and advances[-1].issue else None
        self.e7 = advances[-7] if self.pos >= 7 and advances[-7].issue else None
        self.full = self.pos >= 11 and all(f.issue for f in advances[-11:])
        self.fixed = {reg: self.op[key] for key, reg in FIXED.items()} | {SP: self.ag[0]["sp"]}
        self.values = dict(self.fixed)
        self.select = {}
        self.decode_reads()

    def decode_reads(self):
        for key, cls in READ_CLASSES.items():
            packet = self.e7 if key in ("sb", "s7") else self.e1
            if packet:
                idx = packet.rd[key]
                self.select[key] = idx
                self.values[cls, idx] = self.op[key] & WORD
        if not self.e1:
            return
        self.values[R, self.select["vp"] | 1] = self.op["vp"] >> 32
        for key in ("mv", "st"):
            dst = register(self.e1.rd[key])
            self.select[key] = dst
            if dst in MASK:
                self.values[dst] = self.op[key] & MASK[dst]
        for i, (addr, data) in enumerate(zip(self.e1.agrd, self.ag)):
            p, k = addr["p"], addr["m"]
            self.select[f"ag{i}_p"] = p
            self.select[f"ag{i}_m"] = k
            self.values[P, p] = data["p"]
            self.values[M, k] = data["m"]
            for cls, name in ((DJ, "dj"), (DN, "dn"), (DC, "dc")):
                self.values[cls, k] = data[name]
                self.values[cls, (k + 4) % 8] = data[name + "h"]

    def visible(self, w):
        """The next observation identifies this writer uniquely, before any overwrite."""
        return (self.after.get(w.dst) == w.value and
                sum(x.dst == w.dst and x.value == w.value for x in self.writes) == 1)

    def retained(self, w):
        return self.visible(w) and w.dst in self.before and self.before[w.dst] != w.value

    def unchanged(self, w):
        return (w.dst in self.before and self.after.get(w.dst) == self.before[w.dst]
                and w.value != self.before[w.dst])


def observations(cycles):
    """Use pin readbacks only. Any potential overwrite ends an observation window."""
    frames, advances = [], []
    seen = {}
    for cycle in cycles:
        f = Frame(cycle, advances)
        frames.append(f)
        seen.update(f.values)
        if f.step:
            advances.append(f)
            f.before = {w.dst: seen.pop(w.dst) for w in f.writes if w.dst in seen}
    nonzero = all(seen.get(reg) for reg in LOCAL)
    seen = {}
    for f in reversed(frames):
        if f.step:
            f.after = {w.dst: seen.pop(w.dst) for w in f.writes if w.dst in seen}
        seen.update(f.values)
    cleared = all(seen.get(reg) == 0 for reg in LOCAL)
    return frames, advances, nonzero, cleared


class Coverage:
    """Accumulate ranges across reset intervals, separately for each trace."""

    def __init__(self, hit):
        self.hit = hit
        self.bins = defaultdict(set)
        self.read_fields = set()

    def collect(self, name, item, required):
        found = self.bins[name]
        if found >= required:
            return False
        found.add(item)
        if found >= required:
            self.hit(name)
            return True
        return False

    def reads(self, f):
        for key, idx in f.select.items():
            if key in self.read_fields:
                continue
            if key in ("mv", "st"):
                reg = idx
                if reg in MASK and not f.op[key]:
                    continue
            elif key.startswith("ag"):
                if not f.ag[int(key[2])][key[-1]]:
                    continue
            elif not f.op[key] & WORD:
                continue
            if self.collect("RFS_RD_E1_1_" + key.upper(), idx, READ_RANGE[key]):
                self.read_fields.add(key)
                if len(self.read_fields) == len(READ_RANGE):
                    self.hit("PIPE_ENV_CTL_1")

        if not f.e1:
            return
        for key in ("mv", "st"):
            reg = f.select[key]
            kind = category(reg)
            if kind in NARROW and f.op[key]:
                bit = (f.op[key] >> (MASK[reg].bit_length() - 1)) & 1
                self.collect(f"RFS_EXT_1_{NARROW[kind]}_{bit}", key, {"mv", "st"})
            if kind in OTHERS and not f.op[key]:
                self.collect("RFS_RD_OTHER_1_" + OTHERS[kind], key, {"mv", "st"})
        low, high = f.op["vp"] & WORD, f.op["vp"] >> 32
        if f.e1.rd["vp"] % 2:
            if low and high == low:
                self.hit("RFS_RD_PAIR_1_ODD")
        elif low and high and low != high:
            self.hit("RFS_RD_PAIR_1_EVEN")
        for i, a in enumerate(f.ag):
            if all(a[key] and a[key + "h"] and a[key] != a[key + "h"] for key in ("dj", "dn", "dc")):
                self.collect(f"RFS_RD_AGU_1_K{f.e1.agrd[i]['m']}", i, {0, 1, 2})
        x, y, z = f.e1.agrd
        if x == y == z and f.ag[0] == f.ag[1] == f.ag[2] and all(f.ag[0].values()):
            self.hit("RFS_RD_AGU_2")

    def writeback(self, f, following):
        for j, w in f.ports.items():
            if w.dst in MASK:
                if not f.retained(w):
                    continue
                self.hit(f"RFS_ENV_WR_1_W{j}_E{w.stage}")
                if w.data > MASK[w.dst] and w.value:
                    self.collect("RFS_WR_2", MASK[w.dst], {63, PTR})
            else:
                # Check an alias candidate on both sides of the external write.
                alias = R, w.dst[1]
                if (f.conflict or not following or alias not in f.values
                        or following.values.get(alias) != f.values[alias] or w.data == f.values[alias]):
                    continue
            allowed = {9: {LR}, 10: {DP}}.get(j, CATEGORIES)
            self.collect(f"RFS_WR_1_W{j}", category(w.dst), allowed)

        if following:
            for name, reg in (FIXED | {"sp": SP}).items():
                if following.fixed[reg] != f.fixed[reg] and any(w.dst == reg for w in f.writes):
                    self.hit("RFS_FIXED_1_" + name.upper())
                    if not following.e1 and not following.e7:
                        self.hit("RFS_FIXED_1_EMPTY")
        if len(f.writes) == 1 and not f.conflict and f.retained(f.writes[0]):
            self.hit("RFS_CONFLICT_2")

        if f.e1 and following:
            active = []
            for i, agu in enumerate(f.inputs["agwr_i"]):
                mask = "".join(str(agu[k]) for k in AGU_ENABLES)
                parts = [w for w in f.writes if w.port == i + 11]
                if all(f.retained(w) for w in parts):
                    self.collect("RFS_AGU_WR_1_" + mask, i, {0, 1, 2})
                    if parts:
                        active.append(parts)
                    if agu["dc_we"] and agu["dch_we"] and agu["m_idx"] >= 4 and agu["dc"] != agu["dch"]:
                        self.hit("RFS_AGU_WR_1_WRAP")
            destinations = [w.dst for parts in active for w in parts]
            if len(active) == 3 and len(set(destinations)) == len(destinations):
                self.hit("RFS_AGU_WR_2")

    def arbitration(self, f):
        ports = f.ports
        a = [w for w in ports.values() if w.group == "A"]
        if {4, 5, 6} <= ports.keys() and all(w.dst[0] == R for w in a):
            if all(f.retained(ports[j]) for j in (4, 5, 6)):
                self.hit("RFS_GROUP_1_A_PEERS")
            if (3 in ports and f.retained(ports[3]) and f.conflict
                    and all(f.unchanged(ports[j]) for j in (4, 5, 6))):
                self.hit("RFS_GROUP_1_A_DROP")
        if len(a) == 2 and a[0].stage != a[1].stage and all(f.retained(w) for w in a):
            count = sum(w.dst[0] != R for w in a)
            if count:
                self.hit("RFS_GROUP_2_ONE" if count == 1 else "RFS_GROUP_2_BOTH")
        if 0 in ports and 2 in ports and 1 not in ports and ports[2].dst[0] == R and f.retained(ports[2]):
            if ports[0].dst[0] == CR:
                self.hit("RFS_GROUP_3_CR")
            if ports[0].dst == LC:
                self.hit("RFS_GROUP_3_LC")
        if 9 in ports and 10 in ports and f.retained(ports[9]) and f.retained(ports[10]):
            self.hit("RFS_CROSS_2")
        if not f.conflict:
            return

        if {7, 8} == ports.keys() and len(f.writes) == 2 and ports[7].stage != ports[8].stage:
            if all(w.dst in EXTERNAL for w in f.writes):
                self.hit("RFS_GROUP_4_EXTERNAL")
        if {0, 1, 2} <= ports.keys() and ports[1].dst == (R, 31) and all(ports[j].dst[0] == R for j in range(3)):
            if (f.retained(ports[0]) and f.retained(ports[1]) and
                    (f.unchanged(ports[2]) or ports[2].dst in (ports[0].dst, ports[1].dst))):
                self.hit("RFS_GROUP_5")

        # Record contenders by the two distinct conflict causes. A losing write
        # to a different address needs a read on both sides of the edge.
        discarded = set()
        for group in "XAM":
            entries = [w for w in ports.values() if w.group == group and (group == "M" or w.dst[0] == R)]
            for old in entries:
                for young in entries:
                    if young.stage >= old.stage:
                        continue
                    discarded.add(old)
                    if group == "M" and young.dst in EXTERNAL and f.unchanged(old):
                        self.hit("RFS_GROUP_4")
                    if group == "M" and f.unchanged(old) and any(
                            w.group != group and w.dst == young.dst and w.stage < young.stage and f.retained(w)
                            for w in f.writes):
                        self.hit("RFS_CROSS_6_NO_RETRY")
                    if not f.retained(young):
                        continue
                    if young.dst == old.dst:
                        self.hit(f"RFS_GROUP_1_{group}_SAME")
                    elif f.unchanged(old):
                        self.hit(f"RFS_GROUP_1_{group}_DIFFERENT")
                    elif any(w.group != group and w.stage > old.stage and w.dst == old.dst
                             and f.retained(w) for w in f.writes):
                        self.hit("RFS_CROSS_6")

        by_reg = defaultdict(list)
        for w in f.writes:
            if w not in discarded and w.dst in MASK:
                by_reg[w.dst].append(w)
        for dst, contenders in by_reg.items():
            if len(contenders) < 2:
                continue
            young, *older = sorted(contenders, key=lambda w: w.stage)
            if not f.retained(young) or len({w.value for w in contenders}) != len(contenders):
                continue
            groups = {w.group for w in contenders}
            if (len(groups) == len(contenders) and len(groups) in (2, 3, 4)
                    and len(contenders) == sum(w.dst == dst for w in f.writes)):
                count = {2: "TWO", 3: "THREE", 4: "FOUR"}[len(groups)]
                self.hit("PIPE_YOUNGEST_1_" + count)
            for old in older:
                pair = young.group + old.group
                if pair[::-1] in CROSS_PAIRS:
                    pair = pair[::-1]
                if pair in CROSS_PAIRS:
                    self.hit("RFS_CROSS_1_" + pair)
                if young.port == 3 and old.port == 4 and dst[0] == DJ:
                    self.hit("RFS_CROSS_3")
                if young.group == "G" and old.port == 4 and dst[0] == P:
                    self.hit("RFS_CROSS_4")
                if {young.port, old.port} == {7, 10} and ports[7].stage in (1, 5, 7):
                    self.hit(f"RFS_CROSS_5_E{ports[7].stage}")

    def dependencies(self, f, advances):
        if (f.pos >= 2 and f.e1 and f.e1.rd["vp"] == 31
                and advances[f.pos - 1].e1 and advances[f.pos - 1].e1.rd["vp"] == 30):
            pair = advances[f.pos - 2]
            if all(any(w.dst == (R, n) and pair.retained(w) for w in pair.writes) for n in (30, 31)):
                self.hit("RFS_RD_PAIR_1_TOP")
        for w in f.writes:
            if not f.retained(w):
                continue
            # E1 of the producing packet. Use a reader belonging to another slot.
            first = advances[f.pos - w.stage + 1]
            if w.group in "AM" and w.dst == (R, first.e1.rd["a"]):
                if first.op["a"] != w.value:
                    self.hit("PIPE_RBW_1_SAME" if w.stage == 1 else "PIPE_RBW_1_EARLY")
            if w.stage == 1 and f.issue and w.dst == (R, f.rd["a"]):
                if f.pos + 1 < len(advances) and advances[f.pos + 1].op["a"] == w.value:
                    self.hit("PIPE_RBW_2")

        if not f.e7:
            return
        overwritten = 0
        for key, cls in (("sb", R), ("s7", S)):
            dst = cls, f.e7.rd[key]
            if any(w.dst == dst and w.value != f.op[key] and f.visible(w) for w in f.writes):
                self.hit("RFS_RD_E7_2_" + key.upper())
                overwritten += 1
            # Find the last actual writer since E1 without looking through
            # another potential overwrite. Its packet need not be the reader.
            for prev in reversed(advances[f.pos - 6:f.pos]):
                candidates = [w for w in prev.writes if w.dst == dst]
                if not candidates:
                    continue
                for w in candidates:
                    stage = 7 - (f.pos - prev.pos)
                    if prev.before.get(dst) is None or not prev.retained(w) or f.op[key] != w.value:
                        continue
                    if stage > 1:
                        self.hit("RFS_RD_E7_1_" + key.upper())
                    if stage == 2:
                        self.hit("RFS_RD_E7_1_E2")
                    if stage == 6 and prev.held:
                        self.hit("RFS_RD_E7_1_E6")
                    if w.stage == stage and w.group in "XM":
                        self.hit("PIPE_RBW_1_LATE")
                break
        if overwritten == 2:
            self.hit("RFS_RD_E7_2_BOTH")

    def stalls(self, held, release, following):
        duration = "ONE" if len(held) == 1 else "MULTI"
        self.hit("PIPE_ENV_STEP_1")
        if release.full:
            self.hit("PIPE_STEP_1_" + duration)
        if release.issue and held[-1].rd == release.rd and held[-1].agrd == release.agrd and following:
            self.hit("PIPE_ISS_2")
        e1_keys = ("a", "b", "mv", "st", "bp", "cm", "vc", "vp", "s1", "s1s")
        e1_hold = release.e1 and all(f.ag == release.ag and all(f.op[k] == release.op[k] for k in e1_keys)
                                    for f in held)
        e7_hold = release.e7 and all(f.op["sb"] == release.op["sb"] and f.op["s7"] == release.op["s7"]
                                    for f in held)
        if len(held) > 1:
            if e1_hold:
                self.hit("PIPE_OPND_HOLD_1_E1")
            if e7_hold:
                self.hit("PIPE_OPND_HOLD_1_E7")
            if e1_hold and e7_hold and release.writes:
                self.hit("PIPE_ENV_STEP_2")
        if e1_hold and e7_hold and following and following.e1 and following.e7:
            if following.op["a"] != release.op["a"] and following.op["sb"] != release.op["sb"]:
                self.hit("PIPE_ENV_OPND_1_" + duration)
        if all(f.writes == release.writes and not f.conflict for f in held):
            if release.conflict:
                self.hit("RFS_CONFLICT_1")
                if following and following.step and following.conflict:
                    self.hit("RFS_CONFLICT_1_REPEAT")
            for w in release.writes:
                if w.dst in release.values and all(f.values.get(w.dst) == release.values[w.dst] for f in held):
                    if release.retained(w):
                        self.hit("PIPE_WB_1_" + duration)
                        if following and following.step and any(
                                x.dst == w.dst and following.retained(x) for x in following.writes):
                            self.hit("PIPE_WB_1_REUSE")

    def pipeline(self, frames, advances):
        held = []
        previous_issue = None
        empty = 0
        for i, f in enumerate(frames):
            self.reads(f)
            if not f.step:
                held.append(f)
                continue
            following = frames[i + 1] if i + 1 < len(frames) else None
            f.held = bool(held) and all(h.writes == f.writes for h in held)
            if held:
                self.stalls(held, f, following)
                held = []
            self.writeback(f, following)
            self.arbitration(f)
            self.dependencies(f, advances)
            if f.e1 and f.e7 and i >= 2 and frames[i - 1].step and frames[i - 2].step:
                self.hit("PIPE_STEP_2")
            if f.pos >= 7:
                last = [a.issue for a in advances[f.pos - 7:f.pos]]
                if last == [1, 0, 1, 0, 1, 0, 1]:
                    self.hit("PIPE_STEP_3")
            if f.issue:
                if previous_issue is None and f.pipe["seq"] == 0:
                    self.hit("PIPE_SEQ_3")
                if previous_issue:
                    seq = previous_issue.pipe["seq"]
                    if (seq, f.pipe["seq"]) == (15, 0):
                        self.hit("PIPE_SEQ_1")
                        if f.held:
                            self.hit("PIPE_SEQ_1_STALL")
                    if empty and f.pipe["seq"] == (seq + 1) % 16:
                        self.hit("PIPE_SEQ_2")
                previous_issue = f
                empty = 0
            else:
                empty += 1
                if following and not following.e1 and not any(w.stage == 1 for w in following.writes):
                    self.hit("PIPE_ISS_1")
                if empty >= 11 and previous_issue and following:
                    self.hit("PIPE_EMPTY_1")
                    drain = advances[f.pos - 10:f.pos + 1]
                    if all(a.rd != b.rd and a.agrd != b.agrd for a, b in zip(drain, drain[1:])):
                        self.hit("PIPE_CTL_1")
            if f.pos >= 3 and f.e1 and not advances[f.pos - 2].issue and advances[f.pos - 3].issue:
                first = advances[f.pos - 2]
                if any(w.stage == 1 and w.port in first.ports and first.ports[w.port].stage == 1
                       for w in f.ports.values()):
                    self.hit("PIPE_EMPTY_2")


def sample(cycles, hit):
    """Never propagate an operand or pending readback through a reset edge."""
    coverage = Coverage(hit)
    nonzero = False
    advances = []
    resets = []
    last = None
    for running, group in groupby(cycles, lambda c: c["in"]["rst_n"]):
        if not running:
            resets = list(group)
            continue
        frames, steps, all_nonzero, zero_readback = observations(group)
        if resets:
            if len(resets) == 4:
                hit("PIPE_ENV_QUIESCE_1_FOUR")
            if len(resets) > 4:
                hit("PIPE_ENV_QUIESCE_1_LONG")
            if nonzero and zero_readback:
                hit("RFS_RST_1")
            if not any(frames[0].fixed.values()):
                if len(advances) >= 11 and all(f.issue for f in advances[-11:]):
                    hit("PIPE_RST_1")
                if advances and last and not last.step:
                    hit("PIPE_RST_2")
                    reset = resets[0]
                    if (reset["in"]["pipe_i"]["step"] and reset["out"]["wb_conflict_o"]
                            and last.writes == list(writes(reset["in"])) and not last.conflict
                            and all(w.dst in frames[0].fixed and w.value for w in last.writes)):
                        hit("RFS_CONFLICT_1_RESET")
        coverage.pipeline(frames, steps)
        nonzero = all_nonzero
        advances = steps
        last = frames[-1]
