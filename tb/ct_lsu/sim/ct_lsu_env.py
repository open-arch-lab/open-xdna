"""Check the ct_lsu input contract independently of the output scoreboard."""

from ct_lsu_model import NONE, W, S8, U8, S16, U16, Q, V128, V256, CV4, CV6, RAW, GATHER

# DEC_LS, DEC_SREG, DEC_VSEL and ISA sections 2.2.1, 5.3, 5.4 and 5.5.
SLOTS = ((NONE, W, S8, U8, S16, U16, Q, V128, V256, RAW),
         (NONE, V128, V256, RAW, GATHER),
         (NONE, W, Q, V128, V256, CV4, CV6))


def legal_control(channel, ctl):
    op = ctl["op"]
    if op not in SLOTS[channel]:
        return False
    if op == NONE:
        return True    # DEC_IDLE leaves all other fields open
    if ctl["st"]:
        return channel == 2 or (channel == 0 and op in (S8, S16))
    if channel == 2:
        return False
    if op == RAW:
        return True
    if op <= U16:
        dst = ctl["sdst"]
        cls, index = dst["cls"], dst["idx"]
        return cls == 0 or (op == W and ((1 <= cls <= 5 and index < 8) or (cls, index) == (7, 4)))
    if op == GATHER and ctl["g4"]["sz"] == 3:
        return False
    dst = ctl["vdst"]
    file, index, mask = dst["file"], dst["idx"], dst["mask"]
    if op == Q:
        return file == 1 and index < 4 and mask == 1
    if file == 2:
        return channel == 0 and op == V256 and index < 9 and mask in (1, 2, 4, 8)
    return file == 0 and index < 12 and mask in (1, 2)


def operands(stages, inputs):
    """Only operands actually used by a resident operation are subject to PIPE_OPND_HOLD."""
    values = {}
    if stages[1]:
        lda, ldb, store = stages[1]
        if ldb["op"] == GATHER:
            values["v4_i"] = inputs["v4_i"]
        else:
            for channel, ctl in enumerate((lda, ldb)):
                if ctl["op"]:
                    values[channel] = inputs["addr_i"][channel]
        if store["op"]:
            values[2] = inputs["addr_i"][2]
        if store["op"] == W:
            values["st_i"] = inputs["st_i"]
        if store["op"] in (V128, V256):
            values["vs_i"] = inputs["vs_i"]
    for stage, kind, name in ((2, Q, "vq_i"), (4, CV4, "cv4_i"), (6, CV6, "cv6_i")):
        if stages[stage] and stages[stage][2]["op"] == kind:
            values[name] = inputs[name]
    if stages[7]:
        lda, ldb, _ = stages[7]
        if lda["op"] and lda["st"] and ldb["op"] != GATHER:
            values["sb_i"] = inputs["sb_i"]
    return values


class Environment:
    def __init__(self, ports):
        self.ports = ports
        self.previous = None
        self.reads = {}
        self.memory = {}           # (direction, 32-byte row, word) -> known word
        self.soft = False
        self.reset_count = 0
        self.neighbor = None
        self.started = False
        self.clear_pipe()

    def clear_pipe(self):
        self.stages = [None] * 12
        self.seq = 0
        self.held = None

    def pipeline(self, inputs, outputs, broken):
        reset = not inputs["rst_n"]
        quiet = inputs["quiesce_i"]
        # PIPE_ENV_QUIESCE. Early tile reset is legal. A pulse confined to reset
        # does not start a soft reset. The last reset cycle itself must stay high.
        if self.soft and not quiet:
            if self.reset_count < 4 or reset:
                broken.add("PIPE_ENV_QUIESCE")
            self.soft = False
        if reset:
            self.reset_count += 1
            self.clear_pipe()
            return
        if quiet and not self.soft:
            self.soft = True
            self.reset_count = 0
        if self.reset_count < 4:
            self.reset_count = 0

        pipe = inputs["pipe_i"]
        if pipe["step"] and (outputs["stall_o"] or quiet):
            broken.add("PIPE_ENV_STEP")
        if pipe["iss"]:
            if not pipe["step"] or pipe["seq"] != self.seq:
                broken.add("PIPE_ENV_STEP")
            if not all(legal_control(c, ctl) for c, ctl in enumerate(inputs["ctl_i"])):
                broken.add("PIPE_ENV_CTL")
            self.seq = (self.seq + 1) & 15
        current = operands(self.stages, inputs)
        if self.held is not None and self.held != current:
            broken.add("PIPE_ENV_OPND")
        self.held = None if pipe["step"] else current
        if pipe["step"]:
            new = inputs["ctl_i"] if pipe["iss"] else None
            self.stages[1:] = [new] + self.stages[1:11]

    def responses(self, inputs, outputs, broken):
        # LSU_ENV_RD. Sample old contents before applying any writes. Initial
        # words and peer reset are properties of the external memory stimulus.
        pending = {}
        writes = {}
        for port, rsp in enumerate(inputs["dm_rsp_i"]):
            due = self.reads.get(port)
            if rsp["rvalid"]:
                if not due or rsp["rtag"] != due[0]:
                    broken.add("LSU_ENV_RD")
                else:
                    for word, key, expected in due[1]:
                        data = (rsp["rdata"] >> (32 * word)) & 0xffffffff
                        if expected is not None and data != expected:
                            broken.add("LSU_ENV_RD")
                        self.memory[key] = data
            elif due and not due[2]:
                broken.add("LSU_ENV_RD")

            # LSU_ENV_GNT applies even to a grant crossing a reset edge.
            if not rsp["gnt"]:
                continue
            req = self.previous[port] if self.previous else None
            if not req or not req["req"] or req["tag"] != rsp["gtag"]:
                broken.add("LSU_ENV_GNT")
                continue
            if not outputs["dm_req_o"][port]["commit"]:
                continue
            row = (port // 3, req["addr"] >> 1)
            reset = not inputs["rst_n"]
            if req["we"]:
                peer = getattr(self.ports, "peer_reset", None)
                if reset and peer:
                    continue
                for word in range(8):
                    if req["wmask"] >> word & 1:
                        value = (req["wdata"] >> (32 * word)) & 0xffffffff
                        if reset and peer is None:
                            value = None    # peer reset unobservable at this interface
                        writes[row + (word,)] = value
            else:
                snapshot = []
                initial = getattr(self.ports, "initial_rows", {}).get(row)
                for word in range(8):
                    if req["wide"] or word // 4 == (req["addr"] & 1):
                        key = row + (word,)
                        default = None if initial is None else (initial >> (32 * word)) & 0xffffffff
                        snapshot.append((word, key, self.memory.get(key, default)))
                pending[port] = (req["tag"], snapshot, reset)
        self.memory.update(writes)
        self.reads = pending
        self.previous = outputs["dm_req_o"]

    def check(self, inputs, outputs):
        broken = set()
        if not self.started:
            if inputs["rst_n"]:
                return broken
            self.started = True
        # LSU_ENV_NBR also applies on the first cycle of a later reset.
        if self.neighbor is not None and inputs["nbr_i"] != self.neighbor:
            broken.add("LSU_ENV_NBR")
        self.neighbor = inputs["nbr_i"] if inputs["rst_n"] else None
        self.pipeline(inputs, outputs, broken)
        self.responses(inputs, outputs, broken)
        return broken
