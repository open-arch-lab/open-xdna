"""Functional coverage derived from sampled port histories."""

from ct_ctrl_stimulus import CONTROL, PBUS, STATUS, STALL_FIELD, cfg_address, zol_writes


PHASES = ("RESET", "RUN", "QUIESCE")
REGISTERS = (0x31100, 0x31120, 0x31130, 0x31140, 0x31150, 0x31160,
             0x31170, 0x31180, CONTROL, STATUS, PBUS)
HOLES = tuple(addr for addr in range(0x30000, 0x33000, 4)
              if cfg_address(addr) and addr not in REGISTERS
              and (not cfg_address(addr - 4) or addr - 4 in REGISTERS))
BOUNDS = (0x30000, 0x314fc, 0x31600, 0x32ffc)
STALL_BITS = tuple((field, bit) for field, width in STALL_FIELD for bit in range(width))
LONG = ("lock", "ss", "ms", "scd", "mcd", "lockq", "pbus")
EVENTS = ("call", "ret", "vec", "load", "store", "sget", "sput", "cget", "cput", "acq", "rel")
STATUS_FIELDS = {"run": 0, "reset": 1, "mem": 2, "lock": 6, "ss": 10, "ms": 12,
                 "scd": 14, "mcd": 15, "err": 19, "done": 20, "pbus": 21}
PAUSE_CASES = ("branch_e1", "jump_command", "refetch_write", "refetch_before", "refetch_command",
               "stall", "stall_release", *(f"drain_{index}" for index in range(12)))

BINS = {
    "CTRL_ENV_FETCH_1": (),
    "CTRL_ENV_FETCH_2": (),
    "CTRL_ENV_FETCH_3": (),
    "CTRL_ENV_DEC_1": ("none", "err", "done", "multiple_events",
                       *(f"br_{kind}_{link}_{source}" for kind, link, source in (
                           (1, 0, 0), (1, 1, 0), (2, 0, 0), (3, 0, 0),
                           (1, 0, 1), (1, 1, 1), (3, 0, 1), (1, 0, 2))),
                       *(f"len_{length}" for length in range(2, 17, 2)),
                       *(f"evt_{index}" for index in range(4)), *EVENTS),
    "CTRL_ENV_OPND_1": (),
    "CTRL_ENV_STALL_1": tuple(f"{field}_{bit}" for field, bit in STALL_BITS),
    "CTRL_ENV_STALL_2": (),
    "CTRL_ENV_IDLE_1": tuple(str(n) for n in range(5)),
    "CTRL_RUN_1": ("phase", "enable", "started", "halted"),
    "CTRL_PHASE_1": PHASES,
    "CTRL_PHASE_2": ("held", "late_release"),
    "CTRL_PHASE_3": ("prompt", "wait"),
    "CTRL_RST_OUT_1": PHASES,
    "CTRL_SOFT_RST_1": ("one_between", "several_between"),
    "CTRL_SOFT_RST_2": ("running", "halted", "paused"),
    "CTRL_SOFT_RST_3": (),
    "CTRL_START_1": (),
    "CTRL_START_2": (),
    "CTRL_START_3": (),
    "CTRL_PAUSE_1": PAUSE_CASES,
    "CTRL_ISS_1": ("run", "stall", "link", "valid", "refetch", "drain", "err"),
    "CTRL_STEP_1": ("stalled", "advancing"),
    "CTRL_BUBBLE_1": ("one", "many"),
    "CTRL_SEQ_1": (),
    "CTRL_SEQ_2": (),
    "CTRL_SEQ_3": (),
    "CTRL_BR_COND_1": ("always", "z_taken", "z_rejected", "nz_taken", "nz_rejected"),
    "CTRL_BR_COND_2": (),
    "CTRL_BR_TARGET_1": ("imm", "p", "lr"),
    "CTRL_JUMP_1": (),
    "CTRL_JUMP_2": (),
    "CTRL_JUMP_3": (),
    "CTRL_LINK_1": ("direct", "indirect"),
    "CTRL_LINK_2": (),
    "CTRL_LINK_HOLD_1": ("early_for_advance", "on_e4_entry", "late"),
    "CTRL_LINK_HOLD_2": (),
    "CTRL_ZOL_WR_1": ("0_10", "1_10", "2_0", "2_8", "2_10"),
    "CTRL_ZOL_WR_2": (),
    "CTRL_ZOL_DEC_1": ("zero", "one", "two", "large"),
    "CTRL_ZOL_DEC_2": (),
    "CTRL_ZOL_DEC_3": (),
    "CTRL_ZOL_REFETCH_1": ("empty", "last_slot", "slot", "loop", "sequential"),
    "CTRL_ZOL_REFETCH_2": tuple(str(n) for n in range(1, 6)),
    "CTRL_ZOL_REFETCH_3": (),
    "CTRL_ZOL_REFETCH_4": ("two", "three"),
    "CTRL_ZOL_REFETCH_5": ("before", "command", "both"),
    "CTRL_ZOL_REFETCH_6": (),
    "CTRL_CMD_IDLE_1": ("RESET", "RUN", "QUIESCE", "before_refetch", "after_refetch"),
    "CTRL_DONE_1": ("branch", "loop", "done"),
    "CTRL_DONE_2": (),
    "CTRL_ERR_1": (),
    "CTRL_ERR_2": (),
    "CTRL_ERR_3": tuple(str(n) for n in range(1, 5)),
    "CTRL_ERR_4": (),
    "CTRL_DRAIN_1": tuple(str(n) for n in range(11)),
    "CTRL_HALT_1": ("early_idle", "late_idle"),
    "CTRL_HALT_2": ("done", "err"),
    "CTRL_LONG_WAIT_1": LONG,
    "CTRL_LONG_WAIT_2": ("mem", "vec"),
    "CTRL_EVT_STALL_1": ("mem", "lock", "ss", "ms", "scd", "mcd"),
    "CTRL_EVT_STALL_2": (),
    "CTRL_EVT_RUN_1": ("start", "pause", "halt"),
    "CTRL_EVT_PKT_1": (),
    "CTRL_EVT_PKT_2": (*(f"evt_{n}" for n in range(4)), *EVENTS),
    "CTRL_EVT_PKT_3": ("3ffe", "4000"),
    "CTRL_STALL_OUT_1": ("stalled", "clear", "stopped"),
    "CTRL_EN_OUT_1": ("enable_0", "enable_1", "pbus_0", "pbus_1"),
    "CTRL_CFG_LAT_1": (),
    "CTRL_CFG_VAL_1": (*(f"{addr:05x}" for addr in REGISTERS), *STATUS_FIELDS),
    "CTRL_CFG_VAL_2": (),
    "CTRL_RST_1": PHASES,
    "CTRL_RST_1_stage": tuple(str(n) for n in range(1, 12)),
    "CTRL_STEP_1_stall_stage": tuple(str(n) for n in range(1, 12)),
    "CTRL_CORE_RST_1": (),
    "CFG_ENV_HOLD_1": ("accept", "ack"),
    "CFG_ENV_HOLD_2": (),
    "CFG_ENV_ADDR_1": tuple(f"{addr:05x}" for addr in BOUNDS),
    "CFG_ACK_1": (),
    "CFG_ACK_3": (),
    "CFG_ONCE_1": ("new", "same"),
    "CFG_ONCE_2": (),
    "CFG_ONCE_3": (),
    "CFG_RDATA_1": (),
    "CFG_RDATA_2": (),
    "CFG_RDATA_3": (),
    "CFG_RAZ_WI_1": tuple(f"{addr:05x}_{verb}" for addr in HOLES for verb in ("read", "write")),
    "CFG_RAZ_WI_2": ("control", "pbus"),
}

EXCLUDED = {
    "CFG_ACK_2": "CTRL_CFG_LAT fixes the response to t+1, leaving no extra waiting cycle.",
}

POINTS = [f"{name}_{suffix}" if suffix else name
          for name, suffixes in BINS.items() for suffix in suffixes or ("",)]


def phase(o):
    return "RESET" if not o["core_rst_n_o"] else "QUIESCE" if o["quiesce_o"] else "RUN"


def observe_packet(x, hit):
    d, branch, system, events = (x[name] for name in ("d_pkt_i", "br_i", "sys_i", "iev_i"))
    hit(f"CTRL_ENV_DEC_1_len_{d['len']}")
    name = f"br_{branch['kind']}_{branch['link']}_{branch['tsel']}" if branch["kind"] else "none"
    hit(f"CTRL_ENV_DEC_1_{name}")
    for name in ("err", "done"):
        if system[name]:
            hit(f"CTRL_ENV_DEC_1_{name}")
    for index in range(4):
        if system["evt"] >> index & 1:
            hit(f"CTRL_ENV_DEC_1_evt_{index}")
    for name, active in events.items():
        if active:
            hit(f"CTRL_ENV_DEC_1_{name}")
    if sum(events.values()) > 1:
        hit("CTRL_ENV_DEC_1_multiple_events")


class Configuration:
    def __init__(self):
        self.pending = self.completed = None
        self.idle = 0
        self.debug_reads = set()
        self.wrote_all = set()
        self.wrote_hole = set()

    def sample(self, t, x, o, paused, hit):
        request = (x["cfg_we_i"], x["cfg_addr_i"], x["cfg_wdata_i"])
        active = x["rst_n"] and x["cfg_req_i"]
        if not paused:
            self.debug_reads.clear()
        if active and request[1] in BOUNDS:
            hit(f"CFG_ENV_ADDR_1_{request[1]:05x}")
        if o["cfg_ack_o"] and self.pending:
            accepted, tx, at_accept = self.pending
            we, address, data = tx
            self.completed = (t, tx)
            self.pending = None
            self.idle = 0
            if t == accepted + 1:
                hit("CFG_ACK_1")
            if active and tx == request:
                hit("CFG_ENV_HOLD_1_ack")
            if not x["rst_n"]:
                if not x["cfg_req_i"]:
                    hit("CFG_ENV_HOLD_2")
                hit("CFG_ACK_3")
                if not we:
                    hit("CFG_RDATA_3")
            if we and o["cfg_rdata_o"] == 0:
                hit("CFG_RDATA_2")
            if not we and o["cfg_rdata_o"]:
                hit("CFG_RDATA_1")
            if address in HOLES and o["cfg_rdata_o"] == 0:
                if we:
                    self.wrote_hole.add(address)
                else:
                    hit(f"CFG_RAZ_WI_1_{address:05x}_read")
                    if address in self.wrote_hole:
                        hit(f"CFG_RAZ_WI_1_{address:05x}_write")
            if not we and address in REGISTERS:
                hit(f"CTRL_CFG_VAL_1_{address:05x}")
                if address == STATUS:
                    for field, shift in STATUS_FIELDS.items():
                        mask = 15 if field in ("mem", "lock") else 1
                        if o["cfg_rdata_o"] >> shift & mask:
                            hit(f"CTRL_CFG_VAL_1_{field}")
                if paused and at_accept:
                    self.debug_reads.add(address)
                    if set(REGISTERS) <= self.debug_reads:
                        hit("CTRL_CFG_VAL_2")
                if address in self.wrote_all:
                    hit(f"CFG_RAZ_WI_2_{'control' if address == CONTROL else 'pbus'}")
                    self.wrote_all.remove(address)
            if we and address in (CONTROL, PBUS):
                if data == 0xffffffff:
                    self.wrote_all.add(address)
                field = "enable" if address == CONTROL else "pbus"
                if o["core_enable_o" if address == CONTROL else "pbus_en_o"] == data & 1:
                    hit(f"CTRL_EN_OUT_1_{field}_{data & 1}")
            return (we, address, data)
        if not x["rst_n"]:
            if self.completed and t == self.completed[0] + 1 and x["cfg_req_i"] and self.completed[1] == request:
                hit("CFG_ONCE_2")
            self.pending = self.completed = None
            self.wrote_all.clear()
            self.wrote_hole.clear()
        elif active and not o["cfg_ack_o"] and not self.pending:
            if self.completed and self.completed[0] == t - 1:
                _, (we, address, _) = self.completed
                if we and not request[0] and request[1] == address:
                    hit("CTRL_CFG_LAT_1")
                hit(f"CFG_ONCE_1_{'same' if request == self.completed[1] else 'new'}")
            self.pending = (t, request, paused)
            hit("CFG_ENV_HOLD_1_accept")
        elif self.completed and not active and not o["cfg_ack_o"]:
            self.idle += 1
            if self.idle >= 2:
                hit("CFG_ONCE_3")
        return None


def sample(cycles, hit):
    """Collect coverage using input/output history, without stimulus labels or model state."""
    history = Pipeline(hit)
    cfg = Configuration()
    for cycle in cycles:
        x, o, t = cycle["in"], cycle["out"], cycle["index"]
        state = phase(o)
        paused = state == "RUN" and history.started and not history.halted and not o["core_enable_o"]
        response = cfg.sample(t, x, o, paused, hit) if history.defined else None
        history.sample(t, x, o, state, response)


class Pipeline:
    def __init__(self, hit):
        self.hit = hit
        self.defined = False
        self.previous = None
        self.started = self.halted = False
        self.first_after_soft = False
        self.first_pc = None
        self.program_before_soft = None
        self.soft_write = None
        self.soft_clear = None
        self.release = None
        self.released_disabled = False
        self.enabled_in_reset = False
        self.launch_cycle = None
        self.phase_age = 0
        self.stages = [None] * 11
        self.seq = 0
        self.slot = 0
        self.last_branch = None
        self.branch_line = None
        self.crossed_line = False
        self.e1_hold = self.e4_wait = 0
        self.e4 = None
        self.tail = 0
        self.draining = False
        self.drain_steps = self.drain_wait = 0
        self.idle_drain = 0
        self.drain_seq = None
        self.done_tail_features = set()
        self.error_features = set()
        self.blocked_error = None
        self.refetch = None
        self.writes_in_row = 0
        self.previous_lc_write = False
        self.pause_cases = set()
        self.issue_run = self.gap = 0
        self.previous_packet_event = None
        self.isolated_event = None
        self.stalled_writer = None
        self.reset_pending = None

    def sample(self, t, x, o, state, response):
        hit = self.hit
        previous = self.previous
        self.previous = (x, o, state)
        if not self.defined:
            self.defined = not x["rst_n"]
            return
        px, po, old_state = previous
        pipe, cmd, d, zol = (o["pipe_o"], o["fcmd_o"], x["d_pkt_i"], o["zol_o"])
        issue, step = pipe["iss"], pipe["step"]
        live = x["rst_n"]
        waiting = any(x["stall_i"].values())
        halted = bool(o["core_done_o"] or o["core_error_halt_o"])
        if self.reset_pending and px["rst_n"] == 0 and state == "RESET" and pipe["seq"] == 0:
            old_phase, populated = self.reset_pending
            hit(f"CTRL_RST_1_{old_phase}")
            for k in populated:
                hit(f"CTRL_RST_1_stage_{k}")
            self.reset_pending = None
        hit(f"CTRL_RST_OUT_1_{state}")
        if not live:
            if px["rst_n"]:
                saved = (state, [n for n, packet in enumerate(self.stages, 1) if packet])
            else:
                saved = None
            self.__init__(hit)
            self.defined, self.previous, self.reset_pending = True, (x, o, state), saved
            return

        if state != old_state:
            hit(f"CTRL_PHASE_1_{old_state}")
            if old_state == "QUIESCE":
                if self.phase_age == 2:
                    hit("CTRL_PHASE_3_prompt")
                elif self.phase_age >= 6:
                    hit("CTRL_PHASE_3_wait")
                self.first_after_soft = True
            self.phase_age = 0
        self.phase_age += 1
        if state == "RESET":
            if self.phase_age >= 7 and not self.release:
                hit("CTRL_PHASE_2_held")
            if self.first_after_soft:
                hit("CTRL_CORE_RST_1")
            self.started = False
            self.stages = [None] * 11
            self.seq = self.slot = self.tail = 0
            self.last_branch = self.refetch = self.drain_seq = None
            self.draining = False
            self.drain_steps = self.drain_wait = 0
            self.pause_cases.clear()
        if state == "RUN" and old_state == "RESET" and self.release and t == self.release[0] + 1:
            hit("CTRL_PHASE_2_late_release")

        first, fourth = self.stages[0], self.stages[3]
        e1 = first[0] if first else None
        active = state == "RUN" and self.started and o["core_enable_o"] and not halted
        if self.started and o["core_enable_o"] and not halted and state != "RUN":
            hit("CTRL_RUN_1_phase")
        if self.started and not o["core_enable_o"] and not halted and state == "RUN":
            hit("CTRL_RUN_1_enable")
        if not self.started and o["core_enable_o"] and state == "RUN":
            hit("CTRL_RUN_1_started")
        if self.started and o["core_enable_o"] and halted and state == "RUN":
            hit("CTRL_RUN_1_halted")

        if response and response[0] and response[1] == CONTROL:
            data = response[2]
            if data & 2:
                if state == "RESET" and data & 1:
                    self.enabled_in_reset = True
                if state == "RUN":
                    cause = "halted" if halted else "running" if po["core_enable_o"] else "paused"
                    self.soft_write = t, cause
                    self.program_before_soft = self.first_pc
                self.release = None
            elif self.soft_write:
                self.soft_clear = t - self.soft_write[0]
                self.release = (t, data, state)
            elif self.release is None or not self.release[1] & 1:
                self.release = (t, data, state)
                if data == 0 and state == "RESET":
                    self.released_disabled = True
        if cmd["flush"] and not self.started and state == "RUN":
            self.started = True
            self.launch_cycle = t
            if self.release:
                released, data, original = self.release
                if data == 1 and t > released and original == "RESET":
                    if not self.first_after_soft:
                        hit("CTRL_START_1")
                if self.enabled_in_reset:
                    hit("CTRL_START_3")
                    self.enabled_in_reset = False
                if self.released_disabled:
                    hit("CTRL_START_2")
                    self.released_disabled = False
            if self.first_after_soft and self.soft_write:
                hit(f"CTRL_SOFT_RST_2_{self.soft_write[1]}")
                if self.soft_clear == 2:
                    hit("CTRL_SOFT_RST_1_one_between")
                elif self.soft_clear and self.soft_clear >= 3:
                    hit("CTRL_SOFT_RST_1_several_between")
                self.soft_clear = self.soft_write = None

        if issue:
            self.issue_run += 1
            if self.issue_run >= 8:
                hit("CTRL_ENV_FETCH_1")
            if self.gap and not cmd["flush"]:
                if self.seq:
                    hit("CTRL_ENV_FETCH_2")
                hit(f"CTRL_BUBBLE_1_{'one' if self.gap == 1 else 'many'}")
            self.gap = 0
            if self.first_after_soft:
                if pipe["seq"] == 0:
                    hit("CTRL_SEQ_3")
                if self.program_before_soft == (d["pc"], d["bits"]):
                    hit("CTRL_SOFT_RST_3")
                self.first_after_soft = False
            if self.seq == 0:
                self.first_pc = d["pc"], d["bits"]
            if self.seq and self.seq % 16 == 0 and pipe["seq"] == 0:
                hit("CTRL_SEQ_1")
        else:
            self.issue_run = 0
            self.gap = self.gap + 1 if active and not d["valid"] and not self.draining and not cmd["flush"] else 0
        if d["valid"]:
            observe_packet(x, hit)

        if fourth is not self.e4:
            self.e4_wait = 0
            self.e4 = fourth
        call = fourth and fourth[0]["br_i"]["link"]
        if call and not x["link_valid_i"] and not self.draining and active:
            self.e4_wait += 1
        if call and x["link_valid_i"] and o["lr_wr_o"]["we"]:
            hit(f"CTRL_LINK_1_{'direct' if fourth[0]['br_i']['tsel'] == 0 else 'indirect'}")
            if self.crossed_line:
                hit("CTRL_LINK_2")
            if self.e4_wait:
                hit("CTRL_LINK_HOLD_1_late")
                if self.e4_wait >= 2:
                    hit("CTRL_ENV_FETCH_3")
            elif pipe["step"] and not po["lr_wr_o"]["we"]:
                hit("CTRL_LINK_HOLD_1_on_e4_entry")
            elif pipe["step"] and po["lr_wr_o"]["we"]:
                hit("CTRL_LINK_HOLD_1_early_for_advance")
        if call and not x["link_valid_i"] and self.draining and step and not o["lr_wr_o"]["we"]:
            hit("CTRL_LINK_HOLD_2")

        refetch_age = t - self.refetch[0] if self.refetch else 0
        blockers = dict(run=not active, stall=waiting,
                        link=bool(call and not x["link_valid_i"] and not self.draining),
                        valid=not d["valid"], refetch=refetch_age in (1, 2),
                        drain=self.draining, err=bool(x["sys_i"]["err"] and d["valid"]))
        if not issue and sum(blockers.values()) == 1:
            hit(f"CTRL_ISS_1_{next(name for name, blocks in blockers.items() if blocks)}")

        branch = e1["br_i"] if e1 else None
        candidate = branch and branch["kind"]
        w = list(zol_writes(x)) if e1 else []
        loop = e1 and e1["d_pkt_i"]["pc"] == zol["le"]
        if self.started and state == "RUN" and not o["core_enable_o"] and not halted:
            if candidate:
                self.pause_cases.add("branch_e1")
            if cmd["jump"] and not cmd["flush"]:
                self.pause_cases.add("jump_command")
            if w:
                self.pause_cases.add("refetch_write")
            if refetch_age == 1:
                self.pause_cases.add("refetch_before")
            if refetch_age == 2:
                self.pause_cases.add("refetch_command")
            if waiting:
                self.pause_cases.add("stall")
            if any(px["stall_i"].values()) and not waiting:
                self.pause_cases.add("stall_release")
            if self.draining:
                self.pause_cases.add(f"drain_{self.drain_steps}")
        if (step or halted) and self.pause_cases:
            for case in self.pause_cases:
                hit(f"CTRL_PAUSE_1_{case}")
            self.pause_cases.clear()

        if not step and e1 and waiting:
            self.e1_hold += 1
            if (self.e1_hold >= 2 and all(x[name] == px[name] for name in ("a_i", "bp_i", "lr_i"))
                    and list(zol_writes(x)) == list(zol_writes(px))):
                hit("CTRL_ENV_OPND_1")
        stalled = tuple((f, b) for f, b in STALL_BITS if x["stall_i"][f] >> b & 1)
        if len(stalled) == 1:
            field, bit = stalled[0]
            hit(f"CTRL_ENV_STALL_1_{field}_{bit}")
        if len(stalled) > 1:
            hit("CTRL_ENV_STALL_2")
        if waiting and not step:
            for n, packet in enumerate(self.stages, 1):
                if packet:
                    hit(f"CTRL_STEP_1_stall_stage_{n}")
        for n in range(5):
            if (x["idle_i"] & ~px["idle_i"]) >> n & 1:
                hit(f"CTRL_ENV_IDLE_1_{n}")

        self.observe_retirement(t, x, o, refetch_age, e1, first, w, loop, step, hit)
        self.observe_events(t, x, o, px, po, e1, step, halted, hit)

        if issue and candidate:
            kind = branch["kind"]
            taken = kind == 1 or (kind == 2 and x["a_i"] == 0) or (kind == 3 and x["a_i"] != 0)
            name = "always" if kind == 1 else f"{'z' if kind == 2 else 'nz'}_{'taken' if taken else 'rejected'}"
            hit(f"CTRL_BR_COND_1_{name}")
            if kind != 1 and x["a_i"] == 1 << 31:
                hit("CTRL_BR_COND_2")
            if taken:
                hit(f"CTRL_BR_TARGET_1_{('imm', 'p', 'lr')[branch['tsel']]}")
                if self.e1_hold >= 2:
                    hit("CTRL_JUMP_1")
                if self.last_branch is not None and self.seq - self.last_branch == 6:
                    hit("CTRL_JUMP_2")
                if any(idx == 10 for _, idx, _, _ in w):
                    hit("CTRL_JUMP_3")
                self.last_branch = self.seq
                self.slot = 1
                self.branch_line = d["pc"] >> 4
                self.crossed_line = False
                if self.tail:
                    self.done_tail_features.add("branch")

        if not cmd["flush"] and not cmd["jump"]:
            hit(f"CTRL_CMD_IDLE_1_{state}")
            if refetch_age == 1:
                hit("CTRL_CMD_IDLE_1_before_refetch")
            if refetch_age == 3 and po["fcmd_o"]["flush"]:
                hit("CTRL_CMD_IDLE_1_after_refetch")

        self.observe_drain(x, o, issue, step, active, halted, refetch_age, hit)
        if step:
            self.e1_hold = 0
            self.stages = [(x, self.slot) if issue else None, *self.stages[:10]]
            if issue and self.slot:
                if (d["pc"] + d["len"] - 1) >> 4 != self.branch_line:
                    self.crossed_line = True
                self.slot = self.slot + 1 if self.slot < 5 else 0
        if issue:
            self.seq += 1
        self.halted = halted

    def observe_retirement(self, t, x, o, age, e1, first, writes, loop, step, hit):
        if age == 1:
            self.refetch = (self.refetch[0], first, loop and o["zol_o"]["lc"] != 1,
                            any(x["stall_i"].values()), o["fcmd_o"]["jump"])
        if age == 2 and o["fcmd_o"]["flush"]:
            _, packet, is_loop, stalled, jumped = self.refetch
            slot = packet[1] if packet else 0
            row = ("empty" if packet is None else "last_slot" if slot == 5 else
                   "slot" if slot else "loop" if is_loop else "sequential")
            hit(f"CTRL_ZOL_REFETCH_1_{row}")
            if slot:
                hit(f"CTRL_ZOL_REFETCH_2_{slot}")
            if jumped:
                hit("CTRL_ZOL_REFETCH_3")
            if stalled:
                hit("CTRL_ZOL_REFETCH_5_before")
            if any(x["stall_i"].values()):
                hit("CTRL_ZOL_REFETCH_5_command")
                if stalled:
                    hit("CTRL_ZOL_REFETCH_5_both")
            if self.draining:
                hit("CTRL_ZOL_REFETCH_6")
            if self.writes_in_row in (2, 3):
                hit(f"CTRL_ZOL_REFETCH_4_{'two' if self.writes_in_row == 2 else 'three'}")
        if self.stalled_writer:
            saved, old_zol = self.stalled_writer
            if saved is first and old_zol == o["zol_o"] and step and writes:
                hit("CTRL_ZOL_WR_2")
        if not step and writes and any(x["stall_i"].values()):
            self.stalled_writer = first, o["zol_o"]
        elif step:
            self.stalled_writer = None
        if step and loop:
            lc = o["zol_o"]["lc"]
            name = {0: "zero", 1: "one", 2: "two"}.get(lc)
            if lc >= 0x80000000:
                name = "large"
            if name:
                hit(f"CTRL_ZOL_DEC_1_{name}")
            if self.e1_hold and lc != 1:
                hit("CTRL_ZOL_DEC_2")
            if self.previous_lc_write:
                hit("CTRL_ZOL_DEC_3")
        if step and writes:
            for port, idx, _, _ in writes:
                hit(f"CTRL_ZOL_WR_1_{port}_{idx}")
            self.refetch = (t, None, False, False, False)
            self.writes_in_row += 1
        elif step and e1:
            self.writes_in_row = 0
        if step:
            self.previous_lc_write = any(idx == 10 for _, idx, _, _ in writes)

    def observe_events(self, t, x, o, px, po, e1, step, halted, hit):
        ce = o["cevt_o"]
        previous_stall = px["stall_i"]
        only = [name for name, value in previous_stall.items() if value]
        if len(only) == 1:
            name = only[0]
            if name in LONG and o["long_wait_o"]:
                hit(f"CTRL_LONG_WAIT_1_{name}")
            if name in ("mem", "vec") and not o["long_wait_o"]:
                hit(f"CTRL_LONG_WAIT_2_{name}")
        if ce["active"]:
            for name, active_bit, other in (("mem", "mem", None), ("lock", "lock", None),
                                            ("ss", "strm", "ms"), ("ms", "strm", "ss"),
                                            ("scd", "casc", "mcd"), ("mcd", "casc", "scd")):
                if ce[f"stall_{active_bit}"] and previous_stall[name] and not previous_stall.get(other):
                    hit(f"CTRL_EVT_STALL_1_{name}")
            hit(f"CTRL_STALL_OUT_1_{'stalled' if o['core_stall_o'] else 'clear'}")
        elif not o["core_stall_o"] and only:
            hit("CTRL_STALL_OUT_1_stopped")
            if not po["core_enable_o"] and po["core_rst_n_o"] and not po["quiesce_o"] and self.started:
                hit("CTRL_EVT_STALL_2")

        if ce["active"] and self.launch_cycle is not None and t == self.launch_cycle + 1:
            hit("CTRL_EVT_RUN_1_start")
        if ce["disabled"] and po["cevt_o"]["active"]:
            if halted:
                hit("CTRL_EVT_RUN_1_halt")
            elif not o["core_enable_o"] and self.started:
                hit("CTRL_EVT_RUN_1_pause")
        if self.isolated_event and not ce["instr"]:
            hit("CTRL_EVT_PKT_1")
        self.isolated_event = False
        if self.previous_packet_event:
            packet, held = self.previous_packet_event
            pc = packet["d_pkt_i"]["pc"]
            if pc in (0x3ffe, 0x4000) and ce["pm_oor"] == (pc == 0x4000):
                hit(f"CTRL_EVT_PKT_3_{pc:04x}")
            for n in range(4):
                if ce["instr"] >> n & 1:
                    hit(f"CTRL_EVT_PKT_2_evt_{n}")
            for name, value in ce["iev"].items():
                if value:
                    hit(f"CTRL_EVT_PKT_2_{name}")
            if held >= 2 and ce["instr"] and not po["cevt_o"]["instr"]:
                self.isolated_event = not (step and e1 and e1["sys_i"]["evt"])
        self.previous_packet_event = (e1, self.e1_hold) if step and e1 else None

    def observe_drain(self, x, o, issue, step, active, halted, age, hit):
        d, sys = x["d_pkt_i"], x["sys_i"]
        if active and d["valid"] and sys["err"] and not self.draining:
            if age in (1, 2):
                self.blocked_error = d["pc"]
            else:
                self.draining = True
                if not self.seq:
                    self.error_features.add("first")
                if self.slot:
                    self.error_features.add("slot")
                if self.tail:
                    self.error_features.add(str(5 - self.tail))
                self.drain_seq = o["pipe_o"]["seq"]
                return
        if issue and self.blocked_error is not None:
            if d["pc"] != self.blocked_error and not halted:
                hit("CTRL_ERR_4")
            self.blocked_error = None
        if self.draining:
            self.idle_drain = self.idle_drain + 1 if x["idle_i"] == 31 else 0
            if not halted and active and self.drain_steps < 11:
                if step:
                    hit("CTRL_STEP_1_advancing")
                elif any(x["stall_i"].values()):
                    hit("CTRL_STEP_1_stalled")
                    hit(f"CTRL_DRAIN_1_{self.drain_steps}")
            if step:
                self.drain_steps += 1
            elif self.drain_steps == 11 and x["idle_i"] != 31:
                self.drain_wait += 1
            if halted and not self.halted:
                if self.drain_seq == o["pipe_o"]["seq"] and self.drain_steps == 11:
                    hit("CTRL_SEQ_2")
                hit(f"CTRL_HALT_2_{'done' if o['core_done_o'] else 'err'}")
                if not self.drain_wait and self.idle_drain >= 4:
                    hit("CTRL_HALT_1_early_idle")
                if self.drain_wait >= 4:
                    hit("CTRL_HALT_1_late_idle")
                if o["core_done_o"]:
                    for name in self.done_tail_features:
                        hit(f"CTRL_DONE_1_{name}")
                    if d["valid"] and sys["err"]:
                        hit("CTRL_DONE_2")
                else:
                    for name in self.error_features:
                        hit("CTRL_ERR_1" if name == "first" else "CTRL_ERR_2" if name == "slot" else f"CTRL_ERR_3_{name}")
        if not issue:
            return
        if self.tail:
            if sys["done"]:
                self.done_tail_features.add("done")
            if d["pc"] == o["zol_o"]["le"]:
                self.done_tail_features.add("loop")
            self.tail -= 1
            if self.tail == 0:
                self.draining = True
                self.drain_seq = (o["pipe_o"]["seq"] + 1) & 15
        elif sys["done"]:
            self.tail = 4
            self.done_tail_features.clear()
