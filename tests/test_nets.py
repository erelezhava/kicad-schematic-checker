"""Net connectivity: split local/global nets (fail) and named single-pin nets (lead)."""

import tempfile
import unittest
from pathlib import Path

from kicad_checker import nets
from kicad_checker.core import read_json


def node(ref, pin, function=None):
    item = {"ref": ref, "pin": pin, "pintype": "passive"}
    if function:
        item["pinfunction"] = f"{function}_{pin}"
    return item


def circuit(*net_list):
    return {"netlist_sha256": "x", "components": {}, "nets": [{"name": n, "nodes": nodes} for n, nodes in net_list]}


class SplitNets(unittest.TestCase):
    def test_local_label_with_a_global_name_is_an_open_connection(self):
        # Carrier_Board R0: the GBE sheet's local labels cut J10 off from the SoM connector J1
        report = nets.check(circuit(("/GBE/GBE_MDI0_N", [node("J10", "1")]),
                                    ("GBE_MDI0_N", [node("J1", "184")]),
                                    ("/Power/Main_3V3_PG", [node("U3", "10", "RESET"), node("R50", "1")]),
                                    ("Main_3V3_PG", [node("R125", "1")])))
        self.assertEqual(report["coverage"]["split_nets"], 2)
        first = report["split_nets"][0]
        self.assertEqual((first["status"], first["local_net"], first["global_net"]), ("fail", "/GBE/GBE_MDI0_N", "GBE_MDI0_N"))
        self.assertEqual(report["split_nets"][1]["local_pins"], ["U3.10 (RESET)", "R50.1"])
        self.assertEqual(report["coverage"]["single_pin_nets"], 0)  # both sides belong to the split already

    def test_same_local_name_on_two_sheets_is_not_a_split(self):
        report = nets.check(circuit(("/Power/EN", [node("U1", "1"), node("R1", "1")]),
                                    ("/USB/EN", [node("U2", "1"), node("R2", "1")])))
        self.assertEqual(report["coverage"], {"split_nets": 0, "single_pin_nets": 0})

    def test_root_sheet_local_label_counts_too(self):
        report = nets.check(circuit(("/SDA", [node("U1", "1"), node("R1", "1")]), ("SDA", [node("U2", "4"), node("R2", "1")])))
        self.assertEqual(report["coverage"]["split_nets"], 1)


class SinglePinNets(unittest.TestCase):
    def test_named_net_with_one_pin_is_a_lead_grouped_by_part(self):
        report = nets.check(circuit(("CAM_GPIO1", [node("J1", "100")]), ("CAM_GPIO2", [node("J1", "102")]),
                                    ("FUSB_ID", [node("U4", "3", "ID")]),
                                    ("Net-(U3-RBOOT)", [node("U3", "3")]),
                                    ("unconnected-(IC2-PA15-Pad38)", [node("IC2", "38")])))
        self.assertEqual(report["coverage"], {"split_nets": 0, "single_pin_nets": 3})
        self.assertEqual(report["single_pin_by_part"], {"J1": 2, "U4": 1})
        self.assertTrue(all(i["status"] == "needs_review" for i in report["single_pin_nets"]))

    def test_report_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            nets.write(circuit(("/A/X", [node("U1", "1")]), ("X", [node("U2", "2")])), Path(tmp))
            self.assertEqual(read_json(Path(tmp) / "nets.json")["coverage"]["split_nets"], 1)
            text = (Path(tmp) / "nets.md").read_text(encoding="utf-8")
            self.assertIn("| /A/X | U1.1 | X | U2.2 |", text)


if __name__ == "__main__":
    unittest.main()


class AllowList(unittest.TestCase):
    """<project>.checker.json marks single-pin nets that are fine (unused SoM / connector pins)."""

    def test_parts_and_net_patterns(self):
        settings = {"single_pin_ok": {"parts": ["J1"], "nets": ["CAM_*"]}, "_path": "/x/board.checker.json"}
        report = nets.check(circuit(("SOM_PIN90", [node("J1", "90")]), ("/CSI/CAM_GPIO1", [node("U9", "4")]),
                                    ("FUSB_ID", [node("U4", "3", "ID")])), settings)
        self.assertEqual(report["coverage"]["single_pin_nets"], 1)
        self.assertEqual(report["single_pin_allowed"]["by_part"], {"J1": 1, "U9": 1})
        self.assertIn("2 more single-pin nets are marked fine in `board.checker.json`", nets.markdown(report))

    def test_settings_file_next_to_the_root_schematic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "board.kicad_sch"
            (Path(tmp) / "board.checker.json").write_text('{"single_pin_ok": {"parts": ["J1"]}}')
            c = circuit(("SOM_PIN90", [node("J1", "90")]))
            c["source"] = str(root)
            nets.write(c, Path(tmp))
            self.assertEqual(read_json(Path(tmp) / "nets.json")["coverage"]["single_pin_nets"], 0)
            (Path(tmp) / "board.checker.json").write_text("{broken")
            with self.assertRaises(ValueError):
                nets.project_settings(c)
