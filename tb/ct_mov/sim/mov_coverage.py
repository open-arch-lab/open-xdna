"""Functional coverage for the directed ct_mov trace."""
from cover import Coverage
from mov_model import (ADD, CNTR, CR, IMM, NOP, REG, R, SPC, SR, _candidate,
                       _src_value)


PAIR_STAGES = ((1, 2), (1, 3), (1, 4), (1, 5), (1, 6), (1, 7),
               (2, 3), (2, 4), (2, 5), (2, 6), (2, 7), (3, 4),
               (3, 5), (3, 6), (3, 7), (4, 5), (4, 6), (4, 7),
               (5, 6), (5, 7), (6, 7))
CLASS_NAMES = ("r", "p", "m", "dn", "dj", "dc", "s", "spc", "cr", "sr")
MOVA_CLASSES = (0, 1, 2, 3, 4, 5, 7)


def names():
    result = ["MOV_ENV_VX.one", "MOV_ENV_VX.pair", "MOV_ENV_VX.none",
              "PIPE_ENV_OPND.stall_one", "PIPE_ENV_OPND.stall_many",
              "PIPE_ENV_OPND.after_step"]
    result += [f"MOV_SRC.r{index}" for index in range(7)]
    result += [f"MOV_SRC.cr{index}" for index in range(12)]
    result += [f"MOV_SRC.sr{index}" for index in range(10)]
    result += ["MOV_SRC.ls", "MOV_SRC.le", "MOV_SRC.lc", "MOV_SRC.core_id",
               "MOV_SRC.changed"]
    for name in CLASS_NAMES:
        result.append(f"MOV_SRC.class_{name}")
        result.append(f"MOV_DST.e1_{name}")
        result.append(f"MOV_DST.late_{name}")
    for cls in MOVA_CLASSES:
        result.append(f"MOV_MOVA.class_{CLASS_NAMES[cls]}")
    result += ["MOV_VAL.reg", "MOV_VAL.imm", "MOV_VAL.add", "MOV_VAL.cntr",
               "MOV_VAL.add_carry_31", "MOV_VAL.imm_min", "MOV_VAL.imm_max"]
    result += ["MOV_CNTR.dly_nonzero", "MOV_CNTR.imm_nonzero",
               "MOV_VAL.imm_dly7", "MOV_VAL.add_dly7",
               "MOV_SRC.invalid", "MOV_MOVA.invalid_dst"]
    result += [f"MOV_STAGE.dly{index}" for index in range(7)]
    result += ["MOV_STAGE.source_changed"]
    result += ["MOV_PAIR.r16", "MOV_PAIR.r30", "MOV_CNTR.stall", "MOV_CNTR.carry"]
    result += [f"MOV_PORT.pair_{a}_{b}" for a, b in PAIR_STAGES]
    result += ["MOV_PORT.all7", "MOV_PORT.vx_win", "MOV_PORT.vx_lose"]
    result += ["MOV_CONFLICT.stall", "MOV_CONFLICT.none"]
    result += [f"MOV_MOVA.dst{index}" for index in MOVA_CLASSES]
    result += ["MOV_MOVA.with_mv"]
    result += [f"MOV_RST.dly{index}" for index in range(7)]
    result += ["MOV_RST.mova", "MOV_RST.stall"]
    result += ["PIPE_STEP.full_stall_mv_one", "PIPE_STEP.full_stall_mv_many",
               "PIPE_STEP.full_stall_empty_one", "PIPE_STEP.full_stall_empty_many",
               "PIPE_EMPTY.quiet_after_empty"]
    return result


def _writers(model, values):
    writers = []
    for stage in range(1, 8):
        item = model.stages[stage]
        if item is not None:
            candidate = _candidate(item, stage, values)
            if candidate is not None:
                writers.append((stage, candidate[0], candidate[1]))
    if values["vx_i"][0]["we"]:
        writers.append((2, values["vx_i"][0], values["vx_i"][1]))
    return sorted(writers, key=lambda item: item[0])


def _source_is_nonzero(item, values):
    return _src_value(item, values) != 0


def _valid_sreg(value):
    cls = int(value["cls"])
    idx = int(value["idx"])
    if cls == R:
        return 0 <= idx < 32
    if cls == CR:
        return 0 <= idx < 12
    if cls == SR:
        return 0 <= idx < 10
    if cls == SPC:
        return idx in (0, 2, 4, 6, 8, 10, 12)
    return 1 <= cls < 7 and 0 <= idx < 32


def _writeback_present(expected):
    value = expected.get("wr_o")
    if not isinstance(value, (tuple, list)):
        return False
    return bool((int(value[0]) >> 45) & 1)


def _writeback_present(expected):
    value = expected.get("wr_o")
    if not isinstance(value, (tuple, list)):
        return False
    return bool((int(value[0]) >> 45) & 1)


def _quiet_after_empty(records, index):
    after = records[index + 1:index + 8]
    if len(after) != 7:
        return False
    for record in after:
        values = record["inputs"]
        if (record["label"].startswith("random") or not values["rst_n"] or
                not values["pipe_i"]["step"] or values["pipe_i"]["iss"]):
            return False
        for name in ("mova_o", "wr_o", "wrh_o"):
            if (record["actual"][name] >> 45) & 1:
                return False
    return True


def _full_stall(model, pipe, stall_run):
    if (not pipe["step"] or stall_run < 1 or
            any(model.stages[stage] is None for stage in range(2, 8))):
        return None
    waiting = [stage for stage in range(2, 8)
               if model.stages[stage]["op"] == REG and
               model.stages[stage]["dly"] >= stage - 1]
    if len(waiting) != 6:
        return None
    first = model.stages[1]
    if first is not None and first["op"] in (REG, IMM, ADD, CNTR):
        return "mv"
    return "empty"


def build(records):
    cover = Coverage(names())
    from mov_model import MovModel
    model = MovModel()
    previous = None
    stall_run = 0
    pending = []
    for index, record in enumerate(records):
        if record["label"].startswith("random"):
            model.step(record["inputs"])
            previous = record["inputs"]
            stall_run = 0
            continue
        values = record["inputs"]
        rst = not values["rst_n"]
        if rst:
            pending = []
        if previous is not None and previous["rst_n"] and values["rst_n"]:
            operands_same = all(previous[name] == values[name]
                                for name in ("src_i", "cr_i", "sr_i", "zol_i"))
            if not previous["pipe_i"]["step"] and operands_same:
                if stall_run == 0:
                    cover.hit("PIPE_ENV_OPND.stall_one")
                else:
                    cover.hit("PIPE_ENV_OPND.stall_many")
                stall_run += 1
            else:
                stall_run = 0
            if previous["pipe_i"]["step"] and not operands_same:
                cover.hit("PIPE_ENV_OPND.after_step")
        else:
            stall_run = 0
        ctl = values["ctl_i"]
        pipe = values["pipe_i"]
        if not model.known:
            model.step(values)
            previous = values
            continue
        vx = values["vx_i"]
        if vx[0]["we"] and vx[1]["we"]:
            cover.hit("MOV_ENV_VX.pair")
        elif vx[0]["we"]:
            cover.hit("MOV_ENV_VX.one")
        elif not vx[1]["we"]:
            cover.hit("MOV_ENV_VX.none")
        writers = _writers(model, values) if not model._vx_bad(values) else []
        writer_stages = [item[0] for item in writers]
        if len(writers) > 1:
            pair = tuple(writer_stages[:2])
            if pair in PAIR_STAGES:
                cover.hit(f"MOV_PORT.pair_{pair[0]}_{pair[1]}")
            if len(writers) >= 7:
                cover.hit("MOV_PORT.all7")
            if not pipe["step"]:
                cover.hit("MOV_CONFLICT.stall")
        elif pipe["step"]:
            cover.hit("MOV_CONFLICT.none")
        if vx[0]["we"]:
            if writers and writers[0][0] == 2:
                cover.hit("MOV_PORT.vx_win")
            else:
                cover.hit("MOV_PORT.vx_lose")

        e1 = model.stages[1]
        if e1 is not None:
            op = e1["op"]
            source = e1["src"]
            cls = source["cls"]
            source_value = _src_value(e1, values)
            result_entry = e1.setdefault("_coverage_result", {})
            if op in (REG, IMM, ADD):
                dst_cls = int(e1["dst"]["cls"])
                if 0 <= dst_cls < len(CLASS_NAMES):
                    result_entry["dst"] = CLASS_NAMES[dst_cls]
                    result_entry["dst_e1"] = op != REG or e1["dly"] == 0
            if op in (REG, ADD) and 0 <= int(cls) < len(CLASS_NAMES):
                result_entry["src"] = CLASS_NAMES[int(cls)]
            if e1.get("mova") is not None:
                mova_cls = int(e1["mova"]["dst"]["cls"])
                if mova_cls in MOVA_CLASSES:
                    result_entry["mova"] = CLASS_NAMES[mova_cls]
            if op == CNTR and e1["dly"] != 0:
                pending.append(("MOV_CNTR.dly_nonzero", 0, False))
            if op == CNTR and e1["imm"] != 0:
                pending.append(("MOV_CNTR.imm_nonzero", 0, False))
            if op == IMM and e1["dly"] == 7:
                pending.append(("MOV_VAL.imm_dly7", 0, False))
            if op == ADD and e1["dly"] == 7:
                pending.append(("MOV_VAL.add_dly7", 0, False))
            if op in (NOP, IMM, CNTR) and not _valid_sreg(source):
                pending.append(("MOV_SRC.invalid", 0, op == NOP))
            if op == NOP and not _valid_sreg(e1["dst"]):
                pending.append(("MOV_MOVA.invalid_dst", 0, True))
            if op in (REG, ADD) and _source_is_nonzero(e1, values):
                if cls == R and source["idx"] < 7:
                    cover.hit(f"MOV_SRC.r{source['idx']}")
                elif cls == CR and source["idx"] < 12:
                    cover.hit(f"MOV_SRC.cr{source['idx']}")
                elif cls == SR and source["idx"] < 10:
                    cover.hit(f"MOV_SRC.sr{source['idx']}")
                elif cls == SPC and source["idx"] in (0, 6, 8, 10):
                    cover.hit({0: "MOV_SRC.ls", 6: "MOV_SRC.core_id",
                               8: "MOV_SRC.le", 10: "MOV_SRC.lc"}[source["idx"]])
                if (previous is not None and cls < 7 and
                        previous["src_i"] != values["src_i"]):
                    cover.hit("MOV_SRC.changed")
            if op in (REG, IMM, ADD, CNTR):
                cover.hit({REG: "MOV_VAL.reg", IMM: "MOV_VAL.imm",
                           ADD: "MOV_VAL.add", CNTR: "MOV_VAL.cntr"}[op])
            if op == ADD and ((source_value & 0xffffffff) + e1["imm"]) > 0xffffffff:
                cover.hit("MOV_VAL.add_carry_31")
            if op == IMM:
                imm = e1["imm"] & 0xffffffff
                if imm == 0x80000000:
                    cover.hit("MOV_VAL.imm_min")
                if imm == 0x7fffffff:
                    cover.hit("MOV_VAL.imm_max")
            if op == CNTR and e1["dst"]["idx"] in (16, 30):
                cover.hit(f"MOV_PAIR.r{e1['dst']['idx']}")
            if e1.get("mova") is not None:
                dst = e1["mova"]["dst"]
                if dst["cls"] in MOVA_CLASSES:
                    cover.hit(f"MOV_MOVA.dst{dst['cls']}")
                if op != 0:
                    cover.hit("MOV_MOVA.with_mv")
            if op == CNTR:
                if not pipe["step"] and stall_run >= 1:
                    cover.hit("MOV_CNTR.stall")
                if (stall_run >= 1 and previous is not None and
                        (values["cntr_i"] >> 32) !=
                        (previous["cntr_i"] >> 32)):
                    cover.hit("MOV_CNTR.carry")

        if writer_stages:
            winner_stage = writer_stages[0]
            winner = model.stages[winner_stage]
            winner_entry = winner.get("_coverage_result")
            if winner_entry is not None and writers[0][1]["we"]:
                if "dst" in winner_entry:
                    prefix = "e1" if winner_stage == 1 else "late"
                    cover.hit(f"MOV_DST.{prefix}_{winner_entry['dst']}")
                    winner_entry.pop("dst", None)
                if "src" in winner_entry:
                    cover.hit(f"MOV_SRC.class_{winner_entry['src']}")
                    winner_entry.pop("src", None)
                if not winner_entry:
                    winner.pop("_coverage_result", None)
            if winner["op"] == REG and winner["dly"] == winner_stage - 1:
                cover.hit(f"MOV_STAGE.dly{winner_stage - 1}")
                if (winner_stage > 1 and winner["src"]["cls"] < 7 and
                        winner["source"] != values["src_i"]):
                    cover.hit("MOV_STAGE.source_changed")

        if e1 is not None:
            result_entry = e1.get("_coverage_result")
            if result_entry is not None and "mova" in result_entry:
                if record["expected"].get("mova_o") is not None:
                    mova_value = record["expected"]["mova_o"]
                    if ((isinstance(mova_value, (tuple, list)) and
                         (int(mova_value[0]) >> 45) & 1) or
                            not isinstance(mova_value, (tuple, list))):
                        cover.hit(f"MOV_MOVA.class_{result_entry['mova']}")
                        result_entry.pop("mova", None)

        if rst:
            if not pipe["step"]:
                cover.hit("MOV_RST.stall")
            for stage in range(1, 8):
                item = model.stages[stage]
                if item is not None and item["op"] == REG and item["dly"] == 6:
                    cover.hit(f"MOV_RST.dly{stage - 1}")
            if model.stages[1] is not None and model.stages[1].get("mova"):
                cover.hit("MOV_RST.mova")

        full_kind = _full_stall(model, pipe, stall_run)
        if full_kind == "mv":
            cover.hit("PIPE_STEP.full_stall_mv_one" if stall_run == 1
                       else "PIPE_STEP.full_stall_mv_many")
        elif full_kind == "empty":
            cover.hit("PIPE_STEP.full_stall_empty_one" if stall_run == 1
                       else "PIPE_STEP.full_stall_empty_many")
        if (pipe["step"] and not pipe["iss"] and ctl["op"] == REG and
                values["mova_i"]["valid"] and _quiet_after_empty(records, index)):
            cover.hit("PIPE_EMPTY.quiet_after_empty")
        next_pending = []
        for name, age, no_writeback in pending:
            if _writeback_present(record["expected"]):
                cover.hit(name)
            elif no_writeback and age >= 7:
                cover.hit(name)
            else:
                next_pending.append((name, age + 1, no_writeback))
        pending = next_pending
        model.step(values)
        previous = values
    return cover
