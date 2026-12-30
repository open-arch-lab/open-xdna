"""Count behavior-rule antecedents in the randomized pin trace."""

from collections import Counter

from ct_ctrl_stimulus import CONTROL, PBUS, STATUS, zol_writes

RULE_NAMES = """
CTRL_RUN CTRL_PHASE CTRL_RST_OUT CTRL_SOFT_RST CTRL_START CTRL_PAUSE CTRL_ISS
CTRL_STEP CTRL_BUBBLE CTRL_SEQ CTRL_BR_COND CTRL_BR_TARGET CTRL_JUMP CTRL_LINK
CTRL_LINK_HOLD CTRL_ZOL_WR CTRL_ZOL_DEC CTRL_ZOL_REFETCH CTRL_CMD_IDLE CTRL_DONE
CTRL_ERR CTRL_DRAIN CTRL_HALT CTRL_LONG_WAIT CTRL_EVT_STALL CTRL_EVT_RUN
CTRL_EVT_PKT CTRL_STALL_OUT CTRL_EN_OUT CTRL_CFG_LAT CTRL_CFG_VAL CTRL_RST
CTRL_CORE_RST CFG_ACK CFG_ONCE CFG_RDATA CFG_RAZ_WI
""".split()


class Activity:
    def __init__(self):
        self.rules = Counter(dict.fromkeys(RULE_NAMES, 0))
        self.details = Counter()
        self.old_cfg_ack = 0
        self.registers = None
        self.previous = None

    def observe(self, x, model, expected):
        previous = self.previous
        self.previous = x
        if not expected:
            return
        if self.registers is None:
            self.registers = {item["offset"] for item in model.ports.data["registers"]}
        pipe = expected["pipe_o"]
        run = model._core_run()
        valid = x["d_pkt_i"]["valid"]
        issue, step = pipe["iss"], pipe["step"]
        clocked_issue = x["rst_n"] and issue
        clocked_step = x["rst_n"] and step
        e1, _, _, e4 = model.stages
        branch = e1["valid"] and e1["kind"] != 0
        taken = branch and model._branch_taken(e1, x["a_i"])
        writes = clocked_step and e1["valid"] and list(zol_writes(x))
        loop = e1["valid"] and e1["pc"] == model.le and model.lc != 1
        blocked = model.refetch_pending or model.refetch_flush
        cfg = x["rst_n"] and x["cfg_req_i"] and not model.cfg_ack
        address = x["cfg_addr_i"]
        start = model.phase == "RUN" and model.enable and not model.started and not model.reset_request
        causes = any(x["stall_i"].values())
        ready = x["idle_i"] == 31
        long_wait = (previous and previous["rst_n"] and any(
            previous["stall_i"][name] for name in ("lock", "ss", "ms", "scd", "mcd", "lockq", "pbus")))
        conditions = {
            "CTRL_RUN": run,
            "CTRL_PHASE": x["rst_n"] and (
                (model.phase == "RESET" and not model.reset_request
                 and model.reset_count + 1 >= model.params["CORE_RST_CYCLES"])
                or (model.phase == "RUN" and model.reset_request)
                or (model.phase == "QUIESCE" and ready and not model.quiesce_first)),
            "CTRL_RST_OUT": True,
            "CTRL_SOFT_RST": cfg and address == CONTROL and x["cfg_we_i"] and x["cfg_wdata_i"] & 2,
            "CTRL_START": x["rst_n"] and start,
            "CTRL_PAUSE": model.phase == "RUN" and model.started and not model.enable and not model.halted,
            "CTRL_ISS": issue,
            "CTRL_STEP": step,
            "CTRL_BUBBLE": run and not valid and not model.drain,
            "CTRL_SEQ": True,
            "CTRL_BR_COND": branch,
            "CTRL_BR_TARGET": clocked_issue and taken,
            "CTRL_JUMP": clocked_issue and taken,
            "CTRL_LINK": e4["link"] and x["link_valid_i"],
            "CTRL_LINK_HOLD": e4["link"] and not x["link_valid_i"] and not model.drain,
            "CTRL_ZOL_WR": writes,
            "CTRL_ZOL_DEC": clocked_step and loop,
            "CTRL_ZOL_REFETCH": writes,
            "CTRL_CMD_IDLE": not (expected["fcmd_o"]["flush"] or expected["fcmd_o"]["jump"]),
            "CTRL_DONE": clocked_issue and x["sys_i"]["done"] and not model.done_count,
            "CTRL_ERR": x["rst_n"] and run and valid and x["sys_i"]["err"] and not model.drain and not blocked,
            "CTRL_DRAIN": model.drain and clocked_step,
            "CTRL_HALT": x["rst_n"] and run and model.drain and model.drain_count == 11 and ready,
            "CTRL_LONG_WAIT": long_wait,
            "CTRL_EVT_STALL": x["rst_n"] and run and causes,
            "CTRL_EVT_RUN": True,
            "CTRL_EVT_PKT": clocked_step and e1["valid"],
            "CTRL_STALL_OUT": x["rst_n"] and run and causes,
            "CTRL_EN_OUT": cfg and address in (CONTROL, PBUS) and x["cfg_we_i"],
            "CTRL_CFG_LAT": cfg,
            "CTRL_CFG_VAL": cfg and not x["cfg_we_i"] and address in (
                0x31100, 0x31120, 0x31130, 0x31140, 0x31150, 0x31160,
                0x31170, 0x31180, STATUS),
            "CTRL_RST": not x["rst_n"],
            "CTRL_CORE_RST": model.phase == "RESET",
            "CFG_ACK": model.cfg_ack,
            "CFG_ONCE": self.old_cfg_ack and cfg,
            "CFG_RDATA": model.cfg_ack and not previous["cfg_we_i"],
            "CFG_RAZ_WI": cfg and address not in self.registers,
        }
        for name, applies in conditions.items():
            self.rules[name] += int(bool(applies))
        self.old_cfg_ack = model.cfg_ack
        if clocked_issue:
            self.details[f"issued length {x['d_pkt_i']['len']}"] += 1
            for event, active in x["iev_i"].items():
                if active:
                    self.details[f"issued event {event}"] += 1
        if loop and clocked_step:
            self.details[f"loop end lc {model.lc}"] += 1
        if conditions["CTRL_PHASE"]:
            self.details[f"exit {model.phase}"] += 1
        if cfg:
            self.details[f"cfg {model.phase} {address:#07x} {'write' if x['cfg_we_i'] else 'read'}"] += 1
        if branch and clocked_issue:
            self.details[f"branch kind {e1['kind']} source {e1['tsel']} taken {int(taken)}"] += 1
        if model.refetch_pending:
            row = ("empty" if not e1["valid"] else f"slot {e1['delay']}" if e1["delay"] else
                   "loop end" if loop else "sequential")
            self.details[f"refetch {row}"] += 1
            self.details[f"refetch drain {int(model.drain)}"] += 1
        if model.refetch_pending or model.refetch_flush:
            if causes:
                self.details["refetch with stall"] += 1
        if model.drain:
            self.details[f"drain {model.cause} advance {model.drain_count} stall {int(causes)}"] += 1
        if not x["rst_n"]:
            self.details[f"tile reset in {model.phase}"] += 1
        if causes:
            mask = sum(int(bool(v)) for v in x["stall_i"].values())
            for field, v in x["stall_i"].items():
                for bit in range(4 if field in ("mem", "lock") else 1):
                    if v & 1 << bit:
                        single = mask == 1 and v == 1 << bit
                        self.details[f"stall {field}[{bit}] {'solo' if single else 'mixed'}"] += 1
