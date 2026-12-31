"""Check the cycle-observable assumptions of ct_stream_if."""


class Environment:
    def __init__(self, ports):
        self.word = ports.names["CT_MS_WORD"]
        self.cph = ports.names["CT_MS_CPH"]
        self.kinds = {self.word, ports.names["CT_MS_PH"], self.cph}
        self.initialized = False
        self.previous = None
        self.seq = 0
        self.e1_write = None
        self.held_ss = None
        self.soft_requested = False
        self.reset_cycles = 0
        self.previous_idle = False

    def check(self, inputs, outputs):
        broken = set()
        core_live = inputs["rst_n"]
        tile_live = inputs["tile_rst_n"]
        quiesce = inputs["quiesce_i"]
        pipe = inputs["pipe_i"]

        # STRM_ENV_RST: the first reset and every tile reset also reset the core.
        if (not tile_live and core_live) or (not self.initialized and not core_live and tile_live):
            broken.add("STRM_ENV_RST")

        # HS_HOLD: core reset does not reset the switch's stream output.
        ss = inputs["ss_i"]
        if tile_live and self.held_ss is not None and ss != self.held_ss:
            broken.add("HS_HOLD")
        self.held_ss = (dict(ss) if self.initialized and tile_live and ss["tvalid"]
                        and not outputs["ss_ready_o"] else None)

        if self.initialized and core_live:
            if ((pipe["step"] and (quiesce or outputs["stall_ss_o"] or outputs["stall_ms_o"]))
                    or (pipe["iss"] and (not pipe["step"] or pipe["seq"] != self.seq))):
                broken.add("PIPE_ENV_STEP")

            if pipe["iss"]:
                write = inputs["ms_ctl_i"]
                # PIPE_ENV_CTL / DEC_STREAM: all dst encodings are available for
                # each kind. Fields of inactive slots and unused fields are free.
                if write["valid"] and write["kind"] not in self.kinds:
                    broken.add("PIPE_ENV_CTL")

            if (self.previous["rst_n"] and not self.previous["pipe_i"]["step"]
                    and self.e1_write is not None):
                operands = ["st_i"]
                if self.e1_write["kind"] == self.cph:
                    operands.append("cm_i")
                if self.e1_write["last"] >= 2:
                    operands.append("r28_i")
                if any(inputs[name] != self.previous[name] for name in operands):
                    broken.add("PIPE_ENV_OPND")

        # PIPE_ENV_QUIESCE: a request begins outside reset and stays high through
        # at least four reset beats. A tile reset may interrupt the idle wait.
        if self.soft_requested:
            if not quiesce:
                if not core_live or self.reset_cycles < 4:
                    broken.add("PIPE_ENV_QUIESCE")
                self.soft_requested = False
                self.reset_cycles = 0
            if not core_live:
                self.reset_cycles += 1
        elif core_live and quiesce:
            self.soft_requested = True
            self.reset_cycles = 0
        if (self.initialized and not core_live and self.previous["rst_n"]
                and tile_live and not self.previous_idle):
            broken.add("PIPE_ENV_QUIESCE")

        if not core_live:
            self.seq = 0
            self.e1_write = None
        elif pipe["step"]:
            ctl = inputs["ms_ctl_i"]
            self.e1_write = dict(ctl) if pipe["iss"] and ctl["valid"] else None
            if pipe["iss"]:
                self.seq = (self.seq + 1) & 0xf

        # STRM_ENV_READY and HS_NO_WAIT concern causality. The switch stimulus
        # derives ready from registered occupancy and offers data without ready.
        self.previous = inputs
        self.previous_idle = bool(outputs["idle_o"])
        self.initialized |= not (core_live or tile_live)
        return broken
