"""Check what a verification environment takes from the spec."""

import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tb/lib/sim")]
import testpoints
from ports import Ports

SPEC = """## 7. Other
| `DEMO_A` | not in the section | x |
## 8. 验证对应表
共同约定中的 [`CFG_` 规则](x)也在本模块上检查。
| 规则 | 检查方式 | 必须覆盖的情形 |
|---|---|---|
| `DEMO_ENV_B` | 激励约束 | first；second |
| `DEMO_C` | 综合检查 | timing |
"""


class TestPoints(unittest.TestCase):
    def test_table(self):
        intro, rows = testpoints.tables(SPEC)
        self.assertIn("[`CFG_` 规则]", intro)
        self.assertEqual(testpoints.situations(rows, ("",)), {
            "DEMO_ENV_B_1": ("DEMO_ENV_B", "激励约束", "first"),
            "DEMO_ENV_B_2": ("DEMO_ENV_B", "激励约束", "second")})

    def test_every_spec_has_points(self):
        for path in (ROOT / "docs/spec").glob("*/yaml/*.yaml"):
            if path.stem not in ("types", "common"):
                with self.subTest(path.stem):
                    self.assertTrue(testpoints.testpoints(path.stem))

    def test_missing(self):
        points = {"X_1": ("X", "断言", "a"), "X_2": ("X", "断言", "b"), "X_3": ("X", "断言", "c")}
        self.assertEqual(testpoints.missing(points, ["X_1_HIGH", "X_2"], {"X_3": "no such state"}), [])
        self.assertEqual(len(testpoints.missing(points, ["X_1", "X_10"], {"X_1": "why", "X_3": " "})), 3)


class PortTest(unittest.TestCase):
    def setUp(self):
        self.ports = Ports("ct_casc_if", params="")

    def test_pack(self):
        item = self.ports.outputs["vwr_o"]
        value = {"we": 1, "stg": 7, "sel": {"file": 2, "idx": 5, "mask": 3}, "data": 9}
        bits = 1 << 1039 | 7 << 1034 | (2 << 8 | 5 << 4 | 3) << 1024 | 9
        self.assertEqual(self.ports.pack(item, value), (bits, (1 << 1040) - 1))
        self.assertEqual(self.ports.unpack(item, bits), value | {"byp": 0})
        with self.assertRaises(ValueError):
            self.ports.pack(item, {"wen": 1})

    def test_undefined_parts(self):
        item = self.ports.outputs["vwr_o"]
        self.assertEqual(self.ports.expected(item, None), (0, 0))
        # The other fields are valid only with we.
        self.assertEqual(self.ports.expected(item, {"we": 0, "stg": 7})[1], 1 << 1039)
        self.assertEqual(self.ports.expected(item, {"we": 1, "data": None})[1], ((1 << 16) - 1) << 1024)

    def test_arrays(self):
        ports = Ports("ct_csr", params="")
        item = ports.inputs["wr_i"]
        value = ports.random(item, random.Random(3))
        self.assertEqual(len(value), 2)
        self.assertEqual(ports.unpack(item, ports.pack(item, value)[0]), value)

    def test_inputs(self):
        self.assertEqual(self.ports.resets, ["rst_n", "tile_rst_n"])
        self.assertNotIn("clk", self.ports.inputs)
        self.assertEqual(self.ports.idle(mcd_i=1)["mcd_i"], 1)
        with self.assertRaises(ValueError):
            self.ports.idle(mcd=1)


if __name__ == "__main__":
    unittest.main()
