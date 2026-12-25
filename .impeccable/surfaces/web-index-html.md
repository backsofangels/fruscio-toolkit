---
version: 1
slug: "web-index-html"
primary_target: "web/index.html"
related_targets: []
---

# Surface brief: Fruscio Toolkit web UI

Mode: Operate. Surface: `fruscio-toolkit --serve`, a local page for people with badly made EPUBs and heavy comics (many use the Fruscio reader). English UI.

## Job and audience
A reader with a badly made EPUB or a heavy CBZ wants it fixed on their PC without a terminal. Four jobs: fix a book, shrink a comic, check a folder, fix a folder. One clear result per run, with the truth about what changed.

## Outcome
The book opens on the reader with a real table of contents and its text intact. The page says where the result went and that the original was not touched.

## Direction contract
THESIS: Every book gets a repair card, the way a bookbinder files a job: condition before, work done, condition after, stamped. It refuses the converter-site default (drop zone, spinner, download button).
OWN-WORLD: Manila card ground (#efe6d2), ink blue (#1f3a5f) for type and rules, stamp red (#a3322a) reserved for the stamp and for changed or warned values, graphite (#3d3a33) for secondary text. Typed-field look through tabular figures and hairline rules; controls stay standard web components. One accent colour owns every live state (running, selected, changed); during a run everything but the current step dims.
STORY: The reader picks a book, sees the work as steps on the card, and ends on a stamp that says Done, Done with warnings or Failed, with the saved file name and a link to the report.
FIRST VIEWPORT (the overwrite checkbox below is dropped: files travel by upload and download): Left job shelf of four jobs (2 columns). Centre: file field and options (4 columns). Right: the card (6 columns) with Before and After columns, a line of steps with durations, and the stamp slot at the bottom. Primary action "Fix book" sits at the foot of the options. Overwriting the original is a separate checkbox far from it, outline until focused.
FORM: Restoration report (Scheda di Restauro), assigned by the roll, position 5 of 7 on the grounded list. seed:441c5762a2c2582c. Raised with one accent for live state (Metro Typographic Tiles) and dimming of inactive steps (Streaming Wall).
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance.

## Copy deck (humanized: plain verbs, no dashes, no contrast formulas, sentence case)
Jobs: Fix books · Shrink comics · Check books (the same file field takes one file or many; no folder jobs and no zip upload)
Empty card: "No book yet. Pick one to start."
File field: "Pick an EPUB" / drop hint "or drop it here". Upload shows progress ("Uploading, 62%").
Download: "Download wild_clean.epub" (primary after the stamp) · "Download the report"
Options (EPUB): "Book language" (help: "Leave empty to keep what the book says.") · "Contents levels" (help: "How many levels the table of contents keeps. 0 keeps all.") · "Fill in missing cover and details online" (warning: "Sends the title and author to Open Library. Matches can be wrong. Nothing the book already has is replaced.") · "Also replace the author when it differs" (warning: "A wrong match overwrites a correct author.") · "Check the result with epubcheck" (help: "Needs Java.") · "Write a report of what changed" · (no "replace the original" option: the page uploads a copy, so the original on disk is never touched)
Actions: "Fix book" · "Stop" · "Shrink comic" · "Check books" · "Fix books"
Steps: Look at the book · Repair the structure · Rebuild paragraphs · Clean the markup · Find the headings · Split into chapter files · Rebuild the contents · Fix typography · Tidy the styles · Check the result · Look up details online
Stamps: "Done" · "Done with warnings" · "Stopped" · "Failed"
Results: "Ready: wild_clean.epub. Your original file was not touched." · "942 MB to 68 MB" · "Report: reports/wild_debug.txt"
Warnings: "The text changed in Clean the markup, so that step was undone." · "Open Library was unreachable. The book was fixed without online details."
Errors: "This file is not a valid EPUB." · "Could not read the folder."
CBZ options: "Screen" (six generic resolutions, default 800 by 1280) · "Smaller files (WebP)" (help: "About a third smaller than JPEG. Your reader must support WebP.")
Check books legend: "0 has errors, 1 valid, 2 real contents, 3 real paragraphs too."

## Open decisions
Decided: upload and download. Constraints: bind 127.0.0.1 only; random token in the URL; upload as a streamed PUT body with the file name in a header (no multipart, `cgi` is gone in Python 3.13); results and uploads in a temp folder removed on exit; progress for a 900 MB CBZ. Decided: several files uploaded together, one at a time on the wire; the card becomes a list of cards, one row per book with its own steps, stamp and download, plus "Download all" (a zip built on demand). Still open: HTTP API shape; whether Stop kills the subprocess; device list beyond Nexus 7; Cap decided: 50 files per run. Copy: "You can add up to 50 files at a time."
