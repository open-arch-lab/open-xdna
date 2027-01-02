"""Input protocol monitors for ct_ctrl, independent of the stimulus state."""

from functools import lru_cache


MASK = 0xfffff
WIDTH = dict(nop=1, lda=21, ldb=16, st=21, mv=22, alu=20, lng=42, vec=26)
# ISA 3.3. Each template gives byte count, fixed ones and slot offsets.
# All bits outside the slots are fixed, including padding zeros.
TEMPLATES = [
    (2, 0x1, dict(nop=15)),
    (4, 0x10000019, dict(alu=7)),
    (4, 0x19, dict(lda=6)),
    (4, 0x38000019, dict(ldb=11)),
    (4, 0x18000019, dict(mv=5)),
    (4, 0x8000019, dict(st=6)),
    (4, 0x9, dict(vec=6)),
    (6, 0x1d, dict(lda=27, alu=7)),
    (6, 0x7d, dict(lda=27, ldb=11)),
    (6, 0xd, dict(lda=27, mv=5)),
    (6, 0x35, dict(lda=27, st=6)),
    (6, 0x100000000005, dict(ldb=27, alu=7)),
    (6, 0x5, dict(ldb=27, mv=5)),
    (6, 0x80000000005, dict(ldb=27, st=6)),
    (6, 0x15, dict(lng=6)),
    (6, 0x3d, dict(st=27, alu=7)),
    (8, 0x843, dict(alu=34, mv=12)),
    (8, 0x100000023, dict(alu=34, vec=6)),
    (8, 0x13, dict(lda=43, ldb=27, alu=7)),
    (8, 0x33, dict(lda=43, ldb=27, st=6)),
    (8, 0x400000023, dict(lda=43, vec=6)),
    (8, 0x23, dict(ldb=43, vec=6)),
    (8, 0x600000023, dict(mv=37, vec=6)),
    (8, 0x43, dict(nop=63, lng=12)),
    (8, 0x53, dict(st=43, ldb=27, alu=7)),
    (8, 0x3, dict(st=43, mv=12)),
    (8, 0x200000023, dict(st=43, vec=6)),
    (10, 0x10000001b, dict(alu=55, mv=33, vec=6)),
    (10, 0x8bb, dict(lda=59, alu=34, mv=12)),
    (10, 0x2b, dict(lda=59, alu=34, vec=6)),
    (10, 0xebb, dict(lda=59, ldb=43, mv=12)),
    (10, 0x1d0000000b, dict(lda=59, ldb=43, vec=6)),
    (10, 0xbb, dict(lda=59, lng=12)),
    (10, 0x20000000b, dict(lda=59, mv=37, vec=6)),
    (10, 0x7b, dict(lda=59, st=38, alu=7)),
    (10, 0x2bb, dict(lda=59, st=38, mv=12)),
    (10, 0x90000000b, dict(lda=59, st=38, vec=6)),
    (10, 0x83b, dict(ldb=59, alu=34, mv=12)),
    (10, 0x20000002b, dict(ldb=59, alu=34, vec=6)),
    (10, 0x3b, dict(ldb=59, lng=12)),
    (10, 0x60000000b, dict(ldb=59, mv=37, vec=6)),
    (10, 0x1b, dict(lng=33, vec=6)),
    (10, 0x93b, dict(st=59, alu=34, mv=12)),
    (10, 0x10000002b, dict(st=59, alu=34, vec=6)),
    (10, 0x6bb, dict(st=59, ldb=43, mv=12)),
    (10, 0x10000000b, dict(st=59, ldb=43, vec=6)),
    (10, 0x13b, dict(st=59, lng=12)),
    (10, 0x40000000b, dict(st=59, mv=37, vec=6)),
    (12, 0x100000007, dict(lda=75, alu=55, mv=33, vec=6)),
    (12, 0x8b7, dict(lda=75, ldb=59, alu=34, mv=12)),
    (12, 0x137, dict(lda=75, ldb=59, alu=34, st=13)),
    (12, 0x300000027, dict(lda=75, ldb=59, alu=34, vec=6)),
    (12, 0xb7, dict(lda=75, ldb=59, lng=12)),
    (12, 0x200000027, dict(lda=75, ldb=59, mv=37, vec=6)),
    (12, 0xf7, dict(lda=75, ldb=59, st=38, mv=12)),
    (12, 0xe00000027, dict(lda=75, ldb=59, st=38, vec=6)),
    (12, 0x7, dict(lda=75, lng=33, vec=6)),
    (12, 0x877, dict(lda=75, st=54, alu=34, mv=12)),
    (12, 0x27, dict(lda=75, st=54, alu=34, vec=6)),
    (12, 0x77, dict(lda=75, st=54, lng=12)),
    (12, 0x1a00000027, dict(ldb=80, alu=59, mv=37, vec=6)),
    (12, 0xa00000027, dict(ldb=80, lng=37, vec=6)),
    (12, 0x100000017, dict(st=75, alu=55, mv=33, vec=6)),
    (12, 0x837, dict(st=75, ldb=59, alu=34, mv=12)),
    (12, 0x100000027, dict(st=75, ldb=59, alu=34, vec=6)),
    (12, 0x37, dict(st=75, ldb=59, lng=12)),
    (12, 0x600000027, dict(st=75, ldb=59, mv=37, vec=6)),
    (12, 0x17, dict(st=75, lng=33, vec=6)),
    (14, 0x10000007f, dict(lda=91, ldb=75, alu=55, mv=33, st=11)),
    (14, 0x10000000f, dict(lda=91, ldb=75, alu=55, mv=33, vec=6)),
    (14, 0x2f, dict(lda=91, ldb=75, alu=55, st=32, vec=6)),
    (14, 0x7f, dict(lda=91, ldb=75, lng=33, st=11)),
    (14, 0xf, dict(lda=91, ldb=75, lng=33, vec=6)),
    (14, 0x4000000000002f, dict(lda=91, st=70, mv=32, vec=6)),
    (14, 0x10000001f, dict(st=91, ldb=75, alu=55, mv=33, vec=6)),
    (14, 0x1f, dict(st=91, ldb=75, lng=33, vec=6)),
    (16, 0x8000000, dict(ldb=112, lda=91, st=70, alu=50, mv=28, vec=1)),
    (16, 0x0, dict(ldb=112, lda=91, st=70, lng=28, vec=1)),
]

# Fixed opcode bits from the ISA slot catalog (chapters 4-8), grouped
# by event class. Branch and system operands are checked separately.
# Each row is (mask, possible values, event or None).
OPCODES = {
    "nop": [
        (0x1, (0x0,), None),
    ],
    "alu": [
        (0x3ff, (0x38, 0x78, 0xb8, 0xf8, 0x138, 0x178, 0x1b8, 0x1f8, 0x238), None),
        (0x3c1f, (0x404, 0xc04, 0x2404, 0x2c04), "acq"),
        (0x1f, (0x1, 0x3, 0x5, 0x7, 0x9, 0xb, 0xc, 0xd, 0xf, 0x11, 0x13, 0x14, 0x15, 0x17, 0x19, 0x1b, 0x1c,
            0x1d, 0x1f), None),
        (0x7, (0x2, 0x6), None),
        (0xfffff, (0x0, 0x10, 0x30), None),
        (0x3ffff, (0x20,), None),
        (0xffc7f, (0x8, 0x28), None),
        (0x7f, (0x18,), None),
        (0x7ff, (0x40,), None),
        (0x3c1f, (0x4, 0x804, 0x2004, 0x2804), "rel"),
    ],
    "lng": [
        (0x3e00001ffff, (0x2, 0x4), None),
        (0x1ffff, (0x6, 0x10006), None),
        (0x7, (0x1,), None),
        (0x3ffffffffff, (0x0,), None),
    ],
    "mv": [
        (0x33, (0x33,), None),
        (0x3c7fff, (0x132,), None),
        (0x180ff, (0x72, 0xf2, 0x8072, 0x80f2, 0x10072, 0x100f2), None),
        (0x37, (0x34,), None),
        (0xff, (0xb2,), None),
        (0x3fffff, (0x38,), None),
        (0x7fc3, (0x1800, 0x1801, 0x1802, 0x1c00, 0x1c01, 0x1c02, 0x3800, 0x3801, 0x3802, 0x6c00, 0x6c01,
            0x6c02), "vec"),
        (0x7c03, (0x1000, 0x1001, 0x1002, 0x1400, 0x1401, 0x1402, 0x2000, 0x2001, 0x2002, 0x2400, 0x2401,
            0x2402, 0x2800, 0x2801, 0x2802, 0x2c00, 0x2c01, 0x2c02, 0x3000, 0x3001, 0x3002, 0x3400, 0x3401,
            0x3402, 0x4000, 0x4001, 0x4002, 0x4400, 0x4401, 0x4402, 0x4801, 0x5000, 0x5001, 0x5002, 0x5400,
            0x5401, 0x5402, 0x5801), "vec"),
        (0x3fc03, (0x0, 0x1, 0x2, 0x800, 0x801, 0x802, 0x4c02, 0x5c02), "vec"),
        (0x381ff, (0x13d, 0x1013d, 0x2013d, 0x3013d), "vec"),
        (0x383ff, (0x3d, 0x1003d, 0x2003d, 0x3003d), "vec"),
        (0x1f83f, (0x3e,), "vec"),
        (0x3c7fc3, (0x3c00, 0x3c01, 0x3c02), "vec"),
        (0x3803f, (0x31, 0x39, 0x8039, 0x803d, 0x10031, 0x10039, 0x18039, 0x1803d, 0x20031, 0x20039,
            0x28039, 0x2803d, 0x30031, 0x30039, 0x38039, 0x3803d), "vec"),
        (0x703f, (0x35, 0x1035, 0x2035, 0x3035, 0x4035, 0x5035, 0x6035, 0x7035), "vec"),
        (0x3c7c03, (0x6000, 0x6001, 0x6002, 0x6400, 0x6401, 0x6402, 0x6801, 0x7000, 0x7001, 0x7002, 0x7400,
            0x7401, 0x7402, 0x7801), "vec"),
        (0x387ff, (0x8036,), "vec"),
        (0x3f, (0x3a,), "vec"),
        (0x803f, (0x36,), "vec"),
        (0x30303, (0x303, 0x10303, 0x20303, 0x30303), "vec"),
        (0x38003, (0x10003,), "vec"),
        (0x8003, (0x8003,), "vec"),
        (0x18003, (0x3,), "vec"),
        (0x3ff, (0x3a, 0x13a, 0x23a, 0x33a), "vec"),
        (0x783f, (0x83e, 0x283e, 0x483e, 0x683e), "vec"),
        (0x27c3f, (0x103e, 0x303e, 0x503e, 0x703e), "vec"),
        (0x2783f, (0x183e, 0x383e, 0x583e, 0x783e), "vec"),
    ],
    "vec": [
        (0x3ffffff, (0x1e0,), None),
        (0x1f00f, (0xe000, 0xe004, 0xe008, 0xe00c), "vec"),
        (0x7, (0x1, 0x3, 0x5, 0x7), "vec"),
        (0xc07, (0xc01, 0xc03, 0xc05, 0xc07), "vec"),
        (0xcc07, (0xcc01, 0xcc03, 0xcc05, 0xcc07), "vec"),
        (0x1000f, (0x0, 0x4, 0x8, 0xc, 0x10000, 0x10004, 0x10008, 0x1000c), "vec"),
        (0x10c0f, (0xc00, 0xc04, 0xc08, 0xc0c, 0x10c00, 0x10c04, 0x10c08, 0x10c0c), "vec"),
        (0x1cc0f, (0xcc00, 0xcc04, 0xcc08, 0xcc0c, 0x1cc00, 0x1cc04, 0x1cc08, 0x1cc0c), "vec"),
        (0xe007, (0x2, 0x6, 0x8002, 0x8006), "vec"),
        (0x3ffff0f, (0xf008,), "vec"),
        (0x3ffff07, (0x1ff001,), "vec"),
        (0x3e1ff0f, (0xf000,), "vec"),
        (0x1f0007, (0x1f0001, 0x1f0005), "vec"),
        (0x1f0c07, (0x1f0c01, 0x1f0c05), "vec"),
        (0x1fcc07, (0x1fcc01, 0x1fcc05), "vec"),
        (0x1f000f, (0x1e0000, 0x1e0008), "vec"),
        (0x1f0c0f, (0x1e0c00, 0x1e0c08), "vec"),
        (0x1fcc0f, (0x1ecc00, 0x1ecc08), "vec"),
        (0x1ff0f, (0x1f004,), "vec"),
        (0xff07, (0xf001,), "vec"),
    ],
    "lda": [
        (0x7f07, (0x2007, 0x2200, 0x2207, 0x2407, 0x2807, 0x2c07, 0x3007, 0x3200, 0x3407, 0x3807, 0x3c07,
            0x4007, 0x4200, 0x4207, 0x4407, 0x4807, 0x4c07, 0x6007, 0x6200, 0x6207, 0x6407, 0x6807, 0x6c07),
            "load"),
        (0x7f01, (0x2201, 0x4201, 0x6201), "load"),
        (0x7f3f, (0x2203, 0x4203, 0x6203), "load"),
        (0x27f07, (0x7, 0x200, 0x207, 0x407, 0x807, 0xc07), "load"),
        (0x27f01, (0x201,), "load"),
        (0x27f3f, (0x203,), "load"),
        (0x3f07, (0x1007, 0x1200, 0x1407, 0x1807, 0x1c07), "load"),
        (0x3ff07, (0xe00,), None),
        (0xf01, (0xa01,), "load"),
        (0x701, (0x601,), "load"),
        (0x101, (0x101,), "load"),
        (0xf3f, (0xa03,), "load"),
        (0x73f, (0x603,), "load"),
        (0x13f, (0x103,), "load"),
        (0x301, (0x1,), None),
        (0x1fff07, (0x600, 0x100600), "sget"),
        (0x1fffff, (0x0,), None),
        (0x70cf, (0x20c6, 0x60c6), None),
        (0x270cf, (0xc6,), None),
        (0xcf, (0xca, 0xce), None),
        (0x7f07, (0x2400, 0x2c00, 0x3400, 0x3c00, 0x4400, 0x4c00, 0x6400, 0x6c00), "store"),
        (0x27f07, (0x400, 0xc00), "store"),
        (0x3f07, (0x1400, 0x1c00), "store"),
        (0x3ff07, (0x20007,), "load"),
        (0x7307, (0x2004, 0x2104, 0x2204, 0x2304, 0x3004, 0x3104, 0x3204, 0x3304, 0x4004, 0x4104, 0x4204,
            0x4304, 0x6004, 0x6104, 0x6204, 0x6304), "load"),
        (0x730f, (0x2100, 0x2108, 0x2300, 0x2308, 0x3100, 0x3108, 0x3300, 0x3308, 0x4100, 0x4108, 0x4300,
            0x4308, 0x6100, 0x6108, 0x6300, 0x6308), "load"),
        (0x7f03, (0x2202, 0x4202, 0x6202), "load"),
        (0x27307, (0x4, 0x104, 0x204, 0x304), "load"),
        (0x2730f, (0x100, 0x108, 0x300, 0x308), "load"),
        (0x27f03, (0x202,), "load"),
        (0x3307, (0x1004, 0x1104, 0x1204, 0x1304), "load"),
        (0x330f, (0x1100, 0x1108, 0x1300, 0x1308), "load"),
        (0xf03, (0xa02,), "load"),
        (0x703, (0x602,), "load"),
        (0x103, (0x102,), "load"),
        (0xf07, (0xa07,), "load"),
        (0x707, (0x607,), "load"),
        (0x107, (0x107,), "load"),
        (0x1fff0f, (0x7004, 0x700c), "cget"),
        (0x1fff03, (0x2,), "cget"),
    ],
    "st": [
        (0x1c0707, (0x400, 0x40400, 0x80400, 0x100400, 0x140400, 0x180400), "sput"),
        (0x1f8f07, (0x404, 0x40404, 0x80404, 0x100404, 0x140404, 0x180404), "sput"),
        (0x1fff01, (0x7800, 0x47800, 0x87800, 0x107800, 0x147800, 0x187800), "sput"),
        (0x1fffff, (0x0,), None),
        (0x70cf, (0x20c5, 0x60c5), None),
        (0x270cf, (0xc5,), None),
        (0xcf, (0xcd,), None),
        (0x7f01, (0x2200, 0x4200, 0x6200), "store"),
        (0x7f3f, (0x222a, 0x422a, 0x622a), "store"),
        (0x27f01, (0x200,), "store"),
        (0x27f3f, (0x22a,), "store"),
        (0x3ff01, (0x27800,), None),
        (0x101, (0x100,), "store"),
        (0xf01, (0xa00,), "store"),
        (0x701, (0x600,), "store"),
        (0xf3f, (0xa2a,), "store"),
        (0x73f, (0x62a,), "store"),
        (0x13f, (0x12a,), "store"),
        (0xff07, (0x7,), None),
        (0x1f303, (0x1, 0x10001), None),
        (0x1fff03, (0x1f002,), "cput"),
        (0xff0f, (0xf00a, 0xf40a, 0xf80a, 0xfc0a), None),
        (0xf307, (0x7006, 0x7106, 0x7206, 0x7306), None),
        (0x1f30f, (0xf002, 0xf102, 0xf202, 0xf302), None),
        (0xf30f, (0x7002, 0x7102, 0x7202, 0x7302), None),
        (0x7f07, (0x2203, 0x2207, 0x2407, 0x3407, 0x4203, 0x4207, 0x4407, 0x6203, 0x6207, 0x6407), "store"),
        (0xf07, (0xa03, 0xa07), "store"),
        (0x707, (0x603, 0x607), "store"),
        (0x107, (0x103, 0x107), "store"),
        (0x7f0f, (0x200a, 0x240a, 0x280a, 0x2c0a, 0x300a, 0x340a, 0x380a, 0x3c0a, 0x400a, 0x440a, 0x480a,
            0x4c0a, 0x600a, 0x640a, 0x680a, 0x6c0a), "store"),
        (0x7307, (0x2006, 0x2106, 0x2206, 0x2306, 0x3006, 0x3106, 0x3206, 0x3306, 0x4006, 0x4106, 0x4206,
            0x4306, 0x6006, 0x6106, 0x6206, 0x6306), "store"),
        (0x730f, (0x2002, 0x2102, 0x2202, 0x2302, 0x3002, 0x3102, 0x3202, 0x3302, 0x4002, 0x4102, 0x4202,
            0x4302, 0x6002, 0x6102, 0x6202, 0x6302), "store"),
        (0x7f03, (0x2201, 0x4201, 0x6201), "store"),
        (0x27f07, (0x203, 0x207, 0x407), "store"),
        (0x27f0f, (0xa, 0x40a, 0x80a, 0xc0a), "store"),
        (0x27307, (0x6, 0x106, 0x206, 0x306), "store"),
        (0x2730f, (0x2, 0x102, 0x202, 0x302), "store"),
        (0x27f03, (0x201,), "store"),
        (0x3f07, (0x1407,), "store"),
        (0x3f0f, (0x100a, 0x140a, 0x180a, 0x1c0a), "store"),
        (0x3307, (0x1006, 0x1106, 0x1206, 0x1306), "store"),
        (0x330f, (0x1002, 0x1102, 0x1202, 0x1302), "store"),
        (0xf03, (0xa01,), "store"),
        (0x703, (0x601,), "store"),
        (0x103, (0x101,), "store"),
    ],
    "ldb": [
        (0xffff, (0x0,), None),
        (0x3e3, (0x161, 0x261), None),
        (0x13e3, (0x361,), None),
        (0x63, (0x60, 0x62), None),
        (0x383, (0x3, 0x101, 0x103, 0x181, 0x201, 0x203, 0x301), "load"),
        (0x387, (0x80, 0x82, 0x84, 0x86, 0x180, 0x182, 0x184, 0x186, 0x280, 0x282, 0x284, 0x286), "load"),
        (0x1383, (0x1, 0x303), "load"),
        (0x1387, (0x380, 0x382, 0x384, 0x386), "load"),
        (0x783, (0x83, 0x183, 0x283, 0x483, 0x583, 0x683), "load"),
        (0x1fff, (0x100, 0x300, 0x500, 0x700, 0x1100, 0x1300, 0x1500, 0x1700), "load"),
        (0x1f83, (0x900, 0x1900), "load"),
        (0x1fe3, (0xb00, 0xd00, 0xf00, 0x1b00, 0x1d00, 0x1f00), "load"),
        (0x183, (0x81,), "load"),
        (0x787, (0x200, 0x202, 0x204, 0x206), None),
    ],
}


def packet_length(bits):
    return (16, 2, 16, 8, 16, 6, 16, 12, 16, 4, 16, 10, 16, 6, 16, 14)[bits & 15]


@lru_cache(maxsize=4096)
def split(bits):
    """DEC_SLOT, DEC_NO_TEMPLATE. Only return slots present in the packet."""
    for length, fixed, offsets in TEMPLATES:
        if length != packet_length(bits):
            continue
        slots = {k: bits >> pos & ((1 << WIDTH[k]) - 1) for k, pos in offsets.items()}
        if fixed | sum(slots[k] << pos for k, pos in offsets.items()) == bits:
            return slots
    return {}


def scalar_valid(code, source=False):
    if code & 7 == 7:
        return code >> 3 in (0, 2, 4, 8, 10, 12) or source and code >> 3 == 6
    if code & 7 == 1:
        return code >> 3 < 12
    if code & 7 == 5:
        return code >> 3 < 10
    return True


def reserved(slot, value):
    # DEC_RESERVED. Scalar destinations, source fields and vextract operands.
    if slot == "lng" and value & 7 == 1:
        return not scalar_valid(value >> 15 & 127)
    if slot == "alu":
        if value & 7 == 2:
            return value >> 9 & 63 not in (1, *range(0, 64, 2))
        if value & 0x7ff == 0x40:
            return value >> 11 & 15 >= 12
    if slot == "mv":
        if value & 255 == 0xb2:
            return not (scalar_valid(value >> 15) and scalar_valid(value >> 8 & 127, True))
        if value & 63 == 0x35:
            return value >> 6 & 15 >= 12 or (value >> 13 & 3 != 3 and not scalar_valid(value >> 15))
    return False


@lru_cache(maxsize=4096)
def decode(bits):
    """CTRL_ENV_DEC. Decode the branch, system and event fields, with tier2 enabled."""
    slots = split(bits)
    events = set()
    if not slots:
        return None
    for slot, value in slots.items():
        if reserved(slot, value):
            return None
        for mask, codes, event in OPCODES[slot]:
            if value & mask in codes:
                if event:
                    events.add(event)
                break
        else:
            return None
    alu, lng = slots.get("alu", 0), slots.get("lng", 0)
    kind = link = source = 0
    if lng & 7 in (2, 4, 6):
        kind = 2 + (lng >> 16 & 1) if lng & 7 == 6 else 1
        link = int(lng & 7 == 4)
    elif alu == 0x30:
        kind, source = 1, 2
        events.add("ret")
    elif alu & 127 in (8, 0x28, 0x18):
        kind, source = (3 if alu & 127 == 0x18 else 1), 1
        link = int(alu & 127 == 0x28)
    if link:
        events.add("call")
    instr = 1 << (alu >> 18) if alu & 0x3ffff == 0x20 else 0
    return kind, link, source, lng >> 17 & MASK, int(alu == 0x10), instr, events


def controls_match(i):
    decoded = decode(i["d_pkt_i"]["bits"])
    sys, br = i["sys_i"], i["br_i"]
    if decoded is None:
        return sys["err"] == 1  # DEC_ERR_ALL: nothing else has meaning
    kind, link, source, target, done, instr, events = decoded
    return (not sys["err"] and sys["done"] == done and sys["evt"] == instr
            and {k for k, v in i["iev_i"].items() if v} == events
            and br["kind"] == kind and br["link"] == link
            and (not kind or br["tsel"] == source and (source or br["target"] == target)))


class FetchMonitor:
    """CTRL_ENV_FETCH. Count first appearances in D, including D on IF_JUMP."""

    def __init__(self):
        self.next_pc = None
        self.count = 1
        self.held = None
        self.invalidate = True
        self.remaining = 0
        self.link_age = self.link_value = self.end = None
        self.zol = None

    def observe(self, i, o):
        d, cmd = i["d_pkt_i"], o["fcmd_o"]
        valid = d["valid"]
        fresh = valid and self.held is None
        ok = self.held is None or self.held == d
        if valid:
            ok &= (not self.invalidate and not d["pc"] & 1
                   and d["len"] == packet_length(d["bits"]) and d["bits"] < 1 << (8 * d["len"]))
            if fresh:
                ok &= self.next_pc == d["pc"]
        self.invalidate = False
        if fresh and self.zol is not None:
            # IF_SEQ uses the loop bounds at the edge that delivered D.
            self.next_pc = (d["pc"] + d["len"]) & MASK
            if self.remaining:
                self.remaining -= 1
                if not self.remaining:
                    self.end = self.next_pc
                    self.next_pc = self.target
            elif d["pc"] == self.zol["le"] and self.count != 1:
                self.next_pc = self.zol["ls"] & ~1
                self.count = (self.count - 1) & 0xffffffff

        # IF_LINK. An early prediction must still fit the unseen packet lengths.
        if self.link_age is not None:
            self.link_age += 1
        if i["link_valid_i"]:
            value = i["link_pc_i"]
            ok &= self.link_age is not None and self.link_age >= 2
            ok &= self.link_value in (None, value) and not value & 1
            if self.remaining:
                delta = (value - self.next_pc) & MASK
                ok &= 2 * self.remaining <= delta <= 16 * self.remaining
            else:
                ok &= value == self.end
            self.link_value = value
        else:
            ok &= self.link_value is None
            if self.link_age is not None and self.link_age >= 2:
                ok &= self.end is None

        # IF_D_HOLD, IF_FLUSH, IF_JUMP. Commands take effect after checking old link.
        self.held = dict(d) if valid and not o["pipe_o"]["iss"] and not cmd["flush"] else None
        # IF_SET_LC, IF_ZOL_NEW. A count change alone preserves D and link state.
        if cmd["flush"] or cmd["jump"] or cmd["set_lc"]:
            self.count = cmd["lc"]
        if cmd["flush"] or cmd["jump"]:
            self.link_value = self.end = None
            self.link_age = 0 if cmd["jump"] else None
            self.remaining = cmd["slots"] if cmd["jump"] else 0
            self.target = cmd["target"] & ~1
            if cmd["flush"]:
                self.invalidate = True
                self.next_pc = cmd["pc"] & ~1
            elif valid:
                self.remaining -= 1
                self.next_pc = (d["pc"] + d["len"]) & MASK
                if not self.remaining:
                    self.end = self.next_pc
                    self.next_pc = self.target
        self.zol = o["zol_o"]
        return ok


def loop_write(w):
    return w["we"] and w["dst"]["cls"] == 7 and w["dst"]["idx"] in (0, 8, 10)


def config(i):
    return tuple(i["cfg_" + name + "_i"] for name in ("we", "addr", "wdata"))


class Environment:
    def __init__(self, ports):
        self.ports = ports
        self.pending = None
        self.reset_core()

    def reset_core(self):
        self.fetch = FetchMonitor()
        self.stages = [None, None]
        self.held = None
        self.idle = 0

    def operands(self, i, o, broken):
        # CTRL_ENV_OPND, PIPE_OPND_HOLD, PIPE_EMPTY. Ignore invalid payloads
        # and writes to unrelated registers, including delayed scalar moves.
        relevant = [w if loop_write(w) else None for w in i["wr_i"]]
        for port, write in enumerate(relevant):
            if not write:
                continue
            stage = write["stg"]
            if stage not in ((1, 2) if port == 2 else (1,)) or self.stages[stage - 1] is None:
                broken.add("CTRL_ENV_OPND")
            elif stage == 2:
                mv = split(self.stages[1]["bits"]).get("mv", 0)
                if mv & 63 != 0x35 or mv >> 15 != write["dst"]["idx"] * 8 + 7 or mv >> 13 & 3 == 3:
                    broken.add("CTRL_ENV_OPND")
        values = (i["a_i"], i["bp_i"], i["lr_i"], relevant)
        if self.held is not None and self.held != values:
            broken.update(("CTRL_ENV_OPND", "PIPE_OPND_HOLD"))
        self.held = None if o["pipe_o"]["step"] else values
        if o["pipe_o"]["step"]:
            self.stages = [i["d_pkt_i"] if o["pipe_o"]["iss"] else None, self.stages[0]]

    def check(self, inputs, outputs):
        i, o = inputs, outputs
        broken = set()
        if not i["rst_n"]:
            self.pending = None
            self.reset_core()
            return broken

        # CFG_ENV_HOLD includes the response cycle, even for a read.
        req = i["cfg_req_i"]
        if self.pending is not None and (not req or config(i) != self.pending):
            broken.add("CFG_ENV_HOLD")
        if o["cfg_ack_o"]:
            self.pending = None
        elif req and self.pending is None:
            self.pending = config(i)
        addr = i["cfg_addr_i"]
        if req and (addr & 3 or not 0x30000 <= addr < 0x33000 or 0x31500 <= addr < 0x31600):
            broken.add("CFG_ENV_ADDR")

        if not self.fetch.observe(i, o):
            broken.add("CTRL_ENV_FETCH")
        if i["d_pkt_i"]["valid"] and not controls_match(i):
            broken.add("CTRL_ENV_DEC")

        # CTRL_ENV_STALL. Check against the independent external wait decisions,
        # including releases. With just a raw pin trace there is no observation
        # of external completion, so no finite timeout can be imposed.
        waits = getattr(self.ports, "external_waits", None)
        if waits is not None and i["stall_i"] != self.ports.unpack(self.ports.inputs["stall_i"], waits):
            broken.add("CTRL_ENV_STALL")
        if not o["core_rst_n_o"]:
            self.reset_core()
            return broken
        self.operands(i, o, broken)
        # CTRL_ENV_IDLE: no new packet can start work during quiesce.
        if self.idle & ~i["idle_i"]:
            broken.update(("CTRL_ENV_IDLE", "PIPE_IDLE"))
            if o["quiesce_o"]:
                broken.add("PIPE_QUIESCE")
        self.idle = 0 if o["pipe_o"]["iss"] else i["idle_i"]
        return broken
