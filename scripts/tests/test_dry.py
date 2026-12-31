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

    def test_nothing_is_compared_after_a_broken_rule(self):
        class Undefined(Environment):
            DEFINED_AFTER = ()

        def violations(ports):
            served = [ports.idle(served_i=1)]
            return {"STARVE_ENV_SERVED": self.reset(ports) + served * 3 + self.reset(ports) + served}

        self.run_part(self.reset, violations, Undefined)


if __name__ == "__main__":
    unittest.main()
