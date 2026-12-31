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
from comb_paths import allowed, is_static, leaves, matches
from gen_spec import Netlist, load_specs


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


def macro_names(files):
    """Cells of the SRAM Liberty files. Their outputs come from registers in the macro."""
    return {name for file in files
            for name in re.findall(r'^\s*cell\s*\(\s*"?(\w+)', Path(file).read_text(), re.M)}


def read_design(module, out, liberty, srams=()):
    # Elaborate Liberty functions, including the IQ/IQN relation, using Yosys.
    # Flatten aliases, but do not optimize gates, perform techmap or sweep input
    # paths. Primitive names below are Yosys IR, independent of cell names.
    mapped = out / "mapped.v"
    for filename in (mapped, liberty, *srams):
        if not filename.is_file():
            raise ValueError(f"missing file {filename}")
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", module):
        raise ValueError(f"invalid module {module!r}")
    with TemporaryDirectory(dir=out) as tmp:
        dest = Path(tmp) / "net.json"
        commands = [
            f'read_liberty -ignore_miss_func "{liberty}"',
            *(f'read_liberty -lib "{file}"' for file in srams),
            f'read_verilog "{mapped}"',
            f'hierarchy -check -top {module}',
            'flatten -noscopeinfo',
            f'write_json "{dest}"',
        ]
        result = subprocess.run(["yosys", "-Q", "-q", "-p", "; ".join(commands)],
                                capture_output=True, text=True, timeout=300)
        if result.returncode:
            raise ValueError(result.stderr.strip() or result.stdout.strip() or "Yosys failed")
        return json.loads(dest.read_text())["modules"][module]


def combinational_fanin(spec, net, params, macros=frozenset()):
    """Check same-cycle input leaves of each comb output against its from list."""
    inputs = {p["name"]: p for p in spec["ports"] if p["dir"] == "in"}
    spec_path = next(Path("docs/spec").glob(f"*/yaml/{spec['module']}.yaml"), None)
    if spec_path is None:
        raise ValueError(f"missing YAML for {spec['module']}")
    spec_errors = []
    _, all_types, all_modules = load_specs(spec_errors)
    if spec_errors:
        raise ValueError(spec_errors[0])
    spec_net = Netlist(spec_path, spec, all_types,
                       {item["module"]: item for item in all_modules.values()}, [])
    input_bits = {}
    input_paths = {}
    drivers = defaultdict(list)
    for name, port in net["ports"].items():
        if port["direction"] == "input":
            for index, bit in enumerate(port["bits"]):
                input_bits[bit] = (name, index)
                drivers[bit].append(("input", name, index, ()))
    for port in spec["ports"]:
        if port["dir"] != "in":
            continue
        for path, lsb, width in leaves(spec_net, port, params):
            for index in range(lsb, lsb + width):
                input_paths[port["name"], index] = path
    for cell in net["cells"].values():
        pins = cell["connections"]
        directions = cell["port_directions"]
        cell_inputs = tuple(bit for pin in sorted(pins)
                            if directions[pin] == "input" for bit in pins[pin])
        for pin, bits in pins.items():
            if directions[pin] == "output":
                for bit in bits:
                    drivers[bit].append((cell["type"], "", 0, cell_inputs))

    visiting = set()

    @cache
    def fanin(bit):
        if bit in ("0", "1"):
            return set()
        if bit in input_bits:
            return {input_bits[bit]}
        if bit in visiting:
            raise ValueError(f"combinational loop at net {bit}")
        if bit not in drivers:
            raise ValueError(f"net {bit} has no driver")
        if len(drivers[bit]) != 1:
            raise ValueError(f"net {bit} has {len(drivers[bit])} drivers")
        kind, _, _, sources = drivers[bit][0]
        upper = kind.upper()
        if any(tag in upper for tag in ("LATCH", "DLATCH")):
            raise ValueError(f"latch driver {kind} at net {bit}")
        if "DFF" in upper or kind in macros:
            return set()
        visiting.add(bit)
        result = set()
        for source in sources:
            result |= fanin(source)
        visiting.remove(bit)
        return result

    for port in spec["ports"]:
        if port.get("timing") != "comb":
            continue
        actual = net["ports"].get(port["name"])
        if not actual:
            continue
        parts = list(leaves(spec_net, port, params))
        for path, lsb, width in parts:
            sources = allowed(port, path)
            for index in range(lsb, min(lsb + width, len(actual["bits"]))):
                try:
                    found = fanin(actual["bits"][index])
                except ValueError as exc:
                    raise ValueError(f"{port['name']}[{index}] {exc}") from exc
                extra = []
                for name, source_index in sorted(found):
                    source = inputs.get(name)
                    if name == "clk" or source is not None and is_static(source):
                        continue
                    path = input_paths.get((name, source_index), ())
                    if not matches(sources, name, path):
                        suffix = ".".join(path)
                        extra.append(f"{name}{'.' + suffix if suffix else ''}[{source_index}]")
                if extra:
                    errors = ", ".join(extra)
                    return f"{port['name']}[{index}] combinational path from {errors}"
    return None


def bit_checker(net, macros=frozenset(), static=frozenset()):
    drivers = defaultdict(list)
    for name, port in net["ports"].items():
        if port["direction"] == "input":
            for i, bit in enumerate(port["bits"]):
                kind = "static input" if name in static else "input"
                drivers[bit].append((f"{kind} {name}[{i}]", ()))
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
        # None for a registered source or a static input behind gates.
        # Reject unknown or ambiguous cones.
        if bit in ("0", "1"):
            return int(bit)
        if bit in visiting:
            raise ValueError(f"combinational loop at net {bit}")
        if len(drivers[bit]) != 1:
            raise ValueError(f"net {bit} has {len(drivers[bit])} drivers")
        kind, inputs = drivers[bit][0]
        if kind in ("$_DFF_P_", "$_DFF_N_") or kind in macros:
            return None
        if kind.startswith("static input ") and not direct:
            return None
        if kind.startswith(("input ", "static input ")):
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


def check(spec, net, rule, macros=frozenset()):
    trace = bit_checker(net, macros, {p["name"] for p in spec["ports"] if is_static(p)})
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
    comb_error = combinational_fanin(spec, net, values, macros)
    if comb_error:
        errors.append(comb_error)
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
        srams = [Path(file) for file in os.environ.get("SRAM_LIBERTY", "").split()]
        net = read_design(module, Path(os.environ["OUT"]), Path(os.environ["LIBERTY"]), srams)
        check(spec, net, rule, macro_names(srams))
    except (OSError, KeyError, ValueError, yaml.YAMLError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"{rule} {exc}")


if __name__ == "__main__":
    main()
