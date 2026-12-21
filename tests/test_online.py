"""Online lookup with a fake network. Run: python -m unittest tests.test_online"""

import json
import re
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from nosferatu_fixer.conformance import check_epub
from nosferatu_fixer.core import PipelineReport
from nosferatu_fixer.online import enrich_epub, find, run_online
from nosferatu_fixer.tui import build_args
from tests.builders import build_epub, page

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 2000


def network(docs, image=JPEG):
    calls = []

    def get(url):
        calls.append(url)
        if "covers.openlibrary.org" in url:
            return image
        return json.dumps({"docs": docs}).encode()
    get.calls = calls
    return get


DOC = {"title": "Tutti i romanzi e i racconti", "author_name": ["H.P. Lovecraft"], "language": ["ita"],
       "publisher": ["Newton Compton"], "cover_i": 14420441}


class TestOnline(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def book(self, metadata="", language="UND", title="Tutti i romanzi e i racconti", creator="Lovecraft Howard Phillips"):
        meta = f"<dc:creator>{creator}</dc:creator>" if creator else ""
        src = build_epub(self.tmp / "in.epub", {"c.xhtml": page("<p>x</p>")}, language=language, metadata=meta + metadata)
        if title != "T":
            with ZipFile(src) as z:
                files = {n: z.read(n) for n in z.namelist()}
            files["content.opf"] = files["content.opf"].replace(b"<dc:title>T</dc:title>", f"<dc:title>{title}</dc:title>".encode())
            with ZipFile(src, "w") as z:
                z.writestr("mimetype", files.pop("mimetype"))
                for n, d in files.items():
                    z.writestr(n, d)
        return src

    def opf(self, path):
        with ZipFile(path) as z:
            return z.read("content.opf").decode()

    def test_fills_language_publisher_and_cover(self):
        out = str(self.tmp / "out.epub")
        r = enrich_epub(self.book(), out, network([DOC]))
        self.assertEqual(sorted(r.applied), ["cover", "language", "publisher"])
        opf = self.opf(out)
        self.assertIn("<dc:language>it</dc:language>", opf)
        self.assertIn("Newton Compton", opf)
        self.assertRegex(opf, r'properties="cover-image"')
        self.assertIn('name="cover"', opf)
        with ZipFile(out) as z:
            self.assertEqual(z.read("cover-online.jpg"), JPEG)
        self.assertEqual([p for p in check_epub(out) if p.severity == "error"], [])

    def test_existing_values_are_never_replaced_but_a_difference_is_suggested(self):
        out = str(self.tmp / "out.epub")
        src = self.book(language="fr", creator="HARMONY", metadata="<dc:publisher>Mio</dc:publisher>")
        r = enrich_epub(src, out, network([DOC]))
        opf = self.opf(out)
        self.assertIn("<dc:language>fr</dc:language>", opf)
        self.assertIn("HARMONY", opf)
        self.assertNotIn("Newton Compton", opf)
        self.assertEqual(r.applied, ["cover"])
        self.assertEqual(len(r.suggestions), 1)
        self.assertIn("HARMONY", r.suggestions[0])

    def test_replace_puts_the_service_author_in_place_of_a_different_one(self):
        out = str(self.tmp / "out.epub")
        r = enrich_epub(self.book(creator="HARMONY"), out, network([DOC]), replace=True)
        opf = self.opf(out)
        self.assertIn("H.P. Lovecraft", opf)
        self.assertNotIn("HARMONY", opf)
        self.assertEqual(r.suggestions, [])
        self.assertTrue(any(a.startswith("creator") for a in r.applied))
        # the same surname is not a difference: nothing is replaced
        out2 = str(self.tmp / "out2.epub")
        r2 = enrich_epub(self.book(creator="Lovecraft Howard Phillips"), out2, network([DOC]), replace=True)
        self.assertFalse(any(a.startswith("creator") for a in r2.applied))
        self.assertIn("Lovecraft Howard Phillips", self.opf(out2))

    def test_a_book_with_a_cover_keeps_it(self):
        src = self.book()
        out = str(self.tmp / "out.epub")
        enrich_epub(src, out, network([DOC]))
        again = str(self.tmp / "again.epub")
        r = enrich_epub(out, again, network([DOC]))
        self.assertNotIn("cover", r.applied)

    def test_no_title_match_changes_nothing(self):
        out = str(self.tmp / "out.epub")
        src = self.book()
        r = enrich_epub(src, out, network([{"title": "Altro libro", "cover_i": 1}]))
        self.assertEqual((r.applied, r.matched), ([], ""))
        self.assertEqual(Path(out).read_bytes(), Path(src).read_bytes())

    def test_a_dead_network_is_a_warning_not_a_failure(self):
        def down(url):
            raise OSError("no network")
        report = PipelineReport(input="x")
        out = str(self.tmp / "out.epub")
        self.assertTrue(run_online(self.book(), out, report, down))
        self.assertTrue(any("online lookup failed" in w for w in report.warnings))
        self.assertTrue(Path(out).exists())

    def test_a_cover_that_is_not_a_jpeg_is_ignored(self):
        out = str(self.tmp / "out.epub")
        r = enrich_epub(self.book(), out, network([DOC], image=b"<html>error</html>"))
        self.assertNotIn("cover", r.applied)

    def test_title_alone_is_the_fallback_when_the_author_finds_nothing(self):
        answers = [[], [DOC]]
        def two_step(url):
            return json.dumps({"docs": answers.pop(0)}).encode()
        self.assertEqual(find("Tutti i romanzi e i racconti", "HARMONY", two_step)["publisher"], ["Newton Compton"])

    def test_a_subtitle_is_cut_when_the_full_title_finds_nothing(self):
        asked = []

        def get(url):
            asked.append(url)
            return json.dumps({"docs": [DOC] if "ediz" not in url.lower() else []}).encode()
        doc = find("Tutti i romanzi e i racconti. Ediz. integrale", "Lovecraft", get)
        self.assertEqual(doc["title"], "Tutti i romanzi e i racconti")
        self.assertEqual(len(asked), 3)  # title+author, title, short title+author

    def test_the_tui_builds_the_online_flag(self):
        self.assertIn("--online", build_args("epub", {"path": "a.epub", "online": True}))
        self.assertNotIn("--online", build_args("epub", {"path": "a.epub"}))
        self.assertIn("--online-replace", build_args("epub", {"path": "a.epub", "online": True, "online_replace": True}))


if __name__ == "__main__":
    unittest.main()
