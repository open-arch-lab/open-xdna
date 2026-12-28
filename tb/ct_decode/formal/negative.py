#!/usr/bin/env python3
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
base = os.environ.copy()
base.update({
    "MODULE": "ct_decode",
    "RTL": "tb/ct_decode/formal/standin/ct_decode.sv",
    "FORMAL_TB": "tb/ct_decode/formal",
    "SIM_TB": "tb/ct_decode/formal",
    "FORMAL_JOBS": "1",
})

mutants = [
    ("slot_pad", "BUG_SLOT_PAD", "dec_nop", "DEC_SLOT_NOP"),
    ("err_all", "BUG_ERR_ALL", "dec_template", "DEC_ERR_ALL"),
    ("no_template", "BUG_NO_TEMPLATE", "dec_template", "DEC_NO_TEMPLATE"),
]

def run_formal(name, defines, task):
    env = base.copy()
    env["DEFINES"] = defines
    env["TASKS"] = task
    env["OUT"] = f"build/negative_stage1/{name}"
    result = subprocess.run(["make", "formal"], cwd=ROOT, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    logfile = ROOT / env["OUT"] / "formal" / f"run_{task}" / "logfile.txt"
    text = logfile.read_text() if logfile.exists() else result.stdout
    return result, text

clean, clean_text = run_formal("clean", "", "dec_template")
if clean.returncode != 0:
    print(clean_text)
    raise SystemExit("clean stand-in failed")
print("PASS clean")

for name, macro, task, expect_label in mutants:
    result, text = run_formal(name, macro, task)
    if result.returncode == 0 or expect_label not in text:
        print(text)
        raise SystemExit(f"fault not detected: {name} ({expect_label})")
    print(f"PASS {name} ({expect_label})")
print(f"Counterexamples {len(mutants)}/{len(mutants)}")
