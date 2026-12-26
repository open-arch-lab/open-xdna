"""Directed, constrained-random, and intentionally invalid oxd_evt traffic."""
import random

from cfg_port import access, idle, reset

NUM_EVT = 128
USER_BASE = 124
M32 = 0xFFFFFFFF
M64 = (1 << 64) - 1
FIXED = (0, 1, 3, 4, 124, 125, 126, 127)
ORDINARY = [e for e in range(NUM_EVT) if e not in FIXED]
EVENTS = [e for e in range(2, NUM_EVT) if e != 3]
OM = sum(1 << e for e in ORDINARY)
GAPS = (0x004, 0x00C, 0x0EC, 0x100, 0x1FC, 0x210, 0x214, 0x218,
        0x2F8, 0x400, 0x408, 0x4F0, 0x4F4, 0x600, 0x800, 0xAF8, 0xFFC)


def _beat(rng, src=0, rst_n=1, timer_set=None):
    value = idle(rng, rst_n=rst_n)
    value["src_i"] = int(src)
    if timer_set is not None:
        value["timer_set"] = int(timer_set) & M64
    return value


def _reset(seq, rng, count=1):
    for item in reset(count, rng):
        item["src_i"] = rng.getrandbits(NUM_EVT)
        seq.append(item)


def _plain(seq, rng, src=0, timer_set=None):
    seq.append(_beat(rng, src, timer_set=timer_set))


def _cfg(seq, rng, address, data=0, write=True, src=0, base=0, timer_set=None):
    if not write and data == 0:
        data = rng.getrandbits(32)
    beats = access(base + address, data=data, write=write, rng=rng)
    for index, item in enumerate(beats):
        item["src_i"] = int(src)
        if timer_set is not None and index == 0:
            item["timer_set"] = int(timer_set) & M64
        seq.append(item)


def _cfg_reset_ack(seq, rng, address, data=0, kept=True):
    """Read or write whose response beat is the first reset beat."""
    if data == 0:
        data = rng.getrandbits(32)
    first = access(address, data=data, write=False, rng=rng)[0]
    first["src_i"] = 0
    seq.append(first)
    second = dict(first)
    second["rst_n"] = 0
    if not kept:
        second["cfg_req_i"] = 0
    second["src_i"] = 0
    seq.append(second)


def _emit(seq, rng, event):
    if event == 4:
        _cfg(seq, rng, 0xF0, 1, write=True)
        _plain(seq, rng, timer_set=1)
        _plain(seq, rng)
        _plain(seq, rng)
    elif USER_BASE <= event < USER_BASE + 4:
        _cfg(seq, rng, 8, event, write=True)
    else:
        _plain(seq, rng, 1 << event)


def _prepare_sticky(seq, rng, event):
    _emit(seq, rng, event)
    _plain(seq, rng)


def _status_read(seq, rng, event):
    _cfg(seq, rng, 0x200 + 4 * (event // 32), write=False)


def _status_write(seq, rng, word, data):
    _cfg(seq, rng, 0x200 + 4 * word, data, write=True)


def _set_compare(seq, rng, value):
    _cfg(seq, rng, 0xF0, value & M32)
    _cfg(seq, rng, 0xF4, value >> 32)


def _event_status_directed(seq, rng):
    for event in EVENTS:
        word = event // 32
        bit = event % 32
        _reset(seq, rng)
        _emit(seq, rng, event)
        _plain(seq, rng)
        _status_read(seq, rng, event)

        _status_write(seq, rng, word, 1 << bit)
        _status_read(seq, rng, event)

        if event not in range(USER_BASE, USER_BASE + 4):
            _prepare_sticky(seq, rng, event)
            _plain(seq, rng, 1 << event)
            _cfg(seq, rng, 0x200 + 4 * word, 1 << bit, write=True)
            _status_read(seq, rng, event)

        _reset(seq, rng)
        _prepare_sticky(seq, rng, event)
        other = bit + 1 if bit != 31 else bit - 1
        _status_write(seq, rng, word, 1 << other)
        _status_read(seq, rng, event)

        _reset(seq, rng)
        _prepare_sticky(seq, rng, event)
        _status_write(seq, rng, word, 0)
        _status_read(seq, rng, event)

        _reset(seq, rng)
        _prepare_sticky(seq, rng, event)
        _status_write(seq, rng, (word + 1) % 4, M32)
        _status_read(seq, rng, event)

        _reset(seq, rng)
        _prepare_sticky(seq, rng, event)
        _reset(seq, rng)
        _status_read(seq, rng, event)


def _directed_events(seq, rng):
    """Exercise source, timer, and software-event output cases."""
    ordinary_mask = OM
    for event in ORDINARY:
        _plain(seq, rng, 1 << event)
    for event in ORDINARY:
        _plain(seq, rng, ordinary_mask & ~(1 << event))
    for event in FIXED:
        _plain(seq, rng, 1 << event)
    _plain(seq, rng, 0)

    compare = 0x8000000000000000
    _set_compare(seq, rng, compare)
    for bit in range(64):
        _plain(seq, rng, timer_set=compare ^ (1 << bit))
        _plain(seq, rng)
    for value in (0x00000000_00000001, 0x00000001_00000000,
                  0x00000001_00000001):
        _set_compare(seq, rng, value)
        _plain(seq, rng, timer_set=value)
        _plain(seq, rng)

    for event in (0, 1, 3, 4, 60, 123, 124, 125, 126, 127,
                  252, 253, 254, 255):
        _cfg(seq, rng, 8, event, write=True,
             timer_set=(0x100 + event if event & 1 else None))
    _cfg(seq, rng, 8, USER_BASE, write=False)
    _cfg(seq, rng, 8, USER_BASE, write=False)
    _cfg(seq, rng, 8, USER_BASE + 0x100, write=True)


def _directed_status(seq, rng):
    """Exercise sticky updates, clearing, and state-register readback cases."""
    _event_status_directed(seq, rng)
    for event in (2, 32, 64, 96):
        _reset(seq, rng)
        _plain(seq, rng, 1 << event)
        _cfg(seq, rng, 0x200 + 4 * (event // 32), write=False)


def _directed_timer(seq, rng):
    """Exercise timer reset-event, compare-write, carry, and overlap cases."""
    for event in range(1, NUM_EVT):
        if event == 3:
            continue
        _reset(seq, rng)
        control = event << 8
        if event == 1:
            _cfg(seq, rng, 0, control, write=True, src=0,
                 timer_set=0x100 + event)
        elif event == 4:
            _cfg(seq, rng, 0xF0, 1, write=True)
            _plain(seq, rng, timer_set=1)
            _plain(seq, rng)
            _cfg(seq, rng, 0, control, write=True, timer_set=1)
        elif event >= USER_BASE:
            _cfg(seq, rng, 0, control, write=True, timer_set=0x100 + event)
            _cfg(seq, rng, 8, event, write=True)
        else:
            _cfg(seq, rng, 0, control, write=True, src=1 << event,
                 timer_set=0x100 + event)
    for number in (130, 134, 135, 136, 137, 138, 139, 140):
        _reset(seq, rng)
        _cfg(seq, rng, 0, number << 8, write=True,
             src=1 << (number & 0x7F), timer_set=0x200 + number)

    for event in ORDINARY:
        _reset(seq, rng)
        _cfg(seq, rng, 0, event << 8, write=True,
             src=OM & ~(1 << event), timer_set=0x400 + event)

    _reset(seq, rng)
    _cfg(seq, rng, 0xF0, 1, write=True)
    _plain(seq, rng, timer_set=1)
    _plain(seq, rng)
    _cfg(seq, rng, 0, 4 << 8, write=True, timer_set=1)
    _plain(seq, rng)
    _plain(seq, rng)

    _reset(seq, rng)
    _set_compare(seq, rng, 0x00000001_00000001)
    _plain(seq, rng, timer_set=0x00000001_00000001)
    _cfg(seq, rng, 0xF0, 2, write=True)
    _plain(seq, rng, timer_set=0x00000001_00000002)
    _cfg(seq, rng, 0xF4, 2, write=True)
    _plain(seq, rng, timer_set=0x00000002_00000002)
    _cfg(seq, rng, 0xF0, 3, write=True)
    _plain(seq, rng, timer_set=0x00000002_00000003)
    _cfg(seq, rng, 0xF4, 3, write=True)
    _plain(seq, rng, timer_set=0x00000001_00000001)
    _cfg(seq, rng, 0, 0x80000000, write=True)

    _reset(seq, rng)
    _cfg(seq, rng, 0xF0, 1, write=True)
    _cfg(seq, rng, 0xF4, 1, write=True)
    _plain(seq, rng, timer_set=0x00000002_00000001)
    _cfg(seq, rng, 0xF4, 2, write=True)

    _reset(seq, rng)
    _cfg(seq, rng, 0xF0, 1, write=True)
    _cfg(seq, rng, 0xF4, 1, write=True)
    _plain(seq, rng, timer_set=0x00000002_00000000)
    _cfg(seq, rng, 0xF4, 2, write=True)

    _reset(seq, rng)
    _plain(seq, rng, timer_set=0x00000001_00000000)
    _cfg(seq, rng, 0xFC, write=False)

    _reset(seq, rng)
    _cfg(seq, rng, 0, 2 << 8, write=True, timer_set=0x00000001_00000001)
    _plain(seq, rng, src=1 << 2)
    _cfg(seq, rng, 0xF8, write=False)
    _cfg(seq, rng, 0xFC, write=False)

    _reset(seq, rng)
    _plain(seq, rng, timer_set=0x100000001)
    _cfg(seq, rng, 0xF8, write=False)
    _plain(seq, rng, timer_set=0x200000002)
    _cfg(seq, rng, 0xF8, write=True)
    _cfg(seq, rng, 0xFC, 9, write=True)
    _cfg(seq, rng, 0xFC, write=False)

    _reset(seq, rng)
    _cfg(seq, rng, 0xF0, 1, write=True)
    _plain(seq, rng, timer_set=1)
    _plain(seq, rng, timer_set=1)
    _cfg(seq, rng, 0x200, 1 << 4, write=True)
    _cfg(seq, rng, 0x200, write=False)

    _reset(seq, rng)
    _cfg(seq, rng, 0, 2 << 8, write=True, timer_set=0x00000001_00000001)
    _plain(seq, rng, src=1 << 2)
    _cfg(seq, rng, 0, 5 << 8, write=True)

    _reset(seq, rng)
    _cfg(seq, rng, 0xF0, 1, write=True)
    _cfg(seq, rng, 0xF4, 1, write=True)
    _plain(seq, rng, timer_set=0x00000001_00000001)
    _cfg(seq, rng, 0, 0x80000000, write=True)

    _reset(seq, rng)
    _plain(seq, rng, timer_set=0x00000000FFFFFFFF)
    _cfg(seq, rng, 0xF8, write=False)
    _cfg(seq, rng, 0xFC, write=False)

    _reset(seq, rng)
    _cfg(seq, rng, 0xF0, 0xABCDEF01, write=True)
    _cfg(seq, rng, 0xF0, write=False)
    _cfg_reset_ack(seq, rng, 0xF0, 0, kept=True)

    _reset(seq, rng)
    _cfg(seq, rng, 0xF0, 2, write=True)
    _cfg(seq, rng, 0, 2 << 8, write=True)
    _plain(seq, rng, src=1 << 2, timer_set=2)
    _plain(seq, rng, src=1 << 2)


def _directed_registers(seq, rng):
    """Exercise register readback, gaps, reset, and base-address cases."""
    for address in (0, 0xF0, 0xF4):
        _reset(seq, rng)
        reset_write = _beat(rng, rst_n=0)
        reset_write.update({"cfg_req_i": 1, "cfg_we_i": 1,
                            "cfg_addr_i": address, "cfg_wdata_i": 0x100})
        seq.append(reset_write)
        _plain(seq, rng)
        _cfg(seq, rng, address, write=False)

    for event in (2, 32, 64, 96):
        _reset(seq, rng)
        _plain(seq, rng, 1 << event)
        _reset(seq, rng)
        _cfg(seq, rng, 0x200 + 4 * (event // 32), write=False)

    for event in (2, 32, 64, 96):
        _reset(seq, rng)
        _prepare_sticky(seq, rng, event)
        data = 1 << (event % 32)
        _cfg(seq, rng, 0x200 + 4 * (event // 32), data, write=False)
        _cfg(seq, rng, 0x200 + 4 * (event // 32), data, write=False)

    for word in (1, 2, 3):
        _reset(seq, rng)
        _prepare_sticky(seq, rng, 32 * word)
        _prepare_sticky(seq, rng, 32 * word + 1)
        _status_write(seq, rng, word, (1 << 0) | (1 << 1))
        _status_read(seq, rng, 32 * word)

    _reset(seq, rng)
    _plain(seq, rng)
    _cfg(seq, rng, 0x200, write=False)
    _status_write(seq, rng, 0, 2)
    _status_read(seq, rng, 1)

    _cfg(seq, rng, 8, M32, write=True)
    _cfg(seq, rng, 8, USER_BASE, write=False)

    for bit in range(1, 65):
        _plain(seq, rng, timer_set=(1 << bit) - 1)
        _plain(seq, rng)

    for address in (0, 0xF0, 0xF4):
        _cfg(seq, rng, address, M32, write=True)
        _cfg(seq, rng, address, write=False)
        _cfg(seq, rng, address, 0, write=True)
        _cfg(seq, rng, address, write=False)

    _cfg(seq, rng, 0xF4, 1, write=True)
    _cfg(seq, rng, 0xF0, 2, write=True)
    _cfg(seq, rng, 0xF0, write=False)
    _cfg(seq, rng, 0xF4, write=False)
    _cfg(seq, rng, 0xF4, 3, write=True)
    _cfg(seq, rng, 0xF4, write=False)
    _cfg(seq, rng, 0xF0, write=False)

    _cfg(seq, rng, 0, 2 << 8, write=True, timer_set=0x55)
    _reset(seq, rng)
    _prepare_sticky(seq, rng, 2)
    _prepare_sticky(seq, rng, 5)
    _status_write(seq, rng, 0, (1 << 2) | (1 << 5))
    _status_read(seq, rng, 2)
    _cfg(seq, rng, 0, 2 << 8, write=True, timer_set=0x55)
    for event in (2, 32, 64, 96):
        _prepare_sticky(seq, rng, event)
    _set_compare(seq, rng, 0x00000001_12345678)
    _plain(seq, rng, timer_set=0x12345678)
    for address in GAPS:
        _cfg(seq, rng, address, write=False)
    for address in GAPS:
        _cfg(seq, rng, address, M32, write=True)
    for address in (0, 8, 0xF0, 0xF4, 0x200, 0x204, 0x208, 0x20C):
        _cfg(seq, rng, address, write=False)

    _cfg(seq, rng, 0, 0x12 << 8, write=True)
    _cfg(seq, rng, 0xF0, 0x34567890, write=True)
    _cfg(seq, rng, 0xF4, 0x12345678, write=True)
    _reset(seq, rng)
    for address in (0, 0xF0, 0xF4):
        _cfg(seq, rng, address, write=False)

    for base in (0x34000, 0x14000, 0x00000, 0xFF000):
        _reset(seq, rng)
        _cfg(seq, rng, 0, 0x100, write=True, base=base)
        _cfg(seq, rng, 0xF0, 1, write=True, base=base)
        _cfg(seq, rng, 0xF4, 1, write=True, base=base)


def _directed_shadow(seq, rng):
    """Exercise timer shadow-register ordering and reset cases."""
    _cfg(seq, rng, 0xF0, 0xABCDEF01, write=True)
    _cfg(seq, rng, 0xF0, write=False)
    _cfg_reset_ack(seq, rng, 0xF0, 0, kept=True)

    _reset(seq, rng)
    _cfg(seq, rng, 0xF0, 2, write=True)
    _cfg(seq, rng, 0, 2 << 8, write=True)
    _plain(seq, rng, src=1 << 2, timer_set=2)
    _plain(seq, rng, src=1 << 2)

    for address in (0, 0xF0, 0xF4):
        _reset(seq, rng)
        reset_write = _beat(rng, rst_n=0)
        reset_write.update({"cfg_req_i": 1, "cfg_we_i": 1,
                            "cfg_addr_i": address, "cfg_wdata_i": 0x100})
        seq.append(reset_write)
        _plain(seq, rng)
        _cfg(seq, rng, address, write=False)

    for event in (2, 32, 64, 96):
        _reset(seq, rng)
        _plain(seq, rng, 1 << event)
        _reset(seq, rng)
        _cfg(seq, rng, 0x200 + 4 * (event // 32), write=False)

    for event in (2, 32, 64, 96):
        _reset(seq, rng)
        _prepare_sticky(seq, rng, event)
        data = 1 << (event % 32)
        _cfg(seq, rng, 0x200 + 4 * (event // 32), data, write=False)
        _cfg(seq, rng, 0x200 + 4 * (event // 32), data, write=False)

    for bit in range(1, 65):
        _plain(seq, rng, timer_set=(1 << bit) - 1)
        _plain(seq, rng)

    for address in (0, 0xF0, 0xF4):
        _cfg(seq, rng, address, M32, write=True)
        _cfg(seq, rng, address, write=False)
        _cfg(seq, rng, address, 0, write=True)
        _cfg(seq, rng, address, write=False)

    _cfg(seq, rng, 0xF4, 1, write=True)
    _cfg(seq, rng, 0xF0, 2, write=True)
    _cfg(seq, rng, 0xF0, write=False)
    _cfg(seq, rng, 0xF4, write=False)
    _cfg(seq, rng, 0xF4, 3, write=True)
    _cfg(seq, rng, 0xF4, write=False)
    _cfg(seq, rng, 0xF0, write=False)

    _cfg(seq, rng, 0, 2 << 8, write=True, timer_set=0x55)
    _reset(seq, rng)
    _prepare_sticky(seq, rng, 2)
    _prepare_sticky(seq, rng, 5)
    _status_write(seq, rng, 0, (1 << 2) | (1 << 5))
    _status_read(seq, rng, 2)
    _cfg(seq, rng, 0, 2 << 8, write=True, timer_set=0x55)
    for event in (2, 32, 64, 96):
        _prepare_sticky(seq, rng, event)
    _set_compare(seq, rng, 0x00000001_12345678)
    _plain(seq, rng, timer_set=0x12345678)
    for address in GAPS:
        _cfg(seq, rng, address, write=False)
    for address in GAPS:
        _cfg(seq, rng, address, M32, write=True)
    for address in (0, 8, 0xF0, 0xF4, 0x200, 0x204, 0x208, 0x20C):
        _cfg(seq, rng, address, write=False)

    _cfg(seq, rng, 0, 0x12 << 8, write=True)
    _cfg(seq, rng, 0xF0, 0x34567890, write=True)
    _cfg(seq, rng, 0xF4, 0x12345678, write=True)
    _reset(seq, rng)
    for address in (0, 0xF0, 0xF4):
        _cfg(seq, rng, address, write=False)

    for base in (0x34000, 0x14000, 0x00000, 0xFF000):
        _reset(seq, rng)
        _cfg(seq, rng, 0, 0x100, write=True, base=base)
        _cfg(seq, rng, 0xF0, 1, write=True, base=base)
        _cfg(seq, rng, 0xF4, 1, write=True, base=base)

    _cfg(seq, rng, 0xF0, 0xABCDEF01, write=True)
    _cfg(seq, rng, 0xF0, write=False)
    _plain(seq, rng, timer_set=0x00000000FFFFFFFF)
    _cfg(seq, rng, 0xF8, write=False)
    _cfg(seq, rng, 0xFC, write=False)
    _plain(seq, rng, timer_set=0x00000001_00000001)
    _cfg(seq, rng, 0xF8, write=False)
    _plain(seq, rng, timer_set=0x00000002_00000002)
    _cfg(seq, rng, 0, write=False)
    _cfg(seq, rng, 0xFC, write=False)
    _cfg(seq, rng, 0xF8, write=False)
    _plain(seq, rng, timer_set=0x00000003_00000003)
    _cfg(seq, rng, 0xF8, write=True)
    _cfg(seq, rng, 0xF8, write=False)
    _cfg(seq, rng, 0xFC, write=False)
    _cfg(seq, rng, 0xF8, write=False)
    _plain(seq, rng, timer_set=0x00000004_00000004)
    _cfg(seq, rng, 0xFC, 9, write=True)
    _cfg(seq, rng, 0xF8, write=False)
    _cfg(seq, rng, 0xFC, write=False)
    _cfg(seq, rng, 0xF8, write=False)
    _plain(seq, rng, timer_set=0x00000005_00000005)
    _cfg(seq, rng, 0xF8, write=False)
    _reset(seq, rng)
    _cfg(seq, rng, 0xFC, write=False)


def _directed_config(seq, rng):
    """Exercise configuration handshake and reset-interruption cases."""
    _plain(seq, rng, timer_set=0x100)
    _cfg(seq, rng, 0, 0x80000000, write=True)
    _cfg(seq, rng, 0, 1 << 8, write=True)
    _plain(seq, rng, timer_set=0x200)
    _cfg(seq, rng, 0, 0x80000000, write=True, src=2)
    _cfg_reset_ack(seq, rng, 0xF0, 0, kept=True)
    _cfg_reset_ack(seq, rng, 0xF0, 0, kept=False)
    first = access(0xF0, data=0, write=False, rng=rng)[0]
    first["src_i"] = 0
    seq.append(first)
    second = dict(first)
    second["src_i"] = 0
    seq.append(second)
    reset_beat = dict(second)
    reset_beat["rst_n"] = 0
    seq.append(reset_beat)
    _cfg(seq, rng, 0xF0, 1, write=True)
    _reset(seq, rng)
    _cfg(seq, rng, 0xF0, 2, write=True)
    _cfg(seq, rng, 0xF4, 3, write=True)
    _cfg(seq, rng, 0xF0, 2, write=True)
    _cfg(seq, rng, 0xF4, 3, write=True)
    _plain(seq, rng)
    _plain(seq, rng)
    _plain(seq, rng)
    _cfg(seq, rng, 0xF0, 4, write=True)


def directed():
    """Return deterministic traffic covering every required directed situation."""
    rng = random.Random(0xE771)
    seq = []
    _reset(seq, rng, 2)
    _directed_events(seq, rng)
    _directed_status(seq, rng)
    _directed_timer(seq, rng)
    _directed_registers(seq, rng)
    _directed_shadow(seq, rng)
    _directed_config(seq, rng)
    return seq

def random_trace(seed, cycles=5000):
    from evt_model import EvtModel

    rng = random.Random(seed)
    model = EvtModel()
    trace = []
    held = None
    remaining = 0
    idle_run = 0
    group = [2, 6, 7, 8, 9, 10]
    base_prefix = rng.choice((0x34000, 0x14000, 0x00000, 0xFF000))

    def add(item):
        trace.append(item)
        model.step(item)

    for t in range(cycles):
        block = t // 500
        if t == 2 or t % 400 == 0:
            group = rng.sample(range(2, 124), rng.randrange(5, 9))
        source_probability = 0.52 if block % 3 else 0.64
        src = 0
        for event in group:
            if rng.random() < source_probability:
                src |= 1 << event
        if rng.random() < 0.06:
            src |= rng.getrandbits(NUM_EVT)

        frequent_reset = block in (2, 7)
        reset_probability = 0.035 if frequent_reset else 0.0015
        reset_now = t < 2 or rng.random() < reset_probability
        timer_set = None
        if not reset_now and rng.random() < 0.30:
            if model.trig and rng.random() < 0.72:
                timer_set = (model.trig + rng.choice((-1, 0, 0, 0, 1))) & M64
            elif rng.random() < 0.5:
                timer_set = rng.choice((0xFFFFFFFF, 0x100000000,
                                        0x00000001FFFFFFFF, M64))
            else:
                timer_set = (model.timer + rng.randrange(0, 4)) & M64

        if reset_now:
            if held is not None and rng.random() < 0.5:
                item = dict(held)
            else:
                item = idle(rng, rst_n=0)
            item["rst_n"] = 0
            item["src_i"] = src
            item.pop("timer_set", None)
            add(item)
            held = None
            remaining = 0
            idle_run = 0
            base_prefix = rng.choice((0x34000, 0x14000, 0x00000, 0xFF000))
            continue

        if remaining:
            item = dict(held)
            remaining -= 1
            if remaining == 0:
                held = None
        else:
            density = (0.62, 0.48, 0.70, 0.38, 0.67)[(t // 400) % 5]
            if idle_run >= 3 or rng.random() < density:
                address = 0
                data = 0
                write = True
                choice = rng.random()
                if choice < 0.24:
                    event = rng.choice(group)
                    data = event << 8
                    if rng.random() < 0.12:
                        data |= 1 << 31
                elif choice < 0.46:
                    word = rng.randrange(4)
                    address = 0x200 + 4 * word
                    bits = 0
                    for event in group:
                        if event // 32 == word and rng.random() < 0.8:
                            bits |= 1 << (event % 32)
                    data = bits or rng.getrandbits(32)
                    if rng.random() < 0.35:
                        data = M32
                elif choice < 0.58:
                    word = rng.randrange(4)
                    address = 0x200 + 4 * word
                    write = False
                elif choice < 0.76:
                    address = 0xF0 if rng.random() < 0.5 else 0xF4
                    write = True
                    nearby = (model.timer + rng.choice((-2, -1, 0, 0, 1, 2))) & M64
                    data = nearby & M32 if address == 0xF0 else nearby >> 32
                elif choice < 0.98:
                    address = 0xF8 if rng.random() < 0.5 else 0xFC
                    write = False
                elif choice < 0.995:
                    address = 8
                    data = USER_BASE + rng.randrange(4)
                else:
                    address = rng.choice(GAPS)
                    data = rng.getrandbits(32)
                held = {
                    "rst_n": 1,
                    "cfg_req_i": 1,
                    "cfg_we_i": int(write),
                    "cfg_addr_i": base_prefix + address,
                    "cfg_wdata_i": data & M32,
                    "src_i": src,
                }
                item = dict(held)
                remaining = 1
                idle_run = 0
            else:
                item = idle(rng)
                item["src_i"] = src
                idle_run += 1
        item["rst_n"] = 1
        item["src_i"] = src
        if timer_set is not None:
            item["timer_set"] = timer_set
        add(item)
    return trace


def illegal():
    rng = random.Random(0xBAD5EED)
    groups = []
    for kind in ("address", "drop", "change"):
        seq = []
        _reset(seq, rng, 2)
        if kind == "address":
            first = access(0x001, data=rng.getrandbits(32), write=False, rng=rng)[0]
            first["src_i"] = 0
            seq.append(first)
            for _ in range(6):
                seq.append(_beat(rng))
        elif kind == "drop":
            first = access(0xF0, data=1, write=True, rng=rng)[0]
            first["src_i"] = 0
            seq.append(first)
            second = dict(first)
            second["cfg_req_i"] = 0
            second["src_i"] = 0
            seq.append(second)
            for _ in range(5):
                seq.append(_beat(rng))
        else:
            first = access(0xF0, data=1, write=True, rng=rng)[0]
            first["src_i"] = 0
            seq.append(first)
            second = dict(first)
            second["cfg_addr_i"] = 0xF4
            second["src_i"] = 0
            seq.append(second)
            for _ in range(5):
                seq.append(_beat(rng))
        _reset(seq, rng, 1)
        _cfg(seq, rng, 0xF0, write=False)
        groups.append(seq)
    return groups
