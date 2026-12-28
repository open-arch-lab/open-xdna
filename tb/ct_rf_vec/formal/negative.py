"""Bounded port checks of the stand-in and its isolated mutations."""

import json
import os
from pathlib import Path
import re
import resource
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tb.lib.formal.faults import _run

FORMAL = Path("tb/ct_rf_vec/formal")
STANDIN = FORMAL / "standin/ct_rf_vec.sv"
SOURCES = ["rtl/common/oxd_pkg.sv", "rtl/ct/ct_pkg.sv", str(STANDIN)]
LIMIT = 1500

# Each data fault affects bit zero. Keep the original named assertion for
# this bit and the full address/slice domain. No substitute property is used.
DATA = ("RFV_RD_RS", "RFV_RD_RS_Q", "RFV_RD_RS_CM", "RFV_BYP")
CONTROL = ("RFV_RST", "RFV_RD_SHARE", "RFV_WB_CONFLICT")
CASES = {
    "WRITE_X": "RFV_RD_RS",
    "WRITE_Q": "RFV_RD_RS_Q",
    "WRITE_CM": "RFV_RD_RS_CM",
    "GROUP": "RFV_RD_RS",
    "CROSS": "RFV_RD_RS",
    "RBW": "RFV_RD_RS",
    "VMOV": "RFV_RD_RS_Q",
    "RD_SHARE": "RFV_RD_SHARE",
    "WB_CONFLICT": "RFV_WB_CONFLICT",
    "RST": "RFV_RST",
    "BYP_STALL": "RFV_BYP",
    "BYP_LOST": "RFV_BYP",
}


def bounded(rules, fault=None):
    clean_data = not fault and rules == DATA
    def pattern(rule):
        if rule in CONTROL:
            return "c:*" + rule
        field = "mask_bit" if rule == "RFV_RD_RS_Q" else "lane"
        return f"c:*{field}?0?.{rule}"

    target = " ".join(map(pattern, rules))
    depth = 10 if "RFV_RD_SHARE" in rules else (4 if "RFV_WB_CONFLICT" in rules else 6)
    engine = "abc bmc3 -g" if clean_data else "smtbmc --nomem bitwuzla"
    flags = "-DBUG_" + fault if fault else ""
    return f"""[options]
mode bmc
depth {depth}
timeout {LIMIT}
aigsmt bitwuzla

[engines]
{engine}

[script]
plugin -i slang
read_slang --top ct_rf_vec {flags} {' '.join(Path(f).name for f in SOURCES)} model.sv reset_history.sv checks.sv
select -set target {target}
select -assert-count {len(rules)} @target
chformal -assert -remove t:$check @target %d
delete -output w:op_o w:wb_conflict_o w:rd_conflict_o
prep -top ct_rf_vec
memory_share -nosat
opt -noff -keepdc
opt_clean -purge
select -set pre_map w:*
memory_map -formal
setattr -unset hdlname w:*] @pre_map %d
opt_expr
opt_clean

[files]
{os.linesep.join(SOURCES)}
{FORMAL}/model.sv
tb/lib/formal/reset_history.sv
{FORMAL}/checks.sv
"""


def check_run(root, name, rules, fault=None):
    path = root / name
    start = time.monotonic()
    proc, log, status = _run(bounded(rules, fault), path, timeout=LIMIT + 30)
    elapsed = time.monotonic() - start
    # Require the same selected properties on both the healthy and faulty
    # sides. An empty miter or a tool failure cannot count as detection.
    if not fault and rules == DATA:
        mapping = json.loads((path / "model/design_aiger.ywa").read_text())
        observed = [entry[0] for entry in mapping["asserts"]]
    else:
        model = path / "model/design_smt2_nomem.smt2"
        with model.open() as stream:
            observed = [line.split()[3] for line in stream if line.startswith("; yosys-smt2-assert ")]
    names = sorted(prop.split(".")[-1] for prop in observed)
    expected = "FAIL" if fault else "PASS"
    matched = re.findall(r"Assert failed in [^:]+: (\S+)", log)
    hits = {item.split(".")[-1] for item in matched}
    ok = (names == sorted(rules) and status == expected and
          proc.returncode == (2 if fault else 0) and
          f"DONE ({expected}, rc={proc.returncode})" in log and
          "ERROR" not in log and "TIMEOUT" not in log and elapsed * 3 <= LIMIT)
    if fault:
        witness = path / "engine_0/trace.yw"
        wave = path / "engine_0/trace.vcd"
        ok = (ok and hits == set(rules) and wave.is_file() and wave.stat().st_size and
              witness.is_file() and bool(json.loads(witness.read_text())["steps"]))
    else:
        ok = ok and not hits
    print("PASS" if ok else "FAIL", name, ",".join(rules), f"{elapsed:.2f}s",
          "SBY", status, "trace", ",".join(matched) or "-", flush=True)
    if not ok:
        raise RuntimeError(f"{name}: inspect {path}.log")


def invalid_inputs():
    # Drive an illegal control in the first active cycle after reset. Keep
    # unrelated fields symbolic. Packed offsets follow ct_vwr_t and ct_vrd_t.
    yield "issue_stall", "PIPE_ENV_STEP", ["(= [pipe_i] #b010000)"]
    issue = "(= [pipe_i] #b110000)"
    yield "bad_rs", "PIPE_ENV_CTL", [issue, "(= ((_ extract 87 77) [rd_i]) #b00110000011)"]
    yield "move_source", "RFV_ENV_VMOV", [
        issue, "(= ((_ extract 22 22) [vmov_i]) #b1)",
        "(= ((_ extract 19 10) [vmov_i]) #b1010010001)"]
    yield "move_destination", "RFV_ENV_VMOV", [
        issue, "(= ((_ extract 22 22) [vmov_i]) #b1)",
        "(= ((_ extract 9 0) [vmov_i]) #b0100000011)"]
    for name, port, stage, file_id, index, mask in [
            ("wrong_file", 3, 7, 2, 0, 1), ("wrong_stage", 2, 7, 0, 0, 1),
            ("odd_pair", 2, 2, 0, 1, 4), ("x_range", 3, 7, 0, 12, 1),
            ("q_range", 0, 7, 1, 4, 1), ("q_mask", 0, 7, 1, 0, 0),
            ("cm_range", 6, 5, 2, 9, 1)]:
        high = 1040 * port + 1039
        fields = f"10{stage:04b}{file_id:02b}{index:04b}{mask:04b}"
        yield name, "RFV_ENV_WR", [f"(= ((_ extract {high} {high - 15}) [wr_i]) #b{fields})"]


def check_environment(root):
    # Use the original assumptions in the healthy control model. PREUNSAT
    # alone is insufficient: the minimized core must name the expected rule.
    model = root / "clean_read_control/model/design_smt2_nomem.smt2"
    probes = list(invalid_inputs())
    for name, expected, fields in probes:
        stimulus = root / (name + ".smtc")
        log = root / (name + ".log")
        stimulus.write_text("state 0\nassume (not [rst_n])\nstate 1\nassume [rst_n]\n" +
                            "".join("assume " + f + "\n" for f in fields))
        result = subprocess.run([
            "yosys-smtbmc", "-s", "bitwuzla", "--track-assumes", "--minimize-assumes",
            "--presat", "-t", "2", "--noprogress", "--smtc", str(stimulus), str(model)
        ], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        log.write_text(result.stdout)
        core = set(re.findall(r"In ct_rf_vec: checks\.(\w+)", result.stdout))
        if (result.returncode != 1 or "Status: PREUNSAT" not in result.stdout or
                core != {expected} or "Checking assumptions in step 1" not in result.stdout):
            raise RuntimeError(f"{name}: expected {expected}, inspect {log}")
        print("PASS excluded", name, expected, flush=True)
    print(f"Excluded {len(probes)}/{len(probes)}", flush=True)


def main():
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    if soft == resource.RLIM_INFINITY or soft > 12582912 * 1024:
        resource.setrlimit(resource.RLIMIT_AS, (12582912 * 1024, hard))
    out = Path(os.environ.get("OUT", "build/ct_rf_vec"))
    out.mkdir(exist_ok=True, parents=True)
    root = Path(tempfile.mkdtemp(prefix="rfv_negative_", dir=out))
    print("Results", root, flush=True)
    declared = set(re.findall(r"^`(?:ifdef|elsif) BUG_(\w+)", STANDIN.read_text(), re.M))
    if declared != set(CASES) or set(CASES.values()) != set(DATA + CONTROL):
        raise RuntimeError("Incomplete mutation or rule list")
    check_run(root, "clean_read_control", CONTROL[:2])
    check_run(root, "clean_write_control", CONTROL[2:])
    check_run(root, "clean_data", DATA)
    print("PASS clean stand-in", flush=True)
    check_environment(root)
    passed = 0
    for fault, rule in CASES.items():
        try:
            check_run(root, fault.lower(), (rule,), fault)
            passed += 1
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            print("FAIL", fault, exc, flush=True)
    print(f"Counterexamples {passed}/{len(CASES)}")
    return int(passed != len(CASES) or not passed)


if __name__ == "__main__":
    raise SystemExit(main())
