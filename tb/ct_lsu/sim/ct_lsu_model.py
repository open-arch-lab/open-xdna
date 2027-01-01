"""Cycle model of ct_lsu. Operations keep their identity across stalls and retries."""

from dataclasses import dataclass
from typing import NamedTuple

NONE, W, S8, U8, S16, U16, Q, V128, V256, CV4, CV6, RAW, GATHER = range(13)
SCALAR_BITS = {W: 32, S8: 8, U8: 8, S16: 16, U16: 16}
ALIGN = {W: 2, S8: 0, U8: 0, S16: 1, U16: 1, Q: 4, V128: 4, GATHER: 0}
WORD = (1 << 32) - 1
HALF = (1 << 128) - 1


class Plan(NamedTuple):
    finished: set
    void: set
    dropped: set
    stalled: set
    requests: dict


@dataclass(eq=False)
class Operation:
    ctl: dict
    seq: int
    channel: int
    address: int
    neighbors: int
    apply: int = 4
    lane: int = 0
    predecessor: object = None       # earlier gather lane on the same channel
    source: object = None            # read part of a subword store
    value: int = 0
    dropped: bool = False
    void: bool = False

    def __post_init__(self):
        # LSU_ALIGN, LSU_DIR, LSU_UNAVAIL
        self.op = self.ctl["op"]
        shift = ALIGN.get(self.op, 5)
        self.wide = shift == 5
        self.low = self.address < 0x40000
        alias = self.address | 0x40000 if self.low else self.address
        self.address = alias >> shift << shift
        self.direction = (alias >> 16) - 4
        self.unavailable = not ((8 | self.neighbors) >> self.direction & 1)
        self.done = self.unavailable
        self.write = self.channel == 2
        self.port = 3 * self.direction + self.channel
        self.tag = (self.seq << 2) | self.channel
        self.word = (alias >> 2) & 7
        # LSU_BANK. Each bit represents one physical bank.
        pair = 8 * self.direction + 2 * ((alias >> 14) & 3)
        self.banks = (3 if self.wide else 1 << (self.word >> 2)) << pair

    def merge(self, operand):
        # LSU_SUBWORD. Use the E5 snapshot even if the word has changed since.
        old = (self.source.value >> (32 * self.word)) & WORD
        shift = 8 * (self.address & 3)
        mask = (1 << SCALAR_BITS[self.op]) - 1
        return (old & ~(mask << shift)) | ((operand & mask) << shift)

    def request(self, inputs, access):
        # LSU_REQ, LSU_REQ_VALID, LSU_WDATA
        fields = dict(req=1, we=int(self.write), wide=int(self.wide),
                      addr=(self.address >> 4) & 0xfff, tag=self.tag)
        if self.write:
            value = self.value
            if not access and self.op in (CV4, CV6):
                value = inputs["cv4_i" if self.op == CV4 else "cv6_i"]
            words = 8 if self.wide else 4 if self.op in (Q, V128) else 1
            start = self.word & -words
            fields["wmask"] = ((1 << words) - 1) << start
            mask = ((1 << (32 * words)) - 1) << (32 * start)
            # Conversion data in the application stage is undefined on reset.
            if not inputs["rst_n"] and not access and self.op in (CV4, CV6):
                mask = 0
            fields["wdata"] = ((value << (32 * start)) & mask, mask)
        return fields


def decode(controls, seq, inputs):
    """Expand the packet leaving E1, in lane order within each stage."""
    ops = []
    neighbors = inputs["nbr_i"]
    gather = controls[1]["op"] == GATHER
    if gather:
        # LSU_4X_ADDR, LSU_4X_SECOND
        params = controls[1]["g4"]
        element = 2 << params["sz"]
        for lane in range(4):
            index = lane + 4 * params["hi"]
            v = (inputs["v4_i"] >> (32 * index)) & 0xfffff
            offset = ((v & 31) & -(2 * element)) >> 1
            addr = (v & ~31) | offset | (16 * (lane & 1))
            ops.append(Operation(controls[1], seq, lane & 1, addr, neighbors, lane=lane,
                                 predecessor=ops[lane - 2] if lane >= 2 else None))
    for channel, ctl in enumerate(controls):
        op = ctl["op"]
        if op == NONE or (gather and channel < 2):    # LSU_4X_LDA
            continue
        if channel == 1 and op == RAW and inputs["skip_b_i"]:    # LSU_SKIP
            continue
        addr = inputs["addr_i"][channel]
        if channel == 2:
            value = inputs["st_i" if op == W else "vs_i"]
            ops.append(Operation(ctl, seq, channel, addr, neighbors,
                                 apply=6 if op == CV6 else 4, value=value))
        else:
            read = Operation(ctl, seq, channel, addr, neighbors)
            ops.append(read)
            if ctl["st"]:
                ops.append(Operation(ctl, seq, 2, addr, neighbors, apply=10, source=read))
    return ops


def writeback(ops):
    # LSU_WB_IDLE. Fields qualified by we are masked by the port layout.
    scalar = dict(we=0)
    vectors = [dict(we=0), dict(we=0)]
    raw = [0, 0]
    for op in ops:
        if op.write or op.ctl["st"]:
            continue
        value = op.value
        half = (value >> (128 * (op.word >> 2))) & HALF
        if op.op in SCALAR_BITS:    # LSU_WB_S
            bits = SCALAR_BITS[op.op]
            part = (value >> (8 * (op.address & 31))) & ((1 << bits) - 1)
            if op.op in (S8, S16) and part >> (bits - 1):
                part |= (WORD << bits) & WORD
            scalar = dict(we=1, stg=7, dst=op.ctl["sdst"], data=part)
        if op.op in (Q, V128, V256, GATHER):    # LSU_WB_V, LSU_WB_4X
            channel = op.channel
            data = value if op.op == V256 else half
            if op.op == GATHER:
                channel = 1
                chunk = (half >> (8 * (op.address & 15))) & ((1 << 64) - 1)
                data = vectors[1].get("data", 0) | (chunk << (64 * op.lane))
            vectors[channel] = dict(we=1, byp=0, stg=7, sel=op.ctl["vdst"], data=data)
        if op.op in (V256, RAW):    # LSU_RAW
            raw[op.channel] = value
    return dict(swr_o=scalar, vwra_o=vectors[0], vwrb_o=vectors[1],
                raw_a_o=raw[0], raw_b_o=raw[1])


class Model:
    def __init__(self, ports):
        self.defined = False
        self.reset()

    def reset(self):
        # LSU_RST, PIPE_RST. E1 holds undecoded controls, E2 to E11 hold operations.
        self.e1 = None
        self.stages = [[] for _ in range(12)]
        self.previous = {}          # port -> (operation, commit)
        self.reads = {}             # port -> operation expecting data now
        self.oor = self.unavailable = 0
        self.held = self.quiet = False

    def batch(self, access):
        return [op for stage in (10, 6, 4) for op in self.stages[stage + access]
                if op.apply == stage]

    def plan(self, inputs):
        """Resolve current grants before selecting retries and first requests."""
        finished, void = set(), set()
        for port, (op, commit) in self.previous.items():
            if inputs["dm_rsp_i"][port]["gnt"]:
                (finished if commit else void).add(op)    # LSU_DONE, LSU_VOID

        dropped, stalled, requests = set(), set(), {}
        for access in (True, False):
            batch = self.batch(access)
            # LSU_DROP. The youngest wins even when its address is unavailable.
            dropped.update([op for op in batch if op.write][:-1])
            busy = 0
            for op in batch:
                if op in dropped or op.dropped or op.done or op in finished:
                    continue
                if access:
                    stalled.add(op.direction)    # LSU_STALL
                # LSU_ORDER. Even operations which cannot request block younger ones.
                conflict = busy & op.banks
                busy |= op.banks
                if self.quiet or conflict:
                    continue
                first = op.predecessor
                if first and (not access or not (first.done or first in finished)):
                    continue    # LSU_4X_SECOND
                if not access and (stalled or inputs["long_wait_i"] or op.void or op in void):
                    continue    # LSU_FIRST
                requests[op.port] = (op, access)    # LSU_RETRY, LSU_ONE_REQ
        return Plan(finished, void, dropped, stalled, requests)

    def comb(self, inputs):
        if not self.defined:
            return {}
        _, _, dropped, stalled, requests = self.plan(inputs)
        bus = []
        for port in range(12):
            prev, commit = self.previous.get(port, (None, False))
            fields = dict(req=0, we=None, wide=None, addr=None, wmask=None, tag=None, wdata=None,
                          commit=int(commit), ctag=prev.tag if commit else None)
            if port in requests:
                op, access = requests[port]
                fields.update(op.request(inputs, access))
            bus.append(fields)

        # LSU_ST_PEND, LSU_IDLE. Completion this cycle only counts at the next edge.
        pending = 0
        active = self.e1 and any(ctl["op"] for ctl in self.e1[0])
        for stage in range(2, 12):
            for op in self.stages[stage]:
                if not op.done and not op.dropped and op not in dropped:
                    active = True
                    if op.write:
                        pending |= 1 << (stage - 2)
        idle = not self.previous and not self.reads and (not active or self.quiet)
        # LSU_RAW6
        raw6 = next((op.value for op in self.stages[6]
                     if self.held and op.channel == 1 and op.op == RAW), None)
        return dict(dm_req_o=bus, stall_o=sum(1 << d for d in stalled),
                    evt_oor_o=self.oor, evt_unavail_o=self.unavailable, raw_b6_o=raw6,
                    st_pend_o=pending, idle_o=int(idle), **writeback(self.stages[7]))

    def step(self, inputs):
        if not inputs["rst_n"]:
            self.reset()
            self.defined = True
            return
        finished, void, dropped, _, requests = self.plan(inputs)
        pipe = inputs["pipe_i"]
        # LSU_RDATA. A late reply after reset has no surviving destination.
        for port, op in self.reads.items():
            rsp = inputs["dm_rsp_i"][port]
            if rsp["rvalid"]:
                op.value = rsp["rdata"]
        self.reads = {op.port: op for op in finished if not op.write}
        for op in finished:
            op.done = True
        for op in void:
            op.void = True
        for op in dropped:
            op.dropped = True

        # LSU_WDATA, LSU_SUBWORD
        for stage, kind, name in ((2, Q, "vq_i"), (4, CV4, "cv4_i"), (6, CV6, "cv6_i")):
            for op in self.stages[stage]:
                if op.write and op.op == kind:
                    op.value = inputs[name]
        for op in self.stages[7]:
            if op.source:
                op.value = op.merge(inputs["sb_i"])

        # LSU_COMMIT, LSU_QUIESCE, PIPE_ONCE
        self.previous = {port: (op, access or pipe["step"])
                         for port, (op, access) in requests.items()}
        self.held = not pipe["step"]
        self.quiet |= bool(inputs["quiesce_i"])
        self.oor = self.unavailable = 0
        if pipe["step"]:    # PIPE_STEP, PIPE_CTL, PIPE_EMPTY, LSU_EVT
            ops = decode(*self.e1, inputs) if self.e1 else []
            self.oor = int(any(op.low for op in ops))
            self.unavailable = int(any(op.unavailable for op in ops))
            self.stages[2:] = [ops] + self.stages[2:11]
            self.e1 = (inputs["ctl_i"], pipe["seq"]) if pipe["iss"] else None
