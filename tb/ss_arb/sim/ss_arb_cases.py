"""Drive packet traffic and sample coverage from the pins."""

import random
from collections import deque
from itertools import pairwise


POINTS = {
    "SARB_ENV_REQ_1": "The releasing slave requests again in the gap and a live request wins.",
    "SARB_ENV_HOLD_1": "A valid stalled head is still present unchanged on the next beat.",
    "SARB_ENV_HOLD_2": "A stalled head goes invalid under backpressure and returns unchanged.",
    "SARB_PICK_1_SINGLE": "An idle beat with one request grants it and captures its msel.",
    "SARB_PICK_1_ALL": "An idle beat with every port requesting is followed by one grant.",
    "SARB_PICK_2": "Every pointer value wins against a request immediately behind it.",
    "SARB_PICK_3": "The last slave port wins a selection.",
    "SARB_PICK_4": "An earlier pending request disappears before grant and cannot win the next pick.",
    "SARB_HOLD_1_RISE": "A new contender appears during a packet that keeps its owner.",
    "SARB_HOLD_1_FALL": "A contender withdraws during a packet that keeps its owner.",
    "SARB_WORD_1": "Every slave port transfers at least one valid word.",
    "SARB_ADV_1_EMPTY": "A granted empty head cannot advance even with the receiver ready.",
    "SARB_ADV_1_BLOCKED": "A valid granted head cannot advance when a receiver blocks it.",
    "SARB_ADV_1_ACCEPT": "A valid granted head and a ready receiver transfer a word.",
    "SARB_REL_1": "A packet with just one transfer releases its grant.",
    "SARB_REL_2": "The same tail stalls for at least two beats, then transfers and releases.",
    "SARB_OUT_1": "The registered grant and msel show the preceding beat's transition.",
    "SARB_GAP_1_SAME": "Two packets from the same slave have one idle beat between grants.",
    "SARB_GAP_1_DIFFERENT": "Two packets from different slaves have one idle beat between grants.",
    "SARB_FAIR_1": "Persistent eligible requests win once per port before the first port repeats.",
    "SARB_PICK_3_WRAP_SKIP": "After granting the last port, selection skips absent port zero.",
    "SARB_WORD_1_EMPTY_THEN_RESUME": "An empty head between two transfers keeps its owner.",
    "SARB_ADV_1_IDLE_WITH_HEAD": "Ready and valid ungranted heads do not cause a transfer.",
    "SARB_REL_1_RESET_MID_PACKET": "Reset after a non-tail transfer clears grant and msel.",
    "SARB_OUT_1_MSEL_VALUES": "Selections latch all four msel values.",
    "SARB_OUT_1_MSEL_INPUT_CHANGES": "A stalled owner ignores changes on its msel input.",
    "SARB_GAP_1_TAIL_CONTENDER": "A tail-beat request is replaced in the gap and cannot win.",
}
EXCLUDED = {}
RANDOM_CYCLES = 6000


def word(rng, valid=0, last=None):
    return {
        "tvalid": valid,
        "tlast": rng.getrandbits(1) if last is None else int(last),
        "tdata": rng.getrandbits(32),
    }


class WordBuffer:
    """The occupancy, head latency and registered ready of an oxd_fifo."""

    def __init__(self, depth, latency):
        self.depth = depth
        self.latency = latency
        self.reset()

    def reset(self):
        self.entries = deque()
        self.ready = False

    def head(self, beat):
        if self.entries and self.entries[0][0] <= beat:
            return self.entries[0][1]
        return None

    def step(self, beat, pop, payload=None):
        if pop:
            self.entries.popleft()
        if payload is not None:
            self.entries.append((beat + self.latency, payload))
        self.ready = len(self.entries) < self.depth


class Slave:
    """Packet-mode slave with a buffered source and changeable configuration."""

    def __init__(self):
        self.buffer = WordBuffer(depth=5, latency=2)
        self.reset()

    def reset(self):
        self.buffer.reset()
        self.offered = None
        self.words_left = 0
        self.packet_msel = 0
        self.at_header = True
        self.dropping = False
        self.disabled_beats = 0

    def offer_word(self, rng, arrival):
        # The upstream source starts offering independently of this FIFO's
        # ready and saves the entire offer until the FIFO accepts it.
        if self.offered is None and rng.random() < arrival:
            if not self.words_left:
                self.words_left = rng.choice((1, 1, 2, 2, 3, 5, 8, rng.randrange(9, 65)))
                self.packet_msel = rng.randrange(4)
            self.offered = (word(rng, valid=1, last=self.words_left == 1), self.packet_msel)

    def drive(self, beat, rng, granted, subscriptions, withdrawal):
        # SSP_HEAD, SSP_REQ and SSP_ROUTE. A route can disappear while the
        # header is waiting. Changing a route cannot replace a granted head.
        current = None if self.disabled_beats else self.buffer.head(beat)
        if current is None:
            return False, rng.randrange(4), word(rng), False
        head, msel = current
        request = False
        discard = self.dropping
        if self.at_header and not granted:
            request = bool(subscriptions & (1 << msel)) and rng.random() >= withdrawal
            discard = not request
        return request, msel if request else rng.randrange(4), head, discard

    def step(self, beat, head, take, discard):
        # SSP_POP and SSP_STATE: only a transfer or a configured discard pops
        # the queued word. A tail makes the next word a fresh header.
        pop = take or discard
        if pop:
            self.at_header = bool(head["tlast"])
            self.dropping = discard and not self.at_header
        push = self.offered if self.buffer.ready and not self.disabled_beats else None
        self.buffer.step(beat, pop, push)
        if push is not None:
            self.words_left -= 1
            self.offered = None
        if self.disabled_beats:
            # SSP_STATE resets framing while disabled. Buffered words survive.
            self.at_header = True
            self.dropping = False
            self.disabled_beats -= 1


class Broadcast:
    """Packet-mode subscribers with SMP_BUF and the join's msel filtering."""

    def __init__(self):
        self.buffers = (WordBuffer(3, 1), WordBuffer(5, 2), WordBuffer(3, 1))
        self.masks = (15, 15, 15)

    def configure(self, rng):
        self.masks = rng.choice(((15, 15, 15), (0, 0, 0),
                                 tuple(rng.randrange(16) for _ in self.buffers)))

    def subscriptions(self):
        first, second, third = self.masks
        return first | second | third

    def receivers(self, msel):
        return [bool(mask & (1 << msel)) for mask in self.masks]

    def ready(self, msel):
        # SJN_READY: the empty set of subscribers is ready too.
        return int(all(buffer.ready for buffer, selected in
                       zip(self.buffers, self.receivers(msel)) if selected))

    def step(self, beat, rng, drain, inputs, outputs):
        received = outputs["word_o"] if outputs["adv_o"] else None
        for buffer, selected in zip(self.buffers, self.receivers(outputs["msel_o"])):
            if not inputs["rst_n"]:
                buffer.reset()
            else:
                pop = buffer.head(beat) is not None and rng.random() < drain
                buffer.step(beat, pop, received if selected else None)


def random_trace(ports, rng):
    """Vary source load, subscriber routing and downstream drain independently."""
    sources = [Slave() for _ in range(ports.params["NUM_S"])]
    broadcast = Broadcast()
    yield ports.noise(rng, rst_n=0, req_i=0)

    reset_left = 0
    for beat in range(1, RANDOM_CYCLES):
        if beat % 89 == 1:
            arrival = rng.choice((0, 0.004, 0.04, 0.35, 0.95))
            withdrawal = rng.choice((0, 0.015, 0.08))
        if beat % 61 == 1:
            drain = rng.choice((0, 0.10, 0.40, 0.85, 1))
        if rng.random() < 0.012:
            broadcast.configure(rng)
        if not reset_left and rng.random() < 0.006:
            reset_left = rng.randrange(1, 5)

        # Both grant and msel are registers. Use their new values before
        # driving the source request and the join's combinational ready.
        current = ports.now()
        grants = current["gnt_o"]
        subscriptions = broadcast.subscriptions()
        req, selects, heads, discards = 0, [], [], []
        for slave, source in enumerate(sources):
            source.offer_word(rng, arrival)
            request, msel, head, discard = source.drive(
                beat, rng, bool(grants & (1 << slave)), subscriptions, withdrawal
            )
            req |= int(request) << slave
            selects.append(msel)
            heads.append(head)
            discards.append(discard)

        inputs = ports.idle(
            rst_n=int(not reset_left), req_i=req, msel_i=selects, head_i=heads,
            sub_ready_i=broadcast.ready(current["msel_o"]),
        )
        outputs = yield inputs

        for slave, source in enumerate(sources):
            if reset_left:
                source.reset()
            else:
                head = heads[slave]
                granted = bool(outputs["gnt_o"] & (1 << slave))
                take = granted and bool(outputs["adv_o"])
                source.step(beat, head, take, discards[slave])
                if granted and head["tvalid"] and not take and rng.random() < 0.035:
                    source.disabled_beats = rng.randrange(1, 6)
        broadcast.step(beat, rng, drain, inputs, outputs)
        if reset_left:
            reset_left -= 1


def directed(ports):
    """Exercise persistent contention and changes at the release boundary."""
    return [
        ("all ports continuously backlogged", all_backlogged(ports)),
        ("wrap with changing contenders and same-port reuse", release_boundary(ports)),
    ]


def all_backlogged(ports):
    rng = random.Random(1)
    num_slaves = ports.params["NUM_S"]
    all_requests = (1 << num_slaves) - 1
    heads = [word(rng, valid=1, last=1) for _ in range(num_slaves)]
    selects = [rng.randrange(4) for _ in range(num_slaves)]
    yield ports.noise(rng, rst_n=0, req_i=0)
    for _ in range(2 * num_slaves + 2):
        grant = ports.now()["gnt_o"]
        outputs = yield ports.idle(
            req_i=all_requests & ~grant, msel_i=selects, head_i=heads, sub_ready_i=1
        )
        if outputs["adv_o"]:
            slave = outputs["gnt_o"].bit_length() - 1
            heads = heads.copy()
            heads[slave] = word(rng, valid=1, last=1)
            selects = selects.copy()
            selects[slave] = rng.randrange(4)


def release_boundary(ports):
    rng = random.Random(2)
    num_slaves = ports.params["NUM_S"]
    last_slave = 1 << (num_slaves - 1)
    middle_slave = 1 << (num_slaves // 2)
    queued = 1 | middle_slave | last_slave
    heads = [word(rng, valid=int(bool(queued & (1 << slave))), last=1)
             for slave in range(num_slaves)]
    selects = [rng.randrange(4) for _ in range(num_slaves)]
    yield ports.noise(rng, rst_n=0, req_i=0)
    for requests in (last_slave, 1, middle_slave | last_slave, 0, middle_slave, 0, 0):
        grant = ports.now()["gnt_o"]
        outputs = yield ports.idle(
            req_i=requests & ~grant, msel_i=selects, head_i=heads, sub_ready_i=1
        )
        if outputs["adv_o"]:
            slave = outputs["gnt_o"].bit_length() - 1
            heads = heads.copy()
            heads[slave] = word(rng, valid=1, last=1)
            selects = selects.copy()
            selects[slave] = rng.randrange(4)


class Beat:
    """Pin observations and events derived from one recorded cycle."""

    def __init__(self, cycle):
        inputs, outputs = cycle["in"], cycle["out"]
        self.running = bool(inputs["rst_n"])
        self.req = inputs["req_i"]
        self.selects = inputs["msel_i"]
        self.heads = inputs["head_i"]
        self.ready = bool(inputs["sub_ready_i"])
        self.grant = outputs["gnt_o"]
        self.slave = self.grant.bit_length() - 1
        self.one_owner = self.grant.bit_count() == 1
        self.msel = outputs["msel_o"]
        self.word = outputs["word_o"]
        self.valid = bool(self.word["tvalid"])
        self.advance = bool(outputs["adv_o"])
        self.tail = self.advance and bool(self.word["tlast"])
        self.forwarding = self.one_owner and self.word == self.heads[self.slave]


def picked(before, after):
    """Recognize a registered selection from the immediately preceding inputs."""
    return (before.running and not before.grant and after.one_owner
            and bool(before.req & after.grant) and after.msel == before.selects[after.slave])


def registered_transition(before, after):
    if not before.running:
        return after.grant == after.msel == 0
    if before.grant or not before.req:
        grant = 0 if before.tail else before.grant
        return after.grant == grant and after.msel == before.msel
    return picked(before, after)


def sample_picks(beats, hit, num_slaves):
    """Use observed winners to locate the pointer and track pending requests."""
    all_requests = (1 << num_slaves) - 1
    pointer = withdrawn = previous_req = 0
    wrapped = False
    tested_ptrs, selected_msels = set(), set()
    backlogged = deque(maxlen=num_slaves + 1)
    for before, after in pairwise(beats):
        if registered_transition(before, after):
            hit("SARB_OUT_1")
        if not before.running:
            pointer = withdrawn = previous_req = 0
            wrapped = False
            backlogged.clear()
            continue

        withdrawn |= previous_req & ~before.req & ~before.grant
        withdrawn &= ~(before.req | before.grant)
        previous_req = before.req
        selection = picked(before, after)
        stayed_idle = not (before.grant or before.req or after.grant) and after.msel == before.msel
        if selection or stayed_idle:
            # An absent request must lose even if it would have had higher priority.
            distance = (after.slave - pointer) % num_slaves if selection else num_slaves
            if any(withdrawn & (1 << ((pointer + offset) % num_slaves))
                   for offset in range(distance)):
                hit("SARB_PICK_4")
            withdrawn = 0

        if (not after.running or after.req != (all_requests & ~after.grant)
                or before.req != (all_requests & ~before.grant)):
            backlogged.clear()
        elif selection:
            backlogged.append(after.slave)
            if len(backlogged) == num_slaves + 1:
                first = backlogged[0]
                if all(slave == (first + offset) % num_slaves
                       for offset, slave in enumerate(backlogged)):
                    hit("SARB_FAIR_1")

        if not selection:
            continue
        if before.req.bit_count() == 1:
            hit("SARB_PICK_1_SINGLE")
        if before.req == all_requests:
            hit("SARB_PICK_1_ALL")
        predecessor = (pointer - 1) % num_slaves
        if after.slave == pointer and before.req & (1 << predecessor):
            tested_ptrs.add(pointer)
        if after.slave == num_slaves - 1:
            hit("SARB_PICK_3")
        # Require a previously observed last-port win for the wrap case.
        if (pointer == 0 and wrapped and not before.req & 1 and before.req.bit_count() > 1
                and after.grant == (before.req & -before.req)):
            hit("SARB_PICK_3_WRAP_SKIP")
        wrapped = after.slave == num_slaves - 1
        pointer = (after.slave + 1) % num_slaves
        selected_msels.add(after.msel)

    if len(tested_ptrs) == num_slaves:
        hit("SARB_PICK_2")
    if selected_msels == set(range(4)):
        hit("SARB_OUT_1_MSEL_VALUES")


def sample_packets(beats, hit, num_slaves):
    forwarded = set()
    transfers = tail_stalls = 0
    saw_empty = False
    hidden_head = None
    for index in range(1, len(beats) - 1):
        previous, beat, following = beats[index - 1:index + 2]
        same_packet = previous.running and previous.grant == beat.grant and not previous.tail
        if not same_packet:
            transfers = tail_stalls = 0
            saw_empty = False
            hidden_head = None

        if not beat.running:
            hidden_head = None
            if (beat.one_owner and transfers and not beat.tail and beat.msel
                    and following.grant == following.msel == 0):
                hit("SARB_REL_1_RESET_MID_PACKET")
            continue
        if not beat.grant and beat.ready and not (beat.valid or beat.advance):
            if any(head["tvalid"] for head in beat.heads):
                hit("SARB_ADV_1_IDLE_WITH_HEAD")
        if not beat.forwarding:
            hidden_head = None
            continue

        if (same_packet and previous.forwarding and previous.valid
                and not previous.ready and not previous.advance):
            if beat.word == previous.word:
                hit("SARB_ENV_HOLD_1")
                if (beat.selects[beat.slave] != previous.selects[beat.slave]
                        and beat.msel == previous.msel):
                    hit("SARB_OUT_1_MSEL_INPUT_CHANGES")
            elif not beat.valid and not beat.ready and not beat.advance:
                hidden_head = previous.word
        if hidden_head is not None and (beat.valid or beat.advance):
            if beat.word == hidden_head and beat.advance == beat.ready:
                hit("SARB_ENV_HOLD_2")
            hidden_head = None
        if same_packet and not beat.tail and following.grant == beat.grant:
            if beat.req & ~previous.req:
                hit("SARB_HOLD_1_RISE")
            if previous.req & ~beat.req:
                hit("SARB_HOLD_1_FALL")

        if not beat.valid and beat.ready and not beat.advance and following.grant == beat.grant:
            hit("SARB_ADV_1_EMPTY")
            saw_empty |= transfers > 0
        if beat.valid and not beat.ready and not beat.advance:
            hit("SARB_ADV_1_BLOCKED")
            if beat.word["tlast"] and following.grant == beat.grant and following.word == beat.word:
                tail_stalls += 1
            else:
                tail_stalls = 0
        elif beat.valid and beat.ready and beat.advance:
            hit("SARB_ADV_1_ACCEPT")
            forwarded.add(beat.slave)
            transfers += 1
            if saw_empty:
                hit("SARB_WORD_1_EMPTY_THEN_RESUME")
                saw_empty = False
            if beat.tail and not following.grant:
                if transfers == 1:
                    hit("SARB_REL_1")
                if tail_stalls >= 2:
                    hit("SARB_REL_2")
                if index + 2 < len(beats) and picked(following, beats[index + 2]):
                    next_grant = beats[index + 2].grant
                    if following.req & beat.grant:
                        hit("SARB_ENV_REQ_1")
                    if next_grant == beat.grant:
                        hit("SARB_GAP_1_SAME")
                    else:
                        hit("SARB_GAP_1_DIFFERENT")
                    if beat.req and not beat.req & following.req:
                        hit("SARB_GAP_1_TAIL_CONTENDER")
        else:
            tail_stalls = 0

    if len(forwarded) == num_slaves:
        hit("SARB_WORD_1")


def sample(cycles, hit):
    """Sample completed events from one trace."""
    if not cycles:
        return
    beats = [Beat(cycle) for cycle in cycles]
    num_slaves = len(beats[0].heads)
    sample_picks(beats, hit, num_slaves)
    sample_packets(beats, hit, num_slaves)
