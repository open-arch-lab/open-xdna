"""Named functional coverage for the ct_agu directed trace."""

import collections

from cover import Coverage
from agu_model import MASK20, NONE, IDX_DJ, IDX_IMM, POST_M, POST_IMM, D2, D3, SP_OFF, SP_INC
from agu_model import unpack_ctl, unpack_op

KINDS = ("pos", "neg", "zero", "wrap_up", "wrap_down")
ROWS = ("2d_next", "2d_end", "3d_next", "3d_carry", "3d_end")
NAMES = {IDX_DJ: "idx_dj", IDX_IMM: "idx_imm", POST_M: "post_m",
         POST_IMM: "post_imm", SP_OFF: "sp_off", SP_INC: "sp_inc"}


def required_names():
    names = [f"AGU_MODE.{mode}_{kind}" for mode in NAMES.values() for kind in KINDS]
    names += ["AGU_MODE.none", "AGU_MODE.empty"]
    names += [f"AGU_STEP.{row}_{kind}" for row in ROWS for kind in KINDS]
    names += [f"AGU_STEP.{dim}_{kind}" for dim in ("2d", "3d")
              for kind in ("dn_zero", "dc_equal", "dc_above", "unsigned_less",
                           "unsigned_not_less")]
    names += [f"AGU_STEP.3d_{kind}" for kind in
              ("dnh_zero", "dch_equal", "dch_above", "dch_unsigned_less",
               "dch_unsigned_not_less")]
    names += ["AGU_STEP.2d_end_dch_less", "AGU_STEP.2d_end_dch_not_less",
              "AGU_STEP.block_2d", "AGU_STEP.block_3d"]
    names += [f"AGU_WR_IDX.p_{i}" for i in range(8)]
    names += [f"AGU_WR_IDX.m_2d_{i}" for i in range(8)]
    names += [f"AGU_WR_IDX.m_3d_{i}" for i in range(4)]
    names += ["AGU_WR_IDX.3d_next_no_dch", "AGU_RST.2d", "AGU_RST.3d",
              "AGU_RST.issue_in_reset"]
    names += ["PIPE_STEP.stall_1", "PIPE_STEP.stall_many", "PIPE_STEP.back_to_back",
              "PIPE_STEP.alternate", "PIPE_CTL.not_issued_step_1",
              "PIPE_CTL.not_issued_step_0", "PIPE_EMPTY.run_11", "PIPE_RST.running",
              "PIPE_RST.stalled"]
    return names


def _kind(base, step):
    if not step:
        return ("zero",)
    result = ["neg" if step & (1 << 19) else "pos"]
    if not step & (1 << 19) and base + step > MASK20:
        result.append("wrap_up")
    if step & (1 << 19) and base + step <= MASK20:
        result.append("wrap_down")
    return result


def build(records):
    cover = Coverage(required_names())
    e1 = None
    known = False
    bad = False
    sequence = 0
    stall = 0
    empty_run = 0
    before = None
    chain = None
    alternating = []
    previous_op = None
    for record in records:
        b = record["inputs"]
        ctl = unpack_ctl(b["ctl_i"])
        op = unpack_op(b["op_i"])
        step, issue, seq = b["pipe_i"] >> 5 & 1, b["pipe_i"] >> 4 & 1, b["pipe_i"] & 15
        ok = known and not bad
        if ok and e1:
            mode = e1["mode"]
            if stall and op != previous_op:
                pass
            if mode == NONE:
                cover.hit("AGU_MODE.none")
            if mode in NAMES:
                base = op["sp"] if mode in (SP_OFF, SP_INC) else op["p"]
                if mode == IDX_DJ:
                    amount = op["dj"]
                elif mode == POST_M:
                    amount = op["m"]
                else:
                    amount = e1["imm"]
                for kind in _kind(base, amount):
                    cover.hit(f"AGU_MODE.{NAMES[mode]}_{kind}")
            if mode in (D2, D3):
                dim = "2d" if mode == D2 else "3d"
                lower = op["dc"] < op["dn"]
                signed_lower = ((op["dc"] ^ (1 << 19)) <
                                (op["dn"] ^ (1 << 19)))
                higher = op["dch"] < op["dnh"]
                signed_higher = ((op["dch"] ^ (1 << 19)) <
                                 (op["dnh"] ^ (1 << 19)))
                if lower:
                    row = f"{dim}_next"
                elif mode == D2 or not higher:
                    row = f"{dim}_end"
                else:
                    row = "3d_carry"
                amount = op["dj"] if lower else op["djh"] if row == "3d_carry" else op["m"]
                for kind in _kind(op["p"], amount):
                    cover.hit(f"AGU_STEP.{row}_{kind}")
                cover.hit(f"AGU_STEP.{dim}_dn_zero", op["dn"] == 0)
                cover.hit(f"AGU_STEP.{dim}_dc_equal", op["dc"] == op["dn"])
                cover.hit(f"AGU_STEP.{dim}_dc_above", op["dc"] > op["dn"])
                cover.hit(f"AGU_STEP.{dim}_unsigned_less", lower and not signed_lower)
                cover.hit(f"AGU_STEP.{dim}_unsigned_not_less", signed_lower and not lower)
                if mode == D3 and not lower:
                    cover.hit("AGU_STEP.3d_dnh_zero", op["dnh"] == 0)
                    cover.hit("AGU_STEP.3d_dch_equal", op["dch"] == op["dnh"])
                    cover.hit("AGU_STEP.3d_dch_above", op["dch"] > op["dnh"])
                    cover.hit("AGU_STEP.3d_dch_unsigned_less", higher and not signed_higher)
                    cover.hit("AGU_STEP.3d_dch_unsigned_not_less", signed_higher and not higher)
                if row == "2d_end":
                    cover.hit("AGU_STEP.2d_end_dch_less" if higher
                              else "AGU_STEP.2d_end_dch_not_less")
                cover.hit(f"AGU_WR_IDX.m_{dim}_{e1['m']}")
                cover.hit("AGU_WR_IDX.3d_next_no_dch", row == "3d_next")
                if not stall:
                    amount = op["dj"] if lower else op["djh"] if row == "3d_carry" else op["m"]
                    new = {"p": (op["p"] + amount) & MASK20,
                           "dc": op["dc"] + 1 if lower else 0,
                           "dch": op["dch"] if lower or mode == D2 else
                                  op["dch"] + 1 if row == "3d_carry" else 0}
                    fixed = (mode, e1["p"], e1["m"], op["m"], op["dj"], op["dn"],
                             op["djh"], op["dnh"])
                    start = op["dc"] == 0 and (mode == D2 or op["dch"] == 0) and op["dn"] > 0
                    if (chain and chain["fixed"] == fixed and
                            chain["next"] == {k: op[k] for k in new}):
                        chain["n"] += 1
                        chain["next"] = new
                        chain["ends"] += row == "2d_end"
                    else:
                        chain = {"fixed": fixed, "next": new, "n": 1,
                                 "ends": int(row == "2d_end")} if start else None
                    if chain:
                        steps = {op["m"], op["dj"]}
                        if mode == D3:
                            steps.add(op["djh"])
                        if len(steps - {0}) == (2 if mode == D2 else 3):
                            if (mode == D2 and chain["ends"] >= 2 and
                                    chain["n"] >= 2 * (op["dn"] + 1)):
                                cover.hit("AGU_STEP.block_2d")
                            if (mode == D3 and
                                    chain["n"] >= (op["dn"] + 1) * (op["dnh"] + 1) and
                                    row == "3d_end"):
                                cover.hit("AGU_STEP.block_3d")
            elif not stall:
                chain = None
            if mode in (POST_M, POST_IMM, D2, D3):
                cover.hit(f"AGU_WR_IDX.p_{e1['p']}", e1["p"] != e1["m"])
        elif ok:
            cover.hit("AGU_MODE.empty")
        previous_op = op
        if not b["rst_n"]:
            if ok and e1 and e1["mode"] in (D2, D3):
                cover.hit(f"AGU_RST.{'2d' if e1['mode'] == D2 else '3d'}")
            if ok:
                cover.hit("AGU_RST.issue_in_reset",
                          step and issue and ctl["mode"] in
                          (POST_M, POST_IMM, D2, D3, SP_INC))
            if ok and e1 and e1["mode"] not in (NONE, IDX_DJ, IDX_IMM, SP_OFF):
                cover.hit("PIPE_RST.stalled" if stall else "PIPE_RST.running")
            known, bad, e1 = True, False, None
            sequence, stall, empty_run = 0, 0, 0
            before, alternating = None, []
            chain = None
            continue
        if not ok:
            continue
        if (issue and not step or issue and seq != sequence or
                issue and ctl["mode"] > SP_INC or
                issue and ctl["mode"] == D3 and ctl["m"] > 3):
            bad = True
            continue
        writes = ctl["mode"] in (POST_M, POST_IMM, D2, D3, SP_INC)
        if not step:
            stall += 1
            cover.hit("PIPE_CTL.not_issued_step_0", writes and e1 is None)
            continue
        if e1 and stall:
            cover.hit("PIPE_STEP.stall_1" if stall == 1 else "PIPE_STEP.stall_many")
        cover.hit("PIPE_CTL.not_issued_step_1", not issue and writes)
        if issue:
            sequence = (sequence + 1) & 15
            if (e1 and not stall and e1["mode"] != ctl["mode"] and
                    NONE not in (e1["mode"], ctl["mode"])):
                cover.hit("PIPE_STEP.back_to_back")
            if empty_run >= 11 and before == ctl["mode"] != NONE:
                cover.hit("PIPE_EMPTY.run_11")
            empty_run = 0
            before = ctl["mode"]
            alternating.append(1)
            e1 = ctl
        else:
            empty_run += 1
            alternating.append(0)
            e1 = None
        if alternating[-6:] in ([0, 1, 0, 1, 0, 1], [1, 0, 1, 0, 1, 0]):
            cover.hit("PIPE_STEP.alternate")
        stall = 0
    return cover
