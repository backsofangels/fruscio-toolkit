"""Regression checks on real books from to-clean/ (git-ignored, so skipped when absent).
Run: python -m unittest tests.test_real_books"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.builders import epub_problems, toc_hrefs

ROOT = Path(__file__).resolve().parent.parent
BOOKS = ROOT / "to-clean"


@unittest.skipUnless((BOOKS / "girodelmondo.epub").exists(), "to-clean/girodelmondo.epub not available")
class TestGiroDelMondo(unittest.TestCase):
    """Flat Calibre book with a 39-entry NCX and almost no detectable headings."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out = str(Path(cls._tmp.name) / "out.epub")
        cls.proc = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), str(BOOKS / "girodelmondo.epub"), "--output", cls.out, "--lang", "it"],
            cwd=cls._tmp.name, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_pipeline_succeeds_and_output_is_structurally_valid(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stdout + self.proc.stderr)
        # the source already lacks Images/EPUB%20LOGO1.jpg: only problems the pipeline adds count
        new = set(epub_problems(self.out)) - set(epub_problems(str(BOOKS / "girodelmondo.epub")))
        self.assertEqual(new, set())

    def test_toc_does_not_shrink_from_39_entries(self):
        self.assertGreaterEqual(len(toc_hrefs(self.out)), 39)


try:
    from epubcheck import EpubCheck
    HAS_EPUBCHECK = True
except Exception:  # the package or Java is missing
    HAS_EPUBCHECK = False


@unittest.skipUnless(HAS_EPUBCHECK, "epubcheck is not installed")
class TestEpubcheckOnRealBooks(unittest.TestCase):
    """The yardstick: what the W3C checker says about the output. Lovecraft is slow: NOSFERATU_SLOW=1."""

    def check(self, name: str) -> None:
        if not (BOOKS / f"{name}.epub").exists():
            self.skipTest(f"to-clean/{name}.epub not available")
        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / "out.epub")
            run = subprocess.run([sys.executable, str(ROOT / "main.py"), str(BOOKS / f"{name}.epub"), "--output", out, "--lang", "it"],
                                 cwd=tmp, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual([(m.id, m.message[:120]) for m in EpubCheck(out).messages], [])

    def test_girodelmondo_is_valid_epub3(self):
        self.check("girodelmondo")

    def test_ilducaedio_is_valid_epub3(self):
        self.check("ilducaedio")

    @unittest.skipUnless(os.environ.get("NOSFERATU_SLOW"), "set NOSFERATU_SLOW=1")
    def test_lovecraft_is_valid_epub3(self):
        self.check("lovecraft")


if __name__ == "__main__":
    unittest.main()
