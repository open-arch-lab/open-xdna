"""Address, width, memory data and visibility scenarios."""

from ct_lsu_part1_common import (
    LINE, LOCAL, MASK128, NEW, NO_EVENT, NO_WB, OLD, addr_for, commit, commits,
    load_packet, quiet, read_result, reqs, request, scalar, single_read, store_packet,
)

LOAD_WIDTH = dict(B8=("U8", 1), B16=("U16", 2), B32=("W", 4), B128=("Q", 16), B256=("V256", 32))
STORE_BYTES = dict(W=4, Q=16, V128=16, V256=32, CV4=32, CV6=32, S8=4, S16=4)
STORES = ("W", "Q", "V128", "V256", "CV4", "CV6", "S8", "S16")
OLD_ROW = sum((OLD + i) << (32 * i) for i in range(8))
NEW_ROW = sum((0x89ABCDEF + i) << (32 * i) for i in range(8))


def alignment(t, width):
    op, size = LOAD_WIDTH[width]
    pattern = bytes(range(0x40, 0x60))
    for offset in range(32):
        start = offset // size * size
        value = int.from_bytes(pattern[start:start + size], "little")
        yield from t.start()
        yield from single_read(t, op, 0x74000 + offset, LINE, value)


def windows(t, window):
    for endpoint, value in ((0, 0x51 + window), (0xffff, 0xa1 + window)):
        yield from t.start()
        address = (window << 16) | endpoint
        line = value << (8 * (address & 31))
        yield from single_read(t, "U8", address, line, value)


def neighbors(t, bitmap):
    yield from t.start()
    for d in range(4):
        line = LINE ^ (d << 138)
        present = d == 3 or (bitmap >> d) & 1
        yield from single_read(t, "Q", 0x40010 + (d << 16), line, line >> 128 if present else 0,
                               available=bool(present), seq=d)


def unavailable(t, address, op):
    yield from t.start()
    yield from single_read(t, op, address, 0, 0, available=False)
    yield from t.drain()


def unavailable_subword(t):
    d = t.driver
    yield from t.start()
    yield from t.issue(store_packet(d, "S8", 0x00005, 0xAB), want=quiet(idle=1))
    yield from t.tick(step=1, want=quiet(idle=0))
    yield from t.tick(step=1, want=quiet(idle=1) | dict(evt_oor_o=1, evt_unavail_o=1))
    yield from t.bubbles(10, want=quiet(idle=1))


def request_read(t, op, lanes):
    for lane in lanes:
        for d in range(4):
            yield from t.start()
            offset = 21
            size = dict(U8=1, U16=2, W=4, Q=16, V128=16, V256=32, RAW=32)[op]
            start = offset // size * size
            value = (LINE >> (8 * start)) & ((1 << (8 * size)) - 1)
            yield from single_read(t, op, 0x40000 + (d << 16) + offset, LINE, value, lane=lane)


def write_shape(port, tag, address, op, data):
    size = STORE_BYTES[op]
    offset = (address & 31) // size * size
    row = (address & 0xffff) >> 4
    if size == 32:
        row &= ~1
    low_word = offset // 4
    mask = ((1 << (size // 4)) - 1) << low_word
    words = tuple((port, low_word + i, (data >> (32 * i)) & 0xffffffff)
                  for i in range(size // 4))
    return reqs(port) | request(port, tag, row, wide=int(size == 32), mask=mask), words


def store_then_read(t, op, address, source, written, *, old_row=OLD_ROW, e7=False):
    d = t.driver
    port = ((address >> 16) & 3) * 3 + 2
    d.memory.set_line(address, old_row)
    packet = store_packet(d, op, address, source)
    yield from t.issue(packet)
    if op in ("S8", "S16"):
        yield from t.reach(packet, 4)
        yield from t.tick(step=1, want=reqs(port - 2) | request(port - 2, 0, (address & 0xffff) >> 4))
        yield from t.tick(step=1, want=reqs() | commit(port - 2, 0), grants={port - 2: 0})
    if e7:
        yield from t.reach(packet, 7)
        yield from t.tick(step=1, want=NO_WB, inputs={("sb_i",): source})
    stage = 10 if op in ("S8", "S16") else 6 if op == "CV6" else 4
    yield from t.reach(packet, stage)
    shape, words = write_shape(port, 2, address, op, written)
    yield from t.tick(step=1, want=shape, words=words)
    yield from t.tick(step=1, want=reqs() | commit(port, 2) | dict(stall_o=0), grants={port: 2})
    yield from t.drain()
    # Read a full line to check each enabled word and every preserved neighbor.
    size = STORE_BYTES[op]
    offset = (address & 31) // size * size
    mask = ((1 << (8 * size)) - 1) << (8 * offset)
    new_row = (old_row & ~mask) | ((written << (8 * offset)) & mask)
    observer = load_packet(d, "V256", 0, address & ~31)
    yield from t.issue(observer)
    yield from t.reach(observer, 4)
    yield from t.tick(step=1, want=reqs(port - 2) | request(port - 2, 4, (address & 0xffff) >> 4 & ~1, wide=1))
    yield from t.reach(observer, 7)
    yield from t.tick(step=1, want=read_result(observer, "V256", 0, new_row))
    yield from t.drain()


def write_family(t, op, directions, source_case=False):
    d = t.driver
    for direction in directions:
        yield from t.start()
        addr = 0x40015 + (direction << 16)
        if source_case:
            values = {name: int.from_bytes(bytes(range(start, start + size)), "little")
                      for name, start, size in (("st_i", 0x10, 4), ("vq_i", 0x20, 16),
                                                ("vs_i", 0x40, 32), ("cv4_i", 0x60, 32),
                                                ("cv6_i", 0x80, 32))}
            # All the source buses carry distinct values at every driven store stage.
            base = d.operands
            def source_buses(x):
                x.update(values)
                base(x)
            d.operands = source_buses
        else:
            values = dict(st_i=0x1267a3f0, vq_i=LINE >> 128, vs_i=LINE, cv4_i=LINE ^ 0x11, cv6_i=LINE ^ 0x22)
        source = {"W": values["st_i"], "Q": values["vq_i"], "V128": values["vs_i"],
                  "V256": values["vs_i"], "CV4": values["cv4_i"], "CV6": values["cv6_i"],
                  "S8": 0xABCD, "S16": 0xABCD}[op]
        merged = {"S8": 0x1234CD78, "S16": 0x1234ABCD}.get(op, source)
        size = STORE_BYTES[op]
        old_row = (OLD_ROW & ~(0xffffffff << 160)) | (OLD << 160)
        yield from store_then_read(t, op, addr, source, merged & ((1 << (8 * size)) - 1), old_row=old_row)
        if source_case:
            d.operands = base


def req_valid(t, scenario):
    d = t.driver
    yield from t.start()
    if scenario == "READ":
        yield from single_read(t, "Q", 0x74010, LINE, LINE >> 128, prefix=1)
    elif scenario == "WRITE":
        yield from store_then_read(t, "W", 0x70014, 0x1267a3f0, 0x1267a3f0)
    else:
        p = load_packet(d, "W", 0, LOCAL)
        d.memory.set_line(LOCAL, LINE)
        yield from t.issue(p)
        yield from t.reach(p, 4)
        yield from t.tick(step=1, want=reqs(9) | request(9, 0, 0))
        yield from t.tick(step=1, want=reqs() | commit(9, 0), grants={9: 0})
        yield from t.tick(step=1, want=reqs() | commits() | NO_WB)
        yield from t.tick(step=1, want=reqs() | commits() | scalar(3, 0x43424140))
    yield from t.drain()


def scalar_wb(t, op, offsets, values, reg):
    width = {"W": 4, "S8": 1, "U8": 1, "S16": 2, "U16": 2}[op]
    mask = (1 << (8 * width)) - 1
    for offset in offsets:
        for value in values:
            yield from t.start()
            low = (offset // width * width) * 8
            line = (LINE & ~(mask << low)) | (value << low)
            result = value
            if op.startswith("S") and value & (1 << (width * 8 - 1)):
                result = (0xffffffff ^ mask) | value
            yield from single_read(t, op, LOCAL + offset, line, result, reg=reg)


def vector_wb(t, op, lanes, offset=0, line=LINE, dest=None):
    for lane in lanes:
        yield from t.start()
        value = line if op in ("RAW", "V256") else (line >> (128 if offset & 16 else 0)) & MASK128
        yield from single_read(t, op, LOCAL + offset, line, value, lane=lane, dest=dest)


def subword_position(t, op, position):
    yield from t.start()
    source, width, offset = ((0xABCDEF91, 8, position) if op == "S8"
                             else (0xABCD8192, 16, 2 * position + 1))
    mask = ((1 << width) - 1) << (width * position)
    word = (OLD & ~mask) | ((source << (width * position)) & mask)
    yield from store_then_read(t, op, LOCAL + 20 + offset, source, word,
                               old_row=(OLD_ROW & ~(0xffffffff << 160)) | (OLD << 160))


def subword_source(t):
    d = t.driver
    yield from t.start()
    p = store_packet(d, "S8", LOCAL + 5, 0xAB)
    d.memory.set_line(LOCAL, OLD << 32)
    yield from t.issue(p)
    yield from t.reach(p, 4)
    yield from t.tick(step=1, want=reqs(9))
    for stage, byte in ((5, 0x11), (6, 0x22), (7, 0xAB), (8, 0xCC)):
        assert d.stages[stage] is p
        yield from t.tick(step=1, alter=lambda x, b=byte: x.update(sb_i=b),
                          inputs={("sb_i",): byte}, want=reqs() | NO_WB)
    yield from t.tick(step=1, want=reqs())
    shape, words = write_shape(11, 2, LOCAL + 5, "S8", 0x1234AB78)
    yield from t.tick(step=1, want=shape, words=words)
    yield from t.tick(step=1, want=reqs() | commit(11, 2), grants={11: 2})
    yield from observe_word(t, LOCAL + 4, 0x1234AB78)


def observe_word(t, address, value, *, first_after_reset=False):
    d = t.driver
    packet = load_packet(d, "W", 0, address, reg=17)
    yield from t.issue(packet)
    if first_after_reset:
        port = 3 * ((address >> 16) & 3)
        yield from t.reach(packet, 4)
        yield from t.tick(step=1, want=reqs(port) | request(port, 0, (address & 0xffff) >> 4))
        yield from t.tick(step=1, grants={port: 0}, want=reqs() | commit(port, 0))
    yield from t.reach(packet, 7)
    yield from t.tick(step=1, want=scalar(17, value))
    yield from t.drain()


def subword_distance(t, gap):
    d = t.driver
    yield from t.start()
    d.memory.set_line(LOCAL, OLD << 32)
    a = store_packet(d, "S8", LOCAL + 4, 0xAA)
    b = store_packet(d, "S8", LOCAL + 5, 0xBB)
    yield from t.issue(a)
    for _ in range(gap - 1):
        yield from t.issue(d.packet())
    yield from t.issue(b)
    final = 0x1234BB78 if gap < 6 else 0x1234BBAA
    yield from t.reach(a, 10)
    shape, words = write_shape(11, 2, LOCAL + 4, "S8", 0x123456AA)
    yield from t.tick(step=1, want=shape, words=words)
    if gap == 1:
        shape, words = write_shape(11, 6, LOCAL + 4, "S8", final)
        yield from t.tick(step=1, want=shape | commit(11, 2), grants={11: 2}, words=words)
    else:
        before_read = reqs(9) | request(9, gap * 4, 0) if gap == 6 else reqs()
        yield from t.tick(step=int(gap != 6), want=before_read | commit(11, 2), grants={11: 2})
        yield from t.reach(b, 10)
        shape, words = write_shape(11, gap * 4 + 2, LOCAL + 4, "S8", final)
        yield from t.tick(step=1, want=shape, words=words)
    yield from t.tick(step=1, want=commit(11, gap * 4 + 2), grants={11: gap * 4 + 2})
    yield from observe_word(t, LOCAL + 4, final)


class Denials:
    """Cycle-specific per-port denial sequence, renewed after each grant."""

    def __init__(self, delays):
        self.delays = delays
        self.index = {}
        self.remaining = {}

    def __call__(self, port, request):
        i = self.index.get(port, 0)
        remaining = self.remaining.get(port, self.delays[i % len(self.delays)])
        if remaining:
            self.remaining[port] = remaining - 1
            return False
        self.index[port] = i + 1
        self.remaining.pop(port, None)
        return True


def issue_with_denials(t, packet, grant):
    """Record the exact launch of a packet whose issue can be delayed by retries."""
    for _ in range(128):
        seq = t.driver.seq
        yield from t.tick(packet, grant=grant)
        issued = t.driver.stages[1] is packet
        pins, _, _ = t.checks[-1]
        pins[("pipe_i", "step")] = int(issued)
        pins[("pipe_i", "iss")] = int(issued)
        if issued:
            pins[("pipe_i", "seq")] = seq
            pins[("ctl_i",)] = packet.ctl
            return
    raise AssertionError("visibility packet failed to issue")


def denial_pattern(cycles, delays):
    completed = [0] * 12
    denied = [0] * 12
    for previous, current in zip(cycles, cycles[1:]):
        for port, request in enumerate(previous["out"]["dm_req_o"]):
            if not request["req"]:
                continue
            grant = current["in"]["dm_rsp_i"][port]["gnt"]
            if grant != int(denied[port] == delays[completed[port] % len(delays)]):
                return False
            if grant:
                completed[port] += 1
                denied[port] = 0
            else:
                denied[port] += 1
    return not any(denied)


def visibility(t, op, variant, distances):
    d = t.driver
    size = dict(W=1, CV6=2, S8=6)[op]
    overlap = "partial" in variant or ("delay" in variant and op == "S8")
    if overlap and op != "CV6":
        address = LOCAL + (5 if op == "S8" else 4)
    else:
        address = LOCAL if op == "CV6" else LOCAL + 4
    for gap in distances:
        for phase in (range(4) if "delay" in variant else (0,)):
            schedule = (0, 3, 1, 5)
            delays = schedule[phase:] + schedule[:phase] if phase else (0,)
            grant = Denials(delays) if phase else 1.0
            start = len(t.checks)
            yield from t.start()
            initial = OLD_ROW if overlap else (OLD << 32)
            new_word = 0x1234AB79 if op == "S8" and overlap else NEW if overlap else 0x123456AB
            replacement = NEW_ROW if overlap else new_word << 32
            if op != "CV6":
                replacement = (initial & ~(0xffffffff << 32)) | (new_word << 32)
            source = replacement if op == "CV6" else 0xAB if op == "S8" else new_word
            d.memory.set_line(LOCAL, initial)
            store = store_packet(d, op, address, source)
            lane, read_op = (1, "V128") if overlap else (0, "W")
            reader = load_packet(d, read_op, lane, LOCAL if overlap else LOCAL + 4)
            value = initial if gap < size else replacement
            value = (value & MASK128) if overlap else (value >> 32) & 0xffffffff
            if gap == 0:
                store.ctl[lane] = reader.ctl[lane]
                addresses = list(store.address)
                addresses[lane] = reader.address[lane]
                store.address = tuple(addresses)
                packet = store
                yield from t.issue(packet, grant=grant)
            else:
                yield from t.issue(store, grant=grant)
                for _ in range(gap - 1):
                    if "bubbles" in variant:
                        yield from t.tick(step=1, issue=False, grant=grant)
                    else:
                        yield from issue_with_denials(t, d.packet(), grant)
                packet = reader
                yield from issue_with_denials(t, packet, grant)
            yield from t.reach(packet, 7, grant=grant)
            yield from t.tick(grant=grant, want=read_result(packet, read_op, lane, value))
            yield from t.drain(grant=grant)
            if "delay" in variant:
                end = len(t.checks)
                t.witnesses.append(lambda cycles, lo=start, hi=end, expected=delays:
                                   denial_pattern(cycles[lo:hi], expected))
            if overlap:
                yield from single_read(t, "RAW", LOCAL, replacement, replacement, seq=d.seq,
                                       initialize=False)


def supported_controls(t):
    """Exercise the legal controls in the control-types row of the plan."""
    yield from t.start()
    yield from t.issue(t.driver.packet(), want=quiet(idle=1))
    yield from t.bubbles(11, want=quiet(idle=1))
    for lane, ops in ((0, ("W", "S8", "U8", "S16", "U16", "Q", "V128", "V256", "RAW")),
                      (1, ("V128", "V256", "RAW"))):
        for op in ops:
            size = {"W": 4, "S8": 1, "U8": 1, "S16": 2, "U16": 2, "Q": 16,
                    "V128": 16, "V256": 32, "RAW": 32}[op]
            yield from t.start()
            yield from single_read(t, op, LOCAL, LINE, LINE & ((1 << (8 * size)) - 1), lane=lane)
    for name, idx in (("P", 7), ("M", 7), ("DN", 7), ("DJ", 7), ("DC", 7), ("SPC", 4)):
        yield from t.start()
        dest = dict(cls=t.driver.names["CT_RC_" + name], idx=idx)
        yield from single_read(t, "W", LOCAL, LINE, 0x43424140, sdst=dest)
    yield from t.start()
    yield from single_read(t, "V256", LOCAL, LINE, LINE, dest=dict(file=2, idx=8, mask=8))
    for op in STORES:
        yield from write_family(t, op, (3,), source_case=True)
