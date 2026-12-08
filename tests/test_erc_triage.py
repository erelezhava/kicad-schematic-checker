"""ERC triage: findings sorted into circuit, power-flag, symbol pin type, naming and library groups."""

import unittest

from kicad_checker import erc_triage


def finding(kind, *items, severity="error"):
    return {"type": kind, "severity": severity, "sheet": "/Power/", "items": [{"description": d} for d in items]}


class Classify(unittest.TestCase):
    """Cases taken from Carrier_Board R2 (KiCad 10.0.8)."""

    def cat(self, f):
        return erc_triage.classify(f)

    def test_mounting_hole_input_pin_is_a_symbol_problem(self):
        category, hint = self.cat(finding("pin_not_driven", "Symbol H5 Pin 1 [1, Input, Line]"))
        self.assertEqual(category, "pin_type")
        self.assertIn("make the pin Passive", hint)

    def test_undriven_input_on_a_real_part_is_a_circuit_problem(self):
        self.assertEqual(self.cat(finding("pin_not_driven", "Symbol U5 Pin 3 [EN, Input, Line]"))[0], "open")

    def test_ground_pins_marked_power_output(self):
        category, hint = self.cat(finding("pin_to_pin", "Symbol U1 Pin 3 [GND, Power output, Line]",
                                          "Symbol U2 Pin 7 [EPAD, Power output, Line]"))
        self.assertEqual(category, "pin_type")
        self.assertIn("U1 GND, U2 EPAD", hint)

    def test_power_flag_against_regulator_output(self):
        category, hint = self.cat(finding("pin_to_pin", "Symbol U6 Pin 1 [OUT, Output, Line]",
                                          "Symbol #FLG03 Pin 1 [Power output, Line]"))
        self.assertEqual(category, "pin_type")
        self.assertIn("PWR_FLAG", hint)

    def test_power_symbol_without_source_needs_a_flag(self):
        self.assertEqual(self.cat(finding("power_pin_not_driven", "Symbol #PWR0151 Pin 1 [Power input, Line]"))[0],
                         "power_flag")

    def test_ic_pin_marked_power_input_names_the_pin(self):
        category, hint = self.cat(finding("power_pin_not_driven", "Symbol U3 Pin 6 [VCC, Power input, Line]"))
        self.assertEqual(category, "pin_type")
        self.assertIn("U3 VCC is marked Power input", hint)

    def test_unspecified_pins_and_real_driver_conflicts(self):
        self.assertEqual(self.cat(finding("pin_to_pin", "Symbol U17 Pin 3 [D+, Unspecified, Line]",
                                          "Symbol R135 Pin 1 [Passive, Line]", severity="warning"))[0], "pin_type")
        category, hint = self.cat(finding("pin_to_pin", "Symbol U4 Pin 2 [OUT, Output, Line]",
                                          "Symbol U5 Pin 4 [Y, Output, Line]"))
        self.assertEqual(category, "open")
        self.assertIn("two drivers", hint)

    def test_other_groups(self):
        self.assertEqual(self.cat(finding("pin_not_connected", "Symbol J2 Pin 49 [49, Passive, Line]"))[0], "open")
        self.assertEqual(self.cat(finding("same_local_global_label", "Global Label 'X'", "Label 'X'"))[0], "naming")
        self.assertEqual(self.cat(finding("lib_symbol_mismatch", "Symbol IC2 [STM32]"))[0], "library")
        self.assertEqual(self.cat(finding("no_connect_dangling", "No Connect"))[0], "flags")
        self.assertEqual(self.cat(finding("endpoint_off_grid", "Wire"))[0], "other")


class Report(unittest.TestCase):
    def test_counts_and_markdown(self):
        summary = {"counts": {}, "findings": [
            finding("pin_not_driven", "Symbol H1 Pin 1 [1, Input, Line]"),
            finding("pin_not_connected", "Symbol J2 Pin 49 [49, Passive, Line]"),
            finding("lib_symbol_issues", "Symbol J2 [X]", severity="warning")]}
        erc_triage.triage(summary)
        self.assertEqual(summary["triage"], {"open": {"error": 1, "warning": 0}, "pin_type": {"error": 1, "warning": 0},
                                             "library": {"error": 0, "warning": 1}})
        self.assertEqual(erc_triage.short(summary), "open connections 1+0, symbol pin types 1+0, library links 0+1")
        text = erc_triage.markdown(summary)
        self.assertIn("## Symbol pin types", text)
        self.assertIn("H1 is a mounting hole", text)


if __name__ == "__main__":
    unittest.main()
