"""Check assumptions on the public pins.

Undefined cases are a misaligned wide core request, a commit with no preceding
request, changing a live lock request or using an invalid lock opcode, live
changes to static inputs, traffic from absent neighbours, out-of-range or
unaligned configuration, changing a pending configuration or stream beat,
ready-dependent stream offers, and rewriting a live DMA descriptor. Unwritten
SRAM words have no expected value. The scoreboard tracks their initialization
at the actual access phase. The SRAM, lock-return, BD-load and segment handshake
assumptions inside ct_mem concern instance connections, not external drivers.
"""

CFG_RANGES = (
    ((0, 0xFFFC), (0x16010, 0x16010)),
    ((0x1F000, 0x1F12C), (0x40000, 0x43FFC)),
    ((0x1D000, 0x1D1FC),),
    ((0x1D200, 0x1DFFC),),
)


def bit(value, index):
    return (value >> index) & 1


def cfg_fields(inputs):
    return tuple(inputs[name] for name in ("cfg_we_i", "cfg_addr_i", "cfg_wdata_i"))


class Descriptors:
    """Follow software ownership using accepted queue writes and task retirement."""

    def __init__(self):
        self.control = [0] * 4
        self.flags = [0] * 16
        self.tasks = [[] for _ in range(4)]
        self.push = None
        self.flush = None

    def reachable(self, number):
        result = set()
        while number not in result:
            result.add(number)
            value = self.flags[number]
            if not bit(value, 25) or not bit(value, 26):
                break
            number = (value >> 27) & 15
        return result

    def check(self, inputs, outputs):
        for c, event in enumerate(outputs["dma_evt_o"]):
            if event["task_done"] and self.tasks[c]:
                self.tasks[c].pop(0)
        if self.push is not None:
            c, number = self.push
            self.tasks[c].append(self.reachable(number))
        if self.flush is not None:
            self.tasks[self.flush].clear()
        self.push = self.flush = None
        if not inputs["cfg_we_i"]:
            return False
        address, value = inputs["cfg_addr_i"], inputs["cfg_wdata_i"]
        accepted = inputs["cfg_req_i"] & ~outputs["cfg_ack_o"]
        if bit(accepted, 2) and 0x1D000 <= address <= 0x1D1FC:
            bd, offset = divmod(address - 0x1D000, 32)
            if offset < 24 and any(bd in live for channel in self.tasks for live in channel):
                return True
            if offset == 20:
                self.flags[bd] = value
        if bit(accepted, 3) and 0x1DE00 <= address <= 0x1DE1C:
            c, offset = divmod(address - 0x1DE00, 8)
            if offset == 0:
                if bit(value, 1) and not bit(self.control[c], 1):
                    self.flush = c
                self.control[c] = value
            elif offset == 4 and not bit(self.control[c], 1):
                self.push = (c, value & 15)
        return False


class Environment:
    def __init__(self, ports):
        self.ports = ports
        self.previous = None
        self.pending = [None] * 4
        self.reset_seen = False
        self.descriptors = Descriptors()

    def check(self, inputs, outputs):
        broken = set()
        active = inputs["rst_n"]
        present = getattr(self.ports, "ct_mem_present", 0b1111)
        previous = self.previous
        coordinates = (inputs["col_i"], inputs["row_i"], present)
        if self.reset_seen and previous[0]["rst_n"] and previous[2] != coordinates:
            broken.add("MEM_ENV_STATIC")
        for lane, req in enumerate(inputs["dm_req_i"]):
            if not bit(present, lane // 3) and (req["req"] or req["commit"]):
                broken.add("MEM_ENV_STATIC")
            if req["req"] and req["wide"] and req["addr"] & 1:
                broken.add("MEM_ENV_CORE")
            if (self.reset_seen and previous[0]["rst_n"] and
                    req["commit"] and not previous[0]["dm_req_i"][lane]["req"]):
                broken.add("MEM_ENV_CORE")
        for core, req in enumerate(inputs["lk_req_i"]):
            if not bit(present, core) and req["req"]:
                broken.add("MEM_ENV_STATIC")
            if active and req["req"]:
                if req["op"] not in (0, 1):
                    broken.add("LOCK_ENV_OP")
                if self.reset_seen and previous[0]["rst_n"]:
                    old = previous[0]["lk_req_i"][core]
                    if old["req"] and old != req:
                        broken.add("LOCK_ENV_HOLD")
        fields = cfg_fields(inputs)
        for port, ranges in enumerate(CFG_RANGES):
            req = bit(inputs["cfg_req_i"], port)
            ack = bit(outputs["cfg_ack_o"], port)
            pending = self.pending[port]
            if active and req and (fields[1] & 3 or
                                   not any(lo <= fields[1] <= hi for lo, hi in ranges)):
                broken.add("CFG_ENV_ADDR")
            if active and pending is not None and (not req or pending != fields):
                broken.add("CFG_ENV_HOLD")
            if not active or ack:
                self.pending[port] = None
            elif req and pending is None:
                self.pending[port] = fields
        if active and self.reset_seen and previous[0]["rst_n"]:
            for channel, word in enumerate(previous[0]["s2mm_i"]):
                if word["tvalid"] and not bit(previous[1]["s2mm_ready_o"], channel):
                    if inputs["s2mm_i"][channel] != word:
                        broken.add("HS_HOLD")
        if active:
            if self.descriptors.check(inputs, outputs):
                broken.add("DMAE_ENV_BD")
            offers = getattr(self.ports, "ct_mem_offers", None)
            for channel, word in enumerate(inputs["s2mm_i"]):
                if offers is not None and offers[channel] is not None and offers[channel] != word:
                    broken.add("HS_NO_WAIT")
        else:
            self.descriptors = Descriptors()
        self.previous = inputs, outputs, coordinates
        self.reset_seen |= not active
        return broken
