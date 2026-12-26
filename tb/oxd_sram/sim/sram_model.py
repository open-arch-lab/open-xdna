"""Cycle model for the single-port SRAM wrapper."""


class SramModel:
    def __init__(self, depth=512, addr_w=9, width=128, mask_w=4):
        self.depth = depth
        self.addr_w = addr_w
        self.width = width
        self.mask_w = mask_w
        self.group_width = width // mask_w
        self.mask_all = (1 << width) - 1
        self.rows = [0] * depth
        self.known = [0] * depth
        self.rdata = 0
        self.rmask = 0
        self.read_pending = False

    def comb(self, inputs):
        if not self.read_pending:
            return {"rdata_o": None}
        return {"rdata_o": (self.rdata, self.rmask)}

    def step(self, inputs):
        ce = int(inputs["ce_i"])
        we = int(inputs["we_i"])
        addr = int(inputs["addr_i"]) % self.depth
        if ce and not we:
            self.rdata = self.rows[addr]
            self.rmask = self.known[addr]
            self.read_pending = True
        else:
            self.read_pending = False
        if ce and we:
            data = int(inputs["wdata_i"])
            wmask = int(inputs["wmask_i"])
            row = self.rows[addr]
            known = self.known[addr]
            for group in range(self.mask_w):
                if (wmask >> group) & 1:
                    shift = group * self.group_width
                    part_mask = ((1 << self.group_width) - 1) << shift
                    row = (row & ~part_mask) | (data & part_mask)
                    known |= part_mask
            self.rows[addr] = row & self.mask_all
            self.known[addr] = known & self.mask_all
