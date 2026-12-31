"""Stimulus and pin-level coverage for the eight event selectors."""

import random
from dataclasses import dataclass
from itertools import product


BOUNDARIES = {
    ("s", 25): "SEVT_NONE_1_25",
    ("s", 31): "SEVT_NONE_1_31",
    ("m", 23): "SEVT_NONE_2_23",
    ("m", 31): "SEVT_NONE_2_31",
}

POINTS = {
    "SEVT_OUT_1": "Each selector sees every port and pin combination, including missing indices.",
    "SEVT_OUT_2_IDLE": "An idle port reports idle.",
    "SEVT_OUT_2_RUNNING": "A transfer without TLAST reports running.",
    "SEVT_OUT_2_STALLED": "A blocked word reports stalled.",
    "SEVT_OUT_2_TLAST": "A packet end reports running and tlast together.",
    "SEVT_OUT_3": "At least three selectors report the same event for the same port.",
    "SEVT_OUT_4": "Switch ports during transfers and observe a change of event.",
    **{name: f"Select missing {side}{index} between two packet ends on the last legal port."
       for (side, index), name in BOUNDARIES.items()},
    "SEVT_OUT_2_MIX": "Idle, stalled, both kinds of transfer and a missing port in one cycle.",
    "SEVT_OUT_2_RELEASE": "Hold a last word stalled twice, then accept that same word.",
    "SEVT_OUT_2_WITHDRAW": "Withdraw a stalled last word as ready rises, leaving TLAST high.",
    "SEVT_OUT_2_CONSECUTIVE": "Accept two distinct last words on adjacent cycles.",
    "SEVT_OUT_4_SIDE": "Change only mst from a stalled port to a transferring port.",
    "SEVT_OUT_2_RESET": "All lanes show packet ends in reset, clear, then resume on the same ports.",
}

EXCLUDED = {}


@dataclass(frozen=True)
class Observation:
    """One selected input, optionally paired with its registered result."""

    port: tuple
    word: dict | None
    ready: int | None
    event: dict | None

    def pattern(self, lane):
        pins = () if self.word is None else (self.word["tvalid"], self.ready, self.word["tlast"])
        return lane, self.port, pins


def observe(inputs, events=None):
    for lane, selection in enumerate(inputs["sel_i"]):
        side = "m" if selection["mst"] else "s"
        index = selection["idx"]
        words = inputs[f"{side}_word_i"]
        word = ready = None
        if index < len(words):
            word = words[index]
            ready = (inputs[f"{side}_ready_i"] >> index) & 1
        event = events[lane] if events is not None else None
        yield Observation((side, index), word, ready, event)


def patterns(inputs):
    """Each of 48 real ports has eight pin combinations. Missing ports have no pins."""
    combinations = list(product((0, 1), repeat=3))
    return {
        (lane, (side, index), pins)
        for lane in range(len(inputs["sel_i"]))
        for side in ("s", "m")
        for index in range(32)
        for pins in (combinations if index < len(inputs[f"{side}_word_i"]) else [()])
    }


def rates(rng, choices):
    """Choose a fresh probability at independent intervals for each signal."""
    while True:
        probability = rng.choice(choices)
        for _ in range(rng.randint(8, 64)):
            yield probability


def stream(rng):
    """One observed port, with an independent source and sink until reset."""
    # Most ports send packets with a random last bit on each new word.
    # Section 3 also permits raw samples, including withdrawal during a stall.
    hold = rng.randrange(3) != 0
    pending = None
    offers = rates(rng, (0, 0.1, 0.5, 0.9, 1))
    accepts = rates(rng, (0, 0.1, 0.5, 0.9, 1))
    for offer, accept in zip(offers, accepts):
        word = pending or dict(
            tvalid=int(rng.random() < offer),
            tlast=rng.getrandbits(1),
            tdata=rng.getrandbits(32),
        )
        ready = int(rng.random() < accept)
        yield word, ready
        pending = word if hold and word["tvalid"] and not ready else None


def drive_bank(streams):
    """The ready bit for word i is bit i of the vector."""
    words, ready = [], 0
    for index, source in enumerate(streams):
        word, bit = next(source)
        words.append(word)
        ready |= bit << index
    return words, ready


def select(rng, previous, probability):
    """Mix persistent observations, independent updates and shared ports."""
    selections = []
    for old in previous:
        if rng.random() >= probability:
            selection = old
        elif selections and rng.random() < 0.15:
            selection = rng.choice(selections)
        else:
            selection = dict(mst=rng.getrandbits(1), idx=rng.getrandbits(5))
        selections.append(selection)
    return selections


def random_trace(ports, rng):
    """Both sides of each stream are inputs. No driver depends on evt_o."""
    remaining = patterns(ports.idle())
    reset_left = 1
    changes = rates(rng, (0.01, 0.1, 0.5, 1))
    for _ in range(6000):
        if not reset_left and rng.random() < 0.01:
            reset_left = rng.randint(1, 3)
        if reset_left:
            values = ports.noise(rng, rst_n=0)
            selections = values["sel_i"]
            slaves = [stream(rng) for _ in range(ports.params["NUM_S"])]
            masters = [stream(rng) for _ in range(ports.params["NUM_M"])]
            reset_left -= 1
        else:
            selections = select(rng, selections, next(changes))
            s_words, s_ready = drive_bank(slaves)
            m_words, m_ready = drive_bank(masters)
            values = dict(rst_n=1, sel_i=selections, s_word_i=s_words, s_ready_i=s_ready,
                          m_word_i=m_words, m_ready_i=m_ready)
            for lane, obs in enumerate(observe(values)):
                remaining.discard(obs.pattern(lane))
        yield values

    # End the packet streams. Fill only the holes of this seed with raw samples.
    yield ports.noise(rng, rst_n=0)
    for lane, (side, index), pins in sorted(remaining):
        values = ports.noise(rng)
        values["sel_i"][lane] = dict(mst=int(side == "m"), idx=index)
        if pins:
            valid, ready, last = pins
            values[f"{side}_word_i"][index].update(tvalid=valid, tlast=last)
            vector = f"{side}_ready_i"
            values[vector] = (values[vector] & ~(1 << index)) | (ready << index)
        yield values
    yield ports.noise(rng, rst_n=0)    # Observe the last sample before clearing it.


def directed(ports):
    """Cross all four invalid boundaries together, then reuse all lanes across reset."""
    rng = random.Random(1)
    last_s = ports.params["NUM_S"] - 1
    last_m = ports.params["NUM_M"] - 1
    legal = [dict(mst=0, idx=last_s), dict(mst=1, idx=last_m)] * 4
    # Keep a second selector on each boundary port while its partner goes out of range.
    outside = [dict(mst=0, idx=25), dict(mst=1, idx=23),
               dict(mst=0, idx=31), dict(mst=1, idx=31)] + legal[4:]

    def transfer(selections, last=1, reset=False):
        inputs = ports.noise(rng, sel_i=selections, rst_n=int(not reset))
        for side, index in (("s", last_s), ("m", last_m)):
            inputs[f"{side}_word_i"][index] = dict(tvalid=1, tlast=last, tdata=rng.getrandbits(32))
            inputs[f"{side}_ready_i"] |= 1 << index
        return inputs

    return [("last port, missing port and reset", [
        ports.noise(rng, rst_n=0),
        transfer(legal),
        transfer(outside),
        transfer(legal),
        transfer(legal, reset=True),
        transfer(legal, last=0),
        ports.noise(rng),
    ])]


def sample_events(lanes, remaining, hit):
    """Only count a port once its selector actually reports an event."""
    kinds = set()
    shared = {}
    for lane, obs in enumerate(lanes):
        event = obs.event
        if obs.word is None:
            if not any(event.values()):
                kinds.add("missing")
                remaining.discard(obs.pattern(lane))
            continue

        if not obs.word["tvalid"] and event["idle"]:
            kinds.add("idle")
        elif obs.word["tvalid"] and not obs.ready and event["stalled"]:
            kinds.add("stalled")
        elif (obs.word["tvalid"] and obs.ready and event["running"]
              and obs.word["tlast"] == event["tlast"]):
            kinds.add("tlast" if event["tlast"] else "running")
        else:
            continue
        remaining.discard(obs.pattern(lane))
        shared.setdefault(obs.port, []).append(event)

    for kind in kinds - {"missing"}:
        hit(f"SEVT_OUT_2_{kind.upper()}")
    if len(kinds) == 5:
        hit("SEVT_OUT_2_MIX")
    for group in shared.values():
        if len(group) >= 3 and all(event == group[0] for event in group):
            hit("SEVT_OUT_3")


def sample_sequence(first, prev, now, last_port, hit):
    """Follow a single selector for two or three consecutive non-reset samples."""
    if prev is None or now.word is None:
        return
    if prev.word is None:
        if (prev.port in BOUNDARIES and not any(prev.event.values()) and first is not None
                and first.port == now.port == last_port[prev.port[0]]
                and first.event["tlast"] and now.event["tlast"]):
            hit(BOUNDARIES[prev.port])
        return

    if prev.port != now.port:
        if prev.event["running"] and now.event["running"] and prev.event["tlast"] != now.event["tlast"]:
            hit("SEVT_OUT_4")
        if prev.port[1] == now.port[1] and prev.event["stalled"] and now.event["running"]:
            hit("SEVT_OUT_4_SIDE")
        return

    if prev.event["tlast"] and now.event["tlast"] and prev.word["tdata"] != now.word["tdata"]:
        hit("SEVT_OUT_2_CONSECUTIVE")
    if prev.event["stalled"] and prev.word["tlast"]:
        if not now.word["tvalid"] and now.word["tlast"] and now.ready and now.event["idle"]:
            hit("SEVT_OUT_2_WITHDRAW")
        if (first is not None and first.port == now.port and first.event["stalled"]
                and first.word == prev.word == now.word and now.event["tlast"]):
            hit("SEVT_OUT_2_RELEASE")


def sample(cycles, hit):
    """Align the register delay before collecting either single-cycle or sequence coverage."""
    if not cycles:
        return
    inputs = cycles[0]["in"]
    last_port = {side: (side, len(inputs[f"{side}_word_i"]) - 1) for side in ("s", "m")}
    empty = [None] * len(inputs["sel_i"])
    first = previous = empty
    restart = None
    remaining = patterns(inputs)
    for current, following in zip(cycles, cycles[1:]):
        inputs = current["in"]
        events = following["out"]["evt_o"]
        if not inputs["rst_n"]:
            # The preceding sample is visible during reset. The clear appears one cycle later.
            restart = None
            if (all(obs and obs.event["tlast"] for obs in previous)
                    and not any(any(event.values()) for event in events)):
                restart = [obs.port for obs in previous]
            first = previous = empty
            continue

        lanes = list(observe(inputs, events))
        if (restart is not None and restart == [obs.port for obs in lanes]
                and all(obs.event["running"] and not obs.event["tlast"] for obs in lanes)):
            hit("SEVT_OUT_2_RESET")
        restart = None
        sample_events(lanes, remaining, hit)
        for lane, obs in enumerate(lanes):
            sample_sequence(first[lane], previous[lane], obs, last_port, hit)
        first, previous = previous, lanes

    if not remaining:
        hit("SEVT_OUT_1")
