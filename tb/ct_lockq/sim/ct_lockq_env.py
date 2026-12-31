"""Pin-level projection of the ct_lockq environment assumptions."""

from dataclasses import dataclass


def request_mask(outputs):
    return sum(request["req"] << d for d, request in enumerate(outputs["lk_req_o"]))


@dataclass
class Issued:
    control: dict
    pending: bool | None = None


class Environment:
    def __init__(self):
        self.neighbors = None
        self.seen_reset = False
        self.prior_reset = False
        self.defined = False
        self.index = 0
        self.previous_req = 0
        self.answered = 0
        self.quiesce_age = 0
        self.quiesce_resets = 0
        self.previous = None
        self.previous_idle = False

    def check_pend(self, mask):
        """A store may finish or be dropped; its pending bit cannot rise again."""
        legal = True
        for e, packet in enumerate(self.stages[1:], 2):
            bit = bool(mask & (1 << (e - 2)))
            if packet is None:
                legal &= not bit
            else:
                legal &= not bit or packet.pending is not False
                packet.pending = bit
        return legal

    def check(self, inputs, outputs):
        """Return the violated names and advance the independent observation state."""
        reset = not inputs["rst_n"]
        q = bool(inputs["quiesce_i"])
        grant = inputs["lk_gnt_i"]
        pipe = inputs["pipe_i"]
        broken = set()
        if self.seen_reset and not self.prior_reset and inputs["nbr_i"] != self.neighbors:
            broken.add("LKQ_ENV_NBR")
        if self.defined:
            if grant & (~self.previous_req | self.answered):
                broken.add("LKQ_ENV_GNT")
            if not self.check_pend(inputs["st_pend_i"]):
                broken.add("LKQ_ENV_PEND")
            if not reset:
                if ((pipe["step"] and (outputs["stall_o"] or outputs["full_o"] or q)) or
                    (pipe["iss"] and (not pipe["step"] or pipe["seq"] != self.seq))):
                    broken.add("PIPE_ENV_STEP")
                # Every in-width ctl_i encoding is in the projection of DEC_LOCK.
                if pipe["iss"]:
                    ctl = inputs["ctl_i"]
                    if not (all(ctl.get(field, 0) in (0, 1)
                                for field in ("valid", "rel", "cond", "id_reg")) and
                            0 <= ctl.get("id", 0) < 64):
                        broken.add("PIPE_ENV_CTL")
                if self.previous is not None and not self.previous["pipe_i"]["step"]:
                    slot = self.stages[0]
                    if slot is not None and slot.control["valid"]:
                        used = ["b_i"]
                        if slot.control["id_reg"]:
                            used.append("a_i")
                        if slot.control["cond"]:
                            used.append("r26_i")
                        if any(self.previous[name] != inputs[name] for name in used):
                            broken.add("PIPE_ENV_OPND")
            if ((self.quiesce_age and not q and (reset or self.quiesce_resets < 4)) or
                (reset and self.quiesce_age and not self.quiesce_resets and not self.previous_idle)):
                broken.add("PIPE_ENV_QUIESCE")

        requests = request_mask(outputs) if self.defined or (reset and self.seen_reset) else 0
        self.answered = (self.answered | grant) & requests
        self.previous_req = requests
        self.previous_idle = bool(outputs["idle_o"])
        self.quiesce_age = self.quiesce_age + 1 if q else 0
        self.quiesce_resets = (self.quiesce_resets + int(reset)) if q else 0
        self.previous = None if reset else inputs
        self.neighbors = inputs["nbr_i"]
        self.prior_reset = reset
        if reset:
            self.seen_reset = True
            self.stages = [None] * 11
            self.seq = 0
            self.defined = True
        elif self.defined and pipe["step"]:
            slot = Issued(dict(inputs["ctl_i"])) if pipe["iss"] else None
            self.stages = [slot, *self.stages[:-1]]
            self.seq = (self.seq + pipe["iss"]) & 15
        if broken:
            self.defined = False
        self.index += 1
        return broken
