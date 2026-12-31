"""Cycle-accurate reference model for the DMA configuration registers."""

CHANNELS = range(4)
CTRL_OFFSETS = (0xE00, 0xE08, 0xE10, 0xE18)
QUEUE_OFFSETS = (0xE04, 0xE0C, 0xE14, 0xE1C)
STATUS_OFFSETS = (0xF00, 0xF04, 0xF10, 0xF14)
COUNT_OFFSETS = (0xF18, 0xF1C)
REGISTERS = {
    offset: (bank, channel)
    for bank, offsets in (
        ("control", CTRL_OFFSETS), ("queue", QUEUE_OFFSETS),
        ("status", STATUS_OFFSETS), ("count", COUNT_OFFSETS),
    )
    for channel, offset in enumerate(offsets)
}


def field(value, lsb, width=1):
    return (value >> lsb) & ((1 << width) - 1)


def channel_bits(values):
    return sum(int(bool(value)) << channel for channel, value in enumerate(values))


class Model:
    def __init__(self, ports):
        self.defined = False
        self._reset()

    def _reset(self):
        self.control = [dict(fot=0, cid=0, comp=0, ooo=0) for _ in CHANNELS]
        self.reset_bit = [0] * len(CHANNELS)
        self.overflow = [0] * len(CHANNELS)
        self.invalid = [0] * len(CHANNELS)
        self.ack = self.rdata = 0
        self.reset_request = self.push = 0
        self.task = None
        self.event_error = self.event_stream = self.event_memory = 0
        self.event_lock = self.event_token = 0

    def comb(self, inputs):
        """Observe the registers without advancing the clock."""
        if not self.defined:
            return {}
        return {
            "cfg_ack_o": self.ack,
            "cfg_rdata_o": self.rdata,
            "ctl_o": [dict(control) for control in self.control],
            "rst_req_o": self.reset_request,
            "tq_push_o": self.push,
            "tq_task_o": self.task,
            # DCFG_ERR: combine the two registered error sources.
            "err_o": channel_bits(ovf or inv for ovf, inv in zip(self.overflow, self.invalid)),
            "evt_err_o": self.event_error,
            "evt_strm_o": self.event_stream,
            "evt_mem_o": self.event_memory,
            "evt_lock_o": self.event_lock,
            "evt_tok_o": self.event_token,
        }

    def _read(self, bank, channel, inputs):
        if bank == "control":
            # DCFG_CTL: pack the saved fields at their software-visible locations.
            control = self.control[channel]
            return (
                control["fot"] << 16 | control["cid"] << 8 | control["comp"] << 4
                | control["ooo"] << 3 | self.reset_bit[channel] << 1
            )
        if bank == "status":
            # DCFG_STAT and DCFG_ERR: use the current status pins and the saved overflow.
            status = inputs["st_i"][channel]
            count = inputs["tq_count_i"][channel]
            return (
                status["cur_bd"] << 24 | (count & 7) << 20
                | int(bool(status["busy"] or count)) << 19 | self.overflow[channel] << 18
                | status["bd_inv"] << 11 | status["tok"] << 5
                | field(inputs["strm_stall_i"], channel) << 4
                | status["lk_rel"] << 3 | status["lk_acq"] << 2 | status["status"]
            )
        if bank == "count":
            # DCFG_COUNT: latch the count on the acceptance cycle.
            return inputs["count_i"][channel]
        # CFG_RAZ_WI: holes and FoT count; queue registers are write-only.
        return 0

    def _write(self, bank, channel, data, overflow):
        if bank == "control":
            # DCFG_RST: only a rising edge of the saved reset bit requests reset.
            reset_bit = field(data, 1)
            if reset_bit and not self.reset_bit[channel]:
                self.reset_request = 1 << channel
                overflow[channel] = 0
            self.reset_bit[channel] = reset_bit
            # DCFG_CTL: FoT and out-of-order fields exist only on S2MM.
            self.control[channel] = {
                "fot": field(data, 16, 2) if channel < 2 else 0,
                "cid": field(data, 8, 8),
                "comp": field(data, 4),
                "ooo": field(data, 3) if channel < 2 else 0,
            }
        elif bank == "queue" and not self.reset_bit[channel]:
            # DCFG_PUSH: transfer the task on the following cycle, regardless of ready.
            self.push = 1 << channel
            self.task = {"token": field(data, 31), "rep": field(data, 16, 8), "bd": field(data, 0, 4)}
        elif bank == "status" and field(data, 18):
            # DCFG_OVF: writing one clears the overflow bit.
            overflow[channel] = 0

    def step(self, inputs):
        """Sample the inputs at the end of this cycle."""
        if not inputs["rst_n"]:
            self._reset()
            self.defined = True
            return

        # DCFG_OVF: overflow is sampled on the push cycle, with ready from that cycle.
        rejected = self.push & ~inputs["tq_ready_i"]
        overflow = [saved | field(rejected, channel) for channel, saved in enumerate(self.overflow)]

        # CFG_ACK, CFG_ONCE: a request on the response cycle is still the old access.
        accepted = inputs["cfg_req_i"] and not self.ack
        self.ack = int(bool(accepted))
        self.reset_request = self.push = 0
        self.task = None
        self.rdata = 0  # CFG_RDATA
        if accepted:
            bank, channel = REGISTERS.get(inputs["cfg_addr_i"] & 0xFFC, (None, None))
            if inputs["cfg_we_i"]:
                self._write(bank, channel, inputs["cfg_wdata_i"], overflow)
            else:
                self.rdata = self._read(bank, channel, inputs)

        status = inputs["st_i"]
        invalid = [entry["bd_inv"] for entry in status]
        # DCFG_EVT_ERR: detect rising edges of each source independently.
        self.event_error = channel_bits(
            (new_inv and not old_inv) or (new_ovf and not old_ovf)
            for new_inv, old_inv, new_ovf, old_ovf in zip(invalid, self.invalid, overflow, self.overflow)
        )
        self.invalid = invalid
        self.overflow = overflow
        # DCFG_EVT: register the stall and wait indicators every cycle.
        self.event_stream = inputs["strm_stall_i"]
        self.event_memory = inputs["mem_stall_i"]
        self.event_lock = channel_bits(entry["lk_acq"] or entry["lk_rel"] for entry in status)
        self.event_token = channel_bits(entry["tok"] for entry in status)
