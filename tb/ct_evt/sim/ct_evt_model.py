"""Cycle-accurate pin model composed from the oxd_evt and oxd_perf models."""

import sys
from pathlib import Path

for module in ("oxd_evt", "oxd_perf"):
    sys.path.append(str(Path(__file__).resolve().parents[2] / module / "sim"))

from evt_model import EvtModel
from perf_model import PerfModel

from ct_evt_env import CFG_FIELDS

# ct_evt §2.3. The paths use packed field names, and the final bit is within
# the named field. Multiple sources of an event are ORed.
CORE_SOURCES = {
    23 + bit: (("cevt_i", field, 0),)
    for bit, field in enumerate(("stall_mem", "stall_strm", "stall_casc", "stall_lock"))
}
CORE_SOURCES.update({
    28: (("cevt_i", "active", 0),),
    29: (("cevt_i", "disabled", 0),),
    56: (("par_evt_i", 0),),
    57: (("err_evt_i", 0),),
    60: (("evt_oor_i", 0),),
    65: (("cevt_i", "pm_oor", 0),),
    66: (("evt_unavail_i", 0),),
    67: (("evt_lock_unavail_i", 0),),
})
CORE_SOURCES.update({
    event: (("cevt_i", "instr", bit),)
    for bit, event in enumerate((33, 34, 68, 69))
})
CORE_SOURCES.update({
    35 + bit: (("cevt_i", "iev", field, 0),)
    for bit, field in enumerate(("call", "ret", "vec", "load", "store", "sget",
                                 "sput", "cget", "cput", "acq", "rel"))
})
CORE_SOURCES.update({
    74 + 4 * port + bit: (("pevt_i", port, field, 0),)
    for port in range(8)
    for bit, field in enumerate(("idle", "running", "stalled", "tlast"))
})

MEMORY_SOURCES = {
    first + channel: (("dma_evt_i", channel, field, 0),)
    for first, field in ((19, "start_task"), (23, "bd_done"), (27, "task_done"),
                         (31, "lock_stall"), (35, "strm_stall"), (39, "mem_stall"),
                         (97, "error"))
    for channel in range(4)
}
MEMORY_SOURCES.update({77 + bank: (("conf_i", bank),) for bank in range(8)})
MEMORY_SOURCES[101] = (("lk_err_i", 0),)
MEMORY_SOURCES[102] = tuple(("dma_evt_i", channel, "tok_stall", 0) for channel in range(4))

XEVT = (33, 34, 68, 69, 23, 26, 24, 25, 28, 29, 40, 41, 42, 43, 44, 45)
IRQ_SOURCES = (
    *(("dma_err_i", channel) for channel in range(4)),
    ("lk_err_i", 0), ("cpkt_err_i", 0), ("core_done_i", 0), ("core_error_halt_i", 0),
)


def input_bit(inputs, path):
    *fields, bit = path
    value = inputs
    for field in fields:
        if not value:
            return 0
        value = value.get(field, 0) if isinstance(value, dict) else value[field]
    return (value >> bit) & 1


def source_events(inputs, sources):
    return sum(1 << event for event, paths in sources.items()
               if any(input_bit(inputs, path) for path in paths))


class Model:
    def __init__(self, ports):
        self.blocks = (EvtModel(), PerfModel(num_cnt=4), EvtModel(), PerfModel(num_cnt=2))
        self.defined = False

    def comb(self, inputs):
        # violations are masked by testflow until the next reset edge.
        if not self.defined:
            return {}
        blocks = [block.comb(None) for block in self.blocks]
        events = blocks[0]["evt_o"]
        return {
            "cfg_ack_o": sum(block["cfg_ack_o"] << lane for lane, block in enumerate(blocks)),
            "cfg_rdata_o": [block["cfg_rdata_o"] for block in blocks],
            "timer_o": blocks[0]["timer_o"],
            "evt_core_o": sum(((events >> event) & 1) << bit for bit, event in enumerate(XEVT)),
            "irq_o": int(any(input_bit(inputs, path) for path in IRQ_SOURCES)),
        }

    def step(self, inputs):
        if not self.defined and inputs["rst_n"]:
            return
        # Snapshot both registered sides of the feedback before advancing either.
        evt_c, perf_c, evt_m, perf_m = (block.comb(None) for block in self.blocks)
        event_io = (
            ("src_i", source_events(inputs, CORE_SOURCES) | ((perf_c["match_o"] or 0) << 5)),
            ("evt_i", evt_c["evt_o"] or 0),
            ("src_i", source_events(inputs, MEMORY_SOURCES) | ((perf_m["match_o"] or 0) << 5)),
            ("evt_i", evt_m["evt_o"] or 0),
        )
        shared = {field: inputs[field] for field in ("rst_n", *CFG_FIELDS)}
        for lane, (block, (name, value)) in enumerate(zip(self.blocks, event_io)):
            block.step(dict(shared, cfg_req_i=(inputs["cfg_req_i"] >> lane) & 1,
                            **{name: value}))
        self.defined = True
