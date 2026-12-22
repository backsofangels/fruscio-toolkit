"""
Step L: rebuild real paragraphs in books converted from PDF (one <p> per printed line).

What it does, per content document that looks line-per-paragraph:
  - joins the lines of one paragraph into one <p>
  - removes lines that are only a page number
  - turns lines like "Capitolo 3", "Prologo", "F I N E" into <h2> headings
Nothing else is touched. The letters and digits of the file are checked afterwards: they must be
the same, minus the page numbers. A file that fails the check is left as it was.
"""

import posixpath
import re
from collections import Counter
from html import escape
from typing import Optional
from urllib.parse import unquote

from bs4 import BeautifulSoup

from .conformance import Book

MIN_LINES = 40            # fewer <p> than this: not worth guessing
MIN_UNFINISHED = 0.25     # share of lines not ending a sentence, in a PDF dump
MIN_LOWERCASE_NEXT = 0.6  # of the unfinished lines, share followed by a line starting in lowercase
MIN_WIDTH = 55            # characters: printed prose lines are long, verse lines are short
SENTENCE_END = re.compile(r"""[.!?…:;»"”’')\]]\s*$""")
DIALOGUE_START = re.compile(r"^\s*[-–—«“\"]")
HEADING = [
    re.compile(r"^(?:Capitolo|CAPITOLO|Chapter|CHAPTER|Parte|PARTE)\s+(?:\d+|[IVXLC]+)\.?$"),
    re.compile(r"^(?:Prologo|Epilogo|Prefazione|Introduzione|Appendice|Prologue|Epilogue)\.?$", re.I),
]
SPACED = re.compile(r"^(?:\w ){2,}\w$")  # "F I N E"


def _is_heading(text: str) -> bool:
    return any(h.match(text) for h in HEADING) or (bool(SPACED.match(text)) and text.replace(" ", "").lower() == "fine")


def _alnum(text: str) -> Counter:
    return Counter(c for c in text if c.isalnum())


def _lines(body) -> Optional[list]:
    """The direct <p> children of body as (tag, text); anything else in body ends a run and is kept."""
    return [(c, c.get_text(" ", strip=True)) for c in body.children if getattr(c, "name", None) == "p"]


def _page_numbers(items: list) -> set[int]:
    """Indexes of lines that are page numbers: numeric-only, after a blank line, strictly increasing, 3 or more."""
    found = [i for i, (_, t) in enumerate(items) if re.fullmatch(r"\d{1,4}", t) and (i == 0 or not items[i - 1][1])]
    values = [int(items[i][1]) for i in found]
    ok = len(found) >= 3 and all(a < b for a, b in zip(values, values[1:]))
    return set(found) if ok else set()  # shortcut: a book that restarts numbering per part is left alone


def _should_join(prev: str, nxt: str, width: int) -> bool:
    if not SENTENCE_END.search(prev):
        return True
    if nxt[:1].islower():
        return True
    if DIALOGUE_START.match(nxt):
        return False
    return len(prev) >= 0.85 * width  # a full line that ends a sentence: the paragraph probably goes on


def reflow_document(data: bytes, doc_id: str) -> tuple[Optional[bytes], dict]:
    """Returns (new bytes or None when nothing to do, counts)."""
    stats = {"paragraphs": 0, "pages": 0, "headings": 0, "skipped": "no body"}
    try:
        soup = BeautifulSoup(data, "lxml-xml")
    except Exception:
        return None, stats
    body = soup.find("body")
    if body is None:
        return None, stats
    items = _lines(body)
    texts = [t for _, t in items if t and not _is_heading(t)]
    if len(texts) < MIN_LINES:
        return None, {**stats, "skipped": "too few lines"}
    unfinished = [i for i, t in enumerate(texts[:-1]) if not SENTENCE_END.search(t)]
    if len(unfinished) / len(texts) < MIN_UNFINISHED:
        return None, {**stats, "skipped": "already real paragraphs"}
    # Printed lines break mid-sentence, so the next one starts in lowercase; verse does not (0.86 vs under 0.3 measured)
    if sum(1 for i in unfinished if texts[i + 1][:1].islower()) / len(unfinished) < MIN_LOWERCASE_NEXT:
        return None, {**stats, "skipped": "looks like verse (lines do not continue in lowercase)"}
    width = sorted(len(t) for t in texts)[int(len(texts) * 0.9)]
    if width < MIN_WIDTH:
        return None, {**stats, "skipped": "lines too short"}  # shortcut: PDF lines of a narrow column (under 55 characters) are left alone, as is verse
    pages = _page_numbers(items)
    before = _alnum(body.get_text())
    removed = Counter()

    groups: list[tuple[str, list]] = []  # ("p" | "h", [tags])
    cur: list = []
    prev_text = ""

    def flush():
        nonlocal cur, prev_text
        if cur:
            groups.append(("p", cur))
        cur, prev_text = [], ""

    n = len(items)
    for i, (tag, text) in enumerate(items):
        if i in pages:
            removed += _alnum(text)
            tag.decompose()
            stats["pages"] += 1
            continue
        if not text:
            nxt = next((items[j][1] for j in range(i + 1, n) if j not in pages and items[j][1]), "")
            blank_before_page = i + 1 in pages
            if not blank_before_page and not (prev_text and not SENTENCE_END.search(prev_text) and nxt[:1].islower()):
                flush()
            tag.decompose()
            continue
        if _is_heading(text):
            flush()
            groups.append(("h", [tag]))
            continue
        if cur and not _should_join(prev_text, text, width):
            flush()
        cur.append(tag)
        prev_text = text
    flush()

    for kind, tags in groups:
        first = tags[0]
        if kind == "h":
            stats["headings"] += 1
            title = first.get_text(" ", strip=True)
            first.name = "h2"
            first.attrs = {"id": f"{doc_id}-h{stats['headings']}"}
            first.clear()
            first.string = title
            continue
        stats["paragraphs"] += 1
        for other in tags[1:]:
            first.append(" ")
            for child in list(other.contents):
                first.append(child.extract())
            other.decompose()

    after = _alnum(body.get_text())
    if before != after + removed:
        return None, {"paragraphs": 0, "pages": 0, "headings": 0, "skipped": "text check failed"}
    return str(soup).encode("utf-8"), stats


def _linked_into(b: Book, target: str) -> bool:
    """True when any link in the book points at a fragment inside target (those would break if it were split)."""
    for name in b.doc_names():
        text = b.files[name].decode("utf-8", "replace")
        for href in re.findall(r"""href\s*=\s*["']([^"']*)["']""", text):
            path, _, fragment = href.partition("#")
            if not fragment:
                continue
            dest = name if not path else posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(path)))
            if dest == target:
                return True
    return False


def split_at_headings(b: Book, name: str) -> int:
    """
    One file per chapter: the reader names a page after the TOC entry of its FILE, so a file holding
    Prologo..Capitolo 5 is always shown as "Capitolo 5". Splits at the headings step L made; returns the
    number of new files. A file that links point into is left whole.
    """
    soup = BeautifulSoup(b.files[name], "lxml-xml")
    kids = list(soup.body.contents)
    marks = [i for i, c in enumerate(kids) if getattr(c, "name", None) == "h2" and re.fullmatch(r"rf\d+-h\d+", c.get("id", ""))]
    if not marks or _linked_into(b, name):
        return 0
    cuts = ([0] if any(str(c).strip() for c in kids[:marks[0]]) else []) + marks
    chunks = [kids[a:z] for a, z in zip(cuts, cuts[1:] + [len(kids)])]
    if len(chunks) < 2:
        return 0
    full = str(soup)
    m = re.search(r"(<body\b[^>]*>)(.*)(</body>)", full, re.S)
    head, tail = full[:m.end(1)], full[m.start(3):]
    inner = lambda nodes: "".join(str(n) for n in nodes)
    item = next(i for i in b.items() if b.abs(i["href"]) == name)
    ref = next(r for r in b.spine().find_all("itemref") if r.get("idref") == item["id"])
    stem, ext = posixpath.splitext(name)
    b.files[name] = (head + inner(chunks[0]) + tail).encode("utf-8")
    for k, nodes in enumerate(chunks[1:], 1):
        new = f"{stem}_c{k:02d}{ext}"
        while new in b.files:
            new = f"{stem}_c{k:02d}x{ext}"
        title = nodes[0].get_text(" ", strip=True) if getattr(nodes[0], "name", None) == "h2" else ""
        page_head = re.sub(r"<title>.*?</title>", lambda _: f"<title>{escape(title)}</title>", head, flags=re.S) if title else head
        b.files[new] = (page_head + inner(nodes) + tail).encode("utf-8")
        entry = b.soup.new_tag("item")
        entry["id"], entry["href"], entry["media-type"] = b.new_id(posixpath.basename(stem) + f"_c{k:02d}"), b.rel(new), item["media-type"]
        item.insert_after(entry)
        item = entry
        spine_ref = b.soup.new_tag("itemref", idref=entry["id"])
        ref.insert_after(spine_ref)
        ref = spine_ref
    return len(chunks) - 1


def reflow_epub(src: str, dst: str) -> dict:
    b = Book(src)
    total = {"paragraphs": 0, "pages": 0, "headings": 0, "files": 0, "split": 0, "decisions": {}}
    for n, name in enumerate(b.doc_names()):
        out, stats = reflow_document(b.files[name], f"rf{n}")
        total["decisions"][name] = "reflowed" if out is not None else stats["skipped"]
        if out is None:
            continue
        b.files[name] = out
        total["files"] += 1
        for k in ("paragraphs", "pages", "headings"):
            total[k] += stats[k]
    for name in [n for n, why in total["decisions"].items() if why == "reflowed"]:
        total["split"] += split_at_headings(b, name)
    if total["split"]:
        b.save_opf()
    b.write(dst)
    return total


def run_reflow(input_epub: str, output_epub: str, report) -> bool:
    """Pipeline step L."""
    try:
        total = reflow_epub(input_epub, output_epub)
    except Exception as e:  # a guess must not take the pipeline down
        report.warnings.append(f"Reflow failed: {e}")
        return False
    report.phases_run.append("L")
    report.debug["reflow"] = total["decisions"]
    if total["files"]:
        report.repairs.append(
            f"reflow: {total['paragraphs']} paragraphs in {total['files']} files, "
            f"{total['pages']} page numbers removed, {total['headings']} headings, {total['split']} chapter files")
    return True
