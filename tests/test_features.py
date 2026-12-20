"""Tests for audit, CSV, skip-existing and in-place. Run: python -m unittest tests.test_features"""

import csv
import os
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from nosferatu_fixer.audit import audit_dir, save_audit_csv
from nosferatu_fixer.batch_processor import BatchProcessor
from nosferatu_fixer.core.epub_utils import install_output
from tests.test_fixes import make_epub

NO_HEADINGS = (
    '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
    "<body><p>testo</p></body></html>"
)
PHASES = "1,2,4"  # phase 4 adds nav.xhtml, so a processed book differs from its input


class TestFeatures(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.books = self.tmp / "books"
        (self.books / "sub").mkdir(parents=True)

    def names(self, epub) -> list[str]:
        with ZipFile(epub) as zf:
            return zf.namelist()

    def test_audit_orders_worst_first_and_blocks_broken(self):
        make_epub(self.books / "good.epub")  # has headings
        make_epub(self.books / "sub" / "flat.epub", chapter=NO_HEADINGS)  # no headings, no TOC
        (self.books / "bad.epub").write_bytes(b"not a zip")
        rows = audit_dir(self.books)
        self.assertEqual([r.file for r in rows], ["bad.epub", str(Path("sub") / "flat.epub"), "good.epub"])
        self.assertEqual([r.severity for r in rows], ["blocked", "high", "medium"])
        self.assertIn("failed", rows[0].errors)

    def test_audit_csv_has_header_and_one_row_per_book(self):
        make_epub(self.books / "good.epub")
        out = self.tmp / "audit.csv"
        save_audit_csv(audit_dir(self.books), str(out))
        with open(out, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["file"] for r in rows], ["good.epub"])
        self.assertEqual(rows[0]["severity"], "medium")

    def test_batch_csv_and_skip_existing(self):
        make_epub(self.books / "a.epub")
        make_epub(self.books / "sub" / "b.epub")
        out = self.tmp / "out"
        first = BatchProcessor(self.books, out, phases=PHASES)
        first.process_batch()
        second = BatchProcessor(self.books, out, phases=PHASES, skip_existing=True)
        report = second.process_batch()
        self.assertEqual((report.skipped, report.processed_successful, report.processed_failed), (2, 0, 0))
        csv_path = self.tmp / "summary.csv"
        second.save_csv(str(csv_path))
        with open(csv_path, newline="", encoding="utf-8-sig") as f:
            self.assertEqual([r["status"] for r in csv.DictReader(f)], ["skipped", "skipped"])

    def test_skip_existing_reprocesses_when_input_is_newer(self):
        book = self.books / "a.epub"
        make_epub(book)
        out = self.tmp / "out"
        BatchProcessor(self.books, out, phases=PHASES).process_batch()
        output = out / "a-cleaned.epub"
        old = output.stat().st_mtime - 100
        os.utime(output, (old, old))  # output now older than the input
        report = BatchProcessor(self.books, out, phases=PHASES, skip_existing=True).process_batch()
        self.assertEqual((report.skipped, report.processed_successful), (0, 1))

    def test_in_place_keeps_original_as_orig_and_never_overwrites_it(self):
        book = self.books / "a.epub"
        make_epub(book)
        original = book.read_bytes()
        BatchProcessor(self.books, in_place=True, phases=PHASES).process_batch()
        orig = Path(str(book) + ".orig")
        self.assertEqual(orig.read_bytes(), original)
        self.assertIn("nav.xhtml", self.names(book))
        # a second run must keep the true original, not the already-fixed book
        BatchProcessor(self.books, in_place=True, phases=PHASES).process_batch()
        self.assertEqual(orig.read_bytes(), original)
        self.assertFalse(Path(str(book) + ".tmp").exists())

    def test_in_place_skip_existing_uses_the_orig_marker(self):
        make_epub(self.books / "a.epub")
        BatchProcessor(self.books, in_place=True, phases=PHASES).process_batch()
        report = BatchProcessor(self.books, in_place=True, phases=PHASES, skip_existing=True).process_batch()
        self.assertEqual(report.skipped, 1)

    def test_in_place_needs_no_output_dir_and_rejects_both(self):
        with self.assertRaises(ValueError):
            BatchProcessor(self.books, self.tmp / "out", in_place=True)
        with self.assertRaises(ValueError):
            BatchProcessor(self.books)

    def test_install_output_backup_and_atomic_replace(self):
        dst, src = self.tmp / "d.epub", self.tmp / "s.epub"
        dst.write_bytes(b"old")
        src.write_bytes(b"new")
        install_output(str(src), str(dst), backup=True)
        self.assertEqual((dst.read_bytes(), (self.tmp / "d.epub.orig").read_bytes()), (b"new", b"old"))
        self.assertFalse((self.tmp / "d.epub.tmp").exists())


if __name__ == "__main__":
    unittest.main()
