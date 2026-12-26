"""Combinational paths between the ports of a module, from the YAML files.

An output with timing comb lists in "from" the inputs that it may depend on in the
same cycle, as "port" or "port.field". Outputs with a struct type may give one list
per field; the fields left out come from registers. For an integration module the
paths follow from its instances and connections, so they are computed here and
compared with what the module promises. A loop through several modules cannot be
seen in any single spec, only here.
"""

import re


def leaves(net, item, params, path=(), lsb=0):
    """Yield (path, lsb, width) of every array element and field, without the index."""
    if "array" in item:
        count = params.get(item["array"], item["array"])
        one = {k: v for k, v in item.items() if k != "array"}
        width = net.width(one, params)
        for i in range(count):
            yield from leaves(net, one, params, path, lsb + i * width)
        return
    struct = net.types.get(item.get("type"), {})
    if struct.get("kind") != "struct":
        yield path, lsb, net.width(item, params)
        return
    for field in reversed(struct["fields"]):
        yield from leaves(net, field, params, (*path, field["name"]), lsb)
        lsb += net.width(field, params)


def is_static(port):
    return "静态输入" in port["desc"]


def allowed(port, path):
    """The inputs that this field of a combinational output may depend on."""
    sources = port.get("from", [])
    if isinstance(sources, dict):
        sources = sources.get(path[0], []) if path else []
    return sources


def matches(sources, name, path):
    return any(s.split(".") == [name, *path][:s.count(".") + 1] for s in sources)


def check_ports(data, types, error):
    """Check the "from" lists of one module. error(port, message) reports a problem."""
    inputs = {p["name"]: p for p in data["ports"] if p["dir"] == "in"}
    fields = {n: {f["name"] for f in t["fields"]} for n, t in types.items() if t["kind"] == "struct"}
    for port in data["ports"]:
        lists = port.get("from")
        if (port.get("timing") == "comb") != (lists is not None):
            error(port, f"{port['name']}: an output has a 'from' list if and only if its timing is comb")
            continue
        if isinstance(lists, dict):
            for name in lists.keys() - fields.get(port.get("type"), set()):
                error(port, f"{port['name']} has no field '{name}'")
            lists = [s for sources in lists.values() for s in sources]
        for source in lists or []:
            name, *path = source.split(".")
            if name not in inputs or path and path[0] not in fields.get(inputs[name].get("type"), set()):
                error(port, f"{port['name']}: '{source}' is not an input")
            elif is_static(inputs[name]):
                error(port, f"{port['name']}: static input '{source}' needs no path")


class Paths:
    """Same-cycle dependencies between the bits of an elaborated Netlist."""

    def __init__(self, net, expand):
        self.net, self.drivers, self.parts = net, {}, {}
        self.top = {p["name"]: p for p in net.data["ports"]}
        for link in net.data.get("connect", []):
            for source, refs in expand(link):
                for ref in refs:
                    names = [ref]
                    if ref.startswith("*."):
                        names = [f"{name}.{ref[2:]}" for name, (module, _) in net.instances.items()
                                 if any(p["name"] == ref[2:] for p in module["ports"])]
                    for name in names:
                        kind, owner, port, lsb, width = net.resolve(name)
                        start = None if source.isdigit() else net.resolve(source)
                        self.drivers.setdefault((kind, owner, port["name"]), []).append((lsb, width, start))

    def split(self, node):
        """All (path, lsb, width) of a port, once."""
        kind, owner, name = node
        if node not in self.parts:
            if kind == "instance":
                module, params = self.net.instances[owner]
                item = next(p for p in module["ports"] if p["name"] == name)
            else:
                item = self.net.nets[owner] if kind == "net" else self.top[name]
                params = {p["name"]: p["default"] for p in self.net.data.get("parameters", [])}
            self.parts[node] = item, list(leaves(self.net, item, params))
        return self.parts[node]

    def sources(self, node, lsb, width):
        """The parts that directly determine these bits in the same cycle."""
        kind, owner, name = node
        item, parts = self.split(node)
        found = []

        def region(target, low, size):
            for path, start, length in self.split(target)[1]:
                if start < low + size and low < start + length:
                    found.append((target, path, start, length))

        if kind == "net":
            for ref in self.net.nets[owner]["uses"]:
                what, who, port, low, size = self.net.resolve(ref)
                region((what, who, port["name"]), low, size)
        elif kind == "instance" and item["dir"] == "out":
            if item["timing"] == "comb":
                path = next(p for p, start, _ in parts if start == lsb)
                wanted = allowed(item, path)
                for port in self.net.instances[owner][0]["ports"]:
                    if port["dir"] != "in" or not any(s.split(".")[0] == port["name"] for s in wanted):
                        continue
                    target = "instance", owner, port["name"]
                    for path, start, length in self.split(target)[1]:
                        if matches(wanted, port["name"], path):
                            found.append((target, path, start, length))
        elif kind == "instance" or item["dir"] == "out":
            for low, size, start in self.drivers.get(node, []):
                first, last = max(low, lsb), min(low + size, lsb + width)
                if start and first < last:
                    what, who, port, base, _ = start
                    region((what, who, port["name"]), base + first - low, last - first)
        return found

    def trace(self):
        """Return the loops, and {(output, path): (inputs, number of modules passed)}."""
        done, loops, stack = {}, [], []

        def visit(node, path, lsb, width):
            key = node, lsb
            if key in done:
                return done[key]
            if key in stack:
                loops.append([label(n) for n, _ in stack[stack.index(key):]])
                return frozenset(), 0
            stack.append(key)
            inputs, depth = set(), 0
            if node[0] == "port" and self.split(node)[0]["dir"] == "in":
                if not is_static(self.split(node)[0]):
                    inputs.add((node[2], *path))
            for source in self.sources(node, lsb, width):
                more, steps = visit(*source)
                inputs |= more
                depth = max(depth, steps)
            depth += node[0] == "instance" and self.split(node)[0]["dir"] == "out"
            stack.pop()
            done[key] = frozenset(inputs), depth
            return done[key]

        result = {}
        for owner, (module, _) in self.net.instances.items():
            for port in module["ports"]:
                node = "instance", owner, port["name"]
                for path, lsb, width in self.split(node)[1]:
                    visit(node, path, lsb, width)
        for name, port in self.top.items():
            if port["dir"] == "out":
                node = "port", "", name
                for path, lsb, width in self.split(node)[1]:
                    inputs, depth = visit(node, path, lsb, width)
                    old = result.get((name, path), (frozenset(), 0))
                    result[name, path] = old[0] | inputs, max(old[1], depth)
        return loops, result


def label(node):
    return ".".join(x for x in node[1:] if x)


def check_netlist(net, expand, error):
    """Check an integration module: no loops, and no path that it does not list."""
    loops, result = Paths(net, expand).trace()
    for loop in sorted({tuple(sorted({re.sub(r"\[\d+\]", "", n) for n in x})) for x in loops}):
        error(net.data, "combinational loop through " + ", ".join(loop))
    ports = {p["name"]: p for p in net.data["ports"]}
    for (name, path), (inputs, _) in result.items():
        for source in sorted(inputs):
            if ports[name]["timing"] != "comb" or not matches(allowed(ports[name], path), source[0], source[1:]):
                error(ports[name], f"{'.'.join((name, *path))} depends on {'.'.join(source)} in the same cycle")
