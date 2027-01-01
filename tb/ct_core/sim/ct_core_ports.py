"""Cache the shared port codec's schema lookups during long program traces."""

from functools import lru_cache


def remember_shape(function):
    entries = {}

    def lookup(item):
        key = id(item)
        if key not in entries:
            entries[key] = item, function(item)
        return entries[key][1]

    return lookup


def cache_ports(ports):
    for name in ("element", "width", "fields", "zero"):
        setattr(ports, name, remember_shape(getattr(ports, name)))

    unpack = ports.unpack
    readers = remember_shape(lambda item: lru_cache(maxsize=256)(lambda word: unpack(item, word)))

    def read(item, word):
        # The array and struct values returned by Ports are treated as immutable.
        return readers(item)(word & ((1 << ports.width(item)) - 1))

    ports.unpack = read
    pack = ports.pack

    def writer(item):
        fields = ports.fields(item)
        if fields is None or any(ports.fields(field) or "array" in field for field, _ in fields):
            return None
        return lru_cache(maxsize=256)(lambda fields: pack(item, dict(fields)))

    writers = remember_shape(writer)

    arrays = remember_shape(lambda item: [None, None])

    def write(item, value):
        if isinstance(value, tuple):
            entry = arrays(item)
            if entry[0] is not value:
                entry[:] = value, pack(item, value)
            return entry[1]
        cached = writers(item) if isinstance(value, dict) else None
        if cached is None:
            return pack(item, value)
        return cached(tuple(value.items()))

    ports.pack = write

    # Inputs are held across edges. Most scalar and structured ports are
    # unchanged throughout a compute loop or a PM configuration transfer.
    driven = {}
    pins = {}

    def drive(dut, values):
        dut.sample = None
        if not pins:
            pins.update({name: getattr(dut, name) for name in ports.inputs})
        for name, item in ports.inputs.items():
            value = values[name]
            if driven.get(name) != value:
                pins[name].value = write(item, value)[0]
                driven[name] = value

    ports.drive = drive


class SampledPin:
    def __init__(self, adapter, shift, width):
        self.adapter = adapter
        self.shift = shift
        self.mask = (1 << width) - 1

    @property
    def value(self):
        if self.adapter.sample is None:
            self.adapter.sample = int(self.adapter.bundle.value)
        return self.adapter.sample >> self.shift & self.mask


class PinAdapter:
    """Slice the wrapper's packed copy in declaration order for both bench reads."""

    def __init__(self, dut, ports, names):
        self.bundle = dut.sampled_o
        self.sample = None
        self.clk = dut.clk
        for name in ports.inputs:
            setattr(self, name, getattr(dut, name))
        shift = 0
        for name in reversed(names):
            width = ports.width(ports.outputs[name])
            setattr(self, name, SampledPin(self, shift, width))
            shift += width
        assert shift == len(self.bundle)
