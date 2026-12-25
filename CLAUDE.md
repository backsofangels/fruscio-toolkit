# Fruscio Toolkit

Local web page (`fruscio-toolkit --serve`) that brings badly made EPUBs to EPUB 3, works on many books at once and optimizes CBZ and CBR comics, and converts EPUB comics to CBZ for a screen. Made for the Fruscio reader (Android), works on its own. The page is the only user interface; `main.py` is the engine it runs, one subprocess per book. Docs: `README.md` and `wiki/`.

## Commands

```
python -m unittest discover -s tests -t .      # whole suite (unittest, no pytest)
python -m unittest tests.test_online           # one module
python main.py book.epub --check               # conformance problems, writes nothing
python main.py book.epub --debug               # reports/<book>_debug.txt: read it instead of opening the EPUB
```

Python 3.10+. Use the project venv (`.venv`). `epubcheck` needs Java. Slow real-book test: `FRUSCIO_SLOW=1`.

## Layout

- `main.py`: the engine, runs the steps in order. Not documented for end users; the web page builds its arguments.
- `fruscio_toolkit/conformance.py`: step R (checks, lossless repairs, EPUB 3 upgrade, `TextGuard`).
- `fruscio_toolkit/reflow.py`: step L. `online.py`: `--online`. `cbz.py`: `--cbz` (also unpacks `.cbr` with 7-Zip, UnRAR or bsdtar). `epub2.py`: `--epub2`. `preview.py`: cover and contents for the page's before/after view. `web.py` + `web/`: `--serve` (stdlib server, plain HTML/CSS/JS, one subprocess of `main.py` per book; its `Run.fix` and `Run.shrink` build the arguments, keep them in step with `main.py`). `audit.py`: `audit_file`, used by the Check books job. `wiki/`: Astro docs site (GitHub Pages, `cd wiki && npm ci && npm run build`); matches the Fruscio reader's site (the reader is called Fruscio there), same fonts and colours. `debug_report.py`: `--debug`.
- `fruscio_toolkit/pipeline/phase0.py` ... `phase7.py`: the numbered steps. `core/`: models, ZIP/EPUB utilities, file manager, SE tool wrapper.
- Default order: `0,R,L,1,2,3,4,5,6,7`, then a final R pass (`Z`) because later steps can drop anchors links still use. Step 3 needs `--realign-spine`; `O` (online) runs after R only with `--online`.

## Rules

- Output is EPUB 3, or EPUB 2.0.1 with `--epub2` (`epub2.py`, run after the final R pass and under the same text guard; the three reference books must give 0 epubcheck messages in both).
- Text guard: every step output is compared with the previous one by letters and digits of the spine documents. A step that changes the text is discarded with a warning. Step 1 is the exception (removes boilerplate); step L rebases and checks per file. Never weaken the guard to make a step pass.
- Only work with what the EPUB contains: do not reconstruct italics, dialogues or notes. No PDF handling (step L is for EPUBs already converted from PDF).
- `--online` only fills what is missing; a value the book has is never replaced, except the author with `--online-replace`. Network errors are warnings, never failures. Tests use a fake network (`fetch` is injectable), never the real one.
- Never modify the books in `to-clean/` (git-ignored); work on copies in a temp folder. `--in-place` keeps the original as `.epub.orig`.
- SE tools (`se clean`, `se semanticate`, ...) are tried first through `subprocess`; fall back to the custom code if missing or failing.
- Parsing: `lxml-xml` for `.xhtml`, `lxml` for `.html`. In `lxml-xml`, a namespaced tag's `.name` is the local name. Write with `str(soup)`, not `prettify()` (it changes text).
- Reader behaviors that shape the output: it names a page after the TOC entry of its file (one file per chapter), and it lists every link in `nav.xhtml` as a TOC entry (no `landmarks` nav).
- After a change that touches a step, run the suite and check that the three reference books still give 0 epubcheck messages (`tests/test_real_books.py`).

## Git

Work on `develop` (cut from `master`). Commit or push only when asked. Never push tags without asking: a `v*` tag publishes a GitHub Release through `.github/workflows/release.yml`. No attribution lines in commit messages.

## Windows notes

Git Bash: use `MSYS_NO_PATHCONV=1` with `adb`; Windows Python needs `cygpath -w` for `/tmp` paths. Test devices over adb: Nexus 7 (800x1280) and an emulator; `adb exec-out screencap` on the Nexus prefixes text before `\x89PNG`, strip it.
