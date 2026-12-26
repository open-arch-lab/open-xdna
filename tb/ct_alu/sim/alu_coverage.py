"""Functional coverage for the scalar ALU stimulus."""

from collections import defaultdict

from cover import Coverage
from alu_model import MASK, TOP, OPS, unpack_ctl, unsigned, div_step

TWO = "add sub adc sbc and or xor eq ne ge lt geu ltu mul".split()
ONE = "clb clz exts8 exts16 extu8 extu16 eqz nez abs jnzd mova".split()
KINDS = ("zero", "one", "minus1", "max", "min", "other")
VALUES = {0: "zero", 1: "one", MASK: "minus1", TOP - 1: "max", TOP: "min"}
SHIFTS = {0: "0", 1: "1", MASK: "m1", 31: "31", MASK - 30: "m31",
          32: "32", MASK - 31: "m32", 33: "33", MASK - 32: "m33",
          TOP - 1: "max", TOP: "min"}
IMMS = {-1024: "min", 1023: "max", 0: "zero", -1: "minus1"}


def required_names():
    names = [f"ALU_RESULT.{op}_{x}_{y}" for op in TWO
             for x in KINDS for y in KINDS]
    names += [f"ALU_RESULT.{op}_{x}" for op in ONE for x in KINDS]
    names += [f"ALU_RESULT.{op}_sign_{x}" for op in
              ("exts8", "exts16", "extu8", "extu16") for x in (0, 1)]
    names += [f"ALU_RESULT.{op}_by_{x}_sign_{s}" for op in ("lshl", "ashl")
              for x in SHIFTS.values() for s in (0, 1)]
    names += [f"ALU_RESULT.{op}_imm_{x}" for op in ("add", "movi")
              for x in IMMS.values()]
    names += [f"ALU_RESULT.dst_{x}" for x in ("r", "lc", "cr")]
    names += [f"ALU_RESULT.{op}_r27_{x}" for op in ("seleqz", "selnez")
              for x in ("zero", "one", "min", "even")]
    names += ["ALU_DIVS." + x for x in
              ("block_by_0", "block_by_1", "block_by_max", "block_by_other",
               "bit_dropped_ge", "bit_dropped_lt")]
    names += ["ALU_DIVS31.enough", "ALU_DIVS31.not_enough"]
    names += ["ALU_MUL." + x for x in
              ("pos_pos", "pos_neg", "neg_pos", "neg_neg", "back_to_back",
               "stall_e1", "stall_e2", "stall_both")]
    names += [f"ALU_CARRY.{op}_{x}" for op in
              ("add", "sub", "adc", "sbc", "abs", "jnzd") for x in (0, 1)]
    names += [f"ALU_CARRY.{op}_chain_{x}" for op in ("adc", "sbc")
              for x in (0, 1)]
    names += ["ALU_CARRY.adc_all_ones", "ALU_CARRY.sbc_all_ones"]
    names += ["ALU_IDLE.empty", "ALU_IDLE.nop", "ALU_RST.mul_e1",
              "ALU_RST.mul_e2", "ALU_RST.issue_in_reset"]
    names += ["PIPE_STEP." + x for x in
              ("stall_1", "stall_many", "back_to_back", "alternate")]
    names += ["PIPE_CTL.not_issued_step_1", "PIPE_CTL.not_issued_step_0",
              "PIPE_EMPTY.run_11", "PIPE_RST.running", "PIPE_RST.stalled"]
    return names


def _kind(value):
    return VALUES.get(value & MASK, "other")


def _carry(op, a, b, carry):
    if op == "add":
        return (a + b) >> 32
    if op == "adc":
        return (a + b + carry) >> 32
    if op == "sub":
        return int(a < b)
    if op == "sbc":
        return int(a < b + carry)
    if op == "abs":
        return a >> 31
    if op == "jnzd":
        return int(a != 0)
    return None


def build(records):
    coverage = Coverage(required_names())
    e1 = None
    e2 = False
    defined = False
    bad = False
    sequence = 0
    stall = 0
    run = 0
    before = None
    alternate = []
    previous = None
    last_operands = None
    div_chain = None

    def hit(name, count=True):
        if count:
            coverage.hit(name)

    for record in records:
        values = record["inputs"]
        pipe = values["pipe_i"]
        control = unpack_ctl(values["ctl_i"])
        step = bool(pipe >> 5 & 1)
        issue = bool(pipe >> 4 & 1)
        seq = pipe & 15
        operands = tuple(values[name] for name in
                         ("a_i", "b_i", "r27_i", "r31_i", "carry_i"))
        op = OPS[e1["op"]] if e1 is not None else None
        valid = defined and not bad
        changed = bool(valid and e1 is not None and stall and
                       operands != last_operands and values["rst_n"])
        last_operands = operands

        if not values["rst_n"]:
            if valid:
                hit("ALU_RST.mul_e1", op == "mul")
                hit("ALU_RST.mul_e2", e2)
                hit("ALU_RST.issue_in_reset", step and issue and control["op"] != 0)
                hit("PIPE_RST.stalled" if stall else "PIPE_RST.running",
                    op not in (None, "nop") and e2)
            e1 = None
            e2 = False
            defined = True
            bad = False
            sequence = 0
            stall = 0
            run = 0
            before = None
            alternate = []
            previous = None
            last_operands = None
            div_chain = None
            continue
        if not valid:
            continue

        violations = (issue and not step, issue and seq != sequence, changed,
                      issue and ((control["op"] == OPS.index("movi") and
                                  not control["use"]) or
                                 (control["op"] != OPS.index("movi") and
                                  control["op"] != OPS.index("add") and
                                  control["use"])),
                      issue and control["op"] == OPS.index("divs") and
                      control["cls"] != 0,
                      issue and control["cls"] > 9)
        if any(violations):
            bad = True
            continue

        if op and not stall:
            active = e1
            a, b, r27, r31, carry = operands
            rhs = unsigned(active["imm"]) if active["use"] else b
            if op in TWO and not active["use"]:
                hit(f"ALU_RESULT.{op}_{_kind(a)}_{_kind(b)}")
            if op in ONE:
                hit(f"ALU_RESULT.{op}_{_kind(a)}")
            if op.startswith("ext"):
                width = int(op[4:])
                sign = a >> (width - 1) & 1
                hit(f"ALU_RESULT.{op}_sign_{sign}", (a >> width & 1) != sign)
            if op in ("lshl", "ashl") and b in SHIFTS:
                hit(f"ALU_RESULT.{op}_by_{SHIFTS[b]}_sign_{a >> 31}",
                    (a & (TOP - 1)) != 0)
            if active["use"] and active["imm"] in IMMS:
                hit(f"ALU_RESULT.{op}_imm_{IMMS[active['imm']]}", b != rhs)
            if op not in ("nop", "mul"):
                hit("ALU_RESULT.dst_r", active["cls"] == 0)
                hit("ALU_RESULT.dst_lc", (active["cls"], active["idx"]) == (7, 10))
                hit("ALU_RESULT.dst_cr", active["cls"] == 8)
            if op in ("seleqz", "selnez") and a != b:
                category = {0: "zero", 1: "one", TOP: "min"}.get(
                    r27, None if r27 & 1 else "even")
                if category:
                    hit(f"ALU_RESULT.{op}_r27_{category}")
            if op == "divs":
                remainder, quotient, enough = div_step(a, r31, rhs)
                if a >> 31:
                    hit("ALU_DIVS.bit_dropped_ge" if enough else
                        "ALU_DIVS.bit_dropped_lt")
                if active["idx"] == 31:
                    useful = ((remainder & quotient) != 0 and
                              (remainder | quotient) not in (remainder, quotient))
                    hit("ALU_DIVS31.enough" if enough else
                        "ALU_DIVS31.not_enough", useful)
                if (div_chain and div_chain["divisor"] == rhs and
                        div_chain["next"] == (a, r31) and
                        div_chain["idx"] == active["idx"]):
                    div_chain["count"] += 1
                    div_chain["next"] = (remainder, quotient)
                else:
                    div_chain = ({"divisor": rhs, "next": (remainder, quotient),
                                  "count": 1, "idx": active["idx"],
                                  "quotient": r31}
                                 if a == 0 and active["idx"] != 31 else None)
                if div_chain and div_chain["count"] == 32:
                    if rhs:
                        assert quotient == div_chain["quotient"] // rhs
                        assert remainder == div_chain["quotient"] % rhs
                    label = {0: "0", 1: "1", MASK: "max"}.get(rhs, "other")
                    hit(f"ALU_DIVS.block_by_{label}")
                    div_chain = None
            else:
                div_chain = None
            if op == "mul":
                sign = ("neg" if a >> 31 else "pos") + "_" + ("neg" if b >> 31 else "pos")
                hit(f"ALU_MUL.{sign}", a not in (0, 1, MASK) and
                    b not in (0, 1, MASK))
                hit("ALU_MUL.back_to_back", previous == "mul")
            carry_value = _carry(op, a, rhs, carry)
            if carry_value is not None:
                hit(f"ALU_CARRY.{op}_{carry_value}")
            if op in ("adc", "sbc"):
                hit(f"ALU_CARRY.{op}_chain_{carry}",
                    previous is not None and previous[0] == op and
                    previous[1] == carry)
                hit(f"ALU_CARRY.{op}_all_ones", b == MASK and carry == 1)
            previous = "mul" if op == "mul" else (
                (op, carry_value) if carry_value is not None else previous)
            hit("ALU_IDLE.nop", op == "nop" and all(operands[:4]))
        elif op is None:
            hit("ALU_IDLE.empty", all(operands[:4]))
            if not stall:
                div_chain = None
                previous = None

        writes = control["op"] != 0
        if not step:
            stall += 1
            hit("PIPE_CTL.not_issued_step_0", writes and e1 is None)
            continue
        if stall:
            hit("ALU_MUL.stall_e1", op == "mul")
            hit("ALU_MUL.stall_e2", e2)
            hit("ALU_MUL.stall_both", e2 and op == "mul")
            if op not in (None, "nop") and e2:
                hit("PIPE_STEP.stall_1" if stall == 1 else "PIPE_STEP.stall_many")
        hit("PIPE_CTL.not_issued_step_1", not issue and writes)
        e2 = op == "mul"
        if issue:
            sequence = (sequence + 1) & 15
            if e1 is not None and not stall and e1["op"] != control["op"] \
                    and 0 not in (e1["op"], control["op"]):
                hit("PIPE_STEP.back_to_back")
            if run >= 11 and before == control["op"] != 0:
                hit("PIPE_EMPTY.run_11")
            run = 0
            before = control["op"]
            alternate.append(1)
            e1 = control
        else:
            run += 1
            alternate.append(0)
            e1 = None
        if alternate[-6:] in ([0, 1] * 3, [1, 0] * 3):
            hit("PIPE_STEP.alternate")
        stall = 0

    return coverage
