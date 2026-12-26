"""Cocotb pin scoreboard for oxd_starve."""
import json
import os
from pathlib import Path

import cocotb

from bench import Bench
from starve_coverage import build, random_events
from starve_model import StarveModel
from starve_stimulus import directed, illegal, random_trace


def parameter_limit(default=16):
    for item in os.environ.get("PARAMS", "").split():
        name, _, value = item.partition("=")
        if name == "LIMIT" and value:
            return int(value, 0)
    return default


def drive(dut, values):
    dut.rst_n.value = values["rst_n"]
    dut.wait_i.value = values["wait_i"]
    dut.served_i.value = values["served_i"]


@cocotb.test()
async def test_oxd_starve(dut):
    limit = parameter_limit()
    model = StarveModel(limit)
    bench = Bench(dut, model, drive, {"force_o": "STARVE_COUNT STARVE_FORCE"})
    seed = int(os.environ.get("SEED", "1234"), 0)
    expected_env = 0
    expected_env_fires = 0

    async def monitor(values, record):
        nonlocal expected_env, expected_env_fires
        if values["rst_n"] and values["served_i"]:
            expected_env_fires += 1
            if not values["wait_i"]:
                expected_env += 1
        hits = int(dut.assertion_hits.value)
        if hits >> 32 != expected_env_fires:
            raise AssertionError(f"STARVE_ENV_SERVED trigger count expected "
                                 f"{expected_env_fires}, got {hits >> 32}")
        if int(dut.assertion_errors.value) != expected_env:
            raise AssertionError(f"STARVE_ENV_SERVED error count expected "
                                 f"{expected_env}, got {int(dut.assertion_errors.value)}")

    await bench.run(directed(limit), "directed", monitor)
    directed_records = list(bench.records)
    random_stats = {}
    for value in (seed, seed ^ 0x67B9, seed ^ 0xDA35):
        before = len(bench.records)
        await bench.run(random_trace(value, limit=limit), f"random seed={value}", monitor)
        random_stats[value] = random_events(bench.records[before:], limit)
    missing_random = [f"random {value} {name}" for value, events in random_stats.items()
                      for name, count in events.items() if not count]
    assert not missing_random, f"missing random coverage: {missing_random}"
    illegal_before = len(bench.records)
    await bench.run(illegal(limit), "planned violation", monitor)

    bench.assert_all_outputs_compared()
    cover = build(directed_records + bench.records[illegal_before:], limit)
    assertion_counts = {
        "STARVE_FORCE": int(dut.assertion_hits.value) & 0xFFFFFFFF,
        "STARVE_ENV_SERVED": int(dut.assertion_hits.value) >> 32,
    }
    report = cover.finish("functional.json", {
        "seed": seed,
        "directed": cover.counts,
        "required": list(cover.counts),
        "expected_env_failures": expected_env,
        "environment_errors": int(dut.assertion_errors.value),
        "random": random_stats,
        "compared": bench.compared,
        "undefined": bench.skipped,
    }, assertions=assertion_counts)
    assert report["environment_errors"] == report["expected_env_failures"]
    assert report["assertions"]["STARVE_FORCE"] == bench.compared
    assert report["assertions"]["STARVE_ENV_SERVED"] >= report["expected_env_failures"]
    dut._log.info("PASS %d directed bins, %d compared cycles, %d undefined",
                  sum(bool(v) for v in cover.counts.values()),
                  bench.compared, bench.skipped)
