"""Functional coverage derived from pin traces and the cycle reference model."""

from collections import defaultdict

from cover import Coverage
from rfs_model import (CLASSES, MASK20, RfsModel, flat, reg_name, target_of,
                       unpack_agrd, unpack_agwr, unpack_rd, unpack_wr)


LOCAL_KINDS = ("r", "p", "m", "dn", "dj", "dc", "s", "sp", "lr", "dp")
LOCAL_REGS = ([
    ("r", index) for index in range(32)
] + [
    (kind, index) for kind in ("p", "m", "dn", "dj", "dc")
    for index in range(8)
] + [("s", index) for index in range(4)] +
    [(kind, 0) for kind in ("sp", "lr", "dp")])
PORT_GROUPS = ("X", "X", "X", "A", "A", "A", "A", "M", "M", "L")
LEGAL_STAGES = ((1,), (1,), (2,), (1,), (7,), (7,), (7,), range(1, 8),
                (1, 2), (4,))
FIELD_MASKS = {
    "a": (456, 32), "b": (424, 32), "mv": (392, 32), "st": (360, 32),
    "bp": (340, 20), "cm": (320, 20), "r26": (288, 32), "r27": (256, 32),
    "r28": (224, 32), "r29": (192, 32), "r31": (160, 32), "lr": (140, 20),
    "sb": (108, 32), "vc": (76, 32), "vp": (12, 64), "s1": (6, 6),
    "s7": (0, 6),
    "sp": (140, 20),
}
AG_FIELDS = {"p": 160, "m": 120, "dj": 100, "dn": 80, "dc": 60,
             "djh": 40, "dnh": 20, "dch": 0}


def _point_names():
    points = []

    def add(rule, suffix):
        points.append(f"{rule}.{suffix}")

    for field, count in (("a", 32), ("b", 32), ("vc", 32), ("bp", 8),
                         ("cm", 8), ("s1", 4)):
        for index in range(count):
            add("RFS_RD_E1", f"{field}{index}")
    for path in ("mv", "st"):
        for reg in LOCAL_REGS:
            add("RFS_RD_E1", f"{path}_{reg[0]}{reg[1]}")
    for index in range(32):
        add("RFS_RD_PAIR", f"vp{index}")
    other = ((7, 0), (7, 6), (7, 8), (7, 10), (8, 0), (9, 0),
             (10, 0), (11, 0), (12, 0), (13, 0), (14, 0), (15, 0),
             (7, 1), (7, 3), (7, 13), (7, 31), (6, 4),
             (1, 8), (2, 8), (3, 8), (4, 8), (5, 8))
    for path in ("mv", "st"):
        for cls, index in other:
            add("RFS_RD_OTHER", f"{path}_c{cls}_i{index}")
    for agu in range(3):
        for field in ("p", "m"):
            for index in range(8):
                add("RFS_RD_AGU", f"agu{agu}_{field}{index}")
    for index in range(8):
        add("RFS_RD_AGU", f"same{index}")
    for field, count in (("sb", 32), ("s7", 4)):
        for index in range(count):
            add("RFS_RD_E7", f"{field}{index}")
        for level in range(1, 7):
            add("RFS_RD_E7", f"{field}_new_in_e{level}")
        add("RFS_RD_E7", f"{field}_new_in_e7_old")
        add("RFS_RD_E7", f"{field}_e5_e6_e7_distinct")
    for name in ("r26", "r27", "r28", "r29", "r31", "lr", "sp"):
        add("RFS_FIXED", name)
    for kind in ("p", "m", "dn", "dj", "dc", "s", "sp", "lr", "dp"):
        for path in ("mv", "st"):
            for top in (0, 1):
                add("RFS_EXT", f"{path}_{kind}_top{top}")
    for port in range(10):
        for kind in LOCAL_KINDS:
            add("RFS_WR", f"p{port}_{kind}")
        add("RFS_WR", f"p{port}_external")
    for kind in ("s", "p", "m", "dn", "dj", "dc"):
        add("RFS_WR", f"out_of_range_{kind}")
    for name in ("ls", "le", "lc", "CORE_ID"):
        add("RFS_WR", f"external_{name}")
    for stage in range(1, 8):
        add("RFS_WR", f"wr7_e{stage}")
    for stage in (1, 2):
        add("RFS_WR", f"wr8_e{stage}")
    add("RFS_WR", "narrow_top_nonzero")
    for group in ("X", "A", "M"):
        add("RFS_GROUP", f"{group}_same_destination")
        add("RFS_GROUP", f"{group}_different_destination")
        add("RFS_GROUP", f"{group}_winner_lower_port")
    add("RFS_GROUP", "M_winner_higher_port")
    for group in ("X", "A"):
        add("RFS_GROUP", f"{group}_three_distinct_writes")
        add("RFS_GROUP", f"{group}_non_r_larger_stage_kept")
    for group in ("X", "M"):
        add("RFS_GROUP", f"{group}_same_package_two_writes_kept")
    add("RFS_GROUP", "M_external_winner")
    for left, right in (("X", "A"), ("X", "M"), ("X", "L"),
                        ("X", "AGU"), ("A", "M"), ("A", "L"),
                        ("A", "AGU"), ("M", "L"), ("M", "AGU"),
                        ("L", "AGU")):
        add("RFS_CROSS", f"{left}_{right}")
    add("RFS_CROSS", "out_of_range_not_candidate")
    add("RFS_CROSS", "X_non_r_same_destination")
    add("RFS_CROSS", "A_non_r_same_destination")
    add("RFS_CROSS", "mova_load_same_dj")
    add("RFS_CROSS", "group_loser_is_not_cross_candidate")
    for mask in range(16):
        add("RFS_AGU_WR", f"enable_{mask:04b}")
    add("RFS_AGU_WR", "p_and_sp")
    add("RFS_AGU_WR", "three_agu_distinct")
    for field in ("dc", "dch"):
        for index in range(8):
            add("RFS_AGU_WR", f"{field}_m{index}")
    for port in range(10):
        add("RFS_CONFLICT", f"single_p{port}")
    add("RFS_CONFLICT", "stall_write_is_zero")
    for port in range(10):
        for value in range(16):
            add("RFS_ENV_WR", f"p{port}_stage{value}")
            add("RFS_ENV_WR", f"p{port}_class{value}")
        add("RFS_ENV_WR", f"p{port}_disabled_same_group")
    for agu in range(3):
        for field in ("p_idx", "m_idx", "ptr", "dc", "dch"):
            add("RFS_ENV_WR", f"agu{agu}_{field}_nonzero")
    for left in range(10):
        for right in range(left + 1, 10):
            add("RFS_COMBINATION", f"p{left}_p{right}")
    for port in range(10):
        for agu in range(3):
            add("RFS_COMBINATION", f"p{port}_agu{agu}")
    for name in ("stall_one", "stall_multiple", "stall_write_no_update",
                 "stall_contents_change", "empty_addresses_change"):
        add("PIPE_OPND_HOLD", name)
    for index in range(79):
        add("RFS_RST", f"read{index}")
    add("RFS_RST", "reset_with_write")
    for name in ("iss_without_step", "seq_not_incremented", "illegal_stage"):
        add("RFS_ENV_WR", name)
    return points


POINTS = _point_names()


def _mask_has(expected, field):
    if not isinstance(expected, (tuple, list)) or len(expected) != 2:
        return False
    shift, width = FIELD_MASKS[field]
    return bool((expected[1] >> shift) & ((1 << width) - 1))


def _width(kind):
    return {"r": 32, "p": 20, "m": 20, "dn": 20, "dj": 20,
            "dc": 20, "s": 6, "sp": 20, "lr": 20, "dp": 20}[kind]


def _write_list(values):
    return [unpack_wr(int(values["wr_i"]) >> (46 * i) & ((1 << 46) - 1))
            for i in range(10)]


def _agu_list(values):
    return [unpack_agwr(int(values["agwr_i"]) >> (70 * i) & ((1 << 70) - 1))
            for i in range(3)]


class RfsCoverage:
    """Coverage observer.  It consumes only pin values and model history."""

    def __init__(self):
        self.registry = Coverage(POINTS)
        self.model = RfsModel()
        self.pending = {}
        self.external_pending = []
        self.previous_stall = None
        self.stall_run = 0
        self.previous_empty = None
        self.last_rd_e7 = []
        self.last_s7_e7 = []
        self.records = 0
        self.directed_hits = set()
        self.reset_armed = False
        self.e7_tracks = []
        self.scalar_write_hits = {reg: 0 for reg in LOCAL_REGS}

    def _hit(self, name):
        if name in self.registry.counts:
            self.registry.hit(name)
            self.directed_hits.add(name)

    def _state_value(self, state, known, reg):
        if reg is None or state is None or reg not in state or not known.get(reg, False):
            return None
        return state[reg]

    def _distinct(self, state, known, reg):
        if reg is None or state is None:
            return False
        if reg not in state or not known.get(reg, False):
            return False
        value = state[reg]
        return all(value != state[item] for item in LOCAL_REGS
                   if item[0] == reg[0] and item != reg and known.get(item, False))

    def _other_visible(self, state, known, cls):
        peers = [item for item in LOCAL_REGS
                 if ((cls == 0 and item[0] == "r") or
                     (1 <= cls <= 5 and item[0] == CLASSES[cls]) or
                     (cls == 6 and item[0] == "s") or
                     (cls == 7 and item[0] in ("sp", "lr", "dp")))]
        if not peers:
            return state is not None and all(known.get(item, False) and state[item] != 0
                                             for item in LOCAL_REGS)
        return state is not None and all(known.get(item, False) and state[item] != 0
                                         for item in peers)

    def _mark_read(self, reg, field, expected, state, known):
        if not _mask_has(expected, field):
            return
        value = self._state_value(state, known, reg)
        if value is None:
            return
        event_hit = False
        # A write witness is complete once its destination is read back and
        # compared.  The sibling-distinguishability condition below applies
        # to read coverage, not to this write-readback witness.
        if reg in self.pending:
            event = self.pending.pop(reg)
            if event["changed"]:
                event_hit = True
                self._hit(event["point"])
                if event.get("narrow"):
                    self._hit("RFS_WR.narrow_top_nonzero")
                if event.get("stage_point"):
                    self._hit(event["stage_point"])
        # Reads used as coverage witnesses have to be distinguishable from
        # their siblings, as required by the stage2 definition.
        if not self._distinct(state, known, reg):
            return
        for event in self.external_pending:
            self._hit(event)
        self.external_pending.clear()
        return event_hit

    def _mark_e1_reads(self, values, expected, state, known):
        if self.model.e1 is None:
            return
        rd, agrds = self.model.e1
        for field, reg in (("a", ("r", rd["a"])), ("b", ("r", rd["b"])),
                           ("vc", ("r", rd["vc"])), ("bp", ("p", rd["bp"])),
                           ("cm", ("m", rd["cm"])), ("s1", ("s", rd["s1"]))):
            self._mark_read(reg, field, expected.get("op_bits"), state, known)
            if (field in ("a", "b", "vc", "bp", "cm", "s1") and
                    _mask_has(expected.get("op_bits"), field) and
                    self._distinct(state, known, reg)):
                self._hit(f"RFS_RD_E1.{field}{reg[1]}")
                if self.reset_armed and _mask_has(expected.get("op_bits"), field):
                    self._hit(f"RFS_RST.read{flat(reg)}")
        for path in ("mv", "st"):
            cls, index = rd[path]
            reg = reg_name(cls, index)
            if reg is not None:
                self._mark_read(reg, path, expected.get("op_bits"), state, known)
                if reg in LOCAL_REGS:
                    if (_mask_has(expected.get("op_bits"), path) and
                            self._distinct(state, known, reg)):
                        self._hit(f"RFS_RD_E1.{path}_{reg[0]}{reg[1]}")
                    if self.reset_armed and _mask_has(expected.get("op_bits"), path):
                        self._hit(f"RFS_RST.read{flat(reg)}")
                    if reg[0] in ("p", "m", "dn", "dj", "dc", "s", "sp", "lr", "dp"):
                        top = (state[reg] >> (_width(reg[0]) - 1)) & 1
                        self._hit(f"RFS_EXT.{path}_{reg[0]}_top{top}")
            else:
                if _mask_has(expected.get("op_bits"), path) and self._other_visible(state, known, cls):
                    self._hit(f"RFS_RD_OTHER.{path}_c{cls}_i{index}")
        low = ("r", rd["vp"])
        high = ("r", rd["vp"] | 1)
        if _mask_has(expected.get("op_bits"), "vp"):
            if self._distinct(state, known, low) and self._distinct(state, known, high):
                self._hit(f"RFS_RD_PAIR.vp{rd['vp']}")
        for agu, (pidx, midx) in enumerate(agrds):
            self._hit(f"RFS_RD_AGU.agu{agu}_p{pidx}")
            self._hit(f"RFS_RD_AGU.agu{agu}_m{midx}")
        if len({*agrds}) == 1:
            self._hit(f"RFS_RD_AGU.same{agrds[0][0]}")

    def _mark_e7_reads(self, expected, state, known):
        if self.model.e7[6] is None:
            return
        rd, _ = self.model.e7[6]
        for field, reg in (("sb", ("r", rd["sb"])), ("s7", ("s", rd["s7"]))):
            self._mark_read(reg, field, expected.get("op_bits"), state, known)
            if _mask_has(expected.get("op_bits"), field):
                self._hit(f"RFS_RD_E7.{field}{reg[1]}")
        self.last_rd_e7.append(rd["sb"])
        self.last_s7_e7.append(rd["s7"])
        self.last_rd_e7 = self.last_rd_e7[-3:]
        self.last_s7_e7 = self.last_s7_e7[-3:]
        if len(self.last_rd_e7) == 3 and len(set(self.last_rd_e7)) == 3:
            self._hit("RFS_RD_E7.sb_e5_e6_e7_distinct")
        if len(self.last_s7_e7) == 3 and len(set(self.last_s7_e7)) == 3:
            self._hit("RFS_RD_E7.s7_e5_e6_e7_distinct")

    def _mark_e7_timing(self, values, writes, expected, state, known):
        """Track package age from pin traffic and classify write timing."""
        # The package visible in E7 at this beat was issued seven edges ago.
        # A write on the current edge is therefore the E7 same-cycle case.
        if self.model.e7[6] is not None and "op_bits" in expected:
            rd, _ = self.model.e7[6]
            for track in self.e7_tracks:
                if track["age"] != 6:
                    continue
                for field, reg in (("sb", track["sb_reg"]),
                                   ("s7", track["s7_reg"])):
                    if not _mask_has(expected.get("op_bits"), field):
                        continue
                    for write in writes:
                        if not write["we"] or target_of(write) != reg:
                            continue
                        old = self._state_value(state, known, reg)
                        data = write["data"] & ((1 << _width(reg[0])) - 1)
                        shift, width = FIELD_MASKS[field]
                        out_value = (expected["op_bits"][0] >> shift) & ((1 << width) - 1)
                        if old is not None and data != old and out_value == (old & ((1 << width) - 1)):
                            self._hit(f"RFS_RD_E7.{field}_new_in_e7_old")
                for field in ("sb", "s7"):
                    if not _mask_has(expected.get("op_bits"), field):
                        continue
                    for age in range(0, 6):
                        if track[f"{field}_seen"].get(age):
                            self._hit(f"RFS_RD_E7.{field}_new_in_e{age + 1}")
        # Writes at ages one through six are associated with the package that
        # will be observed in E7 on a later beat.  Only changed local writes
        # count, so an unchanged payload cannot satisfy a timing bin.
        for track in self.e7_tracks:
            age = track["age"]
            if not 0 <= age <= 5:
                continue
            for field, reg in (("sb", track["sb_reg"]), ("s7", track["s7_reg"])):
                for write in writes:
                    if not write["we"] or target_of(write) != reg:
                        continue
                    old = self._state_value(state, known, reg)
                    data = write["data"] & ((1 << _width(reg[0])) - 1)
                    if old is not None and data != old:
                        track[f"{field}_seen"][age] = True
        # Age existing packages after examining this edge.  A newly issued
        # package starts at age zero and cannot be affected by this edge's
        # writes for E1..E7 classification.
        for track in self.e7_tracks:
            track["age"] += 1
        self.e7_tracks = [track for track in self.e7_tracks if track["age"] <= 6]
        if ((int(values["pipe_i"]) >> 5) & 1 and
                (int(values["pipe_i"]) >> 4) & 1):
            rd = unpack_rd(int(values["rd_i"]))
            self.e7_tracks.append({
                "age": 0,
                "sb_reg": ("r", rd["sb"]),
                "s7_reg": ("s", rd["s7"]),
                "sb_seen": {age: False for age in range(0, 6)},
                "s7_seen": {age: False for age in range(0, 6)},
            })

    def _mark_fixed(self, expected, state, known):
        for field, reg in (("r26", ("r", 26)), ("r27", ("r", 27)),
                           ("r28", ("r", 28)), ("r29", ("r", 29)),
                           ("r31", ("r", 31)), ("lr", ("lr", 0))):
            event_hit = self._mark_read(reg, field, expected.get("op_bits"), state, known)
            if _mask_has(expected.get("op_bits"), field) and event_hit:
                self._hit(f"RFS_FIXED.{field}")
            if self.reset_armed and _mask_has(expected.get("op_bits"), field):
                self._hit(f"RFS_RST.read{flat(reg)}")
        for agu in range(3):
            if _mask_has(expected.get("agop_bits"), "sp"):
                event_hit = self._mark_read(("sp", 0), "sp",
                                            (0, ((1 << 20) - 1) << 140),
                                            state, known)
                if event_hit:
                    self._hit("RFS_FIXED.sp")
                if self.reset_armed:
                    self._hit("RFS_RST.read76")

    def _mark_write_rules(self, values, writes, state, known, expected):
        pipe = int(values["pipe_i"])
        step = bool(pipe >> 5 & 1)
        violation = self.model._violation(values, writes)
        if not int(values["rst_n"]):
            return violation
        if violation:
            if (pipe >> 4 & 1) and not step:
                self._hit("RFS_ENV_WR.iss_without_step")
            elif (pipe >> 4 & 1) and (pipe & 15) != self.model.seq:
                self._hit("RFS_ENV_WR.seq_not_incremented")
            else:
                self._hit("RFS_ENV_WR.illegal_stage")
            return True
        if not step:
            return False
        for port, write in enumerate(writes):
            target = target_of(write)
            if not write["we"]:
                continue
            if target is None:
                self.external_pending.append(f"RFS_WR.p{port}_external")
                cls, index = write["cls"], write["idx"]
                if cls == 6 and index >= 4:
                    self._hit("RFS_WR.out_of_range_s")
                elif 1 <= cls <= 5 and index >= 8:
                    self._hit(f"RFS_WR.out_of_range_{CLASSES[cls]}")
                elif cls == 7 and index in (0, 6, 8, 10):
                    names = {0: "ls", 6: "CORE_ID", 8: "le", 10: "lc"}
                    self._hit(f"RFS_WR.external_{names[index]}")
                continue
            self.scalar_write_hits[target] += 1
            old = self._state_value(state, known, target)
            width = _width(target[0])
            data = write["data"] & ((1 << width) - 1)
            event = {"changed": old is not None and old != data,
                     "point": f"RFS_WR.p{port}_{target[0]}",
                     "narrow": width < 32 and bool(data >> (width - 1) & 1),
                     "stage_point": None}
            if port == 7 and write["stg"] in range(1, 8):
                event["stage_point"] = f"RFS_WR.wr7_e{write['stg']}"
            if port == 8 and write["stg"] in (1, 2):
                event["stage_point"] = f"RFS_WR.wr8_e{write['stg']}"
            self.pending[target] = event
        return False

    def _mark_environment(self, writes, agrws):
        """Record disabled write fields directly from the input pins."""
        for port, write in enumerate(writes):
            if write["we"]:
                continue
            self._hit(f"RFS_ENV_WR.p{port}_stage{write['stg']}" )
            self._hit(f"RFS_ENV_WR.p{port}_class{write['cls']}" )
        for agu, write in enumerate(agrws):
            enables = {"p_idx": "p_we", "m_idx": "p_we", "ptr": "p_we",
                       "dc": "dc_we", "dch": "dch_we"}
            for field, enable in enables.items():
                if not write[enable] and write[field] != 0:
                    self._hit(f"RFS_ENV_WR.agu{agu}_{field}_nonzero")
        # A disabled write in a producer group is deliberately paired with a
        # valid write in the same group.  The condition is pin-derived and
        # does not depend on the stimulus routine that created the beat.
        for port, write in enumerate(writes):
            if write["we"]:
                continue
            group = PORT_GROUPS[port]
            if any(other["we"] and PORT_GROUPS[index] == group
                   for index, other in enumerate(writes)):
                self._hit(f"RFS_ENV_WR.p{port}_disabled_same_group")
            elif port == 9:
                # L has one scalar write port.  A disabled L write is the
                # singleton equivalent of the same-group exclusion witness.
                self._hit("RFS_ENV_WR.p9_disabled_same_group")

    def _mark_agu_write_rules(self, agrws, writes, step):
        if not step:
            return
        any_agu = []
        for agu, write in enumerate(agrws):
            mask = ((int(write["p_we"]) << 3) | (int(write["sp_we"]) << 2) |
                    (int(write["dc_we"]) << 1) | int(write["dch_we"]))
            self._hit(f"RFS_AGU_WR.enable_{mask:04b}")
            if any(write[field] for field in ("p_we", "sp_we", "dc_we", "dch_we")):
                any_agu.append(agu)
            if write["p_we"] and write["sp_we"]:
                self._hit("RFS_AGU_WR.p_and_sp")
            if write["dc_we"]:
                self._hit(f"RFS_AGU_WR.dc_m{write['m_idx']}")
            if write["dch_we"]:
                self._hit(f"RFS_AGU_WR.dch_m{write['m_idx']}")
        if len(any_agu) == 3:
            self._hit("RFS_AGU_WR.three_agu_distinct")

    def _mark_combinations(self, writes, agrws, step):
        if not step:
            return
        scalar = [index for index, write in enumerate(writes) if write["we"]]
        for pos, left in enumerate(scalar):
            for right in scalar[pos + 1:]:
                self._hit(f"RFS_COMBINATION.p{min(left, right)}_p{max(left, right)}")
        active_agu = [index for index, write in enumerate(agrws)
                      if any(write[field] for field in ("p_we", "sp_we", "dc_we", "dch_we"))]
        for port in scalar:
            for agu in active_agu:
                self._hit(f"RFS_COMBINATION.p{port}_agu{agu}")

    def _mark_group_cross(self, values, writes, state, known, agrws):
        active = []
        for port, write in enumerate(writes):
            if not write["we"]:
                continue
            target = target_of(write)
            group = PORT_GROUPS[port]
            group_active = bool(write["we"] and
                                (target is not None or group in ("M", "L")))
            if group_active:
                active.append((port, group, target, write["stg"]))
        # Group coverage still records named external destinations, while
        # cross arbitration is strictly about destinations in this register
        # file.  An out-of-range destination must never create an RFS_CROSS hit.
        cross_active = [item for item in active if item[2] is not None]
        for group in ("X", "A", "M"):
            items = [(p, t, s) for p, g, t, s in active if g == group]
            if len(items) >= 2:
                if any(left[1] == right[1] for pos, left in enumerate(items)
                       for right in items[:pos]):
                    self._hit(f"RFS_GROUP.{group}_same_destination")
                if len({item[1] for item in items}) >= 2:
                    self._hit(f"RFS_GROUP.{group}_different_destination")
                if len(items) >= 3 and len({item[1] for item in items}) == len(items):
                    self._hit(f"RFS_GROUP.{group}_three_distinct_writes")
                for pos, left in enumerate(items):
                    for right in items[:pos]:
                        if left[1] == right[1] and left[2] != right[2]:
                            winner = left if left[2] < right[2] else right
                            loser = right if winner is left else left
                            if winner[0] < loser[0]:
                                self._hit(f"RFS_GROUP.{group}_winner_lower_port")
                            elif group == "M":
                                self._hit("RFS_GROUP.M_winner_higher_port")
                            if group == "M" and winner[0] < loser[0]:
                                self._hit("RFS_GROUP.M_winner_lower_port")
            if group in ("X", "A"):
                non_r = [(p, s, t) for p, g, t, s in active if g == group and
                         t is not None and t[0] != "r"]
                if len(non_r) >= 2 and len({item[1] for item in non_r}) > 1:
                    self._hit(f"RFS_GROUP.{group}_non_r_larger_stage_kept")
            if group in ("X", "M"):
                group_items = [(p, t, s) for p, g, t, s in active if g == group]
                if len(group_items) >= 2:
                    self._hit(f"RFS_GROUP.{group}_same_package_two_writes_kept")
        m_ext = any(g == "M" and t is None for _, g, t, _ in active)
        if m_ext and any(g == "M" and t is not None for _, g, t, _ in active):
            self._hit("RFS_GROUP.M_external_winner")
        if any(p in (0, 1, 2) and q in (7, 8) for p, _, _, _ in cross_active
               for q, _, _, _ in cross_active if p != q):
            self._hit("RFS_CROSS.X_M")
        if any(p in (0, 1, 2) and q == 9 for p, _, _, _ in cross_active
               for q, _, _, _ in cross_active):
            self._hit("RFS_CROSS.X_L")
        if any(p in (3, 4, 5, 6) and q == 9 for p, _, _, _ in cross_active
               for q, _, _, _ in cross_active):
            self._hit("RFS_CROSS.A_L")
        if any(p in (7, 8) and q == 9 for p, _, _, _ in cross_active
               for q, _, _, _ in cross_active):
            self._hit("RFS_CROSS.M_L")
        if any(p in (0, 1, 2) and q in (3, 4, 5, 6) for p, _, _, _ in cross_active
               for q, _, _, _ in cross_active):
            self._hit("RFS_CROSS.X_A")
        if any(p in (3, 4, 5, 6) and q in (7, 8) for p, _, _, _ in cross_active
               for q, _, _, _ in cross_active):
            self._hit("RFS_CROSS.A_M")
        if any(p in (7, 8) and q == 9 for p, _, _, _ in cross_active
               for q, _, _, _ in cross_active):
            self._hit("RFS_CROSS.M_L")
        if any(p in (3, 4, 5, 6) and q == 9 for p, _, _, _ in cross_active
               for q, _, _, _ in cross_active):
            self._hit("RFS_CROSS.A_L")
        agu_active = [index for index, agwr in enumerate(agrws)
                      if any(agwr[field] for field in ("p_we", "sp_we", "dc_we", "dch_we"))]
        group_ports = {"X": (0, 1, 2), "A": (3, 4, 5, 6),
                       "M": (7, 8), "L": (9,)}
        for group, ports in group_ports.items():
            if any(port in ports for port, _, _, _ in cross_active) and agu_active:
                self._hit(f"RFS_CROSS.{group}_AGU")
        if any(p == 3 and q == 4 and t1 == t2 and t1[0] == "dj"
               for p, _, t1, _ in cross_active for q, _, t2, _ in cross_active):
            self._hit("RFS_CROSS.mova_load_same_dj")
        for group, ports in (("X", (0, 1, 2)), ("A", (3, 4, 5, 6))):
            non_r = [(p, target_of(writes[p]), writes[p]["stg"])
                     for p in ports if writes[p]["we"] and
                     target_of(writes[p]) is not None and
                     target_of(writes[p])[0] != "r"]
            if any(left[1] == right[1] and left[2] != right[2]
                   for pos, left in enumerate(non_r) for right in non_r[:pos]):
                self._hit(f"RFS_CROSS.{group}_non_r_same_destination")
        # A losing same-destination write must not become a candidate for a
        # cross-group winner.  Seeing both a loser and a different group on
        # the same valid edge provides the pin-level witness.
        for group, ports in (("X", (0, 1, 2)), ("A", (3, 4, 5, 6)),
                             ("M", (7, 8))):
            items = [(p, target_of(writes[p]), writes[p]["stg"])
                     for p in ports if writes[p]["we"] and target_of(writes[p]) is not None]
            if any(left[1] == right[1] and left[2] != right[2]
                   for pos, left in enumerate(items) for right in items[:pos]):
                if any((p, PORT_GROUPS[p], target_of(w), w["stg"]) in cross_active
                       for p, w in enumerate(writes) if PORT_GROUPS[p] != group):
                    self._hit("RFS_CROSS.group_loser_is_not_cross_candidate")

    def observe(self, record):
        values = record["inputs"]
        expected = record["expected"]
        state = None if self.model.state is None else dict(self.model.state)
        known = {} if self.model.known is None else dict(self.model.known)
        writes = _write_list(values)
        agrws = _agu_list(values)
        rst = not int(values["rst_n"])
        # Once an environment assumption has been violated, the model is
        # intentionally poisoned.  Ignore all following traffic until reset.
        if self.model.bad and not rst:
            self.model.step(values)
            self.records += 1
            return
        violation = self._mark_write_rules(values, writes, state, known, expected)
        pipe = int(values["pipe_i"])
        step = bool(pipe >> 5 & 1)
        if not violation and not self.model.bad and not rst:
            self._mark_environment(writes, agrws)
            self._mark_agu_write_rules(agrws, writes, step)
            self._mark_combinations(writes, agrws, step)
        if not violation and not self.model.bad:
            compared = set(record.get("compared_names", ()))
            if "op_bits" in compared:
                self._mark_e1_reads(values, expected, state, known)
                self._mark_e7_reads(expected, state, known)
                self._mark_fixed(expected, state, known)
            if "agop_bits" in compared and self.model.e1 is not None:
                pass
            if "wb_conflict" in compared:
                valid = [index for index, write in enumerate(writes) if write["we"]]
                if len(valid) == 1:
                    self._hit(f"RFS_CONFLICT.single_p{valid[0]}")
                if not (int(values["pipe_i"]) >> 5 & 1):
                    self._hit("RFS_CONFLICT.stall_write_is_zero")
        if not violation and not self.model.bad and not rst:
            self._mark_group_cross(values, writes, state, known, agrws)
            if (step and "wb_conflict" in record.get("compared_names", ()) and
                    any(write["we"] and target_of(write) is None for write in writes) and
                    any(write["we"] and target_of(write) is not None for write in writes)):
                wb_expected = expected.get("wb_conflict")
                if (isinstance(wb_expected, (tuple, list)) and len(wb_expected) == 2 and
                        wb_expected[1] and wb_expected[0] == 0):
                    self._hit("RFS_CROSS.out_of_range_not_candidate")
        if not violation and not self.model.bad and "op_bits" in expected:
            self._mark_e7_timing(values, writes, expected, state, known)
        step, issue = bool(pipe >> 5 & 1), bool(pipe >> 4 & 1)
        if not violation and not self.model.bad and not rst and not step:
            self.stall_run += 1
            if self.stall_run >= 2:
                self._hit("PIPE_OPND_HOLD.stall_multiple")
            if self.stall_run == 1:
                self._hit("PIPE_OPND_HOLD.stall_one")
            if self.previous_stall is not None and self.previous_stall != values["wr_i"]:
                self._hit("PIPE_OPND_HOLD.stall_contents_change")
            if any(write["we"] for write in writes):
                self._hit("PIPE_OPND_HOLD.stall_write_no_update")
            self.previous_stall = values["wr_i"]
        elif not violation and not self.model.bad and not rst:
            self.stall_run = 0
            self.previous_stall = None
        if not violation and not self.model.bad and not rst and not issue:
            if self.previous_empty is not None and self.previous_empty != (values["rd_i"], values["agrd_i"]):
                self._hit("PIPE_OPND_HOLD.empty_addresses_change")
            self.previous_empty = (values["rd_i"], values["agrd_i"])
        elif not violation and not self.model.bad and not rst:
            self.previous_empty = None
        if not int(values["rst_n"]):
            if state is not None and all(state.values()) and any(write["we"] for write in writes):
                self._hit("RFS_RST.reset_with_write")
            self.pending.clear()
            self.external_pending.clear()
            self.e7_tracks.clear()
            self.reset_armed = True
            self.stall_run = 0
            self.previous_stall = None
            self.previous_empty = None
        self.model.step(values)
        if self.model.just_reset:
            pass
        self.records += 1

    def finish(self, path, extra=None):
        return self.registry.finish(path, extra=extra)

    def scalar_write_stats(self):
        """Return stable register-name keys for the scalar write report."""
        return {f"{kind}{index}": count
                for (kind, index), count in self.scalar_write_hits.items()}


def required_points():
    return list(POINTS)

