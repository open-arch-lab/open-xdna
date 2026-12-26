"""Functional coverage for oxd_perf directed traces."""
from cover import Coverage
from perf_model import PerfModel


def required(num_cnt):
    names = [
        "PERF_ENV_EVT0.start_0", "PERF_ENV_EVT0.stop_0", "PERF_ENV_EVT0.clear_0",
        "PERF_RUN.reset", "PERF_RUN.select_write", "PERF_RUN.select_write_with_start",
        "PERF_RUN.same_event", "PERF_RUN.stop", "PERF_RUN.start",
        "PERF_RUN.start_and_stop", "PERF_RUN.hold_1", "PERF_RUN.hold_0",
        "PERF_INC.same_one_beat", "PERF_INC.same_many_beats", "PERF_INC.different",
        "PERF_COUNT.reset", "PERF_COUNT.write", "PERF_COUNT.clear",
        "PERF_COUNT.increment", "PERF_COUNT.hold", "PERF_COUNT.write_clear_increment",
        "PERF_COUNT.wrap", "PERF_MATCH.increment", "PERF_MATCH.wrap",
        "PERF_MATCH.write_equal", "PERF_MATCH.clear_equal",
        "PERF_SPAN.1", "PERF_SPAN.2", "PERF_SPAN.100",
    ]
    implemented = [0, 8]
    if num_cnt > 2:
        implemented.append(4)
    implemented.extend(0x20 + 4 * n for n in range(num_cnt))
    implemented.extend(0x80 + 4 * n for n in range(num_cnt))
    for offset in implemented:
        names.append(f"PERF_REG.ones_read_{offset:02x}")
    if num_cnt == 2:
        for offset in (4, 0x28, 0x2C, 0x88, 0x8C):
            names.append(f"PERF_REG.absent_write_{offset:02x}")
            names.append(f"PERF_REG.absent_read_{offset:02x}")
    names.extend((
        "CFG_ENV_HOLD.ack_beat", "CFG_ENV_HOLD.withdrawn_in_reset",
        "CFG_ENV_ADDR.first", "CFG_ENV_ADDR.last", "CFG_ACK.fixed",
        "CFG_ACK.reset_on_ack", "CFG_ONCE.next_beat_new", "CFG_ONCE.next_beat_same",
        "CFG_ONCE.reset_after_ack", "CFG_ONCE.after_idle", "CFG_RDATA.nonzero",
        "CFG_RDATA.write_ack", "CFG_RDATA.ack_in_reset",
    ))
    raz = (0x0C, 0x30, 0x90) if num_cnt == 4 else (4, 0x0C, 0x28, 0x88)
    for offset in raz:
        names.append(f"CFG_RAZ_WI.write_{offset:02x}")
        names.append(f"CFG_RAZ_WI.read_{offset:02x}")
    return names


def _hit(cover, name, condition):
    if condition:
        cover.hit(name)


def build(records, num_cnt):
    """Replay directed records and count each table condition before ``step``."""
    cover = Coverage(required(num_cnt))
    selected = [rec for rec in records
                if not rec.get("label", "").startswith("random")]
    implemented = {0, 8}
    if num_cnt > 2:
        implemented.add(4)
    implemented.update(0x20 + 4 * n for n in range(num_cnt))
    implemented.update(0x80 + 4 * n for n in range(num_cnt))
    model = PerfModel(num_cnt, 128)
    state_seen = False
    bad = False
    previous_fields = None
    last_access = None
    after_ack = False
    idle_count = 0
    last_read = 0
    ones = set()
    streak = [0] * num_cnt
    spans = [None] * num_cnt
    for index, record in enumerate(selected):
        inp = record["inputs"]
        rst = int(inp["rst_n"])
        req = int(inp["cfg_req_i"])
        we = int(inp["cfg_we_i"])
        full_addr = int(inp["cfg_addr_i"])
        data = int(inp["cfg_wdata_i"]) & 0xFFFFFFFF
        events = int(inp["evt_i"])
        addr = full_addr & 0xFF
        ack = bool(model.ack)
        fields = (req, we, full_addr, data)
        if not rst:
            if state_seen and not bad:
                for n in range(num_cnt):
                    _hit(cover, "PERF_RUN.reset", model.run[n])
                    _hit(cover, "PERF_COUNT.reset", model.count[n] != 0)
                if ack:
                    cover.hit("CFG_ACK.reset_on_ack")
                    _hit(cover, "CFG_ENV_HOLD.withdrawn_in_reset", not req)
                    _hit(cover, "CFG_RDATA.ack_in_reset", last_read != 0)
                _hit(cover, "CFG_ONCE.reset_after_ack", after_ack and req)
            model.step(inp)
            state_seen = True
            bad = False
            previous_fields = None
            last_access = None
            after_ack = False
            idle_count = 0
            last_read = 0
            ones.clear()
            streak = [0] * num_cnt
            spans = [None] * num_cnt
            continue
        if not state_seen or bad:
            model.step(inp)
            continue
        violation = bool(events & 1)
        violation |= bool(req and (full_addr & 3))
        if ack and previous_fields is not None and fields != previous_fields:
            violation = True
        accepted = bool(req and not ack)
        write = bool(accepted and we)
        read = bool(accepted and not we)
        read_value = model._read(addr) if read else 0
        if ack:
            cover.hit("CFG_ENV_HOLD.ack_beat")
            cover.hit("CFG_ACK.fixed")
            if previous_fields is not None and previous_fields[1]:
                cover.hit("CFG_RDATA.write_ack")
            else:
                _hit(cover, "CFG_RDATA.nonzero", last_read != 0)
        if accepted:
            _hit(cover, "CFG_ENV_ADDR.first", addr == 0)
            _hit(cover, "CFG_ENV_ADDR.last", addr == 0xFC)
            if after_ack and last_access is not None:
                name = ("CFG_ONCE.next_beat_same" if last_access == (we, full_addr, data)
                        else "CFG_ONCE.next_beat_new")
                cover.hit(name)
            _hit(cover, "CFG_ONCE.after_idle", idle_count >= 3 and last_access is not None)
            if addr in ((0x0C, 0x30, 0x90) if num_cnt == 4 else (4, 0x0C, 0x28, 0x88)):
                suffix = "write" if we else "read"
                cover.hit(f"CFG_RAZ_WI.{suffix}_{addr:02x}")
            absent = (4, 0x28, 0x2C, 0x88, 0x8C) if num_cnt == 2 else ()
            if addr in absent:
                suffix = "write" if we else "read"
                cover.hit(f"PERF_REG.absent_{suffix}_{addr:02x}")
            if we:
                if data == 0xFFFFFFFF:
                    ones.add(addr)
                else:
                    ones.discard(addr)
            elif addr in ones and addr in implemented:
                cover.hit(f"PERF_REG.ones_read_{addr:02x}")
            last_access = (we, full_addr, data)
        word_write = write and addr in (0, 4)
        control2_write = write and addr == 8
        for n in range(num_cnt):
            start = model.start[n]
            stop = model.stop[n]
            clear = model.clear[n]
            run = bool(model.run[n])
            count = model.count[n]
            compare = model.compare[n]
            same = start == stop
            start_event = bool((events >> start) & 1)
            stop_event = bool((events >> stop) & 1)
            clear_event = bool((events >> clear) & 1)
            inc = start_event if same else run
            select_write = bool(word_write and ((addr == 0 and n < 2)
                                                or (addr == 4 and n >= 2)))
            count_write = bool(write and addr == 0x20 + 4 * n)
            _hit(cover, "PERF_ENV_EVT0.start_0", not run and start == 0 and stop != 0)
            _hit(cover, "PERF_ENV_EVT0.stop_0", run and stop == 0)
            _hit(cover, "PERF_ENV_EVT0.clear_0", clear == 0 and inc and not count_write)
            _hit(cover, "PERF_RUN.select_write", select_write and run)
            _hit(cover, "PERF_RUN.select_write_with_start",
                 select_write and start != stop and start_event and not stop_event)
            _hit(cover, "PERF_RUN.same_event", not select_write and same and start_event)
            _hit(cover, "PERF_RUN.stop",
                 not select_write and not same and stop_event and not start_event and run)
            _hit(cover, "PERF_RUN.start",
                 not select_write and not same and start_event and not stop_event and not run)
            _hit(cover, "PERF_RUN.start_and_stop",
                 not select_write and not same and start_event and stop_event)
            _hit(cover, "PERF_RUN.hold_1",
                 not select_write and not same and not start_event and not stop_event and run)
            _hit(cover, "PERF_RUN.hold_0",
                 not select_write and not same and not start_event and not stop_event
                 and not run and start != 0 and stop != 0)
            if same and start != 0 and start_event:
                streak[n] += 1
            else:
                _hit(cover, "PERF_INC.same_one_beat",
                     same and start != 0 and not select_write and streak[n] == 1)
                _hit(cover, "PERF_INC.same_many_beats",
                     same and start != 0 and not select_write and streak[n] > 1)
                streak[n] = 0
            if select_write:
                streak[n] = 0
            _hit(cover, "PERF_INC.different", not same and run and not count_write
                 and not clear_event)
            if count_write:
                new_count = data
            elif clear_event:
                new_count = 0
            else:
                new_count = (count + int(inc)) & 0xFFFFFFFF
            up = bool(inc and not count_write and not clear_event)
            _hit(cover, "PERF_COUNT.write", count_write)
            _hit(cover, "PERF_COUNT.clear", clear_event and not count_write and count != 0)
            _hit(cover, "PERF_COUNT.increment", up)
            _hit(cover, "PERF_COUNT.hold",
                 not count_write and not clear_event and not inc and count != 0)
            _hit(cover, "PERF_COUNT.write_clear_increment", count_write and clear_event and inc)
            _hit(cover, "PERF_COUNT.wrap", up and count == 0xFFFFFFFF)
            _hit(cover, "PERF_MATCH.increment", up and new_count == compare and new_count != 0)
            _hit(cover, "PERF_MATCH.wrap", up and new_count == compare == 0)
            _hit(cover, "PERF_MATCH.write_equal", count_write and data == compare)
            _hit(cover, "PERF_MATCH.clear_equal",
                 clear_event and not count_write and compare == 0 and count != 0)
            quiet = not (select_write or count_write or clear_event or control2_write)
            if spans[n] is not None and (not quiet or (start_event and not stop_event)):
                spans[n] = None
            elif spans[n] is not None and stop_event:
                span = index - spans[n]
                if span in (1, 2, 100):
                    cover.hit(f"PERF_SPAN.{span}")
                spans[n] = None
            elif (spans[n] is None and quiet and start_event and not stop_event
                  and not same and not run):
                spans[n] = index
        if accepted and read:
            last_read = read_value
        elif accepted:
            last_read = 0
        previous_fields = fields
        idle_count = 0 if req else idle_count + 1
        after_ack = ack
        bad = violation
        model.step(inp)
    return cover
