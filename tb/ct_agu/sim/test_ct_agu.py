"""Cocotb scoreboard for ct_agu."""

import os

import cocotb

from agu_coverage import build as build_coverage
from agu_model import AguModel
from agu_stimulus import directed, illegal, random_trace
from bench import Bench


def drive(dut, values):
    dut.rst_n.value = values["rst_n"]
    dut.pipe_bits.value = values["pipe_i"]
    dut.ctl_bits.value = values["ctl_i"]
    dut.op_bits.value = values["op_i"]


ENV_RULES = ("PIPE_ENV_STEP", "PIPE_ENV_CTL", "PIPE_ENV_OPND")
# The rule that each trace of illegal() violates.
ILLEGAL_RULES = ("PIPE_ENV_STEP", "PIPE_ENV_STEP", "PIPE_ENV_CTL", "PIPE_ENV_CTL",
                 "PIPE_ENV_OPND")


def env_counts(dut):
    """Number of checks and of violations of each environment assumption."""
    return {rule: (int(getattr(dut, f"{rule.lower()}_hits").value),
                   int(getattr(dut, f"{rule.lower()}_errors").value))
            for rule in ENV_RULES}


def env_text(counts):
    return ", ".join(f"{rule} hits={hits} errors={errors}"
                     for rule, (hits, errors) in counts.items())


@cocotb.test()
async def test_ct_agu(dut):
    model = AguModel()
    bench = Bench(dut, model, drive, {
        "addr_o": "AGU_MODE AGU_COMB PIPE_STEP",
        "wr_o": "AGU_MODE AGU_STEP AGU_WR_IDX AGU_RST PIPE_STEP PIPE_CTL PIPE_EMPTY PIPE_RST",
    })
    seed = int(os.environ.get("SEED", "1234"), 0)
    selected = cocotb.plusargs.get("sva", "")
    await bench.run(directed(), "directed")
    directed_records = list(bench.records)
    before = env_counts(dut)
    dut._log.info("DIRECTED %s", env_text(before))
    if not selected:
        for rule, (hits, errors) in before.items():
            assert hits > 0, f"{rule} was never checked"
            assert errors == 0, f"directed stimulus violates {rule}"
    for index, sequence in enumerate(illegal()):
        old = env_counts(dut)
        await bench.run(sequence, f"illegal {index}")
        new = env_counts(dut)
        dut._log.info("ILLEGAL %d %s", index, env_text(new))
        if not selected:
            reported = [rule for rule in ENV_RULES if new[rule][1] > old[rule][1]]
            assert reported == [ILLEGAL_RULES[index]], f"illegal {index}: {reported}"
    before = env_counts(dut)
    await bench.run(random_trace(seed), f"random {seed}")
    final = env_counts(dut)
    if not selected:
        for rule in ENV_RULES:
            assert final[rule][1] == before[rule][1], f"random stimulus violates {rule}"
    if selected in ENV_RULES:
        assert final[selected][0] > 0
    if bench.scoreboard:
        bench.assert_all_outputs_compared()
    coverage = build_coverage(directed_records)
    report = coverage.finish("functional.json", {
        "compared": bench.compared,
        "undefined": bench.skipped,
        "seed": seed,
    })
    dut._log.info("PASS %d coverage points, %d compared cycles, %d undefined cycles, %s",
                  sum(bool(value) for value in report["coverage"].values()),
                  bench.compared, bench.skipped, env_text(final))
