"""Regression tests for the repack, DRM, TOC, CSS and batch fixes. Run: python -m unittest tests.test_fixes"""

import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from fruscio_toolkit.batch_processor import BatchProcessor
from fruscio_toolkit.core import PipelineReport
from fruscio_toolkit.core.epub_utils import EPUBRepackager
from fruscio_toolkit.pipeline.phase0 import Phase0Analyzer
from fruscio_toolkit.pipeline.phase1 import Phase1Cleaner
from fruscio_toolkit.pipeline.phase4 import run_phase4
from fruscio_toolkit.pipeline.phase5 import run_phase5
from fruscio_toolkit.pipeline.phase6 import Phase6CSSRewriter, run_phase6
from fruscio_toolkit.pipeline.phase7 import _ncx_to_entries

CONTAINER = (
    '<?xml version="1.0"?><container version="1.0" '
    'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
    '<rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>'
    "</rootfiles></container>"
)
OPF = (
    '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
    'unique-identifier="uid"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
    '<dc:title>T</dc:title><dc:identifier id="uid">x</dc:identifier><dc:language>it</dc:language>'
    '</metadata><manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>'
    "</manifest><spine><itemref idref=\"c1\"/></spine></package>"
)
CHAPTER = (
    '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
    '<body><h2 id="a">Uno</h2><p>"ciao"</p><h2>Due &amp; tre</h2></body></html>'
)
FONT_OBFUSCATION = "http://www.idpf.org/2008/embedding"


def make_epub(path: Path, encryption_algorithm: str = "", chapter: str = CHAPTER) -> str:
    """Write a minimal one-chapter EPUB (deliberately not compressed, mimetype last)."""
    files = {
        "META-INF/container.xml": CONTAINER,
        "content.opf": OPF,
        "c1.xhtml": chapter,
        "mimetype": "application/epub+zip",
    }
    if encryption_algorithm:
        files["META-INF/encryption.xml"] = (
            '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
            'xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData>'
            f'<enc:EncryptionMethod Algorithm="{encryption_algorithm}"/>'
            "</enc:EncryptedData></encryption>"
        )
    with ZipFile(path, "w", compression=ZIP_STORED) as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return str(path)


class TestFixes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def read(self, epub: str, name: str) -> str:
        with ZipFile(epub) as zf:
            return zf.read(name).decode("utf-8")

    def test_repack_mimetype_first_and_deflated(self):
        src = self.tmp / "src"
        src.mkdir()
        (src / "mimetype").write_text("application/epub+zip")
        (src / "a.txt").write_text("a" * 1000)
        out = str(self.tmp / "out.epub")
        EPUBRepackager.repack_from_temp_dir(src, out)
        with ZipFile(out) as zf:
            infos = zf.infolist()
        self.assertEqual(infos[0].filename, "mimetype")
        self.assertEqual(infos[0].compress_type, ZIP_STORED)
        self.assertEqual(infos[1].compress_type, ZIP_DEFLATED)

    def test_phase6_output_is_valid_zip_with_css_in_manifest(self):
        src = make_epub(self.tmp / "in.epub")
        out = str(self.tmp / "p6.epub")
        self.assertTrue(run_phase6(src, out, PipelineReport(input=src)))
        with ZipFile(out) as zf:
            self.assertEqual(zf.infolist()[0].filename, "mimetype")
        self.assertIn('href="css/style.css"', self.read(out, "content.opf"))

    def test_font_obfuscation_is_not_drm(self):
        report = Phase0Analyzer(make_epub(self.tmp / "f.epub", FONT_OBFUSCATION)).analyze()
        self.assertFalse(report.drm)

    def test_other_encryption_is_drm(self):
        report = Phase0Analyzer(
            make_epub(self.tmp / "d.epub", "http://www.w3.org/2001/04/xmlenc#aes128-cbc")
        ).analyze()
        self.assertTrue(report.drm)

    def test_gutenberg_strip_keeps_only_body(self):
        text = (
            "head\n*** START OF THE PROJECT GUTENBERG EBOOK X ***\nbody\n"
            "*** END OF THE PROJECT GUTENBERG EBOOK X ***\nfooter"
        )
        self.assertEqual(Phase1Cleaner._strip_gutenberg_boilerplate(text), "body\n")

    def test_minify_keeps_calc_spaces(self):
        css = Phase6CSSRewriter._minify_css(None, "p { width: calc(1em + 2px); }")
        self.assertIn("calc(1em + 2px)", css)

    def test_ncx_entries_keep_anchor(self):
        ncx = (
            b'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap><navPoint id="n1">'
            b'<navLabel><text>Uno</text></navLabel><content src="c1.xhtml#a"/></navPoint></navMap></ncx>'
        )
        entry = _ncx_to_entries(ncx, "validation")[0]
        self.assertEqual((entry.title, entry.file_part, entry.anchor), ("Uno", "c1.xhtml", "a"))

    def test_phase4_nav_has_no_invented_anchor_and_escapes_titles(self):
        src = make_epub(self.tmp / "in.epub")
        out = str(self.tmp / "p4.epub")
        self.assertTrue(run_phase4(src, out, PipelineReport(input=src)))
        nav = self.read(out, "nav.xhtml")
        self.assertIn('href="c1.xhtml#a">Uno<', nav)
        self.assertIn('href="c1.xhtml">Due &amp; tre<', nav)
        self.assertNotIn("chapter-1.xhtml", nav)

    def test_phase5_italian_keeps_output_and_converts_quotes(self):
        src = make_epub(self.tmp / "in.epub")
        out = str(self.tmp / "p5.epub")
        self.assertTrue(run_phase5(src, out, PipelineReport(input=src), "it"))
        self.assertIn("«ciao»", self.read(out, "c1.xhtml"))

    def test_batch_isolated_tmp_lang_and_failure_reported(self):
        indir, outdir = self.tmp / "in", self.tmp / "out"
        (indir / "a").mkdir(parents=True)
        (indir / "b").mkdir()
        make_epub(indir / "a" / "book.epub")
        make_epub(indir / "b" / "book.epub")  # same stem as the other: used to collide in tmp/
        (indir / "bad.epub").write_bytes(b"not a zip")
        batch = BatchProcessor(indir, outdir, phases="1,2,4,5", lang="it")
        report = batch.process_batch()
        self.assertEqual((report.processed_successful, report.processed_failed), (2, 1))
        out = str(outdir / "a" / "book-cleaned.epub")
        self.assertIn("«ciao»", self.read(out, "c1.xhtml"))


if __name__ == "__main__":
    unittest.main()
