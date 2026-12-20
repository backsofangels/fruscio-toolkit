"""EPUB utilities for common operations."""

import os
import shutil
from pathlib import Path
from typing import Optional
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile


class EPUBRepackingError(Exception):
    """Raised when EPUB repacking fails."""
    pass


class EPUBRepackager:
    """Handle EPUB repacking with standard compression settings."""
    
    @staticmethod
    def repack_from_temp_dir(temp_dir: Path, output_path: str) -> bool:
        """
        Repack EPUB from temporary directory.
        
        Preserves mimetype uncompressed (EPUB requirement).
        Compresses all other files.
        
        Args:
            temp_dir: Unpacked EPUB directory
            output_path: Output EPUB path
            
        Returns:
            True if successful
            
        Raises:
            EPUBRepackingError: If repacking fails
        """
        try:
            with ZipFile(output_path, "w", compression=ZIP_DEFLATED) as out_zip:
                # Write mimetype first (uncompressed)
                mimetype_path = temp_dir / "mimetype"
                if mimetype_path.exists():
                    out_zip.write(mimetype_path, "mimetype", compress_type=ZIP_STORED)
                
                # Write all other files (compressed)
                for file_path in temp_dir.rglob("*"):
                    if file_path.is_file() and file_path.name != "mimetype":
                        arcname = str(file_path.relative_to(temp_dir))
                        out_zip.write(file_path, arcname)
            
            return True
        except Exception as e:
            raise EPUBRepackingError(f"Failed to repack EPUB: {str(e)}")


def install_output(src: str, dst: str, backup: bool = False) -> None:
    """
    Copy src to dst through a temp file, so a crash never leaves a half-written dst.

    backup: first keep the existing dst as dst.orig (in-place mode). An existing
    .orig is never overwritten, so a re-run cannot destroy the true original.
    """
    dst_path = Path(dst)
    if backup and dst_path.exists():
        orig = dst_path.with_name(dst_path.name + ".orig")
        if not orig.exists():
            shutil.copy2(dst_path, orig)
    tmp = dst_path.with_name(dst_path.name + ".tmp")
    shutil.copy(src, tmp)
    os.replace(tmp, dst_path)
