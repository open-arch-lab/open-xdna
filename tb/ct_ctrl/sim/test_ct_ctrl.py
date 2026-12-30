"""Pin-level test of ct_ctrl. tb/lib/sim/testflow.py describes the run."""

import json
from copy import deepcopy
from itertools import chain
import os
import random

import cocotb

import testflow
from ct_ctrl_coverage import EXCLUDED, POINTS, sample
from ct_ctrl_activity import Activity
from ct_ctrl_env import Environment
from ct_ctrl_model import Model
from ct_ctrl_stimulus import directed, directed_extra, random_trace, violations

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "pipe_o": "CTRL_RUN CTRL_PAUSE CTRL_ISS CTRL_STEP CTRL_BUBBLE CTRL_SEQ CTRL_BR_COND CTRL_LINK_HOLD CTRL_ZOL_REFETCH CTRL_DONE CTRL_ERR CTRL_DRAIN CTRL_HALT CTRL_CORE_RST",
    "fcmd_o": "CTRL_START CTRL_BR_COND CTRL_BR_TARGET CTRL_JUMP CTRL_ZOL_REFETCH CTRL_CMD_IDLE CTRL_CORE_RST",
    "zol_o": "CTRL_ZOL_WR CTRL_ZOL_DEC CTRL_CFG_VAL CTRL_RST",
    "lr_wr_o": "CTRL_LINK CTRL_LINK_HOLD",
    "core_rst_n_o": "CTRL_RST_OUT CTRL_PHASE CTRL_RST CTRL_SOFT_RST",
    "quiesce_o": "CTRL_RST_OUT CTRL_PHASE CTRL_SOFT_RST",
    "long_wait_o": "CTRL_LONG_WAIT",
    "pbus_en_o": "CTRL_EN_OUT CTRL_CFG_VAL",
    "cevt_o": "CTRL_EVT_STALL CTRL_EVT_RUN CTRL_EVT_PKT CTRL_RST",
    "core_enable_o": "CTRL_EN_OUT CTRL_CFG_VAL",
    "core_done_o": "CTRL_DONE CTRL_DRAIN CTRL_HALT CTRL_CFG_VAL CTRL_CORE_RST",
    "core_error_halt_o": "CTRL_ERR CTRL_DRAIN CTRL_HALT CTRL_CFG_VAL CTRL_CORE_RST",
    "core_stall_o": "CTRL_STALL_OUT CTRL_CFG_VAL",
    "cfg_ack_o": "CTRL_CFG_LAT CFG_ACK CFG_ONCE",
    "cfg_rdata_o": "CTRL_CFG_VAL CFG_RDATA CFG_RAZ_WI",
}

async def run_driver(test, label, driver, count, activity=None, reset_at_end=False, violation=None):
    monitor = Environment()
    packed = test.bench.model
    old_comb = packed.comb
    first_record = len(test.bench.records)
    command_fields = test.ports.fields(test.ports.outputs["fcmd_o"])
    pc_mask = next(((1 << test.ports.width(field)) - 1) << low
                   for field, low in command_fields if field["name"] == "pc")
    comparing = test.bench.scoreboard
    detected = False
    poison_at = violation[1] if violation else -1

    def checked_comb(values):
        nonlocal detected
        if comparing and not test.model.env_poison:
            monitor.errors = set() if driver.cycle == poison_at else None
            monitor.before(driver.cycle, values, test.model.phase == "RESET",
                           driver.front.program, driver.front.pm_wait, driver.new_work, driver.wait_mask)
            if monitor.errors is not None:
                assert monitor.errors == {violation[0]}, (violation[0], monitor.errors)
                print(f"Environment violation {violation[0]} at t={driver.cycle}")
                detected = True
        if activity and driver.cycle < count:
            activity.observe(values, test.model, test.model.comb(values))
        expected = old_comb(values)
        if driver.cycle == poison_at and violation[0] in ("CTRL_ENV_FETCH", "CTRL_ENV_DEC", "CTRL_ENV_STALL"):
            bits, mask = expected["pipe_o"]
            expected["pipe_o"] = bits, mask & 0xf
            if violation[0] == "CTRL_ENV_FETCH":
                expected["lr_wr_o"] = None
        return expected

    async def after_edge(values, record):
        assert not int(test.sva.failed.value), f"an assertion failed at {label} t={record['index']}"
        if driver.cycle == poison_at:
            test.model.env_poison = True

    def stream():
        nonlocal monitor
        for index in range(count + (2 if reset_at_end else 0)):
            if reset_at_end and index == count:
                driver.reset_left = 2
            if violation and index == poison_at + 3:
                driver.reset_left = 2
                monitor = Environment()
                monitor.reset_age = 1
            values = driver.values()
            if index == poison_at:
                values = deepcopy(values)
                violation[2](values, test.dut)
            test.dut.stall_schedule_i.value = driver.stall_schedule
            yield values
            record = test.bench.records[-1]
            output = test.cycle(record)["out"] if record["compared_names"] else None
            if comparing and (not test.model.env_poison or not values["rst_n"]):
                monitor.after(values, output, driver.front.program)
            unknown_flush_pc = (output and output["fcmd_o"]["flush"]
                                and record["expected"]["fcmd_o"][1] & pc_mask != pc_mask)
            driver.advance(values, output, unknown_flush_pc)

    packed.comb = checked_comb
    try:
        await test.bench.run(stream(), label, after_edge)
        if violation:
            assert detected, f"did not detect {violation[0]}"
    except AssertionError as error:
        test.report(str(error))
        raise
    finally:
        packed.comb = old_comb
    return monitor.checked, test.bench.records[first_record:first_record + count]


def confirm_timing(test, label, records):
    """Check literal times from manually worked examples against the sampled pins."""
    samples = [test.cycle(row) for row in records]
    observed = [row["out"] for row in samples]
    assert observed[1]["zol_o"] == {"ls": 0, "le": 0, "lc": 1}, "CTRL_RST"
    assert not observed[1]["core_rst_n_o"] and observed[1]["quiesce_o"], "CTRL_RST_OUT"
    assert observed[1]["pipe_o"] == {"step": 0, "iss": 0, "seq": 0}, "CTRL_CORE_RST"
    if label in {"configuration response at reset", "configuration request held into reset"}:
        return
    assert not any(test.ports.pack(test.ports.outputs["cevt_o"], observed[t]["cevt_o"])[0]
                   for t in (1, 2)), "CTRL_RST"
    assert observed[3]["cevt_o"]["disabled"], "CTRL_EVT_RUN"
    if label.startswith("refetch at t+2"):
        assert observed[6]["core_rst_n_o"] and not observed[6]["quiesce_o"], "CTRL_PHASE"
        assert observed[7]["fcmd_o"]["flush"] and observed[7]["fcmd_o"]["pc"] == 0, "CTRL_START"
        assert not any(observed[t]["pipe_o"]["step"] for t in (8, 9)), "CTRL_BUBBLE"
        assert [observed[t]["pipe_o"]["iss"] for t in range(10, 16)] == [1, 1, 1, 0, 0, 0], "CTRL_ISS"
        assert [observed[t]["zol_o"]["ls"] for t in range(12, 16)] == [0, 0x45678, 0x45678, 0x45678], "CTRL_ZOL_WR"
        command = observed[14]["fcmd_o"]
        assert (command["flush"], command["jump"], command["pc"], command["lc"]) == (1, 0, 12, 1), "CTRL_ZOL_REFETCH"
        assert not observed[13]["fcmd_o"]["flush"] and not observed[15]["fcmd_o"]["flush"], "CTRL_CMD_IDLE"
    if label == "late RESET release":
        assert observed[10]["cfg_ack_o"] and not observed[10]["core_rst_n_o"], "CTRL_CFG_LAT"
        assert observed[11]["core_rst_n_o"] and not observed[11]["quiesce_o"], "CTRL_PHASE"

    if label == "conditional branches and PC read":
        assert not observed[13]["fcmd_o"]["jump"], "CTRL_BR_COND"
        command = observed[15]["fcmd_o"]
        assert (command["flush"], command["jump"], command["slots"],
                command["target"], command["lc"]) == (0, 1, 4, 0x40, 1), "CTRL_BR_COND CTRL_BR_TARGET CTRL_JUMP"
        assert [samples[t]["in"]["d_pkt_i"]["pc"] for t in range(14, 20)] == [20, 24, 28, 32, 36, 64], "CTRL_JUMP"
        assert observed[19]["pipe_o"]["iss"] and observed[20]["cfg_ack_o"], "CTRL_CFG_LAT"
        assert observed[20]["cfg_rdata_o"] == 36, "CTRL_CFG_VAL CFG_RDATA"

    if label == "call and delay-slot write":
        jump = observed[13]["fcmd_o"]
        assert (jump["jump"], jump["slots"], jump["target"], jump["lc"]) == (1, 4, 0x4040, 1), "CTRL_JUMP"
        command = observed[15]["fcmd_o"]
        assert (command["flush"], command["jump"], command["pc"], command["slots"],
                command["target"], command["lc"]) == (1, 1, 16, 3, 0x4040, 2), "CTRL_ZOL_REFETCH"
        link = observed[19]["lr_wr_o"]
        assert (link["we"], link["dst"], link["data"], link["stg"]) == (
            1, {"cls": 7, "idx": 4}, 28, 4), "CTRL_LINK"
        assert observed[23]["cevt_o"]["pm_oor"], "CTRL_EVT_PKT"
    if label == "refetch to loop start":
        assert [observed[i]["fcmd_o"]["flush"] for i in (14, 19, 24)] == [1] * 3, "CTRL_ZOL_REFETCH"
        command = observed[24]["fcmd_o"]
        assert (command["pc"], command["jump"], command["lc"]) == (20, 0, 1), "CTRL_ZOL_REFETCH"
        assert [observed[i]["zol_o"]["lc"] for i in (22, 23, 27, 28, 29)] == [1, 2, 2, 1, 1], "CTRL_ZOL_DEC"
    if label == "done while refetching":
        assert [observed[i]["pipe_o"]["iss"] for i in range(10, 16)] == [1] * 5 + [0], "CTRL_DONE"
        assert observed[16]["fcmd_o"]["flush"] and observed[16]["fcmd_o"]["pc"] == 20, "CTRL_ZOL_REFETCH"
        assert observed[17]["fcmd_o"]["flush"] and not observed[17]["fcmd_o"]["jump"], "CTRL_ZOL_REFETCH"
        assert [observed[i]["pipe_o"]["step"] for i in range(15, 27)] == [1] * 11 + [0], "CTRL_DRAIN"
        assert all(observed[i]["pipe_o"]["seq"] == 5 for i in range(15, 28)), "CTRL_SEQ"
        assert not observed[26]["core_done_o"] and observed[27]["core_done_o"], "CTRL_HALT"
        assert not observed[27]["core_error_halt_o"], "CTRL_ERR"
    if label == "error during stall":
        assert not observed[10]["pipe_o"]["step"] and observed[11]["pipe_o"]["step"], "CTRL_ERR"
        evt = observed[11]["cevt_o"]
        assert (evt["active"], evt["disabled"], evt["stall_mem"], evt["stall_strm"],
                evt["stall_lock"], evt["stall_casc"]) == (1, 0, 1, 1, 1, 0), "CTRL_EVT_STALL"
        assert observed[11]["long_wait_o"] and not observed[12]["long_wait_o"], "CTRL_LONG_WAIT"
        assert observed[11]["core_stall_o"] and not observed[12]["core_stall_o"], "CTRL_STALL_OUT"
        assert not observed[22]["core_error_halt_o"] and observed[23]["core_error_halt_o"], "CTRL_HALT"
        assert observed[23]["cevt_o"]["active"] and observed[24]["cevt_o"]["disabled"], "CTRL_EVT_RUN"
    if label == "pause and soft reset":
        assert [observed[i]["pipe_o"]["iss"] for i in (10, 11, 12, 13)] == [1, 0, 0, 1], "CTRL_PAUSE"
        assert [observed[i]["core_enable_o"] for i in (10, 11, 12, 13)] == [1, 0, 0, 1], "CTRL_EN_OUT"
        assert [(observed[i]["core_rst_n_o"], observed[i]["quiesce_o"])
                for i in range(16, 23)] == [(1, 0), (1, 1), (1, 1)] + [(0, 1)] * 4, "CTRL_PHASE"
        assert observed[23]["core_rst_n_o"] and not observed[23]["quiesce_o"], "CTRL_SOFT_RST"
        assert observed[24]["fcmd_o"]["flush"] and observed[24]["fcmd_o"]["pc"] == 0, "CTRL_START"
        assert observed[27]["pipe_o"]["iss"] and observed[27]["pipe_o"]["seq"] == 0, "CTRL_CORE_RST"
        assert observed[20]["pbus_en_o"] and observed[22]["cfg_rdata_o"] == 1, "CTRL_EN_OUT"


@cocotb.test()
async def test_ct_ctrl(dut):
    test = testflow.Test(dut, Model, RULES)
    seed = int(os.environ.get("SEED", "1234"), 0)
    coverage = testflow.Coverage(POINTS)
    for label, driver, count in chain(directed(test.ports), directed_extra(test.ports)):
        _, records = await run_driver(test, label, driver, count, reset_at_end=True)
        if test.bench.scoreboard:
            confirm_timing(test, label, records)
        sample([test.cycle(row) for row in records], coverage.hit)
    directed_missing = [name for name, count in coverage.counts.items() if count == 0]
    driver, count = random_trace(test.ports, random.Random(seed))
    activity = Activity()
    checks, records = await run_driver(test, f"random seed={seed}", driver, count, activity, reset_at_end=True)
    sample([test.cycle(row) for row in records], coverage.hit)
    with open("random_activity.json", "w", encoding="utf-8") as report:
        json.dump({"seed": seed, "cycles": count, "assumptions": checks,
                   "rules": activity.rules, "details": activity.details}, report, indent=4, sort_keys=True)
    print(f"Random seed {seed}: {count} cycles, {sum(checks.values())} environment checks")
    if test.bench.scoreboard:
        counts = test.counters("violations")
        assert not any(counts.values()), f"SVA environment violations in legal stimulus: {counts}"
        for rule, cycle, edit, driver in violations(test.ports):
            await run_driver(test, f"violation of {rule}", driver, cycle + 9,
                             reset_at_end=True, violation=(rule, cycle, edit))
            after = test.counters("violations")
            changes = {name: after[name] - counts[name] for name in counts if after[name] != counts[name]}
            assert changes == ({rule: 1} if rule in counts else {}), (rule, changes)
            counts = after
        test.bench.assert_all_outputs_compared()
        if os.environ.get("COVER", "1") != "0":
            problems = testflow.missing(testflow.testpoints(os.environ["MODULE"]), POINTS, EXCLUDED)
            coverage.finish("functional.json", {"test_points": problems, "directed_missing": directed_missing},
                            test.counters("hits"))
            assert not problems, problems
            assert not directed_missing, f"missing directed coverage: {directed_missing}"
            print(f"Coverage {len(POINTS)}/{len(POINTS)}, assertions {len(test.counters('hits'))}")
        print(f"Compared {test.bench.compared} outputs in {len(test.bench.records)} cycles")
