"""Coverage derived from directed and invalid pin records."""
from cover import Coverage


def winner_request(ptr, winner, n):
    req = 1 << winner
    probe = (winner + 1) % n
    while probe != ptr:
        req |= 1 << probe
        probe = (probe + 1) % n
    return req


def build(records, n):
    required = ["RR_ENV_ADV.adopt", "RR_ENV_ADV.hold",
                "RR_ANY.none", "RR_ANY.one", "RR_ANY.all",
                "RR_PTR.winner_last", "RR_PTR.nonadopt_then_adopt",
                "RR_FAIR.all_requests", "RR_PICK.req_comb", "RR_PICK.adv_no_comb"]
    required += [f"RR_PICK.ptr{ptr}_winner{winner}"
                 for ptr in range(n) for winner in range(n)]
    cover = Coverage(required)
    ptr = 0
    poison = False
    ptr_before = []
    for record in records:
        ptr_before.append(ptr)
        inp = record["inputs"]
        expected = record["expected"]
        req = inp["req_i"]
        idx = expected.get("idx_o")
        if not inp["rst_n"]:
            ptr = 0
            poison = False
        if record["compared"]:
            any_o = expected.get("any_o")
            if any_o is not None:
                if not req:
                    cover.hit("RR_ANY.none")
                elif req == (1 << n) - 1:
                    cover.hit("RR_ANY.all")
                elif req & (req - 1) == 0:
                    cover.hit("RR_ANY.one")
                if inp["adv_i"] and any_o:
                    cover.hit("RR_ENV_ADV.adopt")
                elif not inp["adv_i"] and any_o:
                    cover.hit("RR_ENV_ADV.hold")
            if idx is not None and not poison and inp["rst_n"]:
                if req == winner_request(ptr, idx, n):
                    cover.hit(f"RR_PICK.ptr{ptr}_winner{idx}")
        if inp["rst_n"] and not poison and inp["adv_i"] and not req:
            poison = True
        if inp["rst_n"] and not poison and inp["adv_i"] and idx is not None:
            ptr = (idx + 1) % n

    for first, second in zip(records, records[1:]):
        if not first["compared"] or not second["compared"]:
            continue
        if first["inputs"]["rst_n"] and second["inputs"]["rst_n"]:
            if first["inputs"]["req_i"] != second["inputs"]["req_i"] and \
                    first["inputs"]["adv_i"] == second["inputs"]["adv_i"] and \
                    first["actual"]["any_o"] != second["actual"]["any_o"]:
                cover.hit("RR_PICK.req_comb")
            if first["inputs"]["req_i"] == second["inputs"]["req_i"] and \
                    first["inputs"]["adv_i"] != second["inputs"]["adv_i"] and \
                    first["actual"]["gnt_o"] == second["actual"]["gnt_o"]:
                cover.hit("RR_PICK.adv_no_comb")

    def pick(ptr_value, req):
        for off in range(n):
            candidate = (ptr_value + off) % n
            if req >> candidate & 1:
                return candidate
        return None

    for i in range(len(records) - n + 1):
        window = records[i:i + n]
        idxs = [r["expected"].get("idx_o") for r in window]
        if (all(r["compared"] and r["inputs"]["rst_n"] and
                r["inputs"]["req_i"] == (1 << n) - 1 and r["inputs"]["adv_i"]
                for r in window) and len(set(idxs)) == n):
            cover.hit("RR_FAIR.all_requests")
            break

    for i in range(len(records) - 3):
        window = records[i:i + 4]
        req = window[0]["inputs"]["req_i"]
        if (req.bit_count() > 1 and all(r["compared"] and r["inputs"]["rst_n"]
                                        and r["inputs"]["req_i"] == req
                                        for r in window) and
                not window[0]["inputs"]["adv_i"] and
                not window[1]["inputs"]["adv_i"] and
                window[2]["inputs"]["adv_i"] and
                window[3]["inputs"]["req_i"].bit_count() > 1):
            cover.hit("RR_PTR.nonadopt_then_adopt")
            break

    for i in range(len(records) - 1):
        first, second = records[i], records[i + 1]
        if not (first["compared"] and second["compared"] and
                first["expected"].get("idx_o") == n - 1 and
                first["inputs"]["adv_i"] and second["inputs"]["req_i"].bit_count() > 1):
            continue
        old_winner = pick(ptr_before[i], second["inputs"]["req_i"])
        if old_winner != second["expected"].get("idx_o"):
            cover.hit("RR_PTR.winner_last")
            break
    return cover


def random_events(records, n):
    others_seen = [0] * n
    longest = 0
    for record in records:
        inp = record["inputs"]
        req = inp["req_i"]
        adopted = record["actual"]["gnt_o"] if inp["adv_i"] else 0
        if not inp["rst_n"]:
            others_seen = [0] * n
            continue
        for lane in range(n):
            bit = 1 << lane
            if not (req & bit) or adopted & bit:
                others_seen[lane] = 0
            elif adopted & ~bit:
                others_seen[lane] += 1
                longest = max(longest, others_seen[lane])
    return {"long_wait": int(longest >= n - 1),
            "reset": int(any(not r["inputs"]["rst_n"] for r in records)),
            "request": int(any(r["inputs"]["req_i"] for r in records))}
