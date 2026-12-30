"""Sample complete access windows and reset boundaries from port history."""

from dataclasses import dataclass

from ct_cfg_model import REGIONS, SOURCES, target_of

ADDRESS_LIMIT = 1 << 20
RANGES = [(target, first, last & ~3)
          for target, regions in enumerate(REGIONS) for first, last in regions]
EDGES = ("first", "last", "before", "after")
DIRECTIONS = ("read", "write")


def gap_ranges():
    first_free = 0
    for first, last in sorted((first, last) for _, first, last in RANGES):
        if first_free < first:
            yield first_free, first - 4
        first_free = last + 4
    yield first_free, ADDRESS_LIMIT - 4


GAPS = tuple(gap_ranges())
POINTS = [
    "CFGM_ENV_T_1_one", "CFGM_ENV_T_1_varied", "CFGM_ENV_T_1_long",
    "CFGM_NONE_2_same_source", "CFGM_NONE_2_other_source",
    "CFGM_ACK_1_source_next", "CFGM_ACK_1_target_next",
    "CFGM_ERR_1", "CFGM_IDLE_OUT_1_between", "CFGM_IDLE_OUT_1_unmapped",
    "CFGM_IDLE_OUT_1_before_first", "CFGM_IDLE_OUT_1_reset",
    "CFGM_ONE_1", "CFGM_FAIR_1",
    "CFGM_ATOMIC_1_read", "CFGM_ATOMIC_1_write",
    "CFGM_RST_1_idle", "CFGM_RST_1_wait", "CFGM_RST_1_none",
    "CFGM_RST_1_first_target_request", "CFGM_RST_1_wait_later",
    "CFGM_RST_1_target_ack", "CFGM_RST_1_source_ack", "CFGM_RST_1_after_source_ack",
    "CFGM_RST_1_unmapped_source_ack", "CFGM_RST_1_after_unmapped_source_ack",
    "CFGM_RST_1_consecutive",
    "CFGM_PICK_1_arrival_first_target_request", "CFGM_PICK_1_arrival_wait",
    "CFGM_PICK_1_arrival_target_ack", "CFGM_PICK_1_arrival_source_ack",
    "CFG_ACK_1_target", "CFG_ACK_1_source_mapped_minimum", "CFG_ACK_1_source_unmapped_minimum",
    "CFG_ACK_2", "CFG_ACK_3",
    "CFG_ONCE_1_same", "CFG_ONCE_1_different", "CFG_ONCE_2", "CFG_ONCE_3",
    "CFG_RDATA_1", "CFG_RDATA_2", "CFG_RDATA_3",
    "CFG_RDATA_3_write",
]
POINTS += [f"CFGM_MAP_1_t{target}_{first:05x}_{edge}"
           for target, first, last in RANGES
           for edge, address in zip(EDGES, (first, last, first - 4, last + 4))
           if 0 <= address < ADDRESS_LIMIT]
POINTS += [f"CFGM_PICK_1_ptr{priority}_mask{mask}"
           for priority in range(3) for mask in range(1, 8)]
POINTS += [f"CFGM_PICK_1_after_none_ptr{priority}" for priority in range(3)]
POINTS += [f"CFGM_REQ_1_t{target}_{direction}"
           for target in range(len(REGIONS)) for direction in DIRECTIONS]
POINTS += [f"CFGM_REQ_2_offset{offset}" for offset in range(1, 4)]
POINTS += [f"CFGM_DONE_1_{source}_{direction}" for source in SOURCES for direction in DIRECTIONS]
POINTS += [f"CFGM_NONE_1_{source}" for source in SOURCES]
POINTS += [f"CFG_ENV_HOLD_1_{source}_{phase}" for source in SOURCES for phase in ("wait", "ack")]
POINTS += [f"CFG_ENV_HOLD_2_{source}" for source in SOURCES]
POINTS += [f"CFG_ENV_ADDR_1_t{target}_{first:05x}_{edge}"
           for target, first, _ in RANGES for edge in ("first", "last")]
POINTS += [f"CFG_RAZ_WI_1_{first:05x}_{direction}" for first, _ in GAPS for direction in DIRECTIONS]

EXCLUDED = {"CFG_RAZ_WI_2": "ct_cfg owns no registers or register fields"}


def mask(values, suffix):
    return sum(int(bool(values[f"{source}_{suffix}"])) << index
               for index, source in enumerate(SOURCES))


def payload(inputs, source):
    return tuple(inputs[f"{source}_{field}_i"] for field in ("we", "addr", "wdata"))


def target_payload(outputs):
    return tuple(outputs[f"t_{field}_o"] for field in ("we", "addr", "wdata"))


@dataclass
class Access:
    start: int
    source: str
    request_mask: int
    priority: int
    command: tuple
    target: int | None
    target_ack: int | None = None
    reply: int | None = None
    aborted: int | None = None


def observe(inputs, outputs):
    """Recover issue and completion windows, including requests aborted by reset."""
    accesses = []
    active = None
    priority = 0
    for index, (ins, outs) in enumerate(zip(inputs, outputs)):
        ack = mask(outs, "ack_o")
        if active is not None:
            if ins["t_ack_i"] & outs["t_req_o"]:
                active.target_ack = index
            if outs[f"{active.source}_ack_o"]:
                active.reply = index
                active = None
        if not ins["rst_n"]:
            if active is not None:
                active.aborted = index
            active = None
            priority = 0
        elif active is None:
            eligible = mask(ins, "req_i") & ~ack
            if eligible:
                chosen = next((priority + offset) % 3 for offset in range(3)
                              if eligible & (1 << ((priority + offset) % 3)))
                source = SOURCES[chosen]
                command = payload(ins, source)
                active = Access(index, source, eligible, priority, command, target_of(command[1]))
                accesses.append(active)
                priority = (chosen + 1) % 3
    return accesses


def sample_accesses(accesses, inputs, outputs, hit):
    delays = set()
    prior = None
    for access in accesses:
        if access.reply is None:
            prior = None
            continue
        start, end, source = access.start, access.reply, access.source
        write, address, data = access.command
        word = address & ~3
        direction = DIRECTIONS[write]
        response = outputs[end]
        requested = outputs[start + 1]["t_req_o"]
        source_value = response[f"{source}_rdata_o"]
        if access.target is None:
            if end != start + 2 or any(output["t_req_o"] for output in outputs[start + 1:end + 1]):
                prior = None
                continue
            hit(f"CFGM_NONE_1_{source}")
            hit("CFG_ACK_1_source_unmapped_minimum")
            if target_payload(outputs[start]) == target_payload(outputs[start + 1]) == target_payload(response):
                if (write, word, data) != target_payload(response):
                    hit("CFGM_IDLE_OUT_1_unmapped")
        else:
            if (access.target_ack != end - 1 or requested != 1 << access.target
                    or target_payload(outputs[start + 1]) != (write, word, data)):
                prior = None
                continue
            delay = access.target_ack - start - 1
            delays.add(delay)
            if delay == 1:
                hit("CFG_ACK_1_target")
                hit("CFG_ACK_1_source_mapped_minimum")
            if delay > 1:
                hit("CFG_ACK_2")
            if inputs[end]["rst_n"]:
                hit(f"CFGM_DONE_1_{source}_{direction}")
            hit(f"CFGM_REQ_1_t{access.target}_{direction}")
            if address & 3:
                hit(f"CFGM_REQ_2_offset{address & 3}")

        for target, first, last in RANGES:
            for edge, boundary in zip(EDGES, (first, last, first - 4, last + 4)):
                if word == boundary:
                    hit(f"CFGM_MAP_1_t{target}_{first:05x}_{edge}")
                    if edge in ("first", "last") and word == address and requested == 1 << target:
                        hit(f"CFG_ENV_ADDR_1_t{target}_{first:05x}_{edge}")

        hit(f"CFGM_PICK_1_ptr{access.priority}_mask{access.request_mask}")
        if response[f"{source}_ack_o"] and not write and source_value:
            hit("CFG_RDATA_1")
        if response[f"{source}_ack_o"] and write and not source_value:
            hit("CFG_RDATA_2")
        if all(inputs[index][f"{source}_req_i"] and payload(inputs[index], source) == access.command
               for index in range(start, end)):
            hit(f"CFG_ENV_HOLD_1_{source}_wait")
            if inputs[end]["rst_n"] and inputs[end][f"{source}_req_i"] and payload(inputs[end], source) == access.command:
                hit(f"CFG_ENV_HOLD_1_{source}_ack")

        if prior is not None and not any(not ins["rst_n"] for ins in inputs[prior.reply:start + 1]):
            sample_pair(prior, access, inputs, outputs, hit)
        if access.target is not None:
            sample_arrivals(access, inputs, hit)
        prior = access

    if 1 in delays:
        hit("CFGM_ENV_T_1_one")
    if len(delays & set(range(2, 20))) >= 3:
        hit("CFGM_ENV_T_1_varied")
    if any(20 <= delay <= 99 for delay in delays):
        hit("CFGM_ENV_T_1_long")


def sample_pair(prior, access, inputs, outputs, hit):
    start, end = access.start, prior.reply
    separation = start - end
    if prior.target is None and access.request_mask == 7:
        hit(f"CFGM_PICK_1_after_none_ptr{access.priority}")
    if (prior.target is None and access.target is None and prior.command[0] and not access.command[0]
            and prior.command[1] >> 2 == access.command[1] >> 2
            and not outputs[end][f"{prior.source}_rdata_o"]
            and not outputs[access.reply][f"{access.source}_rdata_o"]):
        word = access.command[1] & ~3
        first = next(first for first, last in GAPS if first <= word <= last)
        for direction in DIRECTIONS:
            hit(f"CFG_RAZ_WI_1_{first:05x}_{direction}")

    if access.target is not None and separation == 0:
        hit("CFGM_ACK_1_target_next")
        if prior.target is None:
            hit("CFGM_NONE_2_other_source")
    if separation == 1:
        hit("CFGM_ACK_1_source_next")
        if access.source == prior.source:
            same = access.command == prior.command
            hit("CFG_ONCE_1_same" if same else "CFG_ONCE_1_different")
            if same and access.target is not None and prior.target_ack is not None:
                window = range(prior.start + 1, access.reply)
                target_mask = 1 << access.target
                if (access.target_ack is not None
                        and sum(bool(inputs[i]["t_ack_i"] & target_mask) for i in window) == 2
                        and all(outputs[i]["t_req_o"] == target_mask
                                for a in (prior, access) for i in range(a.start + 1, a.target_ack + 1))
                        and not any(out["t_req_o"] for out in outputs[prior.target_ack + 1:start + 1])):
                    hit(f"CFGM_ATOMIC_1_{DIRECTIONS[access.command[0]]}")
            if prior.target is None and access.target is not None:
                hit("CFGM_NONE_2_same_source")

    if (separation >= 4 and all(not mask(inputs[i], "req_i") and not mask(outputs[i], "ack_o")
                                and not outputs[i]["t_req_o"] for i in range(end + 1, start))):
        hit("CFG_ONCE_3")


def sample_arrivals(access, inputs, hit):
    launch, target_ack, reply = access.start + 1, access.target_ack, access.reply

    def newly_asserted(index):
        return mask(inputs[index], "req_i") & ~mask(inputs[index - 1], "req_i")

    for point, indexes in (
        ("first_target_request", (launch,)), ("wait", range(launch + 1, target_ack)),
        ("target_ack", (target_ack,)), ("source_ack", (reply,)),
    ):
        if any(inputs[i]["rst_n"] and newly_asserted(i) for i in indexes):
            hit(f"CFGM_PICK_1_arrival_{point}")


def sample_resets(accesses, inputs, outputs, hit):
    cancelled = {a.aborted: a for a in accesses if a.aborted is not None}
    replied = {a.reply: a for a in accesses if a.reply is not None}
    for index in range(1, len(inputs) - 1):
        if inputs[index]["rst_n"]:
            continue
        if not inputs[index - 1]["rst_n"]:
            hit("CFGM_RST_1_consecutive")
        if not inputs[index + 1]["rst_n"]:
            continue
        recovery = [a for a in accesses if a.start >= index + 1 and a.reply is not None
                    and all(ins["rst_n"] for ins in inputs[index + 1:a.reply + 1])]
        held = [a for a in recovery if inputs[index][f"{a.source}_req_i"]
                and inputs[index + 1][f"{a.source}_req_i"]
                and payload(inputs[index], a.source) == payload(inputs[index + 1], a.source) == a.command]
        if target_payload(outputs[index]) != (0, 0, 0) and target_payload(outputs[index + 1]) == (0, 0, 0):
            hit("CFGM_IDLE_OUT_1_reset")

        abort = cancelled.get(index)
        reply = replied.get(index)
        previous = replied.get(index - 1)
        if abort is None and reply is None and held and not outputs[index]["t_req_o"]:
            hit("CFGM_RST_1_idle")
        if abort is not None and any(a.source == abort.source and a.command == abort.command for a in held):
            if abort.target is None:
                hit("CFGM_RST_1_none")
            elif outputs[index]["t_req_o"] == 1 << abort.target and not mask(outputs[index + 1], "ack_o"):
                hit("CFGM_RST_1_wait")
                if abort.target_ack == index:
                    hit("CFGM_RST_1_target_ack")
                else:
                    hit("CFG_ACK_3")
                    point = "first_target_request" if index == abort.start + 1 else "wait_later"
                    hit(f"CFGM_RST_1_{point}")

        if reply is not None and inputs[index - 1]["rst_n"] and not inputs[index][f"{reply.source}_req_i"]:
            hit(f"CFG_ENV_HOLD_2_{reply.source}")
            hit("CFGM_RST_1_source_ack" if reply.target is not None else "CFGM_RST_1_unmapped_source_ack")
            if reply.target is not None:
                if reply.command[0] and not outputs[index][f"{reply.source}_rdata_o"]:
                    hit("CFG_RDATA_3_write")
                if not reply.command[0] and outputs[index][f"{reply.source}_rdata_o"]:
                    hit("CFG_RDATA_3")
        if (previous is not None and inputs[index - 1]["rst_n"]
                and inputs[index - 1][f"{previous.source}_req_i"]
                and payload(inputs[index - 1], previous.source) == previous.command
                and any(a.source == previous.source and a.command == previous.command for a in held)):
            hit("CFG_ONCE_2")
            point = "after_source_ack" if previous.target is not None else "after_unmapped_source_ack"
            hit(f"CFGM_RST_1_{point}")


def sample(cycles, hit):
    """Sample only the driven inputs and observed outputs of a directed trace."""
    inputs = [cycle["in"] for cycle in cycles]
    outputs = [cycle["out"] for cycle in cycles]
    accesses = observe(inputs, outputs)
    sample_accesses(accesses, inputs, outputs, hit)
    sample_resets(accesses, inputs, outputs, hit)

    forwarded = [a for a in accesses if a.target_ack is not None and a.reply is not None]
    for previous, current in zip(forwarded, forwarded[1:]):
        if any(not ins["rst_n"] for ins in inputs[previous.reply:current.start + 1]):
            continue
        held = target_payload(outputs[previous.start + 1])
        gap = outputs[previous.reply:current.start + 1]
        if held != target_payload(outputs[current.start + 1]) and all(
            not out["t_req_o"] and target_payload(out) == held for out in gap
        ):
            hit("CFGM_IDLE_OUT_1_between")
    if forwarded and all(not out["t_req_o"] and target_payload(out) == (0, 0, 0)
                         for out in outputs[1:forwarded[0].start + 1]):
        hit("CFGM_IDLE_OUT_1_before_first")

    complete = [a for a in accesses if a.reply is not None]
    for first, middle, last in zip(complete, complete[1:], complete[2:]):
        window = range(first.start, last.reply + 1)
        if all(inputs[i]["rst_n"] and mask(inputs[i], "req_i") == 7 for i in window):
            if all(outputs[i]["t_req_o"].bit_count() <= 1 for i in window):
                hit("CFGM_ONE_1")
            if len({first.source, middle.source, last.source}) == 3:
                hit("CFGM_FAIR_1")
    if len(outputs) > 1 and all(not out["cfg_err_o"] and not out["cp_err_o"] for out in outputs[1:]):
        hit("CFGM_ERR_1")
