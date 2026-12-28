"""Pin-level scoreboard for ct_pm."""

import json
import os
from pathlib import Path

import cocotb

from bench import Bench
from pm_model import PmModel
from pm_stimulus import directed, invalid_env_trace, random_trace
from pm_coverage import build_report


def parameter_value(name, default):
    for item in os.environ.get("PARAMS", "").split():
        key, _, value = item.partition("=")
        if key == name and value:
            return int(value, 0)
    return default


def drive(dut, values):
    dut.rst_n.value = values["rst_n"]
    dut.pm_req_i.value = values["pm_req_i"]
    dut.pm_addr_i.value = values["pm_addr_i"]
    dut.cfg_req_i.value = values["cfg_req_i"]
    dut.cfg_we_i.value = values["cfg_we_i"]
    dut.cfg_addr_i.value = values["cfg_addr_i"]
    dut.cfg_wdata_i.value = values["cfg_wdata_i"]


def _jsonable(value):
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    return value


def write_cycle_report(records, path, failure=None):
    """Retain the complete cycle-by-cycle input, expected, and actual trace."""
    payload = {
        "failure": failure,
        "cycles": len(records),
        "records": _jsonable(records),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


@cocotb.test()
async def test_ct_pm(dut):
    model = PmModel(parameter_value("PM_DEPTH", 1024),
                    parameter_value("STARVE_LIMIT", 16))
    outputs = {
        "pm_rdy_o": "PM_RDY PM_STARVE",
        "pm_rvalid_o": "PM_FETCH",
        "pm_rdata_o": "PM_FETCH",
        "cfg_ack_o": "CFG_ACK PM_CFG_WR PM_CFG_RD PM_ZERO_REG",
        "cfg_rdata_o": "CFG_RDATA PM_CFG_RD PM_ZERO_REG",
        "sram_ce_o": "PM_GRANT PM_ZERO PM_FETCH PM_CFG_WR PM_CFG_RD",
        "sram_we_o": "PM_GRANT",
        "sram_addr_o": "PM_GRANT",
        "sram_wmask_o": "PM_CFG_WR PM_ZERO",
        "sram_wdata_o": "PM_CFG_WR PM_ZERO",
    }
    bench = Bench(dut, model, drive, outputs)
    seed = int(os.environ.get("SEED", "1234"), 0)
    directed_trace = directed()
    trace = list(directed_trace)
    if os.environ.get("DIRECTED_ONLY") != "1":
        trace.extend(random_trace(seed, allow_zero=(seed % 5 != 0)))
    if os.environ.get("ENV_VIOLATION") in ("addr", "hold"):
        trace = invalid_env_trace(os.environ["ENV_VIOLATION"])

    report_path = Path(os.environ.get("COVERAGE_JSON", "functional_coverage.json"))
    cycle_path = Path(os.environ.get("CYCLE_REPORT", report_path.parent /
                       "cycle_report.json"))
    try:
        for values in trace:
            item = dict(values)
            label = item.pop("label")
            await bench.run([item], label=label)
        if bench.scoreboard:
            bench.assert_all_outputs_compared()
        split = len(directed_trace)
        report = build_report(bench.records[:split], bench.records[split:], report_path)
    except (AssertionError, RuntimeError) as exc:
        write_cycle_report(bench.records, cycle_path, str(exc))
        raise

    write_cycle_report(bench.records, cycle_path)
    print(f"Functional coverage {len(report['points']) - len(report['missing'])}/"
          f"{len(report['points'])}, JSON={report_path}")
    print(f"Compared {bench.compared} output samples, cycle report={cycle_path}")
