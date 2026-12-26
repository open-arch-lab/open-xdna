"""Cocotb cycle scoreboard for oxd_evt."""
import os

import cocotb

from bench import Bench
from evt_model import EvtModel
from evt_coverage import build as build_coverage
from evt_stimulus import directed, illegal, random_trace


def drive(dut, values):
    dut.rst_n.value = values["rst_n"]
    dut.src_i.value = values["src_i"]
    dut.cfg_req_i.value = values["cfg_req_i"]
    dut.cfg_we_i.value = values["cfg_we_i"]
    dut.cfg_addr_i.value = values["cfg_addr_i"]
    dut.cfg_wdata_i.value = values["cfg_wdata_i"]


def read_cfg_counters(dut):
    return {
        "ack_expected": int(dut.cfg_hit_ack_expected.value),
        "ack_not_expected": int(dut.cfg_hit_ack_not_expected.value),
        "rdata_write": int(dut.cfg_hit_rdata_write.value),
        "rdata_no_ack": int(dut.cfg_hit_rdata_no_ack.value),
        "hold": int(dut.cfg_hit_hold.value),
        "addr": int(dut.cfg_hit_addr.value),
        "violation_hold": int(dut.cfg_violation_hold.value),
        "violation_addr": int(dut.cfg_violation_addr.value),
    }


@cocotb.test()
async def test_oxd_evt(dut):
    model = EvtModel()
    bench = Bench(dut, model, drive, {
        "evt_o": "EVT_OUT EVT_GEN",
        "timer_o": "EVT_TIMER EVT_TIMER_OUT",
        "cfg_ack_o": "CFG_ACK CFG_ONCE",
        "cfg_rdata_o": "CFG_RDATA EVT_REG EVT_STATUS EVT_STATUS_RD EVT_TIMER_RD CFG_RAZ_WI",
    })

    async def after_edge(values, record):
        if values.get("timer_set") is not None:
            dut.dut.timer_q.value = values["timer_set"]
        dut.dut.pin_checks.timer_set.value = int(values.get("timer_set") is not None)

    seed = int(os.environ.get("SEED", "1234"), 0)
    await bench.run(directed(), "directed", after_edge=after_edge)
    directed_records = list(bench.records)
    await bench.run(random_trace(seed), f"random {seed}", after_edge=after_edge)
    cfg_before_illegal = read_cfg_counters(dut)
    assert cfg_before_illegal["violation_hold"] == 0
    assert cfg_before_illegal["violation_addr"] == 0
    violation_expected = cfg_before_illegal.copy()
    for index, sequence in enumerate(illegal()):
        before = read_cfg_counters(dut)
        await bench.run(sequence, f"illegal {index}", after_edge=after_edge)
        after = read_cfg_counters(dut)
        expected_hold = before["violation_hold"] + (0 if index == 0 else 1)
        expected_addr = before["violation_addr"] + (1 if index == 0 else 0)
        assert after["violation_hold"] == expected_hold
        assert after["violation_addr"] == expected_addr
        violation_expected.update(violation_hold=after["violation_hold"],
                                  violation_addr=after["violation_addr"])
    scoreboard = os.environ.get("SCOREBOARD", "1") != "0"
    if scoreboard:
        bench.assert_all_outputs_compared()
    coverage = build_coverage(directed_records)
    coverage.finish("functional.json", {
        "compared": bench.compared,
        "undefined": bench.skipped,
        "seed": seed,
    })
    sva_hits = {
        "low": int(dut.sva_low_hits.value),
        "high": int(dut.sva_high_hits.value),
        "increment": int(dut.sva_increment_hits.value),
        "reset": int(dut.sva_reset_hits.value),
    }
    sva_errors = {
        "low": int(dut.sva_low_errors.value),
        "high": int(dut.sva_high_errors.value),
        "increment": int(dut.sva_increment_errors.value),
        "reset": int(dut.sva_reset_errors.value),
    }
    cfg_hits = read_cfg_counters(dut)
    selected = cocotb.plusargs.get("sva", "")
    dut._log.info("SVA hits=%s errors=%s CFG=%s", sva_hits, sva_errors, cfg_hits)
    if selected in ("", "EVT_TIMER_OUT"):
        assert all(sva_hits.values())
    if selected in ("", "CFG_ACK"):
        assert cfg_hits["ack_expected"] and cfg_hits["ack_not_expected"]
    if selected in ("", "CFG_RDATA"):
        assert cfg_hits["rdata_write"] and cfg_hits["rdata_no_ack"]
    if selected in ("", "CFG_ENV_HOLD"):
        assert cfg_hits["hold"]
    if selected in ("", "CFG_ENV_ADDR"):
        assert cfg_hits["addr"]
    if selected in ("", "EVT_TIMER_OUT") and scoreboard:
        assert not any(sva_errors.values())
    if selected in ("", "CFG_ACK", "CFG_RDATA", "CFG_ENV_HOLD", "CFG_ENV_ADDR"):
        assert cfg_hits["violation_hold"] == violation_expected["violation_hold"]
        assert cfg_hits["violation_addr"] == violation_expected["violation_addr"]
    dut._log.info("PASS %d compared cycles, %d undefined cycles",
                  bench.compared, bench.skipped)
