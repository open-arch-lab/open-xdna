"""Cycle accurate reference model for ``ct_ctrl``.

Input sampling table used by the model

* ``d_pkt_i``, ``br_i``, ``sys_i`` and ``iev_i`` are captured on an issue
  (D-to-E1) step.
* ``a_i``, ``bp_i``, ``lr_i`` and ``wr_i`` describe the package currently in
  E1 and are sampled when that package leaves E1.
* ``link_valid_i`` and ``link_pc_i`` describe the package currently in E4 and
  are read combinationally for ``lr_wr_o``.
* ``stall_i`` and ``idle_i`` are sampled in the current cycle for pipeline and
  drain decisions. ``sp_i``, ``cr_i`` and ``sr_i`` are sampled when a debug
  read is accepted.
* A configuration request is accepted in the current cycle and its response,
  including a write effect, is visible in the following cycle.
"""

from copy import deepcopy

from ct_ctrl_stimulus import zol_writes

M20 = (1 << 20) - 1
M32 = (1 << 32) - 1
SPC = 7


def _empty():
    return {
        "valid": 0, "pc": 0, "length": 0, "kind": 0, "link": 0,
        "tsel": 0, "target": 0, "err": 0, "done": 0, "evt": 0,
        "delay": 0, "delay_target": 0,
        "iev": {name: 0 for name in (
            "call", "ret", "vec", "load", "store", "sget", "sput",
            "cget", "cput", "acq", "rel")},
    }


def _stall(value):
    return any(value[name] for name in (
        "mem", "lock", "ss", "ms", "scd", "mcd", "lockq", "pbus", "vec"))


def _stall_long(value):
    return any(value[name] for name in (
        "lock", "ss", "ms", "scd", "mcd", "lockq", "pbus"))


class Model:
    def __init__(self, ports):
        self.ports = ports
        self.params = ports.params
        self.defined = False
        self._reset_state()

    def _reset_state(self):
        self.phase = "RESET"
        self.enable = 0
        self.reset_request = 1
        self.started = 0
        self.halted = 0
        self.drain = 0
        self.cause = 0
        self.drain_count = 0
        self.done_count = 0
        self.quiesce_first = 0
        self.reset_count = 0
        self.seq = 0
        self.ls = 0
        self.le = 0
        self.lc = 1
        self.pc = 0
        self.pbus_enable = 0
        self.stages = [_empty() for _ in range(4)]
        self.refetch_pending = False
        self.refetch_flush = False
        self.refetch_unknown_pc = False
        self.delay_next = 0
        self.delay_target = 0
        self.fcmd = {"flush": 0, "pc": 0, "jump": 0, "slots": 0,
                     "target": 0, "lc": 0}
        self.long_wait = 0
        self.cevt = {
            "stall_mem": 0, "stall_strm": 0, "stall_casc": 0,
            "stall_lock": 0, "active": 0, "disabled": 0, "instr": 0,
            "iev": _empty()["iev"], "pm_oor": 0,
        }
        self.core_stall = 0
        self.core_done = 0
        self.core_error_halt = 0
        self.cfg_ack = 0
        self.cfg_rdata = 0
        self.env_poison = False
        self.lost_link = False

    @staticmethod
    def _packet(inputs, delay=0, delay_target=0):
        pkt = inputs["d_pkt_i"]
        br = inputs["br_i"]
        sys = inputs["sys_i"]
        iev = inputs["iev_i"]
        return {
            "valid": int(pkt["valid"]), "pc": int(pkt["pc"]) & M20,
            "length": int(pkt["len"]) & 0x1f,
            "kind": int(br["kind"]), "link": int(br["link"]),
            "tsel": int(br["tsel"]), "target": int(br["target"]) & M20,
            "err": int(sys["err"]), "done": int(sys["done"]),
            "evt": int(sys["evt"]) & 0xf, "delay": delay,
            "delay_target": delay_target, "iev": deepcopy(iev),
        }

    @staticmethod
    def _branch_taken(item, a):
        return bool(item["kind"] == 1 or
                    (item["kind"] == 2 and int(a) == 0) or
                    (item["kind"] == 3 and int(a) != 0))

    @staticmethod
    def _branch_target(item, inputs):
        if item["tsel"] == 0:
            return item["target"] & M20
        if item["tsel"] == 1:
            return int(inputs["bp_i"]) & M20
        return int(inputs["lr_i"]) & M20

    def _core_run(self):
        return self.phase == "RUN" and bool(self.enable and self.started and not self.halted)

    def _link_hold(self, inputs):
        return bool(self.stages[3]["valid"] and self.stages[3]["link"] and
                    not inputs["link_valid_i"] and not self.drain)

    def _pipe(self, inputs):
        run = self._core_run()
        stalled = _stall(inputs["stall_i"])
        hold = self._link_hold(inputs)
        valid = bool(inputs["d_pkt_i"]["valid"])
        blocked = self.refetch_pending or self.refetch_flush
        iss = int(run and not stalled and not hold and valid and not blocked and
                  not self.drain and not inputs["sys_i"]["err"])
        step = int(iss or (run and not stalled and self.drain and
                           self.drain_count < 11))
        return {"step": step, "iss": iss, "seq": self.seq & 0xf}

    def _cfg_value(self, address, inputs):
        if address == 0x31100:
            return self.pc
        if address == 0x31120:
            return int(inputs["sp_i"]) & M20
        if address == 0x31130:
            return None if self.halted and self.lost_link else inputs["lr_i"]
        if address == 0x31140:
            return self.ls
        if address == 0x31150:
            return self.le
        if address == 0x31160:
            return self.lc
        if address == 0x31170:
            return self.ports.pack(self.ports.inputs["cr_i"], inputs["cr_i"])[0] & ((1 << 28) - 1)
        if address == 0x31180:
            return self.ports.pack(self.ports.inputs["sr_i"], inputs["sr_i"])[0] & ((1 << 23) - 1)
        if address == 0x32000:
            return (self.reset_request << 1) | self.enable
        if address == 0x32004:
            stall = inputs["stall_i"]
            value = 0
            value |= int(stall["pbus"]) << 21
            value |= self.core_done << 20
            value |= self.core_error_halt << 19
            value |= int(stall["mcd"]) << 15
            value |= int(stall["scd"]) << 14
            value |= int(stall["ms"]) << 12
            value |= int(stall["ss"]) << 10
            value |= int(stall["lock"]) << 6
            value |= int(stall["mem"]) << 2
            value |= int(self.phase != "RUN") << 1
            value |= int(self._core_run())
            return value
        if address == 0x32038:
            return self.pbus_enable
        return 0

    def comb(self, inputs):
        if not self.defined or self.env_poison:
            return {}
        pipe = self._pipe(inputs)
        lr_wr = {"we": 0}
        if self.stages[3]["valid"] and self.stages[3]["link"] and inputs["link_valid_i"]:
            lr_wr = {"we": 1, "dst": {"cls": SPC, "idx": 4},
                     "data": int(inputs["link_pc_i"]) & M32, "stg": 4}
        return {
            "pipe_o": pipe,
            "fcmd_o": deepcopy(self.fcmd),
            "zol_o": {"ls": self.ls, "le": self.le, "lc": self.lc},
            "lr_wr_o": lr_wr,
            "core_rst_n_o": int(self.phase != "RESET"),
            "quiesce_o": int(self.phase != "RUN"),
            "long_wait_o": int(self.long_wait),
            "pbus_en_o": int(self.pbus_enable),
            "cevt_o": deepcopy(self.cevt),
            "core_enable_o": int(self.enable),
            "core_done_o": int(self.core_done),
            "core_error_halt_o": int(self.core_error_halt),
            "core_stall_o": int(self.core_stall),
            "cfg_ack_o": int(self.cfg_ack),
            "cfg_rdata_o": self.cfg_rdata,
        }

    def _apply_cfg(self, inputs):
        if not inputs["cfg_req_i"] or not inputs["rst_n"] or self.cfg_ack:
            return
        address = int(inputs["cfg_addr_i"]) & M20
        self.cfg_ack = 1
        self.cfg_rdata = 0
        if not inputs["cfg_we_i"]:
            self.cfg_rdata = self._cfg_value(address, inputs)
        else:
            value = int(inputs["cfg_wdata_i"]) & M32
            if address == 0x32000:
                self.reset_request = (value >> 1) & 1
                self.enable = value & 1
            elif address == 0x32038:
                self.pbus_enable = value & 1

    def _advance_phase(self, inputs, old_reset_request):
        if self.phase == "RESET":
            self.reset_count += 1
            if not old_reset_request and self.reset_count >= self.params["CORE_RST_CYCLES"]:
                self.phase = "RUN"
                self.reset_count = 0
        elif self.phase == "RUN":
            if old_reset_request:
                self.phase = "QUIESCE"
                self.quiesce_first = 1
        elif self.phase == "QUIESCE":
            if self.quiesce_first:
                self.quiesce_first = 0
            elif inputs["idle_i"] == 0x1f:
                self.phase = "RESET"
                self.reset_count = 0
                self.started = 0
                self.halted = 0
                self.drain = 0
                self.drain_count = 0
                self.done_count = 0
                self.cause = 0
                self.seq = 0
                self.ls, self.le, self.lc, self.pc = 0, 0, 1, 0
                self.stages = [_empty() for _ in range(4)]
                self.refetch_pending = self.refetch_flush = self.refetch_unknown_pc = False
                self.lost_link = False
                self.delay_next = 0
                self.delay_target = 0
                self.fcmd = {"flush": 0, "pc": 0, "jump": 0, "slots": 0,
                             "target": 0, "lc": 0}
                self.core_done = 0
                self.core_error_halt = 0


    def _set_events(self, inputs, pipe, current, run):
        stall = inputs["stall_i"]
        self.long_wait = int(_stall_long(stall))
        self.core_stall = int(run and _stall(stall))
        retiring = pipe["step"] and current["valid"]
        self.cevt = {
            "stall_mem": int(run and bool(stall["mem"])),
            "stall_strm": int(run and bool(stall["ss"] or stall["ms"])),
            "stall_casc": int(run and bool(stall["scd"] or stall["mcd"])),
            "stall_lock": int(run and bool(stall["lock"])),
            "active": int(run), "disabled": int(not run),
            "instr": current["evt"] if retiring else 0,
            "iev": current["iev"] if retiring else _empty()["iev"],
            "pm_oor": int(retiring and current["pc"] >= 0x4000),
        }

    def _loop_count_after(self, item):
        if not item["valid"] or self.lc == 1:
            return self.lc
        if self.le is None or self.lc is None:
            return None if self.le is None or item["pc"] == self.le else self.lc
        return (self.lc - 1) & M32 if item["pc"] == self.le else self.lc

    def _refetch(self, item, count_after):
        command = {"flush": 1, "jump": 0, "lc": count_after}
        if not item["valid"]:
            return command | {"pc": None, "lc": None}
        sequential = (item["pc"] + item["length"]) & M20
        if item["delay"] == 5:
            return command | {"pc": item["delay_target"]}
        if item["delay"]:
            return command | {"pc": sequential, "jump": 1,
                              "slots": 5 - item["delay"], "target": item["delay_target"]}
        if (self.le is None or self.lc is None) and self.lc != 1:
            return command | {"pc": None}
        return command | {"pc": self.ls if item["pc"] == self.le and self.lc != 1
                          else sequential}

    def step(self, inputs):
        if not inputs["rst_n"]:
            self._reset_state()
            self.defined = True
            return
        if not self.defined or self.env_poison:
            return

        pipe = self._pipe(inputs)
        current = self.stages[0]
        run = self._core_run()
        old_reset = self.reset_request
        start = self.phase == "RUN" and self.enable and not self.started and not old_reset
        halt = run and self.drain and self.drain_count == 11 and inputs["idle_i"] == 0x1f
        error = (run and not self.drain and not (self.refetch_pending or self.refetch_flush)
                 and inputs["d_pkt_i"]["valid"] and inputs["sys_i"]["err"])
        old_ack = self.cfg_ack
        self._apply_cfg(inputs)
        if old_ack:
            self.cfg_ack = self.cfg_rdata = 0

        self._set_events(inputs, pipe, current, run)
        previous_le = self.le
        loop_count = self._loop_count_after(current)
        self.fcmd = {"flush": 0, "jump": 0}
        if self.refetch_pending:
            self.fcmd = self._refetch(current, loop_count)
            if self.refetch_unknown_pc:
                self.fcmd["pc"] = None
        self.refetch_flush = self.refetch_pending
        self.refetch_pending = self.refetch_unknown_pc = False

        if start:
            self.started = 1
            self.fcmd = {"flush": 1, "pc": self.params["START_PC"], "jump": 0, "lc": 1}

        writes = list(zol_writes(inputs)) if pipe["step"] and current["valid"] else []
        was_draining = self.drain
        if pipe["step"]:
            self.lc = loop_count
            for idx, name, mask in ((0, "ls", M20), (8, "le", M20), (10, "lc", M32)):
                data = [data for _, dest, data, _ in writes if idx == dest]
                if data:
                    setattr(self, name, data[0] & mask if len(data) == 1 else None)
            if writes and current["pc"] == previous_le:
                self.lc = None
                self.refetch_unknown_pc = True
            self.refetch_pending = bool(writes)

            if self.drain:
                self.drain_count += 1
            if pipe["iss"]:
                taken = current["valid"] and self._branch_taken(current, inputs["a_i"])
                delay, target = self.delay_next, self.delay_target
                if taken:
                    target = self._branch_target(current, inputs)
                    self.fcmd = {"flush": 0, "jump": 1, "slots": 4, "target": target,
                                 "lc": None if writes else self.lc}
                    delay, self.delay_target = 1, target
                self.delay_next = delay + 1 if 0 < delay < 5 else 0
                next_item = self._packet(inputs, delay, target)
                self.seq = (self.seq + 1) & 15
                self.pc = next_item["pc"]
                if self.done_count == 1:
                    self.drain, self.cause, self.drain_count = 1, 1, 0
                self.done_count = (self.done_count - 1 if self.done_count else
                                   4 if next_item["done"] else 0)
            else:
                next_item = _empty()
            self.stages = [next_item, *self.stages[:3]]

        if error:
            self.drain, self.cause, self.drain_count, self.done_count = 1, 2, 0, 0
        if self.drain and not was_draining:
            self.lost_link = any(stage["valid"] and stage["link"] for stage in self.stages)
        if halt:
            self.halted = 1
            self.core_done = int(self.cause == 1)
            self.core_error_halt = int(self.cause == 2)

        self._advance_phase(inputs, old_reset)
