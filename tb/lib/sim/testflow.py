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

An Environment checks the rules for the stimulus in every cycle, so a trace that breaks one
is reported as such and not as a wrong output, even if an output differs in the same cycle. After a rule is broken on purpose, no output
is compared and the model is left alone until the next cycle in which every reset is active,
unless the rule is in Environment.DEFINED_AFTER.

run_model() is the short form for a module whose reference model has been checked against
the spec before. The model alone judges the outputs: there is no plan.yaml, nothing is
derived by hand and there are no assertions. The test points of the spec are the list of
what has to happen, and directed stimulus is only needed for what the random stimulus does
not reach.

The spec of some modules leaves open when an output comes, within limits. The reference model
of such a module follows the design: it has FOLLOWS = True, and its comb and step get the
actual outputs of the cycle as a second argument. comb returns what is certain by now, 1 for
a valid that has reached its limit, 0 for one that cannot be there yet, and None otherwise.
A field that is valid with X has a value only if the actual X is 1.

make dry runs the same without the design and without the assertions: the model takes its
place, and outputs that it leaves undefined are random. This finds values derived by hand
that disagree with the model, stimulus that breaks a rule and points that are not hit.
With run_model() every trace agrees by itself, so only the last two remain. A model that
follows the design cannot take its place, so a class Design(ports) with comb(inputs) and
step(inputs) does, which is one implementation that the spec allows.

A trace is a list or a generator of cycles. A cycle is {input: value}, or this and
{output: value} with the values derived by hand. The key ("dma_rsp_o", 0, "gnt") names a
part of an output. A generator gets the actual outputs of each cycle from its yield, for
stimulus that has to react to them. ports.now() returns the outputs after the last clock
edge, for inputs that depend on a registered output of the same cycle.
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
RANDOM_CYCLES = 5000    # run_model() wants at least this much random stimulus


class Packed:
    """Give Bench a model whose expected values are integers with masks."""

    def __init__(self, model, ports):
        self.model, self.ports = model, ports
        self.blind = False      # an environment rule is broken, until every reset is active
        self.follows = getattr(model, "FOLLOWS", False)
        self.read = None        # the actual output bits of this cycle, for a model that follows them

    def actual(self):
        """The arguments of a model that follows the design, after the inputs."""
        if not self.follows:
            return ()
        bits = self.read()
        return ({name: self.ports.unpack(port, bits[name]) for name, port in self.ports.outputs.items()},)

    def in_reset(self, values):
        return not any(values[name] for name in self.ports.resets)

    def comb(self, values):
        self.seen = self.actual()
        expected = {} if self.blind else self.model.comb(values, *self.seen)
        unknown = expected.keys() - self.ports.outputs.keys()
        if unknown:
            raise ValueError(f"the model returns no output {sorted(unknown)}")
        result = {}
        for name, item in self.ports.outputs.items():
            bits, mask = self.ports.expected(item, expected.get(name))
            result[name] = (bits, mask) if mask else None
        return result

    def step(self, values):
        if self.in_reset(values):
            self.blind = False
        if not self.blind:
            self.model.step(values, *self.seen)


class DryBench(Bench):
    """The model takes the place of the design, or an implementation if the model follows the design."""

    def __init__(self, model, rules, design=None):
        super().__init__(None, model, None, rules)
        if model.follows and not design:
            raise ValueError("the model follows the design, so make dry needs a class Design")
        self.design = Packed(design(model.ports), model.ports) if model.follows else model
        self.values = model.ports.idle()
        self.rng = random.Random(0)
        self.shown = None       # the outputs of this cycle, so that undefined ones stay the same

    async def clock_to(self, level, values=None):
        if values is not None:
            self.values = dict(values)
        elif self.design is not self.model:
            self.design.step(self.values)
        self.shown = None

    def read(self):
        if self.shown is None or self.design is self.model:
            self.shown = {}
            for name, value in self.design.comb(self.values).items():
                bits, mask = value or (0, 0)
                noise = self.rng.getrandbits(self.model.ports.width(self.model.ports.outputs[name]))
                self.shown[name] = bits & mask | noise & ~mask
        return self.shown


class Test:
    checker = None      # the Environment, if there is one

    def __init__(self, dut, model, rules, environment=None, assertions=True, design=None):
        self.dut = dut
        self.ports = ports = Ports(os.environ["MODULE"])
        if rules.keys() != ports.outputs.keys():
            raise ValueError(f"RULES and the outputs differ: {sorted(rules.keys() ^ ports.outputs.keys())}")
        self.model = model(ports)
        self.packed = Packed(self.model, ports)
        if dut is None:
            self.sva = None
            self.bench = DryBench(self.packed, rules, design)
        else:
            # Without a clock the module cannot be bound, and the testbench holds the assertions.
            self.sva = None if not assertions else dut.dut.sva if ports.clock else dut.sva
            self.bench = Bench(dut, self.packed, ports.drive, rules, ports.clock or "clk")
        self.packed.read = self.bench.read
        ports.now = lambda: self.unpacked(self.bench.read())
        if environment:
            self.checker = environment(ports)
        self.broken = set()     # the rules that the last trace broke, as the environment reports them
        self.wanted = {}        # outputs of this cycle that were derived by hand
        self.by_hand = 0        # how many of them have been compared

    def counters(self, kind):
        """Values of the hits_ or violations_ counters of the assertions."""
        if self.sva is None:
            return {}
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
        self.broken = set()

        async def after_edge(values, record):
            if self.sva is not None and int(self.sva.failed.value):
                raise AssertionError(f"an assertion failed at {label} t={record['index']}")
            self.compare_by_hand(label, record)
            if self.checker and not (self.packed.blind and not self.packed.in_reset(values)):
                broken = set(self.checker.check(values, self.unpacked(record["actual"])) or ())
                if broken and not label.startswith("violation of "):
                    raise AssertionError(f"the stimulus violates environment rules at {label} "
                                         f"t={record['index']}: {sorted(broken)}")
                self.packed.blind = bool(broken - set(getattr(self.checker, "DEFINED_AFTER", ())))
                self.broken |= broken

        try:
            await self.bench.run(self.feed(trace), label, after_edge)
        except AssertionError as error:
            message = str(error)
            record = self.bench.failed_record
            if self.checker and record:     # an output differs, and the inputs of this cycle are not checked yet
                broken = set(self.checker.check(record["inputs"], self.unpacked(record["actual"])) or ())
                if broken:
                    message = (f"the stimulus violates environment rules at {label} t={record['index']}: "
                               f"{sorted(broken)}\nIn the same cycle: {message}")
            self.report(message)
            raise AssertionError(message) from None
        return [self.cycle(record) for record in self.bench.records[start:]]

    async def legal(self, label, trace):
        """Like run, for a trace that has to keep all environment rules."""
        cycles = await self.run(label, trace)
        counts = {name: count for name, count in self.counters("violations").items() if count}
        assert not counts, f"the stimulus violates environment rules at {label}: {counts}"
        return cycles

    def unpacked(self, bits):
        return {name: self.ports.unpack(port, bits[name]) for name, port in self.ports.outputs.items()}

    def cycle(self, record):
        return {"label": record["label"], "index": record["index"], "in": record["inputs"],
                "out": self.unpacked(record["actual"])}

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


async def run_plan(dut, model, rules, parts, random_trace, violations, environment=None):
    """
    dut           the testbench, or None to put the model in the place of the design
    parts         modules that share out the points of the plan, each with
                  directed(ports), which returns [(label, trace), ...],
                  sample(cycles, hit) as in run, called for the traces of this part, and
                  random_trace(ports, rng), which mixes the situations of this part
    environment   class with check(inputs, outputs), created with the Ports. It is called once
                  per cycle, in order, and returns the names of the rules that the inputs of
                  this cycle break. DEFINED_AFTER names the rules after which the spec still
                  defines every output. After any other broken rule the next call is for a cycle
                  in which every reset is active.
    The other arguments are those of run. random_trace mixes everything.
    """
    test = Test(dut, model, rules, environment)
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


async def run_model(dut, model, rules, cases, environment, design=None):
    """
    model         as in run. It has been checked against the spec before
    rules         as in run, with "" for an output that the spec leaves open altogether
    cases         module with
                  POINTS, {cover point: what has to happen}, named after the test points of the
                  spec (scripts/testpoints.py), with a suffix where one of them needs several,
                  EXCLUDED, {test point: reason} for those that make no sense for this module,
                  random_trace(ports, rng), which mixes everything in RANDOM_CYCLES cycles or more,
                  directed(ports), which returns [(label, trace), ...] for points that the random
                  stimulus does not reach reliably, and
                  sample(cycles, hit), called with the cycles of every trace
    environment   as in run_plan, without DEFINED_AFTER
    design        only for make dry, see above
    The directed stimulus is the same for every seed, so only the first seed drives it and
    only its coverage counts. scripts/sim.py sets REPEAT for the others. Every seed starts
    from other power-on values.

    To find an error, ONLY=<label> drives just the directed traces whose label starts with it.
    """
    test = Test(dut, model, rules, environment, assertions=False, design=design)
    coverage = Coverage(cases.POINTS)
    seed = int(os.environ.get("SEED", "1234"), 0)
    repeat = bool(os.environ.get("REPEAT"))
    only = os.environ.get("ONLY")
    if only:
        found = [(label, trace) for label, trace in cases.directed(test.ports)
                 if label.startswith(only)]
        if not found:
            raise ValueError(f"no directed trace has a label that starts with {only}")
        for label, trace in found:
            cases.sample(await test.legal(label, trace), coverage.hit)
        print(f"Only {len(found)} directed traces: "
              f"compared {test.bench.compared} outputs in {len(test.bench.records)} cycles")
        print("Situations hit: " + " ".join(name for name, hits in coverage.counts.items() if hits))
        return
    for label, trace in () if repeat else cases.directed(test.ports):
        cases.sample(await test.legal(label, trace), coverage.hit)
    cycles = await test.legal(f"random seed={seed}", cases.random_trace(test.ports, random.Random(seed)))
    if len(cycles) < RANDOM_CYCLES:
        raise ValueError(f"random_trace returns {len(cycles)} cycles, at least {RANDOM_CYCLES} are needed")
    cases.sample(cycles, coverage.hit)
    done = f"compared {test.bench.compared} outputs in {len(test.bench.records)} cycles"
    if not test.bench.compared:
        raise AssertionError("no output was compared")
    if not repeat:
        test.bench.assert_all_outputs_compared(free={name for name, rule in rules.items() if not rule})
    if repeat or os.environ.get("COVER", "1") == "0":
        print(f"Coverage not checked, {done}")
        return
    situations = testpoints(os.environ["MODULE"])
    problems = missing(situations, coverage.counts, cases.EXCLUDED)
    coverage.finish("functional.json", {"compared": test.bench.compared, "undefined": test.bench.skipped,
                                        "test_points": problems})
    assert not problems, "\n".join(["test points:", *problems])
    print(f"Coverage {len(cases.POINTS)}/{len(cases.POINTS)} for {len(situations)} test points, {done}")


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
        asserted = rule in counts or not (unfinished or test.sva is None)
        if not asserted and not test.checker:
            print(f"No assertion for {rule} yet")
            continue
        await test.run(f"violation of {rule}", trace)
        if test.checker:
            assert test.broken == {rule}, f"the environment reports the violation of {rule} as {sorted(test.broken)}"
        if not asserted:
            if test.sva is not None:
                print(f"No assertion for {rule} yet")
            continue
        before, counts = counts, test.counters("violations")
        found = [name for name in counts if counts[name] != before[name]]
        assert found == [rule], f"the violation of {rule} was reported as {found}"
    if os.environ.get("SCOREBOARD", "1") == "0":
        return
    test.bench.assert_all_outputs_compared()
    checked = f"{test.by_hand} values derived by hand"
    if os.environ.get("COVER", "1") == "0":
        print(f"Coverage not checked, {checked}, compared {test.bench.compared} outputs in {len(test.bench.records)} cycles")
        return
    situations = testpoints(os.environ["MODULE"])
    problems = missing(situations, points, excluded) + list(problems)
    problems += [f"no violation of {rule}" for rule in dict.fromkeys(r for r, _, _ in situations.values())
                 if "_ENV_" in rule and rule not in broken]
    coverage.finish("functional.json", {"compared": test.bench.compared, "undefined": test.bench.skipped,
                                        "test_points": problems},
                    test.counters("hits") if every_assertion and test.sva is not None else None)
    assert not problems, "\n".join(["test points:", *problems])
    print(f"Coverage {len(points)}/{len(points)}, {checked}, assertions {len(test.counters('hits'))}, "
          f"compared {test.bench.compared} outputs in {len(test.bench.records)} cycles")
