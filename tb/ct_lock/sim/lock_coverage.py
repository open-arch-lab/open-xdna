"""Functional bins reconstructed from the checked trace, independent of test names."""

from lock_model import ACQ, REL, HOLES, OVF, UNF, VALUES, Cfg, value

BINS = {
    "LOCK_ENV_HOLD": "one many gap_one_change change_during_reset",
    "LOCK_ENV_OP": "rel acq idle_2 idle_3 reset_invalid",
    "LOCK_OP_RESULT": "lock0 lock15",
    "LOCK_UPDATE": "reset write candidate idle idle_window_readback consecutive zero_rel eq_acq win_ok win_fail win_wr direct",
    "LOCK_ONE_OP": "two three nine",
    "LOCK_RR": "wrap seven_then_nine",
    "LOCK_PARALLEL": "all_eight write_and_other",
    "LOCK_WR_PRIO": "single multiple enables disables cancel_release",
    "LOCK_GNT": "",
    "LOCK_ONCE": "hold1_read hold2_read hold8plus_read gap_one_repeat_read",
    "LOCK_CANCEL": "waiting after_execution multiple idle_release_readback",
    "LOCK_PEND": "wait_grant_hold_drop drop_without_grant",
    "LOCK_TAG": "varied same_next",
    "LOCK_REG_RD": "value overflow underflow update_value update_overflow update_underflow",
    "LOCK_REG_WR": "high_bits overflow_set underflow_set",
    "LOCK_W1C": "",
    "LOCK_WIN_RD": "fail win defer defer_win defer_change_fail immediate_retry_ok",
    "LOCK_WIN_WR": "alone_read concurrent",
    "LOCK_RAZ_WI": "",
    "LOCK_ERR": "overflow_only underflow_only clear_one_still_high clear_all_low",
    "LOCK_ACQ_NO_BLOCK": "seven_wait newly_ready_wins failed_window_ready_on_ack held_ready_again",
    "LOCK_ACQ_NEG64": "port0_16 port63_16 window0 window63",
    "LOCK_GNT_EXCL": "multiple withdrawn_same_id",
    "LOCK_REL_BOUND": "delay8 delay9 write_at_deadline delay15 delay15_with_window drop_on_grant reset_on_grant",
    "LOCK_WIN_BOUND": "nine",
    "LOCK_RST": "both_inputs",
    "LOCK_RST_MID": "drop_all reg_nonzero win_success win_fail grant_win_new_err abort_restart",
    "LOCK_RST_FIRST": "held_across cfg",
    "CFG_ENV_HOLD": "waiting response reset_drop",
    "CFG_ENV_ADDR": "1f000 1f12c 40000 43ffc idle_outside reset_outside",
    "CFG_ACK": "fixed delayed abort",
    "CFG_ONCE": "next same_next reset_held idle",
    "CFG_RDATA": "nonzero write_ack reset_ack",
    "CFG_RAZ_WI": "",
}


def bins():
    result = {f"{rule}.{case}": 0 for rule, cases in BINS.items() for case in cases.split()}
    for source in ("port", "window"):
        for case in ("rel", "equal", "subtract", "readback"):
            result[f"LOCK_OP_RESULT.{source}.{case}"] = 0
        for field, values in [("start", (0, 1, 62, 63)), ("val", (-64, -63, -1, 0, 1, 63)),
                              ("sum", (-64, -1, 0, 63, 64, 126))]:
            for v in values:
                result[f"LOCK_OP_RESULT.{source}.{field}_{v}"] = 0
    for i in range(9):
        result[f"LOCK_RR.first{i}"] = result[f"LOCK_RR.winner{i}"] = 0
        if i < 8:
            result[f"LOCK_GNT.solo_rel{i}"] = result[f"LOCK_GNT.solo_acq{i}"] = 0
    for n in range(16):
        result[f"LOCK_REG_WR.lock{n}"] = 0
    for reg in ("overflow", "underflow"):
        for case in ("one", "many", "write_zero", "set_masked", "new_unmasked",
                     "other_quiet", "other_event"):
            result[f"LOCK_W1C.{reg}.{case}_readback"] = 0
    for addr in HOLES:
        for op in ("read", "write"):
            result[f"LOCK_RAZ_WI.{op}_{addr:x}"] = 0
            if addr - 4 not in HOLES:
                result[f"CFG_RAZ_WI.{op}_{addr:x}"] = 0
    return result


def outside(addr):
    return not (0x1F000 <= addr <= 0x1F12F or 0x40000 <= addr <= 0x43FFF)


def random_events(beats):
    events = dict.fromkeys(("same_lock", "boundary", "withdraw", "post_ack_hold", "reset",
                            "direct_with_request", "deferred_window", "idle_op2", "idle_op3",
                            "idle_outside", "idle_read", "idle_write"), 0)
    for prev, b in zip(beats, beats[1:]):
        if b.rst:
            events["reset"] += 1
            continue
        if prev.y is None:
            continue
        for op in (2, 3):
            events[f"idle_op{op}"] += any(p.op == op for p in b.idle_ports.values())
        if b.cfg is None:
            events["idle_outside"] += outside(b.idle_cfg.addr)
            events["idle_write" if b.idle_cfg.we else "idle_read"] += 1
        events["same_lock"] += any(len(group) > 1 for group in b.candidates.values())
        events["boundary"] += any(b.locks[n] in (0, 1, 62, 63) for n in b.winners)
        events["withdraw"] += any(i not in b.ports and not (b.done >> i & 1)
                                  for i in prev.ports)
        events["post_ack_hold"] += any((prev.y.gnt >> i & 1) and i in prev.ports
                                       for i in b.ports)
        events["direct_with_request"] += any(p.n == b.direct for p in b.ports.values())
        events["deferred_window"] += b.window is not None and not b.result.ack
    return events


class Collector:
    def __init__(self, beats):
        self.t = beats
        self.hits = bins()
        self.tags = set()
        self.last_tag = {}

    def hit(self, name, condition=True):
        if condition:
            self.hits[name] += 1

    def readback(self, k, *addresses):
        # Search only the first following transactions. No intervening state
        # changes may mask the operation being checked.
        remaining = list(addresses)
        for b in self.t[k + 1:k + 10]:
            if b.rst or b.winners:
                return False
            if b.accept:
                if b.cfg.we or b.cfg.addr != remaining.pop(0):
                    return False
                if not remaining:
                    return b.result.ack == 1
        return False

    def probe(self, k, n, kind):
        # Require a discriminating contest. Its result must distinguish
        # movement from a frozen pointer, or hold from reset/advance.
        b = self.t[k]
        if not b.first[n]:
            return
        for p in self.t[k + 1:k + 5]:
            if p.rst or p.direct == n:
                return
            if n not in p.winners:
                continue
            group = p.candidates[n]
            if len(group) < 2:
                return
            actual = p.winners[n]
            old = b.first[n]
            alternative = old if p.first[n] != old else 0
            hypothetical = min(group, key=lambda i: (i - alternative) % 9)
            self.hit("LOCK_UPDATE." + kind, actual != hypothetical and p.result.gnt >> actual & 1)
            return

    def arbitration(self, k, b, a, z):
        hit = self.hit
        hit("LOCK_UPDATE.write", b.direct is not None)
        hit("LOCK_UPDATE.candidate", b.winners)
        hit("LOCK_UPDATE.idle", not b.winners and b.direct is None)
        hit("LOCK_UPDATE.consecutive", any(n in a.winners and n in z.winners for n in b.winners))
        hit("LOCK_PARALLEL.all_eight", b.result.gnt == 255 and len(b.winners) >= 8)
        hit("LOCK_PARALLEL.write_and_other", b.direct is not None and b.winners)
        for n, group in b.candidates.items():
            for size, name in ((2, "two"), (3, "three"), (9, "nine")):
                hit("LOCK_ONE_OP." + name, len(group) == size and n in b.winners)
        for n, i in b.winners.items():
            p = b.operation(i)
            group = b.candidates[n]
            hit(f"LOCK_RR.first{b.first[n]}")
            hit(f"LOCK_RR.winner{i}")
            hit("LOCK_RR.wrap", i < b.first[n] and len(group) > 1)
            if len(group) == 9 and i == 8:
                last = next((old for old in reversed(self.t[:k])
                             if old.rst or n in old.winners), None)
                hit("LOCK_RR.seven_then_nine", last and last.candidates.get(n) == [7]
                    and last.winners[n] == 7)
            if (i < 8 and len(b.ports) == 1 and not b.cfg and not b.done
                    and (a.rst or i not in a.ports)):
                hit(f"LOCK_GNT.solo_{'acq' if p.op else 'rel'}{i}")
            if n in (0, 15):
                hit(f"LOCK_OP_RESULT.lock{n}")
            prefix = "LOCK_OP_RESULT." + ("window." if i == 8 else "port.")
            kind = "rel" if p.op == REL else ("equal" if p.v >= 0 else "subtract")
            hit(prefix + kind)
            snapshot = self.readback(k, value(n), OVF, UNF)
            hit(prefix + "readback", snapshot)
            # Each boundary bin requires a complete post-operation snapshot.
            if snapshot:
                for field, v in (("start", b.locks[n]), ("val", p.v),
                                 ("sum", b.locks[n] + p.v if p.op == REL else None)):
                    name = f"{prefix}{field}_{v}"
                    if name in self.hits:
                        hit(name)
            if p.op == REL and p.v == 0 and i != 8:
                self.probe(k, n, "zero_rel")
            if p.op == ACQ and p.v == b.locks[n] and i != 8:
                self.probe(k, n, "eq_acq")
            if i == 8 and z.locks[n] == b.locks[n] and not z.rst:
                self.probe(k, n, "win_ok")
            if i < 8 and p.op == REL:
                waiting = [j for j, q in b.ports.items()
                           if q.n == n and q.op == ACQ and not (b.done >> j & 1)
                           and not q.eligible(b.locks[n])]
                hit("LOCK_ACQ_NO_BLOCK.seven_wait", len(waiting) == 7)
            if i < 8 and p.op == ACQ and a.ports.get(i) == p and not a.rst:
                hit("LOCK_ACQ_NO_BLOCK.newly_ready_wins",
                    not p.eligible(a.locks[n]) and len(group) > 1)

        if b.direct is None:
            return
        n = b.direct
        self.probe(k, n, "direct")
        hit(f"LOCK_REG_WR.lock{n}")
        hit("LOCK_REG_WR.high_bits", b.cfg.data >> 6)
        hit("LOCK_REG_WR.overflow_set", b.ovf >> n & 1)
        hit("LOCK_REG_WR.underflow_set", b.unf >> n & 1)
        count = len(b.candidates.get(n, ()))
        hit("LOCK_WR_PRIO.single", count == 1)
        hit("LOCK_WR_PRIO.multiple", count > 1)
        for i, p in b.ports.items():
            if p.n != n or b.done >> i & 1 or z.rst:
                continue
            if p.op == REL:
                hit("LOCK_WR_PRIO.cancel_release", i not in z.ports and not (z.result.gnt >> i & 1))
            elif a.ports.get(i) == z.ports.get(i) == p and not a.rst:
                was = p.eligible(b.locks[n])
                now = p.eligible(z.locks[n])
                hit("LOCK_WR_PRIO.enables", not was and now and z.winners.get(n) == i)
                hit("LOCK_WR_PRIO.disables", was and not now and i not in z.candidates.get(n, []))

    def episode(self, k, i, p):
        # Inspect a complete contiguous request, including the response
        # which may coincide with withdrawal or reset.
        hit = self.hit
        end = k + 1
        while end < len(self.t) and not self.t[end].rst and i in self.t[end].ports:
            end += 1
        if end == len(self.t):
            return
        seq = self.t[k:end]
        stop = self.t[end]
        n = p.n
        hit("LOCK_ENV_HOLD.one", len(seq) == 1)
        hit("LOCK_ENV_HOLD.many", len(seq) > 1)
        hit("LOCK_ENV_OP.acq" if p.op else "LOCK_ENV_OP.rel")
        self.tags.add(p.tag)
        hit("LOCK_TAG.same_next", self.last_tag.get(i) == p.tag)
        self.last_tag[i] = p.tag
        if end + 1 < len(self.t) and not stop.rst and not self.t[end + 1].rst:
            nxt = self.t[end + 1].ports.get(i)
            hit("LOCK_ENV_HOLD.gap_one_change", nxt and p != nxt)
            hit("LOCK_ONCE.gap_one_repeat_read", p == nxt and p.op == REL and p.v > 0
                and seq[-1].winners.get(n) == self.t[end + 1].winners.get(n) == i
                and self.readback(end + 1, value(n)))
        won = next((j for j, b in enumerate(seq) if b.winners.get(n) == i), None)
        if won is None:
            hit("LOCK_CANCEL.waiting", not stop.rst and p.op == ACQ)
            hit("LOCK_PEND.drop_without_grant", not stop.rst and stop.y.pend >> i & 1
                and not (stop.result.pend >> i & 1))
            if p.op == ACQ and p.v == -64 and len(seq) >= 16:
                for initial in (0, 63):
                    hit(f"LOCK_ACQ_NEG64.port{initial}_16", all(b.locks[n] == initial for b in seq))
            return
        ack = self.t[k + won + 1]
        assert ack.y.gnt >> i & 1
        held = len(seq) - won - 2
        hit("LOCK_CANCEL.after_execution", ack is stop and not stop.rst)
        hit("LOCK_PEND.wait_grant_hold_drop", won > 0 and held >= 1 and not stop.rst
            and all(b.y.pend >> i & 1 for b in self.t[k + 1:end + 1])
            and not (stop.result.pend >> i & 1))
        if p.op == ACQ and p.v < 0:
            again = any(not a.rst and not p.eligible(a.locks[n]) and p.eligible(b.locks[n])
                        for a, b in zip(seq[won + 1:], seq[won + 2:]))
            hit("LOCK_ACQ_NO_BLOCK.held_ready_again", again and self.readback(end - 1, value(n)))
        if p.op != REL:
            return
        if held >= 1 and p.v > 0 and self.readback(end - 1, value(n)):
            if held in (1, 2) or held >= 8:
                hit(f"LOCK_ONCE.hold{'8plus' if held >= 8 else held}_read",
                    sum(b.winners.get(n) == i for b in seq) == 1)
        if won < 8:
            return
        winners = [b.winners.get(n) for b in seq[:won]]
        writes = sum(b.direct == n for b in seq[:won])
        regular = set(range(8)) - {i}
        all_ports = set(seq[0].candidates[n]) >= set(range(8))
        with_window = set(winners) - {None} == regular | {8}
        hit("LOCK_REL_BOUND.delay8", all_ports and won == 8 and with_window and not writes)
        hit("LOCK_REL_BOUND.delay9", all_ports and won == 9 and with_window and writes == 1)
        hit("LOCK_REL_BOUND.write_at_deadline", won == 9 and writes == 1 and seq[8].direct == n)
        hit("LOCK_REL_BOUND.delay15", all_ports and won == 15 and writes == 8
            and all(b.direct == n for b in seq[:won:2]))
        hit("LOCK_REL_BOUND.delay15_with_window", all_ports and won == 15 and writes == 7 and with_window)
        hit("LOCK_REL_BOUND.drop_on_grant", not ack.rst and i not in ack.ports)
        hit("LOCK_REL_BOUND.reset_on_grant", ack.rst)

    def access(self, k, b):
        hit = self.hit
        c = b.cfg
        addr = c.addr
        if addr in (0x1F000, 0x1F12C, 0x40000, 0x43FFC):
            hit(f"CFG_ENV_ADDR.{addr:x}")
        if addr in HOLES:
            suffix = f".{'write' if c.we else 'read'}_{addr:x}"
            hit("LOCK_RAZ_WI" + suffix)
            if addr - 4 not in HOLES:
                hit("CFG_RAZ_WI" + suffix)
        if addr in VALUES or addr in (OVF, UNF):
            if not c.we:
                after = self.t[k + 1]
                if addr == OVF:
                    name, updated = "overflow", b.ovf != after.ovf
                elif addr == UNF:
                    name, updated = "underflow", b.unf != after.unf
                else:
                    n = VALUES[addr]
                    name, updated = "value", b.locks[n] != after.locks[n]
                hit("LOCK_REG_RD." + name)
                hit("LOCK_REG_RD.update_" + name, updated)
            elif addr in (OVF, UNF):
                # Both registers have to be read back after each clear.
                assert self.readback(k, OVF, UNF), f"missing W1C readback, cycle {k}"
                high = addr == OVF
                mask = c.data & 0xFFFF
                flags = b.ovf if high else b.unf
                new = b.overflow if high else b.underflow
                other = b.underflow if high else b.overflow
                cleared = (flags & mask).bit_count()
                group = "LOCK_W1C." + ("overflow." if high else "underflow.")
                hit(group + "one_readback", cleared == 1 and not new)
                hit(group + "many_readback", cleared > 1 and not new)
                hit(group + "write_zero_readback", c.data == 0 and flags)
                hit(group + "set_masked_readback", new & mask & flags)
                hit(group + "new_unmasked_readback", new & ~mask & ~flags)
                hit(group + "other_quiet_readback", cleared and not other)
                hit(group + "other_event_readback", cleared and other)
                hit("LOCK_ERR.clear_one_still_high", cleared and not new and b.result.err)
                hit("LOCK_ERR.clear_all_low", cleared and not b.result.err)

        if c.we and c.window():
            n = c.window().n
            self.probe(k, n, "win_wr")
            hit("LOCK_WIN_WR.alone_read", not b.ports and self.readback(k, value(n)))
            hit("LOCK_WIN_WR.concurrent", n in b.winners and b.winners[n] < 8)

        for j in range(k + 1, min(k + 10, len(self.t))):
            a = self.t[j]
            if a.y.ack:
                break
            if a.rst:
                hit("CFG_ACK.abort")
                if b.window and j + 1 < len(self.t):
                    after = self.t[j + 1]
                    hit("LOCK_RST_MID.abort_restart", a.cfg == after.cfg == c and after.accept
                        and after.result.ack and after.result.data == 1)
                return
            hit("CFG_ENV_HOLD.waiting", a.cfg == c)
        else:
            raise AssertionError(f"missing configuration response after cycle {k}")
        latency = j - k
        hit("CFG_ACK.fixed", not b.window and latency == 1)
        hit("CFG_ACK.delayed", latency > 1)
        hit("CFG_ENV_HOLD.response", not a.rst and a.cfg == c)
        hit("CFG_ENV_HOLD.reset_drop", a.rst and a.cfg is None)
        hit("CFG_RDATA.nonzero", not c.we and a.y.data)
        hit("CFG_RDATA.write_ack", c.we and not a.y.data)
        hit("CFG_RDATA.reset_ack", a.rst and not c.we and a.y.data)
        if a.rst:
            if b.window:
                hit("LOCK_RST_MID.win_success" if a.y.data else "LOCK_RST_MID.win_fail")
                hit("LOCK_RST_MID.grant_win_new_err", a.y.data and a.y.gnt and a.y.err
                    and not self.t[j - 1].y.err)
            else:
                hit("LOCK_RST_MID.reg_nonzero", not c.we and a.y.data)
        elif j + 1 < len(self.t):
            after = self.t[j + 1]
            hit("CFG_ONCE.next", after.accept and after.cfg != c)
            hit("CFG_ONCE.same_next", after.accept and after.cfg == c)
            hit("CFG_ONCE.reset_held", after.rst and after.cfg == a.cfg == c)
            hit("CFG_ONCE.idle", j + 3 < len(self.t) and all(
                not x.rst and x.cfg is None for x in self.t[j + 1:j + 4]))

        if not b.window:
            return
        n = b.window.n
        if latency == 9:
            hit("LOCK_WIN_BOUND.nine", len(b.candidates[n]) == 9 and
                {x.winners.get(n) for x in self.t[k:k + 8]} == set(range(8)))
        if a.y.data:
            hit("LOCK_WIN_RD.win")
            hit("LOCK_WIN_RD.defer_win", latency > 1)
        else:
            self.probe(j - 1, n, "win_fail")
            hit("LOCK_WIN_RD.fail")
            hit("LOCK_WIN_RD.defer_change_fail", latency > 1 and b.locks[n] != self.t[j - 1].locks[n])
            if b.window.v == -64 and b.window.op == ACQ:
                for start in (0, 63):
                    hit(f"LOCK_ACQ_NEG64.window{start}", b.locks[n] == start)
            hit("LOCK_ACQ_NO_BLOCK.failed_window_ready_on_ack", not a.rst and a.cfg == c
                and b.window.op == ACQ and b.window.v < 0 and b.window.eligible(a.locks[n])
                and self.readback(j, value(n)))
            if not a.rst and j + 1 < len(self.t):
                retry = self.t[j + 1]
                hit("LOCK_WIN_RD.immediate_retry_ok", retry.accept and retry.cfg == c
                    and retry.result.ack and retry.result.data == 1)

    def collect(self):
        hit = self.hit
        for k in range(1, len(self.t) - 1):
            a, b, z = self.t[k - 1:k + 2]
            if b.y is None:
                continue
            if b.y.gnt.bit_count() >= 2:
                hit("LOCK_GNT_EXCL.multiple")
                lanes = [i for i in range(8) if b.y.gnt >> i & 1]
                words = [(b.request_bits() >> (18 * i)) & 0x3FFFF for i in lanes]
                ids = [(w >> 13) & 15 for w in words]
                hit("LOCK_GNT_EXCL.withdrawn_same_id", not b.rst and len(set(ids)) == 1
                    and all(not (w >> 17) for w in words)
                    and all(a.ports[i].n != ids[0] for i in lanes))
            if b.rst:
                self.last_tag.clear()
                hit("LOCK_UPDATE.reset", any(b.locks) or any(b.first))
                hit("LOCK_RST.both_inputs", b.ports and b.cfg)
                hit("LOCK_ENV_OP.reset_invalid", any(p.op >= 2 for p in b.ports.values()))
                hit("CFG_ENV_ADDR.reset_outside", b.cfg and outside(b.cfg.addr))
                hit("LOCK_RST_MID.drop_all", b.y.gnt and not b.ports and not b.cfg)
                for i, p in b.ports.items():
                    hit("LOCK_ENV_HOLD.change_during_reset", not a.rst and i in a.ports
                        and p != a.ports[i] and z.ports.get(i) == p and not z.rst)
                    hit("LOCK_RST_FIRST.held_across", not a.rst and not z.rst
                        and a.ports.get(i) == z.ports.get(i) == p and z.winners.get(p.n) == i)
                continue
            if a.rst:
                hit("LOCK_RST_FIRST.cfg", b.accept)
            for op in (2, 3):
                hit(f"LOCK_ENV_OP.idle_{op}", any(p.op == op for p in b.idle_ports.values()))
            if b.cfg is None:
                hit("CFG_ENV_ADDR.idle_outside", outside(b.idle_cfg.addr))
                w = b.idle_cfg.window()
                hit("LOCK_UPDATE.idle_window_readback", w and not b.idle_cfg.we
                    and w.op == REL and w.v and w.n not in b.winners and self.readback(k, value(w.n)))
            hit("LOCK_CANCEL.idle_release_readback", any(
                p.op == REL and p.v and p.n not in b.winners and p.n != b.direct
                and self.readback(k, value(p.n)) for p in b.idle_ports.values()))
            self.arbitration(k, b, a, z)
            if b.accept:
                self.access(k, b)
            if b.window and not b.result.ack:
                hit("LOCK_WIN_RD.defer")
            if not a.rst:
                hit("LOCK_CANCEL.multiple", len(a.ports.keys() - b.ports.keys()) > 1)
            for i, p in b.ports.items():
                if a.rst or i not in a.ports:
                    self.episode(k, i, p)
            hit("LOCK_ERR.overflow_only", b.overflow and not b.y.err and not b.underflow)
            hit("LOCK_ERR.underflow_only", b.underflow and not b.y.err and not b.overflow)
        hit("LOCK_TAG.varied", len(self.tags) == 16)
        return self.hits


def coverage(beats):
    return Collector(beats).collect()
