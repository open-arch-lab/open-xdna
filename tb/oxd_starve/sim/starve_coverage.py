"""Named coverage points derived from pin records and the reference model."""
from cover import Coverage


def build(records, limit):
    required = (
        "STARVE_ENV_SERVED.wait_first",
        "STARVE_ENV_SERVED.wait_limit_minus_one",
        "STARVE_ENV_SERVED.force_high",
        "STARVE_COUNT.reset",
        "STARVE_COUNT.wait_zero",
        "STARVE_COUNT.served",
        "STARVE_COUNT.at_limit",
        "STARVE_COUNT.service_then_wait",
        "STARVE_COUNT.withdraw_rewait",
        "STARVE_COUNT.violation_rewait",
        "STARVE_FORCE.exact_limit",
        "STARVE_FORCE.withdraw_limit_minus_one",
    )
    cover = Coverage(required)
    run = 0
    previous_force = False
    for record in records:
        inp = record["inputs"]
        force = record["expected"].get("force_o")
        if not inp["rst_n"]:
            cover.hit("STARVE_COUNT.reset")
            run = 0
        if not record["compared"]:
            run = 0
            previous_force = False
            continue
        if inp["rst_n"]:
            if not inp["wait_i"]:
                cover.hit("STARVE_COUNT.wait_zero")
                run = 0
            elif inp["served_i"]:
                cover.hit("STARVE_COUNT.served")
                if run == 0:
                    cover.hit("STARVE_ENV_SERVED.wait_first")
                if run == limit - 2:
                    cover.hit("STARVE_ENV_SERVED.wait_limit_minus_one")
                if force:
                    cover.hit("STARVE_ENV_SERVED.force_high")
                run = 0
            else:
                run += 1
            if force and not previous_force:
                cover.hit("STARVE_FORCE.exact_limit")
        previous_force = bool(force)

    for i, record in enumerate(records):
        if not record["compared"] or record["expected"].get("force_o") != 1:
            continue
        segment = records[i + 1:i + 4]
        if len(segment) == 3 and all(r["compared"] and
                r["inputs"]["rst_n"] and r["inputs"]["wait_i"] and
                not r["inputs"]["served_i"] and
                r["actual"]["force_o"] == 1 for r in segment):
            cover.hit("STARVE_COUNT.at_limit")
            break

    def rewait_after(predicate):
        for i, record in enumerate(records):
            if predicate(i, record["inputs"]):
                segment = records[i + 1:i + 1 + limit + 1]
                if len(segment) == limit + 1 and all(r["compared"] for r in segment):
                    values = [r["actual"]["force_o"] for r in segment]
                    if values[limit] == 1 and not any(values[:limit]):
                        return 1
        return 0

    def limit_minus_one_withdrawal(i, x):
        if not i or x["wait_i"]:
            return False
        count = 0
        j = i - 1
        while j >= 0 and records[j]["inputs"]["rst_n"] and records[j]["inputs"]["wait_i"] and not records[j]["inputs"]["served_i"]:
            count += 1
            j -= 1
        return count == limit - 1

    if rewait_after(limit_minus_one_withdrawal):
        cover.hit("STARVE_COUNT.withdraw_rewait")
        cover.hit("STARVE_FORCE.withdraw_limit_minus_one")
    if rewait_after(lambda i, x: i and x["served_i"] and x["wait_i"]):
        cover.hit("STARVE_COUNT.service_then_wait")
    if rewait_after(lambda i, x: i and x["served_i"] and not x["wait_i"]):
        cover.hit("STARVE_COUNT.violation_rewait")
    return cover


def random_events(records, limit):
    run = longest = 0
    for record in records:
        inp = record["inputs"]
        if inp["rst_n"] and inp["wait_i"] and not inp["served_i"]:
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    return {
        "long_wait": int(longest >= limit + 1),
        "reset": int(any(not r["inputs"]["rst_n"] for r in records)),
        "service": int(any(r["inputs"]["served_i"] for r in records)),
        "force_service": int(any(r["inputs"]["served_i"] and r["expected"].get("force_o")
                                  for r in records)),
        "withdrawal": int(any(not r["inputs"]["wait_i"] and i and
                              records[i - 1]["inputs"]["wait_i"] for i, r in enumerate(records))),
    }
