"""datasheet-fetch: project docs first, shared cache second, download last. Offline tests."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from kicad_checker import datasheets, digikey

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/digikey"


def make_pdf(path, text):
    """Write a minimal one-page PDF containing `text` (readable by pdftotext)."""
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(bytes(out))
    return Path(path)


def part(ref, mpn, dnp=False):
    return {"reference": ref, "value": mpn, "dnp": dnp, "fields": {"MPN": mpn}, "pins": {}}


class Response(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self.url = url


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.cache = self.base / "pdf-cache"
        self.dk = self.base / "dk-cache"
        data = json.loads((FIXTURES / "LP591233MDRVREP.keyword.json").read_text())
        digikey.store(self.dk, "LP591233MDRVREP", 200, data["body"])  # DatasheetUrl .../lp5912-ep.pdf
        self.docs = self.base / "project" / "Docs"
        self.docs.mkdir(parents=True)
        self.circuit = {"source": str(self.base / "project/board.kicad_sch"), "components": {"U2": part("U2", "LP591233MDRVREP")}}
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def opener(self, payload=None, error=None):
        def open_url(request, timeout):
            self.calls.append(request.full_url)
            if error:
                raise error
            return Response(payload, request.full_url)
        return open_url

    def run_find(self, payload=None, error=None, **kwargs):
        return datasheets.find_datasheets(self.circuit, self.cache, self.dk, opener=self.opener(payload, error),
                                          log=lambda *_: None, **kwargs)["results"][0]


class LocalDocsTests(Base):
    def test_file_name_with_mpn_is_used_without_download(self):
        pdf = make_pdf(self.docs / "LDO" / "LP591233MDRVREP_rev2.pdf", "anything")
        item = self.run_find()
        self.assertEqual((item["status"], item["source"], item["path"]), ("found", "project_docs", str(pdf.resolve())))
        self.assertEqual(self.calls, [])

    def test_same_file_name_as_digikey_datasheet(self):
        make_pdf(self.docs / "lp5912-ep.pdf", "LP5912-EP 500mA LDO")  # family name only, like your Docs/LDO
        item = self.run_find()
        self.assertEqual(item["source"], "project_docs")
        self.assertIn("same file name", item["reason"])
        self.assertEqual(self.calls, [])

    @unittest.skipUnless(datasheets.pdftotext_available(), "pdftotext not installed")
    def test_text_listing_the_mpn(self):
        make_pdf(self.docs / "other.pdf", "Unrelated op amp")
        make_pdf(self.docs / "regulator_datasheet.pdf", "Orderable device LP591233MDRVREP WSON 6")
        item = self.run_find()
        self.assertEqual(Path(item["path"]).name, "regulator_datasheet.pdf")
        self.assertIn("text lists the MPN", item["reason"])

    @unittest.skipUnless(datasheets.pdftotext_available(), "pdftotext not installed")
    def test_two_matching_documents_need_a_choice(self):
        make_pdf(self.docs / "a.pdf", "LP591233MDRVREP revision A")
        make_pdf(self.docs / "b.pdf", "LP591233MDRVREP revision B")
        item = self.run_find()
        self.assertEqual(item["status"], "needs_review")
        self.assertIn("Several project PDFs", item["reason"])
        self.assertEqual(self.calls, [])

    def test_hidden_folders_and_non_doc_folders_are_ignored(self):
        make_pdf(self.docs / ".history" / "LP591233MDRVREP.pdf", "old")
        make_pdf(self.base / "project" / "gerbers" / "LP591233MDRVREP.pdf", "not a doc folder")
        item = self.run_find(offline=True)
        self.assertEqual(item["status"], "missing")


class DownloadAndCacheTests(Base):
    def test_download_once_then_cache(self):
        pdf_bytes = make_pdf(self.base / "remote.pdf", "LP5912").read_bytes()
        item = self.run_find(payload=pdf_bytes)
        self.assertEqual((item["status"], item["source"]), ("found", "downloaded"))
        self.assertEqual(self.calls, ["https://www.ti.com/lit/ds/symlink/lp5912-ep.pdf"])
        self.assertTrue(Path(item["path"]).is_file())
        again = self.run_find(payload=b"should not be fetched")
        self.assertEqual(again["source"], "cache")
        self.assertEqual(len(self.calls), 1)

    def test_web_page_instead_of_pdf_is_rejected(self):
        item = self.run_find(payload=b"<!DOCTYPE html><html>Please log in</html>")
        self.assertEqual(item["status"], "missing")
        self.assertIn("web page, not a PDF", item["reason"])
        self.assertIn("lp5912-ep.pdf", item["reason"])  # URL given for manual download
        self.assertEqual(list(self.cache.glob("*.pdf")), [])

    def test_http_error_and_offline(self):
        error = datasheets.urllib.error.HTTPError("u", 403, "Forbidden", {}, io.BytesIO(b""))
        self.assertIn("download failed", self.run_find(error=error)["reason"])
        self.assertEqual(self.run_find(offline=True)["status"], "missing")

    def test_cache_entry_with_changed_file_is_not_trusted(self):
        pdf_bytes = make_pdf(self.base / "remote.pdf", "LP5912").read_bytes()
        item = self.run_find(payload=pdf_bytes)
        Path(item["path"]).write_bytes(pdf_bytes + b"tampered")
        self.assertEqual(self.run_find(offline=True)["status"], "missing")

    def test_no_digikey_data_means_no_url(self):
        self.circuit["components"] = {"U9": part("U9", "UNKNOWN-123")}
        item = self.run_find()
        self.assertEqual(item["status"], "missing")
        self.assertIn("no datasheet URL", item["reason"])


class DownloadRobustnessTests(Base):
    def test_http_link_tries_https_first_then_falls_back(self):
        pdf_bytes = make_pdf(self.base / "remote.pdf", "LTC4331").read_bytes()

        def opener(request, timeout):
            self.calls.append(request.full_url)
            if request.full_url.startswith("https://"):
                raise datasheets.urllib.error.URLError("timed out")
            return Response(pdf_bytes, request.full_url)

        entry, error = datasheets.download("http://www.analog.com/x/LTC4331.pdf", self.cache, "LTC4331HUFD#PBF", opener=opener)
        self.assertIsNone(error)
        self.assertEqual(self.calls, ["https://www.analog.com/x/LTC4331.pdf", "http://www.analog.com/x/LTC4331.pdf"])
        self.assertEqual(entry["url"], "http://www.analog.com/x/LTC4331.pdf")

    def test_https_success_needs_one_request(self):
        pdf_bytes = make_pdf(self.base / "remote.pdf", "LTC4331").read_bytes()
        entry, error = datasheets.download("http://www.analog.com/x/LTC4331.pdf", self.cache, "LTC4331HUFD#PBF",
                                           opener=self.opener(pdf_bytes))
        self.assertEqual(self.calls, ["https://www.analog.com/x/LTC4331.pdf"])
        self.assertEqual(entry["digikey_url"], "http://www.analog.com/x/LTC4331.pdf")

    def test_slow_site_is_cut_off_by_total_time_limit(self):
        pdf_bytes = make_pdf(self.base / "remote.pdf", "LP5912").read_bytes()
        entry, error = datasheets.download("https://slow.example/a.pdf", self.cache, "X", opener=self.opener(pdf_bytes),
                                           total_seconds=0)
        self.assertIsNone(entry)
        self.assertIn("took longer than 0 s", error)
        self.assertEqual(list(self.cache.glob(".download-*")), [])  # no partial file left behind

    def test_progress_is_printed_before_each_download(self):
        lines = []
        pdf_bytes = make_pdf(self.base / "remote.pdf", "LP5912").read_bytes()
        datasheets.find_datasheets(self.circuit, self.cache, self.dk, opener=self.opener(pdf_bytes), log=lines.append)
        self.assertTrue(lines[0].startswith("U2 LP591233MDRVREP: fetching https://www.ti.com/"))
        self.assertIn("found (downloaded)", lines[1])


class SelectionTests(unittest.TestCase):
    def test_passives_and_dnp_skipped_unless_all(self):
        circuit = {"components": {"U2": part("U2", "LP591233MDRVREP"), "R1": part("R1", "AF0402FR-0710KL"),
                                  "C2": part("C2", "GCM21BR71E225KA73L"), "U3": part("U3", "X1", dnp=True),
                                  "U4": part("U4", "LP591233MDRVREP")}}
        self.assertEqual(datasheets.wanted_parts(circuit), {"LP591233MDRVREP": ["U2", "U4"]})
        self.assertEqual(set(datasheets.wanted_parts(circuit, include_passives=True)),
                         {"LP591233MDRVREP", "AF0402FR-0710KL", "GCM21BR71E225KA73L"})

    def test_parts_without_mpn_are_listed_as_unchecked(self):
        circuit = {"components": {"U2": part("U2", "LP591233MDRVREP"), "U5": part("U5", ""),
                                  "R1": part("R1", ""), "U6": part("U6", "", dnp=True)}}
        self.assertEqual(datasheets.unchecked_parts(circuit), ["U5"])  # passives and DNP stay out
        self.assertEqual(datasheets.unchecked_parts(circuit, include_passives=True), ["R1", "U5"])


class CliTests(Base):
    def test_cli_offline_with_docs_folder(self):
        make_pdf(self.docs / "lp5912-ep.pdf", "LP5912")
        circuit_path = self.base / "circuit.json"
        circuit_path.write_text(json.dumps({**self.circuit, "components": {
            "U2": part("U2", "LP591233MDRVREP"), "U9": part("U9", "MISSING-1")}}))
        proc = subprocess.run([sys.executable, "-m", "kicad_checker", "datasheet-fetch", str(circuit_path),
                               "--output", str(self.base / "out"), "--cache", str(self.cache),
                               "--digikey-cache", str(self.dk), "--offline"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2, proc.stderr)  # one missing
        report = json.loads((self.base / "out/datasheets.json").read_text())
        self.assertEqual(report["coverage"], {"found": 1, "needs_review": 0, "missing": 1})
        self.assertIn("lp5912-ep.pdf", (self.base / "out/datasheets.md").read_text())


if __name__ == "__main__":
    unittest.main()


class FamilyFileNameTests(unittest.TestCase):
    def test_family_prefix_in_file_name(self):
        import tempfile
        from kicad_checker.datasheets import match_local
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "DS_stm32h743vi.pdf"
            pdf.write_bytes(b"%PDF-1.4\n")
            other = Path(tmp) / "M24C02_other.pdf"
            other.write_bytes(b"%PDF-1.4\n")
            found, why = match_local("STM32H743VIH6", None, [pdf, other], Path(tmp) / "cache")
            self.assertEqual(found, pdf)
            self.assertIn("part family STM32H743VI", why)
            found, _ = match_local("M24C02-WMN6TP", None, [other], Path(tmp) / "cache")
            self.assertIsNone(found)  # 'M24C02' is too short a prefix to trust


class MultiPartDocumentTests(unittest.TestCase):
    """Carrier_Board: NVIDIA reference schematics named J1/J4/U15/U4's MPNs and blocked the real datasheets."""

    @unittest.skipUnless(datasheets.pdftotext_available(), "needs pdftotext")
    def test_reference_schematic_is_not_a_datasheet_by_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            schematic = tmp / "P3768_A04_Concept_schematics.pdf"
            make_pdf(schematic, "J1 2309413-1 J4 1-2199230-5 U15 TXB0302DQMR U4 FUSB301TMX")
            datasheet = tmp / "fusb301.pdf"
            make_pdf(datasheet, "FUSB301TMX USB Type-C controller")
            mpns = ["2309413-1", "1-2199230-5", "TXB0302DQMR", "FUSB301TMX"]
            multi = datasheets.multi_part_documents([schematic, datasheet], mpns, tmp / "cache")
            self.assertEqual(list(multi), [schematic])
            found, why = datasheets.match_local("TXB0302DQMR", None, [schematic, datasheet], tmp / "cache", skip_text=multi)
            self.assertIsNone(found)  # not "ambiguous", so the cache and download still get a turn
            found, why = datasheets.match_local("FUSB301TMX", None, [schematic, datasheet], tmp / "cache", skip_text=multi)
            self.assertEqual((found, why), (datasheet, "document text lists the MPN"))

    def test_file_name_still_counts_for_a_multi_part_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "TXB0302DQMR_and_friends.pdf"
            pdf.write_bytes(b"%PDF-1.4\n")
            found, why = datasheets.match_local("TXB0302DQMR", None, [pdf], Path(tmp) / "cache", skip_text={pdf: []})
            self.assertEqual((found, why), (pdf, "file name contains the MPN"))


class TiRedirectTests(unittest.TestCase):
    def test_gpn_redirect_becomes_the_symlink_pdf_first(self):
        url = ("https://www.ti.com/general/docs/suppproductinfo.tsp?distId=10&gotoUrl="
               "http%253A%252F%252Fwww.ti.com%252Flit%252Fgpn%252Flm62460-q1")
        urls = datasheets.candidate_urls(url)
        self.assertEqual(urls[0], "https://www.ti.com/lit/ds/symlink/lm62460-q1.pdf")
        self.assertEqual(urls[-1], url)
        self.assertEqual(datasheets.candidate_urls("https://www.st.com/resource/en/datasheet/stm32l412cb.pdf"),
                         ["https://www.st.com/resource/en/datasheet/stm32l412cb.pdf"])


class ProjectCopyTests(unittest.TestCase):
    """Datasheets that came from the shared cache or a download are copied into the project; missing ones are
    listed in datasheets/missed/MISSED.md, and a PDF dropped there is filed on the next run."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.project, self.cache = root / "board", root / "cache"
        self.project.mkdir()
        self.cache.mkdir()
        self.cached = self.cache / "abc.pdf"
        self.cached.write_bytes(b"%PDF-1.4 cached\n")

    def tearDown(self):
        self.tmp.cleanup()

    def report(self, *results):
        return {"results": list(results)}

    def test_copy_and_missed_list(self):
        sha = datasheets.sha256_file(self.cached)
        report = self.report(
            {"mpn": "TPD4E02B04QDQARQ1", "references": ["D2"], "status": "found", "source": "downloaded",
             "path": str(self.cached), "sha256": sha},
            {"mpn": "BAT54C-QR", "references": ["D37", "D38"], "status": "missing", "url": "https://x/BAT54C-Q.pdf",
             "reason": "download failed: HTTP Error 403: Forbidden. Put the PDF into the project docs folder (from x)"},
            {"mpn": "LP5912", "references": ["U1"], "status": "found", "source": "project_docs",
             "path": str(self.project / "Docs" / "lp5912.pdf"), "sha256": "x"})
        saved = datasheets.save_to_project(report, self.project)
        folder = self.project / "datasheets"
        self.assertEqual(saved["copied"], ["TPD4E02B04QDQARQ1"])  # project docs are left where they are
        self.assertTrue((folder / "TPD4E02B04QDQARQ1.pdf").is_file())
        listing = (folder / "missed" / "MISSED.md").read_text()
        self.assertIn("| BAT54C-QR | D37, D38 | https://x/BAT54C-Q.pdf | download failed: HTTP Error 403: Forbidden |", listing)
        self.assertEqual(datasheets.save_to_project(report, self.project)["copied"], [])  # same file: not copied again

    def test_pdf_dropped_into_missed_is_filed_and_the_list_goes_away(self):
        missed = self.project / "datasheets" / "missed"
        missed.mkdir(parents=True)
        (missed / "MISSED.md").write_text("old list")
        dropped = missed / "BAT54C-QR datasheet.pdf"
        dropped.write_bytes(b"%PDF-1.4 owner\n")
        report = self.report({"mpn": "BAT54C-QR", "references": ["D37"], "status": "found", "source": "project_docs",
                              "path": str(dropped), "sha256": "x"})
        saved = datasheets.save_to_project(report, self.project)
        self.assertEqual(saved["moved_from_missed"], ["BAT54C-QR"])
        self.assertTrue((self.project / "datasheets" / "BAT54C-QR.pdf").is_file())
        self.assertFalse(missed.exists())  # list deleted, folder empty -> removed
        self.assertEqual(report["results"][0]["path"], str(self.project / "datasheets" / "BAT54C-QR.pdf"))

    def test_safe_file_names(self):
        self.assertEqual(datasheets.safe_name("ABS07AIG-32.768KHZ-6-T"), "ABS07AIG-32.768KHZ-6-T")
        self.assertEqual(datasheets.safe_name("TPS 5430/DDA"), "TPS_5430_DDA")
