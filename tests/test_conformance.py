"""Conformance rules, repairs and the text guard. Run: python -m unittest tests.test_conformance"""

import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from fruscio_toolkit import conformance
from fruscio_toolkit.conformance import (
    Book, TextGuard, check_epub, fingerprint, repair_epub, run_repair, visible_text,
)
from fruscio_toolkit.core import PipelineReport
from tests.builders import build_epub, epub_problems, numbered_points, page

BOOK = {
    "ch1.xhtml": page('<h2 id="a">Capitolo I</h2><p>Testo uno.</p>'),
    "ch2.xhtml": page('<h2 id="b">Capitolo II</h2><p>Testo due.</p>'),
}


def rules(problems) -> set[str]:
    return {p.rule for p in problems}


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def book(self, name="in.epub", chapters=None, **kw) -> str:
        return build_epub(self.tmp / name, chapters or BOOK, **kw)

    def rewrite(self, path: str, changes: dict) -> str:
        """Replace (bytes/str) or delete (None) entries, keeping mimetype first."""
        with ZipFile(path) as zf:
            data = {i.filename: zf.read(i.filename) for i in zf.infolist() if not i.is_dir()}
        for name, value in changes.items():
            if value is None:
                data.pop(name, None)
            else:
                data[name] = value.encode("utf-8") if isinstance(value, str) else value
        with ZipFile(path, "w") as zf:
            zf.writestr("mimetype", data.pop("mimetype", b"application/epub+zip"), compress_type=ZIP_STORED)
            for name, value in data.items():
                zf.writestr(name, value, compress_type=ZIP_DEFLATED)
        return path

    def opf(self, path: str) -> str:
        with ZipFile(path) as zf:
            return zf.read("content.opf").decode("utf-8")

    def edit_opf(self, path: str, old: str, new: str) -> str:
        text = self.opf(path)
        self.assertIn(old, text)
        return self.rewrite(path, {"content.opf": text.replace(old, new)})

    def repair(self, src: str) -> tuple:
        out = str(self.tmp / "out.epub")
        return repair_epub(src, out), out

    def read(self, epub: str, name: str) -> str:
        with ZipFile(epub) as zf:
            return zf.read(name).decode("utf-8")


class TestCleanBook(Base):
    def test_a_valid_book_has_no_problems_and_is_copied_unchanged(self):
        src = self.book(ncx_points=numbered_points(("A", "ch1.xhtml#a"), ("B", "ch2.xhtml#b")))
        self.assertEqual(check_epub(src), [])
        result, out = self.repair(src)
        self.assertEqual(result.fixed, [])
        self.assertEqual(Path(out).read_bytes(), Path(src).read_bytes())

    def test_repair_is_idempotent(self):
        src = self.book()
        self.edit_opf(src, 'idref="c1"', 'idref="ghost"')
        first, out = self.repair(src)
        self.assertTrue(first.fixed)
        again = str(self.tmp / "again.epub")
        self.assertEqual(repair_epub(out, again).fixed, [])
        self.assertEqual(check_epub(again), [])


class TestContainer(Base):
    def test_not_a_zip_and_missing_container_are_fatal_and_write_nothing(self):
        (self.tmp / "bad.epub").write_bytes(b"nope")
        result, out = self.repair(str(self.tmp / "bad.epub"))
        self.assertEqual(rules(result.remaining), {"zip.unreadable"})
        self.assertFalse(Path(out).exists())
        noc = self.rewrite(self.book("noc.epub"), {"META-INF/container.xml": None})
        self.assertEqual(rules(check_epub(noc)), {"container.missing"})

    def test_mimetype_misplaced_compressed_or_wrong_is_rewritten(self):
        src = str(self.tmp / "m.epub")
        with ZipFile(src, "w", compression=ZIP_DEFLATED) as zf:
            with ZipFile(self.book("ok.epub")) as ok:
                for name in ok.namelist():
                    if name != "mimetype":
                        zf.writestr(name, ok.read(name))
            zf.writestr("mimetype", "application/epub+zip\n")
        self.assertEqual(rules(check_epub(src)), {"mimetype"})
        result, out = self.repair(src)
        self.assertEqual(epub_problems(out), [])
        self.assertEqual(check_epub(out), [])


class TestManifestAndSpine(Base):
    def test_missing_file_is_dropped_with_its_spine_entry_and_cover_meta(self):
        src = self.book(metadata='<meta name="cover" content="c1"/>')
        self.rewrite(src, {"ch2.xhtml": None})
        self.assertEqual(rules(check_epub(src)), {"manifest.missing-file"})
        result, out = self.repair(src)
        opf = self.read(out, "content.opf")
        self.assertNotIn('id="c1"', opf)
        self.assertNotIn('idref="c1"', opf)
        self.assertNotIn('name="cover"', opf)
        self.assertEqual(check_epub(out), [])

    def test_percent_encoded_href_resolves(self):
        src = self.book(chapters={"my file.xhtml": page("<p>x</p>")})
        self.edit_opf(src, 'href="my file.xhtml"', 'href="my%20file.xhtml"')
        self.assertEqual(check_epub(src), [])

    def test_case_mismatch_fixes_the_href_not_the_file(self):
        src = self.book()
        self.edit_opf(src, 'href="ch1.xhtml"', 'href="CH1.xhtml"')
        self.assertEqual(rules(check_epub(src)), {"manifest.case"})
        _, out = self.repair(src)
        self.assertIn('href="ch1.xhtml"', self.read(out, "content.opf"))

    def test_unlisted_file_is_added_junk_is_removed_unknown_is_only_reported(self):
        src = self.rewrite(self.book(), {"extra.css": "p{}", ".DS_Store": b"x", "data.bin": b"x"})
        found = {p.rule + ":" + p.file for p in check_epub(src)}
        self.assertEqual(found, {"manifest.unlisted:extra.css", "manifest.junk:.DS_Store", "manifest.unlisted:data.bin"})
        result, out = self.repair(src)
        self.assertRegex(self.read(out, "content.opf"), r'href="extra\.css"[^>]*media-type="text/css"|media-type="text/css"[^>]*href="extra\.css"')
        with ZipFile(out) as zf:
            self.assertNotIn(".DS_Store", zf.namelist())
        self.assertEqual({p.file for p in result.remaining}, {"data.bin"})

    def test_media_type_is_corrected_from_the_extension(self):
        src = self.book(css={"s.css": "p{}"})
        self.edit_opf(src, 'media-type="text/css"', 'media-type="text/plain"')
        self.edit_opf(src, 'href="ch1.xhtml" media-type="application/xhtml+xml"', 'href="ch1.xhtml" media-type="text/html"')
        self.assertEqual(rules(check_epub(src)), {"manifest.media-type"})
        _, out = self.repair(src)
        self.assertEqual(check_epub(out), [])

    def test_spine_idref_without_manifest_item_is_removed(self):
        src = self.edit_opf(self.book(), 'idref="c1"', 'idref="ghost"')
        _, out = self.repair(src)
        self.assertNotIn("ghost", self.read(out, "content.opf"))

    def test_spine_toc_points_to_the_ncx(self):
        src = self.book(ncx_points=numbered_points(("A", "ch1.xhtml")))
        self.edit_opf(src, 'toc="ncx"', 'toc="wrong"')
        self.assertIn("spine.toc", rules(check_epub(src)))
        _, out = self.repair(src)
        self.assertIn('toc="ncx"', self.read(out, "content.opf"))

    def test_duplicate_manifest_id_is_reported_not_guessed(self):
        src = self.edit_opf(self.book(), 'id="c1"', 'id="c0"')
        self.assertIn("manifest.duplicate-id", {p.rule for p in check_epub(src) if not p.fixable})


class TestMetadata(Base):
    def test_missing_identifier_gets_a_uuid_and_empty_extras_go(self):
        src = self.book()
        self.edit_opf(src, '<dc:identifier id="uid">x</dc:identifier>', '<dc:identifier id="uid"></dc:identifier><dc:identifier></dc:identifier>')
        self.assertEqual(rules(check_epub(src)), {"metadata.identifier"})
        _, out = self.repair(src)
        opf = self.read(out, "content.opf")
        self.assertRegex(opf, r"urn:uuid:[0-9a-f-]{36}")
        self.assertEqual(check_epub(out), [])

    def test_existing_identifier_is_reused_not_replaced(self):
        src = self.book()
        self.edit_opf(src, 'unique-identifier="uid"', 'unique-identifier="nope"')
        _, out = self.repair(src)
        self.assertIn('unique-identifier="uid"', self.read(out, "content.opf"))
        self.assertNotIn("urn:uuid", self.read(out, "content.opf"))

    def test_epub3_gets_a_modified_date(self):
        src = self.book()
        self.edit_opf(src, '<meta property="dcterms:modified">2020-01-01T00:00:00Z</meta>', "")
        self.assertIn("metadata.modified", rules(check_epub(src)))
        _, out = self.repair(src)
        self.assertRegex(self.read(out, "content.opf"), r'dcterms:modified">\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ<')

    def test_title_and_language_are_never_invented(self):
        src = self.book()
        self.edit_opf(src, "<dc:title>T</dc:title>", "")
        self.edit_opf(src, "<dc:language>en</dc:language>", "")
        found = {p.rule: p for p in check_epub(src)}
        self.assertFalse(found["metadata.title"].fixable)
        self.assertFalse(found["metadata.language"].fixable)

    def test_undetermined_language_is_a_warning(self):
        src = self.book(language="UND")
        (problem,) = [p for p in check_epub(src) if p.rule == "metadata.language"]
        self.assertEqual(problem.severity, "warning")


class TestLanguage(Base):
    def lang_of(self, epub):
        return re.findall(r"<dc:language>([^<]*)</dc:language>", self.read(epub, "content.opf"))

    def test_und_is_replaced_only_when_a_language_is_given(self):
        src = self.book(language="UND")
        repair_epub(src, str(self.tmp / "a.epub"), None)
        self.assertEqual(self.lang_of(str(self.tmp / "a.epub")), ["UND"])
        repair_epub(src, str(self.tmp / "b.epub"), "it")
        self.assertEqual(self.lang_of(str(self.tmp / "b.epub")), ["it"])

    def test_a_missing_language_is_added(self):
        src = self.book()
        self.edit_opf(src, "<dc:language>en</dc:language>", "")
        repair_epub(src, str(self.tmp / "c.epub"), "it")
        self.assertEqual(self.lang_of(str(self.tmp / "c.epub")), ["it"])

    def test_a_valid_language_is_never_overwritten(self):
        src = self.book(language="fr")
        repair_epub(src, str(self.tmp / "d.epub"), "it")
        self.assertEqual(self.lang_of(str(self.tmp / "d.epub")), ["fr"])


class TestEpub3(Base):
    def test_epub2_package_and_doctype_are_upgraded(self):
        doc = ('<?xml version="1.0"?><!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" '
               '"http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd"><html xmlns="http://www.w3.org/1999/xhtml">'
               '<head><title>T</title></head><body><p>x</p></body></html>')
        src = self.book(version="2.0", chapters={"c.xhtml": doc})
        self.assertEqual(rules(check_epub(src)), {"epub3.version", "epub3.doctype"})
        _, out = self.repair(src)
        self.assertEqual(check_epub(out), [])
        self.assertIn('version="3.0"', self.read(out, "content.opf"))
        self.assertIn("dcterms:modified", self.read(out, "content.opf"))
        self.assertIn("<!DOCTYPE html>", self.read(out, "c.xhtml"))
        self.assertNotIn("XHTML 1.1", self.read(out, "c.xhtml"))

    def test_dates_are_put_in_the_form_epub_accepts(self):
        for given, expected in [("2010-02-28 00:00:00+01:00", "2010-02-28T00:00:00+01:00"),
                                ("2010-02-28 10:30:00 +0100", "2010-02-28T10:30:00+01:00"),
                                ("2010-02-28", None), ("2010", None)]:
            with self.subTest(given=given):
                src = self.book(f"d{abs(hash(given))}.epub", metadata=f"<dc:date>{given}</dc:date>")
                found = [p for p in check_epub(src) if p.rule == "metadata.date"]
                if expected is None:
                    self.assertEqual(found, [])
                    continue
                _, out = self.repair(src)
                self.assertIn(f">{expected}<", self.read(out, "content.opf"))

    def test_opf_attributes_become_refining_meta_and_the_prefix_is_not_printed(self):
        ns = 'xmlns:opf="http://www.idpf.org/2007/opf"'
        meta = (f'<dc:creator {ns} opf:role="aut" opf:file-as="Verne, Jules">Jules Verne</dc:creator>'
                f'<dc:date {ns} opf:event="creation">2012-01-27</dc:date><dc:date {ns} opf:event="publication">2009</dc:date>')
        src = self.book(metadata=meta)
        self.assertEqual(rules(check_epub(src)) & {"epub3.opf-attributes"}, {"epub3.opf-attributes"})
        _, out = self.repair(src)
        opf = self.read(out, "content.opf")
        self.assertNotIn("opf:role", opf)
        self.assertRegex(opf, r'refines="#creator-1"[^>]*property="role"|property="role"[^>]*refines="#creator-1"')
        self.assertIn("file-as", opf)
        self.assertEqual(opf.count("<dc:date"), 1)
        self.assertIn('name="date-publication"', opf)
        self.assertNotRegex(opf, r"</?opf:")
        self.assertEqual(check_epub(out), [])

    def test_guide_references_lose_dead_fragments_or_go(self):
        src = self.book()
        self.edit_opf(src, "</package>", '<guide><reference href="ch1.xhtml#gone" type="text"/><reference href="nope.xhtml" type="cover"/></guide></package>')
        self.assertEqual(rules(check_epub(src)), {"guide.broken"})
        _, out = self.repair(src)
        opf = self.read(out, "content.opf")
        self.assertIn('href="ch1.xhtml"', opf)
        self.assertNotIn("nope.xhtml", opf)

    def test_empty_title_and_wrong_charset_meta_are_fixed_in_the_head_only(self):
        doc = ('<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title></title>'
               '<meta http-equiv="Content-Type" content="http://www.w3.org/1999/xhtml; charset=utf-8"/></head>'
               '<body><p>testo</p></body></html>')
        src = self.book(chapters={"c.xhtml": doc})
        self.assertEqual(rules(check_epub(src)), {"epub3.empty-title", "epub3.charset-meta"})
        _, out = self.repair(src)
        fixed = self.read(out, "c.xhtml")
        self.assertIn("<title>T</title>", fixed)
        self.assertIn('content="text/html; charset=utf-8"', fixed)
        self.assertEqual(check_epub(out), [])

    def test_an_unreadable_date_is_a_warning_and_is_left_alone(self):
        src = self.book(metadata="<dc:date>ieri sera</dc:date>")
        (problem,) = [p for p in check_epub(src) if p.rule == "metadata.date"]
        self.assertEqual((problem.severity, problem.fixable), ("warning", False))


class TestContentFiles(Base):
    def test_latin1_file_is_converted_and_the_declaration_follows(self):
        text = '<?xml version="1.0" encoding="iso-8859-1"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head><body><p>perché è così</p></body></html>'
        src = self.rewrite(self.book(), {"ch1.xhtml": text.encode("latin-1")})
        self.assertIn("encoding", rules(check_epub(src)))
        _, out = self.repair(src)
        fixed = self.read(out, "ch1.xhtml")
        self.assertIn("perché è così", fixed)
        self.assertIn('encoding="utf-8"', fixed)

    def test_named_html_entities_become_numeric_and_the_text_stays(self):
        src = self.rewrite(self.book(), {"ch1.xhtml": page("<p>a&nbsp;b &egrave; &amp; c</p>")})
        self.assertIn("xhtml.not-wellformed", rules(check_epub(src)))
        _, out = self.repair(src)
        self.assertEqual(check_epub(out), [])
        self.assertEqual(visible_text(self.read(out, "ch1.xhtml").encode()), visible_text(page("<p>a\u00a0b è & c</p>").encode()))

    def test_html4_soup_is_reparsed_into_xhtml_with_the_same_text(self):
        soup = "<html><head><title>T</title></head><body><p>uno<br>due<p>tre &copy; <b>forte</body></html>"
        src = self.rewrite(self.book(), {"ch1.xhtml": soup})
        result, out = self.repair(src)
        self.assertEqual(check_epub(out), [])
        fixed = self.read(out, "ch1.xhtml")
        self.assertIn('xmlns="http://www.w3.org/1999/xhtml"', fixed)
        self.assertEqual(visible_text(fixed.encode()), "unoduetre©forte")

    def test_epub_prefix_gets_declared(self):
        src = self.rewrite(self.book(), {"ch1.xhtml": '<html xmlns="http://www.w3.org/1999/xhtml"><body><section epub:type="chapter"><p>x</p></section></body></html>'})
        _, out = self.repair(src)
        self.assertEqual(check_epub(out), [])

    def test_broken_links_are_unwrapped_or_trimmed_and_good_ones_kept(self):
        body = (
            '<p><a href="ch2.xhtml#b">ok</a> <a href="gone.xhtml">no file</a> '
            '<a href="ch2.xhtml#missing">no anchor</a> <a href="#nowhere">self</a> '
            '<a href="CH2.xhtml">case</a> <a href="https://x.org/">web</a> <a id="y">plain</a></p>'
        )
        src = self.rewrite(self.book(), {"ch1.xhtml": page(body)})
        before = visible_text(page(body).encode())
        result, out = self.repair(src)
        fixed = self.read(out, "ch1.xhtml")
        self.assertIn('<a href="ch2.xhtml#b">ok</a>', fixed)
        self.assertNotIn("gone.xhtml", fixed)
        self.assertIn('<a href="ch2.xhtml">no anchor</a>', fixed)
        self.assertNotIn("#nowhere", fixed)
        self.assertIn('<a href="ch2.xhtml">case</a>', fixed)
        self.assertIn('<a href="https://x.org/">web</a>', fixed)
        self.assertIn('<a id="y">plain</a>', fixed)
        self.assertEqual(visible_text(fixed.encode()), before)
        self.assertEqual(check_epub(out), [])

    def test_duplicate_ids_and_missing_images_are_reported_only(self):
        src = self.rewrite(self.book(), {"ch1.xhtml": page('<p id="d">a</p><p id="d">b</p><img src="nope.png" alt=""/>')})
        found = {p.rule: p for p in check_epub(src)}
        self.assertFalse(found["xhtml.duplicate-id"].fixable)
        self.assertEqual(found["resource.missing"].severity, "warning")

    def test_dead_toc_links_are_a_warning_left_for_phase_4(self):
        src = self.book(ncx_points=numbered_points(("A", "ch1.xhtml#a"), ("B", "gone.xhtml")))
        (problem,) = [p for p in check_epub(src) if p.rule == "toc.broken-link"]
        self.assertEqual(problem.severity, "warning")
        self.assertFalse(problem.fixable)


class TestTextGuard(Base):
    def test_a_fix_that_changes_the_text_is_undone_and_reported(self):
        src = self.rewrite(self.book(), {"ch1.xhtml": page("<p>a&nbsp;b &egrave;</p>")})
        with mock.patch.object(conformance, "_make_wellformed", lambda data: page("<p>different</p>").encode()):
            result, out = self.repair(src)
        self.assertEqual([p.rule for p in result.remaining if p.reverted], ["xhtml.not-wellformed"])
        self.assertIn("&egrave;", self.read(out if Path(out).exists() else src, "ch1.xhtml"))

    def test_a_fix_that_cannot_be_applied_is_reported_not_raised(self):
        with mock.patch.object(conformance, "_make_wellformed", side_effect=conformance.RepairError("boom")):
            result, _ = self.repair(self.rewrite(self.book(), {"ch1.xhtml": "<p>&egrave;"}))
        self.assertTrue(any("boom" in p.message for p in result.remaining))

    def test_visible_text_ignores_markup_whitespace_scripts_and_the_head(self):
        a = page("<p>Ciao   <i>mondo</i></p><script>x()</script>", head="<title>one</title>").encode()
        b = page("<p>Ciao\n mondo</p>", head="<title>two</title>").encode()
        self.assertEqual(visible_text(a), visible_text(b))

    def test_fingerprint_is_stable_across_a_repack_and_changes_with_the_text(self):
        src = self.book()
        _, out = self.repair(self.edit_opf(self.book("x.epub"), 'idref="c1"', 'idref="ghost"'))
        self.assertEqual(fingerprint(src)[0] - fingerprint(out)[0], len("CapitoloIITestodue"))  # ghost spine entry dropped
        other = self.rewrite(self.book("o.epub"), {"ch1.xhtml": page("<p>altro</p>")})
        self.assertNotEqual(fingerprint(src), fingerprint(other))

    def test_guard_accepts_equal_rejects_changed_and_rebases(self):
        a, b = self.book("a.epub"), self.rewrite(self.book("b.epub"), {"ch1.xhtml": page("<p>altro</p>")})
        report = PipelineReport(input=a)
        guard = TextGuard(report, a)
        self.assertTrue(guard.accept("4", a))
        self.assertFalse(guard.accept("2", b))
        self.assertIn("Phase 2 discarded", report.warnings[-1])
        self.assertTrue(guard.accept("1", b, rebase=True))
        self.assertTrue(guard.accept("4", b))  # now the baseline

    def test_guard_lets_everything_through_when_it_cannot_read_the_book(self):
        (self.tmp / "bad.epub").write_bytes(b"x")
        self.assertTrue(TextGuard(PipelineReport(input="x"), str(self.tmp / "bad.epub")).accept("2", "whatever.epub"))


class TestRunRepair(Base):
    def test_step_records_repairs_on_the_report(self):
        src = self.edit_opf(self.book(), 'idref="c1"', 'idref="ghost"')
        report = PipelineReport(input=src)
        self.assertTrue(run_repair(src, str(self.tmp / "o.epub"), report))
        self.assertEqual(report.repairs, ["spine.bad-idref"])
        self.assertIn("R", report.phases_run)

    def test_step_fails_on_an_unreadable_book(self):
        (self.tmp / "bad.epub").write_bytes(b"nope")
        report = PipelineReport(input="x")
        self.assertFalse(run_repair(str(self.tmp / "bad.epub"), str(self.tmp / "o.epub"), report))


if __name__ == "__main__":
    unittest.main()
