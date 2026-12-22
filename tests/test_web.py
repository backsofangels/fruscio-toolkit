"""Web page server (--serve): token, upload, run, download. Run: python -m unittest tests.test_web"""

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
from tests.builders import build_epub, page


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

    def test_names_are_made_safe_and_the_report_is_parsed(self):
        self.assertEqual(clean_name("..\\..\\x/evil name?.epub"), "evil name_.epub")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "r.txt"
            p.write_text("## Run\nwarning: Phase 1 complete: HTML cleanup finished\nwarning: Phase 5 discarded: it changed the book text\n"
                         "## Conformance problems (input -> output)\nepub3.version: 1 -> 0\nlink.broken: 4 -> 2\n## epubcheck\n", encoding="utf-8")
            self.assertEqual(parse_debug_report(p), {"warnings": ["Phase 5 discarded: it changed the book text"], "before": 5, "after": 2})


if __name__ == "__main__":
    unittest.main()
