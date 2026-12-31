"""Configuration bus stimulus and coverage, sampled at the ss_cfg pins."""

import random
from collections import defaultdict


MASTERS = range(0x3F000, 0x3F05C, 4)
SLAVES = range(0x3F100, 0x3F164, 4)
SLOTS = range(0x3F200, 0x3F390, 4)
EVENTS = range(0x3FF00, 0x3FF08, 4)
BANKS = (MASTERS, SLAVES, SLOTS, EVENTS)
MASKS = {
    **dict.fromkeys(MASTERS, 0xC00000FF),
    **dict.fromkeys(SLAVES, 0xC0000000),
    **dict.fromkeys(SLOTS, 0x1F1F0137),
    **dict.fromkeys(EVENTS, 0x3F3F3F3F),
}
WORDS = tuple(MASKS)
# Both ends of every gap, plus every named unimplemented register in section 4.
HOLES = (
    0x3F05C, 0x3F0FC, 0x3F164, 0x3F1FC, 0x3F390, 0x3FEFC,
    *range(0x3F800, 0x3F81C, 4),
    0x3FF08, 0x3FF10, 0x3FF20, 0x3FF2C, 0x3FF34, 0x3FF38, 0x3FFFC,
)
ADDRESSES = tuple(addr for addr in range(0x3F000, 0x40000, 4) if addr != 0x3FF30)
ONES = 0xFFFFFFFF


def field_writes(ports, rng):
    """Mix one complete sweep of every field into the ordinary traffic."""
    writes = []
    for register in ports.data["registers"]:
        widths = [f["msb"] - f["lsb"] + 1 for f in register["fields"]]
        count = 1 << max(widths)
        data = [rng.getrandbits(32) for _ in range(count)]
        for field, width in zip(register["fields"], widths):
            # Shuffle independently. Keep random noise in the reserved bits.
            low = field["lsb"]
            mask = ((1 << width) - 1) << low
            values = list(range(1 << width)) * (count >> width)
            rng.shuffle(values)
            for index, value in enumerate(values):
                data[index] = (data[index] & ~mask) | (value << low)
        for word in data:
            index = rng.randrange(register["count"])
            address = register["offset"] + index * register["stride"]
            writes.append((address, word))
    rng.shuffle(writes)
    return writes


def request(ports, address, write, data):
    return ports.idle(cfg_req_i=1, cfg_addr_i=address, cfg_we_i=int(write), cfg_wdata_i=data)


class ConfigMaster:
    """One outstanding access. Only an observed ack or reset can release it."""

    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.addresses = rng.sample(ADDRESSES, len(ADDRESSES))
        self.encodings = field_writes(ports, rng)
        self.pending = None
        self.last = None

    def start(self, write_probability):
        rng = self.rng
        write = rng.random() < write_probability
        choice = rng.random()
        if choice < 0.07 and self.last:
            return self.last
        if choice < 0.19 and self.last:
            address = self.last["cfg_addr_i"]
            write = not self.last["cfg_we_i"]
        elif choice < 0.71 and self.addresses:
            address = self.addresses.pop()
        elif write and self.encodings and rng.random() < 0.7:
            address, data = self.encodings.pop()
            return request(self.ports, address, True, data)
        else:
            # Give small banks more traffic than a uniform address draw.
            address = rng.choice(rng.choice(BANKS))

        data = rng.getrandbits(32)
        if write and rng.random() < 0.2:
            bit = 1 << rng.randrange(32)
            data = rng.choice((0, ONES, bit, ONES ^ bit))
        return request(self.ports, address, write, data)

    def drive(self, reset, issue_probability, write_probability):
        if reset:
            # Hold through reset, drop the request, or change every input.
            old = self.pending or self.last
            if old and self.rng.random() < 0.35:
                return old | {"rst_n": 0}
            return self.ports.noise(self.rng, rst_n=0)
        if self.pending is None and self.rng.random() < issue_probability:
            self.pending = self.start(write_probability)
        return self.pending or self.ports.noise(self.rng, cfg_req_i=0)

    def observe(self, inputs, outputs):
        if not inputs["rst_n"]:
            self.pending = self.last = None
        elif outputs["cfg_ack_o"]:
            self.last, self.pending = self.pending, None


def random_trace(ports, rng):
    """Vary traffic density and read/write mix on independent schedules."""
    master = ConfigMaster(ports, rng)
    cycle = next_issue = next_write = 0
    reset = True
    while cycle < 5000 or master.addresses or master.encodings:
        if cycle == next_issue:
            issue_probability = rng.choice((0.25, 0.75, 0.95, 1.0, 1.0))
            next_issue += rng.randint(12, 75)
        if cycle == next_write:
            write_probability = rng.choice((0.15, 0.60, 0.80, 0.95, 1.0))
            next_write += rng.randint(10, 65)
        inputs = master.drive(reset, issue_probability, write_probability)
        outputs = yield inputs
        master.observe(inputs, outputs)
        reset = rng.random() < (0.30 if reset else 0.022)
        cycle += 1

    while master.pending:
        outputs = yield master.pending
        master.observe(master.pending, outputs)
    yield ports.noise(rng, cfg_req_i=0)


POINTS = {
    "SCFG_WRITE_1_ONES": "Every register shows all its fields set after writing all ones",
    "SCFG_WRITE_1_ZEROS": "Every register shows zero after writing all zeros",
    "SCFG_WRITE_1_RESET": "Write visible on reset with request dropped, then read zero immediately",
    "SCFG_WRITE_2": "Change either word of every adjacent pair with the other nonzero and stable",
    "SCFG_READ_1": "Read back all implemented bits of every word immediately after writing all ones",
    "SCFG_READ_1_REPLACE": "Two different writes to one word followed immediately by a read of the second",
    "SCFG_READ_1_MIXED": "Read mixed field values from all words without an intervening write or reset",
    "SCFG_ACK_1_READ": "Implemented read acknowledged on the next cycle",
    "SCFG_ACK_1_WRITE": "Implemented write acknowledged on the next cycle",
    "SCFG_ACK_1_HOLE_READ": "Unimplemented read acknowledged on the next cycle",
    "SCFG_ACK_1_HOLE_WRITE": "Unimplemented write acknowledged on the next cycle",
    "SCFG_OUT_1_RISE": "Every configuration output bit rises on a write",
    "SCFG_OUT_1_FALL": "Every configuration output bit falls on a write",
    "SCFG_OUT_1_SELECTORS": "All eight selectors show distinct indices and alternating port types",
    "SCFG_OUT_1_SLOTS": "All four slots of the last slave enabled with distinct IDs and msel values",
    "CFG_ENV_HOLD_1_WAIT": "Request waiting with ack low stays unchanged until a normal response",
    "CFG_ENV_HOLD_1_ACK": "Read request including nonzero write data still held on the ack cycle",
    "CFG_ENV_HOLD_2": "Request withdrawn on the first reset cycle coinciding with ack",
    "CFG_ENV_ADDR_1_FIRST": "Complete accesses at the first aligned word of both address ranges",
    "CFG_ENV_ADDR_1_LAST": "Complete accesses at the last aligned word of both address ranges",
    "CFG_ENV_ADDR_1_ALL": "Complete accesses at every legal word address",
    "CFG_ACK_1": "One low-high-low ack pulse starting one cycle after acceptance",
    "CFG_ONCE_1_NEW": "Different access accepted immediately after ack and acknowledged",
    "CFG_ONCE_1_SAME": "Identical access accepted immediately after ack and acknowledged",
    "CFG_ONCE_2": "Request held unchanged into reset just after ack without a duplicate response",
    "CFG_ONCE_2_RESUME": "Same request held across a one-cycle reset is accepted again on release",
    "CFG_ONCE_3": "At least three idle cycles without a response after ack",
    "CFG_RDATA_1": "Nonzero data at read response",
    "CFG_RDATA_1_TURN": "Nonzero read followed immediately by a same-word write with zero bus response",
    "CFG_RDATA_2": "Write response carries zero data",
    "CFG_RDATA_3": "Nonzero read response on the first reset cycle clears on the following cycle",
    "CFG_RAZ_WI_1_READ": "Read zero from each gap and named hole after writing that address",
    "CFG_RAZ_WI_1_WRITE": "Nonzero writes in every gap and named hole leave a populated switch unchanged",
    "CFG_RAZ_WI_2": "Every word reads zero in reserved bits after an all-ones write",
    "CFG_RAZ_WI_2_ONLY": "Write only reserved bits in each bank and observe zero on outputs and readback",
}

EXCLUDED = {
    "CFG_ACK_2": "SCFG_ACK fixes latency at one cycle. No access can wait longer.",
    "CFG_ACK_3": "SCFG_ACK leaves no cycle for reset between acceptance and response. "
                 "Reset coincident with ack is covered by CFG_ENV_HOLD_2 and CFG_RDATA_3.",
}


def access(inputs):
    """Drive the same request up to and including the observed response."""
    while True:
        outputs = yield inputs
        if outputs["cfg_ack_o"]:
            return


def mixed_words():
    """Distinguish neighboring words, all four slot positions and both selector words."""
    for m, address in enumerate(MASTERS):
        yield address, ((m % 4) << 30) | ((m % 2) << 7) | (5 * m + 1)
    for s, address in enumerate(SLAVES):
        yield address, (1 + s % 2) << 30
    for n, address in enumerate(SLOTS):
        stream_id = n % 32
        mask = (31 - stream_id) << 16
        control = 0x100 | ((3 - n % 4) << 4) | (n // 16 + 1)
        yield address, (stream_id << 24) | mask | control
    yield EVENTS[0], 0x23022100
    yield EVENTS[1], 0x3F1E3D1C


def register_sweep(ports):
    rng = random.Random(1)
    yield ports.noise(rng, rst_n=0)
    for address in WORDS:
        yield from access(request(ports, address, True, ONES))
        yield from access(request(ports, address, False, rng.getrandbits(32)))

    # Any alias of a hole would disturb a live configuration.
    for address in HOLES:
        yield from access(request(ports, address, True, 0x5A5A5A5A))
        yield from access(request(ports, address, False, rng.getrandbits(32)))

    # Clear in the same order so the opposite neighbor is still populated.
    for address in WORDS:
        yield from access(request(ports, address, True, 0))
    for address, data in mixed_words():
        yield from access(request(ports, address, True, data))
    for address in reversed(WORDS):
        yield from access(request(ports, address, False, rng.getrandbits(32)))
    for bank in BANKS:
        address = bank[-1]
        yield from access(request(ports, address, True, ONES ^ MASKS[address]))
        yield from access(request(ports, address, False, rng.getrandbits(32)))
    yield ports.noise(rng, cfg_req_i=0)


def reset_edges(ports):
    rng = random.Random(2)
    address = MASTERS[-1]
    yield ports.noise(rng, rst_n=0)
    yield from access(request(ports, address, True, 0x80000055))
    yield from access(request(ports, address, True, 0x400000AA))
    yield from access(request(ports, address, False, rng.getrandbits(32)))

    # Drop the request on the write response. Read on the first active cycle.
    yield request(ports, address, True, 0xC00000C3)
    yield ports.noise(rng, rst_n=0, cfg_req_i=0)
    yield from access(request(ports, address, False, rng.getrandbits(32)))

    # Hold the same request through ack, reset and a second acceptance.
    held = request(ports, address, True, 0xC000003C)
    yield from access(held)
    yield held | {"rst_n": 0}
    yield from access(held)
    yield request(ports, address, False, rng.getrandbits(32))
    yield ports.noise(rng, rst_n=0, cfg_req_i=0)
    yield ports.noise(rng, cfg_req_i=0)


def directed(ports):
    return [("registers and gaps", register_sweep(ports)), ("reset edges", reset_edges(ports))]


def visible(outputs, address):
    """Gather actual configuration pins in register bit order for coverage."""
    if address in MASTERS:
        port = outputs["mcfg_o"][MASTERS.index(address)]
        return (port["en"] << 31) | (port["pkt"] << 30) | (port["drop"] << 7) | port["sel"]
    if address in SLAVES:
        port = outputs["scfg_o"][SLAVES.index(address)]
        return (port["en"] << 31) | (port["pkt"] << 30)
    if address in SLOTS:
        slot = outputs["slot_o"][SLOTS.index(address)]
        return ((slot["id"] << 24) | (slot["mask"] << 16) | (slot["en"] << 8)
                | (slot["msel"] << 4) | slot["arb"])
    first = 4 * EVENTS.index(address)
    selectors = outputs["esel_o"][first:first + 4]
    return sum(((s["mst"] << 5) | s["idx"]) << (8 * k) for k, s in enumerate(selectors))


def completed(cycles):
    """Indices of accepted accesses with a full one-cycle ack pulse."""
    for t in range(len(cycles) - 2):
        start, response, after = cycles[t:t + 3]
        inputs = start["in"]
        if not inputs["rst_n"] or not inputs["cfg_req_i"] or start["out"]["cfg_ack_o"]:
            continue
        if not response["out"]["cfg_ack_o"] or after["out"]["cfg_ack_o"]:
            continue
        if response["in"]["rst_n"] and response["in"] != inputs:
            continue
        yield t


def sample_bus(cycles, t, done, hit):
    start, response, after = cycles[t:t + 3]
    inputs = start["in"]
    write = inputs["cfg_we_i"]
    address = inputs["cfg_addr_i"]
    data = response["out"]["cfg_rdata_o"]
    hit("CFG_ACK_1")
    kind = "WRITE" if write else "READ"
    hit("SCFG_ACK_1_" + ("" if address in MASKS else "HOLE_") + kind)

    if write and data == 0:
        hit("CFG_RDATA_2")
    if not write and data:
        hit("CFG_RDATA_1")
    if not response["in"]["rst_n"]:
        if not response["in"]["cfg_req_i"]:
            hit("CFG_ENV_HOLD_2")
        if not write and data and not after["out"]["cfg_rdata_o"]:
            hit("CFG_RDATA_3")
        return

    # A fixed one-cycle slave waits only on the acceptance cycle.
    hit("CFG_ENV_HOLD_1_WAIT")
    if not write and inputs["cfg_wdata_i"]:
        hit("CFG_ENV_HOLD_1_ACK")

    if t + 2 in done:
        following = after["in"]
        hit("CFG_ONCE_1_SAME" if following == inputs else "CFG_ONCE_1_NEW")
        if (not write and data and following["cfg_we_i"] and following["cfg_addr_i"] == address
                and not after["out"]["cfg_rdata_o"] and not cycles[t + 3]["out"]["cfg_rdata_o"]):
            hit("CFG_RDATA_1_TURN")

    if after["in"] == (inputs | {"rst_n": 0}) and t + 3 < len(cycles):
        released = cycles[t + 3]
        if not released["out"]["cfg_ack_o"]:
            hit("CFG_ONCE_2")
            if t + 3 in done and released["in"] == inputs:
                hit("CFG_ONCE_2_RESUME")

    idle = cycles[t + 2:t + 5]
    if len(idle) == 3 and all(c["in"]["rst_n"] and not c["in"]["cfg_req_i"]
                              and not c["out"]["cfg_ack_o"] for c in idle):
        hit("CFG_ONCE_3")


def sample_write(cycles, t, done, seen, hit):
    start, response = cycles[t:t + 2]
    inputs = start["in"]
    address = inputs["cfg_addr_i"]
    data = inputs["cfg_wdata_i"]
    before, result = start["out"], response["out"]
    reset = not response["in"]["rst_n"]

    # Only a completed, immediately following read of the same word counts.
    readback = None
    if t + 2 in done:
        following = cycles[t + 2]["in"]
        if not following["cfg_we_i"] and following["cfg_addr_i"] == address:
            readback = cycles[t + 3]["out"]["cfg_rdata_o"]

    if address not in MASKS:
        if address in HOLES and data and not reset:
            if all(visible(before, a) == visible(result, a) != 0 for a in WORDS):
                seen["CFG_RAZ_WI_1_WRITE"].add(address)
            if readback == 0:
                seen["CFG_RAZ_WI_1_READ"].add(address)
        return

    old = visible(before, address)
    new = visible(result, address)
    mask = MASKS[address]
    if reset:
        if (not response["in"]["cfg_req_i"] and new and new != old and readback == 0
                and visible(cycles[t + 2]["out"], address) == 0):
            hit("SCFG_WRITE_1_RESET")
        return

    if data == ONES and new == mask:
        seen["SCFG_WRITE_1_ONES"].add(address)
        if readback == mask:
            seen["SCFG_READ_1"].add(address)
        if readback is not None and (readback & ~mask) == 0:
            seen["CFG_RAZ_WI_2"].add(address)
    if data == 0 and new == 0:
        seen["SCFG_WRITE_1_ZEROS"].add(address)
    if data == (ONES ^ mask) and old and new == 0 and readback == 0:
        seen["CFG_RAZ_WI_2_ONLY"].add(address)

    if old == 0 and new == mask:
        seen["SCFG_OUT_1_RISE"].add(address)
    if old == mask and new == 0:
        seen["SCFG_OUT_1_FALL"].add(address)
    if old != new:
        index = WORDS.index(address)
        for other in WORDS[max(0, index - 1):index + 2]:
            if other != address and visible(before, other) == visible(result, other) != 0:
                seen["SCFG_WRITE_2"].add((address, other))

        if readback == new and t - 2 in done:
            previous = cycles[t - 2]["in"]
            if (previous["cfg_we_i"] and previous["cfg_addr_i"] == address
                    and previous["cfg_wdata_i"] != data and cycles[t - 1]["in"]["rst_n"]
                    and visible(cycles[t - 2]["out"], address) != old):
                hit("SCFG_READ_1_REPLACE")

    if address in EVENTS:
        selectors = result["esel_o"]
        if (len({s["idx"] for s in selectors}) == 8
                and all(s["mst"] == k % 2 for k, s in enumerate(selectors))):
            hit("SCFG_OUT_1_SELECTORS")
    if address in SLOTS[-4:]:
        slots = result["slot_o"][-4:]
        if (all(s["en"] for s in slots) and len({s["id"] for s in slots}) == 4
                and len({s["msel"] for s in slots}) == 4):
            hit("SCFG_OUT_1_SLOTS")


def sample(cycles, hit):
    """Keep aggregate coverage local to this trace, including both directions of each pair."""
    done = set(completed(cycles))
    seen = defaultdict(set)
    addresses = set()
    mixed = set()
    for t, cycle in enumerate(cycles):
        inputs = cycle["in"]
        if not inputs["rst_n"] or (inputs["cfg_req_i"] and inputs["cfg_we_i"]):
            mixed.clear()
        if t not in done:
            continue
        address = inputs["cfg_addr_i"]
        addresses.add(address)
        sample_bus(cycles, t, done, hit)
        if inputs["cfg_we_i"]:
            sample_write(cycles, t, done, seen, hit)
        elif address in MASKS and cycles[t + 1]["in"]["rst_n"]:
            data = cycles[t + 1]["out"]["cfg_rdata_o"]
            if data == visible(cycle["out"], address) and 0 < data < MASKS[address]:
                mixed.add(address)
                if len(mixed) == len(WORDS):
                    hit("SCFG_READ_1_MIXED")

    if {0x3F000, 0x3FF34} <= addresses:
        hit("CFG_ENV_ADDR_1_FIRST")
    if {0x3FF2C, 0x3FFFC} <= addresses:
        hit("CFG_ENV_ADDR_1_LAST")
    if addresses.issuperset(ADDRESSES):
        hit("CFG_ENV_ADDR_1_ALL")

    pairs = set(zip(WORDS, WORDS[1:]))
    if seen["SCFG_WRITE_2"].issuperset(pairs | {(b, a) for a, b in pairs}):
        hit("SCFG_WRITE_2")
    for name in ("SCFG_WRITE_1_ONES", "SCFG_WRITE_1_ZEROS", "SCFG_READ_1",
                 "SCFG_OUT_1_RISE", "SCFG_OUT_1_FALL", "CFG_RAZ_WI_2"):
        if seen[name].issuperset(WORDS):
            hit(name)
    for name in ("CFG_RAZ_WI_1_WRITE", "CFG_RAZ_WI_1_READ"):
        if seen[name].issuperset(HOLES):
            hit(name)
    if all(seen["CFG_RAZ_WI_2_ONLY"].intersection(bank) for bank in BANKS):
        hit("CFG_RAZ_WI_2_ONLY")
