"""The test that every generated environment runs. See scripts/skeleton.py.

One run drives the directed stimulus and collects coverage from it. Random stimulus
follows, and then stimulus that breaks one environment rule at a time, which exactly the
assertion of this rule has to report. The model and the assertions check every cycle.
Afterwards every test point of the spec needs a cover point that was hit, and every
assertion must have been triggered. If a check fails, failure.json holds the last cycles
of all ports. SCOREBOARD=0 leaves the checks to the assertions. COVER=0 skips what is
checked afterwards, for an environment whose cover points are not written yet.
"""

import json
import os
import random

from bench import Bench
from cover import Coverage
from ports import Ports
from testpoints import missing, testpoints

HISTORY = 64


class Packed:
    """Give Bench a model whose expected values are integers with masks."""

    def __init__(self, model, ports):
        self.model, self.ports = model, ports

    def comb(self, values):
        expected = self.model.comb(values)
        unknown = expected.keys() - self.ports.outputs.keys()
        if unknown:
            raise ValueError(f"the model returns no output {sorted(unknown)}")
        result = {}
        for name, item in self.ports.outputs.items():
            bits, mask = self.ports.expected(item, expected.get(name))
            result[name] = (bits, mask) if mask else None
        return result

    def step(self, values):
        self.model.step(values)


class Test:
    def __init__(self, dut, model, rules):
        self.dut = dut
        self.ports = ports = Ports(os.environ["MODULE"])
        if rules.keys() != ports.outputs.keys():
            raise ValueError(f"RULES and the outputs differ: {sorted(rules.keys() ^ ports.outputs.keys())}")
        # Without a clock the module cannot be bound, and the testbench holds the assertions.
        self.sva = dut.dut.sva if ports.clock else dut.sva
        self.model = model(ports)
        self.bench = Bench(dut, Packed(self.model, ports), ports.drive, rules, ports.clock or "clk")

    def counters(self, kind):
        """Values of the hits_ or violations_ counters of the assertions."""
        return {name.removeprefix(kind + "_"): int(getattr(self.sva, name).value)
                for name in dir(self.sva) if name.startswith(kind + "_")}

    async def run(self, label, trace):
        """Drive a list of input values and return what the coverage functions look at."""
        start = len(self.bench.records)

        async def after_edge(values, record):
            if int(self.sva.failed.value):
                raise AssertionError(f"an assertion failed at {label} t={record['index']}")

        try:
            await self.bench.run(trace, label, after_edge)
        except AssertionError as error:
            self.report(str(error))
            raise
        return [self.cycle(record) for record in self.bench.records[start:]]

    def cycle(self, record):
        out = {n: self.ports.unpack(p, record["actual"][n]) for n, p in self.ports.outputs.items()}
        return {"label": record["label"], "index": record["index"], "in": record["inputs"], "out": out}

    def report(self, message):
        cycles = []
        last = [self.bench.failed_record] if self.bench.failed_record else []
        for record in (self.bench.records + last)[-HISTORY:]:
            cycle = self.cycle(record)
            cycle["expected"] = {
                name: None if value is None else self.ports.unpack(self.ports.outputs[name], value[0])
                for name, value in record["expected"].items()}
            cycles.append(cycle)
        with open("failure.json", "w") as stream:
            json.dump({"message": message, "cycles": cycles}, stream, indent=1)


async def run(dut, model, rules, directed, random_trace, violations, sample, points, excluded):
    """
    model         class with comb(inputs) and step(inputs), created with the Ports. comb returns
                  the expected outputs of this cycle. Outputs that are None or left out are
                  undefined, and so are fields that are None.
    rules         {output: rules that a mismatch points to}
    directed      function of the Ports that returns [(label, [inputs, ...]), ...]
    random_trace  function of the Ports and a random.Random that returns [inputs, ...]
    violations    function of the Ports that returns {environment rule: [inputs, ...]}
    sample        function of the cycles of one directed trace and a function hit(name)
    points        names of all cover points
    excluded      {test point: reason} for test points that make no sense for this module
    """
    test = Test(dut, model, rules)
    seed = int(os.environ.get("SEED", "1234"), 0)
    coverage = Coverage(points)
    for label, trace in directed(test.ports):
        sample(await test.run(label, trace), coverage.hit)
    await test.run(f"random seed={seed}", random_trace(test.ports, random.Random(seed)))

    counts = test.counters("violations")
    assert not any(counts.values()), f"the stimulus violates environment rules: {counts}"
    broken = violations(test.ports)
    for rule, trace in broken.items():
        await test.run(f"violation of {rule}", trace)
        before, counts = counts, test.counters("violations")
        found = [name for name in counts if counts[name] != before[name]]
        assert found == [rule], f"the violation of {rule} was reported as {found}"
    if os.environ.get("SCOREBOARD", "1") == "0":
        return
    test.bench.assert_all_outputs_compared()
    if os.environ.get("COVER", "1") == "0":
        print(f"Coverage not checked, compared {test.bench.compared} outputs in {len(test.bench.records)} cycles")
        return
    situations = testpoints(os.environ["MODULE"])
    problems = missing(situations, points, excluded)
    problems += [f"no violation of {rule}" for rule in dict.fromkeys(r for r, _, _ in situations.values())
                 if "_ENV_" in rule and rule not in broken]
    coverage.finish("functional.json", {"compared": test.bench.compared, "undefined": test.bench.skipped,
                                        "test_points": problems}, test.counters("hits"))
    assert not problems, "\n".join(["test points:", *problems])
    print(f"Coverage {len(points)}/{len(points)}, assertions {len(test.counters('hits'))}, "
          f"compared {test.bench.compared} outputs in {len(test.bench.records)} cycles")
