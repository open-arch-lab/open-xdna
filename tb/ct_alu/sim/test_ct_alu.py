"""Pin-level scoreboard for the scalar ALU."""

import json
import os
from pathlib import Path

import cocotb

from bench import Bench
from alu_coverage import build as build_coverage
from alu_model import AluModel
from alu_stimulus import directed, illegal, random_trace

ASSERTIONS = ("ALU_IDLE", "PIPE_ENV_STEP", "PIPE_ENV_CTL", "PIPE_ENV_OPND")


OUTPUT_RULES = {
    "wr_o": "ALU_RESULT ALU_DIVS ALU_DIVS31 ALU_CARRY ALU_IDLE ALU_RST "
            "PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST",
    "wr31_o": "ALU_DIVS ALU_DIVS31 ALU_RST PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST",
    "mul_o": "ALU_MUL ALU_RST PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST",
    "carry_o": "ALU_CARRY ALU_IDLE ALU_RST PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST",
}


def counters(signal, names):
    raw = int(signal.value)
    return {name: (raw >> (32 * index)) & 0xFFFFFFFF
            for index, name in enumerate(names)}


def drive(dut, values):
    dut.rst_n.value = values["rst_n"]
    dut.pipe_bits.value = values["pipe_i"]
    dut.ctl_bits.value = values["ctl_i"]
    dut.a_i.value = values["a_i"]
    dut.b_i.value = values["b_i"]
    dut.r27_i.value = values["r27_i"]
    dut.r31_i.value = values["r31_i"]
    dut.carry_i.value = values["carry_i"]


@cocotb.test()
async def test_ct_alu(dut):
    seed = int(os.environ.get("SEED", "1234"), 0)
    model = AluModel()
    bench = Bench(dut, model, drive, OUTPUT_RULES)

    trace = directed()
    directed_start = len(bench.records)
    await bench.run(trace, "directed")
    directed_records = bench.records[directed_start:]
    directed_hits = counters(dut.assertion_hits, ASSERTIONS)
    directed_errors = counters(dut.env_errors, ASSERTIONS[1:])
    assert directed_errors == {name: 0 for name in ASSERTIONS[1:]}
    for group_index, group in enumerate(illegal()):
        before_errors = counters(dut.env_errors, ASSERTIONS[1:])
        await bench.run(group, f"illegal group {group_index}")
        after_errors = counters(dut.env_errors, ASSERTIONS[1:])
        expected_name = ("PIPE_ENV_STEP" if group_index <= 1 else
                         "PIPE_ENV_OPND" if group_index <= 6 else "PIPE_ENV_CTL")
        expected = dict(before_errors)
        expected[expected_name] += 1
        assert after_errors == expected, (
            f"illegal group {group_index} monitor errors {before_errors} -> {after_errors}")
    illegal_errors = counters(dut.env_errors, ASSERTIONS[1:])
    for random_seed in (seed, seed ^ 0x67B9, seed ^ 0xDA35):
        await bench.run(random_trace(random_seed), f"random seed={random_seed}")
    assert counters(dut.env_errors, ASSERTIONS[1:]) == illegal_errors

    bench.assert_all_outputs_compared()
    coverage = build_coverage(directed_records)
    coverage.finish("functional.json", {"seed": seed, "compared": bench.compared,
                                        "undefined": bench.skipped,
                                        "assertion_hits": directed_hits,
                                        "environment_errors": illegal_errors})
    assert directed_hits["ALU_IDLE"] > 0
    assert directed_hits["PIPE_ENV_STEP"] > 0
    assert directed_hits["PIPE_ENV_CTL"] > 0
    assert bench.compared > 0
    dut._log.info("PASS %d directed beats, %d compared cycles, %d undefined",
                  len(trace), bench.compared, bench.skipped)
