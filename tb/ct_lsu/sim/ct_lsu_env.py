"""Pin-level checks for the assumptions of ct_lsu."""

# DEC_LS and the additional operations specified at the LSU interface.
LOAD_A = ("W", "S8", "U8", "S16", "U16", "Q", "V128", "V256", "RAW")
LOAD_B = ("V128", "V256", "RAW")
STORE = ("W", "Q", "V128", "V256", "CV4", "CV6")
SUBWORD = ("S8", "S16")


def scalar_destinations(ports, op):
    n = ports.names
    yield from (dict(cls=n["CT_RC_R"], idx=i) for i in range(32))
    if op == n["CT_LS_W"]:
        for name in ("P", "M", "DN", "DJ", "DC"):
            yield from (dict(cls=n["CT_RC_" + name], idx=i) for i in range(8))
        yield dict(cls=n["CT_RC_SPC"], idx=4)


def vector_destinations(ports, op, lane):
    n = ports.names
    if op == n["CT_LS_Q"]:
        yield from (dict(file=n["CT_VF_Q"], idx=i, mask=1) for i in range(4))
    else:
        yield from (dict(file=n["CT_VF_X"], idx=i, mask=m) for i in range(12) for m in (1, 2))
        if op == n["CT_LS_V256"] and lane == 0:
            yield from (dict(file=n["CT_VF_CM"], idx=i, mask=m)
                        for i in range(9) for m in (1, 2, 4, 8))


class Environment:
    DEFINED_AFTER = ()

    def __init__(self, ports):
        self.ports = ports
        n = ports.names
        self.none = n["CT_LS_NONE"]
        self.ops = [{n["CT_LS_" + name] for name in kinds} for kinds in (LOAD_A, LOAD_B, STORE)]
        self.subword = {n["CT_LS_" + name] for name in SUBWORD}
        self.scalar = {n["CT_LS_" + name]: list(scalar_destinations(ports, n["CT_LS_" + name]))
                       for name in ("W", "S8", "U8", "S16", "U16")}
        self.vector = {(lane, n["CT_LS_" + name]): list(vector_destinations(ports, n["CT_LS_" + name], lane))
                       for lane in (0, 1) for name in ("Q", "V128", "V256")}
        self.previous = None
        self.requests = None
        self.awaiting = self.empty_reads()
        self.stages = [None] * 8
        self.seq = 0
        self.quiesce = False
        self.reset_count = 0
        self.resync = False
        self.outputs_known = False

    def empty_reads(self):
        return [[] for _ in range(self.ports.params["DM_RD_LAT"])]

    def legal_ctl(self, words):
        for lane, word in enumerate(words):
            op, write = word["op"], word["st"]
            if op == self.none:  # DEC_IDLE leaves the other fields unspecified.
                continue
            if lane == 0 and write:
                if op not in self.subword:
                    return False
                continue
            if write != int(lane == 2) or op not in self.ops[lane]:
                return False
            if lane == 0 and op in self.scalar and word["sdst"] not in self.scalar[op]:
                return False
            destinations = self.vector.get((lane, op))
            if destinations is not None and word["vdst"] not in destinations:
                return False
        return True

    def operands(self, x):
        """Register-derived operands read by the current packets."""
        n = self.ports.names
        e1, e2, e7 = (self.stages[i] for i in (1, 2, 7))
        values = []
        if e1 is not None:
            values += [addr for ctl, addr in zip(e1, x["addr_i"]) if ctl["op"] != self.none]
            op = e1[2]["op"]
            if op == n["CT_LS_W"]:
                values.append(x["st_i"])
            if op in (n["CT_LS_V128"], n["CT_LS_V256"]):
                values.append(x["vs_i"])
        if e2 is not None and e2[2]["op"] == n["CT_LS_Q"]:
            values.append(x["vq_i"])
        if e7 is not None and e7[0]["st"] and e7[0]["op"] in self.subword:
            values.append(x["sb_i"])
        return values

    def check_memory(self, x, y, broken):
        responses = x["dm_rsp_i"]
        due = dict(self.awaiting.pop(0))
        reads = []
        for i, rsp in enumerate(responses):
            if self.requests is not None:
                req = self.requests[i]
                if rsp["gnt"] and not (req["req"] and rsp["gtag"] == req["tag"]):
                    broken.add("LSU_ENV_GNT")
                if (rsp["gnt"] and req["req"] and rsp["gtag"] == req["tag"]
                        and not req["we"] and y["dm_req_o"][i]["commit"]):
                    # The peer, if installed, supplies the contents at the start of this cycle.
                    memory = getattr(self.ports, "dm_line", None)
                    line = None if memory is None else memory(i // 3, req["addr"] & ~1)
                    mask = (1 << 256) - 1 if req["wide"] else ((1 << 128) - 1) << (128 * (req["addr"] & 1))
                    reads.append((i, (req["tag"], line, mask, not x["rst_n"])))
            expected = due.get(i)
            if rsp["rvalid"]:
                if expected is None:
                    broken.add("LSU_ENV_RD")
                else:
                    tag, line, mask, _ = expected
                    if rsp["rtag"] != tag or line is not None and (rsp["rdata"] ^ line) & mask:
                        broken.add("LSU_ENV_RD")
            elif expected is not None and not expected[3]:
                broken.add("LSU_ENV_RD")
        self.awaiting.append(reads)

    def check(self, x, y):
        broken = set()
        live = x["rst_n"]
        pipe = x["pipe_i"]
        if self.resync:
            # The reset after an undefined interval has no usable output history.
            self.awaiting = self.empty_reads()
            self.quiesce = False
            self.reset_count = 0
        elif self.outputs_known:
            self.check_memory(x, y, broken)

        if not self.resync and self.previous is not None and self.previous["rst_n"]:
            if x["nbr_i"] != self.previous["nbr_i"]:
                broken.add("LSU_ENV_NBR")
            if live and not self.previous["pipe_i"]["step"] and self.operands(x) != self.operands(self.previous):
                broken.add("PIPE_ENV_OPND")

        if live:
            stall_defined = self.outputs_known and not broken.intersection(("LSU_ENV_GNT", "LSU_ENV_NBR"))
            if ((pipe["step"] and (x["quiesce_i"] or stall_defined and y["stall_o"]))
                    or pipe["iss"] and (not pipe["step"] or pipe["seq"] != self.seq)):
                broken.add("PIPE_ENV_STEP")
            if pipe["iss"] and not self.legal_ctl(x["ctl_i"]):
                broken.add("PIPE_ENV_CTL")

        if self.quiesce:
            # A tile reset can interrupt the wait before idle. The port does not identify its source.
            if not x["quiesce_i"]:
                if not live or self.reset_count < 4:
                    broken.add("PIPE_ENV_QUIESCE")
                self.quiesce = False
            self.reset_count += int(not live)
        elif live and x["quiesce_i"]:
            self.quiesce = True
            self.reset_count = 0

        self.previous = x
        self.ports.lsu_last_neighbor = x["nbr_i"]
        self.requests = y["dm_req_o"] if self.outputs_known and not self.resync else None
        if not live:
            self.seq = 0
            self.stages = [None] * 8
            self.outputs_known = True
        elif pipe["step"]:
            packet = x["ctl_i"] if pipe["iss"] else None
            self.stages = [None, packet, *self.stages[1:7]]
            if packet is not None:
                self.seq = (self.seq + 1) & 15
        self.resync = bool(broken - set(self.DEFINED_AFTER))
        return broken
