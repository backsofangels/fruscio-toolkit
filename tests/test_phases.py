"""Per-phase tests plus whole-chain invariants. Run: python -m unittest tests.test_phases"""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from fruscio_toolkit.conformance import check_epub, visible_text
from fruscio_toolkit.core import PipelineReport
from fruscio_toolkit.pipeline.phase0 import Phase0Analyzer
from fruscio_toolkit.pipeline.phase1 import run_phase1
from fruscio_toolkit.pipeline.phase2 import run_phase2
from fruscio_toolkit.pipeline.phase3 import run_phase3
from fruscio_toolkit.pipeline.phase4 import run_phase4
from fruscio_toolkit.pipeline.phase5 import run_phase5
from fruscio_toolkit.pipeline.phase6 import run_phase6
from fruscio_toolkit.pipeline.phase7 import run_phase7
from tests.builders import build_epub, epub_problems, numbered_points, page, toc_hrefs

H_BOOK = {
    "ch1.xhtml": page('<h2 id="a">Capitolo I</h2><p>"Ciao" disse l\'uomo.</p>'),
    "ch2.xhtml": page('<h2 id="b">Capitolo II</h2><p>Testo.</p>'),
}
FLAT_BOOK = {  # no h tags: headings only as styled paragraphs
    "ch1.xhtml": page('<p class="chapter">Capitolo I</p><p>Testo uno.</p>'),
    "ch2.xhtml": page('<p class="chapter">Capitolo II</p><p>Testo due.</p>'),
}
CSS = {"css/a.css": "body { margin: 0 }\n", "css/b.css": "p { color: red }\n"}


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def book(self, name="in.epub", chapters=None, **kw) -> str:
        return build_epub(self.tmp / name, chapters or H_BOOK, **kw)

    def out(self, name="out.epub") -> str:
        return str(self.tmp / name)

    def read(self, epub: str, name: str) -> str:
        with ZipFile(epub) as zf:
            return zf.read(name).decode("utf-8")

    def analyze(self, epub: str) -> PipelineReport:
        return Phase0Analyzer(epub).analyze()


class TestPhase0(Base):
    def test_version_language_and_spine_of_a_book_in_a_subfolder(self):
        r = self.analyze(self.book(opf_dir="OEBPS", version="3.0", language="it"))
        self.assertEqual((r.epub_version, r.language, r.spine_items), ("3.0", "it", 2))
        self.assertEqual(r.validation_errors, [])

    def test_toc_format_detection(self):
        pts = numbered_points(("Uno", "ch1.xhtml"))
        nav = '<li><a href="ch1.xhtml">Uno</a></li>'
        self.assertEqual(self.analyze(self.book("none.epub")).original_toc_format, "none")
        self.assertEqual(self.analyze(self.book("ncx.epub", ncx_points=pts)).original_toc_format, "ncx")
        self.assertEqual(self.analyze(self.book("nav.epub", version="3.0", nav_items=nav)).original_toc_format, "nav")
        both = self.analyze(self.book("both.epub", version="3.0", nav_items=nav, ncx_points=pts))
        self.assertEqual(both.original_toc_format, "both")

    def test_ncx_entries_counted_with_the_opf_in_a_subfolder(self):
        r = self.analyze(self.book(opf_dir="OEBPS", ncx_points=numbered_points(("A", "ch1.xhtml"), ("B", "ch2.xhtml"))))
        self.assertEqual(r.original_toc_entries, 2)

    def test_markup_quality_classes(self):
        flat_toc = numbered_points(("Capitolo I", "ch1.xhtml"))
        self.assertEqual(self.analyze(self.book("a.epub", FLAT_BOOK)).markup_quality, "no_markup")
        self.assertEqual(self.analyze(self.book("b.epub", FLAT_BOOK, ncx_points=flat_toc)).markup_quality, "flat_calibre")
        self.assertEqual(self.analyze(self.book("c.epub", H_BOOK)).markup_quality, "partial")

    def test_fixed_layout_is_detected_and_gets_a_smaller_plan(self):
        for n, meta in enumerate((
            '<meta property="rendition:layout">pre-paginated</meta>',  # EPUB3 spelling
            '<meta property="rendition:layout" content="pre-paginated"/>',
        )):
            r = self.analyze(self.book(f"fl{n}.epub", version="3.0", metadata=meta))
            self.assertTrue(r.fixed_layout, meta)
            self.assertEqual(r.recommended_phases, ["1", "4", "7"])
        reflowable = '<meta property="rendition:layout">reflowable</meta>'
        self.assertFalse(self.analyze(self.book("rf.epub", version="3.0", metadata=reflowable)).fixed_layout)

    def test_rtl_from_spine_direction(self):
        self.assertTrue(self.analyze(self.book(spine_attrs='page-progression-direction="rtl"')).rtl)

    def test_drm_aborts_the_plan_but_font_obfuscation_does_not(self):
        enc = "META-INF/encryption.xml"
        def book(name, algorithm):
            xml = ('<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
                   'xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData>'
                   f'<enc:EncryptionMethod Algorithm="{algorithm}"/></enc:EncryptedData></encryption>')
            return self._add(self.book(name), enc, xml)
        drm = self.analyze(book("drm.epub", "http://www.w3.org/2001/04/xmlenc#aes128-cbc"))
        self.assertTrue(drm.drm)
        self.assertEqual(drm.recommended_phases, [])
        self.assertFalse(self.analyze(book("font.epub", "http://www.idpf.org/2008/embedding")).drm)

    def _add(self, path: str, entry: str, text: str) -> str:
        with ZipFile(path, "a") as zf:
            zf.writestr(entry, text)
        return path

    def test_not_a_zip_reports_an_error_instead_of_raising(self):
        bad = self.tmp / "bad.epub"
        bad.write_bytes(b"not a zip")
        r = self.analyze(str(bad))
        self.assertTrue(r.validation_errors)


class TestPhases(Base):
    def run_phase(self, fn, src, *args) -> tuple[bool, PipelineReport, str]:
        report = PipelineReport(input=src)
        out = self.out()
        return fn(src, out, report, *args), report, out

    def test_every_phase_leaves_the_input_untouched_and_emits_a_valid_book(self):
        src = self.book(opf_dir="OEBPS", css=CSS, ncx_points=numbered_points(("A", "ch1.xhtml#a"), ("B", "ch2.xhtml#b")))
        before = sha(src)
        for n, fn in enumerate((run_phase1, run_phase2, run_phase4, run_phase5, run_phase6), 1):
            with self.subTest(phase=fn.__name__):
                ok, report, out = self.run_phase(fn, src)
                self.assertTrue(ok, report.validation_errors)
                self.assertEqual(epub_problems(out), [])
                self.assertEqual(sha(src), before, "input was modified")

    def test_phase1_keeps_the_text(self):
        ok, _, out = self.run_phase(run_phase1, self.book())
        self.assertTrue(ok)
        text = self.read(out, "ch1.xhtml")
        self.assertIn("Capitolo I", text)
        self.assertIn("disse", text)

    def test_phase2_turns_styled_paragraphs_into_headings(self):
        ok, report, out = self.run_phase(run_phase2, self.book(chapters=FLAT_BOOK))
        self.assertTrue(ok)
        self.assertTrue(report.detection_sources, "no heading source recorded")
        self.assertRegex(self.read(out, "ch1.xhtml"), r"<h[1-6][^>]*>\s*Capitolo I\s*</h[1-6]>")

    def test_phase2_is_idempotent_on_a_book_that_already_has_headings(self):
        _, _, once = self.run_phase(run_phase2, self.book())
        report = PipelineReport(input=once)
        twice = self.out("twice.epub")
        self.assertTrue(run_phase2(once, twice, report))
        self.assertEqual(self.read(once, "ch1.xhtml").count("<h2"), self.read(twice, "ch1.xhtml").count("<h2"))

    def test_phase3_is_skipped_without_phase2_and_writes_nothing(self):
        ok, report, out = self.run_phase(run_phase3, self.book())
        self.assertFalse(ok)
        self.assertFalse(Path(out).exists())
        self.assertTrue(any("requires Phase 2" in w for w in report.warnings))

    def test_phase3_after_phase2_keeps_the_spine(self):
        src = self.book(chapters={"ch1.xhtml": page("<h1>Uno</h1><p>a</p><h1>Due</h1><p>b</p>")})
        report = PipelineReport(input=src, phases_run=["2"])
        out = self.out()
        self.assertTrue(run_phase3(src, out, report))
        self.assertEqual(epub_problems(out), [])
        self.assertEqual(self.read(out, "content.opf").count("<itemref"), 1)

    def test_phase4_builds_nav_and_ncx_from_headings_with_the_opf_in_a_subfolder(self):
        ok, report, out = self.run_phase(run_phase4, self.book(opf_dir="OEBPS"))
        self.assertTrue(ok)
        self.assertEqual(report.rebuilt_toc_entries, 2)
        self.assertEqual([h.partition("#")[0] for h in toc_hrefs(out)], ["ch1.xhtml", "ch2.xhtml"])
        self.assertEqual(epub_problems(out), [])

    def test_phase4_escapes_titles(self):
        chapters = {"ch1.xhtml": page('<h2 id="a">Tom &amp; Jerry &lt;1&gt;</h2>')}
        _, _, out = self.run_phase(run_phase4, self.book(chapters=chapters))
        self.assertIn("Tom &amp; Jerry &lt;1&gt;", self.read(out, "nav.xhtml"))

    def test_phase4_is_idempotent(self):
        _, _, once = self.run_phase(run_phase4, self.book())
        twice = self.out("twice.epub")
        self.assertTrue(run_phase4(once, twice, PipelineReport(input=once)))
        self.assertEqual(toc_hrefs(once), toc_hrefs(twice))

    def test_phase4_title_whitespace_is_collapsed(self):
        chapters = {"ch1.xhtml": page('<h2 id="a">  Capitolo\n   I  </h2>')}
        _, _, out = self.run_phase(run_phase4, self.book(chapters=chapters))
        self.assertIn(">Capitolo I<", self.read(out, "nav.xhtml"))

    def test_phase5_is_idempotent_and_keeps_markup(self):
        _, _, once = self.run_phase(run_phase5, self.book(), "it")
        twice = self.out("twice.epub")
        self.assertTrue(run_phase5(once, twice, PipelineReport(input=once), "it"))
        self.assertEqual(self.read(once, "ch1.xhtml"), self.read(twice, "ch1.xhtml"))
        self.assertIn("<h2", self.read(once, "ch1.xhtml"))

    def test_phase5_italian_rules_leave_the_xml_declaration_and_doctype_alone(self):
        doc = ('<?xml version="1.0" encoding="utf-8"?>\n'
               '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">\n'
               '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
               '<body><p>"citato" davvero ?</p></body></html>')
        ok, _, out = self.run_phase(run_phase5, self.book(chapters={"ch1.xhtml": doc}), "it")
        self.assertTrue(ok)
        text = self.read(out, "ch1.xhtml")
        self.assertIn('<?xml version="1.0" encoding="utf-8"?>', text)
        self.assertIn('"-//W3C//DTD XHTML 1.1//EN"', text)
        self.assertIn("«citato»", text)
        self.assertEqual([p for p in check_epub(out) if p.rule == "xhtml.not-wellformed"], [])

    def test_phase2_does_not_invent_a_heading_from_the_document_title(self):
        chapters = {"ch1.xhtml": page("<p>solo testo</p>", head="<title>Copertina</title>")}
        src = self.book(chapters=chapters)
        ok, _, out = self.run_phase(run_phase2, src)
        self.assertTrue(ok)
        self.assertEqual(visible_text(self.read(out, "ch1.xhtml").encode()), "solotesto")

    def test_phase2_output_is_well_formed_when_it_adds_epub_type(self):
        ok, _, out = self.run_phase(run_phase2, self.book(chapters=FLAT_BOOK))
        self.assertTrue(ok)
        self.assertEqual([p for p in check_epub(out) if p.rule == "xhtml.not-wellformed"], [])

    def test_phase6_merges_stylesheets_and_registers_the_result(self):
        ok, _, out = self.run_phase(run_phase6, self.book(css=CSS))
        self.assertTrue(ok)
        with ZipFile(out) as zf:
            css = zf.read("css/style.css").decode()
        self.assertIn("margin", css)
        self.assertIn("color:red", css.replace(" ", ""))
        self.assertIn("css/style.css", self.read(out, "content.opf"))
        self.assertEqual(epub_problems(out), [])

    def test_phase6_without_any_css_still_gives_a_valid_book(self):
        ok, _, out = self.run_phase(run_phase6, self.book())
        self.assertTrue(ok)
        self.assertEqual(epub_problems(out), [])

    def test_phase_returns_false_on_a_missing_input_without_raising(self):
        for fn in (run_phase1, run_phase2, run_phase4, run_phase5, run_phase6):
            with self.subTest(fn=fn.__name__):
                ok, report, _ = self.run_phase(fn, str(self.tmp / "missing.epub"))
                self.assertFalse(ok)
                self.assertTrue(report.validation_errors)


class TestPhase7(Base):
    def test_report_json_is_written_and_has_the_toc_counts(self):
        src = self.book(ncx_points=numbered_points(("A", "ch1.xhtml#a"), ("B", "ch2.xhtml#b")))
        report = self.analyze(src)
        path = self.tmp / "p7.json"
        self.assertTrue(run_phase7(src, str(path), report))
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["original_toc_entries"], 2)
        self.assertIn("7", report.phases_run)

    def test_f1_is_one_against_itself_and_lower_against_a_different_toc(self):
        pts = numbered_points(("Capitolo I", "ch1.xhtml#a"), ("Capitolo II", "ch2.xhtml#b"))
        src = self.book("a.epub", ncx_points=pts)
        report = PipelineReport(input=src)
        self.assertTrue(run_phase7(src, str(self.tmp / "r1.json"), report, src))
        self.assertEqual(report.f1_score, 1.0)
        # F1 compares the files the TOC points to, so the other book's TOC must reach other files
        other = self.book("b.epub", ncx_points=numbered_points(("Capitolo I", "ch1.xhtml#a")))
        report2 = PipelineReport(input=other)
        self.assertTrue(run_phase7(other, str(self.tmp / "r2.json"), report2, src))
        self.assertLess(report2.f1_score, 1.0)


class TestChain(Base):
    """Phases 1,2,4,5,6 back to back: what the CLI does by default."""

    def chain(self, src: str) -> tuple[str, PipelineReport]:
        report, current = PipelineReport(input=src), src
        for n, fn in ((1, run_phase1), (2, run_phase2), (4, run_phase4), (5, run_phase5), (6, run_phase6)):
            out = self.out(f"p{n}_{Path(src).stem}.epub")
            self.assertTrue(fn(current, out, report), f"phase {n}: {report.validation_errors}")
            current = out
        return current, report

    def test_chain_keeps_every_chapter_heading_in_the_toc(self):
        out, report = self.chain(self.book(opf_dir="OEBPS", css=CSS))
        self.assertEqual(epub_problems(out), [])
        self.assertEqual(len(toc_hrefs(out)), 2)

    def test_chain_never_drops_toc_entries_on_flat_markup(self):
        pts = numbered_points(("Capitolo I", "ch1.xhtml"), ("Capitolo II", "ch2.xhtml"), ("Fine", "ch2.xhtml"))
        out, _ = self.chain(self.book(chapters=FLAT_BOOK, ncx_points=pts))
        self.assertGreaterEqual(len(toc_hrefs(out)), 3)
        self.assertEqual(epub_problems(out), [])

    def test_chain_output_survives_a_second_pass(self):
        out, _ = self.chain(self.book("in.epub"))
        again, _ = self.chain(out)
        self.assertEqual(epub_problems(again), [])
        self.assertEqual(len(toc_hrefs(again)), len(toc_hrefs(out)))


if __name__ == "__main__":
    unittest.main()
