import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter

from price_rag import index


ROOT = Path(__file__).resolve().parents[1]
PDFS = ROOT / "source" / "price-lists"
FUCHS = "Fee_schedule Fuchs & Colleagues 2025-01.pdf"
LEHMANN = "Fee_agreement_annex1_Lehmann.pdf"


class PriceIndexTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "pdfs"
        self.source.mkdir()
        self.database = Path(folder.name) / "prices.sqlite3"

    def cli(self, *args, success=True):
        result = subprocess.run(
            [sys.executable, "-m", "price_rag", "--db", str(self.database), *args],
            cwd=ROOT, capture_output=True, text=True,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        return result.stderr

    def build(self, *names):
        for name in names:
            shutil.copyfile(PDFS / name, self.source / name)
        return self.cli("build", "--pdf-dir", str(self.source))

    def test_bilingual_search_preserves_source_scope_and_vat_terms(self):
        self.build(FUCHS, LEHMANN)
        hits = self.cli("search", "Was kostet die Umsatzsteuervoranmeldung?", "--source", LEHMANN)
        self.assertEqual([(hit["source"], hit["page"]) for hit in hits], [(LEHMANN, 1)])
        self.assertIn("51.50 € per submission", hits[0]["text"])
        self.assertIn("All prices plus 19 % VAT", hits[0]["text"])
        self.assertIn("valid from 2025-01-01", hits[0]["text"])
        self.assertEqual(hits[0]["extraction"], "pdf_text")
        self.assertEqual(self.cli("search", "xxyzznonexistent", "--source", LEHMANN), [])
        self.assertIn("Unknown source", self.cli("search", "payroll", "--source", "missing.pdf", success=False))

    def test_failed_rebuild_preserves_index_and_successful_rebuild_removes_stale_sources(self):
        self.build(FUCHS, LEHMANN)
        (self.source / LEHMANN).write_bytes(b"corrupt PDF")
        self.assertIn(LEHMANN, self.cli("build", "--pdf-dir", str(self.source), success=False))
        self.assertEqual(len(self.cli("search", "VAT return", "--source", LEHMANN)), 1)
        (self.source / LEHMANN).unlink()
        self.assertEqual(self.build()["documents"], 1)
        self.assertIn("Unknown source", self.cli("search", "payroll", "--source", LEHMANN, success=False))

    def test_bookkeeping_search_recognizes_financial_accounting(self):
        name = "Zimmermann_Tax_Advisors_fees_2024.pdf"
        self.build(name)
        hits = self.cli("search", "Buchhaltung", "--source", name)
        self.assertEqual([(hit["source"], hit["page"]) for hit in hits], [(name, 1)])
        self.assertIn("Financial accounting", hits[0]["text"])

    def test_empty_source_allow_list_returns_no_evidence(self):
        self.build(FUCHS)
        self.assertTrue(index.search("VAT return", database=self.database))
        self.assertFalse(index.search("VAT return", database=self.database, source_paths=[]))

    def test_a_long_version_cannot_hide_a_competing_one_page_pdf(self):
        page = PdfReader(PDFS / FUCHS).pages[0]
        writer = PdfWriter()
        for _ in range(4):
            writer.add_page(page)
        writer.write(self.source / "payroll.pdf")
        self.build(FUCHS)
        hits = index.search("payroll", database=self.database, source_paths=[FUCHS, "payroll.pdf"], limit=2)
        self.assertEqual({hit["source"] for hit in hits}, {FUCHS, "payroll.pdf"})

    def test_index_keeps_duplicate_files_as_separate_citations(self):
        copy = self.source / "nested" / "copy.PDF"
        copy.parent.mkdir()
        shutil.copyfile(PDFS / FUCHS, copy)
        self.assertEqual(self.build(FUCHS)["documents"], 2)
        sources = self.cli("sources")
        self.assertEqual(sources[0]["sha256"], sources[1]["sha256"])
        self.assertEqual({hit["source"] for hit in self.cli("search", "VAT return")},
                         {FUCHS, "nested/copy.PDF"})

    def test_build_preserves_an_unrelated_database_path(self):
        self.database.write_bytes(b"unrelated data")
        shutil.copyfile(PDFS / FUCHS, self.source / FUCHS)
        self.assertIn("existing file", self.cli("build", "--pdf-dir", str(self.source), success=False))
        self.assertEqual(self.database.read_bytes(), b"unrelated data")

    def test_first_build_preserves_a_file_created_after_it_started(self):
        shutil.copyfile(PDFS / FUCHS, self.source / FUCHS)
        extract_text = index._extract_text

        def create_destination(pdf):
            self.database.write_bytes(b"other process output")
            return extract_text(pdf)

        with patch.object(index, "_extract_text", side_effect=create_destination):
            with self.assertRaises(FileExistsError):
                index.build(self.source, self.database)
        self.assertEqual(self.database.read_bytes(), b"other process output")

    @unittest.skipUnless(shutil.which("pdftoppm") and shutil.which("tesseract"), "OCR tools unavailable")
    def test_ocr_pages_are_searchable_and_blank_pages_are_counted(self):
        writer = PdfWriter()
        writer.add_blank_page(width=612, height=792)
        writer.write(self.source / "blank.pdf")
        summary = self.build("scan_9466.pdf")
        self.assertEqual(summary, {"documents": 2, "pages": 2, "pdf_text": 0, "ocr": 1, "unreadable": 1})
        hits = self.cli("search", "VAT return", "--source", "scan_9466.pdf")
        self.assertEqual([(hit["page"], hit["extraction"]) for hit in hits], [(1, "ocr")])
        self.assertIn("39.50 €", hits[0]["text"])
