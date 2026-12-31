"""Cycle model of the core stream interface."""

from dataclasses import dataclass


@dataclass
class Packet:
    read: dict
    write: dict
    read_result: tuple[int, int, int] | None = None  # data, TLAST, success
    sent: bool = False


class Model:
    def __init__(self, ports):
        self.names = ports.names
        self.defined = False
        self.history = (0, 0)
        self._reset_core()

    def _reset_core(self):
        # STRM_RST / PIPE_RST: only tile reset clears the port history.
        self.stages = [None] * 8
        self.quiescing = False

    def _next_read(self):
        # STRM_RD_ORDER: E2 through E7 are the six queue positions.
        for age, packet in reversed(list(enumerate(self.stages[1:7], start=2))):
            if packet and packet.read["valid"] and packet.read_result is None:
                # STRM_RD_NB: the head can prevent younger reads from starting.
                return packet if not packet.read["nb"] or age == 7 else None
        return None

    def _write_output(self, packet, inputs):
        ms = {"tvalid": 0, "tlast": None, "tdata": None}
        if not packet or not packet.write["valid"]:
            return ms, 0  # STRM_WR_IDLE

        control = packet.write
        ready = inputs["ms_ready_i"]
        if control["nb"]:
            valid = inputs["pipe_i"]["step"] and ready  # STRM_WR_NB
        else:
            valid = not packet.sent  # STRM_WR_BLK
        stall = valid and not control["nb"] and not ready  # STRM_WR_STALL
        if not valid:
            return ms, int(stall)  # STRM_VALID

        # STRM_WORD: build the lower 31 bits of a header before inserting parity.
        kind = control["kind"]
        operand = inputs["st_i"]
        stream_id = operand & 0x1f
        if kind == self.names["CT_MS_PH"]:
            core_id = inputs["core_id_i"]
            col = (core_id >> 16) & 0x7f
            row = core_id & 0x1f
            data = (col << 21) | (row << 16) | (control["ptype"] << 12) | stream_id
        elif kind == self.names["CT_MS_CPH"]:
            data = ((stream_id << 24) | (control["op"] << 22)
                    | (control["nw"] << 20) | inputs["cm_i"])
        else:
            data = operand
        if kind != self.names["CT_MS_WORD"]:
            data |= (1 ^ (data.bit_count() & 1)) << 31

        # STRM_LAST: both encodings with the high bit set select r28.
        last = control["last"]
        return {"tvalid": 1, "tlast": inputs["r28_i"] if last >= 2 else last,
                "tdata": data}, int(stall)

    def _read_output(self, packet, word):
        if not packet or not packet.read["valid"]:
            return {"we": 0, "dst": None, "data": None, "stg": None}, 0

        # STRM_RD_WB / STRM_RD_STALL: NB data bypasses in the attempt cycle.
        if packet.read_result is not None:
            data = packet.read_result[0]
        elif packet.read["nb"]:
            data = word["tdata"] if word["tvalid"] else self.history[0]
        else:
            data = None
        stall = packet.read_result is None and not packet.read["nb"]
        return {"we": 1, "dst": {"cls": self.names["CT_RC_R"], "idx": packet.read["dst"]},
                "data": data, "stg": 7}, int(stall)

    def comb(self, inputs):
        """Return the outputs before the edge, without changing state."""
        if not self.defined:
            return {}

        e1, _, e3, _, _, _, e7, e8 = self.stages
        ms, stall_ms = self._write_output(e1, inputs)
        wr, stall_ss = self._read_output(e7, inputs["ss_i"])

        # STRM_SS0: advance the read status alongside the packet into E8.
        ss0 = {"we": 0, "ok": None, "last": None}
        if e8 and e8.read["valid"]:
            _, last, ok = e8.read_result
            ss0 = {"we": 1, "ok": ok, "last": last}
        # STRM_MS0: only NB writes report their outcome in E3.
        ms0 = {"we": 0, "val": None}
        if e3 and e3.write["valid"] and e3.write["nb"]:
            ms0 = {"we": 1, "val": int(e3.sent)}

        # STRM_IDLE: execution/handshake only changes idle after the edge.
        pending_read = any(p and p.read["valid"] and p.read_result is None
                           for p in self.stages[:7])
        pending_write = bool(e1 and e1.write["valid"] and not e1.sent)
        pending_blocking_write = pending_write and not e1.write["nb"]
        idle = not pending_blocking_write and (self.quiescing or not (pending_read or pending_write))

        # STRM_RD_BLK / STRM_RD_READY / STRM_QUIESCE: only the selected read
        # drives ready, and quiesce blocks it one cycle after assertion.
        return {"ss_ready_o": int(not self.quiescing and self._next_read() is not None),
                "ms_o": ms, "wr_o": wr, "ss0_o": ss0, "ms0_o": ms0,
                "stall_ss_o": stall_ss, "stall_ms_o": stall_ms, "idle_o": int(idle)}

    def step(self, inputs):
        """Sample the ports on the edge and advance the packet stages."""
        outputs = self.comb(inputs)
        word = inputs["ss_i"]
        take = outputs.get("ss_ready_o", 0) and word["tvalid"]
        previous_history = self.history
        if take:
            self.history = (word["tdata"], word["tlast"])  # STRM_HIST
        if not inputs["tile_rst_n"]:
            self.history = (0, 0)
            self.defined = True
        if not inputs["rst_n"]:
            self._reset_core()
            return

        read = self._next_read()
        if read and outputs["ss_ready_o"] and (take or read.read["nb"]):
            data, last = (word["tdata"], word["tlast"]) if take else previous_history
            read.read_result = (data, last, int(take))
        if outputs and outputs["ms_o"]["tvalid"] and inputs["ms_ready_i"]:
            self.stages[0].sent = True
        self.quiescing = bool(inputs["quiesce_i"])
        pipe = inputs["pipe_i"]
        if pipe["step"]:
            # PIPE_STEP / PIPE_CTL / PIPE_EMPTY: issue or insert a bubble.
            issued = None
            if pipe["iss"]:
                issued = Packet(dict(inputs["ss_ctl_i"]), dict(inputs["ms_ctl_i"]))
            self.stages = [issued] + self.stages[:7]
