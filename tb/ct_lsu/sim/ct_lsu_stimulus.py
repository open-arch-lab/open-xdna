"""Packet sources and a responding data-memory peer for directed and random tests."""

import random
from dataclasses import dataclass

from ct_lsu_env import LOAD_A, LOAD_B, STORE, SUBWORD, scalar_destinations, vector_destinations


def reset(ports, rng, cycles=1, *, nbr=0):
    """Start a trace with no outstanding peer responses; use Driver for in-flight reset."""
    trace = []
    for cycle in range(cycles):
        x = ports.noise(rng, rst_n=0, nbr_i=nbr if not cycle else rng.randrange(8))
        for rsp in x["dm_rsp_i"]:
            rsp.update(gnt=0, rvalid=0)
        trace.append(x)
    return trace


def direction(address):
    return ((address >> 16) | (4 if address < 0x40000 else 0)) - 4


@dataclass(eq=False)
class Packet:
    ctl: list
    address: tuple
    data: dict


class Memory:
    """DMARB_GNT/ACC/RD, with configurable losses to other sources of bank traffic."""

    def __init__(self, rng, latency):
        self.rng = rng
        self.lines = {}
        self.last = []
        self.reads = [{} for _ in range(latency)]

    def line(self, direction, row):
        key = direction, row
        if key not in self.lines:
            self.lines[key] = self.rng.getrandbits(256)
        return self.lines[key]

    def set_line(self, address, data):
        """Set the SRAM's 32-byte line containing this byte address."""
        self.lines[direction(address), (address & 0xffff) >> 5 << 1] = data

    def respond(self, responses, grant):
        for i, rsp in enumerate(responses):
            rsp.update(gnt=0, rvalid=0)
            item = self.reads[0].get(i)
            if item is not None:
                tag, data, mask = item
                rsp.update(rvalid=1, rtag=tag, rdata=(rsp["rdata"] & ~mask) | (data & mask))
        occupied = set()
        for i, req in enumerate(self.last):
            if not req["req"]:
                continue
            row, direction = req["addr"], i // 3
            bank = (direction, row >> 10, row & 1)
            banks = {bank}
            if req["wide"]:
                banks.add((direction, row >> 10, 1 - (row & 1)))
            if not banks & occupied and grant(i, req):
                occupied.update(banks)
                responses[i].update(gnt=1, gtag=req["tag"])

    def accept(self, responses, requests, reset):
        """Snapshot reads at cycle start, then apply committed writes."""
        incoming = {}
        writes = []
        if not reset:
            for i, req in enumerate(self.last):
                rsp, commit = responses[i], requests[i]
                if not (req["req"] and rsp["gnt"] and rsp["gtag"] == req["tag"]
                        and commit["commit"] and commit["ctag"] == req["tag"]):
                    continue
                d, addr = i // 3, req["addr"]
                row = addr & ~1
                if req["we"]:
                    writes.append((d, row, req))
                else:
                    mask = ((1 << 256) - 1 if req["wide"]
                            else ((1 << 128) - 1) << (128 * (addr & 1)))
                    incoming[i] = req["tag"], self.line(d, row), mask
            for d, row, req in writes:
                original = self.line(d, row)
                valid = req["wmask"] & (255 if req["wide"] else 15 << (4 * (req["addr"] & 1)))
                mask = sum(0xffffffff << (32 * word) for word in range(8) if valid & (1 << word))
                self.lines[d, row] = (original & ~mask) | (req["wdata"] & mask)
        self.last = [] if reset else requests
        self.reads.pop(0)
        self.reads.append(incoming)


class Driver:
    """Drive whole packets. Use yield from for every method that consumes cycles."""

    def __init__(self, ports, rng, nbr=7):
        self.ports, self.rng, self.nbr = ports, rng, nbr
        self.names = ports.names
        self.none = self.names["CT_LS_NONE"]
        self.memory = Memory(random.Random(rng.getrandbits(64)), ports.params["DM_RD_LAT"])
        self.stages = [None] * 12
        self.access = set()
        self.seq = 0
        self.started = False
        self.inputs = None
        self._soft_reset_pending = False

    def control(self, name, lane, dst=None, subword=False):
        """Make a slot control from an enum suffix, with noise in unused fields."""
        allowed = SUBWORD if lane == 0 and subword else (LOAD_A, LOAD_B, STORE)[lane]
        if name != "NONE" and name not in allowed:
            raise ValueError(f"CT_LS_{name} is invalid in channel {lane}")
        kind = self.ports.types["ct_ls_ctl_t"]
        width = sum(self.ports.width(f) for f in kind["fields"])
        item = self.ports.element(self.ports.inputs["ctl_i"])
        ctl = self.ports.unpack(item, self.rng.getrandbits(width))
        op = self.names["CT_LS_" + name]
        ctl["op"] = op
        if name != "NONE":
            ctl["st"] = int(lane == 2 or subword)
        if lane == 0 and not subword and name in ("W", "S8", "U8", "S16", "U16"):
            ctl["sdst"] = dst if dst is not None else self.rng.choice(list(scalar_destinations(self.ports, op)))
        if lane != 2 and name in ("Q", "V128", "V256"):
            ctl["vdst"] = dst if dst is not None else self.rng.choice(list(vector_destinations(self.ports, op, lane)))
        return ctl

    def packet(self, lda="NONE", ldb="NONE", st="NONE", *, addr=None, subword=False,
               sdst=None, vdst_a=None, vdst_b=None, **data):
        """Assemble an issued packet; e.g. packet(lda="S8", subword=True, sb_i=0x55)."""
        ctl = [self.control(lda, 0, sdst if sdst is not None else vdst_a, subword),
               self.control(ldb, 1, vdst_b), self.control(st, 2)]
        if addr is None:
            addr = tuple(self.rng.getrandbits(20) for _ in range(3))
        fields = {name: self.ports.random(self.ports.inputs[name], self.rng)
                  for name in ("st_i", "vs_i", "vq_i", "sb_i", "cv4_i", "cv6_i")}
        if data.keys() - fields.keys():
            raise ValueError(f"unknown packet operand: {sorted(data.keys() - fields.keys())}")
        return Packet(ctl, tuple(addr), fields | data)

    def operands(self, values):
        if (packet := self.stages[1]) is not None:
            for lane, ctl in enumerate(packet.ctl):
                if ctl["op"] != self.none:
                    values["addr_i"][lane] = packet.address[lane]
        for stage, signal, kinds in ((1, "st_i", ("W",)), (1, "vs_i", ("V128", "V256")),
                                     (2, "vq_i", ("Q",)), (4, "cv4_i", ("CV4",)),
                                     (6, "cv6_i", ("CV6",))):
            packet = self.stages[stage]
            if packet is not None and packet.ctl[2]["op"] in {self.names["CT_LS_" + k] for k in kinds}:
                values[signal] = packet.data[signal]
        packet = self.stages[7]
        if packet is not None and packet.ctl[0]["st"] and packet.ctl[0]["op"] != self.none:
            values["sb_i"] = packet.data["sb_i"]

    def next_access(self):
        """Ports the controller must wait for after the next pipeline advance."""
        e4, e6, e10 = (self.stages[i] for i in (4, 6, 10))
        work = []
        if e4 is not None:
            work.extend((i, e4.address[i]) for i in (0, 1) if e4.ctl[i]["op"] != self.none)
        if e4 is not None and e4.ctl[2]["op"] not in (self.none, self.names["CT_LS_CV6"]):
            work.append((2, e4.address[2]))
        elif e6 is not None and e6.ctl[2]["op"] == self.names["CT_LS_CV6"]:
            work.append((2, e6.address[2]))
        elif e10 is not None and e10.ctl[0]["st"] and e10.ctl[0]["op"] in {
                self.names["CT_LS_" + k] for k in SUBWORD}:
            work.append((2, e10.address[0]))
        return {3 * d + i for i, addr in work if (d := direction(addr)) < 4
                and (d == 3 or self.nbr & (1 << d))}

    def tick(self, packet=None, *, advance=True, grant=1.0, long_wait=0, quiesce=0,
             rst_n=1, peer_reset=False, want=None, alter=None):
        """Drive one cycle and return its actual outputs.

        A packet is offered for issue if the cycle can advance. grant is a probability
        or a function of (port index, previous request), evaluated only for pending
        requests. want is a dictionary of hand-calculated outputs and field paths.
        alter is an optional input edit for a deliberate assumption violation.
        """
        if rst_n and not self.started:
            raise ValueError("start the trace with a reset cycle")
        if not rst_n and self._soft_reset_pending:
            quiesce = 1
        self.ports.dm_line = self.memory.line
        current = self.ports.now() if self.started else None
        x = self.ports.noise(self.rng, nbr_i=self.nbr, rst_n=rst_n)
        if not self.started:
            x["nbr_i"] = getattr(self.ports, "lsu_last_neighbor", self.nbr)
        choose = grant if callable(grant) else lambda i, req: self.rng.random() < grant
        self.memory.respond(x["dm_rsp_i"], choose)
        if rst_n:
            for i in tuple(self.access):
                rsp, req = x["dm_rsp_i"][i], current["dm_req_o"][i]
                if rsp["gnt"] and req["commit"] and rsp["gtag"] == req["ctag"]:
                    self.access.remove(i)
            step = int(advance and not quiesce and not self.access)
            issue = bool(step and packet is not None)
            x["pipe_i"].update(step=step, iss=int(issue))
            x.update(long_wait_i=int(long_wait), quiesce_i=int(quiesce))
            if issue:
                x["pipe_i"]["seq"] = self.seq
                x["ctl_i"] = packet.ctl
            self.operands(x)
        elif quiesce:
            x["quiesce_i"] = 1

        if alter is not None:
            alter(x)
        y = yield (x, want) if want is not None else x
        self.inputs = x
        self.memory.accept(x["dm_rsp_i"], y["dm_req_o"], peer_reset or not self.started)
        self.started = True
        if rst_n and not x["quiesce_i"]:
            self._soft_reset_pending = False
        if not rst_n:
            self.seq = 0
            self.stages = [None] * 12
            self.access.clear()
        elif step:
            self.access = self.next_access()
            self.stages = [None, packet if issue else None, *self.stages[1:11]]
            self.seq = (self.seq + int(issue)) & 15
        return y

    def reset(self, cycles=1, *, nbr=None, quiesce=0, **options):
        """Keep the peer alive through core reset unless peer_reset=True is passed."""
        for _ in range(cycles):
            yield from self.tick(rst_n=0, quiesce=quiesce, **options)
            if nbr is not None:
                self.nbr = nbr

    def issue(self, packet, *, limit=128, **options):
        """Offer a packet until it enters E1."""
        for _ in range(limit):
            yield from self.tick(packet, **options)
            if self.inputs["pipe_i"]["iss"]:
                return
        raise AssertionError("packet did not issue")

    def reach(self, packet, stage, *, limit=128, **options):
        """Advance until the start of the specified execution stage of packet."""
        for _ in range(limit):
            if self.stages[stage] is packet:
                return
            yield from self.tick(**options)
        raise AssertionError(f"packet did not reach E{stage}")

    def hold(self, cycles=1, *, packet=None, stage=None, **options):
        """Hold the pipeline for cycles, optionally after reaching the selected stage."""
        if stage is not None:
            yield from self.reach(packet, stage)
        for _ in range(cycles):
            yield from self.tick(advance=False, **options)

    def transfer(self, packet, *, port, stage=5, limit=128, **options):
        """Issue one packet and wait for its committed grant at port in the given stage."""
        yield from self.issue(packet, **options)
        yield from self.reach(packet, stage, **options)
        for _ in range(limit):
            if self.stages[stage] is not packet:
                break
            y = yield from self.tick(**options)
            rsp, req = self.inputs["dm_rsp_i"][port], y["dm_req_o"][port]
            if rsp["gnt"] and req["commit"] and rsp["gtag"] == req["ctag"]:
                return y
        raise AssertionError(f"no committed grant at port {port}")

    def drain(self, limit=128):
        """Release any soft reset and advance bubbles until all 11 stages have emptied."""
        for _ in range(limit):
            if not self._soft_reset_pending and not any(self.stages) and self.ports.now()["idle_o"]:
                return
            yield from self.tick()
        raise AssertionError("LSU did not drain")

    def soft_reset(self, cycles=4, *, grant=1.0, limit=128):
        """Wait for idle, then hold quiesce through reset and any adjacent reset cycles."""
        for _ in range(limit):
            y = yield from self.tick(grant=grant, quiesce=1)
            if y["idle_o"]:
                self._soft_reset_pending = True
                yield from self.reset(cycles, grant=grant)
                return
        raise AssertionError("LSU did not become idle during quiesce")


def random_packet(driver, hot):
    rng = driver.rng
    lda = rng.choice(("NONE", *LOAD_A, *SUBWORD))
    subword = lda in SUBWORD and rng.random() < 0.55
    ldb = rng.choice(("NONE", *LOAD_B))
    st = rng.choice(("NONE", *STORE))

    def address():
        if rng.random() < 0.33:
            return rng.getrandbits(20)
        return hot + rng.randrange(32)

    return driver.packet(lda, ldb, st, addr=tuple(address() for _ in range(3)), subword=subword)


def collision_packets(driver, hot):
    """Put an E11, E7 and E5 write into the same batch, with overlapping reads."""
    rng = driver.rng
    same = tuple(hot + rng.randrange(32) for _ in range(3))
    older = driver.packet(rng.choice(SUBWORD), "V256", subword=True, addr=same)
    middle = driver.packet("W", "V128", "CV6", addr=same)
    younger = driver.packet("V128", "V256", "W", addr=same)
    return [older, *(random_packet(driver, hot) for _ in range(3)), middle,
            random_packet(driver, hot), younger]


def random_trace(ports, rng):
    """Mix bank collisions, retries, held operands and resets over independent phases."""
    driver = Driver(ports, rng)
    yield from driver.reset(nbr=rng.randrange(8))
    issue_end = grant_end = hold_end = wait_end = 0
    burst = []
    offered = None
    for cycle in range(6500):
        if cycle >= issue_end:
            issue_end = cycle + rng.randint(44, 173)
            issue_rate = rng.choice((0.24, 0.65, 0.95, 1.0))
            hot = rng.randrange(0x40000, 0x80000, 32)
        if cycle >= grant_end:
            grant_end = cycle + rng.randint(23, 103)
            grant_rate = rng.choice((0.15, 0.42, 0.82, 1.0, 1.0))
        if cycle >= hold_end:
            hold_end = cycle + rng.randint(36, 96)
            advance_rate = rng.choice((0.52, 0.80, 0.95, 1.0))
        if cycle >= wait_end:
            wait_end = cycle + rng.randint(17, 80)
            wait_rate = rng.choice((0.0, 0.06, 0.35, 0.8))
        if rng.random() < 0.013:
            yield from driver.reset(nbr=rng.randrange(8), peer_reset=rng.random() < 0.4, grant=grant_rate)
            burst.clear()
            offered = None
            continue
        if rng.random() < 0.004:
            yield from driver.soft_reset(rng.randint(4, 7), grant=grant_rate)
            driver.nbr = rng.randrange(8)
            burst.clear()
            offered = None
            continue
        if offered is None:
            if not burst and rng.random() < 0.035:
                burst = collision_packets(driver, hot)
            if burst:
                offered = burst.pop(0)
            elif rng.random() < issue_rate:
                offered = random_packet(driver, hot)
        yield from driver.tick(offered, advance=rng.random() < advance_rate, grant=grant_rate,
                               long_wait=rng.random() < wait_rate)
        if driver.inputs["pipe_i"]["iss"]:
            offered = None
    yield from driver.drain()
    yield from driver.reset(peer_reset=True)


def violations(ports):
    """Each generator changes one constraint while keeping the other inputs legal."""
    rng = random.Random(2)

    def trace(rule):
        driver = Driver(ports, rng)
        yield from driver.reset()
        yield from driver.tick()
        if rule == "LSU_ENV_GNT":
            yield from driver.tick(advance=False, alter=lambda x: x["dm_rsp_i"][0].update(gnt=1))
        elif rule == "LSU_ENV_RD":
            yield from driver.tick(alter=lambda x: x["dm_rsp_i"][0].update(rvalid=1))
        elif rule == "LSU_ENV_NBR":
            yield from driver.tick(alter=lambda x: x.update(nbr_i=6))
        elif rule == "PIPE_ENV_STEP":
            packet = driver.packet(lda="W")
            yield from driver.tick(packet, alter=lambda x: x["pipe_i"].update(seq=1))
        elif rule == "PIPE_ENV_CTL":
            packet = driver.packet(lda="W")
            yield from driver.tick(packet, alter=lambda x: x["ctl_i"][1].update(op=ports.names["CT_LS_W"]))
        elif rule == "PIPE_ENV_OPND":
            yield from driver.issue(driver.packet(lda="W"))
            yield from driver.hold()
            yield from driver.tick(alter=lambda x: x["addr_i"].__setitem__(0, x["addr_i"][0] ^ 1))
        elif rule == "PIPE_ENV_QUIESCE":
            yield from driver.tick(quiesce=1)
            yield from driver.tick(advance=False)

    return {rule: trace(rule) for rule in (
        "LSU_ENV_GNT", "LSU_ENV_RD", "LSU_ENV_NBR", "PIPE_ENV_STEP",
        "PIPE_ENV_CTL", "PIPE_ENV_OPND", "PIPE_ENV_QUIESCE",
    )}
