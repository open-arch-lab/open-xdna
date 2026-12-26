"""Configuration-port traffic helpers."""
import random


def idle(rng=None, rst_n=1):
    rng = rng or random
    return {
        "rst_n": int(rst_n),
        "cfg_req_i": 0,
        "cfg_we_i": rng.randrange(2),
        "cfg_addr_i": rng.getrandbits(20),
        "cfg_wdata_i": rng.getrandbits(32),
    }


def access(addr, data=0, write=True, idle_cycles=0, rng=None, reset_at=None):
    rng = rng or random
    fields = {
        "cfg_req_i": 1,
        "cfg_we_i": int(write),
        "cfg_addr_i": int(addr),
        "cfg_wdata_i": int(data) & 0xffffffff,
    }
    seq = []
    for beat in range(2):
        item = {"rst_n": int(reset_at is None or beat != reset_at)}
        item.update(fields)
        seq.append(item)
    if reset_at is not None:
        item = {"rst_n": 1}
        item.update(fields)
        seq.append(item)
        if reset_at == 1:
            seq.append(dict(item))
    for _ in range(idle_cycles):
        seq.append(idle(rng))
    return seq


def reset(cycles=1, rng=None):
    return [idle(rng, rst_n=0) for _ in range(cycles)]
