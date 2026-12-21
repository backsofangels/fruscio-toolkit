"""TOC tidy-up in Phase 4: readable titles, depth limit, footnote numbers. Run: python -m unittest tests.test_toc"""

import re
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from nosferatu_fixer.core import PipelineReport
from nosferatu_fixer.pipeline.phase4 import run_phase4
from tests.builders import build_epub, numbered_points, page


class TocCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def titles(self, chapters, max_depth=0, **kw) -> tuple[list[str], PipelineReport]:
        src = build_epub(self.tmp / "in.epub", chapters, **kw)
        out, report = str(self.tmp / "out.epub"), PipelineReport(input=src)
        self.assertTrue(run_phase4(src, out, report, max_depth=max_depth))
        with ZipFile(out) as zf:
            nav = zf.read("nav.xhtml").decode()
        return [t for _, t in re.findall(r'<li><a href="([^"]+)">(.*?)</a>', nav)], report


class TestNumberedTitles(TocCase):
    def test_bare_numbers_take_the_title_of_their_parent(self):
        body = ('<h2 id="a">Arthur Jermyn</h2><h3 id="b">1.</h3><h3 id="c">2.</h3>'
                '<h2 id="d">Altro</h2><h3 id="e">1.</h3><h3 id="f">Prologo</h3>')
        titles, report = self.titles({"c.xhtml": page(body)})
        self.assertIn("Arthur Jermyn \u203a 1.", titles)
        self.assertIn("Arthur Jermyn \u203a 2.", titles)
        self.assertIn("Altro \u203a 1.", titles)
        self.assertIn("Prologo", titles)
        self.assertTrue(any("3 numbered entries renamed" in w for w in report.warnings))

    def test_years_and_titles_with_words_are_left_alone(self):
        body = '<h2 id="a">Commonplace Book</h2><h3 id="b">1918</h3><h3 id="c">3 gatti</h3>'
        titles, _ = self.titles({"c.xhtml": page(body)})
        self.assertEqual(titles, ["Commonplace Book", "1918", "3 gatti"])

    def test_a_bare_number_without_a_parent_is_kept(self):
        titles, _ = self.titles({"c.xhtml": page('<h2 id="a">1.</h2><h2 id="b">2.</h2>')})
        self.assertEqual(titles, ["1.", "2."])

    def test_nested_numbers_chain_through_their_renamed_parent(self):
        body = '<h2 id="a">Opera</h2><h3 id="b">1.</h3><h4 id="c">2.</h4>'
        titles, _ = self.titles({"c.xhtml": page(body)})
        self.assertEqual(titles[-1], "Opera \u203a 1. \u203a 2.")


class TestDepth(TocCase):
    BODY = '<h1 id="a">Uno</h1><h2 id="b">Due</h2><h3 id="c">Tre</h3><h4 id="d">Quattro</h4>'

    def test_depth_limit_keeps_the_top_levels(self):
        self.assertEqual(self.titles({"c.xhtml": page(self.BODY)}, max_depth=2)[0], ["Uno", "Due"])

    def test_zero_means_everything(self):
        self.assertEqual(len(self.titles({"c.xhtml": page(self.BODY)})[0]), 4)

    def test_depth_counts_from_the_first_level_present(self):
        body = '<h3 id="a">Uno</h3><h4 id="b">Due</h4><h5 id="c">Tre</h5>'
        self.assertEqual(self.titles({"c.xhtml": page(body)}, max_depth=1)[0], ["Uno"])

    def test_report_says_how_many_were_left_out(self):
        _, report = self.titles({"c.xhtml": page(self.BODY)}, max_depth=1)
        self.assertTrue(any("3 entries deeper than 1" in w for w in report.warnings))


class TestNavigationFiles(TocCase):
    def build(self, **kw) -> str:
        src = build_epub(self.tmp / "in.epub", {"c.xhtml": page('<h2 id="a">Uno</h2>')}, **kw)
        out = str(self.tmp / "out.epub")
        self.assertTrue(run_phase4(src, out, PipelineReport(input=src)))
        return out

    def test_ncx_carries_the_identifier_text_not_its_element_id(self):
        out = self.build(version="2.0")
        with ZipFile(out) as zf:
            self.assertIn('name="dtb:uid" content="x"', zf.read("toc.ncx").decode().replace("'", '"'))

    def test_nav_does_not_link_to_itself_and_the_package_becomes_epub3(self):
        out = self.build(version="2.0")
        with ZipFile(out) as zf:
            self.assertNotIn('href="nav.xhtml', zf.read("nav.xhtml").decode())
            opf = zf.read("content.opf").decode()
        self.assertIn('version="3.0"', opf)
        self.assertIn("dcterms:modified", opf)

    def test_nav_has_only_the_toc_no_landmarks(self):
        with ZipFile(self.build()) as zf:
            self.assertNotIn("landmarks", zf.read("nav.xhtml").decode())

    def test_opf_text_is_not_padded_with_whitespace(self):
        with ZipFile(self.build()) as zf:
            self.assertIn("<dc:title>T</dc:title>", zf.read("content.opf").decode())


class TestFootnoteNumbers(TocCase):
    def test_number_glued_to_an_ncx_label_is_removed_when_the_heading_confirms_it(self):
        chapters = {
            "c1.xhtml": page('<h2 id="a">La tomba<a href="footnote0010.xhtml#f"><sup>10</sup></a></h2>'),
            "c2.xhtml": page('<p id="b">Anno 12</p>'),
        }
        points = numbered_points(("La tomba10", "c1.xhtml#a"), ("Anno 12", "c2.xhtml#b"), ("Capitolo 3", "c2.xhtml"))
        titles, _ = self.titles(chapters, ncx_points=points)
        self.assertEqual(titles, ["La tomba", "Anno 12", "Capitolo 3"])


if __name__ == "__main__":
    unittest.main()
