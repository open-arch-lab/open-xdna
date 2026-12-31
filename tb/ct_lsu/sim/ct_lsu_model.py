"""Cycle model of ct_lsu from the pipeline and LSU rules."""

from dataclasses import dataclass, field

SCALAR = {"W": 32, "S8": 8, "U8": 8, "S16": 16, "U16": 16}
VECTOR = {"Q": 128, "V128": 128, "V256": 256}
WIDTH = SCALAR | VECTOR | dict(CV4=256, CV6=256, RAW=256)
STORE_INPUT = {"W": "st_i", "Q": "vq_i", "V128": "vs_i", "V256": "vs_i",
               "CV4": "cv4_i", "CV6": "cv6_i"}


def bits(value, low, width):
    return (value >> low) & ((1 << width) - 1)


@dataclass(eq=False)
class Operation:
    packet: "Packet"
    channel: int
    kind: str
    apply: int
    write: bool
    address: int
    direction: int
    absent: bool
    done: bool = False
    dropped: bool = False
    void: bool = False

    @property
    def pending(self):
        return not (self.absent or self.done or self.dropped)

    @property
    def width(self):
        return WIDTH[self.kind]

    @property
    def port(self):
        return 3 * self.direction + self.channel

    @property
    def tag(self):
        return self.packet.seq * 4 + self.channel

    @property
    def banks(self):
        region = (self.direction << 2) | bits(self.address, 14, 2)
        lanes = 3 if self.width == 256 else 1 << bits(self.address, 4, 1)
        return lanes << (region * 2)


@dataclass
class Packet:
    seq: int
    ctl: list
    kinds: tuple
    ops: list = field(default_factory=list)
    read_data: dict = field(default_factory=dict)
    store_data: int | None = 0
    subword_data: int = 0
    first_conversion: int | None = None


@dataclass
class Request:
    op: Operation
    commit: int


class Model:
    def __init__(self, ports):
        self.latency = ports.params["DM_RD_LAT"]
        self.kinds = {value: name[6:] for name, value in ports.names.items()
                      if name.startswith("CT_LS_")}
        self.defined = False
        self.nbr = None
        self.was_reset = True
        self.expected = ports.expected
        self.request_port = ports.outputs["dm_req_o"]
        self.request_width = ports.width(ports.element(self.request_port))
        self.data_low = next(low for f, low in ports.fields(ports.element(self.request_port))
                             if f["name"] == "wdata")
        ports.expected = self.pack_expected

    def pack_expected(self, item, value):
        """Apply LSU_REQ_VALID's bit mask within the scalar wdata field."""
        packed, mask = self.expected(item, value)
        if item is self.request_port and value is not None:
            for index, req in enumerate(value):
                if req["wdata"] is not None:
                    for word in range(8):
                        if not req["wmask"] & (1 << word):
                            low = index * self.request_width + self.data_low + word * 32
                            mask &= ~(0xffffffff << low)
        return packed, mask

    def reset(self, nbr):
        self.defined = True
        self.nbr = nbr
        self.was_reset = True
        self.stages = [None] * 12  # Indexed by execution stage.
        self.last = {}
        self.returns = [[] for _ in range(self.latency)]
        self.quiesce = 0
        self.events = (0, 0)

    def batch(self, offset):
        """Application (offset 0) or access (offset 1), oldest first."""
        return [op for stage in (10 + offset, 6 + offset, 4 + offset)
                if (packet := self.stages[stage]) is not None
                for op in packet.ops if op.apply + offset == stage]

    def new_grants(self, inputs):
        return {i: rsp for i, rsp in enumerate(inputs["dm_rsp_i"]) if rsp["gnt"]}

    def select(self, inputs, grants):
        """Resolve grants, then visit each batch in bank ordering."""
        matched = [req for i, req in self.last.items()
                   if i in grants and grants[i]["gtag"] == req.op.tag]
        done = {req.op for req in matched if req.commit}
        void = {req.op for req in matched if not req.commit}

        access = [op for op in self.batch(1) if op.pending and op not in done]
        stall = sum(1 << d for d in {op.direction for op in access})
        first = [] if stall or inputs["long_wait_i"] else [
            op for op in self.batch(0) if op.pending
        ]
        requests = {}
        if not self.quiesce:
            for batch, at_access in ((access, True), (first, False)):
                blocked = 0
                for op in batch:
                    if not (op.banks & blocked or op in void or op.void and not at_access):
                        requests[op.port] = (op, at_access)
                    blocked |= op.banks
        return done, void, requests, stall

    def conversion(self, packet, current):
        # With a changed live input after a hold, LSU_WDATA and LSU_COMB
        # leave the affected write data open to both sampling times.
        if packet.first_conversion is None or packet.first_conversion == current:
            return current
        return None

    def write_data(self, op, at_access, inputs):
        if op.kind in SCALAR and op.channel == 2 and op.apply == 10:
            shift = (op.address & 3) * 8
            old = bits(op.packet.read_data[0], (op.address & 28) * 8, 32)
            replace = ((1 << op.width) - 1) << shift
            return (old & ~replace) | ((op.packet.subword_data << shift) & replace)
        if op.kind in ("CV4", "CV6") and not at_access:
            return self.conversion(op.packet, inputs[STORE_INPUT[op.kind]])
        return op.packet.store_data

    def request_fields(self, op, at_access, inputs):
        req = dict(req=1, we=int(op.write), wide=int(op.width == 256),
                   tag=op.tag, addr=bits(op.address, 4, 12), wmask=None, wdata=None)
        if op.write:
            width = max(32, op.width)
            low = (op.address & 31) // (width // 8) * width
            req["wmask"] = ((1 << (width // 32)) - 1) << (low // 32)
            data = self.write_data(op, at_access, inputs)
            if data is not None:
                req["wdata"] = bits(data, 0, width) << low
        return req

    def writeback(self):
        scalar = dict(we=0)
        vectors = [dict(we=0), dict(we=0)]
        raw = [0, 0]
        if (packet := self.stages[7]) is not None:
            for op in packet.ops:
                if op.write or packet.ctl[op.channel]["st"]:
                    continue
                data = packet.read_data.get(op.channel)
                value = None if data is None else bits(data, (op.address & 31) * 8, op.width)
                ctl = packet.ctl[op.channel]
                if op.kind in VECTOR:
                    vectors[op.channel] = dict(we=1, byp=0, stg=7, sel=ctl["vdst"], data=value)
                if op.width == 256:
                    raw[op.channel] = value
                if op.channel == 0 and op.kind in SCALAR:
                    if value is not None and op.kind in ("S8", "S16") and value >> (op.width - 1):
                        value |= 0xffffffff ^ ((1 << op.width) - 1)
                    scalar = dict(we=1, stg=7, dst=ctl["sdst"], data=value)
        return dict(swr_o=scalar, vwra_o=vectors[0], vwrb_o=vectors[1],
                    raw_a_o=raw[0], raw_b_o=raw[1])

    def comb(self, inputs):
        """Return all defined outputs without updating any transaction or pipeline state."""
        if not self.defined or self.changed_neighbor(inputs):
            return {}

        grants = self.new_grants(inputs)
        _, _, requests, stall = self.select(inputs, grants)
        # A bad grant can affect every request through LSU_ORDER/LSU_FIRST.
        bad_grant = not self.was_reset and any(
            i not in self.last or rsp["gtag"] != self.last[i].op.tag for i, rsp in grants.items()
        )
        reqs = []
        for i in range(12):
            fields = dict(req=None if bad_grant else 0, we=None, wide=None, addr=None,
                          tag=None, wmask=None, wdata=None)
            if i in requests and not bad_grant:
                fields.update(self.request_fields(*requests[i], inputs))
            req = self.last.get(i)
            fields.update(commit=req.commit if req else 0, ctag=req.op.tag if req and req.commit else None)
            reqs.append(fields)

        stores = sum(1 << (stage - 2) for stage, packet in enumerate(self.stages)
                     if stage >= 2 and packet and any(op.pending and op.write for op in packet.ops))
        e1 = self.stages[1]
        busy = (e1 is not None and any(kind != "NONE" for kind in e1.kinds)
                or any(op.pending for packet in self.stages[2:] if packet for op in packet.ops))
        idle = not (self.last or any(self.returns) or busy and not self.quiesce)
        return self.writeback() | {
            "dm_req_o": reqs, "stall_o": None if bad_grant else stall, "st_pend_o": stores,
            "evt_oor_o": self.events[0], "evt_unavail_o": self.events[1], "idle_o": int(idle),
        }

    def changed_neighbor(self, inputs):
        return not self.was_reset and inputs["nbr_i"] != self.nbr

    def decode_addresses(self, packet, inputs):
        oor = unavailable = 0
        for channel, kind in enumerate(packet.kinds):
            if kind not in WIDTH:
                continue
            address = inputs["addr_i"][channel]
            low_window = address < 0x40000
            window = (address >> 16) | (4 if low_window else 0)
            direction = window - 4
            absent = direction > 3 or (direction < 3 and not (inputs["nbr_i"] >> direction & 1))
            oor |= int(low_window)
            unavailable |= int(absent)
            address &= -(WIDTH[kind] // 8)
            normal_store = channel == 2
            packet.ops.append(Operation(packet, channel, kind, 6 if kind == "CV6" else 4,
                                        normal_store, address, direction, absent))
            if channel == 0 and packet.ctl[0]["st"]:
                packet.ops.append(Operation(packet, 2, kind, 10, True, address, direction, absent))
            if absent and not normal_store:
                packet.read_data[channel] = 0
        return oor, unavailable

    def advance(self, inputs):
        if (packet := self.stages[1]) is not None:
            self.events = self.decode_addresses(packet, inputs)
        for stage, source, kinds in ((1, "st_i", ("W",)), (1, "vs_i", ("V128", "V256")),
                                     (2, "vq_i", ("Q",)), (4, "cv4_i", ("CV4",)),
                                     (6, "cv6_i", ("CV6",))):
            if (packet := self.stages[stage]) is not None and packet.kinds[2] in kinds:
                data = inputs[source]
                packet.store_data = self.conversion(packet, data) if stage in (4, 6) else data
        if ((packet := self.stages[7]) is not None
                and packet.kinds[0] != "NONE" and packet.ctl[0]["st"]):
            packet.subword_data = inputs["sb_i"]

        pipe = inputs["pipe_i"]
        packet = None
        if pipe["iss"]:
            ctl = inputs["ctl_i"]
            kinds = tuple(self.kinds.get(word["op"], "NONE") for word in ctl)
            if "4X" in kinds:
                self.defined = False
            packet = Packet(pipe["seq"], ctl, kinds)
        self.stages = [None, packet, *self.stages[1:11]]
        writes = [op for op in self.batch(0) if op.write]
        for op in writes[:-1]:
            op.dropped = True

    def step(self, inputs):
        """Take the clock edge at the end of this cycle."""
        if not inputs["rst_n"]:
            self.reset(inputs["nbr_i"])
            return
        if not self.defined:
            return

        done, void, requests, _ = self.select(inputs, self.new_grants(inputs))
        for op in self.returns.pop(0):
            rsp = inputs["dm_rsp_i"][op.port]
            if rsp["rvalid"] and rsp["rtag"] == op.tag:
                op.packet.read_data[op.channel] = rsp["rdata"]
        self.returns.append([op for op in done if not op.write])
        for op in done:
            op.done = True
        for op in void:
            op.void = True

        step = inputs["pipe_i"]["step"]
        self.last = {i: Request(op, int(at_access or step))
                     for i, (op, at_access) in requests.items()}
        self.quiesce = inputs["quiesce_i"]
        self.nbr = inputs["nbr_i"]
        self.was_reset = False
        self.events = (0, 0)
        for stage, kind in ((4, "CV4"), (6, "CV6")):
            packet = self.stages[stage]
            if packet is not None and packet.kinds[2] == kind and packet.first_conversion is None:
                packet.first_conversion = inputs[STORE_INPUT[kind]]
        if step:
            self.advance(inputs)
