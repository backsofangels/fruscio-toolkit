"""Tests for audit, CSV, skip-existing and in-place. Run: python -m unittest tests.test_features"""

import csv
import os
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from fruscio_toolkit.audit import audit_dir, save_audit_csv
from fruscio_toolkit.batch_processor import BatchProcessor
from fruscio_toolkit.core import PipelineReport
from fruscio_toolkit.core.epub_utils import install_output
from fruscio_toolkit.pipeline.phase4 import run_phase4
from tests.test_fixes import CONTAINER, make_epub

NO_HEADINGS = (
    '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
    "<body><p>testo</p></body></html>"
)
NCX_NS = "{http://www.daisy.org/z3986/2005/ncx/}"
FLAT_OPF = (
    '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="uid">'
    '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title>'
    '<dc:identifier id="uid">x</dc:identifier></metadata><manifest>'
    '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
    '<item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="c2" href="c2.xhtml" media-type="application/xhtml+xml"/>'
    '</manifest><spine toc="ncx"><itemref idref="c1"/><itemref idref="c2"/></spine></package>'
)
PHASES = "1,2,4"  # phase 4 adds nav.xhtml, so a processed book differs from its input


def point(n: int, label: str, src: str, children: str = "") -> str:
    return (f'<navPoint id="n{n}" playOrder="{n}"><navLabel><text>{label}</text></navLabel>'
            f'<content src="{src}"/>{children}</navPoint>')


def make_flat_epub_with_ncx(path: Path, nav_points: str) -> str:
    """Book with one real heading (c1 #a) and an NCX holding the given navPoint XML."""
    ncx = ('<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
           f'<navMap>{nav_points}</navMap></ncx>')
    page = ('<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
            '<body>{}</body></html>')
    files = {
        "mimetype": "application/epub+zip",
        "META-INF/container.xml": CONTAINER,
        "content.opf": FLAT_OPF,
        "toc.ncx": ncx,
        "c1.xhtml": page.format('<h2 id="a">Uno</h2><p id="b">testo</p>'),
        "c2.xhtml": page.format("<p>testo</p>"),
    }
    with ZipFile(path, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return str(path)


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

    def test_phase4_keeps_original_ncx_when_it_has_more_entries_than_headings(self):
        src = make_flat_epub_with_ncx(
            self.tmp / "in.epub",
            point(1, "Uno", "c1.xhtml#a")
            + point(2, "Due", "c1.xhtml#missing",          # anchor not in the file: link to the file
                    point(3, "Tre", "c2.xhtml"))            # nested under Due
            + point(4, "Gone", "c9.xhtml"),                  # file not in the book: dropped
        )
        out = str(self.tmp / "p4.epub")
        report = PipelineReport(input=src)
        self.assertTrue(run_phase4(src, out, report))
        self.assertEqual(report.rebuilt_toc_entries, 3)  # the book has only 1 heading
        with ZipFile(out) as zf:
            nav, ncx = zf.read("nav.xhtml").decode(), zf.read("toc.ncx")
        self.assertIn('href="c1.xhtml#a">Uno<', nav)
        self.assertIn('href="c1.xhtml">Due<', nav)
        self.assertIn('href="c2.xhtml">Tre<', nav)
        self.assertNotIn("Gone", nav)
        nav_map = ET.fromstring(ncx).find(NCX_NS + "navMap")
        self.assertEqual(len(nav_map), 2)  # Uno, Due at top level
        self.assertEqual(len(nav_map[1].findall(NCX_NS + "navPoint")), 1)  # Tre inside Due

    def test_phase4_prefers_headings_when_they_outnumber_the_ncx(self):
        src = make_epub(self.tmp / "in.epub")  # 2 h2 headings, no NCX
        out = str(self.tmp / "p4.epub")
        report = PipelineReport(input=src)
        self.assertTrue(run_phase4(src, out, report))
        self.assertEqual(report.rebuilt_toc_entries, 2)


if __name__ == "__main__":
    unittest.main()
