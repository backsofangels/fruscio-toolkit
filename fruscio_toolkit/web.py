"""
Local web page (`--serve`): upload books, run the CLI on each, download the results.

Python standard library only. It listens on 127.0.0.1 behind a random token, keeps uploads and results in a
temp folder removed at exit, and runs main.py as a subprocess per book, so it cannot drift from
the CLI. The "check" job calls the audit directly.
"""

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .audit import audit_file

PREFERRED_PORT = 8737
MAIN = Path(__file__).resolve().parent.parent / "main.py"
STATIC = Path(__file__).resolve().parent / "web"
MAX_FILES = 50
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".woff2": "font/woff2", ".svg": "image/svg+xml"}
STEPS = {"0": "Look at the book", "R": "Repair the structure", "L": "Rebuild paragraphs", "1": "Clean the markup",
         "2": "Find the headings", "3": "Split into chapter files", "4": "Rebuild the contents", "5": "Fix typography",
         "6": "Tidy the styles", "7": "Check the result", "O": "Look up details online"}
TROUBLE = re.compile(r"fail|could not|error|timed out|discard|unreachable|refus", re.I)
JOBS = {"epub": (".epub",), "cbz": (".cbz", ".cbr"), "convert": (".epub",), "check": (".epub",)}


def clean_name(name: str) -> str:
    name = re.sub(r"[^\w .()\-]", "_", Path(unquote(name)).name).strip(". ")
    return name or "book"


def clean_error(text: str, root: Path) -> str:
    """An error for the page: plain words, no path of the temp folder."""
    if "Not a valid EPUB" in text or "not a zip file" in text or "BadZipFile" in text:
        return "This file is not a valid EPUB." if ".epub" in text.lower() else "This file is not a valid ZIP archive."
    text = re.sub(r"^.+?: failed: ", "", text.strip())  # the engine's "book.cbr: failed: reason" line
    return re.sub(r"\s+", " ", text.replace(str(root), "").replace("Error: ", "")).strip() or "This file could not be processed."


def parse_debug_report(path: Path) -> dict:
    """Warnings and the conformance problem counts (before, after) from reports/<book>_debug.txt."""
    out = {"warnings": [], "before": 0, "after": 0}
    if not path.exists():
        return out
    section = ""
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("## "):
            section = line
        elif line.startswith("warning: ") and TROUBLE.search(line):  # the rest is progress chatter ("Phase 1 complete")
            out["warnings"].append(line[9:])
        elif section.startswith("## Conformance"):
            m = re.match(r".+?: (\d+) -> (\d+)$", line)
            if m:
                out["before"] += int(m[1])
                out["after"] += int(m[2])
    return out


class Run:
    """One job over up to MAX_FILES uploaded books, processed one at a time in a thread."""

    def __init__(self, rid, job, books, options, root: Path):
        self.rid, self.job, self.options, self.root = rid, job, options, root
        self.stop = False
        self.proc = None
        self.files = [{"name": n, "state": "queued", "steps": [], "notes": [], "output": None, "report": False,
                       "seconds": None, "src": src, "upload": uid, "size": os.path.getsize(src)} for n, src, uid in books]
        threading.Thread(target=self.work, daemon=True).start()

    def finished(self) -> bool:
        return all(f["state"] not in ("queued", "running") for f in self.files)

    def public(self) -> dict:
        return {"id": self.rid, "job": self.job, "finished": self.finished(),
                "files": [{k: v for k, v in f.items() if k != "src"} for f in self.files]}

    def stop_now(self):
        self.stop = True
        if self.proc:
            self.proc.terminate()

    def work(self):
        for i, f in enumerate(self.files):
            if self.stop:
                f["state"] = "stopped"
                continue
            f["state"] = "running"
            started = time.time()
            try:
                {"epub": self.fix, "cbz": self.shrink, "convert": self.convert, "check": self.check}[self.job](i, f)
            except Exception as e:  # one bad book must not end the run
                f["state"], f["error"] = "failed", clean_error(str(e), self.root)
            f["seconds"] = round(time.time() - started, 1)
            if self.stop and f["state"] == "running":
                f["state"] = "stopped"

    def interrupted(self, i, f) -> bool:
        """True when Stop ended this book half way: its output folder is deleted, nothing is offered, the upload stays."""
        if not f.pop("interrupted", False):
            return False
        shutil.rmtree(self.root / "out" / str(i), ignore_errors=True)
        f["state"], f["output"], f["report"] = "stopped", None, False
        return True

    def close_steps(self, f):
        now = time.time()
        for s in f["steps"]:
            if s["state"] == "running":
                s["state"], s["seconds"] = "done", round(now - s["t"], 1)

    def step(self, f, sid, label=None, note=""):
        self.close_steps(f)
        f["steps"].append({"id": sid, "label": label or STEPS.get(sid, sid), "state": "running", "t": time.time(), "seconds": None, "note": note})

    def execute(self, f, args) -> list[str]:
        out_dir = self.root / "out" / str(self.files.index(f))
        out_dir.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
        self.proc = subprocess.Popen([sys.executable, str(MAIN), *args], cwd=out_dir, env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        lines = []
        for line in self.proc.stdout:
            line = line.rstrip()
            lines.append(line)
            yield line
        code = self.proc.wait()
        self.proc.stdout.close()
        self.proc = None
        if code != 0 and self.stop:
            f["interrupted"] = True  # Stop ended this book half way: it leaves no file
        if code != 0 and not self.stop:
            f["state"], f["error"] = "failed", clean_error(next((l for l in reversed(lines) if l.strip()), f"exit code {code}"), self.root)

    def fix(self, i, f):
        out_dir = self.root / "out" / str(i)
        out_dir.mkdir(parents=True, exist_ok=True)
        o = self.options
        target = out_dir / f"{Path(f['name']).stem}_clean{'_epub2' if o.get('epub2') else ''}.epub"
        args = [f["src"], "--output", str(target), "--debug", "-v"]
        if o.get("lang"):
            args += ["--lang", o["lang"]]
        depth = str(o.get("depth", "3")).strip()
        if not depth.isdigit():
            raise ValueError("Contents levels must be a number (0 keeps all)")
        args += ["--toc-depth", depth]
        if o.get("online_replace"):
            args.append("--online-replace")  # implies --online
        elif o.get("online"):
            args.append("--online")
        if o.get("validate"):
            args.append("--validate")
        if o.get("epub2"):
            args.append("--epub2")
        info = {}
        for line in self.execute(f, args):
            if m := re.match(r"Running Phase (\d)", line):
                self.step(f, m[1])
            elif line.startswith("Running R:"):
                self.step(f, "R")
            elif line.startswith("Reflow"):
                self.step(f, "L", note=line.split(": ", 1)[-1].strip("[]'\""))
            elif line.startswith("Online lookup"):
                self.step(f, "O")
            elif m := re.match(r"\s+Repairs: (.+)", line):
                f["steps"][-1]["note"] = m[1]
            elif m := re.match(r"\s+(Original|Rebuilt) TOC entries: (\d+)", line):
                info[m[1]] = int(m[2])
        self.close_steps(f)
        if self.interrupted(i, f):
            return
        if f["state"] == "failed" or not target.exists():
            f["state"] = "stopped" if self.stop else "failed"
            return
        rep = parse_debug_report(out_dir / "reports" / f"{Path(f['name']).stem}_debug.txt")
        f["output"], f["report"] = target.name, (out_dir / "reports").exists()
        f["before"] = {"problems": rep["before"], "contents": info.get("Original")}
        f["after"] = {"problems": rep["after"], "contents": info.get("Rebuilt")}
        f["notes"] = rep["warnings"]
        f["state"] = "warn" if rep["warnings"] else "done"

    def shrink(self, i, f):
        out_dir = self.root / "out" / str(i)
        out_dir.mkdir(parents=True, exist_ok=True)
        o = self.options
        webp = bool(o.get("webp"))
        target = out_dir / f"{Path(f['name']).stem}_{o.get('device') or '800x1280'}{'_webp' if webp else ''}.cbz"
        args = ["--cbz", f["src"], "--output", str(target), "--device", o.get("device") or "800x1280"] + (["--webp"] if webp else [])
        self.step(f, "pages", "Resize and re-encode the pages")
        for line in self.execute(f, args):
            if m := re.search(r"(\d+) pages, (\d+) resized, ([\d.]+) MB -> ([\d.]+) MB", line):
                f["before"], f["after"] = {"size": float(m[3]), "pages": int(m[1])}, {"size": float(m[4]), "resized": int(m[2])}
            elif "!" in line:
                f["notes"].append(line.strip(" !"))
        self.close_steps(f)
        if self.interrupted(i, f):
            return
        if f["state"] == "failed":
            return
        if not target.exists():
            f["state"] = "stopped" if self.stop else "failed"
            return
        f["output"] = target.name
        f["state"] = "warn" if f["notes"] else "done"

    def convert(self, i, f):
        out_dir = self.root / "out" / str(i)
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / f"{Path(f['name']).stem}.cbz"
        self.step(f, "pages", "Take the pictures in reading order")
        for line in self.execute(f, ["--epub-to-cbz", f["src"], "--output", str(target)]):
            if m := re.search(r"(\d+) pages, ([\d.]+) MB -> ([\d.]+) MB", line):
                f["before"], f["after"] = {"size": float(m[2]), "pages": int(m[1])}, {"size": float(m[3]), "pages": int(m[1])}
        self.close_steps(f)
        if self.interrupted(i, f):
            return
        if f["state"] == "failed":
            return
        if not target.exists():
            f["state"] = "stopped" if self.stop else "failed"
            return
        f["output"], f["state"] = target.name, "done"

    def check(self, i, f):
        row = audit_file(Path(f["src"]), Path(f["src"]).parent)
        f["audit"] = {"level": int(row.level), "severity": row.severity, "quality": row.markup_quality, "spine": row.spine_items,
                      "contents": row.original_toc_entries, "headings": row.semantic_headings, "errors": row.errors}
        f["state"] = "warn" if row.errors or int(row.level) == 0 else "done"


def estimate(src: Path, device: str = "", webp: bool = False) -> dict:
    """Pages over each screen and the estimated size for one; {} when it cannot say (no Pillow, a RAR, a broken archive)."""
    try:
        from .cbz import DEFAULT_DEVICE, DEVICES, estimate_cbz
        return estimate_cbz(str(src), device if device in DEVICES else DEFAULT_DEVICE, webp)
    except Exception:
        return {}


def sample(src: Path, device: str = "", webp: bool = False):
    """(bytes, mime type) of a resized sample page, or None."""
    try:
        from .cbz import DEFAULT_DEVICE, DEVICES, sample_page
        from .preview import _kind
        data = sample_page(str(src), device if device in DEVICES else DEFAULT_DEVICE, webp)
        return (data, _kind(data)) if data and _kind(data) else None
    except Exception:
        return None


class Handler(BaseHTTPRequestHandler):
    server_version = "fruscio"

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def json(self, obj, code=200):
        self.reply(code, json.dumps(obj).encode())

    def route(self):
        """The path after /<token>/, or None (and a 404 sent) when the host or token is wrong."""
        s = self.server
        if self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"):
            return self.reply(403, b"{}")
        parts = urlsplit(self.path).path.lstrip("/").split("/", 1)
        if parts[0] != s.token:
            return self.reply(404, b"{}")
        return parts[1] if len(parts) > 1 else ""

    def do_GET(self):
        path = self.route()
        if path is None:
            return
        s = self.server
        if path in ("", "index.html"):
            return self.static("index.html")
        if m := re.fullmatch(r"api/run/(\w+)", path):
            run = s.runs.get(m[1])
            return self.json(run.public()) if run else self.reply(404, b"{}")
        if m := re.fullmatch(r"api/(estimate|sample)/(\w+)", path):
            src = s.uploads.get(m[2])
            q = parse_qs(urlsplit(self.path).query)
            args = (q.get("device", [""])[0], q.get("webp", ["0"])[0] == "1")
            if not src:
                return self.reply(404, b"{}")
            if m[1] == "estimate":
                return self.json(estimate(src, *args))
            found = sample(src, *args)
            return self.reply(200, found[0], found[1], {"X-Content-Type-Options": "nosniff"}) if found else self.reply(404, b"{}")
        if m := re.fullmatch(r"api/preview/(\w+)/(\d+)", path):
            pair = self.versions(*m.groups())
            if not pair:
                return self.reply(404, b"{}")
            from .preview import summary
            return self.json({"before": summary(pair[0]), "after": summary(pair[1])})
        if m := re.fullmatch(r"files/(\w+)/(\d+)/cover/(before|after)", path):
            pair = self.versions(m[1], m[2])
            from .preview import cover_of
            found = cover_of(pair[m[3] == "after"]) if pair else None
            if not found:
                return self.reply(404, b"{}")
            return self.reply(200, found[0], found[1], {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'"})
        if m := re.fullmatch(r"files/(\w+)/(all\.zip|\d+)(/report)?", path):
            return self.download(*m.groups())
        self.static(path)  # style.css, app.js: next to index.html, so the page also opens as a plain file

    def versions(self, rid, i):
        """(the book as uploaded, the fixed book) for one finished fix, or None."""
        run = self.server.runs.get(rid)
        f = run.files[int(i)] if run and run.job == "epub" and int(i) < len(run.files) else None
        return (f["src"], str(run.root / "out" / i / f["output"])) if f and f["output"] else None

    def static(self, name):
        f = (STATIC / name).resolve()
        if STATIC.resolve() not in f.parents or not f.is_file():
            return self.reply(404, b"{}")
        self.reply(200, f.read_bytes(), MIME.get(f.suffix, "application/octet-stream"))

    def download(self, rid, which, report):
        run = self.server.runs.get(rid)
        if not run:
            return self.reply(404, b"{}")
        if which == "all.zip":
            tmp = run.root / "all.zip"
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
                for i, f in enumerate(run.files):
                    if f["output"]:
                        z.write(run.root / "out" / str(i) / f["output"], f["output"])
            return self.send_file(tmp, "fruscio-results.zip")
        i = int(which)
        f = run.files[i] if i < len(run.files) else None
        if not f or not f["output"]:
            return self.reply(404, b"{}")
        if report:
            rep = run.root / "out" / str(i) / "reports" / f"{Path(f['name']).stem}_debug.txt"
            return self.send_file(rep, rep.name) if rep.exists() else self.reply(404, b"{}")
        self.send_file(run.root / "out" / str(i) / f["output"], f["output"])

    def send_file(self, path: Path, name: str):
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(path.stat().st_size))
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(name)}")
        self.end_headers()
        with open(path, "rb") as fh:
            while chunk := fh.read(1 << 20):
                self.wfile.write(chunk)

    def read_json(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")

    def do_PUT(self):
        path = self.route()
        if path != "api/upload":
            return self.reply(404, b"{}") if path is not None else None
        s = self.server
        name = clean_name(self.headers.get("X-Name", ""))
        if not name.lower().endswith((".epub", ".cbz", ".cbr")):
            return self.json({"error": "Only .epub, .cbz and .cbr files can be added."}, 400)
        left = int(self.headers.get("Content-Length") or 0)
        if left <= 0:
            return self.json({"error": "This file is empty."}, 400)
        with s.lock:
            s.counter += 1
            n = s.counter
        dest = s.root / "up" / str(n) / name
        dest.parent.mkdir(parents=True)
        try:
            with open(dest, "wb") as fh:
                while left > 0:
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        break
                    fh.write(chunk)
                    left -= len(chunk)
        except OSError:
            left = -1
        if left != 0:  # the connection dropped or the disk filled: a partial file is never registered
            shutil.rmtree(dest.parent, ignore_errors=True)
            try:
                return self.json({"error": "The upload was cut off. Try again."}, 400)
            except OSError:
                return
        s.uploads[str(n)] = dest
        self.json({"id": str(n), "name": name, "size": dest.stat().st_size})

    def do_POST(self):
        path = self.route()
        if path is None:
            return
        s = self.server
        if path == "api/run":
            body = self.read_json()
            job, ids = body.get("job"), [str(i) for i in body.get("files", [])]
            if job not in JOBS or not ids:
                return self.json({"error": "Add at least one file."}, 400)
            if len(ids) > MAX_FILES:
                return self.json({"error": f"You can add up to {MAX_FILES} files at a time."}, 400)
            books = [(s.uploads[i].name, str(s.uploads[i]), i) for i in ids if i in s.uploads]
            if any(not n.lower().endswith(JOBS[job]) for n, _, _ in books):
                return self.json({"error": f"This job takes {JOBS[job][0]} files only."}, 400)
            rid = secrets.token_hex(4)
            s.runs[rid] = Run(rid, job, books, body.get("options") or {}, s.root / "runs" / rid)
            return self.json({"id": rid})
        if path == "api/remove":
            s.drop_upload(str(self.read_json().get("id")))
            return self.json({})
        if path == "api/clear":
            body = self.read_json()
            run = s.runs.get(str(body.get("run")))
            if run and not run.finished():
                return self.json({"error": "Wait for the run to finish, or stop it, before clearing."}, 409)
            if run:
                s.forget(run, {str(i) for i in body.get("keep", [])})
            return self.json({})
        if m := re.fullmatch(r"api/run/(\w+)/stop", path):
            if run := s.runs.get(m[1]):
                run.stop_now()
            return self.json({})
        self.reply(404, b"{}")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # on Windows this flag lets a second server share a busy port, and requests go to either

    def __init__(self, port: int):
        super().__init__(("127.0.0.1", port), Handler)
        self.token = secrets.token_urlsafe(9)
        self.tmp = tempfile.TemporaryDirectory(prefix="fruscio_web_", ignore_cleanup_errors=True)
        self.root = Path(self.tmp.name)
        self.runs, self.uploads, self.counter, self.lock = {}, {}, 0, threading.Lock()

    def drop_upload(self, uid: str) -> None:
        """Delete an uploaded file, unless a run that has not finished still reads it."""
        path = self.uploads.get(uid)
        if path and not any(f["src"] == str(path) and f["state"] in ("queued", "running") for r in self.runs.values() for f in r.files):
            self.uploads.pop(uid)
            shutil.rmtree(path.parent, ignore_errors=True)

    def forget(self, run: "Run", keep: set = frozenset()) -> None:
        """Delete a finished run: its results, its report and the uploads it read, except those still in the page's list."""
        srcs = {f["src"] for f in run.files}
        for uid, path in list(self.uploads.items()):
            if str(path) in srcs and uid not in keep:
                self.drop_upload(uid)
        shutil.rmtree(run.root, ignore_errors=True)
        self.runs.pop(run.rid, None)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}/{self.token}/"


def run_web(port: int = 0, open_browser: bool = True) -> None:
    if port:
        server = Server(port)
    else:
        try:
            server = Server(PREFERRED_PORT)  # a steady address, so the browser keeps the saved options
        except OSError:
            server = Server(0)
    print(f"Fruscio Toolkit is running at {server.url}\nPress Ctrl+C to stop. Uploads and results are deleted on exit.")
    if open_browser:
        webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        server.tmp.cleanup()
