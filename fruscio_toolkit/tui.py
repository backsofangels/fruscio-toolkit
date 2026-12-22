"""
Terminal UI (needs `pip install textual`): a form that builds a command line for main.py and runs it,
showing the output. It calls the CLI as a subprocess, so it cannot drift from it. Runs wherever Python does,
also over SSH.
"""

import asyncio
import os
import sys
from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "main.py"


def build_args(tab: str, v: dict) -> list[str]:
    """The main.py arguments for a tab ("epub", "cbz" or "audit") and its form values. ValueError: what is missing."""
    path = (v.get("path") or "").strip()
    if not path:
        raise ValueError("Choose a file or folder")
    out = (v.get("out") or "").strip()
    is_dir = Path(path).is_dir()
    if tab == "audit":
        return ["--audit", path]
    if tab == "cbz":
        args = ["--cbz", path, "--device", v.get("device") or "nexus7"]
        if v.get("webp"):
            args.append("--webp")
        return args + (["--batch-output" if is_dir else "--output", out] if out else [])
    args = ["--batch-input", path] if is_dir else [path]
    if out:
        args += ["--batch-output" if is_dir else "--output", out]
    if v.get("lang"):
        args += ["--lang", v["lang"]]
    depth = str(v.get("depth") or "").strip()
    if depth:
        if not depth.isdigit():
            raise ValueError("TOC depth must be a number (0 = all levels)")
        args += ["--toc-depth", depth]
    if v.get("online_replace"):
        args.append("--online-replace")  # implies --online
    for flag, name in (("online", "--online"), ("debug", "--debug"), ("validate", "--validate")):
        if v.get(flag):
            args.append(name)
    return args


def make_app():
    from textual.app import App, ComposeResult
    from textual.containers import Horizontal
    from textual.widgets import Button, Checkbox, Footer, Header, Input, Label, RichLog, Select, TabbedContent, TabPane

    class FixerApp(App):
        TITLE = "Fruscio toolkit"
        BINDINGS = [("f5", "run", "Run"), ("escape", "cancel", "Cancel"), ("ctrl+q", "quit", "Quit")]
        # compact on purpose: it must fit a 80x24 terminal
        CSS = """
        Input { border: none; height: 1; margin: 0 1; background: $boost; }
        Checkbox { border: none; height: 1; padding: 0 1; }
        Select { margin: 0 1; }
        TabbedContent { height: auto; }
        #buttons { height: 3; margin: 0 1; }
        RichLog { border: round $primary; height: 1fr; min-height: 4; }
        """
        proc = None

        def compose(self) -> ComposeResult:
            yield Header()
            with TabbedContent(initial="epub"):
                with TabPane("EPUB", id="epub"):
                    yield Input(placeholder="EPUB file or folder", id="epub-path")
                    yield Input(placeholder="output file or folder (empty = default)", id="epub-out")
                    yield Select([("language: not set", ""), ("it", "it"), ("en", "en")], value="", allow_blank=False, id="epub-lang")
                    yield Label(" TOC depth (0 = all levels)")
                    yield Input("3", type="integer", id="epub-depth")
                    yield Checkbox("Online cover and metadata (Open Library): may contain errors", id="epub-online")
                    yield Checkbox("  also replace the author when it differs (riskier)", id="epub-online_replace")
                    yield Checkbox("Debug report (reports/<book>_debug.txt)", id="epub-debug")
                    yield Checkbox("Validate with epubcheck (needs Java)", id="epub-validate")
                with TabPane("CBZ", id="cbz"):
                    yield Input(placeholder="CBZ file or folder", id="cbz-path")
                    yield Input(placeholder="output file or folder (empty = default)", id="cbz-out")
                    yield Select([("Nexus 7 (800x1280)", "nexus7")], value="nexus7", allow_blank=False, id="cbz-device")
                    yield Checkbox("WebP (smaller; the reader must support it)", id="cbz-webp")
                with TabPane("Audit", id="audit"):
                    yield Input(placeholder="folder of EPUBs (nothing is written)", id="audit-path")
            with Horizontal(id="buttons"):
                yield Button("Run", id="run", variant="primary")
                yield Button("Cancel", id="cancel", disabled=True)
            yield RichLog(id="log", wrap=True, markup=False)
            yield Footer()

        def values(self, tab: str) -> dict:
            get = lambda suffix: self.query_one(f"#{tab}-{suffix}")
            v = {"path": get("path").value}
            if tab != "audit":
                v["out"] = get("out").value
            if tab == "epub":
                v.update(lang=get("lang").value, depth=get("depth").value, debug=get("debug").value, validate=get("validate").value, online=get("online").value,
                         online_replace=get("online_replace").value)
            if tab == "cbz":
                v.update(device=get("device").value, webp=get("webp").value)
            return v

        def on_button_pressed(self, event: Button.Pressed) -> None:
            self.action_run() if event.button.id == "run" else self.action_cancel()

        def action_cancel(self) -> None:
            if self.proc:
                self.proc.terminate()

        def action_run(self) -> None:
            if self.proc:
                return
            tab = self.query_one(TabbedContent).active
            try:
                args = build_args(tab, self.values(tab))
            except ValueError as e:
                self.query_one("#log", RichLog).write(f"! {e}")
                return
            self.run_worker(self.execute(args), exclusive=True)

        async def execute(self, args: list[str]) -> None:
            log, run, cancel = self.query_one("#log", RichLog), self.query_one("#run", Button), self.query_one("#cancel", Button)
            run.disabled, cancel.disabled = True, False
            log.write("$ main.py " + " ".join(args))
            env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
            self.proc = await asyncio.create_subprocess_exec(
                sys.executable, str(MAIN), *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=env)
            async for line in self.proc.stdout:
                log.write(line.decode("utf-8", "replace").rstrip())
            code = await self.proc.wait()
            log.write("Done." if code == 0 else f"Stopped with exit code {code}.")
            self.proc = None
            run.disabled, cancel.disabled = False, True

    return FixerApp()


def run_tui() -> None:
    try:
        app = make_app()
    except ImportError:
        print("The terminal UI needs textual: pip install textual", file=sys.stderr)
        sys.exit(1)
    app.run()
