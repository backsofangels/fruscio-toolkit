"""CBZ optimizer. Run: python -m unittest tests.test_cbz"""

import io
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock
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

    def test_the_estimate_counts_the_pages_bigger_than_each_screen(self):
        from fruscio_toolkit.cbz import estimate_cbz
        src = self.cbz(pages={"a.jpg": jpeg(1000, 1500), "b.jpg": jpeg(600, 900), "c.jpg": jpeg(1500, 1000)})
        r = estimate_cbz(str(src))
        self.assertEqual(r["pages"], 3)
        # b.jpg (600x900) fits every screen; a.jpg and c.jpg (turned sideways) are too big for the two small ones only
        self.assertEqual((r["over"]["720x1280"], r["over"]["800x1280"], r["over"]["1080x1920"], r["over"]["1600x2560"]), (2, 2, 0, 0))

    def test_the_size_estimate_is_measured_and_close_to_the_real_result(self):
        from fruscio_toolkit.cbz import estimate_cbz, optimize_cbz, sample_page
        src = self.cbz(pages={f"{i}.jpg": jpeg(1600, 2400) for i in range(8)})
        est = estimate_cbz(str(src), "800x1280")
        real = optimize_cbz(str(src), str(self.tmp / "real.cbz"), "800x1280")
        self.assertLess(est["after"], est["before"])
        self.assertLess(abs(est["after"] - real.after) / real.after, 0.15)
        self.assertEqual(estimate_cbz(str(src), "1600x2560")["after"], est["before"])  # nothing to shrink on a screen that fits it
        with Image.open(io.BytesIO(sample_page(str(src), "800x1280"))) as img:
            self.assertLessEqual(img.size, (800, 1280))
        self.assertIsNone(sample_page(str(src), "1600x2560"))

    def epub(self, pages, cover_first=True):
        """pages: [(xhtml name, image name)] in spine order; images are in the manifest in another order."""
        path = self.tmp / "c.epub"
        imgs = {img: jpeg(1600, 2400) for _, img in pages}
        with ZipFile(path, "w") as z:
            z.writestr("mimetype", "application/epub+zip")
            z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="OEBPS/c.opf"/></rootfiles></container>')
            manifest = "".join(f'<item id="p{i}" href="{p}" media-type="application/xhtml+xml"/>' for i, (p, _) in enumerate(pages))
            manifest += "".join(f'<item id="i{i}" href="{n}" media-type="image/jpeg"/>' for i, n in enumerate(sorted(imgs, reverse=True)))
            spine = "".join(f'<itemref idref="p{i}"/>' for i in range(len(pages)))
            z.writestr("OEBPS/c.opf", f"<package><manifest>{manifest}</manifest><spine>{spine}</spine></package>")
            for p, n in pages:
                z.writestr("OEBPS/" + p, f'<html><body><img src="{n}" alt=""/><img src="{n}" alt=""/></body></html>')
            for n, data in imgs.items():
                z.writestr("OEBPS/" + n, data)
        return path

    def test_an_epub_comic_gives_its_pictures_in_reading_order(self):
        from fruscio_toolkit.cbz import convert_path
        src = self.epub([("a.xhtml", "z.jpg"), ("b.xhtml", "m.jpg"), ("c.xhtml", "a.jpg")])
        out = self.tmp / "out" / "c.cbz"
        name, res = convert_path(src, out)[0]
        self.assertEqual(res.pages, 3)
        with ZipFile(out) as z, ZipFile(src) as e:
            self.assertEqual(z.namelist(), ["00001.jpg", "00002.jpg", "00003.jpg"])
            self.assertEqual(z.read("00001.jpg"), e.read("OEBPS/z.jpg"))  # the first page, not the first name
            self.assertEqual(z.read("00003.jpg"), e.read("OEBPS/a.jpg"))
        self.assertEqual(convert_path(src, src)[0][1], "output is the input: refused")
        self.assertIn("not an EPUB", convert_path(self.cbz(), self.tmp / "x.cbz")[0][1])

    def test_an_epub_without_pictures_is_refused(self):
        from fruscio_toolkit.cbz import convert_path
        path = self.tmp / "t.epub"
        with ZipFile(path, "w") as z:
            z.writestr("META-INF/container.xml", '<container><rootfile full-path="c.opf"/></container>')
            z.writestr("c.opf", "<package><manifest/><spine/></package>")
        name, res = convert_path(path, self.tmp / "t.cbz")[0]
        self.assertIn("No comic pages", res)
        self.assertFalse((self.tmp / "t.cbz").exists())

    def test_a_zip_named_cbr_is_read_as_the_zip_it_is(self):
        from fruscio_toolkit.cbz import optimize_path
        src = self.cbz("book.cbr")
        (_, r), = optimize_path(src, self.tmp / "out.cbz", "800x1280")
        self.assertEqual((r.pages, r.resized), (2, 2))

    def test_an_unknown_archive_and_a_missing_rar_tool_are_plain_errors(self):
        from fruscio_toolkit.cbz import NEEDS_TOOL, optimize_path
        junk = self.tmp / "junk.cbr"
        junk.write_bytes(b"not an archive at all")
        (_, r), = optimize_path(junk, self.tmp / "a.cbz", "800x1280")
        self.assertIn("not a ZIP or RAR", r)
        rar = self.tmp / "real.cbr"
        rar.write_bytes(rar4({"1.jpg": b"x"}))
        with mock.patch("fruscio_toolkit.cbz._rar_tool", return_value=None):
            (_, r), = optimize_path(rar, self.tmp / "b.cbz", "800x1280")
        self.assertEqual(r, f"failed: {NEEDS_TOOL}")
        self.assertFalse((self.tmp / "b.cbz").exists())

    def test_a_real_rar_is_unpacked_in_natural_order_and_shrunk(self):
        from fruscio_toolkit.cbz import _rar_tool, optimize_path
        if not _rar_tool():
            self.skipTest("no 7-Zip, UnRAR or bsdtar here")
        src = self.tmp / "book.cbr"
        src.write_bytes(rar4({"p10.jpg": jpeg(1600, 2400), "p2.jpg": jpeg(1600, 2400)}))
        (_, r), = optimize_path(src, self.tmp / "out.cbz", "800x1280")
        self.assertEqual((r.pages, r.resized), (2, 2), r)
        with ZipFile(self.tmp / "out.cbz") as z:
            self.assertEqual(z.namelist(), ["p2.jpg", "p10.jpg"])


def rar4(files: dict) -> bytes:
    """A RAR 4 archive that stores its files uncompressed: small enough to build by hand for a test."""
    def block(kind, flags, body):
        head = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
        return struct.pack("<H", zlib.crc32(head) & 0xFFFF) + head
    out = b"Rar!\x1a\x07\x00" + block(0x73, 0, b"\0" * 6)
    for name, data in files.items():
        n = name.encode()
        fields = struct.pack("<IIBIIBBHI", len(data), len(data), 2, zlib.crc32(data), 0x5A210000, 20, 0x30, len(n), 0x20)
        out += block(0x74, 0x8000, fields + n) + data
    return out


if __name__ == "__main__":
    unittest.main()
