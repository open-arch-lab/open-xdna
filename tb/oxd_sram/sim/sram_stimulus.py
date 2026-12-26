"""Directed and independent-probability random SRAM traffic."""
import random


def _data(number, width):
    return ((number * 0x9E3779B97F4A7C15) ^ (number << (number % width))) & ((1 << width) - 1)


def _beat(ce=0, we=0, addr=0, wmask=0, wdata=0):
    return {"ce_i": int(ce), "we_i": int(we), "addr_i": int(addr),
            "wmask_i": int(wmask), "wdata_i": int(wdata)}


def directed(depth, addr_w, width, mask_w):
    seq, serial = [], 1

    def add(*args, **kwargs):
        nonlocal serial
        if "wdata" not in kwargs:
            kwargs["wdata"] = _data(serial, width)
            serial += 1
        seq.append(_beat(*args, **kwargs))

    def write_read(addr, mask):
        add(ce=1, we=1, addr=addr, wmask=mask)
        add(ce=1, we=0, addr=addr)
        add(ce=0, we=0, addr=addr, wmask=0)

    for mask in range(1 << mask_w):
        write_read(0, mask)
    add(ce=1, we=1, addr=0, wmask=(1 << mask_w) - 1)
    add(ce=1, we=1, addr=0, wmask=1)
    add(ce=1, we=0, addr=0)
    add(ce=0, we=0, addr=0)
    for addr in dict.fromkeys([0, depth - 1] + [1 << bit for bit in range(addr_w)]):
        write_read(addr, (1 << mask_w) - 1)
    for mask in (1, 2, 4, 8):
        write_read(depth // 3, mask)
    for addr in (0, depth - 1, depth // 2, 1):
        add(ce=1, we=0, addr=addr)
    add(ce=0, we=0, addr=0)
    for addr in (0, depth - 1, depth // 2):
        add(ce=0, we=1, addr=addr, wmask=(1 << mask_w) - 1)
    for addr in (0, depth - 1, depth // 2):
        add(ce=1, we=0, addr=addr)
        add(ce=0, we=0, addr=addr)
    return seq


def random_trace(seed, depth, addr_w, width, mask_w, cycles=5000):
    rng = random.Random(seed)
    trace = []
    for t in range(cycles):
        phase = (t // max(1, cycles // 4)) % 4
        wp, rp = ((0.80, 0.08), (0.08, 0.80), (0.88, 0.88), (0.03, 0.03))[phase]
        write, read = rng.random() < wp, rng.random() < rp
        ce = int(write or read)
        we = int(write and not read)
        if write and read:
            we = int(rng.random() < 0.5)
        if not ce:
            we = rng.randrange(2)
        addr = rng.randrange(min(depth, 8)) if rng.random() < 0.80 else rng.randrange(depth)
        trace.append(_beat(ce=ce, we=we, addr=addr,
                           wmask=rng.randrange(1 << mask_w), wdata=rng.getrandbits(width)))
    return trace
