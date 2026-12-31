"""Pin-level stimulus and functional coverage for ss_slave_port."""

from collections import deque
import random


POPS = {
    "CIRCUIT": "circuit advance",
    "FORWARD": "advance by the granted arbiter",
    "HEADER": "discard of an unroutable header",
    "BODY": "discard of a subsequent word",
}

POINTS = {
    "SSP_ENV_GNT_1_IMMEDIATE": "Grant one cycle after first request, take the header",
    "SSP_ENV_GNT_1_WAIT": "Grant after at least three identical requests, take the header",
    "SSP_ENV_ADV_1": "Run out of words mid-packet, keep the grant, resume forwarding",
    "SSP_ENV_REL_1": "Release and request the next packet immediately after TLAST",
    "SSP_ENV_CIRC_1_CONTINUOUS": "Advance consecutive circuit words",
    "SSP_ENV_CIRC_1_GAP": "Advance, stall with a valid head, advance the held word",
    "SSP_BUF_1_EMPTY": "Drain the last resident word",
    "SSP_BUF_1_FULL": "Fill the fifth position and see backpressure",
    "SSP_BUF_2": "Simultaneous push and pop, including observation of the written word",
    "SSP_BUF_3": "Change configuration with a resident head and see it again",
    "SSP_READY_1_ON": "Enabled and accepting",
    "SSP_READY_1_OFF": "Disabled with space, refuse a valid offer",
    "SSP_READY_2": "Full and enabled, refuse a valid offer",
    "SSP_HEAD_1_ON": "Enabled, resident word visible",
    "SSP_HEAD_1_OFF": "Disable with a visible word, hide it and show it again",
    "SSP_HEAD_2": "Enabled and empty, no valid head",
    **{f"SSP_MATCH_1_SLOT_{i}": f"Only slot {i} matches and routes" for i in range(4)},
    "SSP_MATCH_2": "Choose the first of two distinct routable matches",
    "SSP_MATCH_3_ZERO": "Wildcard routes a different ID",
    "SSP_MATCH_3_FULL": "Exact match routes",
    "SSP_MATCH_3_PART": "Partial mask routes despite a difference outside the mask",
    "SSP_MATCH_4": "Skip a disabled earlier match with a distinct routable destination",
    **{f"SSP_ROUTE_1_ARB_{i}": f"Selected arb={i}, observe request or discard" for i in range(8)},
    "SSP_ROUTE_2_APPEAR": "A waiting header gets a new destination as its subscriber appears",
    "SSP_ROUTE_2_VANISH": "Waiting header loses its subscriber, request vanishes and header leaves",
    **{f"SSP_REQ_1_ARB_{i}": f"Observe request bit {i}" for i in range(6)},
    **{f"SSP_REQ_1_MSEL_{i}": f"Observe requested msel {i}" for i in range(4)},
    "SSP_REQ_2": "Rewrite a winning slot while waiting and see a new request",
    **{f"SSP_POP_1_{k}": f"Head changes after {v}" for k, v in POPS.items()},
    **{f"SSP_POP_2_{k}": f"Head becomes invalid after {v}" for k, v in POPS.items()},
    "SSP_STATE_1_RESET": "Reset during a packet, empty FIFO, fresh request",
    "SSP_STATE_1_DISABLE": "Disable clears discard, next visible word requests",
    "SSP_STATE_1_CIRCUIT": "Circuit mode clears discard, held word requests on return",
    "SSP_STATE_1_LAST": "Discarded tail restores header matching",
    "SSP_STATE_1_DISCARD": "Unroutable non-last header suppresses a routable body word",
    "SSP_STATE_1_NONLAST": "Non-last forward continues with the same grant",
    "SSP_STATE_1_HOLD": "Discard state survives an empty head and skips a routable word",
    "SSP_STATE_2": "Single-word packet forwarded, next header requests",
    "SSP_STATE_3_FORWARD_EN": "Disable mid-forward and continue with the same grant",
    "SSP_STATE_3_FORWARD_PKT": "Visit circuit mode mid-forward and resume the same grant",
    "SSP_STATE_3_DROP_EN": "Disable mid-discard and see rematching",
    "SSP_STATE_3_DROP_PKT": "Visit circuit mode mid-discard and see rematching",
    "SSP_ONE_PKT_1_LONG": "At least eight words forwarded by one arbiter under stable configuration",
    "SSP_ONE_PKT_1_PAIR": "Complete adjacent packets with distinct grants under stable configuration",
    "SSP_DROP_RATE_1_STREAM": "Consecutive arrivals and discards within one packet",
    "SSP_DROP_RATE_1_GAP": "Interrupted arrivals empty the head mid-discard, then discards resume",
    "HS_HOLD_1_ONE": "One ready-low cycle bracketed by ready highs, held word accepted",
    "HS_HOLD_1_MANY": "Multiple ready-low cycles with the same offer through acceptance",
    "HS_HOLD_2": "Back-to-back offers across backpressure, both reach the head",
    "HS_NO_WAIT_1": "Raise valid deep in a ready-low interval and hold through acceptance",
    "HS_ORDER_1": "Consecutive handshakes reach the head in order",
    "HS_ORDER_2_VALID": "Valid interrupted with ready high between two transfers",
    "HS_ORDER_2_READY": "Ready interrupted with valid high between two transfers",

    # Additional boundaries and interactions.
    "SSP_BUF_1_LAT": "Empty push, hidden for one cycle, visible exactly two cycles later",
    "SSP_BUF_1_REUSE": "Pop at full with a held offer, refill on the next cycle",
    "SSP_BUF_2_YOUNG": "Replace the last word, one head bubble before its replacement",
    "SSP_BUF_2_MATURE": "Next word reaches LAT on the very cycle after the pop",
    "SSP_BUF_2_RATE": "At least 32 consecutive circuit pushes and pops",
    "SSP_BUF_2_RESET": "Reset overrides a simultaneous input handshake and advance",
    "SSP_READY_1_RESET": "Valid on reset exit, stalled for precisely the first cycle",
    "SSP_MATCH_2_MSEL": "Two matches for one arbiter, select the earlier msel",
    "SSP_MATCH_2_BLOCKED": "Unsubscribed earlier match defeats a routable later match",
    "SSP_MATCH_2_INVALID": "Reserved arbiter defeats a routable later match",
    "SSP_MATCH_3_MISS": "One masked-in bit differs, no match and discard",
    "SSP_REQ_2_MSEL": "Retarget only the msel of a waiting request",
    "SSP_REQ_2_CANCEL": "Disable a waiting slot, see the request withdrawn and header discarded",
    "SSP_REQ_2_SWITCH": "Retarget a waiting request to a different arbiter and obtain that grant",
    "SSP_ROUTE_2_RETURN": "Subscriber returns after header discard, body still discarded",
    "SSP_POP_1_UNRELATED": "Other arbiters advance during a grant stall, same word later taken",
    "SSP_POP_1_BOTH": "Circuit and granted arbiter advance together, only one word leaves",
    "SSP_STATE_1_RESET_DROP": "Reset mid-discard, a new header routes after reset",
    "SSP_STATE_1_BODY": "Non-final discarded body word suppresses another routable body word",
    "SSP_STATE_2_DROP": "Discard a single-word packet and route its immediate successor",
    "SSP_ENV_GNT_1_OFF": "Grant arrives on disable, same header taken on re-enable",
    "SSP_ENV_REL_1_STALL": "Stall a granted TLAST for multiple cycles before release",
    "SSP_ENV_REL_1_REUSE": "Release, request and regain the same arbiter at minimum spacing",
    "SSP_ONE_PKT_1_UNSUB": "Lose the active subscription mid-grant, continue the packet",
    "SSP_ONE_PKT_1_DROP": "Discard at least eight words including TLAST with stable configuration",
}
EXCLUDED = {}


def word(last, data):
    return dict(tvalid=1, tlast=int(last), tdata=data)


def invalid(rng):
    return dict(tvalid=0, tlast=rng.getrandbits(1), tdata=rng.getrandbits(32))


class Rate:
    """A probability with a private schedule of short and long bursts."""

    def __init__(self, *choices):
        self.choices = choices
        self.remaining = 0

    def tick(self, rng):
        if not self.remaining:
            self.remaining = rng.randint(8, 85)
            self.probability = rng.choice(self.choices)
        self.remaining -= 1
        return self.probability


class Source:
    """Choose packet length and header ID once. Advance only on a handshake."""

    def __init__(self):
        self.pending = None
        self.left = 0

    def offer(self, rng, slots, probability):
        if self.pending is None and rng.random() < probability:
            data = rng.getrandbits(32)
            if not self.left:
                self.left = rng.choice([1, 1, 1, 2, 2, 3, 4, 5, 6, rng.randint(7, 24)])
                if rng.random() < 0.78:
                    slot = rng.choice([s for s in slots if s["en"]] or slots)
                    mask = rng.choice([31, slot["mask"]])
                    data = (data & ~mask) | (slot["id"] & mask)
            if rng.random() < 0.05:
                data = rng.choice([0, 0xFFFFFFFF, 0xAAAAAAAA, 0x55555555])
            self.pending = word(self.left == 1, data)
        return self.pending

    def after(self, reset, ready):
        if reset:
            self.pending = None
            self.left = 0
        elif self.pending and ready:
            self.pending = None
            self.left -= 1


class Fabric:
    """Six arbiters, each with this input and one competing packet source."""

    def __init__(self, ports, rng):
        self.ports = ports
        self.rng = rng
        self.clear()

    def clear(self):
        self.grant = self.peers = self.peer_first = 0
        self.msel = 0
        self.enabled = self.hidden = self.pushed = False

    def drive(self, cfg, slots, sub, offer, *, reset=False, circuit=False, ready=63,
              peer_req=0, peer_valid=0, peer_last=0):
        # HS_NO_WAIT. The offer has been made before sampling any outputs.
        self.ports.source_pending = offer is not None
        if offer is None:
            offer = invalid(self.rng)
        # ports.now() still sees the previous cfg. While disabled nothing can
        # pop. A word pushed just before disable reaches LAT=2 by re-enable.
        visible = self.ports.now()["head_o"]["tvalid"] if self.enabled else self.hidden
        valid = cfg["en"] and visible

        # SJN_CIRC, SJN_READY, SARB_ADV. Use the granted msel even if the
        # slot has since changed. Unrelated arbiters can advance as well.
        circ = valid and not cfg["pkt"] and circuit
        advances = self.peers & peer_valid & ready
        if self.grant and valid:
            subscribers = sub[self.grant.bit_length() - 1]
            if ready & self.grant or not subscribers & (1 << self.msel):
                advances |= self.grant
        inputs = dict(rst_n=int(not reset), cfg_i=cfg, slot_i=slots, sub_i=sub, in_i=offer,
                      gnt_i=self.grant, arb_adv_i=advances, circ_adv_i=int(circ))
        outputs = yield inputs
        self.ports.source_pending = False
        if reset:
            self.clear()
            return outputs

        # SARB_PICK, SARB_HOLD, SARB_REL. Only arbiters idle before
        # this edge can pick. Two contenders alternate on ties.
        idle = 63 & ~(self.grant | self.peers)
        request = outputs["req_o"] & idle
        win = request & ~(peer_req & self.peer_first)
        others = peer_req & idle & ~win
        self.peer_first = (self.peer_first | win) & ~others
        self.peers = (self.peers & ~(advances & peer_last)) | others
        if win:
            self.grant = win
            self.msel = outputs["msel_o"]
        elif self.grant & advances and outputs["head_o"]["tlast"]:
            self.grant = 0

        self.enabled = cfg["en"]
        self.hidden = not self.enabled and (visible or self.pushed)
        self.pushed = offer["tvalid"] and outputs["in_ready_o"]
        return outputs


def random_slot(rng):
    return dict(en=int(rng.random() < 0.79), id=rng.randrange(32),
                mask=rng.choice([31, 31, 31, 0, rng.randrange(32), rng.randrange(32)]),
                msel=rng.randrange(4), arb=rng.choice([*range(8), *range(6)]))


def subscriptions(rng):
    return [rng.choice([15, 15, 0, rng.randrange(16), rng.randrange(16)]) for _ in range(6)]


def random_trace(ports, rng):
    source, fabric = Source(), Fabric(ports, rng)
    send = Rate(0.08, 0.25, 0.53, 0.87, 1, 1)
    accept = Rate(0.05, 0.35, 0.75, 0.95, 1)
    compete = Rate(0, 0.07, 0.32, 0.85)
    reprogram = Rate(0.004, 0.02, 0.07, 0.32)
    slots = [random_slot(rng) for _ in range(4)]
    sub = subscriptions(rng)
    enabled, packet = 1, 1
    reset = True
    for cycle in range(12000):
        reset = cycle == 0 or rng.random() < (0.20 if reset else 0.009)
        change = reprogram.tick(rng)
        if reset:
            enabled = rng.randrange(2)
            packet = rng.randrange(2)
            if rng.getrandbits(1):
                source = Source()
        elif rng.random() < (0.024 if enabled else 0.18):
            enabled = 1 - enabled
        if rng.random() < (0.022 if packet else 0.061):
            packet = 1 - packet
        cfg = dict(en=enabled, pkt=packet)
        if reset or rng.random() < change:
            slots = [random_slot(rng) for _ in range(4)]
        elif rng.random() < change:
            slots = list(slots)
            slots[rng.randrange(4)] = random_slot(rng)
        if reset or rng.random() < change:
            sub = subscriptions(rng)

        offer = source.offer(rng, slots, send.tick(rng))
        take, rival = accept.tick(rng), compete.tick(rng)
        peer_req = sum(1 << a for a in range(6) if rng.random() < rival)
        ready = sum(1 << a for a in range(6) if not sub[a] or rng.random() < take)
        outputs = yield from fabric.drive(
            cfg, slots, sub, offer, reset=reset, circuit=rng.random() < take, ready=ready,
            peer_req=peer_req, peer_valid=rng.getrandbits(6), peer_last=rng.getrandbits(6))
        source.after(reset, outputs["in_ready_o"])


PACKET = dict(en=1, pkt=1)
CIRCUIT = dict(en=1, pkt=0)
DISABLED = dict(en=0, pkt=1)
SLOTS = [
    dict(en=1, id=1, mask=31, arb=0, msel=0),
    dict(en=1, id=2, mask=31, arb=5, msel=3),
    dict(en=0, id=0, mask=0, arb=1, msel=1),
    dict(en=0, id=0, mask=0, arb=2, msel=2),
]
SUB = [3, 15, 15, 15, 15, 15]


def packet(stream, length, base=0):
    """Make every body word look routable if mistaken for a header."""
    return [word(i == length - 1, ((base + i) << 5) | (1 if i else stream))
            for i in range(length)]


def script(ports, words, events=None, *, circuit=False):
    """Events override individual cycles, numbered from the first writable cycle.

    The source holds each word until accepted. A reset event aborts the old
    packet and starts a fresh one on the following cycle.
    """
    fabric = Fabric(ports, random.Random(17))
    cfg = CIRCUIT if circuit else PACKET
    yield from fabric.drive(cfg, SLOTS, SUB, None, reset=True)
    yield from fabric.drive(cfg, SLOTS, SUB, None)
    pending = deque(words)
    for t in range(len(words) + 16):
        control = dict(cfg=cfg, slots=SLOTS, sub=SUB, circuit=circuit)
        control.update((events or {}).get(t, {}))
        reset = control.get("reset", False)
        offer = pending[0] if pending else None
        outputs = yield from fabric.drive(offer=offer, **control)
        if reset:
            pending = deque(packet(2, 2, 50))
        elif pending and (offer is None or outputs["in_ready_o"]):
            pending.popleft()


def rematch(ports):
    # A rival blocks arbiter 0 until the second header loses its slot.
    first = [dict(SLOTS[0], msel=1), *SLOTS[1:]]
    second = [dict(SLOTS[0], msel=2), *SLOTS[1:]]
    off = [dict(SLOTS[0], en=0), *SLOTS[1:]]
    added = [7, *SUB[1:]]
    return script(ports, [word(1, (i << 5) | 1) for i in range(3)], {
        0: dict(peer_req=1),
        3: dict(slots=first),
        4: dict(slots=second, sub=added),
        5: dict(slots=second),
        7: dict(slots=off, peer_valid=1, peer_last=1),
    })


def directed(ports):
    stable = packet(1, 13) + packet(2, 3, 16) + packet(3, 10, 20)
    switch = [dict(SLOTS[0], arb=5, msel=3), *SLOTS[1:]]
    overlap = [SLOTS[0], dict(SLOTS[0], msel=1), *SLOTS[2:]]
    traces = [
        ("stable packets", script(ports, stable, {7: dict(ready=0), 8: dict(ready=0)})),
        ("circuit at full rate", script(ports, packet(1, 40), circuit=True)),
        ("waiting header", rematch(ports)),
        ("new arbiter wins", script(ports, packet(1, 3), {
            0: dict(peer_req=1),
            3: dict(slots=switch, peer_valid=1, peer_last=1),
        })),
        ("grant during disable", script(ports, packet(1, 3), {3: dict(cfg=DISABLED)})),
        ("subscriber returns too late", script(ports, packet(1, 4) + packet(1, 1, 5), {
            0: dict(peer_req=1),
            2: dict(slots=overlap),
            3: dict(slots=overlap, sub=[2, *SUB[1:]], peer_valid=1, peer_last=1),
        })),
        ("reset on advance", script(ports, packet(1, 8), {4: dict(reset=True)}, circuit=True)),
    ]
    # Advance two words before interrupting. A forwarded header needs an
    # extra cycle for the registered grant. Stall both paths during the visit.
    for kind, stream, t in (("forward", 1, 5), ("drop", 3, 4)):
        for name, pause in (("disable", dict(cfg=DISABLED)), ("mode", dict(cfg=CIRCUIT)),
                            ("reset", dict(reset=True))):
            trace = script(ports, packet(stream, 5), {t: dict(pause, ready=0)})
            traces.append((f"{kind} then {name}", trace))
    return traces


def payload(bus):
    return (bus["tdata"], bus["tlast"]) if bus["tvalid"] else None


class Beat:
    """One observation. Never sample invalid payloads or an unrequested msel."""

    def __init__(self, cycle):
        inputs, outputs = cycle["in"], cycle["out"]
        self.cfg = inputs["cfg_i"]
        self.enabled = self.cfg["en"]
        self.packet = self.enabled and self.cfg["pkt"]
        self.slots = inputs["slot_i"]
        self.sub = inputs["sub_i"]
        self.grant = inputs["gnt_i"]
        self.adv = inputs["arb_adv_i"]
        self.forward = bool(self.grant & self.adv)
        self.circ = inputs["circ_adv_i"]
        self.offer = payload(inputs["in_i"])
        self.ready = outputs["in_ready_o"]
        self.push = bool(self.offer and self.ready)
        self.head = payload(outputs["head_o"])
        self.last = bool(self.head and self.head[1])
        self.req = outputs["req_o"]
        self.msel = outputs["msel_o"] if self.req else None
        self.destination = (self.req.bit_length() - 1, self.msel) if self.req else None
        self.discard = bool(self.head and self.packet and not (self.grant or self.req))
        self.pop = self.circ or self.forward or self.discard
        self.seen = False
        self.departed = False

    def subscribed(self, arb, msel):
        return arb < 6 and bool(self.sub[arb] & (1 << msel))

    def matches(self):
        return [i for i, slot in enumerate(self.slots) if slot["en"] and self.equal(slot)]

    def equal(self, slot):
        return (self.head[0] & slot["mask"]) == (slot["id"] & slot["mask"])

    def routable(self):
        matches = self.matches()
        if not matches:
            return False
        slot = self.slots[matches[0]]
        return self.subscribed(slot["arb"], slot["msel"])


def annotate(beats):
    """Link observed heads to ingress handshakes, including words not yet at LAT."""
    writes = deque()
    dropping = False
    first_word = True
    for i, b in enumerate(beats):
        b.count = len(writes)
        b.origin = writes[0] if writes else None
        b.packet_start = b.origin is not None and beats[b.origin].first_word
        if b.head and writes and b.head == beats[b.origin].offer:
            beats[b.origin].seen = True
        b.header = b.packet and b.head and not b.grant and not dropping
        b.body = dropping and b.packet
        if b.pop:
            if writes:
                writes.popleft()
            if i + 1 < len(beats):
                nxt = beats[i + 1]
                b.departed = nxt.enabled and nxt.head != b.head
        if b.push:
            writes.append(i)
            b.first_word = first_word
            first_word = b.offer[1]
        # A run of ungranted, unrequested discards can cross an empty head.
        if not b.packet or (b.pop and b.last):
            dropping = False
        elif b.discard:
            dropping = True


def sample_source(beats, hit):
    """Credit an input sequence only after the accepted words have appeared."""
    previous = None
    low = 0
    for i, b in enumerate(beats):
        if not b.ready:
            low += 1
            continue
        if b.push and b.seen:
            if low and all(x.offer == b.offer for x in beats[i - low:i]):
                if low == 1 and i >= 2 and beats[i - 2].ready:
                    hit("HS_HOLD_1_ONE")
                if low >= 2:
                    hit("HS_HOLD_1_MANY")
                if i == 1 and beats[0].enabled:
                    hit("SSP_READY_1_RESET")
            if low >= 6:
                stall = beats[i - low:i]
                first = next((j for j, x in enumerate(stall) if x.offer), low)
                if 3 <= first <= low - 3 and all(x.offer == b.offer for x in stall[first:]):
                    hit("HS_NO_WAIT_1")
            if previous is not None and beats[previous].seen and b.offer != beats[previous].offer:
                gap = beats[previous + 1:i]
                if not gap:
                    hit("HS_ORDER_1")
                elif all(x.ready and not x.offer for x in gap):
                    hit("HS_ORDER_2_VALID")
                elif all(not x.ready and x.offer == b.offer for x in gap):
                    hit("HS_ORDER_2_READY")
                    hit("HS_HOLD_2")
        if b.push:
            previous = i
        low = 0


def sample_buffer(beats, hit):
    run = 0
    for i, b in enumerate(beats[:-1]):
        n = beats[i + 1]
        if b.push:
            hit("SSP_READY_1_ON")
        if not b.enabled and i and b.count < 5 and not b.ready and b.offer:
            hit("SSP_READY_1_OFF")
        if b.enabled and b.count == 5 and not b.ready and b.offer:
            hit("SSP_READY_2")
            if b.departed and n.push and n.offer == b.offer and not n.pop and n.seen:
                if i + 2 < len(beats) and beats[i + 2].enabled and not beats[i + 2].ready:
                    hit("SSP_BUF_1_REUSE")
        if b.push and not b.pop and b.count == 4 and n.enabled and not n.ready:
            hit("SSP_BUF_1_FULL")
        if b.departed and not n.count and not n.head:
            hit("SSP_BUF_1_EMPTY")
        if b.enabled and not b.count and not b.head:
            hit("SSP_HEAD_2")
        if b.enabled and b.head and b.origin is not None and beats[b.origin].offer == b.head:
            hit("SSP_HEAD_1_ON")
        if b.head and not b.pop and not n.enabled and not n.head:
            resumed = next((x for x in beats[i + 2:] if x.enabled), None)
            if resumed and resumed.head == b.head:
                hit("SSP_HEAD_1_OFF")
                hit("SSP_BUF_3")

        if b.push and b.departed and b.seen:
            hit("SSP_BUF_2")
            if n.origin == i - 1 and n.head == beats[i - 1].offer:
                hit("SSP_BUF_2_MATURE")
        if b.push and i + 2 < len(beats) and n.enabled and not n.head:
            later = beats[i + 2]
            if later.head == b.offer and later.origin == i:
                if b.count == 0:
                    hit("SSP_BUF_1_LAT")
                if b.count == 1 and b.departed:
                    hit("SSP_BUF_2_YOUNG")
        run = run + 1 if b.push and b.circ and b.departed and b.seen else 0
        if run == 32:
            hit("SSP_BUF_2_RATE")


def sample_match(b, prev, nxt, hit):
    if not b.header:
        return
    matches = b.matches()
    if not matches:
        if b.departed and b.discard and any(
                s["en"] and ((b.head[0] ^ s["id"]) & s["mask"]).bit_count() == 1
                and b.subscribed(s["arb"], s["msel"]) for s in b.slots):
            hit("SSP_MATCH_3_MISS")
    else:
        index = matches[0]
        slot = b.slots[index]
        arb, msel = slot["arb"], slot["msel"]
        if b.destination == (arb, msel) and b.subscribed(arb, msel):
            hit(f"SSP_REQ_1_ARB_{arb}")
            hit(f"SSP_REQ_1_MSEL_{msel}")
            hit(f"SSP_ROUTE_1_ARB_{arb}")
            if len(matches) == 1:
                hit(f"SSP_MATCH_1_SLOT_{index}")
            if len(matches) == 2:
                other = b.slots[matches[1]]
                if b.subscribed(other["arb"], other["msel"]):
                    if other["arb"] != arb:
                        hit("SSP_MATCH_2")
                    elif other["msel"] != msel:
                        hit("SSP_MATCH_2_MSEL")
            if slot["mask"] == 31:
                hit("SSP_MATCH_3_FULL")
            elif (b.head[0] & 31) != slot["id"]:
                hit("SSP_MATCH_3_PART" if slot["mask"] else "SSP_MATCH_3_ZERO")
            for earlier in b.slots[:index]:
                if (not earlier["en"] and b.equal(earlier) and earlier["arb"] != arb
                        and b.subscribed(earlier["arb"], earlier["msel"])):
                    hit("SSP_MATCH_4")
        elif b.discard and b.departed:
            if arb >= 6:
                hit(f"SSP_ROUTE_1_ARB_{arb}")
            if any(b.subscribed(b.slots[j]["arb"], b.slots[j]["msel"]) for j in matches[1:]):
                hit("SSP_MATCH_2_INVALID" if arb >= 6 else "SSP_MATCH_2_BLOCKED")

    if not prev or not prev.req or prev.head != b.head:
        return
    winner = prev.matches()[0]
    if b.req and b.destination != prev.destination:
        if not prev.subscribed(*b.destination) and b.subscribed(*b.destination):
            hit("SSP_ROUTE_2_APPEAR")
        if matches and matches[0] == winner and b.slots[winner] != prev.slots[winner]:
            hit("SSP_REQ_2")
            if (b.req != prev.req and nxt.grant == b.req and nxt.head == b.head
                    and nxt.forward and nxt.departed):
                hit("SSP_REQ_2_SWITCH")
            if (b.req == prev.req and b.sub == prev.sub
                    and b.slots[winner] == dict(prev.slots[winner], msel=b.msel)):
                hit("SSP_REQ_2_MSEL")
    if b.discard and b.departed:
        if b.slots == prev.slots and not b.subscribed(*prev.destination):
            hit("SSP_ROUTE_2_VANISH")
            if (not b.last and nxt.body and nxt.discard and nxt.departed
                    and nxt.subscribed(*prev.destination) and nxt.slots[winner] == b.slots[winner]
                    and nxt.matches()[:1] == [winner]):
                hit("SSP_ROUTE_2_RETURN")
        if b.sub == prev.sub and not b.slots[winner]["en"] and not matches:
            hit("SSP_REQ_2_CANCEL")


def sample_interrupt(beats, i, hit):
    """Look across a mode change after a non-final advance."""
    before, pause = beats[i], beats[i + 1]
    if not before.packet or not before.pop or before.last or pause.packet:
        return
    if pause.cfg["pkt"] and not pause.enabled:
        field = "EN"
    elif pause.enabled and not pause.cfg["pkt"]:
        field = "PKT"
    else:
        return
    for after in beats[i + 1:]:
        if not after.packet:
            if after.pop or after.cfg != pause.cfg:
                return
            continue
        if not after.head:
            continue
        if after.head == before.head or (pause.head and after.head != pause.head):
            return
        if field == "PKT" and not pause.head:
            return
        if before.discard and after.req:
            hit("SSP_STATE_1_DISABLE" if field == "EN" else "SSP_STATE_1_CIRCUIT")
            hit(f"SSP_STATE_3_DROP_{field}")
        if before.forward and after.grant == before.grant and after.forward and after.departed:
            hit(f"SSP_STATE_3_FORWARD_{field}")
        return


def sample_grants(beats, hit):
    """Observe request latency, retention and the first cycle after release."""
    waiting = stalled_tail = 0
    active = None
    for i, b in enumerate(beats[:-1]):
        p = beats[i - 1] if i else None
        n = beats[i + 1]

        if b.req:
            waiting = waiting + 1 if p and p.destination == b.destination and p.head == b.head else 1
            if n.grant == b.req and n.head == b.head and n.packet and n.forward and n.departed:
                if waiting == 1 and (not p or not p.req):
                    hit("SSP_ENV_GNT_1_IMMEDIATE")
                if waiting >= 3:
                    hit("SSP_ENV_GNT_1_WAIT")
            if n.grant == b.req and not n.enabled and not n.head and i + 2 < len(beats):
                again = beats[i + 2]
                if (again.packet and again.grant == b.req and again.head == b.head
                        and again.forward and again.departed):
                    hit("SSP_ENV_GNT_1_OFF")
        if b.grant and p and p.req == b.grant:
            active = p.destination
        if not b.grant:
            active = None
        if (active and p and p.grant == b.grant and p.subscribed(*active)
                and not b.subscribed(*active) and b.forward and b.departed and b.packet):
            hit("SSP_ONE_PKT_1_UNSUB")
        if b.grant and b.head and not b.forward and not b.circ:
            if b.adv and n.grant == b.grant and n.head == b.head and n.forward and n.departed:
                hit("SSP_POP_1_UNRELATED")
            if b.last:
                stalled_tail += 1
                continue
        if b.packet and b.forward and b.last and b.departed and not n.grant:
            if stalled_tail >= 2:
                hit("SSP_ENV_REL_1_STALL")
            if n.req:
                hit("SSP_ENV_REL_1")
                if b.packet_start and p and p.req == b.grant and p.head == b.head:
                    hit("SSP_STATE_2")
                if n.req == b.grant and i + 2 < len(beats):
                    again = beats[i + 2]
                    if again.grant == b.grant and again.head == n.head and again.forward and again.departed:
                        hit("SSP_ENV_REL_1_REUSE")
        stalled_tail = 0


def sample_pops(beats, hit):
    """Separate the four pop causes and require an observable head change."""
    for i, b in enumerate(beats[:-1]):
        p = beats[i - 1] if i else None
        n = beats[i + 1]
        sample_match(b, p, n, hit)
        sample_interrupt(beats, i, hit)
        if not b.departed:
            continue
        if b.circ and b.forward:
            if (n.head and b.origin is not None and n.origin == b.origin + 1
                    and n.head == beats[n.origin].offer):
                hit("SSP_POP_1_BOTH")
        if b.circ and not b.grant:
            kind = "CIRCUIT"
            if p and p.circ and p.departed:
                hit("SSP_ENV_CIRC_1_CONTINUOUS")
            if i >= 2 and beats[i - 2].circ and not p.pop and p.cfg == b.cfg and p.head == b.head:
                hit("SSP_ENV_CIRC_1_GAP")
        elif b.forward and b.packet:
            kind = "FORWARD"
            if not b.last and n.packet and n.grant == b.grant:
                if n.forward and n.departed and not n.req:
                    hit("SSP_STATE_1_NONLAST")
                if not n.head and not n.count:
                    for later in beats[i + 2:]:
                        if not later.packet or later.grant != b.grant:
                            break
                        if later.forward and later.departed:
                            hit("SSP_ENV_ADV_1")
                            break
        elif b.discard:
            kind = "HEADER" if b.header else "BODY"
            if b.last and n.req:
                if b.header and b.packet_start:
                    hit("SSP_STATE_2_DROP")
                if b.body:
                    hit("SSP_STATE_1_LAST")
            if b.body and b.routable():
                if p and p.header and p.discard and not p.last:
                    hit("SSP_STATE_1_DISCARD")
                if p and p.body and p.discard and not p.last:
                    hit("SSP_STATE_1_BODY")
                if p and p.body and not p.head:
                    hit("SSP_STATE_1_HOLD")
        else:
            continue
        hit(f"SSP_POP_1_{kind}")
        if not n.head:
            hit(f"SSP_POP_2_{kind}")


def sample_packets(beats, hit):
    """End-to-end observations, from the first header through the last pop."""
    start = None
    previous_tail = None
    for i, b in enumerate(beats):
        if not b.packet:
            start = None
        elif b.header and start is None:
            start = i
        if start is None or not (b.pop and b.last):
            continue
        begin = start
        start = None
        first = beats[begin]
        span = beats[begin:i + 1]
        if not first.packet_start or not b.departed:
            continue
        if any(x.slots != first.slots or x.sub != first.sub for x in span):
            continue
        words = [x for x in span if x.pop]
        if first.req and all(x.forward and x.departed and x.grant == first.req for x in words):
            if len(words) >= 8:
                hit("SSP_ONE_PKT_1_LONG")
            if previous_tail == begin - 1:
                tail = beats[previous_tail]
                if (tail.slots == first.slots and tail.sub == first.sub
                        and tail.grant != first.req and first.origin == tail.origin + 1):
                    hit("SSP_ONE_PKT_1_PAIR")
            previous_tail = i
        if first.discard and all(x.departed and x.discard for x in span if x.head):
            if len(words) >= 8:
                hit("SSP_ONE_PKT_1_DROP")
            arrivals = [x.origin for x in words if x.origin is not None]
            # Only count offers of this very packet made while dropping it.
            concurrent = [j for j in arrivals if j >= begin]
            if len(concurrent) >= 3 and len(words) == len(span):
                if concurrent[-1] - concurrent[0] == len(concurrent) - 1:
                    hit("SSP_DROP_RATE_1_STREAM")
            if len(concurrent) >= 2 and len(words) < len(span):
                if any(not x.offer for x in beats[concurrent[0]:concurrent[-1]]):
                    hit("SSP_DROP_RATE_1_GAP")


def sample(cycles, hit):
    """Split at reset edges so no transaction can earn credit across a flush."""
    beats = []
    interrupted = None
    for cycle in cycles:
        if not cycle["in"]["rst_n"]:
            if beats:
                sample_epoch(beats, interrupted, hit)
            interrupted = (beats[-1], Beat(cycle)) if beats else None
            beats = []
        else:
            beats.append(Beat(cycle))
    if beats:
        sample_epoch(beats, interrupted, hit)


def sample_epoch(beats, interrupted, hit):
    annotate(beats)
    first = beats[0]
    if interrupted and first.enabled and not (first.ready or first.head or first.grant or first.req):
        before, reset = interrupted
        fresh = next((x for x in beats if x.head), None)
        if fresh and fresh.origin is not None and fresh.head == beats[fresh.origin].offer:
            if before.packet and before.pop and not before.last and fresh.req:
                hit("SSP_STATE_1_RESET_DROP" if before.discard else "SSP_STATE_1_RESET")
            if reset.push and (reset.circ or reset.forward) and fresh.head not in (reset.head, reset.offer):
                hit("SSP_BUF_2_RESET")
    sample_source(beats, hit)
    sample_buffer(beats, hit)
    sample_grants(beats, hit)
    sample_pops(beats, hit)
    sample_packets(beats, hit)
