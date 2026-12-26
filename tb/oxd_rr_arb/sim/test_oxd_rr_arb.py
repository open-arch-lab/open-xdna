"""Cocotb pin scoreboard for oxd_rr_arb."""
import os

import cocotb

from bench import Bench
from params import parameter_value
from rr_arb_coverage import build, random_events
from rr_arb_model import RRArbModel
from rr_arb_stimulus import directed, illegal, random_trace


def drive(dut, values):
    dut.rst_n.value = values["rst_n"]
    dut.req_i.value = values["req_i"]
    dut.adv_i.value = values["adv_i"]


@cocotb.test()
async def test_oxd_rr_arb(dut):
    n = parameter_value("N", 4)
    model = RRArbModel(n)
    bench = Bench(dut, model, drive, {
        "any_o": "RR_ANY", "gnt_o": "RR_PICK RR_PTR RR_FAIR", "idx_o": "RR_PICK RR_PTR RR_FAIR"})
    seed = int(os.environ.get("SEED", "1234"), 0)
    env_fires = env_errors = 0

    async def monitor(values, record):
        nonlocal env_fires, env_errors
        if values["rst_n"] and values["adv_i"]:
            env_fires += 1
            if not values["req_i"]:
                env_errors += 1
        hits = int(dut.assertion_hits.value)
        if hits >> 64 != env_fires:
            raise AssertionError(f"RR_ENV_ADV trigger count expected {env_fires}, got {hits >> 64}")
        if int(dut.assertion_errors.value) != env_errors:
            raise AssertionError(f"RR_ENV_ADV error count expected {env_errors}, got {int(dut.assertion_errors.value)}")

    await bench.run(directed(n), "directed", monitor)
    directed_records = list(bench.records)
    random_stats = {}
    for value in (seed, seed ^ 0x67B9, seed ^ 0xDA35):
        before = len(bench.records)
        await bench.run(random_trace(value, n), f"random seed={value}", monitor)
        random_stats[value] = random_events(bench.records[before:], n)
    missing_random = [f"random {value} {name}" for value, events in random_stats.items()
                      for name, count in events.items() if not count]
    assert not missing_random, f"missing random coverage {missing_random}"
    illegal_before = len(bench.records)
    await bench.run(illegal(n), "planned violation", monitor)
    bench.assert_all_outputs_compared()
    cover = build(directed_records + bench.records[illegal_before:], n)
    raw_hits = int(dut.assertion_hits.value)
    assertions = {"RR_ANY": raw_hits & 0xFFFFFFFF,
                  "RR_FAIR": (raw_hits >> 32) & 0xFFFFFFFF,
                  "RR_ENV_ADV": raw_hits >> 64}
    report = cover.finish("functional.json", {
        "seed": seed, "directed": cover.counts, "required": list(cover.counts),
        "random": random_stats, "compared": bench.compared, "undefined": bench.skipped,
        "environment_errors": int(dut.assertion_errors.value),
    }, assertions=assertions)
    assert report["assertions"]["RR_ANY"] > 0
    assert report["assertions"]["RR_ENV_ADV"] > 0
    dut._log.info("PASS %d coverage bins, %d compared outputs, %d undefined",
                  sum(bool(v) for v in cover.counts.values()), bench.compared, bench.skipped)
