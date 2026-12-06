import json
import tempfile
import unittest
from pathlib import Path

from kicad_checker.library_part import generate, render

DEMO = Path(__file__).resolve().parents[1] / "examples/library/demo.json"


class LibraryPartTests(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads(DEMO.read_text())

    def test_pair_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "new"
            generate(DEMO, out)
            self.assertIn('"DemoSensor:DemoSensor"', (out / "DemoSensor.kicad_sym").read_text())
            self.assertIn('(pad "1" smd rect (at -1.5 -0.5)', (out / "DemoSensor.pretty/DemoSensor.kicad_mod").read_text())
            self.assertEqual(json.loads((out / "source-spec.json").read_text()), self.spec)
            with self.assertRaises(FileExistsError):
                generate(DEMO, out)

    def test_mismatched_number(self):
        self.spec["pads"][0]["number"] = "5"
        with self.assertRaisesRegex(ValueError, "mismatch"):
            render(self.spec)

    def test_duplicate_pin(self):
        self.spec["pins"].append(self.spec["pins"][0])
        with self.assertRaisesRegex(ValueError, "Duplicate pin"):
            render(self.spec)

    def test_touching_rectangles(self):
        self.spec["pads"][1]["center_mm"] = [-1.5, 0]
        with self.assertRaisesRegex(ValueError, "Touching"):
            render(self.spec)

    def test_unsupported_pad_features(self):
        self.spec["pads"][0]["drill"] = 0.3
        with self.assertRaisesRegex(ValueError, "fields"):
            render(self.spec)

    def test_reject_bottom_view(self):
        self.spec["view"] = "package_bottom"
        with self.assertRaisesRegex(ValueError, "board_top"):
            render(self.spec)
