"""Web page server (--serve): token, upload, run, download. Run: python -m unittest tests.test_web"""

import http.client
import io
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from zipfile import ZipFile

from fruscio_toolkit.web import Server, clean_name, parse_debug_report
from tests.builders import add_cover, build_epub, numbered_points, page

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc00000030101"
    "00c9fe92ef0000000049454e44ae426082")


class TestWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server(0)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.book = Path(cls.tmp.name) / "Il libro.epub"
        build_epub(cls.book, {"c1.xhtml": page("<h1>Uno</h1><p>testo</p>"), "c2.xhtml": page("<h1>Due</h1><p>altro</p>")})

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server.tmp.cleanup()
        cls.tmp.cleanup()

    def call(self, path, data=None, method=None, headers=None, base=None):
        req = urllib.request.Request((base or self.server.url) + path, data=data, method=method, headers=headers or {})
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()

    def upload(self, name="Il libro.epub", data=None):
        _, body = self.call("api/upload", data if data is not None else self.book.read_bytes(), "PUT", {"X-Name": name})
        return json.loads(body)["id"]

    def go(self, job, ids, options=None, wait=120):
        _, body = self.call("api/run", json.dumps({"job": job, "files": ids, "options": options or {}}).encode(), "POST",
                            {"Content-Type": "application/json"})
        rid = json.loads(body)["id"]
        for _ in range(wait * 2):
            run = json.loads(self.call(f"api/run/{rid}")[1])
            if run["finished"]:
                return rid, run
            time.sleep(0.5)
        self.fail("run did not finish")

    def test_convert_turns_an_epub_comic_into_a_cbz(self):
        from tests.test_cbz import jpeg
        path = Path(self.tmp.name) / "comic.epub"
        with ZipFile(path, "w") as z:
            z.writestr("META-INF/container.xml", '<container><rootfile full-path="c.opf"/></container>')
            z.writestr("c.opf", '<package><manifest><item id="p" href="p.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="p"/></spine></package>')
            z.writestr("p.xhtml", '<html><body><img src="a.jpg"/></body></html>')
            z.writestr("a.jpg", jpeg(100, 150))
        rid, run = self.go("convert", [self.upload("comic.epub", path.read_bytes())])
        f = run["files"][0]
        self.assertEqual((f["state"], f["output"]), ("done", "comic.cbz"))
        self.assertEqual(f["after"]["pages"], 1)
        self.assertEqual(self.call(f"files/{rid}/0")[0], 200)

    def test_the_page_needs_the_token_and_a_local_host(self):
        self.assertEqual(self.call("")[0], 200)
        self.assertEqual(self.call("app.js")[0], 200)
        for bad in (self.server.url.replace(self.server.token, "nope"), self.server.url.rsplit("/", 2)[0] + "/"):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.call("", base=bad)
            self.assertEqual(e.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("", headers={"Host": "evil.example"})
        self.assertEqual(e.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError):
            self.call("../web.py")

    def test_only_ebooks_and_comics_are_accepted(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.upload("notes.txt", b"x")
        self.assertEqual(e.exception.code, 400)

    def test_a_job_takes_its_own_file_type_and_at_most_50_files(self):
        cbz = self.upload("a.cbz", b"PK")
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.go("epub", [cbz])
        self.assertEqual(e.exception.code, 400)
        ids = [self.upload("b.epub", b"x") for _ in range(51)]
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.go("check", ids)
        self.assertIn("50 files", json.loads(e.exception.read())["error"])

    def test_fix_a_book_then_download_the_result_and_the_report(self):
        rid, run = self.go("epub", [self.upload()], {"depth": "3"})
        f = run["files"][0]
        self.assertIn(f["state"], ("done", "warn"), f)
        self.assertEqual(f["output"], "Il libro_clean.epub")
        self.assertTrue(f["steps"] and all(s["state"] == "done" for s in f["steps"]))
        self.assertEqual({"problems", "contents"}, set(f["before"]))
        status, data = self.call(f"files/{rid}/0")
        self.assertEqual((status, data[:2]), (200, b"PK"))
        self.assertIn(b"Debug report", self.call(f"files/{rid}/0/report")[1])
        with ZipFile(__import__("io").BytesIO(self.call(f"files/{rid}/all.zip")[1])) as z:
            self.assertEqual(z.namelist(), ["Il libro_clean.epub"])
        self.assertTrue(self.book.exists())  # the original is never touched

    def test_the_epub_2_option_writes_an_epub_2(self):
        rid, run = self.go("epub", [self.upload()], {"epub2": True})
        f = run["files"][0]
        self.assertIn(f["state"], ("done", "warn"), f)
        self.assertEqual(f["output"], "Il libro_clean_epub2.epub")
        with ZipFile(io.BytesIO(self.call(f"files/{rid}/0")[1])) as z:
            self.assertIn(b'version="2.0"', next(z.read(n) for n in z.namelist() if n.endswith(".opf")))
        self.assertEqual(f["after"]["problems"], 0)  # the EPUB 3 rules are not held against an EPUB 2

    def test_check_books_runs_the_audit_without_writing(self):
        _, run = self.go("check", [self.upload()])
        f = run["files"][0]
        self.assertIn(f["audit"]["level"], (0, 1, 2, 3))
        self.assertIsNone(f["output"])

    def test_a_broken_book_fails_alone_and_the_run_goes_on(self):
        bad, good = self.upload("bad.epub", b"not a zip"), self.upload()
        _, run = self.go("epub", [bad, good])
        self.assertEqual(run["files"][0]["state"], "failed")
        self.assertEqual(run["files"][0]["error"], "This file is not a valid EPUB.")
        self.assertIn(run["files"][1]["state"], ("done", "warn"))

    def test_stop_marks_the_waiting_books(self):
        ids = [self.upload(f"b{i}.epub") for i in range(3)]
        _, body = self.call("api/run", json.dumps({"job": "epub", "files": ids}).encode(), "POST", {"Content-Type": "application/json"})
        rid = json.loads(body)["id"]
        self.call(f"api/run/{rid}/stop", b"", "POST")
        for _ in range(240):
            run = json.loads(self.call(f"api/run/{rid}")[1])
            if run["finished"]:
                break
            time.sleep(0.5)
        self.assertTrue(run["finished"])
        self.assertIn("stopped", [f["state"] for f in run["files"]])
        for i, f in enumerate(run["files"]):
            if f["state"] == "stopped":  # no file is written or offered, and the upload is still there to run again
                self.assertIsNone(f["output"])
                self.assertFalse((self.server.runs[rid].root / "out" / str(i)).exists())
                self.assertIn(f["upload"], self.server.uploads)
                self.assertTrue(self.server.uploads[f["upload"]].exists())
        keep = [f["upload"] for f in run["files"] if f["state"] == "stopped"]
        self.post("api/clear", {"run": rid, "keep": keep})
        self.assertTrue(all(k in self.server.uploads for k in keep))

    def post(self, path, body):
        return json.loads(self.call(path, json.dumps(body).encode(), "POST", {"Content-Type": "application/json"})[1])

    def test_a_second_server_cannot_share_a_busy_port(self):
        with self.assertRaises(OSError):
            Server(self.server.server_address[1])

    def test_a_cut_off_upload_is_never_kept(self):
        before = set(self.server.uploads)
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1])
        c.putrequest("PUT", f"/{self.server.token}/api/upload")
        c.putheader("X-Name", "half.epub")
        c.putheader("Content-Length", "5000")
        c.endheaders()
        c.send(b"PK" * 10)
        c.close()  # the body stops 4980 bytes short
        time.sleep(1)
        self.assertEqual(set(self.server.uploads), before)
        self.assertFalse(any(p.name == "half.epub" for p in (self.server.root / "up").rglob("*")))

    def test_remove_deletes_the_uploaded_copy(self):
        uid = self.upload("gone.epub")
        path = self.server.uploads[uid]
        self.post("api/remove", {"id": uid})
        self.assertNotIn(uid, self.server.uploads)
        self.assertFalse(path.exists())

    def test_clear_deletes_a_finished_run_and_its_uploads(self):
        uid = self.upload("clearme.epub")
        src = self.server.uploads[uid]
        rid, _ = self.go("epub", [uid])
        run_dir = self.server.runs[rid].root
        self.assertTrue(run_dir.exists())
        self.post("api/clear", {"run": rid})
        self.assertNotIn(rid, self.server.runs)
        self.assertFalse(run_dir.exists() or src.exists())
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call(f"files/{rid}/0")
        self.assertEqual(e.exception.code, 404)

    def test_clear_waits_for_a_running_run(self):
        ids = [self.upload(f"slow{i}.epub") for i in range(3)]
        rid = self.post("api/run", {"job": "epub", "files": ids})["id"]
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.post("api/clear", {"run": rid})
        self.assertEqual(e.exception.code, 409)
        self.post(f"api/run/{rid}/stop", {})
        for _ in range(240):
            if json.loads(self.call(f"api/run/{rid}")[1])["finished"]:
                break
            time.sleep(0.5)
        self.post("api/clear", {"run": rid})

    def test_the_estimate_counts_big_pages_and_says_nothing_for_other_files(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        page_bytes = io.BytesIO()
        Image.new("RGB", (1600, 2400), "white").save(page_bytes, "PNG")
        buf = io.BytesIO()
        with ZipFile(buf, "w") as z:
            z.writestr("1.png", page_bytes.getvalue())
        est = json.loads(self.call(f"api/estimate/{self.upload('c.cbz', buf.getvalue())}")[1])
        self.assertEqual((est["pages"], est["over"]["800x1280"], est["over"]["1600x2560"]), (1, 1, 0))
        self.assertEqual(json.loads(self.call(f"api/estimate/{self.upload('r.cbr', b'Rar!junk')}")[1]), {})

    def test_the_preview_shows_cover_and_contents_before_and_after(self):
        book = Path(self.tmp.name) / "Cover.epub"
        build_epub(book, {"c1.xhtml": page("<h1>Uno</h1><p>testo</p>"), "c2.xhtml": page("<h1>Due</h1><p>altro</p>")},
                   ncx_points=numbered_points(("Uno", "c1.xhtml"), ("Due", "c2.xhtml")))
        add_cover(book, PNG)
        rid, run = self.go("epub", [self.upload("Cover.epub", book.read_bytes())])
        self.assertIn(run["files"][0]["state"], ("done", "warn"), run["files"][0])
        pv = json.loads(self.call(f"api/preview/{rid}/0")[1])
        self.assertEqual(pv["before"], {"cover": True, "toc": ["Uno", "Due"], "count": 2})
        self.assertTrue(pv["after"]["cover"] and pv["after"]["count"] >= 2, pv)
        for which in ("before", "after"):
            req = urllib.request.urlopen(urllib.request.Request(f"{self.server.url}files/{rid}/0/cover/{which}"))
            self.assertEqual((req.headers["Content-Type"], req.headers["X-Content-Type-Options"], req.read()), ("image/png", "nosniff", PNG))

    def test_a_cover_that_is_not_a_plain_image_is_never_served(self):
        book = Path(self.tmp.name) / "Svg.epub"
        build_epub(book, {"c1.xhtml": page("<p>x</p>")})
        add_cover(book, b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>", "cover.svg", "image/svg+xml")
        rid, _ = self.go("epub", [self.upload("Svg.epub", book.read_bytes())])
        self.assertFalse(json.loads(self.call(f"api/preview/{rid}/0")[1])["before"]["cover"])
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call(f"files/{rid}/0/cover/before")
        self.assertEqual(e.exception.code, 404)

    def test_names_are_made_safe_and_the_report_is_parsed(self):
        self.assertEqual(clean_name("..\\..\\x/evil name?.epub"), "evil name_.epub")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "r.txt"
            p.write_text("## Run\nwarning: Phase 1 complete: HTML cleanup finished\nwarning: Phase 5 discarded: it changed the book text\n"
                         "## Conformance problems (input -> output)\nepub3.version: 1 -> 0\nlink.broken: 4 -> 2\n## epubcheck\n", encoding="utf-8")
            self.assertEqual(parse_debug_report(p), {"warnings": ["Phase 5 discarded: it changed the book text"], "before": 5, "after": 2})


if __name__ == "__main__":
    unittest.main()
