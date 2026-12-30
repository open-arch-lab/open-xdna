"""Cycle model of ct_cfg. Cycle t ends at the edge that produces cycle t+1.

Input sampling:
    clk                         edge at the end of each cycle
    rst_n                       every edge, before functional updates
    cfg/cp/bus_req_i            each idle cycle, with that cycle's source ack
    cfg/cp/bus_we/addr/wdata_i   the winning source's selection cycle
    t_ack_i[T], t_rdata_i[T]     cycle u of response from the selected target T
For the environment checks, source inputs are also sampled throughout the hold
window, and target inputs are sampled every cycle.
"""

SOURCES = ("cfg", "cp", "bus")
REGIONS = (
    ((0x00000, 0x0FFFF), (0x16010, 0x16013)),
    ((0x1F000, 0x1F12F), (0x40000, 0x43FFF)),
    ((0x1D000, 0x1D1FF),),
    ((0x1D200, 0x1DFFF),),
    ((0x20000, 0x23FFF), (0x36070, 0x36073)),
    ((0x30000, 0x314FF), (0x31600, 0x32FFF)),
    ((0x36060, 0x36063),),
    ((0x34000, 0x34FFF),),
    ((0x31500, 0x315FF),),
    ((0x14000, 0x14FFF),),
    ((0x11000, 0x110FF),),
    ((0x3F000, 0x3FF2F), (0x3FF34, 0x3FFFF)),
    ((0x3FF30, 0x3FF33),),
)


def target_of(address):
    for target, ranges in enumerate(REGIONS):
        if any(first <= address <= last for first, last in ranges):
            return target
    return None


class Model:
    def __init__(self, ports):
        self.defined = False

    def comb(self, inputs):
        """Return the outputs from earlier edges, including in a reset cycle."""
        if not self.defined:
            return {}

        source, data = self.reply
        expected = {"cfg_err_o": 0, "cp_err_o": 0, "t_req_o": self.target_request}
        for name in SOURCES:
            expected[f"{name}_ack_o"] = int(name == source)
            expected[f"{name}_rdata_o"] = data if name == source else 0

        for field, value in zip(("we", "addr", "wdata"), self.forwarded):
            expected[f"t_{field}_o"] = value
        return expected

    def step(self, inputs):
        """Sample inputs at the edge terminating this cycle."""
        if not inputs["rst_n"]:
            self.defined = True
            self.next_source = 0
            self.access = None
            self.reply = (None, 0)
            self.target_request = 0
            self.target_accepted = False
            self.forwarded = (0, 0, 0)
            self.held = {}
            return
        if not self.defined:
            return

        request = {
            name: (inputs[f"{name}_we_i"], inputs[f"{name}_addr_i"], inputs[f"{name}_wdata_i"])
            for name in SOURCES if inputs[f"{name}_req_i"]
        }
        ack_source, _ = self.reply
        target_ack = inputs["t_ack_i"]
        read_ack = target_ack if not self.forwarded[0] else 0
        if (
            any(request.get(name) != fields for name, fields in self.held.items())
            or (target_ack and (not self.target_accepted or target_ack != self.target_request))
            or any(data and not (read_ack & (1 << target))
                   for target, data in enumerate(inputs["t_rdata_i"]))
        ):
            self.defined = False
            return

        self.held = {name: fields for name, fields in request.items() if name != ack_source}
        self.reply = (None, 0)

        if self.access is not None:
            source, target = self.access
            if target is None or target_ack:
                data = 0
                if target is not None and not self.forwarded[0]:
                    data = inputs["t_rdata_i"][target]
                self.reply = (source, data)
                self.access = None
                self.target_request = 0
                self.target_accepted = False
            else:
                self.target_accepted = True
            return

        for offset in range(len(SOURCES)):
            index = (self.next_source + offset) % len(SOURCES)
            name = SOURCES[index]
            if name in self.held:
                write, address, data = self.held[name]
                address &= ~3
                target = target_of(address)
                self.next_source = (index + 1) % len(SOURCES)
                self.access = (name, target)
                if target is not None:
                    self.target_request = 1 << target
                    self.forwarded = (write, address, data)
                return
