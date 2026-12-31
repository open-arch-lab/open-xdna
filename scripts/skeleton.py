"""Write the files that a new verification environment of MODULE starts from.

usage: python -B scripts/skeleton.py {sim,judged,formal,empty} ...

Everything that follows from the spec is filled in: the port connections, the test, the
tasks and the assertion of the reset values. The rest is marked TODO and is written by
hand: the reference model, the environment rules, the stimulus, the coverage conditions
and the assertions. The simulation also needs plan.yaml, see scripts/testplan.py. Existing
files are never changed.

"judged" writes tb/<module>/sim in the short form for a module whose reference model has been
checked against the spec before: the model alone judges the outputs, see run_model() in
tb/lib/sim/testflow.py. There are no assertions, no plan and no values derived by hand.

"empty" writes build/<module>/empty/<module>.sv, the module with its ports and constant
outputs. It serves as RTL for make lint while the RTL does not exist.

The parts that all environments share are in tb/lib/sim (testflow.py, ports.py,
oxd_sva_pkg.sv) and in tb/lib/formal (sbyflow.py).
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

import {m.name}_part1
import {m.name}_part2
import testflow
from {m.name}_env import Environment
from {m.name}_model import Model
from {m.name}_stimulus import random_trace, violations

PARTS = ({m.name}_part1, {m.name}_part2)

# The rules that a mismatch of each output points to, separated by spaces.
RULES = {{
{rules}}}


@cocotb.test()
async def test_{m.name}(dut):
    await testflow.run_plan(dut, Model, RULES, PARTS, random_trace, violations, Environment)
'''


def judged_test(m):
    text = test(m)
    text = text.replace(f"import {m.name}_part1\nimport {m.name}_part2\nimport testflow\n",
                        f"import {m.name}_cases as CASES\nimport testflow\n")
    text = text.replace(f"from {m.name}_stimulus import random_trace, violations\n\nPARTS = ({m.name}_part1, {m.name}_part2)\n", "")
    return text.replace("testflow.run_plan(dut, Model, RULES, PARTS, random_trace, violations, Environment)",
                        "testflow.run_model(dut, Model, RULES, CASES, Environment)")


def judged_environment(m):
    text = environment(m).replace("    DEFINED_AFTER = ()      # rules after which the spec still defines every output\n\n", "")
    return text.replace("""        Called once per cycle, in order. outputs are the actual outputs of this cycle. After a
        broken rule that is not in DEFINED_AFTER, the next call is for a cycle in which every
        reset is active.
""", """        Called once per cycle, in order. outputs are the actual outputs of this cycle.
""")


def cases(m):
    points = "".join(f"    # {name}: {text}\n" for name, (_, _, text) in m.points.items())
    return f'''"""Stimulus and coverage of {m.name}. The reference model judges every cycle.

One cycle is a dictionary with the values of all inputs. ports.idle(name=value, ...) gives
all other inputs 0, ports.noise(rng, name=value, ...) gives them random values. ports.names
has the values of the enumerators. A trace is a list of cycles or a generator, which gets the
actual outputs of each cycle from its yield. ports.now() gives the outputs after the last
clock edge, for inputs that depend on them in the same cycle.
"""

import random

# What has to happen, named after the test points of the spec, with a suffix of your own where
# one of them stands for several situations: {{"NAME_1_HELD": "what the ports show"}}
POINTS = {{
    # TODO: at least one for each of these
{points}}}

# Test points that make no sense for this module: {{"NAME_2": "reason"}}
EXCLUDED = {{}}


def reset(ports, rng, cycles=1):
    """Reset cycles in which all other inputs are random."""
    return [ports.noise(rng, **{{name: 0 for name in ports.resets}}) for _ in range(cycles)]


def random_trace(ports, rng):
    """At least 5000 cycles that keep all environment rules and mix everything."""
    return reset(ports, rng)    # TODO


def directed(ports):
    """Return [(label, trace), ...] for points that random_trace does not reach reliably."""
    return [("reset", reset(ports, random.Random(1)) + [ports.idle()] * 4)]     # TODO


def sample(cycles, hit):
    """Call hit(name) for every point that the cycles of one trace meet.

    A cycle is {{"label": str, "index": int, "in": inputs, "out": actual outputs}}.
    """
    # TODO
'''


def environment(m):
    rules = "".join(f"        #   {rule}\n" for rule in m.rules if "_ENV_" in rule)
    return f'''"""Environment rules of {m.name} for the stimulus, written from the spec."""


class Environment:
    DEFINED_AFTER = ()      # rules after which the spec still defines every output

    def __init__(self, ports):
        self.ports = ports

    def check(self, inputs, outputs):
        """Return the names of the rules that the inputs of this cycle break.

        Called once per cycle, in order. outputs are the actual outputs of this cycle. After a
        broken rule that is not in DEFINED_AFTER, the next call is for a cycle in which every
        reset is active.
        """
        broken = set()
        # TODO: these rules, and what this module needs to remember for them:
{rules}        return broken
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
        """Return the expected outputs of this cycle. Leave out the undefined ones.

        This may be called several times per cycle, so it changes no state.
        """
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
    return f'''"""Stimulus for {m.name} that both parts of the plan use, and what mixes everything.

One list entry holds the values of all inputs in one cycle.

ports.idle(name=value, ...) gives all other inputs 0, ports.noise(rng, name=value, ...)
gives them random values. ports.names has the values of the enumerators. In a generator,
ports.now() gives the outputs after the last clock edge, for inputs that depend on them.
"""

import random


def reset(ports, rng, cycles=1):
    """Reset cycles in which all other inputs are random."""
    return [ports.noise(rng, **{{name: 0 for name in ports.resets}}) for _ in range(cycles)]


def random_trace(ports, rng):
    """Return at least 5000 cycles that keep all environment rules."""
    return reset(ports, rng)    # TODO


def violations(ports):
    """Return {{rule: [inputs, ...]}}. Each trace starts with a reset and breaks only this rule.

    After the broken rule no output is compared until the next reset, see DEFINED_AFTER in
    {m.name}_env.py.
    For a rule that no stimulus can break, give the reason as a string.
    """
    rng = random.Random(2)
    return {{
{env}    }}
'''


def part(number):
    """The file of one part of the plan."""
    def text(m):
        return f'''"""Part {number} of the plan of {m.name}: directed stimulus and coverage.

"python -B scripts/testplan.py list {number}" prints the points of this part.
"""

import random

from {m.name}_stimulus import reset


def directed(ports):
    """Return [(label, trace), ...]. Each trace starts with a reset.

    A cycle is the inputs, or (inputs, {{output: value}}) with values derived by hand from the
    spec. Every point needs a trace with such values where an error would show. A trace may
    be a generator, which gets the outputs of each cycle from its yield.
    """
    rng = random.Random({number})
    # TODO: every point of this part
    return [("reset", reset(ports, rng) + [ports.idle()] * 4)]


def sample(cycles, hit):
    """Call hit(name) for every point that the cycles of one directed trace meet.

    A cycle is {{"label": str, "index": int, "in": inputs, "out": actual outputs}}.
    """
    # TODO


def random_trace(ports, rng):
    """Return cycles that mix the situations of this part and keep all environment rules."""
    return reset(ports, rng)    # TODO
'''
    return text


def empty(m):
    lines = "".join(f"    assign {p['name']} = {p.get('reset') or chr(39) + '0'};\n"
                    for p in m.ports if p["dir"] == "out")
    return ("/* verilator lint_off UNUSEDSIGNAL */\n/* verilator lint_off UNUSEDPARAM */\n" + m.stub().rstrip() + "\n\n"
            + lines
            + "endmodule\n/* verilator lint_on UNUSEDPARAM */\n/* verilator lint_on UNUSEDSIGNAL */\n")


def rule_table(m):
    return "| 规则 | 检查 |\n|---|---|\n" + "".join(f"| `{rule}` | TODO |\n" for rule in m.rules)


def sim_readme(m):
    return f"""# `{m.name}` 仿真验证环境

逐拍比较参考模型和端口，另有只引用端口的断言。运行：

```sh
make sim MODULE={m.name} SEEDS=20
make dry MODULE={m.name}
make plan MODULE={m.name}
```

## 文件

- `{m.name}_model.py`：按 spec 写的参考模型。
- `{m.name}_env.py`：环境假设，逐拍检查激励。
- `plan.yaml`：验证清单，列出要覆盖的情形，名字以 spec 验证对应表的情形编号开头；格式见 `scripts/testplan.py`。
- `{m.name}_part1.py`、`{m.name}_part2.py`：清单中第一批和第二批情形的定向激励、手工推出的期望值、覆盖条件和随机激励。
- `{m.name}_stimulus.py`：两份共用的激励函数、混合全部情形的随机激励和违反环境假设的激励。
- `{m.name}_sva.sv`：端口断言和环境假设的监视。
- `{m.name}_tb.sv`、`test_{m.name}.py`：端口连线和测试入口。

## 规则与检查

{rule_table(m)}"""


def judged_readme(m):
    return f"""# `{m.name}` 仿真验证环境

参考模型逐拍判断全部有定义的输出。运行：

```sh
make sim MODULE={m.name} SEEDS=20
make dry MODULE={m.name}
```

## 文件

- `{m.name}_model.py`：参考模型。
- `{m.name}_env.py`：环境假设，逐拍检查激励是否合法。
- `{m.name}_cases.py`：要出现的情形和它们的判断条件、随机激励，以及随机激励不容易碰到的定向激励。情形的名字以 spec 验证对应表的情形编号开头。
- `{m.name}_tb.sv`、`test_{m.name}.py`：端口连线和测试入口。

## 激励

TODO：随机激励混合了什么，哪些情形由定向激励产生，哪些没有覆盖。
"""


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


def formal_readme(m):
    return f"""# `{m.name}` 形式验证环境

运行：

```sh
make formal MODULE={m.name}
make points MODULE={m.name} SIDE=formal
```

## 文件

- `checks.sv`：只引用端口的参考模型、断言、环境假设和覆盖点。
- `tasks.py`、`run.sby`：任务表，以及由任务表展开的 SBY 配置。

## 规则与检查

写明每条规则是无界证明还是有界检查，有界的写出深度。

{rule_table(m)}"""


FILES = {
    "sim": {"{m}_tb.sv": testbench, "{m}_sva.sv": assertions, "test_{m}.py": test, "{m}_model.py": model, "{m}_env.py": environment,
            "{m}_stimulus.py": stimulus, "{m}_part1.py": part(1), "{m}_part2.py": part(2),
            "README.md": sim_readme},
    "judged": {"{m}_tb.sv": testbench, "test_{m}.py": judged_test, "{m}_model.py": model, "{m}_env.py": judged_environment,
               "{m}_cases.py": cases, "README.md": judged_readme},
    "formal": {"checks.sv": checks, "tasks.py": tasks, "run.sby": sby, "README.md": formal_readme},
    "empty": {"{m}.sv": empty},
}


def main():
    module = Module(os.environ["MODULE"])
    kinds = sys.argv[1:]
    if not kinds or set(kinds) - set(FILES):
        sys.exit(__doc__)
    for kind in kinds:
        for name, write in FILES[kind].items():
            folder = (Path("build", module.name, kind) if kind == "empty" else
                      Path("tb", module.name, {"judged": "sim"}.get(kind, kind)))
            path = folder / name.format(m=module.name)
            if path.exists():
                print(f"kept    {path}")
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(write(module))
            print(f"created {path}")


if __name__ == "__main__":
    main()
