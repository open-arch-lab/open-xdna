"""Directed and constrained-random pin stimuli for oxd_fifo."""
import random


def _data(number, width):
    mask = (1 << width) - 1
    # Distinct values with activity in the high bits for the 512-bit case.
    value = (number * 0x9E3779B97F4A7C15) ^ (number << (number % width))
    if number & 1:
        value ^= mask >> (number % min(width, 37))
    return value & mask


def _beat(rst_n=1, clr=0, valid=0, data=0, ready=0):
    return {"rst_n": int(rst_n), "clr_i": int(clr), "in_valid_i": int(valid),
            "in_data_i": int(data), "out_ready_i": int(ready)}


def directed(width, depth, lat):
    seq = [_beat(rst_n=0, data=_data(1, width), valid=1, ready=1)]
    serial = 2

    def add(*args, **kwargs):
        nonlocal serial
        if "data" not in kwargs:
            kwargs["data"] = _data(serial, width)
            serial += 1
        seq.append(_beat(*args, **kwargs))

    # Exercise all four input combinations at every boundary count.  The
    # drain after each block starts the next block from an empty FIFO.
    for target in (0, 1, max(1, depth - 1), depth):
        for _ in range(target):
            add(valid=1, ready=0)
        for valid in (0, 1):
            for ready in (0, 1):
                add(valid=valid, ready=ready)
        for _ in range(depth + lat + 2):
            add(valid=0, ready=1)

    # Clear drops a held head, then also wins over a simultaneous push/pop.
    add(valid=1, ready=0)
    for _ in range(lat + 1):
        add(valid=0, ready=0)
    add(clr=1, valid=0, ready=0)
    for _ in range(lat + 2):
        add(valid=0, ready=0)
    add(valid=1, ready=0)
    for _ in range(lat + 1):
        add(valid=0, ready=0)
    add(clr=1, valid=1, ready=1)
    for _ in range(lat + 2):
        add(valid=0, ready=0)

    # A full FIFO sees changed data, a withdrawn request, and then a drain.
    for _ in range(depth):
        add(valid=1, ready=0)
    changed_old = _data(serial, width)
    serial += 1
    changed_new = _data(serial, width)
    serial += 1
    add(valid=1, ready=0, data=changed_old)
    add(valid=1, ready=0, data=changed_new)
    add(valid=0, ready=1)
    add(valid=1, ready=0, data=changed_new)
    for _ in range(depth + lat + 2):
        add(valid=0, ready=1)

    # Fill again with an intentional write gap before reaching full.
    add(valid=1, ready=0)
    add(valid=0, ready=0)
    for _ in range(max(0, depth - 1)):
        add(valid=1, ready=0)
    for _ in range(depth + lat + 2):
        add(valid=0, ready=1)

    # Reset with a live queue while both sides request a transfer.  Reset must
    # discard the queued item and the requests on that beat.
    add(valid=1, ready=0)
    for _ in range(lat + 1):
        add(valid=0, ready=0)
    add(rst_n=0, valid=1, ready=1, clr=1)
    for _ in range(depth + lat + 2):
        add(valid=0, ready=1)

    # Rotate the ring pointer before each full/empty observation.  A pop from
    # full is followed by a push into the newly opened slot, then the FIFO is
    # drained.  Repeating this for every offset makes every pointer position
    # observable without relying on random traffic.
    for _offset in range(depth):
        for _ in range(depth):
            add(valid=1, ready=0)
        add(valid=0, ready=1)
        add(valid=1, ready=0)
        for _ in range(depth + lat + 2):
            add(valid=0, ready=1)

    # Queue head held under back-pressure and pointer wrap through several
    # complete cycles.
    add(valid=1, ready=0)
    for _ in range(lat + 2):
        add(valid=0, ready=0)
    add(valid=0, ready=1)
    for _ in range(depth * 4 + lat + 4):
        add(valid=1, ready=1)
    for _ in range(depth + lat + 2):
        add(valid=0, ready=1)

    # The LAT=2 cases distinguish one- and two-cycle maturation of a new head.
    if lat == 2:
        add(valid=1, ready=0)
        for _ in range(lat + 1):
            add(valid=0, ready=0)
        # Replace the sole mature item while accepting a new one.  The new
        # head is visible after exactly two beats for LAT=2.
        add(valid=1, ready=1)
        add(valid=0, ready=0)
        add(valid=0, ready=0)
        for _ in range(depth + 2):
            add(valid=0, ready=1)
        for _ in range(depth):
            add(valid=1, ready=0)
        for _ in range(2):
            add(valid=0, ready=0)
        add(valid=1, ready=1)
        add(valid=0, ready=0)
        add(valid=0, ready=0)
        for _ in range(depth + 3):
            add(valid=0, ready=1)

    # More than 32 uninterrupted transfers for FIFO_RATE.
    for _ in range(48 + lat + depth):
        add(valid=1, ready=1)
    for _ in range(depth + lat + 2):
        add(valid=0, ready=1)
    return seq


def random_trace(seed, width, depth, lat, cycles=5000):
    rng = random.Random(seed)
    trace = []
    serial = seed + 0x10000
    for t in range(cycles):
        rst_n = 0 if (t == 0 or rng.random() < 0.008) else 1
        # Include sparse, medium and saturated traffic.  Data and all other
        # fields remain random during reset because reset ignores them.
        phase = (t // max(1, cycles // 4)) % 4
        write_probability = (0.96, 0.12, 0.96, 0.04)[phase]
        read_probability = (0.04, 0.96, 0.96, 0.04)[phase]
        clr = int(rng.random() < 0.025)
        valid = int(rng.random() < write_probability)
        ready = int(rng.random() < read_probability)
        trace.append(_beat(rst_n=rst_n, clr=clr, valid=valid,
                           data=_data(serial, width), ready=ready))
        serial += 1
    return trace
