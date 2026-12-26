"""Directed and constrained-random vectors for ct_align."""

import random

from align_model import PREFIX_LENGTH

MASK256 = (1 << 256) - 1
MASK128 = (1 << 128) - 1


def _prefix_window(prefix, offset, variant):
    length = PREFIX_LENGTH[prefix]
    shift = 16 * offset
    packet_mask = ((1 << (8 * length)) - 1) << shift
    before = (1 << shift) - 1
    after = MASK256 ^ (packet_mask | before)
    if variant == 0:
        value = 0
    elif variant == 1:
        value = MASK256
    elif variant == 2:
        value = packet_mask
    elif variant == 3:
        value = MASK256 ^ packet_mask
    elif variant == 4:
        value = before
    elif variant == 5:
        value = after
    elif variant == 6:
        value = int("aa" * 32, 16)
    else:
        value = int("55" * 32, 16)
    value &= MASK256
    value = (value & ~(0xf << shift)) | (prefix << shift)
    return value


def _vector(win, valid, offset, label):
    return {"win_i": win, "vld_i": valid, "ofs_i": offset, "label": label}


def _distinct_window(prefix, offset):
    value = 0
    for halfword in range(16):
        word = (0x1000 + halfword * 0x111 + prefix * 0x100 + offset * 7) & 0xffff
        value |= word << (16 * halfword)
    shift = 16 * offset
    return (value & ~(0xf << shift)) | (prefix << shift)


def directed():
    vectors = []
    for prefix in range(16):
        for offset in range(8):
            for valid in range(4):
                seen = set()
                for variant in range(8):
                    value = _prefix_window(prefix, offset, variant)
                    if value in seen:
                        shift = 16 * offset
                        for bit in range(4, 8 * PREFIX_LENGTH[prefix]):
                            candidate = value ^ (1 << (shift + bit))
                            if candidate not in seen:
                                value = candidate
                                break
                    seen.add(value)
                    vectors.append(_vector(value, valid, offset, "directed"))
            distinct = _distinct_window(prefix, offset)
            for valid in range(4):
                vectors.append(_vector(distinct, valid, offset, "directed"))

    # Change only the invalid upper block for packets wholly in block zero.
    for prefix in range(16):
        length = PREFIX_LENGTH[prefix]
        for offset in range(8):
            if 2 * offset + length > 16:
                continue
            base = _prefix_window(prefix, offset, 6) & MASK128
            vectors.append(_vector(base, 1, offset, "invalid_block"))
            vectors.append(_vector(base | (MASK128 << 128), 1, offset,
                                   "invalid_block"))
            vectors.append(_vector(base, 3, offset, "invalid_block"))
            vectors.append(_vector(base, 1, offset, "invalid_block"))
            vectors.append(_vector(base | (MASK128 << 128), 3, offset,
                                   "invalid_block"))
    return vectors


def random_trace(seed, cycles=5000):
    rng = random.Random(seed)
    vectors = []
    for index in range(cycles):
        win = rng.getrandbits(256)
        valid = rng.randrange(4)
        offset = rng.randrange(8)
        vectors.append(_vector(win, valid, offset, "random_%d" % seed))
    return vectors
