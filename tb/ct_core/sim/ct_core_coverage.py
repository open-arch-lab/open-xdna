"""Coverage witnessed by pin transactions and retired instruction markers."""

from collections import defaultdict
from itertools import islice

from ct_core_generate import (DUMP_FINAL, DUMP_MID, ENCODINGS, FLOW, LOCK_MEMORY_CASES,
                              TEMPLATES, ERROR_WORD, VECTOR_ROWS, packet_writebacks)
from ct_core_model import CONTROL, PM_BASE
from ct_core_isa import TIER2
from ct_core_program import encoding_profile, decode, packet_at, packet_layout, packet_write_targets


def compiled_point(name):
    return "CCORE_ISA_5_" + name.replace(".", "_")


def plan(programs):
    points = {
        "CCORE_ENV_RST_1_EXACT": "Four consecutive reset cycles followed by release",
        "CCORE_ENV_RST_1_LONG": "More than four reset cycles followed by release",
        "CCORE_ENV_PROG_1": "Loop-end marker retires repeatedly and its successor takes the transfer",
        "CCORE_ENV_PROG_2": "Five observable delay slots precede each retired loop-end marker",
        "CCORE_ENV_PROG_3_ADJACENT": "Two slots at the same stage write adjacent registers",
        "CCORE_ENV_PROG_3_STAGED": "Two slots at different stages both write the same register",
        "CCORE_ISA_1_COUNTER_SAMPLE": "Both words of the timer are sampled on the marked edge",
        "CCORE_ISA_4": "Generated program halts after its register dump commits",
        "CCORE_TIMING_FREE_1": "Three complete runs of one image with short, variable and long grants",
        "CCORE_TIMING_FREE_1_RANDOM": "Three complete runs of the same mixed segment at different delays",
        "CCORE_CYCLES_1": "All 24 markers retire on consecutive cycles with no stall",
        "CCORE_CYCLES_3_NEST": "The same inner loop completes under two outer branch iterations",
        "CCORE_CYCLES_3_CALL": "Both call and return events retire",
        "CCORE_CYCLES_4": "The unsupported encoding halts with an error and never retires",
        "CCORE_CYCLES_5": "A release keeps halt pending after the eleven drain advances",
        "CCORE_SOFT_RST_1_RANDOM": "An active generated program receives a soft reset",
        "CCORE_SOFT_RST_2": "Software starts the retained image after soft reset and sees done",
        "CCORE_RST_1_ACTIVE": "Tile reset is sampled while the core was running",
        "CCORE_RST_1_HALTED": "Tile reset is sampled while done is held",
        "CCORE_RST_2": "At least 32 quiet cycles after reset release",
    }
    if TIER2:
        for row in VECTOR_ROWS:
            points[f"CCORE_ISA_1_{row}"] = f"Execute directed {row} and check its register dump"
        for cause in ("4x", "compr", "sparse"):
            points[f"CCORE_CYCLES_2_{cause}"] = f"Isolated {cause} wait with immediate memory grants"
        for form in ("vst", "reg"):
            points[f"CCORE_ISA_2_{form}"] = f"Four reads and checked SRS {form} in the same bundle"
        points["CCORE_SOFT_RST_1_VECTOR"] = "Resume after pause and reset a vector load train"
        points["CCORE_ISA_4_VECTOR"] = "Random tier-two catalog with full dumps"
        points["CCORE_TIMING_FREE_1_VECTOR"] = "The same vector program at three response speeds"
    else:
        for row in ENCODINGS:
            points[f"CCORE_ISA_3_{row}"] = f"Tier-one-only execution of {row}"
    for value in range(8):
        points[f"CCORE_ENV_STRAP_1_{value}"] = f"Reset release with neighbor mask {value}"
    for row in ENCODINGS:
        points[f"CCORE_ISA_1_{row}"] = f"Retirement marker after the directed {row} encoding"
    for template in TEMPLATES:
        points[f"CCORE_ISA_1_TEMPLATE_{template}"] = f"Marker following {template}"
    for name in programs:
        points[compiled_point(name)] = f"{name} halts and matches its C output"
    for reason in ("mem", "lock", "lockq", "ss", "ms", "cget", "cput", "bus"):
        points[f"CCORE_CYCLES_2_{reason}"] = f"{reason} is the only operation waiting"
    for reason in ("mem", "lock", "ss", "ms", "cget", "cput", "bus"):
        points[f"CCORE_SOFT_RST_1_{reason}"] = f"Soft reset while {reason} is outstanding"
    for kind, distances in LOCK_MEMORY_CASES.items():
        for distance in distances:
            for timing in ("immediate", "delayed"):
                rule = 1 if kind.startswith("acq") else 2
                name = f"CCORE_LOCK_MEM_{rule}_{kind}_{distance}_{timing}"
                points[name] = f"{kind} separated by {distance} packages with {timing} grant"
    return points


def instructions(cycles):
    return [(cycle["index"], cycle["out"]["cevt_o"]) for cycle in cycles
            if cycle["out"]["cevt_o"]["instr"] or any(cycle["out"]["cevt_o"]["iev"].values())]


def configs(cycles, selection):
    return [cycle for cycle in cycles if cycle["in"]["cfg_req_i"] == 1 << selection
            and cycle["out"]["cfg_ack_o"] & (1 << selection) and cycle["in"]["cfg_we_i"]
            and cycle["in"]["rst_n"]]


def commits(cycles):
    previous = None
    first = {}
    for cycle in cycles:
        t, i, o = cycle["index"], cycle["in"], cycle["out"]
        requests = o["dm_req_o"]
        if previous is not None:
            for port, (req, rsp) in enumerate(zip(requests, i["dm_rsp_i"])):
                old = previous[port]
                if old["req"] and req["commit"] and rsp["gnt"] and rsp["gtag"] == old["tag"]:
                    key = port, old["tag"], old["addr"]
                    yield t, port, old, t - first.pop(key, t - 1)
        if i["rst_n"]:
            for port, req in enumerate(requests):
                if req["req"]:
                    first.setdefault((port, req["tag"], req["addr"]), t)
        else:
            first.clear()
        previous = requests


def grant_delays(trial):
    """Time each consecutive request train to its grant, including void grants."""
    pending = {}
    for previous, current in zip(trial, trial[1:]):
        for port, (req, rsp) in enumerate(zip(previous["out"]["dm_req_o"], current["in"]["dm_rsp_i"])):
            if not req["req"]:
                pending.pop(port, None)
                continue
            identity = req["tag"], req["addr"], req["we"]
            if port not in pending or pending[port][0] != identity:
                pending[port] = identity, previous["index"]
            if rsp["gnt"] and rsp["gtag"] == req["tag"]:
                yield current["index"] - pending.pop(port)[1]


def transfers(cycle):
    i, o = cycle["in"], cycle["out"]
    return (any(req["req"] or req["commit"] for req in o["dm_req_o"])
            or any(req["req"] for req in o["lk_req_o"]) or i["lk_gnt_i"]
            or o["bus_req_o"] or o["ss_ready_o"] and i["ss_i"]["tvalid"]
            or o["ms_o"]["tvalid"] or any(o[f"casc_{d}_valid_o"] for d in ("s", "e"))
            or any(i[f"casc_{d}_valid_i"] for d in ("n", "w")))


def reset_points(cycles, hit):
    previous = None
    low = quiet = 0
    for cycle in cycles:
        i, o = cycle["in"], cycle["out"]
        if not i["rst_n"]:
            if previous is not None and previous["in"]["rst_n"]:
                before = previous["out"]
                if before["cevt_o"]["active"] and not before["core_done_o"]:
                    hit("CCORE_RST_1_ACTIVE")
                if o["core_done_o"]:
                    hit("CCORE_RST_1_HALTED")
            low += 1
            quiet = 0
        elif low:
            if low >= 4:
                hit("CCORE_ENV_RST_1_EXACT" if low == 4 else "CCORE_ENV_RST_1_LONG")
                hit(f"CCORE_ENV_STRAP_1_{i['nbr_i']}")
                quiet = 1
            low = 0
        if quiet:
            if transfers(cycle) or i["cfg_req_i"] or o["cevt_o"]["active"]:
                quiet = 0
            elif quiet == 32:
                hit("CCORE_RST_2")
                quiet = 0
            else:
                quiet += 1
        previous = cycle


def catalog_hits(cycles, events, hit):
    image = {c["in"]["cfg_addr_i"] - PM_BASE: c["in"]["cfg_wdata_i"] for c in configs(cycles, 0)}
    markers = [evt["instr"] for _, evt in events if evt["instr"]]
    if len(markers) < len(TEMPLATES):
        return
    pc = 0
    previous_packet = None
    if not image:
        return
    limit = max(image)
    names = set()
    cursor = 0
    while cursor <= limit:
        packet, length = packet_at(image, cursor)
        names.update(encoding_profile(packet)[1])
        cursor += length
        if decode(packet)["sys_o"] & 16:
            break
    if ENCODINGS.keys() - names:
        return
    templates = list(TEMPLATES.values())
    for index in range(len(templates)):
        # The initial register/vector setup has no instruction events.
        while pc < limit:
            raw, length = packet_at(image, pc)
            pc += length
            if decode(raw)["sys_o"] & 15:
                break
            previous_packet = raw
        matching = [t.name for t in templates if previous_packet is not None
                    and t.name == packet_layout(previous_packet)[0]]
        if raw and matching == [templates[index].name] and markers[index] == 1 << (index % 4):
            hit(f"CCORE_ISA_1_TEMPLATE_{matching[0]}")
    rows = [row for row in ENCODINGS if row not in FLOW]
    suffix = []
    for index, row in enumerate(rows):
        if row == "EVENT":
            suffix.append(1)
        suffix.append(1 << (index % 4))
    if markers[-len(suffix):] == suffix:
        for row in rows:
            hit(f"CCORE_ISA_1_{row}")
    calls = sum(evt["iev"]["call"] for _, evt in events)
    returns = sum(evt["iev"]["ret"] for _, evt in events)
    prefix = markers[len(TEMPLATES):]
    if prefix[:5] == [2] * 5 and 8 not in prefix[:5]:
        for row in FLOW[:5]:
            hit(f"CCORE_ISA_1_{row}")
    if calls == returns == 2:
        for row in ("JL", "JL_IND", "RET"):
            hit(f"CCORE_ISA_1_{row}")
    hit("CCORE_ISA_1_DONE")


def lock_hits(cycles, label, hit):
    _, _, kind, distance = label.split()
    distance = int(distance)
    read = kind == "acq_load"
    acquire = kind.startswith("acq")
    begin = 0
    for end, cycle in enumerate(cycles):
        if not cycle["out"]["core_done_o"]:
            continue
        trial = cycles[begin:end + 1]
        begin = end + 1
        locks = [c for c in trial if c["in"]["rst_n"] and c["out"]["lk_req_o"][3]["req"]]
        grants = [c for c in locks if c["in"]["lk_gnt_i"] & 8]
        if len(grants) != 1:
            continue
        first, grant = locks[0]["index"], grants[0]["index"]
        lock = locks[0]["out"]["lk_req_o"][3]
        channel = 0 if read else 2
        matches = [(t, delay) for t, port, req, delay in commits(trial)
                   if port == 9 + channel and req["addr"] == 8
                   and req["we"] == int(not read) and bool(req["wide"]) == (kind in ("rel_vector", "rel_srs"))
                   and ((req["tag"] >> 2) - lock["tag"]) % 16 == (distance if acquire else -distance) % 16]
        if len(matches) != 1 or lock["id"] != 1 or lock["op"] != acquire:
            continue
        commit, mem_delay = matches[0]
        if acquire and distance >= 4:
            assert commit > grant, f"CCORE_LOCK_MEM: {kind}/{distance} commit {commit} <= grant {grant}"
        if not acquire:
            assert commit < first, f"CCORE_LOCK_MEM: {kind}/{distance} request {first} <= commit {commit}"
        delay = grant - first if acquire else mem_delay
        if delay == 1 or delay >= 12:
            rule = 1 if acquire else 2
            timing = "immediate" if delay == 1 else "delayed"
            hit(f"CCORE_LOCK_MEM_{rule}_{kind}_{distance}_{timing}")


def completed_runs(cycles):
    starts = {c["index"] for c in configs(cycles, 1) if c["in"]["cfg_addr_i"] == CONTROL
              and c["in"]["cfg_wdata_i"] == 1}
    begin = None
    for index, c in enumerate(cycles):
        if not c["in"]["rst_n"]:
            begin = None
        elif c["index"] in starts and begin is None:
            begin = index
        if begin is not None and c["out"]["core_done_o"]:
            yield cycles[begin:index + 1]
            begin = None


def register_dumps(trial):
    addresses = set()
    for _, port, req, _ in commits(trial):
        if req["we"] and port == 11:
            row = (req["addr"] & ~1) * 16
            addresses.update(row + 4 * lane for lane in range(8) if req["wmask"] & (1 << lane))
    # Scalar/special, vector halves, Q and accumulator quarters.
    ranges = ((0, 0x1a4), (0x200, 0x500), (0x600, 0x640), (0x800, 0xc80))
    return all(address in addresses for base in (DUMP_MID, DUMP_FINAL)
               for first, stop in ranges for address in range((base & 0xffff) + first,
                                                               (base & 0xffff) + stop, 4))


def timing_replays(replays):
    if len(replays) != 3:
        return False
    waits = []
    immediate = False
    for trial in replays:
        writes = [(port, delay) for _, port, req, delay in commits(trial) if req["we"]]
        if {port // 3 for port, _ in writes} != set(range(4)):
            return False
        if not all(any(match(c["in"], c["out"]) for c in trial) for match in (
                lambda i, o: i["lk_gnt_i"],
                lambda i, o: i["bus_ack_i"] and o["bus_req_o"],
                lambda i, o: i["ss_i"]["tvalid"] and o["ss_ready_o"],
                lambda i, o: i["ms_ready_i"] and o["ms_o"]["tvalid"],
                lambda i, o: i["casc_w_valid_i"] and o["casc_w_ready_o"],
                lambda i, o: i["casc_e_ready_i"] and o["casc_e_valid_o"])):
            return False
        if not waits:
            immediate = all(rsp["gnt"] for previous, current in zip(trial, trial[1:])
                            for request, rsp in zip(previous["out"]["dm_req_o"], current["in"]["dm_rsp_i"])
                            if request["req"])
        waits.append({delay for _, delay in writes})
    return immediate and len(waits[1]) > 1 and max(waits[2]) >= 12


def unsupported_halt(cycles, events):
    load = [c["index"] for c in configs(cycles, 0)
            if c["in"]["cfg_addr_i"] == PM_BASE and c["in"]["cfg_wdata_i"] == ERROR_WORD]
    starts = [c["index"] for c in configs(cycles, 1)
              if c["in"]["cfg_addr_i"] == CONTROL and c["in"]["cfg_wdata_i"] == 1]
    if not load or not starts or load[-1] >= starts[-1]:
        return False
    trial = cycles[starts[-1]:]
    return (not any(t >= starts[-1] for t, _ in events)
            and any(c["out"]["core_error_halt_o"] for c in trial)
            and all(not c["out"]["core_done_o"] for c in trial)
            and any(c["in"]["cfg_req_i"] == 2 and c["in"]["cfg_addr_i"] == 0x32004
                    and not c["in"]["cfg_we_i"] and c["out"]["cfg_ack_o"] & 2
                    and c["out"]["cfg_rdata_o"][1] == 1 << 19 for c in trial))


def late_idle_halt(cycles):
    events = instructions(cycles)
    markers = [t for t, evt in events if evt["instr"]]
    release = [t for t, evt in events if evt["iev"]["rel"]]
    if (len(markers) != 24 or markers[-1] - markers[0] != 23
            or release != [markers[-1] + 12] or any(c["out"]["core_stall_o"] for c in cycles)):
        return False
    due = markers[-1] + 23
    requests = [c["index"] for c in cycles if c["out"]["lk_req_o"][3]["req"]]
    grants = [c["index"] for c in cycles if c["in"]["lk_gnt_i"] & 8]
    if len(grants) != 1 or grants[0] <= due or requests != list(range(release[0] + 1, grants[0] + 1)):
        return False
    done = cycles[-1]["index"]
    assert done == grants[0] + 3, f"CTRL_HALT: grant at {grants[0]}, expected halt three cycles later, got {done}"
    return True


def packet_writeback_hits(cycles, kind, hit):
    trial = next(completed_runs(cycles), None)
    if trial is None:
        return
    image, pc, values = packet_writebacks(kind)
    loaded = {c["in"]["cfg_addr_i"] - PM_BASE: c["in"]["cfg_wdata_i"] for c in configs(cycles, 0)}
    if any(loaded.get(addr) != word for addr, word in image.items()):
        return
    raw, _ = packet_at(loaded, pc)
    other = ("mv", 1, "r9") if kind == "adjacent" else ("mv", 2, "r8")
    targets = set(packet_write_targets(packet_layout(raw)[1]))
    if not {("alu", 1, "r8"), other} <= targets:
        return
    events = instructions(trial)
    markers = [(t, event["instr"]) for t, event in events if event["instr"]]
    stores = [t for t, event in events if event["iev"]["store"]]
    if ([value for _, value in markers] != [1, 2] or len(stores) != 2
            or not (markers[0][0] < stores[0] < stores[1] < markers[1][0])):
        return
    writes = list(commits(trial))
    if len(writes) != len(values):
        return
    for lane, (_, port, req, _) in enumerate(writes):
        datum = (req["wdata"] >> (32 * lane)) & 0xffffffff
        if port != 11 or not req["we"] or req["addr"] or req["wmask"] != 1 << lane or datum != values[lane]:
            return
    hit(f"CCORE_ENV_PROG_3_{kind.upper()}")


def isolated_hits(cycles, reason, hit):
    if reason in ("none", "late_idle"):
        trial = next(completed_runs(cycles), [])
        if not trial:
            return
        if reason == "late_idle":
            if late_idle_halt(trial):
                hit("CCORE_CYCLES_5")
            return
        markers = [(t, e["instr"]) for t, e in instructions(trial)]
        if (len(markers) == 24 and [m for _, m in markers] == [1 << (i % 4) for i in range(24)]
                and markers[-1][0] - markers[0][0] == 23
                and not any(c["out"]["core_stall_o"] for c in trial)):
            last = trial[-1]["index"]
            # Seven trailing NOPs precede DONE and its four following packets.
            elapsed = last - markers[-1][0]
            # The marker is visible two cycles after issue. The next 12 packets
            # bring f+N to 13 cycles after its issue.
            assert elapsed == 23, f"CTRL_HALT: last event to halt was {elapsed} cycles, expected 23"
            hit("CCORE_CYCLES_1")
        return
    kinds = {"mem": "mem", "lock": "lock", "ss": "strm", "ms": "strm", "cget": "casc", "cput": "casc"}
    reached = False
    for cycle in cycles:
        i, o = cycle["in"], cycle["out"]
        if not o["core_stall_o"]:
            continue
        causes = {name for name in ("mem", "lock", "strm", "casc") if o["cevt_o"][f"stall_{name}"]}
        if reason in kinds:
            reached |= causes == {kinds[reason]}
        elif reason == "bus":
            reached |= not causes and bool(o["bus_req_o"] and not i["bus_ack_i"])
        elif reason == "lockq":
            reached |= not causes and any(req["req"] for req in o["lk_req_o"])
    if reached:
        hit(f"CCORE_CYCLES_2_{reason}")


def isolated_vector_hits(cycles, reason, hit):
    from ct_core_vectors import isolated_vector
    trial = next(completed_runs(cycles), [])
    loaded = {c["in"]["cfg_addr_i"] - PM_BASE: c["in"]["cfg_wdata_i"] for c in configs(cycles, 0)}
    if not trial or loaded != isolated_vector(reason):
        return
    transfers = list(commits(trial))
    reads = [(t, port, req) for t, port, req, _ in transfers if not req["we"]]
    writes = [req for _, _, req, _ in transfers if req["we"]]
    waits = [c for c in trial if c["out"]["core_stall_o"]]
    assert all(delay == 1 for _, _, _, delay in transfers), "non-immediate DM in isolated test"
    if not reason.startswith("4x"):
        assert len(waits) == 1 and not any(waits[0]["out"]["cevt_o"][f"stall_{k}"]
                                           for k in ("mem", "strm", "casc", "lock")), "DCMP_STALL_MASK"
        if len(reads) == len(writes) == 2 and writes[0]["wmask"] == 255:
            hit(f"CCORE_CYCLES_2_{reason}")
        return
    assert len(waits) == 1 and waits[0]["out"]["cevt_o"]["stall_mem"], "LSU_4X_SECOND"
    lanes = reads[-4:]
    if ([port for _, port, _ in lanes] != [9, 10, 9, 10] or not writes
            or len({req["tag"] >> 2 for _, _, req in lanes}) != 1
            or [t - lanes[0][0] for t, _, _ in lanes] != [0, 0, 1, 1]):
        return
    if reason == "4x":
        hit("CCORE_CYCLES_2_4x")
    elif len(writes) == 2 and all(req["wmask"] == 255 for req in writes):
        same = (writes[0]["tag"] >> 2) == (lanes[0][2]["tag"] >> 2)
        if same == reason.endswith("vst"):
            hit("CCORE_ISA_2_" + reason.split("_")[1])


def vector_hits(cycles, hit):
    image = {c["in"]["cfg_addr_i"] - PM_BASE: c["in"]["cfg_wdata_i"] for c in configs(cycles, 0)}
    trial = next(completed_runs(cycles), [])
    if not trial or not register_dumps(trial):
        return
    names = set()
    pc = 0
    while pc <= max(image):
        raw, length = packet_at(image, pc)
        names.update(encoding_profile(raw)[1])
        if decode(raw)["sys_o"] & 16:
            break
        pc += length
    markers = [evt["instr"] for _, evt in instructions(trial) if evt["instr"]]
    count = sum(not r.mnemonic.startswith(("vldb.sparse", "vldb.compr", "vldb.4x"))
                for r in VECTOR_ROWS.values())
    if markers[-count:] == [1 << (n % 4) for n in range(count)]:
        for row in names & VECTOR_ROWS.keys():
            hit(f"CCORE_ISA_1_{row}")


def sample(cycles, hit, stalled_operation, three_speeds):
    if not cycles:
        return
    unique = set()
    reset_points(cycles, unique.add)
    label = cycles[0]["label"]
    complete = any(c["out"]["core_done_o"] and c["in"]["rst_n"] for c in cycles)
    if not complete:
        for point in unique:
            hit(point)
        return
    events = instructions(cycles)
    if label.startswith(("compiled_", "long_")):
        starts = [c["index"] for c in configs(cycles, 1) if c["in"]["cfg_addr_i"] == CONTROL
                  and c["in"]["cfg_wdata_i"] == 1]
        name = next(field.removeprefix("compiled_") for field in label.split() if field.startswith("compiled_"))
        if len(starts) == len(list(completed_runs(cycles))) == (3 if name in three_speeds else 1):
            unique.add(compiled_point(name))
            waits = defaultdict(list)
            for t, _, _, delay in commits(cycles):
                part = sum(start < t for start in starts)
                waits[part].append(delay)
            if waits[1] and waits[2] and waits[3]:
                immediate = all(rsp["gnt"] for previous, current in zip(cycles, cycles[1:])
                                if previous["in"]["rst_n"] and starts[0] < previous["index"] < starts[1]
                                for request, rsp in zip(previous["out"]["dm_req_o"], current["in"]["dm_rsp_i"])
                                if request["req"])
                if immediate and len(set(waits[2])) > 1 and max(waits[3]) >= 12:
                    unique.add("CCORE_TIMING_FREE_1")
    elif label == "program address wrap and invalid instruction":
        if unsupported_halt(cycles, events):
            unique.add("CCORE_CYCLES_4")
    elif label == "timer sample":
        marker = next((t for t, e in events if e["instr"] == 4), None)
        if marker is not None and marker:
            want = cycles[marker - 1]["in"]["cntr_i"]
            stores = [req for _, _, req, _ in commits(cycles) if req["we"]]
            if len(stores) == 2:
                got = [req["wdata"] >> (32 * lane) & 0xffffffff for lane, req in enumerate(stores)]
                if got == [want & 0xffffffff, want >> 32]:
                    unique.add("CCORE_ISA_1_COUNTER_SAMPLE")
    elif label.startswith("packet writebacks "):
        packet_writeback_hits(cycles, label.split()[2], unique.add)
    elif label.startswith("unit_"):
        isolated_vector_hits(cycles, label[5:], unique.add)
    elif label == "vectors catalog":
        vector_hits(cycles, unique.add)
    elif label == "tier-one catalog" and list(completed_runs(cycles)):
        catalog_hits(cycles, events, unique.add)
        if not TIER2:
            unique.update(f"CCORE_ISA_3_{row}" for row in ENCODINGS if f"CCORE_ISA_1_{row}" in unique)
    elif label == "aligned loops and calls":
        starts = [t for t, evt in events if evt["instr"] == 2]
        stores = [t for t, evt in events if evt["iev"]["store"]]
        branches = [t for t, evt in events if evt["instr"] == 4]
        if len(starts) == 6 and len(stores) >= 30:
            if sum(sum(a < t <= b for t in stores) >= 5 for a, b in zip([-1] + starts, starts)) >= 5:
                unique.add("CCORE_ENV_PROG_2")
            if len(branches) >= 4 and starts[2] < branches[0] < starts[3] < starts[5] < branches[1]:
                unique.update(("CCORE_ENV_PROG_1", "CCORE_CYCLES_3_NEST"))
        if sum(evt["iev"]["call"] for _, evt in events) == sum(evt["iev"]["ret"] for _, evt in events) == 2:
            unique.add("CCORE_CYCLES_3_CALL")
    elif label.startswith("isolated "):
        isolated_hits(cycles, label.split()[1], unique.add)
    elif label.startswith("lock ordering "):
        lock_hits(cycles, label, unique.add)
    elif label.startswith("random "):
        runs = list(completed_runs(cycles))
        trials = runs[:4]
        if TIER2 and len(runs) >= 9 and all(register_dumps(t) for t in runs[-3:]):
            unique.add("CCORE_ISA_4_VECTOR")
            control = [(c["index"], c["in"]["cfg_wdata_i"]) for c in configs(runs[-3], 1)
                       if c["in"]["cfg_addr_i"] == CONTROL]
            if [value for _, value in control] == [1, 0, 1, 2, 1]:
                loads = [t for t, _, req, _ in commits(runs[-3]) if not req["we"] and req["wide"]]
                if any(t < control[1][0] for t in loads) and any(
                        control[2][0] < t <= control[3][0] for t in loads):
                    unique.add("CCORE_SOFT_RST_1_VECTOR")
            # Discard the aborted prefix only for the three-run comparison.
            # A request at t with gnt at t+1 is immediate even if commit=0.
            restart = control[-1][0]
            trials_vector = [[c for c in runs[-3] if c["index"] >= restart], *runs[-2:]]
            waits = [list(grant_delays(t)) for t in trials_vector]
            if (all(register_dumps(t) for t in trials_vector) and set(waits[0]) == {1}
                    and len(set(waits[1])) > 1 and sum(d >= 20 for d in waits[2]) >= 32):
                unique.add("CCORE_TIMING_FREE_1_VECTOR")
        if trials and register_dumps(trials[0]):
            unique.add("CCORE_ISA_4")
        if timing_replays(trials[1:]):
            unique.add("CCORE_TIMING_FREE_1_RANDOM")
    for c in configs(cycles, 1):
        i, t = c["in"], c["index"]
        if i["cfg_addr_i"] == CONTROL and i["cfg_wdata_i"] == 2:
            before = cycles[max(0, t - 4):t + 1]
            after = cycles[t + 1:]
            restart = next((j for j, c in enumerate(after) if c["out"]["core_enable_o"] and c["in"]["rst_n"]), None)
            if restart is None or any(not c["in"]["rst_n"] for c in after[:restart]):
                continue
            later = []
            for c in after[restart:]:
                if not c["in"]["rst_n"]:
                    break
                later.append(c)
            if any(c["out"]["core_done_o"] for c in later):
                unique.add("CCORE_SOFT_RST_2")
                if label.startswith("random ") and any(c["out"]["cevt_o"]["active"] for c in before):
                    unique.add("CCORE_SOFT_RST_1_RANDOM")
                if label.startswith("soft reset "):
                    reason = label.split()[2]
                    if any(stalled_operation(reason, c["in"], c["out"]) for c in before):
                        unique.add(f"CCORE_SOFT_RST_1_{reason}")
    for point in sorted(unique):
        hit(point)
