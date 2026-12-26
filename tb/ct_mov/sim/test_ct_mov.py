"""Pin-level scoreboard for ct_mov."""

import os

import cocotb
import json
from pathlib import Path

from bench import Bench
from mov_coverage import build
from mov_model import MovModel, pack_ctl, pack_cr, pack_mova, pack_pipe, pack_sr, pack_swr
from mov_stimulus import directed, illegal_trace, random_trace

ASSERTION_NAMES = ("MOV_CONFLICT.step", "MOV_CONFLICT.idle", "MOV_RST", "MOV_STAGE",
                   "MOV_CNTR", "MOV_MOVA", "MOV_ENV_VX", "MOV_PORT", "MOV_CONFLICT")


def drive(dut, values):
    dut.rst_n.value = values["rst_n"]
    dut.pipe_i.value = pack_pipe(values["pipe_i"])
    dut.ctl_i.value = pack_ctl(values["ctl_i"])
    dut.mova_i.value = pack_mova(values["mova_i"])
    dut.src_i.value = values["src_i"]
    dut.cr_i.value = pack_cr(values["cr_i"])
    dut.sr_i.value = pack_sr(values["sr_i"])
    zol = values["zol_i"]
    dut.zol_i.value = ((int(zol["ls"]) & 0xfffff) << 52) | \
                      ((int(zol["le"]) & 0xfffff) << 32) | int(zol["lc"])
    dut.core_id_i.value = values["core_id_i"]
    dut.cntr_i.value = values["cntr_i"]
    dut.vx_i.value = (pack_swr(values["vx_i"][0]) |
                     (pack_swr(values["vx_i"][1]) << 46))


@cocotb.test()
async def test_ct_mov(dut):
    model = MovModel()
    outputs = {
        "mova_o": "MOV_MOVA",
        "wr_o": "MOV_SRC MOV_VAL MOV_STAGE MOV_PORT MOV_PAIR MOV_CNTR MOV_RST",
        "wrh_o": "MOV_PAIR MOV_CNTR MOV_PORT MOV_RST",
        "conflict_o": "MOV_CONFLICT",
    }
    bench = Bench(dut, model, drive, outputs)
    seed = int(os.environ.get("SEED", "1234"), 0)
    trace = directed()
    trace.extend(random_trace(seed))
    index = 0
    while index < len(trace):
        label = trace[index]["label"]
        batch = []
        while index < len(trace) and trace[index]["label"] == label:
            item = dict(trace[index])
            item.pop("label")
            batch.append(item)
            index += 1
        await bench.run(batch, label=label)
    normal_records = list(bench.records)
    illegal = illegal_trace()
    index = 0
    while index < len(illegal):
        label = illegal[index]["label"]
        batch = []
        while index < len(illegal) and illegal[index]["label"] == label:
            item = dict(illegal[index])
            item.pop("label")
            batch.append(item)
            index += 1
        await bench.run(batch, label=label)
    if bench.scoreboard:
        bench.assert_all_outputs_compared()
    raw_hits = int(dut.assertion_hits.value)
    raw_errors = int(dut.assertion_errors.value)
    assertion_counts = {name: (raw_hits >> (32 * index)) & 0xFFFF_FFFF
                        for index, name in enumerate(ASSERTION_NAMES)}
    env_counts = {f"MOV_ENV_VX.{index}": (raw_errors >> (32 * index)) & 0xFFFF_FFFF
                  for index in range(5)}
    env_counts["PIPE_ENV_OPND"] = (raw_errors >> (32 * 5)) & 0xFFFF_FFFF
    if any(value == 0 for value in assertion_counts.values()):
        raise AssertionError(f"missing assertion activity: {assertion_counts}")
    if any(value == 0 for value in env_counts.values()):
        raise AssertionError(f"missing environment monitor activity: {env_counts}")
    cover = build(normal_records)
    cover.finish("functional.json", {
        "assertions": assertion_counts, "environment": env_counts,
        "compared": bench.compared, "undefined": bench.skipped,
        "directed_records": len(normal_records)})
    print(f"Compared {bench.compared} output samples")
