"""Cycle-accurate reference model for oxd_perf."""


class PerfModel:
    def __init__(self, num_cnt=4, num_evt=128):
        self.num_cnt = num_cnt
        self.num_evt = num_evt
        self.start = [0] * num_cnt
        self.stop = [0] * num_cnt
        self.clear = [0] * num_cnt
        self.count = [0] * num_cnt
        self.compare = [0] * num_cnt
        self.run = [0] * num_cnt
        self.match = 0
        self.ack = 0
        self.rdata = 0
        self.read_response = False
        self.pending = False
        self.poison = False
        self.initialized = False
        self.saved_access = None

    @staticmethod
    def _field(value, lo):
        return (int(value) >> lo) & 0x7f

    def _read(self, addr):
        addr &= 0xff
        if addr == 0:
            value = self.start[0] | (self.stop[0] << 8)
            if self.num_cnt > 1:
                value |= self.start[1] << 16 | self.stop[1] << 24
            return value
        if addr == 4 and self.num_cnt > 2:
            return (self.start[2] | (self.stop[2] << 8)
                    | (self.start[3] << 16) | (self.stop[3] << 24))
        if addr == 8:
            return sum(value << (8 * n) for n, value in enumerate(self.clear))
        if 0x20 <= addr < 0x20 + 4 * self.num_cnt and (addr - 0x20) % 4 == 0:
            return self.count[(addr - 0x20) // 4]
        if 0x80 <= addr < 0x80 + 4 * self.num_cnt and (addr - 0x80) % 4 == 0:
            return self.compare[(addr - 0x80) // 4]
        return 0

    def comb(self, inputs):
        if self.poison or not self.initialized:
            return {"match_o": None, "cfg_ack_o": None, "cfg_rdata_o": None}
        return {"match_o": self.match, "cfg_ack_o": self.ack,
                "cfg_rdata_o": self.rdata if self.ack and self.read_response else 0}

    def step(self, inputs):
        rst = int(inputs["rst_n"])
        events = int(inputs["evt_i"])
        req = int(inputs["cfg_req_i"])
        we = int(inputs["cfg_we_i"])
        addr = int(inputs["cfg_addr_i"]) & 0xff
        data = int(inputs["cfg_wdata_i"]) & 0xffffffff
        self.match = 0
        if not rst:
            self.start = [0] * self.num_cnt
            self.stop = [0] * self.num_cnt
            self.clear = [0] * self.num_cnt
            self.count = [0] * self.num_cnt
            self.compare = [0] * self.num_cnt
            self.run = [0] * self.num_cnt
            self.pending = False
            self.ack = 0
            self.rdata = 0
            self.read_response = False
            self.saved_access = None
            self.poison = False
            self.initialized = True
            return
        if self.poison:
            return
        access = (we, int(inputs["cfg_addr_i"]), int(inputs["cfg_wdata_i"]))
        violation = bool(events & 1)
        if req and int(inputs["cfg_addr_i"]) & 3:
            violation = True
        if self.pending and (not req or access != self.saved_access):
            violation = True
        accepted = bool(req and not self.pending and not self.ack)
        read_access = accepted and not we
        read_value = self._read(addr) if read_access else 0
        selection_write = accepted and we and addr in (0, 4)
        counter_write = (accepted and we and 0x20 <= addr < 0x20 + 4 * self.num_cnt
                         and (addr - 0x20) % 4 == 0)
        cmp_write = (accepted and we and 0x80 <= addr < 0x80 + 4 * self.num_cnt
                     and (addr - 0x80) % 4 == 0)
        clear_events = [bool((events >> self.clear[n]) & 1) for n in range(self.num_cnt)]
        old_counts = list(self.count)
        old_runs = list(self.run)
        for n in range(self.num_cnt):
            # PERF_COUNT priority, with one explicit branch per table row.
            if counter_write and (addr - 0x20) // 4 == n:
                self.count[n] = data
            elif clear_events[n]:
                self.count[n] = 0
            else:
                same = self.start[n] == self.stop[n]
                inc = bool((events >> self.start[n]) & 1) if same else bool(old_runs[n])
                if inc:
                    self.count[n] = (old_counts[n] + 1) & 0xffffffff
                    if self.count[n] == self.compare[n]:
                        self.match |= 1 << n
                else:
                    self.count[n] = old_counts[n]
            # PERF_RUN priority, with management register ownership explicit.
            if selection_write and ((addr == 0 and n < 2) or (addr == 4 and n >= 2)):
                self.run[n] = 0
            elif self.start[n] == self.stop[n]:
                self.run[n] = 0
            elif (events >> self.stop[n]) & 1:
                self.run[n] = 0
            elif (events >> self.start[n]) & 1:
                self.run[n] = 1
            else:
                self.run[n] = old_runs[n]
        if selection_write and addr == 0:
            self.start[0], self.stop[0] = self._field(data, 0), self._field(data, 8)
            if self.num_cnt > 1:
                self.start[1], self.stop[1] = self._field(data, 16), self._field(data, 24)
        elif selection_write and addr == 4 and self.num_cnt > 2:
            self.start[2], self.stop[2] = self._field(data, 0), self._field(data, 8)
            self.start[3], self.stop[3] = self._field(data, 16), self._field(data, 24)
        elif accepted and we and addr == 8:
            for n in range(self.num_cnt):
                self.clear[n] = self._field(data, n * 8)
        if cmp_write:
            self.compare[(addr - 0x80) // 4] = data
        self.ack = int(accepted)
        self.pending = accepted
        self.saved_access = access if accepted else self.saved_access
        self.rdata = read_value
        self.read_response = read_access
        if violation:
            self.poison = True
