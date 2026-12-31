"""Stimulus and port-level coverage of ss_master_port."""

import random
from collections import deque

from ports import Ports


POINTS = {
    "SMP_ENV_ROOM_1": "A full buffer pops and accepts a word on the first ready cycle",
    **{f"SMP_ENV_WORD_1_{mode}_{kind}": f"{mode} words from one source {spacing}"
       for mode in ("CIRC", "ARB")
       for kind, spacing in (("CONT", "on adjacent cycles"), ("GAP", "with a gap"))},
    **{f"SMP_TAKE_1_S{s}": f"Forward slave {s}" for s in range(25)},
    **{f"SMP_TAKE_1_A{a}": f"Forward arbiter {a}" for a in range(6)},
    **{f"SMP_TAKE_1_M{k}": f"Forward msel {k}" for k in range(4)},
    **{f"SMP_TAKE_2_S{s}": f"Ignore circuit traffic with S={s}" for s in range(25, 32)},
    **{f"SMP_TAKE_3_A{a}": f"Ignore packet traffic with A={a}" for a in (6, 7)},
    "SMP_TAKE_4": "Selected arbiter advances a packet outside a nonempty subscription",
    "SMP_HDR_1_RESET": "Reset interrupts a body and the next packet header is dropped",
    "SMP_HDR_1_DISABLE": "Disable interrupts a body and re-enabling restores header state",
    "SMP_HDR_1_CIRCUIT": "A circuit transfer interrupts a body and restores header state",
    "SMP_HDR_1_BODY": "A nonfinal header makes the next word pass with drop enabled",
    "SMP_HDR_1_TAIL": "An accepted body tail makes the next header disappear",
    "SMP_HDR_1_HOLD": "A gap with no advance preserves body state",
    "SMP_HDR_2": "A packet tail and a dropped new header arrive on adjacent cycles",
    "SMP_HDR_3": "A complete unsubscribed packet leaves body state unchanged",
    "SMP_DROP_1_DROP": "Suppress an accepted header",
    "SMP_DROP_1_KEEP": "Forward an accepted header",
    **{f"SMP_DROP_2_{size}_{action}": f"{action} the header of a {size.lower()}-word packet"
       for size in ("ONE", "TWO") for action in ("KEEP", "DROP")},
    "SMP_DROP_3": "Forward a circuit word with drop set",
    "SMP_BUF_1_EMPTY": "Drain to empty and see valid fall",
    "SMP_BUF_1_FULL": "Fill all slots and see ready fall",
    "SMP_BUF_2": "Simultaneous pop and write, with the new word also delivered",
    "SMP_DRAIN_1_DISABLE": "Disable while full and drain all old words while disabled",
    "SMP_DRAIN_1_SWITCH": "Switch a full buffer to another source and drain into new traffic",
    "HS_HOLD_1_ONE": "One low ready cycle with stable valid data through the handshake",
    "HS_HOLD_1_MANY": "Multiple low ready cycles with stable valid data through the handshake",
    "HS_HOLD_2": "Additional writes during a stall are delivered after the held head",
    "HS_NO_WAIT_1": "Valid rises during prolonged backpressure and the word is delivered",
    "HS_ORDER_1": "Consecutive output transfers",
    "HS_ORDER_2_VALID": "Valid goes low and recovers between handshakes with ready high",
    "HS_ORDER_2_READY": "Ready goes low and recovers between handshakes with valid high",

    # Interactions and boundaries beyond the verification table.
    "SMP_ENV_ROOM_1_REFILL": "One pop from full followed immediately by a write back to full",
    "SMP_TAKE_1_BOTH": "Circuit and arbiter advance different words on the same cycle",
    "SMP_TAKE_1_DISABLED": "Disable alone blocks an otherwise subscribed packet word",
    "SMP_TAKE_4_ZERO": "No subscription bits set while the selected arbiter advances",
    "SMP_HDR_1_TOGGLE": "Enable drop between a forwarded header and its body",
    "SMP_HDR_1_WITHDRAW": "A stalled body disappears and returns unchanged before advancing",
    "SMP_HDR_2_GAP": "Same arbiter starts a new packet after exactly one idle cycle",
    "SMP_DROP_1_SPACE": "Drop at one free slot and fill the slot with the next body word",
    "SMP_BUF_1_LATENCY": "First write into empty appears after exactly LAT cycles",
    "SMP_BUF_1_RESET": "Reset a stalled full buffer and reuse it at the first opportunity",
    "SMP_BUF_2_LAST": "Replace the only word on a pop and see the new head after LAT cycles",
    "SMP_BUF_2_RATE": "At least 32 consecutive simultaneous writes and transfers",
}
EXCLUDED = {}


def word(data, last):
    return dict(tvalid=1, tlast=int(last), tdata=data)


def invalid(rng):
    return dict(tvalid=0, tlast=rng.getrandbits(1), tdata=rng.getrandbits(32))


def circuit(slave, drop=0, high=0):
    return dict(en=1, pkt=0, drop=drop, sel=(high << 5) | slave)


def packet(arb, mask=15, drop=0):
    return dict(en=1, pkt=1, drop=drop, sel=(mask << 3) | arb)


class Source:
    """One stream, optionally forwarded through a dedicated packet arbiter."""

    def __init__(self, arb=None):
        self.arb = arb
        self.granted = False
        self.msel = 0
        self.remaining = 0
        self.pending = None

    def present(self, rng, rate):
        if self.pending is None and rng.random() < rate:
            if not self.remaining:
                self.remaining = rng.choice((1, 1, 2, 2, 3, 4, 8, rng.randint(5, 24)))
            self.pending = word(rng.getrandbits(32), self.remaining == 1)
        # A disabled slave can hide a stalled head, then present the same word.
        if self.pending is None or rng.random() < 0.04:
            return invalid(rng)
        return self.pending

    def drive(self, slave, values, room, rng, rate):
        cfg = values["cfg_i"]
        head = self.present(rng, rate)
        values["head_i"].append(head)
        # Other recipients may block the broadcast independently of this port.
        peers_ready = rng.random() < 0.92
        if self.arb is None:
            # SJN_CIRC. An unselected source may have another destination.
            selected = cfg["en"] and not cfg["pkt"] and cfg["sel"] & 31 == slave
            destination = room if selected else rng.random() < 0.55
            if not (head["tvalid"] and destination and peers_ready):
                return
            values["circ_adv_i"] |= 1 << slave
        else:
            arb = self.arb
            values["arb_msel_i"][arb] = self.msel
            if not self.granted:
                # SARB_PICK / SARB_GAP. The first word requests a grant for next cycle.
                values["arb_word_i"][arb] = invalid(rng)
                if head["tvalid"] and rng.random() < 0.93:
                    self.granted = True
                    self.msel = rng.randrange(4)
                return

            # SARB_WORD, SJN_READY and SARB_ADV. Keep the grant until a tail advances.
            values["arb_word_i"][arb] = head
            subscribed = (cfg["en"] and cfg["pkt"] and cfg["sel"] & 7 == arb
                          and cfg["sel"] & (8 << self.msel))
            if not (head["tvalid"] and peers_ready and (room or not subscribed)):
                return
            values["arb_adv_i"] |= 1 << arb
            if head["tlast"]:
                self.granted = False

        self.pending = None
        self.remaining -= 1


def sources(rng, count):
    """Randomize which six slave heads feed arbiters after each reset."""
    streams = [Source(a) for a in range(6)] + [Source() for _ in range(count - 6)]
    rng.shuffle(streams)
    return streams


def selectors(rng):
    """Visit the whole selector field in a fresh random order on each pass."""
    while True:
        yield from rng.sample(range(128), 128)


def new_config(rng, streams, sweeps):
    """Mix full selector sweeps with a bias towards active routes."""
    drop = rng.getrandbits(1)
    pkt = int(rng.random() < 0.55)
    if rng.random() < 0.5:
        return dict(en=1, pkt=pkt, drop=drop, sel=next(sweeps[pkt]))
    if pkt:
        arb = rng.randrange(6)
        mask = rng.choice((15, 1 << rng.randrange(4)))
        cfg = packet(arb, mask, drop)
    else:
        active = [s for s, stream in enumerate(streams) if stream.arb is None]
        cfg = circuit(rng.choice(active), drop, rng.randrange(4))
    cfg["en"] = int(rng.random() < 0.84)
    return cfg


def random_trace(ports, rng):
    """Independently vary the source rate, sink rate and routing under load."""
    streams = sources(rng, ports.params["NUM_S"])
    sweeps = [selectors(rng), selectors(rng)]
    cfg = new_config(rng, streams, sweeps)
    offer_until = ready_until = pause = 0
    reset_left = 1
    for cycle in range(8000):
        if cycle == offer_until:
            offer_rate = rng.choice((0.08, 0.35, 0.8, 1.0, 1.0))
            offer_until += rng.randint(8, 65)
        if cycle == ready_until:
            ready_rate = rng.choice((0.0, 0.2, 0.6, 0.95, 1.0))
            ready_until += rng.randint(8, 49)
        if not reset_left and rng.random() < 0.005:
            reset_left = rng.randint(1, 3)

        change = rng.random()
        if change < 0.20:
            cfg = new_config(rng, streams, sweeps)
        elif change < 0.23:
            cfg = dict(cfg, en=1 - cfg["en"])
        elif change < 0.28:
            cfg = dict(cfg, drop=1 - cfg["drop"])

        ready = int(not pause and rng.random() < ready_rate)
        values = dict(rst_n=int(not reset_left), cfg_i=cfg, circ_adv_i=0, head_i=[],
                      arb_adv_i=0, arb_word_i=[None] * 6, arb_msel_i=[0] * 6,
                      out_ready_i=ready)
        room = ports.now()["buf_ready_o"] if cycle else 0
        for slave, stream in enumerate(streams):
            stream.drive(slave, values, room, rng, offer_rate)
        outputs = yield values

        if reset_left:
            reset_left -= 1
            streams = sources(rng, len(streams))
            pause = 0
        elif pause:
            pause -= 1
        elif ready and outputs["out_o"]["tvalid"] and rng.random() < 0.12:
            # A consumer may need a processing break after accepting a word.
            pause = rng.randint(1, 5)


class Driver:
    """A single active stream for short, deterministic boundary sequences."""

    def __init__(self, ports):
        self.ports = ports
        self.rng = random.Random(123)
        self.msel = [0] * 6

    def drive(self, cfg, data=None, last=0, *, ready=1, msel=0, blocked=False, reset=False):
        if reset:
            self.msel = [0] * 6
        inputs = self.ports.idle(cfg_i=cfg, rst_n=int(not reset), out_ready_i=ready)
        inputs["head_i"] = [invalid(self.rng) for _ in inputs["head_i"]]
        inputs["arb_word_i"] = [invalid(self.rng) for _ in range(6)]
        if data is not None:
            value = word(data, last)
            room = self.ports.now()["buf_ready_o"]
            if cfg["pkt"]:
                a = cfg["sel"] & 7
                self.msel[a] = msel
                inputs["head_i"][a] = inputs["arb_word_i"][a] = value
                subscribed = cfg["en"] and cfg["sel"] & (8 << msel)
                if not blocked and (room or not subscribed):
                    inputs["arb_adv_i"] = 1 << a
            else:
                s = cfg["sel"] & 31
                inputs["head_i"][s] = value
                if not blocked and room:
                    inputs["circ_adv_i"] = 1 << s
        inputs["arb_msel_i"] = list(self.msel)
        return inputs


def drain(ports, switch):
    drive = Driver(ports).drive
    old = circuit(24, high=3)
    new = circuit(7) if switch else dict(old, en=0)
    depth = ports.params["DEPTH"]
    yield drive(old, reset=True)
    yield drive(old)
    for i in range(depth):
        yield drive(old, 0x100 + i, i == depth - 1, ready=0)
    # Change configuration while stalled. The new source has to wait for room.
    data = 0x200 if switch else None
    yield drive(new, data, 1, ready=0)
    yield drive(new, data, 1)
    if switch:
        yield drive(new, data, 1)
    for _ in range(depth + 2):
        yield drive(new)


def packet_boundaries(ports):
    drive = Driver(ports).drive
    cfg = packet(0, mask=1, drop=1)
    yield drive(cfg, reset=True)
    yield drive(cfg)
    yield drive(cfg, 0x10)
    yield drive(dict(cfg, en=0))
    yield drive(cfg, 0x11)
    yield drive(circuit(22), 0x12)
    yield drive(cfg, 0x13, 1)

    # A masked single-word packet passes during a gap in the selected stream.
    yield drive(cfg)
    yield drive(cfg, 0x20)
    yield drive(packet(1, mask=1, drop=1), 0x21, 1, msel=3)
    yield drive(cfg, 0x22, 1)
    # A different arbiter can deliver a new header immediately after a tail.
    other = packet(5, mask=8, drop=1)
    yield drive(other, 0x30, msel=3)
    yield drive(other, 0x31, 1, msel=3, blocked=True)
    yield drive(other)
    yield drive(other, 0x31, 1, msel=3)

    yield drive(packet(2, mask=0), 0x40, 1, msel=2)
    yield drive(dict(cfg, drop=0), 0x41)
    yield drive(cfg, 0x42, 1)
    yield drive(cfg)
    yield drive(cfg, 0x50)
    yield drive(cfg, reset=True)
    yield drive(cfg)
    yield drive(cfg, 0x60)
    yield drive(cfg, 0x61, 1)
    for _ in range(4):
        yield drive(cfg)


def capacity(ports):
    drive = Driver(ports).drive
    depth = ports.params["DEPTH"]
    src = circuit(13, drop=1)
    pkt = packet(4, drop=1)
    yield drive(src, reset=True)
    yield drive(src)
    for i in range(depth - 1):
        yield drive(src, 0x300 + i, i == depth - 2, ready=0)
    yield drive(pkt, 0x400, ready=0)
    yield drive(pkt, 0x401, 1, ready=0)
    for _ in range(depth + 1):
        yield drive(pkt)

    # Reset with a blocked head, reuse the first slot, then wrap many times.
    for i in range(depth):
        yield drive(src, 0x500 + i, ready=0)
    yield drive(src, ready=0)
    yield drive(src, reset=True, ready=0)
    yield drive(src, 0, 1)
    for i in range(40):
        yield drive(src, i * 0xFFFFFFFF // 39, i % 3 == 0)
    for _ in range(4):
        yield drive(src)


def directed(ports):
    return [
        ("disable while full", drain(ports, switch=False)),
        ("change source while full", drain(ports, switch=True)),
        ("header state across interruptions", packet_boundaries(ports)),
        ("last free slot and reset at capacity", capacity(ports)),
    ]


class Beat:
    """Decode a sampled cycle. Keep source packet boundaries separate from SMP_HDR."""

    def __init__(self, cycle, index, header, starts, pending):
        self.index = index
        self.queued = tuple(pending)
        self.inputs = inputs = cycle["in"]
        self.cfg = cfg = inputs["cfg_i"]
        self.output = cycle["out"]["out_o"]
        self.valid = self.output["tvalid"]
        self.ready = inputs["out_ready_i"]
        self.pop = self.valid and self.ready
        self.room = cycle["out"]["buf_ready_o"]
        self.packet = cfg["pkt"] and cfg["en"]
        self.header = header
        self.slave = cfg["sel"] & 31
        self.arb = cfg["sel"] & 7
        self.mask = cfg["sel"] >> 3
        self.advance = False
        self.first = False
        self.msel = None
        self.word = None
        if self.packet and self.arb < 6:
            self.msel = inputs["arb_msel_i"][self.arb]
            self.advance = bool(inputs["arb_adv_i"] & (1 << self.arb))
            self.first = self.advance and starts[self.arb]
            if self.advance and self.mask & (1 << self.msel):
                self.word = inputs["arb_word_i"][self.arb]
        elif cfg["en"] and not cfg["pkt"] and self.slave < len(inputs["head_i"]):
            self.advance = bool(inputs["circ_adv_i"] & (1 << self.slave))
            if self.advance:
                self.word = inputs["head_i"][self.slave]

        self.drop = bool(self.word and self.packet and cfg["drop"] and header)
        self.write = bool(self.word and self.room and not self.drop)
        self.next_header = not self.packet or (self.word["tlast"] if self.word else header)
        self.sent = None
        self.seen = False


def observe(cycles, latency):
    """Link incoming words to actual handshakes in one reset-free interval.

    A skipped input becomes observable when a later write passes it at the
    output or the output is idle after its earliest possible delivery cycle.
    Never count an unresolved input merely because a reset ends the interval.
    """
    beats = []
    pending = deque()
    starts = [True] * 6
    header = True
    through = -1
    for index, cycle in enumerate(cycles):
        beat = Beat(cycle, index, header, starts, pending)
        beats.append(beat)
        header = beat.next_header
        for arb, data in enumerate(beat.inputs["arb_word_i"]):
            if beat.inputs["arb_adv_i"] & (1 << arb):
                starts[arb] = data["tlast"]

        if beat.valid:
            if not pending or index < pending[0].index + latency or beat.output != pending[0].word:
                break
            if beat.pop:
                origin = pending.popleft()
                origin.sent = index
                through = origin.index
        elif not pending:
            through = max(through, index - latency)
        if beat.write:
            pending.append(beat)
    for beat in beats[:through + 1]:
        beat.seen = True
    return beats


def sample_routes(beats, hit):
    previous = None
    for b in beats:
        if not b.seen:
            break
        if not b.cfg["en"]:
            if (b.room and b.cfg["pkt"] and not b.cfg["drop"] and b.arb < 6
                    and b.inputs["arb_adv_i"] & (1 << b.arb)
                    and b.mask & (1 << b.inputs["arb_msel_i"][b.arb])):
                hit("SMP_TAKE_1_DISABLED")
            previous = None
            continue
        if b.room and not b.cfg["pkt"] and b.slave >= 25 and b.inputs["circ_adv_i"]:
            hit(f"SMP_TAKE_2_S{b.slave}")
        if b.room and b.packet and not b.cfg["drop"]:
            if b.arb >= 6 and any(b.inputs["arb_adv_i"] & (1 << a) and b.mask & (1 << k)
                                  for a, k in enumerate(b.inputs["arb_msel_i"])):
                hit(f"SMP_TAKE_3_A{b.arb}")
            if b.advance and not b.word:
                hit("SMP_TAKE_4" if b.mask else "SMP_TAKE_4_ZERO")

        if previous and b.cfg != previous.cfg:
            previous = None
        if not b.advance:
            continue
        if b.sent is None:
            previous = None
            continue
        if previous:
            mode = "ARB" if b.packet else "CIRC"
            spacing = "CONT" if previous.index + 1 == b.index else "GAP"
            hit(f"SMP_ENV_WORD_1_{mode}_{spacing}")
        previous = b
        if b.packet:
            hit(f"SMP_TAKE_1_A{b.arb}")
            hit(f"SMP_TAKE_1_M{b.msel}")
        else:
            hit(f"SMP_TAKE_1_S{b.slave}")
            if b.cfg["drop"]:
                hit("SMP_DROP_3")
            if any(b.inputs["arb_adv_i"] & (1 << a) and data != b.word
                   for a, data in enumerate(b.inputs["arb_word_i"])):
                hit("SMP_TAKE_1_BOTH")


def sample_packets(beats, interrupted, hit):
    """Use a subsequent drop or delivered body as the probe of header state."""
    previous = None
    for b in beats:
        if not b.seen:
            break
        if not b.packet:
            previous = None
            interrupted = False
            continue
        if not b.word:
            continue

        if b.first and b.header:
            action = "DROP" if b.drop else "KEEP"
            hit(f"SMP_DROP_1_{action}")
            if b.word["tlast"]:
                hit(f"SMP_DROP_2_ONE_{action}")

        if b.drop:
            if interrupted:
                hit("SMP_HDR_1_RESET")
            if b.index:
                prior = beats[b.index - 1]
                if not prior.header and not prior.cfg["en"] and prior.cfg["pkt"]:
                    hit("SMP_HDR_1_DISABLE")
                if not prior.header and not prior.packet and prior.word and not prior.word["tlast"]:
                    hit("SMP_HDR_1_CIRCUIT")

        if previous:
            gap = beats[previous.index + 1:b.index]
            same = b.cfg == previous.cfg and all(g.cfg == b.cfg and not g.advance for g in gap)
            if (same and b.msel == previous.msel and previous.first and previous.header
                    and not previous.word["tlast"] and b.word["tlast"] and not b.first):
                action = "DROP" if previous.drop else "KEEP"
                hit(f"SMP_DROP_2_TWO_{action}")

            if b.drop and previous.word["tlast"]:
                if not previous.header:
                    hit("SMP_HDR_1_TAIL")
                if b.first and not gap:
                    hit("SMP_HDR_2")
                if (b.first and same and len(gap) == 1
                        and not gap[0].inputs["arb_word_i"][b.arb]["tvalid"]):
                    hit("SMP_HDR_2_GAP")

            if b.cfg["drop"] and b.sent is not None and not previous.word["tlast"]:
                if previous.header:
                    hit("SMP_HDR_1_BODY")
                    if not previous.cfg["drop"] and not gap and b.arb == previous.arb:
                        hit("SMP_HDR_1_TOGGLE")
                if gap and same:
                    hit("SMP_HDR_1_HOLD")
                # A whole masked one-word packet would set hdr if it were counted.
                if any(g.first and g.mask and not g.word and g.room
                       and g.inputs["arb_word_i"][g.arb]["tlast"] for g in gap):
                    hit("SMP_HDR_3")
                if same and len(gap) >= 2:
                    held, hidden = gap[-2:]
                    if (held.msel == hidden.msel == b.msel
                            and held.inputs["arb_word_i"][b.arb] == b.word
                            and not hidden.inputs["arb_word_i"][b.arb]["tvalid"]):
                        hit("SMP_HDR_1_WITHDRAW")

        interrupted = False
        previous = b


def sample_handshakes(beats, hit):
    last_pop = None
    low_since = 0
    for b in beats:
        if not b.ready:
            continue
        low = beats[low_since:b.index]
        low_since = b.index + 1
        if not b.pop:
            continue

        if low and all(s.output == b.output for s in low):
            if low[0].index and beats[low[0].index - 1].ready:
                hit("HS_HOLD_1_ONE" if len(low) == 1 else "HS_HOLD_1_MANY")
            if any(s.sent is not None and s.sent > b.index for s in low[1:]):
                hit("HS_HOLD_2")
        if len(low) >= 8:
            first_valid = next((i for i, s in enumerate(low) if s.valid), len(low))
            if 5 <= first_valid < len(low) and all(s.output == b.output for s in low[first_valid:]):
                hit("HS_NO_WAIT_1")

        if last_pop is not None:
            gap = beats[last_pop + 1:b.index]
            if not gap:
                hit("HS_ORDER_1")
            elif all(s.ready and not s.valid for s in gap):
                hit("HS_ORDER_2_VALID")
            elif all(not s.ready and s.output == b.output for s in gap):
                hit("HS_ORDER_2_READY")
        last_pop = b.index


def sample_drain(beats, b, previous, hit):
    """All words present at the configuration change must actually leave."""
    if not previous.cfg["en"] or any(origin.cfg != previous.cfg for origin in b.queued):
        return
    last = b.queued[-1].sent
    if last is None:
        return
    draining = beats[b.index:last + 1]
    if not b.cfg["en"] and all(not s.cfg["en"] for s in draining):
        hit("SMP_DRAIN_1_DISABLE")
    if (b.cfg["en"] and not b.packet and not previous.packet and b.slave != previous.slave
            and all(s.cfg == b.cfg for s in draining)
            and any(s.sent is not None and s.sent > last for s in draining)):
        hit("SMP_DRAIN_1_SWITCH")


def sample_buffer(beats, depth, latency, reset_full, hit):
    if (reset_full and len(beats) > 1 and not beats[0].valid and not beats[0].room
            and beats[1].room and beats[1].sent is not None):
        hit("SMP_BUF_1_RESET")
    rate = 0
    for b in beats:
        i = b.index
        previous = beats[i - 1] if i else None
        following = beats[i + 1] if i + 1 < len(beats) else None
        count = len(b.queued)
        if count == depth and not b.room and b.valid and previous:
            if previous.room and previous.write and not previous.pop:
                hit("SMP_BUF_1_FULL")
            sample_drain(beats, b, previous, hit)
        if b.pop and count == 1 and not b.write and following and not following.valid:
            hit("SMP_BUF_1_EMPTY")

        if b.pop and b.sent is not None:
            hit("SMP_BUF_2")
            rate += 1
            if rate == 32:
                hit("SMP_BUF_2_RATE")
        else:
            rate = 0

        if b.sent is None:
            continue
        if (previous and len(previous.queued) == depth and not previous.room and previous.pop
                and b.room):
            hit("SMP_ENV_ROOM_1")
            if not b.pop and following and not following.room and len(following.queued) == depth:
                hit("SMP_ENV_ROOM_1_REFILL")
        if (previous and previous.drop and count == depth - 1 and not previous.pop
                and b.packet and b.cfg == previous.cfg and not b.header and not b.pop
                and following and not following.room):
            hit("SMP_DROP_1_SPACE")

        if count == 0 or (count == 1 and b.pop):
            due = i + latency
            if (beats[due].output == b.word and all(not t.valid for t in beats[i + 1:due])):
                hit("SMP_BUF_1_LATENCY" if not count else "SMP_BUF_2_LAST")


def sample(cycles, hit):
    """Partition at resets so that an aborted transfer cannot earn a later hit."""
    params = Ports("ss_master_port").params
    latency, depth = params["LAT"], params["DEPTH"]
    start = 0
    interrupted = reset_full = False
    for end in range(len(cycles) + 1):
        if end < len(cycles) and cycles[end]["in"]["rst_n"]:
            continue
        if end > start:
            beats = observe(cycles[start:end], latency)
            sample_routes(beats, hit)
            sample_packets(beats, interrupted, hit)
            sample_buffer(beats, depth, latency, reset_full, hit)
            sample_handshakes(beats, hit)
            last = beats[-1]
            interrupted = not last.next_header
            reset_full = (len(last.queued) == depth and not last.room
                          and last.valid and not last.ready)
        start = end + 1
