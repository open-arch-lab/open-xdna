"""Check what the shared test finds with the model in the place of the design."""

import contextlib
import io
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tb/lib/sim"), str(ROOT / "tb/oxd_starve/sim")]
import oxd_starve_stimulus as stimulus
import testflow
import testpoints
from oxd_starve_env import Environment
from oxd_starve_model import Model


class DryRunTest(unittest.TestCase):
    def run_part(self, trace, violations=None, environment=Environment):
        """Run one directed trace and return what is printed."""
        def directed(ports):
            return [("trace", trace(ports))]

        def nothing(*_):
            return []

        part = types.SimpleNamespace(directed=directed, sample=nothing, random_trace=nothing)
        run = testflow.run_plan(None, Model, {"force_o": "STARVE_FORCE"}, (part,), nothing,
                                violations or (lambda ports: {}), environment)
        printed = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder), contextlib.redirect_stdout(printed), \
                mock.patch.dict(os.environ, {"MODULE": "oxd_starve", "COVER": "0", "PARTS": "1", "PARAMS": ""}):
            with self.assertRaises(StopIteration):
                run.send(None)
        return printed.getvalue()

    def reset(self, ports):
        return [ports.idle(rst_n=0)]

    def test_values_by_hand(self):
        self.assertIn("17 values derived by hand", self.run_part(
            lambda ports: self.reset(ports) + stimulus.complete_wait(ports)))
        with self.assertRaisesRegex(AssertionError, "by hand STARVE_FORCE at part1 trace t=1: expected force_o=1, got 0"):
            self.run_part(lambda ports: self.reset(ports) + [(ports.idle(), {"force_o": 1})])

    def test_undefined_output(self):
        with self.assertRaisesRegex(AssertionError, "by hand"):
            self.run_part(lambda ports: [(ports.idle(), {"force_o": 0})] * 2)

    def test_broken_environment_rule(self):
        with self.assertRaisesRegex(AssertionError, "violates environment rules at part1 trace t=1: .'STARVE_ENV_SERVED'"):
            self.run_part(lambda ports: self.reset(ports) + [ports.idle(served_i=1)])

    def test_outputs_of_this_cycle(self):
        seen = []

        def trace(ports):
            yield ports.idle(rst_n=0)
            for _ in range(ports.params["LIMIT"] + 1):
                seen.append(ports.now()["force_o"])
                yield ports.idle(wait_i=1)

        self.run_part(trace)
        self.assertEqual(seen, [0] * 16 + [1])

    def test_violations(self):
        broken = {"STARVE_ENV_SERVED": lambda ports: [ports.idle(rst_n=0), ports.idle(served_i=1)]}
        self.run_part(self.reset, lambda ports: {rule: trace(ports) for rule, trace in broken.items()})
        with self.assertRaisesRegex(AssertionError, "reports the violation of STARVE_ENV_SERVED as .."):
            self.run_part(self.reset, lambda ports: {"STARVE_ENV_SERVED": self.reset(ports)})

    def run_judged(self, cycles=testflow.RANDOM_CYCLES, excluded=None, model=Model, design=None, served=0, **environment):
        """Run the short form, in which the random stimulus reaches point 1 of each rule."""
        def sample(trace, hit):
            for cycle in trace:
                hit("STARVE_FORCE_1" if cycle["out"]["force_o"] else "STARVE_FORCE_2")

        names = testpoints.testpoints("oxd_starve")
        kept = ("STARVE_FORCE_1", "STARVE_FORCE_2")
        cases = types.SimpleNamespace(
            POINTS=dict.fromkeys(kept, "x"), sample=sample, directed=lambda ports: [("reset", self.reset(ports))],
            EXCLUDED={name: "x" for name in names if name not in kept} if excluded is None else excluded,
            random_trace=lambda ports, rng: self.reset(ports) + [
                ports.idle(wait_i=rng.random() < 0.9, served_i=served) for _ in range(cycles - 1)])
        run = testflow.run_model(None, model, {"force_o": "STARVE_FORCE"}, cases, Environment, design)
        printed = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder), contextlib.redirect_stdout(printed), \
                mock.patch.dict(os.environ, {"MODULE": "oxd_starve", "PARAMS": ""} | environment):
            with self.assertRaises(StopIteration):
                run.send(None)
        return printed.getvalue()

    def test_judged_by_the_model(self):
        self.assertRegex(self.run_judged(), r"Coverage 2/2 for \d+ test points, compared \d+ outputs in 5001 cycles")
        with self.assertRaisesRegex(AssertionError, "no cover point for"):
            self.run_judged(excluded={})
        self.assertIn("Coverage not checked", self.run_judged(excluded={}, REPEAT="1"))
        with self.assertRaisesRegex(ValueError, "at least 5000"):
            self.run_judged(cycles=4999)

    def test_model_that_follows_the_design(self):
        """The force may come up to two cycles late here. The design takes one of them."""
        class Late(Model):
            def __init__(self, ports):
                super().__init__(ports)
                self.before = {}

            def comb(self, inputs):
                return {"force_o": super().comb(inputs).get("force_o") and self.before.get("force_o")}

            def step(self, inputs):
                self.before = super().comb(inputs)
                super().step(inputs)

        class Follower:
            FOLLOWS, limit = True, 2

            def __init__(self, ports):
                self.model, self.late = Model(ports), 0

            def comb(self, inputs, outputs):
                force = self.model.comb(inputs).get("force_o")
                return {"force_o": None if force and self.late < self.limit else force}

            def step(self, inputs, outputs):
                waits = self.model.comb(inputs).get("force_o") and not outputs["force_o"]
                self.late = self.late + 1 if waits else 0
                self.model.step(inputs)

        self.assertIn("Coverage 2/2", self.run_judged(model=Follower, design=Late))
        with self.assertRaisesRegex(ValueError, "needs a class Design"):
            self.run_judged(model=Follower)
        with mock.patch.object(Follower, "limit", 0), self.assertRaisesRegex(AssertionError, "expected force_o=1, got 0"):
            self.run_judged(model=Follower, design=Late)

    def test_broken_rule_comes_before_a_wrong_output(self):
        class Wrong(Model):
            def comb(self, inputs):
                return {"force_o": inputs["served_i"]}

        class Follower(Model):
            FOLLOWS = True

            def comb(self, inputs, outputs):
                return super().comb(inputs)

            def step(self, inputs, outputs):
                super().step(inputs)

        with self.assertRaisesRegex(AssertionError, "violates environment rules at random seed=1234 t=1: "
                                    ".'STARVE_ENV_SERVED'.\nIn the same cycle: scoreboard STARVE_FORCE"):
            self.run_judged(model=Follower, design=Wrong, served=1)

    def test_nothing_is_compared_after_a_broken_rule(self):
        class Undefined(Environment):
            DEFINED_AFTER = ()

        def violations(ports):
            served = [ports.idle(served_i=1)]
            return {"STARVE_ENV_SERVED": self.reset(ports) + served * 3 + self.reset(ports) + served}

        self.run_part(self.reset, violations, Undefined)


if __name__ == "__main__":
    unittest.main()
