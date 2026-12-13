import copy
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from kicad_checker import cli
from kicad_checker.ipc7351 import calculate
from kicad_checker.library_part import build, generate
from kicad_checker.step_model import package_boxes, write_step

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/library"
DEMO = EXAMPLES / "demo.json"


def balanced(text):
    depth = 0
    for ch in re.sub(r'"(?:\\.|[^"\\])*"', '""', text):
        depth += (ch == "(") - (ch == ")")
        if depth < 0:
            return False
    return depth == 0


class LibraryPartTests(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads(DEMO.read_text())

    def test_pair_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "new"
            with redirect_stdout(io.StringIO()):
                generate(DEMO, out)
            self.assertIn('"DemoSensor:DemoSensor"', (out / "DemoSensor.kicad_sym").read_text())
            self.assertIn('(pad "1" smd rect (at -1.5 -0.5)', (out / "DemoSensor.pretty/DemoSensor.kicad_mod").read_text())
            self.assertEqual(json.loads((out / "source-spec.json").read_text()), self.spec)
            self.assertIn("Before release", (out / "review.md").read_text())
            with self.assertRaises(FileExistsError):
                generate(DEMO, out)

    def test_mismatched_number(self):
        self.spec["pads"][0]["number"] = "5"
        with self.assertRaisesRegex(ValueError, "mismatch"):
            build(self.spec)

    def test_duplicate_pin(self):
        self.spec["pins"].append(self.spec["pins"][0])
        with self.assertRaisesRegex(ValueError, "Duplicate pin"):
            build(self.spec)

    def test_touching_rectangles(self):
        self.spec["pads"][1]["center_mm"] = [-1.5, 0]
        with self.assertRaisesRegex(ValueError, "Touching"):
            build(self.spec)

    def test_unsupported_pad_features(self):
        self.spec["pads"][0]["drill"] = 0.3
        with self.assertRaisesRegex(ValueError, "fields"):
            build(self.spec)

    def test_reject_bottom_view(self):
        self.spec["view"] = "package_bottom"
        with self.assertRaisesRegex(ValueError, "board_top"):
            build(self.spec)

    def test_manual_part_gets_courtyard_silk_and_optional_model(self):
        files, _, _ = build(self.spec)
        fp = files["DemoSensor.pretty/DemoSensor.kicad_mod"]
        self.assertIn('(layer "F.CrtYd")', fp)
        self.assertIn('(layer "F.SilkS")', fp)
        self.assertNotIn("(model", fp)
        self.spec["height_mm"] = 1.0
        files, _, _ = build(self.spec)
        self.assertIn("DemoSensor.3dshapes/DemoSensor.step", files)
        self.assertIn('(model "${KIPRJMOD}/DemoSensor.3dshapes/DemoSensor.step"', files["DemoSensor.pretty/DemoSensor.kicad_mod"])


def pads_of(ipc, ref="U"):
    land = calculate(ipc, ref)
    return land, {p.number: (p.x, p.y, p.w, p.h) for p in land.pads if p.kind != "paste"}


# Package dimensions from the KiCad footprint generator data files; expected pads from KiCad 9.0 libraries.
SOIC8 = {"family": "gullwing", "pitch_mm": 1.27, "pins_left_right": 4, "body_x_mm": [3.8, 4.0], "body_y_mm": [4.8, 5.0],
         "height_mm": [1.35, 1.75], "lead_span_x_mm": [5.8, 6.2], "terminal_length_mm": [0.4, 1.27],
         "terminal_width_mm": [0.31, 0.51]}
QFN20 = {"family": "no_lead", "pitch_mm": 0.5, "pins_left_right": 5, "pins_top_bottom": 5, "body_x_mm": 4, "body_y_mm": 4,
         "height_mm": [0.8, 1.0], "terminal_length_mm": [0.3, 0.5], "terminal_width_mm": [0.18, 0.3],
         "exposed_pad": {"number": "21", "size_mm": [2.5, 2.5]}}


class IpcCalculationTests(unittest.TestCase):
    def test_soic8_matches_kicad_library(self):
        land, pads = pads_of(SOIC8)
        self.assertEqual(land.name, "SOIC127P600X175-8N")
        self.assertEqual(pads["1"], (-2.475, -1.905, 1.95, 0.6))
        self.assertEqual(pads["5"], (2.475, 1.905, 1.95, 0.6))
        self.assertEqual(pads["8"], (2.475, -1.905, 1.95, 0.6))
        self.assertEqual(land.courtyard, 0.25)

    def test_qfn20_matches_kicad_library(self):
        land, pads = pads_of(QFN20)
        self.assertEqual(land.name, "QFN50P400X400X100-21N")
        self.assertEqual(pads["1"], (-1.9375, -1.0, 0.825, 0.25))
        self.assertEqual(pads["6"], (-1.0, 1.9375, 0.25, 0.825))
        self.assertEqual(pads["20"], (-1.0, -1.9375, 0.25, 0.825))
        self.assertEqual(pads["21"], (0, 0, 2.5, 2.5))
        paste = [p for p in land.pads if p.kind == "paste"]
        self.assertEqual(len(paste), 4)
        self.assertAlmostEqual(sum(p.w * p.h for p in paste) / 6.25, 0.6, places=2)

    def test_lqfp48_matches_kicad_library(self):
        ipc = {"family": "gullwing", "pitch_mm": 0.5, "pins_left_right": 12, "pins_top_bottom": 12, "body_x_mm": 7,
               "body_y_mm": 7, "height_mm": 1.6, "lead_span_x_mm": 9, "lead_span_y_mm": 9,
               "terminal_length_mm": [0.45, 0.75], "terminal_width_mm": [0.17, 0.27]}
        land, pads = pads_of(ipc)
        self.assertEqual(land.name, "QFP50P900X900X160-48N")
        self.assertEqual(pads["1"], (-4.1625, -2.75, 1.475, 0.3))
        self.assertEqual(pads["13"], (-2.75, 4.1625, 0.3, 1.475))
        self.assertEqual(pads["25"], (4.1625, 2.75, 1.475, 0.3))

    def test_sot23_5_omitted_position_matches_kicad_library(self):
        ipc = {"family": "gullwing", "pitch_mm": 0.95, "pins_left_right": 3, "omit_positions": [5], "body_x_mm": 1.6,
               "body_y_mm": 2.9, "height_mm": [0.9, 1.45], "lead_span_x_mm": 2.8, "terminal_length_mm": [0.3, 0.6],
               "terminal_width_mm": [0.3, 0.5]}
        land, pads = pads_of(ipc)
        self.assertEqual(land.name, "SOT95P280X145-5N")
        self.assertEqual(pads["4"], (1.1375, 0.95, 1.325, 0.6))
        self.assertEqual(pads["5"], (1.1375, -0.95, 1.325, 0.6))
        ipc["keep_position_numbers"] = True
        _, pads = pads_of(ipc)
        self.assertEqual(sorted(pads), ["1", "2", "3", "4", "6"])

    def test_tssop20_land_length_matches_kicad_library(self):
        ipc = {"family": "gullwing", "pitch_mm": 0.65, "pins_left_right": 10, "body_x_mm": [4.3, 4.5],
               "body_y_mm": [6.4, 6.6], "height_mm": 1.2, "lead_span_x_mm": 6.4, "terminal_length_mm": [0.45, 0.75],
               "terminal_width_mm": [0.17, 0.3]}
        land, pads = pads_of(ipc)
        self.assertEqual(land.name, "SOP65P640X120-20N")
        self.assertEqual(pads["1"][:3], (-2.8625, -2.925, 1.475))

    def test_chip_sizes_match_kicad_library(self):
        cases = [({"body_x_mm": [1.0, 1.1], "body_y_mm": [0.48, 0.6], "height_mm": 0.4, "terminal_length_mm": [0.1, 0.3]},
                  "R", "RESC1005X40N", (-0.51, 0, 0.54, 0.64)),
                 ({"body_x_mm": [1.5, 1.7], "body_y_mm": [0.7, 0.95], "height_mm": 0.55, "terminal_length_mm": [0.15, 0.4]},
                  "R", "RESC1608X55N", (-0.825, 0, 0.8, 0.95)),
                 ({"body_x_mm": [1.8, 2.2], "body_y_mm": [1.05, 1.45], "height_mm": 1.45, "terminal_length_mm": [0.25, 0.55]},
                  "C", "CAPC2012X145N", (-0.95, 0, 1.0, 1.45))]
        for dims, ref, name, pad1 in cases:
            land, pads = pads_of({"family": "chip", **dims}, ref)
            self.assertEqual(land.name, name)
            self.assertEqual(pads["1"], pad1)

    def test_density_levels_order_land_size(self):
        z = {}
        for d in "LNM":
            _, pads = pads_of({**SOIC8, "density": d})
            z[d] = abs(pads["1"][0]) + pads["1"][2] / 2
        self.assertLess(z["L"], z["N"])
        self.assertLess(z["N"], z["M"])

    def test_exposed_pad_clearance_pushes_inner_edge_out(self):
        ipc = copy.deepcopy(QFN20)
        ipc["exposed_pad"]["size_mm"] = [2.9, 2.9]
        land, pads = pads_of(ipc)
        inner = abs(pads["1"][0]) - pads["1"][2] / 2
        self.assertGreaterEqual(round(inner - 1.45, 6), 0.2)
        self.assertTrue(any("clearance" in n for n in land.notes))

    def test_corner_collision_and_bad_input_rejected(self):
        bad = {**QFN20, "terminal_width_mm": [0.45, 0.48]}
        bad.pop("exposed_pad")
        with self.assertRaisesRegex(ValueError, "Touching"):
            build(self.part(bad))
        for change, message in [({"body_x_mm": [4.1, 3.9]}, "min <= nominal <= max"),
                                ({"family": "lga"}, "family"),
                                ({"lead_pitch": 0.5}, "unknown"),
                                ({"omit_positions": [99]}, "omit_positions")]:
            with self.assertRaisesRegex(ValueError, message):
                calculate({**QFN20, **change}, "U")
        qfp = {**SOIC8, "pins_top_bottom": 4}
        with self.assertRaisesRegex(ValueError, "lead_span_y_mm"):
            calculate(qfp, "U")

    @staticmethod
    def part(ipc, pins=None):
        spec = {"id": "Part", "manufacturer": "Fictional", "mpn": "P-1", "reference": "U", "package": "test",
                "land_source": "test drawing", "view": "board_top", "ipc": ipc}
        if pins is not None:
            spec.update(pins=pins, pin_source="test table")
        return spec


class IpcPartOutputTests(unittest.TestCase):
    def test_examples_build_with_matching_pins(self):
        for path in sorted(EXAMPLES.glob("*.json")):
            with self.subTest(path.name):
                spec = json.loads(path.read_text())
                files, _, _ = build(spec)
                for rel, text in files.items():
                    if rel.endswith((".kicad_mod", ".kicad_sym")):
                        self.assertTrue(balanced(text), rel)

    def test_files_library_name_and_model_path(self):
        spec = json.loads((EXAMPLES / "ipc-soic8.json").read_text())
        files, _, _ = build(spec, library="MyProject", model_dir="${MYLIB}/3d")
        self.assertEqual(sorted(files), ["MyProject.3dshapes/SOIC127P600X175-8N.step", "MyProject.kicad_sym",
                                         "MyProject.pretty/SOIC127P600X175-8N.kicad_mod", "review.md", "source-spec.json"])
        self.assertIn('"MyProject:SOIC127P600X175-8N"', files["MyProject.kicad_sym"])
        self.assertIn('(model "${MYLIB}/3d/SOIC127P600X175-8N.step"', files["MyProject.pretty/SOIC127P600X175-8N.kicad_mod"])
        self.assertIn("| X (left/right rows) | 5.8 .. 6.2 | 0.4 .. 1.27 | 0.31 .. 0.51 |", files["review.md"])

    def test_symbol_places_top_and_bottom_pins(self):
        spec = json.loads((EXAMPLES / "ipc-soic8.json").read_text())
        sym = build(spec)[0]["DemoDualOpAmp.kicad_sym"]
        self.assertRegex(sym, r'\(pin power_in line \(at 0 [\d.]+ 270\).*"V\+"')
        self.assertRegex(sym, r'\(pin power_in line \(at 0 -[\d.]+ 90\).*"V-"')

    def test_two_terminal_part_without_pins_has_no_symbol(self):
        spec = json.loads((EXAMPLES / "ipc-r0603.json").read_text())
        files, _, _ = build(spec)
        self.assertFalse(any(k.endswith(".kicad_sym") for k in files))
        self.assertIn("R_0603_IPC.pretty/RESC1608X55N.kicad_mod", files)

    def test_pin_pad_mismatch_includes_exposed_pad(self):
        spec = json.loads((EXAMPLES / "ipc-qfn20.json").read_text())
        spec["pins"] = [p for p in spec["pins"] if p["number"] != "21"]
        with self.assertRaisesRegex(ValueError, r"pads only \['21'\]"):
            build(spec)

    def test_step_references_resolve_and_solid_count(self):
        land = calculate(SOIC8, "U")
        boxes = package_boxes(land)
        text = write_step("SOIC", boxes)
        self.assertTrue(text.startswith("ISO-10303-21;"))
        defined = set(re.findall(r"^#(\d+)=", text, re.M))
        used = set(re.findall(r"#(\d+)", text))
        self.assertLessEqual(used, defined)
        self.assertEqual(text.count("MANIFOLD_SOLID_BREP"), len(boxes))
        self.assertEqual(text.count("ADVANCED_FACE"), 6 * len(boxes))
        tips = max(max(lo[0], hi[0]) for lo, hi, _ in boxes)
        self.assertAlmostEqual(tips, 3.0)

    def test_close_copper_warning(self):
        ipc = {**QFN20, "pitch_mm": 0.4, "terminal_width_mm": [0.26, 0.3]}
        ipc.pop("exposed_pad")
        _, _, warnings = build(IpcCalculationTests.part(ipc))
        self.assertTrue(any("copper gap" in w for w in warnings))

    def test_cli_generate_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "part"
            with redirect_stdout(io.StringIO()) as stdout:
                code = cli.main(["generate-part", str(EXAMPLES / "ipc-qfn20.json"), "--output", str(out), "--library", "Lib"])
            self.assertEqual(code, 0)
            self.assertIn("Draft library part written", stdout.getvalue())
            self.assertTrue((out / "Lib.pretty/QFN50P400X400X100-21N.kicad_mod").exists())
            self.assertTrue((out / "Lib.3dshapes/QFN50P400X400X100-21N.step").exists())


# NXP FCPBGA-780 (98ASA00854D) as defined in the KiCad generator; pads from the KiCad 9.0 library.
BGA780 = {"family": "bga", "pitch_mm": 0.8, "columns": 28, "rows": 28, "body_x_mm": 23, "body_y_mm": 23,
          "height_mm": 2.46, "ball_diameter_mm": 0.45, "omit_balls": ["A1", "A28", "AH1", "AH28"]}


class BgaTests(unittest.TestCase):
    def test_fcpbga780_matches_kicad_library(self):
        land, pads = pads_of(BGA780)
        self.assertEqual(land.name, "BGA780C80P28X28_2300X2300X246N")
        self.assertEqual(len(pads), 780)
        self.assertEqual(pads["A2"], (-10.0, -10.8, 0.36, 0.36))
        self.assertEqual(pads["AH27"], (10.0, 10.8, 0.36, 0.36))
        self.assertNotIn("A1", pads)
        self.assertEqual(land.courtyard, 1.0)

    def test_row_names_skip_jedec_letters(self):
        _, pads = pads_of({**BGA780, "omit_balls": []})
        rows = sorted({re.match(r"[A-Z]+", n).group() for n in pads}, key=lambda r: (len(r), r))
        self.assertEqual(rows[:20], list("ABCDEFGHJKLMNPRTUVWY"))
        self.assertEqual(rows[20:], ["AA", "AB", "AC", "AD", "AE", "AF", "AG", "AH"])

    def test_density_ball_type_and_manufacturer_pad(self):
        sizes = {d: pads_of({**BGA780, "density": d})[1]["A2"][2] for d in "LNM"}
        self.assertEqual(sizes, {"L": 0.34, "N": 0.36, "M": 0.38})
        self.assertEqual(pads_of({**BGA780, "ball_type": "non_collapsible"})[1]["A2"][2], 0.5)
        land, pads = pads_of({**BGA780, "pad_diameter_mm": 0.4})
        self.assertEqual(pads["A2"][2], 0.4)
        self.assertTrue(land.notes)

    def test_omit_ranges_and_bad_names(self):
        land, pads = pads_of({**BGA780, "rows": 8, "columns": 8, "body_x_mm": 7, "body_y_mm": 7,
                              "omit_balls": ["D4:E5", "H8"]})
        self.assertEqual(len(pads), 59)
        self.assertNotIn("E4", pads)
        self.assertTrue(land.name.startswith("BGA59C80P8X8_"))
        for omit in (["I1"], ["A29"], ["J1"]):
            with self.assertRaisesRegex(ValueError, "omit_balls"):
                calculate({**BGA780, "rows": 8, "columns": 8, "body_x_mm": 7, "body_y_mm": 7, "omit_balls": omit}, "U")
        with self.assertRaisesRegex(ValueError, "does not fit"):
            calculate({**BGA780, "body_x_mm": 20}, "U")

    def test_bga_footprint_symbol_and_model(self):
        spec = json.loads((EXAMPLES / "ipc-bga60.json").read_text())
        files, _, _ = build(spec)
        fp = files["DemoBgaFpga.pretty/BGA60C80P8X8_700X700X140N.kicad_mod"]
        self.assertIn('(pad "A1" smd circle (at -2.8 -2.8) (size 0.32 0.32) (property pad_prop_bga)', fp)
        marker = re.search(r'\(fp_poly \(pts \(xy ([-\d.]+) ([-\d.]+)\)', fp)
        self.assertLess(float(marker.group(1)), -3.5)  # outside the 7 mm body, at the A1 corner
        self.assertLess(float(marker.group(2)), -3.5)
        sym = files["DemoBgaFpga.kicad_sym"]
        self.assertIn('(symbol "DemoBgaFpga_1_1"', sym)
        self.assertIn('(symbol "DemoBgaFpga_2_1"', sym)
        step = files["DemoBgaFpga.3dshapes/BGA60C80P8X8_700X700X140N.step"]
        self.assertEqual(step.count("MANIFOLD_SOLID_BREP"), 62)  # body, 60 balls, pin-1 mark
        self.assertEqual(step.count("ADVANCED_FACE"), 2 * 6 + 60 * 10)
        self.assertIn("IPC-7352 ball land", files["review.md"])

    def test_symbol_units_must_be_contiguous(self):
        spec = json.loads((EXAMPLES / "ipc-bga60.json").read_text())
        for p in spec["pins"]:
            if p["unit"] == 2:
                p["unit"] = 3
        with self.assertRaisesRegex(ValueError, "units"):
            build(spec)


if __name__ == "__main__":
    unittest.main()
