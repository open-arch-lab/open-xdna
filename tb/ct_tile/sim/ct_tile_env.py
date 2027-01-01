"""Pin assumptions, including scheduled offers and the unstrapped east boundary."""


def nonzero(x):
    if isinstance(x, dict):
        return any(map(nonzero, x.values()))
    return any(map(nonzero, x)) if isinstance(x, list) else bool(x)


def sources(x, y):
    for d in "swne":
        for k, w in enumerate(x[f"ss_{d}_i"]):
            if w.get("tvalid"):
                yield (d, k), (w["tdata"], w["tlast"]), y[f"ss_{d}_ready_o"] >> k & 1
    for d in "nw":
        if x[f"casc_{d}_valid_i"]:
            yield (d, -1), x[f"casc_{d}_data_i"], y[f"casc_{d}_ready_o"]


def cfg_fields(x):
    return x["cfg_req_i"], x["cfg_we_i"], x["cfg_addr_i"], x["cfg_wdata_i"]


class Environment:
    def __init__(self, ports):
        self.ports = ports
        self.pins = {d: [n for n in ports.inputs if f"_{d}_" in n] for d in "swne"}
        self.low = self.seen = 0
        self.x = self.y = None
        self.memory = {}
        self.reads = {}
        self.reset()

    def reset(self):
        self.held = {}
        self.request = None
        self.granted = set()
        self.age = dict.fromkeys("swn", 0)
        self.selection = 0
        self.history = []
        self.control = None
        self.packet = []
        self.changes = {}

    def links(self, x, y, errors):
        for d in "ens":
            for k, r in enumerate(x[f"dm_{d}_req_i"]):
                if r.get("req") and r.get("wide") and r["addr"] & 1:
                    errors.add("DMARB_ENV_CORE")
                if self.x and self.x["rst_n"] and r.get("commit") and not self.x[f"dm_{d}_req_i"][k].get("req"):
                    errors.add("DMARB_ENV_CORE")
            r = x[f"lk_{d}_req_i"]
            if x["rst_n"] and r.get("req"):
                if r.get("op", 0) not in (0, 1):
                    errors.add("LOCK_ENV_OP")
                if self.x and self.x["rst_n"]:
                    prev = self.x[f"lk_{d}_req_i"]
                    if prev.get("req") and any(r.get(f, 0) != prev.get(f, 0) for f in ("id", "val", "op", "tag")):
                        errors.add("LOCK_ENV_HOLD")
        if not self.seen:
            return
        for d in "swn":
            old = self.y[f"lk_{d}_req_o"]
            if x[f"lk_{d}_gnt_i"]:
                if not old["req"] or d in self.granted:
                    errors.add("LKQ_ENV_GNT")
                self.granted.add(d)
            if not old["req"]:
                self.granted.discard(d)
                self.age[d] = 0
            elif not old["op"] and d not in self.granted:
                self.age[d] += 1
                if self.age[d] >= 16:
                    errors.add("LOCK_REL_BOUND")
            for k, rsp in enumerate(x[f"dm_{d}_rsp_i"]):
                old = self.y[f"dm_{d}_req_o"][k]
                new = y[f"dm_{d}_req_o"][k]
                due = self.reads.pop((d, k), None)
                if rsp.get("rvalid"):
                    if not due or rsp.get("rtag", 0) != due[0]:
                        errors.add("LSU_ENV_RD")
                    elif any(rsp.get("rdata", 0) >> (32 * j) & 0xffffffff != word for j, word in due[1].items()):
                        errors.add("LSU_ENV_RD")
                elif due and due[2]:
                    errors.add("LSU_ENV_RD")
                if rsp.get("gnt"):
                    if not old["req"] or old["tag"] != rsp.get("gtag", 0):
                        errors.add("LSU_ENV_GNT")
                    elif new["commit"]:
                        base = old["addr"] & ~1
                        lanes = [j for j in range(8) if old["wide"] or j // 4 == old["addr"] & 1]
                        if old["we"]:
                            if x["rst_n"]:
                                for j in lanes:
                                    if old["wmask"] >> j & 1:
                                        self.memory[d, base, j] = old["wdata"] >> (32 * j) & 0xffffffff
                        else:
                            words = {j: self.memory[d, base, j] for j in lanes if (d, base, j) in self.memory}
                            self.reads[d, k] = old["tag"], words, x["rst_n"]

    def check(self, x, y):
        errors = set()
        east = getattr(self.ports, "east", True)
        if self.seen and self.x["rst_n"]:
            if self.east != east or any(x[n] != self.x[n] for n in ("nbr_i", "col_i", "row_i")):
                errors.add("TILE_ENV_STATIC")
        self.east = east
        for k, d in enumerate("swne"):
            present = east if d == "e" else x["nbr_i"] >> k & 1
            if not present and any(nonzero(x[n]) for n in self.pins[d]):
                errors.add("TILE_ENV_EDGE")
        self.links(x, y, errors)
        cfg = cfg_fields(x)
        # The target samples an external register access two cycles before ack.
        if y["cfg_ack_o"] and self.request and self.request[1] and self.request[2] & ~3 == 0x36060:
            self.direction(self.request[3], errors)
        if y["cfg_ack_o"] and self.request and self.request[1] and self.request[2] & ~3 == 0x3f00c:
            self.control = self.request[3] & 31
        if 0 in self.changes:
            self.direction(self.changes.pop(0), errors)
        self.changes = {n - 1: v for n, v in self.changes.items()}
        if not x["rst_n"]:
            self.seen = True
            self.low += 1
            self.reset()
        else:
            if self.low and self.low < 4:
                errors.add("TILE_ENV_RST")
            self.low = 0
            if self.request and cfg != self.request:
                errors.add("CFG_ENV_HOLD")
            self.request = cfg if cfg[0] and not y["cfg_ack_o"] else None
            active = {key: data for key, data, ready in sources(x, y)}
            for (d, k), data, ready in sources(x, y):
                if k >= 0 and ready and dict(s=5, w=11, n=15, e=19)[d] + k == self.control:
                    self.packet.append(data[0])
                    if data[1]:
                        if len(self.packet) >= 3 and self.packet[1] & 0xfffff == 0x36060:
                            self.changes[6] = self.packet[2]
                        self.packet.clear()
            if any(active.get(key) != data for key, data in self.held.items()):
                errors.add("HS_HOLD")
            if getattr(self.ports, "offers", active) != active:
                errors.add("HS_NO_WAIT")
            self.held = {key: data for key, data, ready in sources(x, y) if not ready}
            self.history = self.history[-1:] + [(x, y)]
        self.x, self.y = x, y
        return errors

    def direction(self, value, errors):
        value &= 3
        if self.selection != value and len(self.history) == 2:
            x, y = self.history[0]
            d = "nw"[self.selection & 1]
            if ((self.selection ^ value) & 1 and x[f"casc_{d}_valid_i"]
                    or y["casc_s_valid_o"] or y["casc_e_valid_o"]):
                errors.add("CASC_ENV_DIR")
        self.selection = value
