---
layout: ../layouts/Doc.astro
title: Fix an EPUB
description: The steps the toolkit runs on a book, in order, and what each one changes.
---

Choose **Fix books**, add your EPUBs and press **Fix books**. For a book named `wild.epub` the result is `wild_clean.epub`, offered as a download. The original stays as it was.

## The steps

The steps run in the order `0, R, L, 1, 2, 3, 4, 5, 6, 7`, and a final repair pass runs at the end.

| Step | What it does | Changes the book |
|------|--------------|------------------|
| 0 | Looks at the structure and the markup, and recommends steps | No |
| R | Structural repair. Fixes the manifest, spine, metadata, encoding, XHTML that is not well formed and broken links. Upgrades the package to EPUB 3 | Yes |
| L | Reflow, for books converted from PDF with one paragraph per printed line. Joins lines, drops page numbers, turns chapter lines into headings and writes one file per chapter | Yes |
| 1 | Cleans the HTML: boilerplate, Calibre noise, encoding | Yes |
| 2 | Marks up headings | Yes |
| 3 | Splits files at chapter boundaries. Off by default | Yes |
| 4 | Rebuilds the table of contents, as `nav.xhtml` and the NCX | Yes |
| 5 | Typography, with extra rules for Italian, French and Spanish | Yes |
| 6 | Rewrites the styles into one stylesheet | Yes |
| 7 | Checks the result. Optional epubcheck | No |

The final pass runs step R again, because later steps can drop anchors that links still use.

Steps 1, 2, 3 and 5 call the Standard Ebooks tools (`se clean`, `se semanticate`, `se split-file`, `se typogrify`) when they are installed and fall back to the toolkit's own code when they are not or when they fail.

## The text guard

After every step the toolkit fingerprints the letters and digits of the book and compares them with the step before. A step that changed them is discarded and the card shows a warning. Step 1 is the exception, because it removes boilerplate on purpose, and step L is checked file by file. [How the fingerprint works](../how-it-works/#the-text-guard) is on the in-depth page.

This is why a run can end with fewer changes than you expected: a step that would have altered the text did not make it through.

## The contents

Step 4 builds the table of contents from the headings the book has. It keeps three levels by default, and the **Contents levels** option changes that. Numbered titles are tidied and footnote numbers are removed.

The Fruscio reader names a page after the contents entry of its file, so a book with one file per chapter reads best. That is why step L writes one file per chapter. The reader also shows every link in `nav.xhtml` as a contents entry, so the toolkit writes no `landmarks` list.

## Language

The **Book language** option picks the typography rules. It also fills `dc:language` when the book has none or `UND`. A valid language is never overwritten.

| Language | What step 5 does |
|----------|------------------|
| English | What `se typogrify` does, and nothing more |
| Italian | `"text"` becomes `«text»`. A space before `?`, `!`, `:` or `;` becomes a no-break space |
| French | `"text"` becomes `«` and `»` with a no-break space inside. A space before `;`, `!` or `?` becomes a narrow no-break space, and one before `:` a no-break space |
| Spanish | `"text"` becomes `«text»`. Nothing else: `¿` and `¡` are never added |

Only spaces that are already there are changed. A quote is paired only when the character just inside each quote is not a space, so the gap between two quoted passages is never taken for one.

## Compare before and after

Each fixed book has a **Compare cover and contents** panel. It shows the cover and the first twelve contents entries of your file next to the same for the result, and how many entries there are in all. It reads the book when you open the panel.

## Save as EPUB 2

By default the result is EPUB 3. **Save as EPUB 2** writes EPUB 2.0.1 instead, for a reader that cannot open EPUB 3. For `wild.epub` the result is `wild_clean_epub2.epub`.

The conversion runs after every repair, because the repairs upgrade to EPUB 3, and the text guard checks it like any other step: if it changed the text, the book stays EPUB 3 and the card says so. What changes:

- The package is version 2.0, with the cover named by `<meta name="cover">` and the contents in the NCX. `nav.xhtml` leaves the package unless it is a page of the spine.
- Roles and sort names go back to `opf:role` and `opf:file-as`.
- Pages get the XHTML 1.1 doctype. HTML5 elements such as `section` become `div`, and the old name is kept as a class so the styles still match. Bare text and links inside a body or a quote are wrapped in a `div`.
- `epub:type`, `role`, `aria-*`, `data-*` and `lang` are removed.

What is lost is what EPUB 2 cannot say: semantics in `epub:type`, accessibility attributes and the HTML5 elements. The text is the same. On the three books the project tests against, the EPUB 2 result has no epubcheck messages.
