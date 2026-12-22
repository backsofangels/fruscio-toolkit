"""
Cover and contents of an EPUB, for the before and after view on the web page.

Read only: nothing is written. The cover is served as an image only when its bytes really are one of the four
raster types below (an SVG or HTML "cover" would run as a page on the server's address).
"""

import posixpath
from zipfile import BadZipFile, ZipFile

from bs4 import BeautifulSoup

from .core.utils import build_zip_key, parse_ncx_entries, resolve_ncx_path, safe_read

MAX_COVER = 8 * 1024 * 1024
SHOWN = 12  # contents entries listed; the page says how many more there are
MAGIC = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"))


def _kind(data: bytes) -> str | None:
    for magic, mime in MAGIC:
        if data.startswith(magic):
            return mime
    return "image/webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None


def _opf(z: ZipFile) -> tuple[str, BeautifulSoup]:
    container = BeautifulSoup(z.read("META-INF/container.xml"), "lxml-xml")
    path = container.find("rootfile")["full-path"]
    return path, BeautifulSoup(z.read(path), "lxml-xml")


def _cover_key(opf_path: str, opf: BeautifulSoup) -> str | None:
    items = {i.get("id"): i for i in opf.find_all("item")}
    chosen = next((i for i in items.values() if "cover-image" in (i.get("properties") or "").split()), None)
    if not chosen:
        named = opf.find("meta", attrs={"name": "cover"})
        chosen = items.get(named.get("content")) if named else None
    return build_zip_key(posixpath.dirname(opf_path), chosen["href"]) if chosen and chosen.get("href") else None


def _contents(z: ZipFile, opf_path: str, opf: BeautifulSoup) -> list[str]:
    ncx = resolve_ncx_path(z.read("META-INF/container.xml"), opf_path, z)
    if ncx and (entries := parse_ncx_entries(safe_read(z, ncx) or b"")):
        return [label for label, _ in entries]
    for item in opf.find_all("item"):  # no usable NCX: the nav document
        if "nav" in (item.get("properties") or "").split():
            nav = BeautifulSoup(safe_read(z, build_zip_key(posixpath.dirname(opf_path), item["href"])) or b"", "lxml-xml")
            for n in nav.find_all("nav"):
                if any(str(v).endswith("toc") for v in n.attrs.values()):
                    return [a.get_text(" ", strip=True) for a in n.find_all("a")]
    return []


def cover_of(path: str) -> tuple[bytes, str] | None:
    """(bytes, mime type) of the cover, or None when there is none or it is not a plain raster image."""
    try:
        with ZipFile(path) as z:
            key = _cover_key(*_opf(z))
            data = safe_read(z, key) if key else None
            if data and len(data) <= MAX_COVER and (mime := _kind(data)):
                return data, mime
    except (BadZipFile, KeyError, TypeError, OSError):
        pass
    return None


def summary(path: str) -> dict:
    """{"cover": bool, "toc": first entries, "count": all entries} of one EPUB; empty values when it cannot be read."""
    out = {"cover": False, "toc": [], "count": 0}
    try:
        with ZipFile(path) as z:
            opf_path, opf = _opf(z)
            labels = [t for t in _contents(z, opf_path, opf) if t]
    except (BadZipFile, KeyError, TypeError, OSError):
        return out
    out.update(cover=cover_of(path) is not None, toc=labels[:SHOWN], count=len(labels))
    return out
