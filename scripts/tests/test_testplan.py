"""Check what scripts/testplan.py accepts and how it shares the points out."""

import copy
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import testplan
import yaml

SITUATIONS = {"X_ENV_A_1": ("X_ENV_A", "激励约束", "a"), "X_B_1": ("X_B", "断言", "b"),
              "X_B_2": ("X_B", "断言", "c"), "X_C_1": ("X_C", "参考模型", "d")}


def point(bug=None, cost=1):
    return {"when": "w", "expect": "e", "cost": cost} | ({"bug": bug} if bug else {})


def plan():
    """Every kind of bug has a point for X_B and a reason for X_C."""
    points = {f"X_B_{1 + i % 2}_{i}": point(kind, 1 + i % 3) for i, kind in enumerate(testplan.KINDS)}
    none = {kind: {"X_C": "why"} for kind in testplan.KINDS if kind != "idle"}
    return {"points": points | {"X_ENV_A_1": point(), "X_C_1": point("idle")}, "none": none, "excluded": {}}


class Problems(unittest.TestCase):
    def reported(self, change):
        broken = copy.deepcopy(plan())
        change(broken)
        return "\n".join(testplan.problems(broken, SITUATIONS))

    def test_complete(self):
        self.assertEqual(testplan.problems(plan(), SITUATIONS), [])

    def test_missing(self):
        self.assertIn("X_B: no point for reset", self.reported(lambda p: p["points"].pop(
            next(n for n, v in p["points"].items() if v.get("bug") == "reset"))))
        self.assertIn("X_C: no point for hold", self.reported(lambda p: p["none"].pop("hold")))
        self.assertIn("no cover point for X_ENV_A_1", self.reported(lambda p: p["points"].pop("X_ENV_A_1")))

    def test_contradiction(self):
        self.assertIn("X_B: has a point for fair and a reason", self.reported(lambda p: p["none"].update(fair="why")))

    def test_fields(self):
        self.assertIn("does not start with", self.reported(lambda p: p["points"].update(X_D_1=point("once"))))
        self.assertIn("expect is empty", self.reported(lambda p: p["points"]["X_C_1"].update(expect=" ")))
        self.assertIn("cost must be", self.reported(lambda p: p["points"]["X_C_1"].update(cost=4)))
        self.assertIn("unknown kind of bug luck", self.reported(lambda p: p["points"]["X_C_1"].update(bug="luck")))
        self.assertIn("unknown rule X_Z", self.reported(lambda p: p["none"]["hold"].update(X_Z="why")))

    def test_names_written_twice(self):
        with self.assertRaises(ValueError):
            yaml.load("points: {X_1: 1, X_1: 2}", testplan.Loader)


class Split(unittest.TestCase):
    def test_even(self):
        points = plan()["points"]
        load = testplan.split(points, SITUATIONS)
        self.assertLessEqual(abs(load[1] - load[2]), 1)
        for part in (1, 2):
            self.assertEqual(sum(p["cost"] for p in points.values() if p["part"] == part), load[part])

    def test_only_new_points(self):
        points = plan()["points"]
        points["X_C_1"]["part"] = 0
        testplan.split(points, SITUATIONS)
        self.assertEqual(points["X_C_1"]["part"], 0)
        self.assertEqual({p["part"] for n, p in points.items() if n != "X_C_1"}, {1, 2})


class Save(unittest.TestCase):
    def test_comments_at_the_start(self):
        with TemporaryDirectory() as folder:
            path = Path(folder, "plan.yaml")
            path.write_text("# t is the first request\n\npoints: {}\n# lost\n")
            testplan.save(path, plan())
            self.assertTrue(path.read_text().startswith("# t is the first request\n\npoints:\n"))
            self.assertEqual(yaml.load(path.read_text(), testplan.Loader)["points"], plan()["points"])


if __name__ == "__main__":
    unittest.main()
