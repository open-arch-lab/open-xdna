"""Stimulus and coverage of dma_cfg. The reference model judges every cycle.

One cycle is a dictionary with the values of all inputs. ports.idle(name=value, ...) gives
all other inputs 0, ports.noise(rng, name=value, ...) gives them random values. ports.names
has the values of the enumerators. A trace is a list of cycles or a generator, which gets the
actual outputs of each cycle from its yield. ports.now() gives the outputs after the last
clock edge, for inputs that depend on them in the same cycle.
"""

import random
from collections import defaultdict
from dataclasses import dataclass

from dma_cfg_env import FIRST_ADDR, LAST_ADDR

# What has to happen, named after the test points of the spec, with a suffix of your own where
# one of them stands for several situations: {"NAME_1_HELD": "what the ports show"}
POINTS = {
    "DCFG_CTL_1": "Every implemented control bit reads back both values on every channel.",
    "DCFG_CTL_2_FOT": "Both FoT bits written as ones and read as zero on each MM2S channel.",
    "DCFG_CTL_2_OOO": "Out-of-order bit written as one and read as zero on each MM2S channel.",
    "DCFG_RST_1_RISE": "A zero-to-one reset write produces a soft reset request.",
    "DCFG_RST_1_REPEAT": "A one-to-one reset write leaves the reset request low.",
    "DCFG_RST_1_RELEASE": "A one-to-zero reset write leaves the reset request low.",
    "DCFG_RST_2": "A soft reset clears an already-set overflow.",
    "DCFG_RST_2_GLOBAL": "Global reset clears an already-set overflow.",
    "DCFG_PUSH_1": "A write pushes a task on every channel.",
    "DCFG_PUSH_2": "A queue write with the saved reset bit set acknowledges without a push.",
    "DCFG_PUSH_2_RELEASE": "The first access after releasing the reset bit can push a task.",
    "DCFG_OVF_1": "A push into a full four-entry queue sets overflow with BD-invalid clear.",
    "DCFG_OVF_1_LAST_SLOT": "A push at count three is followed by a full four-entry queue and a lost write.",
    "DCFG_OVF_1_RESET_ON_PUSH": "A reset on the response and full-queue push cycle suppresses overflow.",
    "DCFG_OVF_2_WRITE_ONE": "Writing one to a set overflow clears it.",
    "DCFG_OVF_2_WRITE_ZERO": "Writing zero to a set overflow leaves it set.",
    "DCFG_OVF_3": "A clear uses the first acceptance cycle following a newly lost push.",
    "DCFG_STAT_1_ZERO": "Each implemented status bit is observed as zero on every channel.",
    "DCFG_STAT_1_ONE": "Each implemented status bit is observed as one on every channel.",
    "DCFG_STAT_1_RUNNING_QUEUE_HIGH": "A stopped channel with only upper count bits set still reports running.",
    "DCFG_STAT_1_RUNNING_BUSY": "A busy channel with an empty queue still reports running.",
    "DCFG_STAT_2": "The read-only status bits read zero after ones are written to them on every channel.",
    "DCFG_COUNT_1": "Both S2MM counts have been read, with different values on the two channels.",
    "DCFG_COUNT_1_SNAPSHOT": "The count returned on response differs from the live count on that cycle.",
    "DCFG_ERR_1_OVERFLOW": "Overflow alone raises the error output.",
    "DCFG_ERR_1_INVALID": "An invalid BD alone raises the error output.",
    "DCFG_ERR_1_BOTH": "Overflow and BD-invalid are both active on the same channel.",
    "DCFG_EVT_ERR_1_SIMULTANEOUS": "Overflow and BD-invalid rise together and produce an error event.",
    "DCFG_EVT_ERR_1_OVERFLOW_FIRST": "BD-invalid rises and produces an event while overflow is set.",
    "DCFG_EVT_ERR_1_INVALID_FIRST": "Overflow rises and produces an event while BD-invalid is set.",
    "DCFG_EVT_ERR_2": "A second overflow with overflow already set produces no new event.",
    "DCFG_EVT_1_STREAM": "Each channel registers a stream stall.",
    "DCFG_EVT_1_MEMORY": "Each channel registers a memory stall.",
    "DCFG_EVT_1_ACQUIRE": "Each channel registers a lock event with acquire alone.",
    "DCFG_EVT_1_RELEASE": "Each channel registers a lock event with release alone.",
    "DCFG_EVT_1_TOKEN": "Each channel registers a token wait.",
    "DCFG_EVT_1_BOTH_LOCKS": "A channel registers a lock event with both waits high.",
    "CFG_ENV_HOLD_1": "The whole accepted request is held through the next-cycle response.",
    "CFG_ENV_HOLD_2": "The request is withdrawn on the first reset cycle, coincident with its response.",
    "CFG_ENV_ADDR_1_FIRST": "The first aligned address receives a response.",
    "CFG_ENV_ADDR_1_LAST": "The last aligned address receives a response.",
    "CFG_ACK_1": "A request receives a one-cycle response on the cycle after acceptance.",
    "CFG_ACK_3": "Reset coincides with the pending response and no response survives reset.",
    "CFG_ONCE_1_DIFFERENT": "A different access starts immediately after a response and gets its own response.",
    "CFG_ONCE_1_IDENTICAL": "An identical access starts immediately after a response and gets its own response.",
    "CFG_ONCE_2": "The first cycle after a response is reset with the entire request still asserted.",
    "CFG_ONCE_3": "A response is followed by at least two idle cycles without a response.",
    "CFG_RDATA_1": "A read response has nonzero data.",
    "CFG_RDATA_2": "A write response has zero read data.",
    "CFG_RDATA_3": "A nonzero read response is visible on the first reset cycle.",
    "CFG_RAZ_WI_1_READ": "Every hole has an acknowledged zero read.",
    "CFG_RAZ_WI_1_WRITE": "Every hole has an acknowledged nonzero write followed by a zero read of that address.",
    "CFG_RAZ_WI_2": "Every register with reserved bits has an all-ones write and a read with those bits zero.",
}

EXCLUDED = {
    "CFG_ACK_2": "dma_cfg §4.1 fixes every response to the cycle immediately after acceptance.",
}


CTRL = (0x1DE00, 0x1DE08, 0x1DE10, 0x1DE18)
QUEUE = (0x1DE04, 0x1DE0C, 0x1DE14, 0x1DE1C)
STATUS = (0x1DF00, 0x1DF04, 0x1DF10, 0x1DF14)
COUNT = (0x1DF18, 0x1DF1C)
FOT = (0x1DF20, 0x1DF24)
HOLES = ((FIRST_ADDR, 0x1DDFC), (0x1DE20, 0x1DEFC), (0x1DF08, 0x1DF0C),
         (0x1DF28, LAST_ADDR))
CHANNELS = range(4)
RANDOM_BEATS = 8192
ALL_ONES = 0xFFFFFFFF
OVERFLOW = 1 << 18


@dataclass(frozen=True)
class Access:
    write: int
    address: int
    data: int

    def pins(self):
        return dict(cfg_req_i=1, cfg_we_i=self.write, cfg_addr_i=self.address, cfg_wdata_i=self.data)

    @classmethod
    def from_pins(cls, inputs):
        return cls(inputs["cfg_we_i"], inputs["cfg_addr_i"], inputs["cfg_wdata_i"])


class Phases:
    """Choose a setting independently at random intervals."""

    def __init__(self, rng, choices, length):
        self.rng = rng
        self.choices = choices
        self.length = length
        self.end = 0

    def at(self, cycle):
        if cycle >= self.end:
            self.setting = self.rng.choice(self.choices)
            self.end = cycle + self.rng.randint(*self.length)
        return self.setting


class ConfigInitiator:
    """Hold the whole config access until its response or a synchronous reset."""

    def __init__(self, rng):
        self.rng = rng
        self.pending = None
        self.last = None
        self.issue = Phases(rng, (0.20, 0.60, 0.94, 1.0), (41, 119))
        self.queue_writes = Phases(rng, (0.12, 0.38, 0.72), (83, 257))
        self.hot_channel = Phases(rng, tuple(CHANNELS), (53, 139))

    def new_access(self, cycle):
        rng = self.rng
        data = rng.getrandbits(32)
        if rng.random() < 0.12:
            data = rng.choice((0, ALL_ONES))
        if rng.random() < 0.13 and self.last is not None:
            return self.last

        channel = self.hot_channel.at(cycle) if rng.random() < 0.65 else rng.randrange(4)
        if rng.random() < self.queue_writes.at(cycle):
            return Access(1, QUEUE[channel], data)

        bank = rng.choices(("control", "status", "count", "queue", "fot", "hole"),
                           (26, 38, 15, 8, 5, 8))[0]
        if bank == "control":
            return Access(int(rng.random() < 0.48), CTRL[channel], data)
        if bank == "status":
            return Access(int(rng.random() < 0.35), STATUS[channel], data)
        if bank == "count":
            return Access(int(rng.random() < 0.15), rng.choice(COUNT), data)
        if bank == "queue":
            return Access(0, QUEUE[channel], data)
        if bank == "fot":
            return Access(rng.randrange(2), rng.choice(FOT), data)
        start, end = rng.choice(HOLES)
        address = rng.choice((start, end)) if rng.random() < 0.3 else rng.randrange(start, end + 1, 4)
        return Access(rng.randrange(2), address, data)

    def drive(self, cycle, reset_n, flush=False):
        if not reset_n:
            # A reset can interrupt a pending access or follow its response.
            if self.pending is not None and self.rng.random() < 0.5:
                return self.pending.pins()
            if self.last is not None and self.rng.random() < 0.5:
                return self.last.pins()
            return {"cfg_req_i": self.rng.randrange(2)}

        if self.pending is None and not flush and self.rng.random() < self.issue.at(cycle):
            self.pending = self.new_access(cycle)
        return self.pending.pins() if self.pending is not None else {"cfg_req_i": 0}

    def observe(self, reset_n, outputs):
        if not reset_n or outputs["cfg_ack_o"]:
            self.last, self.pending = self.pending, None


class TaskQueues:
    """DMA task FIFO pins plus a consumer with independently timed pauses."""

    DEPTH = 4

    def __init__(self, rng):
        self.rng = rng
        self.count = [0] * len(CHANNELS)
        self.ready = 0
        self.take = [Phases(rng, (0, 0, 0.01, 0.16, 0.88), (73, 191)) for _ in CHANNELS]

    def pins(self):
        return {"tq_ready_i": self.ready, "tq_count_i": list(self.count)}

    def observe(self, cycle, reset_n, outputs):
        # FIFO_UPDATE, FIFO_READY. LAT is 1, so any item already counted can be popped.
        if not reset_n:
            self.count = [0] * len(CHANNELS)
            self.ready = 0
            return
        for channel in CHANNELS:
            lane = 1 << channel
            pop = self.rng.random() < self.take[channel].at(cycle) and self.count[channel] > 0
            push = outputs["tq_push_o"] & self.ready & lane
            if outputs["rst_req_o"] & lane:
                self.count[channel] = 0
            else:
                self.count[channel] += int(bool(push)) - int(bool(pop))
        self.ready = sum(1 << c for c in CHANNELS if self.count[c] < self.DEPTH)


def random_trace(ports, rng):
    """Mix FIFO feedback with independent, unrestricted DMA status pin values."""
    initiator = ConfigInitiator(rng)
    queues = TaskQueues(rng)
    raw_queue_pins = Phases(rng, (False, False, False, True), (51, 137))
    status_rate = Phases(rng, (0.04, 0.22, 0.75, 1.0), (43, 103))
    status = ports.idle()["st_i"]
    reset_left = 2
    for cycle in range(RANDOM_BEATS):
        if not reset_left and rng.random() < 0.018:
            reset_left = rng.choices((1, 2, 3), (8, 3, 1))[0]
        reset_n = int(not reset_left)
        reset_left = max(0, reset_left - 1)
        pins = ports.noise(rng, rst_n=reset_n)
        pins.update(initiator.drive(cycle, reset_n, flush=cycle >= RANDOM_BEATS - 3))

        # In FIFO phases count and ready come from the same queue state.
        # In raw phases the module spec permits every encoding at either pin.
        if not raw_queue_pins.at(cycle):
            pins.update(queues.pins())
        elif rng.random() < 0.35:
            pins["tq_count_i"] = [rng.choice((0, 1, 3, 4, 7, 8, 16, 31)) for _ in CHANNELS]

        change_rate = status_rate.at(cycle)
        status = [
            {name: new if rng.random() < change_rate else old[name] for name, new in fresh.items()}
            for old, fresh in zip(status, pins["st_i"])
        ]
        pins["st_i"] = status
        outputs = yield pins
        initiator.observe(reset_n, outputs)
        queues.observe(cycle, reset_n, outputs)


class DirectedTrace:
    def __init__(self, ports, seed):
        self.ports = ports
        self.rng = random.Random(seed)
        self.cycles = [ports.noise(self.rng, rst_n=0)]

    def beat(self, **pins):
        bus_noise = dict(cfg_req_i=0, cfg_we_i=self.rng.randrange(2),
                         cfg_addr_i=self.rng.getrandbits(20), cfg_wdata_i=self.rng.getrandbits(32))
        self.cycles.append(self.ports.idle(**(bus_noise | {"tq_ready_i": 15} | pins)))

    def access(self, write, address, data=None, *, accept=None, response=None):
        word = self.rng.getrandbits(32) if data is None else data
        bus = Access(write, address, word).pins()
        self.beat(**(bus | (accept or {})))
        self.beat(**(bus | (response or {})))


def directed(ports):
    registers = DirectedTrace(ports, 41)
    for address in QUEUE:
        registers.access(1, address, response={"tq_ready_i": 0, "tq_count_i": [4] * 4})
    for start, end in HOLES:
        address = start + 4 * ((end - start) // 8)
        registers.access(1, address, ALL_ONES)
        registers.access(0, address)

    for address in READ_MASK:
        registers.access(1, address, ALL_ONES)
        registers.access(0, address, accept={"count_i": [0x15A5, 0x2A5A]})
    registers.beat()

    overflow = DirectedTrace(ports, 29)
    full = {"tq_ready_i": 14, "tq_count_i": [4, 0, 0, 0]}
    overflow.access(1, QUEUE[0], response=full)
    overflow.access(1, STATUS[0], OVERFLOW, accept=full, response=full)
    overflow.access(0, STATUS[0], accept=full, response=full)

    # Withdraw the request at reset while the push and response are still visible.
    overflow.access(1, QUEUE[0], response=full | {"rst_n": 0, "cfg_req_i": 0})
    overflow.beat()
    overflow.access(0, STATUS[0])
    overflow.beat()
    return [("holes and reserved bits", registers.cycles), ("earliest overflow clear and reset", overflow.cycles)]


def sample(cycles, hit):
    """Call hit(name) for every point that the cycles of one trace meet."""
    completed = {}
    for cycle, (current, response) in enumerate(zip(cycles, cycles[1:])):
        inputs, outputs = current["in"], current["out"]
        if inputs["rst_n"] and inputs["cfg_req_i"] and not outputs["cfg_ack_o"] and response["out"]["cfg_ack_o"]:
            completed[cycle] = Access.from_pins(inputs)

    sample_config(cycles, completed, hit)
    sample_registers(cycles, completed, hit)
    sample_errors(cycles, completed, hit)
    sample_events(cycles, hit)


def sample_config(cycles, completed, hit):
    for cycle, access in completed.items():
        response = cycles[cycle + 1]
        response_in, response_out = response["in"], response["out"]
        following = cycles[cycle + 2:cycle + 4]

        held = response_in["cfg_req_i"] and Access.from_pins(response_in) == access
        if response_in["rst_n"] and held:
            hit("CFG_ENV_HOLD_1")
        if not response_in["rst_n"]:
            if not response_in["cfg_req_i"]:
                hit("CFG_ENV_HOLD_2")
            if following and not following[0]["out"]["cfg_ack_o"]:
                hit("CFG_ACK_3")
            if not access.write and response_out["cfg_rdata_o"]:
                hit("CFG_RDATA_3")

        if access.address == FIRST_ADDR:
            hit("CFG_ENV_ADDR_1_FIRST")
        if access.address == LAST_ADDR:
            hit("CFG_ENV_ADDR_1_LAST")
        if following and not following[0]["out"]["cfg_ack_o"]:
            hit("CFG_ACK_1")
        if cycle + 2 in completed:
            same = completed[cycle + 2] == access
            hit("CFG_ONCE_1_IDENTICAL" if same else "CFG_ONCE_1_DIFFERENT")
        if len(following) == 2:
            after_ack, after_that = following
            next_in = after_ack["in"]
            if (response_in["rst_n"] and held and not next_in["rst_n"] and next_in["cfg_req_i"]
                    and Access.from_pins(next_in) == access and not after_ack["out"]["cfg_ack_o"]
                    and not after_that["out"]["cfg_ack_o"]):
                hit("CFG_ONCE_2")
            if all(item["in"]["rst_n"] and not item["in"]["cfg_req_i"] and not item["out"]["cfg_ack_o"]
                   for item in following):
                hit("CFG_ONCE_3")
        if access.write and response_out["cfg_rdata_o"] == 0:
            hit("CFG_RDATA_2")
        if not access.write and response_out["cfg_rdata_o"]:
            hit("CFG_RDATA_1")


# Implemented software-visible bits. Reserved bits include the unimplemented S2MM status fields.
CTRL_MASK = (0x3FF1A, 0x3FF1A, 0xFF12, 0xFF12)
STATUS_MASK = 0x0F7C083F
STATUS_RO = STATUS_MASK & ~OVERFLOW
READ_MASK = dict(zip(CTRL, CTRL_MASK)) | dict.fromkeys(STATUS, STATUS_MASK)
READ_MASK |= dict.fromkeys(COUNT, 0x3FFF) | dict.fromkeys(QUEUE + FOT, 0)


def sample_registers(cycles, completed, hit):
    control_write = [None] * len(CHANNELS)
    released = {}
    pushed = set()
    mm2s_fot = set()
    mm2s_ooo = set()
    control_ones = [0] * len(CHANNELS)
    control_zeros = [0] * len(CHANNELS)
    status_ones = [0] * len(CHANNELS)
    status_zeros = [0] * len(CHANNELS)
    status_ro_written = set()
    status_ro_read = set()
    count_reads = defaultdict(set)
    hole_writes = set()
    hole_reads = set()
    hole_round_trips = set()
    full_writes = set()
    reserved_reads = set()

    for cycle, beat in enumerate(cycles):
        if not beat["in"]["rst_n"]:
            control_write = [None] * len(CHANNELS)
            released.clear()
            status_ro_written.clear()
            hole_writes.clear()
            full_writes.clear()
            continue
        access = completed.get(cycle)
        if access is None:
            continue
        inputs = beat["in"]
        output = cycles[cycle + 1]["out"]
        address, data, rdata = access.address, access.data, output["cfg_rdata_o"]
        if access.write:
            full_writes.discard(address)
            if data == ALL_ONES:
                full_writes.add(address)
        elif address in full_writes and address in READ_MASK and not (rdata & ~READ_MASK[address]):
            reserved_reads.add(address)

        if address in CTRL:
            channel = CTRL.index(address)
            last = control_write[channel]
            lane = 1 << channel
            if access.write:
                was_reset = last is not None and last & 2
                reset = data & 2
                pulsed = output["rst_req_o"] & lane
                if not was_reset and reset and pulsed:
                    hit("DCFG_RST_1_RISE")
                if was_reset and reset and not pulsed:
                    hit("DCFG_RST_1_REPEAT")
                if was_reset and not reset and not pulsed:
                    hit("DCFG_RST_1_RELEASE")
                    released[channel] = cycle
                control_write[channel] = data
            elif last is not None and rdata == (last & CTRL_MASK[channel]):
                control_ones[channel] |= rdata
                control_zeros[channel] |= ~rdata & CTRL_MASK[channel]
                if channel >= 2 and (last & 0x30000) == 0x30000 and output["ctl_o"][channel]["fot"] == 0:
                    mm2s_fot.add(channel)
                if channel >= 2 and last & 8 and output["ctl_o"][channel]["ooo"] == 0:
                    mm2s_ooo.add(channel)

        elif address in QUEUE and access.write:
            channel = QUEUE.index(address)
            last = control_write[channel]
            if last is not None and last & 2:
                if not output["tq_push_o"]:
                    hit("DCFG_PUSH_2")
            elif output["tq_push_o"] & (1 << channel):
                pushed.add(channel)
                if released.get(channel) == cycle - 2:
                    hit("DCFG_PUSH_2_RELEASE")

        elif address in STATUS:
            channel = STATUS.index(address)
            if access.write:
                if (data & STATUS_RO) == STATUS_RO:
                    status_ro_written.add(channel)
            else:
                status_ones[channel] |= rdata & STATUS_MASK
                status_zeros[channel] |= ~rdata & STATUS_MASK
                if channel in status_ro_written and not rdata & STATUS_RO:
                    status_ro_read.add(channel)
                    status_ro_written.discard(channel)
                queue_count = inputs["tq_count_i"][channel]
                status = inputs["st_i"][channel]
                if queue_count and not queue_count & 7 and not status["busy"] and status["status"] == 3:
                    if (rdata & 0x780003) == 0x080003:
                        hit("DCFG_STAT_1_RUNNING_QUEUE_HIGH")
                if status["busy"] and not queue_count and (rdata & 0x780000) == 0x080000:
                    hit("DCFG_STAT_1_RUNNING_BUSY")

        elif address in COUNT and not access.write:
            channel = COUNT.index(address)
            if rdata == inputs["count_i"][channel] and rdata != inputs["count_i"][1 - channel]:
                count_reads[channel].add(rdata)
                if any(other != rdata for other in count_reads[1 - channel]):
                    hit("DCFG_COUNT_1")
            if rdata == inputs["count_i"][channel] and rdata != cycles[cycle + 1]["in"]["count_i"][channel]:
                hit("DCFG_COUNT_1_SNAPSHOT")

        for start, end in HOLES:
            if start <= address <= end:
                if access.write and data:
                    hole_writes.add(address)
                if not access.write and not rdata:
                    hole_reads.add(start)
                    if address in hole_writes:
                        hole_round_trips.add(start)
                break

    if all((ones & zeros) == mask for ones, zeros, mask in zip(control_ones, control_zeros, CTRL_MASK)):
        hit("DCFG_CTL_1")
    if mm2s_fot == {2, 3}:
        hit("DCFG_CTL_2_FOT")
    if mm2s_ooo == {2, 3}:
        hit("DCFG_CTL_2_OOO")
    if pushed == set(CHANNELS):
        hit("DCFG_PUSH_1")
    if all(value == STATUS_MASK for value in status_zeros):
        hit("DCFG_STAT_1_ZERO")
    if all(value == STATUS_MASK for value in status_ones):
        hit("DCFG_STAT_1_ONE")
    if status_ro_read == set(CHANNELS):
        hit("DCFG_STAT_2")
    if len(hole_reads) == len(HOLES):
        hit("CFG_RAZ_WI_1_READ")
    if len(hole_round_trips) == len(HOLES):
        hit("CFG_RAZ_WI_1_WRITE")
    if reserved_reads == set(READ_MASK):
        hit("CFG_RAZ_WI_2")


def sample_errors(cycles, completed, hit):
    overflow = 0
    old_invalid = 0
    filled = 0
    for cycle in range(1, len(cycles) - 1):
        inputs, outputs = cycles[cycle]["in"], cycles[cycle]["out"]
        after = cycles[cycle + 1]["out"]
        invalid = sum(entry["bd_inv"] << c for c, entry in enumerate(inputs["st_i"]))
        # With invalid low the overflow latch is visible at err_o. While it is
        # masked by invalid, follow witnessed pushes and acknowledged clears.
        overflow = (overflow & old_invalid) | (outputs["err_o"] & ~old_invalid)
        lost = outputs["tq_push_o"] & ~inputs["tq_ready_i"]
        if not inputs["rst_n"]:
            if overflow & outputs["err_o"] and not after["err_o"]:
                hit("DCFG_RST_2_GLOBAL")
            full = sum(1 << c for c in CHANNELS if inputs["tq_count_i"][c] == TaskQueues.DEPTH)
            if lost & full & ~overflow and not (after["err_o"] or after["evt_err_o"]):
                hit("DCFG_OVF_1_RESET_ON_PUSH")
            old_invalid = overflow = filled = 0
            continue

        status_write = completed.get(cycle)
        status_channel = None
        if status_write and status_write.write and status_write.address in STATUS:
            status_channel = STATUS.index(status_write.address)
        cleared = after["rst_req_o"]
        if status_channel is not None and status_write.data & OVERFLOW:
            cleared |= 1 << status_channel

        for channel in CHANNELS:
            lane = 1 << channel
            err = after["err_o"] & lane
            event = after["evt_err_o"] & lane
            was_full_error = overflow & lane
            rejected = lost & lane
            count = inputs["tq_count_i"][channel]
            if rejected and not invalid & lane and err and not was_full_error:
                hit("DCFG_ERR_1_OVERFLOW")
                if count == TaskQueues.DEPTH:
                    hit("DCFG_OVF_1")
            if err and invalid & lane:
                if (overflow | lost) & lane and not cleared & lane:
                    hit("DCFG_ERR_1_BOTH")
                elif not (overflow | lost) & lane:
                    hit("DCFG_ERR_1_INVALID")
            if rejected and not (overflow | cleared) & lane and event and err:
                if (invalid & ~old_invalid) & lane:
                    hit("DCFG_EVT_ERR_1_SIMULTANEOUS")
                if (invalid & old_invalid) & lane:
                    hit("DCFG_EVT_ERR_1_INVALID_FIRST")
                next_write = completed.get(cycle + 1)
                if (not invalid & lane and next_write and next_write.write
                        and next_write.address == STATUS[channel] and next_write.data & OVERFLOW
                        and not cycles[cycle + 1]["in"]["st_i"][channel]["bd_inv"]
                        and not cycles[cycle + 2]["out"]["err_o"] & lane):
                    hit("DCFG_OVF_3")
            if was_full_error and not cleared & lane and (invalid & ~old_invalid) & lane and event and err:
                hit("DCFG_EVT_ERR_1_OVERFLOW_FIRST")
            if rejected and was_full_error and not (invalid | old_invalid) & lane and err and not event:
                hit("DCFG_EVT_ERR_2")
            if was_full_error and not invalid & lane:
                if after["rst_req_o"] & lane and not err:
                    hit("DCFG_RST_2")
                if status_channel == channel:
                    if status_write.data & OVERFLOW and not err:
                        hit("DCFG_OVF_2_WRITE_ONE")
                    if not status_write.data & OVERFLOW and err:
                        hit("DCFG_OVF_2_WRITE_ZERO")

            if count != TaskQueues.DEPTH:
                filled &= ~lane
            if (rejected and err and event and not was_full_error and not invalid & lane
                    and count == TaskQueues.DEPTH and filled & lane):
                hit("DCFG_OVF_1_LAST_SLOT")
            if (outputs["tq_push_o"] & inputs["tq_ready_i"] & lane and count == TaskQueues.DEPTH - 1
                    and cycles[cycle + 1]["in"]["tq_count_i"][channel] == TaskQueues.DEPTH
                    and not cycles[cycle + 1]["in"]["tq_ready_i"] & lane):
                filled |= lane

        overflow = (overflow | lost) & ~cleared
        old_invalid = invalid


def sample_events(cycles, hit):
    seen = defaultdict(int)
    for current, following in zip(cycles, cycles[1:]):
        inputs, outputs = current["in"], following["out"]
        if not inputs["rst_n"]:
            continue
        for channel, status in enumerate(inputs["st_i"]):
            lane = 1 << channel
            waits = (
                ("STREAM", "evt_strm_o", inputs["strm_stall_i"] & lane),
                ("MEMORY", "evt_mem_o", inputs["mem_stall_i"] & lane),
                ("ACQUIRE", "evt_lock_o", status["lk_acq"] and not status["lk_rel"]),
                ("RELEASE", "evt_lock_o", status["lk_rel"] and not status["lk_acq"]),
                ("TOKEN", "evt_tok_o", status["tok"]),
            )
            for name, port, active in waits:
                if active and outputs[port] & lane:
                    seen[name] |= lane
            if status["lk_acq"] and status["lk_rel"] and outputs["evt_lock_o"] & lane:
                hit("DCFG_EVT_1_BOTH_LOCKS")
    for name, channels in seen.items():
        if channels == 0xF:
            hit(f"DCFG_EVT_1_{name}")
