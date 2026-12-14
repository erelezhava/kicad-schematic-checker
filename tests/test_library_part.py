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
        leads = [b for b in boxes if b[0] == "profile"]
        self.assertEqual(len(leads), 8)  # one solid per lead
        # Body and pin-1 mark are boxes (6 faces); each lead is an 8-sided profile (10 faces).
        self.assertEqual(text.count("ADVANCED_FACE"), 6 * 2 + 10 * 8)
        self.assertAlmostEqual(max(u for b in leads for u, _ in b[1]), 3.0)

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


def ipc_spec(name, **changes):
    spec = json.loads((EXAMPLES / name).read_text())
    spec["ipc"].update(changes)
    return spec


def pad_lines(files):
    mod = next(v for k, v in files.items() if k.endswith(".kicad_mod"))
    return {m.group(1): m.group(0) for m in re.finditer(r'\(pad "([^"]+)" .*', mod)}, mod


class StepAndModelPathTests(unittest.TestCase):
    def test_step_is_byte_identical_between_runs(self):
        spec = json.loads((EXAMPLES / "ipc-soic8.json").read_text())
        a, b = build(spec)[0], build(copy.deepcopy(spec))[0]
        key = "DemoDualOpAmp.3dshapes/SOIC127P600X175-8N.step"
        self.assertEqual(a[key], b[key])
        self.assertIn("'2000-01-01T00:00:00'", a[key])

    def test_source_date_epoch(self):
        from unittest import mock
        with mock.patch.dict("os.environ", {"SOURCE_DATE_EPOCH": "1767225600"}):
            text = write_step("X", [((0, 0, 0), (1, 1, 1), (0, 0, 0))])
        self.assertIn("'2026-01-01T00:00:00'", text)

    def test_model_var_for_shared_library(self):
        spec = json.loads((EXAMPLES / "ipc-soic8.json").read_text())
        files, notes, warnings = build(spec, library="AticLib", model_var="ATIC_3DMODELS")
        self.assertIn('(model "${ATIC_3DMODELS}/AticLib.3dshapes/SOIC127P600X175-8N.step"',
                      files["AticLib.pretty/SOIC127P600X175-8N.kicad_mod"])
        self.assertFalse(any("KIPRJMOD" in n for n in notes) or warnings)
        with self.assertRaisesRegex(ValueError, "not both"):
            build(spec, model_dir="x", model_var="Y")
        with self.assertRaisesRegex(ValueError, "path variable"):
            build(spec, model_var="BAD-NAME")

    def test_default_and_absolute_model_paths_are_flagged(self):
        spec = json.loads((EXAMPLES / "ipc-soic8.json").read_text())
        _, notes, _ = build(spec)
        self.assertTrue(any("--model-var" in n for n in notes))
        for path in ("/home/me/3d", "C:\\libs\\3d"):
            _, _, warnings = build(copy.deepcopy(spec), model_dir=path)
            self.assertTrue(any("absolute" in w for w in warnings), path)
        self.assertFalse(build(copy.deepcopy(spec), model_dir="${LIB}/3d")[2])

    def test_cli_model_var(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "o"
            with redirect_stdout(io.StringIO()):
                rc = cli.main(["generate-part", str(EXAMPLES / "ipc-r0603.json"), "--output", str(out),
                               "--model-var", "MY3D"])
            self.assertEqual(rc, 0)
            self.assertIn("${MY3D}/R_0603_IPC.3dshapes/", (out / "R_0603_IPC.pretty/RESC1608X55N.kicad_mod").read_text())


class TabPackageTests(unittest.TestCase):
    def test_sot223_tab_lead(self):
        files, _, warnings = build(ipc_spec("ipc-sot223.json"))
        pads, mod = pad_lines(files)
        self.assertEqual(sorted(pads), ["1", "2", "3", "4"])
        self.assertIn("(at -3.0125 -2.3) (size 1.975 0.95)", pads["1"])
        # Same span and foot as the leads, width from the tab tolerance: 2.9..3.18 -> X 3.25.
        self.assertIn("(at 3.0125 0) (size 1.975 3.25)", pads["4"])
        self.assertIn("F.Paste", pads["4"])
        self.assertIn('(footprint "SOT230P700X180-4N"', mod)
        self.assertEqual(warnings, [])

    def test_sot223_tab_pin2_shares_number(self):
        spec = ipc_spec("ipc-sot223.json", tab={"style": "gullwing", "number": "2", "width_mm": [2.9, 3.18]})
        spec["pins"] = [p for p in spec["pins"] if p["number"] != "4"]
        _, notes, _ = build(spec)
        self.assertTrue(any("share number 2" in n for n in notes))

    def test_dpak_flat_lug(self):
        files, notes, warnings = build(ipc_spec("ipc-dpak.json"))
        pads, mod = pad_lines(files)
        self.assertEqual(sorted(pads), ["1", "2", "3"])
        self.assertIn("(at -4.1375 -2.29) (size 2.825 0.95)", pads["1"])
        # Z/2 = 5.55 at the tab end; inner edge G/2 = -1.025 (past the centre, under the body).
        self.assertIn("(at 2.2625 0) (size 6.575 5.55)", pads["2"])
        self.assertNotIn("F.Paste", pads["2"])
        self.assertEqual(mod.count('(layers "F.Paste")'), 4)
        self.assertIn("paste coverage 70%", files["review.md"])
        self.assertTrue(any("manufacturer's recommended" in w for w in warnings))
        # Body sits towards the tab: centre 9.905/2 - 1.08 - 6.095/2 = 0.825.
        self.assertIn("(end 3.8725 -3.27)", mod)
        self.assertIn('(footprint "TO229P991X238-3N"', mod)

    def test_tab_model_is_on_its_land(self):
        for name in ("ipc-sot223.json", "ipc-dpak.json"):
            with self.subTest(name):
                land = calculate(json.loads((EXAMPLES / name).read_text())["ipc"], "U")
                boxes = package_boxes(land)
                tab = next(p for p in land.pads if p.side == "right")
                extents = []
                for b in boxes:
                    if b[0] == "profile":
                        if b[2] == (1, 0):
                            extents.append(max(u for u, _ in b[1]))
                    elif b[0] != "prism":
                        extents.append(max(b[0][0], b[1][0]))
                self.assertLessEqual(max(extents), tab.x + tab.w / 2)
                self.assertGreater(max(extents), tab.x)

    def test_tab_errors(self):
        for change, message in (({"pins_top_bottom": 2, "lead_span_y_mm": 7}, "pins_top_bottom must be 0"),
                                ({"tab": {"style": "bent", "number": "4", "width_mm": 3}}, "style"),
                                ({"tab": {"style": "gullwing", "number": 4, "width_mm": 3}}, "pad number as text"),
                                ({"tab": {"style": "flat_lug", "number": "4", "width_mm": 3, "length_mm": 1,
                                          "projection_mm": 2}}, "projection_mm < length_mm")):
            with self.subTest(message):
                with self.assertRaisesRegex(ValueError, message):
                    calculate(ipc_spec("ipc-sot223.json", **change)["ipc"], "U")


class ThroughHoleTests(unittest.TestCase):
    def test_header_hole_pad_and_origin(self):
        files, _, warnings = build(ipc_spec("ipc-header2x5.json"))
        pads, mod = pad_lines(files)
        # 0.64 mm square post: diagonal 0.905 + 0.20 = 1.105 -> 1.15 hole; + 0.1 + 0.5 = 1.75 land (level B).
        self.assertIn('(pad "1" thru_hole rect (at 0 0) (size 1.75 1.75) (drill 1.15) (layers "*.Cu" "*.Mask"))', mod)
        self.assertIn("(at 2.54 0)", pads["2"])
        self.assertIn("(at 0 2.54)", pads["3"])
        self.assertIn("thru_hole circle", pads["10"])
        self.assertIn("(attr through_hole)", mod)
        self.assertEqual(warnings, [])

    def test_dip_counter_clockwise(self):
        files, _, _ = build(ipc_spec("ipc-dip8.json"))
        pads, _ = pad_lines(files)
        self.assertIn("(at 0 7.62)", pads["4"])
        self.assertIn("(at 7.62 7.62)", pads["5"])
        self.assertIn("(at 7.62 0)", pads["8"])
        self.assertIn("(drill 0.9)", pads["1"])

    def test_levels(self):
        holes = {}
        for density in "LNM":
            land = calculate(ipc_spec("ipc-axial-r.json", density=density)["ipc"], "R")
            holes[density] = (land.pads[0].drill, land.pads[0].w)
        # 0.65 mm lead: C +0.15, B +0.20, A +0.25 hole; land + 0.1 + 0.4 / 0.5 / 0.6.
        self.assertEqual(holes, {"L": (0.8, 1.3), "N": (0.85, 1.45), "M": (0.9, 1.6)})

    def test_fine_pitch_reduces_pad_and_warns(self):
        ipc = ipc_spec("ipc-header2x5.json", pitch_mm=1.27, lead_width_mm=0.4, lead_thickness_mm=0.4,
                       body_x_mm=2.54, body_y_mm=6.35)["ipc"]
        land = calculate(ipc, "J")
        self.assertEqual((land.pads[0].drill, land.pads[0].w), (0.8, 1.0))
        self.assertTrue(any("reduced" in n for n in land.notes))
        self.assertTrue(any("Annular ring 0.100" in w for w in land.warnings))

    def test_overrides_and_errors(self):
        land = calculate(ipc_spec("ipc-header2x5.json", hole_diameter_mm=1.0, pad_diameter_mm=1.7)["ipc"], "J")
        self.assertEqual((land.pads[0].drill, land.pads[0].w), (1.0, 1.7))
        for change, message in (({"numbering": "counter_clockwise", "columns": 3}, "columns = 2"),
                                ({"lead_diameter_mm": 0.6}, "lead_diameter_mm .round leads. or"),
                                ({"hole_diameter_mm": 0.5}, "more than the maximum lead"),
                                ({"omit_positions": list(range(1, 11))}, "every pin")):
            with self.subTest(message):
                with self.assertRaisesRegex(ValueError, message):
                    calculate(ipc_spec("ipc-header2x5.json", **change)["ipc"], "J")

    def test_step_leads_on_holes_and_below_board(self):
        spec = ipc_spec("ipc-dip8.json")
        files, _, _ = build(spec)
        step = files["DemoOpAmpDip.3dshapes/DIP762X254P_2X4-8N.step"]
        defined = set(re.findall(r"^#(\d+)=", step, re.M))
        self.assertLessEqual(set(re.findall(r"#(\d+)", step)), defined)
        # Pin 1 is the origin: its lead spans x 0 +- 0.23, y 0 +- 0.125 (STEP Y up) and reaches 3.3 mm below the board.
        self.assertIn("CARTESIAN_POINT('',(-0.23,-0.125,-3.3))", step)
