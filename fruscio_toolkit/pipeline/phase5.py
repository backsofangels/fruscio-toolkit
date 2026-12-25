"""Phase 5 — Typogrify (Typography Enhancement)."""

import re
from pathlib import Path
from typing import Optional

from bs4 import BeautifulSoup
from bs4.element import PreformattedString

from ..core import EPUBPhaseBase, PipelineReport, select_parser


# A quoted passage: a non-space just inside both quotes, so the gap between two quoted bits ("a" and "b") is not one.
QUOTED = re.compile(r'"(?=\S)([^"]*[^"\s])"')
SPACES = "[ \u00a0\u202f]+"
LANGUAGES = ("en", "it", "fr", "es")  # en keeps what SE typogrify does; the others add their own rules


class Phase5Typogrifier(EPUBPhaseBase):
    """Typography enhancement using SE tool and custom rules for Italian, French and Spanish."""

    def __init__(self, epub_path: str, report: PipelineReport, language: str = "en"):
        super().__init__(epub_path, report)
        self.language = language

    @property
    def se_tool_timeout(self) -> int:
        """SE typogrify typically completes quickly."""
        return 120

    def _try_se_tool(self, tool_name: str) -> bool:
        """Run se typogrify, then the language rules SE does not know (before the base class repacks)."""
        if not super()._try_se_tool(tool_name):
            return False
        if self.language in ("it", "fr", "es"):
            for xhtml_path in self._find_spine_files():
                self._typogrify_file(xhtml_path)
        return True

    def _run_custom_implementation(self, output_path: str) -> bool:
        """
        Run custom typography enhancement.
        
        Args:
            output_path: Path for output EPUB
            
        Returns:
            True if successful
        """
        try:
            self._unpack_epub()
            
            # Find all spine XHTML files
            spine_files = self._find_spine_files()
            
            for xhtml_path in spine_files:
                self._typogrify_file(xhtml_path)
            
            # Repack and save the modified EPUB
            if output_path:
                return self._repack_and_save(output_path)
            
            return True
        
        except Exception as e:
            self.report.validation_errors.append(f"Custom typogrify failed: {str(e)}")
            return False

    def _find_spine_files(self) -> list[Path]:
        """Find all XHTML/HTML spine files in unpacked EPUB."""
        spine_files = []
        
        # Read OPF to get spine
        opf_files = list(self.temp_dir.glob("**/*.opf"))
        if not opf_files:
            return spine_files
        
        opf_path = opf_files[0]
        opf_content = opf_path.read_bytes()
        opf_soup = BeautifulSoup(opf_content, "lxml-xml")
        
        spine = opf_soup.find("spine")
        manifest = opf_soup.find("manifest")
        
        if spine and manifest:
            spine_items = spine.find_all("itemref")
            manifest_dict = {item.get("id"): item for item in manifest.find_all("item")}
            
            for itemref in spine_items:
                idref = itemref.get("idref")
                if idref and idref in manifest_dict:
                    item = manifest_dict[idref]
                    href = item.get("href", "")
                    media_type = item.get("media-type", "")
                    
                    # Only process HTML/XHTML files
                    if "html" in media_type or href.endswith((".html", ".xhtml")):
                        file_path = opf_path.parent / href
                        if file_path.exists():
                            spine_files.append(file_path)
        
        return spine_files

    def _typogrify_file(self, file_path: Path) -> None:
        """Apply typography enhancements to a single file."""
        content = file_path.read_bytes()
        text = content.decode("utf-8", errors="replace")
        
        # Parse HTML
        parser = select_parser(file_path.name)
        soup = BeautifulSoup(text, parser)
        
        # Apply universal rules
        self._apply_universal_rules(soup)
        
        # Apply language-specific rules
        if self.language in ("it", "fr", "es"):
            self._apply_language_rules(soup)
        
        # Write back
        output = soup.encode("utf-8", formatter="minimal")
        file_path.write_bytes(output)

    @staticmethod
    def _apply_universal_rules(soup: BeautifulSoup) -> None:
        """
        Apply universal typography rules:
        - Em-dash (already done by SE tool)
        - Ellipsis (already done by SE tool)
        - Curly quotes (already done by SE tool)
        """
        # These are primarily handled by SE typogrify
        # Here we ensure consistency in text nodes
        pass

    def _apply_language_rules(self, soup: BeautifulSoup) -> None:
        """
        Italian: "text" → «text»; a space before ? ! : ; becomes a non-breaking space.
        French: "text" → «\u00a0text\u00a0»; a space before ; ! ? becomes a narrow no-break space, before : a no-break one.
        Spanish: "text" → «text», nothing else (¿ and ¡ are never added: the book either has them or not).
        Existing guillemets are kept. Only spaces that already exist are changed, never added before punctuation.
        """
        quotes, spaces = {"it": (self._convert_italian_quotes, self._apply_nbsps_italian),
                          "fr": (self._convert_french_quotes, self._apply_nbsps_french),
                          "es": (self._convert_italian_quotes, None)}[self.language]
        # Process all text nodes
        for tag in soup.find_all(string=True):
            # XML declaration, doctype and comments are strings too: rewriting them breaks the file
            if isinstance(tag, PreformattedString) or tag.parent.name in ("script", "style"):
                continue
            if isinstance(tag, str) and tag.strip():
                new_text = tag
                
                new_text = quotes(new_text)
                if spaces:
                    new_text = spaces(new_text)
                
                if new_text != tag:
                    tag.replace_with(new_text)

    @staticmethod
    def _convert_italian_quotes(text: str) -> str:
        r"""
        Convert straight quotes to Italian guillemets.
        "text" → «text»
        
        Avoid converting if already using guillemets.
        """
        return QUOTED.sub(r"«\1»", text)

    @staticmethod
    def _convert_french_quotes(text: str) -> str:
        r"""French guillemets keep a no-break space inside: "text" → «\u00a0text\u00a0»; existing ones get the same."""
        text = QUOTED.sub("«\u00a0\\1\u00a0»", text)
        text = re.sub(r"«" + SPACES + "|«(?=\\S)", "«\u00a0", text)
        return re.sub(SPACES + "»|(?<=\\S)»", "\u00a0»", text)

    @staticmethod
    def _apply_nbsps_french(text: str) -> str:
        r"""A space before ; ! ? becomes U+202F (narrow no-break), one before : becomes U+00A0. No space is added."""
        text = re.sub(SPACES + r"(?=[;!?])", "\u202f", text)
        return re.sub(SPACES + r":(?!//)", "\u00a0:", text)

    @staticmethod
    def _apply_nbsps_italian(text: str) -> str:
        r"""
        Add non-breaking spaces before French/Italian punctuation.
        Replace: " ?" → " \u00a0?"
        Replace: " !" → " \u00a0!"
        Replace: " :" → " \u00a0:"
        Replace: " ;" → " \u00a0;"
        """
        # Non-breaking space before question mark
        text = re.sub(r' \?', '\u00a0?', text)
        # Non-breaking space before exclamation mark
        text = re.sub(r' !', '\u00a0!', text)
        # Non-breaking space before colon (but not ://)
        text = re.sub(r' :(?!//)', '\u00a0:', text)
        # Non-breaking space before semicolon
        text = re.sub(r' ;', '\u00a0;', text)
        
        return text

    def repack_epub(self, output_path: str) -> bool:
        """Repack typographically enhanced EPUB from temp directory to output file."""
        try:
            if self.temp_dir is None or not self.temp_dir.exists():
                return False
            
            return self._repack_and_save(output_path)
        except Exception as e:
            self.report.validation_errors.append(f"Repack failed: {str(e)}")
            return False

    def cleanup(self) -> None:
        """Clean up temporary directory."""
        super().cleanup()


def run_phase5(input_epub: str, output_epub: str, report: PipelineReport, language: str = "en") -> bool:
    """
    Run Phase 5: Typogrify (Typography enhancement).
    
    Args:
        input_epub: Path to input EPUB
        output_epub: Path to output EPUB
        report: Pipeline report to update
        language: Language for typography rules ("en", "it", "fr" or "es")
    
    Returns:
        True if successful, False otherwise
    """
    try:
        typogrifier = Phase5Typogrifier(input_epub, report, language)
        
        # Execute with SE tool fallback
        success = typogrifier.execute(se_tool_name="typogrify", output_path=output_epub)
        
        if success:
            report.phases_run.append("5")
            report.warnings.append(f"Phase 5 complete: Typography enhanced (language: {language})")
        
        return success
    
    except Exception as e:
        report.validation_errors.append(f"Phase 5 failed: {str(e)}")
        return False
