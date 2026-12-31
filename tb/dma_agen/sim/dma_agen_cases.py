"""Constrained-random and directed pin traces, with observed coverage."""

from collections import deque
from random import Random


RANDOM_CYCLES = 12000
ADDRESS_SPACE = 1 << 14
ROW_SLOTS = 6
WRAPS = (0, 1, 2, 255)
STRIDES = (1, 2, 4, 8192)

POINTS = {
    "AGEN_ENV_LOAD_1": "Load on the cycle after a last transfer, then see the new first segment",
    "AGEN_ENV_RUN_1_SINGLE": "One blocked cycle followed by acceptance of the held segment",
    "AGEN_ENV_RUN_1_MULTIPLE": "Several blocked cycles followed by acceptance of the held segment",
    "AGEN_LOAD_1": "Successive different BDs load at the earliest opportunity and output differs",
    "AGEN_CLR_1_PARTIAL": "Clear after progress without a transfer, then observe idle with run high",
    "AGEN_CLR_1_LOAD": "Clear and load on an idle cycle, then observe no segment with run high",
    "AGEN_CLR_1_TRANSFER": "Clear and accept a nonlast segment, then observe idle with run high",
    "AGEN_ADDR_3": "Transferred word addresses cross the 14-bit boundary",
    "AGEN_ADDR_4_DIM0": "Finish partway through an inner group after an inner wrap",
    "AGEN_ADDR_4_DIM1": "Finish at a group boundary partway through a plane",
    "AGEN_ADDR_4_DIM2": "Finish at a plane boundary after using a nonzero outer index",
    "AGEN_SEG_1": "Accept one segment with both first and last, then observe idle with run high",
    "AGEN_SEG_2": "With an active BD, suppress valid while run is low and then resume",
    "AGEN_STEP_1_CONTIGUOUS": "Accept consecutive segments of the same BD",
    "AGEN_STEP_1_INTERRUPTED": "Accept segments of the same BD on both sides of backpressure",
    "AGEN_COVER_1": "Expand a completed random BD and match the full word-address formula",
    "AGEN_RATE_1_CONTIGUOUS": "Accept an entire BD of at least three segments without gaps",
    "AGEN_RATE_1_SINGLE_WORD": "Accept an entire strided BD of at least three single-word segments without gaps",
    **{
        f"AGEN_ADDR_1_W{dim}_{value}": f"Observe an address that exercises wrap field W{dim}={value}"
        for dim in range(2) for value in WRAPS
    },
    **{
        f"AGEN_ADDR_2_S{dim}_{value}": f"Observe a word using stride {value} in dimension {dim}"
        for dim in range(3) for value in STRIDES
    },
    **{f"AGEN_LEN_1_LANE_{lane}": f"Accept the first segment starting in lane {lane}" for lane in range(4)},
    **{
        f"AGEN_LEN_2_{limit}_{count}": (
            f"Accept a {count}-word segment limited by {limit}; at four words a row tie is allowed"
        )
        for limit in ("ROW", "BD", "WRAP") for count in range(1, 5)
    },
    "AGEN_ENV_RUN_1_NO_WAIT": "Raise valid after several consecutive cycles of ready low and valid low",
    "AGEN_ENV_RUN_1_LAST_STALLED": "Hold a blocked last segment through its eventual acceptance",
    "AGEN_CLR_1_STALLED": "Clear on a blocked segment, then observe idle with run high",
    "AGEN_CLR_1_RELOAD": "Reload the same record immediately after clearing a BD, then see new data",
    "AGEN_LOAD_1_RESET_LOAD": "Load in reset, immediately reload, and see only the second BD",
    "AGEN_STEP_1_RESET_TRANSFER": "Reset while accepting a nonlast segment and see idle next cycle",
    "AGEN_STEP_1_RESET_WAIT": "Reset while the preceding blocked segment is still visible and see idle next cycle",
    "AGEN_STEP_1_RESET_RUN_LOW": "Drop run at reset after backpressure and then see idle with run high",
    "AGEN_LEN_2_NO_MERGE": "Accept physically adjacent segments in the same row across an inner wrap",
    "AGEN_ADDR_3_DOUBLE_CARRY": "Wrap the address as both inner indices roll over into the third dimension",
    "AGEN_COVER_1_MAX": "Complete and expand a BD at the maximum length",
    "AGEN_COVER_1_MAX_MINUS_ONE": "Complete and expand a BD one word below the maximum length",
    "AGEN_SEG_2_BEFORE_FIRST": "Pause a loaded BD before the first segment and then see the first segment",
    "AGEN_SEG_2_MID_BD": "Pause between accepted segments and then see the next segment",
}
EXCLUDED = {}


def _descriptor(noise, rng):
    """Keep random bits outside the address fields and bias useful geometries."""
    length = rng.choices((8, 32, 128, ADDRESS_SPACE - 1), (52, 39, 7, 2))[0]
    wraps = (0, 0, 1, 2, 3, 4, 5, 7, 8, 255)
    steps = (0, 1, 2, 3, 4, 7, 8191)
    return noise | {
        "bad": 0,
        "addr": rng.choice((noise["addr"], noise["addr"], ADDRESS_SPACE - rng.randint(1, 8))),
        "len": rng.randint(1, length),
        "w0": rng.choice((*wraps, noise["w0"])),
        "w1": rng.choice((*wraps, noise["w1"])),
        "s0": rng.choice((0, 0, 0, 0, *steps, noise["s0"])),
        "s1": rng.choice((*steps, noise["s1"])),
        "s2": rng.choice((*steps, noise["s2"])),
    }


class DescriptorSource:
    """Track the channel's BD lifetime and group the load payload and record."""

    def __init__(self, rng):
        self.rng = rng
        self.active = False
        self.waiting = False
        self.pending = None

    def drive(self, inputs, offer, run):
        if self.pending is None and offer:
            self.pending = (_descriptor(inputs["bd_i"], self.rng), inputs["rec_i"])
        load = self.pending is not None and not self.active
        if load:
            inputs["bd_i"], inputs["rec_i"] = self.pending
        inputs["load_i"] = int(load)
        # Preserve run across a blocked clear as well as ordinary backpressure.
        inputs["run_i"] = int(self.waiting or run)

    def advance(self, inputs, segment):
        reset = not inputs["rst_n"]
        clear = inputs["clr_i"]
        received = segment["valid"] and inputs["seg_ready_i"]
        self.waiting = not reset and segment["valid"] and not received
        if reset or clear or inputs["load_i"]:
            self.pending = None
        if reset or clear:
            self.active = False
        elif inputs["load_i"]:
            self.active = True
        elif received and segment["last"]:
            self.active = False


class WriteSlots:
    """S2DP_ALLOC/FILL/FREE/FLUSH as seen at the row-slot interface."""

    def __init__(self):
        self.words_missing = deque()

    def ready(self):
        return int(len(self.words_missing) < ROW_SLOTS)

    def advance(self, inputs, segment, fill, grant):
        slots = self.words_missing
        if not inputs["rst_n"] or inputs["clr_i"]:
            slots.clear()
            return
        if grant and slots and slots[0] == 0:
            slots.popleft()
        if fill:
            for index, missing in enumerate(slots):
                if missing:
                    slots[index] -= 1
                    break
        if segment["valid"] and inputs["seg_ready_i"]:
            slots.append(segment["len"])


def random_trace(ports, rng):
    """Independently vary BD offers, run, incoming words and write grants."""
    source = DescriptorSource(rng)
    slots = WriteSlots()
    for tick in range(RANDOM_CYCLES):
        if tick % 127 == 0:
            offer = rng.choice((0.07, 0.4, 0.9, 1.0))
            run = rng.choice((0.25, 0.8, 1.0, 1.0))
        if tick % 179 == 0:
            fill = rng.choice((0.15, 0.7, 1.0, 1.0))
        if tick % 211 == 0:
            grant = rng.choice((0.0, 0.2, 0.8, 1.0, 1.0))
        inputs = ports.noise(
            rng, rst_n=int(tick != 0 and rng.random() >= 0.005),
            clr_i=int(rng.random() < 0.014), seg_ready_i=slots.ready(),
        )
        source.drive(inputs, rng.random() < offer, rng.random() < run)
        if tick == 0:
            inputs["load_i"] = 0
        outputs = yield inputs
        if not inputs["rst_n"]:
            # Power-on data is undefined, and even a later reset cancels both peers.
            source.advance(inputs, {"valid": 0})
            slots.advance(inputs, {"valid": 0}, False, False)
        else:
            segment = outputs["seg_o"]
            source.advance(inputs, segment)
            slots.advance(inputs, segment, rng.random() < fill, rng.random() < grant)


def _drive_bds(ports, rng, descriptors):
    """Run geometry cases at full rate, starting each BD after the prior last."""
    yield ports.noise(rng, rst_n=0, load_i=0)
    for record, geometry in enumerate(descriptors):
        inputs = ports.noise(rng, clr_i=0, load_i=1, run_i=1, seg_ready_i=1)
        inputs["bd_i"] |= dict(bad=0, addr=0, len=1, w0=0, w1=0, s0=0, s1=0, s2=0) | geometry
        inputs["rec_i"] = record % 4
        yield inputs
        for _ in range(inputs["bd_i"]["len"]):
            outputs = yield ports.noise(rng, clr_i=0, load_i=0, run_i=1, seg_ready_i=1)
            segment = outputs["seg_o"]
            if segment["valid"] and segment["last"]:
                break
    yield ports.noise(rng, clr_i=0, load_i=0, run_i=1, seg_ready_i=1)


def _reset_reloads(ports, rng):
    """Exercise the reset/load priority and cancel a held segment on reset."""
    def cycle(**changes):
        return ports.noise(rng, **(dict(
            load_i=0, run_i=1, clr_i=0, seg_ready_i=1,
        ) | changes))

    def load(address, **changes):
        values = cycle(**(dict(load_i=1) | changes))
        values["bd_i"] |= dict(bad=0, addr=address, len=7, w0=0, w1=0, s0=1)
        return values

    yield cycle(rst_n=0)
    yield load(3, rst_n=0)
    yield load(32)
    yield cycle(seg_ready_i=0)
    yield cycle(rst_n=0, run_i=0, seg_ready_i=0)
    yield load(64)
    yield cycle()
    yield cycle(rst_n=0)


def directed(ports):
    rng = Random(7631)
    geometries = [
        dict(len=260, w0=255, w1=2, s1=5),
        dict(len=517, w0=2, w1=255, s1=3, s2=8191),
        dict(addr=16380, len=9, w0=2, w1=2, s1=1, s2=8191),
        dict(len=ADDRESS_SPACE - 2),
        dict(len=ADDRESS_SPACE - 1, addr=3),
    ]
    return [
        ("wrap, stride and length boundaries", _drive_bds(ports, rng, geometries)),
        ("reset and immediate reuse", _reset_reloads(ports, rng)),
    ]


def _coordinate(bd, k):
    """Coordinates used to classify the addresses actually transferred."""
    w0, w1 = bd["w0"], bd["w1"]
    if not w0:
        return k, 0, 0
    if not w1:
        return k % w0, k // w0, 0
    return k % w0, k // w0 % w1, k // (w0 * w1)


def _raw_address(bd, k):
    return bd["addr"] + sum(index * (bd[f"s{dim}"] + 1)
                            for dim, index in enumerate(_coordinate(bd, k)))


def _sample_length(bd, k, segment, hit):
    if bd["s0"]:
        return
    count = segment["len"]
    limits = {"ROW": 4 - segment["lane"], "BD": bd["len"] - k}
    if bd["w0"]:
        limits["WRAP"] = bd["w0"] - k % bd["w0"]
    # Require a unique limiting factor where possible. At 4 words the
    # other two limits can win only in a tie with the row.
    for bound, length in limits.items():
        rivals = {name: value for name, value in limits.items() if name != bound}
        if count == length and all(
            value > count or (count == 4 and name == "ROW" and value == 4)
            for name, value in rivals.items()
        ):
            hit(f"AGEN_LEN_2_{bound}_{count}")


def _sample_addresses(bd, k, words, previous_word, hit):
    w0, w1 = bd["w0"], bd["w1"]
    plane = w0 * w1
    for offset, observed in enumerate(words):
        index = k + offset
        raw = _raw_address(bd, index)
        if observed != raw % ADDRESS_SPACE:
            continue
        if w0 in WRAPS and (index == w0 if w0 else index == 1 and w1):
            hit(f"AGEN_ADDR_1_W0_{w0}")
        if w0 and w1 in WRAPS and index == (plane if w1 else 2 * w0):
            hit(f"AGEN_ADDR_1_W1_{w1}")
        for dim, coordinate in enumerate(_coordinate(bd, index)):
            stride = bd[f"s{dim}"] + 1
            if coordinate == 1 and stride in STRIDES:
                hit(f"AGEN_ADDR_2_S{dim}_{stride}")
        if index and (previous_word if offset == 0 else words[offset - 1]) == (
            _raw_address(bd, index - 1) % ADDRESS_SPACE
        ):
            before = _raw_address(bd, index - 1)
            if raw // ADDRESS_SPACE > before // ADDRESS_SPACE:
                hit("AGEN_ADDR_3")
                if w0 > 1 and w1 > 1 and index % plane == 0:
                    hit("AGEN_ADDR_3_DOUBLE_CARRY")


def _sample_completion(bd, words, handshakes, loaded_at, randomized, hit):
    length = bd["len"]
    if len(words) != length:
        return
    w0, w1 = bd["w0"], bd["w1"]
    if w0 and length > w0 and length % w0:
        hit("AGEN_ADDR_4_DIM0")
    if w0 and w1 and length > w0 and length % w0 == 0 and length % (w0 * w1):
        hit("AGEN_ADDR_4_DIM1")
    if w0 and w1 and length >= 2 * w0 * w1 and length % (w0 * w1) == 0:
        hit("AGEN_ADDR_4_DIM2")
    if randomized or length >= ADDRESS_SPACE - 2:
        if all(word == _raw_address(bd, k) % ADDRESS_SPACE for k, word in enumerate(words)):
            if randomized:
                hit("AGEN_COVER_1")
            if length == ADDRESS_SPACE - 1:
                hit("AGEN_COVER_1_MAX")
            elif length == ADDRESS_SPACE - 2:
                hit("AGEN_COVER_1_MAX_MINUS_ONE")
    first_cycle = handshakes[0][0]
    last_cycle = handshakes[-1][0]
    if (len(handshakes) >= 3 and first_cycle == loaded_at + 1
            and last_cycle - first_cycle + 1 == len(handshakes)):
        hit("AGEN_RATE_1_CONTIGUOUS")
        if bd["s0"] and all(segment["len"] == 1 for _, segment in handshakes):
            hit("AGEN_RATE_1_SINGLE_WORD")


def _accepts(cycle):
    return cycle["out"]["seg_o"]["valid"] and cycle["in"]["seg_ready_i"]


def _idle_with_run(cycle):
    return cycle["in"]["run_i"] and not cycle["out"]["seg_o"]["valid"]


def _new_first(load, first):
    bd = load["in"]["bd_i"]
    segment = first["out"]["seg_o"]
    return (
        load["in"]["rst_n"] and load["in"]["load_i"] and not load["in"]["clr_i"]
        and _idle_with_run(load)
        and segment["valid"] and segment["first"] and segment["rec"] == load["in"]["rec_i"]
        and 4 * segment["row"] + segment["lane"] == bd["addr"]
    )


def _sample_abort(cycle, following, later, bd, record, words, blocked, hit):
    if not following or not _idle_with_run(following):
        return
    inputs = cycle["in"]
    segment = cycle["out"]["seg_o"]
    accepted = _accepts(cycle)
    if not inputs["rst_n"]:
        if inputs["load_i"] and later and _new_first(following, later):
            hit("AGEN_LOAD_1_RESET_LOAD")
        if bd is not None:
            if accepted and not segment["last"]:
                hit("AGEN_STEP_1_RESET_TRANSFER")
            if blocked:
                if not inputs["seg_ready_i"] and segment == blocked[-1]:
                    hit("AGEN_STEP_1_RESET_WAIT")
                if not inputs["run_i"] and not segment["valid"]:
                    hit("AGEN_STEP_1_RESET_RUN_LOW")
        return
    if inputs["load_i"]:
        hit("AGEN_CLR_1_LOAD")
    if bd is not None:
        if words and not accepted:
            hit("AGEN_CLR_1_PARTIAL")
        if accepted and not segment["last"]:
            hit("AGEN_CLR_1_TRANSFER")
        if segment["valid"] and not inputs["seg_ready_i"]:
            hit("AGEN_CLR_1_STALLED")
        if (later and _new_first(following, later) and following["in"]["rec_i"] == record
                and following["in"]["bd_i"]["addr"] != bd["addr"]):
            hit("AGEN_CLR_1_RELOAD")


def sample(cycles, hit):
    """Classify observed segments, transfers and the effects of clock edges."""
    bd = None
    record = None
    loaded_at = None
    words = []
    handshakes = []
    blocked = []
    paused = False
    quiet_not_ready = 0
    seen_reset = False

    for index, cycle in enumerate(cycles):
        inputs = cycle["in"]
        segment = cycle["out"]["seg_o"]
        following = cycles[index + 1] if index + 1 < len(cycles) else None
        later = cycles[index + 2] if index + 2 < len(cycles) else None
        accepted = _accepts(cycle)

        if not inputs["rst_n"] or inputs["clr_i"]:
            if seen_reset:
                _sample_abort(cycle, following, later, bd, record, words, blocked, hit)
            seen_reset |= not inputs["rst_n"]
            bd = None
            quiet_not_ready = 0
        elif inputs["load_i"]:
            bd = inputs["bd_i"]
            record = inputs["rec_i"]
            loaded_at = index
            words, handshakes, blocked = [], [], []
            paused = False
        elif bd is not None:
            if not inputs["run_i"] and not segment["valid"]:
                paused = True
            if segment["valid"]:
                if paused:
                    hit("AGEN_SEG_2")
                    hit("AGEN_SEG_2_MID_BD" if words else "AGEN_SEG_2_BEFORE_FIRST")
                    paused = False
                if quiet_not_ready >= 3 and not inputs["seg_ready_i"]:
                    hit("AGEN_ENV_RUN_1_NO_WAIT")
                if not accepted:
                    blocked.append(segment)
            if accepted:
                k = len(words)
                start = 4 * segment["row"] + segment["lane"]
                transferred = list(range(start, start + segment["len"]))
                if not k and segment["first"]:
                    hit(f"AGEN_LEN_1_LANE_{segment['lane']}")
                if handshakes:
                    last_index, last_segment = handshakes[-1]
                    if last_index == index - 1:
                        hit("AGEN_STEP_1_CONTIGUOUS")
                    if blocked and blocked[-1] == segment:
                        hit("AGEN_STEP_1_INTERRUPTED")
                    if (bd["w0"] and k % bd["w0"] == 0
                            and last_segment["row"] == segment["row"] and words[-1] + 1 == start):
                        hit("AGEN_LEN_2_NO_MERGE")
                if blocked and all(held == segment for held in blocked):
                    hit("AGEN_ENV_RUN_1_SINGLE" if len(blocked) == 1 else "AGEN_ENV_RUN_1_MULTIPLE")
                    if segment["last"]:
                        hit("AGEN_ENV_RUN_1_LAST_STALLED")
                blocked = []
                _sample_length(bd, k, segment, hit)
                _sample_addresses(bd, k, transferred, words[-1] if words else None, hit)
                words.extend(transferred)
                handshakes.append((index, segment))
                if segment["last"]:
                    if segment["first"] and len(handshakes) == 1 and following and _idle_with_run(following):
                        hit("AGEN_SEG_1")
                    if following and later and _new_first(following, later):
                        hit("AGEN_ENV_LOAD_1")
                        first = later["out"]["seg_o"]
                        old_first = handshakes[0][1]
                        if bd != following["in"]["bd_i"] and first != old_first:
                            hit("AGEN_LOAD_1")
                    randomized = cycle["label"].startswith("random ")
                    _sample_completion(bd, words, handshakes, loaded_at, randomized, hit)
                    bd = None

        if inputs["rst_n"] and not inputs["clr_i"]:
            quiet_not_ready = quiet_not_ready + 1 if not inputs["seg_ready_i"] and not segment["valid"] else 0
