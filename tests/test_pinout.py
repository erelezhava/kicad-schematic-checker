import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from kicad_checker import cli, library_part, pinout

XILINX = """--  Fictional test file, layout of a 7-series package file
Device/Package xc7test4pkg  01/01/2026 00:00:00

Pin   Pin Name                Memory Byte Group  Bank  VCCAUX Group  Super Logic Region  I/O Type  No-Connect
A1    GND                     NA                 NA    NA            NA                  NA        NA
A2    IO_L1P_T0_14            0                  14    NA            NA                  HR        NA
A3    IO_L1N_T0_14            0                  14    NA            NA                  HR        NA
A4    VCCO_14                 NA                 14    NA            NA                  NA        NA
B1    TCK_0                   NA                 0     NA            NA                  CONFIG    NA
B2    TDO_0                   NA                 0     NA            NA                  CONFIG    NA
B3    VCCINT                  NA                 NA    NA            NA                  NA        NA
B4    GND                     NA                 NA    NA            NA                  NA        NA
C1    IO_L2P_T0_15            0                  15    NA            NA                  HR        NC
C2    GND                     NA                 NA    NA            NA                  NA        NA
C4    DONE_0                  NA                 0     NA            NA                  CONFIG    NA
D1    IO_0_15                 NA                 15    NA            NA                  HR        NA
D2    VCCINT                  NA                 NA    NA            NA                  NA        NA
D3    GND                     NA                 NA    NA            NA                  NA        NA
D4    PROGRAM_B_0             NA                 0     NA            NA                  CONFIG    NA
Total Number of Pins, 15
"""

INTEL = ('"Pin Information for the Fictional Device"\n'
         "Bank Number\tVREF\tPin Name/Function\tOptional Function(s)\tConfiguration Function\tE8 (2)\t\"F16/U16\"\tDQS for F16\n"
         "B1\tVREFB1N0\tIO\tDIFFIO_L1p\tnCSO\t1\tA1\t\n"
         "B1\tVREFB1N0\tIO\t\tDATA0\t2\tA2\t\n"
         "B1\t\tVCCIO1\t\t\t3\tB1\t\n"
         "\t\tGND\t\t\t4\tB2\t\n"
         "\t\tGND\t\t\t\tC1\t\n"
         "\t\tnCONFIG\t\t\t5\tC2\t\n"
         "B2\tVREFB2N0\tIO\t\t\t6\tD1\t\n"
         "B2\tVREFB2N0\tIO\t\t\t9\tD3\t\n"
         "\t\tVCCINT\t\t\t7\tD2\t\n"
         "\t\tNC\t\t\t8\t\t\n")

LATTICE = """# Fictional Lattice style pinout
PAD,Pin/Ball Function,Bank,Dual Function,Differential,High Speed,DQS,CABGA16,QFN8
1,PL2A,7,LDQ6,True_OF_PL2B,,,A1,1
2,PL2B,7,,Comp_OF_PL2A,,,A2,2
3,TDO,40,,,,,B1,-
4,VCCIO7,7,,,,,B2,3
5,GND,-,,,,,A3,4
6,GND,-,,,,,B3,-
7,NC,-,,,,,C3,-
8,VCC,-,,,,,C1,5
"""


def write(directory, name, text):
    path = Path(directory) / name
    path.write_text(text, encoding="utf-8")
    return path


class ReadTests(unittest.TestCase):
    def test_xilinx_rows_banks_and_no_connect(self):
        with tempfile.TemporaryDirectory() as tmp:
            pins, info = pinout.read(write(tmp, "xc7test4pkg.txt", XILINX))
        self.assertEqual((info["vendor"], info["package"], len(pins)), ("AMD/Xilinx", "XC7TEST4PKG", 15))
        by_ball = {p["ball"]: p for p in pins}
        self.assertEqual((by_ball["A2"]["name"], by_ball["A2"]["bank"]), ("IO_L1P_T0_14", "14"))
        self.assertEqual(by_ball["A1"]["bank"], "")
        self.assertTrue(by_ball["C1"]["nc"])

    def test_intel_package_column_and_joined_functions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, "fict.txt", INTEL)
            with self.assertRaisesRegex(ValueError, "E8, F16/U16"):
                pinout.read(path)
            pins, info = pinout.read(path, "u16")
            small, _ = pinout.read(path, "E8")
        self.assertEqual((info["package"], len(pins)), ("F16/U16", 9))
        self.assertEqual([p["name"] for p in pins if p["bank"] == "B2"], ["IO_D1", "IO_D3"])
        self.assertEqual(pins[0], {"ball": "A1", "name": "IO/DIFFIO_L1p/nCSO", "bank": "B1", "nc": False})
        self.assertEqual(len(small), 9)  # GND without an E8 ball is not bonded there; NC is
        self.assertNotIn("C1", [p["ball"] for p in small])

    def test_lattice_dash_means_not_bonded(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, "fict.csv", LATTICE)
            pins, info = pinout.read(path, "CABGA16")
            qfn, _ = pinout.read(path, "QFN8")
        self.assertEqual((info["vendor"], len(pins), len(qfn)), ("Lattice", 8, 5))
        self.assertEqual((pins[0]["name"], pins[1]["name"]), ("PL2A/LDQ6", "PL2B"))
        self.assertEqual(pins[4]["bank"], "")

    def test_bad_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "No pin table header"):
                pinout.read(write(tmp, "x.txt", "hello\nworld\n"))
            with self.assertRaisesRegex(ValueError, "one package"):
                pinout.read(write(tmp, "y.txt", XILINX), "F16")
            clash = XILINX.replace("D3    GND ", "A2    GND ")
            with self.assertRaisesRegex(ValueError, "Ball A2 listed twice"):
                pinout.read(write(tmp, "z.txt", clash))


class TypeAndUnitTests(unittest.TestCase):
    def test_types_from_names(self):
        cases = {"GND": "power_in", "VCCO_14": "power_in", "VCCIO7": "power_in", "IO_L1P_T0_14": "bidirectional",
                 "PL2A": "bidirectional", "TDO_0": "output", "TCK_0": "input", "nCONFIG": "input",
                 "NC": "no_connect", "DONE_0": "passive", "MGTHTXP0_224": "output", "MGTHRXN1_224": "input",
                 "PS_MIO7_500": "bidirectional", "PS_DDR_DQ12_504": "bidirectional"}
        for name, kind in cases.items():
            self.assertEqual(pinout.pin_type(name), kind, name)
        self.assertEqual(pinout.pin_type("IO_L2P_T0_15", nc=True), "no_connect")

    def test_units_banks_config_power(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw, _ = pinout.read(write(tmp, "a.txt", XILINX))
        pins, units = pinout.to_pins(raw)
        self.assertEqual([u[1] for u in units], ["Bank 0", "Bank 14", "Bank 15", "Power"])
        by_ball = {p["number"]: p for p in pins}
        self.assertEqual((by_ball["A4"]["unit"], by_ball["A4"]["side"]), (2, "top"))  # bank supply on top
        self.assertEqual((by_ball["C1"]["unit"], by_ball["C1"]["type"]), (4, "no_connect"))
        self.assertEqual((by_ball["B3"]["side"], by_ball["A1"]["side"]), ("left", "right"))
        library_part.check_pins(pins)

    def test_large_units_split(self):
        raw = [{"ball": f"P{i}", "name": f"IO_{i}_1", "bank": "1", "nc": False} for i in range(1, 12)]
        pins, units = pinout.to_pins(raw, max_unit_pins=5)
        self.assertEqual([u[2] for u in units], [5, 5, 1])
        self.assertEqual(max(p["unit"] for p in pins), 3)

    def test_split_counts_stacked_power_once(self):
        raw = [{"ball": f"G{i}", "name": "GND", "bank": "", "nc": False} for i in range(1, 30)]
        raw += [{"ball": f"V{i}", "name": f"VCC{i}", "bank": "", "nc": False} for i in range(1, 4)]
        _, units = pinout.to_pins(raw, max_unit_pins=5)
        self.assertEqual([u[2] for u in units], [32])
        _, units = pinout.to_pins(raw, max_unit_pins=5, stack=False)
        self.assertEqual(len(units), 7)


class GridTests(unittest.TestCase):
    def test_full_and_numbered(self):
        self.assertEqual(pinout.ball_grid(["A1", "A2", "B1", "B2"]), (2, 2, []))
        self.assertIsNone(pinout.ball_grid(["1", "2"]))
        self.assertIsNone(pinout.ball_grid(["I1"]))  # JEDEC never uses row I

    def test_missing_balls_become_rectangles(self):
        balls = [f"{r}{c}" for r in "ABCDE" for c in range(1, 6) if not (r in "BCD" and 2 <= c <= 4)]
        self.assertEqual(pinout.ball_grid(balls), (5, 5, ["B2:D4"]))
        self.assertEqual(pinout.ball_grid(["A1", "B2"]), (2, 2, ["A2", "B1"]))

    def test_round_trip_through_generator(self):
        balls = [f"{r}{c}" for r in "ABCDEFGH" for c in range(1, 9) if not (r in "DE" and c in (4, 5)) and r + str(c) != "H8"]
        cols, rows, omit = pinout.ball_grid(balls)
        land = library_part.ipc7351.calculate({"family": "bga", "pitch_mm": 0.8, "columns": cols, "rows": rows,
                                               "body_x_mm": 7, "body_y_mm": 7, "height_mm": 1.2,
                                               "ball_diameter_mm": 0.4, "omit_balls": omit}, "U")
        self.assertEqual(sorted(p.number for p in land.pads), sorted(balls))


class SpecTests(unittest.TestCase):
    def test_new_spec_has_todo_until_filled(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec, *_ = pinout.build_spec(write(tmp, "a.txt", XILINX), part_id="XC7TEST")
            self.assertEqual(spec["ipc"]["columns"], 4)
            self.assertTrue(spec["stack_power_pins"])
            with self.assertRaises(ValueError):
                library_part.build(spec)
            spec.update(mpn="XC7TEST-1", package="BGA16", land_source="test")
            spec["ipc"].update(pitch_mm=0.8, body_x_mm=4, body_y_mm=4, height_mm=1.0, ball_diameter_mm=0.4,
                               standoff_mm=0.25, omit_balls=["C3"])
            files, _, _ = library_part.build(spec)
        symbol = files["XC7TEST.kicad_sym"]
        self.assertEqual(symbol.count('(name "GND"'), 4)
        self.assertEqual(symbol.count(") (length 2.54) hide"), 4)  # 3 extra GND + 1 extra VCCINT stacked
        self.assertIn("(pin power_in", symbol)

    def test_into_keeps_package_and_fills_grid(self):
        base = {"id": "X", "ipc": {"family": "bga", "pitch_mm": 0.8}, "pins": [], "stack_power_pins": False}
        with tempfile.TemporaryDirectory() as tmp:
            spec, *_ = pinout.build_spec(write(tmp, "a.txt", XILINX), base=base)
        self.assertEqual((spec["ipc"]["pitch_mm"], spec["ipc"]["rows"]), (0.8, 4))
        self.assertEqual(spec["ipc"]["omit_balls"], ["C3"])
        self.assertFalse(spec["stack_power_pins"])
        self.assertEqual(len(spec["pins"]), 15)

    def test_numbered_package_needs_family(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec, *_ = pinout.build_spec(write(tmp, "f.txt", INTEL), "E8")
        self.assertTrue(spec["ipc"]["family"].startswith("TODO"))

    def test_stack_flag_validated(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec, *_ = pinout.build_spec(write(tmp, "a.txt", XILINX))
        spec["stack_power_pins"] = "yes"
        with self.assertRaisesRegex(ValueError, "stack_power_pins"):
            library_part.build(spec)


class CliTests(unittest.TestCase):
    def test_cli_writes_new_file_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = write(tmp, "l.csv", LATTICE)
            out = Path(tmp) / "spec.json"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = cli.main(["import-pinout", str(src), "--package", "CABGA16", "--output", str(out)])
            self.assertEqual(code, 0)
            self.assertEqual(len(json.loads(out.read_text())["pins"]), 8)
            self.assertIn("Fill before generate-part", buf.getvalue())
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = cli.main(["import-pinout", str(src), "--package", "CABGA16", "--output", str(out)])
            self.assertNotEqual(code, 0)
            self.assertIn("already exists", err.getvalue())


if __name__ == "__main__":
    unittest.main()
