"""Pin-level scoreboard for ct_csr."""

import json
import os
from pathlib import Path

import cocotb

from bench import Bench
from csr_coverage import build as build_coverage
from csr_model import CsrModel
from csr_stimulus import directed, illegal, random_trace


OUTPUT_RULES = {
    "cr_bits": "CSR_WR CSR_CONFLICT CSR_RST CSR_STEP CSR_OUT",
    "sr_bits": "CSR_WR CSR_CONFLICT CSR_UPD CSR_UPD_CONFLICT CSR_STICKY CSR_RST CSR_STEP CSR_OUT",
}

ASSERTION_NAMES = ("CSR_STEP", "CSR_STICKY", "PIPE_ENV_STEP", "CSR_ENV_STG")
ERROR_NAMES = ("PIPE_ENV_STEP", "CSR_ENV_STG")


def counters(signal, names):
    raw = int(signal.value)
    return {name: (raw >> (32 * index)) & 0xFFFFFFFF
            for index, name in enumerate(names)}


def drive(dut, values):
    dut.rst_n.value = values["rst_n"]
    dut.pipe_bits.value = values["pipe_i"]
    dut.wr_bits.value = values["wr_i"]
    dut.carry_bits.value = values["carry_i"]
    dut.ms0_bits.value = values["ms0_i"]
    dut.ss0_bits.value = values["ss0_i"]
    dut.flag_bits.value = values["flag_i"]


@cocotb.test()
async def test_ct_csr(dut):
    model = CsrModel()
    bench = Bench(dut, model, drive, OUTPUT_RULES)
    trace = directed()
    directed_start = len(bench.records)
    await bench.run(trace, "directed")
    directed_records = bench.records[directed_start:]
    directed_hits = counters(dut.assertion_hits, ASSERTION_NAMES)
    dut._log.info("ASSERTION_TRIGGERS %s", directed_hits)
    before_errors = counters(dut.env_errors, ERROR_NAMES)
    assert before_errors == {name: 0 for name in ERROR_NAMES}
    for index, group in enumerate(illegal()):
        previous = counters(dut.env_errors, ERROR_NAMES)
        await bench.run(group, f"illegal group {index}")
        current = counters(dut.env_errors, ERROR_NAMES)
        expected = dict(previous)
        expected[ERROR_NAMES[0 if index < 2 else 1]] += 1
        assert current == expected, f"illegal group {index}: {previous} -> {current}"
    seed = int(os.environ.get("SEED", "1234"), 0)
    for random_seed in (seed, seed ^ 0x67B9, seed ^ 0xDA35):
        await bench.run(random_trace(random_seed), f"random seed={random_seed}")
    final_hits = counters(dut.assertion_hits, ASSERTION_NAMES)
    final_errors = counters(dut.env_errors, ERROR_NAMES)
    dut._log.info("ASSERTION_TOTAL %s", final_hits)
    dut._log.info("ENV_ERRORS_TOTAL %s", final_errors)
    assert final_errors == current
    assert all(final_hits[name] > 0 for name in ASSERTION_NAMES)
    bench.assert_all_outputs_compared()
    coverage = build_coverage(directed_records)
    report = coverage.finish("functional.json", {"seed": seed,
        "compared": bench.compared, "undefined": bench.skipped})
    if report["missing"]:
        raise AssertionError(f"missing functional coverage: {report['missing']}")
    Path("functional.json").write_text(json.dumps(report, indent=4, sort_keys=True) + "\n")
    dut._log.info("PASS %d directed beats, %d compared cycles, %d undefined",
                  len(trace), bench.compared, bench.skipped)
