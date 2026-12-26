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
    step_before = int(dut.pipe_env_step_errors.value)
    ctl_before = int(dut.pipe_env_ctl_errors.value)
    dut._log.info("DIRECTED PIPE_ENV_STEP hits=%d errors=%d, PIPE_ENV_CTL hits=%d errors=%d",
                  int(dut.pipe_env_step_hits.value), step_before,
                  int(dut.pipe_env_ctl_hits.value), ctl_before)
    if not selected:
        assert int(dut.pipe_env_step_hits.value) > 0
        assert int(dut.pipe_env_ctl_hits.value) > 0
        assert step_before == 0
        assert ctl_before == 0
    for index, sequence in enumerate(illegal()):
        old_step = int(dut.pipe_env_step_errors.value)
        old_ctl = int(dut.pipe_env_ctl_errors.value)
        await bench.run(sequence, f"illegal {index}")
        new_step = int(dut.pipe_env_step_errors.value)
        new_ctl = int(dut.pipe_env_ctl_errors.value)
        dut._log.info("ILLEGAL %d PIPE_ENV_STEP %d->%d PIPE_ENV_CTL %d->%d",
                      index, old_step, new_step, old_ctl, new_ctl)
        if not selected:
            if index in (0, 1, 4):
                assert new_step > old_step
                assert new_ctl == old_ctl
            else:
                assert new_ctl > old_ctl
                assert new_step == old_step
    random_step_before = int(dut.pipe_env_step_errors.value)
    random_ctl_before = int(dut.pipe_env_ctl_errors.value)
    await bench.run(random_trace(seed), f"random {seed}")
    if not selected:
        assert int(dut.pipe_env_step_errors.value) == random_step_before
        assert int(dut.pipe_env_ctl_errors.value) == random_ctl_before
    if selected == "PIPE_ENV_STEP":
        assert int(dut.pipe_env_step_hits.value) > 0
    if selected == "PIPE_ENV_CTL":
        assert int(dut.pipe_env_ctl_hits.value) > 0
    if bench.scoreboard:
        bench.assert_all_outputs_compared()
    coverage = build_coverage(directed_records)
    report = coverage.finish("functional.json", {
        "compared": bench.compared,
        "undefined": bench.skipped,
        "seed": seed,
    })
    dut._log.info(
        "PASS %d coverage points, %d compared cycles, %d undefined cycles, "
        "PIPE_ENV_STEP hits=%d errors=%d, PIPE_ENV_CTL hits=%d errors=%d",
        sum(bool(value) for value in report["coverage"].values()),
        bench.compared, bench.skipped, int(dut.pipe_env_step_hits.value),
        int(dut.pipe_env_step_errors.value), int(dut.pipe_env_ctl_hits.value),
        int(dut.pipe_env_ctl_errors.value))
