"""Small executable examples for parameterized width and array checks."""

import os
import subprocess
import tempfile
from pathlib import Path

import yaml


LIBERTY = os.environ.get(
    "LIBERTY", "/usr/local/share/yosys/liberty/nangate45/NangateOpenCellLibrary_typical.lib"
)
SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "check_reg_out.py"


def run(params, expected_code, expected_text):
    with tempfile.TemporaryDirectory(dir="build", prefix="reg_out_examples_") as name:
        root = Path(name)
        common = root / "docs/spec/yaml/common.yaml"
        common.parent.mkdir(parents=True, exist_ok=True)
        common.write_text(yaml.safe_dump({"package": "common", "types": []}))
        spec = root / "docs/spec/test/yaml/probe.yaml"
        spec.parent.mkdir(parents=True)
        spec.write_text(yaml.safe_dump({
            "module": "probe",
            "rule_prefix": "PROBE",
            "clock": "clk", "reset": "rst_n",
            "parameters": [
                {"name": "WIDTH", "type": "int", "default": 3, "allowed": [2, 3, 4], "desc": "width"},
                {"name": "NUM_S", "type": "int", "default": 2, "allowed": [2, 3], "desc": "count"},
            ],
            "ports": [
                {"name": "clk", "dir": "in", "width": 1, "desc": "clock"},
                {"name": "rst_n", "dir": "in", "width": 1, "desc": "reset"},
                {"name": "q", "dir": "out", "width": "WIDTH", "array": "NUM_S", "desc": "output",
                 "timing": "reg", "reset": 0},
            ],
        }))
        cells = "\n".join(
            f"    DFF_X1 ff{i} (.CK(clk), .D(1'b0), .Q(q[{i}]));" for i in range(6)
        )
        (root / "mapped.v").write_text(
            "module probe(input clk, input rst_n, output [5:0] q);\n" + cells + "\nendmodule\n"
        )
        env = dict(os.environ, MODULE="probe", OUT=".", LIBERTY=LIBERTY, PARAMS=params)
        result = subprocess.run(
            ["python3", "-B", str(SCRIPT)], cwd=root, env=env,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45,
        )
        if result.returncode != expected_code or expected_text not in result.stdout:
            raise SystemExit(f"unexpected result for PARAMS={params!r}\n{result.stdout}")
        print(f"PASS PARAMS={params or 'defaults'}")


def run_comb(structured=False, bad_field=False):
    with tempfile.TemporaryDirectory(dir="build", prefix="reg_out_comb_examples_") as name:
        root = Path(name)
        common = root / "docs/spec/yaml/common.yaml"
        common.parent.mkdir(parents=True, exist_ok=True)
        common.write_text(yaml.safe_dump({"package": "common", "types": []}))
        spec = root / "docs/spec/test/yaml/probe.yaml"
        spec.parent.mkdir(parents=True)
        types = None
        if structured:
            types = root / "docs/spec/test/yaml/types.yaml"
            types.write_text(yaml.safe_dump({"package": "probe_types", "types": [{
                "name": "pair_t", "kind": "struct", "desc": "pair", "fields": [
                    {"name": "a", "width": 1, "desc": "field a"},
                    {"name": "b", "width": 1, "desc": "field b"}
                ]
            }]}))
            output = {"name": "y", "dir": "out", "width": 1, "timing": "comb", "desc": "output",
                      "from": ["req.a"]}
            body = "assign y = req[0] ;" if bad_field else "assign y = req[1] ;"
        else:
            output = {"name": "y", "dir": "out", "width": 1, "timing": "comb", "desc": "output",
                      "from": ["req"]}
            body = "assign y = req ^ extra;"
        spec.write_text(yaml.safe_dump({
            "module": "probe", "rule_prefix": "PROBE",
            "ports": [
                {"name": "clk", "dir": "in", "width": 1, "desc": "clock"},
                {"name": "req", "dir": "in",
                 **({"type": "pair_t"} if structured else {"width": 1}),
                 "desc": "request"},
                {"name": "extra", "dir": "in", "width": 1, "desc": "extra"}, output,
            ],
        }))
        (root / "mapped.v").write_text(
            f"module probe(input clk, input [1:0] req, input extra, output y);\n"
            f"{body}\nendmodule\n" if structured else
            f"module probe(input clk, input req, input extra, output y);\n{body}\nendmodule\n"
        )
        env = dict(os.environ, MODULE="probe", OUT=".", LIBERTY=LIBERTY)
        result = subprocess.run(
            ["python3", "-B", str(SCRIPT)], cwd=root, env=env,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45,
        )
        expected = ("PROBE_REG_OUT y[0] combinational path from req.b[0]"
                    if structured and bad_field else
                    "PROBE_REG_OUT y[0] combinational path from extra[0]")
        expected_code = 1 if bad_field or not structured else 0
        if result.returncode != expected_code or expected_code and expected not in result.stdout:
            raise SystemExit(f"unexpected comb result structured={structured}\n{result.stdout}")
        print(f"PASS comb structured={structured} bad_field={bad_field}")


def main():
    Path("build").mkdir(exist_ok=True)
    run("WIDTH=2 NUM_S=3", 0, "PROBE_REG_OUT PASS")
    run("WIDTH=4 NUM_S=3", 1, "PROBE_REG_OUT q[6] width 6, expected 12")
    run_comb()
    run_comb(structured=True)
    run_comb(structured=True, bad_field=True)


if __name__ == "__main__":
    main()
