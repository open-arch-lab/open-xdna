"""Pin-level scoreboard for ct_pbus."""

import os

import cocotb

from bench import Bench
from pbus_coverage import build as build_coverage
from pbus_model import PbusModel, pack_ctl, pack_pipe
from pbus_stimulus import directed, random_trace


def drive(dut, values):
    dut.rst_n.value = values["rst_n"]
    dut.pipe_i.value = pack_pipe(values["pipe_i"])
    dut.ctl_i.value = pack_ctl(values["ctl_i"])
    dut.addr_a_i.value = values["addr_a_i"]
    dut.addr_s_i.value = values["addr_s_i"]
    dut.data_i.value = values["data_i"]
    dut.en_i.value = values["en_i"]
    dut.quiesce_i.value = values["quiesce_i"]
    dut.bus_ack_i.value = values["bus_ack_i"]
    dut.bus_rdata_i.value = values["bus_rdata_i"]


@cocotb.test()
async def test_ct_pbus(dut):
    model = PbusModel()
    outputs = {
        "bus_req_o": "PBUS_START PBUS_REQ PBUS_DONE",
        "bus_we_o": "PBUS_REQ",
        "bus_addr_o": "PBUS_REQ",
        "bus_wdata_o": "PBUS_REQ",
        "wr_o": "PBUS_WB",
        "stall_o": "PBUS_STALL",
        "idle_o": "PBUS_IDLE",
    }
    bench = Bench(dut, model, drive, outputs)
    seed = int(os.environ.get("SEED", "1234"), 0)
    trace = directed()
    if os.environ.get("DIRECTED_ONLY") != "1":
        trace.extend(random_trace(seed))
    for values in trace:
        item = dict(values)
        label = item.pop("label")
        await bench.run([item], label=label)
    if bench.scoreboard:
        bench.assert_all_outputs_compared()
    coverage = build_coverage(bench.records)
    coverage.finish("functional.json", {
        "compared": bench.compared,
        "undefined": bench.skipped,
    })
    print(f"Compared {bench.compared} output samples")
