"""Require a clean control, exact environment diagnostics and visible mutations."""
import gzip
import json
import os
from pathlib import Path
import re
import sys
from xml.etree import ElementTree

SIM = Path(__file__).resolve().parent
ROOT = SIM.parents[2]
sys.path.insert(0, str(ROOT / "tb/lib/sim"))

import faults
from cocotb_tools.check_results import get_results

MODULE = "ct_decode"
PARAMS = "TIER2=0"
# Each entry identifies a field required to differ within its defined mask.
# IDs select stand-in behavior only. Nothing is passed to the Python test.
CASES = {
    1: ("DEC_SLOT", "mov_o", 7 << 53),
    2: ("DEC_NO_TEMPLATE", "sys_o", 32),
    3: ("DEC_IDLE", "alu_o", 31 << 21),
    4: ("DEC_TIER1", "sys_o", 32),
    5: ("DEC_TIER2", "sys_o", 32),
    6: ("DEC_RESERVED", "sys_o", 32),
    7: ("DEC_ERR_ALL", "sys_o", 32),
    8: ("DEC_SREG", "rd_o", 15 << 39),
    9: ("DEC_RD", "rd_o", 7 << 22),
    10: ("DEC_AGU", "agu_o", 7 << 47),
    11: ("DEC_ALU", "alu_o", 15 << 7),
    12: ("DEC_MOV", "mov_o", 7 << 32),
    13: ("DEC_MOVA", "mova_o", 1 << 10),
    14: ("DEC_BR", "br_o", 1 << 22),
    15: ("DEC_LS", "ls_o", 1 << 19),
    16: ("DEC_VSEL", "ls_o", 15 << 24),
    17: ("DEC_VRD", "vrd_o", 1 << 77),
    18: ("DEC_VMOV", "vmov_o", 1 << 21),
    19: ("DEC_LOCK", "lk_o", 63),
    20: ("DEC_STREAM", "ms_o", 3 << 7),
    21: ("DEC_SCD", "scd_o", 1 << 10),
    22: ("DEC_SYS", "sys_o", 15),
    23: ("DEC_IEV", "iev_o", 1 << 4),
}
DIAG = re.compile(r"scoreboard (DEC_[A-Z0-9_]+) pkt_i=(0x[0-9a-f]+) port=(\w+_o) "
                  r"model=(0x[0-9a-f]+) actual=(0x[0-9a-f]+) mask=(0x[0-9a-f]+)")
ENV = re.compile(r"^SVA ERROR DEC_ENV_LEN width=(\d+) pkt_i=([0-9a-f]{32})$", re.MULTILINE)


def check_env(work):
    """The nonfatal assertion must fire once per measured excess and nowhere else."""
    if get_results(work / "results.xml") != (1, 0):
        raise AssertionError(f"unclean control {work}")
    record = json.loads((work / "ct_decode_env.json").read_text())
    log = (work / "run.log").read_text()
    found = [[int(width), pkt] for width, pkt in ENV.findall(log)]
    if found != record["violations"] or len(found) != log.count("SVA ERROR"):
        raise AssertionError(f"DEC_ENV_LEN diagnostics differ from sampled packets in {work}")
    clean = record["clean"]
    if set(map(int, clean)) != set(range(16, 129, 16)) or min(clean.values()) < 1:
        raise AssertionError(f"missing clean length in {work}")
    required = {(width, 1 << bit) for width in range(16, 128, 16) for bit in range(width, 128)}
    observed = {(width, int(pkt, 16) & -(1 << width)) for width, pkt in found}
    if observed != required or len(found) != len(required):
        raise AssertionError(f"DEC_ENV_LEN excess-bit coverage differs in {work}")
    return record


def controls(binary, out, seed):
    if not faults.run_baseline(binary, out, MODULE, seed=seed, params=PARAMS):
        raise AssertionError(f"clean baseline failed in {out / 'baseline'}")
    base = out / "baseline"
    measured = check_env(base)
    # This is an environment assertion. It reports without terminating the test.
    work = out / "monitor"
    faults.run_one(binary, work, MODULE, 0, "DEC_ENV_LEN", seed=seed,
                   scoreboard=False, params=PARAMS)
    if check_env(work) != measured or "Compared 0 output samples" not in (work / "run.log").read_text():
        raise AssertionError("DEC_ENV_LEN monitor-only control differs")
    clean = {}
    with gzip.open(base / "ct_decode_pins.jsonl.gz", "rt") as archive:
        for line in archive:
            index, pkt, pins = json.loads(line)
            if pins:
                clean.setdefault(pkt, (index, pins))
    report = json.loads((base / "ct_decode_coverage.json").read_text())
    rules = {key.split("/")[0] for key in report["coverage"]}
    if rules != {"DEC_ENV_LEN"} | {rule for rule, _, _ in CASES.values()}:
        raise AssertionError("negative controls and §8 inventory disagree")
    if report["stimulus"]["violation"]["compared_ports"]:
        raise AssertionError("out-of-domain outputs participated in the comparison")
    return clean, {"clean": measured["clean"], "above": measured["above"],
                   "diagnostics": len(measured["violations"]), "scoreboard_off": True}


def verify_case(binary, out, seed, clean, number):
    rule, port, field = CASES[number]
    work = out / f"fault{number}"
    detected, rules = faults.run_one(binary, work, MODULE, number, rule, seed=seed, params=PARAMS)
    result = work / "results.xml"
    if not detected or set(rules) != {rule} or get_results(result) != (1, 1):
        raise AssertionError(f"{work}: expected only {rule}, detected={detected}, rules={set(rules)}")
    failure = ElementTree.parse(result).find(".//failure")
    if failure is None or failure.get("error_type") != "AssertionError":
        raise AssertionError(f"unexpected failure for {rule} in {work}")
    message = failure.get("error_msg", "")
    match = DIAG.fullmatch(message)
    if not match or f"AssertionError: {message}" not in (work / "run.log").read_text():
        raise AssertionError(f"missing scoreboard evidence in {work}")
    name, pkt, observed_port, ref, got, bits = match.groups()
    if (name, observed_port) != (rule, port):
        raise AssertionError(f"wrong rule or port in {work}: {message}")
    model, actual, mask = (int(word, 16) for word in (ref, got, bits))
    index, pins = clean[pkt]
    delta = (model ^ actual) & mask
    if (pins[port] ^ model) & mask or not delta & field or mask & field != field:
        raise AssertionError(f"no clean-to-mutated defined field difference in {work}")
    print(f"{number:02} {rule} {port} packet={pkt} defined_delta={delta:#x}", flush=True)
    return {"number": number, "rule": rule, "sample": index, "pkt_i": pkt, "port": port,
            "clean": hex(pins[port] & mask), "model": ref, "actual": got, "mask": bits,
            "field": hex(field), "delta": hex(delta), "log": f"{work.name}/run.log"}


def main():
    seed = int(os.environ.get("SEED", "1234"), 0)
    if os.environ.get("PARAMS", "").strip() not in ("", PARAMS):
        raise ValueError("ct_decode supports only TIER2=0")
    out = (ROOT / os.environ.get("OUT", "build/ct_decode") / "negative").resolve()
    os.environ["SEEDS"] = "1"
    os.environ["SCOREBOARD"] = "1"
    os.environ.pop("FAULT", None)
    binary = faults.compile_bank(ROOT, str(SIM / "standin/ct_decode.sv"), out / "bank", MODULE, PARAMS)
    clean, env = controls(binary, out, seed)
    cases = [verify_case(binary, out, seed, clean, number) for number in CASES]
    report = {"seed": seed, "tier2": 0, "environment": env, "cases": cases}
    (out / "ct_decode_negative.json").write_text(json.dumps(report, indent=4) + "\n")
    print(f"ct_decode: {len(cases)}/{len(CASES)} visible faults detected, clean control passed, "
          f"DEC_ENV_LEN {env['diagnostics']} violations verified with scoreboard on and off")


if __name__ == "__main__":
    main()
