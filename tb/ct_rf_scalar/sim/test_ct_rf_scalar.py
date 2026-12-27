"""Cocotb scoreboard for ct_rf_scalar."""

import os

import cocotb

from bench import Bench
from rfs_model import RfsModel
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
    await bench.run(directed(), "directed")
    for index, sequence in enumerate(illegal()):
        await bench.run(sequence, f"illegal {index}")
    seed = int(os.environ.get("SEED", "1234"), 0)
    await bench.run(random_trace(seed), f"random {seed}")
    bench.assert_all_outputs_compared()
    dut._log.info("PASS %d compared cycles, %d undefined cycles",
                  bench.compared, bench.skipped)
