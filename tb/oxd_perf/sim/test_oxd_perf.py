import os
import random
from pathlib import Path
import cocotb
from bench import Bench
from params import parameter_value
from perf_model import PerfModel
from perf_coverage import build
from perf_stimulus import directed, illegal, random_trace


def drive(dut, values):
    for name in ("rst_n", "evt_i", "cfg_req_i", "cfg_we_i", "cfg_addr_i", "cfg_wdata_i"):
        getattr(dut, name).value = values[name]


@cocotb.test()
async def test_oxd_perf(dut):
    num_cnt = parameter_value("NUM_CNT", 4)
    num_evt = parameter_value("NUM_EVT", 128)
    model = PerfModel(num_cnt, num_evt)
    bench = Bench(dut, model, drive, {
        "match_o": "PERF_RUN PERF_INC PERF_COUNT PERF_MATCH",
        "cfg_ack_o": "CFG_ACK CFG_ONCE",
        "cfg_rdata_o": ("CFG_RDATA CFG_ONCE PERF_RUN PERF_INC PERF_COUNT "
                        "PERF_REG CFG_RAZ_WI"),
    })
    seed = int(os.environ.get("SEED", "1234"), 0)
    await bench.run(directed(num_cnt), "directed")
    for offset in range(3):
        await bench.run(random_trace(seed ^ (offset * 0x67B9), num_cnt), f"random {offset}")
    assertions = {
        "CFG_ACK.expected": int(dut.assertion_cfg_ack_expected.value),
        "CFG_ACK.not_expected": int(dut.assertion_cfg_ack_not_expected.value),
        "CFG_RDATA.write_ack": int(dut.assertion_cfg_rdata_write.value),
        "CFG_RDATA.no_ack": int(dut.assertion_cfg_rdata_no_ack.value),
        "CFG_ENV_HOLD": int(dut.assertion_cfg_hold.value),
        "CFG_ENV_ADDR": int(dut.assertion_cfg_addr.value),
        "PERF_ENV_EVT0": int(dut.assertion_perf_evt0.value),
    }
    if bench.scoreboard and any(value == 0 for value in assertions.values()):
        raise AssertionError(f"missing assertion trigger: {assertions}")
    violation_signals = {
        "CFG_ENV_HOLD": "violation_cfg_hold",
        "CFG_ENV_ADDR": "violation_cfg_addr",
        "PERF_ENV_EVT0": "violation_perf_evt0",
    }
    violations = {}
    for rule in ("PERF_ENV_EVT0", "CFG_ENV_ADDR", "CFG_ENV_HOLD"):
        before = {name: int(getattr(dut, signal).value)
                  for name, signal in violation_signals.items()}
        await bench.run(illegal(rule, random.Random(seed ^ len(rule))),
                        f"planned violation {rule}")
        after = {name: int(getattr(dut, signal).value)
                 for name, signal in violation_signals.items()}
        violations[rule] = {name: after[name] - before[name]
                            for name in violation_signals}
        own = violations[rule][rule]
        others = [value for name, value in violations[rule].items() if name != rule]
        if own < 1 or any(value != 0 for value in others):
            raise AssertionError(f"environment monitor mismatch: {violations}")
    if bench.scoreboard:
        bench.assert_all_outputs_compared()
    directed_records = [record for record in bench.records
                        if record["label"] == "directed"]
    coverage = build(directed_records, num_cnt)
    report_path = Path("functional.json")
    coverage.finish(report_path, assertions=assertions, extra={"violations": violations})
    dut._log.info("PASS %d compared outputs, %d undefined samples", bench.compared, bench.skipped)
