"""Cycle expectations and reusable pin sequences for the first batch."""

import random
from functools import reduce

from ct_lsu_stimulus import Driver

LOCAL = 0x70000
OLD = 0x12345678
NEW = 0x89ABCDF0
LINE = int.from_bytes(bytes(range(0x40, 0x60)), "little")
MASK128 = (1 << 128) - 1
NO_WB = {(name, "we"): 0 for name in ("swr_o", "vwra_o", "vwrb_o")}
NO_EVENT = dict(evt_oor_o=0, evt_unavail_o=0)
NO_RAW = dict(raw_a_o=0, raw_b_o=0)


def pin(path, values):
    return reduce(lambda value, key: value[key], path, values)


def reqs(*active):
    return {("dm_req_o", i, "req"): int(i in active) for i in range(12)}


def commits(*active):
    return {("dm_req_o", i, "commit"): int(i in active) for i in range(12)}


def request(port, tag, row, *, wide=0, mask=None):
    fields = dict(req=1, tag=tag, addr=row, wide=wide, we=int(mask is not None))
    if mask is not None:
        fields["wmask"] = mask
    return {("dm_req_o", port, field): value for field, value in fields.items()}


def commit(port, tag):
    return {("dm_req_o", port, "commit"): 1, ("dm_req_o", port, "ctag"): tag}


def quiet(*, idle=None):
    result = reqs() | commits() | NO_WB | NO_EVENT | NO_RAW | dict(stall_o=0, st_pend_o=0)
    if idle is not None:
        result["idle_o"] = idle
    return result


def scalar(reg, data):
    return NO_WB | {("swr_o", "we"): 1, ("swr_o", "stg"): 7, ("swr_o", "dst", "cls"): 0,
                    ("swr_o", "dst", "idx"): reg, ("swr_o", "data"): data}


def vector(lane, dest, data):
    name = ("vwra_o", "vwrb_o")[lane]
    return NO_WB | {(name, "we"): 1, (name, "data"): data, (name, "byp"): 0,
                    (name, "stg"): 7, **{(name, "sel", key): value for key, value in dest.items()}}


def addr_for(lane, address):
    return tuple(address if i == lane else 0 for i in range(3))


class Trial:
    """Drive cycles with explicit pin predicates and hand-calculated output values."""

    def __init__(self, ports, checks, nbr=7, seed=9827):
        self.driver = Driver(ports, random.Random(seed), nbr=nbr)
        self.checks = checks
        self.witnesses = []

    def tick(self, packet=None, *, want=None, step=None, issue=None, grants=None, returns=None,
             words=(), inputs=None, **drive):
        # Input predicates describing the intended cycle are evaluated in sample().
        expect = dict(inputs or {})
        if drive.get("rst_n", 1):
            expect[("nbr_i",)] = self.driver.nbr
        for field in ("rst_n", "quiesce", "long_wait"):
            if field in drive and (field != "rst_n" or drive[field] == 0):
                expect[(field if field == "rst_n" else field + "_i",)] = drive[field]
        if step is None and drive.get("rst_n", 1) and drive.get("advance") is False:
            step = 0
        if step is not None:
            expect[("pipe_i", "step")] = step
        if issue is not None:
            expect[("pipe_i", "iss")] = int(issue)
        if issue and packet is not None:
            expect[("ctl_i",)] = packet.ctl
            expect[("pipe_i", "seq")] = self.driver.seq
        if drive.get("rst_n", 1) and (e1 := self.driver.stages[1]) is not None:
            for lane, ctl in enumerate(e1.ctl):
                if ctl["op"] != self.driver.none:
                    expect[("addr_i", lane)] = e1.address[lane]
        if grants is not None:
            for port in range(12):
                expect[("dm_rsp_i", port, "gnt")] = int(port in grants)
                if port in grants:
                    expect[("dm_rsp_i", port, "gtag")] = grants[port]
        if returns is not None:
            for port in range(12):
                expect[("dm_rsp_i", port, "rvalid")] = int(port in returns)
                if port in returns:
                    tag, data, mask = returns[port]
                    expect[("dm_rsp_i", port, "rtag")] = tag
                    expect[("dm_rsp_i", port, "rdata")] = (data, mask)
        self.checks.append((expect, want or {}, words))
        outputs = yield from self.driver.tick(packet, want=want, **drive)
        for port, lane, expected in words:
            actual = (outputs["dm_req_o"][port]["wdata"] >> (32 * lane)) & 0xffffffff
            assert actual == expected, f"LSU_WDATA port {port} word {lane}: {actual:#x} != {expected:#x}"
        return outputs

    def start(self, **drive):
        yield from self.tick(rst_n=0, **drive)

    def issue(self, packet, **options):
        return (yield from self.tick(packet, step=1, issue=True, **options))

    def bubbles(self, count, **options):
        for _ in range(count):
            yield from self.tick(step=1, issue=False, **options)

    def drain(self, **options):
        for _ in range(128):
            if not any(self.driver.stages):
                break
            yield from self.tick(**options)
        else:
            raise AssertionError("directed trace failed to drain")
        yield from self.tick(step=1, issue=False, want=quiet(idle=1))

    def reach(self, packet, stage, **options):
        for _ in range(128):
            if self.driver.stages[stage] is packet:
                return
            yield from self.tick(**options)
        raise AssertionError(f"packet did not reach E{stage}")


def matches(cycles, checks):
    if len(cycles) != len(checks):
        return False
    for cycle, (inputs, outputs, words) in zip(cycles, checks):
        for path, value in inputs.items():
            actual = pin(path, cycle["in"])
            if isinstance(value, tuple):
                data, mask = value
                if (actual ^ data) & mask:
                    return False
            elif actual != value:
                return False
        for path, value in outputs.items():
            actual = pin(path, cycle["out"]) if isinstance(path, tuple) else cycle["out"][path]
            if actual != value:
                return False
        for port, lane, value in words:
            data = cycle["out"]["dm_req_o"][port]["wdata"]
            if (data >> (32 * lane)) & 0xffffffff != value:
                return False
    return True


def load_packet(d, op, lane, address, reg=3):
    dest = dict(file=1 if op == "Q" else 0, idx=reg, mask=1)
    kwargs = {"lda" if lane == 0 else "ldb": op, "addr": addr_for(lane, address)}
    if op in ("W", "S8", "U8", "S16", "U16"):
        kwargs["sdst"] = dict(cls=0, idx=reg)
    if op in ("Q", "V128", "V256"):
        kwargs["vdst_a" if lane == 0 else "vdst_b"] = dest
    return d.packet(**kwargs)


def store_packet(d, op, address, data):
    if op in ("S8", "S16"):
        return d.packet(lda=op, subword=True, addr=addr_for(0, address), sb_i=data)
    source = {"W": "st_i", "Q": "vq_i", "V128": "vs_i", "V256": "vs_i",
              "CV4": "cv4_i", "CV6": "cv6_i"}[op]
    return d.packet(st=op, addr=addr_for(2, address), **{source: data})


def read_result(packet, op, lane, data):
    raw = NO_RAW.copy()
    if op in ("RAW", "V256"):
        raw[("raw_a_o", "raw_b_o")[lane]] = data
    if op == "RAW":
        return raw | NO_WB
    if op in ("Q", "V128", "V256"):
        return raw | vector(lane, packet.ctl[lane]["vdst"], data)
    dest = packet.ctl[lane]["sdst"]
    return raw | scalar(dest["idx"], data) | {("swr_o", "dst", "cls"): dest["cls"]}


def load_writebacks(packet, *reads):
    """Combine E7 expectations for the active load slots of one packet."""
    outputs = NO_WB | NO_RAW
    for op, lane, data in reads:
        name = "swr_o" if op in ("W", "S8", "U8", "S16", "U16") else ("vwra_o", "vwrb_o")[lane]
        raw = ("raw_a_o", "raw_b_o")[lane]
        outputs.update({key: value for key, value in read_result(packet, op, lane, data).items()
                        if key == raw or isinstance(key, tuple) and key[0] == name})
    return outputs


def rdata(port, tag, data, row, wide):
    mask = (1 << 256) - 1 if wide else MASK128 << (128 * (row & 1))
    return {port: (tag, data, mask)}


def single_read(t, op, address, line, data, *, lane=0, reg=3, available=True, prefix=0,
                hold=0, dest=None, sdst=None, seq=0, initialize=True):
    """Isolated read, including address decode, grant, return and E7 use."""
    d = t.driver
    if available and initialize:
        d.memory.set_line(address, line)
    packet = load_packet(d, op, lane, address, reg)
    if dest is not None:
        packet.ctl[lane]["vdst"] = dest
    if sdst is not None:
        packet.ctl[lane]["sdst"] = sdst
    for _ in range(prefix):
        yield from t.issue(d.packet())
    tag = (seq + prefix) * 4 + lane
    direction = ((address >> 16) & 3)
    port = 3 * direction + lane
    wide = int(op in ("V256", "RAW"))
    row = (address & 0xffff) >> 4
    if wide:
        row &= ~1
    yield from t.issue(packet, want=reqs() | NO_WB)
    for _ in range(hold):
        yield from t.tick(advance=False, want=reqs() | NO_EVENT | dict(idle_o=0))
    yield from t.tick(step=1, want=reqs() | NO_EVENT | dict(idle_o=0))
    yield from t.tick(step=1, want=reqs() | dict(evt_oor_o=int(address < 0x40000),
                                               evt_unavail_o=int(not available), stall_o=0))
    yield from t.tick(step=1, want=reqs() | NO_EVENT)
    app = reqs(port) | request(port, tag, row, wide=wide) if available else reqs()
    yield from t.tick(step=1, want=app | commits() | NO_WB | NO_EVENT)
    yield from t.tick(step=1, grants={port: tag} if available else {},
                      want=reqs() | (commit(port, tag) if available else commits()) | dict(stall_o=0))
    yield from t.tick(step=1, returns=rdata(port, tag, line, row, wide) if available else {},
                      want=reqs() | NO_WB | NO_RAW)
    yield from t.tick(step=1, want=read_result(packet, op, lane, data))
    yield from t.tick(step=1, want=quiet(idle=1))
    return packet
