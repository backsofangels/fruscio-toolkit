"""Step L: paragraphs, page numbers and chapter headings of PDF-converted books. Run: python -m unittest tests.test_reflow"""

import re
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from fruscio_toolkit.reflow import reflow_document, reflow_epub
from tests.builders import build_epub, epub_problems, page

WORDS = "la nascita del piccolo conte fu accolta con grandi celebrazioni e le campane suonarono per ore".split()


def wrap(sentence_count: int, offset: int = 0) -> list[str]:
    """One paragraph of N sentences broken into 'printed lines' of about 60 characters."""
    text = " ".join(" ".join(WORDS[(offset + i + j) % len(WORDS)] for j in range(9)).capitalize() + "." for i in range(sentence_count))
    lines, line = [], ""
    for w in text.split():
        if len(line) + len(w) > 58:
            lines.append(line)
            line = ""
        line += w + " "
    return lines + [line]


def doc(*parts) -> bytes:
    return page("".join(f"<p>{p} </p>" if p != "" else "<p> </p>" for p in parts)).encode()


FILL = 14  # paragraphs of padding: the step needs enough lines to trust its guess


def padded(parts):
    pad = []
    for k in range(FILL):
        pad += wrap(3, k) + [""]
    return pad + list(parts)


class TestReflow(unittest.TestCase):
    def body(self, parts):
        out, stats = reflow_document(doc(*padded(parts)), "rf0")
        self.assertIsNotNone(out)
        return out.decode(), stats

    def test_lines_of_one_paragraph_become_one_p(self):
        parts = []
        for k in range(10):
            parts += wrap(2, k) + [""]
        out, stats = self.body(parts)
        self.assertEqual(stats["paragraphs"], FILL + 10)
        self.assertEqual(len(re.findall(r"<p>", out)), FILL + 10)

    def test_page_numbers_go_and_the_paragraph_goes_on_across_the_page(self):
        parts = []
        for k in range(1, 5):
            parts += wrap(3, k) + ["", str(k)]
        # a sentence cut by the page break: the line before the number is unfinished, the one after starts lowercase
        parts += ["lui disse che le campane", "", "5", "suonarono per ore."]
        out, stats = self.body(parts)
        self.assertEqual(stats["pages"], 5)
        self.assertIn("lui disse che le campane suonarono per ore.", re.sub(r"\s+", " ", out))
        self.assertNotRegex(out, r"<p>\s*\d\s*</p>")

    def test_a_lone_number_that_is_not_a_page_sequence_stays(self):
        parts = []
        for k in range(8):
            parts += wrap(2, k) + [""]
        parts += ["7", "", "3"]  # 2 candidates, not increasing: text, not pages
        out, stats = self.body(parts)
        self.assertEqual(stats["pages"], 0)
        self.assertRegex(out, r"<p>\s*7\s*</p>")

    def test_chapter_lines_become_headings(self):
        parts = ["Prologo", ""] + wrap(2) + ["", "Capitolo 1", ""] + wrap(2, 3) + ["", "F I N E"]
        for k in range(8):
            parts += [""] + wrap(2, k)
        out, stats = self.body(parts)
        self.assertEqual(stats["headings"], 3)
        self.assertEqual(re.findall(r"<h2[^>]*>([^<]*)</h2>", out), ["Prologo", "Capitolo 1", "F I N E"])
        self.assertEqual(len(set(re.findall(r'<h2 id="([^"]+)"', out))), 3)

    def test_dialogue_lines_start_new_paragraphs(self):
        parts = []
        for k in range(8):
            parts += ["- Ciao, disse lei.", "- Ciao a te, disse lui.", "Poi tacquero."]
        out, stats = self.body(parts)
        self.assertEqual(stats["paragraphs"], FILL + 24)

    def test_text_is_unchanged_but_for_page_numbers(self):
        parts = []
        for k in range(1, 7):
            parts += wrap(2, k) + ["", str(k)]
        src = doc(*padded(parts))
        out, _ = reflow_document(src, "rf0")
        letters = lambda b: re.sub(r"[^A-Za-z]", "", re.sub(r"<[^>]+>", "", b.decode()))
        self.assertEqual(letters(out), letters(src))

    def test_books_with_real_paragraphs_are_left_alone(self):
        long_paragraph = " ".join(WORDS * 6) + "."
        out, _ = reflow_document(doc(*[long_paragraph] * 60), "rf0")
        self.assertIsNone(out)

    def test_verse_is_left_alone(self):
        capitalised = [f"Era l'ora innominabile numero {k}" if k % 2 else f"In cui le illusioni nel sonno {k}" for k in range(80)]
        lowercase = ["Questo Sieur, poco amato e schivo,", "ben di rado lasciava il suo dominio.", "I pochi servi, vecchi e taciturni,", "forse sapevan molte cose strane"] * 15
        for verse in (capitalised, lowercase):
            self.assertIsNone(reflow_document(doc(*verse), "rf0")[0])

    def test_short_files_are_left_alone(self):
        out, _ = reflow_document(doc(*wrap(2)[:10]), "rf0")
        self.assertIsNone(out)


class TestSplit(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def book(self, link=""):
        parts = ["Prologo", ""] + wrap(2) + ["", "Capitolo 1", ""] + wrap(2, 3) + ["", "Capitolo 2"] + wrap(2, 5)
        body = doc(*padded(parts)).decode()
        return build_epub(self.tmp / "in.epub", {"c.xhtml": body + link, "d.xhtml": page("<p>fine</p>")})

    def test_each_heading_starts_its_own_file_in_reading_order(self):
        src = self.book()
        out = str(self.tmp / "out.epub")
        self.assertEqual(reflow_epub(src, out)["split"], 3)
        with ZipFile(out) as zf:
            names = zf.namelist()
            opf = zf.read("content.opf").decode()
            files = {n: zf.read(n).decode() for n in names if n.startswith("c") and n.endswith(".xhtml")}
        self.assertEqual(sorted(files), ["c.xhtml", "c_c01.xhtml", "c_c02.xhtml", "c_c03.xhtml"])
        self.assertEqual([re.findall(r"<h2[^>]*>([^<]*)</h2>", t) for _, t in sorted(files.items())], [[], ["Prologo"], ["Capitolo 1"], ["Capitolo 2"]])
        self.assertEqual(re.findall(r'<itemref idref="([^"]+)"', opf)[-5:], ["c0", "c_c01", "c_c02", "c_c03", "c1"])
        self.assertEqual(epub_problems(out), [])

    def test_a_file_that_links_point_into_stays_whole(self):
        src = self.book(link="")
        with ZipFile(src) as zf:
            files = {n: zf.read(n) for n in zf.namelist()}
        files["d.xhtml"] = page('<p><a href="c.xhtml#x">x</a></p>').encode()
        bad = str(self.tmp / "linked.epub")
        with ZipFile(bad, "w") as zf:
            zf.writestr("mimetype", files.pop("mimetype"))
            for n, d in files.items():
                zf.writestr(n, d)
        self.assertEqual(reflow_epub(bad, str(self.tmp / "o2.epub"))["split"], 0)


if __name__ == "__main__":
    unittest.main()
