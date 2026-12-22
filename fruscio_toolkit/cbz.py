"""
CBZ optimizer: shrink the pages of a comic archive to what a device screen can show.

Only images larger than the screen are touched (resized to fit, re-encoded); everything else is copied
byte for byte. Pages are stored without compression (JPEG does not shrink further and the device reads
them faster). Needs Pillow.
"""

import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from zipfile import ZIP_STORED, BadZipFile, ZipFile

from PIL import Image, ImageOps

# profile = screen resolution in portrait, as "WIDTHxHEIGHT". Generic on purpose: pick the one that matches your screen.
DEVICES = {name: tuple(map(int, name.split("x"))) for name in (
    "720x1280", "800x1280", "1080x1920", "1200x1920", "1536x2048", "1600x2560",
)}
DEFAULT_DEVICE = "800x1280"
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")
QUALITY = 85
WEBP_QUALITY = 80


@dataclass
class CbzResult:
    pages: int = 0
    resized: int = 0
    errors: list[str] = field(default_factory=list)
    before: int = 0
    after: int = 0


def _natural(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def _shrink(data: bytes, screen: tuple[int, int], webp: bool = False) -> bytes | None:
    """The page resized to fit the screen (as WebP when asked), or None when it already fits."""
    with Image.open(io.BytesIO(data)) as img:
        fmt = "WEBP" if webp else img.format or "JPEG"
        img = ImageOps.exif_transpose(img)
        w, h = img.size
        box = screen if h >= w else screen[::-1]  # shortcut: a double page is fitted to the landscape screen, not split
        scale = min(box[0] / w, box[1] / h)
        if scale >= 1:
            return None
        img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
        if fmt == "JPEG" and img.mode not in ("RGB", "L"):
            img = img.convert("RGB")  # CMYK and friends: many readers cannot show them
        out = io.BytesIO()
        options = {"JPEG": {"quality": QUALITY, "optimize": True}, "WEBP": {"quality": WEBP_QUALITY}}.get(fmt, {"optimize": True})
        img.save(out, format=fmt, **options)
        return out.getvalue()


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
    """One .cbz file. Returns [(name, result or error text)]. Never writes over the input."""
    src = Path(src)
    target = Path(output) if output else Path(f"{src.stem}_{device}{'_webp' if webp else ''}.cbz")
    if target.resolve() == src.resolve():
        return [(src.name, "output is the input: refused")]
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        return [(src.name, optimize_cbz(str(src), str(target), device, webp))]
    except (BadZipFile, OSError) as e:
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
