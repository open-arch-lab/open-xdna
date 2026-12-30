"""Run the pin-level scoreboard with feedback for the configuration and SRAM ports."""

import os
import random

import cocotb

import ct_dm_arb_part1
import ct_dm_arb_part2
import testflow
import testplan
from bench import Bench
from cover import Coverage
from ct_dm_arb_env import Environment
from ct_dm_arb_model import Bits, Model
from ct_dm_arb_stimulus import Driver, Sram, random_trace, violations
from ports import Ports
from testpoints import missing, testpoints

RULES = {
    "core_rsp_o": "DMARB_PICK DMARB_FORCE DMARB_PTR DMARB_GNT DMARB_ACC DMARB_RD DMARB_FULL_RATE DMARB_FAIR DMARB_RST",
    "dma_rsp_o": ("DMARB_PICK DMARB_FORCE DMARB_PTR DMARB_DMA_GNT DMARB_RD DMARB_WDONE "
                  "DMARB_FULL_RATE DMARB_FAIR DMARB_RST DMARB_ZERO CFG_ONCE"),
    "sram_ce_o": "DMARB_PICK DMARB_FORCE DMARB_PTR DMARB_ACC DMARB_CFG DMARB_ZERO DMARB_ONE DMARB_ORDER DMARB_RST CFG_ONCE",
    "sram_we_o": "DMARB_ACC DMARB_CFG DMARB_ZERO DMARB_ORDER DMARB_RST",
    "sram_addr_o": "DMARB_ACC DMARB_CFG DMARB_ZERO DMARB_ORDER DMARB_RST",
    "sram_wmask_o": "DMARB_ACC DMARB_CFG DMARB_ZERO CFG_ONCE DMARB_ORDER DMARB_RST",
    "sram_wdata_o": "DMARB_ACC DMARB_CFG DMARB_ZERO CFG_ONCE DMARB_ORDER DMARB_RST",
    "cfg_ack_o": "DMARB_PICK DMARB_FORCE DMARB_CFG DMARB_CFG_REG DMARB_CFG_BOUND DMARB_ZERO DMARB_RST CFG_ACK CFG_ONCE CFG_RAZ_WI",
    "cfg_rdata_o": "DMARB_CFG DMARB_CFG_REG DMARB_ZERO DMARB_ORDER DMARB_RST CFG_RDATA CFG_RAZ_WI",
    "conf_o": "DMARB_CONF DMARB_ZERO DMARB_RST",
}


class MaskedPorts(Ports):
    def __init__(self, module):
        super().__init__(module)
        self.widths = {}
        self.layouts = {}
        self.elements = {}

    def width(self, item):
        key = id(item)
        if key not in self.widths:
            self.widths[key] = item, super().width(item)
        return self.widths[key][1]

    def fields(self, item):
        key = id(item)
        if key not in self.layouts:
            self.layouts[key] = item, super().fields(item)
        return self.layouts[key][1]

    def element(self, item):
        key = id(item)
        if key not in self.elements:
            self.elements[key] = item, super().element(item)
        return self.elements[key][1]

    def pack(self, item, value):
        if isinstance(value, Bits):
            return value.value, value.mask
        return super().pack(item, value)

    def expected(self, item, value):
        # The model marks every invalid field explicitly, including partial words.
        return self.pack(item, value)

    def locate(self, path):
        port, *selectors = path
        item, low = self.outputs[port], 0
        for selector in selectors:
            if "array" in item:
                item = self.element(item)
                low += selector * self.width(item)
            elif isinstance(selector, str):
                item, offset = next((field, offset) for field, offset in self.fields(item)
                                    if field["name"] == selector)
                low += offset
            else:
                width = {"rdata": 128, "sram_wdata_o": 32}.get(item["name"], 1)
                item = {"width": width}
                low += selector * width
        return port, low, (1 << self.width(item)) - 1


class CheckedModel(testflow.Packed):
    def __init__(self, test):
        super().__init__(test.model, test.ports)
        self.test = test

    def comb(self, values):
        failures = self.test.environment.violations(values)
        assert failures == self.test.deliberate, (
            f"environment at {self.test.location}: observed {sorted(failures)}, "
            f"expected {sorted(self.test.deliberate)}"
        )
        expected = super().comb(values)
        if failures:
            # Only same-cycle combinational paths from the constrained inputs
            # become undefined. Later cycles are masked until reset has sampled.
            rule = next(iter(failures))
            if rule == "DMARB_ENV_SRAM":
                self.mask_field(expected, "core_rsp_o", "rdata")
                self.mask_field(expected, "dma_rsp_o", "rdata")
            else:
                self.mask_field(expected, "dma_rsp_o", "gnt")
                if rule == "DMARB_ENV_CORE":
                    expected["sram_ce_o"] = None
        return expected

    def mask_field(self, expected, port, name):
        if expected[port] is None:
            return
        item = self.ports.element(self.ports.outputs[port])
        width = self.ports.width(item)
        field, lo = next((field, lo) for field, lo in self.ports.fields(item) if field["name"] == name)
        field_mask = ((1 << self.ports.width(field)) - 1) << lo
        removed = sum(field_mask << (i * width)
                      for i in range(self.ports.number(self.ports.outputs[port]["array"])))
        bits, mask = expected[port]
        mask &= ~removed
        expected[port] = (bits, mask) if mask else None

    def step(self, values):
        if self.test.deliberate and values["rst_n"]:
            self.model.defined = False
        else:
            super().step(values)


class PinTest(testflow.Test):
    def __init__(self, dut):
        self.dut = dut
        self.sva = dut.dut.sva
        self.ports = MaskedPorts(os.environ["MODULE"])
        assert RULES.keys() == self.ports.outputs.keys()
        self.environment = Environment()
        self.sram = Sram(self.ports.params["DM_ROWS"], random.Random(1))
        self.ports.sram = self.sram
        self.model = Model(self.ports)
        self.bench = Bench(dut, CheckedModel(self), self.ports.drive, RULES, self.ports.clock)
        self.by_hand = 0

    def compare_by_hand(self, label, record):
        if not self.bench.scoreboard:
            return
        for path, want in self.wanted.items():
            port, low, mask = self.ports.locate((path,) if isinstance(path, str) else path)
            got = (record["actual"][port] >> low) & mask
            bits, known = record["expected"][port] or (0, 0)
            where = f"by hand {RULES[port]} at {label} t={record['index']}"
            assert got == want, f"{where}: expected {path}={want}, got {got}"
            assert (known >> low) & mask == mask, f"{where}: the model leaves {path} undefined"
            assert (bits >> low) & mask == want, f"{where}: expected {path}={want}, model got {(bits >> low) & mask}"
            self.by_hand += 1

    def feed(self, trace):
        trace = iter(trace)
        send = getattr(trace, "send", None)
        try:
            index, cycle = 0, next(trace)
            while True:
                values, self.wanted = cycle if isinstance(cycle, tuple) else (cycle, {})
                self.location = f"{self.label} t={index}"
                self.deliberate = {self.violation} if index == self.beat else set()
                yield values
                outputs = self.cycle(self.bench.records[-1])["out"]
                self.environment.observe(values, outputs)
                self.sram.observe(outputs)
                cycle = send(outputs) if send else next(trace)
                index += 1
        except StopIteration:
            return

    async def run_trace(self, label, trace, violation=None, beat=None):
        if (violation is None) != (beat is None):
            raise ValueError("an expected violation needs both a rule and a cycle index")
        before = self.counters("violations")
        self.label, self.violation, self.beat = label, violation, beat
        # Test.run calls our feed and invokes compare_by_hand after each edge.
        cycles = await self.run(label, trace)
        counts = self.counters("violations")
        if violation is None:
            unexpected = {name: count - before[name] for name, count in counts.items() if count != before[name]}
            assert not unexpected, f"the stimulus violates environment rules at {label}: {unexpected}"
        else:
            found = [name for name, count in counts.items() if count != before[name]]
            assert found == [violation], f"the violation of {violation} was reported as {found}"
            assert counts[violation] == before[violation] + 1, f"repeated violation of {violation} at {label}"
        return cycles


@cocotb.test()
async def test_ct_dm_arb(dut):
    # The shared runner constructs its own Ports and cannot install the per-cycle
    # environment checks, SRAM lifetime, or packed masks used by this module.
    test = PinTest(dut)
    module = os.environ["MODULE"]
    cover = os.environ.get("COVER", "1") != "0" and test.bench.scoreboard
    plan = testplan.load(module) if cover else {"points": {}, "excluded": {}}
    points = plan["points"]
    coverage = Coverage(points)
    unproven = set(points)
    parts = (ct_dm_arb_part1, ct_dm_arb_part2)

    async def run_part(number, part, label, trace, violation=None, beat=None):
        before, hits = test.by_hand, set()
        cycles = await test.run_trace(f"part{number} {label}", trace, violation, beat)
        if cover:
            part.sample(cycles, hits.add)
        for name in hits:
            coverage.hit(name)
        if test.by_hand != before:
            unproven.difference_update(hits)
        elif hits:
            print(f"no trace with values derived by hand hits {sorted(hits)}")

    for number, part in enumerate(parts, 1):
        for case in part.directed(test.ports):
            await run_part(number, part, *case)

    seed = int(os.environ.get("SEED", "1234"), 0)
    driver = Driver(test.ports, random.Random(seed))
    await test.run_trace(f"random seed={seed}", random_trace(driver))
    for number, part in enumerate(parts, 1):
        await test.run_trace(f"part{number} random seed={seed}", part.random_trace(test.ports, random.Random(seed)))
    broken = set()
    for rule, case, beat, trace in violations(driver):
        await test.run_trace(f"violation of {rule}: {case}", trace, rule, beat)
        broken.add(rule)
    for rule, case, beat, trace in ct_dm_arb_part2.violations(driver):
        await run_part(2, ct_dm_arb_part2, f"violation of {rule}: {case}", trace, rule, beat)
        broken.add(rule)

    if not test.bench.scoreboard:
        return
    test.bench.assert_all_outputs_compared()
    if not cover:
        print(f"Coverage not checked, compared {test.bench.compared} outputs in {len(test.bench.records)} cycles")
        return
    situations = testpoints(module)
    problems = missing(situations, points, plan["excluded"])
    problems += [f"no trace with values derived by hand hits {name}" for name in sorted(unproven)]
    problems += [f"no violation of {rule}" for rule in dict.fromkeys(r for r, _, _ in situations.values())
                 if "_ENV_" in rule and rule not in broken]
    try:
        coverage.finish("functional.json", {"compared": test.bench.compared, "undefined": test.bench.skipped,
                                             "test_points": problems}, test.counters("hits"))
    except AssertionError as error:
        if problems:
            raise AssertionError("\n".join([str(error), "test points:", *problems])) from None
        raise
    assert not problems, "\n".join(["test points:", *problems])
    print(f"Coverage {len(points)}/{len(points)}, assertions {len(test.counters('hits'))}, "
          f"compared {test.bench.compared} outputs in {len(test.bench.records)} cycles")
