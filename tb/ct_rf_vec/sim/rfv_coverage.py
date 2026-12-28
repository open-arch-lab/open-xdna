"""Functional coverage derived from directed pin-level records."""

import json
from hashlib import sha256
from itertools import combinations
from pathlib import Path

from rfv_model import (CM_COUNT, Q_COUNT, READ_MAX_SLICES, X_COUNT,
                      is_legal_read_selector, is_legal_write,
                      selector_slice_count, unpack_pipe, unpack_rd,
                      unpack_sel, unpack_vmov, unpack_wr)

from rfv_model import (READ_STAGE, READ_WIDTH, RfVecModel, read_selector,
                       move_kind, legal_move, WRITE_FILE_IDS, WRITE_STAGE_IDS, MASK256)
from rfv_stimulus import ALL_SELECTORS, MOVES

READ_FIELD_LIMITS = dict(READ_MAX_SLICES, rq=1, vcq=1)


def _written(values):
    return [unpack_wr(raw) for raw in values["wr_i"]]


def _write_target_set(item):
    selected = unpack_sel(item["sel"])
    file_id, index, mask = (selected["file"], selected["idx"],
                            selected["mask"])
    if file_id == 0:
        return {("x", index + bit // 2, bit & 1)
                for bit in range(4) if mask & (1 << bit)}
    if file_id == 1:
        return {( "q", index, 0)} if mask & 1 else set()
    if file_id == 2:
        return {("cm", index, bit)
                for bit in range(4) if mask & (1 << bit)}
    return set()


def _resolution_shape(writes):
    targets = [_write_target_set(item) for item in writes if item["we"]]
    overlap_pairs = partial_pairs = disjoint_pairs = 0
    for left in range(len(targets)):
        for right in range(left + 1, len(targets)):
            shared = targets[left] & targets[right]
            if shared:
                overlap_pairs += 1
                if targets[left] != targets[right]:
                    partial_pairs += 1
            elif targets[left] and targets[right]:
                disjoint_pairs += 1
    return overlap_pairs, partial_pairs, disjoint_pairs


def _selector_keys(selector):
    item = unpack_sel(selector)
    file_id, index, mask = item["file"], item["idx"], item["mask"]
    keys = []
    if file_id == 0:
        for bit in range(4):
            if mask & (1 << bit):
                reg = index + bit // 2
                if reg < X_COUNT:
                    keys.append(f"x{reg}.s{bit & 1}")
    elif file_id == 1:
        if index < Q_COUNT and mask & 1:
            keys.append(f"q{index}")
    elif file_id == 2:
        if index < CM_COUNT:
            for bit in range(4):
                if mask & (1 << bit):
                    keys.append(f"cm{index}.s{bit}")
    return keys


def _empty_register_counts():
    counts = {}
    for index in range(X_COUNT):
        for slc in range(2):
            counts[f"x{index}.s{slc}"] = 0
    for index in range(Q_COUNT):
        counts[f"q{index}"] = 0
    for index in range(CM_COUNT):
        for slc in range(4):
            counts[f"cm{index}.s{slc}"] = 0
    return counts


def record_statistics(records):
    """Summarize only observed records, including zero-event counts."""
    pairs = {f"{first}-{second}": 0 for first in range(9)
             for second in range(first + 1, 9)}
    writes = _empty_register_counts()
    read_fields = ("rs", "ru", "rq", "mva", "mvb", "vca", "vcb",
                   "vcq", "ac1", "ac2")
    reads = {field: ({f"q{index}": 0 for index in range(Q_COUNT)}
                     if field in ("rq", "vcq") else _empty_register_counts())
             for field in read_fields}
    write_cycles = {str(port): 0 for port in range(9)}
    write_count_histogram = {str(count): 0 for count in range(10)}
    write_legality = {
        str(port): {
            "valid": 0, "invalid": 0,
            "files": {"x": 0, "q": 0, "cm": 0, "other": 0},
            "stages": {str(stage): 0 for stage in range(16)},
        }
        for port in range(9)
    }
    read_width = {
        field: {
            "max_allowed": limit, "max_observed": 0, "over_width": 0,
            "records": 0,
            "slice_counts": {str(count): 0 for count in range(1, 5)},
        }
        for field, limit in READ_FIELD_LIMITS.items()
    }
    resolution = {
        "overlap_pairs": 0, "partial_overlap_pairs": 0,
        "disjoint_pairs": 0, "overlap_records": 0,
        "partial_overlap_records": 0, "non_overlap_records": 0,
        "wb_conflict_records": 0, "partial_conflict_records": 0,
    }
    valid_vmov = 0
    stall_cycles = 0
    toggles = {}
    digest = sha256()
    reset = empty = issued = disabled = 0
    history = [False] * 9
    orphan = 0

    def sample(key, value, width):
        bits = toggles.setdefault(key, [0, 0, width, 0])
        bits[0] |= value
        bits[1] |= ~value & ((1 << width) - 1)
        bits[3] += 1

    for record in records:
        values = record["inputs"]
        pipe = unpack_pipe(values["pipe_i"])
        rd = unpack_rd(values["rd_i"])
        for field, width in (("rst_n", 1), ("pipe_i", 6), ("rd_i", 88), ("vmov_i", 23)):
            digest.update(values[field].to_bytes((width + 7) // 8, "little"))
        if not values["rst_n"]:
            reset += 1
        elif pipe["iss"]:
            issued += 1
            for field in ("rs", "ru"):
                if not rd[field + "_en"]:
                    sample("disabled." + field, rd[field], 10)
                    disabled += 1
            if not unpack_vmov(values["vmov_i"])["valid"]:
                sample("invalid_move", values["vmov_i"], 22)
        else:
            empty += pipe["step"]
            sample("unused_rd", values["rd_i"], 88)
            sample("unused_move", values["vmov_i"], 23)
        for port, raw in enumerate(values["wr_i"]):
            digest.update(raw.to_bytes(130, "little"))
            item = unpack_wr(raw)
            if item["we"]:
                sample(f"p{port}.data", item["data"], 1024)
                if values["rst_n"] and not (1 <= item["stg"] <= 9 and history[item["stg"] - 1]):
                    orphan += 1
            else:
                sample(f"p{port}.unused", raw, 1039)
            if not item["we"]:
                continue
            legality = write_legality[str(port)]
            selected = unpack_sel(item["sel"])
            file_name = {0: "x", 1: "q", 2: "cm"}.get(
                selected["file"], "other")
            legality["files"][file_name] += 1
            legality["stages"][str(item["stg"])] += 1
            if is_legal_write(port, item["sel"], item["stg"]):
                legality["valid"] += 1
            else:
                legality["invalid"] += 1
        if not values["rst_n"]:
            history = [False] * 9
        elif pipe["step"]:
            history = [bool(pipe["iss"])] + history[:-1]
        else:
            stall_cycles += 1
        enabled = [port for port, raw in enumerate(values["wr_i"])
                   if unpack_wr(raw)["we"]]
        if values["rst_n"] and pipe["step"]:
            overlap_pairs, partial_pairs, disjoint_pairs = \
                _resolution_shape([item for item in _written(values)
                                   if item["we"]])
            resolution["overlap_pairs"] += overlap_pairs
            resolution["partial_overlap_pairs"] += partial_pairs
            resolution["disjoint_pairs"] += disjoint_pairs
            if overlap_pairs:
                resolution["overlap_records"] += 1
            if partial_pairs:
                resolution["partial_overlap_records"] += 1
            if disjoint_pairs:
                resolution["non_overlap_records"] += 1
            if record["expected"].get("wb_conflict_o") == 1:
                resolution["wb_conflict_records"] += 1
                if partial_pairs:
                    resolution["partial_conflict_records"] += 1
            write_count_histogram[str(len(enabled))] += 1
            for port in enabled:
                write_cycles[str(port)] += 1
                for key in _selector_keys(unpack_wr(values["wr_i"][port])["sel"]):
                    writes[key] += 1
            for left in range(len(enabled)):
                for right in range(left + 1, len(enabled)):
                    pairs[f"{enabled[left]}-{enabled[right]}"] += 1
        if values["rst_n"] and pipe["iss"]:
            for field in read_fields:
                if field == "rs" and not rd["rs_en"]:
                    continue
                if field == "ru" and not rd["ru_en"]:
                    continue
                selector = rd[field] if field not in ("rq", "vcq") else \
                    ((1 << 8) | ((rd[field] & 3) << 4) | 1)
                for key in _selector_keys(selector):
                    reads[field][key] += 1
                if field in ("rq", "vcq"):
                    slice_count = 1
                    legal = 0 <= rd[field] < Q_COUNT
                else:
                    slice_count = selector_slice_count(selector)
                    legal = is_legal_read_selector(field, selector)
                width = read_width[field]
                width["records"] += 1
                width["max_observed"] = max(width["max_observed"],
                                             slice_count)
                width["slice_counts"][str(slice_count)] += 1
                if not legal or slice_count > width["max_allowed"]:
                    width["over_width"] += 1
        if values["rst_n"] and pipe["iss"] and unpack_vmov(values["vmov_i"])["valid"]:
            valid_vmov += 1
    return {
        "records": len(records), "input_sha256": digest.hexdigest(),
        "reset": reset, "empty_advances": empty, "issues": issued,
        "disabled_selectors": disabled, "writes_without_package": orphan,
        "variation": {key: {"varying_bits": (ones & zeros).bit_count(), "width": width,
                            "samples": samples}
                      for key, (ones, zeros, width, samples) in toggles.items()},
        "write_port_cycles": write_cycles,
        "write_legality": write_legality,
        "write_count_histogram": write_count_histogram,
        "write_port_pairs": pairs, "register_writes": writes,
        "register_reads": reads, "valid_vmov": valid_vmov,
        "stall_cycles": stall_cycles, "read_width": read_width,
        "slice_resolution": resolution,
    }



class Frame:
    """Input history immediately before the sampling edge and compared outputs."""

    def __init__(self, record, model):
        self.v = record["inputs"]
        self.p = unpack_pipe(self.v["pipe_i"])
        self.reset = not self.v["rst_n"]
        self.advance = self.p["step"] and not self.reset
        self.issue = self.advance and self.p["iss"]
        self.stages = tuple(model.stages)
        self.actual = record["actual"]
        self.expected = record["expected"]
        self.compared = record["compared_names"]
        self.reads = {}
        self.stored = {}
        self.candidates = {i["port"]: i for i in model._candidates(self.v)}
        resolution = model._resolve(self.v)
        self.kept, self.drop, self.tie, self.unknown = resolution
        self.forward = model._bypass_map(self.v, resolution)
        self.keys = {p: {e[:3] for e in w["items"]} for p, w in self.candidates.items()}
        self.landed = {w["port"]: {e[:3] for e in w["items"]} for w in self.kept}
        self.share_distinct = False
        if self.stages[0] and self.stages[6]:
            a = model._read(self.stages[0]["rd"]["rs"], 256)
            b = model._read(self.stages[6]["rd"]["ru"], 256)
            self.share_distinct = a[1] == b[1] == MASK256 and a[0] != b[0]

        def changes(ctl):
            if not ctl or not ctl["valid"] or not legal_move(ctl):
                return False
            src = model._read(ctl["src"], 1024)
            dst = model._read(ctl["dst"], 1024)
            return src[1] == dst[1] == (1 << 1024) - 1 and src[0] != dst[0]

        self.ignored_distinct = not self.issue and changes(unpack_vmov(self.v["vmov_i"]))
        self.abort_distinct = self.reset and self.stages[0] and changes(self.stages[0]["vmov"])
        self.before = {}
        self.after = {}
        for field, stage in READ_STAGE.items():
            pkg = self.stages[stage - 1]
            if not pkg or not pkg["rd"].get(field + "_en", 1):
                continue
            name = f"op_{field}_o"
            if not self.checked(name):
                continue
            if field == "ru" and self.expected["rd_conflict_o"]:
                continue
            rd = pkg["rd"]
            selector = read_selector(rd, field)
            keys = tuple(t[:3] for t in model._sel_slices(selector))
            data = self.actual[name]
            self.reads[field] = selector, keys, data
            for pos, key in enumerate(keys):
                if not rd.get(field + "_byp") or key not in self.forward:
                    width = 128 if key[0] == "q" else 256
                    self.stored[key] = (data >> (pos * 256)) & ((1 << width) - 1)
        for w in self.candidates.values():
            for target in w["items"]:
                data, known = model._read_slice(target)
                self.before[target[:3]] = data if known is True else None
        model.step(self.v)
        if self.advance:
            for w in self.kept:
                for target in w["items"]:
                    data, known = model._read_slice(target)
                    if known is True:
                        self.after[target[:3]] = data

    def checked(self, name):
        item = self.expected.get(name)
        if name not in self.compared or item is None:
            return False
        if isinstance(item, tuple):
            return (item[1] == (1 << READ_WIDTH[name[3:-2]]) - 1 and
                    self.actual[name] == item[0])
        return self.actual[name] == item


def key_name(key):
    bank, index, part = key
    return f"{bank}{index}" + ("" if bank == "q" else f".s{part}")


def selection(value):
    bank, index, mask = unpack_sel(value).values()
    return f"{('x', 'q', 'cm')[bank]}{index}.{mask:x}"


def required():
    for port, banks in WRITE_FILE_IDS.items():
        if 2 in banks:
            for stage in sorted(WRITE_STAGE_IDS[port]):
                for rule in ("RFV_WR", "RFV_RD_PACK"):
                    for case in ("sparse", "single"):
                        yield f"{rule}.cm_{case}.p{port}.E{stage}"
    for field in READ_STAGE:
        q_only = field in ("rq", "vcq")
        for name in _empty_register_counts():
            if not q_only or name.startswith("q"):
                yield f"RFV_RD.{field}.{name}"
        for s in ALL_SELECTORS:
            if (q_only and s >> 8 == 1) or (not q_only and is_legal_read_selector(field, s)):
                yield f"RFV_RD_PACK.{field}.{selection(s)}"
        if READ_STAGE[field] > 1:
            yield f"RFV_RD.{field}.just_written"
    for p in WRITE_FILE_IDS:
        for bank in sorted(WRITE_FILE_IDS[p]):
            for stage in sorted(WRITE_STAGE_IDS[p]):
                yield f"RFV_ENV_WR.p{p}.{('x', 'q', 'cm')[bank]}.E{stage}"
    for name in _empty_register_counts():
        yield "RFV_WR.single." + name
    for group in ("va", "vm", "am"):
        for relation in ("same", "partial", "disjoint"):
            yield "RFV_GROUP." + group + "." + relation
    for src, items in MOVES.items():
        for s in items:
            for side in ("src", "dst"):
                yield f"RFV_VMOV.{side}.{selection(s)}"
        for dst, targets in MOVES.items():
            if selector_slice_count(items[0]) == selector_slice_count(targets[0]):
                yield f"RFV_VMOV.pair.{src}.{dst}"
    for rule, cases in {
        "RFV_RD_SHARE": "x cm",
        "RFV_RD_IDLE": "rs ru changed_disabled empty_stage",
        "RFV_WR": "width1 width2 width4 cascade_cm4_s2",
        "RFV_GROUP": "vm_am empty_winner empty_loser",
        "RFV_CROSS": "st_ldb vmov_load_x vmov_load_q partial odd_alias",
        "RFV_WB_CONFLICT": "stall disjoint discarded",
        "RFV_BYP": "x wl wh cm q half stall drop_all drop_one mva mvb cm_blocked q_blocked move_drop_all move_drop_one",
        "RFV_RST": "preserved preserved_x preserved_q preserved_cm abort_E1 release",
        "PIPE_STEP": "full_one full_many continuous alternating",
        "PIPE_ISS": "no_issue stalled_control",
        "PIPE_SEQ": "wrap bubble reset",
        "PIPE_CTL": "drain held ignored_move drain_x drain_q drain_cm",
        "PIPE_EMPTY": "eleven bracketed",
        "PIPE_WB": "stall_one stall_many drain_x drain_q drain_cm q_stall_release",
        "PIPE_RBW": "same_packet adjacent",
        "PIPE_YOUNGEST": "two three",
        "PIPE_OPND_HOLD": "E1 E2 E3 E7",
        "PIPE_RST": "full stalled",
        "PIPE_ENV_STEP": "stall held",
        "PIPE_ENV_CTL": "read move",
        "PIPE_ENV_OPND": "one many",
    }.items():
        for case in cases.split():
            yield rule + "." + case


def witnessed(frames, i):
    """Observed post-edge values, stopping at the next overwrite of each slice."""
    f = frames[i]
    pending = dict(f.before)
    pending.update(f.after)
    seen = set()
    for g in frames[i + 1:i + 8]:
        if not pending or g.reset:
            break
        for key in tuple(pending):
            if key in g.stored and g.stored[key] == pending[key]:
                seen.add(key)
                del pending[key]
            elif g.advance and (key in g.after or key in g.unknown):
                del pending[key]
    return seen


def data_points(count, frames, i, seen):
    f = frames[i]
    prev = frames[i - 1] if i else None
    rd1 = f.stages[0]["rd"] if f.stages[0] else {}
    rd7 = f.stages[6]["rd"] if f.stages[6] else {}
    for field, (selector, keys, value) in f.reads.items():
        count[f"RFV_RD_PACK.{field}.{selection(selector)}"] += 1
        for key in keys:
            count[f"RFV_RD.{field}.{key_name(key)}"] += 1
        if READ_STAGE[field] > 1 and prev and any(
                k in prev.after and prev.after[k] != prev.before[k] for k in keys):
            count[f"RFV_RD.{field}.just_written"] += 1
        if field not in ("mva", "mvb") or not rd1[field + "_byp"]:
            continue
        for p, w in f.candidates.items():
            selected = set(keys) & f.keys[p]
            if not selected or not w["wr"]["byp"] or f.tie:
                continue
            bank = keys[0][0]
            if bank != "x":
                if any(k in f.after and f.before[k] != f.after[k] and
                       f.stored.get(k) == f.before[k] for k in selected):
                    count[f"RFV_BYP.{bank}_blocked"] += 1
                continue
            kept = selected & f.landed.get(p, set())
            lost = selected - kept
            new = {k for k in kept if f.forward.get(k) and f.forward[k][1] is True
                   and f.before[k] is not None and f.before[k] != f.forward[k][0]}
            if new:
                count[f"RFV_BYP.{field}"] += 1
            if f.advance and lost and all(
                    k not in f.forward and f.before[k] is not None and
                    f.before[k] != ((w["wr"]["data"] >> (256 * j)) & MASK256)
                    for j, item in enumerate(w["items"]) if (k := item[:3]) in lost):
                if not f.landed.get(p):
                    count["RFV_BYP.drop_all"] += 1
                elif len(lost) == 1 and new:
                    count["RFV_BYP.drop_one"] += 1

    if f.checked("rd_conflict_o") and rd1 and rd7:
        if rd1["rs_en"] and rd7["ru_en"] and "rs" in f.reads and f.checked("op_ru_o"):
            bank = rd1["rs"] >> 8
            if bank == 0 and f.actual["rd_conflict_o"] and f.share_distinct:
                count["RFV_RD_SHARE.x"] += 1
            if bank == 2 and not f.actual["rd_conflict_o"] and f.share_distinct:
                count["RFV_RD_SHARE.cm"] += 1
        if not rd1["rs_en"] and "ru" in f.reads:
            count["RFV_RD_IDLE.rs"] += 1
        if not rd7["ru_en"] and "rs" in f.reads:
            count["RFV_RD_IDLE.ru"] += 1
        if prev and prev.stages[0] and not rd1["rs_en"] and not rd7["ru_en"]:
            old = prev.stages[0]["rd"]
            if (not old["rs_en"] and old["rs"] != rd1["rs"] and
                    prev.stages[6] and not prev.stages[6]["rd"]["ru_en"] and
                    prev.stages[6]["rd"]["ru"] != rd7["ru"] and
                    "mva" in f.reads and f.reads["mva"] == prev.reads.get("mva")):
                count["RFV_RD_IDLE.changed_disabled"] += 1
    if f.reads and any(not f.stages[s - 1] for s in set(READ_STAGE.values())):
        count["RFV_RD_IDLE.empty_stage"] += 1

    if not f.checked("wb_conflict_o"):
        return
    if not f.advance:
        if not f.reset and f.drop and not f.actual["wb_conflict_o"]:
            count["RFV_WB_CONFLICT.stall"] += 1
        return
    if f.drop and f.actual["wb_conflict_o"]:
        count["RFV_WB_CONFLICT.discarded"] += 1
    if set(f.candidates) == {1} and f.issue and f.stages[6] and i + 1 < len(frames):
        w = f.candidates[1]["wr"]
        g = frames[i + 1]
        value = w["data"] & MASK256
        key = ("cm", 4, 2)
        if (w["stg"] == 7 and w["sel"] == 0x244 and f.before.get(key) is not None
                and value != f.before[key] and not g.candidates and "rs" in g.reads
                and g.reads["rs"] == (w["sel"], (key,), value)):
            count["RFV_WR.cascade_cm4_s2"] += 1
    for p, keys in f.landed.items():
        if not keys <= seen or not keys <= f.after.keys():
            continue
        item = f.candidates[p]
        if p == 9:
            if keys != f.keys[p] or not any(f.before[k] != f.after[k] for k in keys):
                continue
            ctl = f.stages[1]["vmov"]
            for side in ("src", "dst"):
                count[f"RFV_VMOV.{side}.{selection(ctl[side])}"] += 1
            count[f"RFV_VMOV.pair.{move_kind(ctl['src'])}.{move_kind(ctl['dst'])}"] += 1
            count["PIPE_ENV_CTL.move"] += 1
        elif keys == f.keys[p]:
            stage = item["wr"]["stg"]
            bank = next(iter(keys))[0]
            if f.stages[stage - 1]:
                count[f"RFV_ENV_WR.p{p}.{bank}.E{stage}"] += 1
            if len(keys) == 1:
                count["RFV_WR.single." + key_name(next(iter(keys)))] += 1
            if len(keys) in (1, 2, 4):
                count[f"RFV_WR.width{len(keys)}"] += 1
    for a, b in combinations(f.candidates, 2):
        wa, wb = f.candidates[a], f.candidates[b]
        ka, kb = f.keys[a], f.keys[b]
        if not (ka | kb) <= seen:
            continue
        if not f.drop and ka and kb and not ka & kb and a in f.landed and b in f.landed:
            count["RFV_WB_CONFLICT.disjoint"] += 1
            if {wa["group"], wb["group"]} == {"vm", "am"}:
                count["RFV_GROUP.vm_am"] += 1
        if wa["wr"]["stg"] == wb["wr"]["stg"]:
            continue
        old, young = sorted((a, b), key=lambda p: -f.candidates[p]["wr"]["stg"])
        older, younger = f.keys[old], f.keys[young]
        if f.landed.get(young, set()) != younger:
            continue
        if wa["group"] and wa["group"] == wb["group"] and old not in f.landed:
            if not younger and older and f.drop:
                count["RFV_GROUP.empty_winner"] += 1
            elif not older and younger and not f.drop:
                count["RFV_GROUP.empty_loser"] += 1
            elif older and younger and f.drop:
                relation = "same" if ka == kb else "partial" if ka & kb else "disjoint"
                count[f"RFV_GROUP.{wa['group']}.{relation}"] += 1
        elif ka & kb and f.drop and f.landed.get(old, set()) == older - younger:
            if (old, young) == (3, 2):
                count["RFV_CROSS.st_ldb"] += 1
                if (wa["wr"]["sel"] >> 4) != (wb["wr"]["sel"] >> 4):
                    count["RFV_CROSS.odd_alias"] += 1
                if older - younger:
                    count["RFV_CROSS.partial"] += 1
            if (old, young) == (0, 9) and len(ka & kb) == 1:
                bank = next(iter(ka & kb))[0]
                if bank in ("x", "q"):
                    count["RFV_CROSS.vmov_load_" + bank] += 1
    for key in seen & f.after.keys():
        users = [p for p in f.keys if key in f.keys[p]]
        by_stage = {f.candidates[p]["wr"]["stg"] for p in users}
        if len(users) == len(by_stage) and len(users) in (2, 3) and f.drop:
            winner = min(users, key=lambda p: f.candidates[p]["wr"]["stg"])
            if key in f.landed.get(winner, set()) and f.after[key] != f.before[key]:
                count["PIPE_YOUNGEST." + ("two" if len(users) == 2 else "three")] += 1


def move_points(count, frames, i, observed):
    f = frames[i]
    if (not f.advance or not f.stages[0] or not f.stages[0]["vmov"]["valid"] or
            i + 1 >= len(frames)):
        return
    # The adjacent consumer reads on this edge and writes on the next.
    g = frames[i + 1]
    ctl = f.stages[0]["vmov"]
    if (not g.advance or 9 not in g.landed or g.keys[9] != g.landed[9] or
            not g.keys[9] <= observed[i + 1] or not g.keys[9] <= g.after.keys()):
        return
    source = _write_target_set({"sel": ctl["src"]})
    if ctl["byp_src"] and f.drop and f.checked("wb_conflict_o"):
        for port, item in f.candidates.items():
            if not item["wr"]["byp"] or f.keys[port] != source:
                continue
            retained = f.landed.get(port, set())
            lost = source - retained
            if not lost or not all(k in f.stored and k not in f.forward for k in lost):
                continue
            # A discarded value must be distinguishable from the old value.
            if any((item["wr"]["data"] >> (256 * pos)) & MASK256 == f.stored[k]
                   for pos, t in enumerate(item["items"]) if (k := t[:3]) in lost):
                continue
            if not retained:
                count["RFV_BYP.move_drop_all"] += 1
            elif len(lost) == 1 and all(k in f.forward and f.forward[k][0] != f.stored.get(k)
                                        for k in retained):
                count["RFV_BYP.move_drop_one"] += 1
    if 9 not in f.landed:
        return
    common = source & f.landed[9]
    if not common or not all(f.before[k] is not None and k in f.after and
                             f.before[k] != f.after[k] for k in common):
        return
    if not any(g.after[k] != g.before[k] for k in g.keys[9]):
        return
    kind = move_kind(ctl["src"])
    if kind not in ("x", "wl", "wh", "cm", "q"):
        return
    forward = bool(ctl["byp_src"] and f.candidates[9]["wr"]["byp"])
    if forward != (kind in ("x", "wl")):
        return
    if forward and not common <= f.forward.keys():
        return
    if len(common) == 1 and len(source) == 2 and forward:
        count["RFV_BYP.half"] += 1
    elif common == source == f.landed[9]:
        count["RFV_BYP." + kind] += 1
    if forward and i and not frames[i - 1].advance and not frames[i - 1].reset:
        prev = frames[i - 1]
        if ("mva" in prev.reads and prev.reads["mva"] == f.reads.get("mva") and
                common <= set(prev.reads["mva"][1]) and common <= prev.forward.keys()):
            count["RFV_BYP.stall"] += 1


def stall_points(count, frames, i, held, observed):
    f = frames[i]
    length = len(held)
    suffix = "one" if length == 1 else "many"
    if not length or not f.advance or not f.checked("rd_conflict_o"):
        return
    stable = {name for name, op in f.reads.items()
              if all(g.reads.get(name) == op for g in held)}
    if stable:
        count["PIPE_ENV_STEP.stall"] += 1
        if all(f.stages):
            count["PIPE_STEP.full_" + suffix] += 1
        if length >= 2:
            count["PIPE_ENV_STEP.held"] += 1
            for stage in {READ_STAGE[k] for k in stable}:
                count[f"PIPE_OPND_HOLD.E{stage}"] += 1
        if any(g.v["rd_i"] != f.v["rd_i"] and g.v["vmov_i"] != f.v["vmov_i"] for g in held):
            count["PIPE_CTL.held"] += 1
    for p, targets in f.landed.items():
        if p == 9 or not targets <= observed[i]:
            continue
        if not all(g.v["wr_i"][p] == f.v["wr_i"][p] for g in held):
            continue
        if i + 1 < len(frames) and frames[i + 1].v["wr_i"][p] != f.v["wr_i"][p]:
            count["PIPE_ENV_OPND." + suffix] += 1
        if any(k in f.after and f.before[k] is not None and f.after[k] != f.before[k]
               and all(g.stored.get(k) == f.before[k] for g in [*held, f]) for k in targets):
            count["PIPE_WB.stall_" + suffix] += 1


def reset_points(count, frames, i, held):
    f = frames[i]
    if not i or i + 1 >= len(frames):
        return
    g = frames[i + 1]
    if g.reset or not g.checked("rd_conflict_o") or g.actual["rd_conflict_o"]:
        return
    if not frames[i - 1].reset:
        count["RFV_RST.release"] += 1
    # Observable read before the reset edge and after an attempted stale E2.
    old = {k: v for k, v in f.stored.items() if k not in g.after}
    pending = f.stages[0] and f.stages[0]["vmov"]
    preserved = set()
    for h in frames[i + 2:i + 9]:
        if h.reset:
            break
        preserved |= {k for k in old if h.stored.get(k) == old[k]}
        old = {k: v for k, v in old.items() if k not in h.after}
    if not preserved:
        return
    count["RFV_RST.preserved"] += 1
    for bank in {k[0] for k in preserved}:
        count["RFV_RST.preserved_" + bank] += 1
    if all(f.stages):
        count["PIPE_RST.full"] += 1
    if held and not f.p["step"]:
        count["PIPE_RST.stalled"] += 1
    if pending and pending["valid"] and f.abort_distinct and (
            _write_target_set({"sel": pending["dst"]}) <= preserved):
        count["RFV_RST.abort_E1"] += 1


def pipeline_points(count, frames, observed):
    held = []
    bubbles = 0
    last_seq = None
    advances = []
    before_bubbles = None
    for i, f in enumerate(frames):
        prev = frames[i - 1] if i else None
        g = frames[i + 1] if i + 1 < len(frames) else None
        if f.reset:
            reset_points(count, frames, i, held)
            last_seq = None
            bubbles = 0
            before_bubbles = None
            advances.clear()
            held.clear()
            continue
        if not f.advance:
            if f.checked("rd_conflict_o"):
                held.append(f)
                if unpack_vmov(f.v["vmov_i"])["valid"] and f.reads:
                    count["PIPE_ISS.stalled_control"] += 1
            continue
        stall_points(count, frames, i, held, observed)
        held.clear()
        if not f.checked("rd_conflict_o"):
            continue
        advances.append(f.issue)
        if prev and prev.advance and f.reads:
            count["PIPE_STEP.continuous"] += 1
        if len(advances) >= 4 and advances[-4:] in ([1, 0, 1, 0], [0, 1, 0, 1]) and f.reads:
            count["PIPE_STEP.alternating"] += 1
        if f.issue:
            seq = f.p["seq"]
            if g and g.reads:
                count["PIPE_ENV_CTL.read"] += 1
                if last_seq is None and seq == 0:
                    count["PIPE_SEQ.reset"] += 1
                if last_seq == 15 and seq == 0:
                    count["PIPE_SEQ.wrap"] += 1
                if last_seq is not None and seq == (last_seq + 1) % 16 and bubbles:
                    count["PIPE_SEQ.bubble"] += 1
                    if ("mva" in g.reads and before_bubbles is not None and
                            g.reads["mva"] == before_bubbles):
                        count["PIPE_EMPTY.bracketed"] += 1
            last_seq = seq
            bubbles = 0
        else:
            if not bubbles:
                before_bubbles = f.reads.get("mva")
            bubbles += 1
            if g and g.checked("rd_conflict_o") and not g.actual["rd_conflict_o"]:
                count["PIPE_ISS.no_issue"] += 1
                if bubbles == 11:
                    count["PIPE_EMPTY.eleven"] += 1
                if prev and f.v["rd_i"] != prev.v["rd_i"] and f.v["vmov_i"] != prev.v["vmov_i"]:
                    count["PIPE_CTL.drain"] += 1
            move = unpack_vmov(f.v["vmov_i"])
            if move["valid"] and legal_move(move) and f.ignored_distinct:
                dest = _write_target_set({"sel": move["dst"]})
                delay = 0
                for h in frames[i + 1:i + 8]:
                    if h.reset or dest & h.after.keys():
                        break
                    if delay >= 2 and dest <= f.stored.keys() and all(
                            h.stored.get(k) == f.stored[k] for k in dest):
                        count["PIPE_CTL.ignored_move"] += 1
                        break
                    delay += h.advance
        for field, (_, keys, _) in f.reads.items():
            for port, kept in f.landed.items():
                if f.candidates[port]["wr"]["stg"] != READ_STAGE[field]:
                    continue
                for k in kept & set(keys):
                    if (k not in f.after or f.before[k] is None or f.before[k] == f.after[k] or
                            f.stored.get(k) != f.before[k] or k not in observed[i]):
                        continue
                    count["PIPE_RBW.same_packet"] += 1
                    if g and field in g.reads and k in g.reads[field][1] and g.stored.get(k) == f.after[k]:
                        count["PIPE_RBW.adjacent"] += 1


def _only_write(f, port):
    if (not f.advance or set(f.candidates) != {port} or not f.checked("wb_conflict_o")
            or f.actual["wb_conflict_o"] or f.landed.get(port) != f.keys[port]):
        return None
    w = f.candidates[port]["wr"]
    return w if f.stages[w["stg"] - 1] else None


def _read_is(f, field, selector, data):
    # Frame.reads contains only active, fully defined and compared operands.
    return (field in f.reads and f.reads[field][0] == selector and
            f.reads[field][2] == data)


def drain_points(count, frames, i):
    f = frames[i]
    w = _only_write(f, 0)
    if not w or f.issue or w["stg"] != 7 or i + 2 >= len(frames) or not all(f.stages):
        return
    dst = w["sel"]
    bank = ("x", "q", "cm")[dst >> 8]
    width = 128 if bank == "q" else 256 * selector_slice_count(dst)
    new = w["data"] & ((1 << width) - 1)
    if "rs" not in f.reads or f.reads["rs"][0] != dst:
        return
    old = f.reads["rs"][2]
    issue, read = frames[i + 1:i + 3]
    if (old == new or not issue.issue or issue.candidates or read.reset or read.candidates
            or not _read_is(read, "rs", dst, new)):
        return
    # Look back through the held write, then require a separately sampled
    # preload of this destination and no other writes before the release.
    j = i
    while j and not frames[j - 1].reset and not frames[j - 1].advance:
        j -= 1
    preload = j - 1
    while preload >= 0 and frames[preload].issue and not frames[preload].candidates:
        preload -= 1
    if preload < 0:
        return
    init = _only_write(frames[preload], 0)
    if not init or init["sel"] != dst or init["data"] & ((1 << width) - 1) != old:
        return
    if bank == "q":
        if not (_read_is(f, "vcq", dst, old) and _read_is(read, "vcq", dst, new)):
            return
        if j < i and all(not h.p["iss"] and h.v["wr_i"][0] == f.v["wr_i"][0]
                         and set(h.candidates) == {0} and h.stages[6]
                         and _read_is(h, "vcq", dst, old) and _read_is(h, "rq", dst, old)
                         and _read_is(h, "rs", dst, old) for h in frames[j:i]):
            count["PIPE_WB.q_stall_release"] += 1
    count["PIPE_WB.drain_" + bank] += 1
    move = unpack_vmov(f.v["vmov_i"])
    if (i + 3 >= len(frames) or not read.issue or not move["valid"] or not legal_move(move)
            or move["dst"] != dst or "vca" not in f.reads or f.reads["vca"][0] != move["src"]
            or f.reads["vca"][2] in (old, new)):
        return
    late = frames[i + 3]
    if (not late.reset and not late.candidates and _read_is(late, "rs", dst, new)
            and f.v["rd_i"] != issue.v["rd_i"] and f.v["vmov_i"] != issue.v["vmov_i"]
            and (bank != "q" or _read_is(late, "rq", dst, new))):
        count["PIPE_CTL.drain_" + bank] += 1


def _lanes(data):
    return [(data >> (256 * i)) & MASK256 for i in range(4)]


def cm_mask_points(count, frames, i):
    # Check direct physical lanes independently of the model's write mapping.
    if not i or i + 1 >= len(frames):
        return
    f = frames[i]
    if len(f.candidates) != 1 or not f.issue:
        return
    port = next(iter(f.candidates))
    if port == 9:
        return
    w = _only_write(f, port)
    if not w or w["sel"] >> 8 != 2 or w["sel"] & 15 != 5:
        return
    pre = _only_write(frames[i - 1], 0)
    full = w["sel"] | 15
    if not pre or pre["sel"] != full or not _read_is(f, "rs", full, pre["data"]):
        return
    old = _lanes(pre["data"])
    sparse = _lanes(w["data"])
    if len(set(old + sparse[:3])) != 7:
        return
    # Both expected results come from raw source segments, not physical
    # destination indices. Stop the chain at a missing full readback.
    for offset, mask, case in ((0, 5, "sparse"), (2, 4, "single")):
        if i + offset + 1 >= len(frames):
            return
        edge, read = frames[i + offset:i + offset + 2]
        write = _only_write(edge, port)
        if (not write or not edge.issue or write["stg"] != w["stg"]
                or write["sel"] != ((full & ~15) | mask) or read.reset or read.candidates
                or "rs" not in read.reads or read.reads["rs"][0] != full):
            return
        data = _lanes(write["data"])
        if mask == 5:
            expected = [data[0], old[1], data[1], old[3]]
            packed = data[0] | (data[1] << 256)
        else:
            if (len(set(old + sparse[:3] + data[:3])) != 10 or
                    edge.reads.get("rs") != frames[i + 1].reads["rs"]):
                return
            expected = [sparse[0], old[1], data[0], old[3]]
            packed = data[0]
        if _lanes(read.reads["rs"][2]) != expected:
            return
        suffix = f".cm_{case}.p{port}.E{w['stg']}"
        count["RFV_WR" + suffix] += 1
        if _read_is(read, "mva", write["sel"], packed):
            count["RFV_RD_PACK" + suffix] += 1


def directed_points(records):
    model = RfVecModel()
    frames = [Frame(record, model) for record in records]
    observed = [witnessed(frames, i) if f.advance and f.candidates else set()
                for i, f in enumerate(frames)]
    count = dict.fromkeys(required(), 0)
    for i in range(len(frames)):
        data_points(count, frames, i, observed[i])
        move_points(count, frames, i, observed)
        drain_points(count, frames, i)
        cm_mask_points(count, frames, i)
    pipeline_points(count, frames, observed)
    return count


def write_report(path, records, extra=None, random_records=None):
    points = directed_points(records)
    stats = record_statistics(random_records or [])
    groups = {}
    for name, hits in points.items():
        group = groups.setdefault(name.split(".")[0], dict(points=0, covered=0, hits=0))
        group["points"] += 1
        group["covered"] += int(hits > 0)
        group["hits"] += hits
    report = {
        "groups": groups,
        "points": points, "missing": [key for key, count in points.items() if not count],
        "records": len(records), "directed_statistics": record_statistics(records),
        "random_statistics": stats, **(extra or {}),
    }
    Path(path).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report
