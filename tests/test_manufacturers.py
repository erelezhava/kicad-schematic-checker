"""One manufacturer-name comparison for digikey-check, sourcing, inventory and parts lists."""

import unittest

from kicad_checker import digikey
from kicad_checker.manufacturers import manufacturer_key, same_manufacturer
from kicad_checker.sourcing import providers


class ManufacturerNames(unittest.TestCase):
    def test_same_company(self):
        pairs = [("Vishay Dale", "Vishay"), ("Würth Elektronik", "Wurth"), ("TI(德州仪器)", "Texas Instruments"),
                 ("GCT", "Global Connector Technology"), ("Murata Electronics North America", "Murata"),
                 ("Molex Connector Corporation", "Molex"), ("Panasonic Industry", "Panasonic Electronic Components"),
                 ("Maxim Integrated", "Analog Devices Inc."), ("Nexperia USA Inc.", "Nexperia"),
                 ("Yageo America", "YAGEO"), ("ON Semiconductor", "onsemi"), ("STMicroelectronics", "ST")]
        for a, b in pairs:
            self.assertTrue(same_manufacturer(a, b), (a, b))

    def test_different_companies_stay_apart(self):
        for a, b in [("Texas Instruments", "STMicroelectronics"), ("Vishay", "Yageo"), ("Murata", "Murata Power Solutions")]:
            self.assertFalse(same_manufacturer(a, b), (a, b))
        self.assertFalse(same_manufacturer("", "Vishay"))

    def test_every_tool_uses_the_same_function(self):
        # The 2026-11-12 review found three tables that disagreed ("Vishay Dale" = "Vishay" only in sourcing).
        self.assertIs(digikey.manufacturer_key, manufacturer_key)
        self.assertIs(providers.manufacturer_key, manufacturer_key)


if __name__ == "__main__":
    unittest.main()
