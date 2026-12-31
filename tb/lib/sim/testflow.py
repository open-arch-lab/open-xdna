"""The test that every generated environment runs. See scripts/skeleton.py.

One run drives the directed stimulus and collects coverage from it. Random stimulus
follows, and then stimulus that breaks one environment rule at a time, which exactly the
assertion of this rule has to report. The model and the assertions check every cycle.
Afterwards every test point of the spec needs a cover point that was hit, and every
assertion must have been triggered. If a check fails, failure.json holds the last cycles
of all ports. SCOREBOARD=0 leaves the checks to the assertions. COVER=0 skips what is
checked afterwards, for an environment whose cover points are not written yet.

run_plan() takes the cover points from plan.yaml (scripts/testplan.py). Several parts then
bring the directed stimulus and the conditions of their points, and every point must be
hit in a trace that also compares outputs with values derived by hand from the spec.
PARTS=1 runs part 1 alone, before the others are written, and does not ask for every
assertion to be triggered. The assertions may still be missing in both of these runs, so
stimulus that breaks an environment rule without an assertion is left out there.
violations() may give the reason, as a string, for a rule that no stimulus can break.

A trace is a list or a generator of cycles. A cycle is {input: value}, or this and
{output: value} with the values derived by hand. The key ("dma_rsp_o", 0, "gnt") names a
part of an output. A generator gets the actual outputs of each cycle from its yield, for
stimulus that has to react to them.
"""

import json
import os
import random
from functools import reduce

from bench import Bench
from cover import Coverage
from ports import Ports  # also finds the scripts directory
import testplan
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
        self.wanted = {}        # outputs of this cycle that were derived by hand
        self.by_hand = 0        # how many of them have been compared

    def counters(self, kind):
        """Values of the hits_ or violations_ counters of the assertions."""
        return {name.removeprefix(kind + "_"): int(getattr(self.sva, name).value)
                for name in dir(self.sva) if name.startswith(kind + "_")}

    def feed(self, trace):
        """Yield the inputs of a trace and note the outputs that it expects."""
        trace = iter(trace)
        send = getattr(trace, "send", None)
        try:
            cycle = next(trace)
            while True:
                values, self.wanted = cycle if isinstance(cycle, tuple) else (cycle, {})
                yield values
                # The bench has finished this cycle when it asks for the next one.
                cycle = send(self.cycle(self.bench.records[-1])["out"]) if send else next(trace)
        except StopIteration:
            return

    def compare_by_hand(self, label, record):
        if not self.bench.scoreboard:
            return
        for path, want in self.wanted.items():
            name, *rest = path if isinstance(path, tuple) else (path,)
            port = self.ports.outputs[name]
            _, mask = record["expected"][name] or (0, 0)
            full = (1 << self.ports.width(port)) - 1
            got, known, every = (reduce(lambda value, key: value[key], rest, self.ports.unpack(port, bits))
                                 for bits in (record["actual"][name], mask, full))
            where = f"by hand {self.bench.output_rules[name]} at {label} t={record['index']}"
            if got != want:
                raise AssertionError(f"{where}: expected {path}={want}, got {got}")
            if known != every:
                raise AssertionError(f"{where}: the model leaves {path} undefined")
            self.by_hand += 1

    async def run(self, label, trace):
        """Drive a trace and return what the coverage functions look at."""
        start = len(self.bench.records)

        async def after_edge(values, record):
            if int(self.sva.failed.value):
                raise AssertionError(f"an assertion failed at {label} t={record['index']}")
            self.compare_by_hand(label, record)

        try:
            await self.bench.run(self.feed(trace), label, after_edge)
        except AssertionError as error:
            self.report(str(error))
            raise
        return [self.cycle(record) for record in self.bench.records[start:]]

    async def legal(self, label, trace):
        """Like run, for a trace that has to keep all environment rules."""
        cycles = await self.run(label, trace)
        counts = {name: count for name, count in self.counters("violations").items() if count}
        assert not counts, f"the stimulus violates environment rules at {label}: {counts}"
        return cycles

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
    coverage = Coverage(points)
    for label, trace in directed(test.ports):
        sample(await test.legal(label, trace), coverage.hit)
    await finish(test, {"random": random_trace}, violations, coverage, excluded)


async def run_plan(dut, model, rules, parts, random_trace, violations):
    """
    parts         modules that share out the points of the plan, each with
                  directed(ports), which returns [(label, trace), ...],
                  sample(cycles, hit) as in run, called for the traces of this part, and
                  random_trace(ports, rng), which mixes the situations of this part
    The other arguments are those of run. random_trace mixes everything.
    """
    test = Test(dut, model, rules)
    plan = testplan.load(os.environ["MODULE"]) if os.environ.get("COVER", "1") != "0" else {"points": {}, "excluded": {}}
    wanted = {int(number) for number in (os.environ.get("PARTS") or "1,2").split(",")}
    points = testplan.cover_points(plan["points"], wanted | {0})
    others = testplan.cover_points(plan["points"]).keys() - points.keys()
    coverage = Coverage(points)
    unproven = {name for name, point in points.items() if point.get("by_hand", True)}
    parts = {number: part for number, part in enumerate(parts, 1) if number in wanted}
    for number, part in parts.items():
        for label, trace in part.directed(test.ports):
            before, hits = test.by_hand, set()
            cycles = await test.legal(f"part{number} {label}", trace)
            if plan["points"]:
                part.sample(cycles, hits.add)
            for name in hits - others:
                coverage.hit(name)
            if test.by_hand != before:
                unproven -= hits
    traces = {"random": random_trace} | {f"part{n} random": part.random_trace for n, part in parts.items()}
    await finish(test, traces, violations, coverage, plan["excluded"],
                 [f"no trace with values derived by hand hits {name}" for name in sorted(unproven)],
                 every_assertion=2 in wanted)


async def finish(test, random_traces, violations, coverage, excluded, problems=(), every_assertion=True):
    """Drive the random stimulus and the violations, then check what was reached."""
    seed = int(os.environ.get("SEED", "1234"), 0)
    points = coverage.counts
    for label, trace in random_traces.items():
        await test.legal(f"{label} seed={seed}", trace(test.ports, random.Random(seed)))

    counts = test.counters("violations")
    broken = violations(test.ports)
    unfinished = os.environ.get("COVER", "1") == "0" or not every_assertion
    for rule, trace in broken.items():
        if isinstance(trace, str):
            assert trace.strip(), f"{rule}: a reason is needed"
            print(f"{rule} cannot be broken: {trace}")
            continue
        if unfinished and rule not in counts:
            print(f"No assertion for {rule} yet")
            continue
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
    problems = missing(situations, points, excluded) + list(problems)
    problems += [f"no violation of {rule}" for rule in dict.fromkeys(r for r, _, _ in situations.values())
                 if "_ENV_" in rule and rule not in broken]
    coverage.finish("functional.json", {"compared": test.bench.compared, "undefined": test.bench.skipped,
                                        "test_points": problems},
                    test.counters("hits") if every_assertion else None)
    assert not problems, "\n".join(["test points:", *problems])
    print(f"Coverage {len(points)}/{len(points)}, assertions {len(test.counters('hits'))}, "
          f"compared {test.bench.compared} outputs in {len(test.bench.records)} cycles")
