"""Batch processing for multiple EPUBs with directory structure preservation."""

import json
import shutil
import tempfile
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field, asdict

from .core import PipelineReport
from .core.epub_utils import install_output
from .conformance import TextGuard, run_repair
from .debug_report import write_debug_report
from .online import run_online
from .reflow import run_reflow
from .core.utils import write_csv


@dataclass
class BatchResult:
    """Result of processing a single EPUB in batch."""
    input_path: str
    output_path: str
    success: bool
    error: Optional[str] = None
    epub_version: Optional[str] = None
    original_toc_entries: int = 0
    rebuilt_toc_entries: int = 0
    warnings: list[str] = field(default_factory=list)
    skipped: bool = False

    @property
    def status(self) -> str:
        return "skipped" if self.skipped else "ok" if self.success else "failed"


@dataclass
class BatchReport:
    """Summary report for entire batch operation."""
    batch_input_dir: str
    batch_output_dir: str
    total_files: int = 0
    processed_successful: int = 0
    processed_failed: int = 0
    skipped: int = 0
    files: list[BatchResult] = field(default_factory=list)

    @property
    def success_rate(self) -> float:
        processed = self.total_files - self.skipped
        if processed <= 0:
            return 0.0
        return self.processed_successful / processed * 100


class BatchProcessor:
    """Process multiple EPUBs while preserving directory structure."""
    
    def __init__(
        self,
        input_dir: Path,
        output_dir: Optional[Path] = None,
        phases: str = "0,R,L,1,2,3,4,5,6,7",
        realign_spine: bool = False,
        json_reports: bool = False,
        debug: bool = False,
        online: bool = False,
        online_replace: bool = False,
        verbose: bool = False,
        lang: Optional[str] = None,
        keep_toc_format: bool = False,
        toc_depth: int = 3,
        validate: bool = False,
        skip_existing: bool = False,
        in_place: bool = False,
    ):
        """
        Initialize batch processor.

        Args:
            input_dir: Directory containing EPUBs to process
            output_dir: Directory where cleaned EPUBs will be saved (not with in_place)
            phases: Comma-separated phases to run
            realign_spine: Enable spine realignment phase
            json_reports: Generate JSON reports for each EPUB
            verbose: Verbose output
            lang: Language for typography rules
            keep_toc_format: Keep original TOC format instead of regenerating both
            validate: Also run epubcheck in Phase 7
            skip_existing: Skip books already done (output not older than input;
                with in_place: a .orig backup exists)
            in_place: Overwrite each book, keeping the original as book.epub.orig
        """
        if in_place == (output_dir is not None):
            raise ValueError("Give either an output directory or in_place, not both or neither")
        self.lang = lang
        self.keep_toc_format = keep_toc_format
        self.toc_depth = toc_depth
        self.validate = validate
        self.skip_existing = skip_existing
        self.in_place = in_place
        self.input_dir = Path(input_dir)
        self.output_dir = Path(output_dir) if output_dir else None
        self.report_dir = self.output_dir or self.input_dir
        self.phases = phases
        self.realign_spine = realign_spine
        self.json_reports = json_reports
        self.debug = debug
        self.online = online
        self.online_replace = online_replace
        self.verbose = verbose
        
        # Validate input directory
        if not self.input_dir.exists():
            raise ValueError(f"Input directory not found: {self.input_dir}")
        if not self.input_dir.is_dir():
            raise ValueError(f"Input path is not a directory: {self.input_dir}")
        
        # Create output directory
        if self.output_dir:
            self.output_dir.mkdir(parents=True, exist_ok=True)

        self.batch_report = BatchReport(
            batch_input_dir=str(self.input_dir),
            batch_output_dir=str(self.report_dir)
        )
    
    def find_epubs(self) -> list[Path]:
        """Find all EPUB files in input directory recursively."""
        epub_files = list(self.input_dir.rglob("*.epub"))
        return sorted(epub_files)
    
    def get_output_path(self, input_epub: Path) -> Path:
        """
        Get output path, preserving directory structure.
        
        Examples:
            input_dir/book.epub → output_dir/book-cleaned.epub
            input_dir/classics/book.epub → output_dir/classics/book-cleaned.epub
        With in_place the output is the input itself.
        """
        if self.in_place:
            return input_epub

        # Get relative path from input_dir
        rel_path = input_epub.relative_to(self.input_dir)
        
        # Create output subdirectories if needed
        output_subdir = self.output_dir / rel_path.parent
        output_subdir.mkdir(parents=True, exist_ok=True)
        
        # Generate output filename: book.epub → book-cleaned.epub
        stem = input_epub.stem
        output_file = output_subdir / f"{stem}-cleaned.epub"
        
        return output_file
    
    def process_batch(self) -> BatchReport:
        """
        Process all EPUBs in input directory.
        
        Returns:
            Batch report with results
        """
        epub_files = self.find_epubs()
        
        if not epub_files:
            if self.verbose:
                print(f"No EPUB files found in {self.input_dir}")
            return self.batch_report
        
        if self.verbose:
            print(f"Found {len(epub_files)} EPUB files")
            print()
        
        self.batch_report.total_files = len(epub_files)
        
        for idx, input_epub in enumerate(epub_files, 1):
            output_epub = self.get_output_path(input_epub)
            
            if self.verbose:
                print(f"[{idx}/{len(epub_files)}] Processing: {input_epub.name}")
                print(f"  → {output_epub.relative_to(self.report_dir)}")

            if self.skip_existing and self._is_done(input_epub, output_epub):
                result = BatchResult(
                    input_path=str(input_epub), output_path=str(output_epub),
                    success=True, skipped=True,
                )
                self.batch_report.files.append(result)
                self.batch_report.skipped += 1
                if self.verbose:
                    print("  - Skipped (already done)\n")
                continue

            result = self._process_single_epub(input_epub, output_epub)
            self.batch_report.files.append(result)

            if result.success:
                self.batch_report.processed_successful += 1
                if self.verbose:
                    print(f"  ✓ Success (TOC: {result.rebuilt_toc_entries} entries)")
            else:
                self.batch_report.processed_failed += 1
                if self.verbose:
                    print(f"  ✗ Failed: {result.error}")
            
            if self.verbose:
                print()
        
        return self.batch_report

    def _is_done(self, input_epub: Path, output_epub: Path) -> bool:
        """True if this book was already processed."""
        if self.in_place:
            return input_epub.with_name(input_epub.name + ".orig").exists()
        return output_epub.exists() and output_epub.stat().st_mtime >= input_epub.stat().st_mtime

    def _process_single_epub(self, input_epub: Path, output_epub: Path) -> BatchResult:
        """
        Process a single EPUB file.
        
        Args:
            input_epub: Path to input EPUB
            output_epub: Path to output EPUB
            
        Returns:
            BatchResult with success/failure info
        """
        try:
            # Import here to avoid circular imports
            from .pipeline import run_phase0, run_phase1, run_phase2, run_phase3
            from .pipeline import run_phase4, run_phase5, run_phase6, run_phase7
            
            report = PipelineReport(input=str(input_epub), output=str(output_epub))
            phases = [p.strip() for p in self.phases.split(",")]
            
            # Phase 0: Always run for metadata
            if "0" in phases:
                report = run_phase0(str(input_epub), None)
                if report.drm:
                    return BatchResult(
                        input_path=str(input_epub),
                        output_path=str(output_epub),
                        success=False,
                        error="DRM-protected EPUB"
                    )
            
            steps = {
                "R": lambda i, o: run_repair(i, o, report, self.lang),
                "O": lambda i, o: run_online(i, o, report, replace=self.online_replace),
                "L": lambda i, o: run_reflow(i, o, report),
                "1": lambda i, o: run_phase1(i, o, report),
                "2": lambda i, o: run_phase2(i, o, report, getattr(report, "_ncx_entries", None)),
                "3": lambda i, o: run_phase3(i, o, report),
                "4": lambda i, o: run_phase4(i, o, report, keep_toc_format=self.keep_toc_format, max_depth=self.toc_depth),
                "5": lambda i, o: run_phase5(i, o, report, self.lang or "en"),
                "6": lambda i, o: run_phase6(i, o, report),
                "Z": lambda i, o: run_repair(i, o, report, self.lang),  # last repair pass, after the phases that can drop anchors
            }
            failed = []
            
            # Per-book temp dir: no stem collisions between subfolders, always cleaned
            with tempfile.TemporaryDirectory(prefix="nosferatu_") as tmp_dir:
                current_epub = str(input_epub)
                guard = TextGuard(report, current_epub)
                for n, run in steps.items():
                    if n == "O":
                        skip = not self.online  # not a --phases letter: the flag decides
                    else:
                        skip = (n if n != "Z" else "R") not in phases or (n == "3" and not self.realign_spine)
                    if skip:
                        continue
                    phase_output = str(Path(tmp_dir) / f"{input_epub.stem}_p{n}.epub")
                    if run(current_epub, phase_output) and guard.accept(n, phase_output, rebase=(n in ("1", "L"))):
                        current_epub = phase_output
                    else:
                        failed.append(n)
                
                # Phase 7: validation only, no output file
                if "7" in phases:
                    run_phase7(current_epub, None, report, None, self.validate)
                
                if failed and current_epub == str(input_epub):
                    return BatchResult(
                        input_path=str(input_epub),
                        output_path=str(output_epub),
                        success=False,
                        error=f"All phases failed: {', '.join(failed)}"
                    )
                if current_epub != str(output_epub):
                    install_output(current_epub, str(output_epub), backup=self.in_place)
                if self.debug:
                    write_debug_report(f"{input_epub}.orig" if self.in_place else str(input_epub), str(output_epub), report, Path("reports"))
            
            return BatchResult(
                input_path=str(input_epub),
                output_path=str(output_epub),
                success=True,
                epub_version=report.epub_version,
                original_toc_entries=report.original_toc_entries,
                rebuilt_toc_entries=report.rebuilt_toc_entries,
                warnings=[f"Phase {n} failed" for n in failed] + report.warnings[:3]
            )
        
        except Exception as e:
            return BatchResult(
                input_path=str(input_epub),
                output_path=str(output_epub),
                success=False,
                error=str(e)
            )
    
    def save_batch_report(self) -> Path:
        """
        Save batch report as JSON.
        
        Returns:
            Path to saved report
        """
        report_file = self.report_dir / "batch_report.json"
        
        # Convert to dict for JSON serialization
        report_dict = {
            "batch_input_dir": self.batch_report.batch_input_dir,
            "batch_output_dir": self.batch_report.batch_output_dir,
            "total_files": self.batch_report.total_files,
            "processed_successful": self.batch_report.processed_successful,
            "processed_failed": self.batch_report.processed_failed,
            "skipped": self.batch_report.skipped,
            "success_rate_percent": round(self.batch_report.success_rate, 1),
            "files": [
                {
                    "input_path": str(f.input_path),
                    "output_path": str(f.output_path),
                    "success": f.success,
                    "status": f.status,
                    "error": f.error,
                    "epub_version": f.epub_version,
                    "original_toc_entries": f.original_toc_entries,
                    "rebuilt_toc_entries": f.rebuilt_toc_entries,
                    "warnings": f.warnings
                }
                for f in self.batch_report.files
            ]
        }
        
        with open(report_file, "w") as f:
            json.dump(report_dict, f, indent=2)
        
        return report_file

    def save_csv(self, path: str) -> None:
        """Save one row per book (opens in Excel)."""
        write_csv(
            path,
            ["input_path", "output_path", "status", "epub_version",
             "original_toc_entries", "rebuilt_toc_entries", "error", "warnings"],
            [
                {
                    "input_path": f.input_path,
                    "output_path": f.output_path,
                    "status": f.status,
                    "epub_version": f.epub_version or "",
                    "original_toc_entries": f.original_toc_entries,
                    "rebuilt_toc_entries": f.rebuilt_toc_entries,
                    "error": f.error or "",
                    "warnings": " | ".join(f.warnings),
                }
                for f in self.batch_report.files
            ],
        )

    def print_summary(self) -> None:
        """Print batch processing summary to stdout."""
        print("\n" + "="*60)
        print("BATCH PROCESSING SUMMARY")
        print("="*60)
        print(f"Input directory:      {self.batch_report.batch_input_dir}")
        print(f"Output directory:     {self.batch_report.batch_output_dir}")
        print(f"Total files:          {self.batch_report.total_files}")
        print(f"Successful:           {self.batch_report.processed_successful}")
        print(f"Failed:               {self.batch_report.processed_failed}")
        print(f"Skipped:              {self.batch_report.skipped}")
        print(f"Success rate:         {self.batch_report.success_rate:.1f}%")
        print("="*60)
        
        if self.batch_report.files:
            print("\nProcessed files:")
            for result in self.batch_report.files:
                status = "-" if result.skipped else "✓" if result.success else "✗"
                toc_info = (
                    "skipped" if result.skipped
                    else f"TOC: {result.rebuilt_toc_entries}" if result.success
                    else result.error
                )
                print(f"  {status} {Path(result.input_path).name:40} {toc_info}")
