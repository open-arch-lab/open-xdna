"""Exercise both commands in a disposable, independent document tree."""

import contextlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import check_docs
import gen_spec
import module_info

SPEC = Path("docs/spec")
BLOCK = SPEC / "ct"
MODULE = BLOCK / "yaml" / "demo.yaml"
TYPES = BLOCK / "yaml" / "types.yaml"
COMMON = SPEC / "yaml" / "common.yaml"
MD = BLOCK / "demo.md"
PKG = Path("rtl/common/oxd_pkg.sv")
REGS = Path("rtl/ct/demo_pkg.sv")
RULE = "- **`DEMO_REQ`**：See `CFG_HOLD` and DEMO_REG."
ROW = "| `DEMO_REQ` | 断言 | Send one request |"

COMMON_TEXT = """package: oxd_pkg
types:
  - name: demo_t
    kind: struct
    desc: request
    fields:
      - {name: data, width: 3, signed: true, desc: payload}
      - {name: op, type: op_e, desc: operation}
  - name: op_e
    kind: enum
    width: 1
    desc: operation
    values: [{name: DEMO_IDLE, value: 0, desc: idle}]
  - {name: extra_t, kind: struct, desc: unused, fields: [{name: b, width: 1, desc: bit}]}
"""
MODULE_TEXT = """module: demo
rule_prefix: DEMO
clock: clk
reset: rst_n
parameters:
  - {name: DEMO_N, type: int, default: 4, allowed: [4, 8], desc: lanes}
ports:
  - {name: clk, dir: in, width: 1, desc: clock}
  - {name: rst_n, dir: in, width: 1, desc: reset}
  - {name: req, dir: in, type: demo_t, array: DEMO_N, desc: request}
  - {name: ack, dir: out, width: DEMO_N, timing: reg, reset: 0, desc: grant}
registers:
  - {name: DEMO_REG, offset: 0x10, count: 2, stride: 8, access: RW, reset: 0}
  - name: STATUS
    offset: 0x14
    access: RO
    fields:
      - {name: a, msb: 5, lsb: 3, desc: a}
      - {name: b, msb: 1, lsb: 0, desc: b}
  - name: WIN
    offset: 0x20
    size: 0x10
    access: RO
    window: [{name: id, msb: 3, lsb: 2, desc: select}]
"""


class TestSpec(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(contextlib.chdir(temp))
        MODULE.parent.mkdir(parents=True)
        COMMON.parent.mkdir()
        Path("docs/README.md").write_text("[index](spec/README.md)\n")
        (SPEC / "README.md").write_text(
            "[ct](ct/README.md) [types](yaml/common.yaml) [template](template.md) [rules](conventions.md)\n")
        (SPEC / "conventions.md").write_text(
            "- **`CFG_HOLD`**：hold\n\n### 检查方式\n\n- **断言**：SVA\n")
        (BLOCK / "README.md").write_text("[spec](demo.md) [yaml](yaml/demo.yaml)\n")
        (SPEC / "template.md").write_text("[link](<目标>)\n<!-- gen:types -->\n<!-- /gen -->\n")
        COMMON.write_text(COMMON_TEXT)
        MODULE.write_text(MODULE_TEXT)
        markers = "".join(f"<!-- gen:{key} -->\n<!-- /gen -->\n"
                          for key in ("parameters", "types", "ports", "registers"))
        MD.write_text("# Demo\n\n" + markers + "\n" + RULE +
                      "\n\n## 8. 验证对应表\n\n| 规则 | 检查方式 | 情形 |\n|---|---|---|\n" + ROW + "\n")
        self.regenerate()

    def regenerate(self):
        errors = []
        gen_spec.generate(*gen_spec.load_specs(errors), errors, check=False)
        self.assertEqual(errors, [])

    def run_cli(self, command, *args):
        Path("scripts").mkdir(exist_ok=True)
        for script in ("gen_spec.py", "check_docs.py", "comb_paths.py", "module_info.py"):
            shutil.copy(SCRIPTS / script, "scripts")
        return subprocess.run([sys.executable, "-B", "scripts/" + command, *args],
                              capture_output=True, text=True)

    def assert_errors(self, *messages):
        errors = check_docs.check()
        for error in errors:
            self.assertRegex(error, r"^[^:]+:[1-9]\d*: ")
        for message in messages:
            self.assertIn(message, "\n".join(errors))

    def test_generation(self):
        self.assertEqual(check_docs.check(), [])
        text = MD.read_text()
        for expected in ("`[3:1]`（有符号）", "`op_e`", "`demo_t` × `DEMO_N`",
                         "0x10 + 0x8 × n", "`0x20`–`0x2F`", "地址位 | 字段"):
            self.assertIn(expected, text)
        self.assertNotIn("extra_t", text)
        self.assertIn("extra_t", PKG.read_text())
        self.assertLess(PKG.read_text().index("op_e;"), PKG.read_text().index("demo_t;"))
        self.assertIn("WIN_ADDR_ID_MSB = 3;", REGS.read_text())
        self.assertIn("<!-- gen:types -->\n<!-- /gen -->", (SPEC / "template.md").read_text())

    def test_read_only_modes(self):
        MD.write_text(MD.read_text().replace("payload", "stale"))
        PKG.unlink()
        REGS.write_text("stale\n")
        result = self.run_cli("gen_spec.py", "--stub", "demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        for part in ("module demo import oxd_pkg::*;", "demo_t [DEMO_N-1:0] req", "[DEMO_N-1:0] ack", "DEMO_N != 8", "$fatal"):
            self.assertIn(part, result.stdout)
        for cmd in (("gen_spec.py", "--check"), ("check_docs.py",)):
            result = self.run_cli(*cmd)
            self.assertNotEqual(result.returncode, 0)
            for path in (MD, PKG, REGS):
                self.assertIn(f"--- {path}", result.stderr)
            self.assertIn("@@", result.stderr)
            self.assertIn("stale", MD.read_text())
            self.assertFalse(PKG.exists())
            self.assertEqual(REGS.read_text(), "stale\n")

    def test_yaml(self):
        for path, before, after, message in [
            (MODULE, "clock: clk", "clock: clk\nother: 1", "unknown key"),
            (MODULE, "desc: grant", "typo: grant", "missing required key 'desc'"),
            (MODULE, "timing: reg, ", "", "needs valid timing"),
            (MODULE, "reset: 0, desc: grant", "desc: grant", "needs reset"),
            (MODULE, "type: demo_t", "type: missing_t", "unknown type"),
            (MODULE, "msb: 1", "msb: 3", "overlapping fields"),
            (MODULE, "msb: 5", "msb: 32", "out of range"),
            (MODULE, "msb: 3", "msb: 4", "out of range"),
            (MODULE, "0x14", "0x18", "address overlap"),
            (MODULE, "0x14", "0x2C", "address overlap"),
            (MODULE, "default: 4", "default: 2", "default in allowed"),
            (MODULE, "clock: clk", "clock: clk\nclock: clk", "duplicate key"),
            (MODULE, "clock: clk", "clock: clk\nrequire: [DEMO_N < 4]", "default parameters violate"),
            (MODULE, "clock: clk", "clock: clk\nrequire: [OTHER < 4]", "unsupported restriction"),
            (MODULE, "clock: clk", "clock: clk\nrequire: [0 < DEMO_N < 9]", "unsupported restriction"),
            (MODULE, "clock: clk", "clock: clk\nrequire: DEMO_N", "must be a list"),
            (COMMON, "type: op_e", "type: demo_t", "cyclic type"),
            (COMMON, "type: op_e", "type: bad", "unknown type"),
            (COMMON, "value: 0", "value: 2", "out-of-range"),
        ]:
            with self.subTest(after=after):
                original = path.read_text()
                path.write_text(original.replace(before, after))
                self.assert_errors(message)
                path.write_text(original)

    def test_parameter_sets(self):
        params = [{"name": n, "default": d, "allowed": a}
                  for n, d, a in (("W", 8, [1, 8]), ("DEPTH", 2, [2, 4]), ("AW", 1, [1, 2]), ("K", 3, [3]))]
        sets = module_info.configs({"parameters": params, "require": ["(1 << AW) == DEPTH"]})
        self.assertEqual(sets, [{"W": 8, "DEPTH": 2, "AW": 1}, {"W": 8, "DEPTH": 4, "AW": 2},
                                {"W": 1, "DEPTH": 2, "AW": 1}, {"W": 1, "DEPTH": 4, "AW": 2}])
        self.assertEqual(module_info.configs({}), [{}])
        original = MODULE.read_text()
        MODULE.write_text(original.replace("clock: clk", "clock: clk\nrequire: [DEMO_N < 8]"))
        self.assertIn("if (!(DEMO_N < 8))", self.run_cli("gen_spec.py", "--stub", "demo").stdout)
        MODULE.write_text(original)

    def test_design_sources(self):
        for name, text in {
            "rtl/common/oxd_pkg.sv": "package oxd_pkg; endpackage",
            "rtl/ct/ct_pkg.sv": "package ct_pkg; import oxd_pkg::*; endpackage",
            "rtl/dma/dma_pkg.sv": "package dma_pkg; endpackage",
            "rtl/util/leaf.sv": "module leaf; endmodule",
            "rtl/util/mid.sv": "module mid; leaf #(.W(1)) u_leaf (); endmodule",
            "rtl/util/unused.sv": "module unused; endmodule",
            "rtl/ct/demo.sv": "module demo import ct_pkg::*; (); // unused u_x ();\n"
                              "mid u_mid [3:0] (); leaf u_leaf (); endmodule",
            "build/x/demo.sv": "module demo; demo_core u_core (); endmodule",
            "build/x/demo_core.sv": "module demo_core; leaf u_leaf (); endmodule",
        }.items():
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).write_text(text)
        packages = ["rtl/common/oxd_pkg.sv", "rtl/ct/ct_pkg.sv", "rtl/ct/demo_pkg.sv"]
        for rtl, design in (
            ("rtl/ct/demo.sv", ["rtl/util/leaf.sv", "rtl/util/mid.sv", "rtl/ct/demo.sv"]),
            ("build/x/demo.sv", ["rtl/util/leaf.sv", "build/x/demo_core.sv", "build/x/demo.sv"]),
        ):
            found = [str(p) for p in module_info.sources("demo", Path(rtl))]
            self.assertEqual(found, packages + design)

    def test_combinational_module(self):
        text = MODULE.read_text()
        MD.write_text(MD.read_text() + "<!-- gen:comb -->\n<!-- /gen -->\n")
        MODULE.write_text(text.replace("timing: reg, reset: 0", "timing: comb, from: [req]")
                          .replace("clock: clk\nreset: rst_n\n", ""))
        self.regenerate()
        self.assertIn("| 组合输出 | — | grant |", MD.read_text())
        MODULE.write_text(text.replace("clock: clk\nreset: rst_n\n", ""))
        self.assert_errors("needs valid timing")
        MODULE.write_text(text.replace("clock: clk\n", ""))
        self.assert_errors("clock must name an input port")

    def test_block_types(self):
        TYPES.write_text("package: ct_pkg\ntypes:\n"
            "  - {name: pair_t, kind: struct, desc: two requests,"
            " fields: [{name: a, type: demo_t, desc: first}, {name: b, width: 2, desc: rest}]}\n")
        (BLOCK / "README.md").write_text("[spec](demo.md) [yaml](yaml/demo.yaml) [types](yaml/types.yaml)\n")
        MODULE.write_text(MODULE_TEXT.replace("type: demo_t", "type: pair_t"))
        self.regenerate()
        text = Path("rtl/ct/ct_pkg.sv").read_text()
        self.assertIn("    import oxd_pkg::*;", text)
        self.assertNotIn("op_e {", text)
        result = self.run_cli("gen_spec.py", "--stub", "demo")
        self.assertIn("import oxd_pkg::*, ct_pkg::*;", result.stdout)
        TYPES.write_text("package: ct_pkg\ntypes:\n"
            "  - {name: demo_t, kind: struct, desc: x, fields: [{name: a, width: 1, desc: a}]}\n")
        self.assert_errors("already exists in another package")

    def test_netlist(self):
        base = """module: top
rule_prefix: TOP
clock: clk
reset: rst_n
ports:
  - {name: clk, dir: in, width: 1, desc: clock}
  - {name: rst_n, dir: in, width: 1, desc: reset}
  - {name: req, dir: in, type: demo_t, array: 4, desc: request}
  - {name: ack, dir: out, width: 5, timing: comb_from_reg, reset: 0, desc: grant}
instances:
  - {name: u_demo, module: demo, count: 2, desc: two users}
nets:
  - {name: any, width: 1, op: or, uses: ["u_demo[0].ack", "u_demo[1].ack"], desc: or of all}
connect:
  - {from: clk, to: ["*.clk"]}
  - {from: rst_n, to: ["*.rst_n"]}
  - {from: req, to: ["u_demo[0].req"]}
  - {from: "req[1:0]", to: ["u_demo[1].req[3:2]"]}
  - {from: "req[2]", to: ["u_demo[1].req[1]"]}
  - {from: "req[3].data", to: ["u_demo[1].req[0].data"]}
  - {from: "0", to: ["u_demo[1].req[0].op"]}
  - {from: "u_demo[0].ack", to: ["ack[3:0]"]}
  - {from: any, to: ["ack[4]"]}
"""
        top = BLOCK / "yaml" / "top.yaml"
        (BLOCK / "README.md").write_text("[spec](demo.md) [yaml](yaml/demo.yaml) [t](top.md) [y](yaml/top.yaml)\n")
        blocks = "".join(f"<!-- gen:{key} -->\n<!-- /gen -->\n"
                         for key in ("types", "ports", "instances", "nets", "connect"))
        (BLOCK / "top.md").write_text("# Top\n\n" + blocks)
        top.write_text(base)
        self.regenerate()
        self.assertEqual(check_docs.check(), [])
        self.assertIn("| `u_demo` × 2 | `demo` |", (BLOCK / "top.md").read_text())
        rtl = Path("rtl/ct/top.sv")
        self.assertFalse(rtl.exists())
        self.assertIn("'demo' is not an integration module", self.run_cli("gen_spec.py", "--integrate", "demo").stderr)
        self.assertEqual(self.run_cli("gen_spec.py", "--integrate", "top").returncode, 0)
        lines = [line.strip().rstrip(",") for line in rtl.read_text().splitlines()]
        for line in ("module top import oxd_pkg::*; (", "logic [1:0][3:0] u_demo_ack;", "logic any;",
                     "assign any = |{u_demo_ack[0], u_demo_ack[1]};", "demo_t [1:0][3:0] u_demo_req;",
                     "assign u_demo_req[0] = req;", "assign u_demo_req[1][3:2] = req[1:0];",
                     "assign u_demo_req[1][0].data = req[3].data;", "assign u_demo_req[1][0].op = '0;",
                     "assign ack[3:0] = u_demo_ack[0];", "assign ack[4] = any;",
                     "for (genvar i = 0; i < 2; i++) begin : gen_u_demo", "demo u_demo (",
                     ".clk(clk)", ".req(u_demo_req[i])", ".ack(u_demo_ack[i])"):
            self.assertEqual(lines.count(line), 1, line)
        self.assertEqual(check_docs.check(), [])
        rtl.write_text(rtl.read_text().replace("req[1:0]", "req[2:1]"))
        self.assert_errors("stale generated content")
        top.write_text(base.replace('from: "req[3].data"', 'from: "5"').replace("array: 4,", "array: 3,")
                       .replace('{from: req, to: ["u_demo[0].req"]}', '{from: "9", to: ["u_demo[0].req"]}')
                       .replace('from: "req[1:0]"', 'from: "req[2:1]"').replace('from: "req[2]"', 'from: "req[0]"'))
        self.regenerate()
        for line in ("assign u_demo_req[0] = 16'd9;", "assign u_demo_req[1][0].data = 3'd5;"):
            self.assertIn(line, rtl.read_text())
        top.write_text(base)
        self.regenerate()
        rtl.unlink()
        ranged = base.replace('{from: req, to: ["u_demo[0].req"]}',
                              '{from: "req[<i>]", to: ["u_demo[0].req[<i>]"], for: "i=0..3", desc: each}')
        top.write_text(ranged)
        self.regenerate()
        self.assertEqual(check_docs.check(), [])
        self.assertIn("| `req[i]` | `u_demo[0].req[i]` | each；i = 0 到 3 |", (BLOCK / "top.md").read_text())
        self.assertEqual(self.run_cli("gen_spec.py", "--integrate", "top").returncode, 0)
        self.assertIn("    for (genvar i = 0; i < 4; i++) begin : gen_u_demo_req\n"
                      "        assign u_demo_req[0][i] = req[i];\n    end\n", rtl.read_text())
        self.assertIn("    assign u_demo_req[1][3:2] = req[1:0];\n", rtl.read_text())
        # A range of three or less stays as single assignments.
        top.write_text(ranged.replace('"req[<i>]"', '"req[<i*1+0>]"').replace("i=0..3", "i=0..1")
                       .replace('for: "i=0..1", desc: each}', 'for: "i=0..1"}\n  - {from: "req[3:2]", to: ["u_demo[0].req[3:2]"]}'))
        self.regenerate()
        for line in ("assign u_demo_req[0][0] = req[0];", "assign u_demo_req[0][1] = req[1];"):
            self.assertIn(line, rtl.read_text())
        top.write_text(ranged.replace('"req[<i>]"', '"req[<i*1+0>]"'))
        self.regenerate()
        self.assertIn("assign u_demo_req[0][i] = req[i * 1 + 0];", rtl.read_text())
        rtl.unlink()
        top.write_text(ranged.replace("i=0..3", "i=0..2"))
        self.assert_errors("u_demo[0].req is not fully driven")
        top.write_text(ranged.replace("i=0..3", "i=0-3"))
        self.assert_errors("invalid index range")
        # The checks run on every supported parameter set. A demo with 4 lanes fits, one with 8 does not.
        lanes = "parameters:\n  - {name: DEMO_N, type: int, default: 4, allowed: [4, 8], desc: lanes}\nports:"
        top.write_text(base.replace("ports:", lanes))
        self.assert_errors("req has 16 bits but u_demo[0].req has 32 with DEMO_N=8")
        whole = base.replace("ports:", lanes).replace("from: req,", 'from: "9",')
        top.write_text(whole)
        self.assert_errors("the width of u_demo[0].req depends on a parameter, so only 0 can drive it with DEMO_N=8")
        top.write_text(base.replace("ports:", lanes.replace("[4, 8]", "[4, 0]")))
        self.assert_errors("unsupported parameters of demo: {'DEMO_N': 0} with DEMO_N=0")
        top.write_text(whole.replace("default: 4", "default: 8").replace('"9"', '"65536"'))
        self.assert_errors("65536 does not fit into the 16 bits of u_demo[0].req with DEMO_N=4")
        top.write_text(base)
        self.regenerate()
        for before, after, message in [
            ('to: ["ack[4]"]', 'to: ["ack[3]"]', "ack is driven twice"),
            ('to: ["ack[4]"]', 'to: ["ack[3]"]', "output ack is not fully driven"),
            ('from: "req[2]"', 'from: "req[2].op"', "has 1 bits but u_demo[1].req[1] has 4"),
            ('  - {from: "0", to: ["u_demo[1].req[0].op"]}\n', "", "u_demo[1].req is not fully driven"),
            ('"u_demo[0].ack", "u_demo[1].ack"', '"u_demo[0].ack"', "u_demo[1].ack must be used"),
            ('"u_demo[1].ack"]', '"u_demo[1].ack[2:0]"]', "u_demo[1].ack must be used or listed as open (bits 3:3"),
            ("from: any", "from: other", "unknown instance or port"),
            ("op: or", "op: xor", "op must be one of or, and"),
            ('from: "0"', 'from: "2"', "2 does not fit into the 1 bits of u_demo[1].req[0].op"),
            ("ports:", "parameters:\n  - {name: DEMO_N, type: int, default: 8, allowed: [8], desc: lanes}\nports:",
             "req has 16 bits but u_demo[0].req has 32"),
            ('from: "req[2]"', 'from: "req[4]"', "index out of range"),
            ('from: "u_demo[0].ack"', 'from: "u_demo[0].req"', "is not a source"),
            ("module: demo,", "module: gone,", "unknown module 'gone'"),
            ("count: 2,", "count: 2, params: {DEMO_N: 5},", "unsupported parameters of demo"),
            ("count: 2,", "count: 2, params: {OTHER: 5},", "unsupported parameters of demo"),
        ]:
            with self.subTest(before=before, after=after):
                top.write_text(base.replace(before, after))
                self.assert_errors(message)
        spare = 'open:\n  - {port: "u_demo[1].ack[3]", desc: spare}\n'
        top.write_text(base + spare)
        self.assert_errors("u_demo[1].ack is used and listed as open (bits 3:3")
        (BLOCK / "top.md").write_text("# Top\n\n" + blocks + "<!-- gen:open -->\n<!-- /gen -->\n")
        top.write_text(base.replace('"u_demo[1].ack"]', '"u_demo[1].ack[2:0]"]') + spare)
        self.regenerate()
        self.assertEqual(check_docs.check(), [])
        self.assertIn("| `u_demo[1].ack[3]` | spare |", (BLOCK / "top.md").read_text())

    def test_combinational_paths(self):
        leaf = MODULE_TEXT.replace(
            "width: DEMO_N, timing: reg, reset: 0,", "width: DEMO_N, timing: comb, reset: 0, from: [req.op],")
        top = """module: top
rule_prefix: TOP
clock: clk
reset: rst_n
ports:
  - {name: clk, dir: in, width: 1, desc: clock}
  - {name: rst_n, dir: in, width: 1, desc: reset}
  - {name: data, dir: in, width: 12, desc: payloads}
  - {name: op, dir: in, width: 4, desc: operations}
  - {name: ack, dir: out, width: 4, timing: comb, from: [op], desc: grant}
instances:
  - {name: u_a, module: demo, desc: first}
  - {name: u_b, module: demo, desc: second}
connect:
  - {from: clk, to: ["*.clk"]}
  - {from: rst_n, to: ["*.rst_n"]}
  - {from: "data[<i*3+2>:<i*3>]", to: ["u_a.req[<i>].data", "u_b.req[<i>].data"], for: "i=0..3"}
  - {from: "op[<i>]", to: ["u_a.req[<i>].op"], for: "i=0..3"}
  - {from: "u_a.ack[<i>]", to: ["u_b.req[<i>].op"], for: "i=0..3"}
  - {from: u_b.ack, to: [ack]}
"""
        path = BLOCK / "yaml" / "top.yaml"
        (BLOCK / "README.md").write_text("[spec](demo.md) [yaml](yaml/demo.yaml) [t](top.md) [y](yaml/top.yaml)\n")
        marker = "<!-- gen:{} -->\n<!-- /gen -->\n"
        (BLOCK / "top.md").write_text(
            "# Top\n\n" + "".join(map(marker.format, ("ports", "instances", "connect", "comb"))))
        MD.write_text(MD.read_text().replace("## 8.", marker.format("comb") + "\n## 8."))
        MODULE.write_text(leaf)
        path.write_text(top)
        self.regenerate()
        self.assertEqual(check_docs.check(), [])
        self.assertIn("| `ack` | `req.op` |", MD.read_text())
        self.assertIn("| `ack` | `op` |", (BLOCK / "top.md").read_text())
        for before, after, message, *more in [
            ("timing: comb, from: [op],", "timing: comb, from: [data],", "ack depends on op in the same cycle"),
            ("timing: comb, from: [op],", "timing: comb_from_reg, reset: 0,", "ack depends on op in the same cycle"),
            ("timing: comb, from: [op],", "timing: comb,", "if and only if its timing is comb"),
            ("from: [op],", "from: [other],", "'other' is not an input"),
            ('["u_a.req[<i>].op"], for: "i=0..3"}',
             '["u_a.req[<i>].op"], for: "i=0..2"}\n  - {from: "u_b.ack[3]", to: ["u_a.req[3].op"]}',
             "combinational loop through u_a.ack, u_a.req, u_b.ack", 'open:\n  - {port: "op[3]", desc: spare}\n'),
        ]:
            with self.subTest(message=message):
                path.write_text(top.replace(before, after) + "".join(more))
                self.assert_errors(message)

    def test_module_location(self):
        for target, message in [
            (SPEC / "yaml" / "demo.yaml", "expected docs/spec/<block>/yaml/<module>.yaml"),
            (BLOCK / "demo.yaml", "YAML files belong in a yaml/ directory"),
        ]:
            with self.subTest(target=target):
                MODULE.rename(target)
                self.assert_errors(message, f"missing index link to {target}")
                target.rename(MODULE)

    def test_markers(self):
        MD.write_text(MD.read_text().replace("<!-- /gen -->", "", 1))
        self.assert_errors("invalid or duplicate gen:")

    def test_index_links_and_figures(self):
        (SPEC / "new").mkdir()
        (SPEC / "yaml" / "orphan.yaml").write_text("example: 1\n")
        (SPEC / "other.md").write_text("[bad](gone.md) ![bad](gone.png) [x](ct/demo.md#gone)")
        fig = SPEC / "fig" / "sub"
        fig.mkdir(parents=True)
        (fig / "a.svg").touch()
        (fig / "b.png").touch()
        self.assert_errors("new/README.md:1: missing README", "link to docs/spec/new",
                           "link to docs/spec/other.md", "link to docs/spec/yaml/orphan.yaml",
                           "gone.md", "gone.png", "missing anchor", "counterpart a.png",
                           "counterpart b.svg", "unreferenced PNG")

    def test_markdown(self):
        MD.write_text(MD.read_text() + "\n## 1. 锁 `A_B`！\n## 1. 锁 A_B\n"
                      "[first](#1-锁-a_b) [second](#1-锁-a_b-1)\n"
                      "\n~~~\n[ignored](absent.md) DEMO_BAD\n~~~\n\n    [ignored](absent.md)\n")
        self.assertEqual(check_docs.check(), [])

    def test_rules(self):
        original = MD.read_text()
        for before, after, error in [
            (RULE, RULE.replace("DEMO_REQ", "BAD_REQ"), "wrong rule prefix"),
            (RULE, RULE.replace("：", ":"), "malformed rule"),
            (RULE, RULE + "\n" + RULE, "duplicate rule"),
            (ROW, "", "missing verification row"),
            (ROW, ROW + "\n" + ROW, "duplicate verification row"),
            (ROW, ROW.replace("断言", "unknown"), "unknown check method"),
            (RULE, RULE + " DEMO_UNKNOWN", "undefined rule DEMO_UNKNOWN"),
            (RULE, RULE + " CFG_UNKNOWN", "undefined rule CFG_UNKNOWN"),
            ("验证对应表", "other", "missing verification row"),
        ]:
            with self.subTest(error=error):
                MD.write_text(original.replace(before, after))
                self.assert_errors(error)
