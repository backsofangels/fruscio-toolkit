"""End-to-end CLI tests: main.py run as a subprocess in a scratch folder. Run: python -m unittest tests.test_cli"""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from fruscio_toolkit.conformance import check_epub
from tests.builders import build_epub, epub_problems, numbered_points, page, toc_hrefs

MAIN = str(Path(__file__).resolve().parent.parent / "main.py")
BOOK = {
    "ch1.xhtml": page('<h2 id="a">Capitolo I</h2><p>"Ciao" disse l\'uomo.</p>'),
    "ch2.xhtml": page('<h2 id="b">Capitolo II</h2><p>Testo.</p>'),
}
ENCRYPTION = (
    '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
    'xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData>'
    '<enc:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>'
    "</enc:EncryptedData></encryption>"
)


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class CliCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.work = Path(self._tmp.name)  # cwd of every run: the CLI writes tmp/ and reports/ there
        self.addCleanup(self._tmp.cleanup)

    def run_cli(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, MAIN, *map(str, args)],
            cwd=self.work, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240,
        )

    def book(self, name="book.epub", **kw) -> Path:
        kw.setdefault("ncx_points", numbered_points(("Capitolo I", "ch1.xhtml#a"), ("Capitolo II", "ch2.xhtml#b")))
        return Path(build_epub(self.work / name, BOOK, **kw))

    def names(self) -> set[str]:
        return {p.name for p in self.work.iterdir()}


class TestSingleFile(CliCase):
    def test_no_arguments_is_an_error(self):
        r = self.run_cli()
        self.assertEqual(r.returncode, 1)
        self.assertIn("Must provide an EPUB", r.stderr)

    def test_missing_input_is_an_error(self):
        r = self.run_cli("nope.epub")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not found", r.stderr)

    def test_default_run_writes_a_valid_clean_book_and_leaves_no_litter(self):
        src = self.book()
        before = sha(src)
        r = self.run_cli(src.name, "--lang", "it")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = self.work / "book_clean.epub"
        self.assertEqual(epub_problems(str(out)), [])
        self.assertEqual(len(toc_hrefs(str(out))), 2)
        self.assertEqual(sha(src), before)
        self.assertEqual(self.names(), {"book.epub", "book_clean.epub"})  # no tmp/, no reports/

    def test_output_flag(self):
        src = self.book()
        r = self.run_cli(src.name, "--output", "custom.epub")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(epub_problems(str(self.work / "custom.epub")), [])
        self.assertNotIn("book_clean.epub", self.names())

    def test_json_reports(self):
        r = self.run_cli(self.book().name, "--json-reports")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        reports = self.work / "reports"
        self.assertEqual(json.loads((reports / "book_phase0_report.json").read_text(encoding="utf-8"))["spine_items"], 2)
        self.assertIn("original_toc_entries", json.loads((reports / "book_phase7_report.json").read_text(encoding="utf-8")))

    def test_debug_output_keeps_intermediate_files(self):
        r = self.run_cli(self.book().name, "--debug-output")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        kept = {p.name for p in (self.work / "tmp").iterdir()}
        self.assertTrue({"book_p1.epub", "book_p2.epub", "book_p4.epub"} <= kept, kept)

    def test_phase_selection_runs_only_what_was_asked(self):
        r = self.run_cli(self.book().name, "--phases", "0,4", "--debug-output")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        kept = {p.name for p in (self.work / "tmp").iterdir()}
        self.assertEqual(kept, {"book_p4.epub"})
        self.assertEqual(epub_problems(str(self.work / "book_clean.epub")), [])

    def test_dry_run_diagnoses_and_writes_nothing(self):
        src = self.book()
        r = self.run_cli(src.name, "--dry-run")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Markup quality", r.stdout)
        self.assertEqual(self.names(), {"book.epub"})

    def test_dry_run_on_drm_exits_nonzero(self):
        src = self.book(extra_files={"META-INF/encryption.xml": ENCRYPTION})
        r = self.run_cli(src.name, "--dry-run")
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_corrupt_input_does_not_leave_a_fake_success(self):
        (self.work / "bad.epub").write_bytes(b"not a zip")
        r = self.run_cli("bad.epub")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.names(), {"bad.epub"})  # no fake output, no tmp/ left behind
        self.assertEqual((self.work / "bad.epub").read_bytes(), b"not a zip")

    def test_in_place_keeps_a_backup_and_conflicts_with_output(self):
        src = self.book()
        original = sha(src)
        r = self.run_cli(src.name, "--in-place")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sha(self.work / "book.epub.orig"), original)
        self.assertEqual(epub_problems(str(src)), [])
        self.assertNotEqual(sha(src), original)
        clash = self.run_cli(src.name, "--in-place", "--output", "x.epub")
        self.assertEqual(clash.returncode, 1)
        self.assertEqual(sha(self.work / "book.epub.orig"), original, "backup was overwritten")


class TestRepairAndCheck(CliCase):
    def broken(self) -> Path:
        src = self.book()
        with ZipFile(src) as zf:
            data = {n: zf.read(n) for n in zf.namelist()}
        data["content.opf"] = data["content.opf"].replace(b'idref="c1"', b'idref="ghost"')
        with ZipFile(src, "w") as zf:
            zf.writestr("mimetype", data.pop("mimetype"), compress_type=ZIP_STORED)
            for name, blob in data.items():
                zf.writestr(name, blob, compress_type=ZIP_DEFLATED)
        return src

    def test_check_lists_problems_exits_1_and_writes_nothing(self):
        src = self.broken()
        r = self.run_cli(src.name, "--check")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("spine.bad-idref", r.stdout)
        self.assertEqual(self.names(), {"book.epub"})

    def test_check_on_a_clean_book_exits_0(self):
        r = self.run_cli(self.book().name, "--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("No problems", r.stdout)

    def test_default_run_repairs_and_reports_it(self):
        src = self.broken()
        r = self.run_cli(src.name, "--json-reports")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([p for p in check_epub(str(self.work / "book_clean.epub")) if p.severity == "error"], [])
        data = json.loads((self.work / "reports" / "book_phase7_report.json").read_text(encoding="utf-8"))
        self.assertEqual(data["repairs"], ["spine.bad-idref"])

    def test_phase_selection_can_leave_the_repair_out(self):
        src = self.broken()
        self.run_cli(src.name, "--phases", "0,4")
        problems = check_epub(str(self.work / "book_clean.epub"))
        self.assertIn("spine.bad-idref", {p.rule for p in problems})


class TestTocDepth(CliCase):
    def test_toc_depth_limits_the_levels(self):
        deep = {"c.xhtml": page('<h1 id="a">Uno</h1><h2 id="b">Due</h2><h3 id="c">Tre</h3>')}
        build_epub(self.work / "deep.epub", deep)
        self.assertEqual(self.run_cli("deep.epub", "--toc-depth", "1").returncode, 0)
        self.assertEqual(len(toc_hrefs(str(self.work / "deep_clean.epub"))), 1)
        self.assertEqual(self.run_cli("deep.epub", "--toc-depth", "2", "--output", "two.epub").returncode, 0)
        self.assertEqual(len(toc_hrefs(str(self.work / "two.epub"))), 2)


class TestDebugReport(CliCase):
    def test_debug_writes_a_report_and_nothing_else_changes(self):
        self.book()
        self.assertEqual(self.run_cli("book.epub", "--debug").returncode, 0)
        text = (self.work / "reports" / "book_debug.txt").read_text(encoding="utf-8")
        for section in ("## Run", "## Conformance problems", "## epubcheck", "## TOC of the output", "## Documents that changed"):
            self.assertIn(section, text)
        self.assertIn("Capitolo I", text)

    def test_no_report_without_the_flag(self):
        self.book()
        self.assertEqual(self.run_cli("book.epub").returncode, 0)
        self.assertFalse((self.work / "reports").exists())

    def test_debug_with_in_place(self):
        self.book()
        self.assertEqual(self.run_cli("book.epub", "--in-place", "--debug").returncode, 0)
        self.assertTrue((self.work / "reports" / "book_debug.txt").exists())


class TestAudit(CliCase):
    def level(self, name, chapters, **kw) -> str:
        from fruscio_toolkit.audit import audit_file
        build_epub(self.work / name, chapters, **kw)
        return audit_file(self.work / name, self.work).level

    def test_level_runs_from_0_to_3(self):
        from tests.test_reflow import doc, padded
        toc = numbered_points(("Uno", "c.xhtml#a"))
        good = {"c.xhtml": page('<h1 id="a">Uno</h1><p>testo</p>')}
        self.assertEqual(self.level("good.epub", good, ncx_points=toc), "3")
        self.assertEqual(self.level("notoc.epub", good), "1")
        broken = {"c.xhtml": page('<h1 id="a">Uno</h1><p><a href="nope.xhtml">x</a></p>')}
        self.assertEqual(self.level("broken.epub", broken, ncx_points=toc), "0")
        lines = {"c.xhtml": doc(*padded(["Fine."]))}
        self.assertEqual(self.level("lines.epub", lines, ncx_points=numbered_points(("Uno", "c.xhtml"))), "2")


if __name__ == "__main__":
    unittest.main()
