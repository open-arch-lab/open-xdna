"""Cycle model for the vector register file."""

from collections import Counter
import os

MASK256 = (1 << 256) - 1
MASK1024 = (1 << 1024) - 1
X_COUNT = 12
Q_COUNT = 4
CM_COUNT = 9
PIPE_STAGES = 9


def parameter_value(name, default):
    for item in os.environ.get("PARAMS", "").split():
        key, _, value = item.partition("=")
        if key == name and value:
            return int(value, 0)
    return default


def pack_pipe(step, iss, seq):
    return (int(step) << 5) | (int(iss) << 4) | (seq & 0xF)


def unpack_pipe(value):
    return {"step": (value >> 5) & 1, "iss": (value >> 4) & 1,
            "seq": value & 0xF}


def pack_sel(file_id, index, mask):
    return ((file_id & 3) << 8) | ((index & 0xF) << 4) | (mask & 0xF)


def unpack_sel(value):
    return {"file": (value >> 8) & 3, "idx": (value >> 4) & 0xF,
            "mask": value & 0xF}


def is_legal_selector(file_id, index, mask):
    """Return whether a selector obeys the environment's slice alignment.

    X masks 2 and 3 address the next X register's slices, so those masks are
    legal only from an even index.  Other register files retain their full
    selector space.
    """
    if not 0 <= mask <= 15:
        return False
    if file_id == 0:
        return 0 <= index < X_COUNT and not (mask & 12 and index & 1)
    if file_id == 1:
        return 0 <= index < Q_COUNT and mask == 1
    return file_id == 2 and 0 <= index < CM_COUNT


# The write-port environment table is part of the pin-level contract.  Keep
# it next to the selector legality helper so the model and stimulus share one
# source of truth for accepted write inputs.
WRITE_FILE_IDS = {
    0: frozenset((0, 1, 2)),
    1: frozenset((0, 2)),
    2: frozenset((0,)),
    3: frozenset((0,)),
    4: frozenset((0,)),
    5: frozenset((0,)),
    6: frozenset((2,)),
    7: frozenset((2,)),
    8: frozenset((2,)),
}
WRITE_STAGE_IDS = {
    0: frozenset((7,)),
    1: frozenset((7,)),
    2: frozenset((2, 4)),
    3: frozenset((7,)),
    4: frozenset((7,)),
    5: frozenset((2, 4)),
    6: frozenset((5, 6)),
    7: frozenset((2, 3)),
    8: frozenset((7, 9)),
}

READ_MAX_SLICES = {
    "rs": 4, "ru": 1, "mva": 4, "mvb": 2,
    "vca": 4, "vcb": 2, "ac1": 4, "ac2": 4,
}


def pack_rd(fields):
    value = 0
    for name, shift, width in RD_FIELDS:
        value |= (int(fields.get(name, 0)) & ((1 << width) - 1)) << shift
    return value


def unpack_rd(value):
    return {name: (value >> shift) & ((1 << width) - 1)
            for name, shift, width in RD_FIELDS}


RD_FIELDS = (
    ("rs", 78, 10), ("rs_en", 77, 1), ("ru", 67, 10),
    ("ru_en", 66, 1), ("rq", 64, 2), ("mva", 54, 10),
    ("mvb", 44, 10), ("mva_byp", 43, 1), ("mvb_byp", 42, 1),
    ("vca", 32, 10), ("vcb", 22, 10), ("vcq", 20, 2),
    ("ac1", 10, 10), ("ac2", 0, 10),
)


def pack_vmov(fields):
    return ((int(fields.get("valid", 0)) << 22) |
            (int(fields.get("byp_src", 0)) << 21) |
            (int(fields.get("byp_dst", 0)) << 20) |
            (int(fields.get("src", 0)) << 10) |
            int(fields.get("dst", 0)))


def unpack_vmov(value):
    return {"valid": (value >> 22) & 1, "byp_src": (value >> 21) & 1,
            "byp_dst": (value >> 20) & 1, "src": (value >> 10) & 0x3FF,
            "dst": value & 0x3FF}


def pack_wr(fields):
    return ((int(fields.get("we", 0)) << 1039) |
            (int(fields.get("byp", 0)) << 1038) |
            ((int(fields.get("stg", 0)) & 0xF) << 1034) |
            ((int(fields.get("sel", 0)) & 0x3FF) << 1024) |
            (int(fields.get("data", 0)) & MASK1024))


def unpack_wr(value):
    return {"we": (value >> 1039) & 1, "byp": (value >> 1038) & 1,
            "stg": (value >> 1034) & 0xF, "sel": (value >> 1024) & 0x3FF,
            "data": value & MASK1024}


def is_legal_write(port, selector, stage):
    """Check a write raw value against its port file and stage table."""
    selected = unpack_sel(selector)
    return (is_legal_selector(selected["file"], selected["idx"], selected["mask"]) and
            port in WRITE_FILE_IDS and
            selected["file"] in WRITE_FILE_IDS[port] and
            stage in WRITE_STAGE_IDS.get(port, ()))


def selector_slice_count(selector):
    """Count selected physical slices in a packed selector."""
    selected = unpack_sel(selector)
    if selected["file"] == 0:
        return sum(1 for bit in range(4)
                   if selected["mask"] & (1 << bit))
    if selected["file"] == 1:
        return int(selected["mask"] & 1)
    if selected["file"] == 2:
        return selected["mask"].bit_count()
    return 0


def is_legal_read_selector(field, selector):
    """Check a read field's file, alignment and output-width constraint."""
    if field not in READ_MAX_SLICES:
        return False
    selected = unpack_sel(selector)
    file_id, index, mask = (selected["file"], selected["idx"],
                            selected["mask"])
    if file_id == 0:
        if index >= X_COUNT or not is_legal_selector(file_id, index, mask):
            return False
        if any(index + bit // 2 >= X_COUNT
               for bit in range(4) if mask & (1 << bit)):
            return False
    elif file_id == 1:
        if index >= Q_COUNT or mask != 1:
            return False
    elif file_id == 2:
        if index >= CM_COUNT or mask == 0:
            return False
    else:
        return False
    count = selector_slice_count(selector)
    return 0 < count <= READ_MAX_SLICES[field]


READ_STAGE = dict(rs=1, ru=7, rq=2, mva=1, mvb=1, vca=1, vcb=1, vcq=1, ac1=3, ac2=3)
READ_WIDTH = dict({k: v * 256 for k, v in READ_MAX_SLICES.items()}, rq=128, vcq=128)


def read_selector(rd, field):
    return pack_sel(1, rd[field], 1) if field in ("rq", "vcq") else rd[field]


def move_kind(selector):
    file_id, index, mask = unpack_sel(selector).values()
    if not is_legal_selector(file_id, index, mask):
        return None
    if file_id == 0:
        return {1: "wl", 2: "wh", 3: "x"}.get(mask)
    if file_id == 1:
        return "q"
    return {1: "am", 2: "am", 4: "am", 8: "am", 3: "bm", 12: "bm", 15: "cm"}.get(mask)


def legal_move(move):
    kinds = [move_kind(move[k]) for k in ("src", "dst")]
    return (all(kinds) and
            selector_slice_count(move["src"]) == selector_slice_count(move["dst"]) and
            all(move["byp_" + name] == (kind in ("wl", "x"))
                for name, kind in zip(("src", "dst"), kinds)))


def _field_mask(width, offset=0):
    return ((1 << width) - 1) << offset


class RfVecModel:
    def __init__(self, tier2=None):
        # The frozen ct_rf_vec YAML has no TIER2 parameter.  Keep an optional
        # override for integration, while the standalone environment exercises
        # all nine write ports listed by the module spec.
        self.tier2 = parameter_value("TIER2", 1) if tier2 is None else int(tier2)
        self.defined = False
        self.sampled_reset = False
        self.x = [[0, 0] for _ in range(X_COUNT)]
        self.q = [0] * Q_COUNT
        self.cm = [[0, 0, 0, 0] for _ in range(CM_COUNT)]
        self.x_known = [[False, False] for _ in range(X_COUNT)]
        self.q_known = [False] * Q_COUNT
        self.cm_known = [[False] * 4 for _ in range(CM_COUNT)]
        self.stages = [None] * PIPE_STAGES
        self.unknown_reason = {}
        self.undefined_counts = Counter()
        self.undefined_by_output = Counter()
        self.poisoned = False
        self.next_seq = 0
        self.held = None

    @staticmethod
    def _none_outputs():
        return {name: None for name in OUTPUTS}

    def _sel_slices(self, sel):
        s = unpack_sel(sel)
        file_id, index, mask = s["file"], s["idx"], s["mask"]
        result = []
        if file_id == 0:
            if not is_legal_selector(file_id, index, mask):
                return result
            for bit in range(4):
                if mask & (1 << bit):
                    reg = index + bit // 2
                    slc = bit & 1
                    if reg < X_COUNT:
                        result.append(("x", reg, slc, bit))
        elif file_id == 1:
            if index < Q_COUNT and mask == 1:
                result.append(("q", index, 0, 0))
        elif file_id == 2:
            if index < CM_COUNT:
                for bit in range(4):
                    if mask & (1 << bit):
                        result.append(("cm", index, bit, bit))
        return result

    def _read_slice(self, item, bypass=None):
        file_id, index, slc, bit = item
        if bypass and (file_id, index, slc) in bypass:
            value = bypass[(file_id, index, slc)]
            if value is None:
                return 0, False
            if isinstance(value, tuple):
                return value
            return value, True
        if file_id == "x":
            return self.x[index][slc], self.x_known[index][slc]
        if file_id == "q":
            return self.q[index], self.q_known[index]
        return self.cm[index][slc], self.cm_known[index][slc]

    def _read(self, sel, width, bypass=None):
        selected = self._sel_slices(sel)
        value = 0
        known = 0
        out_bit = 0
        for item in selected:
            file_id, index, slc, _ = item
            data, valid = self._read_slice(item, bypass)
            part_width = 128 if file_id == "q" else 256
            value |= (data & ((1 << part_width) - 1)) << out_bit
            bits = _field_mask(part_width) if valid is True else int(valid)
            known |= bits << out_bit
            out_bit += part_width
        # Unselected output bits are specified as zero.
        known |= _field_mask(width, 0) & ~_field_mask(out_bit, 0)
        return value & ((1 << width) - 1), known & ((1 << width) - 1)

    def _read_first(self, sel, bypass=None):
        selected = self._sel_slices(sel)
        if not selected:
            return 0, 0
        data, valid = self._read_slice(selected[0], bypass)
        return data, MASK256 if valid is True else int(valid)

    @staticmethod
    def _group_for(port, file_id):
        if file_id == "q":
            return None
        if port in (0, 1, 2) and file_id == "x":
            return "va"
        if port in (3, 4) and file_id == "x":
            return "vb"
        if port in (5, 9) and file_id == "x":
            return "vm"
        if port in (0, 1, 7, 8, 9) and file_id == "cm":
            return "am"
        if port == 6 and file_id == "cm":
            return "av"
        return None

    def _candidates(self, values):
        candidates = []
        for port, raw in enumerate(values["wr_i"]):
            wr = unpack_wr(raw)
            if not wr["we"]:
                continue
            if not is_legal_write(port, wr["sel"], wr["stg"]):
                continue
            if not self.tier2 and port in (2, 4, 5, 6, 7, 8):
                continue
            items = self._sel_slices(wr["sel"])
            # Even an empty selection competes for the whole group.
            file_name = ("x", "q", "cm")[unpack_sel(wr["sel"])["file"]]
            candidates.append({"kind": "wr", "port": port, "wr": wr,
                               "items": items, "group": self._group_for(
                                   port, file_name)})
        vmov = self.stages[1]
        if vmov and vmov["vmov"]["valid"]:
            ctl = vmov["vmov"]
            src_items = self._sel_slices(ctl["src"])
            dst_items = self._sel_slices(ctl["dst"])
            if vmov.get("vmov_read") is None:
                src_value, src_mask = self._read(ctl["src"], 1024)
            else:
                src_value, src_mask = vmov["vmov_read"]
            candidates.append({"kind": "vmov", "port": 9,
                               "wr": {"we": 1, "byp": ctl["byp_dst"],
                                      "stg": 2, "sel": ctl["dst"],
                                      "data": src_value},
                               "items": dst_items,
                               "group": self._group_for(9, dst_items[0][0])
                               if dst_items else None,
                               "src_mask": src_mask, "src_items": src_items})
        return candidates

    def _resolve(self, values):
        candidates = self._candidates(values)
        minima = {}
        for item in candidates:
            group = item["group"]
            if group:
                minima[group] = min(minima.get(group, 16), item["wr"]["stg"])
        dropped = False
        claims = {}
        for item in candidates:
            group = item["group"]
            if group and item["wr"]["stg"] != minima[group]:
                dropped |= bool(item["items"])
                continue
            for position, target in enumerate(item["items"]):
                claims.setdefault(target[:3], []).append((item, position, target))
        fragments = {}
        unknown = set()
        for key, entries in claims.items():
            youngest = min(entry[0]["wr"]["stg"] for entry in entries)
            winners = [entry for entry in entries if entry[0]["wr"]["stg"] == youngest]
            dropped |= len(winners) < len(entries)
            if len(winners) != 1:
                unknown.add(key)
                continue
            item, position, target = winners[0]
            fragment = fragments.setdefault(item["port"], dict(item, items=[], orders={}))
            fragment["items"].append(target)
            fragment["orders"][target] = position
        return list(fragments.values()), dropped, bool(unknown), unknown

    @staticmethod
    def _part(item, target):
        width = 128 if target[0] == "q" else 256
        mask = _field_mask(width)
        offset = width * item["orders"][target]
        data = (item["wr"]["data"] >> offset) & mask
        bits = (item.get("src_mask", MASK1024) >> offset) & mask
        return data, True if bits == mask else (bits or False)

    def _bypass_map(self, values, resolution=None):
        accepted, _, _, unknown = resolution or self._resolve(values)
        bypass = {}
        for item in accepted:
            if item["wr"]["byp"]:
                for target in item["items"]:
                    if target[0] == "x":
                        bypass[target[:3]] = self._part(item, target)
        if unknown:
            for item in self._candidates(values):
                if item["wr"]["byp"]:
                    for target in item["items"]:
                        if target[0] == "x" and target[:3] in unknown:
                            bypass[target[:3]] = None
        return bypass

    def violations(self, values):
        pipe = unpack_pipe(values["pipe_i"])
        rd = unpack_rd(values["rd_i"])
        move = unpack_vmov(values["vmov_i"])
        bad = set()
        for port, raw in enumerate(values["wr_i"]):
            if raw >> 1039:
                w = unpack_wr(raw)
                if (not is_legal_write(port, w["sel"], w["stg"]) or
                        (self.sampled_reset and values["rst_n"] and not self.stages[w["stg"] - 1])):
                    bad.add("RFV_ENV_WR")
        if values["rst_n"] and self.held is not None:
            if any(((a | b) >> 1039) and a != b
                   for a, b in zip(self.held, values["wr_i"])):
                bad.add("PIPE_ENV_OPND")
        if pipe["iss"]:
            if not pipe["step"]:
                bad.add("PIPE_ISS")
            if values["rst_n"] and pipe["seq"] != self.next_seq:
                bad.add("PIPE_SEQ")
            for field in READ_MAX_SLICES:
                if rd.get(field + "_en", 1) and not is_legal_read_selector(field, rd[field]):
                    bad.add("PIPE_ENV_CTL")
            if move["valid"] and not legal_move(move):
                bad.add("PIPE_ENV_CTL")
        return bad

    def _skip(self, name, reason):
        self.undefined_counts[reason] += 1
        self.undefined_by_output[name + "." + reason] += 1

    def comb(self, values):
        if not self.defined or self.poisoned:
            outputs = self._none_outputs()
            # Before the first sampling edge the stage history is arbitrary.
            # A held first reset still has a defined, low write conflict.
            if not self.poisoned and not values["rst_n"] and not unpack_pipe(values["pipe_i"])["step"]:
                outputs["wb_conflict_o"] = 0
            for name, result in outputs.items():
                if result is None:
                    self._skip(name, "after_violation" if self.poisoned else "power_up")
            return outputs
        resolution = self._resolve(values)
        bypass = self._bypass_map(values, resolution)
        outputs = {}
        stage0 = self.stages[0]
        stage1 = self.stages[1]
        stage2 = self.stages[2]
        stage6 = self.stages[6]
        if stage0 and stage0["rd"]["rs_en"]:
            outputs["op_rs_o"] = self._read(stage0["rd"]["rs"], 1024)
        else:
            outputs["op_rs_o"] = None
        if stage6 and stage6["rd"]["ru_en"]:
            outputs["op_ru_o"] = self._read(stage6["rd"]["ru"], 256)
        else:
            outputs["op_ru_o"] = None
        outputs["op_rq_o"] = (None if not stage1 else
                               self._read(pack_sel(1, stage1["rd"]["rq"], 1),
                                          128))
        if stage0:
            outputs["op_mva_o"] = self._read(
                stage0["rd"]["mva"], 1024,
                bypass if stage0["rd"]["mva_byp"] else None)
            outputs["op_mvb_o"] = self._read(
                stage0["rd"]["mvb"], 512,
                bypass if stage0["rd"]["mvb_byp"] else None)
        else:
            outputs["op_mva_o"] = None
            outputs["op_mvb_o"] = None
        if stage0:
            outputs["op_vca_o"] = self._read(stage0["rd"]["vca"], 1024)
            outputs["op_vcb_o"] = self._read(stage0["rd"]["vcb"], 512)
            outputs["op_vcq_o"] = self._read(pack_sel(1, stage0["rd"]["vcq"], 1),
                                               128)
        else:
            outputs["op_vca_o"] = outputs["op_vcb_o"] = outputs["op_vcq_o"] = None
        if stage2:
            outputs["op_ac1_o"] = self._read(stage2["rd"]["ac1"], 1024)
            outputs["op_ac2_o"] = self._read(stage2["rd"]["ac2"], 1024)
        else:
            outputs["op_ac1_o"] = outputs["op_ac2_o"] = None
        if stage0 and stage6 and stage0["rd"]["rs_en"] and stage6["rd"]["ru_en"]:
            rs = unpack_sel(stage0["rd"]["rs"])
            if rs["file"] == 0:
                outputs["op_ru_o"] = self._read_first(stage0["rd"]["rs"])
                outputs["rd_conflict_o"] = 1
            else:
                outputs["rd_conflict_o"] = 0
        else:
            outputs["rd_conflict_o"] = 0
        _, dropped, undefined, _ = resolution
        outputs["wb_conflict_o"] = (None if undefined else
                                     int(unpack_pipe(values["pipe_i"])["step"] and dropped))
        bad = self.violations(values)
        if bad & {"RFV_ENV_WR", "PIPE_ENV_OPND"}:
            for field in ("mva", "mvb"):
                if stage0 and stage0["rd"][field + "_byp"] and stage0["rd"][field] >> 8 == 0:
                    outputs[f"op_{field}_o"] = None
            outputs["wb_conflict_o"] = None
        for name, result in outputs.items():
            if name == "wb_conflict_o":
                if result is None:
                    self._skip(name, "environment" if bad else "same_stage")
                continue
            if not name.startswith("op_"):
                continue
            field = name[3:-2]
            package = self.stages[READ_STAGE[field] - 1]
            if result is None:
                reason = ("empty" if not package else
                          "disabled" if not package["rd"].get(field + "_en", 1)
                          else "environment")
                self._skip(name, reason)
            elif result[1] != _field_mask(READ_WIDTH[field]):
                selector = read_selector(package["rd"], field)
                if field == "ru" and outputs["rd_conflict_o"]:
                    selector = stage0["rd"]["rs"]
                for pos, target in enumerate(self._sel_slices(selector)):
                    if pos * 256 >= READ_WIDTH[field]:
                        break
                    width = 128 if target[0] == "q" else 256
                    bits = _field_mask(width, pos * 256)
                    if result[1] & bits != bits:
                        key = target[:3]
                        reason = self.unknown_reason.get(key, "unwritten")
                        if field in ("mva", "mvb") and package["rd"][field + "_byp"] and key in bypass:
                            reason = "same_stage" if bypass[key] is None else "vmov_source"
                        self._skip(name, reason)
        return outputs

    def _write_state(self, item):
        for target in item["items"]:
            file_id, index, slc, _ = target
            part, known = self._part(item, target)
            if known is True:
                self.unknown_reason.pop(target[:3], None)
            else:
                self.unknown_reason[target[:3]] = "vmov_source"
            if file_id == "x":
                self.x[index][slc], self.x_known[index][slc] = part, known
            elif file_id == "q":
                self.q[index], self.q_known[index] = part, known
            else:
                self.cm[index][slc], self.cm_known[index][slc] = part, known

    def step(self, values):
        if not values["rst_n"]:
            self.defined = True
            self.sampled_reset = True
            self.stages = [None] * PIPE_STAGES
            self.next_seq = 0
            self.held = None
            self.poisoned = False
            return
        if not self.defined or self.poisoned:
            return
        if self.violations(values):
            self.poisoned = True
            self.x_known = [[False] * 2 for _ in range(X_COUNT)]
            self.cm_known = [[False] * 4 for _ in range(CM_COUNT)]
            self.q_known = [False] * Q_COUNT
            self.unknown_reason.clear()
            return
        pipe = unpack_pipe(values["pipe_i"])
        self.held = None if pipe["step"] else tuple(values["wr_i"])
        self.next_seq = (self.next_seq + pipe["iss"]) % 16
        if pipe["step"]:
            accepted, _, _, unknown = self._resolve(values)
            # VMOV reads its source before this beat's state writes commit.
            # Current accepted bypass data remains visible to the read, while
            # a simultaneous lower-stage write cannot rewrite the source.
            if self.stages[0] and self.stages[0]["vmov"]["valid"]:
                vmov_bypass = (self._bypass_map(values)
                               if self.stages[0]["vmov"]["byp_src"] else None)
                self.stages[0]["vmov_read"] = self._read(
                    self.stages[0]["vmov"]["src"], 1024, vmov_bypass)
            for item in accepted:
                self._write_state(item)
            for file_id, index, slc in sorted(unknown):
                self.unknown_reason[file_id, index, slc] = "same_stage"
                if file_id == "x":
                    self.x_known[index][slc] = False
                elif file_id == "q":
                    self.q_known[index] = False
                else:
                    self.cm_known[index][slc] = False
            self.stages = [None] + self.stages[:-1]
            if pipe["iss"]:
                self.stages[0] = {"rd": unpack_rd(values["rd_i"]),
                                  "vmov": unpack_vmov(values["vmov_i"]),
                                  "vmov_read": None}


OUTPUTS = ("op_rs_o", "op_ru_o", "op_rq_o", "op_mva_o", "op_mvb_o",
           "op_vca_o", "op_vcb_o", "op_vcq_o", "op_ac1_o", "op_ac2_o",
           "wb_conflict_o", "rd_conflict_o")
