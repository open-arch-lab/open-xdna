"""Check the input contract before invoking the scoreboard."""

from collections import Counter

from ct_ctrl_program import ADDRESS_MASK, TRANSACTIONS, decode, packet_length
from ct_ctrl_stimulus import CFG_FIELDS, OPERANDS, cfg_address, zol_writes


class EnvironmentError(AssertionError):
    def __init__(self, rule, cycle, detail):
        super().__init__(f"{rule} at t={cycle}: {detail}")
        self.rule = rule


class Environment:
    def __init__(self):
        self.checked = Counter()
        self.errors = None
        self.previous = None
        self.output = None
        self.request = None
        self.e1 = None
        self.exited_e1 = None
        self.predecessor = None
        self.last_zol = None
        self.next_pc = None
        self.slots = 0
        self.target = 0
        self.count = 1
        self.branch_end = None
        self.penultimate = None
        self.link_seen = False
        self.command_at = -1
        self.flush_at = None
        self.penultimate_at = None
        self.gaps = self.pm_gaps = 0
        self.quiesce_idle = 0
        self.pending = []
        self.progress = 0
        self.link_waits = 0
        self.reset_age = 0

    def check(self, rule, condition, detail):
        self.checked[rule] += 1
        if not condition:
            error = EnvironmentError(rule, self.cycle, detail)
            if self.errors is None:
                raise error
            self.errors.add(error.rule)

    def before(self, cycle, x, core_reset, program, pm_wait, new_work, scheduled_stall):
        self.cycle = cycle
        rst = not x["rst_n"]
        d = x["d_pkt_i"]
        previous = self.previous
        last = self.output
        if not rst and self.reset_age:
            self.check("CTRL_ENV_FETCH", self.reset_age >= 2, "IF_ENV_PM reset width")
        if not rst:
            request = tuple(x[name] for name in CFG_FIELDS)
            if x["cfg_req_i"]:
                self.check("CFG_ENV_ADDR", cfg_address(x["cfg_addr_i"]), "unaligned or unmapped address")
            if self.request is not None:
                self.check("CFG_ENV_HOLD", x["cfg_req_i"] and request == self.request,
                           "request changed before its response")

        fetch_reset = (previous is None or not previous["rst_n"]
                       or (last and not last["core_rst_n_o"]))
        if fetch_reset or self.next_pc is None:
            self.check("CTRL_ENV_FETCH", not (d["valid"] or x["link_valid_i"]),
                       "IF_RST: data or link valid before first flush")
        elif last:
            flush = last["fcmd_o"]["flush"]
            self.pm_gaps += int(pm_wait)
            self.check("CTRL_ENV_FETCH", not (flush and d["valid"]),
                       "IF_FLUSH: D valid in the cycle after flush")
            held = previous["d_pkt_i"]["valid"] and not last["pipe_o"]["iss"] and not flush
            if held:
                self.check("CTRL_ENV_FETCH", d == previous["d_pkt_i"], "IF_D_HOLD: D changed")
                self.check("CTRL_ENV_DEC",
                           all(x[name] == previous[name] for name in ("br_i", "sys_i", "iev_i")),
                           "D decode changed while the packet was held")
            elif d["valid"]:
                if self.flush_at is not None:
                    earliest = 3 + int((d["pc"] & 15) + d["len"] > 16)
                    self.check("CTRL_ENV_FETCH", cycle >= self.flush_at + earliest,
                               "IF_FLUSH/IF_ENV_PM: delivered before fresh PM data")
                    self.flush_at = None
                self.check("CTRL_ENV_FETCH", d["pc"] == self.next_pc,
                           f"IF_SEQ: expected {self.next_pc:#x}, got {d['pc']:#x}")
            elif not flush:
                self.gaps += 1
                self.check("CTRL_ENV_FETCH", self.gaps <= self.pm_gaps + 3,
                           "IF_LAT_WAIT: unexplained bubbles after flush")

            link = x["link_valid_i"]
            if self.link_seen:
                self.check("CTRL_ENV_FETCH", link and x["link_pc_i"] == self.branch_end,
                           "IF_LINK: link changed before a new command")
            if self.slots and d["valid"] and self.slots == 2 and self.penultimate_at is None:
                self.penultimate_at = cycle
            if self.slots == 1 and not held and d["valid"]:
                self.check("CTRL_ENV_FETCH", link, "IF_LAT_LINK: missing link on final slot")
            if self.penultimate_at is not None and not link:
                self.link_waits += int(pm_wait)
                self.check("CTRL_ENV_FETCH", cycle - self.penultimate_at <= 4 + self.link_waits,
                           "IF_LAT_LINK: link missed its deadline")
            if link and not self.link_seen:
                if self.branch_end is None and d["valid"]:
                    self.find_link(program, d["pc"], self.slots)
                self.check("CTRL_ENV_FETCH", self.branch_end is not None
                           and cycle >= self.command_at + 2
                           and (self.slots <= 1 or self.penultimate_at is not None)
                           and x["link_pc_i"] == self.branch_end,
                           "IF_LINK/IF_LINK_FREE: premature or wrong link")
                self.link_seen = True

        if d["valid"]:
            self.check("CTRL_ENV_FETCH", d["pc"] & 1 == 0, "IF_ALIGN_ANY: unaligned D address")
            packet = program.read(d["pc"])
            self.check("CTRL_ENV_FETCH", (d["len"], d["bits"]) == (packet.length, packet.bits),
                       "IF_SEQ/IF_PM_WRAP: payload differs from program memory")
            self.check("CTRL_ENV_DEC", d["len"] == packet_length(d["bits"])
                       and not d["bits"] >> (8 * d["len"]), "DEC_ENV_LEN: malformed packet length")
            try:
                br, sys, iev, _ = decode(d["bits"])
            except (AssertionError, ValueError) as error:
                raise EnvironmentError("CTRL_ENV_DEC", cycle, str(error)) from error
            br_fields = ("kind", "link") if not br["kind"] else (
                ("kind", "link", "tsel", "target") if br["tsel"] == 0 else ("kind", "link", "tsel"))
            self.check("CTRL_ENV_DEC", all(x["br_i"][field] == br[field] for field in br_fields)
                       and x["sys_i"] == sys
                       and all(x["iev_i"].get(field, 0) == iev.get(field, 0)
                               for field in x["iev_i"].keys() | iev.keys()), "DEC_BR/SYS/IEV")

        if not core_reset and not rst and last:
            writes = list(zol_writes(x))
            if self.e1 is None:
                self.check("CTRL_ENV_OPND", not any(write["we"] for write in x["wr_i"]),
                           "PIPE_EMPTY: empty E1 packet wrote a register")
            e1_branch, _, _, decoded = decode(self.e1["bits"]) if self.e1 else ({}, {}, {}, [])
            source = program.source.get(self.e1["pc"] & 0x3fff) if self.e1 else None
            expected = [(port, index, source if data is None else data, 1)
                        for port, index, data in decoded]
            self.check("CTRL_ENV_OPND", writes == sorted(expected),
                       f"E1 write mismatch: expected {expected}, got {writes}")
            if e1_branch.get("kind") and e1_branch["tsel"] and source is not None:
                pin = "bp_i" if e1_branch["tsel"] == 1 else "lr_i"
                self.check("CTRL_ENV_OPND", x[pin] == source, "wrong E1 indirect target")
            if previous["rst_n"] and last["core_rst_n_o"] and not last["pipe_o"]["step"]:
                self.check("CTRL_ENV_OPND",
                           all(x[name] == previous[name] for name in OPERANDS)
                           and writes == list(zol_writes(previous)), "PIPE_OPND_HOLD")

        stalls = x["stall_i"]
        bits = (stalls["mem"] << 11 | stalls["lock"] << 7 | stalls["ss"] << 6
                | stalls["ms"] << 5 | stalls["scd"] << 4 | stalls["mcd"] << 3
                | stalls["lockq"] << 2 | stalls["pbus"] << 1 | stalls["vec"])
        if new_work is not None:
            unit, stage, latency = new_work
            last_bits = previous["d_pkt_i"]["bits"]
            self.check("CTRL_ENV_IDLE", bool(last and last["pipe_o"]["iss"])
                       and last_bits in TRANSACTIONS and TRANSACTIONS[last_bits][1:] == (unit, stage),
                       "PIPE_IDLE: transaction without matching issued instruction")
            self.pending.append((unit, self.progress + stage - 1, latency, None))
        self.pending = [job for job in self.pending if job[3] is None or cycle < job[3]]
        pbus_wait = any(unit == 4 and self.progress >= access
                        for unit, access, _, _ in self.pending)
        self.check("CTRL_ENV_STALL", bits == scheduled_stall | (int(pbus_wait) << 1),
                   "stall differs from external wait schedule")
        busy = {job[0] for job in self.pending}
        self.check("CTRL_ENV_IDLE", x["idle_i"] == 31 ^ sum(1 << unit for unit in busy),
                   "PIPE_IDLE: pending transaction")
        if self.quiesce_idle:
            self.check("CTRL_ENV_IDLE", x["idle_i"] & self.quiesce_idle == self.quiesce_idle,
                       "PIPE_QUIESCE: idle unit became busy")
        self.reset_age = self.reset_age + 1 if rst else 0

    def find_link(self, program, pc, slots):
        for _ in range(slots):
            pc = (pc + program.read(pc).length) & ADDRESS_MASK
        self.branch_end = pc

    def after(self, x, o, program):
        self.previous = x
        self.output = o
        if not x["rst_n"] or o is None:
            self.request = None
        elif o["cfg_ack_o"]:
            self.request = None
        elif x["cfg_req_i"] and self.request is None:
            self.request = tuple(x[name] for name in CFG_FIELDS)

        if not x["rst_n"] or not o or not o["core_rst_n_o"]:
            self.e1 = self.exited_e1 = self.next_pc = self.branch_end = self.penultimate_at = None
            self.predecessor = self.last_zol = self.flush_at = None
            self.link_seen = False
            self.slots = self.quiesce_idle = self.gaps = self.pm_gaps = 0
            self.pending = []
            self.progress = 0
            return

        d = x["d_pkt_i"]
        command = o["fcmd_o"]
        pipe = o["pipe_o"]
        if self.predecessor is not None:
            self.check("CTRL_ENV_FETCH", command["flush"] and not pipe["iss"],
                       "IF_ENV_ZOL: changed bounds without refetch")
            self.predecessor = None
        if self.last_zol is not None:
            if self.next_pc is not None and any(o["zol_o"][field] != self.last_zol[field]
                                               for field in ("ls", "le")):
                self.check("CTRL_ENV_FETCH", not pipe["iss"], "IF_ENV_ZOL: issued with new bounds")
                self.predecessor = True
        self.last_zol = o["zol_o"]

        if command["jump"] or command["flush"]:
            self.check("CTRL_ENV_FETCH", not (command["flush"] and pipe["iss"]),
                       "IF_ENV_ISS: issued during flush")
            if command["jump"]:
                if not command["flush"]:
                    self.check("CTRL_ENV_FETCH", self.exited_e1 is not None
                               and self.exited_e1["pc"] != o["zol_o"]["le"]
                               and self.e1 is not None and self.e1["pc"] != o["zol_o"]["le"],
                               "IF_ENV_SLOT: transfer or first slot is the loop end")
                self.check("CTRL_ENV_FETCH", 1 <= command["slots"] <= 4
                           and (command["flush"] or not self.slots), "IF_ENV_JUMP")
            self.command_at = self.cycle
            self.slots = command["slots"] if command["jump"] else 0
            self.target = command["target"]
            self.count = command["lc"]
            self.link_seen = False
            self.penultimate_at = None
            self.link_waits = 0
            self.branch_end = None
            if command["flush"]:
                self.next_pc = command["pc"]
                self.flush_at = self.cycle
                self.gaps = self.pm_gaps = 0
            elif d["valid"]:
                self.find_link(program, d["pc"], self.slots)

        if pipe["iss"]:
            self.check("CTRL_ENV_FETCH", d["valid"] and pipe["step"],
                       "IF_ENV_ISS/PIPE_ISS: issue without a packet or advance")
            # A jump command also names the current D packet as its first remaining slot.
            pc = (d["pc"] + d["len"]) & ADDRESS_MASK
            if self.slots:
                self.check("CTRL_ENV_FETCH", d["pc"] != o["zol_o"]["le"], "IF_ENV_SLOT")
                if self.slots == 2 and self.penultimate_at is None:
                    self.penultimate_at = self.cycle
                if self.branch_end is None:
                    self.find_link(program, d["pc"], self.slots)
                self.slots -= 1
                if not self.slots:
                    pc = self.target
            elif d["pc"] == o["zol_o"]["le"] and self.count != 1:
                pc = o["zol_o"]["ls"]
                self.count = (self.count - 1) & 0xffffffff
            self.next_pc = pc

        queue = []
        for unit, access, latency, completion in self.pending:
            if completion is None:
                if o["quiesce_o"]:
                    continue
                if self.progress >= access and (unit != 4 or o["pbus_en_o"]):
                    completion = self.cycle + latency
            queue.append((unit, access, latency, completion))
        self.pending = queue
        self.progress += pipe["step"]
        if pipe["step"]:
            self.exited_e1 = self.e1
            self.e1 = d if pipe["iss"] else None
        self.quiesce_idle = x["idle_i"] if o["quiesce_o"] else 0
