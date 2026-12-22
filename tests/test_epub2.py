"""EPUB 2 output (--epub2). Run: python -m unittest tests.test_epub2"""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from bs4 import BeautifulSoup

from fruscio_toolkit.conformance import fingerprint
from fruscio_toolkit.epub2 import _css, to_epub2
from tests.builders import add_cover, build_epub, page
from tests.test_cli import MAIN

CHAPTER = page(
    '<section epub:type="chapter" role="doc-chapter" lang="it" data-x="1"><h1 id="a">Uno</h1><p aria-label="x">testo</p></section>'
    "<ul></ul><blockquote><a href=\"#a\">link</a></blockquote>text straight in the body",
    head='<meta charset="utf-8"/><title>Uno</title><style>section p { margin: 0 }</style>',
)
CREATOR = '<dc:creator id="cr">Mario Rossi</dc:creator><meta property="role" refines="#cr">aut</meta><meta property="file-as" refines="#cr">Rossi, Mario</meta>'


class TestEpub2(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.src = str(self.tmp / "in.epub")
        build_epub(self.src, {"c1.xhtml": CHAPTER, "c2.xhtml": page("<p>due</p>")}, metadata=CREATOR,
                   nav_items='<li><a href="c1.xhtml#a">Uno</a><ol><li><a href="c2.xhtml">Due</a></li></ol></li>',
                   css={"s.css": "section > p, .section { color: red } @media print { aside { x: y } }"})
        add_cover(self.src, b"\x89PNG\r\n\x1a\n")
        self.out = str(self.tmp / "out.epub")
        to_epub2(self.src, self.out)

    def read(self, name):
        with ZipFile(self.out) as z:
            return z.read(name).decode("utf-8")

    def test_the_package_becomes_epub_2(self):
        opf = self.read("content.opf")
        self.assertIn('version="2.0"', opf)
        self.assertNotIn("properties=", opf)
        self.assertNotIn("dcterms:modified", opf)
        self.assertIn('opf:role="aut"', opf)
        self.assertIn('opf:file-as="Rossi, Mario"', opf)
        self.assertRegex(opf, r'<meta [^>]*name="cover"')

    def test_the_contents_move_to_an_ncx_and_nav_leaves_the_package(self):
        with ZipFile(self.out) as z:
            self.assertNotIn("nav.xhtml", z.namelist())
        opf = self.read("content.opf")
        self.assertNotIn("nav.xhtml", opf)
        self.assertRegex(opf, r'<spine[^>]* toc="ncx"')
        ncx = BeautifulSoup(self.read("toc.ncx"), "lxml-xml")
        self.assertEqual([(p.find("text").get_text(), p.find("content")["src"]) for p in ncx.find_all("navPoint")],
                         [("Uno", "c1.xhtml#a"), ("Due", "c2.xhtml")])
        self.assertEqual(ncx.find("meta", attrs={"name": "dtb:depth"})["content"], "2")

    def test_pages_follow_xhtml_1_1(self):
        page_text = self.read("c1.xhtml")
        self.assertEqual(len(re.findall("<!DOCTYPE", page_text)), 1)
        self.assertIn("XHTML 1.1", page_text)
        for gone in ("epub:type", "role=", "aria-", "data-x", " lang=", "charset=", "<section", "xmlns:epub", "<ul/>", "<ul></ul>"):
            self.assertNotIn(gone, page_text)
        self.assertIn('xml:lang="it"', page_text)
        self.assertIn('<div class="section"', page_text)
        body = BeautifulSoup(page_text, "lxml-xml").find("body")
        self.assertTrue(all(c.name in ("div", "p", "ul", "blockquote") for c in body.find_all(True, recursive=False)))
        self.assertTrue(body.find("blockquote").find("div"))  # the link sits in a block

    def test_styles_follow_the_renamed_elements_and_the_text_is_untouched(self):
        css = self.read("s.css")
        self.assertIn("div.section > p", css)
        self.assertIn("div.aside", css)
        self.assertIn(".section {", css)  # a class is not an element
        self.assertEqual(fingerprint(self.out), fingerprint(self.src))

    def test_css_selectors_only_change_element_names(self):
        self.assertEqual(_css("figure img, .figure, #main, a:nav { x: y } p { margin: 0 }"), "div.figure img, .figure, #main, a:nav { x: y } p { margin: 0 }")

    def test_a_nav_that_is_a_page_of_the_spine_stays(self):
        src = str(self.tmp / "spine_nav.epub")
        build_epub(src, {"c1.xhtml": page("<p>x</p>")}, nav_items='<li><a href="c1.xhtml">X</a></li>')
        with ZipFile(src) as z:
            files = {i.filename: z.read(i.filename) for i in z.infolist()}
        files["content.opf"] = files["content.opf"].replace(b"</spine>", b'<itemref idref="nav"/></spine>')
        with ZipFile(src, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        out = str(self.tmp / "spine_nav2.epub")
        to_epub2(src, out)
        with ZipFile(out) as z:
            self.assertIn(b"XHTML 1.1", z.read("nav.xhtml"))  # still a page, now an ordinary one
            self.assertNotIn(b"epub:type", z.read("nav.xhtml"))
        self.assertEqual(fingerprint(out), fingerprint(src))

    def test_cli_writes_epub_2_and_keeps_the_text(self):
        src = self.tmp / "book.epub"
        build_epub(src, {"c1.xhtml": page("<h1>Uno</h1><p>testo</p>"), "c2.xhtml": page("<h1>Due</h1><p>altro</p>")})
        out = self.tmp / "book_e2.epub"
        r = subprocess.run([sys.executable, MAIN, str(src), "--output", str(out), "--epub2"], capture_output=True, text=True, encoding="utf-8", cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with ZipFile(out) as z:
            opf = next(z.read(n).decode() for n in z.namelist() if n.endswith(".opf"))
        self.assertIn('version="2.0"', opf)
        self.assertEqual(fingerprint(str(out)), fingerprint(str(src)))


if __name__ == "__main__":
    unittest.main()
