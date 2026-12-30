"""The ports of a module as its YAML describes them.

A scalar port has an integer as its value, a struct port a dictionary of its fields and
an array port a list whose element i is index i. Fields may be left out and are 0 then.
"""

import os
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.append(str(ROOT / "scripts"))
VALID = re.compile(r"随 (`\w+`(?: 或 `\w+`)*) 有效")


class Ports:
    def __init__(self, module, params=None):
        path = next((ROOT / "docs/spec").glob(f"*/yaml/{module}.yaml"))
        self.data = yaml.safe_load(path.read_text())
        self.params = {p["name"]: p["default"] for p in self.data.get("parameters", [])}
        for item in (os.environ.get("PARAMS", "") if params is None else params).split():
            name, _, value = item.partition("=")
            self.params[name] = int(value, 0)
        self.types = {}
        for source in [ROOT / "docs/spec/yaml/common.yaml", *(ROOT / "docs/spec").glob("*/yaml/types.yaml")]:
            self.types |= {item["name"]: item for item in yaml.safe_load(source.read_text())["types"]}
        # Values of all enumerators, for example names["CT_VF_X"].
        self.names = {v["name"]: v["value"] for item in self.types.values()
                      for v in item.get("values", [])}
        self.clock = self.data.get("clock")
        ports = {p["name"]: p for p in self.data["ports"]}
        self.inputs = {n: p for n, p in ports.items() if p["dir"] == "in" and n != self.clock}
        self.outputs = {n: p for n, p in ports.items() if p["dir"] == "out"}
        self.resets = [n for n in self.inputs if n == self.data.get("reset") or n.endswith("rst_n")]

    def number(self, value):
        return self.params[value] if isinstance(value, str) else value

    def element(self, item):
        return {k: v for k, v in item.items() if k != "array"}

    def width(self, item):
        if "array" in item:
            return self.number(item["array"]) * self.width(self.element(item))
        if "type" not in item:
            return self.number(item["width"])
        kind = self.types[item["type"]]
        return kind["width"] if kind["kind"] == "enum" else sum(map(self.width, kind["fields"]))

    def fields(self, item):
        """Fields of a struct with the position of their lowest bit, or None."""
        kind = self.types.get(item.get("type"), {})
        if "array" in item or kind.get("kind") != "struct":
            return None
        result, position = [], self.width(item)
        for field in kind["fields"]:
            position -= self.width(field)
            result.append((field, position))
        return result

    def pack(self, item, value):
        """Return the bits of a value and a mask of the bits that are not None."""
        width = self.width(item)
        full = (1 << width) - 1
        if value is None:
            return 0, 0
        if "array" in item:
            element = self.element(item)
            size = self.width(element)
            if len(value) != self.number(item["array"]):
                raise ValueError(f"{item['name']} has {self.number(item['array'])} elements")
            parts = [(self.pack(element, v), i * size) for i, v in enumerate(value)]
        elif self.fields(item) is None:
            if not -(1 << width) // 2 <= value <= full:
                raise ValueError(f"{item['name']} = {value} does not fit into {width} bits")
            return value & full, full
        else:
            fields = self.fields(item)
            unknown = value.keys() - {f["name"] for f, _ in fields}
            if unknown:
                raise ValueError(f"{item['name']} has no field {sorted(unknown)}")
            parts = [(self.pack(f, value.get(f["name"], self.zero(f))), low) for f, low in fields]
        bits = mask = 0
        for (b, m), low in parts:
            bits |= b << low
            mask |= m << low
        return bits, mask

    def expected(self, item, value):
        """Like pack, but a field that is valid only with another one is masked without it."""
        bits, mask = self.pack(item, value)
        if value is None:
            return bits, mask
        if "array" in item:
            element, size = self.element(item), self.width(self.element(item))
            mask = sum(self.expected(element, v)[1] << i * size for i, v in enumerate(value))
        for field, low in self.fields(item) or []:
            match = VALID.search(field["desc"])
            names = re.findall(r"`(\w+)`", match[1]) if match else []
            if names and not any(value.get(n) or value.get(n) is None and n in value for n in names):
                mask &= ~(((1 << self.width(field)) - 1) << low)
        return bits, mask

    def unpack(self, item, bits):
        if "array" in item:
            element = self.element(item)
            size = self.width(element)
            return [self.unpack(element, bits >> i * size) for i in range(self.number(item["array"]))]
        if self.fields(item) is None:
            return bits & ((1 << self.width(item)) - 1)
        return {f["name"]: self.unpack(f, bits >> low) for f, low in self.fields(item)}

    def zero(self, item):
        return self.unpack(item, 0)

    def random(self, item, rng):
        """A random value. An enumeration gets one of its enumerators."""
        kind = self.types.get(item.get("type"), {})
        if "array" in item:
            return [self.random(self.element(item), rng) for _ in range(self.number(item["array"]))]
        if kind.get("kind") == "enum":
            return rng.choice(kind["values"])["value"]
        if kind:
            return {f["name"]: self.random(f, rng) for f in kind["fields"]}
        return rng.getrandbits(self.width(item))

    def idle(self, **values):
        """Values for all inputs of one cycle: no reset, everything else 0 unless given."""
        self.check(values)
        return {n: 1 if n in self.resets else self.zero(p) for n, p in self.inputs.items()} | values

    def noise(self, rng, **values):
        """Like idle, but everything that is not given has a random value."""
        self.check(values)
        return {n: 1 if n in self.resets else self.random(p, rng) for n, p in self.inputs.items()} | values

    def check(self, values):
        unknown = values.keys() - self.inputs.keys()
        if unknown:
            raise ValueError(f"no input {sorted(unknown)}")

    def drive(self, dut, values):
        for name, item in self.inputs.items():
            getattr(dut, name).value = self.pack(item, values[name])[0]
