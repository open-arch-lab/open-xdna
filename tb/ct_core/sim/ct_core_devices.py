"""Models of the peers connected to the external core interfaces."""

from collections import defaultdict
from functools import lru_cache


EMPTY_RSP = dict(gnt=0, gtag=0, rvalid=0, rtag=0, rdata=0)
EMPTY_RESPONSES = (EMPTY_RSP,) * 12


class DataMemory:
    def __init__(self, words, rng, delay):
        self.words = dict(words)
        self.rng = rng
        self.delay = delay
        self.grants = {}
        self.returns = {}
        self.ages = {}
        self.writes = []
        self.transactions = []

    @lru_cache(maxsize=4096)
    def unknown(self, address):
        return (0x4b315efd * (address + 17)) & 0xffffffff

    def word(self, address):
        return self.words.get(address, self.unknown(address))

    def drive(self):
        if not self.grants and not self.returns:
            return EMPTY_RESPONSES
        result = [EMPTY_RSP] * 12
        for port in self.grants.keys() | self.returns.keys():
            response = EMPTY_RSP.copy()
            if port in self.grants:
                response.update(gnt=1, gtag=self.grants[port]["tag"])
            if port in self.returns:
                tag, data = self.returns[port]
                response.update(rvalid=1, rtag=tag, rdata=data)
            result[port] = response
        return result

    def step(self, requests, reset):
        reads, writes = {}, []
        for port, grant in self.grants.items():
            if not requests[port]["commit"]:
                continue
            base = ((4 + port // 3) << 16) | ((grant["addr"] & ~1) << 4)
            if grant["we"]:
                for lane in range(8):
                    if grant["wmask"] & (1 << lane):
                        writes.append((base + 4 * lane, (grant["wdata"] >> (32 * lane)) & 0xffffffff))
            else:
                row = sum(self.word(base + 4 * lane) << (32 * lane) for lane in range(8))
                reads[port] = grant["tag"], row
            self.transactions.append((port, grant["tag"], grant["we"], grant["wide"],
                                      grant["addr"], grant["wmask"] if grant["we"] else None))
        for address, value in writes:
            self.words[address] = value
            self.writes.append((address, value))
        self.returns = {} if reset else reads
        next_grants, next_ages = {}, {}
        used = defaultdict(int)
        for port, request in enumerate(requests):
            if reset or not request["req"]:
                continue
            key = port, request["tag"]
            remaining = None if port in self.grants and request["commit"] else self.ages.get(key)
            if remaining is None:
                remaining = self.delay()
            region = port // 3, request["addr"] >> 10
            bank = 3 if request["wide"] else 1 << (request["addr"] & 1)
            if remaining <= 0 and not used[region] & bank:
                next_grants[port] = request
                used[region] |= bank
            next_ages[key] = max(0, remaining - 1)
        self.grants, self.ages = next_grants, next_ages


class LockBank:
    """One request per direction, with external producers releasing waited locks."""

    def __init__(self, delay):
        self.delay = delay
        self.values = defaultdict(int)
        self.wait = {}
        self.executed = set()
        self.external = []
        self.grants = 0
        self.transactions = []

    def step(self, requests, reset):
        self.grants = 0
        if reset:
            self.values.clear()
            self.wait.clear()
            self.executed.clear()
            return
        for direction, req in enumerate(requests):
            if not req["req"]:
                self.executed.discard(direction)
                self.wait.pop(direction, None)
                continue
            if direction in self.executed:
                continue
            if direction not in self.wait:
                self.wait[direction] = self.delay()
            if self.wait[direction]:
                self.wait[direction] -= 1
                continue
            address = direction, req["id"]
            value = (req["val"] ^ 64) - 64
            state = self.values[address]
            if req["op"] == 1:
                # A peer can release missing credits or acquire the excess
                # while the core waits for an equal value. One operation per edge.
                target = abs(value)
                if state < target and target < 64:
                    self.external.append((address, "rel", target - state))
                    self.values[address] += target - state
                    continue
                if value >= 0 and state > target:
                    self.external.append((address, "acq", target - state))
                    self.values[address] -= state - target
                    continue
                if value == -64:
                    continue
                if value < 0:
                    self.values[address] += value
            else:
                self.values[address] = (state + value) % 64
            self.transactions.append((direction, req["id"], req["op"], req["val"], req["tag"]))
            self.executed.add(direction)
            self.grants |= 1 << direction


class Source:
    """Offer the head at a scheduled time and hold it until it transfers."""

    def __init__(self, data, delay):
        self.data = tuple(data)
        self.delay = delay
        self.time = 0
        self.index = 0
        self.eligible = self.delay() if self.data else 0

    def drive(self):
        if self.index < len(self.data) and self.time >= self.eligible:
            return self.data[self.index]
        return None

    def step(self, ready, reset):
        if reset:
            self.time = 0
            self.index = 0
        else:
            if ready and self.drive() is not None:
                self.index += 1
                self.eligible = self.time + self.delay() + 1
            self.time += 1


class Sink:
    """Ready is scheduled independently of the producer's valid."""

    def __init__(self, delay):
        self.delay = delay
        self.remaining = delay()
        self.transfers = []

    def drive(self):
        return int(self.remaining == 0)

    def step(self, word, reset):
        if reset:
            return
        if self.remaining:
            self.remaining -= 1
        elif word is not None:
            self.transfers.append(word)
            self.remaining = self.delay()


class ProcessorBus:
    def __init__(self, delay):
        self.delay = delay
        self.pending = None
        self.remaining = 0
        self.words = {}
        self.transactions = []

    def drive(self):
        if self.pending is None or self.remaining:
            return dict(bus_ack_i=0, bus_rdata_i=0)
        _, address, _ = self.pending
        return dict(bus_ack_i=1, bus_rdata_i=self.words.get(address, address ^ 0x9012a675))

    def step(self, outputs, reset):
        if reset:
            self.pending = None
        elif self.pending is not None:
            if self.remaining:
                self.remaining -= 1
            else:
                write, address, data = self.pending
                if write:
                    self.words[address] = data
                self.transactions.append(self.pending)
                self.pending = None
        elif outputs["bus_req_o"]:
            write = outputs["bus_we_o"]
            self.pending = write, outputs["bus_addr_o"], outputs["bus_wdata_o"] if write else None
            self.remaining = self.delay()
