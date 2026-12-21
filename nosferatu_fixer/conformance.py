"""
EPUB conformance: find structural problems and repair the ones that need no guessing.

Every repair keeps the book text: a fix to a content file is undone if the visible
text of that file changes, and `fingerprint` lets the pipeline do the same per phase.
"""

import codecs
import hashlib
import html
import posixpath
import re
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.entities import name2codepoint
from typing import Callable, Optional
from urllib.parse import quote, unquote
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

import chardet
from bs4 import BeautifulSoup
from lxml import etree
from lxml import html as lxml_html

MIME = b"application/epub+zip"
XHTML_NS = "http://www.w3.org/1999/xhtml"
DC_NS = "http://purl.org/dc/elements/1.1/"
NCX_TYPE = "application/x-dtbncx+xml"
DOC_TYPES = {"application/xhtml+xml", "text/html"}
DOC_EXT = (".xhtml", ".html", ".htm")
TEXT_EXT = DOC_EXT + (".ncx", ".opf")
EXT_TYPES = {
    ".xhtml": "application/xhtml+xml", ".html": "application/xhtml+xml", ".htm": "application/xhtml+xml",
    ".css": "text/css", ".ncx": NCX_TYPE, ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".png": "image/png", ".gif": "image/gif", ".svg": "image/svg+xml", ".otf": "font/otf",
    ".ttf": "font/ttf", ".woff": "font/woff", ".woff2": "font/woff2", ".js": "text/javascript",
    ".mp3": "audio/mpeg", ".mp4": "video/mp4",
}
# only these get a declared type that disagrees with the extension corrected
RETYPE_EXT = {".xhtml", ".html", ".htm", ".css", ".ncx", ".jpg", ".jpeg", ".png", ".gif", ".svg"}
JUNK = {".DS_Store", "Thumbs.db", "desktop.ini"}
XML_ENTITIES = {"amp", "lt", "gt", "quot", "apos"}
LANG_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*$")


class RepairError(Exception):
    """A fix that could not be applied."""


@dataclass
class Problem:
    rule: str
    message: str
    file: str = ""
    severity: str = "error"  # error | warning
    fix: Optional[Callable[[], None]] = field(default=None, repr=False, compare=False)
    reverted: bool = False   # the fix would have changed the book text

    @property
    def fixable(self) -> bool:
        return self.fix is not None


# ---------------------------------------------------------------- text helpers

def to_utf8(data: bytes) -> tuple[bytes, bool]:
    """Re-encode text as UTF-8 with a matching XML declaration. Returns (bytes, changed)."""
    bom = data.startswith(codecs.BOM_UTF8)
    try:
        text, strict = data.decode("utf-8-sig"), True
    except UnicodeDecodeError:
        strict = False
        guess = chardet.detect(data)["encoding"] or "cp1252"
        if guess.lower() == "ascii":
            guess = "cp1252"
        try:
            text = data.decode(guess, errors="replace")
        except LookupError:
            text = data.decode("cp1252", errors="replace")
    decl = re.match(r"\s*<\?xml[^>]*?encoding\s*=\s*([\"'])([\w.-]+)\1", text)
    declared = decl.group(2).lower() if decl else ""
    wrong_label = bool(declared) and declared not in ("utf-8", "utf8") and any(ord(c) > 127 for c in text)
    if strict and not bom and not wrong_label:
        return data, False
    if decl:
        text = text[:decl.start(2)] + "utf-8" + text[decl.end(2):]
    text = re.sub(r"(<meta\b[^>]*?charset\s*=\s*[\"']?)([\w-]+)", r"\1utf-8", text, flags=re.I)
    return text.encode("utf-8"), True


def visible_text(data: bytes, alnum_only: bool = False) -> str:
    """Body text without markup or whitespace, the thing a repair must not change."""
    text = to_utf8(data)[0].decode("utf-8")
    m = re.search(r"<body\b[^>]*>", text, re.I)
    if m:
        text = text[m.end():]
    text = re.sub(r"<!--.*?-->|<(script|style)\b.*?</\1\s*>", "", text, flags=re.S | re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    if alnum_only:
        return "".join(c for c in text if c.isalnum())
    return re.sub(r"\s+", "", text)


# ---------------------------------------------------------------------- book

def _local(tag) -> str:
    return (tag.name or "").split(":")[-1]


class Book:
    """An EPUB held in memory: every file plus the parsed package document."""

    def __init__(self, path: str):
        self.path = str(path)
        self.lang: Optional[str] = None  # set by repair_epub: the language to write when the book has none
        self.files: dict[str, bytes] = {}
        self.infos = []
        self.fatal: list[Problem] = []
        self.opf_path = ""
        self.opf_dir = ""
        self.soup: Optional[BeautifulSoup] = None
        try:
            with ZipFile(self.path) as zf:
                self.infos = zf.infolist()
                for info in self.infos:
                    if not info.is_dir():
                        self.files[info.filename] = zf.read(info.filename)
        except (BadZipFile, OSError, EOFError) as e:
            self.fatal.append(Problem("zip.unreadable", f"not a readable zip: {e}"))
            return
        self._load_package()

    def _load_package(self) -> None:
        container = self.files.get("META-INF/container.xml")
        m = re.search(rb'full-path\s*=\s*["\']([^"\']+)["\']', container or b"")
        if not m:
            self.fatal.append(Problem("container.missing", "META-INF/container.xml missing or without a rootfile"))
            return
        self.opf_path = m.group(1).decode("utf-8", "replace")
        if self.opf_path not in self.files:
            self.fatal.append(Problem("package.missing", f"package document not found: {self.opf_path}"))
            return
        self.opf_dir = posixpath.dirname(self.opf_path)
        self.soup = BeautifulSoup(to_utf8(self.files[self.opf_path])[0], "lxml-xml")
        if not self.soup.find("manifest") or not self.soup.find("spine"):
            self.fatal.append(Problem("package.invalid", "package document has no manifest or spine"))

    # --- paths
    def abs(self, href: str) -> str:
        return posixpath.normpath(posixpath.join(self.opf_dir, unquote(href.split("#")[0])))

    def rel(self, name: str) -> str:
        return quote(posixpath.relpath(name, self.opf_dir or "."))

    def find_name(self, name: str) -> Optional[str]:
        """Zip entry matching name, ignoring case."""
        low = name.lower()
        return next((n for n in self.files if n.lower() == low), None)

    # --- package access
    def items(self):
        return self.soup.find("manifest").find_all("item")

    def spine(self):
        return self.soup.find("spine")

    def version(self) -> str:
        return (self.soup.find("package") or {}).get("version", "") or ""

    def is_nav(self, item) -> bool:
        return "nav" in (item.get("properties") or "").split()

    def doc_names(self) -> list[str]:
        """Content documents: manifest items with an (X)HTML type, plus .xhtml files nobody listed."""
        names = [self.abs(i["href"]) for i in self.items()
                 if i.get("media-type") in DOC_TYPES and i.get("href")]
        names += [n for n in self.files if n.lower().endswith(DOC_EXT) and n not in names]
        return [n for n in dict.fromkeys(names) if n in self.files]

    def save_opf(self) -> None:
        self.files[self.opf_path] = serialize_opf(self.soup).encode("utf-8")

    def new_id(self, base: str) -> str:
        used = {i.get("id") for i in self.items()}
        base = re.sub(r"[^A-Za-z0-9_.-]", "-", base) or "item"
        if base[0].isdigit():
            base = "x" + base
        candidate, n = base, 1
        while candidate in used:
            n += 1
            candidate = f"{base}-{n}"
        return candidate

    def drop_item(self, item) -> None:
        item_id = item.get("id")
        for ref in self.spine().find_all("itemref", idref=item_id):
            ref.decompose()
        if self.spine().get("toc") == item_id:
            del self.spine()["toc"]
        for meta in self.soup.find_all("meta", attrs={"name": "cover", "content": item_id}):
            meta.decompose()
        item.decompose()
        self.save_opf()

    def write(self, dst: str) -> None:
        with ZipFile(dst, "w", compression=ZIP_DEFLATED) as zf:
            zf.writestr("mimetype", MIME, compress_type=ZIP_STORED)
            for name, data in self.files.items():
                if name != "mimetype":
                    zf.writestr(name, data)


# --------------------------------------------------------------------- rules

def rule_package(b: Book) -> list[Problem]:
    return list(b.fatal)


def rule_mimetype(b: Book) -> list[Problem]:
    msgs = []
    if "mimetype" not in b.files:
        msgs.append("missing")
    elif b.files["mimetype"] != MIME:
        msgs.append("wrong content")
    first = b.infos[0] if b.infos else None
    if first is None or first.filename != "mimetype":
        msgs.append("not the first entry")
    elif first.compress_type != ZIP_STORED:
        msgs.append("compressed")
    if not msgs:
        return []
    return [Problem("mimetype", "mimetype " + ", ".join(msgs), "mimetype",
                    fix=lambda: b.files.__setitem__("mimetype", MIME))]


def rule_encoding(b: Book) -> list[Problem]:
    def fix(name):
        b.files[name] = to_utf8(b.files[name])[0]
        if name == b.opf_path:
            b.soup = BeautifulSoup(b.files[name], "lxml-xml")
    return [Problem("encoding", "not UTF-8 (or declared encoding does not match)", name,
                    fix=lambda name=name: fix(name))
            for name, data in b.files.items()
            if name.lower().endswith(TEXT_EXT) and to_utf8(data)[1]]


def rule_manifest_files(b: Book) -> list[Problem]:
    problems = []
    for item in b.items():
        href = item.get("href", "")
        if not href or re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", href):
            continue  # remote resource
        name = b.abs(href)
        if name in b.files:
            continue
        match = b.find_name(name)
        if match:
            def fix(item=item, match=match):
                item["href"] = b.rel(match)
                b.save_opf()
            problems.append(Problem("manifest.case", f"manifest href differs in case from the file: {href}", match, fix=fix))
        else:
            problems.append(Problem("manifest.missing-file", f"manifest lists a file that is not in the zip: {href}",
                                    fix=lambda item=item: b.drop_item(item)))
    return problems


def rule_manifest_unlisted(b: Book) -> list[Problem]:
    listed = {b.abs(i["href"]).lower() for i in b.items() if i.get("href")}  # case: see manifest.case
    problems = []
    for name in list(b.files):
        base, ext = posixpath.basename(name), posixpath.splitext(name)[1].lower()
        if name.lower() in listed or name in (b.opf_path, "mimetype") or name.startswith("META-INF/"):
            continue
        if base in JUNK or base.startswith("._") or name.startswith("__MACOSX/"):
            problems.append(Problem("manifest.junk", "system junk file in the zip", name,
                                    fix=lambda name=name: b.files.pop(name)))
        elif ext in EXT_TYPES:
            def fix(name=name, ext=ext):
                item = b.soup.new_tag("item")
                item["id"] = b.new_id(posixpath.splitext(posixpath.basename(name))[0])
                item["href"] = b.rel(name)
                item["media-type"] = EXT_TYPES[ext]
                b.soup.find("manifest").append(item)
                b.save_opf()
            problems.append(Problem("manifest.unlisted", "file in the zip but not in the manifest", name, fix=fix))
        else:
            problems.append(Problem("manifest.unlisted", "unknown file type not in the manifest", name, "warning"))
    return problems


def rule_media_type(b: Book) -> list[Problem]:
    problems = []
    for item in b.items():
        ext = posixpath.splitext(item.get("href", ""))[1].lower()
        want, have = EXT_TYPES.get(ext), item.get("media-type")
        if ext in RETYPE_EXT and have != want:
            def fix(item=item, want=want):
                item["media-type"] = want
                b.save_opf()
            problems.append(Problem("manifest.media-type", f"{item['href']} declared as {have}, should be {want}",
                                    b.abs(item["href"]), fix=fix))
    return problems


def rule_manifest_ids(b: Book) -> list[Problem]:
    seen, problems = set(), []
    for item in b.items():
        if item.get("id") in seen:
            problems.append(Problem("manifest.duplicate-id", f"duplicate manifest id: {item.get('id')}"))
        seen.add(item.get("id"))
    return problems


def rule_spine(b: Book) -> list[Problem]:
    ids = {i.get("id") for i in b.items()}
    problems = []
    refs = b.spine().find_all("itemref")
    if not refs:
        problems.append(Problem("spine.empty", "the spine has no items"))
    for ref in refs:
        if ref.get("idref") not in ids:
            def fix(ref=ref):
                ref.decompose()
                b.save_opf()
            problems.append(Problem("spine.bad-idref", f"spine item {ref.get('idref')} is not in the manifest", fix=fix))
    ncx = next((i for i in b.items() if i.get("media-type") == NCX_TYPE), None)
    toc = b.spine().get("toc")
    if ncx and toc != ncx.get("id"):
        def fix_toc(ncx=ncx):
            b.spine()["toc"] = ncx["id"]
            b.save_opf()
        problems.append(Problem("spine.toc", "spine toc attribute does not point to the NCX", fix=fix_toc))
    elif toc and not ncx:
        def drop_toc():
            del b.spine()["toc"]
            b.save_opf()
        problems.append(Problem("spine.toc", "spine toc attribute points to nothing", fix=drop_toc))
    return problems


def _text(tag) -> str:
    return tag.get_text().strip() if tag else ""


def serialize_opf(soup) -> str:
    """
    The package document as text. bs4 prints elements with an "opf:" prefix when the file also
    declares xmlns:opf next to the default namespace; readers that match plain names miss those.
    """
    text = str(soup)
    if re.search(r'<package\b[^>]*\sxmlns="http://www.idpf.org/2007/opf"', text):
        text = re.sub(r"<(/?)opf:(?=[A-Za-z])", r"<\1", text)
    return text


def _dc_dates(soup) -> list:
    return [t for t in soup.find("metadata").find_all(True) if _local(t) == "date" and t.namespace == DC_NS]


def merge_extra_dates(soup) -> int:
    """EPUB 3 allows one dc:date. The first stays, the others become plain meta entries (nothing is lost)."""
    dates = _dc_dates(soup)
    for n, date in enumerate(dates[1:], 2):
        legacy = soup.new_tag("meta")
        legacy["name"] = "date-" + (date.get("opf:event") or str(n))
        legacy["content"] = date.get_text().strip()
        date.replace_with(legacy)
    return max(0, len(dates) - 1)


def convert_opf_attributes(soup) -> int:
    """
    EPUB 2 put role, file-as, scheme and event on dc: elements as opf: attributes; EPUB 3 does not
    allow them. role and file-as become refining meta elements, scheme and event are dropped.
    """
    meta, changed = soup.find("metadata"), 0
    used = {t.get("id") for t in soup.find_all(id=True)}
    for tag in list(meta.find_all(True)):
        if tag.name == "meta" and tag.get("name"):
            continue  # legacy name/content meta stays valid
        for attr in [a for a in tag.attrs if a.startswith("opf:")]:
            value = tag.attrs.pop(attr)
            changed += 1
            prop = {"role": "role", "file-as": "file-as"}.get(attr[4:])
            if not prop:
                continue
            if not tag.get("id"):
                n = 1
                while f"{tag.name}-{n}" in used:
                    n += 1
                tag["id"] = f"{tag.name}-{n}"
                used.add(tag["id"])
            ref = soup.new_tag("meta")
            ref["refines"], ref["property"] = "#" + tag["id"], prop
            if prop == "role":
                ref["scheme"] = "marc:relators"
            ref.string = value
            meta.append(ref)
    return changed


def add_modified(soup) -> None:
    """dcterms:modified, required by EPUB 3: set to now (UTC)."""
    tag = soup.new_tag("meta")
    tag["property"] = "dcterms:modified"
    tag.string = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    soup.find("metadata").append(tag)


def upgrade_package(soup) -> list[str]:
    """Make the package document EPUB 3 (no file is touched). Returns what changed."""
    package, meta, changes = soup.find("package"), soup.find("metadata"), []
    if package is None or meta is None:
        return changes
    if not (package.get("version") or "").startswith("3"):
        package["version"] = "3.0"
        changes.append("version")
    if not meta.find("meta", attrs={"property": "dcterms:modified"}):
        add_modified(soup)
        changes.append("modified")
    if merge_extra_dates(soup):
        changes.append("dates")
    if convert_opf_attributes(soup):
        changes.append("opf-attributes")
    return changes


W3CDTF = re.compile(r"^\d{4}(-\d\d(-\d\d(T\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:\d\d))?)?)?$")
LOOSE_DATE = re.compile(r"^(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d(?::\d\d)?)\s*(Z|[+-]\d\d:?\d\d)?$")


def _w3cdtf(text: str) -> Optional[str]:
    """The same date in a form EPUB accepts, or None when it can not be read."""
    text = text.strip()
    if W3CDTF.match(text):
        return text
    m = LOOSE_DATE.match(text)
    if not m:
        return None
    zone = m.group(3) or "Z"
    if zone not in ("Z",) and ":" not in zone:
        zone = zone[:3] + ":" + zone[3:]
    return f"{m.group(1)}T{m.group(2)}{zone}"


HTTP_EQUIV = re.compile(r"""<meta\b[^>]*http-equiv\s*=\s*["']content-type["'][^>]*>""", re.I)
EMPTY_TITLE = re.compile(r"<title\s*/>|<title>\s*</title>", re.I)


def rule_epub3(b: Book) -> list[Problem]:
    """The target format is EPUB 3: package version and HTML5 doctype."""
    problems = []

    def fix_package():
        upgrade_package(b.soup)
        b.save_opf()
    if not b.version().startswith("3"):
        problems.append(Problem("epub3.version", f"package is EPUB {b.version() or '?'}, not 3", fix=fix_package))
    elif any(a.startswith("opf:") for t in b.soup.find("metadata").find_all(True) if not t.get("name") for a in t.attrs):
        problems.append(Problem("epub3.opf-attributes", "opf: attributes on metadata are not allowed in EPUB 3", fix=fix_package))
    elif len(_dc_dates(b.soup)) > 1:
        problems.append(Problem("epub3.dates", "EPUB 3 allows a single dc:date", fix=fix_package))

    def fix_doctype(name):
        text = _text_of(b, name)
        b.files[name] = re.sub(r"<!DOCTYPE[^>]*>", "<!DOCTYPE html>", text, count=1, flags=re.I).encode("utf-8")
    def fix_charset_meta(name):
        text = _text_of(b, name)
        b.files[name] = HTTP_EQUIV.sub(lambda m: re.sub(r"""content\s*=\s*["'][^"']*["']""", 'content="text/html; charset=utf-8"', m.group(0)),
                                       text).encode("utf-8")

    def fix_title(name):
        text = _text_of(b, name)
        title = html.escape(_text(b.soup.find(lambda t: _local(t) == "title" and t.namespace == DC_NS)), quote=False)
        b.files[name] = EMPTY_TITLE.sub(f"<title>{title}</title>", text, count=1).encode("utf-8")

    book_title = _text(b.soup.find(lambda t: _local(t) == "title" and t.namespace == DC_NS))
    for name in b.doc_names():
        text = _text_of(b, name)
        m = re.search(r"<!DOCTYPE[^>]*>", text, re.I)
        if m and re.sub(r"\s+", " ", m.group(0)).lower() != "<!doctype html>":
            problems.append(Problem("epub3.doctype", "not the HTML5 doctype", name, fix=lambda name=name: fix_doctype(name)))
        for meta_tag in HTTP_EQUIV.finditer(text):
            if "text/html; charset=utf-8" not in meta_tag.group(0).lower():
                problems.append(Problem("epub3.charset-meta", "content-type meta must say text/html; charset=utf-8", name,
                                        fix=lambda name=name: fix_charset_meta(name)))
                break
        if EMPTY_TITLE.search(text):
            problems.append(Problem("epub3.empty-title", "the title element is empty", name,
                                    fix=(lambda name=name: fix_title(name)) if book_title else None))
    return problems


def rule_metadata(b: Book) -> list[Problem]:
    meta = b.soup.find("metadata")
    problems = []
    if meta is None:
        return [Problem("metadata.missing", "package has no metadata")]
    find = lambda name: [t for t in meta.find_all(True) if _local(t) == name and t.namespace == DC_NS]
    if not any(_text(t) for t in find("title")):
        problems.append(Problem("metadata.title", "no dc:title"))
    langs = [_text(t) for t in find("language") if _text(t)]

    def set_language():
        tag = next((t for t in find("language")), None)
        if tag is None:
            if not (b.soup.find("package").get("xmlns:dc") or meta.get("xmlns:dc")):
                meta["xmlns:dc"] = DC_NS
            tag = b.soup.new_tag("language", nsprefix="dc", namespace=DC_NS)
            meta.append(tag)
        tag.string = b.lang
        b.save_opf()
    fix_language = set_language if b.lang else None  # only when the user said which language
    if not langs:
        problems.append(Problem("metadata.language", "no dc:language", fix=fix_language))
    elif langs[0].lower() == "und" or not LANG_RE.match(langs[0]):
        problems.append(Problem("metadata.language", f"language is not a usable code: {langs[0]!r}", severity="warning", fix=fix_language))

    def dc(name, text, **attrs):
        tag = b.soup.new_tag(name, nsprefix="dc", namespace=DC_NS)
        tag.string = text
        tag.attrs.update(attrs)
        if not (b.soup.find("package").get("xmlns:dc") or meta.get("xmlns:dc")):
            meta["xmlns:dc"] = DC_NS
        meta.append(tag)

    idents = find("identifier")
    uid = b.soup.find("package").get("unique-identifier", "")
    valid_uid = any(t.get("id") == uid and _text(t) for t in idents)
    empty = [t for t in idents if not _text(t)]
    if not valid_uid:
        def fix_uid():
            good = next((t for t in idents if _text(t)), None)
            if good is None:
                dc("identifier", "urn:uuid:" + str(uuid.uuid4()), id="bookid")
                b.soup.find("package")["unique-identifier"] = "bookid"
            else:
                good["id"] = good.get("id") or "bookid"
                b.soup.find("package")["unique-identifier"] = good["id"]
            for t in empty:
                t.decompose()
            b.save_opf()
        problems.append(Problem("metadata.identifier", "no dc:identifier referenced by unique-identifier", fix=fix_uid))
    if empty and valid_uid:
        def drop_empty():
            for t in empty:
                t.decompose()
            b.save_opf()
        problems.append(Problem("metadata.identifier", "empty dc:identifier", fix=drop_empty))
    if b.version().startswith("3") and not meta.find("meta", attrs={"property": "dcterms:modified"}):
        def fix_modified():
            add_modified(b.soup)
            b.save_opf()
        problems.append(Problem("metadata.modified", "EPUB 3 needs dcterms:modified", fix=fix_modified))
    for date in find("date"):
        fixed = _w3cdtf(_text(date))
        if fixed == _text(date):
            continue
        def fix_date(date=date, fixed=fixed):
            date.string = fixed
            b.save_opf()
        problems.append(Problem("metadata.date", f"date {_text(date)!r} is not a valid W3C date",
                                fix=fix_date if fixed else None, severity="error" if fixed else "warning"))
    return problems


def _strict_parse(data: bytes) -> bool:
    try:
        etree.fromstring(data, etree.XMLParser(resolve_entities=False))
        return True
    except etree.XMLSyntaxError:
        return False


def _make_wellformed(data: bytes) -> bytes:
    text = to_utf8(data)[0].decode("utf-8")

    def named(m):
        name = m.group(1)
        return m.group(0) if name in XML_ENTITIES or name not in name2codepoint else f"&#{name2codepoint[name]};"
    text = re.sub(r"&([A-Za-z][A-Za-z0-9]*);", named, text)
    if "epub:" in text and "xmlns:epub" not in text:
        text = re.sub(r"<html\b", '<html xmlns:epub="http://www.idpf.org/2007/ops"', text, count=1)
    attempt = text.encode("utf-8")
    if _strict_parse(attempt):
        return attempt
    body = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
    try:
        root = lxml_html.document_fromstring(body)
        out = etree.tostring(root, encoding="unicode", method="xml")
    except (etree.ParserError, ValueError) as e:
        raise RepairError(f"HTML reparse failed: {e}")
    if "xmlns=" not in out[:300]:
        out = re.sub(r"<html\b", f'<html xmlns="{XHTML_NS}"', out, count=1)
    result = ('<?xml version="1.0" encoding="utf-8"?>\n' + out).encode("utf-8")
    if not _strict_parse(result):
        raise RepairError("still not well-formed after reparse")
    return result


def rule_wellformed(b: Book) -> list[Problem]:
    def fix(name):
        b.files[name] = _make_wellformed(b.files[name])
    return [Problem("xhtml.not-wellformed", "not well-formed XML", name, fix=lambda name=name: fix(name))
            for name in b.doc_names() if not _strict_parse(to_utf8(b.files[name])[0])]


ID_RE = re.compile(r"""\b(?:id|name)\s*=\s*["']([^"']*)["']""", re.I)
ONLY_ID_RE = re.compile(r"""\sid\s*=\s*["']([^"']*)["']""", re.I)


def _text_of(b: Book, name: str) -> str:
    return to_utf8(b.files[name])[0].decode("utf-8")


def rule_duplicate_ids(b: Book) -> list[Problem]:
    problems = []
    for name in b.doc_names():
        ids = ONLY_ID_RE.findall(_text_of(b, name))
        dup = sorted({i for i in ids if i and ids.count(i) > 1})
        if dup:
            problems.append(Problem("xhtml.duplicate-id", f"duplicate ids: {', '.join(dup[:5])}", name))
    return problems


def _is_external(href: str) -> bool:
    return bool(re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", href)) or href.startswith("//")


def _target(b: Book, base: str, href: str, ids_cache: dict) -> tuple[str, str]:
    """
    Judge an internal link. Returns (verdict, new_href):
    ok | file (target missing) | anchor (fragment missing) | case (fix the file name).
    """
    file_part, _, frag = html.unescape(href).partition("#")
    name = base if not file_part else posixpath.normpath(posixpath.join(posixpath.dirname(base), unquote(file_part)))
    if name not in b.files:
        match = b.find_name(name)
        if match is None:
            return "file", ""
        return "case", quote(posixpath.relpath(match, posixpath.dirname(base))) + (("#" + frag) if frag else "")
    if frag and name.lower().endswith(DOC_EXT):
        if name not in ids_cache:
            ids_cache[name] = {html.unescape(i) for i in ID_RE.findall(_text_of(b, name))}
        if unquote(frag) not in ids_cache[name]:
            return "anchor", file_part
    return "ok", ""


A_TOKEN = re.compile(r"<a\b([^>]*)>|</a\s*>", re.I)
HREF_ATTR = re.compile(r"""(\bhref\s*=\s*)(["'])(.*?)\2""", re.I | re.S)


def _fix_links(b: Book, name: str) -> None:
    text, cache, out, stack, last = _text_of(b, name), {}, [], [], 0
    for m in A_TOKEN.finditer(text):
        out.append(text[last:m.start()])
        last = m.end()
        if m.group(0)[1] == "/":
            out.append("" if stack and stack.pop() == "unwrap" else m.group(0))
            continue
        attrs, href = m.group(1), HREF_ATTR.search(m.group(1))
        action = "keep"
        if href and href.group(3) and not _is_external(href.group(3)):
            verdict, new = _target(b, name, href.group(3), cache)
            if verdict == "file" or (verdict == "anchor" and not new):
                action = "unwrap"
            elif verdict in ("case", "anchor"):
                attrs = attrs[:href.start(3)] + html.escape(new, quote=False) + attrs[href.end(3):]
        stack.append(action)
        out.append("" if action == "unwrap" else f"<a{attrs}>")
    out.append(text[last:])
    b.files[name] = "".join(out).encode("utf-8")


def rule_links(b: Book) -> list[Problem]:
    nav_names = {b.abs(i["href"]) for i in b.items() if b.is_nav(i) and i.get("href")}
    problems = []
    for name in b.doc_names():
        if name in nav_names:
            continue
        cache, bad = {}, []
        for m in A_TOKEN.finditer(_text_of(b, name)):
            href = HREF_ATTR.search(m.group(1) or "")
            if href and href.group(3) and not _is_external(href.group(3)):
                verdict, _ = _target(b, name, href.group(3), cache)
                if verdict != "ok":
                    bad.append(href.group(3))
        if bad:
            problems.append(Problem("link.broken", f"{len(bad)} broken internal link(s), e.g. {bad[0]}", name,
                                    fix=lambda name=name: _fix_links(b, name)))
    return problems


def rule_resources(b: Book) -> list[Problem]:
    pattern = re.compile(r"""<(?:img\b[^>]*?\bsrc|link\b[^>]*?\bhref)\s*=\s*["']([^"']+)["']""", re.I)
    problems = []
    for name in b.doc_names():
        missing = []
        for src in pattern.findall(_text_of(b, name)):
            if _is_external(src) or src.startswith("data:"):
                continue
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(html.unescape(src).split("#")[0])))
            if target not in b.files:
                missing.append(src)
        if missing:
            problems.append(Problem("resource.missing", f"{len(missing)} missing image/stylesheet(s), e.g. {missing[0]}",
                                    name, "warning"))
    return problems


def rule_guide(b: Book) -> list[Problem]:
    """The EPUB 2 guide: a reference to a missing file goes, one to a missing fragment loses the fragment."""
    problems, cache = [], {}
    for ref in b.soup.find_all("reference"):
        href = ref.get("href", "")
        if not href or _is_external(href):
            continue
        verdict, new = _target(b, b.opf_path, href, cache)
        if verdict == "ok":
            continue

        def fix(ref=ref, verdict=verdict, new=new):
            if verdict == "file":
                ref.decompose()
            else:
                ref["href"] = new
            b.save_opf()
        problems.append(Problem("guide.broken", f"guide reference {href} points to nothing", fix=fix if verdict in ("file", "anchor", "case") else None))
    return problems


def rule_toc(b: Book) -> list[Problem]:
    """Dead links in the NCX and nav: Phase 4 rebuilds them, so only reported."""
    problems = []
    for item in b.items():
        name = b.abs(item.get("href", ""))
        if name not in b.files:
            continue
        if item.get("media-type") == NCX_TYPE:
            hrefs = re.findall(r"""<content\b[^>]*\bsrc\s*=\s*["']([^"']+)["']""", _text_of(b, name))
        elif b.is_nav(item):
            hrefs = [h for h in re.findall(r"""<a\b[^>]*\bhref\s*=\s*["']([^"']+)["']""", _text_of(b, name))]
        else:
            continue
        cache = {}
        dead = [h for h in hrefs if not _is_external(h) and _target(b, name, h, cache)[0] in ("file", "anchor")]
        if dead:
            problems.append(Problem("toc.broken-link", f"{len(dead)} dead TOC link(s), e.g. {dead[0]} (Phase 4 rebuilds the TOC)",
                                    name, "warning"))
    return problems


# order matters: encoding before parsing, the manifest before anything that reads it
RULES = [
    rule_mimetype, rule_encoding, rule_manifest_files, rule_manifest_unlisted, rule_media_type,
    rule_manifest_ids, rule_spine, rule_epub3, rule_metadata, rule_wellformed, rule_duplicate_ids,
    rule_links, rule_resources, rule_guide, rule_toc,
]


def _run(b: Book, apply: bool) -> tuple[list[Problem], list[Problem]]:
    """Run every rule. With apply, fixes run in place. Returns (fixed, found-but-not-fixed)."""
    fixed, left = [], []
    for problem in rule_package(b):
        left.append(problem)
    if left:
        return fixed, left
    for rule in RULES:
        for p in rule(b):
            if not (apply and p.fix):
                left.append(p)
                continue
            before = b.files.get(p.file)
            guarded = before is not None and p.file.lower().endswith(DOC_EXT)
            try:
                p.fix()
            except RepairError as e:
                p.message += f" (not repaired: {e})"
                p.fix = None
                left.append(p)
                continue
            if guarded and (p.file not in b.files or visible_text(b.files[p.file]) != visible_text(before)):
                b.files[p.file] = before
                p.reverted, p.fix = True, None
                p.message += " (not repaired: it would change the text)"
                left.append(p)
            else:
                fixed.append(p)
    return fixed, left


def check_epub(path: str) -> list[Problem]:
    """Every problem found in the book; nothing is modified."""
    return _run(Book(path), apply=False)[1]


@dataclass
class RepairResult:
    fixed: list[Problem]
    remaining: list[Problem]

    def summary(self) -> list[str]:
        counts: dict[str, int] = {}
        for p in self.fixed:
            counts[p.rule] = counts.get(p.rule, 0) + 1
        return [f"{rule} x{n}" if n > 1 else rule for rule, n in sorted(counts.items())]


def repair_epub(src: str, dst: str, lang: Optional[str] = None) -> RepairResult:
    """Write a repaired copy of src to dst (a plain copy when there is nothing to fix). lang fills a missing language."""
    book = Book(src)
    book.lang = lang
    fixed, left = _run(book, apply=True)
    if not fixed:
        if not book.fatal:
            shutil.copyfile(src, dst)
        return RepairResult([], left)
    book.write(dst)
    return RepairResult(fixed, check_epub(dst))


def run_repair(input_epub: str, output_epub: str, report, lang: Optional[str] = None) -> bool:
    """Pipeline step R: repair, and record what was done on the report."""
    try:
        result = repair_epub(input_epub, output_epub, lang)
    except Exception as e:  # a repair bug must not take the pipeline down
        report.validation_errors.append(f"Repair failed: {e}")
        return False
    report.phases_run.append("R")
    report.repairs.extend(result.summary())
    if result.fixed:
        report.warnings.append(f"Repair fixed {len(result.fixed)} problem(s): {', '.join(result.summary())}")
    return not any(p.rule.startswith(("zip.", "container.", "package.")) for p in result.remaining)


def print_problems(problems: list[Problem], limit: int = 5) -> None:
    if not problems:
        print("No problems found.")
        return
    by_rule: dict[str, list[Problem]] = {}
    for p in problems:
        by_rule.setdefault(p.rule, []).append(p)
    for rule, items in sorted(by_rule.items()):
        first = items[0]
        print(f"[{first.severity}] {rule} x{len(items)}{' (fixable)' if first.fixable else ''}")
        for p in items[:limit]:
            print(f"    {p.file + ': ' if p.file else ''}{p.message}")
        if len(items) > limit:
            print(f"    ... and {len(items) - limit} more")


# ---------------------------------------------------------- text fingerprint

def fingerprint(path: str) -> Optional[tuple[int, str]]:
    """(length, sha1) of the letters and digits of the spine documents, in reading order."""
    try:
        b = Book(path)
        if b.fatal:
            return None
        by_id = {i.get("id"): b.abs(i["href"]) for i in b.items() if i.get("href")}
        digest, total = hashlib.sha1(), 0
        for ref in b.spine().find_all("itemref"):
            name = by_id.get(ref.get("idref"))
            if name in b.files and name.lower().endswith(DOC_EXT):
                text = visible_text(b.files[name], alnum_only=True)
                digest.update(text.encode("utf-8"))
                total += len(text)
        return total, digest.hexdigest()
    except Exception:
        return None


class TextGuard:
    """Refuses a phase output whose book text differs from the previous step."""

    def __init__(self, report, path: str):
        self.report = report
        self.fp = fingerprint(path)

    def accept(self, phase: str, path: str, rebase: bool = False) -> bool:
        if self.fp is None:
            return True
        new = fingerprint(path)
        if new is None or new == self.fp or rebase:
            self.fp = new or self.fp
            return True
        self.report.warnings.append(
            f"Phase {phase} discarded: it changed the book text ({self.fp[0]} -> {new[0]} letters and digits)"
        )
        return False
