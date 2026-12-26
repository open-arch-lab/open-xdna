"""Functional coverage for directed oxd_evt records."""
import collections

from cover import Coverage
from evt_model import EvtModel

M32 = 0xFFFFFFFF
M64 = (1 << 64) - 1
USER = range(124, 128)
ORD = [e for e in range(128) if e not in (0, 1, 3, 4, *USER)]
OM = sum(1 << e for e in ORD)
STATUS = [e for e in range(2, 128) if e != 3]
SM = sum(1 << e for e in STATUS)
RW = (0x000, 0x0F0, 0x0F4)
GAPS = (0x004, 0x00C, 0x100, 0x210, 0x218)
GEN = (0, 1, 123, 124, 125, 126, 127, 255)


def required_names():
    names = ["EVT_OUT." + item for item in (
        "event_0", "event_1", "event_3", "timer_equal", "timer_zero",
        "timer_ignores_src", "user_ignores_src", "many", "reset")]
    names.extend(f"EVT_OUT.source_{event}" for event in ORD)
    names.extend(f"EVT_GEN.event_{event}" for event in GEN)
    names.append("EVT_GEN.read")
    for kind in ("set", "clear", "set_and_clear", "write_0", "clear_many", "reset"):
        names.extend(f"EVT_STATUS.{kind}_{word}" for word in range(4))
    names.append("EVT_STATUS.event_1")
    names.extend("EVT_TIMER." + item for item in (
        "reset", "soft_clear", "event_clear", "soft_and_event", "increment",
        "carry_32", "wrap", "out_of_range", "by_event_1", "by_timer_event",
        "by_user_event"))
    names.append("EVT_TIMER_OUT.beat")
    names.extend("EVT_TIMER_RD." + item for item in (
        "low_at_carry", "high_alone", "high_changed"))
    names.extend(f"EVT_REG.{kind}_read_{address:03x}"
                 for kind in ("ones", "zeros") for address in RW)
    names.extend(f"EVT_STATUS_RD.{kind}_{word}"
                 for kind in ("set_same_beat", "after_clear") for word in range(4))
    names.extend(("CFG_ENV_HOLD.ack_beat", "CFG_ENV_HOLD.withdrawn_in_reset",
                  "CFG_ENV_ADDR.first", "CFG_ENV_ADDR.last", "CFG_ACK.fixed",
                  "CFG_ACK.reset_on_ack"))
    names.extend("CFG_ONCE." + item for item in (
        "next_beat_new", "next_beat_same", "reset_after_ack", "after_idle"))
    names.extend(("CFG_RDATA.nonzero", "CFG_RDATA.write_ack", "CFG_RDATA.ack_in_reset"))
    names.extend(f"CFG_RAZ_WI.{kind}_{address:03x}"
                 for kind in ("write", "read") for address in GAPS)
    names.extend(("CFG_RAZ_WI.ones_read_000", "CFG_RAZ_WI.ones_read_008"))
    names.extend(("EVT_STATUS.event_1",))
    return names


def _count_records(records, cover):
    model = EvtModel()
    tags = {}
    low_value = None
    cleared_word = None
    event_one_pending = False
    last_access = None
    after_ack = False
    idle_beats = 0
    wrote = {}

    def hit(name, condition=True):
        if condition:
            cover.hit(name)

    for record in records:
        if str(record.get("label", "")).startswith("random"):
            continue
        values = record["inputs"]
        rst_n = int(values["rst_n"])
        src = int(values["src_i"])
        req = int(values["cfg_req_i"])
        we = int(values["cfg_we_i"])
        address = int(values["cfg_addr_i"])
        data = int(values["cfg_wdata_i"]) & M32
        ack = bool(model.pending)

        if not rst_n:
            if model.defined and not model.bad:
                hit("EVT_OUT.reset", src & OM)
                hit("EVT_TIMER.reset", model.timer != 0)
                if ack:
                    hit("CFG_ACK.reset_on_ack")
                    hit("CFG_ENV_HOLD.withdrawn_in_reset", not req)
                    hit("CFG_RDATA.ack_in_reset", model.pending_rdata != 0)
                hit("CFG_ONCE.reset_after_ack", after_ack and req)
                for event in STATUS:
                    if ((model.sticky | model.evt) >> event) & 1:
                        tags[event] = ("reset", record["index"])
                    elif tags.get(event, (None,))[0] == "reset":
                        tags[event] = ("reset", record["index"])
            model.step(values)
            tags = {event: tag for event, tag in tags.items()
                    if tag[0] == "reset"}
            low_value = None
            cleared_word = None
            event_one_pending = False
            last_access = None
            after_ack = False
            idle_beats = 0
            wrote = {}
            continue

        if not model.defined or model.bad:
            model.step(values)
            continue

        timer = model.timer
        trig = model.trig
        reset_event = model.rst_evt
        sticky = model.sticky
        evt = model.evt
        low_address = address & 0xFFF
        accepted = bool(req and not ack)
        write = accepted and bool(we)
        read = accepted and not we
        word = ((low_address - 0x200) >> 2
                if 0x200 <= low_address < 0x210 else None)
        clear = (data << (32 * word)) if write and word is not None else 0
        violation = bool(req and address & 3 or
                         ack and (req, we, address, data) != model.pending_fields)

        hit("EVT_OUT.event_0", src & 1)
        hit("EVT_OUT.event_1", not src & 2)
        hit("EVT_OUT.event_3", src & 8)
        timer_equal = timer == trig and trig != 0
        hit("EVT_OUT.timer_equal", timer_equal)
        hit("EVT_OUT.timer_zero", timer == trig == 0)
        hit("EVT_OUT.timer_ignores_src", src & 16 and not timer_equal)
        hit("EVT_OUT.user_ignores_src", src >> 124 and not (write and low_address == 8))
        ordinary = src & OM
        hit("EVT_OUT.many", ordinary.bit_count() > 1)
        if ordinary and not ordinary & (ordinary - 1):
            hit(f"EVT_OUT.source_{ordinary.bit_length() - 1}")

        generated = 0
        if write and low_address == 8:
            number = data & 0xFF
            if number in GEN:
                hit(f"EVT_GEN.event_{number}")
            if number in USER:
                generated = 1 << number
        hit("EVT_GEN.read", read and low_address == 8 and (data & 0xFF) in USER)

        value = 0
        if read and word is not None:
            value = (sticky >> (32 * word)) & M32
            hit(f"EVT_STATUS_RD.set_same_beat_{word}", evt & ~sticky & SM & (M32 << (32 * word)))
            hit(f"EVT_STATUS_RD.after_clear_{word}", cleared_word == word)
            found = [tags.pop(event, None)
                     for event in range(32 * word, 32 * word + 32)]
            for kind in ("set", "clear", "set_and_clear", "write_0", "reset"):
                hit(f"EVT_STATUS.{kind}_{word}",
                    any(item and item[0] == kind for item in found))
            clear_beats = collections.Counter(item[1] for item in found
                                              if item and item[0] == "clear")
            hit(f"EVT_STATUS.clear_many_{word}",
                clear_beats and max(clear_beats.values()) > 1)
            if word == 0:
                hit("EVT_STATUS.event_1", event_one_pending)
                event_one_pending = False

        for event in STATUS:
            set_now = (evt >> event) & 1
            clear_now = (clear >> event) & 1
            old = (sticky >> event) & 1
            if set_now and clear_now and old:
                tags[event] = ("set_and_clear", record["index"])
            elif set_now and not clear_now and not old:
                tags[event] = ("set", record["index"])
            elif clear_now and old and not set_now:
                tags[event] = ("clear", record["index"])
            elif old and not set_now and write and word == event >> 5 and data == 0:
                tags[event] = ("write_0", record["index"])
            elif set_now or clear_now:
                tags.pop(event, None)
        if write and word == 0 and data & 2 and sticky & 2:
            event_one_pending = True
        if accepted:
            cleared_word = word if word is not None and clear & sticky & ~evt & SM else None

        soft_clear = write and low_address == 0 and bool(data >> 31)
        event_clear = (0 < reset_event < 128 and bool((evt >> reset_event) & 1))
        if values.get("timer_set") is None:
            hit("EVT_TIMER.soft_clear", soft_clear and not event_clear and timer)
            hit("EVT_TIMER.event_clear", event_clear and not soft_clear and timer)
            hit("EVT_TIMER.soft_and_event", soft_clear and event_clear and timer)
            by_event_1 = event_clear and not soft_clear and timer and reset_event == 1
            by_timer_event = event_clear and not soft_clear and timer and reset_event == 4
            by_user_event = event_clear and not soft_clear and timer and reset_event in USER
            hit("EVT_TIMER.by_event_1", by_event_1)
            hit("EVT_TIMER.by_timer_event", by_timer_event)
            hit("EVT_TIMER.by_user_event", by_user_event)
            increment = not soft_clear and not event_clear
            hit("EVT_TIMER.increment", increment)
            hit("EVT_TIMER.carry_32", increment and timer & M32 == M32 and timer != M64)
            hit("EVT_TIMER.wrap", increment and timer == M64)
            hit("EVT_TIMER.out_of_range", increment and timer and reset_event >= 128
                and bool((evt >> (reset_event & 127)) & 1))
        hit("EVT_TIMER_OUT.beat")

        if read:
            if low_address == 0:
                value = reset_event << 8
            elif low_address == 0xF0:
                value = trig & M32
            elif low_address == 0xF4:
                value = trig >> 32
            elif low_address == 0xF8:
                value = timer & M32
            elif low_address == 0xFC:
                value = model.shadow
                hit("EVT_TIMER_RD.low_at_carry", low_value == M32)
                hit("EVT_TIMER_RD.high_alone", low_value is None and timer >> 32)
                hit("EVT_TIMER_RD.high_changed", low_value is not None
                    and timer >> 32 != model.shadow)
            for kind, pattern in (("ones", M32), ("zeros", 0)):
                if low_address in RW:
                    hit(f"EVT_REG.{kind}_read_{low_address:03x}",
                        wrote.get(low_address) == pattern)
            if low_address in (0, 8):
                hit(f"CFG_RAZ_WI.ones_read_{low_address:03x}",
                    wrote.get(low_address) == M32)
        if accepted and low_address in GAPS:
            hit(f"CFG_RAZ_WI.{'write' if write else 'read'}_{low_address:03x}")

        if ack:
            hit("CFG_ENV_HOLD.ack_beat")
            hit("CFG_ACK.fixed")
            hit("CFG_RDATA.write_ack", bool(model.pending_fields[1]))
            hit("CFG_RDATA.nonzero", model.pending_rdata != 0)
        if accepted:
            hit("CFG_ENV_ADDR.first", low_address == 0)
            hit("CFG_ENV_ADDR.last", low_address == 0xFFC)
            same = last_access == (we, address, data)
            hit("CFG_ONCE.next_beat_same", after_ack and same)
            hit("CFG_ONCE.next_beat_new", after_ack and not same)
            hit("CFG_ONCE.after_idle", idle_beats >= 3 and last_access is not None)
            last_access = (we, address, data)

        model.step(values)
        if write:
            wrote[low_address] = data
        if read and low_address == 0xF8:
            low_value = timer & M32
        idle_beats = 0 if req else idle_beats + 1
        after_ack = ack
        if violation:
            tags.clear()
            event_one_pending = False


def build(records):
    cover = Coverage(required_names())
    _count_records(records, cover)
    return cover
