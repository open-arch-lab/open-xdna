"""Cocotb scoreboard for ct_rf_scalar."""

import os

import cocotb

from bench import Bench
from rfs_model import RfsModel
from rfs_coverage import RfsCoverage
from rfs_stimulus import directed, illegal, random_trace


OUTPUT_RULES = {
    "op_bits": "RFS_RD_E1 RFS_RD_E7 RFS_FIXED RFS_EXT RFS_RD_OTHER RFS_RD_PAIR",
    "agop_bits": "RFS_RD_AGU RFS_FIXED RFS_EXT",
    "wb_conflict": "RFS_CONFLICT RFS_GROUP RFS_CROSS",
}


def drive(dut, values):
    dut.rst_n.value = values["rst_n"]
    dut.pipe_bits.value = values["pipe_i"]
    dut.rd_bits.value = values["rd_i"]
    dut.agrd_bits.value = values["agrd_i"]
    dut.wr_bits.value = values["wr_i"]
    dut.agwr_bits.value = values["agwr_i"]


@cocotb.test()
async def test_ct_rf_scalar(dut):
    model = RfsModel()
    bench = Bench(dut, model, drive, OUTPUT_RULES)
    coverage = RfsCoverage()
    start = len(bench.records)
    await bench.run(directed(), "directed")
    for record in bench.records[start:]:
        coverage.observe(record)
    for index, sequence in enumerate(illegal()):
        start = len(bench.records)
        await bench.run(sequence, f"illegal {index}")
        for record in bench.records[start:]:
            coverage.observe(record)
    seed = int(os.environ.get("SEED", "1234"), 0)
    await bench.run(random_trace(seed), f"random {seed}")
    bench.assert_all_outputs_compared()
    selected = cocotb.plusargs.get("sva", "")
    counters = {
        "RFS_CONFLICT": int(dut.sva_conflict_hits.value),
        "PIPE_OPND_HOLD": int(dut.sva_opnd_hold_hits.value),
        "PIPE_ENV_STEP": int(dut.sva_env_step_hits.value),
        "RFS_ENV_WR": int(dut.sva_env_wr_hits.value),
    }
    if not selected:
        if any(counters[name] == 0 for name in ("RFS_CONFLICT", "PIPE_OPND_HOLD")):
            raise AssertionError(f"missing SVA activity: {counters}")
    elif selected in counters and counters[selected] == 0:
        raise AssertionError(f"missing selected SVA activity: {counters}")
    dut._log.info("SVA counters %s errors PIPE_ENV_STEP=%d RFS_ENV_WR=%d", counters,
                  int(dut.sva_env_step_errors.value), int(dut.sva_env_wr_errors.value))
    scalar_write_hits = coverage.scalar_write_stats()
    missing_scalar_writes = [name for name, count in scalar_write_hits.items()
                             if count == 0]
    if missing_scalar_writes:
        raise AssertionError(f"missing scalar write hits: {missing_scalar_writes}")
    dut._log.info("scalar write hits %s", scalar_write_hits)
    output = os.path.join(os.environ.get("OUT", "build/ct_rf_scalar"),
                          "functional_coverage.json")
    os.makedirs(os.path.dirname(output), exist_ok=True)
    coverage.finish(output, extra={"random_excluded": True,
                                   "records": coverage.records,
                                   "scalar_write_hits": scalar_write_hits,
                                   "dedicated_write_hits": {
                                       name: scalar_write_hits[f"{name}0"]
                                       for name in ("dp", "lr", "sp")}})
    dut._log.info("PASS %d compared cycles, %d undefined cycles",
                  bench.compared, bench.skipped)
