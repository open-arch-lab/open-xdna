#!/usr/bin/env python3
"""Validate module specs and render their Markdown and SystemVerilog views."""

import argparse
import difflib
import os
import re
import sys
from pathlib import Path

import yaml

SPEC = Path("docs/spec")
COMMON = SPEC / "common.yaml"
TIMING = {"reg": "寄存器输出", "comb_from_reg": "寄存器的组合"}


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

    def common(self, data):
        self.keys(data, "package types")
        if not identifier(data.get("package")):
            self.error(data, "invalid package name")
        types = {}
        for item in self.items(data, "types", "kind desc", "width values fields"):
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
                    self.signal(field, types)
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
        self.keys(data, "module rtl rule_prefix clock reset parameters ports timing", "registers")
        name = data.get("module")
        if not identifier(name) or name != self.path.stem:
            self.error(data, "module must match the YAML filename", "module")
        rtl = Path(str(data.get("rtl")))
        if not rtl.is_relative_to("rtl") or ".." in rtl.parts or rtl.name != f"{name}.sv":
            self.error(data, "expected rtl/.../<module>.sv", "rtl")
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", str(data.get("rule_prefix", ""))):
            self.error(data, "invalid rule_prefix", "rule_prefix")
        if "timing" in data:
            self.keys(data["timing"], "period_ns input_delay_ns output_valid_ns")
        params = set()
        for param in self.items(data, "parameters", "type default allowed desc"):
            params.add(param["name"])
            allowed = param["allowed"]
            if (param["type"] != "int" or not isinstance(allowed, list)
                    or not all(type(v) is int for v in allowed)
                    or type(param["default"]) is not int or param["default"] not in allowed):
                self.error(param, "expected an int parameter with default in allowed")
        inputs = set()
        for port in self.items(data, "ports", "dir desc", "array type width timing reset"):
            self.signal(port, types, params)
            if port["dir"] == "in":
                inputs.add(port["name"])
            elif port["dir"] == "out":
                if str(port.get("timing")) not in TIMING:
                    self.error(port, f"output {port['name']} needs valid timing", "timing")
                if port.get("reset") is None:
                    self.error(port, f"output {port['name']} needs reset")
            else:
                self.error(port, "dir must be in or out", "dir")
        for key in ("clock", "reset"):
            if str(data.get(key)) not in inputs:
                self.error(data, f"{key} must name an input port", key)
        self.registers(data)


def load_specs(errors):
    types, modules, package = {}, {}, None
    for path in [COMMON, *sorted(set(SPEC.glob("*.yaml")) - {COMMON})]:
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
        if path == COMMON:
            if not isinstance(data, dict):
                validator.error(data, "expected a YAML mapping")
                continue
            before = len(errors)
            types = validator.common(data)
            if len(errors) == before:
                package = data["package"]
        elif isinstance(data, dict) and ("module" in data or "rule_prefix" in data):
            before = len(errors)
            validator.module(data, types)
            if len(errors) == before:
                modules[path] = data
    return package, types, modules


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
               "、".join(map(code, p["allowed"])), p["desc"]) for p in data["parameters"]]
    ports = []
    for p in data["ports"]:
        width = p.get("width")
        kind = code(p.get("type", f"{width}b" if integer(width) else width))
        if "array" in p:
            kind += " × " + code(p["array"])
        out = p["dir"] == "out"
        ports.append((code(p["name"]), "出" if out else "入", kind,
                      TIMING[p["timing"]] if out else "—",
                      code(p["reset"]) if out else "—", p["desc"]))
    return {
        "parameters": table("参数 类型 默认值 支持的值 说明", params),
        "types": type_tables(types, data["ports"]),
        "ports": table("信号 方向 类型或位宽 输出方式 复位值 说明", ports),
        "registers": register_tables(data.get("registers", [])),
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
        if key == "registers" and not data.get(key):
            continue
        errors.append(f"{path}:1: missing gen:{key} block")
    return "".join(parts)


def sv_type(item, array=None):
    packed = f" [{array}-1:0]" if array else ""
    if "type" in item:
        return item["type"] + packed
    width = item["width"]
    signed = " signed" if item.get("signed") else ""
    high = width - 1 if isinstance(width, int) else f"{width}-1"
    element = f"[{high}:0]" if width != 1 else ""
    return "logic" + signed + (packed or (" " if element else "")) + element


def sv_package(source, name, declarations):
    header = f"// Generated from {source} by scripts/gen_spec.py. Do not edit."
    return f"{header}\npackage {name};\n" + "\n\n".join(declarations) + "\nendpackage\n"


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


def stub(data, package):
    params, ports, checks = [], [], []
    for p in data["parameters"]:
        name = p["name"]
        params.append(f"    parameter {p['type']} {name} = {p['default']}")
        invalid = " && ".join(f"{name} != {v}" for v in p["allowed"])
        allowed = ", ".join(map(str, p["allowed"]))
        checks.extend([f"    if ({invalid}) begin : gen_invalid_{name.lower()}",
                       f'        $fatal(1, "{name} must be one of {allowed}");', "    end"])
    for p in data["ports"]:
        direction = "input" if p["dir"] == "in" else "output"
        ports.append(f"    {direction} {sv_type(p, p.get('array'))} {p['name']}")
    header = f"module {data['module']} import {package}::*;"
    if params:
        header += " #(\n" + ",\n".join(params) + "\n)"
    return header + " (\n" + ",\n".join(ports) + "\n);\n" + "\n".join(checks) + "\nendmodule"


def generate(package, types, modules, errors, check):
    common = Path("rtl/common") / f"{package}.sv"
    outputs = {common: sv_package(COMMON, package, typedefs(types))}
    for source, data in modules.items():
        md = source.with_suffix(".md")
        outputs[md] = render_doc(md, data, types, errors)
        if data.get("registers"):
            name = data["module"] + "_pkg"
            target = Path(data["rtl"]).with_name(name + ".sv")
            outputs[target] = sv_package(source, name, constants(data["registers"]))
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
    args = parser.parse_args()
    errors = []
    package, types, modules = load_specs(errors)
    if not errors:
        if args.stub:
            module = modules.get(SPEC / f"{args.stub}.yaml")
            if module is None:
                parser.error(f"unknown module '{args.stub}'")
            print(stub(module, package))
        else:
            generate(package, types, modules, errors, args.check)
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parents[1])
    sys.exit(main())
