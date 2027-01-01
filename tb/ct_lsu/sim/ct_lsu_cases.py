"""Packet stimulus, a responding data memory and pin-based coverage for ct_lsu."""

import random
from dataclasses import dataclass

from ct_lsu_env import SLOTS
from ct_lsu_model import (Model, NONE, W, S8, U8, S16, U16, Q, V128, V256, CV4, CV6,
                          RAW, GATHER, SCALAR_BITS, HALF, WORD)

OPERANDS = {1: {"st_i": 32, "vs_i": 256, "v4_i": 256}, 2: {"vq_i": 128},
            4: {"cv4_i": 256}, 6: {"cv6_i": 256}, 7: {"sb_i": 32}}
LOCAL = 0x70000


def control(rng, channel, op, sub=False):
    """DEC_LS. Fill unused fields with arbitrary bits, including reserved codes."""
    dst = dict(cls=rng.getrandbits(4), idx=rng.getrandbits(5))
    vector = dict(file=rng.getrandbits(2), idx=rng.getrandbits(4), mask=rng.getrandbits(4))
    if op in SCALAR_BITS and not sub:
        cls = rng.choice((0, 0, 1, 2, 3, 4, 5, 7)) if op == W else 0
        dst = dict(cls=cls, idx=4 if cls == 7 else rng.randrange(8 if cls else 32))
    if op == Q and channel == 0:
        vector = dict(file=1, idx=rng.randrange(4), mask=1)
    if op in (V128, V256, GATHER) and channel != 2:
        if channel == 0 and op == V256 and rng.randrange(2):
            vector = dict(file=2, idx=rng.randrange(9), mask=1 << rng.randrange(4))
        else:
            vector = dict(file=0, idx=rng.randrange(12), mask=1 << rng.randrange(2))
    return dict(op=op, st=int(channel == 2 or sub), sdst=dst, vdst=vector,
                g4=dict(hi=rng.randrange(2), sz=rng.randrange(3 if op == GATHER else 4)))


@dataclass
class Packet:
    ctl: list
    addresses: list
    values: dict


def packet(rng, a=NONE, b=NONE, s=NONE, *, sub=False, addr=(LOCAL, LOCAL, LOCAL),
           lanes=None, size=None, high=None, **data):
    ctl = [control(rng, c, op, c == 0 and sub) for c, op in enumerate((a, b, s))]
    values = {name: rng.getrandbits(bits) for fields in OPERANDS.values() for name, bits in fields.items()}
    if lanes is not None:
        g4 = ctl[1]["g4"]
        if size is not None:
            g4["sz"] = size
        if high is not None:
            g4["hi"] = high
        for lane, address in enumerate(lanes):
            shift = 32 * (4 * g4["hi"] + lane)
            values["v4_i"] = (values["v4_i"] & ~(0xfffff << shift)) | (address << shift)
    return Packet(ctl, list(addr), values | data)


def random_packet(rng, density, hot):
    def address():
        if rng.random() < .16:
            return rng.getrandbits(20)
        base = rng.choice((4, 5, 6, 7, 7, 7)) << 16
        if rng.random() < .12:
            base -= 0x40000
        return base | (rng.getrandbits(16) & (0x7f if hot else 0xffff))

    a, b, s = (rng.choice(slot[1:]) if rng.random() < density else NONE for slot in SLOTS)
    sub = a in (S8, S16) and rng.random() < .55
    near = address()
    addr = [near ^ rng.getrandbits(5) if rng.random() < .37 else address() for _ in range(3)]
    lanes = [near ^ rng.getrandbits(5) if rng.randrange(2) else address() for _ in range(4)]
    return packet(rng, a, b, s, sub=sub, addr=addr, lanes=lanes if b == GATHER else None)


class Memory:
    """One-cycle arbitration and one-cycle SRAM reads, with eight word enables per row."""

    def __init__(self, ports, rng):
        self.rng = rng
        self.grants = {}
        self.returns = {}
        # DMARB_RST preserves memory across resets, including between traces.
        if not hasattr(ports, "initial_rows"):
            ports.initial_rows = {}
            ports.rows = {}
        self.initial = ports.initial_rows
        self.rows = ports.rows

    def response(self):
        bits = self.rng.getrandbits
        bus = []
        for port in range(12):
            grant = self.grants.get(port)
            reply = self.returns.get(port)
            bus.append(dict(gnt=int(grant is not None), gtag=grant["tag"] if grant else bits(6),
                            rvalid=int(reply is not None), rtag=reply[0] if reply else bits(6),
                            rdata=reply[1] if reply else bits(256)))
        return bus

    def clock(self, requests, probability, reset):
        # DMARB_GNT, DMARB_ACC, DMARB_RD. Pending gnt/rvalid have already
        # appeared this cycle, even on the first cycle of peer reset.
        self.returns = {}
        if reset:
            self.grants.clear()
            return
        for port, grant in self.grants.items():
            commit = requests[port]
            if not commit["commit"] or commit["ctag"] != grant["tag"]:
                continue
            key = (port // 3, grant["addr"] >> 1)
            line = self.rows[key]
            if grant["we"]:
                for word in range(8):
                    if grant["wmask"] >> word & 1:
                        mask = WORD << (32 * word)
                        line = (line & ~mask) | (grant["wdata"] & mask)
                self.rows[key] = line
            else:
                if not grant["wide"]:
                    mask = HALF << (128 * (grant["addr"] & 1))
                    line = (line & mask) | (self.rng.getrandbits(256) & ~mask)
                self.returns[port] = grant["tag"], line

        # LSU_ORDER already excludes contending requests. Other masters can
        # deny a grant independently of the core's ability to advance.
        self.grants = {}
        for port, req in enumerate(requests):
            if req["req"]:
                chance = probability[port % 3] if isinstance(probability, tuple) else probability
                if self.rng.random() < chance:
                    self.grants[port] = req
                    # The checker needs the initial row before the access edge.
                    key = (port // 3, req["addr"] >> 1)
                    initial = self.rng.getrandbits(256)
                    if key not in self.rows:
                        self.initial[key] = self.rows[key] = initial


class Driver:
    """D through E11. A packet advances with all of its operands or stays put."""

    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.memory = Memory(ports, rng)
        self.predictor = Model(ports)
        self.seq = 0
        self.stages = [None] * 12
        self.nbr = 7

    def beat(self, issue=None, *, hold=False, grant=1, wait=0, skip=None, quiet=0,
             reset=False, peer=True, present=None):
        rng = self.rng
        self.ports.peer_reset = reset and peer
        inputs = dict(rst_n=int(not reset), nbr_i=self.nbr, long_wait_i=int(wait),
                      quiesce_i=int(quiet), dm_rsp_i=self.memory.response(),
                      skip_b_i=rng.randrange(2) if skip is None else skip)
        for stage, fields in OPERANDS.items():
            pkt = self.stages[stage] if not reset else None
            for name, bits in fields.items():
                inputs[name] = pkt.values[name] if pkt else rng.getrandbits(bits)
        first = self.stages[1]
        inputs["addr_i"] = first.addresses if first and not reset else [rng.getrandbits(20) for _ in range(3)]
        # stall_o depends on the new grants, which are not on the pins yet.
        # Use the checked model for this combinational path only.
        step = not (reset or quiet or hold or self.predictor.plan(inputs).stalled)
        issued = issue if step else None
        pipe = dict(step=int(step), iss=int(issued is not None), seq=self.seq if issued else rng.randrange(16))
        if reset:
            pipe.update(step=rng.randrange(2), iss=rng.randrange(2))
        inputs["pipe_i"] = pipe
        shown = issued or present
        ctl = self.ports.inputs["ctl_i"]
        inputs["ctl_i"] = shown.ctl if shown else self.ports.unpack(ctl, rng.getrandbits(self.ports.width(ctl)))
        output = yield inputs
        self.memory.clock(output["dm_req_o"], grant, self.ports.peer_reset)
        self.predictor.step(inputs)
        if reset:
            self.stages = [None] * 12
            self.seq = 0
        elif step:
            self.stages[1:] = [issued] + self.stages[1:11]
            self.seq = (self.seq + int(issued is not None)) & 15
        return step

    def advance(self, issue=None, **options):
        while not (yield from self.beat(issue, **options)):
            pass

    def drain(self):
        for _ in range(12):
            yield from self.advance()


def random_trace(ports, rng):
    """Independently change issue, contention, traffic locality and external stalls."""
    driver = Driver(ports, rng)
    reset_left, quiet, peer = 2, False, True
    offer = None
    releasing = False
    for cycle in range(8000):
        if cycle % 83 == 0:
            grant = rng.choice((.13, .42, .78, 1, 1))
        if cycle % 119 == 0:
            issue = rng.choice((.24, .7, .95, 1))
        if cycle % 61 == 0:
            hold = rng.choice((.02, .15, .52))
            wait = rng.choice((.01, .12, .4))
        if cycle % 151 == 0:
            density = rng.choice((.35, .78, 1))
            hot = rng.random() < .6

        if not reset_left and not releasing:
            if rng.random() < .005:
                reset_left = rng.randint(4 if quiet else 1, 6)
                peer = bool(rng.getrandbits(1))
            elif quiet:
                if ports.now()["idle_o"] and rng.random() < .65:
                    reset_left = rng.randint(4, 7)
                    peer = False
            else:
                quiet = rng.random() < .004

        if reset_left:
            yield from driver.beat(reset=True, peer=peer, quiet=quiet or rng.randrange(2),
                                   wait=rng.randrange(2), grant=grant)
            offer = None
            driver.nbr = rng.choice((7, 7, rng.randrange(8)))
            reset_left -= 1
            if not reset_left:
                quiet = False
                releasing = True
        else:
            releasing = False
            if not offer and rng.random() < issue:
                offer = random_packet(rng, density, hot)
            if (yield from driver.beat(offer, grant=grant, hold=rng.random() < hold,
                                       quiet=quiet, wait=rng.random() < wait)):
                offer = None

    if quiet or reset_left:
        for _ in range(max(4, reset_left)):
            yield from driver.beat(reset=True, quiet=quiet, peer=peer)
    yield from driver.drain()


EXCLUDED = {
    "PIPE_RBW_1": "Only the register file sees source register numbers and read-after-write values.",
    "PIPE_RBW_2": "The LSU has no register read addresses or register file state.",
    "PIPE_YOUNGEST_1": "All LSU writebacks are E7. Arbitration between producers is outside the LSU.",
    "PIPE_QUIESCE_2": "LSU_ENV_GNT and LSU_ENV_RD fix both latencies at one cycle. LSU_QUIESCE "
                       "stops retries after the first cycle, so no late response can be pending.",
}

POINTS = {
    "LSU_ENV_GNT_1": "First attempt granted on the next cycle",
    "LSU_ENV_GNT_2": "Request denied, later retry granted",
    "LSU_ENV_GNT_3": "Consecutive requests denied more than once",
    "LSU_DROP_1": "Subword write displaced by store six steps later",
    "LSU_DROP_2": "CV6 displaced by store two steps later",
    "LSU_DROP_3": "Both older stores disappear together",
    "LSU_DROP_4": "Unavailable winner displaces a reachable store",
    "LSU_SKIP_2": "Cancelled unavailable RAW generates no event or data",
    "LSU_SKIP_4": "Skip high on a non-RAW B load that writes back",
    "LSU_4X_ADDR_4": "Gather and vector store consume different E1 vectors",
    "LSU_UNAVAIL_3": "Unavailable subword store has neither bus phase nor pending write",
    "LSU_EVT_1": "Held E1 produces a single event on entering E2",
    "LSU_EVT_2": "Multiple slots report on one edge",
    "LSU_EVT_2_ALIAS": "One low alias raises both event outputs",
    "LSU_DONE_2": "All complete, held for at least two cycles without reissue",
    "LSU_RETRY_2": "A channel retries after both other channels finish",
    "LSU_FIRST_2": "Multiple grants during one issue bubble",
    "LSU_4X_SECOND_2": "An unavailable first lane releases its reachable successor",
    "LSU_4X_SECOND_1_HANDOFF": "Next lane requests on the first lane's completion cycle",
    "LSU_4X_SECOND_1_SPLIT": "Lane two requests while lane one is still retrying",
    "LSU_WB_4X_2": "Zero slice for an unavailable lane beside nonzero data",
    "LSU_COMMIT_2": "Back-to-back committed retries",
    "LSU_COMMIT_1_OVERLAP": "Request, committed grant and data for three tags on the same port",
    "LSU_VOID_2": "Void grant immediately suppresses the remaining first attempts",
    "LSU_ORDER_2": "E11 subword write precedes same-bank E5 load",
    "LSU_ORDER_3": "Wide request separates two narrow requests to opposite halves",
    "LSU_ORDER_4": "Voided predecessor continues to block younger access",
    "LSU_ONE_REQ_1": "At most one requesting direction per channel throughout the trace",
    "LSU_STALL_2": "Several directions stall concurrently",
    "LSU_STALL_3": "Direction stall coincides with long wait",
    "LSU_VISIBLE_2": "Two successive writes to a word followed by a load of the newer data",
    "LSU_VISIBLE_3": "Overlapping store and load with delayed grant and visible new bytes",
    "LSU_SUBWORD_3": "Subword source changes just before E7 and appears on the write bus",
    "LSU_SUBWORD_2_OVERWRITE": "E11 restores old bytes over a word written since the E5 read",
    "LSU_RDATA_2": "Adjacent packets with loads held together and both written back",
    "LSU_WB_S_2": "Subword store does not write a scalar register in E7",
    "LSU_RAW_4": "Gather writeback with both raw buses zero",
    "LSU_RAW_5": "Cancelled load reaches E7 without raw data",
    "LSU_RAW6_2": "Held RAW remains visible through at least two non-advancing E6 cycles",
    "LSU_RAW6_3": "Unavailable RAW supplies zero on a valid E6 cycle",
    "LSU_WB_IDLE_1": "Store-only packet has no writeback",
    "LSU_WB_IDLE_2": "Bubble has no writeback",
    "LSU_ST_PEND_2": "Pending bit high on completion, clear on next cycle",
    "LSU_ST_PEND_3": "Pending bit falls on the first application cycle of a discarded write",
    "LSU_ST_PEND_2_SECOND": "A subword write keeps the packet pending after its E5 store completes",
    "LSU_IDLE_2": "Quiesce starts with a bus request and reaches idle after it",
    "LSU_RST_1_REUSE": "Late read on reissue, new same-tag read granted first try and written back",
    "LSU_RST_1_REUSE_RETRY": "Late read on reissue, new same-tag read retried and written back",
    "LSU_RST_1_REUSE_NO_REPLY": "No late reply, new same-tag read issued on release and written back",
    "LSU_QUIESCE_1_GRANT": "Quiesce begins on a committed read grant with data still to come",
    "PIPE_STEP_2": "Consecutive advances with issued operations",
    "PIPE_STEP_3": "Alternating packets and bubbles advance into the pipeline",
    "PIPE_ISS_1": "No D packet, bubble passes through writeback",
    "PIPE_ISS_2": "Offered memory packet held through stall then issued",
    "PIPE_SEQ_1": "Sequence wraps from 15 to 0 and both tags appear",
    "PIPE_SEQ_2": "Bubble between consecutive issue tags",
    "PIPE_SEQ_3": "First transaction after reset has sequence zero",
    "PIPE_EMPTY_1": "At least eleven empty steps leave idle with no bus or writeback activity",
    "PIPE_EMPTY_2": "Same load kind on both sides of a bubble",
    "PIPE_ONCE_1": "Completed store held for multiple cycles until advance",
    "PIPE_ONCE_2": "Store completion and advance on the same cycle",
    "PIPE_ONCE_3": "Repeated grants while stalled after a completed operation",
    "PIPE_NO_SPEC_1": "Memory control held in D for eight cycles on an empty pipeline",
    "PIPE_STALL_2": "Final direction clears and pipeline advances immediately",
    "PIPE_IDLE_2": "Drained after real traffic",
    "PIPE_RST_1": "Reset with all eleven stages occupied",
    "PIPE_RST_2": "Reset during a stall",
    "PIPE_QUIESCE_3": "Successful transaction after a complete soft reset",
    "PIPE_ENV_STEP_1": "External hold inserted between advances",
    "PIPE_ENV_STEP_2": "No advance throughout a multi-cycle stall",
}

NAMES = ("NONE", "W", "S8", "U8", "S16", "U16", "Q", "V128", "V256", "CV4", "CV6", "RAW", "4X")
STORE_KINDS = (W, Q, V128, V256, CV4, CV6, S8, S16)
WRITE_STAGE = {"NORMAL": 5, "CV6": 7, "SUB": 11}
VECTOR_LOADS = ((0, Q), (0, V128), (0, V256), (1, V128), (1, V256))
# Compare the three visibility boundaries on the same scale, including
# distances zero and one beyond the latest boundary.
DISTANCES = range(8)
SCALAR_REGS = {0: range(32), **{cls: range(8) for cls in range(1, 6)}, 7: (4,)}
VECTOR_REGS = {0: (range(12), (1, 2)), 1: (range(4), (1,)), 2: (range(9), (1, 2, 4, 8))}


def bins(base, values, description):
    for value in values:
        POINTS[f"{base}_{value}"] = f"{description} ({value})"


bins("LSU_ENV_GNT_4", [f"G{g}_STEP{s}" for g in range(2) for s in range(2)], "Grant and advance")
bins("LSU_ENV_GNT_4", [f"G{g}_STALL{s}" for g in range(2) for s in range(2)], "Grant and LSU stall")
bins("LSU_ENV_RD_1", ("E5", "E6"), "Read response stage")
bins("LSU_ENV_NBR_1", range(8), "Neighbor mask in use")
bins("LSU_REQ_VALID_1", ("READ", "WRITE", "NONE"), "Request fields observed")
bins("LSU_4X_LDA_1", ("LOAD", "SUB"), "Gather suppresses lda")
bins("LSU_SKIP_1", ("KEEP", "CANCEL"), "B RAW at E1 exit")
bins("LSU_SKIP_3", ("RISE", "FALL"), "Skip changes while E1 held")
bins("LSU_4X_ADDR_1", [f"S{s}_H{h}" for s in range(3) for h in range(2)], "Gather size and half")
bins("LSU_4X_ADDR_2", range(32), "Gather address low five bits")
bins("LSU_4X_ADDR_3", ("SAME", "DIFFERENT"), "Directions and logical bank indices")
bins("LSU_4X_SECOND_3", (2, 3), "Only this lane accesses memory")
bins("LSU_4X_SECOND_4", ("SUB", "STORE"), "Second lane serialized with same-bank write")
bins("LSU_UNAVAIL_1", range(3), "Missing neighbor")
bins("LSU_UNAVAIL_2", ("80000", "FFFFF"), "Out-of-range boundary")
bins("LSU_DIR_1", [f"{d}_{edge}" for d in range(8) for edge in ("HEAD", "TAIL")], "Window boundary")
bins("LSU_BANK_1", range(32), "Narrow request selects physical bank")
bins("LSU_BANK_2", (0, 1), "Wide access serialized with narrow half")
bins("LSU_DONE_1", ("TOGETHER", "SEPARATE"), "Three channel completions")
bins("LSU_RETRY_1", ("ONCE", "TWICE", "MORE"), "Retry count before completion")
bins("LSU_FIRST_1", ("STALL", "WAIT", "VOID", "ORDER"), "Single reason suppressing first request")
bins("LSU_4X_SECOND_1", ("TOGETHER", "SEPARATE"), "First two gather lanes complete")
bins("LSU_COMMIT_1", [f"{kind}_STEP{s}" for kind in ("READ", "WRITE") for s in range(2)],
     "First request and next commit")
bins("LSU_VOID_1", ("READ", "WRITE"), "Voided grant later retried")
bins("LSU_ORDER_1", ("AB", "AS", "BS", "ALL"), "Same-bank slots serialized")
bins("LSU_STALL_1", range(4), "Direction stalls")
bins("LSU_WDATA_1", [NAMES[k] for k in STORE_KINDS], "Committed store data")
bins("LSU_WDATA_2", ("APPLY", "ACCESS"), "Held store with distinct younger source")
bins("LSU_SUBWORD_1", [f"B{i}" for i in range(4)] + ["H0", "H1"], "Subword position in word")
bins("LSU_SUBWORD_2", range(1, 7), "Subword stores to one word at step distance")
bins("LSU_RDATA_1", (5, 6, 7), "Held read data through multiple stalls in stage")
bins("LSU_WB_V_1", [f"{c}_{NAMES[k]}" for c, k in VECTOR_LOADS], "Vector writeback")
bins("LSU_WB_V_2", [f"{c}_{NAMES[k]}_H{h}" for c, k in VECTOR_LOADS if k != V256 for h in range(2)],
     "Vector writeback from addressed half")
bins("LSU_RAW_1", (0, 1), "V256 raw output")
bins("LSU_RAW_2", (0, 1), "Uncancelled RAW output")
bins("LSU_RAW_3", [f"{c}_{NAMES[k]}" for c in (0, 1) for k in (RAW, V256)], "Raw beside narrow load")
bins("LSU_RAW6_1", ("E5", "E6"), "Response stage before valid RAW6 output")
bins("LSU_ST_PEND_1", WRITE_STAGE, "Pending from E2 through store completion")
bins("LSU_QUIESCE_1", ("FIRST", "RETRY", "RETURN"), "Quiesce begins during operation")
bins("LSU_IDLE_1", ("READ", "DROP", "UNAVAILABLE"), "Last operation at drain")
bins("LSU_RST_1", [f"{phase}_{peer}" for phase in ("REQ", "GNT", "DATA") for peer in ("BOTH", "CORE")],
     "Reset phase and observed peer response")
for base in ("PIPE_STEP_1", "PIPE_WB_1", "PIPE_ENV_OPND_1"):
    bins(base, ("ONE", "MANY"), "Hold duration before advance")
bins("PIPE_CTL_1", ("HOLD", "DRAIN"), "Ignored arbitrary D controls")
bins("PIPE_OPND_HOLD_1", OPERANDS, "Used operand stage held through multiple stalls")
bins("PIPE_STALL_1", range(4), "Only this direction stalls")
bins("PIPE_IDLE_1", ("READ", "NORMAL", "CV6", "SUB", "4X"), "Isolated transaction reaches idle")
bins("PIPE_ENV_QUIESCE_1", ("FOUR", "MORE"), "Quiesce through reset and release")

for channel, slot in enumerate(SLOTS):
    bins(f"PIPE_ENV_CTL_1_{channel}", [NAMES[k] for k in slot], "Issued slot operation")
    widths = (128, 256) if channel == 1 else (8, 16, 32, 128, 256)
    for width in widths:
        bins(f"LSU_REQ_1_C{channel}_W{width}", range(4), "Request width and direction")
bins("PIPE_ENV_CTL_1_0", ("ST8", "ST16"), "Issued subword store")
bins("PIPE_ENV_CTL_1_S", SCALAR_REGS, "Every word-load destination in this register class")
bins("PIPE_ENV_CTL_1_V", VECTOR_REGS, "Every destination slice in this vector file")
for width in (8, 16, 32, 128, 256):
    bins(f"LSU_ALIGN_1_W{width}", range(width // 8), "Discarded address bits on access")
for kind, bits in SCALAR_BITS.items():
    for offset in range(0, 32, bits // 8):
        bins(f"LSU_WB_S_1_{NAMES[kind]}_B{offset}", (0, 1), "Source sign bit at byte offset")
for size in range(3):
    for lane in range(4):
        bins(f"LSU_WB_4X_1_S{size}_L{lane}", range(0, 16, 2 << size), "Gather lane offset")
for kind in WRITE_STAGE:
    for distance in DISTANCES:
        for gap in ("FULL", "EMPTY") if distance >= 2 else ("FULL",):
            bins(f"LSU_VISIBLE_1_{kind}_D{distance}_{gap}", ("SAME", "PART"), "Overlapping load at distance")
for kind, last in dict(WRITE_STAGE, READ=5, GATHER=5).items():
    bins(f"PIPE_QUIESCE_1_{kind}", range(1, last + 1), "Soft reset begins in this stage")


# Reconstruct packet lifetimes from advances, then associate observed requests
# by stage, direction and tag. No predicted output participates in coverage.

def no_writeback(out):
    return not any(out[name]["we"] for name in ("swr_o", "vwra_o", "vwrb_o"))


def quiet_bus(out):
    return not any(req["req"] or req["commit"] for req in out["dm_req_o"])


def clean(out):
    return (out["idle_o"] and quiet_bus(out) and no_writeback(out) and not out["stall_o"]
            and not out["evt_oor_o"] and not out["evt_unavail_o"] and not out["st_pend_o"])


class Access:
    """One bus operation. The two gather lanes on a channel share a tag."""

    def __init__(self, packet, channel, kind, addr, lane=None):
        self.p = packet
        self.channel = channel
        self.kind = kind
        self.write = channel == 2
        self.lane = lane
        self.addr = addr
        self.width = SCALAR_BITS.get(kind, 128 if kind in (Q, V128, GATHER) else 256)
        self.direction = (addr >> 16) & 3
        self.available = addr < 0x80000 and bool((8 | packet.e1["nbr_i"]) >> self.direction & 1)
        self.port = self.direction * 3 + channel
        self.tag = packet.seq * 4 + channel
        self.apply = 10 if self.write and kind in (S8, S16) else 6 if kind == CV6 else 4
        self.group = {4: "NORMAL", 6: "CV6", 10: "SUB"}[self.apply] if self.write else "READ"
        self.bank = self.direction * 8 + ((addr >> 14) & 3) * 2
        self.banks = {self.bank, self.bank + 1} if self.width == 256 else {self.bank + (addr >> 4 & 1)}
        self.row = (self.direction, (addr & 0xffff) >> 5)
        self.word = (addr >> 2) & 7
        self.offset = (addr & 31) & -(self.width // 8)
        self.requests = []
        self.first = []
        self.retries = []
        self.void = []
        self.denied = []
        self.done = self.returned = None
        self.data = None
        self.lost = False

    def observe(self, start):
        p = self.p
        if not self.available or start is None:
            return
        for stage in (self.apply, self.apply + 1):
            for t in p.at[stage]:
                if t < start:
                    continue
                req = p.out[t]["dm_req_o"][self.port]
                if not req["req"] or req["tag"] != self.tag:
                    continue
                self.requests.append(t)
                (self.first if stage == self.apply else self.retries).append(t)
                if t + 1 >= p.end:
                    continue
                grant = p.inputs[t + 1]["dm_rsp_i"][self.port]
                commit = p.out[t + 1]["dm_req_o"][self.port]
                if not grant["gnt"]:
                    self.denied.append(t)
                elif not commit["commit"]:
                    self.void.append(t + 1)
                else:
                    self.done = t + 1
                    if self.write:
                        self.data = req["wdata"]
                    elif t + 2 < p.end:
                        rsp = p.inputs[t + 2]["dm_rsp_i"][self.port]
                        if rsp["rvalid"] and rsp["rtag"] == self.tag:
                            self.returned, self.data = t + 2, rsp["rdata"]
                    return

    def seen(self):
        if self.done is None:
            return False
        if self.write:
            return True
        if not self.returned or not self.p.at[7]:
            return False
        wb = self.p.out[self.p.at[7][0]]
        if self.kind == RAW:
            return wb[("raw_a_o", "raw_b_o")[self.channel]] == self.data
        if self.kind == GATHER:
            return wb["vwrb_o"]["we"]
        if self.kind in SCALAR_BITS:
            return bool(wb["swr_o"]["we"]) != self.p.sub
        return wb[("vwra_o", "vwrb_o")[self.channel]]["we"]


class Flight:
    """The times a packet or bubble spent at each stage of one reset interval."""

    def __init__(self, inputs, out, t, number, end):
        self.inputs, self.out, self.issue, self.number, self.end = inputs, out, t, number, end
        pipe = inputs[t]["pipe_i"]
        self.real = bool(pipe["iss"])
        self.seq = pipe["seq"]
        self.ctl = inputs[t]["ctl_i"] if self.real else None
        self.a, self.b, self.s = (tuple(c["op"] for c in self.ctl) if self.real else (0, 0, 0))
        self.sub = bool(self.a and self.ctl[0]["st"] and self.b != GATHER)
        self.at = [[] for _ in range(12)]
        self.ops = []
        self.batch = {}
        self.gather = []
        self.e1 = None

    def expand(self):
        if not self.real or not self.at[2]:
            return
        self.e1 = self.inputs[self.at[1][-1]]
        a, b, s = self.e1["addr_i"]
        if self.b == GATHER:
            params = self.ctl[1]["g4"]
            for lane in range(4):
                index = lane + params["hi"] * 4
                v = (self.e1["v4_i"] >> (32 * index)) & 0xfffff
                elem = 2 << params["sz"]
                addr = (v & ~31) | (16 * (lane & 1)) | (((v & 31) // (2 * elem)) * elem)
                op = Access(self, lane & 1, GATHER, addr, lane)
                op.v = v
                self.gather.append(op)
            self.ops.extend(self.gather)
        else:
            if self.a:
                self.ops.append(Access(self, 0, self.a, a))
                if self.sub:
                    self.ops.append(Access(self, 2, self.a, a))
            if self.b and not (self.b == RAW and self.e1["skip_b_i"]):
                self.ops.append(Access(self, 1, self.b, b))
        if self.s:
            self.ops.append(Access(self, 2, self.s, s))
        for op in self.ops:
            start = self.issue
            if op.lane in (2, 3):
                prior = self.gather[op.lane - 2]
                if prior.available:
                    start = prior.done
            op.observe(start)

    def pending(self, stage, t):
        return (self.out[t]["st_pend_o"] >> (stage - 2)) & 1

    def held(self, stage):
        times = self.at[stage]
        return len(times) - 1 if times and self.inputs[times[-1]]["pipe_i"]["step"] else 0


def sample_access(op, packets, hit):
    p = op.p
    ins, out = p.inputs, p.out
    for t in op.first:
        if t + 1 >= p.end:
            continue
        step = ins[t]["pipe_i"]["step"]
        slot = out[t + 1]["dm_req_o"][op.port]
        if slot["commit"] == step and (not step or slot["ctag"] == op.tag):
            kind = "WRITE" if op.write else "READ"
            hit(f"LSU_COMMIT_1_{kind}_STEP{step}")
    if not op.seen():
        return
    hit(f"LSU_REQ_1_C{op.channel}_W{op.width}_{op.direction}")
    if op.kind != GATHER:
        hit(f"LSU_ALIGN_1_W{op.width}_{op.addr % (op.width // 8)}")
        if (op.addr & 0xffff) in (0, 65535):
            edge = "TAIL" if op.addr & 1 else "HEAD"
            hit(f"LSU_DIR_1_{op.addr >> 16}_{edge}")
    if op.width < 256:
        hit(f"LSU_BANK_1_{next(iter(op.banks))}")
    if op.first and op.done == op.first[0] + 1:
        hit("LSU_ENV_GNT_1")
    if op.denied and op.retries:
        hit("LSU_ENV_GNT_2")
    if any(t + 1 in op.denied for t in op.denied):
        hit("LSU_ENV_GNT_3")
    if op.retries:
        n = len(op.retries)
        hit("LSU_RETRY_1_" + ("ONCE" if n == 1 else "TWICE" if n == 2 else "MORE"))
        if any(t + 1 in op.retries and all(out[u]["dm_req_o"][op.port]["commit"] for u in (t + 1, t + 2))
               for t in op.retries):
            hit("LSU_COMMIT_2")
    if op.void and op.retries:
        hit("LSU_VOID_1_" + ("WRITE" if op.write else "READ"))
        if op.void[0] in p.at[op.apply] and max(op.first) < op.void[0]:
            hit("LSU_VOID_2")
    for t in p.at[op.apply]:
        if t in op.first or op.lane in (2, 3):
            continue
        # Isolate the gating condition, with no earlier live bank contender.
        if any(prev.available and not prev.lost and prev.banks & op.banks
               for prev in p.batch[op.apply][:p.batch[op.apply].index(op)]):
            continue
        reasons = [name for name, cause in (("STALL", out[t]["stall_o"]), ("WAIT", ins[t]["long_wait_i"]),
                                            ("VOID", op.void and op.void[0] <= t)) if cause]
        if len(reasons) == 1:
            hit("LSU_FIRST_1_" + reasons[0])

    if op.write:
        sample_store(op, packets, hit)
    else:
        sample_read(op, hit)


def sample_store(op, packets, hit):
    p, t = op.p, op.done
    ins, out = p.inputs, p.out
    hit("LSU_WDATA_1_" + NAMES[op.kind])
    stage = op.apply + 1
    if all(p.pending(s, u) for s in range(2, stage + 1) for u in p.at[s] if u <= t):
        hit("LSU_ST_PEND_1_" + op.group)
    if p.pending(stage, t) and t + 1 < p.end:
        next_stage = stage + ins[t]["pipe_i"]["step"]
        if next_stage == 12 or not p.pending(next_stage, t + 1):
            hit("LSU_ST_PEND_2")
    if ins[t]["pipe_i"]["step"]:
        hit("PIPE_ONCE_2")
    if p.at[stage][-1] >= t + 2 and ins[p.at[stage][-1]]["pipe_i"]["step"]:
        if all(not out[u]["dm_req_o"][op.port]["req"] for u in range(t, p.at[stage][-1])):
            hit("PIPE_ONCE_1")

    source_stage, source = {W: (1, "st_i"), Q: (2, "vq_i"), CV4: (4, "cv4_i"), CV6: (6, "cv6_i"),
                            S8: (7, "sb_i"), S16: (7, "sb_i")}.get(op.kind, (1, "vs_i"))
    value = ins[p.at[source_stage][-1]][source]
    if op.group == "SUB":
        index = (op.addr & 3) if op.kind == S8 else (op.addr >> 1) & 1
        hit("LSU_SUBWORD_1_" + ("B" if op.kind == S8 else "H") + str(index))
        mask = (1 << op.width) - 1
        if (p.number and packets[p.number - 1].sub and (ins[p.at[7][0] - 1][source] ^ value) & mask and
                (op.data >> (8 * op.offset)) & mask == value & mask):
            hit("LSU_SUBWORD_3")
    if stage == 5 and p.sub and any(x.group == "SUB" and x.seen() for x in p.ops):
        if t + 1 < p.end and p.pending(stage + ins[t]["pipe_i"]["step"], t + 1):
            hit("LSU_ST_PEND_2_SECOND")
    for level, times, label in ((op.apply, op.first, "APPLY"), (stage, op.retries, "ACCESS")):
        if source_stage >= level or not p.held(level) or not times:
            continue
        younger = p.number + level - source_stage
        if younger >= len(packets):
            continue
        other = packets[younger]
        same_source = other.sub if op.group == "SUB" else other.s == op.kind
        if (same_source and all(ins[u][source] != value for u in p.at[level])
                and len(times) > 1 and any(not ins[u]["pipe_i"]["step"] for u in times)):
            hit("LSU_WDATA_2_" + label)


def sample_read(op, hit):
    p = op.p
    wb = p.out[p.at[7][0]]
    channel, kind = op.channel, op.kind
    arrival = 5 if op.returned in p.at[5] else 6
    hit(f"LSU_ENV_RD_1_E{arrival}")
    if channel == 0 and p.sub:
        if not wb["swr_o"]["we"]:
            hit("LSU_WB_S_2")
        return
    for stage in (5, 6, 7):
        if p.held(stage) >= 2 and op.returned <= p.at[stage][-1]:
            hit(f"LSU_RDATA_1_{stage}")
    if kind in SCALAR_BITS:
        sign = (op.data >> (8 * op.offset + op.width - 1)) & 1
        hit(f"LSU_WB_S_1_{NAMES[kind]}_B{op.offset}_{sign}")
    if (channel, kind) in VECTOR_LOADS:
        hit(f"LSU_WB_V_1_{channel}_{NAMES[kind]}")
        if kind != V256:
            hit(f"LSU_WB_V_2_{channel}_{NAMES[kind]}_H{op.addr >> 4 & 1}")
    if kind in (RAW, V256) and op.data and wb[("raw_a_o", "raw_b_o")[channel]] == op.data:
        hit(f"LSU_RAW_{1 if kind == V256 else 2}_{channel}")
        if any(other.seen() and not other.write and other.channel != channel and other.width < 256
               and not (p.sub and other.channel == 0) for other in p.ops):
            hit(f"LSU_RAW_3_{channel}_{NAMES[kind]}")
    if kind == RAW and channel == 1 and len(p.at[6]) > 1:
        if all(p.out[u]["raw_b6_o"] == op.data for u in p.at[6][1:]):
            hit(f"LSU_RAW6_1_E{arrival}")
            if p.held(6) >= 2:
                hit("LSU_RAW6_2")


def sample_gather(p, hit):
    lanes = p.gather
    wb = p.out[p.at[7][0]]
    if not wb["vwrb_o"]["we"] or not all(op.seen() for op in lanes if op.available):
        return
    if not (wb["raw_a_o"] or wb["raw_b_o"]):
        hit("LSU_RAW_4")
    if p.a and not wb["swr_o"]["we"] and not wb["vwra_o"]["we"]:
        if p.ctl[0]["st"]:
            if p.at[11] and not p.pending(11, p.at[11][0]):
                hit("LSU_4X_LDA_1_SUB")
        else:
            hit("LSU_4X_LDA_1_LOAD")
    if p.s in (V128, V256) and p.e1["vs_i"] != p.e1["v4_i"] and any(op.write and op.seen() for op in p.ops):
        hit("LSU_4X_ADDR_4")

    params = p.ctl[1]["g4"]
    size = params["sz"]
    live = [op.lane for op in lanes if op.available]
    if len(live) == 4:
        hit(f"LSU_4X_ADDR_1_S{size}_H{params['hi']}")
        directions = {op.direction for op in lanes}
        banks = {(op.addr >> 14) & 3 for op in lanes}
        if len(directions) == len(banks) == 4:
            hit("LSU_4X_ADDR_3_DIFFERENT")
        if len(directions) == len(banks) == 1:
            hit("LSU_4X_ADDR_3_SAME")
    if live in ([2], [3]):
        hit(f"LSU_4X_SECOND_3_{live[0]}")
    result = wb["vwrb_o"]["data"]
    for op in lanes:
        if op.available:
            hit(f"LSU_4X_ADDR_2_{op.v & 31}")
            hit(f"LSU_WB_4X_1_S{size}_L{op.lane}_{op.addr & 15}")
        elif result and not (result >> (64 * op.lane)) & ((1 << 64) - 1):
            hit("LSU_WB_4X_2")
    if lanes[0].available and lanes[1].available:
        hit("LSU_4X_SECOND_1_" + ("TOGETHER" if lanes[0].done == lanes[1].done else "SEPARATE"))
        if lanes[2].retries and lanes[2].retries[0] in lanes[1].retries:
            hit("LSU_4X_SECOND_1_SPLIT")
    for first, second in zip(lanes[:2], lanes[2:]):
        if second.retries and not first.available and lanes[first.lane ^ 1].available:
            hit("LSU_4X_SECOND_2")
        if second.retries and second.retries[0] == first.done:
            hit("LSU_4X_SECOND_1_HANDOFF")


def sample_packet(p, hit):
    if not p.at[7]:
        return
    wb = p.out[p.at[7][0]]
    if not p.real:
        if no_writeback(wb):
            hit("LSU_WB_IDLE_2")
            hit("PIPE_ISS_1")
        return
    if not p.a and not p.b and p.s and no_writeback(wb):
        hit("LSU_WB_IDLE_1")
    if p.held(7) and not no_writeback(wb):
        if all(all(p.out[t][name] == wb[name] for name in ("swr_o", "vwra_o", "vwrb_o") if wb[name]["we"])
               for t in p.at[7]):
            hit("PIPE_WB_1_ONE" if p.held(7) == 1 else "PIPE_WB_1_MANY")
    if p.gather:
        sample_gather(p, hit)
    if p.b == RAW:
        cancelled = p.e1["skip_b_i"]
        b = next((op for op in p.ops if op.channel == 1), None)
        addr = p.e1["addr_i"][1]
        if cancelled and not wb["raw_b_o"] and not wb["vwrb_o"]["we"]:
            hit("LSU_RAW_5")
            if addr >= 0x80000 and not p.out[p.at[2][0]]["evt_unavail_o"]:
                hit("LSU_SKIP_2")
        if cancelled or b.seen():
            hit("LSU_SKIP_1_CANCEL" if cancelled else "LSU_SKIP_1_KEEP")
            if any(p.inputs[t]["skip_b_i"] != cancelled for t in p.at[1][:-1]) and 0x70000 <= addr < 0x80000:
                hit("LSU_SKIP_3_RISE" if cancelled else "LSU_SKIP_3_FALL")
        if b and not b.available and len(p.at[6]) > 1 and not p.out[p.at[6][1]]["raw_b6_o"]:
            hit("LSU_RAW6_3")
    elif p.b and p.e1["skip_b_i"] and wb["vwrb_o"]["we"]:
        hit("LSU_SKIP_4")

    event = p.out[p.at[2][0]]
    flags = ("evt_oor_o", "evt_unavail_o")
    causes = [op for op in p.ops if (op.addr < 0x40000 or not op.available)
              and op.group != "SUB" and op.kind != GATHER]
    if any(event[k] for k in flags):
        if len(causes) >= 2 and all(event[k] for k in flags):
            hit("LSU_EVT_2")
        if any(op.addr < 0x40000 and not op.available for op in causes) and all(event[k] for k in flags):
            hit("LSU_EVT_2_ALIAS")
        if p.held(1) >= 2 and all(not p.out[t][k] for k in flags for t in p.at[1] + [p.at[2][0] + 1]):
            hit("LSU_EVT_1")
    for op in p.ops:
        if op.available or not event["evt_unavail_o"]:
            continue
        if op.addr < 0x80000:
            hit(f"LSU_UNAVAIL_1_{op.direction}")
        elif op.addr in (0x80000, 0xfffff):
            hit(f"LSU_UNAVAIL_2_{op.addr:X}")
        if op.group == "SUB" and not p.s and p.at[11] and all(
                not p.pending(s, t) for s in range(2, 12) for t in p.at[s]):
            hit("LSU_UNAVAIL_3")


def sample_batch(batch, hit):
    """A batch is indexed by the advance number on which it enters application."""
    stores = [op for op in batch if op.write]
    if len(stores) > 1:
        winner = stores[-1]
        for op in stores[:-1]:
            p, s = op.p, op.apply
            op.lost = True
            if not (op.available and p.at[s] and p.at[s + 1] and not op.requests):
                continue
            if not (p.pending(s - 1, p.at[s - 1][-1]) and not p.pending(s, p.at[s][0])):
                continue
            hit("LSU_ST_PEND_3")
            if not winner.available:
                hit("LSU_DROP_4")
            if winner.seen() and winner.apply == 4:
                hit("LSU_DROP_1" if s == 10 else "LSU_DROP_2")
        if len(stores) == 3 and winner.seen() and all(op.available and not op.requests and
                not op.p.pending(op.apply, op.p.at[op.apply][0]) for op in stores[:-1]):
            hit("LSU_DROP_3")

    live = [op for op in batch if op.available and not op.lost]
    if not live or not all(op.seen() for op in live):
        return
    p = live[0].p
    last = max(op.done for op in live)
    last_level = live[0].apply + 1
    end = p.at[last_level][-1]
    if end >= last + 2 and p.inputs[end]["pipe_i"]["step"] and all(
            not any(r["req"] for r in p.out[t]["dm_req_o"]) for t in range(last, end)):
        hit("LSU_DONE_2")
    if len(live) == 3 and len({op.channel for op in live}) == 3:
        times = {op.done for op in live}
        if len(times) in (1, 3):
            hit("LSU_DONE_1_TOGETHER" if len(times) == 1 else "LSU_DONE_1_SEPARATE")
        for op in live:
            if any(t > max(other.done for other in live if other != op) for t in op.retries):
                hit("LSU_RETRY_2")
        if all(op.p == p for op in live):
            a, b, s = live
            if a.banks & b.banks & s.banks and a.done < b.done < s.done:
                hit("LSU_ORDER_1_ALL")
            if (a.width < 256 and b.width == 256 and s.width < 256 and a.banks != s.banks
                    and a.banks | s.banks == b.banks and a.done < b.done < s.done):
                hit("LSU_ORDER_3")

    for j, later in enumerate(live):
        for earlier in live[:j]:
            if not earlier.banks & later.banks or later.requests[0] < earlier.done:
                continue
            if (earlier.first and not later.first and later.lane not in (2, 3)
                    and any(not p.out[t]["stall_o"] and not p.inputs[t]["long_wait_i"] for t in earlier.first)):
                hit("LSU_FIRST_1_ORDER")
            if earlier.void and not later.first:
                hit("LSU_ORDER_4")
            if (earlier.width == 256) != (later.width == 256):
                narrow = later if earlier.width == 256 else earlier
                hit(f"LSU_BANK_2_{narrow.addr >> 4 & 1}")
            if earlier.group == "SUB" and not later.write:
                hit("LSU_ORDER_2")
                if later.lane in (2, 3):
                    hit("LSU_4X_SECOND_4_SUB")
            if earlier.lane in (2, 3) and later.write and earlier.p == later.p:
                hit("LSU_4X_SECOND_4_STORE")
            if earlier.p == later.p and not earlier.p.gather:
                if all(not (other.banks & (earlier.banks | later.banks))
                       for other in live if other not in (earlier, later)):
                    hit("LSU_ORDER_1_" + "ABS"[earlier.channel] + "ABS"[later.channel])


def sample_visibility(packets, hit):
    """Use completed accesses and the bytes actually returned on the pins."""
    by_row = {}
    for p in packets:
        for op in p.ops:
            if op.seen() and op.kind != GATHER:
                by_row.setdefault(op.row, []).append(op)
    for row in by_row.values():
        writes = [op for op in row if op.write]
        for store in writes:
            if store.group == "SUB":
                read = store.p.ops[0]
                updated = ((1 << store.width) - 1) << (8 * store.offset)
                unchanged = (WORD << (32 * store.word)) & ~updated
                if read.seen() and not (store.data ^ read.data) & unchanged and any(
                        read.done < w.done < store.done and store.word == w.word and w.width == 32
                        and (w.data ^ store.data) & unchanged for w in writes):
                    hit("LSU_SUBWORD_2_OVERWRITE")
            for later in row:
                d = later.p.number - store.p.number
                if later.write:
                    if (store.group == later.group == "SUB" and store.word == later.word
                            and 1 <= d <= 6 and store.done < later.done):
                        hit(f"LSU_SUBWORD_2_{d}")
                    continue
                if later.channel == 0 and later.p.sub:
                    continue
                threshold = max(1, store.apply - 4)
                if d not in DISTANCES:
                    continue
                lo = max(store.offset, later.offset)
                hi = min(store.offset + store.width // 8, later.offset + later.width // 8)
                if lo >= hi:
                    continue
                before, after = sorted((store.done, later.done))
                if any(before < w.done < after and w.offset < hi and w.offset + w.width // 8 > lo for w in writes):
                    continue
                mask = ((1 << (8 * (hi - lo))) - 1) << (8 * lo)
                equal = (store.data ^ later.data) & mask == 0
                if (d >= threshold) != (store.done < later.done) or (d >= threshold) != equal:
                    continue
                if equal:
                    if store.denied or later.denied:
                        hit("LSU_VISIBLE_3")
                    if any(w.word == store.word and w.done < store.done and (store.data ^ w.data) & mask
                           for w in writes if w.width == store.width == later.width == 32):
                        hit("LSU_VISIBLE_2")
                gaps = packets[store.p.number + 1:later.p.number]
                gap = "EMPTY" if any(not pkt.real for pkt in gaps) else "FULL"
                same = store.addr == later.addr
                if not same and store.width == later.width:
                    continue
                mode = "SAME" if same else "PART"
                hit(f"LSU_VISIBLE_1_{store.group}_D{d}_{gap}_{mode}")


def sample_hold(p, packets, hit):
    """Look for live read sources that stay fixed through the release edge."""
    sources = []
    if p.s == W:
        sources.append((1, "st_i"))
    if p.s in (V128, V256):
        sources.append((1, "vs_i"))
    if p.b == GATHER:
        sources.append((1, "v4_i"))
    if p.sub:
        sources.append((7, "sb_i"))
    if p.s in (Q, CV4, CV6):
        sources.append({Q: (2, "vq_i"), CV4: (4, "cv4_i"), CV6: (6, "cv6_i")}[p.s])
    for stage, name in sources:
        if not p.held(stage):
            continue
        times = p.at[stage]
        value = p.inputs[times[0]][name]
        if all(p.inputs[t][name] == value for t in times):
            if len(times) >= 3:
                hit(f"PIPE_OPND_HOLD_1_{stage}")
            if times[-1] + 1 < p.end and p.inputs[times[-1] + 1][name] != value:
                hit("PIPE_ENV_OPND_1_ONE" if len(times) == 2 else "PIPE_ENV_OPND_1_MANY")
    if p.number >= 10 and p.held(1) and all(q.real for q in packets[p.number - 10:p.number + 1]):
        hit("PIPE_STEP_1_ONE" if p.held(1) == 1 else "PIPE_STEP_1_MANY")


def sample_stream(packets, ins, out, begin, end, hit):
    prev_tag, bubbles = None, 0
    scalar, vector = set(), set()
    for p in packets:
        i = p.number
        if not p.real:
            bubbles += 1
            if bubbles >= 11 and p.issue + 1 < end and clean(out[p.issue + 1]):
                hit("PIPE_EMPTY_1")
                if any(q.ops for q in packets[:i]):
                    hit("PIPE_IDLE_2")
            continue
        bubbles = 0
        if p.at[7]:
            wb = out[p.at[7][0]]
            if p.a == W and wb["swr_o"]["we"]:
                dst = wb["swr_o"]["dst"]
                scalar.add((dst["cls"], dst["idx"]))
            for name in ("vwra_o", "vwrb_o"):
                if wb[name]["we"]:
                    sel = wb[name]["sel"]
                    vector.add((sel["file"], sel["idx"], sel["mask"]))
        if p.at[2]:
            for c, ctl in enumerate(p.ctl):
                hit(f"PIPE_ENV_CTL_1_{c}_{NAMES[ctl['op']]}")
            if p.sub:
                hit(f"PIPE_ENV_CTL_1_0_ST{SCALAR_BITS[p.a]}")
        sample_hold(p, packets, hit)
        if i >= 2 and all(q.real and q.issue == p.issue - i + q.number for q in packets[i - 2:i + 1]):
            hit("PIPE_STEP_2")
        if i >= 4 and [q.real for q in packets[i - 4:i + 1]] == [True, False, True, False, True] and p.at[7]:
            hit("PIPE_STEP_3")
        if p.ops and p.issue > begin and ins[p.issue - 1]["ctl_i"] == p.ctl and out[p.issue - 1]["stall_o"]:
            hit("PIPE_ISS_2")
        if p.ops and p.issue >= begin + 8 and all(
                ins[t]["ctl_i"] == p.ctl and not ins[t]["pipe_i"]["iss"] and clean(out[t])
                for t in range(p.issue - 8, p.issue)):
            hit("PIPE_NO_SPEC_1")
        if any(op.seen() for op in p.ops):
            if p.seq == 0 and not any(q.real for q in packets[:i]):
                hit("PIPE_SEQ_3")
            if prev_tag and p.seq == (prev_tag.seq + 1) % 16:
                if prev_tag.seq == 15:
                    hit("PIPE_SEQ_1")
                if i > prev_tag.number + 1 and not any(q.real for q in packets[prev_tag.number + 1:i]):
                    hit("PIPE_SEQ_2")
            prev_tag = p
        loads = {op.kind for op in p.ops if not op.write and op.seen() and not (p.sub and op.channel == 0)}
        if i >= 2 and not packets[i - 1].real and any(
                op.kind in loads and not op.write and op.seen() for op in packets[i - 2].ops):
            hit("PIPE_EMPTY_2")
        if i and loads and any(p.held(s) for s in (5, 6)) and any(
                not op.write and op.seen() and not (packets[i - 1].sub and op.channel == 0)
                for op in packets[i - 1].ops):
            hit("LSU_RDATA_2")
    for cls, indices in SCALAR_REGS.items():
        if all((cls, index) in scalar for index in indices):
            hit(f"PIPE_ENV_CTL_1_S_{cls}")
    for file, (indices, masks) in VECTOR_REGS.items():
        if all((file, index, mask) in vector for index in indices for mask in masks):
            hit(f"PIPE_ENV_CTL_1_V_{file}")


def sample_bus(ins, out, begin, end, hit):
    stalled = 0
    grants = 0
    completed = None
    for t in range(begin, end):
        values, outputs = ins[t], out[t]
        pipe = values["pipe_i"]
        stall = outputs["stall_o"]
        reqs = outputs["dm_req_o"]
        if not any(r["req"] for r in reqs):
            hit("LSU_REQ_VALID_1_NONE")
        for port, req in enumerate(reqs):
            if req["req"]:
                hit("LSU_REQ_VALID_1_" + ("WRITE" if req["we"] else "READ"))
            if t == begin or not out[t - 1]["dm_req_o"][port]["req"]:
                continue
            gnt = values["dm_rsp_i"][port]["gnt"]
            hit(f"LSU_ENV_GNT_4_G{gnt}_STEP{pipe['step']}")
            hit(f"LSU_ENV_GNT_4_G{gnt}_STALL{int(bool(stall))}")
            rsp = values["dm_rsp_i"][port]
            if (req["req"] and gnt and req["commit"] and rsp["rvalid"]
                    and len({req["tag"], req["ctag"], rsp["rtag"]}) == 3):
                hit("LSU_COMMIT_1_OVERLAP")
            if gnt and req["commit"] and not pipe["step"] and completed is None:
                completed = t
        if stall:
            stalled += 1
            for direction in range(4):
                if stall >> direction & 1:
                    hit(f"LSU_STALL_1_{direction}")
                if stall == 1 << direction:
                    hit(f"PIPE_STALL_1_{direction}")
            if stall.bit_count() > 1:
                hit("LSU_STALL_2")
            if t + 1 < end and ins[t + 1]["long_wait_i"]:
                # CTRL_LONG_WAIT reports other stall sources one cycle later.
                hit("LSU_STALL_3")
        else:
            if stalled and pipe["step"]:
                hit("PIPE_STALL_2")
            if stalled >= 2 and not any(ins[u]["pipe_i"]["step"] for u in range(t - stalled, t)):
                hit("PIPE_ENV_STEP_2")
            stalled = 0
        if pipe["step"]:
            grants, completed = 0, None
        elif any(r["gnt"] for r in values["dm_rsp_i"]):
            grants += 1
            if grants >= 2 and completed is not None and t > completed:
                hit("PIPE_ONCE_3")
            if grants >= 2 and not stall and not values["quiesce_i"] and any(
                    r["gnt"] and not reqs[j]["commit"] for j, r in enumerate(values["dm_rsp_i"])):
                hit("LSU_FIRST_2")
        if (begin < t < end - 1 and not stall and not pipe["step"] and not values["quiesce_i"]
                and ins[t - 1]["pipe_i"]["step"] and ins[t + 1]["pipe_i"]["step"]):
            hit("PIPE_ENV_STEP_1")
        if not pipe["iss"] and t + 1 < end and any(c["op"] > GATHER for c in values["ctl_i"]):
            if not pipe["step"] or (t + 11 < end and clean(out[t + 11]) and all(
                    ins[u]["pipe_i"]["step"] and not ins[u]["pipe_i"]["iss"] for u in range(t, t + 11))):
                hit("PIPE_CTL_1_DRAIN" if pipe["step"] else "PIPE_CTL_1_HOLD")


def sample_drain(packets, ins, out, end, hit):
    active = [p for p in packets if p.ops]
    if not active or not clean(out[end - 1]) or any(ins[t]["quiesce_i"] for t in range(active[-1].issue, end)):
        return
    if len(packets) - active[-1].number < 12:
        return
    last = active[-1]
    if all(not op.available for op in last.ops) and last.at[2] and out[last.at[2][0]]["idle_o"]:
        hit("LSU_IDLE_1_UNAVAILABLE")
    if all(not op.write and op.seen() for op in last.ops) and any(
            not out[op.returned]["idle_o"] and out[op.returned + 1]["idle_o"] for op in last.ops):
        hit("LSU_IDLE_1_READ")
    for p in active:
        for op in p.ops:
            if op.lost and op.available and p.at[op.apply] and not op.requests:
                first = p.at[op.apply][0]
                if not out[first - 1]["idle_o"] and out[first]["idle_o"]:
                    hit("LSU_IDLE_1_DROP")
    if len(active) == 1 and all(op.seen() for op in last.ops):
        kinds = {op.group for op in last.ops}
        kind = "4X" if last.gather else "SUB" if last.sub else next(iter(kinds)) if len(kinds) == 1 else None
        if kind and not out[last.at[1][0]]["idle_o"]:
            hit("PIPE_IDLE_1_" + kind)


def sample_reset(packets, ins, out, begin, end, hit):
    if end + 1 >= len(ins) or not clean(out[end + 1]):
        return
    if len(packets) >= 11 and all(p.real for p in packets[-11:]):
        hit("PIPE_RST_1")
    if out[end]["stall_o"] or out[end - 1]["stall_o"]:
        hit("PIPE_RST_2")
    for port, req in enumerate(out[end]["dm_req_o"]):
        rsp = ins[end]["dm_rsp_i"][port]
        following = ins[end + 1]["dm_rsp_i"][port]
        if (rsp["gnt"] and req["commit"] and not out[end - 1]["dm_req_o"][port]["we"]):
            peer = "CORE" if following["rvalid"] else "BOTH"
            hit("LSU_RST_1_GNT_" + peer)
            if req["req"] and following["gnt"] == following["rvalid"]:
                hit("LSU_RST_1_REQ_" + peer)
            if rsp["rvalid"]:
                hit("LSU_RST_1_DATA_" + peer)

    start = next((t for t in range(begin, end) if ins[t]["quiesce_i"]), None)
    if start is None or start + 1 >= end or not out[end - 1]["idle_o"]:
        return
    release = end
    while release < len(ins) and not ins[release]["rst_n"]:
        release += 1
    if release >= len(ins) or release - end < 4 or ins[release]["quiesce_i"]:
        return
    if any(not ins[t]["quiesce_i"] for t in range(start, release)):
        return
    hit("PIPE_ENV_QUIESCE_1_FOUR" if release - end == 4 else "PIPE_ENV_QUIESCE_1_MORE")
    if any(any(r["req"] for r in out[t]["dm_req_o"]) for t in range(start + 1, end)):
        return
    if any(r["req"] for r in out[start]["dm_req_o"]) and not out[start + 1]["idle_o"]:
        hit("LSU_IDLE_2")
    for p in packets:
        for stage in range(1, 12):
            if start not in p.at[stage]:
                continue
            if p.sub:
                kind = "SUB"
            elif p.b == GATHER:
                kind = "GATHER"
            elif p.s:
                kind = "CV6" if p.s == CV6 else "NORMAL"
            elif p.a or p.b:
                kind = "READ"
            else:
                continue
            if stage <= WRITE_STAGE.get(kind, 5) and not out[start]["idle_o"] and (
                    stage == 1 or any(op.available and not op.lost and (op.done is None or op.done >= start)
                                      for op in p.ops)):
                hit(f"PIPE_QUIESCE_1_{kind}_{stage}")
        for op in p.ops:
            if start in op.first:
                hit("LSU_QUIESCE_1_FIRST")
            if start in op.retries:
                hit("LSU_QUIESCE_1_RETRY")
            if op.returned == start:
                hit("LSU_QUIESCE_1_RETURN")
            if not op.write and op.done == start and op.returned == start + 1:
                hit("LSU_QUIESCE_1_GRANT")
    for t in range(release, len(ins)):
        if not ins[t]["rst_n"]:
            break
        if any(r["gnt"] and out[t]["dm_req_o"][port]["commit"] for port, r in enumerate(ins[t]["dm_rsp_i"])):
            hit("PIPE_QUIESCE_3")
            break


def sample_reuse(op, hit):
    """Follow a wide read across reset, through the next use of its port and tag."""
    p, port = op.p, op.port
    t = p.issue
    if t < 2 or p.inputs[t - 1]["rst_n"] or not p.inputs[t - 2]["rst_n"]:
        return
    if op.kind != V256 or op.write or not op.seen() or not clean(p.out[t]):
        return
    old = p.out[t - 2]["dm_req_o"][port]
    grant = p.inputs[t - 1]["dm_rsp_i"][port]
    commit = p.out[t - 1]["dm_req_o"][port]
    if not (old["req"] and old["wide"] and not old["we"] and grant["gnt"] and commit["commit"]
            and old["tag"] == grant["gtag"] == commit["ctag"] == op.tag):
        return
    new = p.out[op.requests[-1]]["dm_req_o"][port]
    if not new["wide"] or new["we"] or new["addr"] == old["addr"]:
        return
    # Both halves are valid. The new response must reach both E7 outputs.
    wb = p.out[p.at[7][0]]
    vector = wb[("vwra_o", "vwrb_o")[op.channel]]
    raw = wb[("raw_a_o", "raw_b_o")[op.channel]]
    if vector["data"] != op.data or raw != op.data:
        return
    late = p.inputs[t]["dm_rsp_i"][port]
    if not late["rvalid"]:
        hit("LSU_RST_1_REUSE_NO_REPLY")
    elif late["rtag"] == op.tag and late["rdata"] != op.data:
        if op.denied and op.retries:
            hit("LSU_RST_1_REUSE_RETRY")
        elif op.first and op.done == op.first[0] + 1:
            hit("LSU_RST_1_REUSE")


def sample(cycles, hit):
    """Process each reset interval independently, including the edge that ends it."""
    ins = [c["in"] for c in cycles]
    out = [c["out"] for c in cycles]
    if len(out) > 1 and all(sum(r["req"] for r in o["dm_req_o"][c::3]) <= 1
                            for o in out[1:] for c in range(3)):
        hit("LSU_ONE_REQ_1")
    begin = 0
    while begin < len(ins):
        if not ins[begin]["rst_n"]:
            begin += 1
            continue
        end = begin + 1
        while end < len(ins) and ins[end]["rst_n"]:
            end += 1
        packets = []
        for t in range(begin, end):
            for stage, p in enumerate(reversed(packets[-11:]), 1):
                p.at[stage].append(t)
            if ins[t]["pipe_i"]["step"]:
                packets.append(Flight(ins, out, t, len(packets), end))
        batches = {}
        for p in packets:
            p.expand()
            for op in p.ops:
                batches.setdefault(p.number + op.apply, []).append(op)
        for batch in batches.values():
            sample_batch(batch, hit)
        for p in packets:
            p.batch = {s: batches.get(p.number + s, []) for s in (4, 6, 10)}
            sample_packet(p, hit)
            if p.ops and p.at[7]:
                hit(f"LSU_ENV_NBR_1_{p.e1['nbr_i']}")
            for op in p.ops:
                sample_access(op, packets, hit)
                if p.issue == begin:
                    sample_reuse(op, hit)
        sample_visibility(packets, hit)
        sample_stream(packets, ins, out, begin, end, hit)
        sample_bus(ins, out, begin, end, hit)
        sample_drain(packets, ins, out, end, hit)
        sample_reset(packets, ins, out, begin, end, hit)
        begin = end


# Directed traces target combinations which depend on exact alignment, packet
# distance, external data or reset timing. They use the same responding memory.

def boundaries(d):
    rng = d.rng
    for mask in range(8):
        d.nbr = mask
        yield from d.advance(packet(rng, W, addr=(LOCAL, 0, 0)))
        yield from d.drain()
        yield from d.beat(reset=True)
    d.nbr = 7
    for window in range(8):
        for edge in (0, 0xffff):
            yield from d.advance(packet(rng, U8, addr=((window << 16) + edge, 0, 0)))
    for addr in (0x80000, 0xfffff):
        yield from d.advance(packet(rng, W, addr=(addr, 0, 0)))
    for direction in range(4):
        for kind in (S8, S16):
            for pos in range(0, 4, SCALAR_BITS[kind] // 8):
                addr = 0x40000 + (direction << 16) + pos
                yield from d.advance(packet(rng, kind, sub=True, addr=(addr, 0, 0)))
    yield from d.drain()

    # Initialize through the bus so every byte, halfword and word is read
    # with both sign bits, including the upper half of a narrow response.
    for sign in (0, 1):
        base = LOCAL + 0x180 + 32 * sign
        data = sum((i + 1 + 128 * sign) << (8 * i) for i in range(32))
        yield from d.advance(packet(rng, s=V256, addr=(0, 0, base), vs_i=data))
        for kind, width in SCALAR_BITS.items():
            for offset in range(0, 32, width // 8):
                yield from d.advance(packet(rng, kind, addr=(base + offset, 0, 0)))


def destinations(d):
    # Sweep all selectable word-load destinations and vector slices. A
    # different file and index on the other port exposes cross-wiring.
    for cls, indices in SCALAR_REGS.items():
        for index in indices:
            pkt = packet(d.rng, W)
            pkt.ctl[0]["sdst"] = dict(cls=cls, idx=index)
            yield from d.advance(pkt)
    for file, (indices, masks) in VECTOR_REGS.items():
        for index in indices:
            for mask in masks:
                pkt = packet(d.rng, Q if file == 1 else V256, V128, addr=(LOCAL, 0x50010, 0))
                pkt.ctl[0]["vdst"] = dict(file=file, idx=index, mask=mask)
                pkt.ctl[1]["vdst"] = dict(file=0, idx=11 - index, mask=2 if mask == 1 else 1)
                yield from d.advance(pkt)


def gather_conflicts(d):
    rng = d.rng
    distinct = [0x40000, 0x54000, 0x68000, 0x7c000]
    for size in range(3):
        for high in (0, 1):
            for low in range(0, 32, 4):
                lanes = [a + ((low + i) & 31) for i, a in enumerate(distinct)]
                yield from d.advance(packet(rng, b=GATHER, lanes=lanes, size=size, high=high))
    yield from d.advance(packet(rng, S8, sub=True))
    for _ in range(5):
        yield from d.advance()
    yield from d.advance(packet(rng, b=GATHER, lanes=[0x40000, 0x50000, LOCAL, 0x60000]))
    yield from d.advance(packet(rng, b=GATHER, s=V256, lanes=[0x40000, 0x50000, LOCAL, LOCAL]))
    for lane in (2, 3):
        lanes = [0x80000] * 4
        lanes[lane] = LOCAL
        yield from d.advance(packet(rng, b=GATHER, lanes=lanes))


def visibility(d):
    rng = d.rng
    base = LOCAL + 0x2000
    for group, stage in WRITE_STAGE.items():
        for distance in DISTANCES:
            for empty in (False, True) if distance >= 2 else (False,):
                for partial in (False, True):
                    base += 32
                    # Each pair owns a fresh row. Use different old and new
                    # bytes so reading on the wrong side is distinguishable.
                    yield from d.advance(packet(rng, s=V256, addr=(0, 0, base), vs_i=0))
                    a, b, s = NONE, NONE, NONE
                    address = base + int(partial and group == "SUB")
                    load = base + int(partial and group != "SUB")
                    load_kind = U8 if partial else (V256 if group == "CV6" else W)
                    if group == "SUB":
                        a = S8
                        load_kind = W if partial else U8
                        if not distance:
                            b = V128
                    else:
                        s = W if group == "NORMAL" else CV6
                        if not distance:
                            a = load_kind
                    source = address if group == "SUB" else load
                    store = packet(rng, a, b, s, sub=group == "SUB", addr=(source, load, address),
                                   st_i=0x87654321, sb_i=0xc3, cv6_i=int("ad" * 32, 16))
                    yield from d.advance(store, grant=.55)
                    for _ in range(distance - 1):
                        yield from d.advance(None if empty else packet(rng), grant=.55)
                    if distance:
                        yield from d.advance(packet(rng, load_kind, addr=(load, 0, 0)), grant=.55)
                    # Keep the next initialization out of this write batch.
                    for _ in range(stage - 5):
                        yield from d.advance(grant=.55)
    for value in (0x12345678, 0x9abcdef0):
        yield from d.advance(packet(rng, s=W, st_i=value))
    yield from d.advance(packet(rng, W))
    for distance in range(1, 7):
        base += 32
        yield from d.advance(packet(rng, S8, sub=True, addr=(base, 0, 0), sb_i=0x99))
        for _ in range(distance - 1):
            yield from d.advance()
        yield from d.advance(packet(rng, S16, sub=True, addr=(base + 2, 0, 0), sb_i=0x7654))
        for _ in range(5):
            yield from d.advance()
        yield from d.advance(packet(rng, W, addr=(base, 0, 0)))


def drains(d):
    rng = d.rng
    for pkt in (packet(rng, W), packet(rng, s=W), packet(rng, s=CV6), packet(rng, S8, sub=True),
                packet(rng, b=GATHER, lanes=[LOCAL] * 4), packet(rng, W, addr=(0x80000, 0, 0))):
        yield from d.advance(pkt)
        yield from d.drain()
        yield from d.beat(reset=True)
    # The unavailable winner is already finished, leaving the dropped CV6
    # as the very last reason for idle_o to stay low.
    yield from d.advance(packet(rng, s=CV6))
    yield from d.advance()
    yield from d.advance(packet(rng, s=W, addr=(0, 0, 0x80000)))
    yield from d.drain()
    yield from d.beat(reset=True)
    yield from d.advance(packet(rng, S8, sub=True))
    for _ in range(3):
        yield from d.advance()
    yield from d.advance(packet(rng, s=CV6))
    yield from d.advance()
    yield from d.advance(packet(rng, s=W))


def held_decode(d):
    rng = d.rng
    pkt = packet(rng, W)
    for _ in range(9):
        yield from d.beat(hold=True, present=pkt)
    yield from d.advance(pkt)
    for _ in range(3):
        yield from d.advance()
    yield from d.advance(grant=0)
    other = packet(rng, s=Q)
    yield from d.beat(other, present=other)
    yield from d.advance(other)
    # Two grants in successive bubble cycles, then a real retry of each.
    yield from d.drain()
    yield from d.advance(packet(rng, W, V128, W, addr=(LOCAL, 0x50000, 0x60000)))
    for _ in range(3):
        yield from d.advance()
    yield from d.beat(hold=True, grant=(1, 0, 0))
    yield from d.beat(hold=True, grant=(0, 1, 0))
    yield from d.beat(hold=True, grant=(0, 0, 1))
    yield from d.advance()
    yield from d.drain()

    # Different real E1 operands during repeated E4 and E5 requests.
    for i in range(4):
        yield from d.advance(packet(rng, s=W, st_i=i + 1))
    for _ in range(2):
        yield from d.beat(hold=True, grant=0)
    yield from d.advance(packet(rng, s=W, st_i=5), grant=0)
    for _ in range(2):
        yield from d.beat(hold=True, grant=0)
    yield from d.drain()
    yield from d.advance(packet(rng, S8, sub=True))
    yield from d.advance(packet(rng, s=W))
    yield from d.drain()


def hard_resets(d):
    for peer in (True, False):
        for _ in range(6):
            yield from d.advance(packet(d.rng, W, addr=(0x50200, 0, 0)))
        # At the edge a new request, an earlier grant and the preceding read
        # response all use the same port. Run again immediately with seq 0.
        yield from d.beat(reset=True, peer=peer, wait=0)
        yield from d.advance(packet(d.rng, W, addr=(0x50220, 0, 0)))
        yield from d.drain()
        yield from d.beat(reset=True)
    # Both reads commit on reset. On release reuse seq 0 and the same two
    # ports for different rows, with and without the old replies.
    for peer in (False, True):
        yield from d.advance(packet(d.rng, V256, V256, addr=(0x52100, 0x62100, 0)))
        for _ in range(4):
            yield from d.advance()
        yield from d.beat(reset=True, peer=peer)
        yield from d.advance(packet(d.rng, V256, V256, addr=(0x52200, 0x62200, 0)))
        for _ in range(3):
            yield from d.advance()
        # Grant A immediately. Deny B once so the responses arrive separately.
        yield from d.advance(grant=(1, 0, 1))
        yield from d.drain()
        yield from d.beat(reset=True)


def soft_resets(d):
    rng = d.rng
    for pkt, last in ((packet(rng, W), 5), (packet(rng, b=GATHER, lanes=[LOCAL] * 4), 5),
                      (packet(rng, s=W), 5), (packet(rng, s=CV6), 7), (packet(rng, S16, sub=True), 11)):
        for stage in range(1, last + 1):
            yield from d.advance(pkt)
            for s in range(1, stage):
                yield from d.advance(grant=0 if s == last - 1 else 1)
            yield from d.beat(quiet=1)
            yield from d.beat(quiet=1)
            while not d.ports.now()["idle_o"]:
                yield from d.beat(quiet=1)
            yield from d.beat(quiet=1)
            for _ in range(4 if stage % 2 else 6):
                yield from d.beat(reset=True, quiet=1)
    for stage in (5, 6):
        yield from d.advance(packet(rng, W))
        for _ in range(stage - 1):
            yield from d.advance()
        for _ in range(3):
            yield from d.beat(quiet=1)
        for _ in range(4):
            yield from d.beat(reset=True, quiet=1)
    yield from d.advance(packet(rng, W))


def directed(ports):
    def run(scenario, seed):
        driver = Driver(ports, random.Random(seed))
        yield from driver.beat(reset=True)
        yield from scenario(driver)
        yield from driver.drain()
        yield from driver.beat(reset=True)

    scenarios = (boundaries, gather_conflicts, visibility, drains, held_decode, hard_resets,
                 soft_resets, destinations)
    return [(scenario.__name__, run(scenario, seed)) for seed, scenario in enumerate(scenarios, 1)]
