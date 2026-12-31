"""Tests of the path check from inputs to registered outputs."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_reg_out import bit_checker


def net(output):
    """Inputs a (bit 2) and s (3), register bit 4, output bit 5 driven by one gate."""
    gate, sources = output
    pins = dict(zip("ABS", sources), Y=[5])
    return {"ports": {"a": {"direction": "input", "bits": [2]}, "s": {"direction": "input", "bits": [3]},
                      "y": {"direction": "output", "bits": [5]}},
            "cells": {"r": {"type": "$_DFF_P_", "connections": {"D": [2], "Q": [4]}, "port_directions": {"D": "input", "Q": "output"}},
                      "g": {"type": gate, "connections": {k: v for k, v in pins.items()},
                            "port_directions": {k: "output" if k == "Y" else "input" for k in pins}}}}


class StaticInputs(unittest.TestCase):
    def test_static_input_may_reach_a_function_of_registers(self):
        self.assertIsNone(bit_checker(net(("$_AND_", ([3], [4]))), static={"s"})(5, False))

    def test_static_input_may_not_reach_a_plain_register_output(self):
        with self.assertRaisesRegex(ValueError, "static input s"):
            bit_checker(net(("$_BUF_", ([3],))), static={"s"})(5, True)

    def test_other_inputs_stay_forbidden(self):
        with self.assertRaisesRegex(ValueError, "path from input a"):
            bit_checker(net(("$_AND_", ([2], [4]))), static={"s"})(5, False)
        with self.assertRaisesRegex(ValueError, "path from input s"):
            bit_checker(net(("$_AND_", ([3], [4]))))(5, False)


if __name__ == "__main__":
    unittest.main()
