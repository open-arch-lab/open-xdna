"""Functional coverage extracted from directed pin records."""
from cover import Coverage


def required(depth, lat):
    names = [
        "FIFO_UPDATE.reset", "FIFO_UPDATE.normal", "FIFO_UPDATE.clear",
        "FIFO_UPDATE.clear_with_push_pop", "FIFO_UPDATE.full_changed",
        "FIFO_UPDATE.withdraw_full", "FIFO_READY.full_then_pop",
        "FIFO_READY.after_reset", "FIFO_VALID.empty_to_nonempty",
        "FIFO_VALID.nonempty_to_empty", "FIFO_DATA.head_hold",
        "FIFO_HOLD.head_hold", "FIFO_HOLD.clear_head",
        "FIFO_FULL.continuous", "FIFO_FULL.interrupted",
        "FIFO_RATE.continuous_32",
    ]
    for count in (0, 1, depth - 1, depth):
        if 0 <= count <= depth:
            for valid in (0, 1):
                for ready in (0, 1):
                    names.append(f"FIFO_UPDATE.count{count}_valid{valid}_ready{ready}")
    names.extend(f"FIFO_COUNT.count_{value}" for value in range(depth + 1))
    names.extend(f"FIFO_DATA.ptr{value}_{kind}" for value in range(depth)
                 for kind in ("full", "empty"))
    if lat == 2:
        names.extend(("FIFO_VALID.new_head_after_pop_1",
                      "FIFO_VALID.new_head_after_pop_2"))
    return names


def _accepted(record):
    inp, exp = record["inputs"], record["expected"]
    return int(inp["in_valid_i"] and exp.get("in_ready_o") == 1)


def _popped(record):
    inp, exp = record["inputs"], record["expected"]
    return int(inp["out_ready_i"] and exp.get("out_valid_o") == 1)


def build(records, depth, lat):
    cover = Coverage(required(depth, lat))
    queue = []
    accepted_total = 0
    previous_rst = 0
    hold_run = 0
    rate_run = 0
    fill_active = False
    fill_gap = False
    fill_count = 0
    full_request_data = None
    full_changed_pending = None
    full_changed_written = False
    withdraw_pending = None
    next_head_age = None

    for index, record in enumerate(records):
        inp, exp = record["inputs"], record["expected"]
        if not inp["rst_n"]:
            if exp.get("count_o") is not None and exp["count_o"] > 0:
                cover.hit("FIFO_UPDATE.reset")
            queue = []
            accepted_total = 0
            previous_rst = 0
            fill_active = False
            fill_count = 0
            fill_gap = False
            full_request_data = None
            full_changed_pending = None
            full_changed_written = False
            withdraw_pending = None
            next_head_age = None
            continue
        if not record.get("compared"):
            continue
        count = exp.get("count_o")
        if count is None:
            continue
        push = _accepted(record)
        pop = _popped(record)
        if not previous_rst:
            cover.hit("FIFO_READY.after_reset")
        cover.hit(f"FIFO_COUNT.count_{count}")
        combo = f"FIFO_UPDATE.count{count}_valid{inp['in_valid_i']}_ready{inp['out_ready_i']}"
        if combo in cover.counts:
            cover.hit(combo)

        if inp["clr_i"]:
            cover.hit("FIFO_UPDATE.clear")
            if push and pop:
                cover.hit("FIFO_UPDATE.clear_with_push_pop")
            if exp.get("out_valid_o") and not pop:
                cover.hit("FIFO_HOLD.clear_head")
            queue = []
            accepted_total = 0
            fill_active = False
            fill_count = 0
            fill_gap = False
            full_request_data = None
            full_changed_pending = None
            full_changed_written = False
            withdraw_pending = None
            next_head_age = None
        else:
            if push or pop:
                cover.hit("FIFO_UPDATE.normal")
            if count == depth and exp.get("out_valid_o") and inp["out_ready_i"]:
                if index + 1 < len(records):
                    following = records[index + 1]
                    if (following.get("compared") and
                            following["expected"].get("in_ready_o") == 1):
                        cover.hit("FIFO_READY.full_then_pop")

            if count == depth and inp["in_valid_i"] and not inp["out_ready_i"]:
                if full_request_data is not None and full_request_data != inp["in_data_i"]:
                    full_changed_pending = inp["in_data_i"]
                full_request_data = inp["in_data_i"]
            elif count != depth:
                full_request_data = None

            if count == depth and inp["in_valid_i"]:
                withdraw_pending = "held"
            elif withdraw_pending == "held":
                if push:
                    withdraw_pending = None
                elif not inp["in_valid_i"]:
                    withdraw_pending = "draining"
            elif withdraw_pending == "draining":
                if push:
                    withdraw_pending = None
                elif count == 0:
                    cover.hit("FIFO_UPDATE.withdraw_full")
                    withdraw_pending = None

            if pop and count == 1 and not push:
                if index + 1 < len(records) and records[index + 1]["expected"].get("count_o") == 0:
                    cover.hit("FIFO_VALID.nonempty_to_empty")

            if count == 0 and push:
                cover.hit("FIFO_VALID.empty_to_nonempty")
            if push:
                accepted_total += 1
                if full_changed_pending == inp["in_data_i"]:
                    full_changed_written = True
            if (full_changed_written and pop and
                    record["actual"].get("out_data_o") == full_changed_pending):
                cover.hit("FIFO_UPDATE.full_changed")
                full_changed_pending = None
                full_changed_written = False

            if count == depth:
                cover.hit(f"FIFO_DATA.ptr{accepted_total % depth}_full")
            if count == 0 and accepted_total:
                cover.hit(f"FIFO_DATA.ptr{accepted_total % depth}_empty")

            if count == 0 and not pop:
                fill_active = True
                fill_count = 0
                fill_gap = False
            if fill_active:
                if count == depth:
                    cover.hit("FIFO_FULL.interrupted" if fill_gap else "FIFO_FULL.continuous")
                    fill_active = False
                else:
                    if push:
                        fill_count += 1
                    else:
                        fill_gap = True
            if pop:
                fill_active = False

            if exp.get("out_valid_o") and not inp["out_ready_i"]:
                hold_run += 1
                if hold_run >= 2:
                    cover.hit("FIFO_DATA.head_hold")
                    cover.hit("FIFO_HOLD.head_hold")
            else:
                hold_run = 0

            if inp["rst_n"] and not inp["clr_i"] and inp["in_valid_i"] and inp["out_ready_i"]:
                if rate_run >= 31 and push and pop:
                    cover.hit("FIFO_RATE.continuous_32")
                rate_run += 1
            else:
                rate_run = 0

            if pop and queue:
                if len(queue) > 1:
                    next_head_age = index + 1 - queue[1][1]
                elif push:
                    next_head_age = 1
                else:
                    next_head_age = None
                queue.pop(0)
            if push:
                queue.append((inp["in_data_i"], index))
            if lat == 2 and next_head_age in (1, 2):
                cover.hit(f"FIFO_VALID.new_head_after_pop_{next_head_age}")
                next_head_age = None

        previous_rst = 1
    return cover


def random_events(records, depth):
    max_count = 0
    pushes = pops = full = full_request = empty = 0
    for record in records:
        expected = record["expected"]
        inputs = record["inputs"]
        count = expected.get("count_o")
        if count is not None:
            max_count = max(max_count, count)
            pushes += int(inputs["in_valid_i"] and expected.get("in_ready_o") == 1)
            pops += int(inputs["out_ready_i"] and expected.get("out_valid_o") == 1)
            full += int(count == depth)
            full_request += int(count == depth and inputs["in_valid_i"])
            empty += int(count == 0)
    return {"max_count": int(max_count), "pushes": pushes, "pops": pops,
            "full": full, "full_request": full_request, "empty": empty}
