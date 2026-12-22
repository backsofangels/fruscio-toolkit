"""CBZ optimizer. Run: python -m unittest tests.test_cbz"""

import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

try:
    from PIL import Image
except ImportError:
    Image = None

from tests.test_cli import MAIN


def jpeg(w: int, h: int) -> bytes:
    out = io.BytesIO()
    Image.effect_noise((w, h), 60).convert("RGB").save(out, "JPEG", quality=95)
    return out.getvalue()


@unittest.skipUnless(Image, "Pillow is not installed")
class TestCbz(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def cbz(self, name="a.cbz", pages=None, extra=None):
        path = self.tmp / name
        with ZipFile(path, "w") as z:
            for n, data in (pages or {"page2.jpg": jpeg(1600, 2400), "page10.jpg": jpeg(1600, 2400)}).items():
                z.writestr(n, data)
            for n, data in (extra or {}).items():
                z.writestr(n, data)
        return path

    def run_opt(self, src, **kw):
        from fruscio_toolkit.cbz import optimize_cbz
        dst = self.tmp / "out.cbz"
        return optimize_cbz(str(src), str(dst), **kw), dst

    def size_of(self, dst, name):
        with ZipFile(dst) as z, Image.open(io.BytesIO(z.read(name))) as img:
            return img.size

    def test_big_pages_are_fitted_to_the_screen_and_get_smaller(self):
        r, dst = self.run_opt(self.cbz())
        self.assertEqual((r.pages, r.resized), (2, 2))
        self.assertLess(r.after, r.before)
        w, h = self.size_of(dst, "page2.jpg")
        self.assertLessEqual((w, h), (800, 1280))
        self.assertAlmostEqual(w / h, 1600 / 2400, places=2)  # same shape

    def test_every_profile_is_a_portrait_resolution_and_fits_its_own_screen(self):
        from fruscio_toolkit.cbz import DEFAULT_DEVICE, DEVICES
        self.assertIn(DEFAULT_DEVICE, DEVICES)
        for name, (w, h) in DEVICES.items():
            self.assertEqual(name, f"{w}x{h}")
            self.assertLess(w, h)
        page = jpeg(2400, 3600)
        sizes = {}
        for name in ("720x1280", "1600x2560"):
            _, dst = self.run_opt(self.cbz(pages={"p.jpg": page}), device=name)
            sizes[name] = self.size_of(dst, "p.jpg")
            self.assertLessEqual(sizes[name], DEVICES[name])
        self.assertGreater(sizes["1600x2560"][0], sizes["720x1280"][0])

    def test_pages_that_fit_are_copied_byte_for_byte(self):
        small = jpeg(600, 900)
        r, dst = self.run_opt(self.cbz(pages={"p1.jpg": small}))
        self.assertEqual(r.resized, 0)
        with ZipFile(dst) as z:
            self.assertEqual(z.read("p1.jpg"), small)

    def test_pages_come_out_in_natural_order_and_stored(self):
        _, dst = self.run_opt(self.cbz())
        with ZipFile(dst) as z:
            self.assertEqual([i.filename for i in z.infolist()], ["page2.jpg", "page10.jpg"])
            self.assertTrue(all(i.compress_type == ZIP_STORED for i in z.infolist()))

    def test_other_files_are_kept(self):
        _, dst = self.run_opt(self.cbz(extra={"ComicInfo.xml": b"<ComicInfo/>"}))
        with ZipFile(dst) as z:
            self.assertEqual(z.read("ComicInfo.xml"), b"<ComicInfo/>")

    def test_a_broken_page_is_kept_and_reported(self):
        r, dst = self.run_opt(self.cbz(pages={"p1.jpg": b"not an image", "p2.jpg": jpeg(1600, 2400)}))
        self.assertEqual(len(r.errors), 1)
        with ZipFile(dst) as z:
            self.assertEqual(z.read("p1.jpg"), b"not an image")
        self.assertEqual(r.resized, 1)

    def test_webp_pages_are_webp_files_and_smaller_than_jpeg(self):
        src = self.cbz()
        jpg, _ = self.run_opt(src)
        r, dst = self.run_opt(src, webp=True)
        with ZipFile(dst) as z:
            self.assertEqual([i.filename for i in z.infolist()], ["page2.webp", "page10.webp"])
            self.assertEqual(Image.open(io.BytesIO(z.read("page2.webp"))).format, "WEBP")
        self.assertLess(r.after, jpg.after)

    def test_a_landscape_page_is_fitted_to_the_landscape_screen(self):
        _, dst = self.run_opt(self.cbz(pages={"d.jpg": jpeg(2400, 1600)}))
        w, h = self.size_of(dst, "d.jpg")
        self.assertLessEqual((w, h), (1280, 800))
        self.assertGreater(w, 800)

    def test_cli_single_file_never_overwrites_the_input(self):
        src = self.cbz("book.cbz")
        before = src.read_bytes()
        run = lambda *a: subprocess.run([sys.executable, MAIN, *a], cwd=self.tmp, capture_output=True, text=True, encoding="utf-8")
        r = run("--cbz", "book.cbz")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.tmp / "book_800x1280.cbz").exists())
        self.assertEqual(src.read_bytes(), before)
        self.assertEqual(run("--cbz", "book.cbz", "--output", "book.cbz").returncode, 1)
        self.assertEqual(src.read_bytes(), before)

    def test_cli_unknown_device_is_an_error(self):
        src = self.cbz("book.cbz")
        r = subprocess.run([sys.executable, MAIN, "--cbz", str(src), "--device", "nope"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)


if __name__ == "__main__":
    unittest.main()
