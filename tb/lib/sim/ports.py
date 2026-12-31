"""The ports of a module as its YAML describes them.

A scalar port has an integer as its value, a struct port a dictionary of its fields and
an array port a list whose element i is index i. Fields may be left out and are 0 then.
Where only some bits of an expected integer are known, it is a tuple of the bits and a mask.
"""

import os
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.append(str(ROOT / "scripts"))
VALID = re.compile(r"随 (`\w+`(?: 或 `\w+`)*) 有效")


class Layout:
    """Where the bits of one item are. Every cycle needs it, so Ports builds it once per item."""

    def __init__(self, ports, item):
        self.name = item.get("name")
        self.element = self.fields = None
        if "array" in item:
            self.element = ports.layout(ports.element(item))
            self.count = ports.number(item["array"])
            self.width = self.count * self.element.width
        elif "type" not in item:
            self.width = ports.number(item["width"])
        elif ports.types[item["type"]]["kind"] == "enum":
            self.width = ports.types[item["type"]]["width"]
        else:
            fields = [(field, ports.layout(field)) for field in ports.types[item["type"]]["fields"]]
            low = self.width = sum(layout.width for _, layout in fields)
            self.fields = []
            for field, layout in fields:
                low -= layout.width
                match = VALID.search(field["desc"])
                valid = re.findall(r"`(\w+)`", match[1]) if match else []
                self.fields.append((field["name"], layout, low, valid))
            self.names = {name for name, *_ in self.fields}
        self.full = (1 << self.width) - 1
        self.least = -(1 << self.width) // 2

    def pack(self, value):
        if value is None:
            return 0, 0
        bits = mask = 0
        if self.element:
            if len(value) != self.count:
                raise ValueError(f"{self.name} has {self.count} elements")
            low = 0
            for one in value:
                b, m = self.element.pack(one)
                bits |= b << low
                mask |= m << low
                low += self.element.width
            return bits, mask
        if self.fields is None:
            if isinstance(value, tuple):
                return value[0] & self.full, value[1] & self.full
            if not self.least <= value <= self.full:
                raise ValueError(f"{self.name} = {value} does not fit into {self.width} bits")
            return value & self.full, self.full
        if not value.keys() <= self.names:
            raise ValueError(f"{self.name} has no field {sorted(value.keys() - self.names)}")
        for name, layout, low, _ in self.fields:
            if name in value:
                b, m = layout.pack(value[name])
                bits |= b << low
                mask |= m << low
            else:
                mask |= layout.full << low
        return bits, mask

    def expected(self, value):
        bits, mask = self.pack(value)
        if value is None:
            return bits, mask
        if self.element:
            mask = low = 0
            for one in value:
                mask |= self.element.expected(one)[1] << low
                low += self.element.width
        for _, layout, low, valid in self.fields or ():
            if valid and not any(value.get(n) or n in value and value[n] is None for n in valid):
                mask &= ~(layout.full << low)
        return bits, mask

    def unpack(self, bits):
        if self.element:
            return [self.element.unpack(bits >> low) for low in range(0, self.width, self.element.width)]
        if self.fields is None:
            return bits & self.full
        return {name: layout.unpack(bits >> low) for name, layout, low, _ in self.fields}


class Ports:
    def __init__(self, module, params=None):
        path = next((ROOT / "docs/spec").glob(f"*/yaml/{module}.yaml"))
        self.data = yaml.safe_load(path.read_text())
        self.params = {p["name"]: p["default"] for p in self.data.get("parameters", [])}
        for item in (os.environ.get("PARAMS", "") if params is None else params).split():
            name, _, value = item.partition("=")
            self.params[name] = int(value, 0)
        self.layouts = {}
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

    def layout(self, item):
        """The Layout of an item. Two items with the same description share it."""
        key = tuple(map(item.get, ("name", "type", "width", "array", "desc")))
        if key not in self.layouts:
            self.layouts[key] = Layout(self, item)
        return self.layouts[key]

    def width(self, item):
        return self.layout(item).width

    def fields(self, item):
        """Fields of a struct with the position of their lowest bit, or None."""
        layout = self.layout(item)
        if layout.fields is None:
            return None
        return [(field, low) for field, (_, _, low, _) in zip(self.types[item["type"]]["fields"], layout.fields)]

    def pack(self, item, value):
        """Return the bits of a value and a mask of the bits that are not None."""
        return self.layout(item).pack(value)

    def expected(self, item, value):
        """Like pack, but a field that is valid only with another one is masked without it."""
        return self.layout(item).expected(value)

    def unpack(self, item, bits):
        return self.layout(item).unpack(bits)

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
