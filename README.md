# Fruscio Toolkit

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Status: alpha](https://img.shields.io/badge/status-alpha-orange)](https://github.com/backsofangels/fruscio-toolkit)

A small tool that runs on your computer and opens in your browser. It brings badly made EPUBs ("wild" ones from Project Gutenberg, Calibre or PDF conversion) to the EPUB 3 standard, works on many books at once, and shrinks CBZ comics for a device. It was made for the Fruscio reader (Android) and works on its own.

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
| 5 | Typography (`se typogrify`, plus Italian, French and Spanish rules) | yes |
| 6 | CSS rewrite (one stylesheet) | yes |
| 7 | Validation: `se lint`, optional epubcheck, F1 against a ground-truth TOC | no |

Every step's output is compared with the previous one by a text guard (letters and digits of the book). A step that changes the text is discarded and a warning goes in the report. Step 1 is the exception, because it removes boilerplate on purpose.

On the three reference books (`tests/test_real_books.py`) the result has 0 epubcheck messages.

**Online lookup** (opt-in): fills what a book lacks (cover, language when missing or `UND`, publisher, author) from Open Library. It sends title and author to openlibrary.org and matches can be wrong, so a value the book already has is never replaced; differences are listed as suggestions in the report. A second option also replaces a different author.

**EPUB 2** (opt-in): the result is EPUB 3 unless you tick Save as EPUB 2, which converts it last (`fruscio_toolkit/epub2.py`) under the same text guard. On the three reference books the EPUB 2 result has 0 epubcheck messages.

**CBZ and CBR**: pages bigger than the device screen are resized and re-encoded as JPEG quality 85 (or WebP quality 80); pages are stored in natural order. Example: a 942 MB comic became 68 MB (JPEG) or 48 MB (WebP). Screen profiles are generic resolutions (720x1280, 800x1280, 1080x1920, 1200x1920, 1536x2048, 1600x2560); the default is 800x1280. A CBR is unpacked with 7-Zip, UnRAR or bsdtar (the `tar.exe` of Windows 10 and later is one); many `.cbr` files are ZIPs and need nothing. The page tells you, before you run, how many pages are bigger than the chosen screen.

## Install

```powershell
pip install "fruscio-toolkit[all] @ git+https://github.com/backsofangels/fruscio-toolkit"   # or: uv tool install ...
fruscio-toolkit --serve
```

The second line opens the page in your browser. Extras: `cbz` (Pillow, for comics), `validate` (epubcheck, needs Java 8+), `all`. The Standard Ebooks tools (`pipx install standardebooks`) are optional: where they are missing, a custom implementation takes over.

From a clone:

```powershell
git clone https://github.com/backsofangels/fruscio-toolkit.git
cd fruscio-toolkit
python -m venv .venv
.venv\Scripts\Activate.ps1          # Linux/macOS: source .venv/bin/activate
pip install -e ".[all]"
python main.py --serve
```

**Release:** raise `__version__` in `fruscio_toolkit/__init__.py`, commit, then `git tag vX.Y.Z && git push origin vX.Y.Z`. The workflow `.github/workflows/release.yml` checks that the tag equals the version, runs the tests, builds the wheel and sdist, and publishes a GitHub Release with generated notes.

## Use

Pick a job: **Fix books**, **Shrink comics**, **Convert** (an EPUB comic to a CBZ) or **Check books**. Add up to 50 files at a time (each is uploaded when you add it; drag or use Move up and Move down to set the order), run, and download each result or all of them as a zip. Originals are never touched. **Clear results** deletes the results and uploaded copies without stopping the server. Each fixed book has a panel that compares the cover and the contents before and after. The port is 8737 when free (otherwise any free one), so the browser keeps your saved options between runs; `--port` picks another. The online lookup is never remembered.

The page uploads a copy of each file to a server that listens on `127.0.0.1` only, behind a random token in the address. The copies are deleted when you stop the server. Standard library only, no extra install.

Documentation: https://backsofangels.github.io/fruscio-toolkit/

## Reader notes

Two behaviors of the Fruscio reader shape the output: it names a page after the TOC entry of its file (so step L writes one file per chapter), and it lists every link in `nav.xhtml` as a TOC entry (so no `landmarks` nav is generated).

## Project structure


```plain
fruscio-toolkit/
├── main.py                       # the engine the web page runs
├── pyproject.toml                # package, extras, script `fruscio-toolkit`
├── fruscio_toolkit/
│   ├── conformance.py            # step R: checks and lossless repairs, EPUB 3 upgrade
│   ├── reflow.py                 # step L: paragraphs, page numbers, chapter files
│   ├── online.py                 # Open Library lookup
│   ├── cbz.py                    # resize and re-encode CBZ for a screen; unpacks CBR
│   ├── epub2.py                  # EPUB 3 to EPUB 2.0.1 (--epub2)
│   ├── preview.py                # cover and contents for the before/after panel
│   ├── web.py                    # the local server (uploads, runs, downloads)
│   ├── web/                      # the page: index.html, style.css, app.js
│   ├── audit.py                  # the Check books job
│   ├── debug_report.py           # the run report
│   ├── core/                     # models, ZIP/EPUB utilities, file manager, SE tool wrapper
│   └── pipeline/                 # phase0.py ... phase7.py
├── tests/                        # unittest suite (no pytest needed)
├── wiki/                         # documentation site (Astro), published by .github/workflows/pages.yml
└── .github/workflows/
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
