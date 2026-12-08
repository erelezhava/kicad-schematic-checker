"""compare: two report folders of one design -> connections, parts, fields and result counts that changed."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from kicad_checker import cli, compare
from kicad_checker.core import write_json


def node(ref, pin):
    return {"ref": ref, "pin": pin}


def part(ref, **kw):
    item = {"reference": ref, "value": kw.pop("value", "x"), "footprint": kw.pop("footprint", "fp"), "dnp": False,
            "part_number": kw.pop("mpn", None), "manufacturer": kw.pop("mfr", None), "fields": kw.pop("fields", {})}
    return item


def report(folder, components, nets, erc=None, digikey=None):
    sch = Path(folder) / "01_schematic"
    sch.mkdir(parents=True)
    write_json(sch / "circuit.json", {"source": "/x/board.kicad_sch", "components": components,
                                      "nets": [{"name": n, "nodes": ns} for n, ns in nets]})
    if erc is not None:
        write_json(sch / "erc-summary.json", {"counts": erc})
    if digikey is not None:
        (Path(folder) / "02_digikey").mkdir()
        write_json(Path(folder) / "02_digikey/digikey.json", {"coverage": digikey})


class Compare(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.r0, self.r1 = root / "board_report_R0", root / "board_report_R1"
        report(self.r0, {"J10": part("J10"), "J1": part("J1"), "R714": part("R714", footprint="C_0603"),
                         "IC2": part("IC2", fields={"Part.Num": "STM32"}), "R5": part("R5")},
               [("/GBE/MDI0_N", [node("J10", "1")]), ("MDI0_N", [node("J1", "184")]),
                ("VCC", [node("IC2", "1"), node("R5", "1")]), ("OLD", [node("R714", "1")])],
               erc={"warning:same_local_global_label": 2}, digikey={"pass": 1, "needs_review": 3})
        report(self.r1, {"J10": part("J10"), "J1": part("J1"), "R714": part("R714", footprint="R_0603"),
                         "IC2": part("IC2", mpn="STM32", fields={"PRT.NUM": "STM32", "Manufacturer": "ST"}),
                         "U9": part("U9")},
               [("MDI0_N", [node("J10", "1"), node("J1", "184")]),
                ("VCC", [node("IC2", "1")]), ("NEW", [node("R714", "1")])],
               erc={}, digikey={"pass": 4})

    def tearDown(self):
        self.tmp.cleanup()

    def test_changes(self):
        result = compare.compare(self.r0, self.r1)
        self.assertEqual([j["from"] for j in result["connectivity"]["joined"]], [["/GBE/MDI0_N", "MDI0_N"]])
        self.assertEqual(result["split_nets"]["fixed"], ["/GBE/MDI0_N"])
        self.assertEqual(result["connectivity"]["renamed"], [{"from": "OLD", "to": "NEW"}])
        self.assertEqual(result["connectivity"]["pins_removed"], 1)  # R5 left the design
        self.assertEqual((result["parts"]["added"], result["parts"]["removed"]), (["U9"], ["R5"]))
        what = {(c["ref"], c["what"]) for c in result["parts"]["changes"]}
        self.assertEqual(what, {("R714", "footprint"), ("IC2", "part_number")})
        fields = {(g["field"], g["how"]): g["refs"] for g in result["parts"]["fields"]}
        self.assertEqual(fields[("Part.Num", "removed")], ["IC2"])
        self.assertEqual(result["steps"]["digikey"], [("needs_review", 3, 0), ("pass", 1, 4)])
        self.assertEqual(result["erc_total"], [2, 0])

    def test_cli_writes_into_the_newer_report(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["compare", str(self.r0), str(self.r1)]), 0)
        written = self.r1 / "compare-board_report_R0.md"
        self.assertTrue(written.is_file() and written.with_suffix(".json").is_file())
        text = written.read_text()
        self.assertIn("**connected** /GBE/MDI0_N + MDI0_N → `MDI0_N`: J1.184, J10.1", text)
        self.assertIn("| R714 | footprint | C_0603 | R_0603 |", text)
        self.assertIn("Written:", out.getvalue())

    def test_newly_read_field_is_not_a_design_change(self):
        report(self.r0 / "x", {"C1": part("C1", fields={"Part Number": "GCM1555"})}, [])
        report(self.r1 / "x", {"C1": part("C1", mpn="GCM1555", fields={"Part Number": "GCM1555"})}, [])
        write_json(self.r0 / "x/run.json", {"environment": {"checker_commit": "138cda2"}})
        write_json(self.r1 / "x/run.json", {"environment": {"checker_commit": "fb51c03"}})
        result = compare.compare(self.r0 / "x", self.r1 / "x")
        self.assertTrue(result["parts"]["changes"][0]["read_by_checker"])
        text = compare.markdown(result)
        self.assertIn("Checker 138cda2 → fb51c03", text)
        self.assertIn("| C1 | part_number (*read by checker*) | — | GCM1555 |", text)

    def test_ref_ranges(self):
        self.assertEqual(compare.refs_text(["C3", "C1", "C2", "C5", "D3", "C6"]), "C1–C3, C5, C6, D3")


if __name__ == "__main__":
    unittest.main()
