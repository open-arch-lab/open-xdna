"""Check the combinational fan-in of every mapped output bit against the spec."""

import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml


def parameter_values(spec):
    """Return integer parameter values from YAML defaults and PARAMS."""
    values = {p["name"]: p["default"] for p in spec.get("parameters", [])}
    for item in os.environ.get("PARAMS", "").split():
        if "=" not in item:
            raise ValueError(f"invalid PARAMS item {item!r}")
        name, text = item.split("=", 1)
        if name not in values or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
            raise ValueError(f"unknown parameter {name!r}")
        try:
            values[name] = int(text, 0)
        except ValueError as exc:
            raise ValueError(f"parameter {name!r} is not an integer") from exc
    if not all(isinstance(value, int) and not isinstance(value, bool)
               for value in values.values()):
        raise ValueError("width parameters must have integer defaults")
    return values


def dimension(value, parameters, label):
    """Resolve an integer dimension or a single parameter name."""
    if isinstance(value, int) and not isinstance(value, bool):
        result = value
    elif isinstance(value, str) and value in parameters:
        result = parameters[value]
    else:
        raise ValueError(f"invalid {label} {value!r}")
    if result <= 0:
        raise ValueError(f"{label} must be positive, got {result}")
    return result


def read_design(module, out, liberty):
    # Elaborate Liberty functions, including the IQ/IQN relation, using Yosys.
    # Flatten aliases, but do not optimize gates, perform techmap or sweep input
    # paths. Primitive names below are Yosys IR, independent of cell names.
    mapped = out / "mapped.v"
    for filename in (mapped, liberty):
        if not filename.is_file():
            raise ValueError(f"missing file {filename}")
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", module):
        raise ValueError(f"invalid module {module!r}")
    with TemporaryDirectory(dir=out) as tmp:
        dest = Path(tmp) / "net.json"
        commands = [
            f'read_liberty -ignore_miss_func "{liberty}"',
            f'read_verilog "{mapped}"',
            f'hierarchy -check -top {module}',
            'flatten -noscopeinfo',
            f'write_json "{dest}"',
        ]
        result = subprocess.run(["yosys", "-Q", "-q", "-p", "; ".join(commands)],
                                capture_output=True, text=True, timeout=45)
        if result.returncode:
            raise ValueError(result.stderr.strip() or result.stdout.strip() or "Yosys failed")
        return json.loads(dest.read_text())["modules"][module]


def bit_checker(net):
    drivers = defaultdict(list)
    for name, port in net["ports"].items():
        if port["direction"] == "input":
            for i, bit in enumerate(port["bits"]):
                drivers[bit].append((f"input {name}[{i}]", ()))
    for cell in net["cells"].values():
        pins = cell["connections"]
        directions = cell["port_directions"]
        inputs = tuple(b for pin in sorted(pins) if directions[pin] == "input" for b in pins[pin])
        for pin, bits in pins.items():
            if directions[pin] == "output":
                for bit in bits:
                    drivers[bit].append((cell["type"], inputs))

    visiting = set()

    @cache
    def trace(bit, direct):
        # Return a constant value for a tie (possibly through inversion),
        # None for a registered source. Reject unknown or ambiguous cones.
        if bit in ("0", "1"):
            return int(bit)
        if bit in visiting:
            raise ValueError(f"combinational loop at net {bit}")
        if len(drivers[bit]) != 1:
            raise ValueError(f"net {bit} has {len(drivers[bit])} drivers")
        kind, inputs = drivers[bit][0]
        if kind in ("$_DFF_P_", "$_DFF_N_"):
            return None
        if kind.startswith("input "):
            raise ValueError(f"combinational path from {kind}")
        visiting.add(bit)
        try:
            if kind in ("$_NOT_", "$_BUF_"):
                value = trace(inputs[0], direct)
                return value if value is None else value ^ int(kind == "$_NOT_")
            if kind not in ("$_AND_", "$_OR_", "$_XOR_", "$_MUX_"):
                raise ValueError(f"unsupported driver {kind} at net {bit}")
            values = [trace(source, False) for source in inputs]
            if direct:
                raise ValueError(f"combinational gate {kind} in registered output path")
            if None in values:
                return None
            # A fully tied combinational cone must also match the reset bit.
            if kind == "$_AND_":
                return values[0] & values[1]
            if kind == "$_OR_":
                return values[0] | values[1]
            if kind == "$_XOR_":
                return values[0] ^ values[1]
            return values[values[2]]
        finally:
            visiting.remove(bit)

    return trace


def check(spec, net, rule):
    trace = bit_checker(net)
    values = parameter_values(spec)
    expected = {p["name"]: p for p in spec["ports"]}
    count = 0
    errors = []
    for name in sorted(expected.keys() | net["ports"].keys()):
        port = expected.get(name)
        actual = net["ports"].get(name)
        if not actual or not port:
            errors.append(f"{name}[0] missing from {'netlist' if not actual else 'YAML'}")
            continue
        direction = {"in": "input", "out": "output"}[port["dir"]]
        if actual["direction"] != direction:
            errors.append(f"{name}[0] expected {direction}")
            continue
        size = len(actual["bits"])
        # A type port has no scalar-width contract in the YAML. Keep its
        # historical behavior and skip width checking entirely.
        if "type" not in port:
            width = dimension(port.get("width"), values, f"{name} width")
            array = dimension(port.get("array", 1), values, f"{name} array")
            if width * array != size:
                errors.append(f"{name}[{min(size, width * array)}] width {size}, expected {width * array}")
        if direction != "output":
            continue
        for i, bit in enumerate(actual["bits"]):
            label = f"{name}[{i}]"
            count += 1
            if port.get("timing") == "comb":
                continue
            try:
                if port.get("timing") not in ("reg", "comb_from_reg"):
                    raise ValueError("missing or invalid timing")
                const = trace(bit, port["timing"] == "reg")
                if const is not None:
                    print(f"{rule} {label} constant {const}")
                    reset = port.get("reset")
                    if not isinstance(reset, int):
                        raise ValueError("constant without integer reset")
                    if const != (reset >> i) & 1:
                        raise ValueError(f"constant {const} differs from reset bit {(reset >> i) & 1}")
            except ValueError as exc:
                errors.append(f"{label} {exc}")
    if not count:
        errors.append("no output bits checked")
    if errors:
        raise ValueError(("\n" + rule + " ").join(errors))
    print(f"{rule} PASS {spec['module']} ({count} output bits)")


def main():
    rule = "REG_OUT"
    try:
        module = os.environ["MODULE"]
        files = list(Path("docs/spec").glob(f"*/yaml/{module}.yaml"))
        if len(files) != 1:
            raise ValueError(f"expected one YAML for {module}, found {len(files)}")
        spec = yaml.safe_load(files[0].read_text())
        rule = spec["rule_prefix"] + "_REG_OUT"
        if spec["module"] != module:
            raise ValueError("module name mismatch")
        net = read_design(module, Path(os.environ["OUT"]), Path(os.environ["LIBERTY"]))
        check(spec, net, rule)
    except (OSError, KeyError, ValueError, yaml.YAMLError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"{rule} {exc}")


if __name__ == "__main__":
    main()
