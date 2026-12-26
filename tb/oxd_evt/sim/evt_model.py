"""Cycle-accurate reference model for the oxd_evt event block."""


class EvtModel:
    def __init__(self, num_evt=128, user_base=124):
        self.num_evt = num_evt
        self.user_base = user_base
        self.mask = (1 << num_evt) - 1
        self.timer = 0
        self.trig = 0
        self.rst_evt = 0
        self.sticky = 0
        self.evt = 0
        self.shadow = 0
        self.pending = False
        self.pending_fields = None
        self.pending_rdata = 0
        self.defined = False
        self.bad = False

    def _ordinary_mask(self):
        mask = self.mask
        for event in (0, 1, 3, 4):
            if event < self.num_evt:
                mask &= ~(1 << event)
        for event in range(self.user_base, self.user_base + 4):
            if event < self.num_evt:
                mask &= ~(1 << event)
        return mask

    def _is_user_event(self, event):
        return self.user_base <= event < self.user_base + 4

    def _accepted(self, inputs):
        return bool(inputs["rst_n"] and inputs["cfg_req_i"] and not self.pending)

    def _address(self, inputs):
        return int(inputs["cfg_addr_i"]) & 0xFFF

    def _read_value(self, inputs):
        address = self._address(inputs)
        if address == 0:
            return self.rst_evt << 8
        if address == 0xF0:
            return self.trig & 0xFFFFFFFF
        if address == 0xF4:
            return (self.trig >> 32) & 0xFFFFFFFF
        if address == 0xF8:
            return self.timer & 0xFFFFFFFF
        if address == 0xFC:
            return self.shadow & 0xFFFFFFFFFFFFFFFF
        if 0x200 <= address < 0x210 and address % 4 == 0:
            word = (address - 0x200) // 4
            return (self.sticky >> (word * 32)) & 0xFFFFFFFF
        return 0

    def _clear_mask(self, inputs):
        if not self._accepted(inputs) or not inputs["cfg_we_i"]:
            return 0
        address = self._address(inputs)
        if 0x200 <= address < 0x210 and address % 4 == 0:
            word = (address - 0x200) // 4
            return (int(inputs["cfg_wdata_i"]) & 0xFFFFFFFF) << (word * 32)
        return 0

    def _generate(self, inputs):
        if not self._accepted(inputs) or not inputs["cfg_we_i"]:
            return 0
        if self._address(inputs) != 8:
            return 0
        event = int(inputs["cfg_wdata_i"]) & 0xFF
        if self._is_user_event(event):
            return 1 << event
        return 0

    def _next_events(self, inputs):
        event = 1 << 1
        event |= int(inputs["src_i"]) & self._ordinary_mask()
        if self.trig != 0 and self.timer == self.trig:
            event |= 1 << 4
        event |= self._generate(inputs)
        return event & self.mask

    def _violation(self, inputs):
        if not inputs["rst_n"]:
            return False
        address = int(inputs["cfg_addr_i"])
        if inputs["cfg_req_i"] and address & 3:
            return True
        if self.pending:
            fields = (int(inputs["cfg_req_i"]), int(inputs["cfg_we_i"]),
                      int(inputs["cfg_addr_i"]), int(inputs["cfg_wdata_i"]))
            return fields != self.pending_fields
        return False

    def comb(self, inputs):
        if not self.defined or self.bad:
            return {"evt_o": None, "timer_o": None,
                    "cfg_ack_o": None, "cfg_rdata_o": None}
        return {
            "evt_o": self.evt,
            "timer_o": self.timer,
            "cfg_ack_o": int(self.pending),
            "cfg_rdata_o": self.pending_rdata if self.pending else 0,
        }

    def step(self, inputs):
        if not inputs["rst_n"]:
            self.timer = 0
            self.trig = 0
            self.rst_evt = 0
            self.sticky = 0
            self.evt = 1 << 1
            self.shadow = 0
            self.pending = False
            self.pending_fields = None
            self.pending_rdata = 0
            self.defined = True
            self.bad = False
            return
        if not self.defined:
            return

        violation = self._violation(inputs)
        accepted = self._accepted(inputs)
        old_timer = self.timer
        old_evt = self.evt
        write = bool(accepted and inputs["cfg_we_i"])
        address = self._address(inputs)
        data = int(inputs["cfg_wdata_i"]) & 0xFFFFFFFF
        read = bool(accepted and not inputs["cfg_we_i"])
        read_value = self._read_value(inputs) if read else 0
        clear = self._clear_mask(inputs)
        timer_control_reset = bool(write and address == 0 and data & (1 << 31))
        event_clear = bool(self.rst_evt and self.rst_evt < self.num_evt and
                           (self.evt >> self.rst_evt) & 1)

        next_evt = self._next_events(inputs)
        self.evt = next_evt
        self.sticky = (old_evt | (self.sticky & ~clear)) & self.mask
        if timer_control_reset or event_clear:
            self.timer = 0
        else:
            self.timer = (self.timer + 1) & ((1 << 64) - 1)
        if inputs.get("timer_set") is not None:
            self.timer = int(inputs["timer_set"]) & ((1 << 64) - 1)

        if write and address == 0:
            self.rst_evt = (data >> 8) & 0xFF
        elif write and address == 0xF0:
            self.trig = (self.trig & 0xFFFFFFFF00000000) | data
        elif write and address == 0xF4:
            self.trig = (self.trig & 0xFFFFFFFF) | (data << 32)
        if read and address == 0xF8:
            self.shadow = (old_timer & 0xFFFFFFFF00000000) >> 32

        self.pending = False
        self.pending_fields = None
        self.pending_rdata = 0
        if accepted:
            self.pending = True
            self.pending_fields = (1, int(inputs["cfg_we_i"]),
                                   int(inputs["cfg_addr_i"]), data)
            self.pending_rdata = read_value

        if violation:
            self.bad = True
