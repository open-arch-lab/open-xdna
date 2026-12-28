"""Cycle model for the processor-bus pipeline unit."""

M20 = (1 << 20) - 1
M32 = (1 << 32) - 1
R = 0


def pipe(step=1, iss=0, seq=0):
    return {"step": int(step), "iss": int(iss), "seq": int(seq) & 0xf}


def ctl(ld=0, st=0, dst=0):
    return {"ld": int(ld), "st": int(st), "dst": int(dst) & 0x1f}


def swr(we=0, dst=0, data=0, stg=0):
    return {"we": int(we), "dst": {"cls": R, "idx": int(dst) & 0x1f},
            "data": int(data) & M32, "stg": int(stg) & 0xf}


def pack_pipe(value):
    return ((int(value["step"]) << 5) | (int(value["iss"]) << 4) |
            int(value["seq"]))


def pack_ctl(value):
    return ((int(value["ld"]) << 6) | (int(value["st"]) << 5) |
            int(value["dst"]))


def pack_swr(value):
    reg = (int(value["dst"]["cls"]) << 5) | int(value["dst"]["idx"])
    return ((int(value["we"]) << 45) | (reg << 36) |
            ((int(value["data"]) & M32) << 4) | int(value["stg"]))


class PbusModel:
    """Model pipeline state and one outstanding E5 bus transaction."""

    def __init__(self):
        self.known = False
        self.stages = [None] * 7
        self.transaction = None
        self.previous_quiesce = False
        self.env_poison = False
        self.previous_values = None

    @staticmethod
    def _is_access(item):
        return item is not None and (item["ld"] or item["st"])

    @staticmethod
    def _new_item(value):
        return {"ld": int(value["ld"]), "st": int(value["st"]),
                "dst": int(value["dst"]), "captured": False,
                "addr_a": 0, "addr_s": 0, "data": 0,
                "started": False, "done": False, "read_data": 0}

    def _opnd_bad(self, values):
        previous = self.previous_values
        if previous is None or not previous["rst_n"] or not values["rst_n"]:
            return False
        if previous["pipe_i"]["step"]:
            return False
        return any(previous[name] != values[name]
                   for name in ("addr_a_i", "addr_s_i", "data_i"))

    def _active_pending(self):
        for item in self.stages[:5]:
            if self._is_access(item) and not item["done"]:
                return True
        return False

    def comb(self, values):
        if not self.known:
            return {name: None for name in (
                "bus_req_o", "bus_we_o", "bus_addr_o", "bus_wdata_o",
                "wr_o", "stall_o", "idle_o")}
        if self.env_poison:
            return {name: None for name in (
                "bus_req_o", "bus_we_o", "bus_addr_o", "bus_wdata_o",
                "wr_o", "stall_o", "idle_o")}
        e5 = self.stages[4]
        transaction = self.transaction
        request = int(transaction is not None and not transaction["done"])
        stall = int(self._is_access(e5) and not e5["done"])
        idle = int(not request and
                   (not self._active_pending() or self.previous_quiesce))
        result = {
            "bus_req_o": request,
            "bus_we_o": None,
            "bus_addr_o": None,
            "bus_wdata_o": None,
            "wr_o": pack_swr(swr()),
            "stall_o": stall,
            "idle_o": idle,
        }
        if request:
            item = transaction["item"]
            address = item["addr_a"] if item["ld"] else item["addr_s"]
            result["bus_we_o"] = int(item["st"])
            result["bus_addr_o"] = ((address & ((1 << 19) - 1)) & ~0x3)
            if item["st"]:
                result["bus_wdata_o"] = item["data"]
        e7 = self.stages[6]
        if e7 is not None and e7["ld"] and e7["done"]:
            result["wr_o"] = (pack_swr(swr(1, e7["dst"], e7["read_data"], 7)),
                               (1 << 46) - 1)
        else:
            result["wr_o"] = (pack_swr(swr()), 1 << 45)
        return result

    def step(self, values):
        rst = not values["rst_n"]
        bad = self._opnd_bad(values) if self.known else False
        if rst:
            self.known = True
            self.stages = [None] * 7
            self.transaction = None
            self.previous_quiesce = bool(values["quiesce_i"])
            self.env_poison = False
            self.previous_values = dict(values)
            return
        if bad:
            self.env_poison = True
        if self.env_poison:
            self.previous_values = dict(values)
            return
        e1 = self.stages[0]
        if e1 is not None and self._is_access(e1) and not e1["captured"]:
            e1["addr_a"] = int(values["addr_a_i"]) & M20
            e1["addr_s"] = int(values["addr_s_i"]) & M20
            e1["data"] = int(values["data_i"]) & M32
            e1["captured"] = True
        e5 = self.stages[4]
        started_now = False
        if (self._is_access(e5) and self.transaction is None and
                values["en_i"] and not values["quiesce_i"]):
            e5["started"] = True
            self.transaction = {"item": e5, "done": False, "age": 0}
            started_now = True
        if self.transaction is not None and values["bus_ack_i"]:
            self.transaction["done"] = True
            self.transaction["item"]["done"] = True
            self.transaction["item"]["read_data"] = int(values["bus_rdata_i"]) & M32
        if (self.transaction is not None and not self.transaction["done"] and
                not started_now):
            self.transaction["age"] += 1
        if values["pipe_i"]["step"]:
            if self.stages[4] is not None and self.stages[4]["done"]:
                self.transaction = None
            new_item = (self._new_item(values["ctl_i"])
                        if values["pipe_i"]["iss"] else None)
            self.stages = [new_item] + self.stages[:6]
        self.previous_quiesce = bool(values["quiesce_i"])
        self.previous_values = dict(values)
