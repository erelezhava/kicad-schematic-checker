"""set-fields: owner's values written by reference, MPN/Manufacturer by role, with fill's safety."""

import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from kicad_checker import cli, setfields
from kicad_checker.core import identity_candidates
from kicad_checker.schematic import parse

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "tests/fixtures/kicad/fill_fields_sample.kicad_sch"


def fields(path, ref):
    for symbol in parse(path.read_text()).children("symbol"):
        props = {s[0][1]: s[1][1] for p in symbol.children("property") if len(s := p.strings()) >= 2}
        if props.get("Reference") == ref:
            return props
    return None


class SetFields(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name) / "proj"
        self.project.mkdir()
        self.sch = self.project / "board.kicad_sch"
        shutil.copy(SAMPLE, self.sch)
        (self.project / "board.kicad_pro").write_text("{}")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cmd(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["set-fields", str(self.project), *argv])
        self.err = err.getvalue()
        return code, out.getvalue()

    def test_preview_writes_nothing(self):
        before = self.sch.read_bytes()
        code, out = self.run_cmd("C37.MPN=GRM155R71C104KA88D")
        self.assertEqual(code, 0)
        self.assertIn("add  C37: MPN = 'GRM155R71C104KA88D'", out)
        self.assertEqual(self.sch.read_bytes(), before)

    def test_roles_fill_existing_alias_fields_and_add_missing_ones(self):
        self.run_cmd("C2.Manufacturer=Murata Electronics", "C2.MPN=GRM155R71C104KA88D", "--apply")
        props = fields(self.sch, "C2")
        self.assertEqual(props["Manufacturer_Name"], "Murata Electronics")  # existing empty alias, filled in place
        self.assertNotIn("Manufacturer", props)
        self.assertEqual(props["MPN"], "GRM155R71C104KA88D")
        component = {"fields": props}
        self.assertEqual(list(identity_candidates(component, "part_number").values()), ["GRM155R71C104KA88D"])

    def test_role_settles_conflicting_fields(self):
        self.run_cmd("C2.MPN=A-1", "--apply")
        text = self.sch.read_text().replace('(property "MPN" "A-1"', '(property "MPN" "A-1")\n\t\t(property "PRT.NUM" "B-2"', 1)
        self.sch.write_text(text)
        self.run_cmd("C2.MPN=A-1", "--apply")
        props = fields(self.sch, "C2")
        self.assertEqual((props["MPN"], props["PRT.NUM"]), ("A-1", "A-1"))

    def test_new_role_field_uses_the_projects_name(self):
        self.run_cmd("C2.PRT.NUM=GRM155R71C104KA88D", "--apply")
        self.run_cmd("C37.MPN=CL05A105KA5NQNC", "--apply")
        self.assertEqual(fields(self.sch, "C37").get("PRT.NUM"), "CL05A105KA5NQNC")

    def test_unknown_reference_stops_everything(self):
        before = self.sch.read_bytes()
        code, _ = self.run_cmd("C2.MPN=X", "C999.MPN=Y", "--apply")
        self.assertEqual(code, 3)
        self.assertIn("C999", self.err)
        self.assertEqual(self.sch.read_bytes(), before)

    def test_reference_field_and_project_lock_are_refused(self):
        self.assertEqual(self.run_cmd("C2.Reference=C3", "--apply")[0], 3)
        (self.project / "~board.kicad_pro.lck").write_text("{}")
        before = self.sch.read_bytes()
        self.assertEqual(self.run_cmd("C2.MPN=X", "--apply")[0], 3)
        self.assertIn("open", self.err)
        self.assertEqual(self.sch.read_bytes(), before)

    def test_csv_with_several_refs_per_row(self):
        table = Path(self.tmp.name) / "parts.csv"
        table.write_text("Reference,Manufacturer,MPN\n\"C2, C37\",Murata Electronics,GRM155R71C104KA88D\n")
        self.run_cmd("--csv", str(table), "--apply")
        for ref in ("C2", "C37"):
            component = {"fields": fields(self.sch, ref)}
            self.assertEqual(list(identity_candidates(component, "part_number").values()), ["GRM155R71C104KA88D"], ref)

    def test_assignment_parsing(self):
        self.assertEqual(setfields.parse_assignment("IC2.MPN=STM32L412CBU6TR"), ("IC2", "MPN", "STM32L412CBU6TR"))
        self.assertEqual(setfields.parse_assignment("Y3.PRT.NUM=ABS07AIG-32.768KHZ-6-T"),
                         ("Y3", "PRT.NUM", "ABS07AIG-32.768KHZ-6-T"))
        with self.assertRaises(ValueError):
            setfields.parse_assignment("IC2 MPN STM32")


if __name__ == "__main__":
    unittest.main()
