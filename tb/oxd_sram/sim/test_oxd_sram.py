import json
import os

import cocotb

from bench import Bench
from params import parameter_value
from sram_coverage import build
from sram_model import SramModel
from sram_stimulus import directed, random_trace


def drive(dut, values):
    for name, value in values.items():
        getattr(dut, name).value = value


@cocotb.test()
async def test_oxd_sram(dut):
    depth = parameter_value("DEPTH", 512)
    addr_w = parameter_value("ADDR_W", 9)
    width = parameter_value("WIDTH", 128)
    mask_w = parameter_value("MASK_W", 4)
    model = SramModel(depth, addr_w, width, mask_w)
    bench = Bench(dut, model, drive, {"rdata_o": "SRAM_WR SRAM_RD SRAM_IDLE"})
    seed = int(os.environ.get("SEED", "1234"), 0)
    await bench.run(directed(depth, addr_w, width, mask_w), "directed")
    directed_records = list(bench.records)
    for offset in range(3):
        await bench.run(random_trace(seed ^ (offset * 0x67B9), depth, addr_w,
                                     width, mask_w), f"random {offset}")
    bench.assert_all_outputs_compared()
    cover = build(directed_records, depth, addr_w, mask_w, width)
    report = cover.finish("functional.json", {
        "seed": seed,
        "params": {"DEPTH": depth, "ADDR_W": addr_w, "WIDTH": width, "MASK_W": mask_w},
        "compared": bench.compared,
        "undefined": bench.skipped,
    })
    assert all(report["coverage"].values())
    dut._log.info("PASS %d/%d coverage bins, %d compared, %d undefined",
                  sum(bool(v) for v in cover.counts.values()),
                  len(cover.counts), bench.compared, bench.skipped)
