"""Write the files that a new verification environment of MODULE starts from.

usage: python -B scripts/skeleton.py {sim,formal} ...

Everything that follows from the spec is filled in: the port connections, the test, the
list of test points, the tasks and the assertion of the reset values. The rest is marked
TODO and is written by hand: the reference model, the stimulus, the coverage conditions,
the assertions and the stand-in with its faults. Existing files are never changed.

The parts that all environments share are in tb/lib/sim (testflow.py, ports.py,
oxd_sva_pkg.sv, faults.py) and in tb/lib/formal (sbyflow.py, faults.py).
"""

import os
import re
import sys
from pathlib import Path

import gen_spec
from testpoints import testpoints

os.chdir(Path(__file__).resolve().parents[1])
NEWLINE = "\n" + 16 * " "
VALID = re.compile(r"随 `\w+`(?: 或 `\w+`)* 有效")


class Module:
    def __init__(self, name):
        errors = []
        self.packages, self.types, modules = gen_spec.load_specs(errors)
        if errors:
            sys.exit("\n".join(errors))
        self.name = name
        self.data = next(d for p, d in modules.items() if p.stem == name)
        self.ports = self.data["ports"]
        self.clock = self.data.get("clock")
        self.resets = [p["name"] for p in self.ports if p["dir"] == "in"
                       and (p["name"] == self.data.get("reset") or p["name"].endswith("rst_n"))]
        self.params = self.data.get("parameters", [])
        self.points = testpoints(name)
        self.rules = list(dict.fromkeys(rule for rule, _, _ in self.points.values()))

    def stub(self):
        """The module header up to the end of the parameter checks."""
        return gen_spec.stub(self.data, self.packages, self.types).removesuffix("\nendmodule")

    def header(self, suffix, ports):
        """The header of a module with the same parameters and packages."""
        uses = gen_spec.used_packages(self.packages, self.types, self.ports)
        text = f"module {self.name}_{suffix}"
        if uses:
            text += " import " + ", ".join(f"{p}::*" for p in uses) + ";"
        if self.params:
            text += " #(\n" + ",\n".join(f"    parameter {p['type']} {p['name']} = {p['default']}"
                                         for p in self.params) + "\n)"
        return text + " (\n" + ",\n".join(ports) + "\n);\n"

    def inputs(self):
        """All ports as inputs, for a module that only looks at them."""
        return [f"    input {gen_spec.sv_type(p, p.get('array'))} {p['name']}" for p in self.ports]

    def parameters(self):
        return " #(" + ", ".join(f".{p['name']}({p['name']})" for p in self.params) + ")" if self.params else ""

    def reset_values(self, item, name, reset):
        """Conditions for the reset value of a port, without fields that are not valid then."""
        fields = self.types.get(item.get("type"), {}).get("fields")
        if "array" in item:
            element = {k: v for k, v in item.items() if k != "array"}
            count = item["array"]
            if not fields:
                return [f"{name} == '0"] if not reset else [f"{name} == {{{count}{{{reset}}}}}"]
            if not isinstance(count, int):
                count = next(p["default"] for p in self.params if p["name"] == count)
            return [c for i in range(count) for c in self.reset_values(element, f"{name}[{i}]", reset)]
        if not fields or reset:
            return [f"{name} == {reset or chr(39) + '0'}"]
        return [c for f in fields if not VALID.search(f["desc"])
                for c in self.reset_values(f, f"{name}.{f['name']}", 0)]

    def reset_conditions(self):
        return [c for p in self.ports if p["dir"] == "out" and p.get("timing") != "comb"
                and not VALID.search(p["desc"]) and "reset" in p
                for c in self.reset_values(p, p["name"], p["reset"])]


def testbench(m):
    ports, connections = [], []
    if not m.clock:
        ports.append("    input logic clk")
    for p in m.ports:
        size = f"$bits({p['type']})" if "type" in p else p["width"]
        if "array" in p:
            size = f"{p['array']}*{size}"
        width = "" if size == 1 else f" [{size - 1}:0]" if isinstance(size, int) else f" [{size}-1:0]"
        ports.append(f"    {'input' if p['dir'] == 'in' else 'output'} logic{width} {p['name']}")
        enum = p["dir"] == "in" and "array" not in p and m.types.get(p.get("type"), {}).get("kind") == "enum"
        connections.append(f"        .{p['name']}({p['type'] + chr(39) if enum else ''}"
                           f"{'(' if enum else ''}{p['name']}{')' if enum else ''})")
    extra = ""
    if not m.clock:
        extra = f"\n    {m.name}_sva{m.parameters()} sva (.*);\n"
    return (f"// Connects {m.name} to plain vectors with the names of its ports.\n"
            + m.header("tb", ports) + f"    {m.name}{m.parameters()} dut (\n" + ",\n".join(connections)
            + "\n    );\n" + extra + "endmodule\n")


def assertions(m):
    ports = m.inputs() if m.clock else ["    input logic clk", *m.inputs()]
    reset = " && ".join(f"!{r}" for r in m.resets) or "1'b1"
    text = "// Assertions on the ports. The macros are described in tb/lib/sim/oxd_sva_pkg.sv.\n"
    text += "/* verilator lint_off UNUSEDSIGNAL */\n/* verilator lint_off UNUSEDPARAM */\n"
    text += m.header("sva", ports)
    text += f"""    bit failed = 1'b0;
    // The outputs are defined from the first reset on, until the stimulus breaks a rule.
    bit defined;
    initial defined = 1'b0;
    wire violated = 1'b0;   // TODO: an environment rule is broken in this cycle
    always @(posedge clk) begin
        if ({reset})
            defined <= 1'b1;
        else if (violated)
            defined <= 1'b0;
    end

    // TODO: `OXD_ASSERT(NAME, CONDITION, PROPERTY) for these rules, in other words than the model:
"""
    asserted = [r for r in m.rules if any(method == "断言" for rule, method, _ in m.points.values() if rule == r)]
    text += "".join(f"    //   {rule}\n" for rule in asserted)
    text += "    // TODO: `OXD_ENV(NAME, CONDITION, PROPERTY) for these rules:\n"
    text += "".join(f"    //   {rule}\n" for rule in m.rules if "_ENV_" in rule)
    text += "endmodule\n"
    if m.clock:
        text += f"\nbind {m.name} {m.name}_sva{m.parameters()} sva (.*);\n"
    return text + "/* verilator lint_on UNUSEDPARAM */\n/* verilator lint_on UNUSEDSIGNAL */\n"


def test(m):
    rules = "".join(f'    "{p["name"]}": "TODO",\n' for p in m.ports if p["dir"] == "out")
    return f'''"""Pin-level test of {m.name}. tb/lib/sim/testflow.py describes the run."""

import cocotb

import testflow
from {m.name}_coverage import EXCLUDED, POINTS, sample
from {m.name}_model import Model
from {m.name}_stimulus import directed, random_trace, violations

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {{
{rules}}}


@cocotb.test()
async def test_{m.name}(dut):
    await testflow.run(dut, Model, RULES, directed, random_trace, violations, sample, POINTS, EXCLUDED)
'''


def model(m):
    outputs = ", ".join(p["name"] for p in m.ports if p["dir"] == "out")
    return f'''"""Reference model of {m.name}, written from the spec."""


class Model:
    def __init__(self, ports):
        self.ports = ports
        self.params = ports.params
        self.defined = False    # no output is defined before the first reset

    def comb(self, inputs):
        """Return the expected outputs of this cycle. Leave out the undefined ones."""
        if not self.defined:
            return {{}}
        # TODO: {outputs}
        return {{}}

    def step(self, inputs):
        """Take the clock edge at the end of this cycle."""
        if not any(inputs[name] for name in self.ports.resets):
            self.defined = True
        # TODO
'''


def stimulus(m):
    env = "".join(f'        # "{rule}": [...],\n' for rule in m.rules if "_ENV_" in rule)
    return f'''"""Stimulus for {m.name}. One list entry holds the values of all inputs in one cycle.

ports.idle(name=value, ...) gives all other inputs 0, ports.noise(rng, name=value, ...)
gives them random values. ports.names has the values of the enumerators.
"""

import random


def reset(ports, rng, cycles=1):
    """Reset cycles in which all other inputs are random."""
    return [ports.noise(rng, **{{name: 0 for name in ports.resets}}) for _ in range(cycles)]


def directed(ports):
    """Return [(label, [inputs, ...]), ...]. Each trace starts with a reset."""
    rng = random.Random(1)
    return [
        ("reset", reset(ports, rng) + [ports.idle()] * 4),
        # TODO: every test point of {m.name}_coverage.py
    ]


def random_trace(ports, rng):
    """Return at least 5000 cycles that keep all environment rules."""
    return reset(ports, rng)    # TODO


def violations(ports):
    """Return {{rule: [inputs, ...]}}. Each trace starts with a reset and breaks only this rule.

    Outputs that the spec leaves undefined afterwards are undefined in the model as well.
    """
    rng = random.Random(2)
    return {{
{env}    }}
'''


def coverage(m):
    lines = []
    for name, (_, method, text) in m.points.items():
        lines.append(f'    # {method}：{text}\n    "{name}",\n')
    return f'''"""Cover points of {m.name}.

Every situation in the verification table of the spec has an ID. A cover point has this ID
as its name, or the ID with a suffix if a situation needs several points.
"""

POINTS = [
{"".join(lines)}]

# Situations that this module cannot meet: {{ID: reason}}. Remove them from POINTS.
EXCLUDED = {{}}


def sample(cycles, hit):
    """Call hit(name) for every point that the cycles of one directed trace meet.

    A cycle is {{"label": str, "index": int, "in": inputs, "out": actual outputs}}.
    """
    # TODO
'''


def sim_negative(m):
    rules = "".join(f"    # {rule}\n" for rule in m.rules if "_ENV_" not in rule)
    return f'''"""Check that the environment reports every fault of the stand-in."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "sim"))
from faults import check_module

# {{fault: rule}}, or {{fault: (assertion, False)}} if the assertion has to report it alone.
CASES = {{
    # TODO: at least one fault for each of these rules
{rules}}}

if __name__ == "__main__":
    check_module("{m.name}", CASES)
'''


def standin(m, text):
    lines = "".join(f"    assign {p['name']} = {p.get('reset') or chr(39) + '0'};\n"
                    for p in m.ports if p["dir"] == "out")
    return ("/* verilator lint_off UNUSEDSIGNAL */\n/* verilator lint_off UNUSEDPARAM */\n" + m.stub().rstrip() + "\n\n" + text
            + "    // TODO: the behavior of the spec. Registers get no initial value.\n" + lines
            + "endmodule\n/* verilator lint_on UNUSEDPARAM */\n/* verilator lint_on UNUSEDSIGNAL */\n")


def sim_standin(m):
    return standin(m, f"""    int fault = 0;
`ifdef {m.name.upper()}_FAULT_BANK
    initial void'($value$plusargs("fault=%d", fault));
`endif

""")


def formal_standin(m):
    return standin(m, "    // Every fault has a macro BUG_<NAME>, see negative.py.\n")


def rule_table(m):
    return "| 规则 | 检查 |\n|---|---|\n" + "".join(f"| `{rule}` | TODO |\n" for rule in m.rules)


def sim_readme(m):
    return f"""# `{m.name}` 仿真验证环境

逐拍比较参考模型和端口，另有只引用端口的断言。运行：

```sh
make sim MODULE={m.name} SEEDS=20
make check-negative MODULE={m.name}
```

## 文件

- `{m.name}_model.py`：按 spec 写的参考模型。
- `{m.name}_stimulus.py`：定向激励、随机激励和违反环境假设的激励。
- `{m.name}_coverage.py`：覆盖点，名字以 spec 验证对应表的情形编号开头。
- `{m.name}_sva.sv`：端口断言和环境假设的监视。
- `{m.name}_tb.sv`、`test_{m.name}.py`：端口连线和测试入口。
- `standin/{m.name}.sv`、`negative.py`：带植入错误的替身，以及它们应当触发的规则。

## 规则与检查

{rule_table(m)}"""


def checks(m):
    rst = next((r for r in m.rules if r.endswith("_RST")), f"{m.data['rule_prefix']}_RST")
    text = "// Reference model and assertions on the ports.\n/* verilator lint_off UNUSEDSIGNAL */\n"
    ports = m.inputs()
    text += m.header("checks", ports)
    conditions = m.reset_conditions()
    if m.clock:
        reset = " && ".join(f"!{r}" for r in m.resets) or "1'b1"
        text += f"""    // 1 after the first cycle in which every reset is active.
    logic defined;
    oxd_formal_reset_history reset_history (
        .clk({m.clock}), .rst_n({" || ".join(m.resets) or "1'b0"}), .defined_o(defined)
    );
"""
        if conditions:
            text += f"""
    // Outputs that come from registers have their reset values after such a cycle.
    logic reset_q = 1'b0;
    always @(posedge {m.clock}) begin
        reset_q <= {reset};
        if (reset_q)
            {rst}_PORTS: assert (
                {(" &&" + NEWLINE).join(conditions)});
    end
"""
    text += f"\n    // TODO: assertions, each with a name that starts with its rule:\n"
    text += "".join(f"    //   {rule}\n" for rule in m.rules if "_ENV_" not in rule)
    text += "    // TODO: assumptions:\n"
    text += "".join(f"    //   {rule}\n" for rule in m.rules if "_ENV_" in rule)
    text += "    // TODO: cover statements, each with a name that starts with its test point.\n"
    text += "    // A test point that this module cannot meet needs a comment // NOT_COVERED ID: reason\n"
    text += "".join(f"    //   {name}  {text_}\n" for name, (_, _, text_) in m.points.items())
    return (text + f"endmodule\n\nbind {m.name} {m.name}_checks{m.parameters()} checks (.*);\n"
            "/* verilator lint_on UNUSEDSIGNAL */\n")


def tasks(m):
    rst = next((r for r in m.rules if r.endswith("_RST")), f"{m.data['rule_prefix']}_RST")
    first = f'    "reset": ["{rst}_PORTS"],\n' if m.clock and m.reset_conditions() else ""
    return f'''"""Tasks of run.sby. tb/lib/formal/sbyflow.py describes the tables."""

PROOFS = {{
{first}    # TODO
}}

BOUNDED = {{}}

COVERS = {{
    # TODO: "cover_reset": (12, ["{next(iter(m.points), "RULE_1")}*"]),
}}

DEFINES = {{}}
'''


def sby(m):
    def block(name):
        task = "" if name == "tasks" else "task, "
        if name == "script":
            task += '"@PARAMS@ @DEFINES@ @SOURCES@ reset_history.sv checks.sv", '
        guard = "" if name == "tasks" else "if task:\n    "
        return ("--pycode-begin--\nimport sys\nsys.path.insert(0, \"tb/lib/formal\")\nimport sbyflow\n"
                f"{guard}sbyflow.{name}(\"{m.name}\", {task}output)\n--pycode-end--\n")
    return f"""[tasks]
{block("tasks")}
[options]
{block("options")}
[engines]
{block("engines")}
[script]
{block("script")}
[files]
@FILES@
tb/lib/formal/reset_history.sv
tb/{m.name}/formal/checks.sv
"""


def formal_negative(m):
    files = [str(gen_spec.package_path(source, name)) for source, (name, _) in m.packages.items()
             if name in gen_spec.used_packages(m.packages, m.types, m.ports)]
    rules = "".join(f"    # {rule}\n" for rule in m.rules if "_ENV_" not in rule)
    return f'''"""Check that every fault of the stand-in gives a counterexample for its assertion."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "formal"))
from faults import run_faults

# {{name: (assertion, macro)}}, or {{name: (assertion, macro, parameters, no assumptions)}}
MUTANTS = {{
    # TODO: at least one fault for each of these rules
{rules}}}

if __name__ == "__main__":
    sys.exit(not run_faults("{m.name}", MUTANTS, "build/{m.name}/negative_formal",
                            public_files={files}))
'''


def formal_readme(m):
    return f"""# `{m.name}` 形式验证环境

运行：

```sh
make formal MODULE={m.name}
make check-negative MODULE={m.name}
```

## 文件

- `checks.sv`：只引用端口的参考模型、断言、环境假设和覆盖点。
- `tasks.py`、`run.sby`：任务表，以及由任务表展开的 SBY 配置。
- `standin/{m.name}.sv`、`negative.py`：带植入错误的替身，以及它们应当违反的断言。

## 规则与检查

写明每条规则是无界证明还是有界检查，有界的写出深度。

{rule_table(m)}"""


FILES = {
    "sim": {"{m}_tb.sv": testbench, "{m}_sva.sv": assertions, "test_{m}.py": test, "{m}_model.py": model,
            "{m}_stimulus.py": stimulus, "{m}_coverage.py": coverage, "negative.py": sim_negative,
            "standin/{m}.sv": sim_standin, "README.md": sim_readme},
    "formal": {"checks.sv": checks, "tasks.py": tasks, "run.sby": sby, "negative.py": formal_negative,
               "standin/{m}.sv": formal_standin, "README.md": formal_readme},
}


def main():
    module = Module(os.environ["MODULE"])
    kinds = sys.argv[1:]
    if not kinds or set(kinds) - set(FILES):
        sys.exit(__doc__)
    for kind in kinds:
        for name, write in FILES[kind].items():
            path = Path("tb", module.name, kind, name.format(m=module.name))
            if path.exists():
                print(f"kept    {path}")
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(write(module))
            print(f"created {path}")


if __name__ == "__main__":
    main()
