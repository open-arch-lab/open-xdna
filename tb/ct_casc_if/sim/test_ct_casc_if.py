"""Pin-level test of ct_casc_if. tb/lib/sim/testflow.py describes the run."""

import os
import random

import cocotb

import testflow
from ct_casc_if_coverage import EXCLUDED, POINTS, sample
from ct_casc_if_model import Model
from ct_casc_if_stimulus import directed, random_trace, startup_violation, violations

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {
    "casc_n_ready_o": (
        "CASC_RX_SEL CASC_RX_PUSH CASC_RD_EN CASC_RD_POP CASC_TILE_RST CASC_RATE CASC_CFG CASC_QUIESCE"
    ),
    "casc_w_ready_o": (
        "CASC_RX_SEL CASC_RX_PUSH CASC_RD_EN CASC_RD_POP CASC_TILE_RST CASC_RATE CASC_CFG CASC_QUIESCE"
    ),
    "casc_s_valid_o": (
        "CASC_WR CASC_TX_SEL CASC_WR_OFF CASC_CFG CASC_RST CASC_QUIESCE PIPE_STEP PIPE_CTL "
        "PIPE_EMPTY PIPE_ONCE PIPE_NO_SPEC PIPE_RST PIPE_QUIESCE HS_HOLD HS_NO_WAIT"
    ),
    "casc_s_data_o": "CASC_WR PIPE_OPND_HOLD HS_HOLD HS_ORDER",
    "casc_e_valid_o": (
        "CASC_WR CASC_TX_SEL CASC_WR_OFF CASC_CFG CASC_RST CASC_QUIESCE PIPE_STEP PIPE_CTL "
        "PIPE_EMPTY PIPE_ONCE PIPE_NO_SPEC PIPE_RST PIPE_QUIESCE HS_HOLD HS_NO_WAIT"
    ),
    "casc_e_data_o": "CASC_WR PIPE_OPND_HOLD HS_HOLD HS_ORDER",
    "vwr_o": (
        "CASC_RD_WB CASC_RD_EN CASC_RD_POP CASC_RX_PUSH CASC_RST CASC_QUIESCE PIPE_STEP PIPE_CTL "
        "PIPE_EMPTY PIPE_ONCE PIPE_RST HS_ORDER"
    ),
    "stall_scd_o": "CASC_RD_STALL CASC_RD_EN CASC_RD_POP CASC_RST CASC_QUIESCE PIPE_STALL PIPE_STEP PIPE_EMPTY",
    "stall_mcd_o": (
        "CASC_WR_STALL CASC_WR_OFF CASC_TX_SEL CASC_RST PIPE_STALL PIPE_STEP PIPE_EMPTY"
    ),
    "idle_o": (
        "CASC_IDLE CASC_RD_EN CASC_RD_POP CASC_WR CASC_WR_OFF CASC_QUIESCE CASC_RST PIPE_IDLE "
        "PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST PIPE_QUIESCE"
    ),
    "cfg_ack_o": "CASC_CFG CASC_TILE_RST CFG_ACK CFG_ONCE",
    "cfg_rdata_o": "CASC_CFG CASC_TILE_RST CFG_ONCE CFG_RDATA CFG_RAZ_WI",
}


def check_undefined_window(rule, records, power_up):
    """Require the offending beat, reset beat and first recovered beat to be sampled."""
    edge = next(index for index, rec in enumerate(records) if "violation" in rec["inputs"])
    recovery = next(index for index in range(edge + 1, len(records))
                    if not records[index]["inputs"]["tile_rst_n"])
    if not power_up:
        offending = records[edge]
        required = RULES.keys() - {"casc_s_data_o", "casc_e_data_o"} - set(
            offending["inputs"].get("undefined_now", ())
        )
        assert required <= set(offending["compared_names"]), rule
    expected = {"cfg_ack_o", "cfg_rdata_o"} if rule == "CASC_ENV_DIR" else set()
    for record in records[0 if power_up else edge + 1:recovery + 1]:
        assert set(record["compared_names"]) == expected, (rule, record["index"])
    assert {"cfg_ack_o", "cfg_rdata_o", "casc_n_ready_o", "idle_o"} <= set(
        records[recovery + 1]["compared_names"]
    )


async def check_violation(test, rule, trace, power_up=False):
    previous = test.counters("violations")
    await test.run(f"violation of {rule}", trace)
    check_undefined_window(rule, test.bench.records[-len(trace):], power_up)
    counts = test.counters("violations")
    changes = {name: count - previous[name] for name, count in counts.items() if count != previous[name]}
    assert changes == {rule: 1}, f"SVA {rule} violation reported as {changes}"
    return counts


@cocotb.test()
async def test_ct_casc_if(dut):
    test = testflow.Test(dut, Model, RULES)

    def drive(top, values):
        top.ready_tracks_valid.value = int(values.get("ready_tracks_valid", False))
        top.valid_tracks_ready.value = int(values.get("valid_tracks_ready", False))
        test.ports.drive(top, values)

    test.bench.drive = drive
    seed = int(os.environ.get("SEED", "1234"), 0)
    coverage = testflow.Coverage(POINTS)
    counts = await check_violation(test, "CASC_ENV_RST", startup_violation(test.ports), power_up=True)
    coverage.hit("CASC_ENV_RST_2_invalid_first_reset")
    for label, trace in directed(test.ports):
        sample(await test.run(label, trace), coverage.hit)
    await test.run(f"random seed={seed}", random_trace(test.ports, random.Random(seed)))

    actual = test.counters("violations")
    assert actual == counts, f"the stimulus violates environment rules: {counts} -> {actual}"
    broken = violations(test.ports)
    for rule, trace in broken:
        counts = await check_violation(test, rule, trace)
        inputs = next(beat for beat in trace if "violation" in beat)
        if not inputs["rst_n"] and inputs["tile_rst_n"]:
            if rule == "CASC_ENV_READY":
                coverage.hit("CASC_ENV_READY_1_violation_during_core_reset")
            if rule == "PIPE_ENV_QUIESCE":
                phase = "early_soft_reset" if inputs["quiesce_i"] else "released_during_reset"
                coverage.hit(f"PIPE_ENV_QUIESCE_1_{phase}")
    if os.environ.get("SCOREBOARD", "1") == "0":
        return

    test.bench.assert_all_outputs_compared()
    if os.environ.get("COVER", "1") == "0":
        return
    situations = testflow.testpoints(os.environ["MODULE"])
    problems = testflow.missing(situations, POINTS, EXCLUDED)
    problems += [f"no violation of {rule}" for rule, count in counts.items() if not count]
    coverage.finish("functional.json", {"compared": test.bench.compared, "undefined": test.bench.skipped,
                                        "test_points": problems}, test.counters("hits"))
    assert not problems, "\n".join(problems)
    print(f"Coverage {len(POINTS)}/{len(POINTS)}, assertions {len(test.counters('hits'))}, "
          f"compared {test.bench.compared} outputs in {len(test.bench.records)} cycles")
