"""Cocotb cycle scoreboard for oxd_evt."""
import os

import cocotb

from bench import Bench
from evt_model import EvtModel
from evt_coverage import build as build_coverage
from evt_stimulus import directed, illegal, random_trace


def drive(dut, values):
    dut.rst_n.value = values["rst_n"]
    dut.src_i.value = values["src_i"]
    dut.cfg_req_i.value = values["cfg_req_i"]
    dut.cfg_we_i.value = values["cfg_we_i"]
    dut.cfg_addr_i.value = values["cfg_addr_i"]
    dut.cfg_wdata_i.value = values["cfg_wdata_i"]


@cocotb.test()
async def test_oxd_evt(dut):
    model = EvtModel()
    bench = Bench(dut, model, drive, {
        "evt_o": "EVT_OUT EVT_GEN",
        "timer_o": "EVT_TIMER EVT_TIMER_OUT",
        "cfg_ack_o": "CFG_ACK",
        "cfg_rdata_o": "CFG_RDATA EVT_REG EVT_STATUS_RD EVT_TIMER_RD",
    })

    async def after_edge(values, record):
        if values.get("timer_set") is not None:
            dut.dut.timer_q.value = values["timer_set"]

    seed = int(os.environ.get("SEED", "1234"), 0)
    await bench.run(directed(), "directed", after_edge=after_edge)
    directed_records = list(bench.records)
    for index, sequence in enumerate(illegal()):
        await bench.run(sequence, f"illegal {index}", after_edge=after_edge)
    await bench.run(random_trace(seed), f"random {seed}", after_edge=after_edge)
    bench.assert_all_outputs_compared()
    coverage = build_coverage(directed_records)
    coverage.finish("functional.json", {
        "compared": bench.compared,
        "undefined": bench.skipped,
        "seed": seed,
    })
    dut._log.info("PASS %d compared cycles, %d undefined cycles",
                  bench.compared, bench.skipped)
