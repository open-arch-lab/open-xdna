"""Black-box pin scoreboard. The SVA and oracle see the same pre-edge pins."""

import json
import os
from pathlib import Path

import cocotb
from cocotb.handle import Immediate
from cocotb.triggers import Timer

from lock_model import ACQ, OVF, UNF, VALUES, Outputs
from stimulus import directed, illegal, random_trace

ASSERTIONS = ("LOCK_ENV_HOLD", "LOCK_ENV_OP", "CFG_ENV_HOLD", "CFG_ENV_ADDR",
              "LOCK_PEND", "LOCK_GNT_EXCL", "LOCK_REL_BOUND", "LOCK_WIN_BOUND",
              "CFG_ACK", "CFG_RDATA")


def counters(signal, names):
    raw = int(signal.value)
    return {name: (raw >> (32 * k)) & 0xFFFF_FFFF for k, name in enumerate(names)}


def read_context(beats, index, addr):
    # Backtrack from an incorrect read to operations on the observed state.
    # Include a window response beat: it must not replay the operation.
    if addr not in VALUES and addr not in (OVF, UNF):
        return "LOCK_RAZ_WI CFG_RAZ_WI"
    for b in reversed(beats[:index]):
        if b.rst:
            return "LOCK_RST"
        if addr in (OVF, UNF):
            if b.active and b.active.we and b.active.addr == addr:
                return "LOCK_W1C"
            if b.direct is not None:
                return "LOCK_REG_WR"
            if b.winners:
                return "LOCK_OP_RESULT"
        else:
            n = VALUES[addr]
            idle = b.idle_cfg.window() if b.cfg is None else None
            if idle and not b.idle_cfg.we and idle.n == n and n not in b.winners:
                return "LOCK_UPDATE"
            if b.active and b.active.window() and b.active.window().n == n:
                if b.active.we:
                    return "LOCK_WIN_WR"
                if b.result.ack:
                    return "LOCK_WIN_RD CFG_ONCE" if b.result.data else "LOCK_WIN_RD"
            if b.direct == n:
                return "LOCK_REG_WR"
            if n in b.winners:
                return "LOCK_OP_RESULT"
    return ""


def diagnose(beats, k, actual):
    now = beats[k]
    prev = beats[k - 1]
    y = now.y
    if prev.rst:
        return "LOCK_RST"
    if now.rst:
        return "LOCK_RST_MID"
    if actual.pend != y.pend:
        return "LOCK_PEND"
    if actual.gnt != y.gnt:
        changed = [i for i in range(8) if (actual.gnt ^ y.gnt) >> i & 1]
        for i in changed:
            if i not in prev.ports:
                return "LOCK_CANCEL"
            p = prev.ports[i]
            if prev.done >> i & 1:
                return "LOCK_ONCE"
            if prev.direct == p.n:
                return "LOCK_WR_PRIO"
            if p.op == ACQ and p.v == -64:
                return "LOCK_ACQ_NEG64"
            if p.tag:
                return "LOCK_TAG LOCK_GNT"
            if len(prev.candidates.get(p.n, [])) > 1:
                return "LOCK_UPDATE LOCK_RR"
            if any(other.n == p.n and not other.eligible(prev.locks[p.n])
                   for other in prev.ports.values()):
                return "LOCK_ACQ_NO_BLOCK"
        if len(prev.winners) > 1:
            return "LOCK_PARALLEL"
        if k >= 2 and beats[k - 2].rst:
            return "LOCK_RST_FIRST LOCK_GNT"
        return "LOCK_GNT"
    if actual.err != y.err:
        return "LOCK_ERR LOCK_OP_RESULT" if prev.overflow or prev.underflow else "LOCK_ERR"
    if prev.window:
        if actual.ack and actual.data and prev.winners.get(prev.window.n, 8) < 8:
            return "LOCK_ONE_OP"
        return "LOCK_WIN_RD"
    if actual.ack != y.ack:
        return "CFG_ACK"
    if prev.active and not prev.active.we:
        return "LOCK_REG_RD " + read_context(beats, k - 1, prev.active.addr)
    return "CFG_RDATA"


class Driver:
    def __init__(self, dut):
        self.dut = dut
        self.errors = dict.fromkeys(ASSERTIONS[:4], 0)
        self.previous = None
        self.compared = 0
        self.skipped = 0

    async def run(self, trace, label):
        d = self.dut
        for k, b in enumerate(trace.beats):
            if k == 0 and self.previous is not None:
                assert b.rst
                b.y = self.previous.result
            d.clk.value = 0
            d.rst_n.value = int(not b.rst)
            d.req_bits.value = b.request_bits()
            cfg = b.cfg or b.idle_cfg
            d.cfg_req_i.value = int(b.cfg is not None)
            d.cfg_addr_i.value = cfg.addr
            d.cfg_we_i.value = int(cfg.we)
            d.cfg_wdata_i.value = cfg.data
            await Timer(1, unit="ns")
            if self.previous is None:
                assert not int(d.assertion_hits.value) and not int(d.env_errors.value), (
                    "monitor activity before the first clock edge")
            if b.y is not None:
                actual = Outputs(*(int(pin.value) for pin in (
                    d.lk_gnt_o, d.lk_pend_o, d.cfg_ack_o, d.cfg_rdata_o, d.lk_err_o)))
                self.compared += 1
            else:
                self.skipped += 1
            d.clk.value = 1
            await Timer(1, unit="ns")
            if self.previous is None:
                # First directed beat carries eight valid requests and no cfg.
                expected = dict.fromkeys(ASSERTIONS, 0)
                expected["LOCK_ENV_OP"] = 1
                assert counters(d.assertion_hits, ASSERTIONS) == expected, (
                    "incorrect monitor activity on the first clock edge")
            if k in trace.errors:
                self.errors[trace.errors[k]] += 1
            observed = counters(d.env_errors, ASSERTIONS[:4])
            if observed != self.errors:
                raise AssertionError(f"{label} t={k} environment expected {self.errors}, got {observed}")
            if b.y is not None and actual != b.y:
                rules = diagnose(trace.beats, k, actual) if k else "LOCK_RST_MID"
                raise AssertionError(f"scoreboard {rules} at {label} t={k}: "
                                     f"expected {b.y}, got {actual}, previous {self.previous}")
            self.previous = b


@cocotb.test()
async def test_ct_lock(dut):
    # A scheduled deposit can leave a randomized high clock in place during
    # the first Verilator evaluation and create a spurious edge at time zero.
    dut.clk.value = Immediate(0)
    from lock_coverage import coverage, random_events

    seed = int(os.environ.get("SEED", "1234"), 0)
    driver = Driver(dut)
    trace = directed(seed)
    await driver.run(trace, "directed")
    hits = coverage(trace.beats)
    triggers = counters(dut.assertion_hits, ASSERTIONS)
    random_stats = {}
    for s in (seed, seed ^ 0x67B9, seed ^ 0xDA35):
        traffic = random_trace(s)
        await driver.run(traffic, f"random seed={s}")
        random_stats[s] = random_events(traffic.beats)
    await driver.run(illegal(), "planned violation")
    report = dict(seed=seed, directed=hits, directed_assertions=triggers,
                  assertions=counters(dut.assertion_hits, ASSERTIONS),
                  expected_env_failures=driver.errors, random=random_stats,
                  compared=driver.compared, undefined=driver.skipped)
    Path("functional.json").write_text(json.dumps(report, indent=4, sort_keys=True) + "\n")
    assert report["assertions"]["LOCK_PEND"] == driver.compared, "defined-cycle count mismatch"
    missing = [name for table in (hits, triggers, driver.errors)
               for name, count in table.items() if not count]
    missing.extend(f"random {s} {name}" for s, metrics in random_stats.items()
                   for name, count in metrics.items() if not count)
    assert not missing, f"missing functional coverage or assertion activity: {missing}"
    dut._log.info("PASS %d directed bins, %d assertions, %d compared cycles, %d undefined",
                  len(hits), len(triggers), driver.compared, driver.skipped)
