"""Unit tests for core utilities and file management. Run: python -m unittest tests.test_core"""

import io
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from fruscio_toolkit.core.file_manager import FileManager, PipelineFileTracker
from fruscio_toolkit.core.utils import (
    build_zip_key,
    parse_ncx_entries,
    parse_ncx_entries_with_depth,
    resolve_ncx_path,
    safe_read,
    select_parser,
)

NCX = b'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>%s</navMap></ncx>'


def opf(manifest: str, spine_attrs: str = "") -> str:
    return (
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0"><metadata/>'
        f"<manifest>{manifest}</manifest><spine {spine_attrs}/></package>"
    )


def zip_of(files: dict) -> ZipFile:
    buf = io.BytesIO()
    with ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return ZipFile(buf)


class TestResolveNcx(unittest.TestCase):
    def test_method_a_spine_toc_attribute_relative_to_opf(self):
        z = zip_of({
            "OEBPS/content.opf": opf('<item id="n" href="../nav/toc.ncx" media-type="x/y"/>', 'toc="n"'),
            "nav/toc.ncx": "x",
        })
        self.assertEqual(resolve_ncx_path(b"", "OEBPS/content.opf", z), "nav/toc.ncx")

    def test_method_b_media_type_when_spine_has_no_toc(self):
        z = zip_of({
            "content.opf": opf('<item id="z" href="t/book.ncx" media-type="application/x-dtbncx+xml"/>'),
            "t/book.ncx": "x",
        })
        self.assertEqual(resolve_ncx_path(b"", "content.opf", z), "t/book.ncx")

    def test_method_c_heuristic_filename(self):
        z = zip_of({"content.opf": opf(""), "OEBPS/TOC.NCX": "x"})
        self.assertEqual(resolve_ncx_path(b"", "content.opf", z), "OEBPS/TOC.NCX")

    def test_no_ncx_anywhere(self):
        self.assertIsNone(resolve_ncx_path(b"", "content.opf", zip_of({"content.opf": opf("")})))


class TestZipAccess(unittest.TestCase):
    def test_build_zip_key_resolves_parent_and_empty_base(self):
        self.assertEqual(build_zip_key("OEBPS", "../Text/a.html"), "Text/a.html")
        self.assertEqual(build_zip_key("", "a.html"), "a.html")
        self.assertEqual(build_zip_key(".", "a.html"), "a.html")

    def test_safe_read_falls_back_to_case_insensitive_and_returns_none(self):
        z = zip_of({"Text/Ch1.XHTML": "ok"})
        self.assertEqual(safe_read(z, "text/ch1.xhtml"), b"ok")
        self.assertIsNone(safe_read(z, "text/missing.xhtml"))

    def test_select_parser_xhtml_is_xml_everything_else_is_html(self):
        self.assertEqual(select_parser("a.xhtml"), "lxml-xml")
        self.assertEqual(select_parser("DIR/A.XHTML"), "lxml-xml")
        self.assertEqual(select_parser("a.html"), "lxml")
        self.assertEqual(select_parser("a.htm"), "lxml")


class TestParseNcx(unittest.TestCase):
    def test_depth_follows_nesting(self):
        def pt(label, src, children=""):
            return f'<navPoint><navLabel><text>{label}</text></navLabel><content src="{src}"/>{children}</navPoint>'
        body = pt("A", "a.html", pt("A1", "a1.html", pt("A1x", "a1x.html"))) + pt("B", "b.html")
        entries = parse_ncx_entries_with_depth(NCX % body.encode())
        self.assertEqual([(e[0], e[2]) for e in entries], [("A", 0), ("A1", 1), ("A1x", 2), ("B", 0)])
        self.assertEqual(parse_ncx_entries(NCX % body.encode())[1], ("A1", "a1.html"))

    def test_invalid_xml_and_points_without_src_are_ignored(self):
        self.assertEqual(parse_ncx_entries(b"<not xml"), [])
        body = b'<navPoint><navLabel><text>X</text></navLabel><content src=""/></navPoint>'
        self.assertEqual(parse_ncx_entries(NCX % body), [])


class TestFileManagement(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def touch(self, name: str) -> str:
        path = self.tmp / name
        path.write_text("x")
        return str(path)

    def test_cleanup_deletes_intermediates_but_never_the_final_output(self):
        manager = FileManager()
        p1, final = self.touch("p1.epub"), self.touch("final.epub")
        manager.register_intermediate(p1)
        manager.register_intermediate(final)
        manager.set_final_output(final)
        self.assertEqual(manager.cleanup_intermediate_files(), 1)
        self.assertFalse(Path(p1).exists())
        self.assertTrue(Path(final).exists())

    def test_keep_intermediate_deletes_nothing(self):
        manager = FileManager(keep_intermediate=True)
        manager.register_intermediate(self.touch("p1.epub"))
        self.assertEqual(manager.cleanup_intermediate_files(), 0)
        self.assertTrue((self.tmp / "p1.epub").exists())

    def test_tracker_finalize_removes_the_empty_tmp_dir_only_outside_debug(self):
        for debug, expected in ((False, False), (True, True)):
            tmp_dir = self.tmp / f"tmp-{debug}"
            tmp_dir.mkdir()
            tracker = PipelineFileTracker("book.epub", debug_mode=debug)
            tracker.register_phase_output(1, str(tmp_dir / "book_p1.epub"))  # not on disk: nothing to delete
            tracker.finalize("out.epub", tmp_dir=tmp_dir)
            self.assertEqual(tmp_dir.exists(), expected, f"debug={debug}")

    def test_tracker_chains_phase_outputs(self):
        tracker = PipelineFileTracker("book.epub")
        tracker.register_phase_output(1, "p1.epub")
        tracker.register_phase_output(4, "p4.epub")
        self.assertEqual(tracker.get_phase_input(5), "p4.epub")
        self.assertEqual(tracker.get_phase_input(3), "p1.epub")
        self.assertIsNone(tracker.get_phase_input(1))


if __name__ == "__main__":
    unittest.main()
