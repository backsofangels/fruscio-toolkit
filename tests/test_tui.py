"""Terminal UI: the command lines it builds, and that the form starts and reports a missing path. Run: python -m unittest tests.test_tui"""

import tempfile
import unittest
from pathlib import Path

from nosferatu_fixer.tui import build_args

try:
    import textual  # noqa: F401
except ImportError:
    textual = None


class TestBuildArgs(unittest.TestCase):
    def test_epub_file_and_folder(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.epub"
            f.write_bytes(b"x")
            self.assertEqual(build_args("epub", {"path": str(f), "out": "o.epub", "lang": "it", "depth": "2", "debug": True}),
                             [str(f), "--output", "o.epub", "--lang", "it", "--toc-depth", "2", "--debug"])
            self.assertEqual(build_args("epub", {"path": d, "out": "out", "depth": "0", "validate": True}),
                             ["--batch-input", d, "--batch-output", "out", "--toc-depth", "0", "--validate"])

    def test_cbz_audit_and_errors(self):
        self.assertEqual(build_args("cbz", {"path": "b.cbz", "device": "nexus7", "webp": True}), ["--cbz", "b.cbz", "--device", "nexus7", "--webp"])
        self.assertEqual(build_args("audit", {"path": "lib"}), ["--audit", "lib"])
        with self.assertRaises(ValueError):
            build_args("epub", {"path": " "})
        with self.assertRaises(ValueError):
            build_args("epub", {"path": "a.epub", "depth": "x"})


@unittest.skipUnless(textual, "textual is not installed")
class TestApp(unittest.IsolatedAsyncioTestCase):
    async def test_run_without_a_path_says_so(self):
        from nosferatu_fixer.tui import make_app
        app = make_app()
        async with app.run_test() as pilot:
            await pilot.click("#run")
            await pilot.pause()
            self.assertIn("Choose a file or folder", "\n".join(line.text for line in app.query_one("#log").lines))

    async def test_f5_runs_the_cli_and_shows_its_output(self):
        from nosferatu_fixer.tui import make_app
        from tests.builders import build_epub, page
        with tempfile.TemporaryDirectory() as d:
            build_epub(Path(d) / "a.epub", {"c.xhtml": page("<p>x</p>")})
            app = make_app()
            async with app.run_test(size=(100, 30)) as pilot:
                app.query_one("TabbedContent").active = "audit"
                app.query_one("#audit-path").value = d
                await pilot.press("f5")
                text = ""
                for _ in range(120):
                    await pilot.pause(0.5)
                    text = "\n".join(line.text for line in app.query_one("#log").lines)
                    if "Done." in text or "Stopped" in text:
                        break
                self.assertIn("a.epub", text)
                self.assertIn("Done.", text)


if __name__ == "__main__":
    unittest.main()
