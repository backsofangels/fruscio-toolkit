# Fruscio Toolkit

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Status: alpha](https://img.shields.io/badge/status-alpha-orange)](https://github.com/backsofangels/fruscio-toolkit)

A small command-line companion for the Nosferatu reader (Android). It brings badly made EPUBs ("wild" ones from Project Gutenberg, Calibre or PDF conversion) to the EPUB 3 standard, works on whole folders, and shrinks CBZ comics for a device.

It only works with what the EPUB already contains: it does not rebuild italics, dialogues or notes that the file lost, and it does not read PDFs.

## What it does

**EPUB** (default pipeline, steps in this order):

| Step | What | Modifies |
|------|------|----------|
| 0 | Diagnosis: structure, markup quality, recommended steps | no |
| R | Structural repair (`fruscio_toolkit/conformance.py`): manifest, spine, metadata, encoding, XHTML well-formedness, broken links; upgrades the package to EPUB 3 (`dcterms:modified`, refining meta instead of `opf:` attributes, one `dc:date`, HTML5 doctype). Runs again at the end, because later steps can drop anchors that links still use | yes |
| L | Reflow (`fruscio_toolkit/reflow.py`): for books converted from PDF with one `<p>` per printed line. Joins lines into paragraphs, drops page-number lines, turns `Capitolo N` / `Prologo` / `F I N E` lines into `<h2>`, and splits the book into one file per chapter. Verse and normal books are left alone | yes |
| 1 | HTML cleanup (`se clean`, custom fallback): boilerplate, Calibre noise, encoding | yes |
| 2 | Semantic headings (`se semanticate`, 6-pass fallback) | yes |
| 3 | Spine realignment (`se split-file`), only with `--realign-spine` | yes |
| 4 | TOC rebuild: NCX and `nav.xhtml`, depth limited to 3 levels (`--toc-depth`), numbered titles tidied, footnote numbers removed | yes |
| 5 | Typography (`se typogrify`, plus Italian rules) | yes |
| 6 | CSS rewrite (one stylesheet) | yes |
| 7 | Validation: `se lint`, optional epubcheck, F1 against a ground-truth TOC | no |

Every step's output is compared with the previous one by a text guard (letters and digits of the book). A step that changes the text is discarded and a warning goes in the report. Step 1 is the exception, because it removes boilerplate on purpose.

On the three reference books (`tests/test_real_books.py`) the result has 0 epubcheck messages.

**Online lookup** (opt-in, `--online`): fills what a book lacks (cover, language when missing or `UND`, publisher, author) from Open Library. It sends title and author to openlibrary.org and matches can be wrong, so a value the book already has is never replaced; differences are listed as suggestions in the `--debug` report. `--online-replace` also replaces a different author.

**CBZ** (`--cbz`): pages bigger than the device screen are resized and re-encoded as JPEG quality 85 (or WebP quality 80 with `--webp`); pages are stored in natural order. Example: a 942 MB comic became 68 MB (JPEG) or 48 MB (WebP). Device profile: `nexus7` (800x1280).

**Web page** (`--serve`): the same jobs in the browser, for people who prefer not to use a terminal. Add one or many files (up to 50 at a time), run, and download each result or all of them as a zip. Three jobs: fix books, shrink comics, check books. Files are uploaded to a server that listens on `127.0.0.1` only, behind a random token in the address, and are deleted when you stop it; originals are never touched. Standard library only, no extra install.

**Terminal UI** (`--tui`): form with EPUB, CBZ and Audit tabs; F5 runs, Esc cancels, Ctrl+Q quits. It runs `main.py` as a subprocess, so it behaves like the CLI.

## Install

```powershell
pip install "fruscio-toolkit[all] @ git+https://github.com/backsofangels/fruscio-toolkit"   # or: uv tool install ...
fruscio-toolkit --tui
```

Extras: `cbz` (Pillow), `tui` (textual), `validate` (epubcheck, needs Java 8+), `all`. The Standard Ebooks tools (`pipx install standardebooks`) are optional: where they are missing, a custom implementation takes over.

From a clone:

```powershell
git clone https://github.com/backsofangels/fruscio-toolkit.git
cd fruscio-toolkit
python -m venv .venv
.venv\Scripts\Activate.ps1          # Linux/macOS: source .venv/bin/activate
pip install -e ".[all]"
```

**Release:** raise `__version__` in `fruscio_toolkit/__init__.py`, commit, then `git tag vX.Y.Z && git push origin vX.Y.Z`. The workflow `.github/workflows/release.yml` checks that the tag equals the version, runs the tests, builds the wheel and sdist, and publishes a GitHub Release with generated notes.

## Usage

```powershell
fruscio-toolkit wild.epub                                   # -> wild_clean.epub
fruscio-toolkit wild.epub --output result.epub
fruscio-toolkit wild.epub --check                           # list conformance problems, exit 1 on errors, writes nothing
fruscio-toolkit wild.epub --debug                           # reports/wild_debug.txt
fruscio-toolkit wild.epub --online --lang it                # fill missing cover/language/publisher/author
fruscio-toolkit wild.epub --in-place                        # overwrite, original kept as wild.epub.orig
fruscio-toolkit --audit books/ --csv audit.csv              # step 0 on a folder, worst first
fruscio-toolkit --batch-input books/ --batch-output out/ --skip-existing --csv summary.csv
fruscio-toolkit --batch-input books/ --in-place --skip-existing
fruscio-toolkit --cbz comic.cbz [--webp] [--device nexus7]  # also accepts a folder of .cbz
fruscio-toolkit --serve                                     # web page on this computer (opens the browser)
fruscio-toolkit --tui
```

(`python main.py ...` works the same from a clone.)

`--audit` prints a `LVL` column: 0 has errors, 1 valid, 2 navigable (real TOC), 3 real paragraphs too, `-` cannot be processed.

### Flags

| Flag | Default | Description |
|------|---------|-------------|
| positional | required | Input EPUB (not needed with `--audit`, `--batch-input`, `--cbz`, `--tui`) |
| `-o, --output` | `{input}_clean.epub` | Output path |
| `-g, --ground-truth` | none | Standard Ebooks master EPUB for F1 scoring |
| `--phases` | `0,R,L,1,2,3,4,5,6,7` | Comma-separated steps. Step 3 also needs `--realign-spine` |
| `--toc-depth` | `3` | TOC levels kept (0 = all) |
| `--check` | off | List conformance problems and exit (1 if errors); writes nothing |
| `--lang` | unset | Language for typography rules (`en`, `it`, `fr`); also fills `dc:language` when the book has none or `UND`. A valid language is never overwritten |
| `--realign-spine` | off | Split files at chapter boundaries (step 3) |
| `--keep-toc-format` | off | Keep the original TOC (skip the step 4 rebuild) |
| `--epub2-compat` | off | EPUB 2 output instead of EPUB 3 |
| `--online` | off | Open Library lookup (see above; sends title and author to openlibrary.org) |
| `--online-replace` | off | Implies `--online`; also replaces a different author (riskier) |
| `--validate` | off | epubcheck on the final output |
| `--dry-run` | off | Preview, no output written |
| `--debug` | off | `reports/<book>_debug.txt`: run summary, problems before and after, epubcheck, TOC, changed documents with samples, step L decisions, online lookup |
| `--debug-output` | off | Keep intermediate files in `tmp/` |
| `--json-reports` | off | `reports/<book>_phase0_report.json` and `..._phase7_report.json` |
| `-v, --verbose` | off | Show step details |
| `--audit DIR` | - | Step 0 over a folder, worst first |
| `--batch-input DIR` | - | Process every EPUB in a folder, recursively |
| `--batch-output DIR` | - | Output folder (mirrors the input tree, files named `*-cleaned.epub`) |
| `--batch-report` | off | `batch_report.json` with success rate and TOC entries per file |
| `--csv FILE` | - | CSV of the audit or batch result |
| `--skip-existing` | off | Skip books that already have an output (or a `.orig` with `--in-place`) |
| `--in-place` | off | Overwrite the input; original kept as `.epub.orig` |
| `--cbz PATH` | - | Optimize a `.cbz` or a folder of them; needs Pillow. Output: `--output` (default `<name>_<device>.cbz`) or `--batch-output` (default `<folder>_optimized`) |
| `--webp` | off | With `--cbz`: WebP quality 80 instead of JPEG 85 (about a third smaller; the reader must support WebP) |
| `--device` | `nexus7` | With `--cbz`: device profile |
| `--serve` | off | Web page on `127.0.0.1` (upload, run, download); no extra install |
| `--port` | any free | With `--serve`: port to listen on |
| `--tui` | off | Terminal UI; needs textual |

## Files

Intermediate files go in `tmp/` (`<book>_p1.epub` ... `<book>_p6.epub`) and are removed at the end, unless `--debug-output` is set. Reports go in `reports/` with the book name as prefix. By default only the input and `<book>_clean.epub` remain.

## Reader notes

Two behaviors of the Nosferatu reader shape the output: it names a page after the TOC entry of its file (so step L writes one file per chapter), and it lists every link in `nav.xhtml` as a TOC entry (so no `landmarks` nav is generated).

## Project structure

```plain
fruscio-toolkit/
├── main.py                       # CLI entry point
├── pyproject.toml                # package, extras, script `fruscio-toolkit`
├── fruscio_toolkit/
│   ├── conformance.py            # step R: checks and lossless repairs, EPUB 3 upgrade
│   ├── reflow.py                 # step L: paragraphs, page numbers, chapter files
│   ├── online.py                 # --online: Open Library lookup
│   ├── cbz.py                    # --cbz: resize and re-encode for a device
│   ├── tui.py                    # --tui: textual front end
│   ├── web.py                    # --serve: local server (uploads, runs, downloads)
│   ├── web/                      # the page: index.html, style.css, app.js
│   ├── audit.py                  # --audit: step 0 on a folder
│   ├── batch_processor.py        # batch runs
│   ├── debug_report.py           # --debug report
│   ├── core/                     # models, ZIP/EPUB utilities, file manager, SE tool wrapper
│   └── pipeline/                 # phase0.py ... phase7.py
├── tests/                        # unittest suite (no pytest needed)
└── .github/workflows/release.yml
```

## Tests

```powershell
python -m unittest discover -s tests -t .
```

Real-book tests need the books in `to-clean/` and Java for epubcheck; the slow one (`lovecraft`) runs with `FRUSCIO_SLOW=1`. The suite has only been run on Windows with Python 3.14.

## Contributing

Fork, branch, run the tests, open a pull request with the test result. Phases are independent; prefer wrapping the SE tool and keep a custom fallback.

## License

MIT. See [LICENSE](LICENSE).

## References

- [Standard Ebooks tools](https://github.com/standardebooks/tools) (MIT)
- [EPUB 3.3 specification](https://www.w3.org/TR/epub-33/)
- [EPUBCheck](https://github.com/w3c/epubcheck)
- [Open Library API](https://openlibrary.org/developers/api)
