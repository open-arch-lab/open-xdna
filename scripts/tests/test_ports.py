"""Check how port values are turned into bits and back."""

import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tb/lib/sim")]
from ports import Ports


class PortsTest(unittest.TestCase):
    def setUp(self):
        self.ports = Ports("ct_tile", "")
        self.request = self.ports.inputs["dm_e_req_i"]      # an array of structs

    def test_round_trip(self):
        rng = random.Random(1)
        for item in (*self.ports.inputs.values(), *self.ports.outputs.values()):
            value = self.ports.random(item, rng)
            bits, mask = self.ports.pack(item, value)
            self.assertEqual(self.ports.unpack(item, bits), value)
            self.assertEqual(mask, (1 << self.ports.width(item)) - 1)

    def test_element_zero_and_first_field_position(self):
        size = self.ports.width(self.ports.element(self.request))
        value = self.ports.zero(self.request)
        value[1]["req"] = 1
        fields = {f["name"]: low for f, low in self.ports.fields(self.ports.element(self.request))}
        self.assertEqual(self.ports.pack(self.request, value)[0], 1 << size + fields["req"])
        self.assertEqual(max(fields.values()), fields[next(iter(fields))])

    def test_missing_field_is_zero_and_none_is_undefined(self):
        element = self.ports.element(self.request)
        full = (1 << self.ports.width(element)) - 1
        self.assertEqual(self.ports.pack(element, {}), (0, full))
        self.assertEqual(self.ports.pack(element, None), (0, 0))
        fields = {f["name"]: (self.ports.width(f), low) for f, low in self.ports.fields(element)}
        width, low = fields["addr"]
        self.assertEqual(self.ports.pack(element, {"addr": None})[1], full & ~(((1 << width) - 1) << low))

    def test_field_that_is_valid_with_another(self):
        element = self.ports.element(self.ports.outputs["dm_e_rsp_o"])
        width, low = next((self.ports.width(f), low) for f, low in self.ports.fields(element) if f["name"] == "rtag")
        tag = ((1 << width) - 1) << low
        self.assertEqual(self.ports.expected(element, {"rvalid": 0, "rtag": 5})[1] & tag, 0)
        for valid in (1, None):
            self.assertEqual(self.ports.expected(element, {"rvalid": valid, "rtag": 5})[1] & tag, tag)

    def test_partly_known_value(self):
        element = self.ports.element(self.request)
        low = next(low for f, low in self.ports.fields(element) if f["name"] == "wdata")
        bits, mask = self.ports.pack(element, {"wdata": (0x12, 0xF0)})
        self.assertEqual((bits >> low & 0xFF, mask >> low & 0xFF), (0x12, 0xF0))

    def test_wrong_values(self):
        element = self.ports.element(self.request)
        for value, message in (({"nothing": 0}, "no field"), ({"addr": 1 << 40}, "does not fit")):
            with self.assertRaisesRegex(ValueError, message):
                self.ports.pack(element, value)
        with self.assertRaisesRegex(ValueError, "elements"):
            self.ports.pack(self.request, [])


if __name__ == "__main__":
    unittest.main()
