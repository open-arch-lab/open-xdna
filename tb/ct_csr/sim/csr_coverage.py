"""Named functional coverage for the directed CSR trace."""

from cover import Coverage

from csr_model import CR_WIDTHS, CR_NAMES, SR_WIDTHS, SR_NAMES, REGS, STICKY


def required_names():
    names = []
    for kind, widths, reg_names in (("cr", CR_WIDTHS, CR_NAMES),
                                    ("sr", SR_WIDTHS, SR_NAMES)):
        for index, width in enumerate(widths):
            ports = (0, 1) if kind == "cr" else (1,)
            for port in ports:
                names.extend(f"CSR_WR.{kind}_{reg_names[index]}_p{port}_{value}"
                             for value in ("zero", "ones"))
                if width > 1:
                    names.append(f"CSR_WR.{kind}_{reg_names[index]}_p{port}_other")
    names.extend("CSR_WR." + item for item in
                 ("other_class", "cr_index_12_15", "cr_index_16_up",
                  "sr_index_10_15", "sr_index_16_up"))
    names.extend(f"CSR_CONFLICT.same_stg_{stage}" for stage in range(2, 8))
    names.extend(("CSR_CONFLICT.two_registers", "CSR_CONFLICT.two_registers_stg_1",
                  "CSR_CONFLICT.undefined_then_written"))
    names.extend(f"CSR_UPD.{name}_{value}"
                 for name, count in (("carry", 2), ("ms0", 2), ("ss0", 4))
                 for value in range(count))
    names.append("CSR_UPD.together")
    names.extend(f"CSR_UPD_CONFLICT.{name}_stg_{stage}"
                 for name in ("carry", "ms0", "ss0") for stage in range(1, 8))
    names.extend(f"CSR_STICKY.bit_{bit}_src_{source}"
                 for bit in range(19) for source in range(3))
    names.extend(("CSR_STICKY.sources_together", "CSR_STICKY.no_flags"))
    names.extend(f"CSR_STICKY.set_{SR_NAMES[flagged]}_beside_write_of_{SR_NAMES[written]}"
                 for written in STICKY for flagged in STICKY if flagged != written)
    names.extend(f"CSR_STICKY.write_zero_{SR_NAMES[index]}" for index in STICKY)
    names.extend(f"CSR_STICKY.write_other_{SR_NAMES[index]}" for index in STICKY
                 if SR_WIDTHS[index] > 1)
    names.extend(f"CSR_STEP.{kind}_stall_{count}"
                 for kind in ("write", "update", "flag") for count in ("1", "many"))
    names.extend("CSR_STEP.dropped_" + name for name in ("write", "update", "flag"))
    names.extend(("CSR_RST.all_changed", "CSR_RST.write_in_reset", "PIPE_RST.stalled"))
    names.extend(f"CSR_ENV_STG.stg_{stage}" for stage in range(1, 8))
    return names


def build(records):
    """Evaluate each bin from the pin history and the register transition rules."""
    coverage = Coverage(required_names())
    width = {("cr", i): value for i, value in enumerate(CR_WIDTHS)}
    width.update({("sr", i): value for i, value in enumerate(SR_WIDTHS)})
    names = {("cr", i): "cr_" + CR_NAMES[i] for i in range(12)}
    names.update({("sr", i): "sr_" + SR_NAMES[i] for i in range(10)})
    reset = {r: int(names[r] in ("cr_mcd_en", "cr_scd_en"))
             for r in width}
    carry, ms0, ss0 = ("sr", 0), ("sr", 5), ("sr", 7)
    level = {carry: 1, ms0: 3, ss0: 8}

    def decode(value):
        value = int(value)
        return {"we": value >> 45 & 1, "cls": value >> 41 & 15,
                "idx": value >> 36 & 31, "data": value >> 4 & 0xffffffff,
                "stg": value & 15}

    def target(write):
        if not write["we"] or write["cls"] not in (8, 9):
            return None
        reg = ("cr" if write["cls"] == 8 else "sr", write["idx"])
        return reg if reg in width else None

    def field(value, index):
        return value >> STICKY[index] & ((1 << SR_WIDTHS[index]) - 1)

    def transition(state, x):
        value = dict(state)
        first, second = x["wr"]
        ta, tb = target(first), target(second)
        flags = x["flag"][0] | x["flag"][1] | x["flag"][2]
        for index in STICKY:
            reg = ("sr", index)
            if reg in (ta, tb):
                continue
            if value[reg] is not None:
                value[reg] |= field(flags, index)
        for reg, update in x["upd"].items():
            value[reg] = update
        if tb is not None:
            data = second["data"] & ((1 << width[tb]) - 1)
            if tb in x["upd"] and level[tb] == second["stg"]:
                value[tb] = None
            elif not (tb in x["upd"] and level[tb] < second["stg"]):
                value[tb] = data
        if ta is not None:
            data = first["data"] & ((1 << width[ta]) - 1)
            value[ta] = None if ta == tb and second["stg"] == 1 else data
        return value

    def parts(x):
        writes = []
        for write in x["wr"]:
            reg = target(write)
            if reg is not None:
                writes.append((reg, write["data"] & ((1 << width[reg]) - 1),
                               write["stg"]))
        return {"write": tuple(writes), "update": tuple(sorted(x["upd"].items())),
                "flag": tuple(x["flag"])}

    state = None
    bad = False
    sequence = 0
    held = None
    stall = 0
    offset = 0
    seen = set()
    undefined = set()
    previous = None
    traces = [record for record in records
              if record.get("label", "").startswith("directed")]
    for index, record in enumerate(traces):
        raw = record["inputs"]
        pipe = int(raw["pipe_i"])
        x = {"rst": int(raw["rst_n"]), "step": pipe >> 5 & 1,
             "iss": pipe >> 4 & 1, "seq": pipe & 15,
             "wr": [decode(int(raw["wr_i"]) & ((1 << 46) - 1)),
                    decode(int(raw["wr_i"]) >> 46)],
             "upd": {}, "flag": [int(raw["flag_i"]) >> (19 * k) & ((1 << 19) - 1)
                                  for k in range(3)]}
        carry_value = int(raw["carry_i"])
        ms0_value = int(raw["ms0_i"])
        ss0_value = int(raw["ss0_i"])
        if carry_value >> 1 & 1:
            x["upd"][carry] = carry_value & 1
        if ms0_value >> 1 & 1:
            x["upd"][ms0] = ms0_value & 1
        if ss0_value >> 2 & 1:
            x["upd"][ss0] = ss0_value & 3
        if not x["rst"]:
            if state is not None and not bad:
                if all(state[r] is not None and state[r] != reset[r] for r in width):
                    coverage.hit("CSR_RST.all_changed")
                if not x["step"] and stall and any(state[r] != reset[r] for r in width):
                    coverage.hit("PIPE_RST.stalled")
                after = transition(state, x)
                tb = target(x["wr"][1])
                if (x["step"] and len(x["upd"]) == 3 and any(x["flag"]) and
                        tb is not None and after[tb] not in (None, reset[tb])):
                    coverage.hit("CSR_RST.write_in_reset")
            state, bad, sequence = dict(reset), False, 0
            held, stall, offset, seen, undefined = None, 0, 0, set(), set()
            continue
        if state is None or bad:
            continue
        first, second = x["wr"]
        violations = ((x["iss"] and not x["step"]),
                      (x["iss"] and x["seq"] != sequence),
                      (first["we"] and first["stg"] != 1),
                      (first["we"] and first["cls"] == 9),
                      (second["we"] and not 1 <= second["stg"] <= 7))
        if any(violations):
            bad = True
            continue
        if second["we"]:
            coverage.hit(f"CSR_ENV_STG.stg_{second['stg']}")
        if x["iss"]:
            sequence = (sequence + 1) & 15
        after = transition(state, x)
        old = state
        ta, tb = target(first), target(second)
        old_change = lambda reg: old[reg] is not None and after[reg] is not None \
            and old[reg] != after[reg]
        current = parts(x)
        if not x["step"]:
            if held is None:
                held, stall = current, 1
            else:
                stall += 1
                held = {key: held[key] if held.get(key) == current[key] else None
                        for key in current}
            if index + 1 < len(traces) and traces[index + 1]["inputs"]["rst_n"]:
                nxt = traces[index + 1]["inputs"]
                next_wr = [decode(int(nxt["wr_i"]) & ((1 << 46) - 1)),
                           decode(int(nxt["wr_i"]) >> 46)]
                next_targets = [target(w) for w in next_wr]
                current_targets = [target(w) for w in x["wr"]]
                next_pipe = int(nxt["pipe_i"])
                next_updates = set()
                next_carry = int(nxt["carry_i"])
                next_ms0 = int(nxt["ms0_i"])
                next_ss0 = int(nxt["ss0_i"])
                if next_carry >> 1 & 1:
                    next_updates.add(carry)
                if next_ms0 >> 1 & 1:
                    next_updates.add(ms0)
                if next_ss0 >> 2 & 1:
                    next_updates.add(ss0)
                next_flags = [int(nxt["flag_i"]) >> (19 * k) & ((1 << 19) - 1)
                              for k in range(3)]
                if any(old[reg] is not None and after[reg] != old[reg] and
                       reg not in next_targets for reg, _, _ in current["write"]):
                    coverage.hit("CSR_STEP.dropped_write")
                if any(old[reg] is not None and after[reg] != old[reg] and
                       reg not in next_targets and reg not in current_targets and
                       reg not in next_updates
                       for reg, _ in current["update"]):
                    coverage.hit("CSR_STEP.dropped_update")
                if any(old[("sr", reg)] is not None and
                       field(x["flag"][k], reg) & ~old[("sr", reg)]
                       for k in range(3) for reg in STICKY
                       if ("sr", reg) not in next_targets and
                       ("sr", reg) not in current_targets and
                       ("sr", reg) not in [item for item in next_updates] and
                       not any(field(flag, reg) for flag in next_flags)):
                    coverage.hit("CSR_STEP.dropped_flag")
            continue
        if held is not None and (stall == 1 or stall >= 3):
            written_regs = {reg for reg in (ta, tb) if reg is not None}
            if held["write"] == current["write"] and current["write"] and \
                    any(old_change(reg) for reg, _, _ in current["write"]):
                coverage.hit(f"CSR_STEP.write_stall_{'1' if stall == 1 else 'many'}")
            if held["update"] == current["update"] and current["update"] and \
                    any(old_change(reg) for reg, _ in current["update"]
                        if reg not in written_regs):
                coverage.hit(f"CSR_STEP.update_stall_{'1' if stall == 1 else 'many'}")
            written_sticky = {reg for reg in (ta, tb)
                              if reg is not None and reg[0] == "sr" and reg[1] in STICKY}
            if held["flag"] == current["flag"] and any(
                    old_change(("sr", reg)) for reg in STICKY
                    if ("sr", reg) not in written_sticky):
                coverage.hit(f"CSR_STEP.flag_stall_{'1' if stall == 1 else 'many'}")
        held, stall = None, 0
        for port, (reg, write) in enumerate(((ta, first), (tb, second))):
            if reg is None or reg in x["upd"] or ta == tb:
                pass
            else:
                sticky_flag = reg[0] == "sr" and reg[1] in STICKY and any(
                    field(flag, reg[1]) for flag in x["flag"])
                value = write["data"] & ((1 << width[reg]) - 1)
                if not sticky_flag and write["data"] >> width[reg] and old_change(reg):
                    kind = ("zero" if value == 0 else
                            "ones" if value == (1 << width[reg]) - 1 else "other")
                    coverage.hit(f"CSR_WR.{names[reg]}_p{port}_{kind}")
            if write["we"] and write["cls"] not in (8, 9):
                for candidate in width:
                    if candidate[1] == write["idx"] and old[candidate] is not None and \
                            write["data"] & ((1 << width[candidate]) - 1) != old[candidate]:
                        coverage.hit("CSR_WR.other_class")
                        break
            if write["we"] and write["cls"] in (8, 9) and reg is None:
                kind = "cr" if write["cls"] == 8 else "sr"
                limit = 12 if kind == "cr" else 10
                alias = (kind, write["idx"] & 15)
                if write["idx"] < 16:
                    coverage.hit(f"CSR_WR.{kind}_index_{limit}_15")
                elif alias in width and old[alias] is not None and \
                        write["data"] & ((1 << width[alias]) - 1) != old[alias]:
                    coverage.hit(f"CSR_WR.{kind}_index_16_up")
        if ta is not None and tb is not None:
            va = first["data"] & ((1 << width[ta]) - 1)
            vb = second["data"] & ((1 << width[tb]) - 1)
            if ta == tb and va != vb and old[ta] not in (None, va) and second["stg"] > 1:
                coverage.hit(f"CSR_CONFLICT.same_stg_{second['stg']}")
            if ta != tb and old_change(ta) and old_change(tb):
                coverage.hit("CSR_CONFLICT.two_registers" +
                             ("_stg_1" if second["stg"] == 1 else ""))
        nm = {carry: "carry", ms0: "ms0", ss0: "ss0"}
        for reg, value in x["upd"].items():
            if tb == reg:
                vb = second["data"] & ((1 << width[reg]) - 1)
                if vb != value and (level[reg] == second["stg"] or
                                    old[reg] is not None and after[reg] != old[reg]):
                    coverage.hit(f"CSR_UPD_CONFLICT.{nm[reg]}_stg_{second['stg']}")
            elif old_change(reg):
                coverage.hit(f"CSR_UPD.{nm[reg]}_{value}")
        if len(x["upd"]) == 3 and all(old_change(reg) for reg in x["upd"]) and tb not in x["upd"]:
            coverage.hit("CSR_UPD.together")
        for reg in list(undefined):
            if after[reg] is not None and after[reg] != old[reg]:
                if reg[0] == "cr":
                    coverage.hit("CSR_CONFLICT.undefined_then_written")
                undefined.discard(reg)
        for reg in width:
            if after[reg] is None:
                undefined.add(reg)
        new = [0, 0, 0]
        for reg_index, low in STICKY.items():
            reg = ("sr", reg_index)
            if reg == tb:
                flag = field(x["flag"][0] | x["flag"][1] | x["flag"][2], reg_index)
                vb = second["data"] & ((1 << width[reg]) - 1)
                if vb == 0 and flag and old[reg] not in (None, 0):
                    coverage.hit(f"CSR_STICKY.write_zero_{SR_NAMES[reg_index]}")
                if width[reg] > 1 and vb and flag & ~vb and vb != old[reg]:
                    coverage.hit(f"CSR_STICKY.write_other_{SR_NAMES[reg_index]}")
                continue
            for bit in range(SR_WIDTHS[reg_index]):
                active = [source for source in range(3)
                          if x["flag"][source] >> (low + bit) & 1]
                if len(active) == 1 and old[reg] is not None and not (old[reg] >> bit & 1):
                    coverage.hit(f"CSR_STICKY.bit_{low + bit}_src_{active[0]}")
                    new[active[0]] = 1
                    if tb is not None and tb[0] == "sr" and tb[1] in STICKY:
                        coverage.hit(f"CSR_STICKY.set_{SR_NAMES[reg_index]}"
                                     f"_beside_write_of_{SR_NAMES[tb[1]]}")
        if all(new):
            coverage.hit("CSR_STICKY.sources_together")
        offset = 0 if any(x["flag"]) else offset + 1
        if any(x["flag"]):
            seen = set()
        elif tb is not None and tb[0] == "sr" and tb[1] in STICKY:
            seen.add((tb, bool(second["data"] & ((1 << width[tb]) - 1))))
        if offset >= 100 and len(seen) == 14:
            coverage.hit("CSR_STICKY.no_flags")
        state = after
        for reg in width:
            if after[reg] is None:
                state[reg] = None
    return coverage
