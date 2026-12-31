"""Stimulus and coverage of dma_bd_store. The reference model judges every cycle.

One cycle is a dictionary with the values of all inputs. ports.idle(name=value, ...) gives
all other inputs 0, ports.noise(rng, name=value, ...) gives them random values. ports.names
has the values of the enumerators. A trace is a list of cycles or a generator, which gets the
actual outputs of each cycle from its yield. ports.now() gives the outputs after the last
clock edge, for inputs that depend on them in the same cycle.
"""

import random
from dataclasses import dataclass

from dma_bd_store_env import CFG_FIRST, CFG_LAST, cfg_payload

RANDOM_CYCLES = 8000
WORD_COUNT = 8
CHANNEL_COUNT = 4
BD_COUNT = 16
ALL_CHANNELS = (1 << CHANNEL_COUNT) - 1
WORD_MASK = 0xFFFFFFFF


def cfg_address(bd, word):
    return CFG_FIRST + 32 * bd + 4 * word


def cfg_pins(access):
    write, address, data = access
    return dict(cfg_req_i=1, cfg_we_i=write, cfg_addr_i=address, cfg_wdata_i=data)


def iter_word(current, wrap, step):
    return current << 19 | wrap << 13 | step


def random_write_data(rng, word):
    data = rng.choice((0, WORD_MASK, rng.getrandbits(32), rng.getrandbits(32)))
    if word == 4 and rng.random() < 0.7:
        current = rng.choice((0, 1, 2, 62, 63, rng.randrange(64)))
        wrap = rng.choice((0, 1, 2, 3, 63, rng.randrange(64)))
        step = rng.choice((0, 1, 63, 8191, rng.randrange(8192)))
        data = (data & 0xFE000000) | iter_word(current, wrap, step)
    if word == 5 and rng.random() < 0.5:
        data |= 1 << 25
    return data


class ChannelRequests:
    """One pending load per source, with grant, withdrawal and reset."""

    def __init__(self, rng, channels, descriptors):
        self.rng = rng
        self.descriptors = descriptors
        self.pending = [None] * channels

    def reset(self):
        self.pending[:] = [None] * len(self.pending)

    def drive(self, rst_n, hot, offer_rate):
        req = 0
        ids = []
        for channel, pending in enumerate(self.pending):
            if rst_n:
                if pending is None:
                    if self.rng.random() < offer_rate:
                        pending = self.rng.choice(hot)
                elif self.rng.random() < 0.06:
                    # A soft reset drops req for this beat before offering a new BD.
                    pending = None
                self.pending[channel] = pending
            elif self.rng.random() < 0.5:
                # The first reset beat can preserve or withdraw a blocked request.
                pending = None
            if pending is not None:
                req |= 1 << channel
            ids.append(self.rng.randrange(self.descriptors) if pending is None else pending)
        return dict(req_i=req, id_i=ids)

    def advance(self, rst_n, actual):
        if not rst_n:
            self.reset()
        else:
            for channel in range(len(self.pending)):
                if actual["gnt_o"] & (1 << channel):
                    self.pending[channel] = None


class ConfigRequester:
    """Keep the complete access through its ack, or abandon it on global reset."""

    def __init__(self, rng):
        self.rng = rng
        self.active = None
        self.previous = None
        self.just_acked = False

    def drive(self, rst_n, hot, offer_rate, write_rate):
        if not rst_n:
            held = self.previous if self.just_acked else self.active
            if held is not None and self.rng.random() < 0.5:
                return cfg_pins(held)
            return dict(cfg_req_i=self.rng.getrandbits(1))
        if self.active is None and self.rng.random() < offer_rate:
            if self.previous is not None and self.rng.random() < 0.22:
                self.active = self.previous
            else:
                write = int(self.rng.random() < write_rate)
                word = self.rng.choice((0, 1, 2, 3, 4, 4, 4, 5, 5, 6, 7))
                address = cfg_address(self.rng.choice(hot), word)
                data = random_write_data(self.rng, word) if write else self.rng.getrandbits(32)
                self.active = write, address, data
        return cfg_pins(self.active) if self.active is not None else dict(cfg_req_i=0)

    def advance(self, rst_n, actual):
        self.just_acked = bool(rst_n and actual["cfg_ack_o"])
        if not rst_n:
            self.active = self.previous = None
        elif self.just_acked:
            self.previous, self.active = self.active, None

POINTS = {
    "BDST_ENV_REQ_1_IMMEDIATE": "A new channel request receives its grant immediately.",
    "BDST_ENV_REQ_1_WAIT": "An unchanged request is granted after at least two waits.",
    "BDST_ENV_REQ_1_WITHDRAW": "A blocked channel withdraws without global reset and receives no result.",
    "BDST_ARB_1": "A completed cfg read competed with all four channel requests.",
    "BDST_ARB_2": "Two consecutive full rotations under sustained contention.",
    "BDST_LOAD_1_BD": "A load result for every BD number.",
    "BDST_LOAD_1_CHANNEL": "A load result for every channel.",
    "BDST_LOAD_2_ZERO": "Every result field has appeared with all bits clear.",
    "BDST_LOAD_2_ONES": "Every result field has appeared with all bits set.",
    "BDST_LOAD_2_BAD_LENGTH": "A valid descriptor bit with zero length yields a bad result.",
    "BDST_LOAD_2_BAD_VALID": "A nonzero length with a clear descriptor valid bit yields a bad result.",
    "BDST_ADDR_1_CUR0": "A load with iteration enabled and cur equal to 0.",
    "BDST_ADDR_1_CUR1": "A load with iteration enabled and cur equal to 1.",
    "BDST_ADDR_1_CUR63": "A load with iteration enabled and cur equal to 63.",
    "BDST_ADDR_2": "A nonzero current multiplies the maximum step.",
    "BDST_ADDR_3": "The untruncated load address exceeds 14 bits.",
    "BDST_ADDR_4": "A load with wrap zero ignores a nonzero current for its address.",
    "BDST_ITER_1_RESET": "A nonzero current is reset and then read back.",
    "BDST_ITER_1_WRITE": "Word 4 sets the current and it is read back.",
    "BDST_ITER_1_ZERO_WRAP": "A load with zero wrap clears a nonzero current, then a read observes it.",
    "BDST_ITER_1_AT_WRAP": "A load at the nonzero wrap clears current, then a read observes it.",
    "BDST_ITER_1_INCREMENT": "A load increments current and a subsequent read observes it.",
    "BDST_ITER_1_HOLD": "A nonzero current is read after a cycle without an update.",
    "BDST_ITER_2": "A channel load result and a cfg write ack arrive together.",
    "BDST_ITER_2_PRIORITY": "A word 4 write beats a load's update of the same current; read it back.",
    "BDST_ITER_3": "A load above a nonzero wrap advances current and a read observes it.",
    "BDST_ITER_3_OVERFLOW": "A load above wrap takes the six-bit current from 63 to 0.",
    "BDST_ITER_3_LIMIT_SEQUENCE": "Three consecutive loads start at wrap minus one, wrap and zero.",
    "BDST_WRITE_1": "A write of an implemented word and a load of that very BD both complete.",
    "BDST_WRITE_2": "Writing an adjacent BD preserves a previously read value in both directions.",
    "BDST_READ_1": "Every implemented word offset produces a cfg read response.",
    "BDST_READ_2": "A word 4 read samples current after a load increment.",
    "BDST_READ_3_WORD6": "A read of word 6 completes with zero.",
    "BDST_READ_3_WORD7": "A read of word 7 completes with zero.",
    "BDST_RST_1": "The first reset beat blocks a load and aborts a pending read.",
    "BDST_RST_2_LOAD": "A load result arrives on the first reset beat.",
    "BDST_RST_2_CFG": "A one-cycle cfg response arrives on the first reset beat.",
    "BDST_RST_2_BOTH": "Both the load and cfg accepted on the previous beat complete during reset.",
    "BDST_WAIT_1": "A continuously contended arbitration rotation serves all five sources.",
    "BDST_WAIT_1_LIMIT": "A channel waits four arbitration beats and then completes.",
    "BDST_WAIT_1_LIMIT_MINUS_ONE": "A channel waits three arbitration beats and then completes.",
    "BDST_WAIT_1_CFG_LIMIT": "A read waits four beats under full contention and then completes.",
    "BDST_ONCE_1": "A load after multiple waits is followed by a read of its sole current update.",
    "CFG_ENV_HOLD_1_WAIT": "The cfg request and payload stay stable on waiting beats through ack.",
    "CFG_ENV_HOLD_1_ACK": "A non-reset ack still has the accepted request and payload.",
    "CFG_ENV_HOLD_2": "The cfg request is dropped on the first reset beat with its ack.",
    "CFG_ENV_ADDR_1_FIRST": "An acknowledged access to the first aligned address.",
    "CFG_ENV_ADDR_1_LAST": "An acknowledged access to the last aligned address.",
    "CFG_ACK_1_WRITE": "A cfg write completes after exactly one beat.",
    "CFG_ACK_1_READ": "A cfg read completes after exactly one beat.",
    "CFG_ACK_2": "A cfg read completes after waiting more than one beat for ack.",
    "CFG_ACK_3": "Reset aborts a waiting cfg read without an ack.",
    "CFG_ONCE_1_NEW": "Different cfg accesses start on the beat after ack.",
    "CFG_ONCE_1_SAME": "Identical cfg accesses start on the beat after ack.",
    "CFG_ONCE_2": "Reset follows ack with the cfg request and payload still held.",
    "CFG_ONCE_3": "At least three idle cfg cycles immediately follow ack.",
    "CFG_RDATA_1": "A read response contains nonzero data.",
    "CFG_RDATA_2": "A write response carries zero read data.",
    "CFG_RDATA_3": "A read response arrives on the first reset beat.",
    "CFG_RDATA_3_NONZERO": "A nonzero read response is preserved on the first reset beat.",
    "CFG_RAZ_WI_1_READ": "A hole read returns zero in every BD's unimplemented range.",
    "CFG_RAZ_WI_1_WRITE": "A hole write completes in every BD's unimplemented range.",
    "CFG_RAZ_WI_2": "Each word with reserved bits is read back after writing all ones.",
}

EXCLUDED = {}


def random_trace(ports, rng):
    """Drive independent traffic bursts on the two sides of the read arbiter."""
    descriptors = ports.params["N_BD"]
    channels = ChannelRequests(rng, ports.params["NUM_CH"], descriptors)
    config = ConfigRequester(rng)
    all_bds = tuple(range(descriptors))
    reset_left = 2
    channel_phase = cfg_phase = locality_phase = 0

    for cycle in range(RANDOM_CYCLES):
        if cycle == channel_phase:
            offer_channels = rng.choice((0, 0.05, 0.35, 0.85, 1))
            channel_phase += rng.randint(55, 170)
        if cycle == cfg_phase:
            offer_cfg = rng.choice((0, 0.15, 0.55, 0.9, 1))
            write_rate = rng.choice((0.05, 0.3, 0.65, 0.9))
            cfg_phase += rng.randint(40, 130)
        if cycle == locality_phase:
            bd = rng.randrange(descriptors)
            adjacent = bd ^ 1
            hot = rng.choice(((bd,), (bd, adjacent), all_bds, all_bds))
            locality_phase += rng.randint(75, 220)

        if not reset_left:
            # The ack is registered and is already visible for the cycle being driven.
            at_ack = ports.now()["cfg_ack_o"]
            if rng.random() < (0.023 if at_ack else 0.006):
                reset_left = rng.choice((1, 1, 1, 2, 3))
        rst_n = int(reset_left == 0)
        channel_bds = all_bds if rng.random() < 0.18 else hot
        cfg_bds = all_bds if rng.random() < 0.18 else hot
        request = channels.drive(rst_n, channel_bds, offer_channels)
        access = config.drive(rst_n, cfg_bds, offer_cfg, write_rate)
        actual = yield ports.noise(rng, rst_n=rst_n, **request, **access)
        channels.advance(rst_n, actual)
        config.advance(rst_n, actual)
        reset_left = max(0, reset_left - 1)

    yield ports.noise(rng, rst_n=0, **channels.drive(0, all_bds, 0))
    yield ports.noise(rng, req_i=0, cfg_req_i=0)


def cfg_access(ports, rng, write, bd, word, data=None, load=None):
    """Drive a complete access. An optional load collides with its first beat."""
    if data is None:
        data = rng.getrandbits(32)
    cfg = cfg_pins((write, cfg_address(bd, word), data))
    for _ in range(CHANNEL_COUNT + 2):
        ids = ids_noise(rng)
        if load is not None:
            ids[0] = load
        actual = yield ports.noise(rng, req_i=int(load is not None), id_i=ids, **cfg)
        if actual["cfg_ack_o"]:
            return
        if actual["gnt_o"] & 1:
            load = None


def ids_noise(rng):
    return [rng.randrange(BD_COUNT) for _ in range(CHANNEL_COUNT)]


def load_bd(ports, rng, bd):
    ids = ids_noise(rng)
    ids[0] = bd
    return ports.noise(rng, req_i=1, id_i=ids, cfg_req_i=0)


def idle(ports, rng):
    return ports.noise(rng, req_i=0, cfg_req_i=0)


def descriptor_edges(ports, rng):
    yield ports.noise(rng, rst_n=0)
    yield load_bd(ports, rng, 0)
    for word in range(6):
        yield from cfg_access(ports, rng, 1, 0, word, WORD_MASK)
        yield from cfg_access(ports, rng, 0, 0, word)
    yield load_bd(ports, rng, 0)
    yield from cfg_access(ports, rng, 0, 0, 4)
    yield from cfg_access(ports, rng, 1, 0, 4, iter_word(63, 0, 8191))
    yield load_bd(ports, rng, 0)
    yield from cfg_access(ports, rng, 0, 0, 4)
    yield from cfg_access(ports, rng, 1, 0, 0, 0x3FFF << 14)
    yield load_bd(ports, rng, 0)
    yield from cfg_access(ports, rng, 1, 0, 0, 0x3FFF << 14 | 1)
    yield from cfg_access(ports, rng, 1, 0, 5, 0)
    yield load_bd(ports, rng, 0)

    yield from cfg_access(ports, rng, 1, 0, 4, iter_word(1, 2, 1))
    for _ in range(3):
        yield load_bd(ports, rng, 0)
    yield from cfg_access(ports, rng, 0, 0, 4)

    yield from cfg_access(ports, rng, 1, 0, 4, iter_word(63, 3, 5))
    yield load_bd(ports, rng, 0)
    yield from cfg_access(ports, rng, 0, 0, 4)

    yield from cfg_access(ports, rng, 1, 0, 4, iter_word(9, 15, 21), load=0)
    yield from cfg_access(ports, rng, 0, 0, 4)
    yield idle(ports, rng)
    yield ports.noise(rng, rst_n=0)
    yield from cfg_access(ports, rng, 0, 0, 4)
    yield idle(ports, rng)


def register_readbacks(ports, rng):
    yield ports.noise(rng, rst_n=0)
    for bd in range(BD_COUNT):
        word = 6 + (bd & 1)
        yield from cfg_access(ports, rng, 1, bd, word, WORD_MASK)
        yield from cfg_access(ports, rng, 0, bd, word)
    yield from cfg_access(ports, rng, 1, 6, 0, 0x01234567)
    yield from cfg_access(ports, rng, 1, 7, 0, 0x07654321)
    yield from cfg_access(ports, rng, 0, 6, 0)
    yield from cfg_access(ports, rng, 1, 7, 0, 0x0121ABCD)
    yield from cfg_access(ports, rng, 0, 6, 0)
    yield from cfg_access(ports, rng, 0, 7, 0)
    yield from cfg_access(ports, rng, 1, 6, 0, 0x024F0179)
    yield from cfg_access(ports, rng, 0, 7, 0)
    yield idle(ports, rng)


def delayed_current(ports, rng):
    yield ports.noise(rng, rst_n=0)
    yield from cfg_access(ports, rng, 1, 2, 4, iter_word(1, 7, 3))
    # A read leaves the arbiter starting from channel zero.
    yield from cfg_access(ports, rng, 0, 2, 4)
    waiting = ALL_CHANNELS
    for _ in range(CHANNEL_COUNT):
        if not waiting:
            break
        ids = [bd if waiting & (1 << channel) else rng.randrange(BD_COUNT)
               for channel, bd in enumerate((9, 10, 11, 2))]
        actual = yield ports.noise(rng, req_i=waiting, id_i=ids, cfg_req_i=0)
        waiting &= ~actual["gnt_o"]
    yield from cfg_access(ports, rng, 0, 2, 4)
    yield idle(ports, rng)


def reset_pending_read(ports, rng):
    for idle_cycles in (0, CHANNEL_COUNT + 1):
        yield ports.noise(rng, rst_n=0)
        access = cfg_pins((0, cfg_address(3, 0), rng.getrandbits(32)))
        # Channel zero wins the first beat and the read is still pending at reset.
        ids = ids_noise(rng)
        yield ports.noise(rng, req_i=ALL_CHANNELS, id_i=ids, **access)
        reset_ids = ids_noise(rng)
        reset_ids[1:3] = ids[1:3]
        yield ports.noise(rng, rst_n=0, req_i=0b0110, id_i=reset_ids, **access)
        # Exercise both immediate reuse and a window where any stale ack is visible.
        for _ in range(idle_cycles):
            yield idle(ports, rng)
        yield from cfg_access(ports, rng, 1, 4, 0, 0x1234)
        readback = cfg_pins((0, cfg_address(4, 0), rng.getrandbits(32)))
        yield ports.noise(rng, req_i=0, **readback)
        # With no load request the new read has already won when reset arrives.
        yield ports.noise(rng, rst_n=0, req_i=0, cfg_req_i=0)
        yield idle(ports, rng)


def directed(ports):
    return [
        ("descriptor edges and word 4 priority", descriptor_edges(ports, random.Random(1))),
        ("reserved addresses and adjacent descriptors", register_readbacks(ports, random.Random(2))),
        ("current after a delayed load", delayed_current(ports, random.Random(3))),
        ("reset with a pending cfg read", reset_pending_read(ports, random.Random(4))),
    ]


@dataclass
class Access:
    payload: tuple
    start: int
    contended: bool = True
    held: bool = True


@dataclass
class DescriptorHistory:
    """Track only the fields needed to identify situations before a load."""
    base: int = 0
    current: int = 0
    wrap: int = 0
    step: int = 0
    valid: int = 0
    last_change: int = -1
    current_points: tuple = ()


RESULT_WIDTHS = {
    "bad": 1, "addr": 14, "len": 14, "s0": 13, "s1": 13, "s2": 13,
    "w0": 8, "w1": 8, "pkt": 1, "ooo_id": 6, "pkt_id": 5, "pkt_type": 3,
    "no_tlast": 1, "chain": 1, "next": 4, "rel_val": 7, "rel_id": 4,
    "acq": 1, "acq_val": 7, "acq_id": 4,
}


class Observations:
    def __init__(self, hit):
        self.hit = hit
        self.descriptors = [DescriptorHistory() for _ in range(BD_COUNT)]
        self.offered = [None] * CHANNEL_COUNT
        self.access = None
        self.last_ack = None
        self.cfg_idle = 0
        self.round_length = 0
        self.last_winner = None
        self.recent_loads = []
        self.read_values = {}
        self.adjacent_probes = {}
        self.writes = {}
        self.loaded_channels = set()
        self.loaded_bds = set()
        self.zero_fields = set()
        self.one_fields = set()
        self.read_words = set()
        self.hole_reads = set()
        self.hole_writes = set()
        self.ones_readbacks = set()
        self.adjacent_directions = set()

    def reset(self, index, inputs, outputs, following):
        if self.access and not self.access.payload[0] and not outputs["cfg_ack_o"]:
            if not following["cfg_ack_o"]:
                self.hit("CFG_ACK_3")
                if inputs["req_i"] and not outputs["gnt_o"]:
                    self.hit("BDST_RST_1")
        if (self.last_ack and self.last_ack[0] == index - 1 and inputs["cfg_req_i"]
                and cfg_payload(inputs) == self.last_ack[1] and not following["cfg_ack_o"]):
            self.hit("CFG_ONCE_2")
        for bd, history in enumerate(self.descriptors):
            points = ()
            if history.current or "BDST_ITER_1_RESET" in history.current_points:
                points = ("BDST_ITER_1_RESET",)
            self.descriptors[bd] = DescriptorHistory(last_change=index, current_points=points)
        self.offered = [None] * CHANNEL_COUNT
        self.access = self.last_ack = None
        self.cfg_idle = self.round_length = 0
        self.last_winner = None
        self.recent_loads.clear()
        self.read_values.clear()
        self.adjacent_probes.clear()
        self.writes.clear()

    def observe_request(self, index, inputs, outputs, following):
        req = inputs["req_i"]
        for channel in range(CHANNEL_COUNT):
            bd = inputs["id_i"][channel]
            offer = self.offered[channel]
            mask = 1 << channel
            if not req & mask:
                if offer is not None and not (outputs["gnt_o"] | following["valid_o"]) & mask:
                    self.hit("BDST_ENV_REQ_1_WITHDRAW")
                self.offered[channel] = None
            elif offer is None or offer[1] != bd:
                self.offered[channel] = (index, bd)

        grant = outputs["gnt_o"]
        if not grant or grant.bit_count() != 1 or following["valid_o"] != grant:
            self.recent_loads.clear()
            return None
        channel = grant.bit_length() - 1
        offer = self.offered[channel]
        if offer is None:
            self.recent_loads.clear()
            return None
        self.offered[channel] = None
        start, bd = offer
        delay = index - start
        if delay == 0:
            self.hit("BDST_ENV_REQ_1_IMMEDIATE")
        if delay >= 2:
            self.hit("BDST_ENV_REQ_1_WAIT")
        if delay == CHANNEL_COUNT:
            self.hit("BDST_WAIT_1_LIMIT")
        if delay == CHANNEL_COUNT - 1:
            self.hit("BDST_WAIT_1_LIMIT_MINUS_ONE")

        self.loaded_bds.add(bd)
        self.loaded_channels.add(channel)
        self.observe_load(index, start, bd, following["bd_o"])
        return bd

    def observe_load(self, index, start, bd, result):
        history = self.descriptors[bd]
        self.zero_fields.update(field for field, value in result.items() if value == 0)
        self.one_fields.update(field for field, width in RESULT_WIDTHS.items()
                               if result[field] == (1 << width) - 1)
        if result["bad"]:
            if history.valid and result["len"] == 0:
                self.hit("BDST_LOAD_2_BAD_LENGTH")
            if not history.valid and result["len"] != 0:
                self.hit("BDST_LOAD_2_BAD_VALID")

        current, wrap, step = history.current, history.wrap, history.step
        if wrap:
            if current in (0, 1, 63):
                self.hit(f"BDST_ADDR_1_CUR{current}")
            if current and step == 8191:
                self.hit("BDST_ADDR_2")
            if history.base + current * (step + 1) >= 1 << 14:
                self.hit("BDST_ADDR_3")
        elif current:
            self.hit("BDST_ADDR_4")

        self.recent_loads = (self.recent_loads + [(bd, wrap, current)])[-3:]
        if wrap >= 2 and self.recent_loads == [(bd, wrap, value) for value in (wrap - 1, wrap, 0)]:
            self.hit("BDST_ITER_3_LIMIT_SEQUENCE")

        points = []
        if not wrap:
            history.current = 0
            if current:
                points.append("BDST_ITER_1_ZERO_WRAP")
        elif current == wrap:
            history.current = 0
            points.append("BDST_ITER_1_AT_WRAP")
        else:
            history.current = (current + 1) & 63
            points.extend(("BDST_ITER_1_INCREMENT", "BDST_READ_2"))
            if current > wrap:
                points.append("BDST_ITER_3")
                if current == 63:
                    points.append("BDST_ITER_3_OVERFLOW")
            if current < wrap and index - start >= 2 and history.last_change < start:
                points.append("BDST_ONCE_1")
        history.last_change = index
        history.current_points = tuple(points)
        self.read_values.pop(cfg_address(bd, 4), None)
        self.adjacent_probes.pop(cfg_address(bd, 4), None)

    def observe_write(self, index, address, data, loaded):
        bd, word = divmod((address - CFG_FIRST) // 4, WORD_COUNT)
        if word >= 6:
            self.hole_writes.add(bd)
        else:
            if bd == loaded:
                self.hit("BDST_WRITE_1")
            # Record a neighboring value that was actually read before this write.
            for neighbor in (bd - 1, bd + 1):
                neighbor_addr = cfg_address(neighbor, word)
                if neighbor_addr in self.read_values:
                    self.adjacent_probes[neighbor_addr] = (self.read_values[neighbor_addr], bd - neighbor)
        self.writes[address] = data
        self.read_values.pop(address, None)
        self.adjacent_probes.pop(address, None)

        history = self.descriptors[bd]
        if word == 0:
            history.base = (data >> 14) & 0x3FFF
        elif word == 4:
            current = (data >> 19) & 63
            priority_visible = bd == loaded and history.current != current
            changed = current != history.current
            history.current = current
            history.wrap = (data >> 13) & 63
            history.step = data & 8191
            history.last_change = index
            history.current_points = ("BDST_ITER_1_WRITE",) if changed else ()
            if priority_visible:
                history.current_points += ("BDST_ITER_2_PRIORITY",)
        elif word == 5:
            history.valid = (data >> 25) & 1

    def observe_read(self, index, address, data):
        bd, word = divmod((address - CFG_FIRST) // 4, WORD_COUNT)
        if data:
            self.hit("CFG_RDATA_1")
        if word < 6:
            self.read_words.add(word)
            if self.writes.get(address) == WORD_MASK:
                self.ones_readbacks.add(word)
        elif data == 0:
            self.hit(f"BDST_READ_3_WORD{word}")
            self.hole_reads.add(bd)
        if word == 4:
            history = self.descriptors[bd]
            if (data >> 19) & 63 == history.current:
                for point in history.current_points:
                    self.hit(point)
                if history.current and history.last_change < index - 1:
                    self.hit("BDST_ITER_1_HOLD")
            history.current_points = ()
        if address in self.adjacent_probes:
            old_value, direction = self.adjacent_probes.pop(address)
            if old_value == data:
                self.adjacent_directions.add(direction)
        self.read_values[address] = data

    def observe_config(self, index, inputs, outputs, after, loaded):
        next_inputs, following = after["in"], after["out"]
        if self.last_ack and index == self.last_ack[0] + 1:
            self.cfg_idle = 1 if not inputs["cfg_req_i"] and not outputs["cfg_ack_o"] else 0
        elif self.cfg_idle:
            if not inputs["cfg_req_i"] and not outputs["cfg_ack_o"]:
                self.cfg_idle += 1
                if self.cfg_idle == 3:
                    self.hit("CFG_ONCE_3")
            else:
                self.cfg_idle = 0

        payload = cfg_payload(inputs)
        if self.access is None and inputs["cfg_req_i"] and not outputs["cfg_ack_o"]:
            self.access = Access(payload, index)
        if self.access is None:
            return False
        access = self.access
        access.contended &= inputs["req_i"] == ALL_CHANNELS
        access.held &= bool(inputs["cfg_req_i"] and payload == access.payload)
        if not following["cfg_ack_o"]:
            return False

        self.access = None
        write, address, data = access.payload
        latency = index + 1 - access.start
        first_reset = not next_inputs["rst_n"]
        holds_at_ack = next_inputs["cfg_req_i"] and cfg_payload(next_inputs) == access.payload
        if not first_reset and holds_at_ack and access.held:
            self.hit("CFG_ENV_HOLD_1_ACK")
            if latency > 1:
                self.hit("CFG_ENV_HOLD_1_WAIT")
        if first_reset and not next_inputs["cfg_req_i"]:
            self.hit("CFG_ENV_HOLD_2")
        if address == CFG_FIRST:
            self.hit("CFG_ENV_ADDR_1_FIRST")
        if address == (CFG_LAST & ~3):
            self.hit("CFG_ENV_ADDR_1_LAST")
        if self.last_ack and access.start == self.last_ack[0] + 1:
            self.hit("CFG_ONCE_1_SAME" if self.last_ack[1] == access.payload else "CFG_ONCE_1_NEW")
        self.last_ack = (index + 1, access.payload)

        read_data = following["cfg_rdata_o"]
        if first_reset:
            if latency == 1:
                self.hit("BDST_RST_2_CFG")
                if loaded is not None:
                    self.hit("BDST_RST_2_BOTH")
            if not write:
                self.hit("CFG_RDATA_3")
                if read_data:
                    self.hit("CFG_RDATA_3_NONZERO")
        if write:
            if latency == 1:
                self.hit("CFG_ACK_1_WRITE")
            if read_data == 0:
                self.hit("CFG_RDATA_2")
            if loaded is not None:
                self.hit("BDST_ITER_2")
            self.observe_write(index, address, data, loaded)
        else:
            if latency == 1:
                self.hit("CFG_ACK_1_READ")
            else:
                self.hit("CFG_ACK_2")
            if access.contended and latency == CHANNEL_COUNT + 1:
                self.hit("BDST_WAIT_1_CFG_LIMIT")
            self.observe_read(index, address, read_data)
        return not write

    def observe_round(self, inputs, outputs, loaded, read_won):
        all_channels = inputs["req_i"] == ALL_CHANNELS
        cfg_read = inputs["cfg_req_i"] and not inputs["cfg_we_i"]
        if not (all_channels and cfg_read and (loaded is not None or read_won)):
            self.round_length = 0
            self.last_winner = None
            return
        winner = CHANNEL_COUNT if read_won else outputs["gnt_o"].bit_length() - 1
        size = CHANNEL_COUNT + 1
        if self.last_winner is not None and winner == (self.last_winner + 1) % size:
            self.round_length += 1
        else:
            self.round_length = 1
        # The ack beat still carries the old cfg access and can award a channel grant.
        self.last_winner = winner
        if read_won:
            self.hit("BDST_ARB_1")
        if self.round_length == size:
            self.hit("BDST_WAIT_1")
        if self.round_length == 2 * size:
            self.hit("BDST_ARB_2")

    def finish(self):
        for point, seen, size in (
            ("BDST_LOAD_1_BD", self.loaded_bds, BD_COUNT),
            ("BDST_LOAD_1_CHANNEL", self.loaded_channels, CHANNEL_COUNT),
            ("BDST_LOAD_2_ZERO", self.zero_fields, len(RESULT_WIDTHS)),
            ("BDST_LOAD_2_ONES", self.one_fields, len(RESULT_WIDTHS)),
            ("BDST_READ_1", self.read_words, 6),
            ("CFG_RAZ_WI_1_READ", self.hole_reads, BD_COUNT),
            ("CFG_RAZ_WI_1_WRITE", self.hole_writes, BD_COUNT),
            ("CFG_RAZ_WI_2", self.ones_readbacks, 6),
            ("BDST_WRITE_2", self.adjacent_directions, 2),
        ):
            if len(seen) == size:
                self.hit(point)


def sample(cycles, hit):
    """Classify requests and readbacks using only completed pin-level events."""
    seen = Observations(hit)
    # Every trace starts with reset. Give each accepted operation its next beat to complete.
    for index in range(1, len(cycles) - 1):
        inputs, outputs = cycles[index]["in"], cycles[index]["out"]
        following = cycles[index + 1]
        if not inputs["rst_n"]:
            seen.reset(index, inputs, outputs, following["out"])
            continue
        loaded = seen.observe_request(index, inputs, outputs, following["out"])
        if loaded is not None and not following["in"]["rst_n"]:
            hit("BDST_RST_2_LOAD")
        read_won = seen.observe_config(index, inputs, outputs, following, loaded)
        seen.observe_round(inputs, outputs, loaded, read_won)
    seen.finish()
