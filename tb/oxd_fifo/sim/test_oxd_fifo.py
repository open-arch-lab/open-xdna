"""Cocotb scoreboard and coverage test for oxd_fifo."""
import json
import os
from pathlib import Path

import cocotb

from bench import Bench
from fifo_coverage import build, random_events
from fifo_model import FifoModel
from fifo_stimulus import directed, random_trace
from params import parameter_value

RULES = ("FIFO_READY", "FIFO_VALID", "FIFO_COUNT", "FIFO_HOLD",
         "FIFO_FULL", "FIFO_RATE")


def drive(dut, values):
    for name, value in values.items():
        getattr(dut, name).value = value


def counters(signal, depth):
    value = int(signal.value)
    result = {
        "FIFO_READY.zero": value & 0xFFFF,
        "FIFO_READY.one": (value >> 16) & 0xFFFF,
        "FIFO_VALID.zero_nonempty": (value >> 32) & 0xFFFF,
        "FIFO_VALID.one": (value >> 48) & 0xFFFF,
        "FIFO_HOLD.stall": (value >> 96) & 0xFFFF,
        "FIFO_HOLD.clear": (value >> 112) & 0xFFFF,
        "FIFO_FULL.before_full": (value >> 128) & 0xFFFF,
        "FIFO_FULL.at_full": (value >> 144) & 0xFFFF,
        "FIFO_RATE.window": (value >> 160) & 0xFFFF_FFFF,
    }
    count_bits = (value >> 64) & 0xFFFF_FFFF
    for count in range(depth + 1):
        result[f"FIFO_COUNT.count_{count}"] = (count_bits >> count) & 1
    return result


@cocotb.test()
async def test_oxd_fifo(dut):
    width = parameter_value("WIDTH", 33)
    depth = parameter_value("DEPTH", 2)
    lat = parameter_value("LAT", 1)
    model = FifoModel(width, depth, lat)
    output_rules = {
        "in_ready_o": "FIFO_READY FIFO_UPDATE FIFO_FULL FIFO_RATE",
        "out_valid_o": "FIFO_VALID FIFO_HOLD FIFO_RATE",
        "out_data_o": "FIFO_DATA",
        "count_o": "FIFO_COUNT FIFO_UPDATE",
    }
    bench = Bench(dut, model, drive, output_rules)
    seed = int(os.environ.get("SEED", "1234"), 0)
    await bench.run(directed(width, depth, lat), "directed")
    directed_records = list(bench.records)
    random_stats = {}
    for value in (seed, seed ^ 0x67B9, seed ^ 0xDA35):
        before = len(bench.records)
        await bench.run(random_trace(value, width, depth, lat),
                        f"random seed={value}")
        random_stats[value] = random_events(bench.records[before:], depth)
    missing_random = [f"random {value} {name}"
                      for value, stats in random_stats.items()
                      for name in ("full", "full_request", "empty")
                      if not stats[name]]
    if missing_random:
        raise AssertionError(f"missing random events: {missing_random}")
    bench.assert_all_outputs_compared()
    cover = build(directed_records, depth, lat)
    assertion_counts = counters(dut.assertion_hits, depth)
    if lat == 1:
        assertion_counts.pop("FIFO_VALID.zero_nonempty", None)
    missing_assertions = [name for name, count in assertion_counts.items()
                          if count == 0 and not (lat == 1 and name == "FIFO_VALID.zero_nonempty")]
    if missing_assertions:
        raise AssertionError(f"missing assertion activity: {missing_assertions}")
    report = cover.finish("functional.json", {
        "seed": seed,
        "parameters": {"WIDTH": width, "DEPTH": depth, "LAT": lat},
        "random": random_stats,
        "compared": bench.compared,
        "undefined": bench.skipped,
    }, assertions=assertion_counts)
    Path("functional.json").write_text(json.dumps(report, indent=4, sort_keys=True) + "\n")
    dut._log.info("PASS %d directed bins, %d compared cycles, %d skipped",
                  sum(bool(value) for value in cover.counts.values()),
                  bench.compared, bench.skipped)
