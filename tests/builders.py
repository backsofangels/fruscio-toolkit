"""Shared EPUB builders and structural checks for the test suite."""

import posixpath
import re
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from bs4 import BeautifulSoup

NCX_MEDIA = "application/x-dtbncx+xml"


def page(body: str, head: str = "<title>T</title>") -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
        f"<head>{head}</head><body>{body}</body></html>"
    )


def build_epub(
    path: Path,
    chapters: dict,
    *,
    opf_dir: str = "",
    version: str = "3.0",
    language: str = "en",
    metadata: str = "",
    spine_attrs: str = "",
    ncx_points: str = "",
    nav_items: str = "",
    css: dict | None = None,
    extra_files: dict | None = None,
) -> str:
    """
    Write a valid minimal EPUB. chapters/css map names (relative to the OPF folder) to text.
    ncx_points: navPoint XML for toc.ncx. nav_items: <li> XML for a nav.xhtml (EPUB3).
    """
    if version.startswith("3") and "dcterms:modified" not in metadata:
        metadata += '<meta property="dcterms:modified">2020-01-01T00:00:00Z</meta>'
    items, spine = [], []
    files = {}
    for i, (name, text) in enumerate(chapters.items()):
        items.append(f'<item id="c{i}" href="{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="c{i}"/>')
        files[name] = text
    for i, (name, text) in enumerate((css or {}).items()):
        items.append(f'<item id="css{i}" href="{name}" media-type="text/css"/>')
        files[name] = text
    toc_attr = ""
    if ncx_points:
        items.append(f'<item id="ncx" href="toc.ncx" media-type="{NCX_MEDIA}"/>')
        toc_attr = ' toc="ncx"'
        files["toc.ncx"] = (
            '<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
            f"<navMap>{ncx_points}</navMap></ncx>"
        )
    if nav_items:
        items.append('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>')
        files["nav.xhtml"] = page(f'<nav epub:type="toc"><ol>{nav_items}</ol></nav>')
    opf = (
        '<?xml version="1.0"?>'
        f'<package xmlns="http://www.idpf.org/2007/opf" version="{version}" unique-identifier="uid">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title>'
        f'<dc:identifier id="uid">x</dc:identifier><dc:language>{language}</dc:language>{metadata}</metadata>'
        f'<manifest>{"".join(items)}</manifest><spine{toc_attr} {spine_attrs}>{"".join(spine)}</spine></package>'
    )
    opf_path = posixpath.join(opf_dir, "content.opf")
    container = (
        '<?xml version="1.0"?><container version="1.0" '
        'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
        f'<rootfile full-path="{opf_path}" media-type="application/oebps-package+xml"/>'
        "</rootfiles></container>"
    )
    with ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=ZIP_STORED)
        zf.writestr("META-INF/container.xml", container, compress_type=ZIP_DEFLATED)
        zf.writestr(opf_path, opf, compress_type=ZIP_DEFLATED)
        for name, text in {**files, **(extra_files or {})}.items():
            zf.writestr(posixpath.join(opf_dir, name), text, compress_type=ZIP_DEFLATED)
    return str(path)


def add_cover(path, data: bytes, name: str = "cover.png", media: str = "image/png") -> None:
    """Give a book built by build_epub a cover image, declared the EPUB 2 way (meta name="cover")."""
    with ZipFile(path) as zf:
        entries = {i.filename: zf.read(i.filename) for i in zf.infolist()}
    opf_path = re.search(r'full-path="([^"]+)"', entries["META-INF/container.xml"].decode()).group(1)
    opf = entries[opf_path].decode()
    opf = opf.replace("</metadata>", '<meta name="cover" content="cov"/></metadata>')
    opf = opf.replace("</manifest>", f'<item id="cov" href="{name}" media-type="{media}"/></manifest>')
    entries[opf_path] = opf.encode()
    entries[posixpath.join(posixpath.dirname(opf_path), name)] = data
    with ZipFile(path, "w") as zf:
        zf.writestr("mimetype", entries.pop("mimetype"), compress_type=ZIP_STORED)
        for n, d in entries.items():
            zf.writestr(n, d, compress_type=ZIP_DEFLATED)


def numbered_points(*specs: tuple) -> str:
    """navPoint XML from (label, src) pairs, all at top level."""
    return "".join(
        f'<navPoint id="n{i}" playOrder="{i}"><navLabel><text>{label}</text></navLabel>'
        f'<content src="{src}"/></navPoint>'
        for i, (label, src) in enumerate(specs, 1)
    )


def _has_id(text: str, anchor: str) -> bool:
    return re.search(r"""\sid\s*=\s*["']%s["']""" % re.escape(anchor), text) is not None


def _link_problems(zf: ZipFile, base: str, links: list[str], where: str) -> list[str]:
    problems = []
    names = set(zf.namelist())
    for link in links:
        file_part, _, anchor = link.partition("#")
        key = posixpath.normpath(posixpath.join(base, unquote(file_part)))
        if key not in names:
            problems.append(f"{where}: missing file {link}")
        elif anchor and not _has_id(zf.read(key).decode("utf-8", "replace"), unquote(anchor)):
            problems.append(f"{where}: missing anchor {link}")
    return problems


def _opf(zf: ZipFile) -> tuple[str, BeautifulSoup]:
    container = zf.read("META-INF/container.xml").decode("utf-8")
    opf_path = re.search(r'full-path="([^"]+)"', container).group(1)
    return opf_path, BeautifulSoup(zf.read(opf_path), "lxml-xml")


def toc_hrefs(path: str) -> list[str]:
    """Hrefs of the toc nav in the book (empty if there is no nav.xhtml)."""
    with ZipFile(path) as zf:
        opf_path, opf = _opf(zf)
        item = opf.find("item", attrs={"properties": re.compile("nav")})
        if not item:
            return []
        nav = BeautifulSoup(zf.read(posixpath.join(posixpath.dirname(opf_path), item["href"])), "lxml-xml")
        toc = nav.find("nav", attrs={"epub:type": "toc"})
        return [a["href"] for a in toc.find_all("a")] if toc else []


def epub_problems(path: str) -> list[str]:
    """
    Structural problems of an output book; [] means it holds every invariant we rely on:
    intact zip, mimetype first and stored, other files deflated, every manifest item present,
    every TOC link (nav and ncx) pointing to an existing file and anchor.
    """
    problems = []
    with ZipFile(path) as zf:
        if zf.testzip() is not None:
            problems.append("corrupt zip entry")
        infos = zf.infolist()
        if not infos or infos[0].filename != "mimetype" or infos[0].compress_type != ZIP_STORED:
            problems.append("mimetype must be the first entry, stored")
        elif zf.read("mimetype") != b"application/epub+zip":
            problems.append("wrong mimetype content")
        problems += [f"stored, not deflated: {i.filename}" for i in infos[1:] if i.file_size and i.compress_type != ZIP_DEFLATED]
        opf_path, opf = _opf(zf)
        base = posixpath.dirname(opf_path)
        names = set(zf.namelist())
        for item in opf.find_all("item"):
            key = posixpath.normpath(posixpath.join(base, unquote(item.get("href", ""))))
            if key not in names:
                problems.append(f"manifest item missing from zip: {item.get('href')}")
        nav = opf.find("item", attrs={"properties": re.compile("nav")})
        if nav:
            problems += _link_problems(zf, base, toc_hrefs(path), "nav")
        ncx = opf.find("item", attrs={"media-type": NCX_MEDIA})
        if ncx and posixpath.join(base, ncx["href"]) in names:
            ncx_key = posixpath.normpath(posixpath.join(base, ncx["href"]))
            srcs = [c["src"] for c in BeautifulSoup(zf.read(ncx_key), "lxml-xml").find_all("content")]
            problems += _link_problems(zf, posixpath.dirname(ncx_key), srcs, "ncx")
    return problems
