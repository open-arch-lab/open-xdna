"""Require a counterexample to the specified assertion for every mutation."""

from copy import deepcopy
import os
import re
import resource
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from vectors import cases, generate, violations

HERE = Path("tb/ct_lock/formal")
OUT = Path(os.environ.get("OUT", "build/ct_lock")) / "negative_formal"
LIB = Path(os.environ.get("LIBERTY",
           "/usr/local/share/yosys/liberty/nangate45/NangateOpenCellLibrary_typical.lib")).resolve()
MUTANTS = {
    "LOCK_OP_RESULT": "LOCK_OP_RESULT_port_64",
    "LOCK_UPDATE": "LOCK_UPDATE_keep_value_False",
    "LOCK_ONE_OP": "LOCK_ONE_OP_two",
    "LOCK_RR": "LOCK_RR_first_8",
    "LOCK_PARALLEL": "LOCK_PARALLEL_store",
    "LOCK_WR_PRIO": "LOCK_WR_PRIO_one",
    "LOCK_GNT": "LOCK_GNT_rel_3",
    "LOCK_ONCE": "LOCK_ONCE_hold_9",
    "LOCK_CANCEL": "LOCK_CANCEL_wait",
    "LOCK_PEND": "LOCK_ONCE_hold_1",
    "LOCK_TAG": "LOCK_GNT_acq_4",
    "LOCK_REG_RD": "LOCK_REG_RD_races",
    "LOCK_REG_WR": "LOCK_REG_WR_15",
    "LOCK_W1C": "LOCK_W1C_old_and_new",
    "LOCK_WIN_RD": "LOCK_WIN_RD_retry",
    "LOCK_WIN_WR": "LOCK_WIN_WR_idle",
    "LOCK_RAZ_WI": "LOCK_RAZ_WI_1f0fc",
    "LOCK_ERR": "LOCK_ERR_underflow_15",
    "LOCK_ACQ_NO_BLOCK": "LOCK_ACQ_NO_BLOCK_release",
    "LOCK_ACQ_NEG64": "LOCK_ACQ_NEG64_63",
    "LOCK_GNT_EXCL": "LOCK_ONE_OP_three",
    "LOCK_REL_BOUND": "LOCK_REL_BOUND_15_reset_False",
    "LOCK_WIN_BOUND": "LOCK_WIN_BOUND_max",
    "LOCK_RST": "LOCK_RST_busy",
    "LOCK_RST_MID": "LOCK_RST_MID_abort",
    "LOCK_RST_FIRST": "LOCK_RST_FIRST_held",
    "CFG_ACK": "LOCK_REG_RD_new_low",
    "CFG_ONCE": "CFG_ONCE_same",
    "CFG_RDATA": "CFG_RDATA_write",
    "CFG_RAZ_WI": "LOCK_RAZ_WI_1f124",
}


def mutation(rule):
    env = rule in violations()
    if rule == "tag_miter":
        target = "LOCK_TAG"
        top = "tags"
        flags = "-DLOCAL_ONLY -DBUG_LOCK_TAG"
        extra = str(HERE / "tags.sv")
        depth = 5
    else:
        seq = violations()[rule] if env else cases()[MUTANTS[rule]]
        target = "dut.contract." + rule
        top = "histories"
        flags = "-DMONITOR_ENV" + ("" if env else " -DBUG_" + rule)
        extra = "\n[file histories.sv]\n" + "\n".join(generate({rule: seq}, check=False))
        depth = len(seq) + 2
    prune = "" if env else f"chformal -assert -remove t:$check c:{target} %d"
    # Isolate the requested rule: an earlier failure of another property
    # cannot either mask the target or count as its counterexample.
    config = f"""[options]
mode bmc
depth {depth}
timeout 40

[engines]
smtbmc boolector

[script]
plugin -i slang
read_slang --top {top} {flags} oxd_pkg.sv ct_lock_pkg.sv ct_lock.sv checks.sv {top}.sv
prep -top {top}
select -assert-count 1 c:{target}
{prune}
opt_clean

[files]
rtl/common/oxd_pkg.sv
rtl/ct/ct_lock_pkg.sv
{HERE}/standin/ct_lock.sv
{HERE}/checks.sv
{extra}
"""
    path = OUT / rule
    log = OUT / f"{rule}.log"
    with log.open("w") as output:
        result = subprocess.run(["sby", "-f", "-j", "1", "--prefix", str(path)],
                                input=config, text=True, stdout=output, stderr=subprocess.STDOUT)
    found = re.search(r"Assert failed in [^:]+: " + re.escape(target) + r"(?:\s|$)", log.read_text())
    passed = (result.returncode == 2 and found and (path / "engine_0/trace.yw").is_file()
              and (path / "status").read_text().split()[0] == "FAIL")
    print(f"{'PASS' if passed else 'FAIL'} {rule} {log}", flush=True)
    return bool(passed)


NETLIST = """module probe(input clk, input d, output [1:0] q, output err);
    wire a, b, inv, alt;
    DFF_X1 ff0 (.CK(clk), .D(d), .Q(a), .QN(alt));
    DFF_X1 ff1 (.CK(clk), .D(alt), .Q(b));
    INV_X1 i (.A(b), .ZN(inv));
    BUF_X1 buf0 (.A(inv), .Z(q[0]));
    {direct}
    {comb}
endmodule
"""
FF = "assign q[1] = alt;"
GATE = "AND2_X1 gate0 (.A1(a), .A2(b), .ZN(err));"


def structural_tests():
    valid = {"module": "probe", "rule_prefix": "PROBE", "clock": "clk", "ports": [
        {"name": "clk", "dir": "in", "width": 1, "desc": "clock"},
        {"name": "d", "dir": "in", "width": 1, "desc": "data"},
        {"name": "q", "dir": "out", "width": 2, "timing": "reg", "reset": 2, "desc": "registers"},
        {"name": "err", "dir": "out", "width": 1, "timing": "comb_from_reg", "reset": 0,
         "desc": "gate"},
    ]}
    tests = [
        ("good", FF, GATE, ""),
        ("ties", "assign q[1] = 1'b1;", "assign err = 1'b0;", ""),
        ("reg_gate", GATE.replace("err", "q[1]"), GATE.replace("gate0", "gate1"), "q[1]"),
        ("input", "assign q[1] = d;", GATE, "q[1]"),
        ("hidden_input", FF, GATE.replace(".A2(b)", ".A2(d)"), "err[0]"),
        ("latch", "DLL_X1 l (.D(d), .GN(clk), .Q(q[1]));", GATE, "q[1]"),
        ("tied_gate", FF, GATE.replace(".A1(a), .A2(b)", ".A1(1'b1), .A2(1'b1)"), "err[0]"),
        ("wrong_tie", "assign q[1] = 1'b0;", GATE, "q[1]"),
        ("no_reset", FF, "assign err = 1'b0;", "err[0]"),
        ("missing", FF, GATE, "missing[0]"),
        ("undriven", FF, "", "err[0]"),
    ]
    script = Path("scripts/check_reg_out.py").resolve()
    for name, direct, comb, failure in tests:
        directory = OUT / ("struct_" + name)
        spec = directory / "docs/spec/test/yaml/probe.yaml"
        spec.parent.mkdir(parents=True, exist_ok=True)
        # The script reads the shared types before the module.
        common = directory / "docs/spec/yaml/common.yaml"
        common.parent.mkdir(parents=True, exist_ok=True)
        common.write_text(yaml.safe_dump({"package": "common", "types": []}))
        desc = deepcopy(valid)
        if name == "no_reset":
            del desc["ports"][-1]["reset"]
        if name == "missing":
            desc["ports"].append({"name": "missing", "dir": "out", "width": 1, "timing": "reg",
                                  "desc": "not in the netlist"})
        spec.write_text(yaml.safe_dump(desc))
        (directory / "mapped.v").write_text(NETLIST.format(direct=direct, comb=comb))
        result = subprocess.run(["python", "-B", str(script)], cwd=directory, text=True,
                                env=dict(os.environ, MODULE="probe", OUT=".", LIBERTY=str(LIB)),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=50)
        (directory / "check.log").write_text(result.stdout)
        if failure:
            ok = result.returncode != 0 and f"PROBE_REG_OUT {failure}" in result.stdout
        else:
            ok = result.returncode == 0 and "PASS probe (3 output bits)" in result.stdout
            if name == "ties":
                ok &= result.stdout.count(" constant ") == 2
        print(f"{'PASS' if ok else 'FAIL'} structure {name}", flush=True)
        yield ok


def main():
    start = time.monotonic()
    OUT.mkdir(parents=True, exist_ok=True)
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    limit = 1792 * 1024**2
    if soft == resource.RLIM_INFINITY or soft > limit:
        resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
    rules = [*MUTANTS, *violations(), "tag_miter"]
    if not rules or len(MUTANTS) != 30 or len(violations()) != 4:
        raise SystemExit("Incomplete negative test matrix")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(mutation, rules))
    structures = list(structural_tests())
    print(f"Counterexamples {sum(results)}/{len(rules)}, structural tests "
          f"{sum(structures)}/{len(structures)}, {time.monotonic() - start:.1f}s")
    if not structures or not all(results + structures):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
