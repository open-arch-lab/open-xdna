"""Cycle reference for ct_ctrl. State changes only at the end of a cycle."""

from dataclasses import dataclass


ADDRESS_MASK = (1 << 20) - 1
COUNT_MASK = (1 << 32) - 1
CONTROL = 0x32000
STATUS = 0x32004
PROCESSOR_BUS = 0x32038
LOOP_REGS = {0: "ls", 8: "le", 10: "lc"}


@dataclass
class Packet:
    pc: int
    length: int
    branch: dict
    events: dict
    instr: int
    slot: int


class Model:
    def __init__(self, ports):
        self.ports = ports
        self.params = ports.params
        self.defined = False

    def reset_tile(self):
        # CTRL_RST. The configuration port and event registers survive soft reset.
        self.defined = True
        self.phase = "RESET"
        self.reset_age = 0
        self.first_quiesce = False
        self.enable = self.pbus = 0
        self.reset_request = 1
        self.long_wait = self.core_stall = 0
        self.events = self.ports.zero(self.ports.outputs["cevt_o"])
        self.ack = self.rdata = 0
        self.reset_core()

    def reset_core(self):
        # CTRL_CORE_RST, CTRL_SEQ
        self.started = self.halted = False
        self.drain_cause = self.done_left = None
        self.drained = self.seq = self.pc = 0
        self.zol = dict(ls=0, le=0, lc=1)
        self.pipeline = [None] * 4
        self.slot = self.target = 0
        self.blocked = 0
        self.refetch = False
        self.command = {}

    def running(self):
        # CTRL_RUN, CTRL_PAUSE
        return self.phase == "RUN" and self.enable and self.started and not self.halted

    def advance(self, inputs):
        # CTRL_ISS, CTRL_STEP, CTRL_BUBBLE, CTRL_LINK_HOLD, CTRL_DRAIN
        ready = self.running() and not any(inputs["stall_i"].values())
        e4 = self.pipeline[3]
        wait_link = e4 and e4.branch["link"] and not inputs["link_valid_i"]
        if self.drain_cause:
            return False, bool(ready and self.drained < 11)
        issue = bool(ready and not wait_link and inputs["d_pkt_i"]["valid"]
                     and not self.blocked and not inputs["sys_i"]["err"])
        return issue, issue

    def comb(self, inputs):
        if not self.defined:
            return {}
        issue, step = self.advance(inputs)
        e4 = self.pipeline[3]
        # CTRL_LINK. Write intent stays visible even when the pipeline is held.
        link = dict(we=0, dst=None, data=None, stg=None)
        if e4 and e4.branch["link"] and inputs["link_valid_i"]:
            link = dict(we=1, dst=dict(cls=7, idx=4), data=inputs["link_pc_i"], stg=4)
        cmd = dict(flush=0, jump=0, set_lc=0, pc=None, target=None, slots=None, lc=None)
        cmd.update(self.command)
        return dict(
            pipe_o=dict(step=int(step), iss=int(issue), seq=self.seq),
            fcmd_o=cmd, zol_o=dict(self.zol), lr_wr_o=link,
            # CTRL_RST_OUT, CTRL_EN_OUT, CTRL_HALT
            core_rst_n_o=int(self.phase != "RESET"), quiesce_o=int(self.phase != "RUN"),
            core_enable_o=self.enable, pbus_en_o=self.pbus,
            core_done_o=int(self.halted and self.drain_cause == "DONE"),
            core_error_halt_o=int(self.halted and self.drain_cause == "ERR"),
            long_wait_o=self.long_wait, core_stall_o=self.core_stall,
            cevt_o=self.events, cfg_ack_o=self.ack, cfg_rdata_o=self.rdata,
        )

    def read_register(self, inputs, addr):
        # CTRL_CFG_VAL, CFG_RAZ_WI. Sample before any writes or pipeline updates.
        stall = inputs["stall_i"]
        if addr == STATUS:
            return (stall["pbus"] << 21
                    | int(self.halted and self.drain_cause == "DONE") << 20
                    | int(self.halted and self.drain_cause == "ERR") << 19
                    | stall["mcd"] << 15 | stall["scd"] << 14
                    | stall["ms"] << 12 | stall["ss"] << 10
                    | stall["lock"] << 6 | stall["mem"] << 2
                    | int(self.phase != "RUN") << 1 | int(self.running()))
        if addr in (0x31170, 0x31180):
            name = "cr_i" if addr == 0x31170 else "sr_i"
            return self.ports.pack(self.ports.inputs[name], inputs[name])[0]
        return {
            0x31100: self.pc, 0x31120: inputs["sp_i"], 0x31130: inputs["lr_i"],
            0x31140: self.zol["ls"], 0x31150: self.zol["le"], 0x31160: self.zol["lc"],
            CONTROL: self.reset_request << 1 | self.enable, PROCESSOR_BUS: self.pbus,
        }.get(addr, 0)

    def sample_events(self, inputs, step):
        # CTRL_LONG_WAIT, CTRL_STALL_OUT, CTRL_EVT_RUN, CTRL_EVT_STALL, CTRL_EVT_PKT
        stall = inputs["stall_i"]
        run = bool(self.running())
        self.long_wait = int(any(stall[k] for k in ("lock", "ss", "ms", "scd", "mcd", "lockq", "pbus")))
        self.core_stall = int(run and any(stall.values()))
        event = self.ports.zero(self.ports.outputs["cevt_o"])
        event.update(active=int(run), disabled=int(not run))
        if run:
            event.update(stall_mem=int(bool(stall["mem"])), stall_lock=int(bool(stall["lock"])),
                         stall_strm=stall["ss"] | stall["ms"], stall_casc=stall["scd"] | stall["mcd"])
        e1 = self.pipeline[0]
        if step and e1:
            event.update(instr=e1.instr, iev=e1.events, pm_oor=int(e1.pc >= 0x4000))
        self.events = event

    def keep_fetch(self, packet, old_le):
        # CTRL_ZOL_KEEP. All three inputs to the decision are known at the
        # write edge: next E1 (P), the old LE and the winning new LE.
        if not packet or packet.slot:
            return False
        limit = self.params["FQ_DEPTH"] + 4
        for end in (old_le, self.zol["le"]):
            distance = ((end >> 4) - (packet.pc >> 4)) & 0xffff
            if distance < limit:
                return False
        return True

    def refetch_command(self, packet, loop_end, count):
        # CTRL_ZOL_REFETCH. P is in E1 one cycle after the write, even on a stall.
        if not packet:
            return dict(flush=1, pc=None, lc=None)
        sequential = (packet.pc + packet.length) & ADDRESS_MASK
        if packet.slot == 5:
            return dict(flush=1, pc=self.target, lc=count)
        if packet.slot:
            return dict(flush=1, pc=sequential, jump=1, target=self.target,
                        slots=5 - packet.slot, lc=count)
        return dict(flush=1, pc=self.zol["ls"] if loop_end else sequential, lc=count)

    def advance_pipeline(self, inputs, issue, step):
        # CTRL_CMD_IDLE, CTRL_START
        self.command = {}
        if self.phase == "RUN" and self.enable and not self.started and not self.reset_request:
            self.started = True
            self.command = dict(flush=1, pc=self.params["START_PC"], lc=1)

        e1 = self.pipeline[0]
        # CTRL_ZOL_DEC. Also needed to predict the count for P before it advances.
        loop_end = e1 and e1.pc == self.zol["le"] and self.zol["lc"] != 1
        count = (self.zol["lc"] - int(bool(loop_end))) & COUNT_MASK
        if self.refetch:
            self.command = self.refetch_command(e1, loop_end, count)
            self.refetch = False
        self.blocked = max(0, self.blocked - 1)
        if not step:
            return

        # CTRL_ZOL_WR, PIPE_YOUNGEST. Apply younger writes last.
        writes = {}
        for write in sorted(inputs["wr_i"], key=lambda w: w["stg"], reverse=True):
            dst = write["dst"]
            if write["we"] and dst["cls"] == 7 and dst["idx"] in LOOP_REGS:
                name = LOOP_REGS[dst["idx"]]
                writes[name] = write["data"] & (COUNT_MASK if name == "lc" else ADDRESS_MASK)
        old_le = self.zol["le"]
        self.zol["lc"] = count
        self.zol.update(writes)
        if "lc" in writes:
            # CTRL_ZOL_SET. An overlapping drain flush leaves LC undefined.
            self.command.update(set_lc=1, lc=None if self.command.get("flush") else self.zol["lc"])

        packet = None
        if issue:
            # CTRL_BR_COND, CTRL_BR_TARGET, CTRL_JUMP
            kind = e1.branch["kind"] if e1 else 0
            if kind == 1 or (kind == 2 and not inputs["a_i"]) or (kind == 3 and inputs["a_i"]):
                self.target = (e1.branch["target"], inputs["bp_i"], inputs["lr_i"])[e1.branch["tsel"]]
                self.slot = 1
                self.command.update(jump=1, target=self.target, slots=4, lc=self.zol["lc"])
            else:
                self.slot = self.slot + 1 if 0 < self.slot < 5 else 0
            d = inputs["d_pkt_i"]
            packet = Packet(d["pc"], d["len"], dict(inputs["br_i"]), dict(inputs["iev_i"]),
                            inputs["sys_i"]["evt"], self.slot)
            self.seq = (self.seq + 1) & 15
            self.pc = packet.pc
        self.pipeline = [packet] + self.pipeline[:3]
        if writes and not self.keep_fetch(packet, old_le):
            self.refetch = True
            self.blocked = 2

    def update_phase(self, idle):
        # CTRL_PHASE, CTRL_SOFT_RST. The current request predates this edge's write.
        if self.phase == "RESET":
            self.reset_age += 1
            if self.reset_age >= self.params["CORE_RST_CYCLES"] and not self.reset_request:
                self.phase = "RUN"
        elif self.phase == "RUN":
            if self.reset_request:
                self.phase = "QUIESCE"
                self.first_quiesce = True
        elif self.first_quiesce:
            self.first_quiesce = False
        elif idle:
            self.phase = "RESET"
            self.reset_age = 0
            self.reset_core()

    def step(self, inputs):
        if not inputs["rst_n"]:
            self.reset_tile()
            return
        if not self.defined:
            return

        issue, step = self.advance(inputs)
        self.sample_events(inputs, step)
        # CTRL_CFG_LAT, CFG_ACK, CFG_ONCE, CFG_RDATA
        self.ack = int(inputs["cfg_req_i"] and not self.ack)
        addr = inputs["cfg_addr_i"]
        self.rdata = self.read_register(inputs, addr) if self.ack and not inputs["cfg_we_i"] else 0

        # CTRL_DRAIN, CTRL_HALT, CTRL_DONE, CTRL_ERR. Errors bypass stall and link hold.
        idle = inputs["idle_i"] == 31
        if self.drain_cause:
            if step:
                self.drained += 1
            elif self.running() and self.drained == 11 and idle:
                self.halted = True
        elif issue:
            if self.done_left is not None:
                self.done_left -= 1
                if not self.done_left:
                    self.drain_cause = "DONE"
            elif inputs["sys_i"]["done"]:
                self.done_left = 4
        elif self.running() and inputs["d_pkt_i"]["valid"] and inputs["sys_i"]["err"] and not self.blocked:
            self.drain_cause = "ERR"

        self.advance_pipeline(inputs, issue, step)
        self.update_phase(idle)
        if self.ack and inputs["cfg_we_i"]:
            word = inputs["cfg_wdata_i"]
            if addr == CONTROL:
                self.enable = word & 1
                self.reset_request = word >> 1 & 1
            elif addr == PROCESSOR_BUS:
                self.pbus = word & 1
