"""Functional coverage for the ct_pbus directed trace."""

from cover import Coverage
from pbus_model import PbusModel


def required_names():
    names = [
        "PBUS_ENV_ACK.early", "PBUS_ENV_ACK.late",
        "PBUS_START.immediate", "PBUS_START.after_wait",
        "PBUS_REQ.read", "PBUS_REQ.write",
        "PBUS_REQ.operands_changed_ld", "PBUS_REQ.operands_changed_st",
        "PBUS_DONE.hold", "PBUS_DONE.enable_drop",
        "PBUS_STALL.request", "PBUS_STALL.wait_enable",
        "PBUS_WB.stall_many", "PBUS_WB.data_change",
        "PBUS_QUIESCE.waiting", "PBUS_QUIESCE.first_request",
        "PBUS_QUIESCE.later_request", "PBUS_QUIESCE.ack",
        "PBUS_QUIESCE.done", "PBUS_QUIESCE.early_pipeline",
        "PBUS_QUIESCE.long_ack", "PBUS_IDLE.drained",
        "PBUS_IDLE.quiesce_wait", "PBUS_RST.waiting", "PBUS_RST.request",
        "PIPE_STEP.stall_one", "PIPE_STEP.stall_many",
        "PIPE_STEP.continuous", "PIPE_STEP.alternating",
        "PIPE_CTL.ld", "PIPE_CTL.st", "PIPE_CTL.none", "PIPE_CTL.stall",
        "PIPE_EMPTY.long", "PIPE_WB.stall_one", "PIPE_WB.stall_many",
        "PIPE_ONCE.next_step", "PIPE_ONCE.en_toggle",
        "PIPE_RST.full", "PIPE_RST.stall",
        "PIPE_ENV_QUIESCE.four", "PIPE_ENV_QUIESCE.more",
        "PIPE_ENV_QUIESCE.immediate", "PIPE_ENV_QUIESCE.later",
    ]
    for kind_a in ("ld", "st"):
        for kind_b in ("ld", "st"):
            names.append(f"PBUS_START.contiguous_{kind_a}_{kind_b}")
        for bit in (0, 1, 19):
            for value in (0, 1):
                names.append(f"PBUS_REQ.addr_{kind_a}_bit{bit}_{value}")
    for stage in range(1, 8):
        names.append(f"PBUS_RST.stage{stage}")
    return names


def _access(item):
    return item is not None and bool(item.get("ld") or item.get("st"))


def _kind(item):
    if item is None:
        return None
    if item.get("ld"):
        return "ld"
    if item.get("st"):
        return "st"
    return "none"


def _writeback_present(expected):
    value = expected.get("wr_o")
    if not isinstance(value, (tuple, list)):
        return False
    return bool((int(value[0]) >> 45) & 1)


def build(records):
    """Replay directed records and derive coverage from pins and model state."""
    cover = Coverage(required_names())
    directed = [record for record in records
                if not record.get("label", "").startswith("random")]
    model = PbusModel()
    previous = None
    pending_q = []
    q_episode = None
    q_wait_access = False
    q_seen = False
    direct_reset_pending = None
    e5_identity = None
    e5_wait = 0
    e5_hold = 0
    e5_hold_valid = True
    e5_toggles = 0
    e5_done_prev_en = None
    e5_done_seen = False
    tx_meta = None
    completed_access = False
    idle_prev = None
    full_stall_run = 0
    step_run = 0
    alternate_last = None
    alternate_run = 0
    ctl_pending = []
    empty_run = 0
    empty_eligible = False
    empty_access_pending = False
    e7_identity = None
    e7_stall = 0
    contiguous_pending = None

    def metadata(item):
        if item is None:
            return None
        if "_coverage_meta" not in item:
            item["_coverage_meta"] = {
                "kind": _kind(item),
                "ack": False,
                "ack_index": None,
                "ack_rdata": None,
                "data_changed": False,
                "wb_data_changed": False,
                "wb_stalls": 0,
                "operands_changed": False,
                "enable_drop": False,
                "q_origin": None,
                "empty_after": False,
            }
        return item["_coverage_meta"]

    def previous_value(name, default=None):
        if previous is None:
            return default
        return previous["inputs"].get(name, default)

    def quiesce_phase(request, e5_access, e5_done, transaction):
        if request:
            if transaction["age"] == 0:
                return "first_request"
            return "later_request"
        if e5_access and not e5_done:
            return "waiting"
        if e5_done:
            return "done"
        if any(_access(item) for item in model.stages[:4]):
            return "early_pipeline"
        return None

    for index, record in enumerate(directed):
        values = record["inputs"]
        expected = record.get("expected", {})
        rst = not bool(values["rst_n"])
        pipe = values["pipe_i"]
        step = bool(pipe["step"])
        iss = bool(pipe["iss"])
        ctl = values["ctl_i"]
        q = bool(values["quiesce_i"])
        known = model.known
        e5 = model.stages[4] if known else None
        e6 = model.stages[5] if known else None
        e7 = model.stages[6] if known else None
        e5_access = _access(e5)
        e5_done = bool(e5_access and e5.get("done"))
        transaction = model.transaction if known else None
        request = bool(transaction and not transaction.get("done"))
        stall = bool(expected.get("stall_o")) if expected.get("stall_o") is not None else False
        idle = bool(expected.get("idle_o")) if expected.get("idle_o") is not None else False
        e5_meta = metadata(e5)
        e7_meta = metadata(e7)

        if rst:
            previous_q = bool(previous_value("quiesce_i", False))
            q_start = known and q and not previous_q
            if q_start:
                pending_q = []
                q_wait_access = False
                phase = ("ack" if values["bus_ack_i"] and request else
                         quiesce_phase(request, e5_access, e5_done,
                                       transaction))
                q_episode = {
                    "phase": phase,
                    "start": index,
                    "beats": 0,
                    "resets": 0,
                    "ack_beats": None,
                }
                q_seen = True
            if q_episode is not None and q:
                q_episode["beats"] += 1
                q_episode["resets"] += 1
            if not q:
                first_reset = previous is None or bool(previous["inputs"]["rst_n"])
                if first_reset and known and not q_seen:
                    direct_reset_pending = {
                        "stages": [k for k in range(1, 8)
                                   if _access(model.stages[k - 1])],
                        "waiting": bool(
                            e5_access and not e5_done and not request and
                            ((not values["en_i"]) or
                             (e5 is e5_identity and e5_wait >= 1))),
                        "request": request,
                        "full": all(item is not None for item in model.stages),
                        "stall": stall,
                    }
                pending_q = []
                q_episode = None
                q_wait_access = False
                q_seen = False
                contiguous_pending = None
            tx_meta = None
            completed_access = False
            e5_identity = None
            e5_wait = 0
            e5_hold = 0
            e5_hold_valid = True
            e5_toggles = 0
            e5_done_prev_en = None
            e5_done_seen = False
            full_stall_run = 0
            step_run = 0
            alternate_last = None
            alternate_run = 0
            ctl_pending = []
            empty_run = 0
            empty_eligible = False
            empty_access_pending = False
            e7_identity = None
            e7_stall = 0
            model.step(values)
            previous = record
            continue

        if direct_reset_pending is not None and not rst:
            for stage in direct_reset_pending["stages"]:
                cover.hit(f"PBUS_RST.stage{stage}")
            if direct_reset_pending["waiting"]:
                cover.hit("PBUS_RST.waiting")
            if direct_reset_pending["request"]:
                cover.hit("PBUS_RST.request")
            if direct_reset_pending["full"]:
                cover.hit("PIPE_RST.full")
            if direct_reset_pending["stall"]:
                cover.hit("PIPE_RST.stall")
            direct_reset_pending = None

        previous_q = bool(previous_value("quiesce_i", False))
        q_start = known and q and not previous_q
        q_end = known and not q and previous_q

        if q_start:
            q_seen = True
            pending_q = []
            q_wait_access = False
            phase = ("ack" if values["bus_ack_i"] and request else
                     quiesce_phase(request, e5_access, e5_done,
                                   transaction))
            q_episode = {
                "phase": phase,
                "start": index,
                "beats": 0,
                "resets": 0,
            }
        if q_episode is not None and q:
            q_episode["beats"] += 1
        if q_end:
            if q_episode is not None and q_episode["resets"] >= 4:
                if q_episode["phase"] is not None:
                    pending_q.append(q_episode)
                q_wait_access = True
            q_episode = None
            q_seen = False

        if q_episode is not None and q and request and values["bus_ack_i"]:
            q_episode["ack_beats"] = q_episode["beats"]

        if q and idle and not request and any(
                _access(item) and not item.get("done")
                for item in model.stages[:5]):
            cover.hit("PBUS_IDLE.quiesce_wait")

        if idle_prev is not None and not q and not previous_q:
            if not idle_prev and idle and completed_access:
                cover.hit("PBUS_IDLE.drained")
        idle_prev = idle if expected.get("idle_o") is not None else None

        if q_end and q_episode is None and previous is not None:
            reset_count = 0
            for old in reversed(directed[max(0, index - 100):index]):
                if not old["inputs"].get("quiesce_i"):
                    break
                if not old["inputs"].get("rst_n"):
                    reset_count += 1
            if reset_count == 4:
                cover.hit("PIPE_ENV_QUIESCE.four")
            elif reset_count >= 5:
                cover.hit("PIPE_ENV_QUIESCE.more")
            if not previous["inputs"].get("rst_n"):
                cover.hit("PIPE_ENV_QUIESCE.immediate")
            else:
                cover.hit("PIPE_ENV_QUIESCE.later")

        if e5_access:
            if e5 is not e5_identity:
                e5_identity = e5
                e5_wait = 0
                e5_hold = 0
                e5_hold_valid = True
                e5_toggles = 0
                e5_done_prev_en = None
                e5_done_seen = False
            if not e5_done and not request:
                if values["en_i"] and not q:
                    if e5_wait == 0 and previous is not None:
                        if previous["inputs"]["en_i"]:
                            cover.hit("PBUS_START.immediate")
                    elif e5_wait >= 1 and previous is not None:
                        if not previous["inputs"]["en_i"]:
                            cover.hit("PBUS_START.after_wait")
                    if q_wait_access:
                        e5_meta["q_origin"] = pending_q[0] if pending_q else None
                        q_wait_access = False
                elif not values["en_i"] and not q:
                    e5_wait += 1
                    if not e5_meta.get("wait_stall"):
                        cover.hit("PBUS_STALL.wait_enable")
                        e5_meta["wait_stall"] = True
            if e5_done:
                if not step and not q:
                    if e5_done_prev_en is None and previous is not None:
                        e5_done_prev_en = previous["inputs"]["en_i"]
                    if (e5_done_prev_en is not None and
                            e5_done_prev_en != values["en_i"]):
                        e5_toggles += 1
                    e5_done_prev_en = values["en_i"]
                    e5_hold += 1
                    e5_done_seen = True
                    if not values["en_i"]:
                        e5_hold_valid = False
                elif step:
                    if e5_hold >= 2 and e5_hold_valid:
                        cover.hit("PBUS_DONE.hold")
                    if e5_toggles >= 2:
                        cover.hit("PIPE_ONCE.en_toggle")
                    if (not e5_done_seen and
                            expected.get("stall_o") == 0):
                        cover.hit("PIPE_ONCE.next_step")
                    e5_done_prev_en = None
                    e5_hold = 0
                    e5_hold_valid = True
                    e5_toggles = 0
                    e5_done_seen = True

        if transaction is not None:
            tx_meta = metadata(transaction["item"])
            tx_meta["q_origin"] = tx_meta.get("q_origin")
            if not tx_meta.get("started"):
                tx_meta["started"] = True
                cover.hit("PBUS_STALL.request")
            kind = _kind(transaction["item"])
            if values["bus_ack_i"] and transaction["age"] == 1:
                cover.hit("PBUS_ENV_ACK.early")
            if values["bus_ack_i"] and transaction["age"] >= 19:
                cover.hit("PBUS_ENV_ACK.late")
            address_name = "addr_a_i" if kind == "ld" else "addr_s_i"
            captured_address = transaction["item"].get(
                "addr_a" if kind == "ld" else "addr_s", 0)
            address_changed = bool(
                (int(values[address_name]) ^ int(captured_address)) & 0x7fffc)
            if kind == "st":
                data_changed_request = int(values["data_i"]) != int(
                    transaction["item"].get("data", 0))
                tx_meta["operands_changed"] = (
                    address_changed and data_changed_request)
            else:
                tx_meta["operands_changed"] = address_changed
            if previous is not None and previous["inputs"]["en_i"] and not values["en_i"]:
                tx_meta["enable_drop"] = True
            if values["bus_ack_i"]:
                tx_meta["ack"] = True
                tx_meta["ack_index"] = index
                tx_meta["ack_rdata"] = int(values["bus_rdata_i"])
                if kind == "ld":
                    cover.hit("PBUS_REQ.read")
                else:
                    cover.hit("PBUS_REQ.write")
                if kind == "ld":
                    changed_name = "PBUS_REQ.operands_changed_ld"
                else:
                    changed_name = "PBUS_REQ.operands_changed_st"
                if tx_meta["operands_changed"]:
                    cover.hit(changed_name)
                if tx_meta["enable_drop"]:
                    cover.hit("PBUS_DONE.enable_drop")
                address = int(captured_address)
                for bit in (0, 1, 19):
                    value = (address >> bit) & 1
                    cover.hit(f"PBUS_REQ.addr_{kind}_bit{bit}_{value}")
                if tx_meta.get("q_origin") is not None:
                    origin = tx_meta["q_origin"]
                    for phase in (origin["phase"],):
                        cover.hit(f"PBUS_QUIESCE.{phase}")
                    if origin.get("ack_beats", 0) >= 20:
                        cover.hit("PBUS_QUIESCE.long_ack")
                    pending_q = [item for item in pending_q if item is not origin]
                    q_wait_access = False
                if tx_meta.get("empty_after"):
                    cover.hit("PIPE_EMPTY.long")
                completed_access = True

        for wb_item in (e5, e6, e7):
            wb_meta = metadata(wb_item)
            if (wb_meta is None or not wb_meta.get("ack") or
                    index <= wb_meta.get("ack_index", index)):
                continue
            if wb_item is e5 or wb_item is e6:
                if not step:
                    wb_meta["wb_stalls"] += 1
            if int(values["bus_rdata_i"]) != int(wb_meta["ack_rdata"]):
                wb_meta["wb_data_changed"] = True
                if index == wb_meta["ack_index"] + 1:
                    wb_meta["data_changed"] = True

        if e7 is not None and _kind(e7) == "ld" and e7.get("done"):
            if e7 is not e7_identity:
                e7_identity = e7
                e7_stall = 0
            if not step:
                e7_stall += 1
            elif e7_stall:
                if e7_stall == 1:
                    cover.hit("PIPE_WB.stall_one")
                if e7_stall >= 2:
                    cover.hit("PIPE_WB.stall_many")
                e7_stall = 0
            if _writeback_present(expected):
                if e7_meta is not None and e7_meta.get("ack"):
                    if step and e7_meta.get("data_changed"):
                        cover.hit("PBUS_WB.data_change")
                    if (step and e7_meta.get("wb_stalls", 0) >= 2 and
                            e7_meta.get("wb_data_changed")):
                        cover.hit("PBUS_WB.stall_many")
        else:
            e7_identity = None
            e7_stall = 0

        if contiguous_pending is not None:
            if transaction is not None and values["bus_ack_i"]:
                first_kind, second_kind, second_item = contiguous_pending
                if transaction["item"] is second_item:
                    cover.hit(f"PBUS_START.contiguous_{first_kind}_{second_kind}")
                    contiguous_pending = None

        if e5_access and e5_done and step:
            next_item = model.stages[3]
            if _access(next_item):
                contiguous_pending = (_kind(e5), _kind(next_item), next_item)

        if not step and all(item is not None for item in model.stages):
            full_stall_run += 1
        elif step:
            if full_stall_run == 1:
                cover.hit("PIPE_STEP.stall_one")
            if full_stall_run >= 2:
                cover.hit("PIPE_STEP.stall_many")
            full_stall_run = 0
        else:
            full_stall_run = 0

        if step:
            ctl_entry = None
            step_run += 1
            if step_run >= 10:
                cover.hit("PIPE_STEP.continuous")
            is_real = bool(iss)
            if alternate_last is None or is_real != alternate_last:
                alternate_run = alternate_run + 1 if alternate_run else 1
            else:
                alternate_run = 1
            alternate_last = is_real
            if alternate_run >= 6:
                cover.hit("PIPE_STEP.alternating")
            if not iss:
                kinds = [_kind(model.stages[k]) for k in range(3)]
                if (all(item is not None for item in model.stages[:3]) and
                        (ctl.get("ld") or ctl.get("st"))):
                    if kinds[0] == kinds[1] == kinds[2]:
                        ctl_entry = {"kind": kinds[0],
                                     "control_valid": True,
                                     "remaining": (5 if kinds[0] == "none"
                                                   else 4)}
            if not iss:
                if empty_run == 0:
                    empty_eligible = completed_access
                if empty_eligible:
                    empty_run += 1
            else:
                if empty_eligible and empty_run >= 11 and (ctl.get("ld") or ctl.get("st")):
                    empty_access_pending = True
                empty_run = 0
                empty_eligible = False
        else:
            step_run = 0
            alternate_last = None
            alternate_run = 0

        for item in list(ctl_pending):
            if step:
                item["remaining"] -= 1
                if item["remaining"] <= 0:
                    if (item.get("control_valid") and
                            item["kind"] == "none"):
                        cover.hit("PIPE_CTL.none")
                    elif (not stall and item.get("control_valid") and
                          e5 is not None and _kind(e5) == item["kind"]):
                        cover.hit(f"PIPE_CTL.{item['kind']}")
                    ctl_pending.remove(item)
        if step and ctl_entry is not None:
            ctl_pending.append(ctl_entry)

        if not step and (ctl.get("ld") or ctl.get("st")):
            cover.hit("PIPE_CTL.stall")

        model.step(values)

        for item in model.stages:
            if item is not None:
                metadata(item)
        if empty_access_pending and model.stages[0] is not None:
            candidate = model.stages[0]
            if _access(candidate):
                metadata(candidate)["empty_after"] = True
            empty_access_pending = False

        previous = record

    return cover
