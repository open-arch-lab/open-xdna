"""Dry-run adapter for the supplied ref_if.Ifetch implementation."""

from ct_ifetch_model import COUNT_MASK, PC_MASK, ROW_MASK, command_addresses, packet_length

FULL_ROW_MASK = PC_MASK >> 4


class Design:
    def __init__(self, ports):
        self.depth = ports.params["FQ_DEPTH"]
        self.ls = self.le = 0
        self.reset()

    def reset(self):
        self.started = False
        self.d_packet = None
        self.pc = self.target = self.lc = self.slots = 0
        self.queue = []
        self.in_flight = None
        self.link_valid = self.link_pc = self.after_jump = self.stalled = 0

    def path(self, pc, lc):
        """List the next sequential rows, predicting aligned loop edges."""
        rows = []
        row = pc >> 4
        aligned = pc % 16 == 0
        for _ in range(5):
            rows.append(row)
            if self.le % 16 == 0 and row == self.le >> 4 and aligned and lc != 1:
                row, aligned = self.ls >> 4, self.ls % 16 == 0
                lc = (lc - 1) & COUNT_MASK
            else:
                row, aligned = (row + 1) & FULL_ROW_MASK, True
        return rows

    def head(self, pc):
        row, offset = pc >> 4, pc & 15
        if not self.queue or self.queue[0][0] != row:
            return None
        data = self.queue[0][1]
        length = packet_length(data >> (8 * offset))
        if offset + length > 16:
            if len(self.queue) < 2 or self.queue[1][0] != (row + 1) & FULL_ROW_MASK:
                return None
            data |= self.queue[1][1] << 128
        return length, (data >> (8 * offset)) & ((1 << (8 * length)) - 1)

    def plan(self, pc, slots, lc, head):
        if not slots:
            return self.path(pc, lc)
        span = head[0] + 16 * (slots - 1) if head else 16 * slots
        slot_rows = [(row & FULL_ROW_MASK) for row in range(pc >> 4, ((pc + span - 1) >> 4) + 1)]
        return slot_rows + self.path(self.target, lc)

    def keep(self, plan):
        kept = []
        for row, data in self.queue:
            if row == plan[len(kept)]:
                kept.append((row, data))
        return kept

    def advance(self, pc, slots, lc, length):
        sequential = (pc + length) & PC_MASK
        if slots == 1:
            return self.target, 0, lc
        if slots:
            return sequential, slots - 1, lc
        if pc == self.le and lc != 1:
            return self.ls, 0, (lc - 1) & COUNT_MASK
        return sequential, 0, lc

    def request(self):
        if not self.started:
            return None
        head = self.head(self.pc)
        pc, slots, lc = self.pc, self.slots, self.lc
        if head and not self.stalled:
            pc, slots, lc = self.advance(pc, slots, lc, head[0])
            head = None
        plan = self.plan(pc, slots, lc, head)
        count = len(self.keep(plan))
        if count < self.depth and self.in_flight == plan[count]:
            count += 1
        return None if count >= self.depth and self.stalled else plan[count]

    def link(self):
        if self.after_jump:
            return 0, None
        if self.link_valid:
            return 1, self.link_pc
        head = self.head(self.pc) if self.slots == 1 else None
        return (1, (self.pc + head[0]) & PC_MASK) if head else (0, None)

    def comb(self, inputs):
        row = self.request()
        valid, link_pc = self.link()
        if self.d_packet:
            pc, length, bits = self.d_packet
            packet = dict(valid=1, pc=pc, len=length, bits=bits)
        else:
            packet = dict(valid=0, pc=None, len=None, bits=None)
        return dict(d_pkt_o=packet, link_valid_o=valid, link_pc_o=link_pc,
                    pm_req_o=int(row is not None), pm_addr_o=None if row is None else row & ROW_MASK)

    def step(self, inputs):
        if not inputs["rst_n"]:
            self.reset()
            return
        command = command_addresses(inputs["fcmd_i"])
        row = self.request()
        accepted = row if inputs["pm_rdy_i"] else None
        self.ls, self.le = inputs["ls_i"] & ~1, inputs["le_i"]  # IF_ALIGN_ANY
        returned = None
        if inputs["pm_rvalid_i"] and self.in_flight is not None:
            returned = (self.in_flight, inputs["pm_rdata_i"])
        if command["flush"]:
            self.started = True
            self.d_packet = None
            self.pc, self.lc = command["pc"], command["lc"]
            self.slots = command["slots"] if command["jump"] else 0
            self.target = command["target"] if command["jump"] else 0
            self.queue = []
            self.in_flight = None
            self.link_valid = self.stalled = 0
            self.after_jump = command["jump"]
            return
        if not self.started:
            return

        self.after_jump = 0
        free = self.d_packet is None or inputs["iss_i"]
        reuse = True
        if command["jump"]:
            self.slots = command["slots"] - (self.d_packet is not None)
            self.after_jump = 1
            self.link_valid = 0
            self.target, self.lc = command["target"], command["lc"]
            if not self.slots:
                self.link_valid = 1
                self.link_pc = (self.d_packet[0] + self.d_packet[1]) & PC_MASK
                self.pc = self.target
                reuse = False
                self.queue = []
                returned = accepted = None
        elif command["set_lc"]:  # IF_ZOL_NEW: plan the next rows with the new count.
            self.lc = command["lc"]

        head = self.head(self.pc) if reuse else None
        self.stalled = int(not free)
        if free:
            self.d_packet = None
            if head:
                self.d_packet = (self.pc, *head)
                if self.slots == 1:
                    self.link_valid = 1
                    self.link_pc = (self.pc + head[0]) & PC_MASK
                self.pc, self.slots, self.lc = self.advance(self.pc, self.slots, self.lc, head[0])
                head = None
        plan = self.plan(self.pc, self.slots, self.lc, head)
        self.queue = self.keep(plan)
        if returned and len(self.queue) < self.depth and returned[0] == plan[len(self.queue)]:
            self.queue.append(returned)
        self.in_flight = accepted
