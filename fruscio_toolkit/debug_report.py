"""
--debug: one plain-text report per book, so a run can be judged by reading a page instead of opening the EPUB.

Sections: run summary, problems left, epubcheck, TOC, per-file changes (input vs output) with a short
sample, and the decision of step L for every file it looked at.
"""

import re
from collections import Counter
from pathlib import Path

from bs4 import BeautifulSoup

from .conformance import Book, check_epub, fingerprint

MAX_ROWS = 40
SNIPPET = 90


def _doc_stats(data: bytes) -> dict:
    try:
        body = BeautifulSoup(data, "lxml-xml").find("body")
    except Exception:
        body = None
    if body is None:
        return {"p": 0, "empty": 0, "h": 0, "avg": 0, "sample": []}
    paras = [p.get_text(" ", strip=True) for p in body.find_all("p")]
    texts = [t for t in paras if t]
    return {
        "p": len(paras),
        "empty": len(paras) - len(texts),
        "h": len(body.find_all(re.compile(r"^h[1-6]$"))),
        "avg": round(sum(map(len, texts)) / len(texts)) if texts else 0,
        "sample": [re.sub(r"\s+", " ", t)[:SNIPPET] for t in texts[:2]],
    }


def _toc(book: Book) -> list[tuple[int, str]]:
    name = next((n for n in book.files if n.lower().endswith("nav.xhtml")), None)
    if not name:
        return []
    nav = BeautifulSoup(book.files[name], "lxml-xml").find("nav", attrs={"epub:type": "toc"})
    if nav is None:
        return []
    return [(len(a.find_parents("ol")) - 1, a.get_text(" ", strip=True)) for a in nav.find_all("a")]


def _epubcheck(path: str) -> list[str]:
    try:
        from epubcheck import EpubCheck
    except ImportError:
        return ["epubcheck package not installed"]
    try:
        messages = EpubCheck(path).messages
    except Exception as e:  # Java missing, jar failed
        return [f"epubcheck could not run: {e}"]
    if not messages:
        return ["no messages"]
    out = []
    for mid, n in Counter(m.id for m in messages).most_common():
        first = next(m for m in messages if m.id == mid)
        out.append(f"{mid} x{n}: {first.message[:140]} @ {str(first.location).split('.epub/')[-1]}")
    return out


def write_debug_report(input_epub: str, output_epub: str, report, dest_dir: Path) -> Path:
    src, out = Book(input_epub), Book(output_epub)
    lines = [f"# Debug report: {Path(input_epub).name} -> {Path(output_epub).name}", ""]

    lines += ["## Run",
              f"phases run: {', '.join(report.phases_run) or '-'}",
              f"repairs: {'; '.join(report.repairs) or '-'}",
              f"EPUB version: {report.epub_version}   language: {report.language or '-'}   markup: {report.markup_quality or '-'}",
              f"TOC entries: {report.original_toc_entries} -> {report.rebuilt_toc_entries}   injected anchors: {report.injected_anchors}",
              f"text letters+digits: {(fingerprint(input_epub) or ('?',))[0]} -> {(fingerprint(output_epub) or ('?',))[0]}"]
    lines += [f"warning: {w}" for w in report.warnings] + [f"error: {e}" for e in report.validation_errors]

    lines += ["", "## Conformance problems (input -> output)"]
    before, after = Counter(p.rule for p in check_epub(input_epub)), Counter(p.rule for p in check_epub(output_epub))
    if (Book(output_epub).version() or "").startswith("2"):  # an EPUB 2 output was asked for: the EPUB 3 rules do not apply to it
        after = Counter({r: n for r, n in after.items() if not r.startswith("epub3.")})
    for rule in sorted(set(before) | set(after)):
        lines.append(f"{rule}: {before[rule]} -> {after[rule]}")
    if not before and not after:
        lines.append("none")

    lines += ["", "## epubcheck (output)"] + _epubcheck(output_epub)

    toc = _toc(out)
    depth = Counter(d for d, _ in toc)
    lines += ["", f"## TOC of the output: {len(toc)} entries, per level {dict(sorted(depth.items()))}"]
    lines += [f"{'  ' * d}{t[:80]}" for d, t in toc[:MAX_ROWS]]
    if len(toc) > MAX_ROWS:
        lines.append(f"... {len(toc) - MAX_ROWS} more")

    lines += ["", "## Documents that changed (paragraphs, headings, avg paragraph length)"]
    unchanged, shown = 0, 0
    for name in out.doc_names():
        new = _doc_stats(out.files[name])
        old = _doc_stats(src.files[name]) if name in src.files else None
        if old and (old["p"], old["h"], old["avg"]) == (new["p"], new["h"], new["avg"]):
            unchanged += 1
            continue
        shown += 1
        if shown > MAX_ROWS:
            continue
        was = f"{old['p']}p/{old['h']}h/avg{old['avg']}" if old else "new file"
        lines.append(f"{name}: {was} -> {new['p']}p/{new['h']}h/avg{new['avg']} (empty p: {new['empty']})")
        lines += [f"    | {s}" for s in new["sample"]]
    if shown > MAX_ROWS:
        lines.append(f"... {shown - MAX_ROWS} more changed files")
    lines.append(f"{unchanged} documents unchanged")

    online = report.debug.get("online")
    if online:
        lines += ["", "## Online lookup (Open Library; can be wrong)",
                  f"matched: {online['matched'] or 'nothing'}", f"applied: {', '.join(online['applied']) or '-'}"]
        lines += [f"suggestion (not applied): {s}" for s in online["suggestions"]]

    reflow = report.debug.get("reflow")
    if reflow:
        lines += ["", "## Step L, file by file"]
        done = [n for n, why in reflow.items() if why == "reflowed"]
        lines.append(f"reflowed: {len(done)} files")
        for why, n in Counter(w for w in reflow.values() if w != "reflowed").most_common():
            lines.append(f"left alone, {why}: {n} files")

    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"{Path(input_epub.removesuffix('.orig')).stem}_debug.txt"  # in-place runs read the .orig
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
