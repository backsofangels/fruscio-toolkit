"""
EPUB 3 to EPUB 2.0.1, for readers that cannot open EPUB 3 (`--epub2`).

The text is never touched: only the package, the markup around it and the style selectors that name a renamed
element. The engine compares the result with the EPUB 3 it came from and drops the conversion if the text differs.

What changes:
- package: version 2.0, no `properties`, no `meta property` (role and file-as move back to opf: attributes),
  the cover is named by `<meta name="cover">`, the NCX is named by `<spine toc>` (built from nav.xhtml when the
  book has none), and nav.xhtml leaves the package unless it is a page of the spine.
- pages: the XHTML 1.1 doctype, HTML5 elements become `div` or `span` with the old name kept as a class, and
  `epub:type`, `role`, `aria-*`, `data-*`, `lang` and a `<meta charset>` go.
"""

import posixpath
import re
from html import escape
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from bs4 import BeautifulSoup
from bs4.element import Doctype, NavigableString

from .core.utils import build_zip_key

OPF_NS = "http://www.idpf.org/2007/opf"
XHTML_NS = "http://www.w3.org/1999/xhtml"
DOCTYPE = '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">'
BLOCK = {"section", "article", "aside", "nav", "header", "footer", "main", "figure", "figcaption", "hgroup", "details", "summary", "dialog"}
INLINE = {"mark", "time", "bdi", "data"}
BODY_OK = {"address", "blockquote", "del", "div", "dl", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "ins", "noscript", "ol", "p", "pre",
           "script", "table", "ul", "form", "fieldset"}  # what XHTML 1.1 lets a body hold directly
FONTS = {"font/otf": "application/vnd.ms-opentype", "application/font-sfnt": "application/vnd.ms-opentype",
         "font/ttf": "application/x-font-ttf", "application/font-woff": "application/x-font-woff", "font/woff": "application/x-font-woff"}
SELECTOR_TAG = re.compile(r"(?<![\w#.\-:\[=\"'])(" + "|".join(sorted(BLOCK | INLINE)) + r")(?![\w\-])")


def _css(text: str) -> str:
    """Selectors that name a renamed element follow it: `section p` becomes `div.section p`.
    shortcut: a div that already has the class matches too, and a selector inside a string is not seen; fine for book styles."""
    kind = lambda m: f"{'div' if m[1] in BLOCK else 'span'}.{m[1]}"
    return re.sub(r"([^{}@;]+)\{", lambda m: SELECTOR_TAG.sub(kind, m[1]) + "{", text)


def _is_toc_nav(nav) -> bool:
    return any(str(v).endswith("toc") for v in nav.attrs.values())


def _page(data: bytes) -> bytes:
    soup = BeautifulSoup(data, "lxml-xml")
    root = soup.find("html")
    if root is None:
        return data
    for tag in soup.find_all(True):
        for attr in list(tag.attrs):
            if attr in ("epub:type", "role", "xmlns:epub", "hidden") or attr.startswith(("aria-", "data-")):
                del tag.attrs[attr]
            elif attr == "lang":
                tag.attrs.setdefault("xml:lang", tag.attrs["lang"])  # XHTML 1.1 has xml:lang only
                del tag.attrs["lang"]
        if tag.namespace == XHTML_NS or tag.namespace is None:
            if tag.name in BLOCK | INLINE:
                old = tag.get("class") or ""
                tag["class"] = " ".join([*(old if isinstance(old, list) else old.split()), tag.name])
                tag.name = "div" if tag.name in BLOCK else "span"
            elif tag.name == "meta" and tag.has_attr("charset"):
                tag.decompose()
            elif tag.name == "img" and not tag.has_attr("alt"):
                tag["alt"] = ""
            elif tag.name == "style" and tag.string:
                tag.string.replace_with(_css(str(tag.string)))
    for old in [s for s in soup.contents if isinstance(s, Doctype)]:
        old.extract()  # the HTML5 doctype goes; the XHTML 1.1 one is written below
    for empty in reversed(soup.find_all(["ul", "ol", "dl"])):  # XHTML 1.1 wants an item in every list; an empty one holds no text
        if not empty.find(True) and not empty.get_text(strip=True):
            empty.decompose()
    for holder in soup.find_all(["body", "blockquote"]):  # XHTML 1.1: these hold blocks only, never bare text or links
        if any((isinstance(c, NavigableString) and c.strip()) or (getattr(c, "name", None) and c.name not in BODY_OK) for c in holder.children):
            wrapper = soup.new_tag("div")
            wrapper.extend(list(holder.contents))
            holder.append(wrapper)
        elif not holder.find(True):
            holder.append(soup.new_tag("div"))  # and they may not be empty
    out = str(soup)
    head, sep, rest = out.partition("?>")
    return (f"{head}{sep}\n{DOCTYPE}\n{rest.lstrip()}" if out.startswith("<?xml") else f"{DOCTYPE}\n{out}").encode("utf-8")


def _ncx_from_nav(nav_html: bytes, nav_dir: str, opf_dir: str, uid: str, title: str) -> bytes:
    nav = next((n for n in BeautifulSoup(nav_html, "lxml-xml").find_all("nav") if _is_toc_nav(n)), None)
    count, depth = [0], [1]

    def walk(ol, level):
        out = ""
        for li in ol.find_all("li", recursive=False):
            link = li.find(["a", "span"])
            if link is None:
                continue
            count[0] += 1
            n, depth[0] = count[0], max(depth[0], level)
            href = link.get("href")
            src = escape(posixpath.relpath(posixpath.normpath(posixpath.join(nav_dir, href)), opf_dir or ".")) if href else ""
            sub = li.find("ol", recursive=False)
            out += (f'<navPoint id="n{n}" playOrder="{n}"><navLabel><text>{escape(link.get_text(" ", strip=True))}</text></navLabel>'
                    f'<content src="{src}"/>{walk(sub, level + 1) if sub else ""}</navPoint>')
        return out

    points = walk(nav.find("ol"), 1) if nav is not None and nav.find("ol") else ""
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head>'
            f'<meta name="dtb:uid" content="{escape(uid)}"/><meta name="dtb:depth" content="{depth[0]}"/>'
            f'<meta name="dtb:totalPageCount" content="0"/><meta name="dtb:maxPageNumber" content="0"/></head>'
            f'<docTitle><text>{escape(title)}</text></docTitle><navMap>{points}</navMap></ncx>').encode("utf-8")


def to_epub2(src: str, dst: str) -> None:
    """Write src (an EPUB) to dst as EPUB 2.0.1."""
    with ZipFile(src) as z:
        files = {i.filename: z.read(i.filename) for i in z.infolist() if not i.is_dir()}
    container = BeautifulSoup(files["META-INF/container.xml"], "lxml-xml")
    opf_path = container.find("rootfile")["full-path"]
    opf_dir = posixpath.dirname(opf_path)
    opf = BeautifulSoup(files[opf_path], "lxml-xml")
    package, metadata, manifest, spine = (opf.find(n) for n in ("package", "metadata", "manifest", "spine"))
    items = {i.get("id"): i for i in manifest.find_all("item")}
    in_spine = {r.get("idref") for r in spine.find_all("itemref")}
    key = lambda item: build_zip_key(opf_dir, item["href"])

    # metadata: role and file-as go back onto the element they described, then every refinement goes
    metadata.attrs.setdefault("xmlns:opf", OPF_NS)
    for meta in metadata.find_all("meta", attrs={"property": True}):
        target = metadata.find(id=meta.get("refines", "").lstrip("#")) if meta.get("refines") else None
        if target is not None and meta["property"] in ("role", "file-as"):
            target[f"opf:{meta['property']}"] = meta.get_text(strip=True)
        meta.decompose()
    ident = metadata.find(id=package["unique-identifier"]) if package.get("unique-identifier") else None
    uid = (ident or metadata.find("identifier") or metadata).get_text(strip=True)
    title = (metadata.find("title") or metadata).get_text(strip=True)

    # manifest: the cover by meta, nav out unless it is a page, an NCX for the contents, plain media types
    cover = next((i for i in items.values() if "cover-image" in (i.get("properties") or "").split()), None)
    if cover is not None and metadata.find("meta", attrs={"name": "cover"}) is None:
        metadata.append(opf.new_tag("meta", attrs={"name": "cover", "content": cover["id"]}))
    nav = next((i for i in items.values() if "nav" in (i.get("properties") or "").split()), None)
    ncx = next((i for i in items.values() if i.get("media-type") == "application/x-dtbncx+xml"), None)
    if ncx is None and nav is not None and key(nav) in files:
        ncx_file = posixpath.join(opf_dir, "toc.ncx")
        files[ncx_file] = _ncx_from_nav(files[key(nav)], posixpath.dirname(key(nav)), opf_dir, uid, title)
        ncx = opf.new_tag("item", attrs={"id": "ncx", "href": "toc.ncx", "media-type": "application/x-dtbncx+xml"})
        manifest.append(ncx)
    if nav is not None and nav["id"] not in in_spine:
        files.pop(key(nav), None)
        nav.decompose()
    for item in manifest.find_all("item"):
        item.attrs.pop("properties", None)
        item["media-type"] = FONTS.get(item.get("media-type"), item.get("media-type"))
    for ref in spine.find_all("itemref"):
        ref.attrs.pop("properties", None)
    spine.attrs.pop("page-progression-direction", None)
    if ncx is not None:
        spine["toc"] = ncx["id"]
    package.attrs.pop("prefix", None)
    package["version"] = "2.0"

    # the documents and the styles
    for item in manifest.find_all("item"):
        k = key(item)
        if k not in files:
            continue
        if item.get("media-type") == "application/xhtml+xml":
            files[k] = _page(files[k])
        elif item.get("media-type") == "text/css":
            files[k] = _css(files[k].decode("utf-8", "replace")).encode("utf-8")
    files[opf_path] = str(opf).encode("utf-8")

    with ZipFile(dst, "w") as out:
        out.writestr("mimetype", files.pop("mimetype", b"application/epub+zip"), compress_type=ZIP_STORED)
        for name, data in files.items():
            out.writestr(name, data, compress_type=ZIP_DEFLATED)
