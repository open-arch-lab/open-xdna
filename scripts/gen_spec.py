#!/usr/bin/env python3
"""Validate module specs and render their Markdown and SystemVerilog views."""

import argparse
import difflib
import os
import itertools
import re
import sys
from pathlib import Path

import yaml

import comb_paths
from module_info import configs, evaluate, supported

SPEC = Path("docs/spec")
COMMON = SPEC / "yaml" / "common.yaml"
TIMING = {"reg": "寄存器输出", "comb_from_reg": "寄存器的组合", "comb": "组合输出"}


def block_dir(path):
    """Return the directory above the yaml/ directory that holds a YAML file."""
    return path.parent.parent


class Record(dict):
    """A YAML mapping with source locations for diagnostics."""


class Loader(yaml.SafeLoader):
    pass


def mapping(loader, node):
    data = Record()
    data.line = node.start_mark.line + 1
    data.lines = {}
    for key, value in node.value:
        name = loader.construct_object(key)
        if not isinstance(name, str) or name in data:
            raise yaml.MarkedYAMLError(problem=f"invalid or duplicate key {name!r}",
                                       problem_mark=key.start_mark)
        data.lines[name] = key.start_mark.line + 1
        data[name] = loader.construct_object(value)
    return data


Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)


def integer(value, minimum=0):
    return type(value) is int and value >= minimum


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", value)


class Validator:
    def __init__(self, path, errors):
        self.path = path
        self.errors = errors

    def error(self, obj, message, key=None):
        line = obj.lines.get(key, obj.line) if isinstance(obj, Record) else 1
        self.errors.append(f"{self.path}:{line}: {message}")

    def keys(self, obj, required, optional=""):
        if not isinstance(obj, dict):
            self.error(obj, "expected a mapping")
            return False
        required = set(required.split())
        for key in sorted(obj.keys() - required - set(optional.split())):
            self.error(obj, f"unknown key '{key}'", key)
        missing = sorted(k for k in required if obj.get(k) is None)
        for key in missing:
            self.error(obj, f"missing required key '{key}'", key)
        return not missing

    def items(self, obj, key, required, optional=""):
        entries = obj.get(key, [])
        if not isinstance(entries, list):
            self.error(obj, f"'{key}' must be a list", key)
            return
        seen = set()
        for entry in entries:
            if not self.keys(entry, "name " + required, optional):
                continue
            name = entry["name"]
            if not identifier(name) or name in seen:
                self.error(entry, f"invalid or duplicate name '{name}'")
                continue
            seen.add(name)
            yield entry

    def signal(self, entry, names, params=()):
        if ("width" in entry) == ("type" in entry):
            self.error(entry, "expected exactly one of 'width' and 'type'")
        if "type" in entry and str(entry["type"]) not in names:
            self.error(entry, f"unknown type '{entry['type']}'", "type")
        for key in ("width", "array"):
            if key in entry and not integer(entry[key], 1) and str(entry[key]) not in params:
                self.error(entry, f"invalid {key} or unknown parameter '{entry[key]}'", key)
        if "signed" in entry and (type(entry["signed"]) is not bool or "type" in entry):
            self.error(entry, "'signed' requires a boolean and an explicit width")

    def common(self, data, known=()):
        """Return the types of one package, dependencies first. `known` holds other packages."""
        self.keys(data, "package types")
        if not identifier(data.get("package")):
            self.error(data, "invalid package name")
        types = {}
        for item in self.items(data, "types", "kind desc", "width values fields"):
            if item["name"] in known:
                self.error(item, f"type '{item['name']}' already exists in another package")
                continue
            types[item["name"]] = item
        # Declare dependencies first, even if the YAML lists them later.
        ordered = {}
        active = set()

        def visit(name):
            if name in ordered:
                return
            item = types[name]
            if name in active:
                self.error(item, f"cyclic type reference to '{name}'")
                return
            active.add(name)
            if item["kind"] == "struct":
                self.keys(item, "name kind desc fields")
                if not item.get("fields"):
                    self.error(item, "empty struct")
                for field in self.items(item, "fields", "desc", "width type signed"):
                    self.signal(field, {*types, *known})
                    if str(field.get("type")) in types:
                        visit(field["type"])
            elif item["kind"] == "enum":
                self.keys(item, "name kind desc width values")
                width = item.get("width")
                if not integer(width, 1) or not item.get("values"):
                    self.error(item, "enum requires a positive width and values")
                seen = set()
                for val in self.items(item, "values", "value desc"):
                    n = val["value"]
                    if not integer(n) or not integer(width, 1) or n.bit_length() > width or n in seen:
                        self.error(val, f"duplicate or out-of-range enum value {n}", "value")
                    else:
                        seen.add(n)
            else:
                self.error(item, f"unknown type kind '{item['kind']}'")
            active.remove(name)
            ordered[name] = item

        for name in types:
            visit(name)
        return ordered

    def fields(self, reg, key, bits):
        used = set()
        for field in self.items(reg, key, "msb lsb desc"):
            hi, lo = field["msb"], field["lsb"]
            if not (integer(hi) and integer(lo) and lo <= hi < bits):
                self.error(field, f"{key} bits [{hi}:{lo}] out of range for {bits} bits")
                continue
            indices = set(range(lo, hi + 1))
            if used & indices:
                self.error(field, f"overlapping {key} bits in {reg['name']}")
            used.update(indices)

    def registers(self, data):
        regions = []
        for reg in self.items(data, "registers", "offset access",
                              "count stride size reset desc fields window"):
            count, stride = reg.get("count", 1), reg.get("stride", 4)
            size, base = reg.get("size", 4), reg["offset"]
            if ("count" in reg) != ("stride" in reg) or ("size" in reg and "count" in reg):
                self.error(reg, "use count and stride together, without size")
            if not integer(base) or not all(integer(v, 1) for v in (count, stride, size)):
                self.error(reg, "invalid offset, count, stride or size")
                continue
            if "window" in reg and "size" not in reg:
                self.error(reg, "window requires size")
            self.fields(reg, "fields", 32)
            self.fields(reg, "window", (size - 1).bit_length())
            for i in range(count):
                start = base + i * stride
                regions.append((start, start + size, reg))
        end, previous = 0, None
        for start, stop, reg in sorted(regions, key=lambda r: r[0]):
            if start < end:
                self.error(reg, f"address overlap at {start:#x}: {previous} and {reg['name']}")
            if stop > end:
                end, previous = stop, reg["name"]

    def module(self, data, types):
        self.keys(data, "module rule_prefix ports",
                  "clock reset parameters require registers instances nets connect open")
        name = data.get("module")
        if not identifier(name) or name != self.path.stem:
            self.error(data, "module must match the YAML filename", "module")
        if block_dir(self.path).parent != SPEC:
            self.error(data, "expected docs/spec/<block>/yaml/<module>.yaml", "module")
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", str(data.get("rule_prefix", ""))):
            self.error(data, "invalid rule_prefix", "rule_prefix")
        params = set()
        for param in self.items(data, "parameters", "type default allowed desc"):
            params.add(param["name"])
            allowed = param["allowed"]
            if (param["type"] != "int" or not isinstance(allowed, list)
                    or not all(type(v) is int for v in allowed)
                    or type(param["default"]) is not int or param["default"] not in allowed):
                self.error(param, "expected an int parameter with default in allowed")
        defaults = {p["name"]: p["default"] for p in data.get("parameters", [])}
        if not isinstance(data.get("require", []), list):
            self.error(data, "require must be a list", "require")
            data["require"] = []
        for restriction in data.get("require", []):
            try:
                if not evaluate(restriction, defaults):
                    self.error(data, f"the default parameters violate '{restriction}'", "require")
            except (SyntaxError, TypeError, ValueError, AttributeError) as exc:
                self.error(data, str(exc), "require")
        inputs = set()
        clocked = "clock" in data or "reset" in data  # a reset alone is an error below
        for port in self.items(data, "ports", "dir desc", "array type width timing reset from"):
            self.signal(port, types, params)
            if port["dir"] == "in":
                inputs.add(port["name"])
            elif port["dir"] == "out":
                timing = str(port.get("timing"))
                if timing not in TIMING or (timing != "comb" and not clocked):
                    self.error(port, f"output {port['name']} needs valid timing", "timing")
                if port.get("reset") is None and timing != "comb" and "reset" in data:
                    self.error(port, f"output {port['name']} needs reset")
            else:
                self.error(port, "dir must be in or out", "dir")
        for key in ("clock", "reset") if clocked else ():
            if key == "reset" and key not in data:
                continue  # a memory macro has no reset
            if str(data.get(key)) not in inputs:
                self.error(data, f"{key} must name an input port", key)
        comb_paths.check_ports(data, types, self.error)
        self.registers(data)


def load_specs(errors):
    """Return the packages {yaml path: (name, types)}, all types and all modules."""
    types, modules, packages = {}, {}, {}
    blocks = sorted(SPEC.glob("*/yaml/types.yaml"))
    rest = sorted(set(SPEC.rglob("*.yaml")) - {COMMON, *blocks})
    for path in [COMMON, *blocks, *rest]:
        if path.parent.name != "yaml":
            errors.append(f"{path}:1: YAML files belong in a yaml/ directory")
            continue
        try:
            data = yaml.load(path.read_text(), Loader=Loader)
        except yaml.YAMLError as exc:
            mark = getattr(exc, "problem_mark", None)
            errors.append(f"{path}:{mark.line + 1 if mark else 1}: {exc.problem}")
            continue
        except OSError as exc:
            errors.append(f"{path}:1: {exc.strerror}")
            continue
        validator = Validator(path, errors)
        if path == COMMON or path in blocks:
            if not isinstance(data, dict):
                validator.error(data, "expected a YAML mapping")
                continue
            before = len(errors)
            own = validator.common(data, types)
            types |= own
            if len(errors) == before:
                packages[path] = data["package"], own
        elif isinstance(data, dict) and ("module" in data or "rule_prefix" in data):
            before = len(errors)
            validator.module(data, types)
            if len(errors) == before:
                modules[path] = data
    names = {data["module"]: data for data in modules.values()}
    for path, data in modules.items():
        if "instances" in data:
            found, constants = [], {}
            for values in configs(data):
                net = Netlist(path, data, types, names, [], values)
                net.check()
                if not net.errors:
                    comb_paths.check_netlist(net, expand, net.error)
                for ref, (width, link) in net.constants.items():
                    if constants.setdefault(ref, width) != width:
                        net.error(link, f"the width of {ref} depends on a parameter, so only 0 can drive it")
                new = [e for e in net.errors if e not in found]
                found += new
                errors += [e + " with " + ", ".join(f"{k}={v}" for k, v in values.items()) if values else e for e in new]
    return packages, types, modules


SELECT = re.compile(r"\[(\d+)(?::(\d+))?\]|\.(\w+)")


INDEX = re.compile(r"<(\w+)([+*-]\d+)?([+-]\d+)?>")


def expand(link):
    """Yield (from, to) for every index value of a link such as {for: "i=0..3", from: "u_a[<i>].x"}."""
    names, ranges = [], []
    for part in filter(None, str(link.get("for", "")).replace(" ", "").split(",")):
        match = re.fullmatch(r"(\w+)=(\d+)\.\.(\d+)", part)
        if not match:
            raise ValueError(part)
        names.append(match[1])
        ranges.append(range(int(match[2]), int(match[3]) + 1))
    for values in itertools.product(*ranges):
        table = dict(zip(names, values))

        def value(match):
            if match[1] not in table:
                raise ValueError(match[0])
            result = table[match[1]]
            for step in filter(None, match.groups()[1:]):
                number = int(step[1:])
                result = {"+": result + number, "-": result - number, "*": result * number}[step[0]]
            return str(result)

        yield INDEX.sub(value, str(link["from"])), [INDEX.sub(value, str(r)) for r in link["to"]]


REDUCE = {"or": "|", "and": "&"}    # how a net combines all bits of the signals it uses


class Netlist:
    """Check bit by bit that an integration module connects all ports of its instances."""

    def __init__(self, path, data, types, modules, errors, values=None):
        self.data, self.types, self.modules, self.errors = data, types, modules, errors
        self.validator = Validator(path, errors)
        self.instances, self.nets, self.driven, self.constants = {}, {}, {}, {}
        self.values = {p["name"]: p["default"] for p in data.get("parameters", [])} | (values or {})

    def error(self, obj, message):
        self.validator.error(obj, message)

    def width(self, item, params=None):
        """Total width of a type, field, port or net."""
        if isinstance(item, str):
            item = self.types[item]
            if item["kind"] == "struct":
                return sum(self.width(f) for f in item["fields"])
            return item["width"]
        size = self.width(item["type"]) if "type" in item else item["width"]
        size, count = ((params or {}).get(v, v) for v in (size, item.get("array", 1)))
        return size * count

    def resolve(self, ref):
        """Return (kind, owner, port, lsb, width) of a reference such as u_a[1].req_o[2].id."""
        match = re.match(r"\w+", ref)
        if not match:
            raise ValueError(f"malformed reference '{ref}'")
        head, rest = match[0], ref[match.end():]
        params = self.values
        if head in self.nets:
            kind, owner, port = "net", head, self.nets[head]
        else:
            ports = {p["name"]: p for p in self.data["ports"]}
            if head in ports:
                kind, owner, port = "port", "", ports[head]
            else:
                match = re.match(r"(?:\[(\d+)\])?\.(\w+)", rest)
                owner = head + (f"[{match[1]}]" if match and match[1] else "")
                if not match or owner not in self.instances:
                    raise ValueError(f"unknown instance or port in '{ref}'")
                rest = rest[match.end():]
                kind = "instance"
                module, params = self.instances[owner]
                port = next((p for p in module["ports"] if p["name"] == match[2]), None)
                if port is None:
                    raise ValueError(f"module {module['module']} has no port '{match[2]}'")
        lsb, size, item = 0, self.width(port, params), dict(port)
        position = 0
        for match in SELECT.finditer(rest):
            if match.start() != position:
                break
            position = match.end()
            if match[3]:
                struct = self.types.get(item.get("type"), {})
                if "array" in item or struct.get("kind") != "struct":
                    raise ValueError(f"'{match[3]}' does not select a field in '{ref}'")
                offset = 0
                for field in reversed(struct["fields"]):
                    if field["name"] == match[3]:
                        break
                    offset += self.width(field)
                else:
                    raise ValueError(f"no field '{match[3]}' in '{ref}'")
                item, lsb, size = field, lsb + offset, self.width(field)
                continue
            high = int(match[1])
            low = int(match[2]) if match[2] else high
            element = size // params.get(item["array"], item["array"]) if "array" in item else 1
            if low > high or (high + 1) * element > size:
                raise ValueError(f"index out of range in '{ref}'")
            lsb, size = lsb + low * element, (high - low + 1) * element
            if "array" in item and not match[2]:
                item = {k: v for k, v in item.items() if k != "array"}
            else:
                item = {"width": size}
        if position != len(rest):
            raise ValueError(f"malformed reference '{ref}'")
        return kind, owner, port, lsb, size

    def connect(self, link, source, refs, mark, read):
        """Check one connection from source to refs."""
        targets = []
        for ref in refs:
            if ref.startswith("*."):
                found = [f"{name}.{ref[2:]}" for name, (module, _) in self.instances.items()
                         if any(p["name"] == ref[2:] for p in module["ports"])]
                if not found:
                    self.error(link, f"'{ref}' matches no instance")
                targets += found
            else:
                targets.append(ref)
        try:
            size = None if source.isdigit() else read(link, source)
            for ref in targets:
                kind, owner, port, lsb, width = self.resolve(ref)
                if kind == "net" or (port["dir"] == "out") != (kind == "port"):
                    raise ValueError(f"'{ref}' is not a target")
                if source.isdigit() and int(source) >> width:
                    self.error(link, f"{source} does not fit into the {width} bits of {ref}")
                if source.isdigit() and int(source):
                    self.constants[ref] = width, link
                if size not in (None, width):
                    self.error(link, f"{source} has {size} bits but {ref} has {width}")
                mark(link, self.driven, kind, owner, port, lsb, width, True)
        except ValueError as exc:
            self.error(link, str(exc))

    def check(self):
        data = self.data
        for item in self.validator.items(data, "instances", "module desc", "count params"):
            module = self.modules.get(item["module"])
            if module is None:
                self.error(item, f"unknown module '{item['module']}'")
                continue
            # A parameter that this module has too is handed down to its instances.
            params = {p["name"]: self.values.get(p["name"], p["default"]) for p in module.get("parameters", [])}
            params |= item.get("params", {})
            if len(params) > len(module.get("parameters", [])) or not supported(module, params):
                self.error(item, f"unsupported parameters of {item['module']}: {params}")
            for i in range(item.get("count", 1)):
                self.instances[item["name"] + (f"[{i}]" if "count" in item else "")] = module, params
        if self.errors:     # the widths are not known
            return
        for net in self.validator.items(data, "nets", "desc uses op", "array type width"):
            self.validator.signal(net, self.types)
            if net["op"] not in REDUCE:
                self.error(net, f"op must be one of {', '.join(REDUCE)}")
            self.nets[net["name"]] = net
        driven, used = self.driven, {}

        def mark(obj, table, kind, owner, port, lsb, size, single):
            key = kind, owner, port["name"]
            bits = ((1 << size) - 1) << lsb
            if single and table.get(key, 0) & bits:
                self.error(obj, f"{owner + '.' if owner else ''}{port['name']} is driven twice")
            table[key] = table.get(key, 0) | bits

        def read(obj, ref):
            kind, owner, port, lsb, size = self.resolve(ref)
            if kind != "net" and (port["dir"] == "in") != (kind == "port"):
                raise ValueError(f"'{ref}' is not a source")
            mark(obj, used, kind, owner, port, lsb, size, False)
            return size

        for net in self.nets.values():
            for ref in net["uses"]:
                try:
                    read(net, ref)
                except ValueError as exc:
                    self.error(net, str(exc))
        for link in data.get("connect", []):
            if self.validator.keys(link, "from to", "desc for"):
                try:
                    copies = list(expand(link))
                except (ValueError, SyntaxError) as exc:
                    self.error(link, f"invalid index range: {exc}")
                    continue
                for source, refs in copies:
                    self.connect(link, source, refs, mark, read)
        opened = {}
        for item in data.get("open", []):
            try:
                mark(data, opened, *self.resolve(item["port"]), False)
            except (ValueError, KeyError, TypeError) as exc:
                self.error(data, f"invalid open entry: {exc}")

        def full(table, key, port, params):
            return table.get(key, 0) == (1 << self.width(port, params)) - 1

        def read_once(obj, name, key, port, params):
            """Every bit is either used or listed as open."""
            here, there = used.get(key, 0), opened.get(key, 0)
            rest = (1 << self.width(port, params)) - 1 & ~(here | there)
            for bits, text in ((rest, "must be used or listed as open"), (here & there, "is used and listed as open")):
                if bits:
                    low, high = (bits & -bits).bit_length() - 1, bits.bit_length() - 1
                    self.error(obj, f"{name} {text} (bits {high}:{low} of the packed value)")

        for owner, (module, params) in self.instances.items():
            for port in module["ports"]:
                key = "instance", owner, port["name"]
                if port["dir"] == "in" and not full(driven, key, port, params):
                    self.error(data, f"input {owner}.{port['name']} is not fully driven")
                if port["dir"] == "out":
                    read_once(data, f"output {owner}.{port['name']}", key, port, params)
        for port in data["ports"]:
            key = "port", "", port["name"]
            if port["dir"] == "out" and not full(driven, key, port, self.values):
                self.error(port, f"output {port['name']} is not fully driven")
            if port["dir"] == "in":
                read_once(port, f"input {port['name']}", key, port, self.values)
        for name, net in self.nets.items():
            if ("net", name, name) not in used:
                self.error(net, f"net {name} is not used")


def code(value):
    return f"`{value}`"


def table(header, rows):
    def row(cells):
        return "| " + " | ".join(str(c).replace("|", r"\|") for c in cells) + " |"

    names = header.split()
    return "\n".join([row(names), row(["---"] * len(names)), *map(row, rows)])


def bits(hi, lo):
    return code(f"[{hi}:{lo}]" if hi != lo else f"[{lo}]")


def type_tables(types, ports):
    used = {p["type"] for p in ports if "type" in p}
    for name, item in reversed(types.items()):
        if name in used:
            used.update(f["type"] for f in item.get("fields", []) if "type" in f)
    widths, parts = {}, []
    for name, item in types.items():
        if name not in used:
            continue
        parts.append(f"**{code(name)}** — {item['desc']}")
        if item["kind"] == "enum":
            widths[name] = item["width"]
            parts.append(table("名称 值 说明", [
                (code(v["name"]), code(v["value"]), v["desc"]) for v in item["values"]]))
        else:
            rows, lo = [], 0
            for field in reversed(item["fields"]):
                width = field["width"] if "width" in field else widths[field["type"]]
                label = code(field["name"])
                if "type" in field:
                    label += f"（{code(field['type'])}）"
                signed = "（有符号）" if field.get("signed") else ""
                rows.append((label, bits(lo + width - 1, lo) + signed, field["desc"]))
                lo += width
            widths[name] = lo
            parts.append(table("字段 位 说明", reversed(rows)))
    return "\n\n".join(parts)


def register_tables(registers):
    rows, windows = [], []
    for reg in registers:
        base = reg["offset"]
        address = code(f"0x{base:X}")
        if "count" in reg:
            address = code(f"0x{base:X} + 0x{reg['stride']:X} × n") + f"（n = 0…{reg['count'] - 1}）"
        if "size" in reg:
            address += "–" + code(f"0x{base + reg['size'] - 1:X}")
        fields = [f"{code(f['name'])} {bits(f['msb'], f['lsb'])} {f['desc']}"
                  for f in reg.get("fields", [])]
        rows.append((address, code(reg["name"]), reg["access"],
                     code(reg["reset"]) if "reset" in reg else "—",
                     "<br>".join(fields) or "—", reg.get("desc", "—")))
        if "window" in reg:
            windows.append(f"**{code(reg['name'])} 地址编码**")
            windows.append(table("地址位 字段 说明", [
                (bits(f["msb"], f["lsb"]), code(f["name"]), f["desc"]) for f in reg["window"]]))
    return "\n\n".join([table("偏移 名称 访问 复位值 字段 说明", rows), *windows])


def blocks(data, types):
    params = [(code(p["name"]), code(p["type"]), code(p["default"]),
               "、".join(map(code, p["allowed"])), p["desc"]) for p in data.get("parameters", [])]
    ports = []
    for p in data["ports"]:
        width = p.get("width")
        kind = code(p.get("type", f"{width}b" if integer(width) else width))
        if "array" in p:
            kind += " × " + code(p["array"])
        out = p["dir"] == "out"
        ports.append((code(p["name"]), "出" if out else "入", kind,
                      TIMING[p["timing"]] if out else "—",
                      code(p["reset"]) if "reset" in p else "—", p["desc"]))
    return {
        "parameters": table("参数 类型 默认值 支持的值 说明", params),
        "types": type_tables(types, data["ports"]),
        "ports": table("信号 方向 类型或位宽 输出方式 复位值 说明", ports),
        "registers": register_tables(data.get("registers", [])),
        "comb": comb_table(data),
        **netlist_tables(data),
    }


def comb_table(data):
    """One row for all outputs, or fields of outputs, that depend on the same inputs."""
    rows = {}
    for port in data["ports"]:
        lists = port.get("from", {})
        if not isinstance(lists, dict):
            lists = {"": lists}
        fields = {}
        for field, sources in lists.items():
            fields.setdefault(tuple(sources), []).append(field)
        for sources, names in fields.items():
            rows.setdefault((sources, tuple(filter(None, names))), []).append(port["name"])
    if not rows:
        return ""
    return table("输出 同一拍可以依赖的输入", [
        (" 的 ".join("、".join(map(code, names)) for names in (outputs, fields) if names),
         "、".join(map(code, sources))) for (sources, fields), outputs in rows.items()])


def netlist_tables(data):
    instances = [(code(i["name"]) + (f" × {i['count']}" if "count" in i else ""), code(i["module"]),
                  "、".join(code(f"{k}={v}") for k, v in i.get("params", {}).items()) or "—",
                  i["desc"]) for i in data.get("instances", [])]
    nets = [(code(n["name"]), code(n.get("type", f"{n.get('width')}b"))
             + (f" × {n['array']}" if "array" in n else ""),
             "、".join(map(code, n["uses"])) or "—", n["desc"]) for n in data.get("nets", [])]
    links = []
    for c in data.get("connect", []):
        ranges = "，".join(re.sub(r"\s*(\w+)=(\d+)\.\.(\d+)", r"\1 = \2 到 \3", part)
                          for part in filter(None, str(c.get("for", "")).split(",")))
        names = [INDEX.sub(lambda m: m[0][1:-1], str(ref)) for ref in (c["from"], *c["to"])]
        links.append((code(names[0]), "、".join(map(code, names[1:])),
                      "；".join(filter(None, (c.get("desc", ""), ranges)))))
    unused = [(code(o["port"]), o["desc"]) for o in data.get("open", [])]
    return {
        "instances": table("实例 模块 参数 作用", instances),
        "nets": table("信号 位宽 取自 逻辑", nets),
        "connect": table("来源 去向 说明", links),
        "open": table("端口 原因", unused),
    }


def render_doc(path, data, types, errors):
    if not path.exists():
        errors.append(f"{path}:1: missing module spec")
        return ""
    text = path.read_bytes().decode()
    newline = "\r\n" if "\r\n" in text else "\n"
    tables = blocks(data, types)
    seen = set()
    parts = []
    start = None
    for i, line in enumerate(text.splitlines(keepends=True), 1):
        marker = re.fullmatch(r"<!-- gen:(\w+) -->", line.strip())
        if marker:
            name = marker[1]
            if name not in tables or name in seen or start is not None:
                errors.append(f"{path}:{i}: invalid or duplicate gen:{name} marker")
            start = i
            seen.add(name)
            parts.extend([line, newline, tables.get(name, "").replace("\n", newline), newline * 2])
        elif line.strip() == "<!-- /gen -->":
            if start is None:
                errors.append(f"{path}:{i}: unmatched /gen")
            start = None
            parts.append(line)
        elif start is None:
            parts.append(line)
    if start is not None:
        errors.append(f"{path}:{start}: missing /gen")
    for key in sorted(tables.keys() - seen):
        if not (tables[key] if key in ("types", "comb") else data.get(key)):
            continue
        errors.append(f"{path}:1: missing gen:{key} block")
    return "".join(parts)


def sv_type(item, array=None):
    high = array - 1 if isinstance(array, int) else f"{array}-1"
    packed = f" [{high}:0]" if array else ""
    if "type" in item:
        return item["type"] + packed
    width = item["width"]
    signed = " signed" if item.get("signed") else ""
    high = width - 1 if isinstance(width, int) else f"{width}-1"
    element = f"[{high}:0]" if width != 1 else ""
    return "logic" + signed + (packed or (" " if element else "")) + element


def sv_package(source, name, declarations, imports=()):
    header = f"// Generated from {source} by scripts/gen_spec.py. Do not edit."
    uses = "".join(f"    import {p}::*;\n" for p in imports)
    return f"{header}\npackage {name};\n{uses}" + "\n\n".join(declarations) + "\nendpackage\n"


def typedefs(types):
    for name, item in types.items():
        if item["kind"] == "enum":
            values = ",\n".join(f"        {v['name']} = {item['width']}'d{v['value']}"
                                 for v in item["values"])
            yield f"    typedef enum {sv_type(item)} {{\n{values}\n    }} {name};"
        else:
            fields = "\n".join(f"        {sv_type(f)} {f['name']};" for f in item["fields"])
            yield f"    typedef struct packed {{\n{fields}\n    }} {name};"


def constants(registers):
    for reg in registers:
        name = reg["name"].upper()
        values = {"OFFSET": f"'h{reg['offset']:X}"}
        for key in ("stride", "count", "size"):
            if key in reg:
                values[key.upper()] = reg[key] if key == "count" else f"'h{reg[key]:X}"
        for key, prefix in (("fields", ""), ("window", "ADDR_")):
            for field in reg.get(key, []):
                for end in ("msb", "lsb"):
                    values[f"{prefix}{field['name']}_{end}".upper()] = field[end]
        yield "\n".join(f"    localparam int unsigned {name}_{k} = {v};" for k, v in values.items())


def package_path(source, name):
    block = "common" if source == COMMON else block_dir(source).name
    return Path("rtl", block, name + ".sv")


def used_packages(packages, types, items):
    """Names of the packages that define the types used by fields or ports."""
    used, todo = set(), [i["type"] for i in items if "type" in i]
    while todo:
        name = todo.pop()
        used.add(name)
        todo += [f["type"] for f in types[name].get("fields", []) if "type" in f]
    return [name for name, own in packages.values() if used & own.keys()]


def stub(data, packages, types):
    params, ports, checks = [], [], []
    for p in data.get("parameters", []):
        name = p["name"]
        params.append(f"    parameter {p['type']} {name} = {p['default']}")
        invalid = " && ".join(f"{name} != {v}" for v in p["allowed"])
        allowed = ", ".join(map(str, p["allowed"]))
        checks.extend([f"    if ({invalid}) begin : gen_invalid_{name.lower()}",
                       f'        $fatal(1, "{name} must be one of {allowed}");', "    end"])
    for i, restriction in enumerate(data.get("require", [])):
        checks.extend([f"    if (!({restriction})) begin : gen_invalid_set_{i}",
                       f'        $fatal(1, "parameters must satisfy {restriction}");', "    end"])
    for p in data["ports"]:
        direction = "input" if p["dir"] == "in" else "output"
        ports.append(f"    {direction} {sv_type(p, p.get('array'))} {p['name']}")
    header = f"module {data['module']}"
    uses = used_packages(packages, types, data["ports"])
    if uses:
        header += " import " + ", ".join(f"{p}::*" for p in uses) + ";"
    if params:
        header += " #(\n" + ",\n".join(params) + "\n)"
    return header + " (\n" + ",\n".join(ports) + "\n);\n" + "\n".join(checks) + "\nendmodule"


class Integration:
    """The RTL of a module that only connects its instances: one wire per output of an instance,
    named after both, and one more per input that is put together from several sources."""

    def __init__(self, source, data, modules, packages, types):
        self.source, self.data, self.packages, self.types = source, data, packages, types
        self.modules = {d["module"]: d for d in modules.values()}
        self.instances = {i["name"]: i for i in data["instances"]}
        self.own = {p["name"] for p in data.get("parameters", [])}
        self.netlist = Netlist(source, data, types, self.modules, [])
        self.netlist.check()

    def params(self, instance):
        """Values of the parameters of an instance. A parameter that this module has too is handed down."""
        module = self.modules[instance["module"]]
        return {p["name"]: p["name"] if p["name"] in self.own else p["default"]
                for p in module.get("parameters", [])} | instance.get("params", {})

    def expression(self, ref):
        """The wire for a reference, with the select that follows: u_a[1].req_o.id is u_a_req_o[1].id.
        An index such as <i+1> of a connection with a range becomes i + 1."""
        ref = INDEX.sub(lambda m: " ".join([m[1], *(f"{step[0]} {step[1:]}" for step in m.groups()[1:] if step)]), ref)
        match = re.fullmatch(r"(\w+)(?:\[([^]]+)\])?\.(\w+)(.*)", ref)
        if not match or match[1] not in self.instances:
            return re.fullmatch(r"(\w+)(.*)", ref).groups()
        return f"{match[1]}_{match[3]}" + (f"[{match[2]}]" if match[2] else ""), match[4]

    def declare(self, instance, port):
        """The declaration of the wire at a port of an instance."""
        params = self.params(instance)
        item = {k: params.get(v, v) if k in ("array", "width") else v for k, v in port.items()}
        name, count = f"{instance['name']}_{port['name']}", instance.get("count")
        if not count:
            return f"    {sv_type(item, item.get('array'))} {name};"
        if "type" in item or "array" in item or item["width"] == 1:
            head, _, tail = sv_type(item, item.get("array")).partition(" ")
            return f"    {head} [{count - 1}:0]{tail} {name};"
        return f"    {sv_type(item, count)} {name};"

    def drivers(self):
        """(wire of an input or output, select) -> source, in the order of the connections. self.origin says
        which connection each of them comes from, and which target of it."""
        found, self.origin = {}, {}
        for number, link in enumerate(self.data["connect"]):
            for source, refs in expand(link):
                for position, ref in enumerate(refs):
                    targets = [ref]
                    if ref.startswith("*."):
                        targets = [f"{name}{index}.{ref[2:]}" for name, i in self.instances.items()
                                   if any(p["name"] == ref[2:] for p in self.modules[i["module"]]["ports"])
                                   for index in ([f"[{n}]" for n in range(i["count"])] if "count" in i else [""])]
                    for target in targets:
                        wire, select = self.expression(target)
                        self.origin[wire, select] = number, position
                        if source.isdigit():
                            found[wire, select] = f"{self.netlist.resolve(target)[4]}'d{source}" if int(source) else "'0"
                        else:
                            found[wire, select] = "".join(self.expression(source))
        return found

    def assignments(self, drivers, wanted):
        """The assignments of the wanted wires. A connection with a range of more than three becomes a loop."""
        groups, lines, count = {}, [], {}
        for key in filter(lambda key: wanted(key[0]), drivers):
            groups.setdefault(self.origin[key], []).append(key)
        for (number, position), keys in groups.items():
            link = self.data["connect"][number]
            if len(keys) <= 3 or "for" not in link:
                lines += [f"    assign {wire}{select} = {drivers[wire, select]};" for wire, select in keys]
                continue
            target = "".join(self.expression(link["to"][position]))
            source = drivers[keys[0]] if link["from"].isdigit() else "".join(self.expression(link["from"]))
            label = "gen_" + re.match(r"\w+", target)[0]
            count[label] = count.get(label, 0) + 1
            label += f"_{count[label]}" if count[label] > 1 else ""
            ranges = [re.fullmatch(r"(\w+)=(\d+)\.\.(\d+)", part) for part in link["for"].replace(" ", "").split(",")]
            for depth, (name, low, high) in enumerate((m.groups() for m in ranges), 1):
                lines.append(f"{'    ' * depth}for (genvar {name} = {low}; {name} < {int(high) + 1}; {name}++) "
                             f"begin : {label if depth == 1 else 'gen_' + name}")
            lines.append(f"{'    ' * (depth + 1)}assign {target} = {source};")
            lines += [f"{'    ' * level}end" for level in range(depth, 0, -1)]
        return lines

    def render(self):
        data, drivers, opened = self.data, self.drivers(), {}
        for item in data.get("open", []):
            opened.setdefault(re.sub(r"\[\d+\]$", "", self.expression(item["port"])[0]), item["desc"])
        wires, spare, joined, bodies = [], [], [], []
        for name, instance in self.instances.items():
            module, count, pins = self.modules[instance["module"]], instance.get("count"), []
            for port in module["ports"]:
                wire = f"{name}_{port['name']}"
                each = [f"{wire}[{n}]" for n in range(count)] if count else [wire]
                pin = wire + ("[i]" if count else "")
                if port["dir"] == "out":
                    (spare if wire in opened else wires).append(self.declare(instance, port))
                else:
                    whole = {drivers.get((w, "")) for w in each}
                    if len(whole) == 1 and None not in whole:       # one source for the whole input
                        pin = whole.pop()
                    else:
                        joined.append(self.declare(instance, port))
                        joined += self.assignments(drivers, set(each).__contains__)
                pins.append(f".{port['name']}({pin})")
            values = ", ".join(f".{k}({v})" for k, v in self.params(instance).items()
                               if v == k or k in instance.get("params", {}))
            pad = "        " if count else "    "
            text = (f"{pad}{module['module']} {f'#({values}) ' if values else ''}{name} (\n"
                    + ",\n".join(f"{pad}    {pin}" for pin in pins) + f"\n{pad});")
            if count:
                text = f"    for (genvar i = 0; i < {count}; i++) begin : gen_{name}\n{text}\n    end"
            bodies.append(text)
        nets = [f"    {sv_type(n, n.get('array'))} {n['name']};" for n in data.get("nets", [])]
        nets += [f"    assign {n['name']} = {REDUCE[n['op']]}{{"
                 + ", ".join("".join(self.expression(u)) for u in n["uses"]) + "};" for n in data.get("nets", [])]
        ports = {p["name"]: p for p in data["ports"] if p["dir"] == "out"}
        outputs = self.assignments(drivers, ports.__contains__)
        if spare:
            spare = ["    /* verilator lint_off UNUSEDSIGNAL */", *spare, "    /* verilator lint_on UNUSEDSIGNAL */"]
        parts = [("Outputs of the instances", wires), ("Outputs that nothing or only a part of the design uses", spare),
                 ("Logic of this module", nets), ("Inputs that come from several sources", joined),
                 ("Outputs of this module", outputs)]
        head = stub(data, self.packages, self.types).removesuffix("\nendmodule")
        used = used_packages(self.packages, self.types, [p for i in self.instances.values()
                                                        for p in self.modules[i["module"]]["ports"]] + data["ports"])
        head = re.sub(r"^(module \w+)(?: import [^;]*;)?", lambda m: m[1] + (
            " import " + ", ".join(f"{p}::*" for p in used) + ";" if used else ""), head)
        return (f"// Generated from {self.source} by scripts/gen_spec.py. Do not edit.\n"
                f"// Instances and wires only. A wire is named after the instance and the port that it belongs to.\n{head}\n"
                + "".join(f"\n    // {title}.\n" + "\n".join(lines) + "\n" for title, lines in parts if lines)
                + "\n" + "\n\n".join(bodies) + "\nendmodule\n")


def generate(packages, types, modules, errors, check, integrate=None):
    outputs = {}
    for source, (name, own) in packages.items():
        fields = [f for item in own.values() for f in item.get("fields", [])]
        imports = [p for p in used_packages(packages, types, fields) if p != name]
        outputs[package_path(source, name)] = sv_package(source, name, typedefs(own), imports)
    for source, data in modules.items():
        md = block_dir(source) / (source.stem + ".md")
        outputs[md] = render_doc(md, data, types, errors)
        if data.get("registers"):
            name = data["module"] + "_pkg"
            target = Path("rtl", block_dir(source).name, name + ".sv")
            outputs[target] = sv_package(source, name, constants(data["registers"]))
        target = Path("rtl", block_dir(source).name, data["module"] + ".sv")
        if "instances" in data and not errors and (target.exists() or data["module"] == integrate):
            outputs[target] = Integration(source, data, modules, packages, types).render()
    if errors and not check:
        return
    for path, expected in outputs.items():
        current = path.read_bytes().decode() if path.exists() else ""
        if current == expected:
            continue
        if check:
            old, new = current.splitlines(True), expected.splitlines(True)
            line = next((i for i, (a, b) in enumerate(zip(old, new), 1) if a != b),
                        min(len(old), len(new)) + 1)
            diff = difflib.unified_diff(old, new, str(path), f"{path} (generated)")
            errors.append(f"{path}:{line}: stale generated content\n" + "".join(diff).rstrip())
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(expected.encode())
            print(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--stub", metavar="MODULE")
    mode.add_argument("--integrate", metavar="MODULE", help="also write the RTL of this integration module")
    args = parser.parse_args()
    errors = []
    packages, types, modules = load_specs(errors)
    if not errors:
        if args.stub:
            module = next((d for p, d in modules.items() if p.stem == args.stub), None)
            if module is None:
                parser.error(f"unknown module '{args.stub}'")
            print(stub(module, packages, types))
        else:
            if args.integrate and not any("instances" in d and p.stem == args.integrate for p, d in modules.items()):
                parser.error(f"'{args.integrate}' is not an integration module")
            generate(packages, types, modules, errors, args.check, args.integrate)
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parents[1])
    sys.exit(main())
