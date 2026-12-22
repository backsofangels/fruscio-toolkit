"""Audit: run the Phase 0 diagnosis over a folder and list the worst books first."""

from dataclasses import asdict, dataclass
from pathlib import Path

from .conformance import Book, check_epub
from .core.utils import write_csv
from .pipeline.phase0 import run_phase0
from .reflow import reflow_document

# How much a markup quality needs fixing (see Phase0Analyzer._read_markup_quality)
QUALITY_POINTS = {"no_markup": 3, "flat_calibre": 2, "partial": 1, "clean": 0, "fixed_layout": 0}
BLOCKED = 100  # DRM or unreadable: the pipeline cannot process it


@dataclass
class AuditRow:
    file: str
    epub_version: str = ""
    language: str = ""
    markup_quality: str = ""
    dominant_pattern: str = ""
    spine_items: int = 0
    original_toc_entries: int = 0
    semantic_headings: int = 0
    level: str = "-"  # 0 opens, 1 valid, 2 navigable, 3 reflowable (each includes the ones before); - = cannot be processed
    score: int = 0
    severity: str = "ok"
    errors: str = ""


def _severity(score: int) -> str:
    if score >= BLOCKED:
        return "blocked"
    if score >= 5:
        return "high"
    if score >= 3:
        return "medium"
    return "low" if score >= 1 else "ok"


def _needs_reflow(epub: Path) -> bool:
    # shortcut: runs the real transform on every document, slow on books with hundreds of files
    b = Book(str(epub))
    return any(reflow_document(b.files[n], "x")[0] is not None for n in b.doc_names())


def _level(epub: Path, toc_ok: bool) -> str:
    # epub3.* rules ask for the upgrade to EPUB 3; an EPUB 2 book that follows its own rules is valid
    if any(p.severity == "error" and not p.rule.startswith("epub3.") for p in check_epub(str(epub))):
        return "0"
    if not toc_ok:
        return "1"
    return "2" if _needs_reflow(epub) else "3"


def audit_file(epub: Path, input_dir: Path) -> AuditRow:
    row = AuditRow(file=str(epub.relative_to(input_dir)))
    try:
        report = run_phase0(str(epub), None)
    except Exception as e:  # run_phase0 catches most, but one bad book must not stop the audit
        row.score, row.severity, row.errors = BLOCKED, "blocked", str(e)
        return row

    row.epub_version = report.epub_version
    row.language = report.language
    row.markup_quality = report.markup_quality
    row.dominant_pattern = report.dominant_pattern
    row.spine_items = report.spine_items
    row.original_toc_entries = report.original_toc_entries
    row.semantic_headings = report.semantic_headings_found

    if report.drm or report.validation_errors:
        row.score, row.severity = BLOCKED, "blocked"
        row.errors = "; ".join(report.validation_errors)
        return row

    score = QUALITY_POINTS.get(report.markup_quality, 0)
    toc_ok = True
    if report.original_toc_entries == 0:
        score += 3
        toc_ok = False
    elif report.original_toc_entries < report.estimated_chapters / 2:
        score += 2
        toc_ok = False
    row.level = _level(epub, toc_ok)
    row.score, row.severity = score, _severity(score)
    return row


def audit_dir(input_dir: Path) -> list[AuditRow]:
    """Audit every EPUB under input_dir. Worst first, then by name."""
    input_dir = Path(input_dir)
    if not input_dir.is_dir():
        raise ValueError(f"Input directory not found: {input_dir}")
    rows = [audit_file(epub, input_dir) for epub in sorted(input_dir.rglob("*.epub"))]
    return sorted(rows, key=lambda r: (-r.score, r.file))


def print_audit(rows: list[AuditRow]) -> None:
    if not rows:
        print("No EPUB files found")
        return
    width = min(max(len(r.file) for r in rows), 50)
    print(f"{'FILE':<{width}}  {'SEVERITY':<8}  {'LVL':>3}  {'QUALITY':<12}  {'SPINE':>5}  {'TOC':>4}  {'HEAD':>4}")
    for r in rows:
        name = r.file if len(r.file) <= width else "..." + r.file[-(width - 3):]
        print(f"{name:<{width}}  {r.severity:<8}  {r.level:>3}  {r.markup_quality:<12}  "
              f"{r.spine_items:>5}  {r.original_toc_entries:>4}  {r.semantic_headings:>4}")
        if r.errors:
            print(f"  ! {r.errors}")
    counts = {}
    for r in rows:
        counts[r.severity] = counts.get(r.severity, 0) + 1
    print("\n" + ", ".join(f"{n} {sev}" for sev, n in counts.items()))


def save_audit_csv(rows: list[AuditRow], path: str) -> None:
    write_csv(path, list(AuditRow.__dataclass_fields__), [asdict(r) for r in rows])
