"""Replay one clean simulator and independently check every diagnostic."""

import json
import os
from pathlib import Path
import re
import sys

TB = Path(__file__).resolve().parent
ROOT = TB.parents[2]
MODULE = "ct_rf_vec"
STANDIN = TB / "standin" / "ct_rf_vec.sv"
LIB = ROOT / "tb" / "lib" / "sim"
sys.path.insert(0, str(LIB))
from faults import _run, compile_bank, run_baseline
from rfv_stimulus import VIOLATIONS

# Specification under test, followed by the expected first differing output.
# Each scoreboard case disables the independent behavioral assertions.
DATA = {
    1: ("RFV_RD", "ru"), 2: ("RFV_RD", "rq"), 3: ("RFV_RD", "mvb"),
    4: ("RFV_RD", "vca"), 5: ("RFV_RD", "vcb"), 6: ("RFV_RD", "vcq"),
    7: ("RFV_RD", "ac1"), 8: ("RFV_RD", "ac2"), 9: ("RFV_BYP", "mva"),
    10: ("RFV_RD_PACK", "vca"), 11: ("RFV_RD_PACK", "rs"),
    12: ("RFV_BYP", "mvb"), 22: ("RFV_VMOV", "rs"), 23: ("RFV_VMOV", "rs"),
    24: ("PIPE_RBW", "ru"), 25: ("PIPE_EMPTY", "ac1"),
    27: ("RFV_WR", "rs"), 28: ("RFV_GROUP", "rs"), 29: ("RFV_CROSS", "rs"),
    30: ("RFV_RST", "rs"), 31: ("PIPE_WB", "ru"),
}
ASSERTIONS = {
    13: "RFV_WB_CONFLICT", 14: "RFV_WB_CONFLICT",
    15: "RFV_RD_IDLE", 16: "RFV_RD_IDLE",
    17: "RFV_RD_SHARE", 18: "RFV_RD_SHARE",
    19: "PIPE_OPND_HOLD", 20: "PIPE_OPND_HOLD", 21: "RFV_RST",
    26: "RFV_RD_IDLE",
}


def replay(binary, out):
    results = {}
    for index in sorted(DATA.keys() | ASSERTIONS.keys()):
        scoring = index in DATA
        rule = DATA[index][0] if scoring else ASSERTIONS[index]
        failed, count, lines = _run(binary, out / f"case{index}", MODULE,
                                    index, 1, scoring, "none" if scoring else rule)
        text = "\n".join(lines)
        errors = re.findall(r"\bSVA (?:ERROR )?([A-Z][A-Z_0-9]+)", text)
        hits = re.findall(r"AssertionError: scoreboard (\w+) at directed t=(\d+): "
                          r"expected (\w+)=", text)
        if scoring:
            ok = (failed and count == 1 and not errors and bool(hits) and
                  all(r == rule and p == f"op_{DATA[index][1]}_o" for r, _, p in hits))
            detail = hits[0] if hits else None
        else:
            ok = failed and not hits and set(errors) == {rule} and "SVA ERROR" not in text
            detail = errors
        results[str(index)] = dict(rule=rule, scoreboard=scoring, detected=ok, diagnostic=detail)
        print("PASS" if ok else "FAIL", index, rule, detail, flush=True)
    for case, expected in VIOLATIONS.items():
        os.environ["RFV_VIOLATION"] = case
        failed, count, lines = _run(binary, out / case, MODULE, 0, 1, True, expected)
        text = "\n".join(lines)
        errors = re.findall(r"\bSVA ERROR (\w+)", text)
        ok = (not failed and count == 1 and errors == [expected] and
              bool(re.search(rf"violation={case} compared=[1-9]\d* recovered=1", text)))
        # Repeat with all comparison logic disabled. The named monitor must
        # still fire exactly once, independent of data checking.
        failed, count, lines = _run(binary, out / (case + "_alone"), MODULE, 0, 1, False, expected)
        isolated = re.findall(r"\bSVA ERROR (\w+)", "\n".join(lines))
        ok = ok and not failed and count == 1 and isolated == [expected]
        results[case] = dict(rule=expected, detected=ok, diagnostic=errors, isolated=isolated)
        print("PASS" if ok else "FAIL", case, expected, errors, flush=True)
    os.environ.pop("RFV_VIOLATION", None)
    (out / "negative.json").write_text(json.dumps(results, indent=2) + "\n")
    bad = [k for k, v in results.items() if not v["detected"]]
    if bad:
        raise SystemExit(f"missing or incorrect diagnostic: {bad}")
    print(f"PASS clean + {len(DATA)} scoreboard + {len(ASSERTIONS)} SVA-only + "
          f"{len(VIOLATIONS)} isolated environment checks")


def main():
    out = Path(os.environ["OUT"]).resolve() / "negative"
    os.environ["PYTHONPATH"] = os.pathsep.join([str(TB), str(LIB), os.getenv("PYTHONPATH", "")])
    os.environ.pop("RFV_VIOLATION", None)
    os.environ.update(SEED="1", SEEDS="1", SCOREBOARD="1")
    binary = compile_bank(ROOT, str(STANDIN), out, MODULE)
    if not run_baseline(binary, out, MODULE, seed=1):
        raise SystemExit("clean stand-in failed")
    clean = (out / "baseline" / "run.log").read_text()
    if "SVA ERROR" in clean or not re.search(r"RFV checks .*errors=0", clean):
        raise SystemExit("unexpected monitor failure or missing checker on clean stand-in")
    replay(binary, out)


if __name__ == "__main__":
    main()
