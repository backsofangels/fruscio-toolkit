"""
Online lookup (Open Library, no key): fills what a book lacks. It can be wrong, so it is opt-in (--online).

Fills only what is missing: cover, language (when missing or UND), publisher, creator. A value the book
already has is never replaced: where the service disagrees, the difference is listed as a suggestion.
Sends the book's title and author to openlibrary.org.
"""

import re
import shutil
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Optional

from .conformance import DC_NS, Book, _local, _text

SEARCH = "https://openlibrary.org/search.json"
COVER = "https://covers.openlibrary.org/b/id/{}-L.jpg"
USER_AGENT = "nosferatu-fixer (book metadata lookup)"
LANGS = {"ita": "it", "eng": "en", "fra": "fr", "fre": "fr", "deu": "de", "ger": "de", "spa": "es", "por": "pt"}
FIELDS = "title,author_name,language,publisher,cover_i"


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=15) as r:
        data = r.read()
    time.sleep(1)  # shortcut: one request a second, as asked of API users; a big batch is slow
    return data


@dataclass
class OnlineResult:
    applied: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    matched: str = ""
    error: str = ""


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _title_matches(wanted: str, found: str) -> bool:
    a, b = _norm(wanted), _norm(found)
    return len(a) >= 3 and len(b) >= 3 and (a == b or a in b or b in a)


def find(title: str, author: str, get: Callable[[str], bytes] = fetch) -> Optional[dict]:
    """The best Open Library entry whose title matches, or None. Tries title+author, then title alone,
    then the same with the title cut before a subtitle ("Il giro del mondo. Ediz. integrale")."""
    import json
    short = re.split(r"[.:(\[]", title)[0].strip()
    queries = [{"title": t, **({"author": author} if author and with_author else {})}
               for t in dict.fromkeys([title, short]) for with_author in (True, False)]
    for params in list(dict.fromkeys(tuple(q.items()) for q in queries)):
        docs = json.loads(get(SEARCH + "?" + urllib.parse.urlencode({**dict(params), "limit": 10, "fields": FIELDS}))).get("docs", [])
        hits = [d for d in docs if _title_matches(title, d.get("title", ""))]
        if hits:
            return next((d for d in hits if d.get("cover_i")), hits[0])
    return None


def _has_cover(b: Book) -> bool:
    ids = {i.get("id") for i in b.items()}
    named = b.soup.find("meta", attrs={"name": "cover"})
    return any("cover-image" in (i.get("properties") or "").split() for i in b.items()) or bool(named and named.get("content") in ids)


def enrich_epub(src: str, dst: str, get: Callable[[str], bytes] = fetch, replace: bool = False) -> OnlineResult:
    """Write a copy of src with what the lookup found (a plain copy when nothing was found or the service failed).
    replace: also put the service's author in place of a different one the book has (the first dc:creator only)."""
    result, b = OnlineResult(), Book(src)
    meta = b.soup.find("metadata") if not b.fatal else None
    if meta is None:
        shutil.copyfile(src, dst)
        return result
    dc = lambda name: [t for t in meta.find_all(True) if _local(t) == name and t.namespace == DC_NS]
    title = next((_text(t) for t in dc("title") if _text(t)), "")
    author = next((_text(t) for t in dc("creator") if _text(t)), "")
    try:
        doc = find(title, author, get) if title else None
    except (OSError, ValueError) as e:  # no network, HTTP error, bad JSON
        result.error = f"online lookup failed: {e}"
        doc = None
    if doc is None:
        shutil.copyfile(src, dst)
        return result
    result.matched = f"{doc.get('title')} / {', '.join(doc.get('author_name', []))}"

    def add_dc(name: str, text: str) -> None:
        if not (b.soup.find("package").get("xmlns:dc") or meta.get("xmlns:dc")):
            meta["xmlns:dc"] = DC_NS
        tag = b.soup.new_tag(name, nsprefix="dc", namespace=DC_NS)
        tag.string = text
        meta.append(tag)

    lang = next((LANGS[c] for c in doc.get("language", []) if c in LANGS), "")
    current = next((_text(t) for t in dc("language") if _text(t)), "")
    if lang and (not current or current.lower() == "und"):
        tag = next(iter(dc("language")), None)
        if tag is None:
            add_dc("language", lang)
        else:
            tag.string = lang
        result.applied.append("language")
    if doc.get("publisher") and not any(_text(t) for t in dc("publisher")):
        add_dc("publisher", doc["publisher"][0])
        result.applied.append("publisher")
    found_author = ", ".join(doc.get("author_name", []))
    if found_author and not author:
        add_dc("creator", found_author)
        result.applied.append("creator")
    elif found_author and _norm(found_author.split(",")[0].split()[-1]) not in _norm(author):
        if replace:
            next(t for t in dc("creator") if _text(t)).string = found_author
            result.applied.append(f"creator (was {author!r})")
        else:
            result.suggestions.append(f"creator: {author!r} -> {found_author!r}")
    if doc.get("cover_i") and not _has_cover(b):
        try:
            image = get(COVER.format(doc["cover_i"]))
        except (OSError, ValueError) as e:
            result.error = f"cover download failed: {e}"
            image = b""
        if image[:3] == b"\xff\xd8\xff" and len(image) > 1024:  # a real JPEG, not an error page
            name = b.abs("cover-online.jpg")
            while name in b.files:
                name = name.replace(".jpg", "x.jpg")
            b.files[name] = image
            item = b.soup.new_tag("item")
            item["id"], item["href"], item["media-type"], item["properties"] = b.new_id("cover-online"), b.rel(name), "image/jpeg", "cover-image"
            b.soup.find("manifest").append(item)
            ref = b.soup.new_tag("meta")
            ref["name"], ref["content"] = "cover", item["id"]
            meta.append(ref)
            result.applied.append("cover")
    if result.applied:
        b.save_opf()
        b.write(dst)
    else:
        shutil.copyfile(src, dst)
    return result


def run_online(input_epub: str, output_epub: str, report, get: Callable[[str], bytes] = fetch, replace: bool = False) -> bool:
    """Pipeline step for --online: never fails the pipeline."""
    try:
        result = enrich_epub(input_epub, output_epub, get, replace)
    except Exception as e:
        shutil.copyfile(input_epub, output_epub)
        report.warnings.append(f"online lookup failed: {e}")
        return True
    report.phases_run.append("O")
    if result.applied:
        report.repairs.append("online: " + ", ".join(result.applied))
    if result.error:
        report.warnings.append(result.error)
    report.debug["online"] = {"matched": result.matched, "applied": result.applied, "suggestions": result.suggestions}
    return True
