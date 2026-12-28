"""Cycle scoreboard for ct_rf_vec using the frozen port-level rules."""

import os
import re
from pathlib import Path

import cocotb

from bench import Bench
from rfv_coverage import write_report
from rfv_model import (MASK256, READ_STAGE, READ_WIDTH, RfVecModel,
                       legal_move, read_selector, unpack_pipe, unpack_vmov)
from rfv_stimulus import VIOLATIONS, directed, random_trace, violation_trace


OUTPUT_RULES = {
    "op_rs_o": "RFV_RD",
    "op_ru_o": "RFV_RD",
    "op_rq_o": "RFV_RD",
    "op_mva_o": "RFV_RD",
    "op_mvb_o": "RFV_RD",
    "op_vca_o": "RFV_RD",
    "op_vcb_o": "RFV_RD",
    "op_vcq_o": "RFV_RD",
    "op_ac1_o": "RFV_RD",
    "op_ac2_o": "RFV_RD",
    "wb_conflict_o": "RFV_WB_CONFLICT",
    "rd_conflict_o": "RFV_RD_SHARE",
}


def drive(dut, values):
    dut.rst_n.value = values["rst_n"]
    dut.pipe_bits.value = values["pipe_i"]
    dut.rd_bits.value = values["rd_i"]
    dut.vmov_bits.value = values["vmov_i"]
    packed = 0
    for index, value in enumerate(values["wr_i"]):
        packed |= int(value) << (1040 * index)
    dut.wr_flat.value = packed


def read_rule(model, values, field, actual, records):
    """Refine a failing read diagnostic using only its physical data path."""
    package = model.stages[READ_STAGE[field] - 1]
    rd = package["rd"]
    if field == "ru" and model.stages[0]:
        rs = model.stages[0]["rd"]
        if rs["rs_en"] and rs["rs"] >> 8 == 0:
            return "RFV_RD_SHARE"
    selector = read_selector(rd, field)
    keys = {t[:3] for t in model._sel_slices(selector)}
    width = READ_WIDTH[field]
    ordinary, mask = model._read(selector, width)
    if rd.get(field + "_byp") and keys.intersection(model._bypass_map(values)):
        if (actual ^ ordinary) & mask == 0:
            return "RFV_BYP"
    for item in model._resolve(values)[0]:
        if item["wr"]["stg"] != READ_STAGE[field]:
            continue
        for target in item["items"]:
            if target[:3] in keys and actual == model._part(item, target)[0]:
                if not unpack_pipe(values["pipe_i"])["step"] or (
                        records and not unpack_pipe(records[-1]["inputs"]["pipe_i"])["step"]):
                    return "PIPE_WB"
                return "PIPE_RBW"
    # Reconstruct prior writes only on a mismatch. A move becomes visible
    # after E2, or after a spurious action on an unissued control word.
    history = RfVecModel()
    origin = {}
    lost_data = None
    old_data = None
    recent = None
    for record in records:
        v = record["inputs"]
        pipe = unpack_pipe(v["pipe_i"])
        if not v["rst_n"]:
            origin.clear()
            recent = "RFV_RST"
            old_data = None
            lost_data = None
        elif pipe["step"]:
            accepted, dropped, _, _ = history._resolve(v)
            candidates = history._candidates(v)
            written = {t[:3] for w in accepted for t in w["items"]}
            if keys & written:
                prior, known = history._read(selector, width)
                old_data = prior if known == (1 << width) - 1 else None
                recent = "RFV_CROSS" if dropped else "RFV_WR"
                lost_data = None
            if dropped:
                for w in candidates:
                    if (w["group"] and keys.isdisjoint(written) and
                            w["wr"]["sel"] == selector and
                            any(y["group"] == w["group"] and y["wr"]["stg"] < w["wr"]["stg"]
                                for y in candidates)):
                        lost_data = w["wr"]["data"] & ((1 << width) - 1)
            for item in accepted:
                for target in item["items"]:
                    origin[target[:3]] = "RFV_VMOV" if item["port"] == 9 else "RFV_WR"
            move = unpack_vmov(v["vmov_i"])
            if (not pipe["iss"] and move["valid"] and legal_move(move)
                    and move["dst"] == selector):
                source, known = history._read(move["src"], width)
                if source == actual and known == (1 << width) - 1:
                    for target in history._sel_slices(move["dst"]):
                        origin[target[:3]] = "PIPE_EMPTY"
        history.step(v)
    if lost_data == actual:
        return "RFV_GROUP"
    if recent == "RFV_RST" and actual == 0 and ordinary != 0:
        return recent
    if keys and all(origin.get(k) == "RFV_VMOV" for k in keys):
        return "RFV_VMOV"
    if keys and all(origin.get(k) == "PIPE_EMPTY" for k in keys):
        return "PIPE_EMPTY"
    used = 128 if selector >> 8 == 1 else len(keys) * 256
    if old_data is not None and old_data != ordinary and (
            actual == old_data or (recent == "RFV_CROSS" and used > 256 and
                                   actual >> 256 == old_data >> 256 and
                                   actual & MASK256 == ordinary & MASK256)):
        return recent
    if actual >> used and actual & ((1 << used) - 1) == ordinary:
        return "RFV_RD_PACK"
    if len(keys) > 1 and not actual >> used:
        def lanes(data):
            return sorted((data >> (256 * i)) & MASK256 for i in range(len(keys)))
        if lanes(actual) == lanes(ordinary):
            return "RFV_RD_PACK"
    return "RFV_RD"


async def checked_run(bench, inputs, label, monitor):
    first = len(bench.records)
    try:
        await bench.run(inputs, label, monitor)
    except AssertionError as failure:
        match = re.search(r"expected op_(\w+)_o=\d+, got (\d+)", str(failure))
        if not match:
            raise
        values = inputs[len(bench.records) - first]
        field, actual = match.groups()
        rule = read_rule(bench.model, values, field, int(actual), bench.records)
        raise AssertionError(str(failure).replace("scoreboard RFV_RD ", f"scoreboard {rule} ")) from None


@cocotb.test()
async def test_ct_rf_vec(dut):
    model = RfVecModel()
    bench = Bench(dut, model, drive, OUTPUT_RULES)
    seed = int(os.environ.get("SEED", "1234"), 0)
    violations = []

    async def monitor(values, record):
        if values["rst_n"] and model.defined and not model.poisoned:
            violations.extend(sorted(model.violations(values)))

    case = os.environ.get("RFV_VIOLATION")
    if case:
        await bench.run(violation_trace(case), "violation", monitor)
        if violations != [VIOLATIONS[case]] or model.poisoned:
            raise AssertionError(f"unexpected violations or no recovery: {violations}")
        dut._log.info("violation=%s compared=%d recovered=1", case, bench.compared)
        return
    await checked_run(bench, directed(), "directed", monitor)
    if violations:
        raise AssertionError(f"illegal directed inputs: {violations}")
    if not bench.scoreboard:
        return
    directed_records = list(bench.records)
    before = len(bench.records)
    await checked_run(bench, random_trace(seed), f"random {seed}", monitor)
    if violations:
        raise AssertionError(f"illegal random inputs: {violations}")
    random_records = list(bench.records[before:])
    if bench.scoreboard:
        bench.assert_all_outputs_compared()
    report = write_report(
        Path("functional.json"), directed_records,
        {"seed": seed, "compared": bench.compared, "undefined": bench.skipped,
         "undefined_causes": dict(model.undefined_counts),
         "undefined_by_output": dict(model.undefined_by_output)},
        random_records=random_records,
    )
    dut._log.info("directed=%d random=%d seed=%d compared=%d missing=%s",
                  len(directed_records), len(random_records), seed, bench.compared,
                  report["missing"])
    if report["missing"]:
        raise AssertionError(f"missing directed coverage {report['missing']}")
