"""
CBZ optimizer: shrink the pages of a comic archive to what a device screen can show.

Only images larger than the screen are touched (resized to fit, re-encoded); everything else is copied
byte for byte. Pages are stored without compression (JPEG does not shrink further and the device reads
them faster). Needs Pillow.
"""

import io
import os
import posixpath
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZIP_STORED, BadZipFile, ZipFile, is_zipfile

from PIL import Image, ImageOps

# profile = screen resolution in portrait, as "WIDTHxHEIGHT". Generic on purpose: pick the one that matches your screen.
DEVICES = {name: tuple(map(int, name.split("x"))) for name in (
    "720x1280", "800x1280", "1080x1920", "1200x1920", "1536x2048", "1600x2560",
)}
DEFAULT_DEVICE = "800x1280"
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")
QUALITY = 85
WEBP_QUALITY = 80
RAR_MAGIC = (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")  # RAR 4 and RAR 5
NEEDS_TOOL = "Reading .cbr files needs 7-Zip, UnRAR or bsdtar on the PATH. Install 7-Zip from 7-zip.org and try again."


@dataclass
class CbzResult:
    pages: int = 0
    resized: int = 0
    errors: list[str] = field(default_factory=list)
    before: int = 0
    after: int = 0


def _natural(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def fit_scale(w: int, h: int, screen: tuple[int, int]) -> float:
    """How much a w by h page must shrink to fit the screen (turned sideways for a landscape page); 1 or more: it fits."""
    box = screen if h >= w else screen[::-1]  # shortcut: a double page is fitted to the landscape screen, not split
    return min(box[0] / w, box[1] / h)


def _upright_size(img) -> tuple[int, int]:
    """The size of the page as it shows, EXIF rotation applied, without decoding the pixels."""
    w, h = img.size
    return (h, w) if img.getexif().get(0x0112) in (5, 6, 7, 8) else (w, h)


def _shrink(data: bytes, screen: tuple[int, int], webp: bool = False) -> bytes | None:
    """The page resized to fit the screen (as WebP when asked), or None when it already fits."""
    with Image.open(io.BytesIO(data)) as img:
        fmt = "WEBP" if webp else img.format or "JPEG"
        img = ImageOps.exif_transpose(img)
        w, h = img.size
        scale = fit_scale(w, h, screen)
        if scale >= 1:
            return None
        img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
        if fmt == "JPEG" and img.mode not in ("RGB", "L"):
            img = img.convert("RGB")  # CMYK and friends: many readers cannot show them
        out = io.BytesIO()
        options = {"JPEG": {"quality": QUALITY, "optimize": True}, "WEBP": {"quality": WEBP_QUALITY}}.get(fmt, {"optimize": True})
        img.save(out, format=fmt, **options)
        return out.getvalue()


def _big_pages(z: ZipFile, screen: tuple[int, int]) -> tuple[int, dict, list]:
    """(pages, how many exceed each profile, the pages that exceed `screen`). Reads the image headers only."""
    over, pages, big = dict.fromkeys(DEVICES, 0), 0, []
    for info in sorted((i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(IMAGE_EXT)), key=lambda i: _natural(i.filename)):
        pages += 1
        try:
            with z.open(info) as fh, Image.open(fh) as img:
                w, h = _upright_size(img)
        except Exception:  # an unreadable page is counted as a page and as nothing else
            continue
        for name, size in DEVICES.items():
            over[name] += fit_scale(w, h, size) < 1
        if fit_scale(w, h, screen) < 1:
            big.append(info)
    return pages, over, big


def _samples(big: list, n: int = 4) -> list:
    """Up to n pages spread over the comic, so the estimate does not rest on the cover alone."""
    return [big[(2 * k + 1) * len(big) // (2 * n)] for k in range(n)] if len(big) > n else big


def estimate_cbz(src: str, device: str = DEFAULT_DEVICE, webp: bool = False) -> dict:
    """Pages bigger than each screen profile, and the size the comic would have for `device`.

    The size is measured, not guessed: a few pages spread over the comic are really resized and the ratio is
    applied to every page that would be resized. It is an estimate: a comic whose pages differ a lot can land
    some percent away."""
    screen = DEVICES[device]
    with ZipFile(src) as z:
        pages, over, big = _big_pages(z, screen)
        total = sum(i.file_size for i in z.infolist() if not i.is_dir())
        out = {"pages": pages, "over": over, "before": total, "after": total}
        before = after = 0
        for info in _samples(big):
            try:
                data = z.read(info)
                small = _shrink(data, screen, webp)
            except Exception:
                continue
            before += len(data)
            after += len(small) if small is not None and len(small) < len(data) else len(data)
        if before:
            out["after"] = round(total - sum(i.file_size for i in big) * (1 - after / before))
    return out


def sample_page(src: str, device: str = DEFAULT_DEVICE, webp: bool = False) -> bytes | None:
    """One page of the comic as it would be saved (the middle page that gets resized), or None when none is."""
    with ZipFile(src) as z:
        big = _big_pages(z, DEVICES[device])[2]
        if not big:
            return None
        return _shrink(z.read(big[len(big) // 2]), DEVICES[device], webp)


def _rar_tool() -> list[str] | None:
    """The command that unpacks a RAR here: 7-Zip, UnRAR or bsdtar (the tar.exe of Windows 10 and later is one)."""
    for exe in ("7z", "7zz", "unrar"):
        if found := shutil.which(exe):
            return [found]
    for found in (shutil.which("bsdtar"), str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe")):
        if found and Path(found).is_file():
            try:
                if "bsdtar" in subprocess.run([found, "--version"], capture_output=True, text=True, timeout=20).stdout:
                    return [found]
            except (OSError, subprocess.SubprocessError):
                pass
    return None


def _unpack_rar(src: Path, dest: Path) -> None:
    tool = _rar_tool()
    if not tool:
        raise RuntimeError(NEEDS_TOOL)
    name = Path(tool[0]).stem.lower()
    cmd = {"unrar": [*tool, "x", "-y", "-idq", str(src), str(dest) + os.sep],
           "bsdtar": [*tool, "-xf", str(src), "-C", str(dest)], "tar": [*tool, "-xf", str(src), "-C", str(dest)]
           }.get(name, [*tool, "x", "-y", f"-o{dest}", "--", str(src)])
    done = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if done.returncode != 0:
        last = next((l for l in reversed((done.stderr or done.stdout).splitlines()) if l.strip()), "")
        raise RuntimeError(f"The .cbr could not be unpacked: {last.strip() or 'exit code ' + str(done.returncode)}")


def is_epub(src) -> bool:
    try:
        with ZipFile(src) as z:
            return "META-INF/container.xml" in z.namelist()
    except (BadZipFile, OSError):
        return False


def _attr(tag: str, name: str) -> str | None:
    m = re.search(rf"""\b{name}\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag, re.I)
    return (m[1] if m[1] is not None else m[2]) if m else None


def epub_pages(z: ZipFile) -> list[str]:
    """The images of an EPUB comic in reading order: each spine page, the images it shows, first appearance only.
    Falls back to the manifest order when no page names an image."""
    names = set(z.namelist())
    opf = _attr(z.read("META-INF/container.xml").decode("utf-8", "replace"), "full-path")
    if not opf or opf not in names:
        raise ValueError("This EPUB has no package file.")
    text = z.read(opf).decode("utf-8", "replace")
    base = posixpath.dirname(opf)
    path = lambda href, rel=base: posixpath.normpath(posixpath.join(rel, unquote(href.split("#")[0])))
    items = {}
    for tag in re.findall(r"<(?:\w+:)?item\b[^>]*>", text):
        if (i := _attr(tag, "id")) and (h := _attr(tag, "href")):
            items[i] = (path(h), (_attr(tag, "media-type") or "").lower())
    order = [items[i][0] for i in (_attr(t, "idref") for t in re.findall(r"<(?:\w+:)?itemref\b[^>]*>", text)) if i in items]
    found: list[str] = []
    for page in order:
        if page not in names:
            continue
        html = z.read(page).decode("utf-8", "replace")
        for tag in re.findall(r"<(?:\w+:)?(?:img|image)\b[^>]*>", html, re.I):
            href = _attr(tag, "src") or _attr(tag, "xlink:href") or _attr(tag, "href")
            if href and not re.match(r"(?i)(data|https?):", href):
                img = path(href, posixpath.dirname(page))
                if img in names and img.lower().endswith(IMAGE_EXT) and img not in found:
                    found.append(img)
    if not found:
        found = [p for p, _ in items.values() if p in names and p.lower().endswith(IMAGE_EXT)]
    if not found:
        raise ValueError("No comic pages found in this EPUB.")
    return found


def _epub_as_cbz(src: Path, out: Path) -> int:
    """Writes the pictures of an EPUB comic to out as a CBZ, untouched. Returns the page count."""
    with ZipFile(src) as z, ZipFile(out, "w") as zout:
        pages = epub_pages(z)
        for n, name in enumerate(pages, 1):  # numbered, so the reading order is the name order
            zout.writestr(f"{n:05d}{posixpath.splitext(name)[1].lower()}", z.read(name), compress_type=ZIP_STORED)
    return len(pages)


def convert_path(src: Path, output: Path | None) -> list[tuple[str, CbzResult | str]]:
    """One EPUB comic to a CBZ with the same pictures. Returns [(name, result or error text)]. Never writes over the input."""
    src = Path(src)
    target = Path(output) if output else Path(f"{src.stem}.cbz")
    if target.resolve() == src.resolve():
        return [(src.name, "output is the input: refused")]
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        if not is_epub(src):
            raise ValueError("This is not an EPUB file.")
        pages = _epub_as_cbz(src, target)
    except (BadZipFile, OSError, ValueError) as e:
        target.unlink(missing_ok=True)
        return [(src.name, f"failed: {e}")]
    return [(src.name, CbzResult(pages=pages, before=src.stat().st_size, after=target.stat().st_size))]


def as_zip(src: Path, work: Path) -> Path:
    """The comic as a ZIP: the file itself when it is one (many .cbr are), the pages of an EPUB comic in reading
    order, or a copy unpacked from a RAR into work."""
    if is_zipfile(src):
        if not is_epub(src):
            return src
        out = work / "comic.cbz"
        _epub_as_cbz(src, out)
        return out
    with open(src, "rb") as fh:
        if not fh.read(8).startswith(RAR_MAGIC):
            raise ValueError("This is not a ZIP or RAR comic archive.")
    unpacked = work / "unpacked"
    unpacked.mkdir()
    _unpack_rar(src, unpacked)
    root = unpacked.resolve()
    files = [p for p in unpacked.rglob("*") if p.is_file() and not p.is_symlink()]
    for p in files:
        if not p.resolve().is_relative_to(root):  # an archive can name a path outside its folder
            raise ValueError("The archive holds a path outside itself: refused.")
    out = work / "comic.cbz"
    with ZipFile(out, "w") as z:
        for p in sorted(files, key=lambda p: _natural(p.relative_to(unpacked).as_posix())):
            z.write(p, p.relative_to(unpacked).as_posix(), compress_type=ZIP_STORED)
    return out


def optimize_cbz(src: str, dst: str, device: str = DEFAULT_DEVICE, webp: bool = False) -> CbzResult:
    screen = DEVICES[device]
    result = CbzResult()
    with ZipFile(src) as zin, ZipFile(dst, "w") as zout:
        for info in sorted((i for i in zin.infolist() if not i.is_dir()), key=lambda i: _natural(i.filename)):
            data = zin.read(info.filename)
            result.before += len(data)
            if info.filename.lower().endswith(IMAGE_EXT):
                result.pages += 1
                try:
                    small = _shrink(data, screen, webp)
                except Exception as e:  # one bad page must not lose the book: keep it as it was
                    small = None
                    result.errors.append(f"{info.filename}: {e}")
                name = info.filename
                if small is not None and len(small) < len(data):
                    data = small
                    result.resized += 1
                    if webp:
                        name = name.rsplit(".", 1)[0] + ".webp"
                zout.writestr(name, data, compress_type=ZIP_STORED)
            else:
                zout.writestr(info.filename, data)
            result.after += len(data)
    return result


def optimize_path(src: Path, output: Path | None, device: str, webp: bool = False) -> list[tuple[str, CbzResult | str]]:
    """One .cbz or .cbr file. Returns [(name, result or error text)]. Never writes over the input."""
    src = Path(src)
    target = Path(output) if output else Path(f"{src.stem}_{device}{'_webp' if webp else ''}.cbz")
    if target.resolve() == src.resolve():
        return [(src.name, "output is the input: refused")]
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".cbr_") as work:  # next to the output, so it is cleaned with it
            return [(src.name, optimize_cbz(str(as_zip(src, Path(work))), str(target), device, webp))]
    except (BadZipFile, OSError, RuntimeError, ValueError) as e:
        target.unlink(missing_ok=True)
        return [(src.name, f"failed: {e}")]


def print_cbz(rows: list) -> None:
    mb = lambda n: f"{n / 1e6:.1f} MB"
    for name, r in rows:
        if isinstance(r, str):
            print(f"{name}: {r}")
            continue
        print(f"{name}: {r.pages} pages, {r.resized} resized, {mb(r.before)} -> {mb(r.after)}")
        for e in r.errors[:5]:
            print(f"  ! kept as it was: {e}")
