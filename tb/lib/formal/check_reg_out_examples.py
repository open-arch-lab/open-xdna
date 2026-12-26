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
        spec = root / "docs/spec/test/yaml/probe.yaml"
        spec.parent.mkdir(parents=True)
        spec.write_text(yaml.safe_dump({
            "module": "probe",
            "rule_prefix": "PROBE",
            "parameters": [
                {"name": "WIDTH", "type": "int", "default": 3, "allowed": [2, 3, 4]},
                {"name": "NUM_S", "type": "int", "default": 2, "allowed": [2, 3]},
            ],
            "ports": [
                {"name": "clk", "dir": "in", "width": 1},
                {"name": "q", "dir": "out", "width": "WIDTH", "array": "NUM_S",
                 "timing": "reg", "reset": 0},
            ],
        }))
        cells = "\n".join(
            f"    DFF_X1 ff{i} (.CK(clk), .D(1'b0), .Q(q[{i}]));" for i in range(6)
        )
        (root / "mapped.v").write_text(
            "module probe(input clk, output [5:0] q);\n" + cells + "\nendmodule\n"
        )
        env = dict(os.environ, MODULE="probe", OUT=".", LIBERTY=LIBERTY, PARAMS=params)
        result = subprocess.run(
            ["python3", "-B", str(SCRIPT)], cwd=root, env=env,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45,
        )
        if result.returncode != expected_code or expected_text not in result.stdout:
            raise SystemExit(f"unexpected result for PARAMS={params!r}\n{result.stdout}")
        print(f"PASS PARAMS={params or 'defaults'}")


def main():
    Path("build").mkdir(exist_ok=True)
    run("WIDTH=2 NUM_S=3", 0, "PROBE_REG_OUT PASS")
    run("WIDTH=4 NUM_S=3", 1, "PROBE_REG_OUT q[6] width 6, expected 12")


if __name__ == "__main__":
    main()
