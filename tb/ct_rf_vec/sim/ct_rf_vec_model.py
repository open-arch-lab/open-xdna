"""Cycle reference for ct_rf_vec. Storage keys identify physical slices."""

from typing import NamedTuple


X, Q, CM = range(3)
X_GROUP = ("XA", "XA", "XA", "XB", "XB", "XM", None, None, None)
CM_GROUP = ("CM", "CM", None, None, None, None, "CV", "CM", "CM")
MASK64 = (1 << 64) - 1


def slices(sel):
    """RFV_RD_PACK, RFV_WR. Enumerate aliases in packed bus order."""
    file = sel["file"]
    base = sel["idx"] * (2, 1, 4, 0)[file]
    return [(file, base + bit) for bit in range(4) if sel["mask"] & (1 << bit)]


# A fully known value is an int, a wholly unknown value is None. A half-q
# update can leave just 64 bits known. Preserve that information through
# moves, including the zero padding when a q is moved into a wider slice.
def words(value, count):
    if isinstance(value, tuple):
        return value
    if value is None:
        return (None,) * count
    return tuple((value >> (64 * k)) & MASK64 for k in range(count))


def extract(value, width, offset=0):
    if value is None:
        return None
    if isinstance(value, int):
        return (value >> offset) & ((1 << width) - 1)
    part = value[offset // 64:(offset + width) // 64]
    if all(word is None for word in part):
        return None
    if None in part:
        return part
    return sum(word << (64 * k) for k, word in enumerate(part))


class Write(NamedTuple):
    group: str | None
    stage: int
    dest: list
    data: int | tuple | None
    bypass: int


class Model:
    def __init__(self, ports):
        self.defined = False
        self.storage = {}
        self.pipe = [None] * 8  # Indexed by stage. E7 is the last read.
        self.move_data = None

    def read(self, sel, bypass=None):
        keys = slices(sel)
        data = [bypass[key] if bypass and key in bypass else self.storage.get(key)
                for key in keys]
        if not data:
            return 0
        if all(value is None for value in data):
            return None
        if all(isinstance(value, int) for value in data):
            return sum(value << (256 * k) for k, value in enumerate(data))
        packed = ()
        for (file, _), value in zip(keys, data):
            packed += words(value, 2) + (0, 0) if file == Q else words(value, 4)
        return packed

    def candidates(self, inputs):
        for port, write in enumerate(inputs["wr_i"]):
            if write["we"]:
                sel = write["sel"]
                group = {X: X_GROUP[port], CM: CM_GROUP[port]}.get(sel["file"])
                yield Write(group, write["stg"], slices(sel), write["data"], write["byp"])
        # RFV_VMOV. Use the source sampled on the edge into E2.
        e2 = self.pipe[2]
        if e2 and e2["vmov_i"]["valid"]:
            move = e2["vmov_i"]
            group = {X: "XM", CM: "CM"}.get(move["dst"]["file"])
            yield Write(group, 2, slices(move["dst"]), self.move_data, move["byp_dst"])

    def writes(self, inputs):
        # RFV_GROUP. Compete for a group before considering individual slices.
        requests = list(self.candidates(inputs))
        youngest = {}
        for w in requests:
            if w.group:
                youngest[w.group] = min(w.stage, youngest.get(w.group, w.stage))

        updates, stage, bypass = {}, {}, {}
        dropped = False
        for w in sorted(requests, key=lambda w: w.stage):
            if w.group and w.stage != youngest[w.group]:
                dropped = True
                continue
            # RFV_CROSS, PIPE_YOUNGEST. Earlier entries are younger.
            for n, key in enumerate(w.dest):
                if key in stage and stage[key] != w.stage:
                    dropped = True
                    continue
                tied = key in stage
                stage[key] = w.stage
                width = 128 if key[0] == Q else 256
                updates[key] = None if tied else extract(w.data, width, 256 * n)
                # RFV_BYP. An equal-stage tie also poisons forwarded data.
                if key[0] == X and (w.bypass or (tied and key in bypass)):
                    bypass[key] = updates[key]

        # RFV_QH. A full write takes precedence over the E7 half write.
        half = inputs["qwr_i"]
        if half["we"]:
            key = (Q, half["idx"])
            if key in updates:
                dropped = True
            else:
                pair = list(words(self.storage.get(key), 2))
                pair[half["hi"]] = half["data"]
                updates[key] = extract(tuple(pair), 128)
        return updates, dropped, bypass

    def comb(self, inputs):
        if not self.defined:
            return {}
        _, dropped, bypass = self.writes(inputs)
        # RFV_RD, RFV_RD_IDLE, PIPE_RBW. Read the pre-edge storage image.
        r1, r2, r3, r7 = (self.pipe[k]["rd_i"] if self.pipe[k] else {}
                          for k in (1, 2, 3, 7))
        op = dict.fromkeys(("rs", "ru", "rq", "mva", "mvb", "vca", "vcb", "vcq", "ac1", "ac2"))
        if r1:
            for name in ("mva", "mvb", "vca", "vcb"):
                value = self.read(r1[name], bypass if r1.get(name + "_byp") else None)
                op[name] = extract(value, 512) if name in ("mvb", "vcb") else value
            op["vcq"] = self.storage.get((Q, r1["vcq"]))
        if r2:
            op["rq"] = self.storage.get((Q, r2["rq"]))
        if r3:
            for name in ("ac1", "ac2"):
                op[name] = self.read(r3[name])

        # RFV_RD_SHARE. Two E1 clients make only these four outputs undefined.
        store_x = r1.get("rs_en") and r1["rs"]["file"] == X
        addr = r1.get("r4_en")
        conflict = None
        r4 = None
        if not (store_x and addr):
            conflict = int(bool((store_x or addr) and r7.get("ru_en")))
            if r1.get("rs_en"):
                op["rs"] = self.read(r1["rs"])
            if addr:
                r4 = extract(self.read(r1["r4"]), 256)
            if conflict:
                first = slices(r1["rs" if store_x else "r4"])[0]
                op["ru"] = self.storage.get(first)
            elif r7.get("ru_en"):
                op["ru"] = extract(self.read(r7["ru"]), 256)

        # The reference leaves a partly known output field unobserved.
        return {
            "op_o": {k: None if isinstance(v, tuple) else v for k, v in op.items()},
            "r4_o": None if isinstance(r4, tuple) else r4,
            "rd_conflict_o": conflict,
            "wb_conflict_o": int(inputs["pipe_i"]["step"] and dropped),  # RFV_WB_CONFLICT
        }

    def step(self, inputs):
        # RFV_RST, PIPE_RST. Discard in-flight moves, retain all three files.
        if not inputs["rst_n"]:
            self.defined = True
            self.pipe = [None] * 8
            self.move_data = None
            return
        pipe = inputs["pipe_i"]
        if not pipe["step"]:
            return
        updates, _, bypass = self.writes(inputs)
        move = self.pipe[1] and self.pipe[1]["vmov_i"]
        if move and move["valid"]:
            self.move_data = self.read(move["src"], bypass if move["byp_src"] else None)
        # PIPE_WB, PIPE_STEP, PIPE_CTL, PIPE_EMPTY. Commit after sampling E1.
        self.storage.update(updates)
        packet = {k: inputs[k] for k in ("rd_i", "vmov_i")} if pipe["iss"] else None
        self.pipe = [None, packet] + self.pipe[1:7]
