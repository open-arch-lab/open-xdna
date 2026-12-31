"""Pin-level stimulus and functional coverage for ss_join."""

ARBITERS = range(6)
MSELS = range(4)

POINTS = {
    "SJN_CIRC_1_NONE": "A circuit word without a destination stays at the source.",
    "SJN_CIRC_1_ONE": "One ready master takes a circuit word.",
    "SJN_CIRC_1_SEVERAL": "Several ready masters take the same word, with other masters outside the group.",
    "SJN_CIRC_1_ALL": "All masters select one source and advance it together.",
    "SJN_CIRC_2": "Exactly one stalled member holds up a circuit multicast.",
    "SJN_CIRC_3_HEAD": "Only head_valid is missing.",
    "SJN_CIRC_3_DISABLED": "Only the circuit slave enable is missing.",
    "SJN_CIRC_3_PACKET": "Only the enabled slave's mode prevents advance.",
    "SJN_CIRC_3_SELECT": "Only selection is missing despite a disabled master naming the source.",
    "SJN_CIRC_3_READY": "Only the readiness of the sole destination is missing.",
    **{
        f"SJN_SUB_1_A{a}_K{k}": f"A single one-bit subscription to ({a}, {k}) is visible on arbiter {a}."
        for a in ARBITERS for k in MSELS
    },
    "SJN_SUB_2": "A single master on an arbiter sets several subscription bits.",
    "SJN_SUB_3_A6": "A stalled packet master with A=6 and E=15 creates no subscriptions or stalls.",
    "SJN_SUB_3_A7": "A stalled packet master with A=7 and E=15 creates no subscriptions or stalls.",
    "SJN_READY_1_NONE": "An arbiter without subscribers to the current msel is ready.",
    "SJN_READY_1_ONE": "The sole current receiver is stalled and blocks the arbiter.",
    "SJN_READY_1_SEVERAL": "Multiple current receivers are all ready and the arbiter is ready.",
    "SJN_READY_2": "A stalled subscriber to other msel values does not block ready current receivers.",

    # Additional boundary and interaction cases.
    "SJN_CIRC_1_RANGE": "An out-of-range circuit source cannot advance any eligible slave.",
    "SJN_CIRC_1_ALIAS": "A blocked packet receiver shares the low five sel bits with an advancing circuit.",
    "SJN_CIRC_2_RELEASE": "The last master releases a full multicast on the highest source in one cycle.",
    "SJN_SUB_1_EMPTY": "The only packet master on an arbiter has E=0 and stalls without effect.",
    "SJN_SUB_2_UNION": "Two disjoint nonempty subscription masks appear together on one arbiter.",
    "SJN_READY_1_DROP": "A drop-enabled master is the sole blocker of a packet multicast.",
    "SJN_READY_2_SWITCH": "Changing only msel moves from a blocked subscription to a ready one.",
}

EXCLUDED = {}


def _rates(rng):
    """Keep a load level for a short interval, independently for each side."""
    while True:
        rate = rng.choice((0.0, 0.1, 0.5, 0.9, 1.0))
        for _ in range(rng.randint(4, 24)):
            yield rate


def _vector(rng, width, rate):
    return sum(1 << index for index in range(width) if rng.random() < rate)


def _routes(ports, rng):
    """Mix sparse routes, groups targeting a few sources, and broad traffic."""
    scfg = ports.random(ports.inputs["scfg_i"], rng)
    mcfg = ports.random(ports.inputs["mcfg_i"], rng)
    for slave in scfg:
        slave["en"] = int(rng.random() < 0.85)
        if slave["en"]:
            slave["pkt"] = int(rng.random() < 0.25)

    sources = rng.sample(range(32), rng.choice((1, 2, 5, 32)))
    arbiters = rng.sample(range(8), rng.choice((1, 6, 8, 8)))
    packet_rate = rng.choice((0.0, 0.2, 0.5, 0.8, 1.0))
    enable_rate = rng.choice((0.25, 0.8, 0.95))
    for master in mcfg:
        master["en"] = int(rng.random() < enable_rate)
        if not master["en"]:
            continue
        master["pkt"] = int(rng.random() < packet_rate)
        if master["pkt"]:
            mask = rng.choice((1 << rng.choice(MSELS), rng.getrandbits(4)))
            master["sel"] = (mask << 3) | rng.choice(arbiters)
        else:
            # Leave the two unused bits of sel and drop random.
            master["sel"] = (master["sel"] & 0x60) | rng.choice(sources)
    return scfg, mcfg


def random_trace(ports, rng):
    """Mix unrestricted input changes with short bursts on stable routes."""
    supply, demand = _rates(rng), _rates(rng)
    remaining = 0
    for _ in range(6000):
        head_rate, ready_rate = next(supply), next(demand)
        if remaining == 0:
            # All inputs may change together, even after a stalled cycle.
            if rng.random() < 0.35:
                yield ports.noise(rng)
                continue
            scfg, mcfg = _routes(ports, rng)
            circuits = sum(1 << s for s, cfg in enumerate(scfg) if cfg["en"] and not cfg["pkt"])
            pending = 0
            msel = [rng.choice(MSELS) for _ in ARBITERS]
            remaining = rng.randint(1, 6)

        heads = pending | _vector(rng, len(scfg), head_rate)
        outputs = yield {
            "head_valid_i": heads,
            "scfg_i": scfg,
            "mcfg_i": mcfg,
            "m_ready_i": _vector(rng, len(mcfg), ready_rate),
            "msel_i": msel,
        }
        # Within a burst a blocked circuit keeps its word, and a blocked
        # arbiter keeps its current msel. Never mutate a previously sent list.
        pending = heads & circuits & ~outputs["circ_adv_o"]
        msel = [rng.choice(MSELS) if outputs["arb_ready_o"] & (1 << a) else msel[a] for a in ARBITERS]
        remaining -= 1


def directed(ports):
    num_s, num_m = ports.params["NUM_S"], ports.params["NUM_M"]
    all_ready = (1 << num_m) - 1
    circuit = ports.idle(
        head_valid_i=(1 << num_s) - 1,
        m_ready_i=all_ready,
        scfg_i=[dict(en=1, pkt=0) for _ in range(num_s)],
    )

    # Each of the masters is the last one needed, then releases the word.
    group = [
        dict(en=1, pkt=0, drop=m % 2, sel=((m % 4) << 5) | (num_s - 1))
        for m in range(num_m)
    ]
    multicast = circuit | {"mcfg_i": group}
    fanout = [multicast]
    for m in range(num_m):
        fanout.append(multicast | {"m_ready_i": all_ready ^ (1 << m)})
        fanout.append(multicast)

    # Isolate each invalid index so another route cannot hide an alias.
    invalid = []
    for source in range(num_s, 32):
        route = circuit["mcfg_i"].copy()
        route[0] = dict(en=1, pkt=0, drop=0, sel=source)
        invalid.append(circuit | {"mcfg_i": route})
    for arb in (6, 7):
        route = circuit["mcfg_i"].copy()
        route[-1] = dict(en=1, pkt=1, drop=1, sel=(15 << 3) | arb)
        invalid.append(circuit | {"mcfg_i": route, "m_ready_i": all_ready >> 1})

    # Switch only arbiter 5 between a blocked and an unblocked subscription.
    packet = ports.idle(m_ready_i=all_ready ^ 1)
    packet["mcfg_i"][0] = dict(en=1, pkt=1, drop=0, sel=(8 << 3) | 5)
    packet["mcfg_i"][-1] = dict(en=1, pkt=1, drop=1, sel=(1 << 3) | 5)
    switch = [packet | {"msel_i": [0, 0, 0, 0, 0, k]} for k in (3, 0, 3)]
    return [("full multicast", fanout), ("invalid indices", invalid), ("msel only", switch)]


def _bit(vector, index):
    return bool(vector & (1 << index))


def _sample_circuits(inputs, outputs, previous, hit):
    """Return the sources seen advancing for the mixed-mode coverage point."""
    advancing = set()
    masters = inputs["mcfg_i"]
    ready = inputs["m_ready_i"]
    advance = outputs["circ_adv_o"]
    circuits = [(m, cfg["sel"] & 31) for m, cfg in enumerate(masters) if cfg["en"] and not cfg["pkt"]]
    disabled = {cfg["sel"] & 31 for cfg in masters if not cfg["en"] and not cfg["pkt"]}
    slaves = inputs["scfg_i"]

    if (len(circuits) == 1 and circuits[0][1] >= len(slaves) and _bit(ready, circuits[0][0])
            and inputs["head_valid_i"] == (1 << len(slaves)) - 1
            and all(cfg["en"] and not cfg["pkt"] for cfg in slaves) and not advance):
        hit("SJN_CIRC_1_RANGE")

    for s, slave in enumerate(slaves):
        selected = [m for m, source in circuits if source == s]
        blocked = sum(1 for m in selected if not _bit(ready, m))
        valid = _bit(inputs["head_valid_i"], s)
        taken = _bit(advance, s)
        if not (valid and slave["en"] and not slave["pkt"]):
            # Hold the other three conditions true, splitting enable and mode.
            if selected and not blocked and not taken:
                if not valid and slave["en"] and not slave["pkt"]:
                    hit("SJN_CIRC_3_HEAD")
                if valid and not slave["en"] and not slave["pkt"]:
                    hit("SJN_CIRC_3_DISABLED")
                if valid and slave["en"] and slave["pkt"]:
                    hit("SJN_CIRC_3_PACKET")
            continue

        if not selected and not taken:
            hit("SJN_CIRC_1_NONE")
            if s in disabled and ready == (1 << len(masters)) - 1:
                hit("SJN_CIRC_3_SELECT")
        elif blocked == 1 and not taken:
            hit("SJN_CIRC_3_READY" if len(selected) == 1 else "SJN_CIRC_2")
        elif selected and not blocked and taken:
            advancing.add(s)
            if len(selected) == 1:
                hit("SJN_CIRC_1_ONE")
            elif len(selected) < len(masters):
                hit("SJN_CIRC_1_SEVERAL")
            else:
                hit("SJN_CIRC_1_ALL")
                last_stalled = ready ^ (1 << (len(masters) - 1))
                if (s == len(slaves) - 1 and previous and not _bit(previous["out"]["circ_adv_o"], s)
                        and previous["in"] == inputs | {"m_ready_i": last_stalled}):
                    hit("SJN_CIRC_2_RELEASE")
    return advancing


def _sample_subscriptions(arb, masks, stalled, sub, ready, hit):
    """Isolate one master's mask, or make both contributors distinguishable."""
    if len(masks) == 1:
        master, mask = next(iter(masks.items()))
        if sub != mask:
            return
        if mask.bit_count() == 1:
            k = mask.bit_length() - 1
            hit(f"SJN_SUB_1_A{arb}_K{k}")
        elif mask:
            hit("SJN_SUB_2")
        elif master in stalled and ready:
            hit("SJN_SUB_1_EMPTY")
    elif len(masks) == 2:
        first, second = masks.values()
        if first and second and not (first & second) and sub == (first | second):
            hit("SJN_SUB_2_UNION")


def _sample_packets(inputs, outputs, previous, advancing, hit):
    masters = inputs["mcfg_i"]
    packets = {m: cfg["sel"] for m, cfg in enumerate(masters) if cfg["en"] and cfg["pkt"]}
    stalled = {m for m in packets if not _bit(inputs["m_ready_i"], m)}
    sub = outputs["sub_o"]
    if len(packets) == 1 and sum(cfg["en"] for cfg in masters) == 1:
        m, sel = next(iter(packets.items()))
        arb = sel & 7
        if (arb in (6, 7) and sel >> 3 == 15 and m in stalled
                and not any(sub) and outputs["arb_ready_o"] == (1 << len(sub)) - 1):
            hit(f"SJN_SUB_3_A{arb}")

    for a, k in enumerate(inputs["msel_i"]):
        masks = {m: sel >> 3 for m, sel in packets.items() if sel & 7 == a}
        ready = _bit(outputs["arb_ready_o"], a)
        _sample_subscriptions(a, masks, stalled, sub[a], ready, hit)

        receivers = {m for m, mask in masks.items() if _bit(mask, k)}
        blocked = receivers & stalled
        if not receivers:
            if not _bit(sub[a], k) and ready:
                hit("SJN_READY_1_NONE")
            continue
        if not _bit(sub[a], k):
            continue
        if blocked and not ready:
            if len(receivers) == 1:
                hit("SJN_READY_1_ONE")
            elif len(blocked) == 1 and masters[next(iter(blocked))]["drop"]:
                hit("SJN_READY_1_DROP")
            if any((packets[m] & 31) in advancing for m in blocked):
                hit("SJN_CIRC_1_ALIAS")
        elif not blocked and ready:
            if len(receivers) > 1:
                hit("SJN_READY_1_SEVERAL")
            other_stalled = {m for m in stalled - receivers if masks.get(m)}
            if other_stalled:
                hit("SJN_READY_2")
                if previous and _switched_msel(previous, inputs, a, masks, other_stalled):
                    hit("SJN_READY_2_SWITCH")


def _switched_msel(previous, inputs, arb, masks, other_stalled):
    """Only the current msel changed, leaving the old, blocked receiver behind."""
    old = previous["in"]["msel_i"][arb]
    before = inputs["msel_i"].copy()
    before[arb] = old
    return (
        old != inputs["msel_i"][arb]
        and previous["in"] == inputs | {"msel_i": before}
        and any(_bit(masks[m], old) for m in other_stalled)
        and _bit(previous["out"]["sub_o"][arb], old)
        and not _bit(previous["out"]["arb_ready_o"], arb)
    )


def sample(cycles, hit):
    """Count a situation only when its result appears on the actual ports."""
    previous = None
    for cycle in cycles:
        advancing = _sample_circuits(cycle["in"], cycle["out"], previous, hit)
        _sample_packets(cycle["in"], cycle["out"], previous, advancing, hit)
        previous = cycle
