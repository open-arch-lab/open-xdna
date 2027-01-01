"""Cycle model of the scalar register file. Register keys are (class, index)."""

from copy import deepcopy


# ct_rc_e and the three local members of CT_RC_SPC, RFS §2.1 and §4.1.
R, P, M, DN, DJ, DC, S, SPC, CR, SR = range(10)
DP, LR, SP = (SPC, 2), (SPC, 4), (SPC, 12)
COUNTS = (32, 8, 8, 8, 8, 8, 4)
LOCAL = [(cls, idx) for cls, count in enumerate(COUNTS) for idx in range(count)] + [DP, LR, SP]
MASK = {reg: (1 << {R: 32, S: 6}.get(reg[0], 20)) - 1 for reg in LOCAL}
GROUP = "XXXAAAAMMLD"
FIXED = {f"r{n}": (R, n) for n in (26, 27, 28, 29, 31)} | {"lr": LR, "dp": DP}


def register(address):
    return address["cls"], address["idx"]


def arbitrate(inputs):
    """Return the effective writes and the conflict bit for an advancing cycle."""
    # RFS_GROUP. Keep every write from the youngest packet of each group.
    # Non-R writes in X/A bypass this round. Even external M destinations compete.
    contenders = []
    youngest = {}
    for group, write in zip(GROUP, inputs["wr_i"]):
        if not write["we"]:
            continue
        dst = register(write["dst"])
        stage = write["stg"]
        if group in "XA" and dst[0] != R:
            group = None
        else:
            youngest[group] = min(stage, youngest.get(group, stage))
        contenders.append((group, stage, dst, write["data"]))

    conflict = False
    survivors = []
    for group, stage, dst, data in contenders:
        if group is not None and stage != youngest[group]:
            conflict = True
        elif dst in MASK:
            survivors.append((stage, dst, data))

    # RFS_AGU_WR. Each enabled part is a separate E1 write.
    for agu in inputs["agwr_i"]:
        if agu["p_we"]:
            survivors.append((1, (P, agu["p_idx"]), agu["ptr"]))
        if agu["sp_we"]:
            survivors.append((1, SP, agu["ptr"]))
        if agu["dc_we"]:
            survivors.append((1, (DC, agu["m_idx"]), agu["dc"]))
        if agu["dch_we"]:
            survivors.append((1, (DC, (agu["m_idx"] + 4) % 8), agu["dch"]))

    # RFS_CROSS, PIPE_YOUNGEST, RFS_WR. Stable order reproduces the reference
    # even in the same-stage tie of §7, which the stimulus avoids.
    updates = {}
    for _, dst, data in sorted(survivors, key=lambda item: item[0]):
        if dst in updates:
            conflict = True
        else:
            updates[dst] = data & MASK[dst]
    return updates, int(conflict)


class Model:
    def __init__(self, ports):
        self.defined = False
        self.values = dict.fromkeys(LOCAL, 0)
        self.reads = [None] * 7

    def read32(self, address):
        # RFS_RD_OTHER, RFS_EXT. All other narrow values are already zero extended.
        reg = register(address)
        value = self.values.get(reg, 0)
        if reg[0] in (M, DJ) and value & (1 << 19):
            value |= 0xfff00000
        return value

    def scalar_operands(self):
        # RFS_FIXED is independent of the presence of a packet.
        v = self.values
        op = {field: v[reg] for field, reg in FIXED.items()}
        # RFS_RD_E1, RFS_RD_PAIR. An odd vp selects the same word twice.
        if self.reads[0] is None:
            op.update(dict.fromkeys(("a", "b", "mv", "st", "bp", "cm", "vc", "vp", "s1", "s1s")))
        else:
            rd, _ = self.reads[0]
            vp = rd["vp"]
            op.update(a=v[R, rd["a"]], b=v[R, rd["b"]],
                      mv=self.read32(rd["mv"]), st=self.read32(rd["st"]),
                      bp=v[P, rd["bp"]], cm=v[M, rd["cm"]], vc=v[R, rd["vc"]],
                      vp=v[R, vp] | (v[R, vp | 1] << 32),
                      s1=v[S, rd["s1"]], s1s=v[S, rd["s1s"]])
        # RFS_RD_E7. Only addresses have travelled through the intervening stages.
        if self.reads[6] is None:
            op.update(sb=None, s7=None)
        else:
            rd, _ = self.reads[6]
            op.update(sb=v[R, rd["sb"]], s7=v[S, rd["s7"]])
        return op

    def agu_operands(self, index):
        # RFS_RD_E1, RFS_FIXED, RFS_RD_AGU
        v = self.values
        if self.reads[0] is None:
            return dict(sp=v[SP], p=None, m=None, dj=None, dn=None, dc=None,
                        djh=None, dnh=None, dch=None)
        addr = self.reads[0][1][index]
        k = addr["m"]
        high = (k + 4) % 8
        return dict(sp=v[SP], p=v[P, addr["p"]], m=v[M, k],
                    dj=v[DJ, k], dn=v[DN, k], dc=v[DC, k],
                    djh=v[DJ, high], dnh=v[DN, high], dch=v[DC, high])

    def comb(self, inputs):
        if not self.defined:
            return {}
        # RFS_COMB, RFS_CONFLICT, PIPE_RBW. Reset affects the upcoming edge only.
        return dict(op_o=self.scalar_operands(),
                    agop_o=[self.agu_operands(i) for i in range(3)],
                    wb_conflict_o=arbitrate(inputs)[1] if inputs["pipe_i"]["step"] else 0)

    def step(self, inputs):
        if not inputs["rst_n"]:
            # RFS_RST, PIPE_RST
            self.defined = True
            self.values = dict.fromkeys(LOCAL, 0)
            self.reads = [None] * 7
        elif inputs["pipe_i"]["step"]:
            # RFS_WR, PIPE_WB, PIPE_STEP, PIPE_CTL, PIPE_EMPTY, PIPE_OPND_HOLD
            self.values.update(arbitrate(inputs)[0])
            packet = None
            if inputs["pipe_i"]["iss"]:
                packet = deepcopy((inputs["rd_i"], inputs["agrd_i"]))
            self.reads = [packet] + self.reads[:-1]
