"""The binary of a simulation may be used again only if nothing that went into it has changed."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sim  # noqa: E402


class Reuse(unittest.TestCase):
    ARGUMENTS = ["top_tb", ["a.sv"], {"W": "4"}, {}, False]

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source, self.out = Path(folder.name, "a.sv"), Path(folder.name, "sim")
        self.out.mkdir()
        self.source.write_text("module a; endmodule\n")
        (self.out / "top_tb").write_text("binary")
        (self.out / "Vtop__ver.d").write_text(f"{self.out}/Vtop.cpp {self.out}/Vtop.h  : {self.source} \n")
        sim.leave_stamp(self.out, self.ARGUMENTS)

    def test_same_files(self):
        (self.out / "failure.json").write_text("result of the last run")
        (self.out / "seed_7").mkdir()
        (self.out / "seed_7/run.log").write_text("result of the last run")
        self.assertTrue(sim.reusable(self.out, self.ARGUMENTS))
        self.assertEqual({path.name for path in self.out.iterdir()}, {"top_tb", "Vtop__ver.d", "stamp.json"})
        self.assertTrue(sim.reusable(self.out, self.ARGUMENTS))

    def test_changed_file(self):
        self.source.write_text("module a; wire b; endmodule\n")
        self.assertFalse(sim.reusable(self.out, self.ARGUMENTS))

    def test_missing_file(self):
        self.source.unlink()
        self.assertFalse(sim.reusable(self.out, self.ARGUMENTS))

    def test_other_arguments(self):
        for place, value in ((0, "b_tb"), (1, ["a.sv", "b.sv"]), (2, {"W": "5"}), (3, {"X": "1"}), (4, True)):
            other = json.loads(json.dumps(self.ARGUMENTS))
            other[place] = value
            self.assertFalse(sim.reusable(self.out, other))

    def test_no_stamp(self):
        (self.out / "stamp.json").unlink()
        self.assertFalse(sim.reusable(self.out, self.ARGUMENTS))


if __name__ == "__main__":
    unittest.main()
