"""Check input-side contracts and track the controller's outstanding slots."""

from ct_ifetch_model import COUNT_MASK, PC_MASK, command_addresses


class Stream:
    """Track packet addresses and the distinct delivery and issue counts."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.started = False
        self.next_pc = None
        self.target = self.lc = 0
        self.to_deliver = self.to_issue = 0
        self.previous = None
        self.issued = []

    def fresh(self, packet):
        return self.started and packet["valid"] and self.previous is None

    def advance(self, inputs, packet):
        if not inputs["rst_n"]:
            self.reset()
            return
        command = command_addresses(inputs["fcmd_i"])
        valid = bool(packet["valid"])
        issue = inputs["iss_i"]
        if self.fresh(packet):
            self.next_pc = (packet["pc"] + packet["len"]) & PC_MASK
            if self.to_deliver:
                self.to_deliver -= 1
                if not self.to_deliver:
                    self.next_pc = self.target
            elif packet["pc"] == inputs["le_i"] and self.lc != 1:
                self.next_pc = inputs["ls_i"] & ~1  # IF_ALIGN_ANY
                self.lc = (self.lc - 1) & COUNT_MASK
        if self.to_issue and issue:
            self.to_issue -= 1
        if issue:
            self.issued = (self.issued + [packet["pc"]])[-2:]
        if command["flush"]:
            self.started = True
            self.next_pc = command["pc"]
            self.lc = command["lc"]
            self.to_deliver = self.to_issue = command["slots"] if command["jump"] else 0
            self.target = command["target"]
            self.issued = []
        elif command["jump"] and self.started:
            self.to_issue = command["slots"] - issue
            self.to_deliver = command["slots"] - valid
            self.target, self.lc = command["target"], command["lc"]
            if not self.to_deliver:
                self.next_pc = self.target
        self.previous = packet if valid and not issue and not command["flush"] else None


class Environment:
    def __init__(self, ports):
        self.ports = ports
        self.stream = Stream()
        self.reset_age = 0
        self.seen_reset = False
        self.previous_zol = None
        self.zol_flush_due = False
        self.pm_response = None
        self.pm_may_cancel = False

    def check(self, inputs, outputs):
        """Return names of environment rules violated at this cycle."""
        errors = set()
        active = bool(inputs["rst_n"])
        command = command_addresses(inputs["fcmd_i"])
        packet = outputs["d_pkt_o"]
        flush, jump = command["flush"], command["jump"]
        # IF_ALIGN_ANY masks the loop start. The loop end compares all 20 bits.
        zol = inputs["ls_i"] & ~1, inputs["le_i"]
        memory = getattr(self.ports, "program_memory", None)

        # IF_ENV_ISS also applies when the packet is held.
        if inputs["iss_i"] and (flush or (self.seen_reset and not packet["valid"])):
            errors.add("IF_ENV_ISS")
        # IF_ENV_PM / conventions §复位: the first reset cycle still receives an older read.
        if active and self.reset_age == 1:
            errors.add("IF_ENV_PM")
        if inputs["pm_rvalid_i"]:
            if self.pm_response is None:
                errors.add("IF_ENV_PM")
            else:
                word = self.pm_response[1]
                if word is not None and inputs["pm_rdata_i"] != word:
                    errors.add("IF_ENV_PM")
        elif self.pm_response is not None and not self.pm_may_cancel:
            errors.add("IF_ENV_PM")

        accepted = self.seen_reset and outputs["pm_req_o"] and inputs["pm_rdy_i"]
        self.pm_response = None
        if accepted:
            row = outputs["pm_addr_o"]
            self.pm_response = (row, memory.rows[row] if memory is not None else None)
        # On the reset edge ct_pm may reset with the core, or run through a soft reset.
        self.pm_may_cancel = not active and self.reset_age == 0
        if self.pm_may_cancel:
            tile_reset = getattr(self.ports, "pm_tile_reset", None)
            if tile_reset is not None:
                self.pm_may_cancel = False
                if tile_reset:
                    self.pm_response = None

        # IF_ENV_ZOL: an update blocks issue and schedules the next cycle's flush.
        changed = self.stream.started and self.previous_zol != zol
        if self.zol_flush_due and (not flush or inputs["iss_i"]):
            errors.add("IF_ENV_ZOL")
        if active and changed and inputs["iss_i"]:
            errors.add("IF_ENV_ZOL")
        self.zol_flush_due = bool(active and changed)
        self.previous_zol = zol

        if jump and not 1 <= command["slots"] <= 4:
            errors.add("IF_ENV_JUMP")
        if active and jump and not flush and self.stream.to_issue:
            errors.add("IF_ENV_JUMP")

        # IF_ENV_SLOT: check the whole pending slot window when its bytes are known,
        # and check slots again at D, including a slot held across several cycles.
        if active and not flush and self.stream.to_issue and packet["valid"] and packet["pc"] == zol[1]:
            errors.add("IF_ENV_SLOT")
        if active and jump and 1 <= command["slots"] <= 4:
            start = command["pc"] if flush else packet["pc"] if packet["valid"] else self.stream.next_pc
            for _ in range(command["slots"]):
                if start is None:
                    break
                if start == zol[1]:
                    errors.add("IF_ENV_SLOT")
                if memory is None or getattr(self.ports, "pm_write", None) is not None:
                    break
                start = memory.successor(start)
            # A controller which supplies the corresponding branch PC makes the
            # branch half of IF_ENV_SLOT observable to the environment monitor.
            branch = getattr(self.ports, "branch_pc", None)
            if branch is not None and branch == zol[1]:
                errors.add("IF_ENV_SLOT")
        self.stream.advance(inputs, packet)
        self.reset_age = 0 if active else self.reset_age + 1
        self.seen_reset |= not active
        return errors
