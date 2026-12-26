"""Simulation test for ct_align."""

import os

import cocotb
from cocotb.triggers import Timer

from align_model import AlignModel
from align_coverage import build
from align_stimulus import directed, random_trace
from bench import Bench


def drive(dut, values):
    dut.win_i.value = values["win_i"]
    dut.vld_i.value = values["vld_i"]
    dut.ofs_i.value = values["ofs_i"]


@cocotb.test()
async def test_ct_align(dut):
    model = AlignModel()
    outputs = {
        "ok_o": "ALIGN_OK ALIGN_INVALID",
        "len_o": "ALIGN_LEN ALIGN_PKT ALIGN_INVALID",
        "pkt_o": "ALIGN_PKT ALIGN_INVALID",
    }
    bench = Bench(dut, model, drive, outputs)
    vectors = directed()
    seed = int(os.environ.get("SEED", "1234"), 0)
    if os.environ.get("DIRECTED_ONLY") != "1":
        vectors.extend(random_trace(seed))
    for values in vectors:
        values = dict(values)
        label = values.pop("label")
        await bench.run([values], label=label)
    bench.assert_all_outputs_compared()
    expected_hits = {
        "align_len_hits": sum(record["expected"].get("ok_o", 0)
                               for record in bench.records),
        "align_ok_hits": sum(not record["inputs"]["vld_i"] & 1
                              for record in bench.records),
        "align_pkt_hits": sum(record["expected"].get("ok_o", 0)
                               for record in bench.records),
    }
    for name, expected_count in expected_hits.items():
        actual_count = int(getattr(dut, name).value)
        if actual_count != expected_count or actual_count == 0:
            raise AssertionError(
                f"assertion trigger count mismatch for {name}: "
                f"{actual_count} != {expected_count}")
    build(bench.records).finish("coverage.json")
    await Timer(1, unit="ns")
